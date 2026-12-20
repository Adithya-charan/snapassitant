"""OpenTelemetry for the backend: FastAPI request spans + an in-process ring buffer so a frontend failure can be
correlated with the backend spans that served it (same W3C trace id). Exports to OTLP only when
OTEL_EXPORTER_OTLP_ENDPOINT is set; nothing is sent anywhere otherwise."""
from __future__ import annotations

import threading
from collections import deque

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter, SpanExportResult

from app.config import get_settings

_buffer: deque = deque(maxlen=2000)
_lock = threading.Lock()
_ready = False


class RingExporter(SpanExporter):
    def export(self, spans) -> SpanExportResult:
        with _lock:
            for sp in spans:
                a = sp.attributes or {}
                _buffer.append({
                    "trace_id": format(sp.context.trace_id, "032x"), "span_id": format(sp.context.span_id, "016x"),
                    "name": sp.name, "status": sp.status.status_code.name,
                    "http_status": a.get("http.status_code") or a.get("http.response.status_code"),
                    "route": a.get("http.route"), "method": a.get("http.method") or a.get("http.request.method"),
                    "duration_ms": round((sp.end_time - sp.start_time) / 1e6, 1),
                    "exception": next((e.attributes.get("exception.type") for e in sp.events if e.name == "exception"), None),
                })
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass


def setup(app) -> None:
    global _ready
    if _ready:
        return
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    provider = TracerProvider(resource=Resource.create({"service.name": "resolveiq-backend"}))
    provider.add_span_processor(SimpleSpanProcessor(RingExporter()))
    s = get_settings()
    if s.otel_exporter_otlp_endpoint:
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter  # optional extra
            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=s.otel_exporter_otlp_endpoint)))
        except ImportError:
            pass  # exporter package not installed: ring buffer still works
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="health,telemetry/events")
    _ready = True


def spans_for(trace_id: str) -> list[dict]:
    with _lock:
        return [s for s in _buffer if s["trace_id"] == trace_id]


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx and ctx.trace_id else None


def recent(limit: int = 100) -> list[dict]:
    with _lock:
        return list(_buffer)[-limit:]
