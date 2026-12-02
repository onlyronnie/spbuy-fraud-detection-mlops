"""PBI-25 (Elan, #185): V2 = V1 with ONE settings change, chosen from the PBI-24 diagnosis.

Diagnosis (docs/model_diagnostics/elan.md, training folds only): V1 ranks orders mostly by
country; inside each country its ranking is weak (PH AUC 0.602).

Try 1 (rejected on training folds): max_leaf_nodes 31 -> 127. Every measure got slightly
worse (precision 0.2864 vs 0.2886, PH AUC 0.596 vs 0.602): more room let trees fit noise.
Evidence: docs/evidence/elan_v2_gate_try1_leaves127.json. The selection split was not used.

Try 2 (this file): the opposite direction. min_samples_leaf 20 -> 200, so every split must be
backed by at least 200 orders. Within-country patterns that survive are less likely to be noise.

Everything else is identical to V1: the 5 PBI-06 inputs, encoding, class weighting, seed,
5 customer-grouped folds, worst-fold threshold rule at recall 0.60, and one selection scoring.
The same two pass rules apply (see the diagnosis doc).
"""

from src.ml.models.elan_v1 import SETTINGS as V1_SETTINGS
from src.ml.models.elan_v1 import fit_and_score

MODEL_VERSION = "elan-hgb-v2"
ARTIFACT_NAME = "elan_v2.joblib"
CHANGED = {"min_samples_leaf": 200}               # the one change (V1: 20)
SETTINGS = {**V1_SETTINGS, **CHANGED}


def train(request):
    """Shared contract entry point (same as V1, V2 settings)."""
    return fit_and_score(request, model_version=MODEL_VERSION, settings=SETTINGS,
                         artifact_name=ARTIFACT_NAME, metadata_name="elan_v2_metadata.json")
