"""CU-49 — a qué obliga un contrato ganado y si se está cumpliendo.

Por la API con sesión real (``tests/escenarios.py``). Solo se siembra lo que trae
la ingesta: el expediente, su documento y la ficha.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest

from db.database import connect
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from shared.dates import hoy_peninsular
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion

_CITA = "La disponibilidad mensual será como mínimo del 99,5 %"


def _sembrar(licitacion_id: str, *, con_ficha: bool = True) -> None:
    sembrar_licitacion(licitacion_id, "Soporte de la plataforma")
    if not con_ficha:
        return
    with connect() as c:
        doc = c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri, filename) "
            "VALUES (%s, 'legal', %s, 'PCAP.pdf') RETURNING id",
            (licitacion_id, f"https://placsp.example/{licitacion_id}.pdf"),
        ).fetchone()

    def hecho(texto: str, **campos: Any) -> dict[str, Any]:
        cita = {"documento_id": int(doc[0]), "page_number": 31, "quote": texto}
        return {"description": texto, "confidence": 0.9, "evidence": [cita], **campos}

    TenderFactSheetsRepository().upsert(
        licitacion_id=licitacion_id,
        status="extracted",
        extraction_version="test",
        model="test",
        facts={
            "service_levels": [hecho(_CITA, name="Disponibilidad", target="99,5 % mensual")],
            "penalties": [hecho("300 € por cada día de demora", amount_eur=300)],
            "guarantees": [hecho("Garantía definitiva del 5 %", amount_eur=12_500)],
        },
        field_count=3,
        evidence_count=3,
    )


def _ganar(sesion: Sesion, licitacion_id: str) -> tuple[int, int]:
    """Abre, prepara, presenta y gana. Devuelve la oportunidad y su contrato."""
    creada = sesion.post("/pursuits", json={"licitacion_id": licitacion_id})
    assert creada.status_code == 201, creada.text
    pursuit_id = int(creada.json()["id"])
    for cambios in (
        {"decision": "go", "decision_reason": "Encaja", "status": "preparing"},
        {"status": "submitted", "offer_price_eur": 200_000},
        {"status": "won", "awarded_amount_eur": 200_000},
    ):
        movida = sesion.patch(f"/pursuits/{pursuit_id}", json=cambios)
        assert movida.status_code == 200, movida.text
    (contrato,) = sesion.get("/pursuits/cartera").json()
    return pursuit_id, int(contrato["id"])


def _ok(respuesta: Any) -> dict[str, Any]:
    assert respuesta.status_code == 200, respuesta.text
    cuerpo: dict[str, Any] = respuesta.json()
    return cuerpo


def _tareas_en_agenda(sesion: Sesion) -> list[tuple[str, str | None]]:
    items = _ok(sesion.get("/pursuits/agenda"))["items"]
    return [(i["tarea_texto"], i["due_date"]) for i in items if i["kind"] == "tarea"]


def test_cu49_del_pliego_a_la_revision_con_penalizacion(client, api_db):
    """CU-49 — proponer con cita, aceptar, descartar, añadir, revisar y corregir."""
    hoy = hoy_peninsular()
    _sembrar("EXP-OBLIGA")
    sesion = abrir_sesion("obligaciones@example.com", client)
    pursuit_id, cid = _ganar(sesion, "EXP-OBLIGA")
    base = f"/pursuits/cartera/{cid}/obligaciones"
    # Lo que quedó sin cerrar de la oferta no es una obligación del contrato.
    resto = sesion.post(f"/pursuits/{pursuit_id}/tasks", json={"titulo": "Pedir certificado"})
    assert resto.status_code == 201, resto.text

    # El pliego propone; nadie ha aceptado nada.
    inicio = _ok(sesion.get(base))
    assert inicio["estado_ficha"] == "extraida"
    assert (inicio["vigentes"], inicio["penalizaciones_eur"]) == ([], None)
    sla, demora, garantia = inicio["propuestas"]
    assert (sla["titulo"], sla["origen"]) == ("Disponibilidad", "pliego")
    assert (sla["citas"][0]["quote"], sla["citas"][0]["page_number"]) == (_CITA, 31)
    assert garantia["importe_eur"] == 12_500

    # Aceptar con fecha y responsable la lleva a la agenda; descartar, no.
    toca = (hoy + timedelta(days=3)).isoformat()
    ruta = f"{base}/{sla['clave']}"
    aceptada = _ok(
        sesion.patch(
            ruta,
            json={
                "estado": "vigente",
                "proxima_revision": toca,
                "responsable_user_id": sesion.user_id,
            },
        )
    )
    assert [o["clave"] for o in aceptada["vigentes"]] == [sla["clave"]]
    assert aceptada["vigentes"][0]["proxima_revision"] == toca
    assert aceptada["vigentes"][0]["responsable_user_id"] == sesion.user_id
    tras = _ok(sesion.patch(f"{base}/{demora['clave']}", json={"estado": "descartada"}))
    assert [o["clave"] for o in tras["propuestas"]] == [garantia["clave"]]
    assert [o["clave"] for o in tras["descartadas"]] == [demora["clave"]]
    assert _tareas_en_agenda(sesion) == [("Revisar: Disponibilidad", toca)]

    # Cambiar la fecha mueve la misma tarea, sin aceptar la obligación otra vez.
    movida = (hoy + timedelta(days=5)).isoformat()
    refechada = _ok(sesion.patch(ruta, json={"estado": "vigente", "proxima_revision": movida}))
    assert refechada["vigentes"][0]["responsable_user_id"] is None
    assert _tareas_en_agenda(sesion) == [("Revisar: Disponibilidad", movida)]

    # La ficha se vuelve a leer con otra redacción: lo aceptado no cambia.
    with connect() as c:
        c.execute("UPDATE tender_fact_sheets SET data_json ='{}'")
    releida = _ok(sesion.get(base))
    assert releida["propuestas"] == []
    assert releida["vigentes"][0]["citas"][0]["quote"] == _CITA

    # A mano, sin cita y declarado como tal.
    con_manual = _ok(sesion.post(base, json={"titulo": "Informe trimestral de seguimiento"}))
    manual = con_manual["vigentes"][-1]
    assert (manual["origen"], manual["citas"], manual["proxima_revision"]) == ("manual", [], None)

    # Revisar cierra la tarea y abre la siguiente.
    siguiente = (hoy + timedelta(days=30)).isoformat()
    revisada = _ok(
        sesion.post(
            f"{ruta}/revisiones",
            json={
                "fecha": hoy.isoformat(),
                "cumple": False,
                "nota": "Caída del día 4",
                "penalizacion_eur": 450.5,
                "proxima_revision": siguiente,
            },
        )
    )
    [revision] = revisada["vigentes"][0]["revisiones"]
    assert (revision["cumple"], revision["penalizacion_eur"]) == (False, 450.5)
    assert revisada["penalizaciones_eur"] == 450.5
    assert _tareas_en_agenda(sesion) == [("Revisar: Disponibilidad", siguiente)]

    # Corregir es otro evento: el importe se sustituye, y la tarea sigue abierta.
    corregida = _ok(
        sesion.post(
            f"{ruta}/revisiones",
            json={
                "fecha": hoy.isoformat(),
                "cumple": False,
                "penalizacion_eur": 400,
                "corrige": revision["id"],
            },
        )
    )
    [final] = corregida["vigentes"][0]["revisiones"]
    assert (final["penalizacion_eur"], final["corregida"]) == (400, True)
    assert corregida["penalizaciones_eur"] == 400
    assert corregida["vigentes"][0]["proxima_revision"] == siguiente
    with connect() as c:
        filas = c.execute(
            "SELECT payload_json FROM pursuit_events "
            "WHERE pursuit_id = %s AND event_type = 'obligacion_contrato' ORDER BY id",
            (pursuit_id,),
        ).fetchall()
    importes = [
        json.loads(f[0])["penalizacion_eur"] for f in filas if '"accion": "revision"' in f[0]
    ]
    assert importes == [450.5, 400]

    # Descartar retira la revisión pendiente, pero el dinero ya se perdió.
    fuera = _ok(sesion.patch(ruta, json={"estado": "descartada"}))
    assert fuera["penalizaciones_eur"] == 400
    assert _tareas_en_agenda(sesion) == []


def test_cu49_errores_que_se_explican(client, api_db):
    """CU-49 — sin ficha se dice, y un cambio sin sentido no escribe nada."""
    hoy = hoy_peninsular()
    _sembrar("EXP-SIN-FICHA", con_ficha=False)
    sesion = abrir_sesion("sin-ficha@example.com", client)
    _, cid = _ganar(sesion, "EXP-SIN-FICHA")
    base = f"/pursuits/cartera/{cid}/obligaciones"
    assert _ok(sesion.get(base))["estado_ficha"] == "sin_ficha"

    ayer = (hoy - timedelta(days=1)).isoformat()
    manana = (hoy + timedelta(days=1)).isoformat()
    pasada = sesion.post(base, json={"titulo": "Informe", "proxima_revision": ayer})
    assert pasada.status_code == 422
    assert "fecha pasada" in pasada.json()["detail"]
    assert sesion.patch(f"{base}/no-existe", json={"estado": "vigente"}).status_code == 404

    clave = _ok(sesion.post(base, json={"titulo": "Informe"}))["vigentes"][0]["clave"]
    revisiones = f"{base}/{clave}/revisiones"
    futura = sesion.post(revisiones, json={"fecha": manana, "cumple": True})
    assert futura.status_code == 422
    ajena = sesion.post(revisiones, json={"fecha": ayer, "cumple": True, "corrige": 999_999})
    assert ajena.status_code == 422
    nada = sesion.post(
        f"{base}/no-existe/revisiones", json={"fecha": hoy.isoformat(), "cumple": True}
    )
    assert nada.status_code == 404

    _ok(sesion.patch(f"{base}/{clave}", json={"estado": "descartada"}))
    descartada = sesion.post(revisiones, json={"fecha": hoy.isoformat(), "cumple": True})
    assert descartada.status_code == 422
    recuperada = _ok(sesion.patch(f"{base}/{clave}", json={"estado": "vigente"}))
    assert recuperada["vigentes"][0]["revisiones"] == []


def test_cu49_otra_organizacion_ni_lee_ni_escribe(client, api_db):
    """CU-49 — el contrato es de la organización, y quien solo lee no lo cambia."""
    _sembrar("EXP-AJENO")
    sesion = abrir_sesion("duena-contrato@example.com", client)
    _, cid = _ganar(sesion, "EXP-AJENO")
    base = f"/pursuits/cartera/{cid}/obligaciones"
    clave = _ok(sesion.get(base))["propuestas"][0]["clave"]
    hoy = hoy_peninsular().isoformat()
    escrituras = (
        ("post", base, {"titulo": "Colada"}),
        ("patch", f"{base}/{clave}", {"estado": "vigente"}),
        ("post", f"{base}/{clave}/revisiones", {"fecha": hoy, "cumple": True}),
    )

    extrana = abrir_sesion("extrana@example.com")
    assert extrana.get(base).status_code == 404
    de_la_otra = {"organization_id": sesion.organization_id}
    assert extrana.get(base, params=de_la_otra).status_code == 403
    for verbo, ruta, cuerpo in escrituras:
        assert getattr(extrana, verbo)(ruta, json=cuerpo).status_code == 404
        assert getattr(extrana, verbo)(ruta, json=cuerpo, params=de_la_otra).status_code == 403

    # Una lectora del equipo ve las obligaciones y no las toca.
    equipo = _ok_o_creada(sesion.post("/organizations", json={"name": "Equipo de contratos"}))
    lectora = abrir_sesion("lectora-contrato@example.com")
    alta = sesion.post(
        f"/organizations/{equipo['id']}/members", json={"email": lectora.email, "role": "viewer"}
    )
    assert alta.status_code in (200, 201), alta.text
    with connect() as c:
        for tabla in ("contratos_cartera", "pursuits"):
            c.execute(f"UPDATE {tabla} SET organization_id = %s", (equipo["id"],))  # noqa: S608
    en_equipo = {"organization_id": equipo["id"]}
    assert len(_ok(lectora.get(base, params=en_equipo))["propuestas"]) == 3
    for verbo, ruta, cuerpo in escrituras:
        assert getattr(lectora, verbo)(ruta, json=cuerpo, params=en_equipo).status_code == 403
    assert _ok(sesion.get(base, params=en_equipo))["vigentes"] == []


def _ok_o_creada(respuesta: Any) -> dict[str, Any]:
    assert respuesta.status_code in (200, 201), respuesta.text
    cuerpo: dict[str, Any] = respuesta.json()
    return cuerpo


@pytest.mark.parametrize("accion", ["aceptar", "anadir"])
def test_cu49_el_responsable_tiene_que_ser_del_equipo(client, api_db, accion):
    """CU-49 — no se asigna una revisión a quien no está en la organización."""
    _sembrar("EXP-RESPONSABLE")
    sesion = abrir_sesion("responsable@example.com", client)
    _, cid = _ganar(sesion, "EXP-RESPONSABLE")
    base = f"/pursuits/cartera/{cid}/obligaciones"
    clave = _ok(sesion.get(base))["propuestas"][0]["clave"]
    extrana = abrir_sesion("de-fuera@example.com")
    asignada = {
        "proxima_revision": hoy_peninsular().isoformat(),
        "responsable_user_id": extrana.user_id,
    }
    if accion == "aceptar":
        respuesta = sesion.patch(f"{base}/{clave}", json={"estado": "vigente", **asignada})
    else:
        respuesta = sesion.post(base, json={"titulo": "Informe", **asignada})
    assert respuesta.status_code == 403
    assert "miembro activo" in respuesta.json()["detail"]
    # Se comprueba antes de escribir: no queda aceptada a medias.
    assert _ok(sesion.get(base))["vigentes"] == []
