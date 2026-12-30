"""CU-49 — a qué obliga un contrato ganado y si se está cumpliendo."""

from __future__ import annotations

import json
import threading
from datetime import timedelta
from typing import Any

import pytest

from db.database import connect
from db.repositories.pursuits import PursuitRepository
from services.obligaciones_contrato import cambiar_obligacion
from shared.dates import hoy_peninsular
from shared.dto import ObligacionCambio
from tests.escenarios import Sesion, abrir_sesion, esperar_a, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    crear_equipo,
    exigir,
    hecho,
    mover,
    presentar,
    sembrar_documento,
    sembrar_ficha,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")

_CITA = "La disponibilidad mensual será como mínimo del 99,5 %"


def _dia(dias: int) -> str:
    return (hoy_peninsular() + timedelta(days=dias)).isoformat()


def _contrato(client, *, con_ficha: bool = True) -> tuple[Sesion, int, str]:
    """Una oportunidad ganada: la sesión, su id y la ruta de las obligaciones del contrato."""
    sembrar_licitacion("EXP-OBLIGA", "Soporte de la plataforma")
    if con_ficha:
        doc = sembrar_documento("EXP-OBLIGA")
        sla = {"name": "Disponibilidad", "target": "99,5 % mensual"}
        sembrar_ficha(
            "EXP-OBLIGA",
            service_levels=[hecho(doc, _CITA, 31, **sla)],
            penalties=[hecho(doc, "300 € por cada día de demora", 31, amount_eur=300)],
            guarantees=[hecho(doc, "Garantía definitiva del 5 %", 31, amount_eur=12_500)],
        )
    sesion = abrir_sesion("obligaciones@example.com", client)
    pursuit_id = int(abrir_oportunidad(sesion, "EXP-OBLIGA")["id"])
    presentar(sesion, pursuit_id, offer_price_eur=200_000)
    mover(sesion, pursuit_id, status="won", awarded_amount_eur=200_000)
    (contrato,) = sesion.get("/pursuits/cartera").json()
    return sesion, pursuit_id, f"/pursuits/cartera/{contrato['id']}/obligaciones"


def _tareas_en_agenda(sesion: Sesion) -> list[tuple[str, str | None]]:
    items = exigir(sesion.get("/pursuits/agenda"))["items"]
    return [(i["tarea_texto"], i["due_date"]) for i in items if i["kind"] == "tarea"]


def test_fechar_una_obligacion_conserva_la_accion_escrita_a_mano(client, api_db):
    """La tarea de la revisión también deriva ``next_action`` y la habría sustituido."""
    sesion, pursuit_id, base = _contrato(client, con_ficha=False)
    mover(sesion, pursuit_id, next_action="Llamar al órgano", next_action_due=_dia(2))

    exigir(sesion.post(base, json={"titulo": "Informe", "proxima_revision": _dia(3)}))

    tareas = exigir(sesion.get(f"/pursuits/{pursuit_id}/tasks"))
    assert [(t["titulo"], t["vence"]) for t in tareas] == [
        ("Llamar al órgano", _dia(2)),
        ("Revisar: Informe", _dia(3)),
    ]


def test_una_obligacion_sin_fecha_no_borra_la_accion_escrita_a_mano(client, api_db):
    """Sin tarea que derivar, la próxima acción se queda como estaba."""
    sesion, pursuit_id, base = _contrato(client, con_ficha=False)
    mover(sesion, pursuit_id, next_action="Llamar al órgano", next_action_due=_dia(2))

    exigir(sesion.post(base, json={"titulo": "Informe"}))

    detalle = exigir(sesion.get(f"/pursuits/{pursuit_id}"))
    assert (detalle["next_action"], detalle["next_action_due"]) == ("Llamar al órgano", _dia(2))


def test_registrar_la_revision_no_resucita_su_tarea_renombrada(client, api_db):
    """Al cerrarla en el mismo cambio, su título seguía en ``next_action`` y pasaba por manual."""
    sesion, pursuit_id, base = _contrato(client, con_ficha=False)
    alta = {"titulo": "Informe", "proxima_revision": _dia(0)}
    clave = exigir(sesion.post(base, json=alta))["vigentes"][0]["clave"]
    tareas = f"/pursuits/{pursuit_id}/tasks"
    [tarea] = exigir(sesion.get(tareas))
    exigir(sesion.patch(f"{tareas}/{tarea['id']}", json={"titulo": "Pedir el informe a Ana"}))

    revision = {"fecha": _dia(0), "cumple": True, "proxima_revision": _dia(30)}
    exigir(sesion.post(f"{base}/{clave}/revisiones", json=revision))

    assert [(t["titulo"], t["estado"]) for t in exigir(sesion.get(tareas))] == [
        ("Revisar: Informe", "pendiente"),
        ("Pedir el informe a Ana", "hecha"),
    ]
    detalle = exigir(sesion.get(f"/pursuits/{pursuit_id}"))
    assert (detalle["next_action"], detalle["next_action_due"]) == ("Revisar: Informe", _dia(30))


def test_la_accion_a_mano_no_se_guarda_con_tareas_abiertas(client, api_db):
    """La siguiente tarea la habría borrado sin aviso: es un conflicto, no un guardado."""
    sesion, pursuit_id, base = _contrato(client, con_ficha=False)
    exigir(sesion.post(base, json={"titulo": "Informe", "proxima_revision": _dia(3)}))
    antes = exigir(sesion.get(f"/pursuits/{pursuit_id}"))

    for cambio in ({"next_action": "Llamar al órgano"}, {"next_action_due": _dia(9)}):
        assert "tareas abiertas" in mover(sesion, pursuit_id, 409, **cambio)["detail"]
    assert exigir(sesion.get(f"/pursuits/{pursuit_id}")) == antes

    # Reenviarla sin tocarla no es cambiarla.
    igual = {"next_action": antes["next_action"], "next_action_due": antes["next_action_due"]}
    assert mover(sesion, pursuit_id, awarded_amount_eur=190_000, **igual)["next_action"] == (
        "Revisar: Informe"
    )

    [tarea] = exigir(sesion.get(f"/pursuits/{pursuit_id}/tasks"))
    exigir(sesion.patch(f"/pursuits/{pursuit_id}/tasks/{tarea['id']}", json={"estado": "hecha"}))
    escrita = mover(sesion, pursuit_id, next_action="Llamar al órgano")
    assert escrita["next_action"] == "Llamar al órgano"


def test_cu49_del_pliego_a_la_revision_con_penalizacion(client, api_db):
    """CU-49 — proponer con cita, aceptar, descartar, añadir, revisar y corregir."""
    sesion, pursuit_id, base = _contrato(client)
    # Lo que quedó sin cerrar de la oferta no es una obligación del contrato.
    exigir(sesion.post(f"/pursuits/{pursuit_id}/tasks", json={"titulo": "Pedir certificado"}), 201)

    # El pliego propone; nadie ha aceptado nada.
    inicio = exigir(sesion.get(base))
    assert inicio["estado_ficha"] == "extraida"
    assert (inicio["vigentes"], inicio["penalizaciones_eur"]) == ([], None)
    sla, demora, garantia = inicio["propuestas"]
    assert (sla["titulo"], sla["origen"]) == ("Disponibilidad", "pliego")
    assert (sla["citas"][0]["quote"], sla["citas"][0]["page_number"]) == (_CITA, 31)
    assert garantia["importe_eur"] == 12_500

    # Aceptar con fecha y responsable la lleva a la agenda; descartar, no.
    ruta = f"{base}/{sla['clave']}"
    asignada = {"proxima_revision": _dia(3), "responsable_user_id": sesion.user_id}
    [vigente] = exigir(sesion.patch(ruta, json={"estado": "vigente", **asignada}))["vigentes"]
    assert vigente["clave"] == sla["clave"]
    assert {campo: vigente[campo] for campo in asignada} == asignada
    tras = exigir(sesion.patch(f"{base}/{demora['clave']}", json={"estado": "descartada"}))
    assert [o["clave"] for o in tras["propuestas"]] == [garantia["clave"]]
    assert [o["clave"] for o in tras["descartadas"]] == [demora["clave"]]
    assert _tareas_en_agenda(sesion) == [("Revisar: Disponibilidad", _dia(3))]

    # Cambiar la fecha mueve la misma tarea, sin aceptar la obligación otra vez.
    otra_fecha = {"estado": "vigente", "proxima_revision": _dia(5)}
    refechada = exigir(sesion.patch(ruta, json=otra_fecha))
    assert refechada["vigentes"][0]["responsable_user_id"] is None
    assert _tareas_en_agenda(sesion) == [("Revisar: Disponibilidad", _dia(5))]

    # La ficha se vuelve a leer con otra redacción: lo aceptado no cambia.
    with connect() as c:
        c.execute("UPDATE tender_fact_sheets SET data_json ='{}'")
    releida = exigir(sesion.get(base))
    assert releida["propuestas"] == []
    assert releida["vigentes"][0]["citas"][0]["quote"] == _CITA

    # A mano, sin cita y declarado como tal.
    informe = {"titulo": "Informe trimestral de seguimiento"}
    manual = exigir(sesion.post(base, json=informe))["vigentes"][-1]
    assert (manual["origen"], manual["citas"], manual["proxima_revision"]) == ("manual", [], None)

    # Revisar cierra la tarea y abre la siguiente.
    incumplida = {"fecha": _dia(0), "cumple": False}
    caida = {"nota": "Caída del día 4", "penalizacion_eur": 450.5, "proxima_revision": _dia(30)}
    revisada = exigir(sesion.post(f"{ruta}/revisiones", json={**incumplida, **caida}))
    [revision] = revisada["vigentes"][0]["revisiones"]
    assert (revision["cumple"], revision["penalizacion_eur"]) == (False, 450.5)
    assert revisada["penalizaciones_eur"] == 450.5
    assert _tareas_en_agenda(sesion) == [("Revisar: Disponibilidad", _dia(30))]

    # Corregir es otro evento: el importe se sustituye, y la tarea sigue abierta.
    correccion = {"penalizacion_eur": 400, "corrige": revision["id"]}
    corregida = exigir(sesion.post(f"{ruta}/revisiones", json={**incumplida, **correccion}))
    [final] = corregida["vigentes"][0]["revisiones"]
    assert (final["penalizacion_eur"], final["corregida"]) == (400, True)
    assert corregida["penalizaciones_eur"] == 400
    assert corregida["vigentes"][0]["proxima_revision"] == _dia(30)
    with connect() as c:
        filas = c.execute(
            "SELECT payload_json FROM pursuit_events "
            "WHERE pursuit_id = %s AND event_type = 'obligacion_contrato' ORDER BY id",
            (pursuit_id,),
        ).fetchall()
    eventos = [json.loads(f[0]) for f in filas]
    importes = [e["penalizacion_eur"] for e in eventos if e["accion"] == "revision"]
    assert importes == [450.5, 400]

    # Descartar retira la revisión pendiente, pero el dinero ya se perdió.
    fuera = exigir(sesion.patch(ruta, json={"estado": "descartada"}))
    assert fuera["penalizaciones_eur"] == 400
    assert _tareas_en_agenda(sesion) == []


@pytest.mark.parametrize("ya_aceptada", [False, True], ids=["aceptar", "fechar"])
def test_cu49_dos_personas_a_la_vez_dejan_una_sola_revision(
    client, api_db, monkeypatch, ya_aceptada
):
    """CU-49 — dos cambios simultáneos sobre la misma obligación no dejan una tarea huérfana.

    A se detiene justo antes de escribir, ya con el estado leído, y B entra
    mientras tanto: o acaba, o se queda esperando el cerrojo de A.
    """
    sesion, pursuit_id, base = _contrato(client)
    cid = int(base.split("/")[3])
    clave = exigir(sesion.get(base))["propuestas"][0]["clave"]
    if ya_aceptada:
        exigir(sesion.patch(f"{base}/{clave}", json={"estado": "vigente"}))

    fallos: list[Exception] = []

    def fechar(dias: int) -> None:
        proxima = hoy_peninsular() + timedelta(days=dias)
        cambio = ObligacionCambio(estado="vigente", proxima_revision=proxima)
        try:
            cambiar_obligacion(sesion.user_id, cid, clave, cambio)
        except Exception as exc:
            fallos.append(exc)

    hilo_a = threading.Thread(target=fechar, args=(3,), daemon=True)
    hilo_b = threading.Thread(target=fechar, args=(5,), daemon=True)
    anotar = PursuitRepository._append_event

    def anotar_y_ceder(*args: Any, **kwargs: Any) -> None:
        if threading.current_thread() is hilo_a and hilo_b.ident is None:
            hilo_b.start()
            esperar_a(hilo_b)
        anotar(*args, **kwargs)

    monkeypatch.setattr(PursuitRepository, "_append_event", staticmethod(anotar_y_ceder))
    hilo_a.start()
    hilo_a.join(20)
    hilo_b.join(20)
    assert (hilo_a.is_alive(), hilo_b.is_alive(), fallos) == (False, False, [])

    [vigente] = exigir(sesion.get(base))["vigentes"]
    tareas = sesion.get(f"/pursuits/{pursuit_id}/tasks").json()
    assert [t["vence"] for t in tareas] == [vigente["proxima_revision"]]
    assert _tareas_en_agenda(sesion) == [("Revisar: Disponibilidad", vigente["proxima_revision"])]
    with connect() as c:
        aceptaciones = c.execute(
            "SELECT COUNT(*) FROM pursuit_events WHERE event_type = 'obligacion_contrato' "
            'AND payload_json LIKE \'%%"accion": "vigente"%%\''
        ).fetchone()
    assert aceptaciones[0] == 1


def test_cu49_completar_la_tarea_no_es_haber_revisado(client, api_db):
    """CU-49 — cerrar «Revisar: …» desde la oportunidad deja la revisión por registrar."""
    sesion, pursuit_id, base = _contrato(client)
    sla, demora = (o["clave"] for o in exigir(sesion.get(base))["propuestas"][:2])
    con_fecha = {
        "estado": "vigente",
        "proxima_revision": _dia(0),
        "responsable_user_id": sesion.user_id,
    }

    def pendientes(cuerpo: dict[str, Any]) -> list[tuple[str, bool]]:
        return [(o["clave"], o["revision_sin_registrar"]) for o in cuerpo["vigentes"]]

    exigir(sesion.patch(f"{base}/{sla}", json=con_fecha))
    aceptadas = exigir(sesion.patch(f"{base}/{demora}", json=con_fecha))
    assert pendientes(aceptadas) == [(sla, False), (demora, False)]

    tareas = f"/pursuits/{pursuit_id}/tasks"
    [tarea] = [t for t in sesion.get(tareas).json() if t["titulo"].startswith("Revisar: 300 €")]
    exigir(sesion.patch(f"{tareas}/{tarea['id']}", json={"estado": "hecha"}))
    # Va la primera: ya tocaba y nadie ha dicho cómo fue.
    hecha = exigir(sesion.get(base))
    assert pendientes(hecha) == [(demora, True), (sla, False)]
    # Sin fecha, y con quien la llevaba: es a quien hay que preguntar.
    assert hecha["vigentes"][0]["proxima_revision"] is None
    assert hecha["vigentes"][0]["responsable_user_id"] == sesion.user_id

    # Registrarla lo cierra, aunque no se ponga la siguiente fecha.
    cumplida = {"fecha": _dia(0), "cumple": True}
    revisada = exigir(sesion.post(f"{base}/{demora}/revisiones", json=cumplida))
    assert pendientes(revisada) == [(sla, False), (demora, False)]


def test_cu49_errores_que_se_explican(client, api_db):
    """CU-49 — sin ficha se dice, y un cambio sin sentido no escribe nada."""
    sesion, _, base = _contrato(client, con_ficha=False)
    assert exigir(sesion.get(base))["estado_ficha"] == "sin_ficha"

    pasada = {"titulo": "Informe", "proxima_revision": _dia(-1)}
    assert "fecha pasada" in exigir(sesion.post(base, json=pasada), 422)["detail"]
    exigir(sesion.patch(f"{base}/no-existe", json={"estado": "vigente"}), 404)

    clave = exigir(sesion.post(base, json={"titulo": "Informe"}))["vigentes"][0]["clave"]
    revisiones = f"{base}/{clave}/revisiones"
    hoy = {"fecha": _dia(0), "cumple": True}
    exigir(sesion.post(revisiones, json={**hoy, "fecha": _dia(1)}), 422)
    exigir(sesion.post(revisiones, json={**hoy, "fecha": _dia(-1), "corrige": 999_999}), 422)
    exigir(sesion.post(f"{base}/no-existe/revisiones", json=hoy), 404)

    exigir(sesion.patch(f"{base}/{clave}", json={"estado": "descartada"}))
    exigir(sesion.post(revisiones, json=hoy), 422)
    recuperada = exigir(sesion.patch(f"{base}/{clave}", json={"estado": "vigente"}))
    assert recuperada["vigentes"][0]["revisiones"] == []


def test_cu49_otra_organizacion_ni_lee_ni_escribe(client, api_db):
    """CU-49 — el contrato es de la organización, y quien solo lee no lo cambia."""
    sesion, _, base = _contrato(client)
    clave = exigir(sesion.get(base))["propuestas"][0]["clave"]

    def ninguna_escritura(intrusa: Sesion, codigo: int, **en: int) -> None:
        exigir(intrusa.post(base, json={"titulo": "Colada"}, params=en), codigo)
        exigir(intrusa.patch(f"{base}/{clave}", json={"estado": "vigente"}, params=en), codigo)
        hoy = {"fecha": _dia(0), "cumple": True}
        exigir(intrusa.post(f"{base}/{clave}/revisiones", json=hoy, params=en), codigo)

    extrana = abrir_sesion("extrana@example.com")
    exigir(extrana.get(base), 404)
    exigir(extrana.get(base, params={"organization_id": sesion.organization_id}), 403)
    ninguna_escritura(extrana, 404)
    ninguna_escritura(extrana, 403, organization_id=sesion.organization_id)

    # Una lectora del equipo ve las obligaciones y no las toca.
    lectora = abrir_sesion("lectora-contrato@example.com")
    oid = crear_equipo(sesion, "Equipo de contratos", viewer=lectora)
    with connect() as c:
        for tabla in ("contratos_cartera", "pursuits"):
            c.execute(f"UPDATE {tabla} SET organization_id = %s", (oid,))  # noqa: S608
    en_equipo = {"organization_id": oid}
    assert len(exigir(lectora.get(base, params=en_equipo))["propuestas"]) == 3
    ninguna_escritura(lectora, 403, **en_equipo)
    assert exigir(sesion.get(base, params=en_equipo))["vigentes"] == []


@pytest.mark.parametrize("accion", ["aceptar", "anadir"])
def test_cu49_el_responsable_tiene_que_ser_del_equipo(client, api_db, accion):
    """CU-49 — no se asigna una revisión a quien no está en la organización."""
    sesion, _, base = _contrato(client)
    clave = exigir(sesion.get(base))["propuestas"][0]["clave"]
    extrana = abrir_sesion("de-fuera@example.com")
    asignada = {"proxima_revision": _dia(0), "responsable_user_id": extrana.user_id}
    if accion == "aceptar":
        respuesta = sesion.patch(f"{base}/{clave}", json={"estado": "vigente", **asignada})
    else:
        respuesta = sesion.post(base, json={"titulo": "Informe", **asignada})
    assert "miembro activo" in exigir(respuesta, 403)["detail"]
    # Se comprueba antes de escribir: no queda aceptada a medias.
    assert exigir(sesion.get(base))["vigentes"] == []
