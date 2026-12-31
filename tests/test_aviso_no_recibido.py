"""«Era para mí y no me avisasteis» (``GET /admin/users/{id}/aviso``), contra Postgres."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from db.database import connect
from db.radar_dismissals import add as descartar
from db.repositories.watchlist_rules import marcar_regla_notificada
from db.users import set_admin
from scheduler.jobs.event_dispatch import dispatch_pending
from scheduler.watchlist_rules_alerts import check_rules_and_notify
from services.watchlist_rules import WatchlistRule, create_rule
from shared.public_ref import codificar_ref
from tests.dedupe_comun import marcar
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import abrir_oportunidad, crear_equipo, exigir, insertar

_SAP = {"keyword": "SAP"}


def _hace(**cuanto: float) -> str:
    return (datetime.now(UTC) - timedelta(**cuanto)).isoformat()


@pytest.fixture()
def admin(api_db) -> Sesion:
    from api.app import app

    sesion = abrir_sesion("operadora@outvey.example", TestClient(app))
    set_admin(sesion.user_id, True)
    return sesion


@pytest.fixture()
def ana(admin) -> Sesion:
    return abrir_sesion("ana@cliente.example")


@pytest.fixture()
def expediente(admin) -> str:
    """Entró hace una hora y sigue abierto."""
    return _expediente("EXP-1")


def _expediente(id_externo: str, *, entro: str | None = None, **campos: Any) -> str:
    entro = entro or _hace(hours=1)
    fechas = {"fecha_publicacion": entro[:10], "primera_extraccion": entro}
    sembrar_licitacion(id_externo, "Mantenimiento SAP", **{**fechas, **campos})
    return id_externo


def _regla(ana: Sesion, *, evaluada: str | None = None, **campos: Any) -> int:
    regla = create_rule(
        ana.user_id,
        WatchlistRule(**{"nombre": "SAP", **_SAP, **campos}),
        organization_id=ana.organization_id,
    )
    marcar_regla_notificada(regla, evaluada or _hace(minutes=1))
    return regla


def _avisar(persona: Sesion, regla: int, licitacion: str) -> None:
    insertar(
        "user_notifications",
        user_key="",
        user_id=persona.user_id,
        type="rule_match",
        title="Coincidencia",
        rule_id=regla,
        licitacion_id=licitacion,
        created_at="2026-12-01T09:00:00+00:00",
    )


def _pregunta(admin: Sesion, persona: Sesion, expediente: str) -> dict[str, Any]:
    r = admin.get(f"/admin/users/{persona.user_id}/aviso", params={"expediente": expediente})
    assert r.status_code == 200, r.text
    respuesta: dict[str, Any] = r.json()
    return respuesta


def _unica(admin: Sesion, persona: Sesion, expediente: str = "EXP-1") -> tuple[str, str]:
    [regla] = _pregunta(admin, persona, expediente)["reglas"]
    return regla["estado"], regla["texto"]


def test_se_le_aviso_y_se_dice_el_dia_y_que_fue_del_correo(admin, ana, expediente):
    regla = _regla(ana)
    _avisar(ana, regla, expediente)

    estado, texto = _unica(admin, ana)
    assert estado == "avisada"
    assert "01/12/2026" in texto and "solo avisa en la campana" in texto

    encolado = insertar(
        "pending_digests",
        user_key="",
        user_id=ana.user_id,
        recipient_email=ana.email,
        entry_id=regla,
        licitacion_id=expediente,
        frequency="daily",
        matched_at=_hace(hours=1),
    )
    assert "sigue en la cola" in _unica(admin, ana)[1]
    with connect() as c:
        c.execute("UPDATE pending_digests SET sent = 1 WHERE id = %s", (encolado,))
    assert "consta como tramitado" in _unica(admin, ana)[1]


def test_de_cada_expediente_se_avisa_una_vez_y_se_nombra_la_regla_que_lo_hizo(
    admin, ana, expediente
):
    primera = _regla(ana, nombre="Toda la informática", keyword="mantenimiento")
    _regla(ana)
    _avisar(ana, primera, expediente)

    por_nombre = {r["nombre"]: r for r in _pregunta(admin, ana, expediente)["reglas"]}

    assert por_nombre["Toda la informática"]["estado"] == "avisada"
    assert por_nombre["SAP"]["estado"] == "avisada_por_otra"
    assert "«Toda la informática»" in por_nombre["SAP"]["texto"]


def test_una_regla_en_pausa_dice_ademas_si_casaria(admin, ana, expediente):
    _regla(ana, active=False)
    _regla(ana, nombre="Cara", active=False, min_importe=1_000_000)

    textos = {r["nombre"]: r for r in _pregunta(admin, ana, expediente)["reglas"]}

    assert {r["estado"] for r in textos.values()} == {"en_pausa"}
    assert "Sin la pausa, casaría" in textos["SAP"]["texto"]
    assert "Importe mínimo" in textos["Cara"]["texto"]


def test_si_no_casa_se_dice_por_que_criterio_tambien_con_varios_valores(admin, ana, expediente):
    _regla(ana, cpvs=["30000000", "48000000"])

    estado, texto = _unica(admin, ana)

    assert estado == "no_casa"
    assert "CPV: 30000000, 48000000" in texto
    assert "Texto" not in texto, "el criterio que sí casa no se nombra"


def test_llego_con_el_plazo_cerrado(admin, ana):
    _expediente("EXP-1", fecha_publicacion=_hace(days=20)[:10], fecha_limite=_hace(days=3))
    _regla(ana)

    assert _unica(admin, ana)[0] == "llego_tarde"


def test_una_regla_nueva_solo_mira_un_mes_atras(admin, ana):
    _expediente("EXP-1", entro=_hace(days=60))
    regla = _regla(ana)
    assert _unica(admin, ana)[0] == "regla_posterior"

    with connect() as c:
        c.execute(
            "UPDATE watchlist_rules SET created_at = %s WHERE id = %s", (_hace(days=90), regla)
        )
    # Ya existía cuando entró y no hay aviso: no se inventa una causa.
    assert _unica(admin, ana)[0] == "sin_constancia"


def test_si_la_regla_no_ha_corrido_desde_que_entro_saldra_en_la_proxima(admin, ana, expediente):
    _regla(ana, evaluada=_hace(days=2))

    assert _unica(admin, ana)[0] == "sin_evaluar"


def test_si_se_cerro_antes_de_evaluarse_no_se_promete_que_saldra(admin, ana):
    _expediente("EXP-1", entro=_hace(days=4), fecha_limite=_hace(days=1))
    _regla(ana, evaluada=_hace(days=5), frequency="weekly")

    estado, texto = _unica(admin, ana)

    assert estado == "llego_tarde"
    assert "ya no saldrá" in texto


def test_sin_plazo_y_publicado_hace_meses_tampoco_se_promete(admin, ana):
    """Una carga histórica: casa con la regla, pero la vigilancia no avisa de lo que ya no es noticia."""
    _expediente("EXP-1", fecha_publicacion=_hace(days=120)[:10], fecha_limite=None)
    regla = _regla(ana, evaluada=_hace(days=1))

    assert _unica(admin, ana)[0] == "llego_tarde"

    check_rules_and_notify()
    with connect() as c:
        assert c.execute("SELECT count(*) FROM domain_events").fetchone()[0] == 0
    # Lo mismo publicado hace una semana sí sale: es lo que separa los dos textos.
    _expediente("EXP-2", fecha_publicacion=_hace(days=7)[:10], fecha_limite=None)
    marcar_regla_notificada(regla, _hace(days=1))
    assert _unica(admin, ana, "EXP-2")[0] == "sin_evaluar"
    check_rules_and_notify()
    with connect() as c:
        assert c.execute("SELECT count(*) FROM domain_events").fetchone()[0] == 1


def test_un_duplicado_se_explica_como_tal(admin, ana, expediente):
    _expediente("EXP-2")
    marcar(expediente, "EXP-2")
    _regla(ana)

    respuesta = _pregunta(admin, ana, expediente)

    assert respuesta["duplicado_de"] == "EXP-2"
    assert respuesta["reglas"][0]["estado"] == "duplicado"


def test_las_reglas_del_equipo_cuentan_solo_si_se_suscribio(admin, ana, expediente):
    berta = abrir_sesion("berta@cliente.example")
    equipo = crear_equipo(ana, "Preventa", member=berta)
    regla = create_rule(
        ana.user_id,
        WatchlistRule(nombre="Del equipo", **_SAP),
        organization_id=equipo,
        visibility="organization",
    )
    marcar_regla_notificada(regla, _hace(minutes=1))
    assert _pregunta(admin, berta, expediente)["reglas"] == []

    def _participar(accion: str) -> None:
        cuerpo = {"organization_id": equipo, "accion": accion}
        exigir(berta.put(f"/watchlist/rules/{regla}/equipo", json=cuerpo))

    _participar("suscribir")
    [del_equipo] = _pregunta(admin, berta, expediente)["reglas"]
    assert (del_equipo["del_equipo"], del_equipo["estado"]) == (True, "regla_posterior")

    # Suscrita antes de que entrara, pero solo a lo que cierra pronto.
    _participar("urgentes")
    with connect() as c:
        c.execute(
            "UPDATE watchlist_rule_members SET suscrita_desde = %s WHERE user_id = %s",
            (_hace(days=30), berta.user_id),
        )
    assert _unica(admin, berta)[0] == "no_urgente"

    # La vigilancia deduplica por la campana de quien creó la regla, no por la suya.
    _participar("suscribir")
    with connect() as c:
        c.execute(
            "UPDATE watchlist_rule_members SET suscrita_desde = %s WHERE user_id = %s",
            (_hace(days=30), berta.user_id),
        )
    marcar_regla_notificada(regla, _hace(days=2))
    assert _unica(admin, berta)[0] == "sin_evaluar"
    _avisar(ana, _regla(ana, nombre="Privada"), expediente)
    estado, texto = _unica(admin, berta)
    assert estado == "avisada_por_otra"
    assert "a quien creó esta regla del equipo" in texto


@pytest.mark.parametrize("accion", ["suscribir", "urgentes"])
def test_lo_que_aun_va_a_llegar_por_el_equipo_no_se_da_por_perdido(admin, ana, accion):
    """El reparto mira la suscripción y la urgencia al evaluar la regla, no al entrar el expediente."""
    _expediente("EXP-1", entro=_hace(days=5), fecha_limite=_hace(days=-4))
    berta = abrir_sesion("berta@cliente.example")
    equipo = crear_equipo(ana, "Preventa", member=berta)
    regla = create_rule(
        ana.user_id,
        WatchlistRule(nombre="Del equipo", **_SAP),
        organization_id=equipo,
        visibility="organization",
    )
    marcar_regla_notificada(regla, _hace(days=6))
    cuerpo = {"organization_id": equipo, "accion": accion}
    exigir(berta.put(f"/watchlist/rules/{regla}/equipo", json=cuerpo))

    estado, texto = _unica(admin, berta)

    assert estado == "sin_evaluar"
    assert ("si entonces cierra en" in texto) == (accion == "urgentes")
    check_rules_and_notify()
    dispatch_pending()
    assert _unica(admin, berta)[0] == "avisada"


def test_descartado_y_oportunidad_se_dicen_sin_el_motivo(admin, ana, expediente):
    descartar(
        expediente,
        user_id=ana.user_id,
        organization_id=ana.organization_id,
        motivo="Cliente conflictivo",
    )
    abrir_oportunidad(ana, expediente)

    r = admin.get(f"/admin/users/{ana.user_id}/aviso", params={"expediente": expediente})

    datos = r.json()
    assert datos["descartado_el"] is not None
    assert datos["oportunidades"] == ["identified"]
    assert datos["reglas"] == [], "sin reglas, la lista vacía es la explicación"
    assert "conflictivo" not in r.text


def test_vale_la_referencia_de_la_ficha_publica_y_lo_que_no_existe_se_dice(admin, ana, expediente):
    existe = _pregunta(admin, ana, f"  {codificar_ref(expediente)} ")
    assert (existe["id_externo"], existe["existe"]) == ("EXP-1", True)
    assert existe["entro"] is not None

    no_existe = _pregunta(admin, ana, "NO-ESTA")
    assert (no_existe["existe"], no_existe["titulo"], no_existe["reglas"]) == (False, None, [])

    ruta = "/admin/users/9999/aviso"
    assert admin.get(ruta, params={"expediente": "EXP-1"}).status_code == 404
