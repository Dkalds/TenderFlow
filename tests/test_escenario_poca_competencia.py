"""Escenario de «poca competencia»: el mismo número en la lista, la regla, el aviso y la ficha.

Lo que no hace una persona se lanza a mano y en el orden del cierre: el precálculo, que
deja cuántas ofertas se esperan, el job de reglas y el despachador de avisos.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.escenarios import abrir_sesion, sembrar_licitacion
from tests.recorridos import bandeja, crear_equipo, exigir, sembrar_adjudicacion

pytestmark = pytest.mark.usefixtures("kdf_barato")

_POCOS = "Ayuntamiento de Pocos"
_MUCHOS = "Ayuntamiento de Muchos"


def test_cu56_buscar_y_recibir_lo_que_tiene_poca_competencia(client, api_db):
    """CU-56 — se filtra, se guarda como alerta y avisa; sin muestra o negociado, no."""
    from scheduler.jobs.event_dispatch import dispatch_pending
    from scheduler.kpi_precompute import run_kpi_precompute
    from scheduler.watchlist_rules_alerts import check_rules_and_notify

    ahora = datetime.now(UTC)
    hace_un_ano = (ahora - timedelta(days=365)).date().isoformat()
    for organo, ofertas in ((_POCOS, (1, 1, 2, 1, 1)), (_MUCHOS, (6, 7, 5, 6, 6))):
        for n, recibidas in enumerate(ofertas):
            resuelto = f"{organo[-5:]}-{n}"
            sembrar_licitacion(
                resuelto,
                f"Mantenimiento de la aplicación {n}",
                estado="ADJ",
                cpv="72267100",
                organo_contratacion=organo,
                fecha_publicacion=hace_un_ano,
            )
            sembrar_adjudicacion(
                resuelto,
                "Integra Sistemas SL",
                fecha_adjudicacion=hace_un_ano,
                n_ofertas_recibidas=recibidas,
            )
    hoy = {"fecha_publicacion": ahora.date().isoformat(), "fecha_extraccion": ahora.isoformat()}
    de_pocos = {"organo_contratacion": _POCOS, "cpv": "72267100", **hoy}
    sembrar_licitacion("EXP-POCA", "Mantenimiento de la sede electrónica", **de_pocos)
    sembrar_licitacion(
        "EXP-MUCHA",
        "Mantenimiento del portal",
        **{**de_pocos, "organo_contratacion": _MUCHOS},
    )
    # A un negociado sin publicidad solo va quien el órgano invita.
    sembrar_licitacion("EXP-NEGOCIADO", "Mantenimiento del ERP", procedimiento="3", **de_pocos)
    # De este CPV no hay con qué comparar.
    sembrar_licitacion("EXP-RARA", "Ordenadores", **{**de_pocos, "cpv": "30213000"})
    run_kpi_precompute()

    ana = abrir_sesion("poca-competencia@example.com", client, nombre="Ana")
    oid = crear_equipo(ana, "Consultora Competencia")
    en = {"organization_id": oid}

    lista = exigir(ana.get("/licitaciones/en-plazo"))["items"]
    esperadas = {"EXP-POCA": 1, "EXP-MUCHA": 6, "EXP-NEGOCIADO": None, "EXP-RARA": None}
    assert {f["id_externo"]: f["ofertas_esperadas"] for f in lista} == esperadas
    for id_externo, estimacion in esperadas.items():
        ficha = exigir(ana.get(f"/licitaciones/{id_externo}/competencia-esperada"))["ofertas"]
        assert ficha["estimacion"] == estimacion
        # Lo que no se estima dice por qué.
        assert (ficha["sin_datos"] is None) is (estimacion is not None)

    # Se escribe como se dice, y la vista previa cuenta la que casa.
    previa = exigir(
        ana.post("/watchlist/rules/preview", json={"frase": "licitaciones con poca competencia"})
    )
    assert (previa["regla"]["max_ofertas_esperadas"], previa["total"]) == (2, 1)
    regla = {"nombre": "Poca competencia", "max_ofertas_esperadas": 2, **en}
    exigir(ana.post("/watchlist/rules", json=regla), 201)
    [guardada] = exigir(ana.get("/watchlist/rules", params=en))["items"]
    assert (guardada["max_ofertas_esperadas"], guardada["match_count"]) == (2, 1)

    assert check_rules_and_notify() == 1
    dispatch_pending()
    [aviso] = bandeja(ana, oid)["items"]
    assert aviso["licitacion_id"] == "EXP-POCA"
