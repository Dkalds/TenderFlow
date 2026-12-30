"""Pre-generación nocturna del resumen IA: con dobles, sin BD, sin proveedor y sin Redis.

Tres cosas que tienen que ser verdad para que la fase sirva de algo: escribe
**la misma clave** que la ruta leerá, no paga lo que ya está, y respeta el
presupuesto y la credencial.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock

import pytest

from api.routes.ask import ResumenRequest
from config import settings
from config.settings_resumen import ResumenPregenSettings
from llm.budget import LLMBudgetExceeded
from llm.providers import LLMAuthError, LLMModelUnavailableError
from scheduler.jobs import documentos_embeddings as job
from services.rag import resumen as svc

_DOC = {"id_externo": "EXP-1", "titulo": "SAP S/4", "importe": 100.0, "chunks": []}
_DOCUMENTOS = [{"id": 7, "status": "extracted", "created_at": "2026-09-01"}]
_FICHA_AT = "2026-09-10T00:00:00"
#: La clave exacta que calcula `POST /licitaciones/{id}/resumen`.
_CLAVE = svc.resumen_cache_key("EXP-1", "modelo-x", _DOC, _DOCUMENTOS, _FICHA_AT)


class _CacheFalsa:
    def __init__(self) -> None:
        self.datos: dict[str, Any] = {}
        self.ttls: dict[str, float] = {}

    def get(self, key: str) -> Any | None:
        return self.datos.get(key)

    def set(self, key: str, value: Any, ttl: float = 60.0) -> None:
        self.datos[key] = value
        self.ttls[key] = ttl


class TestPregenerarResumen:
    @pytest.fixture(autouse=True)
    def cache(self, monkeypatch: pytest.MonkeyPatch) -> _CacheFalsa:
        falsa = _CacheFalsa()
        monkeypatch.setattr("shared.cache.get_cache", lambda _ns="default": falsa)
        contexto = {"documentos": _DOCUMENTOS, "has_pliego_text": True, "truncated": False}
        monkeypatch.setattr(
            svc,
            "cargar_contexto_resumen",
            lambda id_externo: (contexto, dict(_DOC), _FICHA_AT) if id_externo == "EXP-1" else None,
        )
        return falsa

    @pytest.fixture(autouse=True)
    def llm(self, monkeypatch: pytest.MonkeyPatch) -> MagicMock:
        doble = MagicMock(side_effect=lambda **_kw: iter(["Resumen ", "generado"]))
        monkeypatch.setattr("llm.client.stream_llm_response", doble)
        return doble

    def test_escribe_la_clave_que_la_ruta_lee(self, cache: _CacheFalsa, llm: MagicMock) -> None:
        assert svc.pregenerar_resumen("EXP-1", model="modelo-x") == "generado"

        assert cache.datos == {_CLAVE: "Resumen generado"}
        assert cache.ttls[_CLAVE] == svc.RESUMEN_CACHE_TTL_SECONDS
        llm.assert_called_once()
        enviado = llm.call_args.kwargs
        assert enviado["mode"] == "resumen"
        assert enviado["question"] == svc.RESUMEN_QUESTION
        assert enviado["max_tokens"] == svc.RESUMEN_MAX_TOKENS
        assert enviado["model"] == "modelo-x"

    def test_entrada_vigente_no_llama_al_llm(self, cache: _CacheFalsa, llm: MagicMock) -> None:
        cache.datos[_CLAVE] = "ya estaba"

        assert svc.pregenerar_resumen("EXP-1", model="modelo-x") == "vigente"
        llm.assert_not_called()
        assert cache.datos[_CLAVE] == "ya estaba"

        # El modelo es parte de la clave: pre-generar con otro no calienta nada.
        assert svc.pregenerar_resumen("EXP-1", model="modelo-y") == "generado"
        llm.assert_called_once()

    def test_licitacion_inexistente(self, cache: _CacheFalsa) -> None:
        assert svc.pregenerar_resumen("NO-EXISTE", model="m") == "no_encontrada"
        assert cache.datos == {}

    @pytest.mark.parametrize("respuesta", ["  ", "La visita es obligatoria."])
    def test_una_respuesta_vacia_o_una_obligacion_sin_prueba_no_se_cachea(
        self, cache: _CacheFalsa, llm: MagicMock, respuesta: str
    ) -> None:
        llm.side_effect = lambda **_kw: iter([respuesta])
        assert svc.pregenerar_resumen("EXP-1", model="m") == "vacio"
        assert cache.datos == {}


@pytest.fixture()
def guard(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Fase habilitada, con caché compartida y candidatas fijas; devuelve el BudgetGuard."""
    monkeypatch.setattr(settings, "RESUMEN_PREGEN_ENABLED", True)
    monkeypatch.setattr(settings, "RESUMEN_PREGEN_MODEL", "modelo-x")
    monkeypatch.setattr("shared.cache.es_compartida", lambda _b: True)
    monkeypatch.setattr("shared.cache.get_cache", lambda _ns="default": _CacheFalsa())
    monkeypatch.setattr(job, "_candidatas_resumen", lambda _limit: ["A", "B", "C"])
    doble = MagicMock()
    monkeypatch.setattr("llm.budget.get_budget_guard", lambda: doble)
    return doble


@pytest.fixture()
def pregenerar(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    doble = MagicMock(return_value="generado")
    monkeypatch.setattr("services.rag.resumen.pregenerar_resumen", doble)
    return doble


def _intentadas(pregenerar: MagicMock) -> list[str]:
    return [c.args[0] for c in pregenerar.call_args_list]


class TestFaseResumenPregen:
    def test_apagada_por_defecto(self) -> None:
        assert settings.RESUMEN_PREGEN_ENABLED is False
        assert job._run_resumen_pregen_phase()["disabled"] == 1

    def test_sin_cache_compartida_no_gasta(self, monkeypatch, guard, pregenerar) -> None:
        monkeypatch.setattr("shared.cache.es_compartida", lambda _b: False)

        assert job._run_resumen_pregen_phase()["sin_cache_compartida"] == 1
        pregenerar.assert_not_called()

    def test_cuenta_cada_resultado(self, guard, pregenerar) -> None:
        pregenerar.side_effect = ["generado", "vigente", "vacio"]

        counts = job._run_resumen_pregen_phase(limit=3)

        assert (counts["generados"], counts["vigentes"], counts["vacios"]) == (1, 1, 1)
        assert counts["candidatas"] == 3
        assert [c.kwargs for c in pregenerar.call_args_list] == [{"model": "modelo-x"}] * 3
        assert guard.check.call_count == 3

    def test_presupuesto_agotado_corta_el_lote(self, guard, pregenerar) -> None:
        guard.check.side_effect = [None, LLMBudgetExceeded("daily", spent=5.0, limit=5.0)]

        counts = job._run_resumen_pregen_phase()

        assert _intentadas(pregenerar) == ["A"]
        assert counts["presupuesto_agotado"]

    @pytest.mark.parametrize(
        ("error", "clave"),
        [
            (LLMAuthError(model="modelo-x", status_code=401), "credencial_rechazada"),
            (LLMModelUnavailableError(model="modelo-x", status_code=410), "modelo_no_disponible"),
        ],
        ids=["credencial", "modelo_retirado"],
    )
    def test_un_rechazo_del_proveedor_corta_el_lote(
        self, guard, pregenerar, error: LLMAuthError | LLMModelUnavailableError, clave: str
    ) -> None:
        pregenerar.side_effect = error

        counts = job._run_resumen_pregen_phase()

        assert _intentadas(pregenerar) == ["A"]
        assert counts["error"] == 1
        assert str(error.status_code) in counts[clave]

    def test_un_fallo_suelto_no_para_el_resto(self, guard, pregenerar) -> None:
        pregenerar.side_effect = [RuntimeError("contexto roto"), "generado", "generado"]

        counts = job._run_resumen_pregen_phase()

        assert (counts["error"], counts["generados"]) == (1, 2)


class TestCandidatas:
    @pytest.fixture()
    def fuentes(self, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
        def _fijar(seguidas: list[str], calientes: Any, hoy: list[str]) -> None:
            monkeypatch.setattr(
                "db.resumen_pregen.licitaciones_seguidas_abiertas", lambda _l: seguidas
            )
            monkeypatch.setattr(job, "_ids_banda_caliente", MagicMock(side_effect=[calientes] * 2))
            monkeypatch.setattr(
                "db.resumen_pregen.licitaciones_publicadas_desde", lambda _d, _l: hoy
            )

        return _fijar

    def test_orden_de_prioridad_sin_repetidas(self, fuentes) -> None:
        fuentes(["S1", "S2"], ["S2", "C1"], ["H1", "C1"])

        assert job._candidatas_resumen(10) == ["S1", "S2", "C1", "H1"]
        assert job._candidatas_resumen(3) == ["S1", "S2", "C1"]

    def test_una_fuente_caida_no_tumba_las_demas(self, fuentes) -> None:
        fuentes(["S1"], RuntimeError("scoring caído"), ["H1"])

        assert job._candidatas_resumen(10) == ["S1", "H1"]


def test_el_modelo_por_defecto_es_el_de_la_ui() -> None:
    """Si difieren, la clave de caché no coincide y la fase no calienta nada."""
    assert (
        ResumenPregenSettings.model_fields["RESUMEN_PREGEN_MODEL"].default
        == ResumenRequest.model_fields["model"].default
    )
