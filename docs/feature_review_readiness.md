# PBI-06 acceptance and review evidence

Evidence checked on 24 November 2026. This is the current acceptance index;
earlier issue comments remain the historical record. No lecturer approval,
model-performance improvement or independent rerun of RDS is claimed.

## Acceptance matrix

| Parent criterion | Task | Evidence | Remaining action |
| --- | --- | --- | --- |
| Confirm prediction point before training | #128 | Shajesh confirmed review after placement and before fulfilment on 21 November; `features.md` | Teammate accepts the documented historical-order assumption |
| Two justified engineered features | #129 | `log_order_value`, `order_value_per_item`; formulas, boundaries and EDA rationale in `features.md`; approved merged PR #329 | Complete; model usefulness will be evaluated during model work |
| Exclude target, refunds and unverified histories | #128 | Explicit five-column allowlist, exclusion tests and reproducible timing audit | Review latest audit changes |
| Distinguish snapshot provenance from prediction-time validity | #128 | `feature_timing_measurements.md` separates measured facts, date precision and unconfirmed counter semantics | No excluded predictor needs enabling; retain limitations |
| Preserve business values; train-only preprocessing; base/new parity | #130 | Joined-base/practice verification, held-out preprocessing checks and owner-reproduced RDS readback linked below | Final review and merge of the checker changes |

Prediction point: after order placement and before fulfilment. Retained order
fields are interpreted as placed-order details under Appendix A1. Historical
revision logs are unavailable; their review-time interpretation is an explicit
assumption, not data-owner confirmation. Unverified customer snapshots, labels,
refund outcomes and IDs are excluded from model inputs. Their business values
remain available for analysis and storage.

## Reproducible evidence

- [Approved merged PR #329](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/329)
  implements the two numeric features and three raw categorical inputs.
- [Base/practice and preprocessing results](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/130#issuecomment-7074641712):
  949,872 joined base orders; six usable synthetic practice batches; expected
  rejection of the missing-column fixture; source hashes unchanged; 56 tests.
  Training-only preprocessing used 759,897 training and 189,975 held-out rows.
  This demonstration split is not an approved model-evaluation split.
- [Elan1508's RDS reproduction](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/333#pullrequestreview-6033393245):
  base batch exported from `spbuy.labelled_orders`, loaded status, 24 November
  2026 03:46 UTC; `readback_verified=true`, 949,872 rows and 17 business columns
  matched. Join reconciliation: 15/444/14 orphan counts and 104,422 fraud.
  These are owner-reproduced results, not a new database run by this author.
- [Timing-audit review](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/333#pullrequestreview-6011431664)
  reproduces the measurements and requests the summary and explicit hash errors.
  The current follow-up implements both; commits follow `type: description #issue`.

The checker establishes identified-batch joined-view parity. It does not prove
full-loader idempotence, authenticity of an arbitrary CSV or future model quality.
No row-level exports, credentials or model artifacts should be committed.

## Training integration boundary

[Task #164](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/164) explicitly
depends on PBI-06, PBI-18 and PBI-33a. Requiring that later training task before
accepting PBI-06 creates a circular dependency. PBI-06 demonstrates the fit/transform
boundary using real joined rows and tests that held-out values do not enter fitted
statistics or vocabularies. Actual student-model wiring and approved model splits
remain requirements of #164 and its training contract; no such run is claimed here.
The team should confirm this scope interpretation during final review. No ticket
acceptance criterion has been removed or rewritten to force completion.

## Commands

From the repository root, in an environment with the project dependencies:

```powershell
python -m unittest discover -s tests -v
python -m scripts.audit_feature_timing --data-dir <base-csv-directory>
python -m scripts.verify_feature_inputs --data-dir tests/fixtures/batches --suffix practice_dirty
python -m scripts.verify_feature_inputs --data-dir <base-csv-directory> --suffix base --readback <complete-view-export.csv> --batch-id base
git diff --check
```

Only the last command with an authentic, complete, identified-batch readback
can establish readback parity. The practice command deliberately reports
`readback_verified=false`. The audit validates source hashes before and after
measurement, including under `python -O`. Source mismatch errors name the file.

## Delivery status

At inspection, #128 and #130 were closed while PR #333 was still a draft with
comment-only reviews. #129 has approved, merged implementation. Restore #128
and #130 to open review work until the follow-up is accepted and merged, consistent
with their existing workflow. Keep parent #6 open. Request final teammate review
of the new head; do not manufacture approval or backdate status transitions.
Project-field updates are separate from issue state and must be verified independently.

## Checklist for this and subsequent tasks

- Start from the actual task, owner, acceptance criteria and dependencies.
- Use a scoped branch; commit `type: concrete change #task`, following team practice.
  Do not rewrite existing published commits merely to change their punctuation.
- Link requirements to files, exact commands, actual results and limitations.
- Keep a concise current PR description; preserve dated discussion history.
- Distinguish self-checks, teammate comments, approval and merge.
- Move To Do to In Progress when work starts, Ready for Review when evidence is
  submitted, and Complete after the task's agreed review/merge/verification conditions.
- Resolve feedback on the current head, request a real reviewer, then merge through
  the team's agreed process. Do not claim model, demo or cloud results from unit tests.
- Prepare to explain the feature decisions and evidence in the interview.
