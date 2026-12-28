"""Escenario de la campana: solo lo que te concierne, y leído cuando lo abres.

Dos piezas no las hace una persona y por eso el escenario las lanza a mano,
en el orden del cierre: el job de reglas (``scheduler/watchlist_rules_alerts.py``),
que escribe ``watchlist_rule.matched`` en el outbox, y el despachador
(``scheduler/jobs/event_dispatch.dispatch_pending``), que reparte a la campana
la alerta de la regla y la mención.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import abrir_oportunidad, bandeja, crear_equipo, exigir

pytestmark = pytest.mark.usefixtures("kdf_barato")


def _regla(sesion: Sesion, oid: int, rule_id: int) -> dict[str, Any]:
    reglas = sesion.get("/watchlist/rules", params={"organization_id": oid}).json()["items"]
    (regla,) = [r for r in reglas if r["id"] == rule_id]
    return regla


def test_cu29_la_campana_ensena_solo_lo_tuyo_y_lo_marca_al_abrirlo(client, api_db):
    """CU-29 — alertas propias, leídas una a una, todas a la vez, y la regla en pausa."""
    from scheduler.jobs.event_dispatch import dispatch_pending
    from scheduler.watchlist_rules_alerts import check_rules_and_notify

    ahora = datetime.now(UTC).isoformat()
    hoy = ahora[:10]
    # También entra hoy: la regla mira cuándo llegó a la base.
    sembrar_licitacion(
        "EXP-CAMP-SAP",
        "Soporte SAP para el ayuntamiento",
        fecha_publicacion=hoy,
        fecha_extraccion=ahora,
    )
    # Una novedad del mercado publicada hoy: no es de nadie, no va a la campana.
    sembrar_licitacion("EXP-CAMP-MERCADO", "Suministro de papel", fecha_publicacion=hoy)
    ana = abrir_sesion("campana-ana@example.com", client, nombre="Ana")
    bea = abrir_sesion("campana-bea@example.com", nombre="Bea")
    oid = crear_equipo(ana, "Consultora Campana", member=bea)
    en = {"organization_id": oid}

    # Lo de Ana: una regla suya que encontró algo…
    regla = {"nombre": "SAP", "keyword": "SAP", **en}
    rule_id = exigir(ana.post("/watchlist/rules", json=regla), 201)["id"]
    assert check_rules_and_notify() == 1
    # …y una mención de Bea en el hilo de una oportunidad del equipo.
    pid = abrir_oportunidad(ana, "EXP-CAMP-SAP", oid)["id"]
    comentario = {"body": "@Ana ¿miras la solvencia técnica?"}
    exigir(bea.post(f"/pursuits/{pid}/comments", params=en, json=comentario), 201)
    dispatch_pending()

    todo = bandeja(ana, oid)
    assert (todo["total"], todo["sin_leer"]) == (2, 2)
    por_tipo = {a["type"].split(":")[0]: a for a in todo["items"]}
    assert set(por_tipo) == {"rule_match", "pursuit_mencion"}
    assert por_tipo["rule_match"]["rule_id"] == rule_id
    assert por_tipo["rule_match"]["licitacion_id"] == "EXP-CAMP-SAP"
    # El expediente ya es una oportunidad: la campana enlaza a su ficha.
    assert por_tipo["pursuit_mencion"]["pursuit_id"] == pid
    assert "EXP-CAMP-MERCADO" not in {a["licitacion_id"] for a in todo["items"]}
    # El resumen antiguo ya no trae novedades de mercado (campo deprecado).
    resumen = ana.get("/notifications", params=en).json()
    assert (resumen["items"], resumen["unread_count"]) == ([], 0)

    # Mirar la campana no marca nada.
    assert bandeja(ana, oid)["sin_leer"] == 2

    # Abrir la mención la marca a ella sola.
    mencion = por_tipo["pursuit_mencion"]["id"]
    exigir(ana.post("/notifications/alerts/read", json={"ids": [mencion], **en}))
    assert bandeja(ana, oid)["sin_leer"] == 1
    assert [a["id"] for a in bandeja(ana, oid, estado="leidas")["items"]] == [mencion]
    assert [a["type"] for a in bandeja(ana, oid, estado="sin_leer")["items"]] == ["rule_match"]

    # «Ver todas» pagina sin perder ninguna.
    paginas = [bandeja(ana, oid, limit=1), bandeja(ana, oid, limit=1, offset=1)]
    assert [p["total"] for p in paginas] == [2, 2]
    assert {p["items"][0]["id"] for p in paginas} == {a["id"] for a in todo["items"]}

    # «Silenciar esta regla» con el endpoint de reglas de siempre: deja de avisar.
    actual = _regla(ana, oid, rule_id)
    criterios = (
        "nombre", "keyword", "cpv", "min_importe", "ccaa", "frequency", "tecnologia",
        "organo", "procedimiento", "tipo_contrato", "banda_min", "plazo_min_dias",
        "max_importe", "provincia", "cierre_desde", "cierre_hasta",
    )  # fmt: skip
    pausada = {**{c: actual[c] for c in criterios}, "active": False, **en}
    exigir(ana.put(f"/watchlist/rules/{rule_id}", json=pausada))
    despues = _regla(ana, oid, rule_id)
    assert (despues["active"], despues["keyword"]) == (False, "SAP")

    # «Marcar todo como leído» es una acción explícita.
    exigir(ana.post("/notifications/alerts/read", json={"all": True, **en}))
    todo = bandeja(ana, oid)
    assert (todo["total"], todo["sin_leer"]) == (2, 0)

    # La bandeja de Bea es la suya: mencionar no se avisa a quien menciona.
    assert bandeja(bea, oid)["total"] == 0
