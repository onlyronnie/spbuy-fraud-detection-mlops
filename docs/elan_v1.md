# PBI-19 — Elan V1 fraud model

Owner: **Elan** · Issues: #20 (PBI-19 Elan), #160 (T01), #161 (T02)
Status: **Ready for review (2026-11-25).** Logged to the shared MLflow server (PBI-20, #167). A teammate's retrieval is still needed.

| Piece | File |
| --- | --- |
| Model and contract entry point | `src/ml/models/elan_v1.py` (`train(request)`) |
| Training command | `scripts/train_elan_v1.py` |
| Tests | `tests/test_elan_v1.py` (9 tests, synthetic data, no `.env`) |
| Evidence | `docs/evidence/elan_v1.json` |

Built on the shared contract (#351) and the accepted evaluation protocol (#350).
The full walk-through (background, data audit, baselines, interpretations) is in my individual notebook.

## Model

| Item | Value |
| --- | --- |
| Algorithm | `HistGradientBoostingClassifier` (scikit-learn 1.9.1) |
| Inputs | the PBI-06 allowlist: `log_order_value`, `order_value_per_item`, `payment_method`, `collect_type`, `country_code` |
| Categories | native categorical splits; codes learned inside each fit; unseen values treated as missing |
| Missing values | handled by the trees; nothing imputed |
| Imbalance | `class_weight="balanced"` |
| Settings | `learning_rate=0.1`, `max_iter=200`, `max_leaf_nodes=31`, `min_samples_leaf=20`, `early_stopping=False` (its internal split is not customer-grouped) |
| Seed | 42 |

## Threshold (training data only)

5 customer-grouped folds inside `base_train_v1` give out-of-fold scores. Each fold has a threshold that just reaches recall 0.60 (0.574 to 0.591).
V1 uses the **lowest** one (0.5744), so **every** fold reaches the floor (0.600 to 0.618).
The average threshold (0.581) would have left 3 of the 5 folds under 0.60.

## Why gradient boosting (training folds only, before any selection result)

| At recall ≈ 0.60, same folds and rule | Logistic regression | Gradient boosting |
| --- | --- | --- |
| Precision | 0.266 | **0.289** |
| F1 | 0.370 | **0.391** |
| Orders flagged | 25.1% | **23.1%** |
| False alarms | 122,507 | **109,418** |

## Result on `base_selection_val_v1` (used once)

| Recall | Precision | F1 | TP | FP | FN | TN |
| --- | --- | --- | --- | --- | --- | --- |
| **0.6070** | **0.2908** | **0.3932** | 9,589 | 23,388 | 6,208 | 102,849 |

**Meets the 0.60 recall floor.** The training-fold estimate was 0.608 / 0.289 / 0.391, so performance on unseen customers matched it.
The final-test split was not opened.

## Reproducibility

Two runs of the command gave identical metrics, the same threshold and a **byte-identical** model file (SHA-256 `4363885aeb36…`).
Run time: 94 s (load, clean, join, 5 folds, final fit, selection scoring).

```powershell
python -m scripts.train_elan_v1 --data-dir data/raw --reference-dir data/processed/evaluation_proposal_v2 --evaluation-config config/model_evaluation.json --artifact-dir data/processed/models/elan_v1
```

The command checks the SHA-256 of the 3 source CSVs and both reference files against the config, and stops on a mismatch.
It never reads `candidate_base_final_test_v1.csv`. `load_frames()` refuses it.

## Limitations (V2 focus, PBI-25)

- 39% of fraud is still missed (FN 6,208), and there are 2.4 false alarms per fraud caught.
- The threshold is chosen on fold models trained on about 80% of the training data, but applied to the final model trained on all of it, so scores can shift slightly. The worst-fold margin covered it here (0.608 training-fold estimate vs 0.607 on selection). Point raised by Veron in review.
- Library-default settings. V2 will change one thing at a time on the same folds, seed and threshold rule.
- Only the 5 PBI-06 inputs.

## MLflow (PBI-20, #167)

| Item | Value |
| --- | --- |
| Experiment | `spbuy-elan-models` (id 4) |
| **Run ID** | **`49774918321f4ccaac14f2dd34d555bd`** (`elan-v1-base-20261125T070238Z`) |
| Logged model | `models:/m-c5b2efd31bf9463ea503842c92752abb` (pyfunc; returns `fraud_score` and `flag_for_review`) |
| Fitted file | `v1_files/elan_v1.joblib`, SHA-256 `4363885aeb36…` (same as the training run) |
| Params | algorithm, seed, folds, floor, threshold and rule, features, row counts, every model setting |
| Metrics | selection precision, recall, F1 and confusion counts, plus per-fold training recall and precision (steps 1–5) |
| Tags | `student_id=elan`, `model_version=elan-hgb-v1`, `purpose=graded-v1`, `dataset_version`, `selection_reference`, `final_test_opened=false`, `source_commit` |
| Registry | **not registered.** Registering is PBI-22, for the top two only. |

Commands: `scripts/log_elan_v1.py` (logs the saved run, no retraining) and `scripts/retrieve_elan_v1.py` (needs only `mlflow`).
Only the five modules V1 needs are bundled with the model, so it loads without this branch.
Receipt: `docs/evidence/elan_v1_mlflow.json`.

**Retrieval check (Elan's laptop, 2026-11-25):** run from an empty folder in isolated mode, with no repo code and no AWS keys. **PASS 10/10:**
- run found by ID;
- identity, dataset and final-test tags;
- settings and metrics match;
- model file SHA-256 matches;
- logged model loads and gives the expected scores and flags on 6 made-up orders.

**Still needed for #167:** another student runs the retrieval from their laptop:

```powershell
python scripts/retrieve_elan_v1.py http://spbuy-mlflow-env-1.eba-qfme5d22.us-east-1.elasticbeanstalk.com --run-id 49774918321f4ccaac14f2dd34d555bd
```

An earlier attempt, run `3dd278f3…`, failed during upload on a Windows temp-folder error and has no model. It is tagged `superseded_by` the run above.

**Teammate reproduction (Veron, #359 review, 26 Nov 2026):** full rerun on his laptop. Identical threshold, precision, recall, F1 and confusion counts.
Only the saved file's bytes differ (`1ac9d5baf679…`), which is expected across different Python or package builds. The byte-identical check above is across two runs in one environment.
