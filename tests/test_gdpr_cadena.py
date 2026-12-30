"""SQL del derecho al olvido, del de acceso y de la retención.

Necesita Postgres. La lógica sin BD —orden de la cadena, 409 del único owner,
ficheros del export— está en ``tests/test_unit_gdpr_cadena.py``.
"""

from __future__ import annotations

from typing import Any

from db import radar_dismissals as radar
from db import watchlist_empresas as vigilancia
from db.repositories import client_errors, report_schedules
from db.repositories.organizations import NOMBRE_ORGANIZACION_ELIMINADA, OrganizationRepository
from db.repositories.pursuit_comments import PursuitCommentRepository
from db.repositories.pursuits import PursuitRepository
from db.repositories.watchlist import WatchlistRepository
from services.gdpr import anonymize_account, anonymize_user_data, export_account_data
from services.pursuit_comments import add_comment
from services.pursuits import create_pursuit
from shared.dto import PursuitCommentCreate, PursuitCreate
from tests.analitica_comun import iso
from tests.escenarios import sembrar_licitacion
from tests.follows_comun import crear_empresa
from tests.usuarios import crear_usuario, crear_usuario_con_organizacion


def _filas(db, sql: str, *parametros: Any) -> list[tuple]:
    with db.connect_read() as c:
        return [tuple(fila) for fila in c.execute(sql, parametros).fetchall()]


def test_la_baja_del_panel_ejecuta_la_cadena_completa(db):
    uid, personal = crear_usuario_con_organizacion("panel@example.test")
    nombre = "SELECT name FROM organizations WHERE id = %s"
    # La personal lleva el nombre de la persona: también se olvida.
    assert _filas(db, nombre, personal) == [("panel",)]

    anonymize_account(uid, "panel@example.test")

    assert _filas(
        db, "SELECT email, display_name, password_hash FROM users WHERE id = %s", uid
    ) == [(None, None, None)]
    assert not _filas(db, "SELECT 1 FROM organization_memberships WHERE user_id = %s", uid)
    assert _filas(db, nombre, personal) == [(NOMBRE_ORGANIZACION_ELIMINADA,)]


def test_solo_el_unico_owner_de_una_compartida_cuenta_como_huerfana(db):
    repo = OrganizationRepository()
    owner, _personal = crear_usuario_con_organizacion("owner@example.test")  # no cuenta
    otro = crear_usuario("otro@example.test")
    repo.create_organization("Solo", owner)
    compartida = int(repo.create_organization("Compartida", owner)["id"])
    repo.add_membership(compartida, otro, "owner")

    assert repo.organizaciones_con_unico_owner(owner) == ["Solo"]
    assert repo.organizaciones_con_unico_owner(otro) == []


def test_el_export_de_un_ex_miembro_no_trae_el_estado_corporativo(db):
    owner = crear_usuario("export-owner@example.test")
    ex = crear_usuario("export-ex@example.test")
    repo = OrganizationRepository()
    organizacion = int(repo.create_organization("Equipo", owner)["id"])
    repo.add_membership(organizacion, ex, "member")
    sembrar_licitacion("LIC-EXPORT", "Servicio SAP")
    pursuit, _ = create_pursuit(
        ex, PursuitCreate(licitacion_id="LIC-EXPORT", organization_id=organizacion)
    )
    razon = "razón interna de la decisión"
    add_comment(ex, pursuit.id, PursuitCommentCreate(body=razon), organization_id=organizacion)

    assert PursuitRepository().export_personal_data(ex)["pursuits"][0]["status"] is not None
    assert PursuitCommentRepository().export_for_user(ex)[0]["body"] == razon

    with db.connect() as conn:
        conn.execute(
            "UPDATE organization_memberships SET status = 'revoked' WHERE user_id = %s", (ex,)
        )

    saliente = PursuitRepository().export_personal_data(ex)
    (fila,) = saliente["pursuits"]
    assert (fila["licitacion_id"], fila["created_by_user_id"]) == ("LIC-EXPORT", ex)
    assert "status" not in fila and "decision_reason" not in fila
    assert all(e["payload_json"] is None for e in saliente["pursuit_events"])
    (comentario,) = PursuitCommentRepository().export_for_user(ex)
    assert (comentario["body"], comentario["author_user_id"]) == (None, ex)


def test_la_retencion_purga_votos_invitaciones_caducadas_y_eventos_despachados(db):
    from scheduler.retention import run_retention

    _, organizacion = crear_usuario_con_organizacion("retencion@example.test")
    viejo, reciente = iso(-3000), iso()
    with db.connect() as c:
        for creado in (viejo, reciente):
            c.execute(
                "INSERT INTO asistente_feedback (pregunta_hash, modo, voto, created_at) "
                "VALUES ('h', 'pregunta', 'si', %s)",
                (creado,),
            )
        for correo, expira in (("caducada@example.test", viejo), ("vigente@example.test", iso(7))):
            c.execute(
                "INSERT INTO organization_invitations "
                "(organization_id, email, role, token_hash, expires_at) "
                "VALUES (%s, %s, 'member', %s, %s)",
                (organizacion, correo, f"t-{correo}", expira),
            )
        for despachado, creado in ((viejo, viejo), (None, viejo), (reciente, reciente)):
            c.execute(
                "INSERT INTO domain_events "
                "(event_type, aggregate_id, aggregate_type, payload_json, created_at, "
                " dispatched_at) VALUES ('x.y', '1', 'x', '{}', %s, %s)",
                (creado, despachado),
            )

    resultado = run_retention(apply=True)

    purgadas = {t: resultado[t] for t in ("asistente_feedback", "organization_invitations")}
    assert purgadas == {"asistente_feedback": 1, "organization_invitations": 1}
    assert resultado["domain_events"] == 1  # el viejo SIN despachar es cola: se conserva
    assert len(_filas(db, "SELECT 1 FROM asistente_feedback")) == 1
    assert _filas(db, "SELECT email FROM organization_invitations") == [("vigente@example.test",)]
    pendientes = _filas(db, "SELECT dispatched_at IS NULL FROM domain_events")
    assert sorted(pendientes) == [(False,), (True,)]


def test_client_errors_respeta_su_tope_sin_dejar_de_contar_los_conocidos(db, monkeypatch):
    monkeypatch.setattr(client_errors, "MAX_FILAS", 2)
    for mensaje, build in (("uno", None), ("dos", None), ("tres", None), ("uno", "b2")):
        client_errors.registrar(mensaje=mensaje, ruta="/x", origen="onerror", build=build)

    filas = {f["mensaje"]: f for f in client_errors.listar()}
    assert set(filas) == {"uno", "dos"}  # "tres" no cabe
    assert (filas["uno"]["ocurrencias"], filas["uno"]["build"]) == (2, "b2")


def test_export_y_borrado_alcanzan_las_empresas_vigiladas(db):
    """`watchlist_empresas` guarda el correo de aviso."""
    yo, organizacion = crear_usuario_con_organizacion("vigila@example.test")
    otra = crear_usuario("companera@example.test")
    empresa_id = crear_empresa("ACME SL")
    for uid, correo in ((yo, "vigila@example.test"), (otra, "companera@example.test")):
        vigilancia.add_entry(
            vigilancia.WatchlistEmpresaEntry(
                user_id=uid, empresa_id=empresa_id, organization_id=organizacion, email=correo
            )
        )

    (fila,) = export_account_data(yo)["vigilancia_empresas"]
    assert (fila["email"], fila["nombre_canonico"]) == ("vigila@example.test", "ACME SL")

    anonymize_user_data("clave", user_id=yo)

    assert vigilancia.exportar_de_usuario(yo) == []
    # La vigilancia de la compañera es dato suyo: el borrado no la toca.
    assert [f["email"] for f in vigilancia.exportar_de_usuario(otra)] == ["companera@example.test"]


def test_export_lleva_el_motivo_de_los_descartes_que_firmo_la_persona(db):
    repo = OrganizationRepository()
    yo, otra = crear_usuario("radar@example.test"), crear_usuario("radar-otra@example.test")
    org = int(repo.create_organization("Consultoría", yo)["id"])
    repo.add_membership(org, otra, "admin")
    for lic in ("LIC-MIA", "LIC-CERRADA", "LIC-EQUIPO", "LIC-AJENA"):
        sembrar_licitacion(lic, "Servicio SAP")
    radar.add("LIC-MIA", user_id=yo, organization_id=org, motivo="Lo llevo yo")
    radar.add("LIC-CERRADA", user_id=yo, organization_id=org, motivo="Cambié de idea")
    radar.remove("LIC-CERRADA", user_id=yo, organization_id=org)
    radar.add("LIC-EQUIPO", user_id=yo, organization_id=org, equipo=True, motivo="Plazo corto")
    radar.add("LIC-MIA", user_id=otra, organization_id=org, motivo="Privado de otra")
    radar.add("LIC-AJENA", user_id=otra, organization_id=org, equipo=True, motivo="De la otra")

    filas = export_account_data(yo)["descartes_radar"]

    assert {(f["id_externo"], f["motivo"], f["equipo"]) for f in filas} == {
        ("LIC-MIA", "Lo llevo yo", False),
        ("LIC-CERRADA", "Cambié de idea", False),
        ("LIC-EQUIPO", "Plazo corto", True),
    }
    assert [f["id_externo"] for f in filas if f["restaurado_at"]] == ["LIC-CERRADA"]

    # Al salir del equipo conserva lo privado; de lo corporativo, solo que decidió.
    with db.connect() as conn:
        conn.execute(
            "UPDATE organization_memberships SET status = 'revoked' WHERE user_id = %s", (yo,)
        )
    saliente = {f["id_externo"]: f["motivo"] for f in export_account_data(yo)["descartes_radar"]}
    assert saliente == {
        "LIC-MIA": "Lo llevo yo",
        "LIC-CERRADA": "Cambié de idea",
        "LIC-EQUIPO": None,
    }


def test_export_lleva_el_desglose_y_lo_que_restauro_sin_el_motivo_ajeno(db):
    repo = OrganizationRepository()
    yo, otra = crear_usuario("restaura@example.test"), crear_usuario("restaura-otra@example.test")
    org = int(repo.create_organization("Consultoría", yo)["id"])
    repo.add_membership(org, otra, "admin")
    for lic in ("LIC-MIA", "LIC-EQUIPO", "LIC-AJENA"):
        sembrar_licitacion(lic, "Servicio SAP")
    radar.add("LIC-MIA", user_id=yo, organization_id=org, desglose={"cpv": 1.0})
    for lic, autor in (("LIC-EQUIPO", yo), ("LIC-AJENA", otra)):
        radar.add(
            lic,
            user_id=autor,
            organization_id=org,
            equipo=True,
            motivo=f"Motivo de {autor}",
            revisar_si="plazo",
            score=70,
            banda="alta",
            desglose={"cpv": 2.0},
        )
    # Cada una restaura la decisión de la otra.
    radar.remove("LIC-EQUIPO", user_id=otra, organization_id=org, equipo=True)
    radar.remove("LIC-AJENA", user_id=yo, organization_id=org, equipo=True)

    filas = {f["id_externo"]: f for f in export_account_data(yo)["descartes_radar"]}

    quien = {
        lic: (f["decidido_por_mi"], f["restaurado_por_mi"], f["desglose"])
        for lic, f in filas.items()
    }
    assert quien == {
        "LIC-MIA": (True, False, '{"cpv": 1.0}'),
        "LIC-EQUIPO": (True, False, '{"cpv": 2.0}'),
        "LIC-AJENA": (False, True, None),
    }
    # La compañera sigue en el equipo: aun así, lo que escribió es dato suyo.
    contenido = ("motivo", "revisar_si", "score", "banda", "desglose")
    assert [filas["LIC-AJENA"][c] for c in contenido] == [None] * 5
    assert filas["LIC-AJENA"]["restaurado_at"]

    # Si quien la firmó borra su cuenta, la decisión sin autor no pasa a ser mía.
    anonymize_user_data("clave", user_id=otra)
    (huerfana,) = (
        f for f in export_account_data(yo)["descartes_radar"] if f["id_externo"] == "LIC-AJENA"
    )
    assert (huerfana["decidido_por_mi"], huerfana["motivo"]) == (False, None)

    # Al salir del equipo, el desglose corporativo se queda en él, como el motivo.
    with db.connect() as conn:
        conn.execute(
            "UPDATE organization_memberships SET status = 'revoked' WHERE user_id = %s", (yo,)
        )
    saliente = {f["id_externo"]: f["desglose"] for f in export_account_data(yo)["descartes_radar"]}
    assert saliente == {"LIC-MIA": '{"cpv": 1.0}', "LIC-EQUIPO": None, "LIC-AJENA": None}


def test_export_borrado_y_retencion_alcanzan_los_avisos_por_correo(db):
    """`pending_digests` lleva la dirección del destinatario."""
    from scheduler.retention import run_retention

    repo = WatchlistRepository()
    yo, otra = crear_usuario("digest@example.test"), crear_usuario("digest-otra@example.test")
    viejo, ahora = iso(-3000), iso()
    # (regla, usuario, fecha): la 3 y la 4 son de la compañera y ya vencieron.
    for regla, uid, correo, fecha in (
        (1, yo, "digest@example.test", ahora),
        (2, otra, "digest-otra@example.test", ahora),
        (3, otra, "digest-otra@example.test", viejo),
        (4, otra, "digest-otra@example.test", viejo),
    ):
        assert repo.store_pending_digests(
            user_key=f"clave-{uid}",
            recipient=correo,
            entry_id=regla,
            licitacion_ids=["LIC-1"],
            frequency="daily",
            matched_at=fecha,
            user_id=uid,
        )
    with db.connect() as c:
        c.execute("UPDATE pending_digests SET sent = 1 WHERE entry_id IN (1, 3)")

    (fila,) = export_account_data(yo)["avisos_por_correo"]
    assert fila["recipient_email"] == "digest@example.test"

    anonymize_user_data("clave", user_id=yo)
    assert run_retention(apply=True)["pending_digests"] == 1

    # El enviado propio se borra; de la compañera solo caduca el enviado viejo.
    assert set(_filas(db, "SELECT entry_id FROM pending_digests")) == {(2,), (4,)}


def test_el_borrado_saca_el_correo_de_los_informes_programados(db):
    yo, personal = crear_usuario_con_organizacion("informe@example.test")
    _, ajena = crear_usuario_con_organizacion("informe-otra@example.test")
    orgs = (personal, ajena)
    listas = (["Informe@Example.test", "xinforme@example.test"], ["informe@example.test"])
    for org, lista in zip(orgs, listas, strict=True):
        report_schedules.guardar(org, activo=True, dia_semana=0, hora_utc=7, destinatarios=lista)

    anonymize_user_data("clave", user_id=yo)

    compartida, solo_yo = (report_schedules.get(org) for org in orgs)
    assert compartida is not None and solo_yo is not None
    # El otro correo, que contiene el borrado, se queda y el informe sigue.
    assert (compartida["destinatarios"], compartida["activo"]) == (["xinforme@example.test"], True)
    # Sin nadie en la lista se apaga: vacía significaría «owner y admin».
    assert (solo_yo["destinatarios"], solo_yo["activo"]) == (None, False)
