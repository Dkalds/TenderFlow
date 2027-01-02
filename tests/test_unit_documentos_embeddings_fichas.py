"""La fase de fichas no puede fallar entera y salir en verde, y el informe no se cae (pliegos.yml).

Sin BD ni red: se prueba cómo viaja un fallo desde el proveedor del LLM hasta el
exit code, y las ramas degradadas del informe y del mapa de páginas.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from config import settings
from llm import disponibilidad
from llm.budget import BudgetGuard, IAApagada, LLMBudgetExceeded
from llm.providers import LLMAuthError, LLMModelUnavailableError
from scheduler.jobs import documentos_embeddings
from scheduler.jobs.documentos_embeddings import (
    _paginas_del_documento,
    _run_facts_phase,
    facts_failed_systemically,
    report_cli,
    run_cli,
)
from services.puntuaciones_acta import EXTRACTION_VERSION

_MODELO = "nvidia/nemotron-3.5-super-vl-120b-a12b"
_RECHAZO = "El proveedor rechazó la API key (HTTP 401) para m: hay que rotarla"
_RETIRADO = "El proveedor no sirve el modelo m (HTTP 410): está retirado o no existe"
_TEXTO = "Criterios de adjudicación: precio 60 puntos, calidad 40 puntos."


def _facts(**over: Any) -> dict[str, Any]:
    return {"procesadas": 0, "error": 0, "disabled": 0, **over}


@pytest.mark.parametrize(
    ("counts", "sistemico"),
    [
        pytest.param(_facts(error=25), True, id="el-lote-entero"),
        pytest.param(_facts(procesadas=22, error=3), False, id="errores-sueltos"),
        # La corrida siguiente fallaría entera, aunque esta haya dejado fichas.
        pytest.param(
            _facts(procesadas=4, error=1, credencial_rechazada=_RECHAZO), True, id="credencial"
        ),
        pytest.param(
            _facts(procesadas=4, error=1, modelo_no_disponible=_RETIRADO), True, id="modelo"
        ),
        pytest.param(_facts(procesadas=6, aplazados=19), False, id="sin-tiempo"),
        pytest.param(_facts(), False, id="sin-pendientes"),
        pytest.param(_facts(disabled=1), False, id="desactivada"),
    ],
)
def test_que_es_un_fallo_de_infraestructura(counts: dict[str, Any], sistemico: bool) -> None:
    assert facts_failed_systemically(counts) is sistemico


# ── El bucle de la fase ─────────────────────────────────────────────────────


@pytest.fixture
def casan(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El casado con reglas de vigilancia va a la BD: por defecto no casa nada."""
    casado = MagicMock(return_value={})
    monkeypatch.setattr("services.watchlist_rules.abiertas_por_organizacion", casado)
    return casado


@pytest.fixture
def ingest() -> Iterator[MagicMock]:
    with patch("services.tech_signal.ingest_llm_technologies") as doble:
        yield doble


@pytest.fixture
def fichas(monkeypatch: pytest.MonkeyPatch, casan: MagicMock, ingest: MagicMock) -> MagicMock:
    """El repositorio de fichas, con la fase activada y un pliego legible por expediente."""
    monkeypatch.setattr(settings, "PLIEGO_FACTS_ENABLED", True)
    # Modelo NVIDIA de AVAILABLE_MODELS (la cadena real lo valida): el proveedor
    # que se sustituye abajo es el suyo.
    monkeypatch.setattr(settings, "PLIEGO_FACTS_MODEL", _MODELO)
    fichas = MagicMock()
    fichas.list_pending_licitaciones.return_value = ["EXP-1", "EXP-2", "EXP-3"]
    documentos = MagicMock()
    documentos.list_pages_by_licitacion.return_value = [
        {
            "documento_id": 1,
            "page_number": 1,
            "start_offset": 0,
            "tipo": "legal",
            "filename": "pcap.pdf",
            "texto": _TEXTO,
        }
    ]
    for destino, doble in (
        ("db.repositories.tender_fact_sheets.TenderFactSheetsRepository", fichas),
        ("services.rag.fact_sheet.TenderFactSheetsRepository", fichas),
        ("services.rag.fact_sheet.DocumentosRepository", documentos),
    ):
        monkeypatch.setattr(destino, lambda doble=doble: doble)
    # Como en producción sin Redis: de una en una y solo el lote de siempre.
    guardia = MagicMock()
    guardia.spent.return_value = 0.0
    guardia.compartido.return_value = False
    monkeypatch.setattr("llm.budget.get_budget_guard", lambda: guardia)
    fichas.guardia = guardia
    return fichas


@pytest.mark.parametrize(
    ("clase", "codigo", "clave", "nombra"),
    [
        (LLMAuthError, 401, "credencial_rechazada", "HTTP 401"),
        (LLMModelUnavailableError, 410, "modelo_no_disponible", _MODELO),
    ],
    ids=["credencial-rechazada", "modelo-retirado"],
)
def test_lo_que_se_repetiria_en_todo_el_lote_lo_corta_y_nombra_la_causa(
    fichas: MagicMock, ingest: MagicMock, clase: type, codigo: int, clave: str, nombra: str
) -> None:
    """Con la cadena real: ``stream_llm_response`` sin fallback y ``extract_fact_sheet``."""
    rechazo = clase(model=settings.PLIEGO_FACTS_MODEL, status_code=codigo)

    with patch("llm.providers.openai_provider.stream", side_effect=rechazo) as proveedor:
        counts = _run_facts_phase(limit=3)

    assert proveedor.call_count == 1
    assert (counts["procesadas"], counts["error"]) == (0, 1)
    assert f"HTTP {codigo}" in counts[clave] and nombra in counts[clave]
    assert len({"credencial_rechazada", "modelo_no_disponible"} & counts.keys()) == 1
    fichas.upsert.assert_called_once()
    guardada = fichas.upsert.call_args.kwargs
    assert guardada["status"] == "failed"
    assert f"HTTP {codigo}" in guardada["error_detail"]
    ingest.assert_not_called()
    assert facts_failed_systemically(counts) is True


@pytest.mark.parametrize("corte", [IAApagada(), LLMBudgetExceeded("monthly", 50.0, 50.0)])
def test_sin_ia_el_lote_se_aplaza_sin_errores(fichas: MagicMock, corte: LLMBudgetExceeded) -> None:
    """Ni el run sale en rojo ni las fichas se quedan ``failed``, que las manda al final de la cola."""
    with patch("services.rag.fact_sheet._extraer_de_seleccion", side_effect=corte) as extraer:
        counts = _run_facts_phase(limit=3)

    assert extraer.call_count == 1, "las otras dos ni se empiezan"
    assert (counts["error"], counts["aplazados"], counts["corte"]) == (0, 3, corte.motivo)
    fichas.upsert.assert_not_called()
    assert facts_failed_systemically(counts) is False


def test_un_fallo_normal_no_corta_el_lote(fichas: MagicMock) -> None:
    with patch(
        "services.rag.fact_sheet.extract_fact_sheet",
        side_effect=ValueError("El LLM no devolvió un objeto JSON"),
    ) as extraer:
        counts = _run_facts_phase(limit=3)

    assert extraer.call_count == counts["error"] == 3
    assert "credencial_rechazada" not in counts
    # Perder el lote entero es sistémico aunque nada lo cortara.
    assert facts_failed_systemically(counts) is True


def test_tras_tres_respuestas_vacias_sigue_otro_modelo_y_repite_las_tres(
    fichas: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    principal = settings.PLIEGO_FACTS_MODEL
    monkeypatch.setattr(disponibilidad, "_sondeos", {})
    monkeypatch.setattr(disponibilidad, "_vacias_seguidas", {})
    monkeypatch.setattr(disponibilidad, "sondear", lambda model: "ok")
    monkeypatch.setattr("llm.client.provider_key_available", lambda provider: True)
    pendientes = ["EXP-V1", "EXP-V2", "EXP-V3", "EXP-V4"]
    fichas.list_pending_licitaciones.return_value = list(pendientes)
    fichas.get.side_effect = lambda licitacion_id: {
        "licitacion_id": licitacion_id,
        "status": "extracted",
        "extraction_version": "v",
        "model": "m",
        "facts": {},
        "field_count": 0,
        "evidence_count": 0,
        "extracted_at": "2026-12-25T00:00:00+00:00",
        "updated_at": "2026-12-25T00:00:00+00:00",
    }

    # Una ficha sin ningún hecho comprobado queda fallida: el relevo tiene que leer uno.
    cita = {"documento_id": 1, "page_number": 1, "quote": _TEXTO}
    precio = {"name": "Precio", "description": "Precio", "confidence": 0.9, "evidence": [cita]}
    leido = json.dumps({"award_criteria": [precio]})
    with patch(
        "services.rag.fact_sheet.stream_llm_response",
        side_effect=lambda *_, model, **__: iter([] if model == principal else [leido]),
    ):
        counts = _run_facts_phase(limit=4)

    guardadas = [
        (c.kwargs["licitacion_id"], c.kwargs["status"], c.kwargs["model"] == principal)
        for c in fichas.upsert.call_args_list
    ]
    assert guardadas == [
        *((i, "failed", True) for i in pendientes[:3]),
        # Delante de lo que quedaba: son las de más demanda.
        *((i, "extracted", False) for i in pendientes),
    ]
    assert (counts["procesadas"], counts["error"]) == (4, 3)


def test_agotado_el_tope_de_reloj_no_se_empieza_otra_ficha(
    fichas: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # La fase arranca en 0 y cada ficha tarda 400 s. Solo el reloj del job:
    # ``time.monotonic`` global lo usan más módulos.
    reloj = iter([0.0, 0.0, 400.0, 800.0])
    monkeypatch.setattr(
        documentos_embeddings, "time", SimpleNamespace(monotonic=lambda: next(reloj))
    )
    with patch(
        "services.rag.fact_sheet.extract_fact_sheet", return_value=MagicMock(status="extracted")
    ) as extraer:
        counts = _run_facts_phase(limit=3, max_seconds=600)

    assert extraer.call_count == counts["procesadas"] == 2
    assert (counts["aplazados"], counts["error"]) == (1, 0)


def test_con_el_gasto_en_redis_lee_varias_a_la_vez_y_suma_el_extra(
    fichas: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "PLIEGO_FACTS_HILOS", 2)
    monkeypatch.setattr(settings, "PLIEGO_FACTS_EXTRA", 3)
    fichas.guardia.compartido.return_value = True
    fichas.list_pending_licitaciones.return_value = [f"EXP-{i}" for i in range(4)]
    juntas = threading.Barrier(2, timeout=10)

    def _lee(*_: Any, **__: Any) -> MagicMock:
        juntas.wait()  # de una en una se quedaría esperando y acabaría en error
        return MagicMock()

    with patch("services.rag.fact_sheet.extract_fact_sheet", side_effect=_lee):
        counts = _run_facts_phase(limit=1)

    assert (counts["procesadas"], counts["error"], counts["aplazados"]) == (4, 0, 0)
    kwargs = fichas.list_pending_licitaciones.call_args.kwargs
    assert (kwargs["limit"], kwargs["max_cerradas"]) == (4, 1)


@pytest.mark.parametrize("deja_de", ["quedar_medio_mes", "contar_en_redis"])
def test_el_extra_para_a_medio_mes_y_el_lote_de_siempre_no(
    fichas: MagicMock, monkeypatch: pytest.MonkeyPatch, deja_de: str
) -> None:
    monkeypatch.setattr(settings, "PLIEGO_FACTS_HILOS", 1)
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_MONTHLY", 50.0)
    fichas.guardia.compartido.return_value = True

    def _lee(licitacion_id: str, **_: Any) -> MagicMock:
        if licitacion_id == "EXP-1" and deja_de == "quedar_medio_mes":
            fichas.guardia.spent.return_value = 25.0
        elif licitacion_id == "EXP-1":
            fichas.guardia.compartido.return_value = False
        return MagicMock()

    with patch("services.rag.fact_sheet.extract_fact_sheet", side_effect=_lee) as extraer:
        counts = _run_facts_phase(limit=2)

    assert [c.args[0] for c in extraer.call_args_list] == ["EXP-1", "EXP-2"]
    assert (counts["procesadas"], counts["aplazados"]) == (2, 1)


def test_si_el_gasto_no_consta_el_lote_no_crece(fichas: MagicMock) -> None:
    fichas.list_pending_licitaciones.return_value = []
    assert _run_facts_phase(limit=3)["presupuesto_compartido"] is False
    assert fichas.list_pending_licitaciones.call_args.kwargs["limit"] == 3


@pytest.mark.parametrize(
    ("del_dia", "del_mes", "extra"), [(0.0, 24.9, 75), (0.0, 25.0, 0), (2.5, 2.5, 0)]
)
def test_sin_redis_el_lote_crece_si_el_gasto_consta_en_postgres(
    fichas: MagicMock, monkeypatch: pytest.MonkeyPatch, del_dia: float, del_mes: float, extra: int
) -> None:
    """El caso de GitHub Actions: no alcanza el Redis de la API, pero sí la base."""
    monkeypatch.setattr(settings, "REDIS_URL", "")
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_DAILY", 5.0)
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_MONTHLY", 50.0)
    monkeypatch.setattr(settings, "PLIEGO_FACTS_EXTRA", 75)
    monkeypatch.setattr("llm.budget._libro_de_gasto", lambda _gastos, _hoy: (del_dia, del_mes))
    guardia = BudgetGuard(daily_limit_usd=5.0, monthly_limit_usd=50.0)
    monkeypatch.setattr("llm.budget.get_budget_guard", lambda: guardia)
    fichas.list_pending_licitaciones.return_value = []

    assert _run_facts_phase(limit=25)["presupuesto_compartido"] is True
    assert fichas.list_pending_licitaciones.call_args.kwargs["limit"] == 25 + extra


@pytest.mark.parametrize(
    ("casado", "llegan"),
    [
        ({"return_value": {"EXP-R1": {1}, "EXP-R2": {2}}}, {"EXP-R1": {1}, "EXP-R2": {2}}),
        # Si el casado falla, el lote sale con el orden de antes.
        ({"side_effect": RuntimeError("scorer caído")}, {}),
    ],
    ids=["casan", "falla"],
)
def test_el_selector_recibe_lo_que_casa_con_reglas_y_la_espera_entre_reintentos(
    fichas: MagicMock,
    casan: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    casado: dict[str, Any],
    llegan: dict[str, set[int]],
) -> None:
    monkeypatch.setattr(settings, "PLIEGO_FACTS_REINTENTO_DIAS", 3)
    casan.configure_mock(**casado)
    fichas.list_pending_licitaciones.return_value = []

    counts = _run_facts_phase(limit=3)

    kwargs = fichas.list_pending_licitaciones.call_args.kwargs
    assert (kwargs["casan_regla"], kwargs["limit"], kwargs["reintento_dias"]) == (llegan, 3, 3)
    assert "puntos" in kwargs["terminos_de_criterios"], "sin ellos un anexo no rehace la ficha"
    assert counts["casan_regla"] == len(llegan)
    assert facts_failed_systemically(counts) is False


# ── Exit code y alerta ──────────────────────────────────────────────────────

_FETCH_SANO = {"extracted": 280, "error": 20, "skipped": 0, "unsupported": 0}
_FETCH_ROTO = {"extracted": 0, "error": 300, "skipped": 0, "unsupported": 0}


@pytest.mark.parametrize(
    ("facts", "fetch", "dice"),
    [
        pytest.param(_facts(error=25), _FETCH_SANO, "25 extracciones", id="todas-en-error"),
        pytest.param(
            _facts(error=1, credencial_rechazada=_RECHAZO), _FETCH_SANO, "HTTP 401", id="401"
        ),
        pytest.param(
            _facts(error=1, modelo_no_disponible=_RETIRADO), _FETCH_SANO, "HTTP 410", id="410"
        ),
        # El fetch ya devuelve 1 él solo; eso no puede tapar la alerta de fichas.
        pytest.param(_facts(error=25), _FETCH_ROTO, "25 extracciones", id="fetch-roto"),
        pytest.param(_facts(procesadas=22, error=3), _FETCH_SANO, None, id="sana"),
        pytest.param(_facts(disabled=1), _FETCH_SANO, None, id="desactivada"),
    ],
)
def test_el_workflow_sale_en_rojo_y_la_alerta_dice_por_que(
    facts: dict[str, Any], fetch: dict[str, int], dice: str | None
) -> None:
    resumen = {"fetch": fetch, "embed": {}, "facts": facts, "tech_signal": {}}
    with (
        patch("db.database.init_db"),
        patch.object(documentos_embeddings, "run", return_value=resumen),
        patch("observability.alerts.notify") as notify,
    ):
        codigo = run_cli()

    if dice is None:
        assert codigo == 0
        notify.assert_not_called()
    else:
        assert codigo == 1
        notify.assert_called_once()
        assert dice in notify.call_args.args[2]


@pytest.mark.parametrize("compartido", [True, False])
def test_si_no_consta_el_gasto_avisa_sin_poner_en_rojo(compartido: bool) -> None:
    facts = _facts(procesadas=25, presupuesto_compartido=compartido)
    with (
        patch("db.database.init_db"),
        patch.object(
            documentos_embeddings, "run", return_value={"fetch": _FETCH_SANO, "facts": facts}
        ),
        patch("observability.alerts.notify") as notify,
    ):
        assert run_cli() == 0
    assert ["gasto_ia_diario" in c.args[2] for c in notify.call_args_list] == (
        [] if compartido else [True]
    )


# ── Las actas ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("fallo", "compartido", "pide", "counts"),
    [
        # Sin gasto en Redis, solo el lote; un acta que falla no frena a las demás.
        (RuntimeError("PDF roto"), False, 3, {"error": 1, "ok": 2, "aplazados": 0}),
        (RuntimeError("PDF roto"), True, 6, {"error": 1, "ok": 2, "aplazados": 0}),
        # Esto les pasaría igual a todas.
        (LLMAuthError(model="m", status_code=401), False, 3, {"error": 1, "aplazados": 2}),
        (LLMBudgetExceeded("day", 1.0, 1.0), False, 3, {"sin_presupuesto": 1, "aplazados": 2}),
    ],
    ids=["suelto", "con-margen", "credencial", "presupuesto"],
)
def test_la_fase_de_actas_solo_se_corta_por_lo_que_afecta_a_todas(
    fichas: MagicMock,
    actas: MagicMock,
    fallo: Exception,
    compartido: bool,
    pide: int,
    counts: dict[str, int],
) -> None:
    fichas.guardia.compartido.return_value = compartido
    with patch("services.puntuaciones_acta.extraer_puntuaciones", side_effect=[fallo, "ok", "ok"]):
        assert documentos_embeddings._run_actas_phase(limit=3) == counts
    # A la hora en que corre, la PSCP pide que no se le descargue nada.
    actas.assert_called_once_with(
        extraction_version=EXTRACTION_VERSION, limit=pide, sin_prefijo="https://pscp.example/"
    )


@pytest.fixture
def actas(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Lo que da ``actas_de_mercado``, con un extra de tres y la PSCP fuera de su horario."""
    monkeypatch.setattr(settings, "PLIEGO_ACTAS_EXTRA", 3)
    monkeypatch.setattr(
        "scraper.actas_plataforma.prefijo_en_pausa", lambda: "https://pscp.example/"
    )
    repo = MagicMock()
    repo.actas_de_mercado.return_value = ["A", "B", "C"]
    monkeypatch.setattr(
        "db.repositories.puntuaciones_acta.PuntuacionesActaRepository", lambda: repo
    )
    return repo.actas_de_mercado


def test_las_actas_de_mas_paran_a_medio_mes_y_las_de_siempre_no(
    fichas: MagicMock, actas: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "PLIEGO_FETCH_HILOS", 1)
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_MONTHLY", 50.0)
    fichas.guardia.compartido.return_value = True

    def _lee(*_: Any, **__: Any) -> str:
        fichas.guardia.spent.return_value = 25.0
        return "ok"

    with patch("services.puntuaciones_acta.extraer_puntuaciones", side_effect=_lee):
        assert documentos_embeddings._run_actas_phase(limit=2) == {"ok": 2, "aplazados": 1}


# ── Ramas degradadas del informe y del mapa de páginas ──────────────────────


def test_un_fallo_leyendo_paginas_no_tumba_el_embedding() -> None:
    """Sin páginas la cita apunta al documento; sin chunks no hay cita."""
    repo = MagicMock()
    repo.inicios_de_pagina.side_effect = RuntimeError("columna page_number no existe")
    assert _paginas_del_documento(repo, 7) == []


@pytest.mark.parametrize("sin_v120", [False, True])
def test_el_informe_cuenta_lo_que_no_esta_en_la_version_vigente(
    monkeypatch: pytest.MonkeyPatch, sin_v120: bool
) -> None:
    """Sin la columna de versión (``v120`` sin aplicar) el informe sale igual, sin el reparto."""
    vigente = settings.EMBEDDING_VERSION
    repo = MagicMock()
    repo.status_counts.return_value = {"total": 0}
    repo.formato_counts.return_value = []
    repo.chunks_por_version.return_value = [
        {"version": vigente, "n": 900},
        {"version": "modelo-anterior", "n": 100},
    ]
    if sin_v120:
        repo.chunks_por_version.side_effect = RuntimeError('column "version" does not exist')
    monkeypatch.setattr("db.repositories.documentos.DocumentosRepository", lambda: repo)
    monkeypatch.setattr("shared.object_store.store_stats", lambda: None)

    with patch.object(documentos_embeddings, "log") as log:
        assert report_cli() == 0

    repartos = [
        (c.kwargs["pendientes"], c.kwargs["vigente"])
        for c in log.info.call_args_list
        if c.args[0] == "documentos_chunks_por_version"
    ]
    assert repartos == ([] if sin_v120 else [(100, vigente)])
