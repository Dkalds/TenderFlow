"""C6.5 — «mi baja frente al mercado»: orquestación (`services/mi_baja.py`).

Con el repositorio y la referencia de mercado simulados: lo que decide este módulo es el
orden de las llamadas y qué hace cuando una falla.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

import services.mi_baja as mod
from db.sql_fragments import BASE_DECLARADA_SQL
from services.competitive import bajas
from services.pursuit_bajas import baja_propia_pct
from tests.dobles_tenencia import alcance_fijo


def _oferta(organo: str = "Ayuntamiento de Madrid", presupuesto: float = 100_000.0) -> dict:
    """Una oferta presentada, en la forma que devuelve `ofertas_presentadas`."""
    return {
        "cpv": "72220000",
        "organo_contratacion": organo,
        "presupuesto": presupuesto,
        "offer_price_eur": 80_000.0,
    }


def _mercado(_eje: str, claves: list[str]) -> dict[str, Any]:
    return {clave: {"baja_media_pct": 15.0, "contratos": 40} for clave in claves}


def _correr(ofertas: list[dict[str, Any]], referencia: Any = _mercado) -> dict[str, Any]:
    """Ejecuta `mi_baja` con la organización, el repo y el mercado simulados."""
    with (
        patch.object(mod, "alcance_resuelto", alcance_fijo()),
        patch.object(mod._pursuits, "ofertas_presentadas", return_value=ofertas),
        patch.object(bajas, "bajas_de_mercado", side_effect=referencia),
    ):
        return mod.mi_baja(1, organization_id=None)


def _cpv4(ofertas: list[dict[str, Any]]) -> dict[str, Any]:
    return next(s for s in _correr(ofertas)["segmentos"] if s["segmento"] == "cpv4")


def test_pide_la_referencia_solo_con_base_declarada() -> None:
    """Mezclar bases daría una baja que es el IVA."""
    with (
        patch.object(bajas, "referencias_de_baja", return_value={}) as consulta,
        patch.object(type(bajas.REFERENCIA_CPV4), "leer", return_value=None),
    ):
        bajas.bajas_de_mercado("cpv4", ["7222"])
        bajas.bajas_de_mercado("organo", ["Ayto"])
        bajas.REFERENCIA_CPV4.calcular()

    pedidas = [c.kwargs["filtro_base"] for c in consulta.call_args_list]
    assert pedidas == [BASE_DECLARADA_SQL] * 3


def test_una_lectura_del_mercado_por_eje() -> None:
    """Veinte segmentos no son veinte consultas."""
    pedidos: list[tuple[str, list[str]]] = []

    def _anotar(eje: str, claves: list[str]) -> dict[str, Any]:
        pedidos.append((eje, claves))
        return {}

    _correr([_oferta(f"Órgano {i}") for i in range(6)], referencia=_anotar)

    assert [eje for eje, _ in pedidos] == ["cpv4", "organo"]
    assert len(pedidos[1][1]) == 6


def test_los_dos_ejes_salen_por_separado() -> None:
    """CPV4 y órgano no se combinan: cruzarlos daría casi siempre `n = 1`."""
    resultado = _correr([_oferta(), _oferta()])

    assert {s["segmento"] for s in resultado["segmentos"]} == {"cpv4", "organo"}
    assert any(s["clave"] == "7222" for s in resultado["segmentos"])
    assert resultado["organization_id"] == 7
    assert resultado["ofertas_consideradas"] == 2
    # Solo entran expedientes con base declarada: no hay población mixta.
    assert resultado["base"] == "sin_iva"


def test_un_segmento_sin_referencia_sale_igual() -> None:
    """Perder mi cifra porque falló la del mercado sería esconder lo que sé."""
    resultado = _correr([_oferta()], referencia=RuntimeError("la consulta de mercado se cayó"))

    propias = [(s["baja_mercado_pct"], s["baja_propia_pct"]) for s in resultado["segmentos"]]
    assert propias == [(None, 20.0)] * 2


def test_cada_segmento_declara_su_n_aunque_no_llegue_al_minimo() -> None:
    """Dos ofertas no son evidencia, pero saber que son dos sí es información."""
    cpv = _cpv4([_oferta(), _oferta()])
    assert cpv["n"] == 2
    assert cpv["suficiente"] is False


def test_con_cinco_ofertas_el_segmento_es_suficiente() -> None:
    cpv = _cpv4([_oferta()] * 5)
    assert cpv["n"] == 5
    assert cpv["suficiente"] is True


def test_una_oferta_sin_presupuesto_no_cuenta() -> None:
    """Sin presupuesto no hay baja que calcular; la fila no inventa un 0 %."""
    assert _cpv4([_oferta(), _oferta(presupuesto=0.0)])["n"] == 1


def test_el_tope_corta_por_los_segmentos_con_menos_poblacion() -> None:
    ofertas = [_oferta("Órgano grande")] * 9
    ofertas += [_oferta(f"Órgano {i}") for i in range(mod.MAX_SEGMENTOS + 5)]

    claves = [s["clave"] for s in _correr(ofertas)["segmentos"]]

    assert len(claves) == mod.MAX_SEGMENTOS
    assert "Órgano grande" in claves, "el corte se llevó el segmento con más población"


def test_sin_ofertas_no_hay_segmentos_ni_error() -> None:
    resultado = _correr([])

    assert resultado["segmentos"] == []
    assert resultado["ofertas_consideradas"] == 0
    assert resultado["base"] == "sin_iva"


@pytest.mark.parametrize(
    ("presupuesto", "oferta", "esperado"),
    [
        (100_000.0, 80_000.0, 20.0),
        (100_000.0, 100_000.0, 0.0),
        # Por encima del presupuesto la baja sale negativa, no recortada a cero.
        (100_000.0, 110_000.0, -10.0),
        (None, 80_000.0, None),
        (100_000.0, None, None),
        (0.0, 80_000.0, None),
    ],
)
def test_baja_propia_pct(presupuesto, oferta, esperado) -> None:
    assert baja_propia_pct(presupuesto, oferta) == esperado
