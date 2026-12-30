"""Tests del canary del catálogo NVIDIA NIM (scheduler/jobs/llm_models_canary)."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import MagicMock

import pytest

from llm.budget import BudgetGuard
from llm.client import AVAILABLE_MODELS, provider_for
from llm.providers import LLMAuthError, LLMModelUnavailableError
from scheduler.jobs import llm_models_canary
from scheduler.pipeline_pasos_impl import _run_llm_models_canary
from services.investigador.preguntas import RESERVA

NIM = [*(m for m in AVAILABLE_MODELS if provider_for(m) == "nvidia"), RESERVA]


class _Canary:
    """El canary con el catálogo y el chat de NIM simulados."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._mp = monkeypatch
        self.log = MagicMock()
        self.llamadas: list[dict[str, Any]] = []
        monkeypatch.setattr(llm_models_canary, "log", self.log)

    def con_presupuesto(self, diario: float, gastado: float = 0.0) -> BudgetGuard:
        guard = BudgetGuard(daily_limit_usd=diario, monthly_limit_usd=1000.0, mode="enforce")
        guard.record(gastado)
        self._mp.setattr("llm.budget.get_budget_guard", lambda: guard)
        return guard

    def __call__(
        self,
        catalogo: list[str] | Exception = NIM,
        chat: str | Exception = "ok",
        *,
        con_key: bool = True,
    ) -> dict[str, Any]:
        """``chat`` es lo que contesta cada modelo; ``""`` es un stream vacío, lo
        que devuelve el provider tras agotar reintentos por timeout o 5xx."""

        def _stream(
            system: str, messages: list[Any], model: str, api_key: str, **kwargs: Any
        ) -> Iterator[str]:
            self.llamadas.append({"model": model, **kwargs})
            if isinstance(chat, Exception):
                raise chat
            if chat:
                kwargs["usage_sink"].update({"input_tokens": 1000, "output_tokens": 2, "source": 0})
                yield chat

        fallo = catalogo if isinstance(catalogo, Exception) else None
        ids = [] if fallo else [{"id": m} for m in catalogo]
        respuesta = MagicMock(**{"json.return_value": {"data": ids}})
        self._mp.setattr("requests.get", MagicMock(return_value=respuesta, side_effect=fallo))
        self._mp.setattr("llm.providers.openai_provider.stream", _stream)
        self._mp.setattr("llm.client.provider_key_available", lambda _proveedor: con_key)
        return llm_models_canary.run()


@pytest.fixture
def canary(monkeypatch: pytest.MonkeyPatch) -> Callable[..., dict[str, Any]]:
    return _Canary(monkeypatch)


def test_catalogo_ok_y_chat_ok(canary):
    assert canary() == {
        "checked": len(NIM),
        "missing": [],
        "unserved": [],
        "unverified": [],
        "chat_checked": len(NIM),
        "chat_skipped": None,
        "error": None,
    }
    assert [c["model"] for c in canary.llamadas] == NIM
    # Petición mínima y sin traza de razonamiento (registro del cliente).
    assert all(c["max_tokens"] <= 16 for c in canary.llamadas)
    assert not any(v for c in canary.llamadas for v in c["chat_template_kwargs"].values())


def test_sin_key_se_queda_en_el_catalogo(canary):
    result = canary(con_key=False)

    assert canary.llamadas == []
    assert (result["checked"], result["chat_checked"]) == (len(NIM), 0)
    assert result["chat_skipped"] == "no_key"
    assert (result["missing"], result["error"]) == ([], None)


@pytest.mark.parametrize("con_key", [True, False])
def test_un_modelo_ausente_del_catalogo_se_reporta_y_no_gasta_chat(canary, con_key):
    """El hallazgo que este job existe para dar: deepseek-v4-pro llegó a EOL sin
    aviso y devolvió 410 seis días antes de que nadie lo viera."""
    result = canary(NIM[1:], con_key=con_key)

    assert result["missing"] == [NIM[0]]
    assert NIM[0] not in [c["model"] for c in canary.llamadas]


def test_un_fallo_de_red_es_error_y_no_ausente(canary):
    result = canary(OSError("DNS caído"))

    assert result["missing"] == []
    assert "DNS caído" in str(result["error"])


def test_modelo_listado_con_chat_404_falla_nombrandolo(canary):
    """El incidente del 2026-10-20: ``nemotron-3-super`` seguía en el catálogo
    y el chat daba 404; el canary dio ``llm_models_canary_ok``."""
    result = canary(chat=LLMModelUnavailableError(model=NIM[0], status_code=404))

    assert result["missing"] == NIM
    assert result["unserved"] == NIM
    final = canary.log.error.call_args_list[-1]
    assert final.args[0] == "llm_models_canary_models_missing"
    assert final.kwargs["models"] == NIM
    assert all(c.args[0] != "llm_models_canary_ok" for c in canary.log.info.call_args_list)


def test_stream_vacio_es_inconcluso_no_ausente(canary):
    """No es un modelo retirado, y no tumba el paso, pero se reporta aparte."""
    result = canary(chat="")

    assert (result["missing"], result["unserved"]) == ([], [])
    assert result["unverified"] == NIM


def test_key_rechazada_no_marca_modelos_ausentes(canary):
    result = canary(chat=LLMAuthError(model=NIM[0], status_code=401))

    assert result["chat_skipped"] == "auth_rejected"
    assert result["missing"] == []


def test_respeta_el_presupuesto_en_enforce(canary):
    """Con el tope agotado en ``enforce`` no se abre ninguna petición, y el
    canary no lo toma por un modelo ausente."""
    canary.con_presupuesto(1.0, gastado=5.0)
    result = canary()

    assert canary.llamadas == []
    assert result["chat_skipped"] == "budget"
    assert result["missing"] == []


def test_el_chat_suma_al_gasto_del_guard(canary):
    guard = canary.con_presupuesto(100.0)
    canary()

    assert guard.spent("daily") > 0


@pytest.fixture
def _sin_ventana(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ejecuta el paso sin ``db.job_locks``: la cadencia no es lo que se prueba."""
    monkeypatch.setattr(
        "scheduler.pipeline_pasos_impl._run_periodic", lambda _name, _ttl, fn: fn() or "ok"
    )


def test_el_paso_lanza_nombrando_el_modelo_retirado(canary, _sin_ventana):
    """Un modelo ausente sale como fallo del paso: así llega el email, no solo el log."""
    canary(NIM[1:], con_key=False)
    with pytest.raises(RuntimeError, match=re.escape(NIM[0])):
        _run_llm_models_canary()


def test_el_paso_no_lanza_por_un_fallo_de_red(canary, _sin_ventana):
    canary(OSError("DNS caído"))
    assert _run_llm_models_canary() == "ok"
