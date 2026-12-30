"""Escenario de la campana: solo lo que te concierne, y leído cuando lo abres.

Recorrido completo por la API con sesión real. Ver ``tests/escenarios.py`` y
``docs/casos-de-uso.md``.

Dos piezas no las hace una persona y por eso el escenario las lanza a mano,
en el orden del cierre: el job de reglas (``scheduler/watchlist_rules_alerts.py``),
que escribe ``watchlist_rule.matched`` en el outbox, y el despachador
(``scheduler/jobs/event_dispatch.dispatch_pending``), que reparte a la campana
la alerta de la regla y la mención.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.escenarios import abrir_sesion, sembrar_licitacion

pytestmark = pytest.mark.usefixtures("kdf_barato")


def _bandeja(sesion, oid: int, **params) -> dict:
    respuesta = sesion.get("/notifications/alerts", params={"organization_id": oid, **params})
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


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

    equipo = ana.post("/organizations", json={"name": "Consultora Campana"})
    assert equipo.status_code == 201, equipo.text
    oid = equipo.json()["id"]
    invitada = ana.post(
        f"/organizations/{oid}/members", json={"email": bea.email, "role": "member"}
    )
    assert invitada.status_code == 201, invitada.text

    # Lo de Ana: una regla suya que encontró algo…
    regla = ana.post(
        "/watchlist/rules", json={"nombre": "SAP", "keyword": "SAP", "organization_id": oid}
    )
    assert regla.status_code == 201, regla.text
    rule_id = regla.json()["id"]
    assert check_rules_and_notify() == 1
    # …y una mención de Bea en el hilo de una oportunidad del equipo.
    oportunidad = ana.post(
        "/pursuits", json={"licitacion_id": "EXP-CAMP-SAP", "organization_id": oid}
    )
    assert oportunidad.status_code == 201, oportunidad.text
    pid = oportunidad.json()["id"]
    comentario = bea.post(
        f"/pursuits/{pid}/comments",
        params={"organization_id": oid},
        json={"body": "@Ana ¿miras la solvencia técnica?"},
    )
    assert comentario.status_code == 201, comentario.text
    dispatch_pending()

    bandeja = _bandeja(ana, oid)
    assert bandeja["total"] == 2
    assert bandeja["sin_leer"] == 2
    por_tipo = {a["type"].split(":")[0]: a for a in bandeja["items"]}
    assert set(por_tipo) == {"rule_match", "pursuit_mencion"}
    assert por_tipo["rule_match"]["rule_id"] == rule_id
    assert por_tipo["rule_match"]["licitacion_id"] == "EXP-CAMP-SAP"
    # El expediente ya es una oportunidad: la campana enlaza a su ficha.
    assert por_tipo["pursuit_mencion"]["pursuit_id"] == pid
    assert "EXP-CAMP-MERCADO" not in {a["licitacion_id"] for a in bandeja["items"]}
    # El resumen antiguo ya no trae novedades de mercado (campo deprecado).
    resumen = ana.get("/notifications", params={"organization_id": oid}).json()
    assert resumen["items"] == []
    assert resumen["unread_count"] == 0

    # Mirar la campana no marca nada.
    assert _bandeja(ana, oid)["sin_leer"] == 2

    # Abrir la mención la marca a ella sola.
    mencion = por_tipo["pursuit_mencion"]["id"]
    leida = ana.post("/notifications/alerts/read", json={"ids": [mencion], "organization_id": oid})
    assert leida.status_code == 200, leida.text
    assert _bandeja(ana, oid)["sin_leer"] == 1
    assert [a["id"] for a in _bandeja(ana, oid, estado="leidas")["items"]] == [mencion]
    sin_leer = _bandeja(ana, oid, estado="sin_leer")
    assert [a["type"] for a in sin_leer["items"]] == ["rule_match"]

    # «Ver todas» pagina sin perder ninguna.
    primera = _bandeja(ana, oid, limit=1)
    segunda = _bandeja(ana, oid, limit=1, offset=1)
    assert primera["total"] == segunda["total"] == 2
    assert {primera["items"][0]["id"], segunda["items"][0]["id"]} == {
        a["id"] for a in bandeja["items"]
    }

    # «Silenciar esta regla» con el endpoint de reglas de siempre: deja de avisar.
    (actual,) = [
        r
        for r in ana.get("/watchlist/rules", params={"organization_id": oid}).json()["items"]
        if r["id"] == rule_id
    ]
    criterios = (
        "nombre", "keyword", "cpv", "min_importe", "ccaa", "frequency", "tecnologia",
        "organo", "procedimiento", "tipo_contrato", "banda_min", "plazo_min_dias",
        "max_importe", "provincia", "cierre_desde", "cierre_hasta",
    )  # fmt: skip
    pausada = ana.put(
        f"/watchlist/rules/{rule_id}",
        json={**{c: actual[c] for c in criterios}, "active": False, "organization_id": oid},
    )
    assert pausada.status_code == 200, pausada.text
    (despues,) = [
        r
        for r in ana.get("/watchlist/rules", params={"organization_id": oid}).json()["items"]
        if r["id"] == rule_id
    ]
    assert despues["active"] is False
    assert despues["keyword"] == "SAP"

    # «Marcar todo como leído» es una acción explícita.
    todas = ana.post("/notifications/alerts/read", json={"all": True, "organization_id": oid})
    assert todas.status_code == 200, todas.text
    assert _bandeja(ana, oid)["sin_leer"] == 0
    assert _bandeja(ana, oid)["total"] == 2

    # La bandeja de Bea es la suya: mencionar no se avisa a quien menciona.
    assert _bandeja(bea, oid)["total"] == 0


def test_cu10_lo_que_encuentra_una_alerta_se_revisa_en_el_radar(client, api_db):
    """CU-10 y CU-29 — un disparo es un aviso, y sus licitaciones se deciden en el Radar."""
    from scheduler.jobs.event_dispatch import dispatch_pending
    from scheduler.watchlist_rules_alerts import check_rules_and_notify

    ahora = datetime.now(UTC)
    campos = {
        "fecha_publicacion": ahora.date().isoformat(),
        "fecha_extraccion": ahora.isoformat(),
        "fecha_limite": (ahora + timedelta(days=30)).date().isoformat(),
    }
    for n in (1, 2, 3):
        publicada = (ahora - timedelta(days=3 - n)).date().isoformat()
        sembrar_licitacion(
            f"EXP-BANDEJA-{n}",
            f"Soporte SAP del lote {n}",
            **{**campos, "fecha_publicacion": publicada},
        )
    sembrar_licitacion("EXP-BANDEJA-PAPEL", "Suministro de papel", **campos)
    ana = abrir_sesion("bandeja-ana@example.com", client, nombre="Ana")
    oid = ana.post("/organizations", json={"name": "Consultora Bandeja"}).json()["id"]

    def _radar(**params) -> dict:
        respuesta = ana.get(
            "/analytics/scoring",
            params={
                "organization_id": oid,
                "exclude_dismissed": True,
                "de_mis_alertas": True,
                **params,
            },
        )
        assert respuesta.status_code == 200, respuesta.text
        return respuesta.json()

    def _ids(cuerpo: dict) -> set[str]:
        return {o["id_externo"] for o in cuerpo["opportunities"]}

    # Sin reglas no hay alertas, que no es lo mismo que tenerlo todo revisado.
    assert _radar()["reglas_activas"] == 0
    assert "EXP-BANDEJA-PAPEL" in _ids(_radar(de_mis_alertas=False))

    regla = {
        "nombre": "SAP",
        "keyword": "SAP",
        "frequency": "immediate",
        "organization_id": oid,
    }
    creada = ana.post("/watchlist/rules", json=regla)
    assert creada.status_code == 201, creada.text
    assert check_rules_and_notify() == 1
    dispatch_pending()

    # Un disparo, un aviso, con las tres licitaciones dentro.
    (aviso,) = _bandeja(ana, oid, agrupadas=True)["items"]
    assert aviso["title"] == "3 licitaciones nuevas para «SAP»"
    assert len(aviso["ids"]) == 3
    # Nombra la primera del disparo, que es la publicada más tarde.
    assert aviso["id"] == min(aviso["ids"])
    assert aviso["licitacion_id"] == "EXP-BANDEJA-3"
    leido = ana.post(
        "/notifications/alerts/read", json={"ids": aviso["ids"], "organization_id": oid}
    )
    assert leido.status_code == 200, leido.text
    assert _bandeja(ana, oid)["sin_leer"] == 0

    # La regla recién creada ya cuenta, y solo entra lo suyo.
    bandeja = _radar()
    assert bandeja["reglas_activas"] == 1
    assert _ids(bandeja) == {"EXP-BANDEJA-1", "EXP-BANDEJA-2", "EXP-BANDEJA-3"}

    # Lo descartado y lo que ya tiene oportunidad salen de la bandeja.
    ana.post("/radar/dismissals", json={"id_externo": "EXP-BANDEJA-1", "organization_id": oid})
    assert _ids(_radar()) == {"EXP-BANDEJA-2", "EXP-BANDEJA-3"}
    abierta = ana.post("/pursuits", json={"licitacion_id": "EXP-BANDEJA-2", "organization_id": oid})
    assert abierta.status_code == 201, abierta.text
    assert _ids(_radar()) == {"EXP-BANDEJA-3"}

    # Un aviso nuevo encuentra su licitación en la bandeja, aunque se acabe de mirar.
    sembrar_licitacion("EXP-BANDEJA-4", "Soporte SAP del lote 4", **campos)
    assert _ids(_radar()) == {"EXP-BANDEJA-3"}  # la caché de antes del aviso
    assert check_rules_and_notify() == 1
    dispatch_pending()
    assert _ids(_radar()) == {"EXP-BANDEJA-3", "EXP-BANDEJA-4"}

    # La regla es privada: en la misma organización, Bea no tiene alertas.
    bea = abrir_sesion("bandeja-bea@example.com", nombre="Bea")
    alta = ana.post(f"/organizations/{oid}/members", json={"email": bea.email, "role": "member"})
    assert alta.status_code == 201, alta.text
    de_bea = bea.get("/analytics/scoring", params={"organization_id": oid, "de_mis_alertas": True})
    assert (de_bea.json()["reglas_activas"], _ids(de_bea.json())) == (0, set())

    # Con la regla en pausa la bandeja se vacía sin esperar a que caduque la caché.
    pausada = ana.put(f"/watchlist/rules/{creada.json()['id']}", json={**regla, "active": False})
    assert pausada.status_code == 200, pausada.text
    assert _radar() == {
        "opportunities": [],
        "total_scored": 0,
        "signals": None,
        "reglas_activas": 0,
    }


def test_cu04_alerta_de_equipo_con_consentimiento_y_revision(client, api_db):
    """CU-04 y CU-29 — compartir no suscribe; la baja manda incluso con el aviso en cola."""
    from db.database import connect
    from scheduler.jobs.event_dispatch import dispatch_pending
    from scheduler.watchlist_rules_alerts import check_rules_and_notify
    from shared.dates import hoy_peninsular

    ana = abrir_sesion("equipo-ana@example.com", client, nombre="Ana")
    bea = abrir_sesion("equipo-bea@example.com", nombre="Bea")
    leo = abrir_sesion("equipo-leo@example.com", nombre="Leo")
    oid = ana.post("/organizations", json={"name": "Equipo SAP"}).json()["id"]
    for persona in (bea, leo):
        alta = ana.post(
            f"/organizations/{oid}/members", json={"email": persona.email, "role": "member"}
        )
        assert alta.status_code == 201, alta.text

    ruta = "/watchlist/rules"
    org = {"organization_id": oid}
    criterio = {**org, "keyword": "SAP", "frequency": "immediate"}
    rid = ana.post(ruta, json=criterio).json()["id"]
    regla = f"{ruta}/{rid}"
    equipo = f"{regla}/equipo"
    alta = {**org, "accion": "suscribir"}
    assert bea.get(ruta, params=org).json()["items"] == []
    assert bea.put(equipo, json=alta).status_code == 404
    compartir = {**criterio, "visibility": "organization"}
    assert ana.put(regla, json=compartir).status_code == 200
    assert bea.put(regla, json=criterio).status_code == 404
    assert bea.put(equipo, json={**alta, "user_id": leo.user_id}).status_code == 422
    assert bea.put(equipo, json={**alta, "organization_id": bea.organization_id}).status_code == 404

    def estado():
        (fila,) = bea.get(ruta, params=org).json()["items"]
        assert fila["email"] is None and not fila["equipo"]["propia"]
        return fila["equipo"]

    def entrada(codigo, dias):
        ahora = datetime.now(UTC).isoformat()
        sembrar_licitacion(
            codigo,
            "Soporte SAP",
            fecha_extraccion=ahora,
            fecha_publicacion=ahora[:10],
            fecha_limite=(hoy_peninsular() + timedelta(days=dias)).isoformat(),
        )

    assert not estado()["suscrita"]
    entrada("ANTERIOR", 4)
    assert check_rules_and_notify() == 1
    assert bea.put(equipo, json=alta).status_code == 200
    dispatch_pending()
    assert _bandeja(bea, oid)["total"] == 0
    assert _bandeja(leo, oid)["total"] == 0

    assert bea.put(equipo, json=alta).status_code == 200
    assert bea.put(equipo, json={**org, "accion": "asumir"}).status_code == 200
    assert ana.put(equipo, json={**org, "accion": "asumir"}).status_code == 409
    assert leo.put(equipo, json={**org, "accion": "urgentes"}).status_code == 200
    entrada("URGENTE", 2)
    entrada("NORMAL", 20)
    assert check_rules_and_notify() == 1
    dispatch_pending()
    assert check_rules_and_notify() == 0
    dispatch_pending()
    assert _bandeja(ana, oid)["total"] == 3
    assert _bandeja(bea, oid)["total"] == 2
    assert _bandeja(bea, bea.organization_id)["total"] == 0
    assert [a["licitacion_id"] for a in _bandeja(leo, oid)["items"]] == ["URGENTE"]
    with connect() as c:
        assert c.execute(
            "SELECT DISTINCT recipient_email FROM pending_digests WHERE entry_id = %s", (rid,)
        ).fetchall() == [(ana.email,)]

    actual = estado()
    assert actual["soy_responsable"] and not actual["revisada"]
    revisar = {**org, "accion": "revisar", "ultimo_aviso": actual["ultimo_aviso"]}
    assert leo.put(equipo, json=revisar).status_code == 409
    assert bea.put(equipo, json=revisar).status_code == 200
    assert estado()["revisada"]
    entrada("SIGUIENTE", 3)
    assert check_rules_and_notify() == 1
    assert leo.put(equipo, json={**org, "accion": "baja"}).status_code == 200
    dispatch_pending()
    assert _bandeja(leo, oid)["total"] == 1
    assert not estado()["revisada"]
    assert bea.put(equipo, json=revisar).status_code == 409

    assert ana.put(regla, json={**criterio, "visibility": "private"}).status_code == 200
    assert bea.get(ruta, params=org).json()["items"] == []
    assert ana.put(regla, json=compartir).status_code == 200
    assert not estado()["suscrita"] and estado()["responsable_id"] is None

    assert ana.put(equipo, json={**org, "accion": "baja"}).status_code == 409
    assert ana.put(equipo, json={**org, "accion": "asumir"}).status_code == 200
    assert estado()["responsable_nombre"] == "Ana"
    assert ana.put(equipo, json={**org, "accion": "soltar"}).status_code == 200
    assert bea.put(equipo, json=alta).status_code == 200
    assert bea.put(equipo, json={**org, "accion": "asumir"}).status_code == 200
    for rol in ("viewer", "member"):
        cambio = ana.put(
            f"/organizations/{oid}/members/{bea.user_id}",
            json={"user_id": bea.user_id, "role": rol, "status": "active"},
        )
        assert cambio.status_code == 200, cambio.text
        assert not estado()["suscrita"] and estado()["responsable_id"] is None


def test_cu04_escalado_personal_tras_24_h_sin_revision(client, api_db):
    """Un aviso por ciclo, nunca si se revisa, se retira el permiso o deja de compartirse."""
    from db.database import connect
    from db.events import pending_events
    from scheduler.jobs.event_dispatch import dispatch_pending
    from scheduler.watchlist_rules_alerts import check_rules_and_notify

    ana = abrir_sesion("escalado-ana@example.com", client, nombre="Ana")
    bea = abrir_sesion("escalado-bea@example.com", nombre="Bea")
    oid = ana.post("/organizations", json={"name": "Equipo de revisión"}).json()["id"]
    alta = ana.post(f"/organizations/{oid}/members", json={"email": bea.email, "role": "member"})
    assert alta.status_code == 201, alta.text
    org = {"organization_id": oid}
    criterios = {**org, "keyword": "SAP", "frequency": "immediate", "visibility": "organization"}
    rid = ana.post("/watchlist/rules", json=criterios).json()["id"]
    regla = f"/watchlist/rules/{rid}"

    def participar(persona, accion, codigo=200, **datos):
        respuesta = persona.put(f"{regla}/equipo", json={**org, "accion": accion, **datos})
        assert respuesta.status_code == codigo, respuesta.text

    def estado():
        return bea.get("/watchlist/rules", params=org).json()["items"][0]["equipo"]

    def revisar():
        participar(ana, "revisar", ultimo_aviso=estado()["ultimo_aviso"])

    def recibir(codigo, horas=240):
        ahora = datetime.now(UTC)
        sembrar_licitacion(
            codigo,
            "Soporte SAP",
            fecha_extraccion=ahora.isoformat(),
            fecha_publicacion=ahora.date().isoformat(),
            fecha_limite=(ahora + timedelta(hours=horas)).isoformat(),
        )
        assert check_rules_and_notify() == 1
        dispatch_pending()

    def vencer():
        with connect() as c:
            c.execute(
                "UPDATE watchlist_rule_members SET escalar_el = now() - interval '1 minute' "
                "WHERE rule_id = %s AND escalar_el IS NOT NULL",
                (rid,),
            )
        check_rules_and_notify()
        check_rules_and_notify()
        return [e for e in pending_events() if e["event_type"] == "watchlist_rule.sin_revision"]

    def escalados(persona):
        return [a for a in _bandeja(persona, oid)["items"] if a["type"] == "rule_sin_revision"]

    participar(ana, "asumir")
    participar(bea, "escalar", 409)
    participar(bea, "suscribir")
    recibir("SIN-PERMISO")
    assert not estado()["escalado"] and not vencer()
    participar(bea, "escalar")
    assert estado()["escalado"] and not vencer()
    recibir("UNO")
    recibir("DOS")
    assert not escalados(bea)
    assert len(vencer()) == 1
    dispatch_pending()
    assert [a["licitacion_id"] for a in escalados(bea)] == ["UNO"]
    assert not escalados(ana) and not vencer()
    revisar()

    # Una urgencia adelanta el aviso pendiente; otro expediente nunca lo retrasa.
    recibir("LEJANO")
    recibir("URGENTE", horas=3)
    recibir("POSTERIOR")
    check_rules_and_notify()
    dispatch_pending()
    assert [a["licitacion_id"] for a in escalados(bea)] == ["URGENTE", "UNO"]
    assert "24 h" not in escalados(bea)[0]["title"]
    assert not escalados(ana) and not vencer()
    revisar()

    recibir("REVISADO")
    assert len(vencer()) == 1
    revisar()
    dispatch_pending()
    recibir("CANCELADO")
    assert len(vencer()) == 1
    participar(bea, "no_escalar")
    participar(bea, "escalar")
    dispatch_pending()
    recibir("PRIVADO")
    assert len(vencer()) == 1
    assert ana.put(regla, json={**criterios, "visibility": "private"}).status_code == 200
    dispatch_pending()
    assert [a["licitacion_id"] for a in escalados(bea)] == ["URGENTE", "UNO"]
