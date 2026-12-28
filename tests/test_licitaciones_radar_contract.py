"""Lo que el Radar ("qué merece atención ahora") necesita de ``/api/v1/licitaciones``.

Que el orden por defecto devuelva lo más reciente primero, que el resumen
incluya la fecha límite —sin ella no hay urgencia que mostrar— y que los
expedientes ya cerrados no ocupen sitio en la bandeja.
"""

from __future__ import annotations

import pytest

from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
from db.repositories.licitaciones import LicitacionRepository
from shared.dto import FiltrosLicitacion
from tests.escenarios import sembrar_licitacion

# Corte de "plazo vivo": fijo, no `date.today()`, para que el resultado no
# dependa del día en que se corran.
_HOY = "2026-08-01"
_PLAZO_VIVO = "2026-12-01T00:00:00+00:00"

_TERMINALES = {"RES", "ADJ", "ANUL"}
#: Lo que no es un cierre documentado cuenta como abierto: `None` (un ``NOT IN``
#: sin COALESCE se lo comería en silencio), `ADM` y un código que PLACSP aún no
#: ha publicado. Con una lista blanca desaparecerían sin que nadie se entere.
_ABIERTOS = {"PUB", "EV", "ADM", "XYZ", None}


def _sembrar(id_externo: str, **campos: object) -> None:
    fila = {"tecnologia": "SAP", "estado": "PUB", "fecha_limite": _PLAZO_VIVO, **campos}
    sembrar_licitacion(id_externo, f"Licitación bandeja {id_externo}", **fila)


@pytest.fixture()
def por_estado(db) -> None:
    """Un expediente por estado, todos con el mismo plazo: solo decide el estado."""
    for estado in _TERMINALES | _ABIERTOS:
        _sembrar(f"EST-{estado}", estado=estado)


def _ids(filas: list[dict[str, object]]) -> set[object]:
    return {fila["id_externo"] for fila in filas}


def _de(estados: set[str | None]) -> set[str]:
    return {f"EST-{estado}" for estado in estados}


@pytest.mark.parametrize(
    ("sort", "esperados"),
    [
        (None, ["NEW", "MID", "OLD"]),
        # ``-fecha_publicacion`` es ascendente, al revés que ``-importe``: el orden
        # natural de una fecha es descendente. El Radar caía en esa trampa.
        ("fecha_publicacion", ["NEW", "MID", "OLD"]),
        ("-fecha_publicacion", ["OLD", "MID", "NEW"]),
    ],
)
def test_the_default_order_is_newest_first(db, sort, esperados):
    _sembrar("OLD", fecha_publicacion="2020-01-01", fecha_limite="2020-06-01T00:00:00+00:00")
    _sembrar("MID", fecha_publicacion="2023-01-01", fecha_limite="2023-06-01T00:00:00+00:00")
    _sembrar("NEW", fecha_publicacion="2026-07-01")

    items, _ = LicitacionRepository().list_paginated(limit=10, sort=sort, with_total=False)

    assert [row["id_externo"] for row in items] == esperados
    plazos = {row["id_externo"]: str(row["fecha_limite"])[:10] for row in items}
    assert plazos["NEW"] == "2026-12-01"


@pytest.mark.parametrize(
    ("filtros", "esperados"),
    [
        # Un expediente cerrado ya no admite oferta: ocupa sitio sin devolver nada.
        ({"solo_abiertas": True}, _ABIERTOS),
        # Con ``q`` el WHERE lo construye otra rama (`_list_fts`): el filtro va con él.
        ({"solo_abiertas": True, "q": "bandeja"}, _ABIERTOS),
        # Es opt-in: el resto de páginas siguen viendo el corpus entero.
        ({}, _ABIERTOS | _TERMINALES),
    ],
    ids=["solo abiertas", "con texto", "sin filtro"],
)
def test_only_open_tenders_leaves_out_the_terminal_states(por_estado, filtros, esperados):
    items, _ = LicitacionRepository().list_paginated(
        FiltrosLicitacion(**filtros), limit=10, with_total=False
    )

    assert _ids(items) == _de(esperados)


def test_the_api_exposes_the_open_only_filter_and_the_deadline(client, auth, por_estado):
    listed = client.get(
        "/api/v1/licitaciones", params={"limit": 50, "solo_abiertas": "true"}, headers=auth
    )

    assert listed.status_code == 200
    items = listed.json()["items"]
    assert _ids(items) == _de(_ABIERTOS)
    assert {item["fecha_limite"][:10] for item in items} == {"2026-12-01"}


def test_el_universo_puntuable_enumera_el_cierre_y_no_la_apertura(por_estado):
    """El ranking del Radar hereda el mismo criterio que su listado."""
    assert _ids(AggregateRepository().scoring_candidates(hoy_iso=_HOY)) == _de(_ABIERTOS)


def test_el_universo_puntuable_exige_plazo_por_vencer(db):
    """Estar abierta no basta: sin plazo vivo no hay nada a lo que presentarse.

    El estado solo no acota (el 91 % del corpus no está en estado terminal), y
    cargarlo entero en pandas dejaba a la API sin memoria.
    """
    _sembrar("PLAZO-VIVO")
    _sembrar("PLAZO-VENCIDO", fecha_limite="2026-07-15T00:00:00+00:00")
    _sembrar("PLAZO-AUSENTE", fecha_limite=None)

    assert _ids(AggregateRepository().scoring_candidates(hoy_iso=_HOY)) == {"PLAZO-VIVO"}


def test_el_universo_puntuable_acepta_el_filtro_de_tecnologia(db):
    """El filtro acota el universo, no el top-N ya cortado: con 13 licitaciones
    SAP vivas entre 1.643, la bandeja de SAP salía vacía."""
    _sembrar("TEC-SAP")
    _sembrar("TEC-MS", tecnologia="MICROSOFT")

    repo = AggregateRepository()
    solo_sap = repo.scoring_candidates(hoy_iso=_HOY, filters=LicitacionesFilters(tecnologia="SAP"))

    assert _ids(solo_sap) == {"TEC-SAP"}
    assert _ids(repo.scoring_candidates(hoy_iso=_HOY)) == {"TEC-SAP", "TEC-MS"}
