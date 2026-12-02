# Proposed fraud-model evaluation protocol

Owner: Shajesh. Tasks #155, #156 and #157; parent #18.
Status: TEAM-ACCEPTED for base-evaluation-v1, recorded 25 November 2026.
Elan and Veron directly confirmed on GitHub; Shajesh reports Titus confirmed in
person and instructs proceeding. Titus's record remains a reported verbal decision.
Veron independently reproduced the references at 5dd8fa4. Code review/merge stays separate.

## Accepted prediction objective and split

Predict at order review, after placement and before fulfilment, using the
PBI-06 five-input allowlist. Target is is_fraud=1. Do not use refunds or
unverified customer histories as predictors. Customer IDs are grouping
metadata only and are never model inputs.

The base contains 154,284 repeated customer groups in joined orders. A random
order split could put one customer on both sides. Accepted default: group by
(country_code, customer_id), allocate about 70%/15%/15% of customer groups to
training/selection validation/final test using a versioned SHA-256 bucket with
seed 42. Each order follows its customer's group. Ratios are not exact order
ratios and groups are not stratified; check training/validation class support.
No data-dependent seed searching is allowed to improve candidate scores.

This estimates performance on unseen customers sampled from the historical
population. It does NOT establish future-calendar performance. The team accepted this unseen-customer objective in the decision register below. A future chronological alternative requires a new reviewed version; do not silently change split strategy.
The algorithm uses canonical JSON of algorithm version, seed and composite
customer identity; integer bucket boundaries and sorted string order IDs make
it reproducible across row ordering. Exact source hashes and file hashes are
in the generated manifest. Source datasets must not change during preparation.

```powershell
python -m scripts.prepare_evaluation_references --data-dir <base-dir> --output-dir data/processed/evaluation_proposal_v2
python -m unittest discover -s tests -p test_evaluation_splits.py -v
```

Generated files contain exact composite order/customer IDs and membership,
not predictive values or fraud labels. They are ignored local artifacts;
share approved reference files only through the team's agreed private storage.
The committed aggregate evidence records hashes so teammates can reproduce and
compare. Existing directories are rejected to avoid silently replacing a
reviewed reference. This command only reproduces membership. Acceptance is recorded separately in the decision register; the accepted membership hash below must match.

## Freeze and holdout rules

Canonical reference IDs are base_train_v1, base_selection_val_v1 and
base_final_test_v1 in the membership column and manifest. Candidate filenames
are candidate_<reference_id>.csv; the candidate_ prefix is not part of the
training contract reference ID. After all four approvals reference the exact
manifest hash, record approval links and finalize the status/storage location
without changing reference IDs or membership.
Keep a training reference too. Freeze order IDs, source hashes and algorithm
version before V1. Only a new reviewed version may replace these references.
Do not refit on either holdout, examine final-test errors or use final scores
to select models, features, thresholds or seeds. This preparation reports
partition sizes only for final test; it computes no final-test class metrics.

For new batches, exclude frozen holdout order IDs AND all their customer groups
from training. Customers absent from the frozen base membership go to training;
never apply the original split hash to first-seen customers. The label-free frozen
customer export includes all three base groups and is hash-checked at runtime.
Reject duplicate/conflicting order identities before fitting.
Customer-group exclusion prevents later orders of held-out customers leaking
into training. Record cumulative data version, batch provenance and exclusion
counts on every run. Do not resplit previously frozen examples.

## Metrics, numeric floor and thresholds

Accepted starting policy: maximise fraud precision among candidates whose
validation fraud recall is at least **0.60**. This is a team-accepted starting trade-off (catch at least 60 of every 100 fraud
orders), not a guarantee of analyst capacity. Elan supplied five customer-grouped
folds inside training only; selection and final test were unused. Reported best
precision / flagged order fraction: recall 0.50 -> 0.332 / 16.5%; 0.60 -> 0.292 /
22.5%; 0.70 -> 0.245 / 31.4%; 0.80 -> 0.202 / 43.5%. Raising 0.60 to 0.70 added
58,856 flags for 7,306 extra fraud caught (about eight reviews per extra fraud).
This is attributed teammate evidence, not an independent rerun. The full script/
per-model confusion tables have been requested. No actual daily analyst capacity
was established; if measured capacity is incompatible, hold a documented policy
review rather than silently lower recall. Never use final-test results for this.

For every eligible candidate report precision, recall, F1, confusion matrix
with labels [0,1] (TN/FP/FN/TP), false-alarm count, fraud/total support, threshold,
training/validation version, model/run identity and elapsed time. Zero predicted
frauds gives precision zero; an evaluation set with no fraud is not suitable
for recall-based ranking and must trigger review rather than a silent zero.
Select ties by higher recall, then fewer false alarms, then stable candidate ID.
No candidate meeting the floor means NO automatic champion promotion; record a
team-approved exception or improve candidates. Never lower the floor silently.

Tune hyperparameters and thresholds in training folds or selection validation
only. Keep imputation, encoding, scaling, feature selection and any resampling
inside each training-fold Pipeline. Never resample either holdout. Use group-aware
folds for this grouped policy. Verify each fitting/evaluation fold contains both
classes; reduce folds with approval or stop with a clear error when fraud groups
are too few. Use handle_unknown='ignore' for categorical encoding, train-fitted
imputation and explicit missing/invalid numeric policies from PBI-06.

## Repeated selection and refresh triggers

Record each comparison round (time, batch/data version, candidates, threshold,
validation version, number of prior uses, decision and approval links).
A use means a champion-selection comparison round, not each automatic retrain,
logging retry or infrastructure test. Retraining never increments this record.
Before each round, check these accepted review triggers: fifth use of one selection
reference; absolute fraud-rate change above 5 percentage points between current
eligible data and the reference; unseen categorical values above 5% of a new
batch; or a schema/target/prediction-point change. These are accepted review triggers, not universal statistical thresholds or automatic permission to replace validation data.

If triggered or the actual round history is unknown, pause champion promotion.
Automatic retraining and MLflow logging may continue on approved frozen partitions,
with the unresolved promotion gate recorded. Missing/invalid membership or invalid
training inputs still stop fitting. No retraining run grants promotion permission.
If triggered, pause automatic selection. Approve a fresh labelled validation
subset/version, exclude its IDs/customer groups from that round's fitting,
report its metrics separately and retain prior benchmark history. Check that
all compared models can be evaluated fairly on the new reference; retrain from
permitted training data when required. Never refresh by opening the final test.

## Final assessment release

After reviewing all four students' V2 candidates, lock the top two and champion
using selection-validation results. Record the selection commit, model name,
version, run ID and actual team approval. Only then release the sealed final
test ONCE for independent assessment. Log results and the release record. Do
not change the selected champion based on those final results; any future
experiment needs a new independently governed evaluation plan.

## Decision register

Accepted membership SHA-256: 4192f291d2d213034078a2bdc21af816647a039bec1fb1d4b1099668ba52c879.
Exact IDs/file hashes are in evaluation_reference_manifest.json and the private
reference files generated under data/processed/evaluation_proposal_v2.
Acceptance does not change membership, seed, source hashes or reference IDs.

| Student | Evidence type | Record |
| --- | --- | --- |
| Elan | Direct dated GitHub confirmation and training-fold table | [25 Nov confirmation](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/350#issuecomment-7149829623) |
| Shajesh | Own instruction to proceed; recorded on GitHub | [Decision record](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/157#issuecomment-7153037202) |
| Veron | Direct dated GitHub confirmation and independent reference reproduction at 5dd8fa4 | [25 Nov confirmation](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/350#issuecomment-7160352997) |
| Titus | In-person confirmation reported by Shajesh; not a self-authored GitHub post | [Report](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/157#issuecomment-7153037202) |

The team accepts the customer-group objective, exact reference membership,
precision-under-recall rule with floor 0.60, review triggers and final release
once after champion selection. Actual operational capacity remains unmeasured.
The records above preserve how approval was obtained. No independent command
execution, written approval, attendance or lecturer confirmation is fabricated.

## Retraining clarification and reproducible metadata (25 November)

Veron requested these clarifications in his linked confirmation; dependent #361
implements them for review. The accepted base split, seed, floor and exact hashes
are unchanged. The optional --evaluation-config argument reproduces and verifies
approved membership; it never approves a new split. A new private
frozen_base_customers_v1.csv contains only country/customer IDs and split, no
labels or features. Its hash is separate from the unchanged three reference files.
Do not commit these private identifiers or claim that metadata status makes a
byte-for-byte identical historical manifest. An RDS membership table is a proposed
future transport; this change creates no table.

Log both the fixed reference_dataset_version (the config base-CSV hash) and the
training dataset_version (for example the PBI-32 cumulative version). They identify
different inputs and must not overwrite each other.
