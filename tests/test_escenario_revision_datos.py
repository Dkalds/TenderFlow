"""Escenarios de administración: colas de revisión del dato, cuentas y diccionario.

Las colas las llenan la ingesta y sus detectores: los pares y las grafías
dudosas se siembran como los dejarían ellos.
"""

from __future__ import annotations

from datetime import date

import pytest

from db.database import connect
from db.repositories.base import PREFIJO_AUTO
from db.repositories.feedback import FeedbackRepository
from services.reportes_dato import NO_CONTRASTABLE, PREFIJO_SOURCE
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion

pytestmark = pytest.mark.usefixtures("kdf_barato")


def _sembrar_colas() -> None:
    """Dos pares de duplicados pendientes y una grafía de órgano en la cola."""
    from db.repositories import organos as repo_organos

    for sufijo in ("A", "B"):
        canonica, titulo = f"EXP-REV-{sufijo}", f"Soporte SAP del servicio de salud {sufijo}"
        sembrar_licitacion(canonica, titulo, tecnologia="SAP")
        sembrar_licitacion(f"pscp:{canonica}", titulo, tecnologia="SAP", fuente="pscp")
        with connect() as c:
            c.execute(
                "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, "
                " clave_match, confianza, status) VALUES (%s, %s, 'clave', 0.8, 'pending')",
                (f"pscp:{canonica}", canonica),
            )

    candidato = repo_organos.crear(
        nombre_canonico="Servicio Madrileño de Salud",
        nombre_normalizado="servicio madrileno de salud",
    )
    repo_organos.encolar_revision(
        nombre_original="Servicio Madrileño Salud",
        alias_normalizado="servicio madrileno salud",
        candidato_organo_id=candidato,
        score=0.9,
    )
    sembrar_licitacion(
        "EXP-REV-ORG",
        "Licencias SAP del servicio de salud",
        tecnologia="SAP",
        organo_contratacion="Servicio Madrileño Salud",
    )


def _abrir_admin(email: str, nombre: str | None = None) -> Sesion:
    sesion = abrir_sesion(email, nombre=nombre)
    with connect() as c:
        c.execute("UPDATE users SET is_admin = 1 WHERE id = %s", (sesion.user_id,))
    return sesion


def _ids_listados(sesion) -> set[str]:
    r = sesion.get("/licitaciones", params={"q": "servicio de salud", "limit": 50})
    assert r.status_code == 200, r.text
    return {i["id_externo"] for i in r.json()["items"]}


def _total_del_listado(sesion) -> int:
    r = sesion.get("/licitaciones/cursor", params={"with_total": "true"})
    assert r.status_code == 200, r.text
    return r.json()["total"]


def test_cu20_el_administrador_decide_duplicados_y_organos(client, api_db):
    """CU-20 — de las colas de revisión del dato a un listado que cuenta cada contrato una vez."""
    _sembrar_colas()
    from db.kpi_precompute import compute_and_persist_snapshots
    from services.licitaciones import TOTAL_LISTADO
    from services.precalculo import filas_precalculadas

    curiosa = abrir_sesion("curiosa@example.com", client)
    admin = _abrir_admin("admin-datos@example.com")
    resolver_a = "/admin/revision/duplicados/pscp:EXP-REV-A/resolver"

    # Quien no es administrador no ve las colas ni puede decidir nada.
    assert curiosa.get("/admin/revision/duplicados").status_code == 403
    assert curiosa.post(resolver_a, json={"aceptar": True}).status_code == 403
    assert curiosa.get("/admin/revision/verdad").status_code == 403

    # Un par pendiente ya no sale en los listados, pero sigue en la cola y en
    # el panel de calidad hasta que alguien decide.
    assert _ids_listados(admin) == {"EXP-REV-A", "EXP-REV-B", "EXP-REV-ORG"}
    calidad = admin.get("/analytics/quality").json()
    assert calidad["duplicados_pendientes"] == 2
    assert calidad["organos_revision_pendiente"] == 1

    cola = admin.get("/admin/revision/duplicados")
    assert cola.status_code == 200, cola.text
    assert cola.json()["total"] == 2
    par = next(i for i in cola.json()["items"] if i["licitacion_id"] == "pscp:EXP-REV-A")
    assert par["canonical_id"] == "EXP-REV-A"
    assert (par["fuente"], par["fuente_canonica"]) == ("pscp", "placsp")

    # El total del listado lo dejó contado la ingesta.
    compute_and_persist_snapshots(filas_precalculadas([TOTAL_LISTADO]))
    assert _total_del_listado(admin) == 3

    # Confirmar uno lo deja fuera para siempre; rechazar el otro lo devuelve.
    confirmado = admin.post(resolver_a, json={"aceptar": True})
    assert confirmado.status_code == 200, confirmado.text
    assert confirmado.json()["estado"] == "confirmed"
    rechazado = admin.post(
        "/admin/revision/duplicados/pscp:EXP-REV-B/resolver", json={"aceptar": False}
    )
    assert rechazado.json()["estado"] == "rejected"
    assert _ids_listados(admin) == {"EXP-REV-A", "EXP-REV-B", "pscp:EXP-REV-B", "EXP-REV-ORG"}
    assert _total_del_listado(admin) == 4
    # Una decisión tomada no se reabre.
    assert admin.post(resolver_a, json={"aceptar": False}).status_code == 404

    # La grafía dudosa llega con su candidato, y aceptarla rellena el órgano
    # de las licitaciones que la esperaban.
    organos = admin.get("/admin/revision/organos").json()
    [dudosa] = organos["items"]
    assert dudosa["candidato_nombre"] == "Servicio Madrileño de Salud"
    resuelta = admin.post(
        f"/admin/revision/organos/{dudosa['id']}/resolver", json={"aceptar": True}
    )
    assert resuelta.status_code == 200, resuelta.text
    assert resuelta.json()["organo_id"] == dudosa["candidato_organo_id"]
    assert resuelta.json()["filas_asignadas"] == 1
    with connect() as c:
        organo_id = c.execute(
            "SELECT organo_id FROM licitaciones WHERE id_externo = 'EXP-REV-ORG'"
        ).fetchone()[0]
        # El actor es el id del administrador, nunca su correo (ADR-030 §D).
        auditado = c.execute(
            "SELECT DISTINCT action FROM audit_log WHERE user_id = %s "
            "AND action LIKE '%%.review_resolved' ORDER BY action",
            (admin.user_id,),
        ).fetchall()
    assert organo_id == dudosa["candidato_organo_id"]
    assert auditado == [("dedupe.review_resolved",), ("organo.review_resolved",)]

    # Y quedan en el rastro que ve cualquier administrador, con su nombre.
    assert curiosa.get("/admin/auditoria").status_code == 403
    rastro = admin.get("/admin/auditoria", params={"limit": 2}).json()
    assert [e["event_type"] for e in rastro["items"]] == [
        "organo.review_resolved",
        "dedupe.review_resolved",
    ]
    assert {(e["actor_user_id"], e["actor"]) for e in rastro["items"]} == {
        (admin.user_id, "admin-datos@example.com")
    }
    assert rastro["total"] == 3
    # Lo anterior llega en la página siguiente, sin repetir ni saltarse nada.
    resto = admin.get("/admin/auditoria", params={"limit": 2, "offset": 2}).json()
    assert [e["event_type"] for e in resto["items"]] == ["dedupe.review_resolved"]

    calidad = admin.get("/analytics/quality").json()
    assert calidad["duplicados_pendientes"] == 0
    assert calidad["organos_revision_pendiente"] == 0

    # Lo que un usuario marca como mal en una ficha llega con su comentario.
    aviso = curiosa.post(
        "/licitaciones/EXP-REV-A/reportes",
        json={"tipo": "importe", "comentario": "El importe lleva IVA."},
    )
    assert aviso.status_code < 300, aviso.text
    assert curiosa.get("/admin/revision/reportes").status_code == 403
    reportes = admin.get("/admin/revision/reportes").json()
    assert reportes["total"] == 1
    [reporte] = reportes["items"]
    assert (reporte["licitacion_id"], reporte["tipo"]) == ("EXP-REV-A", "importe")
    assert reporte["comentario"] == "El importe lleva IVA."
    assert reporte["titulo"] == "Soporte SAP del servicio de salud A"

    # Solo le espera a él si la regla se rindió sin poder contrastarlo, y hasta que decide.
    def cuentas() -> tuple[int, int]:
        leido = admin.get("/admin/revision/reportes").json()
        return leido["abiertos"], leido["por_decidir"]

    assert cuentas() == (1, 0)
    FeedbackRepository().cerrar_reporte(
        reporte["id"],
        prefijo=PREFIJO_SOURCE,
        estado=NO_CONTRASTABLE,
        resuelto_por=f"{PREFIJO_AUTO}intentos_agotados",
    )
    assert cuentas() == (0, 1)
    decidido = admin.post(
        f"/admin/revision/reportes/{reporte['id']}/resolver", json={"aceptar": True}
    )
    assert decidido.status_code == 200, decidido.text
    assert cuentas() == (0, 0)

    # El panel de verdad del dato dice qué sección está fuera de su umbral.
    verdad = admin.get("/admin/revision/verdad")
    assert verdad.status_code == 200, verdad.text
    claves = {s["clave"] for s in verdad.json()["secciones"]}
    assert {"fecha_limite", "ute", "baja", "importe_tipo", "fechas_iso"} <= claves
    assert all(
        s["estado"] in {"ok", "violacion", "error", "sin_datos"} for s in verdad.json()["secciones"]
    )


def test_cu20_el_administrador_deshace_lo_que_decidio_una_regla(client, api_db):
    """CU-20 — una empresa dudosa no espera a nadie, y su decisión se puede cambiar."""
    from db.upsert import Adjudicacion, replace_adjudicaciones
    from services.entity_resolution import resolve_unlinked_adjudicaciones

    curiosa = abrir_sesion("curiosa@example.com", client)
    admin = _abrir_admin("admin-empresas@example.com")
    # Dos sociedades que se llaman igual, con NIF válidos y distintos.
    for expediente, nif in (("EXP-EMP-1", "B12345674"), ("EXP-EMP-2", "B11111119")):
        sembrar_licitacion(expediente, "Soporte SAP", fecha_publicacion=date.today().isoformat())
        adjudicada = Adjudicacion(
            licitacion_id=expediente, nombre="Acme SL", nif=nif, importe_adjudicado=1000.0
        )
        replace_adjudicaciones(expediente, [adjudicada])
    resolve_unlinked_adjudicaciones()

    def cola(estado: str) -> list[dict]:
        r = admin.get("/empresas/reviews", params={"estado": estado})
        assert r.status_code == 200, r.text
        return r.json()["items"]

    assert cola("pendientes") == []
    [separada] = cola("automaticas")
    assert (separada["status"], separada["regla"]) == ("rejected", "nif_distinto")
    assert (cola("unidas"), cola("separadas")) == ([], [separada])
    # El total es el de esa parte de la cola, no lo que cabe en la página.
    pagina = admin.get("/empresas/reviews", params={"estado": "automaticas", "offset": 1})
    assert (pagina.json()["items"], pagina.json()["total"]) == ([], 1)
    assert admin.get("/empresas/stats").json()["empresas"] == 2

    ruta = f"/empresas/reviews/{separada['id']}"
    assert curiosa.post(ruta, json={"accept": True}).status_code == 403
    unida = admin.post(ruta, json={"accept": True})
    assert unida.status_code == 200, unida.text
    assert unida.json()["empresa_id"] == separada["candidato_empresa_id"]
    perfil = admin.get(f"/competitive/empresas/{separada['candidato_empresa_id']}/perfil").json()
    assert perfil["totales"]["contratos"] == 2
    # Decidida por una persona, ya no se ofrece ni se reabre.
    assert cola("automaticas") == []
    assert admin.post(ruta, json={"accept": False}).status_code == 404


def test_cu20_una_pagina_entera_de_la_cola_se_decide_de_una_vez(client, api_db):
    """CU-20 — decidir en bloque es una petición, no una por empresa."""
    from db.empresas import create_empresa, enqueue_review

    curiosa = abrir_sesion("curiosa-lote@example.com", client)
    admin = _abrir_admin("admin-lote@example.com", nombre="Alba Admin")
    with connect() as c:
        for n in range(100):
            enqueue_review(
                c,
                nombre_original=f"EMPRESA {n} SA",
                alias_normalizado=f"empresa {n} sa",
                nif=None,
                candidato_empresa_id=create_empresa(c, nombre_canonico=f"Empresa {n} SL"),
                score=0.95,
            )
    ids = [r["id"] for r in admin.get("/empresas/reviews").json()["items"]]
    assert len(ids) == 100

    lote = {"ids": ids, "accept": True}
    assert curiosa.post("/empresas/reviews", json=lote).status_code == 403
    for fuera_de_rango in ([], [*ids, 1]):
        r = admin.post("/empresas/reviews", json={"ids": fuera_de_rango, "accept": True})
        assert r.status_code == 422

    # Una ya la decidió alguien: no estropea las demás, y se dice cuál.
    assert admin.post(f"/empresas/reviews/{ids[0]}", json={"accept": False}).status_code == 200
    r = admin.post("/empresas/reviews", json=lote)
    assert r.status_code == 200, r.text
    assert r.json() == {"resueltas": ids[1:], "omitidas": ids[:1]}
    assert admin.get("/empresas/reviews").json()["total"] == 0

    # Cada decisión deja su propio apunte, como si se hubiera tomado sola.
    rastro = admin.get("/admin/auditoria", params={"limit": 200}).json()["items"]
    assert sum(e["event_type"] == "empresa.review_resolved" for e in rastro) == 100


@pytest.mark.parametrize(
    ("fallan", "quedan"),
    [
        pytest.param({1}, {1}, id="una_no_frena_a_las_de_detras"),
        pytest.param({0, 1, 2, 3, 4, 5}, {0, 1, 2, 3, 4, 5}, id="si_no_responde_la_bd_se_para"),
    ],
)
def test_cu20_lo_que_falla_en_un_lote_sigue_en_la_cola(client, api_db, monkeypatch, fallan, quedan):
    """CU-20 — se guarda lo que se puede, y lo que no, se dice y se queda esperando."""
    from api.routes import empresas as ruta
    from db.empresas import create_empresa, enqueue_review

    admin = _abrir_admin("admin-fallo@example.com")
    with connect() as c:
        for n in range(6):
            enqueue_review(
                c,
                nombre_original=f"EMPRESA {n} SA",
                alias_normalizado=f"empresa {n} sa",
                nif=None,
                candidato_empresa_id=create_empresa(c, nombre_canonico=f"Empresa {n} SL"),
                score=0.95,
            )
    ids = [r["id"] for r in admin.get("/empresas/reviews").json()["items"]]

    intentadas, invalidadas, de_verdad = [], [], ruta.apply_review

    def con_fallos(review_id, **kw):
        intentadas.append(review_id)
        if ids.index(review_id) in fallan:
            raise RuntimeError("fila imposible")
        return de_verdad(review_id, **kw)

    monkeypatch.setattr(ruta, "apply_review", con_fallos)
    monkeypatch.setattr(ruta, "invalidate_function", lambda *a: invalidadas.append(a))
    with pytest.raises(RuntimeError, match="fila imposible"):
        admin.post("/empresas/reviews", json={"ids": ids, "accept": True})

    en_cola = {ids.index(r["id"]) for r in admin.get("/empresas/reviews").json()["items"]}
    assert en_cola == quedan
    assert len(intentadas) == (6 if len(fallan) == 1 else 3)
    assert invalidadas == [("analytics", "get_perfil")]


@pytest.fixture
def diccionario_limpio():
    """El diccionario vigente se memoiza en proceso: no puede salir de este test."""
    from services.tecnologias_diccionario import invalidar

    invalidar()
    yield
    invalidar()


def test_cu20_el_administrador_gobierna_cuentas_y_diccionario(client, api_db, diccionario_limpio):
    """CU-20 — cambiar el diccionario y dar de baja a alguien, con todo en el rastro."""
    from db.audit import log_event
    from db.empresas import create_empresa, enqueue_review

    persona = abrir_sesion("se-va@example.com", client)
    admin = _abrir_admin("admin-cuentas@example.com", nombre="Alba Admin")
    with connect() as c:
        acme = create_empresa(c, nombre_canonico="Acme SL")
        enqueue_review(
            c,
            nombre_original="ACME SA",
            alias_normalizado="acme sa",
            nif=None,
            candidato_empresa_id=acme,
            score=0.9,
        )
        revision = c.execute("SELECT id FROM empresa_review_queue").fetchone()[0]

    # Diccionario: se copia la lista de serie, se mide una palabra, se añade y se retira.
    sembrar_licitacion(
        "EXP-DIC-1", "Plataforma zyxelia corporativa", fecha_publicacion=date.today().isoformat()
    )
    assert persona.get("/tecnologias/keywords/impacto?keyword=zyxelia").status_code == 403
    assert admin.post("/tecnologias/keywords/sembrar").status_code == 200
    impacto = admin.get("/tecnologias/keywords/impacto", params={"keyword": "zyxelia"})
    assert impacto.json()["expedientes_nuevos"] == 1
    termino = {"tecnologia": "SAP", "keyword": "zyxelia"}
    anadida = admin.put("/tecnologias/keywords", json=termino)
    assert anadida.status_code == 200, anadida.text
    assert "zyxelia" in {i["keyword"] for i in anadida.json()["items"]}
    retirada = admin.delete("/tecnologias/keywords", params=termino)
    assert "zyxelia" not in {i["keyword"] for i in retirada.json()["items"]}

    # Una empresa dudosa de la cola de Competencia: al aceptarla, su perfil ya
    # enseña el contrato, aunque se acabara de abrir sin él.
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
            "fecha_adjudicacion, fecha_extraccion) "
            "VALUES ('EXP-DIC-1', 'ACME SA', 1000, '2026-01-10', '2026-01-10')"
        )

    def contratos() -> int:
        perfil = admin.get(f"/competitive/empresas/{acme}/perfil").json()
        return int(perfil["totales"]["contratos"])

    assert contratos() == 0
    decision = admin.post(f"/empresas/reviews/{revision}", json={"accept": True})
    assert decision.status_code == 200, decision.text
    assert contratos() == 1

    # La baja quita el acceso; anonimizar borra además el correo y el nombre.
    for accion in ("deactivate", "anonymize"):
        r = admin.post(f"/admin/users/{persona.user_id}/deactivate", json={"action": accion})
        assert r.status_code == 200, r.text
    assert persona.get("/auth/me").status_code == 401
    baja = admin.get(f"/admin/users/{persona.user_id}").json()
    assert (baja["email"], baja["display_name"]) == (None, None)

    # Lo que firmó un script, y lo de antes de guardar el id en su columna,
    # también dicen de quién es.
    log_event(event_type="dlq.discarded", actor="script:descartar_dlq_agotadas")
    log_event(event_type="dlq.discarded", actor=str(admin.user_id))
    log_event(event_type="dlq.discarded", actor=str(persona.user_id))

    rastro = admin.get("/admin/auditoria", params={"limit": 50}).json()["items"]
    assert [(e["event_type"], e["actor"]) for e in rastro] == [
        ("dlq.discarded", None),
        ("dlq.discarded", "Alba Admin"),
        ("dlq.discarded", "script:descartar_dlq_agotadas"),
        ("user.viewed", "Alba Admin"),
        ("user.anonymize", "Alba Admin"),
        ("user.deactivate", "Alba Admin"),
        ("empresa.review_resolved", "Alba Admin"),
        ("tecnologias_keyword.removed", "Alba Admin"),
        ("tecnologias_keyword.added", "Alba Admin"),
        ("tecnologias_keyword.seeded", "Alba Admin"),
    ]

    # Y el registro, comprobado entero, no está alterado.
    integridad = admin.get("/security/audit/verify")
    assert integridad.status_code == 200, integridad.text
    assert integridad.json()["valid"] is True

    # Los votos del asistente se leen agregados, aunque aún no haya ninguno.
    votos = admin.get("/feedback/asistente/resumen")
    assert votos.status_code == 200, votos.text

    # Las fichas mal valoradas salen por expediente; la misma pregunta sobre dos
    # expedientes sigue siendo una sola.
    for modo, pregunta, lic in (
        ("ficha", "[ficha]", "EXP-REV-A"),
        ("ficha", "[ficha]", "EXP-REV-A"),
        ("ficha", "[ficha]", "EXP-REV-B"),
        ("pregunta", "¿Qué plazo tiene?", "EXP-REV-A"),
        ("pregunta", "¿Qué plazo tiene?", "EXP-REV-B"),
    ):
        voto = admin.post(
            "/feedback/asistente",
            json={"pregunta": pregunta, "modo": modo, "voto": "no", "licitacion_id": lic},
        )
        assert voto.json()["registrado"] is True, voto.text
    peores = admin.get("/feedback/asistente/peores").json()
    assert sorted((p["modo"], p["licitacion_id"], p["negativos"]) for p in peores[:2]) == [
        ("ficha", "EXP-REV-A", 2),
        ("pregunta", None, 2),
    ]
    assert [(p["licitacion_id"], p["negativos"]) for p in peores[2:]] == [("EXP-REV-B", 1)]
