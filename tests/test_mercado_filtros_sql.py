"""Los filtros opcionales de la inteligencia de mercado son SQL que Postgres acepta.

``tests/test_mercado_placeholders_sql.py`` cuenta placeholders en todas las
combinaciones, pero contar no detecta un ``LIKE %s`` dentro de un literal con
``%`` sin duplicar; el motor sí, y aquí se ejecuta de verdad.
"""

from __future__ import annotations

import services.competitive.mercado as mercado
from db.repositories.mercado import alcance_sql, cuota_mercado


def test_importe_min_negativo_se_normaliza_a_cero():
    _, params = alcance_sql(universo="technology_observed", importe_min=-5.0)

    assert params == [0.0]


def test_cuota_mercado_acepta_sus_tres_filtros_en_postgres(tmp_db):
    """Ejecuta de verdad: valida la sentencia, no sólo su forma."""
    filas = cuota_mercado(cpv_prefix="7220", ccaa="Madrid", desde="2026-01-01")

    assert filas == []


def test_listar_adjudicaciones_acepta_busqueda_y_organo_en_postgres(tmp_db):
    """`q` y `organo` son `LIKE` con `%` alrededor: el caso propenso a fallar."""
    resultado = mercado.listar_adjudicaciones_empresa(
        1,
        q="sistema",
        organo="ministerio",
        cpv_prefix="7220",
        ccaas=["Madrid"],
        tecnologias=["SAP"],
        importe_min=1000.0,
    )

    assert resultado["items"] == []
