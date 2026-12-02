"""PBI-20 (Elan, #167): MLflow wrapper so anyone can load V1 by run ID.

The saved V1 (`elan_v1.joblib`) is logged as an artifact, and `src/` is bundled with the
model, so a teammate needs only `mlflow` to load it: no clone of this branch.
predict() takes raw order columns and returns the fraud score and the 0/1 flag.
"""

import joblib
import mlflow.pyfunc
import pandas as pd

INPUT_COLUMNS = ["order_value", "num_items_ordered", "payment_method", "collect_type", "country_code"]


class ElanV1PyFunc(mlflow.pyfunc.PythonModel):
    def load_context(self, context):
        self.model = joblib.load(context.artifacts["elan_v1"])

    def predict(self, context, model_input, params=None):
        orders = pd.DataFrame(model_input)[INPUT_COLUMNS]
        scores = self.model.fraud_scores(orders)
        return pd.DataFrame({"fraud_score": scores,
                             "flag_for_review": (scores >= self.model.threshold).astype(int)})


def example_orders():
    """Made-up orders (no real IDs or customers) for the signature and the retrieval check."""
    return pd.DataFrame({
        "order_value": [3.5, 12.0, 48.9, 120.0, 7.25, 60.0],
        "num_items_ordered": [1.0, 2.0, 5.0, 1.0, None, 3.0],
        "payment_method": ["credit card", "cash", "credit card", "paypal", "cash", "brand-new-wallet"],
        "collect_type": ["delivery", "pickup", "pickup", "delivery", "delivery", "pickup"],
        "country_code": ["MY", "PH", "TH", "BD", "PK", "MY"],
    })
