# OpenTelemetry for a multi-model ML system

A tiny, self-contained demo showing how **OpenTelemetry** gives you **centralized
observability** — traces, metrics, and logs in one place — for an ML system built
from **multiple models used together**.

**Scenario:** transaction fraud detection by an **ensemble**. Three scikit-learn
models (LogisticRegression, RandomForest, GradientBoosting) each run as their own
microservice. An **orchestrator** scores a transaction by fanning out to all three
and combining their votes.

The payoff: because FastAPI + httpx are OTel-instrumented, **one `/score` request =
one distributed trace** that follows the request across all four services — the
"multiple models, one system, one screen" moment.

```
send_traffic.py ──POST /score──► orchestrator ──httpx──► model-logreg (:8001)
                                  span:              ├──► model-rf     (:8002)
                                  ensemble_score     └──► model-gb     (:8003)
                                         │  traceparent propagated automatically
                                         ▼  OTLP/HTTP :4318 (traces + metrics + logs)
                                  grafana/otel-lgtm ──► Grafana :3000
                                  Tempo · Prometheus · Loki
```

## Prerequisites
- Docker (for the `grafana/otel-lgtm` backend)
- Python **3.11** recommended (reliable scikit-learn wheels)

## Setup

```powershell
cd otel-ml-demo

# 1) Start the observability backend (one container = traces + metrics + logs + Grafana)
docker compose up -d
docker logs lgtm            # wait ~15s; confirms it's ready (and prints any Grafana login)

# 2) Python env
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3) Point telemetry at the backend (this shell)
$env:OTEL_EXPORTER_OTLP_ENDPOINT = "http://localhost:4318"
$env:OTEL_METRIC_EXPORT_INTERVAL = "5000"
```

## Run the demo

```powershell
python train.py       # trains 3 models -> models/, emits TRAINING telemetry, then flushes
python run_all.py      # launches the 3 model services + orchestrator (Ctrl+C stops all)

# in a SECOND terminal (re-activate venv + re-set OTEL_EXPORTER_OTLP_ENDPOINT):
python send_traffic.py     # streams randomized transactions through the ensemble
```

Then open **Grafana at http://localhost:3000** → **Explore**:
- **Tempo** (traces): Search → click a trace → see `ensemble_score` fan out to 3 model spans.
- **Prometheus** (metrics): `model_inference_duration_ms_bucket`, `model_requests_total`,
  `model_fraud_votes_total`, `ensemble_decisions_total`, `training_accuracy`.
- **Loki** (logs): `{service_name="orchestrator"}` — each line carries a `trace_id`
  you can click to jump straight to the trace.

## Suggested 5–10 min narrative
1. **One backend.** `docker compose up -d`, open Grafana — a single place for all three signals.
2. **Training is observable too.** Run `train.py`; show the `train_ensemble` trace, the
   `training_accuracy` metric per model, and the training logs.
3. **The system runs.** `run_all.py` + `send_traffic.py` — three independent model services
   plus the orchestrator, now serving.
4. **The wow moment.** Tempo → open one trace → the waterfall shows one request crossing
   four services in a single trace.
5. **Metrics + correlated logs.** Per-model latency and vote distribution in Prometheus;
   click a `trace_id` in a Loki log line to jump back to its trace.
6. **(Optional) resilience.** Kill one model service, send more traffic, and show the
   degraded ensemble / error attributes in the trace.

## Quick check
With the services running:
```powershell
python smoke_test.py
```

## Files
| File | Role |
|------|------|
| `telemetry.py` | Shared OTel setup — traces, metrics, logs over OTLP/HTTP + flush-on-exit. |
| `common.py` | Model registry, synthetic dataset, feature helper. |
| `train.py` | Trains the 3 models; emits training telemetry. |
| `model_service.py` | Generic per-model FastAPI service (env-parameterized). |
| `orchestrator.py` | Ensemble gateway: fan-out + majority vote. |
| `run_all.py` | Subprocess launcher for the 4 services. |
| `send_traffic.py` | Load generator. |
| `smoke_test.py` | One-shot end-to-end assertion. |
| `docker-compose.yml` | The `grafana/otel-lgtm` backend. |

## Notes
- App services run as **local Python processes**; only the backend is containerized.
  Distributed tracing works identically — correlation is by `traceparent` header +
  shared collector, regardless of where processes run.
- OTel has two version tracks that must stay aligned: stable `1.39.1`
  (api/sdk/exporter) and instrumentation `0.60b1`. See `requirements.txt`.
