# Interview rehearsal checklist

Owner Shajesh; #242, parent #52. Prepared 25 November 2026.
The completed practice and restart evidence is linked below. Use the
check boxes to track the next rehearsal.

## Inputs and prerequisites

- [ ] Use permitted PBI-47 practice URLs for all rehearsals. **Use the tutor's new
  URLs only at interview time, never beforehand.** Do not inspect or train on them
  in advance. Do not use sealed final-test examples for debugging/tuning.
- [ ] Review/merge required component PRs and retarget dependent PRs appropriately;
  check the final integrated revision, not just an earlier branch.
- [ ] Freeze the actual approved model manifest: four independent V1s and four
  independent V2s as the baseline, plus every later contributed version.
- [ ] Verify accepted evaluation references, cumulative partition/exclusion/reuse
  adapter, logging adapter and required settings. Keep credentials outside Git.
- [ ] Record the operator, machine/environment, code/manifest revision, permitted
  practice batch identity, source hashes and expected RDS reconciliation counts.

## Services before triggering

- [ ] Start the permitted Learner Lab session and verify it is active. If it has
  expired, the resource owner follows the reviewed deployment instructions;
  restore service before retrying the pipeline.
- [ ] Use `src.db.connection.check_read()` with the shared configured helper for
  a read-only RDS check. Do not run schema recreation/loader tests on shared data.
- [ ] Check the configured MLflow `/health` and `/version`; use the tested matching
  client. Follow Titus's reviewed deployment/rebuild instructions when needed;
  do not guess resource names, credentials or destructive recovery commands.
- [ ] Retrieve a known original run, its metrics and fitted artifact. Health alone
  does not establish RDS/S3 persistence. Do not use the known hanging
  `runs:/<id>/model` path; use the verified logged-model ID/registry URI.

## Full permitted run and verification

- [ ] Trigger the documented full ETL command with a new execution ID; no hidden
  manual stage calls or source edits. Start timing at the command and stop after
  every required artifact/logging verification completes.
- [ ] Verify downloaded/validated/cleaned/joined counts, transactional batch/snapshot
  integrity and per-table inserted/skipped/rejected counts. Record any unknown
  commit outcome and reconcile it before an idempotent retry.
- [ ] Verify every manifest task's training outcome and MLflow run separately.
  One task failure must not conceal the remaining outcomes. Mandatory training
  or logging failure means overall failure even when RDS is already committed.
- [ ] Fetch each original run and fitted artifact, verify identity/hash/inference
  and preserve the execution summary, stage/model timings and receipts.
- [ ] Repeat representative full runs. Compare measured end-to-end time plus the
  team-agreed contingency allowance with **180 seconds**. An isolated model time
  or preparation-only run does not establish this requirement. Fix/rebenchmark
  measured overruns; retain failed runs as well as successes.

## Recovery rehearsal

- [ ] Coordinate with the service owner before any restart/rebuild so teammates'
  active work is protected; use that owner's reviewed resource-specific steps.
- [ ] Record health/version, original run IDs and artifact hashes before restart.
- [ ] Restart/redeploy using the reviewed instructions and wait for stable service.
- [ ] Retrieve the same original run IDs, metadata and model artifacts afterwards;
  preserve before/after evidence and actual timings.
- [ ] Exercise an unavailable-service case through a local setting/test double,
  restore settings, and verify a real permitted recovery run. Do not stop shared
  RDS merely to simulate a failure.
- [ ] Have the appropriate teammate inspect the evidence; record their actual
  dated review. Do not infer approval from a green unit test or a reaction.

## Current practice history and gaps

### Read-only owner handoff

For a future restart, wait for the owner's before/after receipt and restored health. Record
bounded health and version checks in an ignored execution-specific directory.
Use the exact eight runs in
[the successful rehearsal receipt](evidence/fresh_three_worker_rehearsal.json).
For each pinned run, use `src.ml.tracking._verify` with the original saved
task result, context and logging identity, and use
`scripts.publish_saved_cumulative._reload_original` as its downloaded-original
callback. Compare the returned linked-model URI and fitted SHA-256 against
the pinned receipt. Compare MLflow run parameters with Titus's before snapshot
and retain only aggregate pass/fail evidence. Do not call the publication or
batch-state update paths during persistence verification.

For the historical original V1 registrants, use the existing read-only retrieval tools
with the team tracking URI already configured privately:

```powershell
python -m scripts.retrieve_elan_v1 $env:MLFLOW_TRACKING_URI --run-id 49774918321f4ccaac14f2dd34d555bd
python -m scripts.retrieve_shajesh_v1
```

Using [Elan's #199 promotion receipt](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/199#issuecomment-7258501451), independently resolve the
champion alias with `MlflowClient.get_model_version_by_alias` and compare
its exact version and source run against that receipt. For the V2 candidate,
verify the original fitted hash and predictions with:

```powershell
python -m scripts.retrieve_elan_v1 $env:MLFLOW_TRACKING_URI --run-id dbde01e5547749c3bcecf7d29432b3b4 --version v2
```

Load the alias and both exact version URIs using the existing
`src.ml.champion.PROBE_ORDERS` and `flags_from` helpers for the Elan models.
Compare flags against the owner evidence. Record the registry references,
original run IDs and verification outcome on #199. Link only the actual
before/after persistence receipts on #242 after the restart.

Preparation-only localhost tests passed on 200 valid practice rows; the
missing-column fixture was rejected before cleaning/load/training. The first
socket attempt was sandbox-blocked and the authorised retry passed. Unit tests
exercise model/logging failure control flow with explicit test doubles.

The first public fresh-load practice invocation completed all eight real
models and verified their linked MLflow artifacts in **727.834 s**. The fresh
receipt also preserves the pre-write download failure and the load and
cumulative checks. The timing exceeds the 180-second limit.

[Fresh invocation and failure receipts](evidence/fresh_inner_budget_rehearsal.json)

Follow-up: the shared MLflow adapter passed synthetic upload/readback and
serial retry checks, including clean-process prediction. The first Windows
console failure remains recorded as FAILED. Compressed-reader timings varied
55.6?69.7 seconds in those earlier component checks.

### Reviewed candidate recovery evidence

- Two public `practice_perf` preparation runs joined 20,000 rows. The missing
  column fixture exited 1 before cleaning. Retain the initial failed download
  receipt with both successful retries.
- Use a newly named scratch schema for injected loader failures. The scratch
  checks observed rollback, a committed batch with failed logging, and zero
  duplicate inserts on retry. Starting a localhost MLflow server allowed the
  retry to verify the synthetic artifact and mark the post-load step done.
- The original isolated batch reached post-load `done` through the supported
  saved-result recovery path after all eight real training results and shared
  readbacks verified. The operation reused the committed batch. It preserved
  prior failure history and performed no model fits or batch reload.
- The [successful eight-model practice receipt](evidence/fresh_three_worker_rehearsal.json)
  records a committed isolated batch, all eight MLflow run IDs, fitted hashes,
  verified linked-model loads and post-load done in 386.866 seconds.
  The [RDS component receipt](evidence/practice_perf_rds_component.json) records
  stored-value reconciliation and the identical-batch retry.
- Titus's [before/restart/after receipt](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/242#issuecomment-7259124519)
  records the 30 November app restart, restored health and identical snapshots.
  Shajesh's [independent receipt](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/242#issuecomment-7259295800)
  verified the eleven pinned runs and loaded all eight rehearsal fits. The
  [independent champion receipt](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/199#issuecomment-7259295540)
  verifies both finalists and the alias. This evidence covers app restart
  persistence. An isolated backup restore is a separate procedure. Keep tutor
  URLs reserved for interview time.

[Commands and measured outcomes](etl_orchestration.md#reviewed-candidate-and-independent-recovery-checks) ? [Eight-model saved-result recovery](evidence/cumulative_saved_recovery.json)

### Resuming or measuring again

For the ordered rehearsal that committed the batch and failed during logging,
use the [saved-fit recovery command](training_timing.md#recover-the-ordered-rehearsal-from-saved-fits)
once shared tracking is reachable. Reconcile the original logging identities,
verify all eight saved results and record completion through the guarded API.
This path requires no new fit or batch load. The older successful recovery
receipt in the run history applies to its own execution only.

Use the immutable practice URLs and existing batch ID for a supported resume.
Verify the current dependency revisions, tracking service and schema guards.
Keep a zero-insert resume receipt separate from any fresh-load benchmark.
To measure another fresh load, provision a new isolated baseline through the
create-only procedure. Preserve the completed practice schemas.

[Fresh invocation and exact command arguments](evidence/fresh_inner_budget_rehearsal.json)
