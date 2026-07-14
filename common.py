"""Shared configuration: model registry, synthetic data, and helpers.

Kept deliberately tiny so the whole system is easy to explain in a demo.
"""
import os

import numpy as np
from sklearn.datasets import make_classification

# --- Data / model config ---
N_FEATURES = 20          # transactions are 20-dim feature vectors
RANDOM_STATE = 42
FRAUD_THRESHOLD = 0.5    # a model votes "fraud" when P(fraud) >= this

# The three models that make up the ensemble. name -> (human algo label, service port).
MODELS = {
    "logreg": {"algo": "LogisticRegression", "port": 8001},
    "rf": {"algo": "RandomForestClassifier", "port": 8002},
    "gb": {"algo": "GradientBoostingClassifier", "port": 8003},
}

ORCHESTRATOR_PORT = 8000
MODELS_DIR = "models"


def model_path(name: str) -> str:
    return os.path.join(MODELS_DIR, f"{name}.joblib")


def make_dataset(n_samples: int = 4000):
    """Deterministic synthetic 'transaction fraud' dataset (~15% fraud)."""
    X, y = make_classification(
        n_samples=n_samples,
        n_features=N_FEATURES,
        n_informative=8,
        n_redundant=4,
        weights=[0.85, 0.15],
        random_state=RANDOM_STATE,
    )
    return X, y


def random_transaction(rng: np.random.Generator) -> list:
    """One random transaction feature vector (length N_FEATURES).

    Roughly matches the training distribution; ~30% of the time it is skewed
    toward the positive class so the demo produces a healthy mix of decisions.
    """
    vec = rng.normal(0.0, 1.0, size=N_FEATURES)
    if rng.random() < 0.3:
        vec += rng.normal(1.5, 0.5, size=N_FEATURES)
    return vec.tolist()
