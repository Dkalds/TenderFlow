"""Todas las superficies coinciden en qué expediente sigue abierto.

``shared/estados.py`` exporta la lista, pero cada llamante escribía su propio
fragmento SQL y el resumen contaba 0 activas donde el Radar listaba 12. Lo que se
fija aquí es la coherencia entre superficies: si cambia ``ESTADOS_CERRADOS``, se
mueven juntas o el test cae.
"""

from __future__ import annotations

import pytest

from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
from db.repositories.licitaciones import LicitacionRepository
from shared.dto import FiltrosLicitacion
from shared.estados import ESTADOS_CERRADOS, abierta_sql

# `ADM` es el abierto que una lista blanca se comía; `XYZ`, uno que la fuente aún
# no ha documentado.
_ABIERTOS = {"PUB", "EV", "CPM", "ADM", "XYZ", None}
_TERMINALES = {"RES", "ADJ", "ANUL", "AGR", "EJEC"}


@pytest.fixture()
def estados_db(db):
    """Un expediente por estado, todos con el mismo importe y el mismo plazo."""
    with db.connect() as conn:
        for estado in _ABIERTOS | _TERMINALES:
            conn.execute(
                "INSERT INTO licitaciones (id_externo, titulo, estado, fecha_publicacion, "
                "fecha_limite, fecha_extraccion, tecnologia, importe) VALUES (%s, 'Licitación', "
                "%s, '2026-07-02', '2027-01-01', '2026-07-30T00:00:00+00:00', 'SAP', 100000.0)",
                (f"EST-{estado}", estado),
            )


def _overview(hoy: str):
    return AggregateRepository().overview_para_hoy(
        LicitacionesFilters(),
        hoy_iso=f"{hoy}T00:00:00+00:00",
        limite_48h_iso=f"{hoy}T23:00:00+00:00",
        hace_24h_iso=f"{hoy}T00:00:00+00:00",
    )


def _puntuables(hoy: str) -> set[str]:
    return {row["id_externo"] for row in AggregateRepository().scoring_candidates(hoy_iso=hoy)}


def test_abierta_sql_admite_nulos_y_estados_no_documentados():
    predicado = abierta_sql()

    assert "IS NULL" in predicado
    for cerrado in ESTADOS_CERRADOS:
        assert f"'{cerrado}'" in predicado
    # Nunca enumera la apertura: el siguiente estado que publique la fuente quedaría fuera.
    for abierto in ("PUB", "EV", "ADM"):
        assert f"'{abierto}'" not in predicado
    assert abierta_sql("l.estado").startswith("(l.estado IS NULL")


def test_resumen_listado_y_ranking_cuentan_los_mismos_abiertos(estados_db):
    """Con el mismo importe y el plazo vivo en todas, lo único que decide es el estado."""
    abiertos = {f"EST-{estado}" for estado in _ABIERTOS}
    overview = _overview("2026-08-08")
    listados, _ = LicitacionRepository().list_paginated(
        FiltrosLicitacion(solo_abiertas=True), limit=50, with_total=False
    )

    assert overview["total_activas"] == overview["calientes_hoy"] == len(abiertos)
    assert {row["id_externo"] for row in listados} == abiertos
    assert _puntuables("2026-08-08") == abiertos


def test_el_ranking_ademas_exige_plazo_y_por_eso_puede_contar_menos(estados_db):
    """La única divergencia permitida, y es deliberada.

    El resumen responde «cuántas siguen vivas»; el ranking, «a cuántas puedo
    presentarme hoy», y todas vencen el 2027-01-01.
    """
    assert _puntuables("2027-06-01") == set()
    assert _overview("2027-06-01")["total_activas"] == len(_ABIERTOS)
