"""Lo que deja quien sale de una organización, contra Postgres.

`tests/test_unit_organizations_baja_y_cuotas.py` fija qué SQL se emite; aquí, que
las filas quedan como se espera.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from db.database import connect
from db.events import append_domain_event
from db.password_reset import (
    consume_reset_token,
    create_reset_token_for_email,
    create_reset_token_for_user,
)
from db.repositories import report_schedules
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.user_profiles import get_user_profile, upsert_user_profile
from db.repositories.watchlist import WatchlistRepository
from db.repositories.watchlist_rules import (
    fila_de_regla,
    filas_de_reglas_a_evaluar,
    reglas_sin_evaluar,
)
from db.repositories.webhooks import WebhookRepository
from db.users import admin_granted_by, deactivate_user, is_admin, reactivate_user, set_admin
from db.watchlist_empresas import WatchlistEmpresaEntry, add_entry, list_all
from scheduler.jobs import event_dispatch
from services.cartera import emitir_avisos_de_fin
from services.deadline_reminders import check_pursuit_deadlines
from services.gdpr import anonymize_account
from services.pursuit_awards import _destinatarios as destinatarios_de_adjudicacion
from services.pursuit_share_links import crear_enlace, leer_dossier_compartido, listar_enlaces
from shared.dates import hoy_peninsular
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar
from tests.usuarios import crear_usuario

_HOY = "2026-11-01"


@pytest.fixture()
def equipo(tmp_db):
    """Una organización con un owner y un miembro que ha dejado cosas creadas."""
    repo = OrganizationRepository()
    owner = crear_usuario("baja-owner@example.test")
    miembro = crear_usuario("baja-miembro@example.test")
    organization_id = int(repo.create_organization("Equipo de baja", owner)["id"])
    otra = int(repo.create_organization("Otro equipo", miembro)["id"])
    repo.add_membership(organization_id, miembro, "admin")

    def webhook(autor: int, organizacion: int = organization_id) -> int:
        return WebhookRepository().create(
            name=f"de-{autor}",
            url=f"https://hooks.example.com/{autor}",
            event_types=["*"],
            organization_id=organizacion,
            created_by=autor,
        )[0]

    repo.create_invitation(
        organization_id,
        "alias@example.test",
        "admin",
        token_hash="a" * 64,  # pragma: allowlist secret
        invited_by_user_id=miembro,
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    upsert_user_profile(
        {"weights": {"encaje": 3}}, organization_id, "organization", user_id=miembro
    )
    return {
        "repo": repo,
        "owner": owner,
        "miembro": miembro,
        "organization_id": organization_id,
        "webhook_miembro": webhook(miembro),
        "webhook_miembro_en_otra": webhook(miembro, otra),
        "webhook_owner": webhook(owner),
    }


def _webhook_activo(webhook_id: int) -> bool:
    with connect() as c:
        fila = c.execute("SELECT active FROM webhooks WHERE id = %s", (webhook_id,)).fetchone()
    return bool(fila and fila[0])


def _cambiar_rol(equipo: dict, rol: str, **campos: str) -> None:
    equipo["repo"].add_membership(
        equipo["organization_id"],
        equipo["miembro"],
        rol,
        invited_by_user_id=equipo["owner"],
        **campos,
    )


@pytest.mark.parametrize(
    ("cambio", "conserva_el_perfil", "sigue_en_las_demas"),
    [
        pytest.param(
            lambda e: e["repo"].salir(e["organization_id"], e["miembro"]), False, True, id="se-va"
        ),
        pytest.param(
            lambda e: _cambiar_rol(e, "admin", status="revoked"),
            False,
            True,
            id="lo-retira-un-admin",
        ),
        # Webhooks e invitaciones solo los crea owner/admin; compartir el perfil, cualquiera.
        pytest.param(lambda e: _cambiar_rol(e, "member"), True, True, id="pasa-a-member"),
        pytest.param(
            lambda e: anonymize_account(e["miembro"], "baja-miembro@example.test"),
            False,
            False,
            id="borra-su-cuenta",
        ),
        # Se puede deshacer, así que conserva la membresía y con ella el perfil.
        pytest.param(lambda e: deactivate_user(e["miembro"]), True, False, id="cuenta-de-baja"),
    ],
)
def test_quien_deja_de_ser_gestor_no_conserva_lo_que_lo_exige(
    equipo, cambio, conserva_el_perfil, sigue_en_las_demas
):
    organization_id = equipo["organization_id"]

    cambio(equipo)

    assert not _webhook_activo(equipo["webhook_miembro"])
    assert _webhook_activo(equipo["webhook_miembro_en_otra"]) is sigue_en_las_demas
    assert _webhook_activo(equipo["webhook_owner"]), "el webhook de otro no se toca"
    assert equipo["repo"].list_invitations(organization_id) == []
    perfil = get_user_profile(organization_id, user_id=equipo["owner"])
    assert (perfil is not None) is conserva_el_perfil


@pytest.mark.parametrize(
    "cierre",
    [
        pytest.param(lambda uid: deactivate_user(uid), id="cuenta-de-baja"),
        pytest.param(
            lambda uid: anonymize_account(uid, "baja-miembro@example.test"), id="borra-su-cuenta"
        ),
    ],
)
@pytest.mark.parametrize("antes", ["sale-y-vuelve", "sale", "sigue"])
def test_cerrar_la_cuenta_no_apaga_lo_que_reactivo_otra_persona(equipo, cierre, antes):
    """Quien enciende un webhook apagado lo ha revisado: desde ahí responde de él."""

    def encender(activo: bool) -> None:
        WebhookRepository().update(
            equipo["webhook_miembro"],
            name=None,
            url=None,
            event_types=None,
            active=activo,
            actor_id=equipo["owner"],
        )

    encender(True)  # ya lo estaba: no cambia de autor
    if antes == "sigue":
        encender(False)
    else:
        _cambiar_rol(equipo, "admin", status="revoked")
    assert not _webhook_activo(equipo["webhook_miembro"])
    encender(True)
    if antes == "sale-y-vuelve":
        _cambiar_rol(equipo, "admin")

    cierre(equipo["miembro"])

    assert _webhook_activo(equipo["webhook_miembro"])
    assert not _webhook_activo(equipo["webhook_miembro_en_otra"])


@pytest.mark.parametrize("ya_estaba_de_baja", [False, True])
def test_una_cuenta_de_baja_no_vuelve_como_administradora(tmp_db, ya_estaba_de_baja):
    exadministradora = crear_usuario("exadmin@example.test")
    if ya_estaba_de_baja:
        deactivate_user(exadministradora)
    set_admin(exadministradora, True, granted_by="panel")

    if not ya_estaba_de_baja:
        deactivate_user(exadministradora)
        assert not is_admin(exadministradora)
    reactivate_user(exadministradora)

    assert not is_admin(exadministradora)
    assert admin_granted_by(exadministradora) is None


def test_reactivar_una_cuenta_que_no_estaba_de_baja_no_le_quita_nada(tmp_db):
    administradora = crear_usuario("admin-activa@example.test")
    set_admin(administradora, True, granted_by="panel")

    reactivate_user(administradora)

    assert is_admin(administradora)


def test_repetir_el_rol_de_admin_no_retira_nada(equipo):
    _cambiar_rol(equipo, "admin")

    assert _webhook_activo(equipo["webhook_miembro"])
    assert len(equipo["repo"].list_invitations(equipo["organization_id"])) == 1


def test_la_tarea_de_quien_salio_vence_sin_destinatario(equipo):
    organization_id = equipo["organization_id"]
    sembrar_licitacion("BAJA-1", "Expediente")
    with connect() as c:
        pursuit_id = int(
            c.execute(
                "INSERT INTO pursuits (organization_id, licitacion_id, responsible_user_id, "
                " status, created_at, updated_at, version) "
                "VALUES (%s, 'BAJA-1', %s, 'identified', '2026-09-01', '2026-09-01', 1) "
                "RETURNING id",
                (organization_id, equipo["owner"]),
            ).fetchone()[0]
        )
    tareas = PursuitTasksRepository()
    tareas.create(
        pursuit_id=pursuit_id,
        organization_id=organization_id,
        titulo="Pedir el pliego",
        responsable_user_id=equipo["miembro"],
        vence=_HOY,
    )

    assert tareas.vencen_en(fecha=_HOY)[0]["responsable_user_id"] == equipo["miembro"]

    assert equipo["repo"].salir(organization_id, equipo["miembro"]) is True

    assert tareas.vencen_en(fecha=_HOY)[0]["responsable_user_id"] is None


def test_un_aviso_de_cuenta_sin_verificar_no_gasta_el_enlace_vigente_del_titular(tmp_db):
    """Repetir el alta no mata el enlace de recuperación que el titular pidió."""
    user_id = crear_usuario("titular-reset@example.test")
    futuro = "2999-01-01T00:00:00+00:00"
    assert create_reset_token_for_email("titular-reset@example.test", "1" * 64, futuro)

    assert create_reset_token_for_user(user_id, "2" * 64, futuro)

    assert consume_reset_token("1" * 64, "hash-nuevo") == user_id


# ── Los trabajos en segundo plano no escriben a quien ya no está ─────────────


def _oportunidad(equipo: dict, id_externo: str, **campos: object) -> int:
    sembrar_licitacion(id_externo, f"Expediente {id_externo}")
    fila = {
        "organization_id": equipo["organization_id"],
        "licitacion_id": id_externo,
        "responsible_user_id": equipo["miembro"],
        "created_at": "2026-09-01",
        "updated_at": "2026-09-01",
    }
    return insertar("pursuits", **fila | campos)


def _sale(equipo: dict) -> None:
    assert equipo["repo"].salir(equipo["organization_id"], equipo["miembro"]) is True


@pytest.mark.parametrize("como", ["sale", "cuenta_de_baja"])
def test_el_enlace_de_comite_se_cierra_cuando_se_va_quien_lo_creo(equipo, como):
    en = {"organization_id": equipo["organization_id"]}
    pursuit_id = _oportunidad(equipo, "BAJA-ENL", status="preparing")
    suyo, del_owner = (
        crear_enlace(equipo[quien], pursuit_id, **en).token for quien in ("miembro", "owner")
    )
    assert leer_dossier_compartido(suyo) is not None

    if como == "sale":
        _sale(equipo)
    else:
        deactivate_user(equipo["miembro"])

    assert leer_dossier_compartido(suyo) is None
    assert leer_dossier_compartido(del_owner) is not None
    listado = listar_enlaces(equipo["owner"], pursuit_id, **en)
    assert [enlace.activo for enlace in listado] == [True, False]


def test_el_informe_semanal_no_llega_a_quien_salio_ni_a_una_cuenta_de_baja(equipo):
    from scheduler.jobs.informes_programados import _destinatarios

    def correos(*lista: str) -> list[str]:
        fila = report_schedules.guardar(
            equipo["organization_id"],
            activo=True,
            dia_semana=0,
            hora_utc=7,
            destinatarios=list(lista) or None,
        )
        return [correo for _, correo in _destinatarios(fila)]

    lista = ("baja-miembro@example.test", "buzon@example.test")
    assert correos(*lista) == list(lista)
    assert "baja-miembro@example.test" in correos()

    deactivate_user(equipo["miembro"])
    assert correos(*lista) == ["buzon@example.test"]
    assert correos() == ["baja-owner@example.test"]

    reactivate_user(equipo["miembro"])
    _sale(equipo)
    assert correos(*lista) == ["buzon@example.test"]


def test_el_despachador_no_entrega_a_quien_salio(equipo, monkeypatch):
    """Cartera por correo y campana, próxima acción por campana: lo que lleva a su nombre."""
    monkeypatch.setattr(event_dispatch, "_canal_webhook", lambda *_a, **_k: 0)
    hoy = hoy_peninsular()
    for quien in ("owner", "miembro"):
        _oportunidad(
            equipo,
            f"BAJA-{quien}",
            responsible_user_id=equipo[quien],
            status="preparing",
            next_action="Cerrar el precio con dirección",
            next_action_due=(hoy + timedelta(days=1)).isoformat(),
        )
        insertar(
            "contratos_cartera",
            organization_id=equipo["organization_id"],
            pursuit_id=_oportunidad(
                equipo, f"BAJA-C-{quien}", responsible_user_id=equipo[quien], status="won"
            ),
            licitacion_id=f"BAJA-C-{quien}",
            fecha_fin_efectiva=(hoy + timedelta(days=20)).isoformat(),
            created_at="2026-09-01",
            updated_at="2026-09-01",
        )
    assert (check_pursuit_deadlines(), emitir_avisos_de_fin()) == (2, 2)
    _sale(equipo)

    event_dispatch.dispatch_pending()

    with connect() as c:
        campana = c.execute("SELECT user_id, type FROM user_notifications").fetchall()
        correo = c.execute("SELECT user_id FROM pending_digests").fetchall()
    assert {fila[0] for fila in campana} == {equipo["owner"]}
    assert len(campana) == 2
    assert [fila[0] for fila in correo] == [equipo["owner"]]


@pytest.mark.parametrize("como", ["sale", "cuenta_de_baja"])
def test_lo_que_ya_estaba_en_la_cola_del_resumen_no_sale(equipo, como):
    sembrar_licitacion("BAJA-COLA", "Expediente")
    repo = WatchlistRepository()
    for quien in ("owner", "miembro"):
        user_id = equipo[quien]
        rule_id = insertar(
            "watchlist_rules",
            user_key=f"u{user_id}",
            user_id=user_id,
            organization_id=equipo["organization_id"],
            nombre="Privada",
            email=f"{quien}@example.test",
            frequency="weekly",
            visibility="private",
            active=1,
            created_at="2026-09-01",
        )
        insertar(
            "pending_digests",
            user_key=f"u{user_id}",
            user_id=user_id,
            recipient_email=f"{quien}@example.test",
            entry_id=rule_id,
            licitacion_id="BAJA-COLA",
            frequency="weekly",
            matched_at="2026-09-01",
        )

    if como == "sale":
        _sale(equipo)
    else:
        deactivate_user(equipo["miembro"])

    assert [d["user_id"] for d in repo.load_pending_digests("weekly")] == [equipo["owner"]]
    # Tampoco cuenta como resumen atascado.
    tope = "2099-01-01"
    cola = repo.digests_sin_enviar(inmediatas=tope, diarias=tope, semanales=tope)
    assert (cola.pendientes, cola.atrasados) == (1, 1)


def test_la_adjudicacion_de_quien_salio_se_avisa_al_equipo(equipo):
    fila = {
        "organization_id": equipo["organization_id"],
        "responsible_user_id": equipo["miembro"],
        "responsible_email": "baja-miembro@example.test",
    }

    assert destinatarios_de_adjudicacion(fila) == [equipo["miembro"]]
    deactivate_user(equipo["miembro"])
    assert destinatarios_de_adjudicacion(fila) == [equipo["owner"]]
    reactivate_user(equipo["miembro"])
    _sale(equipo)
    assert destinatarios_de_adjudicacion(fila) == [equipo["owner"]]


@pytest.mark.parametrize("como", ["sale", "cuenta_de_baja"])
def test_la_regla_privada_y_la_empresa_vigilada_dejan_de_avisar(equipo, como):
    with connect() as c:
        empresa_id = c.execute(
            "INSERT INTO empresas (nombre_canonico, created_at, updated_at) "
            "VALUES ('Rival SL', '2026-09-01', '2026-09-01') RETURNING empresa_id"
        ).fetchone()[0]
    for user_id in (equipo["owner"], equipo["miembro"]):
        insertar(
            "watchlist_rules",
            user_key=f"u{user_id}",
            user_id=user_id,
            organization_id=equipo["organization_id"],
            nombre="Privada",
            email=f"{user_id}@example.test",
            frequency="daily",
            visibility="private",
            active=1,
            created_at="2026-09-01",
        )
        add_entry(
            WatchlistEmpresaEntry(
                user_id=user_id,
                empresa_id=empresa_id,
                organization_id=equipo["organization_id"],
                email=f"{user_id}@example.test",
            )
        )

    def avisados() -> tuple[set[int], set[int]]:
        return (
            {r["user_id"] for r in filas_de_reglas_a_evaluar()},
            {e["user_id"] for e in list_all()},
        )

    ambos = {equipo["owner"], equipo["miembro"]}
    assert avisados() == (ambos, ambos)
    atrasadas = {"inmediatas": "2099-01-01", "diarias": "2099-01-01", "semanales": "2099-01-01"}
    assert reglas_sin_evaluar(**atrasadas) == 2

    if como == "sale":
        _sale(equipo)
    else:
        deactivate_user(equipo["miembro"])

    assert avisados() == ({equipo["owner"]}, {equipo["owner"]})
    # Y el chequeo de salud no la da por atascada.
    assert reglas_sin_evaluar(**atrasadas) == 1


def test_una_baja_no_mueve_la_linea_del_resumen_de_los_demas(equipo):
    """Con dos destinatarios, la línea de cada uno se numera por su sitio en la lista."""
    _sale(equipo)
    evento_id = append_domain_event(
        "pursuit.commented",
        1,
        "pursuit",
        {
            "pursuit_id": 1,
            "licitacion_id": "BAJA-1",
            "actor_user_id": 0,
            "destinatarios": [equipo["miembro"], equipo["owner"]],
        },
        organization_id=equipo["organization_id"],
    )

    event_dispatch.dispatch_pending()

    with connect() as c:
        filas = c.execute("SELECT user_id, entry_id FROM pending_digests").fetchall()
    esperada = (equipo["owner"], event_dispatch.entry_id_de_digest(evento_id, 1))
    assert [tuple(fila) for fila in filas] == [esperada]


def test_la_regla_compartida_de_una_cuenta_de_baja_avisa_al_equipo_y_no_a_ella(equipo):
    rule_id = insertar(
        "watchlist_rules",
        user_key="u",
        user_id=equipo["miembro"],
        organization_id=equipo["organization_id"],
        nombre="Del equipo",
        email="baja-miembro@example.test",
        frequency="daily",
        visibility="organization",
        active=1,
        created_at="2026-09-01",
    )
    assert fila_de_regla(rule_id)["email"] == "baja-miembro@example.test"

    deactivate_user(equipo["miembro"])

    assert [r["id"] for r in filas_de_reglas_a_evaluar()] == [rule_id]
    assert fila_de_regla(rule_id)["email"] is None
