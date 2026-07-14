"""Ensemble orchestrator (the 'one system' front door).

POST /score takes a transaction, fans out concurrently to all three model
services, collects their votes, and combines them into a single decision via
majority vote. Because httpx + FastAPI are OTel-instrumented, one /score call
produces ONE distributed trace: ensemble_score -> 3 model_inference spans.
"""
import asyncio
import logging
import os
from typing import Optional

import httpx
import numpy as np
import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel

from common import MODELS, ORCHESTRATOR_PORT, random_transaction
from telemetry import configure_telemetry

SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", "orchestrator")
configure_telemetry(SERVICE_NAME)

from opentelemetry import metrics, trace  # noqa: E402
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor  # noqa: E402
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor  # noqa: E402

# Instrument httpx BEFORE any AsyncClient is created (patches the transport).
HTTPXClientInstrumentor().instrument()

tracer = trace.get_tracer(__name__)
meter = metrics.get_meter(__name__)
log = logging.getLogger(SERVICE_NAME)

decision_counter = meter.create_counter("ensemble_decisions_total", unit="1",
                                         description="Final ensemble decisions, by outcome")

MODEL_URLS = {
    name: f"http://127.0.0.1:{cfg['port']}/predict" for name, cfg in MODELS.items()
}


class Transaction(BaseModel):
    features: Optional[list[float]] = None


app = FastAPI(title="orchestrator")
FastAPIInstrumentor.instrument_app(app)


async def _query_model(client: httpx.AsyncClient, name: str, url: str, features: list):
    resp = await client.post(url, json={"features": features}, timeout=5.0)
    resp.raise_for_status()
    return name, resp.json()


@app.get("/health")
def health():
    return {"status": "ok", "models": list(MODELS.keys())}


@app.post("/score")
async def score(txn: Transaction):
    features = txn.features
    if features is None:
        # Convenience: an empty body scores a random transaction.
        features = random_transaction(np.random.default_rng())

    with tracer.start_as_current_span("ensemble_score") as span:
        span.set_attribute("input.n_features", len(features))

        async with httpx.AsyncClient() as client:
            # Build the fan-out INSIDE the span so each request inherits its context.
            tasks = [
                _query_model(client, name, url, features)
                for name, url in MODEL_URLS.items()
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)

        votes, model_probs, probs, errors = {}, {}, [], []
        for item in results:
            if isinstance(item, Exception):
                errors.append(str(item))
                continue
            name, payload = item
            votes[name] = payload["vote"]
            model_probs[name] = payload["fraud_probability"]
            probs.append(payload["fraud_probability"])

        fraud_votes = sum(1 for v in votes.values() if v == "fraud")
        total_votes = len(votes)
        avg_prob = float(np.mean(probs)) if probs else 0.0
        decision = "fraud" if total_votes and fraud_votes > total_votes / 2 else "legit"

        span.set_attribute("final.decision", decision)
        span.set_attribute("votes.fraud", fraud_votes)
        span.set_attribute("votes.total", total_votes)
        span.set_attribute("ensemble.avg_probability", avg_prob)
        # Per-model breakdown on the root span: at a glance, which model said what.
        for name in MODELS:
            if name in votes:
                span.set_attribute(f"model.{name}.vote", votes[name])
                span.set_attribute(f"model.{name}.probability", model_probs[name])
            else:
                span.set_attribute(f"model.{name}.vote", "error")
        if errors:
            span.set_attribute("models.errored", len(errors))

        decision_counter.add(1, {"decision": decision})
        log.info("decision=%s fraud_votes=%d/%d avg_prob=%.3f votes=%s probs=%s",
                 decision, fraud_votes, total_votes, avg_prob, votes,
                 {k: round(v, 3) for k, v in model_probs.items()})

        return {
            "decision": decision,
            "fraud_votes": fraud_votes,
            "total_votes": total_votes,
            "avg_fraud_probability": avg_prob,
            "model_votes": votes,
            "errors": errors,
        }


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=ORCHESTRATOR_PORT, log_level="warning")
