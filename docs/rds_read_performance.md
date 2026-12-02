# Cumulative RDS read profile — measured option, full ETL budget still open

Shajesh contribution for #226/#230; shared connection/PBI-32 review owner Veron.
Observed 25 November 2026 on this Windows Python 3.13 environment, MySQL 8.4.11.

The standard PyMySQL full cumulative read did not complete during the diagnostic.
While it was running, the only long-lived same-account query showed 344 seconds
in `Sending to client`; the client was cancelled. This is an observed stall,
not an exact completed baseline timing or proof of a universal driver defect.
Veron's earlier #353 measurements were 25.9/25.1 s on his environment.

## Delivered change

`get_engine(..., read_profile='compressed')` opts into the official native MySQL
Connector/Python with wire compression, measured connection/read/write timeouts
and local-infile disabled. The helper remains lazy and uses the existing Settings
URL, environment/.env and password masking. Existing calls use the standard
PyMySQL configuration. Unknown profiles, missing package or unavailable native
extension fail before creating an engine; no silent performance fallback.

The same `labelled_orders` view, projection, PBI-32 validation and dataset-version
function are used. No SQL/view/index/table/row or business value is changed.
The profile describes transport; it is not a database privilege boundary. The
tests and benchmarks here issue reads only.

## Actual observations

| Check | Wall seconds | Result |
| --- | ---: | --- |
| Initial compressed native prototype | 25.728675 | 949,872 rows, existing dataset version |
| Shared-helper repeat 1 | 55.649929 | Same rows/version, compression ON |
| Shared-helper repeat 2 | 69.675402 | Same rows/version, compression ON |

Every completed read returned `base_n949872_2d4cfc39f0d4`, matching #353's earlier
version. Baseline fingerprint semantics and all data checks are preserved.
The repeated values, not the fastest prototype, must inform the budget.
No fixed speedup, universal latency or <=180-second full-flow success is claimed.
Read/check/version times include more than SQL execution; the benchmark's
60,000 ms statement hint is not a total Python wall-clock deadline.

A `STRAIGHT_JOIN` probe changed the plan and improved a small sample but its full
read hit a 90,000 ms SQL timeout. That query change was **not adopted**. No index,
optimizer setting or shared schema was modified. Evidence:
[rds_read_profile.json](evidence/rds_read_profile.json).

## Reproduce and review

```powershell
python -m pip install -r requirements-rds-performance.txt
python -m unittest discover -s tests -p test_rds_read_profile.py -v
python -m scripts.benchmark_cumulative_read --profile compressed --runs 2 --output artifacts/new-rds-read-check.json
```

The benchmark requires the PBI-32 module from #353 (or its reviewed checkout on
PYTHONPATH) and real ignored/environment connection settings. Do not paste
credentials into code. It restores its temporary SQL timeout hint afterwards.
Use a new evidence path. Baseline/new-batch changes require a new benchmark;
results currently cover the base batch only, not multi-batch loading/retraining.

Three focused tests and **143 non-RDS regression tests passed**, covering legacy
configuration, native/compressed options and early rejection. The regression
suite excludes every live RDS loader test, which
can create/drop a schema. No analytics RDS writes occurred in these diagnostics.
The optional integration in #361 uses a separate cumulative read engine and
leaves the transactional loader on its existing connection path. Veron should
review the helper/driver option before integration; #230 remains open until the
complete real manifest, all stages and agreed allowance meet the full budget.

Official driver guidance documents native-vs-Python selection and protocol
compression: [Connector/Python C extension](https://dev.mysql.com/doc/connector-python/en/connector-python-cext-development.html),
[connection arguments](https://dev.mysql.com/doc/connector-python/en/connector-python-connectargs.html).
These general capabilities do not establish this project's performance; the
measurements above do.
