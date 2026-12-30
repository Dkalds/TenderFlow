"""SQL del análisis de bajas (``db/repositories/bajas.py``) contra Postgres.

``services.competitive.bajas`` decide qué base se compara; aquí, lo que hace la
consulta con ella.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from db.repositories.bajas import (
    bajas_medias_del_scoring,
    fila_baja_de_referencia,
    filas_bajas_agregadas,
    referencias_de_baja,
)
from db.sql_fragments import SIN_IVA_CONOCIDO_SQL
from tests.ml_comun import (
    marcar_duplicado,
    sembrar_adjudicacion,
    sembrar_expediente,
    sembrar_licitacion,
)


def _sembrar(db_mod: Any, lic_id: str, adjudicado: float, **campos: Any) -> None:
    """Un expediente de 100 € con una adjudicación; ``fecha``, ``nombre`` y ``n_ofertas`` son suyos."""
    adjudicacion = {k: campos.pop(k) for k in ("fecha", "nombre", "n_ofertas") if k in campos}
    with db_mod.connect() as c:
        sembrar_licitacion(c, lic_id, 100.0, **campos)
        sembrar_adjudicacion(c, lic_id, adjudicado, **{"fecha": "2026-03-15", **adjudicacion})


def _agregadas(**cambios: Any) -> list[dict[str, Any]]:
    args: dict[str, Any] = {
        "group_by": "organo",
        "filtro_base": SIN_IVA_CONOCIDO_SQL,
        "min_contratos": 1,
        "cpv_prefix": None,
        "ccaa": None,
        "limit": 50,
        "fecha_desde": None,
        "fecha_hasta": None,
        "importe_min": None,
    }
    return filas_bajas_agregadas(**{**args, **cambios})


def test_group_by_desconocido_se_rechaza_antes_de_consultar() -> None:
    with pytest.raises(ValueError, match="group_by inválido"):
        _agregadas(group_by="organo; DROP TABLE x")


def test_agrega_por_organo_sin_los_pares_imposibles(db) -> None:
    _sembrar(db, "L1", 80.0, n_ofertas=3)
    _sembrar(db, "L2", 90.0, n_ofertas=5)
    _sembrar(db, "IMPOSIBLE", 151.0)  # más del 150 % del presupuesto
    _sembrar(db, "CON-IVA", 80.0, importe_tipo="con_iva")  # lo descarta `filtro_base`

    assert _agregadas() == [
        {
            "grupo": "Organo A",
            "contratos": 2,
            "baja_media_pct": 15.0,
            "baja_min_pct": 10.0,
            "baja_max_pct": 20.0,
            "ofertas_medias": 4.0,
            "importe_total": 170.0,
        }
    ]


def test_el_presupuesto_del_lote_manda_sobre_el_del_expediente(db) -> None:
    with db.connect() as c:
        sembrar_expediente(c, "L1", {"1": 100.0}, ("1", 80.0))

    (fila,) = _agregadas()

    assert fila["baja_media_pct"] == 20.0


def test_fecha_hasta_incluye_las_adjudicaciones_con_hora_de_ese_dia(db) -> None:
    _sembrar(db, "L1", 80.0, fecha="2026-02-28")
    _sembrar(db, "L2", 80.0, fecha="2026-03-31T10:00:00")
    _sembrar(db, "L3", 80.0, fecha="2026-04-01")

    (fila,) = _agregadas(fecha_desde=date(2026, 3, 1), fecha_hasta=date(2026, 3, 31))

    assert fila["contratos"] == 1


def test_ccaa_admite_varias_separadas_por_comas(db) -> None:
    for ccaa in ("Madrid", "Galicia", "Aragón"):
        _sembrar(db, ccaa, 80.0, organo_contratacion=f"Org {ccaa}", ccaa=ccaa)

    filas = _agregadas(ccaa="Madrid, Galicia")

    assert sorted(f["grupo"] for f in filas) == ["Org Galicia", "Org Madrid"]


def test_min_contratos_deja_fuera_los_grupos_pequenos(db) -> None:
    for i, organo in enumerate(("Grande", "Grande", "Pequeño")):
        _sembrar(db, f"L{i}", 80.0, organo_contratacion=organo)

    assert [f["grupo"] for f in _agregadas(min_contratos=2)] == ["Grande"]


def test_por_empresa_sin_resolver_agrupa_por_nombre_sin_id(db) -> None:
    _sembrar(db, "L1", 80.0, nombre="BETA SL")
    _sembrar(db, "L2", 90.0, nombre="BETA SL")

    (fila,) = _agregadas(group_by="empresa")

    assert (fila["grupo_id"], fila["grupo"], fila["contratos"]) == (None, "BETA SL", 2)


def _referencia(organo: str | None = None, cpv_prefix: str | None = None) -> tuple[Any, Any]:
    fila = fila_baja_de_referencia(
        filtro_base=SIN_IVA_CONOCIDO_SQL, organo=organo, cpv_prefix=cpv_prefix
    )
    return fila["contratos"], fila["baja_media_pct"]


def test_referencia_acota_por_organo_y_prefijo_cpv(db) -> None:
    _sembrar(db, "L1", 70.0, organo_contratacion="Org A", cpv="72200000")
    _sembrar(db, "L2", 90.0, organo_contratacion="Org A", cpv="48000000")
    _sembrar(db, "L3", 90.0, organo_contratacion="Org B", cpv="72200000")

    assert _referencia("Org A", "72") == (1, 30.0)
    # Un agregado sin `GROUP BY` siempre devuelve fila, también del segmento vacío.
    assert _referencia("Nadie") == (0, None)


def test_las_referencias_de_una_vez_son_las_de_una_en_una(db) -> None:
    """Por CPV-4 y por órgano, con y sin acotar; el segmento vacío no aparece."""
    # 7222 y 7223 son vecinos: el rango del CPV-4 no puede pisar al siguiente.
    casos = [
        ("7222", "Org A", 71.3),
        ("7222", "Org B", 80.0),
        ("7223", "Org A", 95.5),
        ("9999", "Org B", 60.0),
    ]
    for i, (cpv, organo, adjudicado) in enumerate(casos):
        _sembrar(db, f"L{i}", adjudicado, organo_contratacion=organo, cpv=f"{cpv}0000")
    with db.connect() as c:
        sembrar_licitacion(c, "SIN", 100.0, organo_contratacion="Org A", cpv="72220000")

    def de_una_vez(por: str, **acotado: Any) -> dict[str, tuple[Any, Any]]:
        filas = referencias_de_baja(por, filtro_base=SIN_IVA_CONOCIDO_SQL, **acotado)
        return {k: (v["contratos"], v["baja_media_pct"]) for k, v in filas.items()}

    por_cpv = de_una_vez("cpv4")
    assert por_cpv == {cpv: _referencia(cpv_prefix=cpv) for cpv in ("7222", "7223", "9999")}
    assert por_cpv["7222"][0] == 2
    assert de_una_vez("organo", claves=["Org B", "Nadie"]) == {"Org B": _referencia("Org B")}


def test_bajas_del_scoring_no_cuentan_los_duplicados_confirmados(db) -> None:
    """La señal de margen pide tres adjudicaciones por CPV-4: un duplicado no la llena."""
    for lic_id, adjudicado in (("L1", 80.0), ("L2", 90.0), ("DUP", 70.0)):
        _sembrar(db, lic_id, adjudicado)
    with db.connect() as c:
        marcar_duplicado(c, "DUP", "L1")

    por_cpv4, global_ = bajas_medias_del_scoring("2026-01-01")

    assert por_cpv4 == {}
    assert global_ == pytest.approx(0.15)
