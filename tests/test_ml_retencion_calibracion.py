"""Retención en producción: el histórico (v201) y lo que se mide con él.

``predicciones_retencion`` se reescribe cada noche, así que nadie podía decir
si la probabilidad servida se cumplía. El histórico guarda la primera
predicción de cada versión, y la calibración compara la última anterior a la
adjudicación de la sucesora con quién se quedó el contrato.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.predicciones import PrediccionesRepository
from services.ml.calibration import calibracion_retencion
from services.ml.retencion_labels import Desenlace


@pytest.fixture()
def db(tmp_db):
    db_mod, _ = tmp_db
    return db_mod


@pytest.fixture()
def alertas(monkeypatch) -> list[str]:
    titulos: list[str] = []
    monkeypatch.setattr(
        "observability.alerts.notify",
        lambda level, title, body="", **kw: titulos.append(title) or "enviada",
    )
    return titulos


def _licitaciones(db: Any, ids: list[str]) -> None:
    with db.connect() as c:
        c.executemany(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, fecha_extraccion) "
            "VALUES (%s, 'x', 'placsp', CURRENT_TIMESTAMP)",
            [(i,) for i in ids],
        )


def _registrar(prob: dict[str, float], *, version: int | None, dia: str) -> None:
    PrediccionesRepository().registrar_retencion(
        [(lic, 1, p, 1 - p, version, f"{dia}T04:00:00+00:00") for lic, p in prob.items()]
    )


def _desenlaces(ganados: int, n: int = 100) -> list[Desenlace]:
    return [Desenlace(f"L{i}", 1, "2027-06-01", int(i < ganados)) for i in range(n)]


def test_el_historico_guarda_la_primera_prediccion_de_cada_version(db):
    _licitaciones(db, ["L0"])
    _registrar({"L0": 0.2}, version=None, dia="2027-01-01")
    _registrar({"L0": 0.3}, version=8, dia="2027-01-02")
    _registrar({"L0": 0.9}, version=8, dia="2027-01-03")

    filas = PrediccionesRepository().historico_retencion(["L0", "OTRA"])

    assert [(f["model_version"], f["prob_retencion"], f["computed_at"][:10]) for f in filas] == [
        (0, 0.2, "2027-01-01"),
        (8, 0.3, "2027-01-02"),
    ]


def test_una_prediccion_que_se_cumple_no_avisa(db, alertas):
    _licitaciones(db, [f"L{i}" for i in range(100)])
    _registrar({f"L{i}": 0.6 if i < 20 else 0.1 for i in range(100)}, version=8, dia="2027-01-01")

    r = calibracion_retencion(_desenlaces(20), regimen="modelo")

    assert r["status"] == "ok"
    assert (r["n"], r["prevista"], r["observada"], r["pr_auc"]) == (100, 0.2, 0.2, 1.0)
    assert alertas == []


def test_avisa_si_se_retiene_menos_de_lo_predicho_y_si_no_ordena(db, alertas):
    _licitaciones(db, [f"L{i}" for i in range(100)])
    # Da más probabilidad justo a los que no renuevan.
    _registrar({f"L{i}": 0.4 if i < 20 else 0.6 for i in range(100)}, version=8, dia="2027-01-01")

    r = calibracion_retencion(_desenlaces(20), regimen="modelo")

    assert r["status"] == "warn"
    assert [m.split(",")[0] for m in r["motivos"]] == [
        "retiene el 20% y se predijo el 56%",
        "PR-AUC 0.20",
    ]
    assert len(alertas) == 1


def test_solo_cuenta_la_ultima_prediccion_anterior_a_la_sucesora(db, alertas):
    ids = [f"L{i}" for i in range(100)]
    _licitaciones(db, ids)
    _registrar(dict.fromkeys(ids, 0.9), version=8, dia="2027-01-01")
    _registrar(dict.fromkeys(ids, 0.2), version=9, dia="2027-03-01")
    # El mismo día de la adjudicación o después, el desenlace ya se sabía.
    _registrar(dict.fromkeys(ids, 0.7), version=10, dia="2027-06-01")
    # Lo que sirvió la línea base no se atribuye al modelo.
    _registrar(dict.fromkeys(ids, 0.5), version=None, dia="2027-04-01")

    assert calibracion_retencion(_desenlaces(20), regimen="modelo")["prevista"] == 0.2
    assert calibracion_retencion(_desenlaces(20), regimen="baseline")["prevista"] == 0.5


def test_lo_que_predijo_una_version_retirada_o_en_sombra_no_cuenta(db, alertas):
    ids = [f"L{i}" for i in range(100)]
    _licitaciones(db, ids)
    _registrar(dict.fromkeys(ids, 0.9), version=9, dia="2027-01-01")  # retirada
    _registrar(dict.fromkeys(ids, 0.2), version=8, dia="2027-02-01")  # servida
    _registrar(dict.fromkeys(ids, 0.7), version=7, dia="2027-03-01")  # la anterior, en sombra

    assert calibracion_retencion(_desenlaces(20), regimen="modelo", version=8)["prevista"] == 0.2


def test_con_pocos_desenlaces_no_se_juzga(db):
    _licitaciones(db, ["L0"])
    _registrar({"L0": 0.2}, version=8, dia="2027-01-01")

    assert calibracion_retencion(_desenlaces(20), regimen="modelo") == {
        "status": "sin_datos",
        "regimen": "modelo",
        "n": 1,
    }
