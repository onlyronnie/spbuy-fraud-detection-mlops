# Shajesh's fraud analytics and local Prefect deployment

Elan approved the three questions on 29 November 2026 before this
implementation. The approved changes use fewer than 100 orders as sparse
and use Appendix A1's SGD units for every country.

[Tenure approval](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/56#issuecomment-7253466628) · [Association approval](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/60#issuecomment-7253466842) · [Frequency approval](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/64#issuecomment-7253467069)

`src.analytics.shajesh.analysis` groups the three questions in one
read-only query on `labelled_orders`. Each report reconciles orders, fraud
and invalid label counts to that source. Numeric bands are lower-inclusive,
upper-exclusive unless printed as an inclusive integer range. Tenure uses
calendar days. Missing dates and negative tenure appear separately. Missing,
negative and fractional count inputs are retained in diagnostic groups. Rates
use only valid binary labels. Chart masks identify sparse or absent cells.
The run CSVs retain each observed group's support and sparse flag.

## Observed base results

All three outputs reconciled to 949,872 orders and 104,422 fraud labels
with zero invalid labels.

- **#253/#254**. Same-day tenure recorded 6,763 frauds in 14,274 orders
  (47.38%) versus 78,118 in 871,056 orders (8.97%) at 91+ days. Same-day
  groups included PH at 2,431/3,117 (77.99%) and BD at 658/931 (70.68%).
  Keep country context when triaging this signal. Audit 771 missing dates
  and 105 negative-tenure observations before considering a live rule.
  [Tenure chart](evidence/shajesh_analytics/tenure-country.png)
- **#265/#266**. PK orders in the SGD 20–<50 band with 6+ associations
  had 203/270 frauds (75.19%). The SGD 10–<20 PK group with 6+
  had 651/959 (67.88%). Review high-association, higher-value cases
  within country first and compare workload against analyst capacity.
  [Association chart](evidence/shajesh_analytics/association-value.png)
- **#278/#279**. Pickup orders had 668/1,092 frauds (61.17%) with
  zero recent orders and 320/621 (51.53%) with one. Check the business
  meaning of these low-frequency pickup groups before trialling a review
  rule. Monitor false alarms and compare with delivery separately.
  [Frequency chart](evidence/shajesh_analytics/frequency-collection.png)

These are descriptive snapshots. The availability of the undated
customer counters at an order's original decision time is unverified.
The figures do not establish causes or prediction-time eligibility.

## Local run and recovery

Use the repository's Prefect requirement and ignored `.env` with authorized
RDS configuration. The tested client was Prefect **3.9.5**.

```powershell
# Terminal A
prefect server start --host 127.0.0.1 --port 4200

# Terminal B, same working directory as this repository
$env:PREFECT_API_URL = 'http://127.0.0.1:4200/api'
python -m src.analytics.shajesh.prefect_flow

# Terminal C
$env:PREFECT_API_URL = 'http://127.0.0.1:4200/api'
prefect deployment run 'shajesh-fraud-analytics/shajesh-analytics' --watch
python -m unittest discover -s tests -p test_shajesh_analytics.py
```

Each completed run emits three CSVs and PNGs plus an aggregate receipt in
`artifacts/analytics/shajesh/<flow-run-id>`. The live checks used an isolated
localhost SQLite Prefect backend and read the shared RDS in read-only mode.
The baseline took 42.461 s from deployment trigger to final state. A worker
restarted with an unreachable RDS port failed in 18.385 s, with two query
attempts and no chart tasks. Restoring the original worker settings produced
a completed run in 36.053 s and byte-identical CSVs. The API recorded all
four completed task states for each healthy run. [Deployment and recovery receipts](evidence/shajesh_analytics/served_runs.json)

### Isolated freshness check (#305)

The create-only utility verified the shared historical counts and copied the
base into `spbuy_rehearsal_shajesh_analytics_20261129092029`. That schema's
`labelled_orders` uses only its own orders, labels and snapshots. The copy and
checks took 121.613 s outside the flow timings. The earlier preflight used an
overly strict view-definition text check and stopped before copying. The retry
verified dependencies through information_schema.

The same served deployment ran before and after the documented loader
submitted `practice_valid` into that isolated schema. Use the
[public source pin](https://github.com/onlyronnie/spbuy-practice-batches/tree/59109f0ee81f4d9b531797857164827598bcd1fd)
with the three `*_practice_valid.csv` files and the usual `src.etl.cli` and
`src.db.load --incoming` commands. The loader inserted 190 customer
snapshots and 200 each of orders and labels with zero skips/rejects.

| Trigger | State | Orders | Fraud | Trigger to final state |
| --- | --- | ---: | ---: | ---: |
| Before load | Completed | 949,872 | 104,422 | 33.930 s |
| After load | Completed | 950,072 | 104,442 | 31.140 s |

All three CSVs changed, and all PNGs were newly rendered in the new run
folder. Two heatmaps produced identical pixel values at this color scale.
The verification driver exited 1 because it required every PNG hash to
change. The new chart captions show source order and fraud counts. Applying
the same updated chart code to the saved before/after CSVs produced three
different image pairs without querying or loading RDS again. The flow
itself used the same revision before and after the practice load.

[Freshness receipts and chart checks](evidence/shajesh_analytics/freshness.json)

### Recheck the retained freshness evidence

From this checkout, run the verifier against the ignored directory that
holds the original API receipt and per-run outputs:

```powershell
python -m scripts.verify_shajesh_freshness artifacts/analytics/shajesh-freshness-verification --delta-orders 200 --delta-fraud 20
```

It verifies matching deployment and schema, distinct completed run IDs,
source deltas, each CSV's independent count and rate reconciliation, and
six chart renderings from the corresponding aggregate tables. Image
hashes are recorded as provenance. Pixel differences are irrelevant to
the pass condition. The check exited 0 on the original retained evidence
without contacting RDS. The historical driver exit 1 remains in the
receipt. New Prefect runs record each table and chart hash in their own
receipt. The four analytics tests cover simultaneous boundary and label
alignment across countries and sanitized connection errors.

### Prefect UI evidence

Prefect 3.9.5 served `shajesh-fraud-analytics/shajesh-analytics`
(deployment `1647a6bf-71d8-4d6e-a345-9b9cc5ba7403`) at
`http://127.0.0.1:4200`. With the documented `PREFECT_API_URL`, the
following CLI command triggered the read-only run:

```powershell
prefect deployment run 'shajesh-fraud-analytics/shajesh-analytics' --flow-run-name 'shajesh-prefect-ui' --watch --watch-timeout 120
```

Run `fb5bfad1-7884-492d-ba2f-e363bd217a2b` completed on
29 November 2026 from 17:52:51 to 17:53:20 SGT. The Prefect CLI and
local database confirmed four completed tasks: the current RDS read and
the tenure, association and frequency analyses. The read returned 949,872
orders, 104,422 fraud labels and zero invalid labels. All six output
checksums matched the run receipt.

Local logs are in `artifacts/analytics/shajesh-ui-capture/worker.log`.
The tables, charts and receipt are in
`artifacts/analytics/shajesh/fb5bfad1-7884-492d-ba2f-e363bd217a2b/`.
The [Deployments capture](evidence/shajesh_prefect/deployment.png) shows
the deployment in Ready state. The [Task Runs capture](evidence/shajesh_prefect/task-runs.png)
shows the completed run and all four completed tasks. The captures reuse
the recorded run and were verified against its receipt.

## Individual quality check and submission files

The follow-up preserves the SQL, bands, population, four-task flow and original
CSV outputs. Heatmaps now show each displayed rate and its valid-label support;
the association chart uses one panel per country. Sparse and absent groups stay
visible as diagnostic cells rather than being mistaken for zero fraud. The
Prefect analysis tasks log up to eight supported result groups, including their
counts and denominators, as well as the output location. Missing/invalid groups
remain in the complete CSV but are not ranked as operational priorities.

The three original CSVs and their source receipt are retained in
`docs/evidence/shajesh_analytics/tables/` and `source_flow_receipt.json`.
Redrawn figures and their checksum receipt are in `quality_final/`. They are
offline renderings of the saved 29 November flow outputs, not a new RDS query
or a new live Prefect run. The original UI captures and recovery/freshness
receipts remain unchanged. Reproduce the redraw into a fresh output folder:

```powershell
python -m pip install -r requirements-individual.txt
python -m scripts.render_shajesh_saved_results --output-dir artifacts/analytics/saved-review
python -m unittest tests.test_shajesh_analytics -v
```

The rate is fraud orders divided by valid binary labels, not all records when
invalid labels exist. The supported-group threshold remains 100 source orders
as approved. Report order-level associations; customers may contribute multiple
orders, so these figures are not independent customer-level risk estimates.
Country mix and undated snapshot fields limit live-rule interpretation.

For tenure, compare within country: PH same-day orders have 2,431/3,117 fraud
(77.99%) against 13,155/255,577 at 91+ days (5.15%). For association count, PK
orders at SGD 20 to below 50 have 203/270 fraud with 6+ associated customers
(75.19%) against 416/739 with one (56.29%). That supports a targeted
retrospective investigation rather than a universal association-count rule.
For frequency, pickup with 0 or 1 recent orders combines to 988 frauds in
1,713 orders (57.68%), leaving 725 legitimate orders in that historical cohort.
Its size is a retrospective workload, not a measured daily analyst capacity.
Verify snapshot cutoffs and pilot a rule before any live action.

The individual report template covers A1 (three questions, code, results and
insights) and A2 (files, task order, output access and screenshots). The rubric
allocates 5% to F1 analytics, 5% to F2 local Prefect, and 5% to the advanced F3
AWS deployment. This work supplies F1/F2 evidence; it does not claim an individual
AWS service or F3 marks. Keep the separately required integrity/AI declaration
and SPA submission accurate and complete.

## Revised code: live local deployment verification, 30 November 2026

Revision `7828b976ad02845c55f0ae001968fae3cc92f5de` ran through the separately
served local deployment `shajesh-fraud-analytics/shajesh-quality-live` against
read-only `spbuy`. Run `1dbfae86-553e-4b09-adb2-462cd6986364` completed all four
tasks. Prefect recorded **25.441 s** of flow execution; the API trigger through
observed completion took **34.324 s**. The API logs contain each analysis's
supported groups with counts, valid-label denominators and rates.

The fresh read reconciled to 949,872 orders, 104,422 fraud labels and zero invalid
labels. All three CSVs matched the original flow hashes, and all three new PNG
hashes matched their live receipt. [Live verification receipt](evidence/shajesh_analytics/quality_live.json)
records the task states, source revision, API-log checks and file hashes. No RDS
write, MLflow request or AWS deployment occurred. The existing screenshots still
show the original run. Prefect client 3.9.3 and Python 3.13.3 ran this check.

The first external launch harness lacked a Windows spawn guard. Its submitted
run was cancelled before any analytics task started; the guard was corrected and
the live run above completed. The original unexecuted run remains in Prefect's
history. No production analytics source change was needed for that correction.
