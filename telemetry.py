"""Shared OpenTelemetry setup: traces, metrics, and logs over OTLP/HTTP.

Call ``configure_telemetry(service_name)`` once at process startup, BEFORE
creating spans/metrics or instrumenting frameworks. For short-lived scripts
(e.g. train.py) call ``shutdown_telemetry()`` before exit so batched telemetry
is flushed (it is also registered via ``atexit``).

All three signals are sent to the OTLP/HTTP endpoint in
``OTEL_EXPORTER_OTLP_ENDPOINT`` (default http://localhost:4318), which is what
the grafana/otel-lgtm container listens on.
"""
import atexit
import logging
import os

from opentelemetry import metrics, trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.sdk.resources import SERVICE_NAME, Resource

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter

from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter

_providers = {}
_shutdown_done = False


def configure_telemetry(service_name: str):
    base = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318").rstrip("/")
    resource = Resource.create(
        {
            SERVICE_NAME: service_name,
            "service.version": "1.0.0",
            "deployment.environment": "demo",
        }
    )

    # ---- Traces ----
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{base}/v1/traces"))
    )
    trace.set_tracer_provider(tracer_provider)

    # ---- Metrics (short interval so they appear during a live demo) ----
    interval = int(os.getenv("OTEL_METRIC_EXPORT_INTERVAL", "5000"))
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=f"{base}/v1/metrics"),
        export_interval_millis=interval,
    )
    meter_provider = MeterProvider(resource=resource, metric_readers=[reader])
    metrics.set_meter_provider(meter_provider)

    # ---- Logs (LoggingHandler stamps trace_id/span_id -> correlated logs in Loki) ----
    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(endpoint=f"{base}/v1/logs"))
    )
    set_logger_provider(logger_provider)
    root = logging.getLogger()
    root.addHandler(LoggingHandler(level=logging.INFO, logger_provider=logger_provider))
    root.setLevel(logging.INFO)

    _providers.update(tracer=tracer_provider, meter=meter_provider, logger=logger_provider)
    atexit.register(shutdown_telemetry)

    logging.getLogger(__name__).info(
        "OpenTelemetry configured for '%s' -> %s", service_name, base
    )
    return tracer_provider, meter_provider, logger_provider


def shutdown_telemetry():
    """Flush + shut down all three providers. CRITICAL for short-lived scripts."""
    global _shutdown_done
    if _shutdown_done:
        return
    _shutdown_done = True
    for key in ("tracer", "meter", "logger"):
        provider = _providers.get(key)
        if provider is None:
            continue
        for method in ("force_flush", "shutdown"):
            try:
                getattr(provider, method)()
            except Exception:
                pass
