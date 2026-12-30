"""Pesos propuestos a partir de lo ganado y lo perdido, nunca aplicados solos. Sin Postgres.

De ``proponer_pesos`` se fija **la dirección** del ajuste, que es lo único que un usuario
puede comprobar a ojo; de ``get_weights_proposal``, los mínimos de evidencia. Que aplicar
la propuesta quede en ``audit_log`` vive en ``tests/test_s3_lotes_api.py``.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

import services.pursuits_pesos as pursuits_svc
from config.scoring_weights import WEIGHTS_TOTAL, validate_scoring_weights
from services.pursuits_pesos import (
    PESOS_MINIMO_CIERRES,
    PESOS_MINIMO_TRIAJE_POR_LADO,
    proponer_pesos,
)
from services.pursuits_reglas import PursuitValidationError
from tests.dobles_tenencia import alcance_fijo

_PESOS_BASE = {
    "importe": 20,
    "plazo": 15,
    "competencia": 20,
    "margen": 20,
    "afinidad": 15,
    "senal_tecnica": 10,
}


def _desglose(**dimensiones: float) -> dict[str, float]:
    """Un desglose sellado con todas las dimensiones planas salvo las dadas."""
    return dict.fromkeys(_PESOS_BASE, 10.0) | dimensiones


def _proponer(
    ganadas: dict[str, float], perdidas: dict[str, float], **kwargs: Any
) -> tuple[dict[str, int], dict[str, Any]]:
    propuestos, evidencia = proponer_pesos(_PESOS_BASE, [ganadas] * 12, [perdidas] * 12, **kwargs)
    return propuestos, {d.dimension: d for d in evidencia}


def test_una_dimension_mas_alta_en_ganadas_sube_de_peso() -> None:
    propuestos, evidencia = _proponer(_desglose(margen=20.0), _desglose(margen=5.0))

    assert propuestos["margen"] > _PESOS_BASE["margen"]
    margen = evidencia["margen"]
    assert (margen.media_ganadas, margen.media_perdidas, margen.delta) == (20.0, 5.0, 15.0)
    assert margen.peso_propuesto == propuestos["margen"]
    # Lo que sube margen lo pierden las demás: es una redistribución.
    assert any(propuestos[dim] < _PESOS_BASE[dim] for dim in _PESOS_BASE if dim != "margen")


def test_una_dimension_mas_alta_en_perdidas_baja_de_peso() -> None:
    propuestos, _ = _proponer(_desglose(competencia=2.0), _desglose(competencia=18.0))
    assert propuestos["competencia"] < _PESOS_BASE["competencia"]


def test_la_propuesta_sigue_siendo_un_reparto_valido() -> None:
    """La misma validación que aplica ``PUT /me/profile``: sin pasarla, el Radar
    mandaría el corpus entero a banda Descarte."""
    propuestos, _ = _proponer(
        _desglose(afinidad=40.0, margen=25.0), _desglose(competencia=30.0, plazo=22.0)
    )
    assert sum(propuestos.values()) == WEIGHTS_TOTAL
    validate_scoring_weights(propuestos)


def test_sin_diferencia_entre_ganadas_y_perdidas_no_se_mueve_nada() -> None:
    propuestos, evidencia = _proponer(_desglose(), _desglose())
    assert propuestos == _PESOS_BASE
    assert {d.delta for d in evidencia.values()} == {0.0}


def test_el_paso_maximo_acota_cuanto_se_mueve_una_dimension() -> None:
    """Un ajuste es una sugerencia sobre evidencia parcial, no un salto."""
    propuestos, _ = _proponer(_desglose(margen=100.0), _desglose(margen=0.0), paso_max=5)
    assert max(abs(peso - _PESOS_BASE[dim]) for dim, peso in propuestos.items()) <= 5


# Cuánta evidencia hace falta

_ILEGIBLE = "{no es json"


class _RepoFalso:
    """Sustituye a ``PursuitRepository``: lo ganado puntuaba alto en ``margen``."""

    def __init__(self, ganadas: int, perdidas: int, abiertas: list[str]) -> None:
        cierres = [("won", 20.0)] * ganadas + [("lost", 5.0)] * perdidas
        self.filas: list[dict[str, Any]] = [
            {"id": i, "outcome": outcome, "desglose_al_abrir": json.dumps(_desglose(margen=margen))}
            for i, (outcome, margen) in enumerate(cierres)
        ]
        self.abiertas = abiertas
        self.retiradas: list[str] = []

    def closed_scored_rows(self, organization_id: int, **_kwargs: object) -> list[dict[str, Any]]:
        return self.filas

    def opened_scored_breakdowns(
        self, organization_id: int, **_kwargs: object
    ) -> list[tuple[str, bool]]:
        return [(d, False) for d in self.abiertas] + [(d, True) for d in self.retiradas]


@pytest.fixture
def evidencia(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Siembra cierres (ganadas, perdidas), abiertas y descartadas. Lo abierto puntuaba
    alto en ``afinidad`` y lo descartado, bajo."""

    def _sembrar(
        ganadas: int, perdidas: int, abiertas: int = 0, descartadas: int = 0
    ) -> _RepoFalso:
        repo = _RepoFalso(
            ganadas, perdidas, [json.dumps(_desglose(afinidad=25.0)) for _ in range(abiertas)]
        )
        descartes = [json.dumps(_desglose(afinidad=2.0))] * descartadas
        monkeypatch.setattr(pursuits_svc, "_repo", repo)
        monkeypatch.setattr(
            "db.radar_dismissals.descartes_con_desglose", lambda *_a, **_k: descartes
        )
        return repo

    monkeypatch.setattr(pursuits_svc, "alcance_resuelto", alcance_fijo())
    monkeypatch.setattr(
        pursuits_svc, "_pesos_vigentes", lambda *_a, **_k: (dict(_PESOS_BASE), "global")
    )
    return _sembrar


def _propuesta() -> Any:
    return pursuits_svc.get_weights_proposal(1, organization_id=7)


def test_con_menos_de_veinte_cierres_devuelve_insuficiente(evidencia) -> None:
    evidencia(10, 9)
    propuesta = _propuesta()

    assert propuesta.estado == "insuficiente"
    assert propuesta.pesos_propuestos is None
    assert propuesta.dimensiones == []
    # La base viaja igual: es lo que permite decir "19 de 20".
    assert (propuesta.n_ganadas, propuesta.n_perdidas, propuesta.n_cierres) == (10, 9, 19)
    assert propuesta.minimo_cierres == PESOS_MINIMO_CIERRES


@pytest.mark.parametrize("triaje", [0, 50], ids=["sin_triaje", "con_triaje_de_sobra"])
def test_con_veinte_cierres_mandan_los_cierres(evidencia, triaje: int) -> None:
    evidencia(10, 10, abiertas=triaje, descartadas=triaje)
    propuesta = _propuesta()

    assert (propuesta.estado, propuesta.fuente) == ("propuesta", "cierres")
    assert propuesta.n_cierres == PESOS_MINIMO_CIERRES
    assert propuesta.pesos_propuestos["margen"] > _PESOS_BASE["margen"]
    assert propuesta.origen_pesos_actuales == "global"


def test_un_desglose_ilegible_no_cuenta_en_la_base(evidencia) -> None:
    """Contarlo en la base declarada sería mentir sobre la evidencia."""
    minimo = PESOS_MINIMO_TRIAJE_POR_LADO
    repo = evidencia(10, 10, abiertas=minimo, descartadas=minimo)
    repo.filas.append({"id": 9999, "outcome": "won", "desglose_al_abrir": _ILEGIBLE})
    repo.abiertas.append(_ILEGIBLE)
    propuesta = _propuesta()

    assert (propuesta.n_cierres, propuesta.n_ganadas) == (20, 10)
    assert propuesta.n_abiertas == minimo


def test_con_pocos_cierres_el_triaje_sostiene_la_propuesta(evidencia) -> None:
    minimo = PESOS_MINIMO_TRIAJE_POR_LADO
    evidencia(2, 1, abiertas=minimo, descartadas=minimo)
    propuesta = _propuesta()

    assert (propuesta.estado, propuesta.fuente) == ("propuesta", "triaje")
    assert (propuesta.n_abiertas, propuesta.n_descartadas) == (minimo, minimo)
    # Los cierres siguen declarados aunque no sostengan la propuesta.
    assert propuesta.n_cierres == 3
    assert propuesta.pesos_propuestos["afinidad"] > _PESOS_BASE["afinidad"]
    validate_scoring_weights(propuesta.pesos_propuestos)


def test_un_lado_del_triaje_por_debajo_del_minimo_no_propone(evidencia) -> None:
    minimo = PESOS_MINIMO_TRIAJE_POR_LADO
    evidencia(0, 0, abiertas=30, descartadas=minimo - 1)
    propuesta = _propuesta()

    assert (propuesta.estado, propuesta.fuente) == ("insuficiente", "cierres")
    assert propuesta.pesos_propuestos is None
    assert (propuesta.n_abiertas, propuesta.n_descartadas) == (30, minimo - 1)
    assert propuesta.minimo_triaje_por_lado == minimo


def test_lo_retirado_por_fallo_del_radar_cuenta_como_descartado(evidencia) -> None:
    """CU-17: con siete descartes y tres retiradas por «no encaja» ya son diez."""
    minimo = PESOS_MINIMO_TRIAJE_POR_LADO
    repo = evidencia(0, 0, abiertas=minimo, descartadas=minimo - 3)
    repo.retiradas = [json.dumps(_desglose(afinidad=2.0))] * 3
    propuesta = _propuesta()

    assert propuesta.fuente == "triaje"
    assert (propuesta.n_abiertas, propuesta.n_descartadas) == (minimo, minimo)
    assert propuesta.n_retiradas == 3
    assert propuesta.pesos_propuestos["afinidad"] > _PESOS_BASE["afinidad"]


def test_aplicar_sin_base_dice_las_dos_formas_de_tenerla(evidencia) -> None:
    evidencia(1, 1, abiertas=4, descartadas=3)
    with pytest.raises(PursuitValidationError) as excinfo:
        pursuits_svc.apply_weights_proposal(1, organization_id=7)

    mensaje = str(excinfo.value)
    assert str(PESOS_MINIMO_CIERRES) in mensaje
    assert "hay 2" in mensaje and "hay 4 y 3" in mensaje


def test_veinte_cierres_todos_del_mismo_lado_no_proponen_por_cierres(evidencia) -> None:
    """20 perdidas y 0 ganadas compararían contra una media de 0: insuficiente."""
    evidencia(0, 20)
    propuesta = _propuesta()

    assert propuesta.estado == "insuficiente"
    assert propuesta.pesos_propuestos is None
    assert (propuesta.n_ganadas, propuesta.n_perdidas) == (0, 20)
