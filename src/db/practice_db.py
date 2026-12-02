"""PBI-44 T01: a practice copy of the team database (spbuy_test) for practice loads.

Practice batches (PBI-47), ETL rehearsals and the Prefect freshness check load into
spbuy_test, never into spbuy. spbuy is only read: every write below goes to the target,
and the target must be a different database whose name starts with "spbuy_".

Usage (repo root, normal .env):
    python -m src.db.practice_db create             # spbuy_test = sql/schema.sql + every spbuy row
    python -m src.db.practice_db create --replace   # drop spbuy_test first (fresh copy of spbuy)
    python -m src.db.practice_db status             # table row counts side by side + extra batches
    python -m src.db.practice_db drop --confirm spbuy_test

Rows are copied inside the RDS (INSERT ... SELECT), so no data comes down to the laptop.
To make any other script use the copy, in one PowerShell terminal only:
    $env:RDS_DB = "spbuy_test"          undo: Remove-Item Env:RDS_DB
"""
import argparse
import re
import time

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from src.config import ROOT, ConfigError, load_settings
from src.db.connection import DatabaseError, explained_errors

SCHEMA_FILE = ROOT / "sql" / "schema.sql"
# Parents first, so every foreign key already has its row when a child table is copied.
TABLES = ["batch_runs", "customers", "customer_snapshots", "orders", "labels"]
VIEW = "labelled_orders"
NAME = re.compile(r"[a-z0-9_]{1,64}")


def check_names(source, target):
    """Stop before any database work if the target could be the real database."""
    for name in (source, target):
        if not NAME.fullmatch(name):
            raise ConfigError(f"Database names may only use a-z, 0-9 and _ (got {name!r})")
    if target == source:
        raise ConfigError("The practice copy must be a different database from the source")
    if not target.startswith("spbuy_"):
        raise ConfigError(f"The practice copy's name must start with 'spbuy_' (got {target!r})")


def schema_statements(path=SCHEMA_FILE):
    """The CREATE TABLE / CREATE VIEW statements of sql/schema.sql, without CREATE DATABASE/USE."""
    lines = [line for line in path.read_text(encoding="utf-8").splitlines()
             if not line.strip().startswith("--")]
    statements = [part.strip() for part in "\n".join(lines).split(";") if part.strip()]
    return [s for s in statements if not re.match(r"(CREATE\s+DATABASE|USE)\b", s, re.IGNORECASE)]


def server_engine(settings):
    """Engine with no default database, so names are always written as `db`.`table`."""
    return create_engine(settings.rds_url().set(database=None),
                         connect_args={"connect_timeout": 15})


def exists(connection, database):
    return bool(connection.execute(
        text("SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME = :d"),
        {"d": database}).scalar())


def columns(connection, database, table):
    return [row[0] for row in connection.execute(
        text("SELECT COLUMN_NAME FROM information_schema.COLUMNS "
             "WHERE TABLE_SCHEMA = :d AND TABLE_NAME = :t ORDER BY ORDINAL_POSITION"),
        {"d": database, "t": table})]


def counts(connection, database):
    """Rows per table. The labelled_orders view is not counted here: it joins three ~1M-row
    tables and takes minutes on a cold copy. The Prefect flow logs the view's row count."""
    return {name: connection.execute(text(f"SELECT COUNT(*) FROM `{database}`.`{name}`")).scalar()
            for name in TABLES}


def extra_batches(connection, source, target):
    """Batches loaded into the copy that are not in the source (e.g. practice batches)."""
    return connection.execute(text(
        f"SELECT batch_id, status, orders_rows FROM `{target}`.batch_runs "
        f"WHERE batch_id NOT IN (SELECT batch_id FROM `{source}`.batch_runs) "
        f"ORDER BY started_at")).all()


def print_counts(by_database):
    names = list(by_database)
    print(f"{'table':<20}" + "".join(f"{n:>16}" for n in names))
    for table in TABLES:
        print(f"{table:<20}" + "".join(f"{by_database[n][table]:>16,}" for n in names))


def create(engine, source, target, replace=False):
    started = time.perf_counter()
    with explained_errors(), engine.connect() as connection:
        if not exists(connection, source):
            raise ConfigError(f"Source database {source!r} not found on this RDS")
        if exists(connection, target):
            if not replace:
                raise ConfigError(f"{target} already exists. See it with 'status', or rebuild "
                                  f"it from {source} with 'create --replace'.")
            print(f"Dropping the old {target} (--replace) ...")
            connection.exec_driver_sql(f"DROP DATABASE `{target}`")
        try:
            connection.exec_driver_sql(f"CREATE DATABASE `{target}`")
        except DBAPIError as error:
            code = error.orig.args[0] if getattr(error, "orig", None) and error.orig.args else None
            if code in (1044, 1227):
                raise ConfigError(f"This RDS user may not create databases [MySQL {code}]. "
                                  "Ask the RDS owner to run this command.") from None
            raise
        connection.exec_driver_sql(f"USE `{target}`")
        for statement in schema_statements():
            connection.exec_driver_sql(statement)
        print(f"Created {target} from sql/schema.sql (5 tables + {VIEW} view)")

        for table in TABLES:
            in_source = set(columns(connection, source, table))
            shared = [c for c in columns(connection, target, table) if c in in_source]
            names = ", ".join(f"`{c}`" for c in shared)
            t0 = time.perf_counter()
            copied = connection.exec_driver_sql(
                f"INSERT INTO `{target}`.`{table}` ({names}) "
                f"SELECT {names} FROM `{source}`.`{table}`").rowcount
            connection.commit()
            print(f"  {table:<20} {copied:>10,} rows copied in {time.perf_counter() - t0:5.1f} s")

        result = {source: counts(connection, source), target: counts(connection, target)}
    print_counts(result)
    if result[source] != result[target]:
        raise ConfigError(f"Row counts differ: {target} is not an exact copy. "
                          "Run 'create --replace' again.")
    print(f"OK: {target} matches {source} ({time.perf_counter() - started:.0f} s). "
          f"{source} was only read.")


def status(engine, source, target):
    with explained_errors(), engine.connect() as connection:
        result = {source: counts(connection, source)}
        if not exists(connection, target):
            print_counts(result)
            print(f"{target} does not exist yet: python -m src.db.practice_db create")
            return
        result[target] = counts(connection, target)
        extra = extra_batches(connection, source, target)
    print_counts(result)
    if extra:
        print(f"Batches in {target} but not in {source}:")
        for batch_id, state, orders in extra:
            print(f"  {batch_id}: {state}, {orders} orders")
    else:
        print(f"{target} holds no batches beyond {source}.")


def drop(engine, source, target, confirm):
    if confirm != target:
        raise ConfigError(f"To delete {target}, run: python -m src.db.practice_db drop "
                          f"--target {target} --confirm {target}")
    with explained_errors(), engine.connect() as connection:
        if not exists(connection, target):
            print(f"{target} does not exist; nothing to drop.")
            return
        connection.exec_driver_sql(f"DROP DATABASE `{target}`")
    print(f"Dropped {target}. {source} was not touched.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Practice copy of the team database (PBI-44).")
    parser.add_argument("action", choices=["create", "status", "drop"])
    parser.add_argument("--source", default="spbuy", help="database to copy; only read")
    parser.add_argument("--target", default="spbuy_test", help="practice copy; starts with spbuy_")
    parser.add_argument("--replace", action="store_true", help="create: drop and rebuild target")
    parser.add_argument("--confirm", help="drop: repeat the target name to confirm")
    args = parser.parse_args(argv)

    engine = None
    try:
        check_names(args.source, args.target)
        if args.action == "drop" and args.confirm != args.target:
            drop(None, args.source, args.target, args.confirm)     # raises with the right command
        engine = server_engine(load_settings())
        if args.action == "create":
            create(engine, args.source, args.target, args.replace)
        elif args.action == "status":
            status(engine, args.source, args.target)
        else:
            drop(engine, args.source, args.target, args.confirm)
    except (ConfigError, DatabaseError) as error:
        raise SystemExit(f"Stopped: {error}")
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    main()
