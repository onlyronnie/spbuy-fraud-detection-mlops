"""PBI-20 (Titus): MLflow wrapper so a teammate can load V1 by run ID with only mlflow installed.

predict() takes raw order columns and returns the fraud score and the 0/1 review flag, applying
the same threshold chosen at training time.
"""

import joblib
import mlflow.pyfunc
import pandas as pd

from src.ml.features import SOURCE_COLUMNS, build_features
from src.ml.models.titus_model import parts


class TitusV1PyFunc(mlflow.pyfunc.PythonModel):
    def load_context(self, context):
        self.saved = joblib.load(context.artifacts["titus_v1"])

    def predict(self, context, model_input, params=None):
        orders = pd.DataFrame(model_input)[list(SOURCE_COLUMNS)]
        pipeline, threshold = parts(self.saved)
        scores = pipeline.predict_proba(build_features(orders))[:, 1]
        return pd.DataFrame({"fraud_score": scores,
                             "flag_for_review": (scores >= threshold).astype(int)})


def probe_orders():
    """Made-up orders (no real IDs) used for the signature and the retrieval check."""
    return pd.DataFrame({
        "order_value": [3.5, 12.0, 48.9, 120.0, 7.25, 60.0],
        "num_items_ordered": [1.0, 2.0, 5.0, 1.0, float("nan"), 3.0],
        "payment_method": ["credit card", "payment on delivery", "online banking",
                           "paypal", "balance", "brand-new-wallet"],
        "collect_type": ["delivery", "pickup", "delivery", "delivery", "delivery", "pickup"],
        "country_code": ["MY", "PH", "TH", "BD", "PK", "MY"],
    })
