"""Ratchet de escaneos sin cota alcanzables desde la analítica (ADR-023)."""

from __future__ import annotations

import pytest

from scripts.check_analytics_unbounded import _COTA_EN_SQL, _POR_IDENTIDAD, ALLOWLIST, sin_cota


def test_la_allowlist_es_exactamente_lo_que_queda_sin_cota():
    hallados = {f"{fichero}::{metodo}" for fichero, metodo in sin_cota()}
    nuevos = sorted(hallados - ALLOWLIST)
    assert not nuevos, (
        "métodos alcanzables desde api/routes/analytics.py que materializan sin "
        f"cota: {nuevos}. Agregá en SQL (ADR-023) o acotá con LIMIT."
    )
    resueltos = sorted(ALLOWLIST - hallados)
    assert not resueltos, f"la allowlist declara excepciones que ya no existen: {resueltos}."


@pytest.mark.parametrize(
    ("patron", "sql", "acota"),
    [
        (_COTA_EN_SQL, "SELECT * FROM licitaciones LIMIT %s", True),
        (_COTA_EN_SQL, "SELECT ccaa, COUNT(*) FROM licitaciones GROUP BY ccaa", True),
        (_COTA_EN_SQL, "SELECT id_externo, titulo FROM licitaciones", False),
        (_POR_IDENTIDAD, "SELECT * FROM t WHERE licitacion_id = %s", True),
        (_POR_IDENTIDAD, "SELECT * FROM t WHERE id_externo IN (%s, %s)", True),
        (_POR_IDENTIDAD, "SELECT * FROM t WHERE licitacion_id = ANY(%s)", True),
        # Una columna que no es de identidad no acota nada.
        (_POR_IDENTIDAD, "SELECT * FROM t WHERE ccaa = ANY(%s)", False),
        (_POR_IDENTIDAD, "SELECT * FROM t WHERE ccaa = %s", False),
    ],
)
def test_el_detector_reconoce_una_cota(patron, sql, acota):
    assert bool(patron.search(sql)) is acota
