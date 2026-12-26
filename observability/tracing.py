"""Integración OpenTelemetry para trazado distribuido.

Opera en **modo NoOp** si ``OTEL_EXPORTER_OTLP_ENDPOINT`` no está configurado,
de forma que no hay overhead ni dependencias activas en instalaciones básicas.

Uso típico:
    # En el entrypoint principal:
    from observability.tracing import configure_tracing
    configure_tracing()

    # En el código a instrumentar:
    from observability.tracing import get_tracer

    with get_tracer(__name__).start_as_current_span("scraper.process_month"): ...
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Literal, Protocol

from observability.logging import get_logger

if TYPE_CHECKING:
    from opentelemetry.sdk.trace import ReadableSpan
    from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
    from opentelemetry.trace import Tracer

log = get_logger(__name__)

_configured = False
_noop = False


def configure_tracing(service_name: str | None = None) -> None:
    """Configura el TracerProvider global.

    Si ``OTEL_EXPORTER_OTLP_ENDPOINT`` no está configurado, instala un
    ``NoOpTracerProvider`` para que los spans sean no-ops con overhead mínimo.

    Idempotente — puede llamarse varias veces sin efecto.
    """
    global _configured, _noop

    if _configured:
        return

    from config import settings

    endpoint = settings.OTEL_EXPORTER_OTLP_ENDPOINT
    svc_name = service_name or settings.OTEL_SERVICE_NAME

    if not endpoint:
        # Sin endpoint configurado → modo NoOp (mínimo overhead)
        try:
            from opentelemetry import trace
            from opentelemetry.trace import NoOpTracerProvider

            trace.set_tracer_provider(NoOpTracerProvider())
        except ImportError:
            pass  # opentelemetry no instalado — silencio total
        _noop = True
        _configured = True
        log.debug("tracing_noop", reason="OTEL_EXPORTER_OTLP_ENDPOINT not set")
        return

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.trace.sampling import (
            ParentBased,
            TraceIdRatioBased,
        )

        resource = Resource.create({"service.name": svc_name})

        # ── Adaptive sampling (J4) ──────────────────────────────────────
        # Default: 1 % of traces sampled (low traffic baseline).
        # Error spans are ALWAYS exported via _ErrorForceFlushProcessor
        # (a SpanProcessor approach, since samplers run before status is set).
        base_ratio = float(getattr(settings, "OTEL_SAMPLE_RATIO", 0.01))

        # NOTE: Samplers fire before span.set_status(ERROR) is called, so
        # checking error status in should_sample() is not reliable.
        # Instead, we use a SpanProcessor that force-exports on error.
        ratio_sampler = TraceIdRatioBased(base_ratio)
        # ParentBased respects parent sampling decision; for root spans uses ratio.
        sampler = ParentBased(root=ratio_sampler)

        provider = TracerProvider(resource=resource, sampler=sampler)
        exporter = OTLPSpanExporter(endpoint=endpoint)
        batch_processor = BatchSpanProcessor(exporter)
        provider.add_span_processor(batch_processor)

        # ── ErrorAlwaysExportProcessor ──────────────────────────────────
        # Ensures that spans ending with ERROR status are exported even when
        # they were NOT selected by the ratio sampler (dropped spans).
        # We achieve this by adding a SimpleSpanProcessor with a filter wrapper.
        try:
            from opentelemetry.sdk.trace.export import SimpleSpanProcessor
            from opentelemetry.trace import StatusCode as _StatusCode

            class _ErrorFilterExporter:
                """Exporter wrapper that only exports spans with ERROR status."""

                def __init__(self, inner: SpanExporter) -> None:
                    self._inner = inner

                def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
                    from opentelemetry.sdk.trace.export import SpanExportResult

                    error_spans = [
                        s
                        for s in spans
                        if getattr(getattr(s, "status", None), "status_code", None)
                        == _StatusCode.ERROR
                    ]
                    if error_spans:
                        return self._inner.export(error_spans)
                    return SpanExportResult.SUCCESS

                def shutdown(self) -> None:
                    pass

                def force_flush(self, timeout_millis: int = 30000) -> bool:
                    return True

            error_exporter = _ErrorFilterExporter(OTLPSpanExporter(endpoint=endpoint))
            provider.add_span_processor(SimpleSpanProcessor(error_exporter))
            log.debug("tracing_error_always_export_enabled")
        except Exception as _proc_exc:
            log.warning("tracing_error_processor_failed", error=str(_proc_exc))

        trace.set_tracer_provider(provider)
        _noop = False
        _configured = True
        log.info("tracing_configured", endpoint=endpoint, service=svc_name, sample_ratio=base_ratio)
    except ImportError as exc:
        log.warning(
            "tracing_import_error",
            error=str(exc),
            hint="Instala opentelemetry-sdk y opentelemetry-exporter-otlp-proto-http",
        )
        _noop = True
        _configured = True
    except Exception as exc:
        log.warning("tracing_setup_failed", error=str(exc))
        _noop = True
        _configured = True


class _ModuloTrace(Protocol):
    def get_tracer(self, name: str, /) -> Tracer: ...


# Módulo ``opentelemetry.trace`` resuelto una sola vez; ``False`` si no está
# instalado. Python no cachea los imports fallidos: sin esto, cada ``run_db`` de
# la imagen de la API (que no instala OTEL) recorría ``sys.path`` y lanzaba un
# ``ImportError``.
_otel_trace: _ModuloTrace | Literal[False] | None = None


def get_tracer(name: str) -> Tracer | _NoOpTracer:
    """Retorna un tracer de OpenTelemetry (o NoOp si no está configurado)."""
    global _otel_trace
    if _otel_trace is None:
        try:
            from opentelemetry import trace

            _otel_trace = trace
        except ImportError:
            _otel_trace = False
    if _otel_trace is False:
        return _NoOpTracer()
    return _otel_trace.get_tracer(name)


class _NoOpTracer:
    """Tracer vacío para cuando opentelemetry no está disponible."""

    def start_as_current_span(
        self, name: str, **_kwargs: object
    ) -> AbstractContextManager[_NoOpSpan]:
        return _NoOpSpan()


class _NoOpSpan:
    def __enter__(self) -> _NoOpSpan:
        return self

    def __exit__(self, *_: object) -> None:
        pass
