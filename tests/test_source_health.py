"""SLA por fuente: frescura, latencia observada y degradación."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from services.source_health import fuentes_paradas, get_source_freshness


def test_source_freshness_exposes_latency_and_stale_cursor():
    now = datetime.now(UTC)
    health_rows = [
        {
            "source": "placsp",
            "status": "success",
            "last_success_at": (now - timedelta(hours=2)).isoformat(),
            "last_seen_updated": now.isoformat(),
            "cursor_updated_at": now.isoformat(),
            "fetched": 10,
            "parsed": 8,
            "discarded": 2,
            "errors": 0,
        },
        {
            "source": "pscp_cat",
            "status": "failed",
            "last_success_at": (now - timedelta(hours=80)).isoformat(),
            "last_seen_updated": "2026-06-19T00:00:00+00:00",
            "cursor_updated_at": (now - timedelta(hours=80)).isoformat(),
            "fetched": 0,
            "parsed": 0,
            "discarded": 0,
            "errors": 1,
        },
    ]
    latency = [
        {
            "fuente": "placsp",
            "fecha_actualizacion_fuente": now.isoformat(),
            "fecha_extraccion": (now + timedelta(hours=3)).isoformat(),
        }
    ]

    with (
        patch(
            "services.source_health.SourceHealthRepository.list_health",
            return_value=health_rows,
        ),
        patch(
            "services.source_health.SourceHealthRepository.latency_samples",
            return_value=latency,
        ),
    ):
        result = get_source_freshness()

    placsp = next(source for source in result.sources if source.source == "placsp")
    pscp = next(source for source in result.sources if source.source == "pscp_cat")
    assert placsp.detected_within_24h_pct == 100.0
    assert placsp.sample_size == 1
    assert not placsp.is_degraded
    assert pscp.is_degraded
    assert pscp.warning is not None
    assert result.healthy_sources_pct == 50.0


def _fila(source: str, status: str, exito_hace_h: float | None) -> dict[str, object]:
    ahora = datetime.now(UTC)
    return {
        "source": source,
        "status": status,
        "last_started_at": ahora.isoformat(),
        "last_success_at": (
            None if exito_hace_h is None else (ahora - timedelta(hours=exito_hace_h)).isoformat()
        ),
        "fetched": 0,
        "parsed": 0,
        "discarded": 0,
        "errors": 0,
    }


def _frescura(filas: list[dict[str, object]]):
    with (
        patch("services.source_health.SourceHealthRepository.list_health", return_value=filas),
        patch("services.source_health.SourceHealthRepository.latency_samples", return_value=[]),
    ):
        return get_source_freshness()


def test_los_lotes_historicos_no_cuentan_como_fuentes():
    """Un ``bulk_YYYYMM`` es la carga de un mes, no una fuente que vigilar.

    En producción había cuatro (uno fallido, dos «ejecutándose» desde hacía
    meses, uno terminado en septiembre) y dejaban la celda «Fuentes al día» en
    7 de 11 para siempre: un aviso que no se apaga deja de leerse.
    """
    result = _frescura(
        [
            _fila("placsp", "success", 2),
            _fila("bulk_202607", "failed", None),
            _fila("bulk_202608", "running", None),
            _fila("placsp_watched_company_awards_bulk_202606", "success", 300),
        ]
    )

    por_id = {s.source: s for s in result.sources}
    assert not por_id["placsp"].is_backfill
    for lote in ("bulk_202607", "bulk_202608", "placsp_watched_company_awards_bulk_202606"):
        assert por_id[lote].is_backfill, lote
        assert not por_id[lote].is_degraded, lote
    assert (result.healthy_sources, result.total_sources) == (1, 1)
    assert result.healthy_sources_pct == 100.0


def test_un_lote_fallido_conserva_su_estado():
    """Que no cuente no significa que se esconda: su estado viaja tal cual."""
    result = _frescura([_fila("bulk_202607", "failed", None)])

    assert result.sources[0].status == "failed"
    assert (result.healthy_sources, result.total_sources) == (0, 0)


def test_cada_fuente_se_mide_contra_el_sla_de_su_registro():
    """Las RSS regionales son semanales: 60 h sin run no es una degradación.

    El panel usaba 36 h para todas mientras el healthcheck —el que avisa— usa el
    ``max_lag_hours`` de cada una: Ops marcaba en rojo lo que nadie iba a alertar.
    """
    result = _frescura(
        [
            _fila("galicia_rss", "success", 60),
            _fila("placsp", "success", 60),
            _fila("conector_sin_registrar", "success", 60),
        ]
    )

    por_id = {s.source: s for s in result.sources}
    assert not por_id["galicia_rss"].is_degraded
    assert por_id["placsp"].is_degraded
    # Sin registro no hay SLA propio: se queda con el umbral del carril diario.
    assert por_id["conector_sin_registrar"].is_degraded


def _hace(horas: float) -> str:
    return (datetime.now(UTC) - timedelta(hours=horas)).isoformat()


def _con_dato(source: str, dato_hace_h: float) -> dict[str, object]:
    """Pasadas en verde hace un rato, con el último dato de hace ``dato_hace_h``."""
    return _fila(source, "success", 1) | {"last_seen_updated": _hace(dato_hace_h)}


def test_una_fuente_congelada_se_degrada_aunque_sus_pasadas_vayan_bien():
    """PLACSP del 2026-12-14 al 21: `success` cada 4 h con cero avisos leídos."""
    por_id = {
        s.source: s for s in _frescura([_con_dato("placsp", 24 * 7), _con_dato("ted", 24)]).sources
    }

    assert por_id["placsp"].is_degraded
    assert (por_id["placsp"].warning or "").startswith("Las pasadas van bien, pero los datos")
    assert not por_id["ted"].is_degraded


@pytest.mark.parametrize(
    ("exito_hace_h", "cambios", "empieza_por"),
    [
        # El cursor también se queda quieto cuando la que falla es la ingesta.
        (
            72,
            {"status": "failed"},
            "La última ingesta exitosa fue hace 72.0 horas. Los datos llegan hasta el ",
        ),
        (1, {"status": "failed"}, "Los datos llegan hasta el "),
        (
            1,
            {"status": "partial", "parsed": 120, "errors": 3},
            "La última pasada terminó con 3 avisos sin leer. Los datos llegan hasta el ",
        ),
    ],
    ids=["atrasada", "fallida", "parcial"],
)
def test_con_la_pasada_mal_no_se_dice_que_va_bien(
    exito_hace_h: float, cambios: dict[str, object], empieza_por: str
):
    """La causa va delante y la fecha hasta la que hay datos, siempre."""
    # Las fechas se calculan aquí: en los parámetros se fijarían al recolectar,
    # y con la suite entera por delante «72.0 horas» ya son 72.1.
    fila = _fila("placsp", "success", exito_hace_h) | {"last_seen_updated": _hace(72)} | cambios
    placsp = _frescura([fila]).sources[0]

    assert placsp.is_degraded
    assert (placsp.warning or "").startswith(empieza_por)


def test_fuentes_paradas_nombra_solo_las_del_corpus():
    """Un fin de semana sin publicar no es una parada, y un carril opcional
    parado no deja huecos en lo que ve el usuario."""
    filas = [
        _con_dato("placsp", 24 * 7),
        _con_dato("ted", 24 * 3),
        _con_dato("bulk_202610", 24 * 60),
    ]
    with patch("services.source_health.SourceHealthRepository.list_health", return_value=filas):
        paradas = fuentes_paradas()

    assert len(paradas) == 1
    assert "PLACSP" in paradas[0].nombre
    assert paradas[0].ultimo_dato == filas[0]["last_seen_updated"]


# ---------------------------------------------------------------------------
# Un `partial` que ingirió está al día
#
# `scraper/connectors/base.py` marca `partial` cualquier pasada con un aviso que
# no se pudo leer. Hasta 2026-11-08 sólo `success` renovaba `last_success_at`:
# una fuente con un aviso ilegible por pasada nunca renovaba el sello, y el
# healthcheck la daba por atrasada cada 6 h para siempre.
# ---------------------------------------------------------------------------


def _parcial(parsed: int, errors: int) -> dict[str, object]:
    fila = _fila("placsp", "partial", 2)
    fila.update(parsed=parsed, errors=errors)
    return fila


def test_un_parcial_con_ingesta_no_degrada_y_avisa_de_los_errores():
    fuente = _frescura([_parcial(parsed=120, errors=1)]).sources[0]

    assert not fuente.is_degraded
    assert fuente.errors == 1
    assert fuente.warning == "La última pasada terminó con 1 aviso sin leer."


def test_un_parcial_sin_ingesta_sigue_degradado():
    fuente = _frescura([_parcial(parsed=0, errors=40)]).sources[0]

    assert fuente.is_degraded


def _marcar(status: str, parsed: int) -> None:
    from db.repositories.source_health import SourceHealthRepository

    SourceHealthRepository().mark_completed(
        source="placsp",
        status=status,
        fetched=parsed,
        parsed=parsed,
        discarded=0,
        errors=0 if status == "success" else 1,
        cursor_value=None,
    )


def _ultimo_exito() -> str | None:
    from db.repositories.source_health import SourceHealthRepository

    fila = next(f for f in SourceHealthRepository().list_health() if f["source"] == "placsp")
    return None if fila["last_success_at"] is None else str(fila["last_success_at"])


def test_un_parcial_con_ingesta_renueva_last_success_at(tmp_db):
    _marcar("partial", parsed=120)

    assert _ultimo_exito() is not None


def test_un_parcial_sin_ingesta_no_renueva_last_success_at(tmp_db):
    _marcar("success", parsed=5)
    antes = _ultimo_exito()

    _marcar("partial", parsed=0)

    assert _ultimo_exito() == antes
