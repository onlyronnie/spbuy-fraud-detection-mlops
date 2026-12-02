# PBI-27 — Batch URL command: practice runs

Owner: **Elan** · Issues: #39 (PBI-27), #202, #203, #204
Status: **Ready for review — Elan, 2026-11-22.**

Command: `src/etl/cli.py` (usage in the README, "PBI-27" section).

## How the practice URLs were served

The repository is private, so raw GitHub links are not public. Hosting the practice
batches at permitted URLs is PBI-47-T04 (#315, not started). Until then, the PBI-47
files were served over HTTP from a local web server:

```powershell
python -m http.server 8000 --bind 127.0.0.1 --directory tests/fixtures/batches
```

The command makes real HTTP downloads either way; only the URLs change once hosting is ready.

## Run 1 — `practice_valid` (exit code 0)

```text
python -m src.etl.cli --customers-url http://127.0.0.1:8000/customers_practice_valid.csv --orders-url http://127.0.0.1:8000/orders_practice_valid.csv --labels-url http://127.0.0.1:8000/labels_practice_valid.csv

2026-11-22 16:28:37 INFO Batch start | batch_id=practice_valid | execution_id=20261122T082837Z-e841f33a
2026-11-22 16:28:37 INFO Input customers | http://127.0.0.1:8000/customers_practice_valid.csv
2026-11-22 16:28:37 INFO Input orders    | http://127.0.0.1:8000/orders_practice_valid.csv
2026-11-22 16:28:37 INFO Input labels    | http://127.0.0.1:8000/labels_practice_valid.csv
2026-11-22 16:28:37 INFO Downloaded customers | 190 rows | 9 columns | 11080 bytes | sha256 936e2e40c660
2026-11-22 16:28:37 INFO Downloaded orders    | 200 rows | 8 columns | 13555 bytes | sha256 577c716e38fd
2026-11-22 16:28:37 INFO Downloaded labels    | 200 rows | 4 columns | 5644 bytes | sha256 ad659bc86c47
2026-11-22 16:28:37 INFO Batch downloaded | batch_id=practice_valid | execution_id=20261122T082837Z-e841f33a | folder=data\incoming\20261122T082837Z-e841f33a
OK batch_id=practice_valid execution_id=20261122T082837Z-e841f33a folder=data\incoming\20261122T082837Z-e841f33a
```

> Since PBI-38 (2026-11-25), the last line reads `VALIDATED ... rows_to_reject=N` followed by
> "Not run yet: ..." instead of `OK`. The runs on this page are kept exactly as recorded on 2026-11-22.

## Run 2 — `practice_dirty` (exit code 0)

```text
python -m src.etl.cli --customers-url http://127.0.0.1:8000/customers_practice_dirty.csv --orders-url http://127.0.0.1:8000/orders_practice_dirty.csv --labels-url http://127.0.0.1:8000/labels_practice_dirty.csv

2026-11-22 16:28:37 INFO Batch start | batch_id=practice_dirty | execution_id=20261122T082837Z-401bb521
2026-11-22 16:28:37 INFO Input customers | http://127.0.0.1:8000/customers_practice_dirty.csv
2026-11-22 16:28:37 INFO Input orders    | http://127.0.0.1:8000/orders_practice_dirty.csv
2026-11-22 16:28:37 INFO Input labels    | http://127.0.0.1:8000/labels_practice_dirty.csv
2026-11-22 16:28:37 INFO Downloaded customers | 190 rows | 9 columns | 11061 bytes | sha256 31f87251e900
2026-11-22 16:28:37 INFO Downloaded orders    | 200 rows | 8 columns | 13508 bytes | sha256 2aa8d29f61f0
2026-11-22 16:28:37 INFO Downloaded labels    | 200 rows | 4 columns | 5648 bytes | sha256 4911122ab85d
2026-11-22 16:28:37 INFO Batch downloaded | batch_id=practice_dirty | execution_id=20261122T082837Z-401bb521 | folder=data\incoming\20261122T082837Z-401bb521
OK batch_id=practice_dirty execution_id=20261122T082837Z-401bb521 folder=data\incoming\20261122T082837Z-401bb521
```

Only the arguments changed between the two runs. `git diff HEAD -- src` was empty
before and after, so no Python source was edited. Row counts match
`tests/fixtures/batches/manifest.json` (190 / 200 / 200 for both batches).

**Hand-off check:** the cleaner read the downloaded folder unchanged
(`python -m src.data.clean --data-dir data/incoming/20261122T082837Z-401bb521 --suffix practice_dirty`)
and gave the counts PBI-47 expects for `practice_dirty`: 200 orders kept, 28
`flag_refund_exceeds_order`, 6 missing payment methods set to `unknown`, 2
`collect_type` set to `unknown`, 2 unrecognised `mobile_verified`.

## Recorded failure — one bad URL (exit code 1)

```text
python -m src.etl.cli --customers-url http://127.0.0.1:8000/customers_practice_valid.csv --orders-url http://127.0.0.1:8000/orders_practice_missing.csv --labels-url http://127.0.0.1:8000/labels_practice_valid.csv --batch-id practice_valid

2026-11-22 16:28:47 INFO Batch start | batch_id=practice_valid | execution_id=20261122T082847Z-bb72f68d
...
2026-11-22 16:28:47 INFO Downloaded customers | 190 rows | 9 columns | 11080 bytes | sha256 936e2e40c660
2026-11-22 16:28:47 ERROR Batch rejected | execution_id=20261122T082847Z-bb72f68d | orders: download failed, HTTP 404 File not found (http://127.0.0.1:8000/orders_practice_missing.csv)
2026-11-22 16:28:47 ERROR Nothing was kept; later stages were not started.
```

The customers file had already downloaded, but no folder was kept for this
execution ID (`data/incoming` still held only the two successful runs).

## Failure cases covered by tests (`tests/test_etl_cli.py`, 11 tests, all pass)

| Case | Error names the file and says |
| --- | --- |
| HTTP error (404) | `download failed, HTTP 404` |
| Host not reachable | `cannot reach URL` |
| Server too slow | `download timed out after Ns` |
| Empty file / only blank lines | `file is empty` |
| Header but no rows | `file has a header but no data rows` |
| HTML page instead of CSV | `not a readable CSV (looks like a web page)` |
| Binary / non-UTF-8 content | `not a readable CSV (not UTF-8 text)` or `(binary content)` |
| Broken quoting | `not a readable CSV (...)` |
| Single column of text | `not a readable CSV (no proper header row)` |
| Not an http(s) URL / bad batch ID | rejected before any download |
| Last file fails after two succeeded | nothing kept |

Also tested: batch ID from file names or `--batch-id`, a new execution ID per run,
and that `load_batch()` from PBI-04 reads the downloaded folder.

Times in the logs are local (UTC+8); the execution ID uses UTC.
