# Remaining assigned work — verified inventory

Observed 25 November 2026 from live GitHub issue search and the assignee-filtered issue API: **74 open issues: 16 parent PBIs and 58 task tickets**. Descriptions were captured for the complete inventory; requirements and nonempty discussions were checked for the work assessed here. This is an inventory and actionability assessment, not verification that every remaining acceptance criterion has implementation evidence. Exact Project fields were not available and no board status is inferred from issue state. Counts are this audit's snapshot, not a continuing live status.

Source: [assigned open issues](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues?q=is%3Aissue+is%3Aopen+assignee%3Ashajeshmogan).

## Work delivered or prepared in this session

- #360: manifest runner and failure isolation, 14 focused / 98 offline tests; review requested. No whole-roster or eight-model timing claim.
- #361 draft: one-command preparation and ETL control flow, post-load guard, cumulative partition/reuse guards, permitted localhost and full-base membership evidence, and prepared interview checklist. Latest validation: 169 non-RDS/local tests passed; 11 live database cases excluded. Full live integration remains incomplete.
- #363: shared MLflow adapter, 8 focused logger tests (the earlier 104-test suite predates this follow-up), two explicitly synthetic live runs with hash/load/filter/retry evidence; Titus's review requested. No graded-model or whole-ETL success claimed.
- #362: optional compressed cumulative-read profile, 143 offline tests, actual repeated RDS reads with unchanged dataset identity; Veron's review requested. Reads took 55.6/69.7 seconds after an initial 25.7-second prototype; the complete 180-second budget remains unproven.
- Actual RDS cumulative read and frozen partition checks passed on 949,872 rows, preserving 665,486 training / 142,034 selection rows. Final-test reference remained closed. Elan's original V1 passed 10/10 isolated client retrieval checks from Shajesh's workspace; this execution does not constitute formal human review.
- #56/#60/#64: precise analytics confirmations and proposed bins/outputs posted; Elan's dated approval requested. No analytics code written before approval.
- Existing #350/#351 and current candidate #365 remain for real teammate review. #358 is closed as superseded, not merged; original evidence remains available.

## New follow-up evidence

Veron directly confirmed #350 in comment 7160352997 and reproduced the references.
His draft V1 #364 passed 7/7 original-run retrieval checks from Shajesh's workspace,
including 20 probe predictions. The shared MLflow Origin fix passed six read-only
API checks; no visual UI or rebuild verification is inferred. #361 corrects
first-seen customers entering training and promotion-only review gates. Parent
and task completion still require the actual scope-specific review and evidence.

## Ownership discrepancies

#56's title/body and #252–254 name Shajesh, but its assignee is Titus. Automatic approval review rejected replacing its assignee; **the user explicitly chose to leave it unchanged**. The mismatch is documented rather than silently corrected.

#52's body/child tasks name Shajesh accountable for rehearsal, while its assignee is Elan. #240–242 are assigned to Shajesh and are included below. No reassignment attempted.

These two open parent issues are additional title/body ownership references, not part of the 74-result assignee count.

## Every open assigned item

### Protocol / contract

Review pending: #350 / #351; actual decision evidence recorded, no invented personal GitHub comments.

| Issue | Exact title | Current work assessment |
| --- | --- | --- |
| [#18](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/18) | PBI-18 — Publish one model evaluation protocol | Open; requirements/dependencies remain as above |
| [#45](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/45) | PBI-33a — Agree shared student-model training contract | Open; requirements/dependencies remain as above |
| [#155](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/155) | PBI-18-T01 — Create and freeze the split references and leakage controls | Open; requirements/dependencies remain as above |
| [#156](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/156) | PBI-18-T02 — Specify numeric recall, threshold and validation-refresh rules | Open; requirements/dependencies remain as above |
| [#157](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/157) | PBI-18-T03 — Obtain and link the four actual protocol approvals | Open; requirements/dependencies remain as above |
| [#221](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/221) | PBI-33a-T01 — Define the training input and output contract | Open; requirements/dependencies remain as above |
| [#222](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/222) | PBI-33a-T02 — Publish a runnable dummy-learner example | Open; requirements/dependencies remain as above |
| [#223](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/223) | PBI-33a-T03 — Get every student's confirmation and record the decision | Open; requirements/dependencies remain as above |

### Individual V1 / diagnosis

#365 is the current Decision Tree candidate, with recall 0.628410 and 95 offline tests passed. #358 is superseded. #169 still needs another student's retrieval of the new original run.

| Issue | Exact title | Current work assessment |
| --- | --- | --- |
| [#22](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/22) | PBI-19 — Shajesh — Train first fraud model (each student) | Open; requirements/dependencies remain as above |
| [#26](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/26) | PBI-20 — Shajesh — Log and safeguard V1 in shared MLflow (each student) | Open; requirements/dependencies remain as above |
| [#33](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/33) | PBI-24 — Shajesh — Diagnose V1 mistakes (each student) | Open; requirements/dependencies remain as above |
| [#164](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/164) | PBI-19-shajesh-T01 — Shajesh — Implement and fit the individual V1 training entry point | Open; requirements/dependencies remain as above |
| [#165](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/165) | PBI-19-shajesh-T02 — Shajesh — Evaluate V1 and prove the individual run is reproducible | Open; requirements/dependencies remain as above |
| [#169](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/169) | PBI-20-shajesh-T01 — Shajesh — Log and independently retrieve this student’s V1 evidence | Open; requirements/dependencies remain as above |
| [#180](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/180) | PBI-24-shajesh-T01 — Shajesh — Generate individual V1 validation error diagnostics | Open; requirements/dependencies remain as above |
| [#181](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/181) | PBI-24-shajesh-T02 — Shajesh — Record an evidence-based V2 improvement proposal | Open; requirements/dependencies remain as above |

### Manifest / timing

#360: failure-isolation code tested; Titus V1, real V2s and whole-manifest/stage timing prevent full sign-off.

| Issue | Exact title | Current work assessment |
| --- | --- | --- |
| [#46](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/46) | PBI-33b — Build a runner for every student training script | Open; requirements/dependencies remain as above |
| [#224](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/224) | PBI-33b-T01 — Build the manifest-driven runner | Open; requirements/dependencies remain as above |
| [#225](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/225) | PBI-33b-T02 — Continue past failed tasks and return the correct overall status | Open; implemented scope submitted/prepared for review; no completion claimed |
| [#226](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/226) | PBI-33b-T03 — Measure real V1 runtimes and stage timings | Open; requirements/dependencies remain as above |
| [#227](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/227) | PBI-33b-T04 — Rebenchmark the full manifest and confirm the 180-second budget | Open; requirements/dependencies remain as above |

### Retraining / ETL

#361: preparation/orchestration, commit and cumulative partition/reuse guards tested. Actual base RDS cumulative read/partition evidence is available. #363 supplies the logging adapter for Titus's #48 review. Live integration still needs upstream component reviews, complete model roster, permitted multi-batch loading/recovery and a measured full run. Unknown selection history blocks promotion rather than valid retraining; actual history is still required for a champion-selection decision.

| Issue | Exact title | Current work assessment |
| --- | --- | --- |
| [#47](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/47) | PBI-34 — Automatically retrain all contributed models | Open; requirements/dependencies remain as above |
| [#50](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/50) | PBI-37 — Run the full ETL with one Python command | Open; requirements/dependencies remain as above |
| [#85](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/85) | PBI-37-T01 — Connect download validation cleaning and joining | Open; implemented scope submitted/prepared for review; no completion claimed |
| [#86](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/86) | PBI-37-T02 — Connect RDS loading and cumulative fetching | Open; requirements/dependencies remain as above |
| [#87](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/87) | PBI-37-T03 — Run the approved model manifest and MLflow logging | Open; requirements/dependencies remain as above |
| [#88](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/88) | PBI-37-T04 — Handle partial failures and log stage outcomes | Open; implemented scope submitted/prepared for review; no completion claimed |
| [#89](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/89) | PBI-37-T05 — Run one complete permitted practice test | Open; requirements/dependencies remain as above |
| [#228](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/228) | PBI-34-T01 — Trigger retraining only after a successful RDS load | Open; implemented scope submitted/prepared for review; no completion claimed |
| [#229](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/229) | PBI-34-T02 — Retrain every manifest task on cumulative data under PBI-18 rules | Open; requirements/dependencies remain as above |
| [#230](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/230) | PBI-34-T03 — Record per-model and total training time and resolve any 180-second risk | Open; requirements/dependencies remain as above |

### V1 team review

Shajesh/Elan/Veron V1 evidence visible; need Titus candidate and actual graded discussion, capacity/exception/top-two decision.

| Issue | Exact title | Current work assessment |
| --- | --- | --- |
| [#27](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/27) | PBI-21 — Review V1 models and choose top two | Open; requirements/dependencies remain as above |
| [#170](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/170) | PBI-21-T01 — Assemble a validation-only V1 comparison table | Open; requirements/dependencies remain as above |
| [#171](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171) | PBI-21-T02 — Hold and document the top-two review decision | Open; requirements/dependencies remain as above |

### Independent V2

Needs actual V1 team review (#27), diagnosis review and persistent service; #365 contains the current Decision Tree diagnosis and proposed small forest experiment. No V2 fit claimed.

| Issue | Exact title | Current work assessment |
| --- | --- | --- |
| [#37](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/37) | PBI-25 — Shajesh — Train a genuinely new V2 (each student) | Open; requirements/dependencies remain as above |
| [#192](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/192) | PBI-25-shajesh-T01 — Shajesh — Implement and fit this student’s independent V2 | Open; requirements/dependencies remain as above |
| [#193](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/193) | PBI-25-shajesh-T02 — Shajesh — Compare V1 and V2 on the same selection reference | Open; requirements/dependencies remain as above |
| [#194](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/194) | PBI-25-shajesh-T03 — Shajesh — Log the V2 run and retain both reproducible entry points | Open; requirements/dependencies remain as above |
| [#195](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/195) | PBI-25-shajesh-T04 — Shajesh — Write the V1-to-V2 trade-off explanation and verdict | Open; requirements/dependencies remain as above |

### V2 selection / final release

Requires real triggering V2s and registry naming/champion decisions. Final test cannot be released before all four first V2s reviewed and selection locked.

| Issue | Exact title | Current work assessment |
| --- | --- | --- |
| [#38](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/38) | PBI-26 — Review each new V2 and update model selection | Open; requirements/dependencies remain as above |
| [#198](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/198) | PBI-26-T01 — Compare each newly logged V2 against eligible candidates | Open; requirements/dependencies remain as above |
| [#199](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/199) | PBI-26-T02 — Update top-two registration and champion after each review | Open; requirements/dependencies remain as above |
| [#200](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/200) | PBI-26-T03 — Record each review and registry proof in docs/model_reviews.md | Open; requirements/dependencies remain as above |
| [#201](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/201) | PBI-26-T04 — Lock final selection and release the sealed final test once | Open; requirements/dependencies remain as above |

### Analytics approvals / queries

Question confirmations posted on #56/#60/#64; identifiable dated teammate approvals required before code. Only protocol/interface confirmations were reported verbally.

| Issue | Exact title | Current work assessment |
| --- | --- | --- |
| [#60](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/60) | PBI-41 — Shajesh — Individual business insight 2: named student questions | Open; requirements/dependencies remain as above |
| [#64](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/64) | PBI-42 — Shajesh — Individual business insight 3: named student questions | Open; requirements/dependencies remain as above |
| [#252](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/252) | PBI-40-shajesh-T01 — Shajesh — Confirm the exact question and record a dated teammate approval | Open; requirements/dependencies remain as above |
| [#253](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/253) | PBI-40-shajesh-T02 — Shajesh — Write the current-RDS query and fraud-rate analysis | Open; requirements/dependencies remain as above |
| [#254](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/254) | PBI-40-shajesh-T03 — Shajesh — Build the chart and write the Trust & Safety recommendation | Open; requirements/dependencies remain as above |
| [#264](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/264) | PBI-41-shajesh-T01 — Shajesh — Confirm the exact question and record a dated teammate approval | Open; requirements/dependencies remain as above |
| [#265](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/265) | PBI-41-shajesh-T02 — Shajesh — Write the current-RDS query and fraud-rate analysis | Open; requirements/dependencies remain as above |
| [#266](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/266) | PBI-41-shajesh-T03 — Shajesh — Build the chart and write the Trust & Safety recommendation | Open; requirements/dependencies remain as above |
| [#277](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/277) | PBI-42-shajesh-T01 — Shajesh — Confirm the exact question and record a dated teammate approval | Open; requirements/dependencies remain as above |
| [#278](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/278) | PBI-42-shajesh-T02 — Shajesh — Write the current-RDS query and fraud-rate analysis | Open; requirements/dependencies remain as above |
| [#279](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/279) | PBI-42-shajesh-T03 — Shajesh — Build the chart and write the Trust & Safety recommendation | Open; requirements/dependencies remain as above |

### Local Prefect / freshness

Needs approved independent analyses first, then deployment/UI evidence, permitted update/recovery and measured full-flow timing. Prefect absent in inspected environment.

| Issue | Exact title | Current work assessment |
| --- | --- | --- |
| [#68](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/68) | PBI-43 — Shajesh — Run three individual analyses in local Prefect (each student) | Open; requirements/dependencies remain as above |
| [#72](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/72) | PBI-44 — Shajesh — Test individual Prefect freshness and timing (each student) | Open; requirements/dependencies remain as above |
| [#292](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/292) | PBI-43-shajesh-T01 — Shajesh — Set up the local Prefect server and a served flow | Open; requirements/dependencies remain as above |
| [#293](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/293) | PBI-43-shajesh-T02 — Shajesh — Build named tasks that query current RDS and run the three analyses | Open; requirements/dependencies remain as above |
| [#294](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/294) | PBI-43-shajesh-T03 — Shajesh — Show results in Prefect logs and save each run's charts and tables | Open; requirements/dependencies remain as above |
| [#295](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/295) | PBI-43-shajesh-T04 — Shajesh — Trigger the flow through its deployment and keep evidence | Open; requirements/dependencies remain as above |
| [#305](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/305) | PBI-44-shajesh-T01 — Shajesh — Show the flow picks up a permitted RDS practice update without code edits | Open; requirements/dependencies remain as above |
| [#306](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/306) | PBI-44-shajesh-T02 — Shajesh — Test the flow when the database is unavailable | Open; requirements/dependencies remain as above |
| [#307](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/307) | PBI-44-shajesh-T03 — Shajesh — Time the full flow on own laptop and confirm it finishes within 180 seconds | Open; requirements/dependencies remain as above |

### Group rehearsal / checklist

Checklist prepared here; full minimum eight-model permitted run, RDS/artifact verification and independent restart/recovery are not complete.

| Issue | Exact title | Current work assessment |
| --- | --- | --- |
| [#240](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/240) | PBI-39-T01 — Run and time the full ETL rehearsal on a permitted practice batch | Open; requirements/dependencies remain as above |
| [#241](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/241) | PBI-39-T02 — Verify database, MLflow and artifact results for every manifest task | Open; requirements/dependencies remain as above |
| [#242](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/242) | PBI-39-T03 — Prepare and test the interview readiness checklist | Open; requirements/dependencies remain as above |

### AWS feasibility / deployment

No local AWS CLI/profile; account permissions, quotas/networking and real redeploy evidence unverified. #105 feasibility is independent of local PBIs43–44; cloud deployment follows their success.

| Issue | Exact title | Current work assessment |
| --- | --- | --- |
| [#76](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/76) | PBI-45 — Shajesh — Advanced individual challenge: AWS Prefect end-to-end (each student) | Open; requirements/dependencies remain as above |
| [#84](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/84) | PBI-13-T04 — Have another teammate reproduce redeployment | Open; requirements/dependencies remain as above |
| [#105](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/105) | PBI-45-shajesh-T01 — Record the independent Week 5 feasibility go or no-go | Open; requirements/dependencies remain as above |
| [#106](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/106) | PBI-45-shajesh-T02 — Check the compatible separate RDS metadata backend | Open; requirements/dependencies remain as above |
| [#107](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/107) | PBI-45-shajesh-T03 — Build the individual Elastic Beanstalk Prefect server | Open; requirements/dependencies remain as above |
| [#108](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/108) | PBI-45-shajesh-T04 — Deploy and connect the individual separate flow runner | Open; requirements/dependencies remain as above |
| [#109](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/109) | PBI-45-shajesh-T05 — Verify three live charts and independent recovery | Open; requirements/dependencies remain as above |

## Completion and evidence rules

A task moves to Complete only after its required actual review, merge where applicable and verification. Parent acceptance criteria and estimates are unchanged. Synthetic tests do not establish another student's model, human approval, live RDS reconciliation, cloud permission, persistence or a full <=180-second rehearsal. Final-test release remains gated. No board transition, new estimate, AWS infrastructure change or analytics database write is claimed. Explicit synthetic MLflow checks wrote test run metadata and artifacts to the existing service; their failed attempt remains recorded.

Current-candidate update: #365 supplies shajesh-tree-v1 after the requested
algorithm change. #358 was unmerged and is now closed as superseded. No past
commit or MLflow experiment was removed. The #360 manifest now proposes this
current identity, pending source review/integration. Task counts are unchanged.
