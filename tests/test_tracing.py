"""Tests para observability/tracing.py — configuración y modo NoOp."""

from __future__ import annotations

from unittest.mock import MagicMock, patch


def _reset_tracing():
    """Resetea el estado del módulo de tracing para tests aislados."""
    import observability.tracing as tracing_mod

    tracing_mod._configured = False
    tracing_mod._noop = False


# ── configure_tracing en modo NoOp ────────────────────────────────────────────


def test_configure_tracing_noop_without_endpoint(monkeypatch):
    """Sin OTEL_EXPORTER_OTLP_ENDPOINT, configure_tracing activa modo NoOp."""
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    _reset_tracing()

    from observability.tracing import configure_tracing

    configure_tracing()

    import observability.tracing as tracing_mod

    assert tracing_mod._noop is True
    assert tracing_mod._configured is True


def test_configure_tracing_is_idempotent(monkeypatch):
    """configure_tracing se puede llamar múltiples veces sin efecto."""
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    _reset_tracing()

    from observability.tracing import configure_tracing

    configure_tracing()
    configure_tracing()  # segunda llamada — no debe lanzar

    import observability.tracing as tracing_mod

    assert tracing_mod._configured is True


# ── configure_tracing — ramas adicionales (idempotencia, ImportError) ────────


class TestConfigureTracing:
    """Lines 79-81, 89-174: configure_tracing branches."""

    def setup_method(self):
        import observability.tracing as t

        self._orig_configured = t._configured
        self._orig_noop = t._noop
        t._configured = False
        t._noop = False

    def teardown_method(self):
        import observability.tracing as t

        t._configured = self._orig_configured
        t._noop = self._orig_noop

    def test_idempotent(self):
        import observability.tracing as t

        t._configured = True
        t._noop = True
        t.configure_tracing()  # should return immediately
        assert t._noop is True

    def test_noop_mode_no_endpoint(self):
        import observability.tracing as t

        settings = MagicMock()
        settings.OTEL_EXPORTER_OTLP_ENDPOINT = ""
        settings.OTEL_SERVICE_NAME = "test"
        with patch("config.settings", settings):
            t.configure_tracing()
        assert t._configured is True
        assert t._noop is True

    def test_noop_mode_import_error(self):
        import observability.tracing as t

        settings = MagicMock()
        settings.OTEL_EXPORTER_OTLP_ENDPOINT = ""
        settings.OTEL_SERVICE_NAME = "test"

        import builtins as _builtins

        original_import = _builtins.__import__

        def mock_import(name, *args, **kwargs):
            if "opentelemetry" in name:
                raise ImportError("no otel")
            return original_import(name, *args, **kwargs)

        with patch("config.settings", settings):
            with patch("builtins.__import__", side_effect=mock_import):
                t.configure_tracing()
        assert t._configured is True
        assert t._noop is True

    def test_full_setup_import_error(self):
        import observability.tracing as t

        settings = MagicMock()
        settings.OTEL_EXPORTER_OTLP_ENDPOINT = "http://localhost:4318"
        settings.OTEL_SERVICE_NAME = "test-svc"

        import builtins as _builtins

        original_import = _builtins.__import__

        def mock_import(name, *args, **kwargs):
            if "opentelemetry" in name:
                raise ImportError("no otel sdk")
            return original_import(name, *args, **kwargs)

        with patch("config.settings", settings):
            with patch("builtins.__import__", side_effect=mock_import):
                t.configure_tracing()
        assert t._configured is True
        assert t._noop is True


# ── _NoOpTracer / _NoOpSpan ───────────────────────────────────────────────────


class TestNoOpTracerAndSpan:
    """Lines 182, 202, 205, 208: NoOp classes."""

    def test_noop_tracer(self):
        from observability.tracing import _NoOpSpan, _NoOpTracer

        tracer = _NoOpTracer()
        span = tracer.start_as_current_span("test")
        assert isinstance(span, _NoOpSpan)

    def test_noop_span_context_manager(self):
        from observability.tracing import _NoOpSpan

        span = _NoOpSpan()
        with span as s:
            assert s is span
