"""Frescura por fuente de ingesta.

Un conector podía llevar semanas muerto con el job en verde: varios corren con
``continue-on-error: true`` y el último ``extraction_run`` global lo mantiene
fresco PLACSP. Sin BD: se inyectan el repositorio de salud y la memoria de avisos.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from observability import AlertLevel
from scheduler.healthcheck import _incorporar_frescura_fuentes, comprobar_frescura_fuentes
from scraper.connectors import REGISTERED_SOURCES, REGISTERED_SOURCES_BY_ID

AHORA = datetime(2026, 9, 3, 12, 0, tzinfo=UTC)
_DIA = 24


def _hace(horas: float) -> str:
    return (AHORA - timedelta(hours=horas)).isoformat()


def _fila(
    source: str, *, horas: float | None, status: str = "success", cursor: str | None = None
) -> dict[str, Any]:
    return {
        "source": source,
        "status": status,
        "last_success_at": None if horas is None else _hace(horas),
        "last_seen_updated": cursor,
    }


def _lote(source: str, *, horas: float, **campos: Any) -> dict[str, Any]:
    return {"source": source, "status": "running", "last_started_at": _hace(horas), **campos}


def _comprobar(
    *filas: dict[str, Any], sin: str = "", visto_hace: float = 0
) -> tuple[dict[str, Any], MagicMock]:
    """El chequeo con todas las fuentes frescas salvo ``filas``, que sustituyen a
    la suya, y sin fila para ``sin``. Todo aviso se vio hace ``visto_hace`` horas."""
    todas = {s.source_id: _fila(s.source_id, horas=1, cursor=_hace(1)) for s in REGISTERED_SOURCES}
    todas |= {fila["source"]: fila for fila in filas}
    todas.pop(sin, None)
    repo = MagicMock()
    repo.list_health.return_value = list(todas.values())
    visto_desde = MagicMock(return_value=_hace(visto_hace))
    return comprobar_frescura_fuentes(repo, ahora=AHORA, visto_desde=visto_desde), visto_desde


def _avisos(resultado: dict[str, Any]) -> dict[str, list[str]]:
    """Las listas del informe que no están vacías."""
    return {clave: v for clave, v in resultado.items() if clave != "fuentes" and v}


def test_el_inventario_declara_umbral_opcionalidad_y_antiguedad_del_dato() -> None:
    """La antigüedad del dato solo se vigila donde el cursor es una marca de
    tiempo: el resto guarda posiciones de paginación y sería una alarma permanente.
    """
    assert {s.source_id: (s.opcional, s.max_antiguedad_dato_hours) for s in REGISTERED_SOURCES} == {
        "placsp": (False, 96),
        "ted": (False, 168),
        "galicia_rss": (False, None),
        "euskadi_rss": (False, None),
        "pscp": (True, None),
        "tacrc": (True, None),
        "placsp_watched_company_awards": (True, 96),
        "placsp_agregadas": (True, 96),
        "placsp_menores": (True, 168),
        "placsp_consultas": (True, 168),
    }
    # 36 h son nueve ciclos de 4 h, el mismo número que ``--freshness-hours``.
    assert REGISTERED_SOURCES_BY_ID["placsp"].max_lag_hours == 36
    for source_id in ("ted", "galicia_rss", "euskadi_rss"):
        assert REGISTERED_SOURCES_BY_ID[source_id].max_lag_hours == 168
    for fuente in REGISTERED_SOURCES:
        # Un umbral sin motivo escrito se relaja hasta que deja de alertar.
        assert fuente.motivo.strip()
        assert fuente.max_lag_hours > 0
        # Solo una fuente retirada se queda sin conector.
        retirada = fuente.estado == "fuera_de_alcance"
        assert fuente.modulo.startswith("scraper.connectors.") is not retirada


@pytest.mark.parametrize(
    ("fila", "avisos", "detalle"),
    [
        pytest.param(
            _fila("placsp", horas=0.4, cursor=_hace(16 * _DIA)),
            {"sin_datos_nuevos": ["placsp"]},
            {
                "estado": "sin_datos_nuevos",
                "lag_hours": 0.4,
                "antiguedad_dato_hours": 384.0,
                "max_antiguedad_dato_hours": 96,
            },
            id="feed_congelado_con_runs_exitosos",
        ),
        pytest.param(
            # Del viernes a las 19:18 a leer, ya de madrugada, la tanda del lunes.
            _fila("placsp", horas=0.4, cursor=_hace(80)),
            {},
            {"estado": "fresca", "antiguedad_dato_hours": 80.0},
            id="domingo_sin_tanda",
        ),
        pytest.param(
            _fila("placsp", horas=0.4, cursor=_hace(2)),
            {},
            {"estado": "fresca", "antiguedad_dato_hours": 2.0},
            id="cursor_al_dia",
        ),
        pytest.param(
            # El ``<updated>`` del ATOM llega en hora peninsular.
            _fila("placsp", horas=0.4, cursor="2026-09-03T13:00:00.000+02:00"),
            {},
            {"antiguedad_dato_hours": 1.0},
            id="cursor_con_desfase_horario",
        ),
        pytest.param(
            # Se mide desde la medianoche UTC: un puente sin DOUE no es una parada.
            _fila("ted", horas=1, cursor="2026-08-30"),
            {},
            {"estado": "fresca", "antiguedad_dato_hours": 108.0},
            id="cursor_de_ted_sin_hora",
        ),
        pytest.param(
            _fila("placsp", horas=40, cursor=_hace(16 * _DIA)),
            {"atrasadas": ["placsp"]},
            {"estado": "atrasada", "lag_hours": 40.0},
            id="un_run_atrasado_tapa_la_lectura_del_dato",
        ),
        pytest.param(
            # Vale también sin umbral de dato: nunca ha visto un aviso.
            _fila("euskadi_rss", horas=1),
            {"sin_datos_nuevos": ["euskadi_rss"]},
            {"estado": "sin_datos_nuevos", "antiguedad_dato_hours": None},
            id="runs_exitosos_sin_cursor_jamas",
        ),
        pytest.param(
            _fila("galicia_rss", horas=1, cursor=_hace(30 * _DIA)),
            {},
            {"estado": "fresca"},
            id="descubrimiento_con_cursor_viejo",
        ),
        pytest.param(
            # Vale también sin umbral de dato: desde ahí no se lee nada nuevo.
            _fila("galicia_rss", horas=1, cursor=_hace(-30 * _DIA)),
            {"sin_datos_nuevos": ["galicia_rss"]},
            {"estado": "sin_datos_nuevos", "antiguedad_dato_hours": -720.0},
            id="cursor_posterior_a_hoy",
        ),
        pytest.param(
            _fila("ted", horas=1, cursor=_hace(-2)),
            {},
            {"estado": "fresca"},
            id="cursor_con_la_hora_peninsular_como_utc",
        ),
        pytest.param(
            _fila("placsp", horas=0.4, cursor="ayer por la tarde"),
            {"sin_datos_nuevos": ["placsp"]},
            {"antiguedad_dato_hours": None},
            id="cursor_ilegible",
        ),
        pytest.param(
            # Sin el cursor vivo basta la foto que dejó el run al terminar.
            {**_fila("placsp", horas=0.4), "cursor_value": _hace(16 * _DIA)},
            {"sin_datos_nuevos": ["placsp"]},
            {"antiguedad_dato_hours": 384.0},
            id="solo_la_foto_del_ultimo_run",
        ),
        pytest.param(
            # 40 h atrasan a PLACSP y no a Galicia: cada una contra su umbral.
            _fila("galicia_rss", horas=40, cursor=_hace(40)),
            {},
            {"estado": "fresca"},
            id="cada_fuente_contra_su_umbral",
        ),
        pytest.param(
            _fila("pscp", horas=None, status="disabled"),
            {"apagadas": ["pscp"]},
            {"estado": "apagada"},
            id="apagada_no_es_muerta",
        ),
        pytest.param(
            _fila("pscp", horas=100),
            {"atrasadas": ["pscp"]},
            {},
            id="una_apagada_que_vuelve_a_correr_se_mide",
        ),
        pytest.param(
            _fila("ted", horas=None, status="failed"),
            {"atrasadas": ["ted"]},
            {"lag_hours": None},
            id="ningun_run_exitoso",
        ),
        pytest.param(
            {"source": "ted", "status": "success", "last_success_at": "ayer"},
            {"atrasadas": ["ted"]},
            {},
            id="fecha_ilegible",
        ),
    ],
)
def test_frescura_de_una_fuente(
    fila: dict[str, Any], avisos: dict[str, list[str]], detalle: dict[str, Any]
) -> None:
    resultado, _ = _comprobar(fila)
    assert _avisos(resultado) == avisos
    entrada = resultado["fuentes"][fila["source"]]
    assert {clave: entrada[clave] for clave in detalle} == detalle


def test_todas_frescas_no_reporta_nada() -> None:
    resultado, _ = _comprobar()
    assert _avisos(resultado) == {}
    assert resultado["fuentes"]["placsp"]["estado"] == "fresca"


def test_sin_umbral_de_dato_el_cursor_no_se_mira() -> None:
    """PSCP recupera un backlog en orden ascendente: su cursor va atrasado a propósito."""
    resultado, _ = _comprobar(_fila("pscp", horas=1, cursor=_hace(90 * _DIA)))
    assert _avisos(resultado) == {}
    assert resultado["fuentes"]["pscp"]["estado"] == "fresca"
    assert "antiguedad_dato_hours" not in resultado["fuentes"]["pscp"]


@pytest.mark.parametrize(
    ("ausente", "avisos"),
    # Repetir en cada pasada que algo opcional nunca se configuró es ruido.
    [("placsp", {"sin_registro": ["placsp"]}), ("pscp", {})],
    ids=["obligatoria", "opcional"],
)
def test_una_fuente_sin_registro_solo_alerta_si_es_obligatoria(
    ausente: str, avisos: dict[str, list[str]]
) -> None:
    resultado, _ = _comprobar(sin=ausente)
    assert _avisos(resultado) == avisos
    assert resultado["fuentes"][ausente]["estado"] == "sin_registro"


def test_las_fuentes_bulk_efimeras_se_ignoran() -> None:
    """``bulk_YYYYMM`` es una fuente por mes reprocesado: no tiene SLA."""
    resultado, _ = _comprobar(_fila("bulk_202401", horas=9000))
    assert _avisos(resultado) == {}
    assert "bulk_202401" not in resultado["fuentes"]


@pytest.mark.parametrize(
    ("horas", "visto_hace", "avisos"),
    [
        pytest.param(25 * _DIA, 0, {"atrasadas": ["pscp"]}, id="recien_vista"),
        pytest.param(25 * _DIA, 24, {"atrasadas": ["pscp"]}, id="borde_de_la_ventana"),
        pytest.param(25 * _DIA, 24.1, {"atrasadas_ya_avisadas": ["pscp"]}, id="ya_avisada"),
        # La ventana cuenta desde que se ve el fallo, no desde el último éxito:
        # la que vuelve de estar apagada y falla lleva meses sin éxito.
        pytest.param(120 * _DIA, 0, {"atrasadas": ["pscp"]}, id="meses_sin_exito"),
    ],
)
def test_una_opcional_atrasada_avisa_durante_un_dia(
    horas: float, visto_hace: float, avisos: dict[str, list[str]]
) -> None:
    resultado, visto_desde = _comprobar(
        _fila("pscp", horas=horas, status="failed"), visto_hace=visto_hace
    )
    assert _avisos(resultado) == avisos
    assert resultado["fuentes"]["pscp"]["estado"] == "atrasada"
    # Si se recupera y vuelve a caer, la clave cambia y avisa de nuevo.
    visto_desde.assert_called_once()
    assert visto_desde.call_args.args == (f"healthcheck:fuente_atrasada:pscp:{_hace(horas)}",)


@pytest.mark.parametrize(
    "fila",
    [
        pytest.param(_fila("placsp", horas=25 * _DIA), id="obligatoria"),
        # Sin fecha de éxito no hay con qué fechar el fallo.
        pytest.param(_fila("pscp", horas=None, status="failed"), id="opcional_sin_ningun_exito"),
    ],
)
def test_las_demas_atrasadas_avisan_mientras_dure(fila: dict[str, Any]) -> None:
    resultado, visto_desde = _comprobar(fila, visto_hace=30 * _DIA)
    assert _avisos(resultado) == {"atrasadas": [fila["source"]]}
    visto_desde.assert_not_called()


@pytest.mark.parametrize(
    ("lote", "visto_hace", "avisos"),
    [
        (_lote("bulk_202610", horas=13), 0, {"lotes_interrumpidos": ["bulk_202610"]}),
        (
            _lote("bulk_202611", horas=21 * _DIA),
            25,
            {"lotes_interrumpidos_ya_avisados": ["bulk_202611"]},
        ),
        (_lote("bulk_202610", horas=12), 0, {}),
        (_lote("bulk_202610", horas=12.1), 0, {"lotes_interrumpidos": ["bulk_202610"]}),
        (_lote("bulk_202609", horas=30, status="success"), 0, {}),
        (
            _lote("placsp_watched_company_awards_bulk_202610", horas=13),
            0,
            {"lotes_interrumpidos": ["placsp_watched_company_awards_bulk_202610"]},
        ),
        # Un nombre cualquiera no es un mes; una fuente viva la delata su retraso.
        (_lote("conector_sin_registrar", horas=13), 0, {}),
        (_lote("ted", horas=13, last_success_at=_hace(1), last_seen_updated=_hace(1)), 0, {}),
    ],
    ids=[
        "acaba_de_morir",
        "ya_visto_hace_mas_de_un_dia",
        "borde_de_las_12_horas",
        "pasadas_las_12_horas",
        "terminado",
        "lote_de_otro_conector",
        "nombre_que_no_es_de_lote",
        "fuente_viva_en_marcha",
    ],
)
def test_lotes_interrumpidos(
    lote: dict[str, Any], visto_hace: float, avisos: dict[str, list[str]]
) -> None:
    resultado, _ = _comprobar(lote, visto_hace=visto_hace)
    assert _avisos(resultado) == avisos


def _incorporar(**chequeo: Any) -> tuple[list[Any], list[str], dict[str, Any], MagicMock]:
    """``(checks, warnings, info, notify)`` con ese resultado (o fallo) del chequeo."""
    checks: list[Any] = []
    warnings: list[str] = []
    info: dict[str, Any] = {}
    with (
        patch("scheduler.healthcheck.comprobar_frescura_fuentes", **chequeo),
        patch("scheduler.healthcheck.notify") as notificar,
    ):
        _incorporar_frescura_fuentes(checks, warnings, info)
    return checks, warnings, info, notificar


_SIN_AVISOS: dict[str, Any] = {"atrasadas": [], "apagadas": [], "sin_registro": [], "fuentes": {}}


def test_el_informe_avisa_de_un_lote_interrumpido() -> None:
    checks, warnings, _, notificar = _incorporar(
        return_value={
            **_SIN_AVISOS,
            "atrasadas_ya_avisadas": ["pscp"],
            "lotes_interrumpidos": ["bulk_202610"],
            "lotes_interrumpidos_ya_avisados": ["bulk_202611"],
        }
    )
    assert warnings == ["lote_interrumpido:bulk_202610"]
    assert {"name": "lotes_terminados", "ok": False} in checks
    assert {"name": "fuentes_frescas", "ok": True} in checks
    notificar.assert_not_called()


def test_el_informe_incluye_la_frescura_y_avisa() -> None:
    checks, warnings, info, notificar = _incorporar(
        return_value={
            **_SIN_AVISOS,
            "atrasadas": ["placsp"],
            "apagadas": ["pscp"],
            "sin_registro": ["ted"],
        }
    )
    assert warnings == ["fuente_atrasada:placsp", "fuente_sin_registro:ted"]
    assert {"name": "fuentes_frescas", "ok": False} in checks
    assert info["fuentes_frescura"]["apagadas"] == ["pscp"]
    notificar.assert_called_once()


def test_el_informe_avisa_de_una_fuente_sin_datos_nuevos() -> None:
    checks, warnings, _, notificar = _incorporar(
        return_value={**_SIN_AVISOS, "sin_datos_nuevos": ["placsp"]}
    )
    assert warnings == ["fuente_sin_datos_nuevos:placsp"]
    assert {"name": "fuentes_frescas", "ok": False} in checks
    notificar.assert_called_once()
    assert "placsp" in notificar.call_args.kwargs["body"]
    assert notificar.call_args.kwargs["sin_datos_nuevos"] == ["placsp"]
    # PLACSP es el corpus: parada no se avisa como un complemento.
    assert notificar.call_args.args[0] is AlertLevel.CRITICAL


def test_no_poder_medir_la_frescura_no_tumba_el_informe() -> None:
    checks, warnings, info, _ = _incorporar(side_effect=RuntimeError("sin BD"))
    assert warnings == ["fuentes_frescura_no_medida"]
    assert checks == [{"name": "fuentes_frescas", "ok": True}]
    assert "fuentes_frescura_error" in info
