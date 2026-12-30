"""Puertas del verificador de la reingesta (``scripts/verificar_reingesta.py``), sin BD."""

from __future__ import annotations

import json
from typing import Any

import pytest

from scripts import verificar_reingesta
from scripts.verificar_reingesta import evaluar_puertas

_IMPORTE = "importe_tipo desconocido o nulo (PLACSP)"


def _ceros(grupo: str, adjudicaciones: int, garantias: int) -> dict[str, Any]:
    return {
        "grupo": grupo,
        "adjudicaciones": 19288,
        "adjudicaciones_con_cero": adjudicaciones,
        "garantias": 3075,
        "garantias_con_cero": garantias,
    }


def _cifras(*, ceros: tuple[int, int] = (1408, 161), **licitaciones: int) -> dict[str, Any]:
    """Producción el 2026-10-26, antes de reingerir."""
    return {
        "desde": None,
        "licitaciones": {
            "filas": 24562,
            "importe_tipo_desconocido": 17839,
            "importe_sin_iva": 6000,
            "importe_con_iva": 723,
            "con_base_sin_iva": 6723,
            "provincia_espana": 765,
            "fecha_publicacion_con_hora": 401,
            **licitaciones,
        },
        "solvencia_economica": {
            "requisitos": 4046,
            "con_umbral": 5,
            "licitaciones": 3491,
            "licitaciones_con_umbral": 5,
        },
        "ceros": [_ceros("placsp", *ceros), _ceros("placsp_watched_company_awards", 314, 0)],
    }


def _despues(**licitaciones: int) -> dict[str, Any]:
    corregidas = {
        "importe_tipo_desconocido": 1200,
        "provincia_espana": 0,
        "fecha_publicacion_con_hora": 0,
    }
    return _cifras(ceros=(0, 0), **corregidas | licitaciones)


def _decisorias(cifras: dict[str, Any]) -> dict[str, bool]:
    return {p.nombre: p.pasa for p in evaluar_puertas(cifras) if p.pasa is not None}


def test_ninguna_puerta_decisoria_pasa_antes_y_todas_despues() -> None:
    assert not any(_decisorias(_cifras()).values())
    assert all(_decisorias(_despues()).values())


@pytest.mark.parametrize(
    ("filas", "desconocidas", "pasa"),
    [
        (1000, 100, False),  # el umbral es estricto al 10 %
        (1000, 99, True),
        (0, 0, False),  # cero filas con --desde mal puesto no es «0 % desconocido»
    ],
)
def test_la_puerta_del_importe(filas: int, desconocidas: int, pasa: bool) -> None:
    cifras = _despues(filas=filas, importe_tipo_desconocido=desconocidas)
    assert _decisorias(cifras)[_IMPORTE] is pasa


def test_las_empresas_vigiladas_son_informativas() -> None:
    """Sus ceros no los corrige la reingesta del feed: no deciden la puerta."""
    puertas = evaluar_puertas(_despues())
    (vigiladas,) = [p for p in puertas if "placsp_watched_company_awards" in p.nombre]
    assert vigiladas.pasa is None


@pytest.mark.parametrize(("cifras", "codigo"), [(_cifras(), 1), (_despues(), 0)])
def test_estricto_devuelve_1_si_falla_una_puerta(
    monkeypatch: pytest.MonkeyPatch, cifras: dict[str, Any], codigo: int
) -> None:
    monkeypatch.setattr(verificar_reingesta, "medir", lambda **_: cifras)
    assert verificar_reingesta.main(["--estricto"]) == codigo


def test_json_lleva_cifras_y_puertas(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(verificar_reingesta, "medir", lambda **_: _cifras())
    assert verificar_reingesta.main(["--json"]) == 0
    salida = json.loads(capsys.readouterr().out)
    assert salida["cifras"]["licitaciones"]["filas"] == 24562
    assert {"nombre", "valor", "objetivo", "pasa"} <= set(salida["puertas"][0])
