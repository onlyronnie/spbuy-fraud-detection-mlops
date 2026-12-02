# Evaluation preparation evidence

Prepared on 24 November 2026 for #155/#156; base commit 7422946.
This is a proposal for review, not an approved split freeze or recall floor.

## Actual execution

- Five split tests passed: disjoint customer groups, full unique order coverage,
  input-order/label invariance, stable later-order membership, invalid IDs,
  tiny populations and cross-country identity handling.
- Full offline suite: 78 tests passed in 4.505 s. Three live RDS tests were
  explicitly excluded. No database or AWS calls were made.
- An initial full-suite run failed in the existing .env-ignore test because
  the execution environment supplied GIT_CONFIG_COUNT without its matching value.
  The rerun removed only GIT_CONFIG_COUNT/GIT_CONFIG_KEY_*/GIT_CONFIG_VALUE_* from
  the test process environment. No repository test or Git configuration was weakened.
- Candidate generation completed on the actual base source files, checking all
  three source hashes before/after. Aggregate identity and partition/file hashes
  are in evaluation_reference_manifest.json. No final-test predictions, class
  diagnostics or performance metrics were computed.

## Candidate counts

949,872 orders across 622,097 customer groups:
665,486 training orders / 435,444 customers;
142,034 selection-validation orders / 93,224 customers;
142,352 final-test orders / 93,429 customers.
Training: 73,056 fraud / 592,430 nonfraud.
Selection validation: 15,797 fraud / 126,237 nonfraud.
The proposal assigns customer groups, so exact order percentages differ from
70/15/15. Each order/customer group has exactly one partition; no groups overlap.
Partitioning is based only on composite customer identity, not label or outcome.

Exact-ID references are ignored artifacts under data/processed/evaluation_proposal_v1.
Teammates should regenerate from the documented source hashes and compare the
manifest hash. Do not publish row-level IDs to the PR discussion.

## Runtime

Python 3.13.3; pandas 3.1.1; NumPy 2.5.5;
scikit-learn 1.9.1. The script names the algorithm version and
uses canonical SHA-256 membership so row ordering cannot change the reference.

## Acceptance gaps

- #155: all-four approval of the grouping objective and exact manifest, followed
  by accepted reference freeze/names and PBI-06 review acceptance.
- #156: numeric recall floor remains a proposal; actual validation trade-off
  evidence and analyst-capacity/team agreement remain outstanding.
- #157: actual four-person approvals, recorded against the exact protocol.
No student V1, model selection, runtime claim or human confirmation is fabricated.

## Review follow-up on 24 November 2026

Canonical membership/reference IDs now match the training contract:
base_train_v1, base_selection_val_v1 and base_final_test_v1. Candidate filenames
are candidate_<reference_id>.csv. The duplicated empty-frame condition is removed.
Six focused split tests and the updated 79-test offline suite passed; three
live RDS cases were excluded. Candidate generation was rerun to a new ignored
output directory, evaluation_proposal_v2. Every one of the 949,872 exact order/
customer memberships was compared with the first proposal and is unchanged.
Only reference-ID text and the resulting file/reference hashes changed.
The updated reference SHA-256 is 4192f291d2d213034078a2bdc21af816647a039bec1fb1d4b1099668ba52c879.
The committed manifest supersedes the old hashes for review; no approved
reference was overwritten. The 0.60 floor remains proposed pending selection
trade-off evidence and actual team confirmation; no new model or final-test
metrics were computed.

## Team decision recorded 25 November 2026

Shajesh instructed proceeding and reported Veron/Titus confirmed in person.
The decision register distinguishes these reports from Elan's own GitHub
confirmation. config/model_evaluation.json records the accepted source hashes,
reference hash, seed, floor and evidence pointers. No reference membership,
source data or final-test release changed. Elan's five-fold training-only recall
trade-off table is attributed and linked; its full script is not claimed to
have been independently reproduced. Actual analyst capacity remains unmeasured.
The earlier proposed status in this dated history is superseded by this decision.

## Veron confirmation and membership transport (25 November follow-up)

Veron directly confirmed at #350 comment 7160352997 and independently reproduced
the frozen hashes. His config/register evidence now links that comment. Titus
remains recorded as verbal confirmation reported by Shajesh.

The updated generator reproduced all 949,872 exact memberships, all source hashes
and all three reference file hashes unchanged. Seven focused tests pass. The
separate private label-free customer membership export contains 622,097 groups;
SHA-256 21386d9edce20e36e038dc8be54644afea0cce00371e5326ed0c30f727598e58.
This is transport metadata for frozen exclusions, not a new split or approval.
Final-test class counts and model errors were not inspected.
