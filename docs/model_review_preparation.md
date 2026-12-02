# Partial V1 review preparation — no team selection made

Owner Shajesh; #170/#171 under #27. Observed 25 November 2026.
Three V1 result packages are visible in the inspected open PRs. This table
prepares the discussion; it does not complete the four-model comparison, prove
independent retrieval or claim a graded meeting took place.

All three available packages report dataset
`0403e312184d0caa4839e60c9d7481f30700811bc59ac8229d07606f04bad14e`,
selection reference `base_selection_val_v1`, and 142,034 selection rows.
The agreed rule is maximise fraud precision among candidates with recall >=0.60.
Final-test metrics are absent and must remain so during model selection.

| Owner / V1 | Precision | Recall | F1 | TN | FP | FN | TP | Reported recall eligibility | Evidence |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Elan / elan-hgb-v1 | 0.290778421 | 0.607013990 | 0.393201296 | 102849 | 23388 | 6208 | 9589 | Meets 0.60 | [#359](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/359), docs/evidence/elan_v1.json |
| Shajesh / earlier shajesh-logreg-v1 (evaluated first) | 0.269795977 | 0.598531367 | 0.371936588 | 100647 | 25590 | 6342 | 9455 | Below 0.60; superseded implementation retained | [#358](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/358) |
| Shajesh / shajesh-tree-v1 | 0.277205328 | 0.628410458 | 0.384707797 | 100353 | 25884 | 5870 | 9927 | Meets 0.60; pending actual team selection | [#365](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/365) |
| Veron | — | — | — | — | — | — | — | Missing result package | #19 / #23 |
| Titus | — | — | — | — | — | — | — | Missing result package | #21 / #25 |

Original MLflow runs reported by those packages:

- Elan: `49774918321f4ccaac14f2dd34d555bd`, model
  `models:/m-c5b2efd31bf9463ea503842c92752abb`; original fitted SHA-256
  `4363885aeb361bd2139c1f722dfa511f773877584a237268d14701d465a9d74d`.
- Shajesh current Decision Tree: `98b706d480184199825fe1392e6c6dc4`, model
  `models:/m-cfb311cebeb946cf967c13ac8d512e80`; original fitted SHA-256
  `24467567fc407ddb3c3b5953f20bd6e3eb944027526f0b6c8121d749503b8982`.


Elan's training result is attributed to his package, not a training rerun here.
His original MLflow run/artifact subsequently passed 10/10 independent client
checks from Shajesh's workspace using isolated Python in a temporary directory,
without repository imports or AWS credentials. This execution does not constitute formal human code approval. See docs/evidence/shared_service_checks.json.
Shajesh's self-retrieval does not satisfy #169's another-student requirement.
Reviewers still verify the exact reference/configuration and remaining original
runs before recording the actual selection.

The current Shajesh tree flags 35,811 orders versus Elan's 32,977, detecting
338 more frauds with 2,496 more false positives on the common reference. Elan has
higher precision; Shajesh has higher recall. Two available current candidates
meet the recall floor, but Titus is still missing and no top-two/champion decision
is recorded. Actual analyst capacity remains unmeasured.

Current review uses #365. Earlier unmerged candidate #358 is superseded and
retained as experiment history. Its earlier results have not been erased; the
reference was inspected before this new candidate. The new threshold/settings
were locked in training only. This remains development on a common benchmark,
not fresh unseen-test evidence.

Still needed: Titus's V1 package, remaining original-run retrieval evidence,
four-way comparison on the accepted reference, real participants/date and the
graded discussion about missed fraud, false alarms/capacity and any explicit
exception. Record the actual decision afterwards in docs/model_reviews.md.
No meeting, attendance, capacity number, exception, registration or human
approval has been fabricated; no V2/final-test run is authorised by this table.

Veron follow-up: original run dd2f827e54ea4a5aa0744e007ac7efb3 passed his
7/7 retrieval checks from Shajesh's workspace, reproducing 20 saved synthetic probe
probabilities. The script required unused RDS placeholders
because its shared configuration validates DB fields even for MLflow-only reads.
No RDS connection was opened. Unlike the Elan check, this does not independently
verify a downloaded original joblib SHA. Evidence: docs/evidence/veron_v1_retrieval_2026-11-25.json.
The threshold is 0.5918217094550815, applied to predict_proba; default predict()
uses a different 0.5 decision. No selection retuning or champion decision was made.

Current Shajesh candidate passed original-run/hash/metric readback and isolated
Python reload without repo imports or AWS/RDS settings. This is self/agent
verification; #169 still requires another student's own execution.

## Identity decision requested by Elan - 26 November

The table lists both Shajesh candidates in evaluation order. There are two known
manual candidate evaluations on the shared selection reference; the earlier
result was known before the Decision Tree was fitted. Shajesh proposes the tree
as current V1, but the team has not recorded the identity agreement Elan requested
before approving #365. See #365/docs/evidence/shajesh_selection_history.json.
Neither entry is erased or represented as fresh unseen-test evidence. The full
team champion-selection round count remains unknown and is not replaced by this
individual two-candidate count. No top-two/champion decision is recorded here.
