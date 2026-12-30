"""El carril diario cae al ZIP mensual cuando el ATOM de PLACSP no avanza.

El feed ATOM dejó de publicar entradas nuevas el 2026-09-08 y cada pasada
terminaba en ``success`` con 0 avisos, mientras el ZIP del mismo mes sí se
regeneraba a diario. El healthcheck ya avisa; esto recupera el dato mientras tanto.

Los unitarios doblan los cursores con un diccionario y el mes con una función.
Los ``test_integration_*`` pasan por Postgres y por el conector bulk de verdad.
"""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
import requests

from config import settings
from config.settings import Settings
from scheduler import pipeline_carriles
from scheduler import respaldo_zip_placsp as rz
from scraper.connectors.base import ConnectorRunResult
from scraper.resilience import PlazoAgotadoError
from tests.empresas_comun import filas

_HOY = date(2026, 9, 24)
_CONGELADO = "2026-09-08T22:31:00+02:00"
_FIXTURE_ENTRY = Path(__file__).parent / "fixtures" / "placsp" / "07_adjudicacion_pyme.xml"


@pytest.fixture()
def eventos(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    registro = MagicMock()
    monkeypatch.setattr(rz, "record_event", registro)
    return registro


@pytest.fixture()
def cursores(monkeypatch: pytest.MonkeyPatch, eventos: MagicMock) -> dict[str, dict[str, Any]]:
    """``ingestion_cursors`` en memoria, con la misma firma que ``db.database``."""
    almacen: dict[str, dict[str, Any]] = {}

    def set_cursor(source: str, **campos: Any) -> None:
        almacen[source] = {"source": source, **campos}

    monkeypatch.setattr(rz, "get_cursor", almacen.get)
    monkeypatch.setattr(rz, "set_cursor", set_cursor)
    return almacen


@pytest.fixture()
def cursores_rotos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rz, "get_cursor", MagicMock(side_effect=ConnectionError("pooler caído")))


class _Meses:
    """Doble de la ingesta de un mes: apunta qué meses se pidieron."""

    def __init__(self, efecto: BaseException | None = None) -> None:
        self.pedidos: list[tuple[int, int]] = []
        self.efecto = efecto

    def __call__(self, year: int, month: int) -> dict[str, Any]:
        self.pedidos.append((year, month))
        if self.efecto is not None:
            raise self.efecto
        return {"year": year, "month": month, "status": "ok", "nuevas": 3}


def _pasada(meses: _Meses, **campos: Any) -> dict[str, Any]:
    pasada = {
        "cursor_antes": _CONGELADO,
        "cursor_despues": _CONGELADO,
        "fetch_failed": False,
        "umbral": 6,
        "hoy": _HOY,
    }
    return rz.tras_pasada_atom(**{**pasada, **campos}, correr_mes=meses)


def _acciones(meses: _Meses, n: int, **campos: Any) -> list[str]:
    return [_pasada(meses, **campos)["accion"] for _ in range(n)]


# Cuándo cae al ZIP


def test_la_sexta_pasada_parada_cae_al_zip_y_la_cuenta_vuelve_a_empezar(cursores):
    meses = _Meses()

    assert _acciones(meses, 5) == ["cuenta"] * 5
    assert meses.pedidos == []

    sexta = _pasada(meses)
    assert (sexta["accion"], sexta["meses"]) == ("respaldo", ["2026-09"])
    assert meses.pedidos == [(2026, 9)]

    assert _acciones(meses, 6) == ["cuenta"] * 5 + ["respaldo"]
    assert meses.pedidos == [(2026, 9)] * 2


def test_si_el_atom_avanza_la_cuenta_se_reinicia(cursores):
    meses = _Meses()
    nueva = "2026-09-24T10:00:00+02:00"
    _acciones(meses, 5)

    assert _pasada(meses, cursor_despues=nueva)["accion"] == "avanza"

    # Un ATOM que vuelve a pararse en otro instante empieza de cero.
    assert _acciones(meses, 5, cursor_antes=nueva, cursor_despues=nueva) == ["cuenta"] * 5
    assert meses.pedidos == []


def test_un_fetch_fallido_no_cuenta_como_atom_parado(cursores):
    """Caído no es congelado: el ZIP vive en el mismo host y fallaría igual."""
    meses = _Meses()
    _acciones(meses, 5)

    fallo = _pasada(meses, fetch_failed=True)

    assert (fallo["accion"], fallo["pasadas_sin_avance"]) == ("fallo_fetch", 5)
    assert _pasada(meses)["accion"] == "respaldo"


def test_sin_cursor_previo_no_hay_nada_que_comparar(cursores):
    meses = _Meses()

    assert _pasada(meses, cursor_antes=None)["accion"] == "sin_referencia"
    assert meses.pedidos == []


def test_umbral_cero_apaga_el_respaldo(cursores):
    meses = _Meses()

    assert _acciones(meses, 10, umbral=0) == ["desactivado"] * 10
    assert (meses.pedidos, cursores) == ([], {})


def test_un_domingo_sin_tanda_no_dispara_el_respaldo_ni_recorta_el_atom(cursores):
    """De la tanda del sábado a la del lunes, 11 pasadas de 4 h no avanzan; la 12.ª lee la nueva."""
    meses = _Meses()
    por_defecto = Settings.model_fields["PLACSP_ATOM_PASADAS_SIN_AVANCE_ZIP"].default

    assert _acciones(meses, 11, umbral=por_defecto) == ["cuenta"] * 11
    assert rz.presupuesto_atom_s(_CONGELADO, umbral=por_defecto) is None
    assert meses.pedidos == []


def test_el_umbral_por_defecto_sale_de_settings(cursores, monkeypatch):
    assert Settings.model_fields["PLACSP_ATOM_PASADAS_SIN_AVANCE_ZIP"].default == 14
    monkeypatch.setattr(settings, "PLACSP_ATOM_PASADAS_SIN_AVANCE_ZIP", 2)

    assert _acciones(_Meses(), 2, umbral=None) == ["cuenta", "respaldo"]


# Ventana del carril y trazas


def test_el_estado_se_escribe_antes_de_bajar_el_zip(cursores):
    """Si se apuntara después, una descarga que Actions mata a los 45 minutos
    dejaría la cuenta en N y cada pasada siguiente volvería a intentarlo."""

    class _Corte(BaseException):
        pass

    _acciones(_Meses(), 5)
    with pytest.raises(_Corte):
        _pasada(_Meses(efecto=_Corte()))

    meses = _Meses()
    assert _pasada(meses)["accion"] == "cuenta"
    assert meses.pedidos == []


def test_un_respaldo_roto_no_tumba_el_carril(cursores):
    _acciones(_Meses(), 5)

    resultado = _pasada(_Meses(efecto=RuntimeError("ZIP corrupto")))

    assert resultado["accion"] == "respaldo"
    assert resultado["resultados"] == [{"year": 2026, "month": 9, "status": "error"}]


def test_si_falla_leer_el_estado_el_carril_sigue(cursores_rotos):
    assert _pasada(_Meses())["accion"] == "error"


def test_el_respaldo_deja_traza_en_ops_events(cursores, eventos):
    _acciones(_Meses(), 6)

    (llamada,) = eventos.call_args_list
    assert llamada.args == ("placsp_atom_respaldo_zip",)
    assert llamada.kwargs["value"] == 1
    assert _CONGELADO in llamada.kwargs["detail"]
    assert "2026-09" in llamada.kwargs["detail"]


# Qué meses


@pytest.mark.parametrize(
    ("hoy", "desde", "esperado"),
    [
        (date(2026, 9, 24), "2026-09-08T22:31:00+02:00", [(2026, 9)]),
        # El hueco empezó el mes anterior: su ZIP trae la cola que falta.
        (date(2026, 10, 1), "2026-09-30", [(2026, 9), (2026, 10)]),
        # Más atrás no se va: un respaldo no es un backfill (scrape-bulk.yml).
        (date(2026, 10, 3), "2026-07-02T10:00:00Z", [(2026, 9), (2026, 10)]),
        (date(2026, 1, 2), "2025-12-31", [(2025, 12), (2026, 1)]),
        (date(2026, 9, 24), None, [(2026, 9)]),
        (date(2026, 9, 24), "basura", [(2026, 9)]),
    ],
)
def test_meses_de_respaldo(hoy, desde, esperado):
    assert rz.meses_de_respaldo(hoy, desde) == esperado


def test_tras_un_respaldo_el_siguiente_parte_de_su_fecha(cursores):
    """El día 1 el ZIP del mes nuevo está vacío; la cola del anterior, no."""
    meses = _Meses()
    _acciones(meses, 6, hoy=date(2026, 9, 30))
    assert meses.pedidos == [(2026, 9)]

    _acciones(meses, 6, hoy=date(2026, 10, 1))
    assert meses.pedidos == [(2026, 9), (2026, 9), (2026, 10)]


# Sitio para el ZIP en el step


def test_la_pasada_a_la_que_le_toca_el_zip_recorta_el_atom(cursores):
    """Recorrido completo del ATOM y ZIP no caben en el mismo step de 45 minutos."""
    meses = _Meses()
    topes = []
    for _ in range(6):
        topes.append(rz.presupuesto_atom_s(_CONGELADO, umbral=6))
        _pasada(meses)

    assert topes == [None] * 5 + [rz.PRESUPUESTO_ATOM_CON_RESPALDO_S]
    assert meses.pedidos == [(2026, 9)]
    # El ZIP ya corrió: la siguiente vuelve a tener el tope entero.
    assert rz.presupuesto_atom_s(_CONGELADO, umbral=6) is None


@pytest.mark.parametrize(
    ("cursor_antes", "umbral"),
    [
        (None, 6),  # sin cursor no hay nada que dar por parado
        (_CONGELADO, 0),  # respaldo apagado
        ("2026-09-20T10:00:00+02:00", 6),  # el cursor se movió: otro episodio
    ],
)
def test_si_no_toca_zip_el_atom_tiene_su_tope_entero(cursores, cursor_antes, umbral):
    cursores[rz.CURSOR_ESTADO] = {"last_seen_updated": _CONGELADO, "last_entry_id": "5"}

    assert rz.presupuesto_atom_s(cursor_antes, umbral=umbral) is None


def test_si_el_estado_no_se_lee_el_atom_tiene_su_tope_entero(cursores_rotos):
    assert rz.presupuesto_atom_s(_CONGELADO, umbral=6) is None


# El carril diario lo llama


def _carril(monkeypatch: pytest.MonkeyPatch, run_connector: Callable[..., Any]) -> dict[str, Any]:
    """El carril diario con *run_connector* y sin BD para las métricas."""
    monkeypatch.setattr("scraper.connectors.base.run_connector", run_connector)
    monkeypatch.setattr(
        "services.extraction_runs.record_run", lambda run_id: nullcontext(SimpleNamespace())
    )
    monkeypatch.setattr("observability.bind_run_context", lambda **kw: "run")
    monkeypatch.setattr("observability.alerts.notify", lambda *a, **kw: None)
    return pipeline_carriles.run_daily_pipeline(con_cierre=False)


def _pasada_del_zip(
    cursores: dict[str, dict[str, Any]], monkeypatch: pytest.MonkeyPatch, feed: MagicMock
) -> tuple[dict[str, Any], _Meses]:
    """El carril diario en la pasada a la que le toca el ZIP, con el feed que se le dé."""
    cursores[rz.CURSOR_ATOM] = {"last_seen_updated": _CONGELADO}
    cursores[rz.CURSOR_ESTADO] = {
        "last_seen_updated": _CONGELADO,
        "last_entry_id": str(settings.PLACSP_ATOM_PASADAS_SIN_AVANCE_ZIP - 1),
    }
    meses = _Meses()

    def run_connector(connector: Any) -> ConnectorRunResult:
        resultado = ConnectorRunResult(source_id="placsp")
        try:
            list(connector.fetch(cursores[rz.CURSOR_ATOM]))
        except Exception:
            resultado.fetch_failed = True
        return resultado

    monkeypatch.setattr("scraper.atom_live.iter_live_entries", feed)
    monkeypatch.setattr(rz, "_correr_mes", meses)
    return _carril(monkeypatch, run_connector), meses


def test_el_carril_diario_pasa_al_conector_el_tope_recortado(cursores, monkeypatch):
    feed = MagicMock(return_value=([], {"stopped_reason": "time_budget"}))

    _, meses = _pasada_del_zip(cursores, monkeypatch, feed)

    assert feed.call_args.kwargs["presupuesto_s"] == rz.PRESUPUESTO_ATOM_CON_RESPALDO_S
    assert meses.pedidos


def test_un_atom_que_no_da_ni_una_pagina_en_su_plazo_cae_al_zip(cursores, monkeypatch):
    """Sin esto la cuenta no avanzaba: tope corto y nada de ZIP en cada pasada."""
    feed = MagicMock(side_effect=PlazoAgotadoError("Página ATOM: plazo agotado"))

    resultado, meses = _pasada_del_zip(cursores, monkeypatch, feed)

    assert resultado["status"] == "error_fetch"
    assert resultado["respaldo_zip"]["accion"] == "respaldo"
    assert meses.pedidos


def test_un_atom_caido_no_cae_al_zip(cursores, monkeypatch):
    feed = MagicMock(side_effect=requests.ConnectionError("caído"))

    resultado, meses = _pasada_del_zip(cursores, monkeypatch, feed)

    assert resultado["respaldo_zip"]["accion"] == "fallo_fetch"
    assert meses.pedidos == []


def test_el_carril_diario_pasa_el_cursor_de_antes_y_el_de_despues(cursores, monkeypatch):
    despues = "2026-09-24T10:00:00+02:00"
    monkeypatch.setattr(rz, "cursor_atom_actual", MagicMock(side_effect=[_CONGELADO, despues]))
    tras = MagicMock(return_value={"accion": "cuenta"})
    monkeypatch.setattr(rz, "tras_pasada_atom", tras)
    monkeypatch.setattr(pipeline_carriles, "_run_post_ingestion_steps", lambda **kw: {})

    resultado = _carril(monkeypatch, lambda connector: ConnectorRunResult(source_id="placsp"))

    tras.assert_called_once_with(
        cursor_antes=_CONGELADO, cursor_despues=despues, fetch_failed=False
    )
    assert resultado["respaldo_zip"] == {"accion": "cuenta"}


# Recorrido real contra Postgres


def _zip_con_la_entry(tmp_path: Path) -> Path:
    """Un ZIP mensual mínimo: un feed ATOM con la entry del fixture dentro."""
    entry = _FIXTURE_ENTRY.read_text(encoding="utf-8").split("?>", 1)[1]
    feed = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">\n'
        "<title>licitacionesPerfilesContratanteCompleto3</title>\n"
        f"{entry}\n</feed>\n"
    )
    destino = tmp_path / "placsp_202609.zip"
    with zipfile.ZipFile(destino, "w") as zf:
        zf.writestr("licitacionesPerfilesContratanteCompleto3_20260924_040100.atom", feed)
    return destino


def test_integration_el_respaldo_ingiere_el_zip_sin_tocar_el_cursor_del_atom(
    db, tmp_path, monkeypatch
):
    db.set_cursor("placsp", last_seen_updated=_CONGELADO, etag='"e1"')
    descarga = MagicMock(return_value=_zip_con_la_entry(tmp_path))
    monkeypatch.setattr("scraper.bulk_downloader.download_month", descarga)
    # El cierre del lote (empresas, dedupe, eventos) no es lo que se mide aquí.
    monkeypatch.setattr("scraper.connectors.base._post_ingestion", lambda *a, **k: None)

    for _ in range(2):
        resultado = rz.tras_pasada_atom(
            cursor_antes=_CONGELADO,
            cursor_despues=_CONGELADO,
            fetch_failed=False,
            umbral=1,
            hoy=_HOY,
        )
        assert resultado["accion"] == "respaldo"
        assert resultado["resultados"][0]["status"] == "ok"

    assert [c.args for c in descarga.call_args_list] == [(2026, 9)] * 2
    # La clave acotada por el órgano del fixture (`ID_PLATAFORMA`, ADR-038).
    clave = "placsp:99000000000006:2026-PYME-0007"
    # Idempotente: dos respaldos, una fila y sus adjudicaciones una sola vez.
    assert filas("SELECT fuente FROM licitaciones WHERE id_externo = %s", clave) == [
        ("bulk_202609",)
    ]
    assert filas("SELECT COUNT(*) FROM adjudicaciones WHERE licitacion_id = %s", clave) == [(1,)]
    cursor_atom = db.get_cursor("placsp")
    assert (cursor_atom["last_seen_updated"], cursor_atom["etag"]) == (_CONGELADO, '"e1"')


def test_integration_el_estado_sobrevive_entre_pasadas(db):
    meses = _Meses()
    _acciones(meses, 3, umbral=4)

    estado = db.get_cursor(rz.CURSOR_ESTADO)
    assert (estado["last_seen_updated"], estado["last_entry_id"]) == (_CONGELADO, "3")
    assert meses.pedidos == []

    assert _pasada(meses, umbral=4)["accion"] == "respaldo"
    estado = db.get_cursor(rz.CURSOR_ESTADO)
    assert (estado["last_entry_id"], estado["last_modified"]) == ("0", _HOY.isoformat())
