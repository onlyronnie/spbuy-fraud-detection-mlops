"""Titus's saved model: the fitted pipeline plus the threshold chosen on training data.

The shared runner and tracking code load the artifact with joblib and call predict() on it, so the
artifact must BE the model, not a dictionary holding it. predict() gives the 0/1 review flag at the
saved threshold, so the threshold travels with the file; predict_proba() gives the raw fraud score.
Inputs are the order-review features from src.ml.features.build_features().

The class lives here (not inside titus_v1.py) so that V1 and V2 share it and the saved file refers to
one stable module path.
"""

from sklearn.base import BaseEstimator, ClassifierMixin


class ThresholdedModel(ClassifierMixin, BaseEstimator):
    def __init__(self, pipeline, threshold, model_version=None):
        self.pipeline = pipeline
        self.threshold = threshold
        self.model_version = model_version

    @property
    def classes_(self):
        return self.pipeline.classes_

    def predict_proba(self, X):
        return self.pipeline.predict_proba(X)

    def predict(self, X):
        positive = list(self.classes_).index(1)
        return (self.predict_proba(X)[:, positive] >= self.threshold).astype(int)


def parts(saved):
    """(pipeline, threshold) from a saved artifact: the model object, or the older dictionary form."""
    if isinstance(saved, dict):
        return saved["pipeline"], saved["threshold"]
    return saved.pipeline, saved.threshold
