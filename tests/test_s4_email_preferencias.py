"""Asignaciones y comentarios por email, según la preferencia del usuario.

``immediate`` sale en la pasada siguiente del despachador, ``daily`` se agrupa
en el digest y ``off`` no encola: una fila encolada acaba entregándose.
"""

from __future__ import annotations

import pytest

from db.events import append_domain_event, count_pending_events
from db.notifications import contar_alertas_sin_leer
from db.repositories.organizations import OrganizationRepository
from scheduler.jobs.event_dispatch import dispatch_pending
from services.notifications import modo_email_de
from tests.usuarios import crear_usuario_con_organizacion


def _con_preferencia(email: str, event_type: str, modo: str) -> tuple[int, int]:
    """``(user_id, org_id)`` de un usuario con su preferencia sembrada por SQL.

    Ningún código de la app la escribe hoy; se prueba que el despachador la
    obedece si existe. Va solo con la clave legada: la base la deriva del id.
    """
    from db.database import connect, now_utc_iso
    from shared.identity import user_key_from_email

    user_id, org_id = crear_usuario_con_organizacion(email)
    with connect() as c:
        c.execute(
            "INSERT INTO user_event_prefs (user_key, event_type, modo, updated_at) "
            "VALUES (%s, %s, %s, %s)",
            (user_key_from_email(email, user_id), event_type, modo, now_utc_iso()),
        )
    return user_id, org_id


def _evento(tipo: str, *, org_id: int, actor: int, **payload: object) -> None:
    """Los destinatarios entran antes en el equipo: a quien no está no se le avisa."""
    responsable = payload.get("responsible_user_id")
    for user_id in {*payload.get("destinatarios", ()), responsable} - {actor, None}:
        OrganizationRepository().add_membership(org_id, user_id, "member")
    append_domain_event(
        tipo,
        1,
        "pursuit",
        {"pursuit_id": 1, "licitacion_id": "S4", "actor_user_id": actor, **payload},
        organization_id=org_id,
        actor_id=actor,
    )


def _asignar(*, org_id: int, responsable: int, actor: int) -> None:
    _evento(
        "pursuit.assigned",
        org_id=org_id,
        actor=actor,
        responsible_user_id=responsable,
        titulo="Migración SAP",
    )


@pytest.fixture()
def correos(monkeypatch):
    """Captura los envíos en vez de tocar SMTP."""
    enviados: list[dict[str, str]] = []

    def _enviar(*, to_addr: str, texto: str, unsubscribe_url: str | None, **_kw: object) -> bool:
        enviados.append({"to": to_addr, "texto": texto, "baja": unsubscribe_url or ""})
        return True

    monkeypatch.setattr("observability.alerts.enviar_email_transaccional", _enviar)
    return enviados


def _digests_pendientes() -> list[tuple[str, str]]:
    from db.database import connect_read

    with connect_read() as c:
        filas = c.execute("SELECT recipient_email, frequency FROM pending_digests").fetchall()
    return [(f[0], f[1]) for f in filas]


@pytest.mark.parametrize(
    ("tipo", "modo"),
    [
        # Que te asignen algo es una acción pendiente; lo demás es contexto.
        ("pursuit.assigned", "immediate"),
        ("pursuit.commented", "daily"),
        ("licitacion.cambiada", "daily"),
        ("licitacion.documento_nuevo", "daily"),
    ],
)
def test_modo_por_defecto(tmp_db, tipo, modo):
    user_id, _ = crear_usuario_con_organizacion("nueva@s4.test")
    assert modo_email_de(tipo, user_id=user_id) == modo


def test_sin_user_id_manda_el_defecto(tmp_db):
    assert modo_email_de("pursuit.assigned", user_id=None) == "immediate"


@pytest.mark.parametrize(
    ("guardado", "modo"),
    [("off", "off"), ("cuando-me-apetezca", "immediate")],
    ids=["gana-al-defecto", "desconocido-cae-al-defecto"],
)
def test_la_fila_guardada(tmp_db, guardado, modo):
    user_id, _ = _con_preferencia("uno@s4.test", "pursuit.assigned", guardado)
    assert modo_email_de("pursuit.assigned", user_id=user_id) == modo


@pytest.mark.parametrize(
    ("modo", "inmediatos", "encolados"),
    [
        ("immediate", ["responsable@s4.test"], []),
        ("daily", [], [("responsable@s4.test", "daily")]),
        ("off", [], []),
    ],
)
def test_la_asignacion_sale_segun_el_modo(tmp_db, correos, modo, inmediatos, encolados):
    actor, org_id = crear_usuario_con_organizacion("actor@s4.test")
    responsable, _ = _con_preferencia("responsable@s4.test", "pursuit.assigned", modo)
    _asignar(org_id=org_id, responsable=responsable, actor=actor)

    assert dispatch_pending().correos == len(inmediatos)

    assert [c["to"] for c in correos] == inmediatos
    assert all("Migración SAP" in c["texto"] for c in correos)
    assert _digests_pendientes() == encolados


def test_el_correo_del_aviso_lleva_su_enlace_de_baja(tmp_db, correos, monkeypatch):
    monkeypatch.setattr("services.app_urls.frontend_base_url", lambda: "https://app.example.test")
    actor, org_id = crear_usuario_con_organizacion("actor@s4.test")
    responsable, _ = crear_usuario_con_organizacion("responsable@s4.test")
    _asignar(org_id=org_id, responsable=responsable, actor=actor)

    dispatch_pending()

    (correo,) = correos
    assert f"u={responsable}&tipo=pursuit.assigned&t=" in correo["baja"]
    assert correo["baja"] in correo["texto"]
    assert "/ajustes?vista=notificaciones" in correo["texto"]


def test_quien_se_asigna_a_si_mismo_no_recibe_email_ni_alerta(tmp_db, correos):
    user_id, org_id = _con_preferencia("solo@s4.test", "pursuit.assigned", "immediate")
    _asignar(org_id=org_id, responsable=user_id, actor=user_id)

    dispatch_pending()

    assert correos == []
    assert _digests_pendientes() == []
    assert contar_alertas_sin_leer(organization_id=org_id, user_id=user_id) == 0


def test_el_comentario_avisa_a_los_destinatarios_menos_al_autor(tmp_db, correos):
    autor, org_id = crear_usuario_con_organizacion("autor@s4.test")
    otro, _ = _con_preferencia("otro@s4.test", "pursuit.commented", "immediate")
    _evento("pursuit.commented", org_id=org_id, actor=autor, destinatarios=[autor, otro])

    dispatch_pending()

    assert [c["to"] for c in correos] == ["otro@s4.test"]


def test_un_correo_que_falla_no_repite_los_que_ya_salieron(tmp_db, monkeypatch):
    """Ni deja sin el suyo a los que van detrás."""
    autor, org_id = crear_usuario_con_organizacion("autor@s4.test")
    ids = [
        _con_preferencia(f"{nombre}@fallo.test", "pursuit.commented", "immediate")[0]
        for nombre in ("uno", "dos", "tres")
    ]
    _evento("pursuit.commented", org_id=org_id, actor=autor, destinatarios=ids)
    intentos: list[str] = []

    def _enviar(*, to_addr: str, **_kw: object) -> bool:
        intentos.append(to_addr)
        return not (to_addr == "dos@fallo.test" and intentos.count(to_addr) < 3)

    monkeypatch.setattr("observability.alerts.enviar_email_transaccional", _enviar)

    primera = dispatch_pending()
    assert (primera.fallidos, primera.correos, primera.correos_fallidos) == (1, 2, 1)
    assert intentos == ["uno@fallo.test", "dos@fallo.test", "tres@fallo.test"]
    assert dispatch_pending().fallidos == 1
    assert dispatch_pending().procesados == 1
    assert intentos[3:] == ["dos@fallo.test", "dos@fallo.test"]
    assert count_pending_events() == 0
