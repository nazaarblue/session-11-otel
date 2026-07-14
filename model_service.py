"""Generic model microservice. One process serves one model.

Configured entirely by environment variables (set by run_all.py):
  MODEL_NAME         short key, e.g. "logreg" (used in span/metric attributes)
  MODEL_PATH         path to the joblib file to load
  PORT               port to serve on
  OTEL_SERVICE_NAME  telemetry service name (e.g. "model-logreg")

Exposes POST /predict -> {model, fraud_probability, vote}.
"""
import logging
import os
import time

import joblib
import numpy as np
import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel

from common import FRAUD_THRESHOLD, model_path
from telemetry import configure_telemetry

MODEL_NAME = os.getenv("MODEL_NAME", "logreg")
MODEL_PATH = os.getenv("MODEL_PATH", model_path(MODEL_NAME))
PORT = int(os.getenv("PORT", "8001"))
SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", f"model-{MODEL_NAME}")

# Telemetry first, then framework instrumentation and instruments.
configure_telemetry(SERVICE_NAME)

from opentelemetry import metrics, trace  # noqa: E402
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor  # noqa: E402

tracer = trace.get_tracer(__name__)
meter = metrics.get_meter(__name__)
log = logging.getLogger(SERVICE_NAME)

req_counter = meter.create_counter("model_requests_total", unit="1",
                                   description="Predictions served by this model")
vote_counter = meter.create_counter("model_fraud_votes_total", unit="1",
                                     description="Votes cast, by outcome")
latency_hist = meter.create_histogram("model_inference_duration_ms", unit="ms",
                                       description="Model inference latency")

if not os.path.exists(MODEL_PATH):
    raise SystemExit(f"Model file not found: {MODEL_PATH}. Run 'python train.py' first.")
model = joblib.load(MODEL_PATH)
log.info("Loaded model '%s' from %s", MODEL_NAME, MODEL_PATH)


class Transaction(BaseModel):
    features: list[float]


app = FastAPI(title=f"model-{MODEL_NAME}")
FastAPIInstrumentor.instrument_app(app)


@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL_NAME}


@app.post("/predict")
def predict(txn: Transaction):
    start = time.perf_counter()
    # This child span nests under the FastAPI server span (which is itself a
    # child of the orchestrator's httpx client span -> one trace end to end).
    with tracer.start_as_current_span("model_inference") as span:
        span.set_attribute("model.name", MODEL_NAME)
        span.set_attribute("input.n_features", len(txn.features))

        X = np.array(txn.features, dtype=float).reshape(1, -1)
        proba = float(model.predict_proba(X)[0][1])
        vote = "fraud" if proba >= FRAUD_THRESHOLD else "legit"

        span.set_attribute("fraud.probability", proba)
        span.set_attribute("vote", vote)

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        attrs = {"model.name": MODEL_NAME}
        req_counter.add(1, attrs)
        vote_counter.add(1, {**attrs, "vote": vote})
        latency_hist.record(elapsed_ms, attrs)

        log.info("model=%s vote=%s proba=%.3f latency=%.1fms",
                 MODEL_NAME, vote, proba, elapsed_ms)
        return {"model": MODEL_NAME, "fraud_probability": proba, "vote": vote}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
