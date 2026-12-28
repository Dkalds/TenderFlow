"""Calidad de datos: completitud, formato de fecha, DLQ y reparto por organización.

Una fecha ``DD/MM/YYYY`` cuenta como completa pero no como ISO: son métricas distintas.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from services.analytics.quality import QualityResult, get_quality
from tests.analitica_comun import sembrar

# `schema_propio`: `_sembrar` suelta el CHECK ISO de `fecha_publicacion`.
pytestmark = [pytest.mark.usefixtures("tmp_db"), pytest.mark.schema_propio]

_FECHAS = ("2026-03-01T00:00:00+00:00", "2026-03-02", "31/12/2025", None)


def _sembrar(*fechas: str | None) -> None:
    """Una licitación por fecha.

    En producción el CHECK ISO es ``NOT VALID`` y conviven con él filas antiguas
    ``DD/MM/YYYY``: hay que soltarlo para poder sembrar el caso que se mide.
    """
    from db.connection import connect

    with connect() as c:
        c.execute(
            "ALTER TABLE licitaciones "
            "DROP CONSTRAINT IF EXISTS ck_licitaciones_fecha_publicacion_iso"
        )
    sembrar(
        *({"id_externo": f"Q{i}", "fecha_publicacion": f} for i, f in enumerate(fechas)),
        importe=1.0,
        cpv="72000000",
        estado="PUB",
        ccaa="Madrid",
    )


def _calidad(pendientes: int = 0) -> QualityResult:
    with patch("db.dlq.count_unresolved", return_value=pendientes):
        return get_quality()


def test_completitud_y_formato_de_fecha_son_metricas_distintas():
    _sembrar(*_FECHAS)
    res = _calidad(pendientes=7)

    assert res.total_records == 4
    assert res.pct_fecha == 75.0
    # La fecha nula queda fuera del denominador de formato.
    assert round(res.pct_fecha_iso, 1) == 66.7
    assert res.fechas_no_iso == 1

    por_columna = {c.columna: c.pct for c in res.completitud_columnas}
    assert por_columna["importe"] == 100.0
    assert por_columna["cpv"] == res.pct_cpv == 100.0
    assert por_columna["fecha_publicacion"] == 75.0
    assert por_columna["url"] == 0.0

    assert res.dlq_count == 7
    # Nadie las mide: un 0 se leería como una medida.
    assert res.cobertura_nif is None
    assert res.cobertura_modulo_sap is None


def test_sin_registros_la_dlq_sigue_contando():
    res = _calidad(pendientes=3)
    assert res.total_records == 0
    assert res.dlq_count == 3
    assert res.cobertura_nif is None
    assert res.cobertura_modulo_sap is None


def test_todas_las_fechas_iso():
    _sembrar("2026-01-01", "2026-01-02T10:00:00+00:00")
    res = _calidad()
    assert res.pct_fecha_iso == 100.0
    assert res.fechas_no_iso == 0


def test_si_la_dlq_no_responde_el_resto_del_panel_se_calcula():
    _sembrar(*_FECHAS)
    with patch("db.dlq.count_unresolved", side_effect=RuntimeError("no table")):
        res = get_quality()
    assert res.dlq_count == 0
    assert res.total_records == 4


def test_filas_sin_organizacion(db):
    from db.repositories.organizations import OrganizationRepository
    from db.repositories.watchlist import WatchlistRepository
    from tests.usuarios import crear_usuario

    user_id = crear_usuario("quality-scope@example.test")
    sembrar({"id_externo": "QUALITY-1", "fecha_publicacion": "2026-07-30"})
    org_id = int(OrganizationRepository().create_organization("Quality org", user_id)["id"])
    WatchlistRepository().add_item(user_id, "QUALITY-1", org_id, "private")
    # Fila legada sin `user_id` ni organización: el repositorio ya no las escribe.
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO watchlist_items (user_key, user_id, id_externo, organization_id) "
            "VALUES ('legacy-key', NULL, 'QUALITY-1', NULL)"
        )

    res = _calidad()

    assert res.filas_sin_organizacion >= 1
    assert 0.0 <= res.pct_organization_scoped < 100.0


def test_sin_tablas_de_organizacion_no_rompe_el_panel():
    with patch(
        "db.repositories.organizations.OrganizationRepository.scope_coverage",
        side_effect=RuntimeError("no table"),
    ):
        res = _calidad()
    assert res.pct_organization_scoped == 100.0
    assert res.filas_sin_organizacion == 0
