# PBI-25 — Titus V2 fraud model

Owner: **Titus** · Model version: `titus-mlp-ensemble-v2` · Date: 26 November 2026
Status: **Trained, logged and retrieved. Meets the 0.60 recall floor. A teammate's retrieval and the team review (PBI-26) are still needed.**

## What changed, and why

One change in **training strategy**: the model is the average of **five neural networks** (V1's design with
seeds 42 to 46) instead of one. Inputs, preprocessing, network settings, folds, recall target 0.61 and the
threshold rule are V1's. It is not a threshold-only change. Reason and judging rules, written before training:
`docs/model_diagnostics/titus.md` (V1's recall moved from 0.592 to 0.602 with the seed alone).

## Judging rules (training data)

| Rule | Required | V2 | Passed |
| --- | --- | --- | --- |
| Out-of-fold precision at recall 0.61 | >= 0.2859 (V1) | 0.2866 | Yes |
| Saved model's recall on all training rows at its threshold | >= 0.60 (V1: 0.5962) | 0.6078 | Yes |

## V1 against V2 on `base_selection_val_v1` (same reference, V2 scored once as a design)

| | V1 | V2 |
| --- | --- | --- |
| Recall | 0.5938 (**below floor**) | **0.6055** (meets floor) |
| Precision | **0.2943** | 0.2897 |
| F1 | **0.3936** | 0.3919 |
| PR-AUC | 0.3568 | **0.3586** |
| Orders flagged | 22.4% | 23.2% |
| Fraud caught (TP) | 9,381 | 9,565 |
| Fraud missed (FN) | 6,416 | 6,232 |
| False alarms (FP) | 22,492 | 23,450 |
| Genuine orders passed (TN) | 103,745 | 102,787 |
| Threshold | 0.14954 | 0.14132 |

## Verdict

**V2 is the better candidate under the PBI-18 rule, because it meets the recall floor and V1 does not.**
It is not a better ranking model in any meaningful way:

- It catches 184 more frauds for 958 more false alarms (about 5 extra false alarms per extra fraud).
- Its lower precision and F1 come from flagging more orders. PR-AUC, which does not depend on a threshold, is
  almost unchanged (+0.002).
- The country weakness found in PBI-24 is not addressed.

## Trade-offs

| | V1 | V2 |
| --- | --- | --- |
| Networks to fit (5 folds + final) | 6 | 30 |
| Training and evaluation time, this laptop | 59 s | 178–196 s |
| Explainability | low | lower |

**Open risk (reduced 2026-11-28, see below):** V2's training alone can exceed the **180-second** budget for the whole ETL (PBI-33b). Before it
joins the team runner, either train the five networks in parallel and re-measure, or agree to use V1 there.

## Reproducibility and MLflow

Two runs gave identical metrics, threshold and a byte-identical model file
(SHA-256 `126a6f959e7238c0e0d9e8323b6ea090354d730d9a3fce9e5111f7f77a53d6ee`).

| Item | Value |
| --- | --- |
| Experiment | `spbuy-titus-models` (id 7) |
| **V2 run ID** | **`ac0fd3ca2e4a4bcb8c89a76dfe066e89`** |
| Logged model | `models:/m-a8ce9b7fe809420a99282e2fde657804` |
| V1 run ID (preserved) | `b8692357c4324d5282c8026170174836` |
| Registry | not registered (PBI-22/26) |

Retrieval from an empty folder in isolated mode (Titus's laptop, 26 Nov 2026): **V2 PASS 10/10, V1 still PASS 10/10.**

```powershell
python -m scripts.train_titus_v1 --version v2 --data-dir data/raw --reference-dir data/processed/evaluation_proposal_v2 --artifact-dir data/processed/models/titus_v2/run1
```

```powershell
python scripts/retrieve_titus_v1.py http://spbuy-mlflow-env-1.eba-qfme5d22.us-east-1.elasticbeanstalk.com --version v2 --run-id ac0fd3ca2e4a4bcb8c89a76dfe066e89 --sha256 126a6f959e7238c0e0d9e8323b6ea090354d730d9a3fce9e5111f7f77a53d6ee
```

The sealed final test was not opened. AI-assisted implementation (Claude).

## Speed-up (2026-11-28, budget fix after review)

The five folds of V2's out-of-fold scoring are independent and every network has a fixed seed, so they can be fitted in
parallel with the same scores. A review (#388) showed that the first version started five worker processes on its own,
outside any budget the runner sets, each with its own native threads. It is now an explicit, opt-in budget:

- `evaluation_config["model_workers"]` (a positive whole number, default **1 = serial, no extra processes**). The
  caller (the runner or the ETL) sets how many workers one V2 task may use; V2 never raises it. Anything else is rejected.
- Each worker is limited to **one** native thread, so `model_workers=5` uses 5 threads in total, not 5 x the BLAS threads.
- Same model, settings, seeds and threshold rule.

| Check (real training partition, 665,486 rows) | Result |
| --- | --- |
| Out-of-fold scoring, serial (default) | 238 s |
| Out-of-fold scoring, `model_workers=5`, one thread per worker | 37 s |
| Precision at recall 0.61 and threshold | 0.2866 and 0.14132, unchanged (threshold differs by about 1e-16) |
| `tests/test_titus_v1.py` budget tests | default serial; `model_workers=2` gives identical metrics; 0, -1, 2.5, True and "2" are rejected |

Not yet done: a measurement of full V2 training under the runner's own CPU and memory budget with other tasks running
(the review asked for this). Until the runner passes `model_workers`, V2 runs serially, so the 180-second ETL budget
is **not** met by V2 alone (total about 3 to 4 minutes). Options the team can pick: the runner sets `model_workers`
for V2, or the ETL uses V1 only (about 1 minute). The alternative suggested in review, `n_jobs` inside the voting
ensemble, has the same budget question and was not adopted.
