"""T5 — estacionalidad por órgano: el corte de ADR-014 lo decide el servicio.

Sin BD: la consulta mensual del repositorio se sustituye por sus filas. Por debajo de doce
meses de historia **no hay curva**, y el denominador de cada casilla es el número de veces
que ese mes del calendario cae en el tramo cubierto.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.repositories.aggregates import (
    AggregateRepository,
    LicitacionesFilters,
    build_licitaciones_where,
)
from services.analytics import forecast_svc
from services.analytics.forecast_svc import (
    MIN_MESES_ESTACIONALIDAD,
    EstacionalidadFilters,
    EstacionalidadOrganoResult,
    get_estacionalidad_organo,
)

ORGANO = "Distrito de Chamberí"


def _serie(desde: str, meses: int, publicaciones: int = 2) -> list[dict[str, Any]]:
    """Serie mensual contigua tal y como la devuelve el repositorio."""
    anio, mes = (int(p) for p in desde.split("-"))
    ordinales = range(anio * 12 + mes - 1, anio * 12 + mes - 1 + meses)
    return [
        {"mes": f"{o // 12}-{o % 12 + 1:02d}", "publicaciones": publicaciones} for o in ordinales
    ]


def _correr(
    rows: list[dict[str, Any]], organo: str = ORGANO, **filtros: Any
) -> tuple[EstacionalidadOrganoResult, MagicMock]:
    """Ejecuta el servicio con el repositorio sustituido; devuelve (resultado, consulta)."""
    ambito = EstacionalidadFilters(organo=organo, hasta=date(2026, 9, 8), **filtros)
    with patch.object(forecast_svc._repo, "publicaciones_mensuales", return_value=rows) as consulta:
        return get_estacionalidad_organo(ambito), consulta


@pytest.mark.parametrize(("desde", "n"), [("2026-02", 8), ("2025-11", 11)])
def test_menos_de_doce_meses_no_pinta_curva(desde: str, n: int) -> None:
    resultado, _ = _correr(_serie(desde, n))

    assert resultado.suficiente is False
    assert resultado.meses == []
    assert f"{n} meses" in (resultado.motivo or "")
    assert str(MIN_MESES_ESTACIONALIDAD) in (resultado.motivo or "")
    # El universo se declara aunque no haya curva.
    assert (resultado.n_meses, resultado.meses_con_publicaciones) == (n, n)
    assert resultado.total_publicaciones == 2 * n
    assert (resultado.mes_desde, resultado.mes_hasta) == (desde, "2026-09")


def test_doce_meses_justos_si_pintan() -> None:
    resultado, _ = _correr(_serie("2025-10", 12))

    assert resultado.n_meses == 12
    assert resultado.suficiente is True
    assert resultado.motivo is None
    assert [m.mes for m in resultado.meses] == list(range(1, 13))
    assert {m.anios_observados for m in resultado.meses} == {1}


def test_sin_publicaciones_declara_cero_y_no_inventa_ventana() -> None:
    resultado, _ = _correr([])

    assert resultado == EstacionalidadOrganoResult(
        organo=ORGANO,
        ventana_meses=36,
        mes_desde=None,
        mes_hasta=None,
        n_meses=0,
        meses_con_publicaciones=0,
        total_publicaciones=0,
        suficiente=False,
        motivo=resultado.motivo,
        meses=[],
    )
    assert resultado.motivo is not None


def test_organo_vacio_no_consulta_la_base() -> None:
    """Un órgano en blanco no es "todos los órganos": no se pregunta nada."""
    resultado, consulta = _correr(_serie("2024-01", 36), organo="   ")

    consulta.assert_not_called()
    assert resultado.suficiente is False
    assert resultado.meses == []


def test_denominador_por_mes_no_es_un_n_years_comun() -> None:
    """Catorce meses, 2025-12 a 2027-01: diciembre y enero caen dos veces; el resto, una."""
    resultado, _ = _correr(_serie("2025-12", 14, publicaciones=3))

    assert resultado.n_meses == 14
    por_mes = {m.mes: m for m in resultado.meses}
    assert {mes: m.anios_observados for mes, m in por_mes.items() if m.anios_observados != 1} == {
        12: 2,
        1: 2,
    }
    assert (por_mes[12].publicaciones, por_mes[12].media) == (6, 3.0)
    assert por_mes[6].media == 3.0


def test_media_con_meses_desiguales() -> None:
    rows = _serie("2024-01", 36, publicaciones=1)
    rows[0]["publicaciones"] = 4
    resultado, _ = _correr(rows)

    enero = resultado.meses[0]
    assert (enero.mes, enero.anios_observados, enero.publicaciones, enero.media) == (1, 3, 6, 2.0)
    assert resultado.total_publicaciones == 39


def test_mes_cubierto_sin_publicaciones_es_un_cero_real() -> None:
    """Un hueco DENTRO del tramo cubierto cuenta en el denominador, con media 0."""
    resultado, _ = _correr([r for r in _serie("2025-10", 12) if r["mes"] != "2026-03"])

    assert (resultado.n_meses, resultado.meses_con_publicaciones) == (12, 11)
    assert resultado.suficiente is True
    marzo = resultado.meses[2]
    assert (marzo.mes, marzo.anios_observados, marzo.publicaciones, marzo.media) == (3, 1, 0, 0.0)


def test_bucket_malformado_se_descarta_sin_tumbar_el_endpoint() -> None:
    """``fecha_publicacion`` es TEXT: un bucket que no sea YYYY-MM no cuenta."""
    raros = [{"mes": mes, "publicaciones": 99} for mes in ("2025-13", "2025")]
    resultado, _ = _correr(_serie("2025-10", 12) + raros)

    assert (resultado.n_meses, resultado.meses_con_publicaciones) == (12, 12)
    assert resultado.total_publicaciones == 24
    assert resultado.suficiente is True


@pytest.mark.parametrize(
    ("ventana", "mes_desde"), [({}, "2023-10"), ({"meses": 12}, "2025-10")], ids=["36", "12"]
)
def test_la_ventana_y_el_ambito_viajan_al_repositorio(
    ventana: dict[str, int], mes_desde: str
) -> None:
    _, consulta = _correr([], ccaa="Madrid", tecnologia="SAP", **ventana)

    consulta.assert_called_once_with(
        LicitacionesFilters(organo=ORGANO, ccaa="Madrid", tecnologia="SAP"),
        mes_desde=mes_desde,
        mes_hasta="2026-09",
    )


@pytest.mark.parametrize("alias", [None, "l"])
def test_where_por_organo_es_igualdad_parametrizada(alias: str | None) -> None:
    where, params = build_licitaciones_where(LicitacionesFilters(organo=ORGANO), alias=alias)
    columna = f"{alias}.organo_contratacion" if alias else "organo_contratacion"

    assert f"{columna} = %s" in where
    assert params == [ORGANO]
    assert ORGANO not in where


def test_where_ignora_un_organo_en_blanco() -> None:
    where, params = build_licitaciones_where(LicitacionesFilters(organo="  "))

    assert "organo_contratacion" not in where
    assert params == []


def test_organo_no_rompe_el_ambito_global() -> None:
    assert LicitacionesFilters().is_empty() is True
    assert LicitacionesFilters(organo=ORGANO).is_empty() is False


@pytest.mark.parametrize(
    ("mes_hasta", "tras_el_fin"),
    [("2026-09", "2026-10-01"), ("2026-12", "2027-01-01"), ("2026-01", "2026-02-01")],
)
def test_ventana_mensual_es_un_rango_sargable(mes_hasta: str, tras_el_fin: str) -> None:
    """Cota superior EXCLUSIVA del día uno del mes siguiente, sin `substr` en el WHERE."""
    conexion = MagicMock()
    conexion.__enter__.return_value.execute.return_value = MagicMock(
        description=[("mes",), ("publicaciones",)], fetchall=list
    )
    with patch("db.repositories.aggregates.calidad_forecast.connect_read", return_value=conexion):
        AggregateRepository().publicaciones_mensuales(
            LicitacionesFilters(organo=ORGANO), mes_desde="2024-01", mes_hasta=mes_hasta
        )

    (sql, params), _ = conexion.__enter__.return_value.execute.call_args
    assert "fecha_publicacion >= %s AND fecha_publicacion < %s" in sql
    assert "substr(fecha_publicacion, 1, 7) >=" not in sql
    assert list(params)[-2:] == ["2024-01-01", tras_el_fin]
    assert ORGANO in params
    assert ORGANO not in sql
