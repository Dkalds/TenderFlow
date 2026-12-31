"""El panel de clientes del administrador: en qué paso está cada uno, señales y piloto.

El juicio va sin BD; las lecturas que cruzan organizaciones y la ruta, contra Postgres.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

import services.panel_clientes as panel_mod
from services.panel_clientes import OrganizacionCliente, PanelClientes, componer, get_panel_clientes
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

RUTA = "/api/v1/admin/organizaciones"
#: Un jueves: la semana en curso empezó el lunes 28.
AHORA = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
LUNES = date(2026, 12, 28)


def _hace(dias: float) -> str:
    return (AHORA - timedelta(days=dias)).isoformat()


def _org(id_: int = 1, **campos: Any) -> dict[str, Any]:
    """Una organización de equipo en uso: configurada, con alerta y con avisos usados."""
    return {
        "id": id_,
        "name": f"Equipo {id_}",
        "is_personal": False,
        "created_at": _hace(100),
        "settings": {"tecnologias": ["SAP"]},
        "owner_user_id": id_ * 10,
        "invitaciones": 0,
        "tiene_reglas": True,
        "reglas_activas": 1,
        "regla_activa_desde": _hace(90),
        "avisos": 8,
        "avisos_usados": 2,
        "algun_miembro_avisado": False,
        **campos,
    }


def _persona(org: int | None = 1, **campos: Any) -> dict[str, Any]:
    return {
        "organization_id": org,
        "role": "owner",
        "user_id": (org or 0) * 10,
        "nombre": f"Persona {org}",
        "is_admin": 0,
        "ultimo_uso": _hace(1),
        **campos,
    }


def _ops(org: int = 1, *, motivo: str | None = None, **por_estado: int) -> list[dict[str, Any]]:
    return [
        {"organization_id": org, "id": n, "status": estado, "outcome_reason_code": motivo}
        for estado, veces in por_estado.items()
        for n in range(veces)
    ]


def _panel(
    orgs: list[dict[str, Any]],
    personas: list[dict[str, Any]] | None = None,
    ops: list[dict[str, Any]] | None = None,
    acciones: list[tuple[int, date]] | None = None,
    de_administrador: bool = False,
) -> PanelClientes:
    return componer(
        orgs,  # type: ignore[arg-type]  # filas de doble, con la forma del SELECT
        [_persona(o["id"]) for o in orgs] if personas is None else personas,  # type: ignore[arg-type]  # ídem
        ops or [],
        [
            {
                "organization_id": org,
                "semana": semana,
                "de_administrador": de_administrador,
                "acciones": 1,
            }
            for org, semana in acciones or []
        ],
        ahora=AHORA,
    )


def _una(org: dict[str, Any] | None = None, *args: Any, **kwargs: Any) -> OrganizacionCliente:
    [unica] = _panel([org or _org()], *args, **kwargs).organizaciones
    return unica


# ── Paso y señales ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("org", "uso", "ops", "paso"),
    [
        ({"settings": {}}, None, 3, "sin_entrar"),
        ({"settings": {}}, _hace(1), 3, "sin_tecnologias"),
        ({"settings": {"cpvs": ["72"]}, "reglas_activas": 0}, _hace(1), 3, "sin_avisos"),
        ({}, _hace(1), 0, "sin_oportunidades"),
        ({}, _hace(1), 1, "en_uso"),
    ],
)
def test_el_paso_es_lo_primero_que_falta(org, uso, ops, paso):
    fila = _una(_org(**org), [_persona(ultimo_uso=uso)], _ops(identified=ops))
    assert fila.paso == paso


@pytest.mark.parametrize(
    ("org", "uso", "ops", "senales"),
    [
        ({}, _hace(13), {}, []),
        ({}, _hace(14), {}, ["14 días sin que entre nadie"]),
        # Sin acceso registrado se cuenta desde el alta, y nunca más de lo que se conserva.
        ({"created_at": _hace(20)}, None, {}, ["20 días sin que entre nadie"]),
        ({"created_at": _hace(400)}, None, {}, ["180 días sin que entre nadie"]),
        (
            {},
            _hace(0),
            {"withdrawn": 16, "identified": 4, "won": 1, "submitted": 1},
            ["retiró 16 de 22 oportunidades"],
        ),
        ({}, _hace(0), {"withdrawn": 4}, []),
        ({}, _hace(0), {"withdrawn": 5, "identified": 6}, []),
        (
            {"avisos": 20, "avisos_usados": 0},
            _hace(0),
            {},
            ["20 avisos en 30 días y no usó ninguno"],
        ),
        ({"avisos": 19, "avisos_usados": 0}, _hace(0), {}, []),
        ({"avisos": 40, "avisos_usados": 1}, _hace(0), {}, []),
        ({"avisos": 0}, _hace(0), {}, ["tiene alertas activas y ningún aviso en 30 días"]),
        # Le llegó por la alerta de otra de sus organizaciones.
        ({"avisos": 0, "algun_miembro_avisado": True}, _hace(0), {}, []),
        # Una alerta recién creada aún no ha tenido tiempo de avisar.
        ({"avisos": 0, "regla_activa_desde": _hace(29)}, _hace(0), {}, []),
        ({"avisos": 0, "reglas_activas": 0, "regla_activa_desde": None}, _hace(0), {}, []),
    ],
)
def test_una_senal_lleva_su_dato_y_salta_en_su_umbral(org, uso, ops, senales):
    fila = _una(_org(**org), [_persona(ultimo_uso=uso)], _ops(**ops))
    assert fila.senales == senales


@pytest.mark.parametrize(("conserva", "dias"), [(180, 180), (0, 400)])
def test_los_dias_se_topan_en_lo_que_se_conserva_y_cero_es_que_no_se_borra(
    monkeypatch, conserva, dias
):
    monkeypatch.setattr(panel_mod.settings, "RETENTION_ACCESS_LOG_DAYS", conserva)
    panel = _panel([_org()], [_persona(ultimo_uso=_hace(400))])
    assert panel.organizaciones[0].senales == [f"{dias} días sin que entre nadie"]
    assert panel.resumen.paradas == 1


def test_las_oportunidades_se_reparten_por_estado_y_las_retiradas_por_motivo():
    fila = _una(
        ops=[
            *_ops(identified=1, go_no_go=1, submitted=2, won=1, lost=1),
            *_ops(withdrawn=2, motivo="sin_capacidad"),
            *_ops(withdrawn=1),
            # La organización sin oportunidades llega como fila vacía del LEFT JOIN.
            {"organization_id": 1, "id": None, "status": None, "outcome_reason_code": None},
        ]
    )
    assert fila.oportunidades.model_dump() == {
        "abiertas": 2,
        "presentadas": 2,
        "ganadas": 1,
        "perdidas": 1,
        "retiradas": 3,
    }
    assert [(m.motivo, m.n) for m in fila.retiradas_por_motivo] == [
        ("sin_capacidad", 2),
        ("sin_codificar", 1),
    ]


# ── Quién cuenta ────────────────────────────────────────────────────────────


def test_la_actividad_es_la_del_miembro_que_entro_mas_tarde():
    fila = _una(
        personas=[
            _persona(ultimo_uso=_hace(40)),
            _persona(user_id=11, role="member", ultimo_uso=_hace(3)),
            _persona(user_id=12, role="member", ultimo_uso=None),
        ]
    )
    assert fila.ultima_actividad == _hace(3)
    assert (fila.propietario_id, fila.propietario) == (10, "Persona 1")
    assert [m.user_id for m in fila.miembros] == [10, 11, 12]


def test_la_del_administrador_se_ensena_al_final_y_no_cuenta():
    panel = _panel(
        [_org(1), _org(2), _org(3)],
        [
            _persona(1, is_admin=1, ultimo_uso=_hace(60)),
            _persona(2, ultimo_uso=_hace(60)),
            _persona(3),
        ],
        acciones=[(1, LUNES), (3, LUNES)],
    )
    assert [(o.id, o.interna, bool(o.senales)) for o in panel.organizaciones] == [
        (2, False, True),
        (3, False, False),
        (1, True, False),
    ]
    assert (panel.resumen.total, panel.resumen.activas, panel.resumen.paradas) == (2, 1, 1)
    assert panel.piloto.esta_semana == 1


def test_lo_que_hace_un_administrador_en_la_organizacion_de_un_cliente_no_es_uso_del_cliente():
    gente = [
        _persona(ultimo_uso=_hace(60)),
        _persona(user_id=99, role="member", is_admin=1, ultimo_uso=_hace(0.1)),
    ]
    panel = _panel([_org()], gente, acciones=[(1, LUNES)], de_administrador=True)
    [fila] = panel.organizaciones
    assert (fila.ultima_actividad, fila.senales) == (_hace(60), ["60 días sin que entre nadie"])
    assert (panel.resumen.activas, panel.resumen.paradas) == (0, 1)
    assert (panel.piloto.esta_semana, fila.acciones[-1]) == (0, 0)

    # En la suya, su uso es el que hay.
    [suya] = _panel(
        [_org()],
        [_persona(is_admin=1, ultimo_uso=_hace(2))],
        acciones=[(1, LUNES)],
        de_administrador=True,
    ).organizaciones
    assert (suya.ultima_actividad, suya.acciones[-1]) == (_hace(2), 1)


@pytest.mark.parametrize(
    "ajustes",
    [
        {"reglas_activas": 0, "settings": {}},
        # Guardar tecnologías crea la alerta sola: tenerla no es haber trabajado en él.
        {"reglas_activas": 1, "settings": {"tecnologias": ["SAP"]}},
    ],
    ids=["sin_configurar", "con_alerta_por_defecto"],
)
def test_el_espacio_personal_vacio_de_quien_trabaja_en_un_equipo_no_sale(ajustes):
    personal = _org(2, is_personal=True, owner_user_id=10, **ajustes)
    personas = [_persona(1), _persona(2, user_id=10)]

    vacio = _panel([_org(1), personal], personas)
    assert ([o.id for o in vacio.organizaciones], vacio.omitidas) == ([1], 1)

    # Si trabaja en él, es un cliente más.
    usado = _panel([_org(1), personal], personas, _ops(2, identified=1))
    assert ({o.id for o in usado.organizaciones}, usado.omitidas) == ({1, 2}, 0)

    # Y sin equipo, es el único espacio que tiene.
    solo = _panel([personal], [_persona(2, user_id=10)])
    assert [o.id for o in solo.organizaciones] == [2]


def test_una_cuenta_cerrada_no_es_un_cliente_parado():
    panel = _panel([_org(1)], [])
    assert (panel.organizaciones, panel.omitidas, panel.resumen.total) == ([], 1, 0)


def test_al_llegar_al_tope_se_recorta_la_lista_pero_no_las_cuentas(monkeypatch):
    monkeypatch.setattr(panel_mod, "MAX_ORGANIZACIONES", 2)
    panel = _panel([_org(n) for n in (1, 2, 3)])
    assert (len(panel.organizaciones), panel.truncado, panel.resumen.total) == (2, True, 3)


# ── Piloto ──────────────────────────────────────────────────────────────────


def _semana(atras: int, *orgs: int) -> list[tuple[int, date]]:
    return [(org, LUNES - timedelta(weeks=atras)) for org in orgs]


@pytest.mark.parametrize(
    ("semanas", "esta", "racha"),
    [
        ([], 0, 0),
        # La semana en curso no rompe la racha, y si ya cumple, suma.
        ([*_semana(0, 1), *_semana(1, 1, 2, 3, 4, 5), *_semana(2, 1, 2, 3, 4, 5)], 1, 2),
        ([*_semana(0, 1, 2, 3, 4, 5), *_semana(1, 1, 2, 3, 4, 5)], 5, 2),
        # Una semana sin cumplir la corta.
        ([*_semana(1, 1, 2, 3, 4, 5), *_semana(2, 1), *_semana(3, 1, 2, 3, 4, 5)], 0, 1),
        # Cinco cada semana, pero no las mismas cinco.
        ([*_semana(1, 1, 2, 3, 4, 5), *_semana(2, 2, 3, 4, 5, 6)], 0, 1),
    ],
)
def test_la_racha_del_piloto(semanas, esta, racha):
    panel = _panel([_org(n) for n in range(1, 7)], acciones=semanas)
    assert (panel.piloto.esta_semana, panel.piloto.racha) == (esta, racha)
    assert [s.desde for s in panel.piloto.semanas][-1] == LUNES
    assert len(panel.piloto.semanas) == len(panel.organizaciones[0].acciones) == 8


# ── Contra Postgres ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("principal", "codigo"),
    [(principal_de_sesion(2), 403), (principal_de_sesion(1, is_admin=True), 200)],
    ids=["no_admin", "admin"],
)
def test_solo_la_ve_quien_administra_la_plataforma(api_db, principal, codigo):
    from api.app import app

    with autenticado_como(principal):
        assert TestClient(app).get(RUTA).status_code == codigo


def _ejecutar(sql: str, *params: object) -> None:
    from db.database import connect

    with connect() as c:
        c.execute(sql, params)


def test_reune_lo_que_cada_organizacion_ha_dejado_escrito(api_db):
    from api.app import app
    from db import radar_dismissals
    from db.notifications import insert_user_notifications
    from db.repositories.organization_capabilities import seal_checklist_evaluated
    from db.repositories.organizations import OrganizationRepository
    from db.repositories.pursuits import PursuitRepository
    from db.sessions import create_session
    from db.users import deactivate_user, log_access
    from tests.escenarios import sembrar_licitacion

    repo = OrganizationRepository()
    owner, miembro, baja, nueva = (
        crear_usuario(f"{n}@example.test") for n in ("owner", "miembro", "baja", "nueva")
    )
    org = int(repo.create_organization("Partner SAP", owner)["id"])
    repo.add_membership(org, miembro, "member")
    repo.add_membership(org, baja, "member")
    repo.update_settings(org, {"tecnologias": ["SAP"]})
    # El miembro entró hace tiempo y siguió usando la misma sesión; la baja, hoy.
    log_access(auth_method="password", user_id=miembro)
    _ejecutar("UPDATE access_log SET logged_in_at = '2026-01-01T00:00:00+00:00'")
    create_session(miembro)
    create_session(baja)
    deactivate_user(baja)

    for activa, creada in ((1, "2026-02-01"), (1, "2026-01-01"), (0, "2025-01-01")):
        _ejecutar(
            "INSERT INTO watchlist_rules (user_key, user_id, frequency, active, created_at, "
            " organization_id, visibility) VALUES ('k', %s, 'daily', %s, %s, %s, 'organization')",
            owner,
            activa,
            f"{creada}T00:00:00+00:00",
            org,
        )
    for nombre, dias in (("viva", 1), ("caducada", -1)):
        _ejecutar(
            "INSERT INTO organization_invitations "
            "(organization_id, email, role, token_hash, created_at, expires_at) "
            "VALUES (%s, %s, 'member', %s, now(), now() + make_interval(days => %s))",
            org,
            f"{nombre}@example.test",
            nombre,
            dias,
        )

    for n in range(4):
        sembrar_licitacion(f"EXP-{n}", f"Soporte SAP {n}")
    avisos = [(f"EXP-{n}", None) for n in range(3)]
    # La misma licitación avisada a dos personas es un aviso; la vieja y la de otro tipo, ninguno.
    for persona in (owner, miembro):
        insert_user_notifications(
            type_="rule_match", title="t", filas=avisos, organization_id=org, user_id=persona
        )
    insert_user_notifications(
        type_="otro", title="t", filas=[("EXP-3", None)], organization_id=org, user_id=owner
    )
    insert_user_notifications(
        type_="rule_match",
        title="t",
        filas=[("EXP-3", None)],
        organization_id=org,
        user_id=owner,
        created_at="2026-01-01T00:00:00+00:00",
    )

    oportunidad, _ = PursuitRepository().create(
        organization_id=org, licitacion_id="EXP-0", responsible_user_id=owner, actor_user_id=owner
    )
    radar_dismissals.add("EXP-1", user_id=miembro, organization_id=org)
    # Abrir la pestaña Decisión sella el checklist: es una visita, no una acción.
    assert seal_checklist_evaluated(
        pursuit_id=oportunidad["id"],
        organization_id=org,
        actor_user_id=owner,
        payload={},
        idempotency_key="v1",
    )

    with autenticado_como(principal_de_sesion(owner, is_admin=True)):
        cuerpo = TestClient(app).get(RUTA).json()

    [fila] = cuerpo["organizaciones"]
    assert fila["nombre"] == "Partner SAP"
    assert [(m["user_id"], m["rol"]) for m in fila["miembros"]] == [
        (owner, "owner"),
        (miembro, "member"),
    ]
    assert fila["miembros"][0]["ultimo_uso"] is None
    assert fila["ultima_actividad"][:10] == datetime.now(UTC).date().isoformat()
    assert (fila["paso"], fila["invitaciones"], fila["reglas_activas"]) == ("en_uso", 1, 2)
    assert (fila["avisos"], fila["avisos_usados"]) == (3, 2)
    # Abrir la oportunidad; el descarte del Radar no es una acción de valor del plan.
    assert fila["acciones"] == [0, 0, 0, 0, 0, 0, 0, 1]
    assert [p["user_id"] for p in cuerpo["sin_abrir"]] == [nueva]
    assert cuerpo["piloto"]["esta_semana"] == 1

    [resumen] = repo.resumen_por_organizacion()
    assert resumen["regla_activa_desde"] == "2026-01-01T00:00:00+00:00"


def test_la_semana_empieza_el_lunes_a_medianoche_de_la_peninsula(tmp_db):
    from db.repositories.organizations import OrganizationRepository
    from db.repositories.product_metrics import ProductMetricsRepository
    from db.users import set_admin
    from tests.escenarios import sembrar_licitacion

    owner, admin = crear_usuario("lunes@example.test"), crear_usuario("admin@example.test")
    set_admin(admin, True)
    org = int(OrganizationRepository().create_organization("Equipo", owner)["id"])
    sembrar_licitacion("EXP", "Soporte SAP")
    _ejecutar("INSERT INTO pursuits (organization_id, licitacion_id) VALUES (%s, 'EXP')", org)

    def mover(actor: int, instante: str) -> None:
        # A mano: el historial de una oportunidad no deja cambiar la fecha de lo ya escrito.
        _ejecutar(
            "INSERT INTO pursuit_events (pursuit_id, organization_id, event_type, actor_user_id, "
            " payload_json, created_at) "
            "SELECT id, organization_id, 'pursuit.updated', %s, '{}', %s FROM pursuits",
            actor,
            instante,
        )

    mover(owner, "2026-12-27T22:30:00+00:00")
    mover(owner, "2026-12-27T23:30:00+00:00")

    metricas = ProductMetricsRepository()
    assert {f["semana"] for f in metricas.acciones_por_semana(LUNES - timedelta(weeks=1))} == {
        LUNES,
        LUNES - timedelta(weeks=1),
    }
    # El corte también es peninsular.
    assert [f["acciones"] for f in metricas.acciones_por_semana(LUNES)] == [1]

    # Lo de un administrador de la plataforma llega aparte.
    mover(admin, "2026-12-28T10:00:00+00:00")
    assert {f["de_administrador"]: f["acciones"] for f in metricas.acciones_por_semana(LUNES)} == {
        False: 1,
        True: 1,
    }


def test_el_aviso_que_ya_llego_por_otra_organizacion_cuenta_como_recibido(tmp_db):
    from db.notifications import insert_user_notifications
    from db.repositories.organizations import OrganizationRepository

    repo = OrganizationRepository()
    ana, eva = crear_usuario("ana@example.test"), crear_usuario("eva@example.test")
    personal = int(repo.ensure_personal_organization(ana)["id"])
    equipo = int(repo.create_organization("Equipo", ana)["id"])
    sin_avisos = int(repo.create_organization("Otra", eva)["id"])

    def avisar(expediente: str, persona: int, org: int, **cuando: str) -> int:
        return insert_user_notifications(
            type_="rule_match",
            title="t",
            filas=[(expediente, None)],
            organization_id=org,
            user_id=persona,
            **cuando,
        )

    assert avisar("EXP", ana, personal) == 1
    # La misma licitación por la regla del equipo no deja otra fila.
    assert avisar("EXP", ana, equipo) == 0
    avisar("VIEJA", eva, sin_avisos, created_at="2026-01-01T00:00:00+00:00")

    assert {
        f["id"]: (f["avisos"], f["algun_miembro_avisado"]) for f in repo.resumen_por_organizacion()
    } == {personal: (1, True), equipo: (0, True), sin_avisos: (0, False)}


def test_una_peticion_acotada_a_una_organizacion_sigue_viendo_todas(tmp_db, monkeypatch):
    from shared.tenant_context import current_organization, tenant_scope

    vistos: list[int | None] = []
    original = panel_mod.OrganizationRepository.resumen_por_organizacion

    def espia(self: Any, **kwargs: Any) -> Any:
        vistos.append(current_organization())
        return original(self, **kwargs)

    monkeypatch.setattr(panel_mod.OrganizationRepository, "resumen_por_organizacion", espia)
    with tenant_scope(7):
        get_panel_clientes()
    assert vistos == [None]
