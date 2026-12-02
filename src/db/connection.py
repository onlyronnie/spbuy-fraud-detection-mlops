"""PBI-10: one shared, tested way for Python scripts to use the RDS.

Every script (ETL load, model training, individual analytics) should get its
connection here, so settings, timeouts and error messages are the same everywhere.

Settings: src.config.load_settings() (PBI-36) reads RDS_HOST, RDS_PORT, RDS_USER,
RDS_PASSWORD and RDS_DB from .env or environment variables, never from code.
Required packages (already in requirements.txt): SQLAlchemy, plus PyMySQL as the
MySQL driver ("mysql+pymysql" in the connection URL).

Check your connection:
    python -m src.db.connection
"""

from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from src.config import ConfigError, load_settings

# MySQL error codes -> what to check. No message ever contains the password.
REASONS = {
    1045: "the RDS rejected the username or password; check RDS_USER and RDS_PASSWORD in .env",
    1044: "this user has no access to the schema; check RDS_DB and RDS_USER in .env",
    1049: "the schema does not exist on the RDS; check RDS_DB in .env",
    2003: "cannot reach the RDS; check RDS_HOST and RDS_PORT, that the database is running "
          "(Learner Lab started, status Available) and that port 3306 is open",
    2005: "the RDS host name was not found; check RDS_HOST in .env",
    2013: "the connection to the RDS was lost; check your network and try again",
}


class DatabaseError(RuntimeError):
    """A database problem explained in plain words. Never contains the password."""


def validate_read_profile(profile):
    """Validate an explicitly selected transport before any database side effect."""
    if profile not in ('standard', 'compressed'):
        raise ConfigError('RDS read profile must be standard or compressed')
    if profile == 'compressed':
        try:
            import mysql.connector
        except ImportError:
            raise ConfigError('Compressed RDS reads require requirements-rds-performance.txt') from None
        if not mysql.connector.HAVE_CEXT:
            raise ConfigError('Compressed RDS read profile requires the tested native connector')


def get_engine(settings=None, timeout=15, *, read_profile='standard'):
    """Shared SQLAlchemy engine for the RDS. Nothing connects until the engine is used."""
    settings = settings or load_settings()
    validate_read_profile(read_profile)
    if read_profile == 'compressed':
        return create_engine(settings.rds_url().set(drivername='mysql+mysqlconnector'),
            pool_pre_ping=True, connect_args={'connection_timeout': timeout,
                'read_timeout': 30, 'write_timeout': 30, 'compress': True,
                'use_pure': False, 'allow_local_infile': False})
    return create_engine(settings.rds_url(), pool_pre_ping=True,
                         connect_args={"connect_timeout": timeout})


@contextmanager
def explained_errors():
    """Turn driver errors into a DatabaseError with a clear reason and the MySQL error code."""
    try:
        yield
    except DBAPIError as error:
        orig = getattr(error, "orig", None)
        code = orig.args[0] if orig is not None and orig.args else None
        reason = REASONS.get(code, f"database error ({type(orig).__name__})")
        raise DatabaseError(f"RDS problem [MySQL {code}]: {reason}") from None


def check_read(engine):
    """Read-only check: return the server version, schema and user."""
    with explained_errors(), engine.connect() as connection:
        version, schema, user = connection.execute(
            text("SELECT VERSION(), DATABASE(), CURRENT_USER()")).one()
    return {"version": version, "schema": schema, "user": user}


def check_rollback(engine):
    """Prove a transaction can be rolled back, without touching any shared table.

    Uses a TEMPORARY table: only this connection can see it, and it is dropped at
    the end. Returns True if the inserted row is gone after the rollback.
    """
    with explained_errors(), engine.connect() as connection:
        with connection.begin():
            connection.execute(text("DROP TEMPORARY TABLE IF EXISTS pbi10_rollback_check"))
            connection.execute(text(
                "CREATE TEMPORARY TABLE pbi10_rollback_check (id INT) ENGINE=InnoDB"))
        transaction = connection.begin()
        connection.execute(text("INSERT INTO pbi10_rollback_check (id) VALUES (1)"))
        inside = connection.execute(text("SELECT COUNT(*) FROM pbi10_rollback_check")).scalar()
        transaction.rollback()
        with connection.begin():
            after = connection.execute(text("SELECT COUNT(*) FROM pbi10_rollback_check")).scalar()
            connection.execute(text("DROP TEMPORARY TABLE pbi10_rollback_check"))
    return inside == 1 and after == 0


def main():
    engine = None
    try:
        engine = get_engine()
        info = check_read(engine)
        print(f"Read OK: MySQL {info['version']}, schema {info['schema']}, user {info['user']}")
        if check_rollback(engine):
            print("Rollback OK: inserted row was undone")
        else:
            raise SystemExit("Rollback FAILED: inserted row was still there")
    except ConfigError as error:
        raise SystemExit(f"Config error: {error}")
    except DatabaseError as error:
        raise SystemExit(str(error))
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    main()
