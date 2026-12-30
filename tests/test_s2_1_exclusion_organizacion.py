"""«Contra quién» y «con quién» no cuentan a la propia organización.

Identidad fiscal → clave analítica de empresa, y esa clave fuera de socios y líderes.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest

from services.competitive.socios import (
    claves_de_la_organizacion,
    socios_del_segmento,
    sugerir_socios,
)
from services.organizations import OrganizationAccessError
from services.pursuit_awards import IdentidadFiscal
from tests.dobles_tenencia import alcance_doble, alcance_fijo

_NIF_PROPIO = "B12345678"  # pragma: allowlist secret
_NIF_AJENO = "A87654321"  # pragma: allowlist secret
_PROPIA = IdentidadFiscal(nifs=frozenset({_NIF_PROPIO}))
_PROPIA_EN_MAESTRO = IdentidadFiscal(nifs=frozenset({_NIF_PROPIO}), empresa_ids=frozenset({41}))

_MOD = "services.competitive.socios"


def _resueltas(filas: list[dict[str, Any]]) -> pd.DataFrame:
    """El shape que deja `cargar_adjudicaciones_resueltas`, con identidad."""
    base: dict[str, Any] = {
        "titulo": "Servicios SAP",
        "cpv": "72220000",
        "ccaa": "Madrid",
        "importe_adjudicado": 100_000.0,
        "empresa_key": "acme",
        "nombre_canonico": "ACME",
        "organo_contratacion": "Ayto A",
        "es_ute": 0,
        "es_pyme": 0,
        "_nif_key": None,
        "_empresa_id_key": None,
    }
    return pd.DataFrame([{**base, "id": i, **fila} for i, fila in enumerate(filas)])


_NUESTRA = {"_nif_key": _NIF_PROPIO}


def _ajena(clave: str) -> dict[str, Any]:
    return {"empresa_key": clave, "nombre_canonico": clave.title()}


@pytest.mark.parametrize(
    ("df", "identidad", "claves"),
    [
        pytest.param(_resueltas([_NUESTRA] * 3), _PROPIA, {"acme"}, id="por_nif"),
        pytest.param(
            _resueltas([{"_empresa_id_key": 41}]), _PROPIA_EN_MAESTRO, {"acme"}, id="por_empresa_id"
        ),
        # La agrupación junta UTEs y variantes: si una fila somos nosotros, lo es el grupo.
        pytest.param(
            _resueltas([{"_nif_key": _NIF_AJENO}, _NUESTRA]), _PROPIA, {"acme"}, id="una_del_grupo"
        ),
        pytest.param(
            _resueltas([{"_nif_key": "b-12345678"}]), _PROPIA, {"acme"}, id="nif_sin_normalizar"
        ),
        pytest.param(_resueltas([_NUESTRA]), IdentidadFiscal(), set(), id="sin_identidad"),
        pytest.param(
            _resueltas([{}, _ajena("otra")]).assign(
                _nif_key=pd.Series([pd.NA, pd.NA], dtype="string"),
                _empresa_id_key=pd.Series([pd.NA, pd.NA], dtype="Int64"),
            ),
            _PROPIA_EN_MAESTRO,
            set(),
            id="ausencias_de_pandas",
        ),
        pytest.param(
            _resueltas([_NUESTRA]).drop(columns=["_nif_key"]), _PROPIA, set(), id="sin_resolver"
        ),
        pytest.param(pd.DataFrame(), _PROPIA, set(), id="sin_adjudicaciones"),
    ],
)
def test_claves_de_la_organizacion(
    df: pd.DataFrame, identidad: IdentidadFiscal, claves: set[str]
) -> None:
    assert claves_de_la_organizacion(df, identidad) == claves


def test_la_propia_organizacion_sale_de_los_lideres_pero_no_del_denominador() -> None:
    """Se descarta la fila, no la cuota: es un dato medido sobre el mercado."""
    filas = [_NUESTRA] * 6 + [_ajena("rival")] * 6
    resultado = sugerir_socios(_resueltas(filas), identidad=_PROPIA)

    cuotas = {lider.empresa_key: lider.cuota_pct for lider in resultado.lideres}
    assert "acme" not in cuotas
    assert cuotas["rival"] == pytest.approx(50.0)


def test_sin_identidad_la_lista_sale_entera() -> None:
    resultado = sugerir_socios(_resueltas([_NUESTRA] * 5))
    assert [s.empresa_key for s in resultado.socios] == ["acme"]
    assert {lider.empresa_key for lider in resultado.lideres} == {"acme"}


@pytest.mark.parametrize(
    ("ajenas", "excluir"),
    [
        # El corte por `MIN_CONTRATOS` se hace sobre el universo real.
        pytest.param([_ajena("pequena")], set(), id="no_promociona_a_quien_no_llegaba"),
        pytest.param([_ajena("vetada")] * 5, {"vetada"}, id="se_suma_a_la_exclusion_explicita"),
    ],
)
def test_la_propia_organizacion_no_se_propone_como_socia(
    ajenas: list[dict[str, Any]], excluir: set[str]
) -> None:
    df = _resueltas([_NUESTRA] * 5 + ajenas)
    assert sugerir_socios(df, identidad=_PROPIA, excluir=excluir).socios == []


class TestSociosDelSegmento:
    @pytest.fixture(autouse=True)
    def carga(self):
        df = _resueltas([_NUESTRA] * 5)
        with patch(f"{_MOD}.cargar_adjudicaciones_resueltas", return_value=(df, True)) as carga:
            yield carga

    def test_sin_usuario_no_se_resuelve_ninguna_organizacion(self, carga) -> None:
        with patch(f"{_MOD}.alcance_resuelto") as resolver:
            resultado = socios_del_segmento(cpv="72", ccaa="Madrid")

        resolver.assert_not_called()
        assert [s.empresa_key for s in resultado.socios] == ["acme"]
        # El CPV se filtra en la carga, antes del tope de filas, y si el tope muerde se dice.
        carga.assert_called_once_with(ccaa="Madrid", cpv="72")
        assert resultado.truncado is True

    def test_con_usuario_se_excluye_su_organizacion(self) -> None:
        llamadas: list[tuple[Any, ...]] = []

        def _anotando(user_id, organization_id=None, *, write=False):
            llamadas.append((user_id, organization_id, write))
            return (7, "owner")

        with (
            patch(f"{_MOD}.alcance_resuelto", alcance_doble(_anotando)),
            patch(f"{_MOD}.identidad_fiscal", return_value=_PROPIA),
        ):
            resultado = socios_del_segmento(user_id=3, organization_id=7)

        assert llamadas == [(3, 7, False)]
        assert resultado.socios == []

    def test_un_fallo_leyendo_la_identidad_no_tumba_la_pantalla(self) -> None:
        with (
            patch(f"{_MOD}.alcance_resuelto", alcance_fijo()),
            patch(f"{_MOD}.identidad_fiscal", side_effect=RuntimeError("BD caída")),
        ):
            resultado = socios_del_segmento(user_id=3)

        assert [s.empresa_key for s in resultado.socios] == ["acme"]

    def test_pedir_una_organizacion_ajena_sigue_siendo_un_403(self) -> None:
        with (
            patch(f"{_MOD}.alcance_resuelto", side_effect=OrganizationAccessError("ajena")),
            pytest.raises(OrganizationAccessError),
        ):
            socios_del_segmento(user_id=3, organization_id=99)


@pytest.mark.usefixtures("tmp_db")  # la identidad la resuelve Postgres
def test_la_carga_resuelta_conserva_las_columnas_de_identidad() -> None:
    """Si `_prepare_company_identity` las descartara, la exclusión fallaría en silencio."""
    from services.analytics.competitors import cargar_adjudicaciones_resueltas

    crudas = [
        {
            "licitacion_id": f"L{i}",
            "nombre": "Casa Propia SL",
            "nif": _NIF_PROPIO,
            "empresa_id": 41,
            "empresa_nombre_master": "Casa Propia",
            "empresa_nif_master": _NIF_PROPIO,
            "ccaa": "Madrid",
            "importe_adjudicado": 100_000.0,
            "importe_licitacion": 120_000.0,
            "n_ofertas_recibidas": 2,
            "fecha_adjudicacion": f"2026-05-0{i + 1}",
            "organo_contratacion": f"Min {i}",
            "tecnologia": "SAP",
            "estado": "adjudicada",
            "es_pyme": 0,
        }
        for i in range(5)
    ]
    with patch("services.analytics.competitors.load_for_competitors", return_value=crudas):
        df, _truncado = cargar_adjudicaciones_resueltas()

    assert {"empresa_key", "_nif_key", "_empresa_id_key"} <= set(df.columns)
    assert claves_de_la_organizacion(df, _PROPIA) == set(df["empresa_key"].astype(str))
