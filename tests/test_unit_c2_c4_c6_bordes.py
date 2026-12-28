"""Cuatro ramas degradadas: para verlas a mano hay que romper algo.

El job de reintentos de webhooks es «advisory», la completitud por fuente tolera
el fallo, el export del pipeline resuelve la organización en un solo sitio y la
fecha imposible se corta en el conector.
"""

from __future__ import annotations

from collections.abc import Callable
from unittest.mock import Mock

import pytest

from scheduler.jobs import webhook_reintentos
from services.analytics import quality
from services.exports import render_pursuits_export
from shared.dates import es_fecha_plausible


@pytest.mark.parametrize(
    ("iso", "plausible"),
    [
        # Si no se puede leer el año, no se puede afirmar que sea plausible.
        *((iso, False) for iso in (None, "", "abc", "20", "no-es-fecha")),
        # `1899-12-30` es el cero de la epoch de Excel, no una adjudicación.
        *((iso, False) for iso in ("1899-12-30", "1970-01-01", "1989-12-31")),
        *((iso, True) for iso in ("1990-01-01", "2026-09-08", "2030-01-01")),
    ],
)
def test_fecha_plausible(iso: str | None, plausible: bool) -> None:
    assert es_fecha_plausible(iso) is plausible


# ── Reintento de webhooks ───────────────────────────────────────────────────


@pytest.fixture
def pendientes(monkeypatch: pytest.MonkeyPatch) -> Mock:
    doble = Mock(return_value=[])
    monkeypatch.setattr("db.repositories.webhooks.pendientes_de_reintento", doble)
    return doble


def test_una_tabla_sin_migrar_no_tumba_la_pasada(pendientes: Mock) -> None:
    pendientes.side_effect = RuntimeError('column "proximo_intento" does not exist')

    assert webhook_reintentos.run() == {"pendientes": 0, "entregadas": 0, "fallidas": 0}


def test_cuenta_entregadas_y_fallidas_con_un_tope_por_pasada(
    pendientes: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Drenar de golpe la cola de un día es una tormenta contra un endpoint que
    probablemente sigue caído."""
    pendientes.return_value = [{"id": 1}, {"id": 2}, {"id": 3}]
    monkeypatch.setattr("db.webhooks.reenviar", lambda e: e["id"] != 2)

    assert webhook_reintentos.run() == {"pendientes": 3, "entregadas": 2, "fallidas": 1}
    assert pendientes.call_args.kwargs["limit"] == webhook_reintentos.MAX_POR_PASADA


# ── Completitud por fuente ──────────────────────────────────────────────────


@pytest.fixture
def completitud(monkeypatch: pytest.MonkeyPatch) -> Mock:
    doble = Mock()
    monkeypatch.setattr("db.repositories.adjudicaciones.completitud_por_fuente", doble)
    return doble


def test_un_fallo_no_tumba_la_pantalla_de_calidad(completitud: Mock) -> None:
    completitud.side_effect = RuntimeError("BD caída")

    assert quality._adjudicaciones_por_fuente() == []


def test_los_porcentajes_son_por_fuente_y_no_una_media(completitud: Mock) -> None:
    """Un «57 % global» no describiría a ninguna de las fuentes."""
    completitud.return_value = [
        {
            "fuente": "placsp",
            "filas": 200,
            "con_n_ofertas": 200,
            "con_oferta_minima": 100,
            "con_oferta_maxima": 50,
            "con_es_pyme": 200,
        },
        {
            "fuente": None,
            "filas": 100,
            "con_n_ofertas": 0,
            "con_oferta_minima": 0,
            "con_oferta_maxima": 0,
            "con_es_pyme": 0,
        },
        # Sin filas no hay porcentaje que dar, ni división por cero.
        {"fuente": "vacia", "filas": 0, "con_n_ofertas": 0},
    ]

    placsp, sin_nombre = quality._adjudicaciones_por_fuente()
    assert (placsp.fuente, placsp.pct_n_ofertas, placsp.pct_oferta_maxima) == (
        "placsp",
        100.0,
        25.0,
    )
    assert (sin_nombre.fuente, sin_nombre.pct_n_ofertas) == ("(sin fuente)", 0.0)


# ── Export del pipeline ─────────────────────────────────────────────────────


@pytest.fixture
def export_rows(monkeypatch: pytest.MonkeyPatch) -> Mock:
    doble = Mock(return_value=[{"id": 1, "titulo": "Uno"}, {"id": 2, "titulo": "Dos"}])
    monkeypatch.setattr("db.repositories.pursuits.PursuitRepository.export_rows", doble)
    monkeypatch.setattr(
        "services.organizations.resolve_organization",
        lambda u, o=None, *, write=False: (7, "member"),
    )
    return doble


@pytest.mark.parametrize(
    ("formato", "es_su_tipo"),
    [
        ("csv", "text/csv; charset=utf-8".__eq__),
        ("excel", lambda tipo: tipo.endswith("spreadsheetml.sheet")),
    ],
    ids=["csv", "excel"],
)
def test_el_export_lleva_su_media_type_y_su_recuento(
    export_rows: Mock, formato: str, es_su_tipo: Callable[[str], bool]
) -> None:
    contenido, media_type, n = render_pursuits_export(1, formato=formato)
    assert es_su_tipo(media_type)
    assert n == 2
    assert isinstance(contenido, bytes)


def test_la_organizacion_del_export_la_resuelve_el_servicio(export_rows: Mock) -> None:
    """Un solo sitio decide con qué organización se lee (`test_organization_sql_isolation.py`)."""
    render_pursuits_export(1, formato="csv", status="ganada", limit=50)

    assert export_rows.call_args.args == (7,)
    assert {"status": "ganada", "limit": 50}.items() <= export_rows.call_args.kwargs.items()
