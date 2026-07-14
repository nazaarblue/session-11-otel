"""Train the 3-model fraud ensemble, emitting OpenTelemetry telemetry.

Produces one trace ('train_ensemble' with a child 'train_model' span per model),
records per-model accuracy/F1/fit-time as metrics, logs progress, and saves each
fitted model to models/<name>.joblib for the model services to load.

Run once before starting the services:  python train.py
"""
import logging
import os
import time

import joblib
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import train_test_split

from common import MODELS, MODELS_DIR, RANDOM_STATE, make_dataset, model_path
from telemetry import configure_telemetry, shutdown_telemetry

configure_telemetry("trainer")

# Import instruments AFTER providers are set.
from opentelemetry import metrics, trace  # noqa: E402

tracer = trace.get_tracer(__name__)
meter = metrics.get_meter(__name__)
log = logging.getLogger("trainer")

acc_gauge = meter.create_gauge("training_accuracy", unit="1",
                               description="Test accuracy per model")
f1_gauge = meter.create_gauge("training_f1", unit="1",
                              description="Test F1 per model")
duration_hist = meter.create_histogram("training_duration_ms", unit="ms",
                                        description="Fit time per model")


def build_estimator(name: str):
    if name == "logreg":
        return LogisticRegression(max_iter=1000)
    if name == "rf":
        return RandomForestClassifier(n_estimators=100, random_state=RANDOM_STATE)
    if name == "gb":
        return GradientBoostingClassifier(random_state=RANDOM_STATE)
    raise ValueError(f"Unknown model: {name}")


def main():
    os.makedirs(MODELS_DIR, exist_ok=True)
    X, y = make_dataset()
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.25, random_state=RANDOM_STATE, stratify=y
    )

    with tracer.start_as_current_span("train_ensemble") as parent:
        parent.set_attribute("dataset.n_samples", len(X))
        parent.set_attribute("dataset.n_train", len(X_train))
        parent.set_attribute("models.count", len(MODELS))

        for name, cfg in MODELS.items():
            with tracer.start_as_current_span("train_model") as span:
                span.set_attribute("model.name", name)
                span.set_attribute("model.algo", cfg["algo"])

                est = build_estimator(name)
                start = time.perf_counter()
                est.fit(X_train, y_train)
                elapsed_ms = (time.perf_counter() - start) * 1000.0

                preds = est.predict(X_test)
                acc = float(accuracy_score(y_test, preds))
                f1 = float(f1_score(y_test, preds))

                span.set_attribute("train_duration_ms", elapsed_ms)
                span.set_attribute("accuracy", acc)
                span.set_attribute("f1", f1)

                attrs = {"model.name": name}
                acc_gauge.set(acc, attrs)
                f1_gauge.set(f1, attrs)
                duration_hist.record(elapsed_ms, attrs)

                path = model_path(name)
                joblib.dump(est, path)
                log.info("trained %s (%s): acc=%.3f f1=%.3f in %.0fms -> %s",
                         name, cfg["algo"], acc, f1, elapsed_ms, path)

    log.info("Training complete. Models saved under %s/", MODELS_DIR)


if __name__ == "__main__":
    try:
        main()
    finally:
        # Flush batched spans/logs + the metric reader before the process exits.
        shutdown_telemetry()
