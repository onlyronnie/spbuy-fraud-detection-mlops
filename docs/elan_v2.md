# PBI-25 — Elan V2 and the V1 comparison

Owner: **Elan** · Issues: #35 (PBI-25 Elan), #185 (T01), #186 (T02), #187 (T03), #197 (T04)
Status: **Ready for review (2026-11-26).** Builds on V1 (#359) and the diagnosis (#368).

| Piece | File |
| --- | --- |
| V2 entry point | `src/ml/models/elan_v2.py` (`train(request)`, reuses V1's procedure) |
| Training-fold check | `scripts/check_elan_v2_gate.py` |
| Training command | `scripts/train_elan_v2.py` |
| MLflow log / retrieval | `scripts/log_elan_v1.py --version v2`, `scripts/retrieve_elan_v1.py --version v2` |
| Tests | `tests/test_elan_v2.py` (3) |
| Evidence | `docs/evidence/elan_v2_gate_try1_leaves127.json`, `elan_v2_training_gate.json`, `elan_v2.json`, `elan_v2_mlflow.json` |

## What changed (one setting)

| | V1 | V2 |
| --- | --- | --- |
| `min_samples_leaf` | 20 | **200** |

Everything else is identical:
- the 5 PBI-06 inputs, encoding and `class_weight="balanced"`;
- seed 42 and the same 5 customer-grouped folds;
- the worst-fold threshold rule at recall 0.60;
- the other settings.

Both V1 and V2 entry points stay trainable for the ETL runner (#360).

## How V2 was chosen (training folds only)

The PBI-24 diagnosis (#368) found that V1 ranks orders mostly by country, with weak ranking inside a country (PH AUC 0.602).
Two pass rules were fixed **before** V2 was trained:
- precision at recall 0.60 must beat V1;
- PH within-country AUC must beat V1.

| Try | Change | Precision @0.60 | PH AUC | Overall AUC | Gate |
| --- | --- | --- | --- | --- | --- |
| V1 | — | 0.28862 | 0.60189 | 0.7860 | — |
| Try 1 | `max_leaf_nodes` 31 → 127 | 0.2864 | 0.596 | 0.7829 | **failed** (every measure worse) |
| **Try 2 = V2** | `min_samples_leaf` 20 → 200 | **0.28881** | **0.60310** | **0.7862** | passed (narrowly) |

Try 1 suggested that more room makes the trees fit noise, so try 2 went the opposite way: every leaf must hold at least 200 orders.
Try 1 never touched the selection split. The selection split was scored **once**, for V2 only, after it passed.

## V1 vs V2 on `base_selection_val_v1`

| | Recall | Precision | F1 | TP | FP | FN | TN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| V1 | **0.6070** | 0.2908 | **0.3932** | 9,589 | 23,388 | 6,208 | 102,849 |
| V2 | 0.6056 | **0.2910** | 0.3931 | 9,567 | 23,309 | 6,230 | 102,928 |
| V2 − V1 | −0.0014 | +0.0002 | −0.0001 | −22 | −79 | +22 | +79 |

Both meet the 0.60 floor.

## Trade-offs and verdict

- **V2 is not meaningfully better.** It raises 79 fewer false alarms but catches 22 fewer fraud orders.
  - Under the team rule (highest precision among models meeting the floor), V2 is ahead by **0.0002**.
  - V1's precision already varies by about ±0.003 between training folds (0.286–0.293), so this gap is within noise.
- **What V2 shows:** changing how the trees grow does not fix V1's weakness. Making them bigger hurt; making them more cautious changed almost nothing.
  - The limit is the **5 inputs**: they carry little fraud signal **inside** a country.
- **Next real step:** a new input. The order's day of week is the candidate, but it is a date feature that PBI-06 lists as deferred, so it needs Shajesh's approval first.
  - Customer history stays excluded by PBI-06.
- **For PBI-21:** I'll list both. V2 is the formal pick under the rule, with this note that V1 and V2 are practically equal.

## Reproducibility and MLflow

- Two V2 runs gave identical metrics and threshold (0.5763), and a model file that is **byte-identical in the same environment** (SHA-256 `a3f3e3e82cfa…`; Python 3.14.6, CloudPickle 3.1.3). About 74 s each.
- **Teammate reproduction (Veron, #369 review, 26 Nov 2026):** full rerun on his laptop gave the same threshold, metrics and every confusion count. His file SHA-256 is `1262af0d…a921`, because he uses Python 3.13.3 and CloudPickle 3.1.2. The model behaves the same; only the saved bytes differ. The team should agree one Python version before the interview, since MLflow warns that a 3.14 model may not load cleanly on 3.13 (it did load here).
- MLflow run **`dbde01e5547749c3bcecf7d29432b3b4`** in `spbuy-elan-models`, model `models:/m-93f1a4fae5474148b684442c6b0fee58`. Not registered (that is PBI-22).
- Retrieval from an empty folder (isolated Python, no repo code, no AWS keys): **PASS 10/10**. The V1 run was rechecked in the same session: 10/10.

```powershell
python -m scripts.check_elan_v2_gate --data-dir data/raw --reference-dir <refs> --evaluation-config config/model_evaluation.json
python -m scripts.train_elan_v2 --data-dir data/raw --reference-dir <refs> --evaluation-config config/model_evaluation.json --artifact-dir data/processed/models/elan_v2
python scripts/retrieve_elan_v1.py http://spbuy-mlflow-env-1.eba-qfme5d22.us-east-1.elasticbeanstalk.com --run-id dbde01e5547749c3bcecf7d29432b3b4 --version v2
```

The final-test split was never opened.
