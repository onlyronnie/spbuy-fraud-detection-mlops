# Shajesh V1: bounded Decision Tree

Tasks #164/#165/#169; diagnosis #180/#181. Prepared 25 November 2026.
Current candidate: `shajesh-tree-v1`. The student must review and explain the
decisions and actual results.

## Declared design before fitting

Use one DecisionTreeClassifier with gini criterion, max_depth=6,
min_samples_leaf=200, min_samples_split=400, class_weight=balanced and seed 42.
This gives an interpretable nonlinear baseline with at most 64 leaves. These
settings are fixed before inspecting this candidate's selection results; there
is no selection-based hyperparameter search. A tree ensemble remains a possible
later improvement, subject to this candidate's diagnosis and the V1 team review.

Use the five PBI-06 outputs: log_order_value, order_value_per_item,
payment_method, collect_type and country_code. Customer/order IDs are grouping
metadata only. Refunds, the label and unverified customer snapshots are excluded.
Median numeric imputation, categorical most-frequent imputation and one-hot
encoding are fitted inside each training fold. Unknown categories are ignored.
Numeric scaling is unnecessary for these tree splits.

Five seeded, customer-grouped training folds produce out-of-fold probabilities.
Choose the threshold giving highest precision with recall >=0.60 on those
training predictions; ties use recall then threshold. Fit the final tree on the
training partition and evaluate once on the unchanged selection reference.
The saved wrapper applies this same threshold during predict(), including after
reload. No final-test reference, predictions or metrics are used.

## Input identity and previous benchmark exposure

Use the approved base-evaluation-v1 config in #350 at 3f86b69 and the training
contract in #351 at 45c8cba. Reference SHA-256:
4192f291d2d213034078a2bdc21af816647a039bec1fb1d4b1099668ba52c879.
The loader checks the three base source hashes before/after preparation and the
exact train/selection reference file hashes. It never opens the final reference.

This candidate follows the user's requested algorithm change. Earlier candidate
evidence remains in #358 and its original MLflow run; it is not deleted or
represented as never having existed. The selection benchmark has been inspected
previously, so this is continued development on that reference, not a new unseen
test. Record the actual comparison history before any champion-selection round.
This candidate neither approves a model nor changes the final-test release gate.

## Reproduction

### Notebook walkthrough

Open `notebooks/19_shajesh_v1.ipynb` for the numbered, executed walkthrough:
objective, verified partitions, feature dictionary, class balance, preprocessing,
grouped fitting, evaluation, country diagnostics, tree explanation and artifact
reload. The notebook imports the tested model functions rather than maintaining
a second training implementation. It reproduces the fixed candidate; settings
and thresholds are not retuned from the selection result.

Install the optional notebook tools in the project environment:

```powershell
python -m pip install -r requirements-notebooks.txt
$env:SPBUY_DATA_DIR = '<base-csv-dir>'
$env:SPBUY_REFERENCE_DIR = '<approved-reference-dir>'
```

Then select that Python kernel in VS Code/Jupyter and choose **Run All**.
The committed outputs can also be inspected without executing. Source CSVs,
per-order predictions and fitted artifacts remain ignored. The final-reference
file is blocked from being opened by an audit hook in the notebook kernel.

For a fresh-kernel execution and aggregate evidence receipt:

```powershell
python -m scripts.run_shajesh_notebook --data-dir <base-csv-dir> --reference-dir <approved-reference-dir>
```

Every execution saves a new local model directory; the original model and MLflow
run are preserved. This command refreshes the notebook's real outputs and
`docs/evidence/shajesh_v1_notebook.json`, so review those changes before committing.
No MLflow or database writes occur. Exact approved references are required; if
they are not on the laptop, reproduce them separately using the approved
`scripts.prepare_evaluation_references` procedure and configuration from PBI-18.

### Production training entry point

```powershell
python -m pip install -r requirements-models.txt
python -m scripts.train_shajesh_v1 --data-dir <base-csv-dir> --reference-dir <accepted-reference-dir> --evaluation-config <accepted-config.json> --artifact-dir artifacts/shajesh/tree_v1/new-run
python -m unittest discover -s tests -p test_shajesh_v1.py -v
python -m unittest discover -s tests -p test_v1_input_identity.py -v
```

Use new output directories. Models and per-order diagnostic examples stay in
ignored artifacts/. Only aggregate evidence belongs in Git. Source preparation,
model fitting and MLflow transfer have separate timings; none establishes a
complete 180-second ETL pass. Live service use creates a separate candidate run;
no registry/champion write or older-run modification is part of this work.

## Measured candidate and verification

Training rows: 665,486; selection rows: 142,034.
Precision 0.277205328; recall 0.628410458; F1 0.384707797.
TN=100,353, FP=25,884, FN=5,870, TP=9,927.
Training-only OOF threshold: 0.6236695006325459. The fitted tree has
depth 6 and 52 leaves. Selection recall meets the 0.60 floor;
team review/selection and promotion remain pending.

Two full source-to-model repetitions produced identical settings, threshold,
metrics, original model bytes and prediction bytes. Model fitting/evaluation took
20.395 / 21.185 seconds; source preparation and transfer are excluded.
Original fitted SHA-256: 24467567fc407ddb3c3b5953f20bd6e3eb944027526f0b6c8121d749503b8982.

The original candidate passed 95 offline regression tests; three live RDS cases
were excluded. The successful MLflow record includes its verified source commit.

Original FINISHED run: 98b706d480184199825fe1392e6c6dc4; model URI
models:/m-cfb311cebeb946cf967c13ac8d512e80. Uploaded original artifact, model, parameters, metrics,
fold evidence, source commit and dataset/reference versions. Reloaded synthetic
predictions and probabilities match; no registry/champion changes.

The independent retrieval command, executed from a teammate's environment, is:

```powershell
$env:MLFLOW_TRACKING_URI = "<shared-uri>"
python -m scripts.retrieve_shajesh_v1
```

Dated outputs are linked below. Any further retrieval should record its actual
result on #169. Original-run retrieval and post-rebuild persistence are separate
checks; the server's earlier persistence report does not prove that this run has
been tested across a later rebuild.

Aggregate evidence: docs/evidence/shajesh_v1.json. Current diagnosis and proposed
V2: docs/model_diagnostics/shajesh.md. Private per-order outputs stay ignored.

## Elan review follow-up - 26 November 2026

Two manual Shajesh candidates have been evaluated on this selection reference.
Both remain in chronological comparison history in
`docs/evidence/shajesh_selection_history.json`: the earlier candidate (#358),
then this Decision Tree (#365). The earlier selection outcome was known before
the algorithm change. Repeating an identical fitted result is reproducibility
work, not another independently tuned candidate.

Shajesh proposes the Decision Tree as the current V1, as requested by the user;
the team decision required by Elan is still pending. Listing both candidates
does not itself establish that agreement or grant PR approval. The complete
shared champion-selection round count is unknown, so no production reuse ledger
has been set to 2 or reset to zero. The protocol's fifth-use review trigger and
Veron's selection-round clarification remain visible for the team to apply.

Elan's code review at 0c5dc40 reports 95 passing tests but explicitly withholds
approval until the identity decision. His initial original-run retrieval timed
out. On 26 November both Elan and Veron subsequently recorded successful
independent retrieval: original run identity, metrics, artifact hash and probe
predictions matched. Veron used 79957c2. These checks satisfy peer retrieval;
they do not approve the new notebook or decide the V1 candidate identity.

- [Elan's dated retrieval](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/169#issuecomment-7180124335)
- [Veron's dated retrieval](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/169#issuecomment-7180995853)

## Notebook verification — 26 November 2026

All 14 code cells executed in order in a fresh kernel on 665,486 training and
142,034 selection rows. The threshold, metrics, fitted artifact SHA-256 and
reloaded predictions matched the original Decision Tree record. Five plots and
the aggregate tables are saved in the notebook; no per-order data is displayed.
The confusion matrix, country diagnostics and tree structure were visually checked.

Source verification/cleaning/join took 83.545 seconds; fitting, selection
evaluation and local save took 28.985 seconds. These timings exclude a complete
ETL and MLflow transfer. No new candidate was searched or logged. The sealed
final reference was not opened. Aggregate receipt:
`docs/evidence/shajesh_v1_notebook.json`.

After integrating approved shared components, all 233 local regression tests
passed; 18 live RDS cases were explicitly excluded. The notebook schema, saved
execution counts, error outputs and absence of local home paths in outputs
were checked. The new presentation still requires teammate review.
