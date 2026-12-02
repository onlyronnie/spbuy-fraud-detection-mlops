# Observed training timings and outstanding budget

Owner Shajesh; #226/#227/#230. Recorded 25 November 2026.

| Observation | Rows / environment | Seconds | Evidence and limit |
| --- | --- | ---: | --- |
| Superseded Shajesh candidate, historical observation | 665,486 train / 142,034 selection; Windows, Python 3.13, sklearn 1.9.1 | 22.662 | #358 at 8efbadb; grouped 5-fold OOF plus final fit/evaluation; excludes source preparation, download, RDS and MLflow |
| Superseded candidate repeat, historical observation | Same inputs/environment | 24.402 | #358, docs/evidence/shajesh_v1.json; same exclusions |
| Current Shajesh Decision Tree first fit + selection | 665,486 train / 142,034 selection; Windows, Python 3.13, sklearn 1.9.1 | 20.395 | #365; grouped 5-fold OOF plus final fit/evaluation, excluding source preparation and transfer |
| Current Decision Tree repeat, identical model/prediction bytes | Same inputs/environment | 21.185 | #365, docs/evidence/shajesh_v1.json; same exclusions |
| Elan V1, owner-reported fit/evaluation | Same partition counts; his environment recorded in #359 | 93.7 | #359, docs/evidence/elan_v1.json; attributed evidence, not independently rerun here |

These observations are historical. Partial times from different machines do
not form an end-to-end measurement.

Rebenchmark the exact manifest and code revision with permitted representative
practice data whenever tasks change. Record at least repeated end-to-end runs,
every per-task duration/outcome, input size/fingerprint, environment and all
stage durations, including failed runs. Preserve the raw summary artifacts.
The team must agree a contingency allowance from those observations; it is
currently **unset**, not zero. Integration sign-off requires measured complete
elapsed time plus that agreed allowance <=180 seconds. If it fails, open linked
optimisation tasks based on measured hotspots, fix them, remeasure and review.

Synthetic runner timings test instrumentation/failure isolation only. They do
not estimate graded training or count as #226/#227 completion. Final-test data
must not be used for benchmark diagnosis or model tuning.


## Verified roster

Verified 27 November 2026 for #224/#226 under #46 against main
`e2816a19bedbcd1157b80ddc283d238ff60321ee`. Hashes identify the inspected PR
heads. Contract status includes the runner's reloadable `predict()` check.

| Owner | Stage | Entrypoint | Model version | Source and review | Compatibility |
| --- | --- | --- | --- | --- | --- |
| Elan | V1 | `src.ml.models.elan_v1:train` | `elan-hgb-v1` | #359 `8796cf2`, approved by Veron, merged as `585cb55`. Main includes #369's V1 refactor. | Passed the runner on a synthetic fixture. |
| Elan | V2 | `src.ml.models.elan_v2:train` | `elan-hgb-v2` | #369 `0dd158d`, approved by Veron, merged as `e2816a1`. | Passed the runner on a synthetic fixture. |
| Veron | V1 | `src.ml.models.veron_v1:train` | `veron-v1-logreg` | #364 `75264b4`, open, Elan approved after the predict fix. | Request/result and thresholded artifact verified in source. |
| Veron | V2 | `src.ml.models.veron_v2:train` | `veron-v2-logreg-crosses` | #372 `3e66373`, open, Elan approved. Stack is #364 → #366 → #372. #366 was approved at `75ebd20` and current head `574d486` incorporates the V1 fix. | Request/result and thresholded artifact verified in source. |
| Titus | V1 | `src.ml.models.titus_v1:train` | `titus-mlp-v1` | #373 `0818b6a`, open, approved by Veron. | Fixture returned structured success, but saved dictionary lacks `predict()`. |
| Titus | V2 | `src.ml.models.titus_v2:train` | `titus-mlp-ensemble-v2` | #375 `3746c97`, open, approved as a model by Veron and Elan. Integration and timing decision remains open. Stack is #373 → approved diagnosis #374 at `c683ea3` → #375. | Fixture returned structured success, but saved dictionary lacks `predict()`. |
| Shajesh | V1 | `src.ml.models.shajesh_v1:train` | `shajesh-tree-v1` | #365 `bc708b7`, open. Elan requested a team decision on V1 before approval. Teammate retrieval passed separately. | Request/result and thresholded artifact verified in source. |
| Shajesh | V2 | — | — | #365 contains a forest proposal. PR search, remote branch inspection, and repository history found no implementation. | Mandatory slot returns `IMPLEMENTATION_MISSING`. |

## Fresh runner measurements

Code `ffeeeda16ba409a02c52967d64619e2c98abd7ed`, Windows 11 build 26200,
28 logical CPUs, Python 3.13.3, pandas 3.1.1, NumPy 2.5.5, scikit-learn 1.9.1,
joblib 1.6.0 and PyYAML 6.0.4. Production manifest SHA-256
`5bc2cd2c2ccb7a0e92d7a89d7aee3d93d4f8eb24a2f5cdae89d95602c08232cf`.

The actual Elan learners ran on the owner's synthetic fixture: 1,500 train and
500 selection rows, identity `synthetic-test`, combined pandas row-hash SHA-256
`25a5a38ce378bc53b4aef3760cdf85847d1a773bad4c20d0786f47ca1ac90f18`.
The production manifest ran unchanged. Runner time was **4.845219 s**, wall
time **4.962141 s**, overall failure.

| Task | Seconds | Outcome |
| --- | ---: | --- |
| veron-v1 | 0.000247 | ENTRYPOINT_UNAVAILABLE |
| elan-v1 | 3.421293 | Success |
| titus-v1 | 0.000472 | ENTRYPOINT_UNAVAILABLE |
| shajesh-v1 | 0.000354 | ENTRYPOINT_UNAVAILABLE |
| elan-v2 | 1.416495 | Success |
| veron-v2 | 0.000469 | ENTRYPOINT_UNAVAILABLE |
| titus-v2 | 0.000553 | ENTRYPOINT_UNAVAILABLE |
| shajesh-v2 | 0.000620 | IMPLEMENTATION_MISSING |

The sub-millisecond results measure failure handling. The demo timing CLI
returned exit 1 with success/failure/success (0.070163 / 0.000281 / 0.027484 s,
wall 1.175317 s, 12 train / 6 selection rows). It used only demo learners.

```powershell
python -m src.ml.runner --manifest config/model_tasks_demo.yaml --demonstration --record-timing --output-dir artifacts/manifest-timing-demo
python -m src.ml.runner --manifest config/model_tasks.yaml --input-bundle <approved-private-bundle> --record-timing --output-dir artifacts/manifest-timing-production
python -m unittest tests.test_model_runner tests.test_elan_v1 tests.test_elan_v2 -q
```

The focused command passed **28 tests** in 25.532 seconds. The offline
discovery command documented on #361 at `d826050` passed **238 tests** in
53.092 seconds on this branch with 18 live RDS tests excluded. `git diff
--check` passed. The representative approved bundle
and raw base inputs were absent from the available checkouts. The production
timing command is for the approved representative run when inputs and the
integrated roster are available. Reproduce the Elan fixture fits from the
recorded revision using the fixture request and unchanged manifest:

```powershell
python -c "from pathlib import Path; from time import perf_counter; from src.ml.runner import load_manifest, run_manifest; from tests.test_elan_v1 import request; out=Path('artifacts/elan-fixture-timing'); start=perf_counter(); report=run_manifest(load_manifest(Path('config/model_tasks.yaml')), request(out), out); print(report['status'], report['seconds'], perf_counter()-start)"
```

## Fresh preparation stages

From #361 at `d826050670687cfe402598480b86334c66a4ac8f`, with the same
Windows/Python environment. The loopback server served the repository's
synthetic `practice_perf` fixture: 19,048 customers, 20,000 orders, 20,000
labels and 20,000 joined labelled orders. Input hashes in that order:

- `cfa9bf526cebb38589f52fcae4fbc8c2179f57830bdc8a99f262d57cb9ca8c0e`
- `9c1c031ff296c6e267ba58bdacb79b30f57e77bcf4a1218788ffceddf86be0f1`
- `f13a1805491a6de35edf0f59c1f62b0f7499d2ebe8364512517d77956f889312`

| Download | Validate | Clean | Join | Pipeline | Subprocess wall |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0.126739 s | 0.691066 s | 1.193817 s | 0.580478 s | 2.607510 s | 3.551720 s |

Exit 0, `prepared`. Load, cumulative fetch, training and logging were skipped.
In the #361 checkout start `python -m http.server 8000 --bind 127.0.0.1
--directory tests/fixtures/batches` and run in another terminal:

```powershell
Measure-Command {
  python -m src.etl.main --batch-id practice_perf --prepare-only --customers-url http://127.0.0.1:8000/customers_practice_perf.csv --orders-url http://127.0.0.1:8000/orders_practice_perf.csv --labels-url http://127.0.0.1:8000/labels_practice_perf.csv | Out-Host
}
```

## Titus V2 bottleneck and next check

Titus measured **59 s** for V1 and **178–196 s** for V2 on 665,486 train and
142,034 selection rows (#375). V2 fits five networks in each of the five
grouped folds and once on all training rows. In a clean export of #375 at
`3746c97`, the owner's synthetic 600-train / 300-selection fixture with five
folds confirmed **30 member fits in 0.226263 s of 0.400370 s wall** for V2
versus **6 fits in 0.068300 s of 0.232417 s wall** for V1, timing calls to the
original `MLPClassifier.fit`. Both reloaded artifacts lacked `predict()`.

Titus can address the integration blocker with a threshold-preserving fitted
object exposing `predict()` for both versions. For speed, compare the serial
ensemble with `VotingClassifier(..., n_jobs=2)` and `n_jobs=5`, recording
per-fold time, final-fit time and peak memory. Benchmark one layer of
parallelism with bounded native threads. Keep data, folds, seeds, member
order and recipe fixed. Check training-fold probability and threshold parity
before the agreed selection scoring, then compare confusion counts for the
selected configuration. V2 stays mandatory.

Other historical representative observations include Veron V1 **16.6 s**
(#364), Veron V2 **25.8 s** (#372), and Elan V2 reviewer rerun **81.5 s**
(#369). These durations belong to their respective environments and boundaries.

Full eight-model execution, writable practice RDS, live logging, repeated
measurements and a team-agreed contingency remain pending. No shared-service
writes, registry or champion changes, or final-test access occurred.

## Bounded process runner follow-up

`src.ml.runner` defaults to serial execution. Set `--workers 4` for the
runner CLI, or set `SPBUY_MODEL_WORKERS=4` in the calling terminal for the
ETL adapter. A CLI worker argument takes precedence. The runner limits
active tasks to the worker count, uses the spawn start method, and bounds
native library compute to one thread per model. One input snapshot from
already prepared partitions is serialized in the private run directory.
Each worker loads it once and uses fresh per-task copies. The snapshot
is removed when the pool closes. Keep run directories out of Git.

Workers produce local model artifacts in their own task folders. The parent
records each completed outcome as it arrives, with the final report in
manifest order. The ETL parent still owns MLflow logging for successful
tasks. An ordinary failed task does not stop siblings. A failed process
pool marks unconfirmed in-flight tasks `WORKER_POOL_BROKEN` and unsubmitted
tasks `TASK_NOT_STARTED`. Their unmeasured elapsed time is null. There is
no automatic retry into a potentially partially written artifact folder.

### Approved training-only benchmark

Measured on code `66f0211b2a643a692abfc23b3c7f92a8687ebc67` from
`main` at `2ccc912`. Windows 11 build 26200, Python 3.13.3, 28 logical
CPUs, 31.72 GiB system RAM. pandas 3.1.1, NumPy 2.5.5, scikit-learn 1.9.1
and joblib 1.6.0. The runner loaded the hash-verified 665,486 training rows
once with seed 42. Input loading, cleaning, joining and feature construction
took **54.821 s** before the worker comparisons.

Dataset `0403e312184d0caa4839e60c9d7481f30700811bc59ac8229d07606f04bad14e`.
Membership `4192f291d2d213034078a2bdc21af816647a039bec1fb1d4b1099668ba52c879`.
Training CSV `aeefa9c8904eff8e057de1d679ec924666119101c58f1f08eaf8e10f05540b26`.

Each configuration ran one final refit of each of four existing owner
pipelines, using their unchanged recipes. This is a single comparative
profile using zero selection rows and zero CV folds. The harness does
not emit graded training results or persist fitted benchmark models. All
four refits succeeded in each configuration. The Titus MLPs emitted the
iteration-limit warning from their fixed 15-iteration recipe.

| Requested / observed processes | Elan V1 | Elan V2 | Titus V1 | Titus V2 | Dispatch wall | Sampled process tree RSS max |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 / 1 | 6.778 s | 7.043 s | 7.140 s | 31.830 s | 52.824 s | 0.76 GiB |
| 2 / 2 | 6.791 s | 6.967 s | 6.999 s | 30.460 s | 40.282 s | 1.39 GiB |
| 4 / 4 | 7.058 s | 7.306 s | 7.620 s | 31.004 s | 33.552 s | 2.17 GiB |

The 34,177,929-byte local snapshot took 0.301 s to serialize for two workers
and 0.280 s for four. Worker readiness including startup and input load was
2.329 s for two and 2.030–2.039 s for four. Worker reads were 0.145–0.146 s
and 0.168–0.173 s respectively. Serial uses no snapshot.

RSS is the maximum sampled sum across the benchmark process tree during
dispatch, sampled every 0.2 s with psutil. Shared pages can appear in
multiple working sets, and short peaks can fall between samples. The
lowest sampled system available RAM was 10.62 GiB with two and 9.98 GiB
with four. Use **four workers with one native thread each** as the first
rehearsal configuration on a similarly provisioned machine. Use two on
lower-memory hosts. Four workers reduced the measured dispatch wall time by 36.5%.
Full contract execution, including both partitions, task copies and every
model's CV, has unmeasured memory and wall time. Refits on prebuilt features
do not establish the full workload's memory ceiling.

```powershell
python -m scripts.benchmark_model_workers --data-dir <approved-base-dir> --reference-dir <approved-reference-dir> --output-dir artifacts/runner/approved-refit-workers --workers 1 2 4
python -m unittest tests.test_model_runner tests.test_model_runner_parallel -q
```

For a separately authorized full model-runner comparison, use the prepared
approved train/selection bundle with
`python -m src.ml.runner --input-bundle <approved-bundle.json> --workers 4 --record-timing --output-dir artifacts/runner/new-approved-run`.
The existing #361 adapter calls the same runner with already partitioned
inputs. Once the changes are integrated into #361, set the environment
variable before the rehearsal. No shared-service run was performed here.

### Remaining PBI-39 gates

The production manifest still has eight mandatory slots. Actual main
entrypoints match the recorded owner versions for Elan #359/#369, Veron
#364/#372, Titus #373/#375, and Shajesh #365. Shajesh V2 #380 is open and
the manifest slot remains unassigned. The official #171 baseline decision
is still pending. Both merged Titus versions still serialize a dictionary
without the runner-required `predict()`.

Titus V2 dominates the measured dispatch even at four workers. The historic
178–196 s includes five grouped folds and final refit, each fitting the
five-member ensemble. The owner should first add a threshold-preserving
reloadable prediction wrapper for both versions, then compare bounded
member-level parallelism with the existing serial implementation. Profile
two and five member workers with one native thread per worker in an isolated
owner run before combining it with task-level workers. Keep folds, seeds,
member order and averaging fixed. Compare training-fold score vectors,
thresholds and thresholded flags with the serial recipe, then verify the
artifact through the runner and use agreed selection evidence when authorized.
Record the timing and peak memory for the combined worker configuration.

The approximately 490 s cited in #378 is historical model evidence, not
one timed run. The serial preparation, writable practice load, cumulative
read, all eight model executions, verified logging and team-agreed
contingency still need repeatable measurement. #227 and full ETL acceptance
remain open.

### Review follow-up: serial defaults and parallel CPU budget

The runner leaves native-library defaults alone in serial mode. Spawned
workers default to the available logical CPU count divided by the effective
worker count, rounded down. `SPBUY_MODEL_NATIVE_THREADS` can lower that
allocation for a parallel run. Current refit recipes do not spawn nested
estimator jobs. If a learner adds internal workers, budget those workers and
their native threads together and remeasure before using that combination.

Re-ran the benchmark command above at `8a7e052` on Windows 11 build 26200,
Python 3.13.3, pandas 3.1.1, NumPy 2.5.5 and scikit-learn 1.9.1. The host
reported 28 available logical CPUs and 31.71 GiB RAM. The command prepared
665,486 approved training rows once in 55.92 s, using training reference
`aeefa9c8904eff8e057de1d679ec924666119101c58f1f08eaf8e10f05540b26`,
and seed 42. Manifest SHA-256 was
`5bc2cd2c2ccb7a0e92d7a89d7aee3d93d4f8eb24a2f5cdae89d95602c08232cf`.
Set the output directory to `artifacts/runner/approved-refit-thread-budget`
to reproduce the receipt location.

| Workers | Native policy | Dispatch wall (s) | Elan V1 / V2 (s) | Titus V1 / V2 (s) | Sampled peak process-tree RSS (GiB) | Minimum available RAM (GiB) |
| ---: | --- | ---: | --- | --- | ---: | ---: |
| 1 | Library defaults | 86.68 | 3.05 / 3.07 | 11.54 / 69.01 | 0.77 | 3.98 |
| 2 | 14 per worker | 75.24 | 4.55 / 4.59 | 14.01 / 66.96 | 1.54 | 3.25 |
| 4 | 7 per worker | 72.05 | 4.51 / 4.56 | 15.02 / 68.07 | 2.21 | 2.73 |

All 12 refits succeeded. Parallel dispatch serialized 34,177,929 bytes in
0.48–0.51 s, workers were ready after 2.52–2.97 s, and each read the snapshot
in 0.18–0.21 s. Four workers reduced serial dispatch time by about 17%.
Two workers are the starting configuration on this host given the additional
0.67 GiB sampled RSS for a 3.19 s difference. Four workers remain a candidate
when available RAM is measured on the full workload. The earlier single-thread
parallel receipts used a different policy and were collected at a different
time. Use a controlled comparison before choosing a thread override.

Titus V2 remains the critical path. Its owner can compare bounded member-level
fits with the existing serial ensemble, preserving fold membership, member
seeds and order, averaged scores, threshold and reloaded predictions.
Include peak RSS and all five grouped folds in that comparison. The new
artifact interface is under separate review in #388. This benchmark used
zero CV folds and zero selection rows. Full contract and ETL measurements
remain outstanding.

### Fresh practice timing and logging profiling

The first complete public practice invocation took **727.834 s**, including
320.429 s for shared logging and 273.420 s for training. The 969,872-row
cumulative input produced 685,486 training rows and a 142,034-row frozen
selection partition. The fresh receipt includes exact source and reference
identities, environment and timings for all eight models.

[Fresh practice receipt](evidence/fresh_inner_budget_rehearsal.json)

A bounded, read-only MLflow 3.18.0 check reverified the original hashes,
model links, metrics and flavor loads of the existing Titus V2 and Shajesh
V2 runs. Times below cover readback only. One Python process per profile
loaded the two models sequentially.

| Model | Run read (s) | Original download and hash (s) | Link lookup (s) | Flavor download and load (s) | Serial subtotal (s) | Overlapped subtotal (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Titus V2 | 0.266 | 2.318 | 0.258 | 6.387 | 9.229 | 6.910 |
| Shajesh V2 | 0.275 | 16.072 | 0.259 | 6.017 | 22.623 | 23.722 |
| Total | | | | | 31.851 | 30.632 |

The overlap experiment used a separate explicit client to download the
original while the calling thread loaded the linked model. Shajesh V2's
original verification rose to 23.448 s, absorbing most of the savings on
Titus V2. A single pair of observations supports no repeatable improvement.
The production logger still publishes and verifies models serially.

Successful ETL receipts now record local validation and staging, identity
lookup, creation, metadata, uploads, finalization and readback phases. The
SDK flavor publication phase combines model creation, packaging and transfer.
The flavor readback phase combines download and deserialization. SDK-internal
waiting and transient retry costs are not separated. Pinned flavor requirements
are unchanged. No original write-phase breakdown can be recovered from the
320.429 s aggregate. Measure those phases on the next legitimately required
publication before changing concurrency or packaging.

[Read-only measurements](evidence/shared_logging_readback_profile.json)

### Controlled representative training

A read-only fetch of the existing practice batch produced one private
snapshot of 685,486 eligible training rows and 142,034 frozen selection
rows. Both models ran their complete contract on the same snapshot,
including five grouped CV folds, threshold selection and final fits.
The approved seed was 42. The aggregate receipt includes snapshot,
ordered content, labels, group encoding and per-position fold digests,
plus dtypes and null counts. Each attempt verified the snapshot checksum
again before dispatch. No previous fit, metric or publication was replaced.

| Titus inner requested / effective | Titus V2 (s) | Shajesh V2 (s) | Two-task wall (s) | Peak tree RSS / private commit (GiB) | Min. available (GiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 / 1 | 188.295 | 55.240 | 191.661 | 2.52 / 6.91 | 6.00 |
| 2 / 1 (memory fallback) | 197.780 | 50.625 | 200.720 | 2.52 / 6.82 | 5.62 |
| 2 / 2 | 121.136 | 47.056 | 124.217 | 2.79 / 7.73 | 5.81 |

All three attempts used two outer workers with seven native threads per
slot. Titus used one parent native thread and one per nested child.
The two-child retry was admitted with 8.36 GiB available and reserved
4 GiB for the outer pool, 2 GiB for children and 2 GiB for host headroom.
An earlier retry preflight stopped before dispatch. The admitted pair
reduced dispatch wall time by 67.444 s (35.2%) versus the serial-inner control.
It kept exact metrics, confusion counts, fitted artifact hashes and
thresholds. All six existing synthetic probe decisions matched, with zero
score delta. Every artifact reloaded and matched its own threshold rule.
Full per-row prediction parity was outside this comparison.

RSS and private commit are separate summed process-tree samples at 0.2 s.
RSS can count shared pages more than once. Samples may miss short peaks.
Paging during training was unmeasured. Three or more inner workers were
outside the observed conservative memory budget.

Reversing the same ordered snapshot without fitting preserved exact
key/value content after inverse permutation, dtypes, nulls and label
alignment. It changed Titus V2's group encoding on 685,485 rows and its
fold assignment on 549,449 rows. Shajesh V2's aligned grouped folds were
unchanged. This demonstrates a mechanism by which input order can affect
Titus. Historical ordered inputs for the failed representative comparison
were unavailable. The original multi-model mismatch remains unexplained.
Cumulative preparation now canonicalizes training rows by the unique
business key and preserves the frozen selection order.

[Controlled input hashes, reservations, timings and parity results](evidence/controlled_ordered_pair.json)

### Ordered fresh-load repeat and publication failure

At `2b7f9e4`, the same pinned public `practice_perf` inputs ran in a new
create-only schema, `spbuy_rehearsal_shajesh_20261129082159`. The approved
base identity was verified before copying and after the isolated-view
check. Copying took 94.214 s outside the timed invocation. The loader
committed 19,048 snapshots and 20,000 each of orders and labels, with
zero updates, skips and rejects. Cumulative data retained
`base+practice_perf_n969872_447e327604d7` and the approved reference.

Execution `20261129T082446Z-32d33fad` exited **1** in **561.169 s**.
All eight mandatory models completed; all eight MLflow attempts failed.
The batch remains committed with the recorded post-load state `failed`.

| Stage | Seconds |
| --- | ---: |
| Public download | 1.484 |
| Validation | 0.650 |
| Cleaning | 1.198 |
| Join | 0.576 |
| Transactional load | 29.242 |
| Cumulative read | 122.372 |
| Training | 228.773 |
| Shared logging (failed) | 171.007 |

Training took 44.647 s less than the earlier fresh run. The 215.062 s
runner used two outer workers, seven native threads per slot and two
one-thread children for Titus V2. Request preparation was 11.417 s.
Titus V2 took 165.608 s. Input release before dispatch and canonical
ordering were both enabled, so the full-run timing difference does not
isolate either change. The 0.5 s sampler observed 3.28 GiB summed tree
RSS, 7.57 GiB summed private commit, 4.89 GiB minimum available RAM and
eight processes.

All eight local artifacts matched the successful fresh run byte for byte.
Aggregate metrics, exact confusion counts, thresholds and six synthetic
probe decisions were equal for each model. Each local artifact reloaded
and preserved its threshold rule. Historical ordered data for the earlier
failed parity comparison are still unavailable.

Each failed logging call took 21.051–23.373 s and yielded no verified run
ID. One bounded read-only `/health` probe returned `URLError` after 8.034 s.
Remote run existence and the exact failing SDK operation remain unconfirmed.
The receipt preserves the eight exact logging identities. Recover against
the fitted source revision `2b7f9e4` after restored access. Reconcile each
identity before retrying publication and only record successful post-load
recovery after all eight remote verifications. The existing one-off
publisher for the older staggered run is pinned to that run and schema.

Failed ETL logging now retains timings for completed phases and elapsed
time that could not be assigned to a completed phase. The new timing
field keeps the same sanitized failure code. No failures were retried
for profiling and no timeout duration counts toward a successful repeat.
The 727.834 s successful receipt remains in the history. A successful
repeat, actual timing optimisation and the team contingency remain open.

[Invocation, eight local fits, logging identities and failed health receipt](evidence/fresh_ordered_rehearsal.json)

### Local MLflow profile and outage containment

Using the same eight saved real cumulative artifacts from `2b7f9e4`, two
separate localhost servers ran MLflow 3.18.0 with isolated SQLite and local
artifact storage. Each copy published eight separate runs and verified every
linked model, original SHA-256, retry identity and independent Python reload.
SQLite confirmed eight distinct logging keys per experiment and exactly
equal parameters and metrics across passes. No fitting or selection scoring
ran. Only the two locally started server processes and their children were
stopped.

| Aggregate over eight tasks | Previous logger | Batched metadata |
| --- | ---: | ---: |
| Run-parameter and metric requests | 0.466 s | 0.199 s |
| SDK model packaging, creation and upload | 14.202 s | 12.245 s |
| Linked model download and loading | 5.355 s | 4.861 s |
| Fresh-process load including interpreter startup | 31.990 s | 33.659 s |
| Total with per-task verification and retry | 63.662 s | 62.997 s |

One explicit synchronous batch per run replaces separate parameter, metric
and timing requests. Local save-only packaging took 2.961 s across eight
artifacts. Both variants already use pinned dependencies and no input example,
so inferred dependencies and example/signature processing were not enabled.
Staging the bundled source cost 0.335–0.394 s across eight tasks. These
observations do not justify additional source caching or concurrent
publication through mutable fluent state. They also cannot decompose the
historical 320.429 s shared-service stage or predict AWS latency.

When the local server was stopped, a failed lookup plus a separate bounded
transport check produced one failure and seven pending tasks in 4.254 s.
Every unresolved task retained its exact logging identity. Ordinary task
errors still allow the other tasks to publish. A failed or deleted remote
run blocks automatic duplication and requires explicit reconciliation.
Publication still runs in the parent and remains serial.

[Local profile, artifact checks and failure evidence](evidence/offline_tracking_profile.json)

### Recover the ordered rehearsal from saved fits

The ordered recovery planner verified all eight original keys offline using
the fitted revision `2b7f9e47e5963296a15ef18f787d29b781953615`. Its original
working copy used LF for `src/etl/retrain.py` even though a new Windows
checkout uses CRLF. Exact bundle bytes are part of each logging key. The
planner rejects the checkout before publication if any key differs.

From the repository root, use the detached fitted worktree. In the example,
the ETL candidate worktree is its sibling named `etl`.

```powershell
git worktree add --detach .worktrees/saved-recovery-2b7f9e4 2b7f9e47e5963296a15ef18f787d29b781953615
Set-Location .worktrees/saved-recovery-2b7f9e4
python -c "from pathlib import Path;p=Path('src/etl/retrain.py');p.write_bytes(p.read_bytes().replace(bytes([13,10]),bytes([10])))"
$runner = "import runpy; runpy.run_path('../etl/scripts/publish_saved_cumulative.py', run_name='__main__')"
$receipt = '../etl/docs/evidence/fresh_ordered_rehearsal.json'
$execution = '../etl/artifacts/etl/fresh-ordered-20261129/20261129T082446Z-32d33fad'
python -c $runner $execution --ordered --evidence $receipt --plan-only
```

After the owner restores MLflow, verify health and version once. Configure
the existing private RDS settings in the fitted terminal for the optional
recovery update and run one publisher for this execution:

```powershell
python -c $runner $execution --ordered --evidence $receipt --record-recovery
```

The command checks all remote identities, refuses ambiguous or incomplete
history, and publishes or verifies only the saved results. It verifies the
eight linked models and original artifacts, including fresh-process reload.
Only then may it record recovery for the exact failed execution in
`spbuy_rehearsal_shajesh_20261129082159`. The live command remains unrun.
No database load or fitting is involved. The successful 727.834 s run
remains separate evidence.

### Requirements and schedule replay review

PBI-39 (#52) measures the complete command through verified artifacts.
PBI-33b (#46) adds a team-agreed contingency from repeatable practice runs
before sign-off. PBI-34 (#47) requires every manifest task to train on
eligible cumulative data after the database commits. PBI-18 (#18) freezes
the reference membership and governs grouped training-fold preprocessing,
threshold selection and validation reuse. It does not prescribe a new
hyperparameter search on every batch. The current approved entrypoints do
grouped fold work that supplies their thresholds and tuning decisions, so
skipping those fits would change current model behaviour and needs review.

Consider a separately versioned, opt-in owner trial of fixed approved
hyperparameters with training-fold preprocessing and grouped OOF threshold
selection retained. Compare it to the existing automatic retrain on the
same eligible rows and frozen memberships. Require exact identity and fold
checks, parity or documented validation impact, and a measured time
difference before team approval. Retain the existing recipe for graded
selection and keep final-test data sealed. No recipe or rules changed here.

At #392 head `02f8cb5`, four local replay tests passed. The reconstructed
successful-receipt baseline is 693.9 s versus the measured 727.834 s. The
45 s read, 60 s Titus fit, and larger parallel schedule estimate is 253.7 s.
The failed receipt currently produces a misleading 533.4 s reconstruction
by treating failed logging durations as successful work. Changes were
requested. Before attempting overlap, require explicit per-run logging
ownership and budget concurrent models plus their internal workers against
the measured host resources.

### Titus V2 with three reserved fold workers

[Titus's recorded decision](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/230#issuecomment-7255798025)
keeps the model recipe and final serial ensemble fit fixed. Its 83 s and
72 s standalone observations used base data and three or five children
respectively. The comparison below used 685,486 cumulative training rows
and 142,034 frozen selection rows from the same ordered snapshot as the
earlier admitted two-child run. Both runs executed the mandatory Titus V2
and Shajesh V2 entrypoints and included the full contract's selection
evaluation. No extra selection scoring or sealed final-test access was
used for parity. Only the existing six synthetic probes were predicted
after loading the saved artifacts.

| Measurement | Two admitted children | Three admitted children |
| --- | ---: | ---: |
| Titus V2 full contract, including CV and final fit | 121.136 s | 98.904 s |
| Shajesh V2 full contract | 47.056 s | 49.033 s |
| Two-task runner wall time | 124.217 s | 102.072 s |

The two outer slots used a seven-thread cap on 28 available logical CPUs.
Titus reserved four native threads in its slot, one for the parent and
one per child. Both tasks started after about 2.14 s and overlapped for
49.066 s. Snapshot serialization took 0.614 s. The memory check observed
9.246 GiB available at dispatch. Admission allocated 4 GiB for the two
outer slots, 3 GiB for the children and 2 GiB for host headroom. The
sampled process tree peaked at 3.252 GiB summed RSS and 8.176 GiB summed
private commit, with 6.575 GiB minimum host available memory. Availability
was sampled every 0.2 s, so shorter peaks may be missed. Five children
would require 11 GiB at admission under the same policy. The scheduler
would only grant three, so the five-child fit was skipped.

Both tasks kept byte-identical fitted hashes, exact confusion counts,
identical thresholds and identical six-probe scores and decisions. Each
artifact reloaded and its predictions obeyed its saved threshold. The
established tolerance was 1e-9. This comparison does not establish
per-row selection prediction parity.

The manifest now requests three children while retaining the existing
admission and serial fallback. The change is configuration-only. The
22.144 s pair improvement does not justify another full rehearsal on
its own. In the previous successful full run, publication and artifact
readback alone took 320.429 s, already beyond the entire 180 s budget.
The cumulative read also took 91.000 s. Neither the saved-result recovery
nor this two-task run measures the full boundary. #227, #230 and #240
retain their timing gaps.

[Trial inputs, schedules, resource samples and parity](evidence/titus_three_worker_profile_20261129.json)

### Ordered publication versus existing-run readback

The [saved-result recovery receipt](evidence/ordered_saved_recovery_20261129.json) recorded
eight missing publications on the original fitted revision. Its per-model durations sum to
379.277 s. Measured subphases include tracking setup and identity lookup (4.500 s), parameter
and metric writes (6.557 s), original and evaluation upload (37.678 s), SDK model packaging,
creation and upload (183.974 s), logged-model lookup (2.139 s), linked-model download and
load (55.371 s), and the first original download and hash (33.744 s and 0.050 s).
The original reconciliation and second download plus fresh-process reload were not
separately timed in that receipt.

The [read-only follow-up](evidence/ordered_publication_readback_20261129.json) verified the
same eight run IDs in 83.534 s. It measured identity reconciliation
(2.209 s), metadata readback (2.184 s),
model lookup (2.130 s), linked-model download and load
(43.761 s), original download and hash
(17.254 s and 0.050 s), and fresh-process
reload (15.131 s). Experiment lookup is also recorded. The
read-only pass used the same downloaded original for hashing and fresh-process reload,
avoiding a second transfer within that pass. All eight checks succeeded without retry,
publication or database writes. This measures a different workload and establishes no
publication speedup or full-ETL timing. The existing guarded post-load state remains done.

### Local publication and recovery readback check

On 29 November 2026, MLflow 3.18.0 ran on localhost with a new SQLite store
and a local artifact directory. Two fresh development publications reused
one saved cumulative `shajesh-v2` fit from `2b7f9e4`, with no fitting or scoring.
Both verified run metadata, original SHA-256 and fresh-process threshold,
and downloaded and loaded the linked MLflow model. Times are in seconds.

| Phase | Separate original readbacks (first) | Shared original readback (second) |
| --- | ---: | ---: |
| Source staging | 0.030 | 0.030 |
| Local SDK package save, including its environment files | 2.593 | 0.038 |
| Remaining SDK work, including remote creation, upload and bookkeeping | 0.692 | 0.710 |
| Original and evaluation upload | 0.091 | 0.062 |
| Initial original download and hash | 0.110 | 0.078 |
| Additional download, hash and fresh-process reload | 2.095 | — |
| Fresh-process reload from already-hashed file | — | 2.134 |
| Run metadata and linked-model lookup | 0.020 | 0.020 |
| Linked-model download and load | 0.346 | 0.344 |
| Publication through verification | 7.379 | 3.539 |

The first call paid cold SDK/import costs. The pair proves one fewer original
transfer in compatible saved-result recovery; it cannot quantify a production
speedup. Historical recovery retains its original source logger and separate
readback. Production ETL gains timing attribution here. It still publishes
serially and retains both artifacts and their verification.

No new full run was timed. The successful 727.834 s invocation took 273.420 s
in training alone, and the later attempt took 228.773 s in training alone.
Even zero publication time, or perfect overlap of publication with training,
would leave those measured workloads over 180 s. A production concurrency
change needs representative phase measurements and a host with measured
headroom during mandatory training. Repeatability and contingency remain open.

### Completion-driven publication rehearsal

The ETL runner publishes a task only after the full fit and its artifact
validation finish and the parent writes the task receipt. Up to two spawned
publishers can consume saved results while the other fits run. Each publisher
uses one native thread. The runner deducts publisher CPU and RAM allowances
before assigning training resources. The parent retains manifest order, reuses
the logger's exact-identity checks and waits for required remote verification
before marking post-load done. `--publisher-workers 0` uses the serial logger.
An unavailable capacity estimate or an incompatible training thread override
can yield a lower admitted count or serial fallback.

The offline smoke test posted the same two saved cumulative fits (Elan V1 and
Shajesh V2, fitted at `2b7f9e4`) to separate fresh localhost benchmark
identities. Both verified their original hashes and linked-model loading.
Serial publication took 11.774 s and two spawned publishers took 9.436 s.
The parallel retry took 4.599 s and both logging identities resolved to the
same two run IDs. Retry was existing-run verification. Serial ran first, so
startup differences also affect this single comparison. No fitting or scoring
was part of that smoke test.

Reproduce the fresh rehearsal from the branch with the repository-pinned
ETL, tracking and compressed-read dependencies. Use the private tracking
configuration, approved frozen reference folder, and a verified fresh isolated
schema that contains only the historical base. The existing rehearsal schema
remains populated and is evidence. Select a newly verified fresh schema for
a repeatability run.

```powershell
$env:RDS_DB = '<verified-fresh-isolated-schema>'
$env:SPBUY_MODEL_WORKERS = '2'
$env:SPBUY_MODEL_NATIVE_THREADS = '7'
$publicBatch = 'https://raw.githubusercontent.com/onlyronnie/spbuy-practice-batches/59109f0ee81f4d9b531797857164827598bcd1fd'
python -m src.etl.main --batch-id practice_perf --publisher-workers 2 `
  --manifest config/model_tasks.yaml --evaluation-config config/model_evaluation.json `
  --reference-dir '<approved-frozen-reference-directory>' --practice-schema $env:RDS_DB `
  --rds-read-profile compressed --output-root artifacts/etl/fresh-overlap-rehearsal `
  --customers-url "$publicBatch/customers_practice_perf.csv" `
  --orders-url "$publicBatch/orders_practice_perf.csv" `
  --labels-url "$publicBatch/labels_practice_perf.csv"
```

The first fresh run at `ccc1c37`, execution
`20261129T134418Z-dab6997a`, took **468.238 s** from command launch through
the final receipt (exit **1**). It committed 19,048 snapshots and 20,000
orders and labels each in `spbuy_rehearsal_shajesh_20261129134115`, with zero
skips, rejects or updates. The cumulative fingerprint matched
`base+practice_perf_n969872_447e327604d7`. All eight mandatory fits completed.
Titus V2 used three one-thread fold workers and took 139.985 s including its
final fit. The parent admitted two one-thread publishers alongside the two
training slots of seven threads each.

| Stage | Seconds |
| --- | ---: |
| Public download, validation, cleaning and join | 5.081 |
| Transactional load | 28.311 |
| Compressed cumulative read and validation | 117.873 |
| Partition and training stage | 238.913 |
| Runner within training | 220.606 |
| Publication after training finished | 71.643 |

At least one publisher was active during 168.814 s of the training stage,
and both were active together for 57.786 s across the invocation. At least
one publisher was active for 240.459 s overall. These intervals overlap
other stages. The final fit ended at pipeline time 391.164 s. Shajesh V2
publication and verification took 72.296 s, with 20.739 s for the original
and evaluation upload and 36.965 s in SDK work outside the 0.034 s local
SDK package save. This SDK interval includes remote creation, upload and
bookkeeping.

The 0.5 s sampler observed 3.91 GiB summed process-tree RSS, 8.11 GiB
summed private commit, 6.88 GiB minimum host available RAM and at most
12 processes. RSS can double-count shared pages and the sampler can miss
short spikes. The host had 28 logical CPUs and 31.71 GiB total RAM.

Seven original artifacts and linked-model loads verified in the timed
invocation. Titus V1 reached linked-model readback before failing. Post-load
was recorded as failed and the data stayed committed. A separate read-only
verification took 8.958 s and found one active finished run
`1108d7726e2f4bf0b892a64c68bd1a74` under the same logging identity.
Its original hash, remote metadata, linkage and linked-model load all passed.
That read made no new run and did not update the failed batch state. The cause
of the first readback failure was not reproduced.

[Aggregate fresh-run, overlap and reconciliation receipt](evidence/completion_driven_rehearsal.json)

For the next representative measurement, use an **existing authorized
runner in the RDS and MLflow region (us-east-1)** with network access to both
services and to the pinned public practice URLs. Start with at least
20 dedicated logical CPUs and 12 GiB available RAM at dispatch, with a
32 GiB host as the initial sizing target. The two training slots use up to
14 native threads and the publishers use two more. The 12 GiB estimate
covers the 11 GiB admission allowances for both training slots, both
publishers, the three Titus children and host headroom. These are
configuration targets from this run, not verified timing on another host.

Use the command above from the same code with the frozen files copied via
the approved private path. Match Python 3.13, the pinned MLflow 3.18.0
client and native MySQL Connector 26.10.0 (including its C extension).
Create a fresh isolated base by the existing reviewed procedure only if
there is no verified fresh schema. Keep the same sampler and capture the
RDS server query and client transfer phases separately if the service owner
can provide them. Placement tests the 117.873 s cumulative-read interval
and the artifact transfers on Shajesh V2's 72.296 s publication path.
Its benefit cannot be inferred from those inclusive intervals. Even a
zero-cost read and zero post-training publication would leave this run's
238.913 s training stage above budget. The venue also needs faster
mandatory fitting on the same workload. Record a successful full
measurement before doing repeatability runs or agreeing a contingency.

### Three-worker request, early forest and native cumulative read

At `959cfc0`, the existing runner dispatches Titus V2 and Shajesh V2
before the remaining fits. Manifest report order is unchanged. Reuse the
fresh command above with `SPBUY_MODEL_WORKERS=3`, the same seven-thread
training cap and two requested publishers. Three outer workers with
three Titus children and two publishers require at least 13 GiB available
at dispatch under the existing estimates. The caller can admit two training
slots when this check fails. Titus still requests three inner fold workers.

The production compressed read uses the same `labelled_orders` projection
and takes native buffered rows directly into pandas. It avoids wrapping
each row and hashes before applying canonical key order to the hashes.
This removes a full sorted copy of the business-column frame.

On the already loaded isolated schema, a read-only execution plan completed
the view's nested loops in 15.133 s on the server with an observed first
row at 0.664 ms. The native driver's buffered execution includes server
work and transfer. It does not expose their exact split. The attempted
labels-first join hit MySQL's 60 s statement limit. The supported view
also hit that limit during one diagnostic read, so the timeout does not
establish a faster join plan. No view, schema definition or index changed.

| Same read-only snapshot, sequential order | Supported buffered SQLAlchemy | Buffered native tuples |
| --- | ---: | ---: |
| Execute and receive | 23.041 s | 21.027 s |
| Client fetch | 0.135 s | 0.010 s |
| Construct frame | 5.156 s | 1.152 s |
| Validate | 0.186 s | 0.216 s |
| Normalize labels | <0.001 s | <0.001 s |
| Fingerprint | 2.109 s (legacy) | 1.652 s (hash first) |

Connection took 1.472 s once. The measured legacy total was 30.627 s.
The native trial took 24.217 s while still calculating the legacy fingerprint
for comparison. Substituting its separately measured hash-first phase
gives 24.056 s, an estimate for that same read. The second fetch benefited
from possible cache or network variation. The tuple construction phase
provides the more direct evidence for the client change. Exact sorted
keys, values, dtypes and nulls matched across all 969,872 rows. The same
fingerprint and frozen split produced 685,486 training and 142,034 selection
rows, with 284,386 excluded from fitting.

Execution `20261129T141220Z-5b085e5b` at `371851a` finished in
**386.866 s**, exit **0**, against `spbuy_rehearsal_shajesh_20261129140825`.
It committed `practice_perf`, completed eight mandatory fits, verified all
eight original hashes and linked-model loads in shared MLflow, and recorded
post-load `done`. Baseline copy and verification were outside command time.

| Phase | Earlier overlap attempt | Changed fresh rehearsal |
| --- | ---: | ---: |
| Cumulative read | 117.873 s | 68.643 s |
| Partition and eight fits | 238.913 s | 249.803 s |
| Post-training publication tail | 71.643 s | 27.030 s |
| Command through final receipt | 468.238 s (exit 1) | 386.866 s (exit 0) |

The changed full cumulative read spent 64.949 s in buffered execution and
transfer, 0.234 s acquiring the pooled connection, 0.013 s in tuple fetch,
1.429 s constructing the frame and returning the connection, 0.221 s in
validation and 1.711 s in fingerprinting. The end-to-end timing difference
includes network and service variation and different success outcomes.
The controlled snapshot comparison above provides the local construction
and fingerprint evidence.

The request was three outer workers. Two were admitted because available
memory at dispatch was 13,826,719,744 bytes, about 126 MiB below the
13,958,643,712-byte requirement for three outer workers, three Titus
children, two publishers and host headroom. Both publisher slots and all
three Titus children stayed admitted. Titus V2 took 162.288 s including
its final fit. Titus V2 and the forest started less than 1 ms apart.
The forest's complete 90.776 s publisher interval fell inside training.
At least one publisher was active for 158.612 s during training. The
remaining publication tail was Veron V2 verification. Sampled peak
process-tree RSS was 3.72 GiB and private commit was 7.94 GiB. Minimum
available host RAM was 5.61 GiB, and sampled peak CPU use was 9.45 logical
cores. The half-second sampler can miss short spikes.

Compared with the preceding ordered eight-fit run, all eight confusion
counts sets, fitted identities and six synthetic probe flags matched.
Scores and thresholds on those probes matched exactly. Aggregate metric
differences stayed within the established absolute tolerance of 1e-9.
Each local fitted file matched its own hash. This is aggregate and
synthetic-probe parity.

The 180 s requirement remains open. Before the next changed full run,
reserve at least 13 GiB available at dispatch to measure the requested
three-slot configuration with the same workload. The current critical
path includes 249.803 s of partitioning and fitting and 64.949 s of
buffered execution/transfer before training. Three-slot performance and
the server-versus-transfer split in a slow fresh invocation remain
unmeasured. No repeatability or contingency result was obtained.

[Fresh command, eight task outcomes, verified shared run IDs and parity](evidence/fresh_three_worker_rehearsal.json)

#### Strict three-slot preflight

The read-only preflight at `b9286a9` prepared the same cumulative request
from the already loaded isolated schema. It matched
`base+practice_perf_n969872_447e327604d7`, with 685,486 training rows and
142,034 frozen selection rows. The admission calculation ran while
those prepared frames were held in memory.

The host had 13,105,135,616 bytes available against the unchanged
13,958,643,712-byte requirement, a shortfall of about 814 MiB. The guard
returned two outer slots, two publisher slots and three Titus inner slots.
No fit, publication, database write or fresh rehearsal started. The next
admission test needs at least 13 GiB available after preparation, with
additional headroom for memory variation before dispatch.

After the pre-load resource guard and bounded MLflow gateway-outage fix
(`c7f9747`), a read-only recheck on the same isolated input prepared
685,486 training rows and 142,034 frozen selection rows. It had
12,947,075,072 bytes available against the unchanged 13,958,643,712-byte
requirement, a shortfall of about 965 MiB. Two outer workers, two
publishers and three Titus children were admitted by the calculation.
No fit or fresh command started. The buffered query and transfer
interval was 77.221 s; that interval includes server work. Frame
construction and connection return took 1.478 s, and fingerprinting
took 1.643 s. No separate server/transfer split was measured here.

#### Positional partition preparation check

The separate Titus final-fit experiment is recorded in
[Titus V2 final-fit profile](titus_final_fit_profile.md).

Reused the saved ordered practice TrainingRequest as an offline input.
Concatenating its existing train and selection frames supplies 827,520
approved rows. The 142,352 excluded rows were absent from the saved input.
No database read, final-test reference, fitting or scoring was involved.
Two fresh Windows processes per revision ran in baseline, candidate,
candidate, baseline order. Both versions emitted the same ordered
frame hashes, dtypes and 685,486 / 142,034 row counts.

| Request preparation component | Baseline | Positional selection |
| --- | ---: | ---: |
| Wall time, two observations | 13.663–13.875 s | 10.042–10.377 s |
| Peak private commit, two observations | 1,543.6–1,560.0 MiB | 1,505.4–1,507.1 MiB |
| Private commit with request retained after releasing input | 1,070.7–1,072.1 MiB | 1,063.7–1,065.2 MiB |

The change removes a whole cumulative-frame copy and gathers partitions
after the validated key-only joins. These process memory values are
component observations. The roughly 7 MiB reduction with the request
retained does not bridge the previous 965 MiB admission shortfall.
Available host RAM was 12.22 GiB before preparation. No new live
admission check or full rehearsal ran.

#### Prepared-request preflight on main after the parallel final fit

On 30 November 2026, main `0d0d485` included the merged #402 final-fit
optimization. Private RDS settings loaded, and the documented MLflow endpoint
returned HTTP 200 / OK on one bounded health check. All eight mandatory
entrypoints resolved. The approved train/selection reference and frozen
customer membership hashes passed validation.

A single read-only preflight used the existing isolated
`spbuy_rehearsal_shajesh_20261129140825` schema after checking the connected
schema and local view dependencies. The cumulative fingerprint was
`base+practice_perf_n969872_447e327604d7`. The request held 685,486 training
rows and 142,034 frozen selection rows. Buffered query execution and transfer
took 35.241 s in this read-only check.

The host reported 28 available logical CPUs. With seven native threads per
outer slot, the unchanged policies admitted **two outer workers, two
publishers and one Titus worker (serial)** from the requested **3 / 2 / 3**.
At admission, 10,571,804,672 bytes (9.85 GiB) were available after preparation.
The three-outer-worker configuration needs 13,958,643,712 bytes (13 GiB),
so it was short by 3,386,839,040 bytes (3.15 GiB). The Titus reservation was
limited by memory. This was an admission calculation; no model ran.

Stopped before loading or fitting. No new complete timing was obtained.
The last successful full run remains 386.866 s, with 249.803 s in
partitioning and fitting, 68.643 s in the cumulative read and 27.030 s of
post-training publication. Those stage values predate #402. #227, #230 and
#240 still need a fresh integrated measurement under the intended
admitted budget.


#### Fresh rehearsal with all three outer workers admitted

Execution `20261129T191255Z-a378f228` at `afa0c15` exited 0 in **288.713 s**
from command launch through eight shared MLflow artifact verifications and
post-load `done`. It loaded `practice_perf` into a new verified isolated
baseline. Baseline copy is outside the timed invocation. The cumulative
fingerprint was `base+practice_perf_n969872_447e327604d7`.

Actual admission was 3 outer workers, 2 publishers and 3 Titus inner workers.
At dispatch, 14,588,432,384 bytes were available against the existing
13,958,643,712-byte requirement. Half-second sampling observed peaks of
4.65 GiB summed process-tree RSS and 10.26 GiB private commit. Sampling may
miss short peaks.

| Phase | Seconds |
| --- | ---: |
| Download, validate, clean and join | 3.885 |
| Transactional load | 29.762 |
| Cumulative read | 19.626 |
| Training stage, including partitioning and verification of local results | 125.480 |
| Publication and remote verification after training | 103.987 |

Veron V2 ran for 19.985 s, but publication started only at command-stage
offset 253.367 s, about 0.011 s after the same publisher finished Titus V2.
Its 30.417 s publication included 0.036 s SDK local save, 21.324 s of SDK
model logging outside local save, 1.364 s original download and 4.944 s
linked-model download and load. SDK logging outside local save combines
uploads and remote requests. The receipt does not isolate process startup.
The other publisher spent 89.879 s on the forest, including 20.787 s on
original/evaluation upload and 18.876 s on original download.

This run was 98.153 s faster than the 386.866 s baseline. The simultaneous
reader and training differences prevent attributing the whole change to
one worker or code change. It remains 108.713 s over target before any
contingency. The run does not establish repeatability.

[Command, resource and per-model verification receipt](evidence/fresh_admitted_three_worker_rehearsal.json)

Summed publication work was 346.360 publisher-slot seconds. The model
logging SDK outside local save accounted for 193.325 slot-seconds,
compared with 10.607 s for local SDK saves, 36.698 s for upload of the
originals and evaluation receipts, 33.209 s for original downloads,
and 48.275 s for linked-model downloads and loads. These are sums across
overlapping calls, not end-to-end times.

Veron V2's publisher started 73.569 s after the entire training stage
ended, so the wait after its own fit was at least that long. At the
observed per-call durations and first publisher start, even two slots
kept continuously busy would finish no earlier than stage offset
259.032 s, compared with the observed 283.786 s. This optimistic bound
ignores model readiness and dependency timing. Queue ordering alone
could recover at most 24.755 s under those assumptions. The next
measurement should split the SDK phase into logged-model creation and
linkage requests, artifact upload, and SDK finalization before changing
either artifact representation or the two-publisher dispatch policy.
