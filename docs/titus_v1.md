# PBI-19 / PBI-20 — Titus V1 fraud model

Owner: **Titus** · Model version: `titus-mlp-v1` · Date: 26 November 2026
Status: **Trained, logged to shared MLflow and retrieved from an empty folder. Selection recall 0.594 is below the 0.60 floor. A teammate's retrieval is still needed.**

| Piece | File |
| --- | --- |
| Model and contract entry point | `src/ml/models/titus_v1.py` (`train(request)`) |
| Data loading with hash checks | `scripts/titus_data.py` |
| Algorithm comparison (training only) | `scripts/compare_titus_v1.py` |
| Training command | `scripts/train_titus_v1.py` |
| MLflow wrapper, logging, retrieval | `src/ml/models/titus_v1_mlflow.py`, `scripts/log_titus_v1.py`, `scripts/retrieve_titus_v1.py` |
| Tests | `tests/test_titus_v1.py` (6 tests, synthetic data) |
| Evidence | `docs/evidence/titus_v1_comparison.json`, `docs/evidence/titus_v1_mlflow.json` |

## 1. Why this algorithm

Teammates use gradient boosting, logistic regression and a decision tree, so those were excluded.
Three others were compared with 5 customer-grouped folds on `base_train_v1` only. The rule was fixed
before running: highest precision at recall 0.61 (neural network kept if within 0.003 of the best).

| Candidate | Precision | Recall | F1 | PR-AUC | Orders flagged |
| --- | --- | --- | --- | --- | --- |
| **Neural network (MLP)** | **0.2859** | 0.610 | **0.389** | **0.352** | **23.4%** |
| Random forest | 0.2841 | 0.610 | 0.388 | 0.348 | 23.6% |
| Gaussian naive Bayes | 0.2216 | 0.610 | 0.325 | 0.219 | 30.2% |

## 2. Model

| Item | Value |
| --- | --- |
| Algorithm | scikit-learn `MLPClassifier`, two hidden layers (32, 16), ReLU, Adam |
| Settings | `alpha=1e-4`, `batch_size=2048`, `learning_rate_init=3e-3`, `max_iter=15`, `early_stopping=False` |
| Inputs | PBI-06 allowlist: `log_order_value`, `order_value_per_item`, `payment_method`, `collect_type`, `country_code` |
| Numbers | median imputation, then standard scaling |
| Categories | missing kept as its own value, one-hot; unseen values become all zeros |
| Imbalance | handled by the decision threshold (no class weights or resampling) |
| Seed | 42 |
| Threshold | 0.14955: highest out-of-fold training threshold with recall >= 0.61 (floor + 0.01 margin) |
| Rows | 665,486 train, 142,034 selection |
| Dataset version | `0403e312184d…` (approved `base-evaluation-v1`; reference SHA-256 `4192f291…`) |

All imputation, scaling and encoding are fitted inside the pipeline on training rows only.
`max_iter=15` stops before scikit-learn's convergence test passes, so it prints a `ConvergenceWarning`.

## 3. Result on `base_selection_val_v1` (used once)

| Recall | Precision | F1 | PR-AUC | Orders flagged |
| --- | --- | --- | --- | --- |
| **0.5938** | **0.2943** | **0.3936** | 0.3568 | 22.4% |

| | Predicted not fraud | Predicted fraud |
| --- | --- | --- |
| **Actually not fraud** | 103,745 | 22,492 |
| **Actually fraud** | 6,416 | 9,381 |

**Recall is 0.0062 below the 0.60 floor, so V1 is not champion-eligible under PBI-18.**
The threshold was not changed afterwards: that would be tuning on the selection split.

### Why it fell short (checked on training rows only)

The threshold came from five fold models, where every fold reached the floor (0.602 to 0.627).
The final model, refitted on all training rows, reaches only **0.596** recall at that threshold on its
own training rows. Its scores sit slightly differently from the fold models' scores, and the 0.01
margin was too small to cover that.

### Proposed V2 (PBI-24/25)

Make the threshold hold for the model that is actually saved: for example average the five fold
models (so the scored model and the threshold come from the same fits), keeping everything else fixed.

## 4. Reproducibility and timing

Two runs gave identical metrics, threshold and a **byte-identical** model file
(SHA-256 `a7f308e5b5f1fb95d8a52668ae54395105c3aeb3b347f4858c3f13bb22370051`).

| Stage | Seconds (two runs) |
| --- | --- |
| Hash checks, cleaning, join | 63–64 |
| 5 folds, final fit, selection scoring | 59 |

Environment: Windows 11, AMD Ryzen AI 7 350, Python 3.14, scikit-learn 1.9.1, pandas 3.1.1, numpy 2.5.5.
These are single-model times, not the 180-second ETL measurement.

```powershell
python -m scripts.train_titus_v1 --data-dir data/raw --reference-dir data/processed/evaluation_proposal_v2 --artifact-dir data/processed/models/titus_v1/run1
```

**Problem found:** grouping folds by customer text IDs made one comparison run take over an hour per
model. `customer_groups()` now converts them to integer codes (seconds). A first background run was
stopped unfinished; its only output was MLP training-fold figures (precision 0.2853), before this fix.

## 5. MLflow (PBI-20)

| Item | Value |
| --- | --- |
| Experiment | `spbuy-titus-models` (id 7) |
| **Run ID** | **`b8692357c4324d5282c8026170174836`** |
| Run page | <http://spbuy-mlflow-env-1.eba-qfme5d22.us-east-1.elasticbeanstalk.com/#/experiments/7/runs/b8692357c4324d5282c8026170174836> |
| Logged model | `models:/m-bed0cd54ee384748b82e5c9ac1020bed` (returns `fraud_score` and `flag_for_review`) |
| Fitted file | `v1_files/titus_v1.joblib` |
| Tags | `student_id`, `model_version`, `purpose=graded-v1`, `dataset_version`, `meets_recall_floor=false`, `final_test_opened=false`, `training_code_sha256` |
| Registry | **not registered** (PBI-22, top two only) |

**Retrieval from an empty folder in isolated mode (Titus's laptop, 26 Nov 2026): PASS 10/10.**

**Still needed:** another student runs it from their laptop and records the result here and on the PBI-20 issue:

```powershell
python scripts/retrieve_titus_v1.py http://spbuy-mlflow-env-1.eba-qfme5d22.us-east-1.elasticbeanstalk.com --run-id b8692357c4324d5282c8026170174836 --sha256 a7f308e5b5f1fb95d8a52668ae54395105c3aeb3b347f4858c3f13bb22370051
```

## 6. Limitations

- Misses 41% of fraud, with 2.4 false alarms per fraud caught.
- Only the five PBI-06 inputs; estimates performance on unseen customers, not on future months.
- A neural network is harder to explain than a tree or logistic regression.
- The sealed final test was never opened.
- AI-assisted implementation (Claude).

## Saved artifact format (fix, 2026-11-28)

The shared runner reloads each saved file with `joblib.load` and requires the loaded object itself to have
`predict()`. V1 and V2 used to save a dictionary (`{"pipeline", "threshold", "model_version"}`), which has no
`predict()`. They now save `ThresholdedModel` (`src/ml/models/titus_model.py`): `predict(features)` returns the 0/1
review flag at the saved training-only threshold, `predict_proba(features)` the fraud score, and `.pipeline` and
`.threshold` stay readable. Inputs are the `build_features()` columns, as for the other students' models.

| Check | Result |
| --- | --- |
| `tests/test_titus_v1.py` (8 tests, incl. both models through `run_manifest` on the production manifest) | OK: both tasks `success`; reloaded `predict()` flags = true positives + false positives; `model.threshold` = result threshold |
| `tests/test_model_runner.py`, `tests/test_mlflow_tracking.py` | OK (31 tests together) |
| MLflow wrapper (`titus_v1_mlflow.py`) | reads the new object and the old dictionary form; identical predictions on the probe orders |

**Not changed:** the runs already logged in MLflow (V1 `b8692357…`, V2 `ac0fd3ca…`) still hold the dictionary files and
their recorded hashes. Their own retrieval check still passes, but a V1/V2 fit made from now on has a different file
and hash. Re-log them (and update the retrieval hashes) when the MLflow server is running again.
