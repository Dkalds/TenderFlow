"""Escenarios de cuentas objetivo, equipo y cuenta propia."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime, time, timedelta

import pytest

from services.previsto_mensual import guardar_previstos_del_mes
from shared.dates import hoy_peninsular
from tests.escenarios import PASSWORD, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    crear_equipo,
    exigir,
    insertar,
    invitar,
    maquina,
    mover,
    navegador,
    presentar,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")


def test_cu11_cuenta_objetivo_del_organo_a_su_ficha(client, api_db):
    """CU-11 — buscar un órgano, convertirlo en cuenta, leer su ficha y soltarla."""
    organo = "Consejería de Hacienda de Pruebas"
    sembrar_licitacion("EXP-CTA-1", "Soporte SAP", organo_contratacion=organo)
    sembrar_licitacion("EXP-CTA-2", "Licencias SAP", organo_contratacion=organo)
    sembrar_licitacion("EXP-CTA-3", "Limpieza", organo_contratacion="Otro órgano cualquiera")
    sesion = abrir_sesion("cuentas@example.com", client)

    (candidato,) = exigir(sesion.get("/cuentas/buscar-organos", params={"q": "Hacienda"}))
    assert (candidato["organo_nombre"], candidato["expedientes"]) == (organo, 2)
    assert candidato["cuenta_id"] is None

    hacienda = {"organo": organo, "nombre": "Hacienda"}
    cid = exigir(sesion.post("/cuentas", json=hacienda), 201)["id"]

    # El buscador ya sabe que ese órgano es de una cuenta.
    (candidato,) = sesion.get("/cuentas/buscar-organos", params={"q": "Hacienda"}).json()
    assert candidato["cuenta_id"] == cid
    assert exigir(sesion.get(f"/cuentas/{cid}"))["cuenta"]["nombre"] == "Hacienda"

    exigir(sesion.patch(f"/cuentas/{cid}", json={"nota": "Renueva soporte cada dos años"}))
    (cuenta,) = sesion.get("/cuentas").json()
    assert cuenta["nota"] == "Renueva soporte cada dos años"
    assert [f["cuenta_id"] for f in exigir(sesion.get("/cuentas/resumen"))["filas"]] == [cid]

    exigir(sesion.delete(f"/cuentas/{cid}"), 204)
    assert sesion.get("/cuentas").json() == []
    exigir(sesion.get(f"/cuentas/{cid}"), 404)


def test_cu12_equipo_invitar_colaborar_y_retirar_el_acceso(client, api_db):
    """CU-12 — una organización de dos: el rol decide qué puede hacer cada una."""
    sembrar_licitacion("EXP-EQ-1", "Portal del empleado SAP")
    duena = abrir_sesion("duena@example.com", client)
    colega = abrir_sesion("colega@example.com")
    oid = crear_equipo(duena, "Consultora de Pruebas")
    en = {"organization_id": oid}

    def cambiar_acceso(rol: str, estado: str) -> None:
        cambio = {"user_id": colega.user_id, "role": rol, "status": estado}
        exigir(duena.put(f"/organizations/{oid}/members/{colega.user_id}", json=cambio))

    # Antes de invitarla, la organización no existe para la colega.
    exigir(colega.get("/pursuits", params=en), 403)

    invitar(duena, oid, colega, "viewer")
    miembros = duena.get(f"/organizations/{oid}/members").json()
    assert {m["email"]: m["role"] for m in miembros} == {
        duena.email: "owner",
        colega.email: "viewer",
    }
    pid = abrir_oportunidad(duena, "EXP-EQ-1", oid)["id"]

    # Como lectora ve la oportunidad, pero no la mueve.
    exigir(colega.get(f"/pursuits/{pid}", params=en))
    mover(colega, pid, 403, oid=oid, status="qualifying")

    # Ascendida a miembro, sí; y la dueña ve su trabajo.
    cambiar_acceso("member", "active")
    mover(colega, pid, oid=oid, status="qualifying")
    comentario = {"body": "He pedido el pliego técnico."}
    exigir(colega.post(f"/pursuits/{pid}/comments", params=en, json=comentario), 201)
    hilo = duena.get(f"/pursuits/{pid}/comments", params=en).json()
    assert [c["body"] for c in hilo["items"]] == ["He pedido el pliego técnico."]
    assert duena.get(f"/pursuits/{pid}", params=en).json()["status"] == "qualifying"

    # Retirado el acceso, deja de ver la organización.
    cambiar_acceso("member", "revoked")
    exigir(colega.get(f"/pursuits/{pid}", params=en), 403)


def test_cu12_quien_se_va_deja_sus_ofertas_en_otras_manos(client, api_db):
    """CU-12 — la baja y el relevo son una sola operación, y deshacerla lo devuelve todo."""
    for numero in (1, 2):
        sembrar_licitacion(f"EXP-REL-{numero}", f"Expediente {numero}")
    duena = abrir_sesion("duena@example.com", client)
    sale, sigue, mira = (abrir_sesion(f"{n}@example.com") for n in ("sale", "sigue", "mira"))
    oid = crear_equipo(duena, "Consultora de Pruebas", member=sale, viewer=mira)
    invitar(duena, oid, sigue, "member")
    en = {"organization_id": oid}
    suya = abrir_oportunidad(sale, "EXP-REL-1", oid)["id"]
    ajena = abrir_oportunidad(duena, "EXP-REL-2", oid)["id"]

    def tarea(pid: int, titulo: str, persona: int) -> int:
        cuerpo = {"titulo": titulo, "responsable_user_id": persona}
        return exigir(duena.post(f"/pursuits/{pid}/tasks", params=en, json=cuerpo), 201)["id"]

    memoria = tarea(suya, "Memoria", sale.user_id)
    certificados = tarea(ajena, "Certificados", sale.user_id)
    ya_suya = tarea(ajena, "Revisar", sigue.user_id)

    def acceso(estado: str, relevos: list[dict], codigo: int = 200) -> None:
        cambio = {"user_id": sale.user_id, "role": "member", "status": estado, "relevos": relevos}
        exigir(duena.put(f"/organizations/{oid}/members/{sale.user_id}", json=cambio), codigo)

    def reparto() -> dict[int, tuple[int, dict[int, list[int]]]]:
        ofertas = exigir(duena.get("/pursuits/pulso", params=en))["ofertas"]
        return {
            o["pursuit_id"]: (
                o["responsable_user_id"],
                {t["user_id"]: t["tarea_ids"] for t in o["tareas"]},
            )
            for o in ofertas
        }

    antes = reparto()
    assert antes == {
        suya: (sale.user_id, {sale.user_id: [memoria]}),
        ajena: (duena.user_id, {sale.user_id: [certificados], sigue.user_id: [ya_suya]}),
    }

    # Ni quien solo mira ni quien se va pueden recibir una oferta, y entonces no hay baja.
    acceso("revoked", [{"pursuit_id": suya, "con_user_id": mira.user_id}], 403)
    acceso("revoked", [{"pursuit_id": suya, "con_user_id": sale.user_id}], 403)
    exigir(sale.get("/pursuits", params=en))

    acceso(
        "revoked",
        [
            {"pursuit_id": suya, "con_user_id": sigue.user_id},
            {"pursuit_id": ajena, "con_user_id": sigue.user_id, "responsable": False},
        ],
    )
    exigir(sale.get("/pursuits", params=en), 403)
    assert reparto() == {
        suya: (sigue.user_id, {sigue.user_id: [memoria]}),
        ajena: (duena.user_id, {sigue.user_id: [certificados, ya_suya]}),
    }
    cambio = exigir(duena.get(f"/pursuits/{suya}", params=en))["events"][-1]["payload"]["changes"]
    assert cambio == {"responsible_user_id": {"from": sale.user_id, "to": sigue.user_id}}

    # Deshacer: vuelve con lo suyo, y quien lo cogió se queda con lo que ya tenía.
    acceso(
        "active",
        [
            {"pursuit_id": suya, "con_user_id": sigue.user_id, "tarea_ids": [memoria]},
            {
                "pursuit_id": ajena,
                "con_user_id": sigue.user_id,
                "responsable": False,
                "tarea_ids": [certificados],
            },
        ],
    )
    assert reparto() == antes


def test_cu12_una_oferta_que_nadie_mueve_se_ve_quieta(client, api_db, monkeypatch):
    """CU-12 — comentar o cambiarla cuenta; abrir la pestaña Decisión, no."""
    duena = abrir_sesion("duena@example.com", client)
    oid = crear_equipo(duena, "Consultora de Pruebas")
    en = {"organization_id": oid}
    ids = []
    for numero in (1, 2):
        sembrar_licitacion(f"EXP-PUL-{numero}", f"Expediente {numero}")
        ids.append(abrir_oportunidad(duena, f"EXP-PUL-{numero}", oid)["id"])
    comentario = {"body": "¿Seguimos?"}
    exigir(duena.post(f"/pursuits/{ids[0]}/comments", params=en, json=comentario), 201)

    hoy = hoy_peninsular() + timedelta(days=9)
    monkeypatch.setattr(
        "services.pulso_equipo.hoy_peninsular", lambda *de: hoy_peninsular(*de) if de else hoy
    )
    ayer = datetime.combine(hoy - timedelta(days=1), time(12), tzinfo=UTC).isoformat()
    for pid, tipo in zip(ids, ("checklist_evaluated", "pursuit.updated"), strict=True):
        insertar(
            "pursuit_events",
            pursuit_id=pid,
            organization_id=oid,
            event_type=tipo,
            actor_user_id=duena.user_id,
            payload_json="{}",
            idempotency_key=f"{tipo}-{pid}",
            created_at=ayer,
        )

    pulso = exigir(duena.get("/pursuits/pulso", params=en))
    assert {o["pursuit_id"]: (o["dias_sin_moverse"], o["quieta"]) for o in pulso["ofertas"]} == {
        ids[0]: (9, True),
        ids[1]: (1, False),
    }
    assert (pulso["quietas"], pulso["movidas_semana"]) == (1, 1)
    quieta = next(o for o in pulso["ofertas"] if o["quieta"])
    # Abrirla y comentarla, el mismo día: una marca con lo que más pesa.
    assert [(m["dia"], m["evento"], m["movimientos"]) for m in quieta["momentos"]] == [
        (4, "pursuit.created", 2)
    ]

    exigir(abrir_sesion("ajena@example.com").get("/pursuits/pulso", params=en), 403)


def test_cu13_lo_de_una_organizacion_no_se_ve_desde_otra(client, api_db):
    """CU-13 — dos clientes del producto no se cruzan datos, ni por id directo."""
    sembrar_licitacion("EXP-AIS-1", "Expediente compartido por el mercado")
    una = abrir_sesion("una@example.com", client)
    ajena = abrir_sesion("ajena@example.com")

    pid = abrir_oportunidad(una, "EXP-AIS-1")["id"]
    exigir(una.post("/watchlist/items", json={"id_externo": "EXP-AIS-1"}), 201)
    regla = una.post("/watchlist/rules", json={"keyword": "compartido"}).json()["id"]

    # Con su propia organización, la ajena no encuentra nada de la otra.
    assert ajena.get("/pursuits").json()["total"] == 0
    exigir(ajena.get(f"/pursuits/{pid}"), 404)
    assert ajena.get("/watchlist/items").json()["items"] == []
    exigir(ajena.get(f"/watchlist/rules/{regla}/matches"), 404)

    # Y pidiendo la organización de la otra por su id, se le niega.
    exigir(ajena.get("/pursuits", params={"organization_id": una.organization_id}), 403)
    mover(ajena, pid, 403, oid=una.organization_id, status="qualifying")

    # El mismo expediente sí puede abrirlo cada una por su cuenta.
    abrir_oportunidad(ajena, "EXP-AIS-1")
    assert una.get("/pursuits").json()["total"] == 1


def test_cu14_clave_de_api_crear_usar_rotar_y_revocar(client, api_db):
    """CU-14 — la clave abre la API sin sesión, rotarla entrega una nueva y revocarla la apaga."""
    sembrar_licitacion("EXP-KEY-1", "Integración con el ERP", tecnologia="SAP")
    sesion = abrir_sesion("integra@example.com", client)
    creada = exigir(sesion.post("/me/keys", json={"name": "Integración CRM"}), 201)
    token = creada["api_key"]

    # El listado nombra la clave, pero no vuelve a enseñar el token.
    claves = sesion.get("/me/keys")
    assert [c["name"] for c in claves.json()["items"]] == ["Integración CRM"]
    assert token not in claves.text

    # Un cliente sin cookies entra con la clave y lee el mercado.
    mercado = "/api/v1/licitaciones"
    exigir(navegador().get(mercado), 401)
    vieja = maquina(token)
    assert [i["id_externo"] for i in exigir(vieja.get(mercado))["items"]] == ["EXP-KEY-1"]
    # Nace con el mínimo privilegio: lee datos, no lo personal de su dueña.
    exigir(vieja.get("/api/v1/watchlist/items"), 403)

    rotada = exigir(sesion.post("/me/keys/rotate", params={"key_id": creada["id"]}), 201)
    assert rotada["new_token"] != token
    nueva = maquina(rotada["new_token"])
    exigir(nueva.get(mercado))
    # Durante la gracia la vieja sigue abriendo: la integración migra sin cortes.
    exigir(vieja.get(mercado))

    # Migrada la integración, revocar la vieja la apaga al momento, sin esperar
    # a que acabe la gracia, y la nueva sigue valiendo.
    exigir(sesion.delete(f"/me/keys/{creada['id']}"), 204)
    exigir(vieja.get(mercado), 401)
    exigir(nueva.get(mercado))
    claves = {c["name"]: c["is_active"] for c in sesion.get("/me/keys").json()["items"]}
    assert claves == {"Integración CRM": False, "Integración CRM (rotada)": True}


def test_cu15_exportar_mis_datos_y_borrar_la_cuenta(client, api_db):
    """CU-15 — RGPD: lo que guardé sale en mi exportación, y borrar la cuenta cierra la puerta."""
    sembrar_licitacion("EXP-RGPD-1", "Expediente seguido")
    sesion = abrir_sesion("rgpd@example.com", client)
    exigir(sesion.post("/watchlist/items", json={"id_externo": "EXP-RGPD-1"}), 201)
    descarte = {"id_externo": "EXP-RGPD-1", "motivo": "Fuera de nuestra zona"}
    exigir(sesion.post("/radar/dismissals", json=descarte), 201)
    # Con precio: es un Decimal, y JSON no lo sabe escribir solo.
    mover(sesion, abrir_oportunidad(sesion, "EXP-RGPD-1")["id"], offer_price_eur=95_000.5)

    exportacion = sesion.get("/me/data")
    assert exportacion.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exportacion.content)) as paquete:
        contenido = "".join(
            paquete.read(nombre).decode("utf-8", errors="replace") for nombre in paquete.namelist()
        )
    assert "EXP-RGPD-1" in contenido
    assert "Fuera de nuestra zona" in contenido
    assert "95000.5" in contenido
    assert sesion.email in contenido

    token = sesion.post("/me/keys", json={"name": "Clave que debe morir"}).json()["api_key"]

    # Sin la confirmación explícita no se borra nada.
    exigir(sesion.delete("/me"), 422)
    exigir(sesion.get("/auth/me"))
    exigir(sesion.delete("/me", json={"confirmation": "DELETE"}))

    # La sesión ya no vale, la clave tampoco y las credenciales tampoco.
    exigir(sesion.get("/auth/me"), 401)
    exigir(maquina(token).get("/api/v1/licitaciones"), 401)
    credenciales = {"email": sesion.email, "password": PASSWORD}
    relogin = sesion.client.post("/api/v1/auth/login", json=credenciales)
    assert relogin.status_code in (401, 403), relogin.text


def test_cu24_direccion_ve_la_carga_y_la_actividad_del_equipo(client, api_db):
    """CU-24 — quién lleva qué y qué se ha movido, y solo para quien dirige."""
    sembrar_licitacion("EXP-DIR-1", "Mantenimiento de aplicaciones")
    sembrar_licitacion("EXP-DIR-2", "Oficina técnica SAP")
    jefa = abrir_sesion("jefa@example.com", client, nombre="Julia Jefa")
    tecnica = abrir_sesion("tecnica@example.com", nombre="Teresa Técnica")
    oid = crear_equipo(jefa, "Equipo de Dirección", member=tecnica)
    en = {"organization_id": oid}

    propia = abrir_oportunidad(jefa, "EXP-DIR-1", oid)["id"]
    delegada = abrir_oportunidad(jefa, "EXP-DIR-2", oid)["id"]
    asignada = mover(jefa, delegada, oid=oid, responsible_user_id=tecnica.user_id)
    assert asignada["responsible_name"] == "Teresa Técnica"

    # La técnica trabaja la suya: la mueve y deja una tarea con fecha.
    mover(tecnica, delegada, oid=oid, status="qualifying")
    aval = {"titulo": "Pedir el aval", "vence": "2026-12-01"}
    exigir(tecnica.post(f"/pursuits/{delegada}/tasks", params=en, json=aval), 201)

    # Dirección ve la carga repartida entre las dos.
    carga = exigir(jefa.get("/pursuits/direccion/carga", params=en))
    assert carga["total_abiertas"] == 2
    assert {r["nombre"]: r["abiertas"] for r in carga["responsables"]} == {
        "Julia Jefa": 1,
        "Teresa Técnica": 1,
    }

    # Y el movimiento de la técnica, con su nombre y lo que cambió.
    actividad = jefa.get("/pursuits/actividad", params=en).json()["items"]
    cambio = {"campo": "status", "desde": "identified", "hasta": "qualifying"}
    movimiento = next(item for item in actividad if cambio in item["cambios"])
    assert (movimiento["pursuit_id"], movimiento["actor"]) == (delegada, "Teresa Técnica")
    assert {i["pursuit_id"] for i in actividad} == {propia, delegada}

    tareas = jefa.get("/pursuits/tasks/agenda", params=en).json()
    assert [t["titulo"] for t in tareas] == ["Pedir el aval"]
    assert exigir(jefa.get("/pursuits/direccion", params=en))["cierres"] == 0

    # El cuadro de Dirección es para quien dirige: una miembro no entra.
    exigir(tecnica.get("/pursuits/direccion", params=en), 403)
    exigir(tecnica.get("/pursuits/direccion/carga", params=en), 403)


def test_cu24_direccion_corrige_el_anio_cerrado_y_ve_lo_que_vence_y_lo_que_preveia(client, api_db):
    """CU-24 — el objetivo del año pasado, los contratos que se acaban y el previsto de cada mes."""
    hoy = hoy_peninsular()
    sembrar_licitacion("EXP-ANIO-1", "Soporte SAP")
    jefa = abrir_sesion("jefa@example.com", client, nombre="Julia Jefa")
    oid = crear_equipo(jefa, "Equipo de Dirección")
    en = {"organization_id": oid}
    ajustes = f"/organizations/{oid}/settings"

    def cuadro() -> dict:
        return exigir(jefa.get("/pursuits/direccion", params=en))

    # El año pasado ganó algo: sin ningún cierre no hay año que enseñar.
    sembrar_licitacion("EXP-ANIO-0", "Oficina técnica")
    entonces = f"{hoy.year - 1}-06-01T10:00:00+00:00"
    insertar(
        "pursuits",
        licitacion_id="EXP-ANIO-0",
        organization_id=oid,
        status="won",
        outcome="won",
        awarded_amount_eur=200_000,
        identified_at=entonces,
        closed_at=entonces,
        created_at=entonces,
        updated_at=entonces,
    )

    # Pone el objetivo de este año y luego corrige el del pasado: cada uno se queda con el suyo.
    exigir(jefa.put(ajustes, json={"objetivo_anual_eur": 500_000}))
    pasado = {"objetivo_anual_eur": 300_000, "objetivo_anio": hoy.year - 1}
    assert exigir(jefa.put(ajustes, json=pasado))["objetivo_anual_eur"] == 500_000
    visto = cuadro()
    assert visto["objetivo"]["objetivo_eur"] == 500_000
    assert visto["anio_anterior"]["objetivo"]["objetivo_eur"] == 300_000

    # Gana un contrato que termina en tres meses y no tiene renovación.
    pid = abrir_oportunidad(jefa, "EXP-ANIO-1", oid)["id"]
    presentar(jefa, pid, oid=oid, offer_price_eur=120_000)
    mover(jefa, pid, oid=oid, status="won", awarded_amount_eur=120_000)
    (contrato,) = exigir(jefa.get("/pursuits/cartera", params=en))
    fin = {"fecha_fin": (hoy + timedelta(days=90)).isoformat()}
    exigir(jefa.patch(f"/pursuits/cartera/{contrato['id']}", params=en, json=fin))
    vence = exigir(jefa.get("/pursuits/cartera/resumen", params=en))
    assert (vence["vencen_6_meses"], vence["vencen_6_meses_importe_eur"]) == (1, 120_000)
    assert vence["sin_renovacion_preparada"] == 1

    # El trabajo del mes guarda su previsto, y Dirección lo enseña con la misma cifra.
    assert guardar_previstos_del_mes() == 1
    visto = cuadro()
    assert visto["previstos"] == [
        {
            "mes": hoy.replace(day=1).isoformat(),
            "fin_previsto_eur": visto["cumbre"]["fin_previsto_eur"],
        }
    ]


def test_cu24_pasar_una_oferta_no_pisa_a_quien_la_movio(client, api_db):
    """CU-24 — la oferta pasa con sus tareas, y con un reparto viejo se dice en vez de pisar."""
    cierre = f"{hoy_peninsular() + timedelta(days=10)}T10:00:00+00:00"
    sembrar_licitacion("EXP-PASA", "Soporte SAP", fecha_limite=cierre)
    jefa = abrir_sesion("jefa@example.com", client, nombre="Julia Jefa")
    tecnica = abrir_sesion("tecnica@example.com", nombre="Teresa Técnica")
    oid = crear_equipo(jefa, "Equipo de Dirección", member=tecnica)
    en = {"organization_id": oid}
    pid = abrir_oportunidad(jefa, "EXP-PASA", oid)["id"]
    tarea = {"titulo": "Memoria", "horas_estimadas": 8, "responsable_user_id": jefa.user_id}
    exigir(jefa.post(f"/pursuits/{pid}/tasks", params=en, json=tarea), 201)

    def ofertas() -> dict[int, dict]:
        proxima = exigir(jefa.get("/pursuits/direccion/carga", params=en))["proxima"]
        return {p["user_id"]: o for p in proxima["personas"] for o in p["ofertas"]}

    [(de, vista)] = ofertas().items()
    assert (de, vista["responsable_user_id"]) == (jefa.user_id, jefa.user_id)

    # Mientras Dirección la mira, la técnica le pone el precio: lo que hay en pantalla ya es viejo.
    mover(tecnica, pid, oid=oid, offer_price_eur=90_000)
    pasar = {"responsible_user_id": tecnica.user_id}
    mover(jefa, pid, 409, oid=oid, **pasar, expected_version=vista["version"])

    # Con el reparto pedido otra vez, pasa: la tarea y, al final, quien la lleva.
    [vista] = ofertas().values()
    suya = {"responsable_user_id": tecnica.user_id}
    for tarea_id in vista["tareas"]:
        exigir(jefa.patch(f"/pursuits/{pid}/tasks/{tarea_id}", params=en, json=suya))
    pasada = mover(jefa, pid, oid=oid, **pasar, expected_version=vista["version"])
    [(quien, tras)] = ofertas().items()
    assert (quien, tras["responsable_user_id"]) == (tecnica.user_id, tecnica.user_id)
    assert tras["version"] == pasada["version"]
