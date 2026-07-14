# Demo Guide — OpenTelemetry + Multi-Model Ensemble

A presenter's cheat-sheet for the live demo: what to run, where each signal shows
up in Grafana, and the gotchas that bite mid-demo. Everything here was verified
against the running `grafana/otel-lgtm` container.

---

## 1. The 60-second mental model

```
send_traffic.py ──POST /score──► orchestrator (:8000) ──httpx──► model-logreg (:8001)
                                  span: ensemble_score      ├──► model-rf     (:8002)
                                                            └──► model-gb     (:8003)
                                         │ traceparent header propagated automatically
                                         ▼ OTLP/HTTP :4318  (traces + metrics + logs)
                                  grafana/otel-lgtm  ──►  Grafana :3000
                                  (Tempo · Prometheus · Loki, one container)
```

- **3 models = 3 identical services** ([model_service.py](model_service.py)), differentiated only by env vars.
- The **orchestrator** fans out concurrently and combines votes by **majority vote**.
- Because FastAPI + httpx are auto-instrumented, **one `/score` = one distributed trace** across all 4 services.

---

## 2. Run order (PowerShell)

```powershell
cd c:\Users\NazaarMohammed\otel-ml-demo

# 1) Backend (once) — traces + metrics + logs + Grafana in one container
docker compose up -d
docker logs lgtm            # wait ~15s until ready

# 2) Python env
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt     # first time only

# 3) Point telemetry at the backend — REQUIRED IN EVERY NEW TERMINAL
$env:OTEL_EXPORTER_OTLP_ENDPOINT = "http://localhost:4318"

# 4) Train (emits training telemetry, writes models/)
python train.py

# 5) Launch the 4 services (Ctrl+C stops all)
python run_all.py

# 6) In a SECOND terminal: re-activate venv + re-set the env var above, then:
python send_traffic.py            # streams transactions; Ctrl+C to stop
#   python send_traffic.py -n 50 --delay 1
```

Grafana → **http://localhost:3000** → **Explore**.

---

## 3. Where each signal lives in Grafana

### Traces — Tempo
- Service `orchestrator` → open a trace → the `ensemble_score` waterfall fans out to 3 `model_inference` spans. **This is the "wow" moment.**
- Service `trainer` → `train_ensemble` span with 3 `train_model` children (accuracy / f1 / duration as attributes).

**Which model responded what** — click the root `ensemble_score` span → Attributes:

```
final.decision            fraud
votes.fraud               2
votes.total               3
ensemble.avg_probability  0.681
model.logreg.vote         fraud      model.logreg.probability  0.734
model.rf.vote             legit      model.rf.probability      0.402
model.gb.vote             fraud      model.gb.probability      0.907
```

Each child `model_inference` span also carries its own `model.name`, `vote`, `fraud.probability`.

### Metrics — Prometheus

> ⚠️ **Metric names carry a unit suffix in this otel-lgtm version.** The names below
> are the *actual* ones exposed. (The original README dropped the suffixes — use these.)

| Query | Meaning | Labels |
|-------|---------|--------|
| `model_requests_total` | predictions served per model | `model_name` |
| `model_fraud_votes_total` | votes cast, by outcome | `model_name`, `vote` |
| `ensemble_decisions_total` | final decisions, by outcome | `decision` |
| `model_inference_duration_ms_milliseconds_bucket` | per-model latency histogram | `model_name` |
| `training_accuracy_ratio` | test accuracy per model | `model_name` |
| `training_f1_ratio` | test F1 per model | `model_name` |
| `training_duration_ms_milliseconds_bucket` | fit-time histogram | `model_name` |

Useful expressions:
```promql
rate(model_requests_total[1m])                          # throughput per model
sum by (vote) (rate(model_fraud_votes_total[1m]))       # fraud vs legit vote rate
histogram_quantile(0.95,
  sum by (le,model_name) (rate(model_inference_duration_ms_milliseconds_bucket[1m])))  # p95 latency
training_accuracy_ratio                                  # one point per model per training run
```

### Logs — Loki

| Query | Shows |
|-------|-------|
| `{service_name="orchestrator"}` | each ensemble decision + per-model votes/probs |
| `{service_name="model-rf"}` | one model's individual votes |
| `{service_name="trainer"}` | training progress lines |
| `{deployment_environment="demo"}` | everything, all services |
| `{service_name="orchestrator"} \|= "decision=fraud"` | only fraud decisions |

Orchestrator log line now includes per-model probabilities:
```
decision=fraud fraud_votes=2/3 avg_prob=0.681 votes={'logreg':'fraud','rf':'legit','gb':'fraud'} probs={'logreg':0.734,'rf':0.402,'gb':0.907}
```

**Trace ⇄ Logs round trip:** every log line carries `trace_id`.
- In a **trace**, each span has a **"Logs for this span"** button → jumps to Loki filtered by that `trace_id`.
- In a **Loki** line, click the `trace_id` → jumps back to the trace.

---

## 4. Collection interval (verified)

- Metrics export **every 5 seconds**, not once a minute — measured 59 samples / 300s.
- otel-lgtm's Prometheus **ingests via OTLP push, not scraping**, so there is **no scrape-interval floor**. Resolution = the app's export interval.
- The 5s comes from the default in [telemetry.py](telemetry.py) (`OTEL_METRIC_EXPORT_INTERVAL`, default `5000`).
- To change it, set the env var **before launching services**:
  ```powershell
  $env:OTEL_METRIC_EXPORT_INTERVAL = "2000"   # 2s — snappier live
  python run_all.py
  ```
- If a graph *looks* coarse, it's Grafana's auto **step**: narrow the time range to
  **Last 5–15 min**, or set panel **Min step = 5s**.

---

## 5. Gotchas (the ones that break a live demo)

1. **Env var per terminal.** `OTEL_EXPORTER_OTLP_ENDPOINT` must be set in *every* shell
   that runs Python, *before* the process starts. Forget it → telemetry silently goes nowhere.
2. **`train.py` is short-lived.** It emits ONE metric data point then exits. Set Grafana
   to **Last 15 min** and run it right before demoing, or you'll see "No data" just because
   the time range misses that instant.
3. **Metric names have unit suffixes** (`_ratio`, `_milliseconds`) — see the table above.
   Using the plain names gives "No data."
4. **Restart services after editing code.** `run_all.py` loads code at startup; Ctrl+C and
   re-run to pick up changes.
5. **Ephemeral backend.** The container resets on removal. Uncomment the volumes in
   [docker-compose.yml](docker-compose.yml) to persist dashboards/data.

---

## 6. Suggested 5–10 min narrative

1. **One backend.** `docker compose up -d`, open Grafana — one place for all three signals.
2. **Training is observable too.** Run `train.py`; show the `train_ensemble` trace,
   `training_accuracy_ratio` per model, and the trainer logs.
3. **The system runs.** `run_all.py` + `send_traffic.py` — 3 model services + orchestrator.
4. **The wow moment.** Tempo → one trace → the waterfall crosses 4 services; the root span
   shows exactly which model voted what.
5. **Metrics + correlated logs.** Per-model latency and vote rate in Prometheus; click a
   `trace_id` in a Loki line to jump to its trace.
6. **(Optional) resilience.** Kill one model service, send more traffic — the ensemble
   degrades to 2 votes and the trace shows `models.errored` / `model.<name>.vote = error`.

---

## 7. File-by-file walkthrough

Ordered roughly the way you'd explain them to students — foundations first, then the
services, then the tooling around them.

### `telemetry.py` — the shared OTel setup
The one file every process imports first. `configure_telemetry(name)` wires up all
**three signals** (traces → Tempo, metrics → Prometheus, logs → Loki) to the same
OTLP/HTTP endpoint, and tags every signal with a `service.name`. `shutdown_telemetry()`
flushes batched data before exit — **critical for short-lived scripts** like `train.py`,
which would otherwise exit before anything is sent.
> Teaching point: observability is *configured once*, then the app code just uses normal
> spans/metrics/logs. Nothing below re-implements exporters.

### `common.py` — the shared vocabulary
The single source of truth: the `MODELS` registry (name → algo + port), the synthetic
fraud dataset (`make_dataset`), and helpers (`model_path`, `random_transaction`). Change
the model list here and the whole system follows.
> Teaching point: the "3 models" are just 3 entries in one dict — everything else loops over it.

### `train.py` — training, made observable
Trains LogisticRegression, RandomForest, GradientBoosting on the synthetic data, then
saves each to `models/*.joblib`. Emits a `train_ensemble` trace (one `train_model` child
per model) plus `training_accuracy` / `training_f1` / `training_duration_ms` metrics.
> Teaching point: **training is a first-class observable event**, not a black box you run
> offline — accuracy and fit-time land in the same Grafana as production traffic.

### `model_service.py` — one generic model service
A single FastAPI app that serves **any** model, parameterized entirely by env vars
(`MODEL_NAME`, `MODEL_PATH`, `PORT`). Exposes `POST /predict → {model, fraud_probability, vote}`
and records a `model_inference` span + per-model metrics on each call.
> Teaching point: "3 model microservices" is **one file run 3 ways** — the differences are
> configuration, not code.

### `orchestrator.py` — the ensemble front door
`POST /score` fans out **concurrently** (httpx + asyncio) to all three models, collects
their votes, and decides by **majority vote**. The `ensemble_score` span now records the
full per-model breakdown (`model.<name>.vote` / `.probability`) so you see who voted what
at a glance. Handles a downed model gracefully (`return_exceptions=True`).
> Teaching point: because httpx is instrumented, the `traceparent` header is propagated
> automatically — **the distributed trace is free**, no manual plumbing.

### `run_all.py` — the launcher
Starts the 3 model services + orchestrator as local subprocesses, each with its own env
vars, and stops them all on Ctrl+C. Fails fast if any child exits early or if models
aren't trained yet.
> Teaching point: distributed tracing works identically whether services are containers or
> local processes — correlation is by header + shared collector, not by deployment.

### `send_traffic.py` — the load generator
POSTs randomized transactions to the orchestrator in a loop (`-n` count, `--delay`).
Deliberately **not** instrumented, so the orchestrator's span is the clean trace root —
exactly one trace per request.
> Teaching point: leaving the caller uninstrumented is an intentional choice to keep the
> demo traces clean.

### `smoke_test.py` — the end-to-end check
Scores one transaction and asserts a valid response with all 3 votes present. Exits
non-zero on failure — a fast "is the whole system wired up?" check.

### Config & docs
| File | Role |
|------|------|
| `docker-compose.yml` | The `grafana/otel-lgtm` backend — Collector + Tempo + Prometheus + Loki + Grafana in one container. |
| `requirements.txt` | Pinned deps. OTel has **two version tracks** that must align: stable `1.39.1` (api/sdk/exporter) and instrumentation `0.60b1`. |
| `.gitignore` | Excludes `.venv/`, `models/`, `__pycache__/`, `.lgtm/`. |
| `README.md` | Setup + narrative (note: metric names there predate the unit suffixes — see §3). |
| `DEMO_GUIDE.md` | This presenter cheat-sheet. |
