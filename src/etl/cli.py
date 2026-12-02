"""PBI-27: start a batch from three public CSV URLs (customers, orders, labels).

Downloads the three files into one folder per run, so new data never needs a
source-code edit. Later ETL steps (PBI-28 validation, PBI-31 load) read that folder.

  * batch ID: --batch-id, or taken from the file names (customers_<id>.csv ...)
  * execution ID: new for every run, e.g. 20261122T081500Z-1a2b3c4d
  * the batch ID, three URL hashes and execution ID are logged at the start
  * any unreachable, empty or unreadable file stops the whole batch; nothing
    partial is kept (exit code 1)
  * the downloaded batch is then validated (PBI-28); the report is saved in the
    run folder and a fatal result stops before cleaning, RDS or retraining (exit code 2)
  * a batch that passes validation prints VALIDATED, not OK, and lists the stages
    that have not run yet (PBI-38); run_status.json in the run folder records the
    stage reached, the status, the exit code and that RDS was not changed

Usage:
    python -m src.etl.cli --customers-url URL --orders-url URL --labels-url URL
                          [--batch-id ID] [--out-dir data/incoming] [--timeout 60]
"""

import argparse
import csv
import hashlib
import io
import json
import logging
import re
import shutil
import socket
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlparse
from urllib.request import Request, urlopen

FILES = ("customers", "orders", "labels")
BATCH_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")   # fits batch_runs.batch_id VARCHAR(64)
MAX_BYTES = 500 * 1024 * 1024                      # base orders file is about 90 MB
log = logging.getLogger("spbuy.etl")


class BatchInputError(Exception):
    """The batch cannot start: bad arguments or a file that could not be downloaded or read."""


@dataclass
class DownloadedFile:
    name: str
    url: str
    path: Path
    bytes: int
    rows: int
    columns: list
    sha256: str


@dataclass
class BatchDownload:
    batch_id: str
    execution_id: str
    folder: Path
    files: dict = field(default_factory=dict)


def new_execution_id():
    """Unique per run and sortable by time (UTC)."""
    return f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"


def batch_id_from_urls(urls):
    """Take the batch ID from customers_<id>.csv / orders_<id>.csv / labels_<id>.csv."""
    found = {}
    for name in FILES:
        filename = unquote(Path(urlparse(urls[name]).path).name)
        match = re.fullmatch(rf"{name}_(.+)\.csv", filename, flags=re.IGNORECASE)
        found[name] = match.group(1) if match else None
    ids = set(found.values())
    if None in ids or len(ids) != 1:
        raise BatchInputError(
            "Cannot work out a common batch ID "
            "from the three input URLs; pass --batch-id")
    return ids.pop()


def check_inputs(urls, batch_id):
    for name in FILES:
        url = (urls.get(name) or "").strip()
        parsed = urlparse(url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None):
            raise BatchInputError(f"{name}: not an http(s) URL without embedded credentials")
    if not BATCH_ID.fullmatch(batch_id):
        raise BatchInputError("Batch ID must be 1-64 letters, digits, '_' or '-'")


def _fetch(name, url, timeout):
    """Download one URL and return its bytes, or raise BatchInputError naming the input."""
    request = Request(url, headers={"User-Agent": "spbuy-etl/1.0"})
    try:
        with urlopen(request, timeout=timeout) as response:
            data = response.read(MAX_BYTES + 1)
    except HTTPError as error:
        error.close()  # release the failed response's connection
        raise BatchInputError(f"{name}: download failed, HTTP {error.code}") from None
    except (socket.timeout, TimeoutError):
        raise BatchInputError(f"{name}: download timed out after {timeout}s") from None
    except URLError as error:
        reason = error.reason
        if isinstance(reason, (socket.timeout, TimeoutError)):
            raise BatchInputError(f"{name}: download timed out after {timeout}s") from None
        raise BatchInputError(f"{name}: cannot reach URL") from None
    except OSError:
        raise BatchInputError(f"{name}: download failed") from None
    if len(data) > MAX_BYTES:
        raise BatchInputError(f"{name}: file is larger than {MAX_BYTES // (1024 * 1024)} MB")
    return data


def _read_csv(name, data):
    """Check the bytes are a non-empty CSV. Returns (rows, columns). Column rules are PBI-28."""
    if not data.strip():
        raise BatchInputError(f"{name}: file is empty")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise BatchInputError(f"{name}: not a readable CSV (not UTF-8 text)") from None
    if "\x00" in content:
        raise BatchInputError(f"{name}: not a readable CSV (binary content)")
    if content.lstrip()[:1] == "<":
        raise BatchInputError(f"{name}: not a readable CSV (looks like a web page)")
    try:
        reader = csv.reader(io.StringIO(content, newline=""), strict=True)
        header = next(reader, [])
        rows = sum(1 for row in reader if any(cell.strip() for cell in row))
    except csv.Error:
        raise BatchInputError(f"{name}: not a readable CSV") from None
    columns = [column.strip() for column in header]
    if len(columns) < 2 or not all(columns):
        raise BatchInputError(f"{name}: not a readable CSV (no proper header row)")
    if rows == 0:
        raise BatchInputError(f"{name}: file has a header but no data rows")
    return rows, columns


def download_batch(urls, batch_id=None, execution_id=None, out_dir="data/incoming", timeout=60):
    """Download and check all three files. Returns BatchDownload; raises BatchInputError.

    Files are written to <out_dir>/<execution_id>/<name>_<batch_id>.csv, the layout
    src.data.clean.load_batch(folder, batch_id) reads. They only appear there once all
    three passed; on any failure the run folder is removed.
    """
    urls = {name: (urls.get(name) or "").strip() for name in FILES}
    batch_id = batch_id or batch_id_from_urls(urls)
    execution_id = execution_id or new_execution_id()
    check_inputs(urls, batch_id)

    log.info("Batch start | batch_id=%s | execution_id=%s", batch_id, execution_id)
    for name in FILES:
        log.info("Input %-9s | sha256 %s", name, hashlib.sha256(urls[name].encode()).hexdigest())

    folder = Path(out_dir) / execution_id
    staging = Path(out_dir) / f".{execution_id}.partial"
    staging.mkdir(parents=True, exist_ok=False)
    result = BatchDownload(batch_id, execution_id, folder)
    try:
        for name in FILES:
            data = _fetch(name, urls[name], timeout)
            rows, columns = _read_csv(name, data)
            path = staging / f"{name}_{batch_id}.csv"
            path.write_bytes(data)
            result.files[name] = DownloadedFile(name, urls[name], folder / path.name, len(data),
                                                rows, columns, hashlib.sha256(data).hexdigest())
            log.info("Downloaded %-9s | %d rows | %d columns | %d bytes | sha256 %s",
                     name, rows, len(columns), len(data), result.files[name].sha256[:12])
        staging.rename(folder)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    log.info("Batch downloaded | batch_id=%s | execution_id=%s | folder=%s",
             batch_id, execution_id, folder)
    return result


def _setup_logging():
    log.setLevel(logging.INFO)
    if not log.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s",
                                               "%Y-%m-%d %H:%M:%S"))
        log.addHandler(handler)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Start an SP-buy batch from three public CSV URLs (customers, orders, labels).")
    parser.add_argument("--customers-url", required=True, help="URL of customers_<batch>.csv")
    parser.add_argument("--orders-url", required=True, help="URL of orders_<batch>.csv")
    parser.add_argument("--labels-url", required=True, help="URL of labels_<batch>.csv")
    parser.add_argument("--batch-id", help="defaults to the <batch> part of the file names")
    parser.add_argument("--out-dir", default="data/incoming",
                        help="downloads go to <out-dir>/<execution-id>/ (Git-ignored)")
    parser.add_argument("--timeout", type=float, default=60, help="seconds per download")
    args = parser.parse_args(argv)

    _setup_logging()
    urls = {"customers": args.customers_url, "orders": args.orders_url, "labels": args.labels_url}
    execution_id = new_execution_id()
    try:
        result = download_batch(urls, args.batch_id, execution_id,
                                out_dir=args.out_dir, timeout=args.timeout)
    except BatchInputError as error:
        log.error("Batch rejected | execution_id=%s | %s", execution_id, error)
        log.error("Nothing was kept; later stages were not started.")
        return 1

    # PBI-28: validate before cleaning, any RDS write or retraining.
    from src.data.validate import validate_batch, write_report
    validation = validate_batch(result.folder, result.batch_id)
    report = write_report(validation, result.folder)
    counts = validation.summary()["checks"]
    log.info("Validation %s | %s | report=%s", validation.status.upper(),
             ", ".join(f"{n} {s}" for s, n in counts.items()), report / "validation_report.csv")
    if validation.fatal:
        log.error("Batch rejected by validation | execution_id=%s | %s",
                  result.execution_id, validation.stop_reason)
        log.error("Stopped before cleaning, RDS and retraining.")
        write_run_status(result, "rejected", 2, validation.stop_reason)
        return 2

    # PBI-38: report only what really happened. Download and validation are done;
    # nothing has been cleaned, loaded or retrained yet, so this is not "OK".
    to_reject = rows_to_reject(validation)
    message = (f"validated; {to_reject} rows will be rejected by cleaning; "
               f"not run yet: {', '.join(NOT_RUN_YET)}; nothing written to RDS")
    write_run_status(result, "validated", 0, message)
    print(f"VALIDATED batch_id={result.batch_id} execution_id={result.execution_id} "
          f"validation={validation.status} rows_to_reject={to_reject} folder={result.folder}")
    print(f"Not run yet: {', '.join(NOT_RUN_YET)}. Nothing was written to RDS.")
    return 0


def rows_to_reject(validation):
    """Rows cleaning will reject. Each count comes from the PBI-04 cleaner, which drops a row at
    its FIRST failing rule, so a row with two problems is counted once (see the PBI-38 test)."""
    return sum(c["affected"] for c in validation.checks if c["status"] == "reject_rows")


NOT_RUN_YET = ("clean (PBI-29)", "RDS load (PBI-31)", "retrain and MLflow log (PBI-34/35)")


def write_run_status(result, status, exit_code, message):
    """run_status.json in the run folder: what stage was reached and what did NOT happen."""
    status_file = Path(result.folder) / "run_status.json"
    status_file.write_text(json.dumps({
        "batch_id": result.batch_id, "execution_id": result.execution_id,
        "stage_reached": "validate", "status": status, "exit_code": exit_code,
        "stages_done": ["download", "validate"], "stages_not_run": list(NOT_RUN_YET),
        "rds_changes": "none", "message": message,
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }, indent=2), encoding="utf-8")
    return status_file


if __name__ == "__main__":
    sys.exit(main())
