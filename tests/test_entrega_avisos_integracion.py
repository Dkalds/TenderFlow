"""Cuándo y a quién llega el correo de avisos: hora elegida, pausa y relevo. Con Postgres.

La lección que protege: nada de lo que salga en una pausa se pierde ni llega dos
veces, y un plazo siempre le llega a alguien.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from db.database import connect
from db.email_supresion import registrar_incidencia
from db.events import append_domain_event
from db.repositories import notification_preferences as prefs
from db.repositories import notification_settings
from db.repositories.notification_settings import Entrega
from db.repositories.organizations import OrganizationRepository
from db.repositories.watchlist import WatchlistRepository
from scheduler.healthcheck import limites_de_avisos
from scheduler.jobs.event_dispatch import dispatch_pending
from scheduler.pipeline_pasos import EnvioDeCorreoFallido
from scheduler.watchlist_alerts import enviar_resumenes_a_su_hora, send_pending_digests
from services import entrega_avisos, jobs
from services.app_urls import frontend_base_url
from services.email_digest import url_de_baja_de_tipo
from services.watchlist import store_pending_digests
from shared.dates import ahora_peninsular, hoy_peninsular
from shared.identity import user_key_from_email
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar
from tests.usuarios import (
    crear_miembro,
    crear_organizacion,
    crear_usuario,
    crear_usuario_con_organizacion,
)

pytestmark = pytest.mark.usefixtures("tmp_db")

ANA, LUIS = "ana@example.test", "luis@example.test"
#: Lunes, a las 12:00 en la península.
LUNES = datetime(2026, 11, 2, 11, 0, tzinfo=UTC)


@pytest.fixture()
def correos(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    envio = MagicMock(return_value=True)
    monkeypatch.setattr("scheduler.watchlist_alerts.enviar_email_transaccional", envio)
    monkeypatch.setattr("observability.alerts.enviar_email_transaccional", envio)
    return envio


@pytest.fixture()
def equipo() -> tuple[int, int, int]:
    ana, org = crear_usuario_con_organizacion(ANA)
    return ana, crear_miembro(org, LUIS), org


def _a(correos: MagicMock) -> list[str]:
    return [c.kwargs["to_addr"] for c in correos.call_args_list]


def _encolar(
    user_id: int,
    correo: str,
    licitacion: str,
    frecuencia: str = "daily",
    cuando: datetime = LUNES,
) -> None:
    sembrar_licitacion(id_externo=licitacion, titulo=f"Contrato {licitacion}")
    org = OrganizationRepository().ensure_personal_organization(user_id)["id"]
    regla = insertar(
        "watchlist_rules",
        user_key=user_key_from_email(correo, user_id),
        user_id=user_id,
        organization_id=org,
        nombre=f"Regla de {licitacion}",
        email=correo,
        created_at=LUNES.isoformat(),
    )
    assert store_pending_digests(
        user_key_from_email(correo, user_id),
        correo,
        regla,
        [licitacion],
        frecuencia,
        cuando.isoformat(),
        user_id=user_id,
    )


def _pausar(user_id: int, relevo: int | None = None, dias: int = 7) -> None:
    hasta = hoy_peninsular() + timedelta(days=dias)
    entrega_avisos.guardar(Entrega(user_id, pausa_hasta=hasta, relevo_user_id=relevo))


def _volver_hoy(user_id: int) -> None:
    """La pausa se acaba hoy y su resumen es a primera hora."""
    with connect() as c:
        c.execute(
            "UPDATE user_notification_settings SET pausa_hasta = %s, resumen_hora = 0, "
            "resumen_enviado_el = NULL WHERE user_id = %s",
            (hoy_peninsular(), user_id),
        )


def test_el_resumen_sale_a_la_hora_elegida_y_una_sola_vez(correos, equipo) -> None:
    ana, luis, _ = equipo
    entrega_avisos.guardar(Entrega(ana, resumen_hora=14), LUNES)
    _encolar(ana, ANA, "HORA-1")
    _encolar(luis, LUIS, "HORA-2")

    # La pasada general solo atiende a quien no eligió hora.
    assert send_pending_digests("daily") == 1
    assert _a(correos) == [LUIS]
    # A las 12 todavía no toca; a las 14, sí, y repetir la pasada no manda otro.
    assert enviar_resumenes_a_su_hora(LUNES) == 0
    a_las_dos = LUNES + timedelta(hours=2)
    assert enviar_resumenes_a_su_hora(a_las_dos) == 1
    _encolar(ana, ANA, "HORA-3")
    assert enviar_resumenes_a_su_hora(a_las_dos + timedelta(hours=1)) == 0
    assert enviar_resumenes_a_su_hora(a_las_dos + timedelta(days=1)) == 1
    assert _a(correos) == [LUIS, ANA, ANA]


def test_los_dias_que_no_eligio_espera_y_sin_ninguno_no_se_acumula(correos, equipo) -> None:
    ana, luis, _ = equipo
    entrega_avisos.guardar(Entrega(ana, resumen_dias=(3,), resumen_hora=8), LUNES)
    entrega_avisos.guardar(Entrega(luis, resumen_dias=()), LUNES)
    _encolar(ana, ANA, "DIA-1")
    _encolar(luis, LUIS, "DIA-2")

    assert enviar_resumenes_a_su_hora(LUNES + timedelta(days=1)) == 0
    assert send_pending_digests("daily") == 0
    assert enviar_resumenes_a_su_hora(LUNES + timedelta(days=2)) == 1
    assert _a(correos) == [ANA]
    assert WatchlistRepository().load_pending_digests("daily") == []


def test_la_hora_se_encola_una_vez_al_guardarla_y_en_cada_pasada(equipo) -> None:
    ana, luis, _ = equipo
    entrega_avisos.guardar(Entrega(ana, resumen_hora=14), LUNES)
    entrega_avisos.guardar(Entrega(luis, resumen_hora=9), LUNES)
    # A las 12, las 14 son hoy y las 9 son ya de mañana.
    turnos = entrega_avisos.programar_resumenes(ahora=LUNES)
    assert [t.isoformat() for t in turnos] == [
        "2026-11-03T09:00:00+01:00",
        "2026-11-02T14:00:00+01:00",
    ]
    with connect() as c:
        filas = c.execute(
            "SELECT run_after FROM jobs WHERE tipo = %s ORDER BY 1", (jobs.TIPO_RESUMEN_A_SU_HORA,)
        ).fetchall()
    assert [f[0].astimezone(UTC) for f in filas] == [
        datetime(2026, 11, 2, 13, tzinfo=UTC),
        datetime(2026, 11, 3, 8, tzinfo=UTC),
    ]


def test_en_pausa_todo_espera_y_al_volver_llega_en_un_solo_resumen(correos, equipo) -> None:
    ana, _, _ = equipo
    _encolar(ana, ANA, "PAUSA-YA-ENCOLADA", "immediate")
    _pausar(ana)
    _encolar(ana, ANA, "PAUSA-SEMANAL", "weekly")
    _encolar(ana, ANA, "PAUSA-DIARIA")

    for frecuencia in ("immediate", "daily", "weekly"):
        assert send_pending_digests(frecuencia) == 0
    assert enviar_resumenes_a_su_hora() == 0
    correos.assert_not_called()
    # Esperar no es un atasco, tampoco el día en que vuelve.
    limites = limites_de_avisos(datetime.now(UTC) + timedelta(days=30))
    limites["semanales"] = (datetime.now(UTC) - timedelta(days=8)).isoformat()
    assert WatchlistRepository().digests_sin_enviar(**limites).atrasados == 0

    _volver_hoy(ana)
    assert WatchlistRepository().digests_sin_enviar(**limites).atrasados == 0
    assert send_pending_digests("immediate") == 0
    assert enviar_resumenes_a_su_hora() == 1
    assert enviar_resumenes_a_su_hora() == 0
    texto = correos.call_args.kwargs["texto"]
    for titulo in ("PAUSA-YA-ENCOLADA", "PAUSA-SEMANAL", "PAUSA-DIARIA"):
        assert f"Contrato {titulo}" in texto


def _tarea_que_vence(persona: int, org: int, licitacion: str = "PLAZO-1", *otras: int) -> None:
    sembrar_licitacion(id_externo=licitacion, titulo="Migración SAP")
    append_domain_event(
        "pursuit.task_due",
        1,
        "pursuit",
        {
            "pursuit_id": 1,
            "licitacion_id": licitacion,
            "task_id": 7,
            "vence": "2026-11-02",
            "destinatarios": [persona, *otras],
        },
        organization_id=org,
    )


def _suprimir(correo: str) -> None:
    registrar_incidencia(proveedor="prueba", tipo="rebote", emails=[correo])


def _apagar_el_correo(persona: int) -> None:
    prefs.guardar_varias(persona, [("pursuit.task_due", "email", "off", None)])


def _sacar_de(org: int, persona: int) -> None:
    with connect() as c:
        c.execute(
            "UPDATE organization_memberships SET status = 'revoked' "
            "WHERE user_id = %s AND organization_id = %s",
            (persona, org),
        )


def _al_momento(*personas: int) -> None:
    for persona in personas:
        prefs.guardar_varias(persona, [("pursuit.task_due", "email", "immediate", None)])


def _campanas() -> set[int]:
    with connect() as c:
        return {int(f[0]) for f in c.execute("SELECT user_id FROM user_notifications").fetchall()}


def test_el_plazo_le_llega_al_relevo_y_lo_demas_espera(correos, equipo) -> None:
    ana, luis, org = equipo
    _al_momento(ana, luis)
    _pausar(ana, luis)
    _tarea_que_vence(ana, org)
    dispatch_pending()

    assert _a(correos) == [LUIS]
    assert _campanas() == {ana, luis}


@pytest.mark.parametrize("dias", [(), (hoy_peninsular().isoweekday() % 7 + 1,)])
def test_al_relevo_le_llega_al_momento_aunque_su_resumen_no_salga_hoy(
    correos, equipo, dias: tuple[int, ...]
) -> None:
    """Con los ajustes de fábrica el plazo va al resumen: el suyo puede tardar o no salir."""
    ana, luis, org = equipo
    entrega_avisos.guardar(Entrega(luis, resumen_dias=dias))
    _pausar(ana, luis)
    _tarea_que_vence(ana, org)
    dispatch_pending()

    assert _a(correos) == [LUIS]
    assert WatchlistRepository().load_pending_digests("daily") == []


def test_quien_releva_a_dos_o_ya_lo_recibia_lo_recibe_una_vez(correos, equipo) -> None:
    ana, luis, org = equipo
    eva = crear_miembro(org, "eva@example.test")
    _pausar(ana, luis)
    _pausar(eva, luis)
    _tarea_que_vence(ana, org, "PLAZO-1", eva, luis)
    dispatch_pending()

    assert _a(correos) == [LUIS]
    assert WatchlistRepository().load_pending_digests("daily") == []
    assert _campanas() == {ana, eva, luis}


@pytest.mark.parametrize("ya_lo_recibia", [False, True])
@pytest.mark.parametrize("motivo", ["lo_tiene_apagado", "su_correo_rebota"])
def test_si_al_relevo_no_le_puede_llegar_el_plazo_vuelve_a_la_persona(
    correos, equipo, motivo: str, ya_lo_recibia: bool
) -> None:
    ana, luis, org = equipo
    _pausar(ana, luis)
    _apagar_el_correo(luis) if motivo == "lo_tiene_apagado" else _suprimir(LUIS)
    _tarea_que_vence(ana, org, "PLAZO-1", *([luis] if ya_lo_recibia else []))
    dispatch_pending()

    assert _a(correos) == [ANA]
    assert _campanas() == {ana, luis}


def test_el_plazo_encolado_antes_de_la_pausa_le_llega_al_relevo(correos, equipo) -> None:
    ana, luis, org = equipo
    _tarea_que_vence(ana, org)
    dispatch_pending()
    with connect() as c:
        # Llevaba días esperando a su resumen: el plazo para reintentar no cuenta desde ahí.
        hace_dias = (datetime.now(UTC) - timedelta(days=5)).isoformat()
        c.execute("UPDATE pending_digests SET matched_at = %s", (hace_dias,))
    entrega_avisos.guardar(Entrega(luis, resumen_dias=()))
    _pausar(ana, luis)

    # Un fallo no se lo devuelve a la persona ni lo deja para un resumen que no sale.
    correos.return_value = False
    with pytest.raises(EnvioDeCorreoFallido):
        send_pending_digests("daily")
    correos.return_value = True
    assert send_pending_digests("immediate") == 1

    assert _a(correos) == [LUIS, LUIS]
    enlaces = correos.call_args.kwargs["unsubscribe_url"]
    assert enlaces == url_de_baja_de_tipo(luis, "pursuit.task_due", frontend_base_url())
    assert _sin_salir() == 0


def _sin_salir() -> int:
    with connect() as c:
        return int(c.execute("SELECT count(*) FROM pending_digests WHERE sent = 0").fetchone()[0])


@pytest.mark.parametrize(
    "caso",
    ["de_fabrica", "al_momento", "a_su_hora", "ya_salio", "no_quiere_resumen", "releva_a_dos"],
)
def test_lo_encolado_que_el_relevo_tambien_recibia_le_llega_una_vez(
    correos, equipo, caso: str
) -> None:
    ana, luis, org = equipo
    eva = crear_miembro(org, "eva@example.test")
    otro_dia = (hoy_peninsular().isoweekday() % 7 + 1,)
    if caso == "al_momento":
        _al_momento(luis)
    if caso == "no_quiere_resumen":
        entrega_avisos.guardar(Entrega(luis, resumen_dias=()))
    _tarea_que_vence(ana, org, "PLAZO-1", eva if caso == "releva_a_dos" else luis)
    dispatch_pending()
    if caso in ("ya_salio", "no_quiere_resumen"):
        # Ana espera a otro día; lo de Luis sale hoy, o se descarta porque no lo quiere.
        entrega_avisos.guardar(Entrega(ana, resumen_dias=otro_dia))
        send_pending_digests("daily")
    if caso == "a_su_hora":
        entrega_avisos.guardar(Entrega(luis))
        _volver_hoy(luis)
    _pausar(ana, luis)
    if caso == "releva_a_dos":
        _pausar(eva, luis)

    send_pending_digests("daily")
    enviar_resumenes_a_su_hora()
    send_pending_digests("immediate")
    send_pending_digests("daily")

    assert _a(correos) == [LUIS]
    # El que sale al momento, sin resumen, lo nombra por su expediente.
    titulo = "Vence hoy una tarea: PLAZO-1" if caso == "al_momento" else "Migración SAP"
    assert correos.call_args.kwargs["texto"].count(titulo) == 1
    assert _sin_salir() == 0


@pytest.mark.parametrize(
    "caso", ["lo_descarto", "le_llego", "le_llego_a_su_relevo", "relevo_antes_a_otra"]
)
def test_que_conste_como_enviado_no_es_que_le_llegara_al_relevo(correos, equipo, caso: str) -> None:
    ana, luis, org = equipo
    eva = crear_miembro(org, "eva@example.test")
    _tarea_que_vence(ana, org, "PLAZO-1", eva if caso == "relevo_antes_a_otra" else luis)
    dispatch_pending()
    # Ana espera a otro día, y mientras se resuelve lo de los demás.
    entrega_avisos.guardar(Entrega(ana, resumen_dias=(hoy_peninsular().isoweekday() % 7 + 1,)))
    if caso == "lo_descarto":
        entrega_avisos.guardar(Entrega(luis, resumen_dias=()))
    if caso == "le_llego_a_su_relevo":
        _pausar(luis, eva)
    if caso == "relevo_antes_a_otra":
        _pausar(eva, luis)
    send_pending_digests("daily")
    entrega_avisos.guardar(Entrega(luis, resumen_dias=() if caso == "le_llego" else (1, 2, 3)))

    _pausar(ana, luis)
    send_pending_digests("daily")

    antes = ["eva@example.test"] if caso == "le_llego_a_su_relevo" else []
    assert _a(correos) == [*antes, LUIS]
    assert _sin_salir() == 0


def test_si_su_resumen_sale_a_la_vez_el_relevo_no_lo_recibe_dos_veces(correos, equipo) -> None:
    ana, luis, org = equipo
    primera = crear_miembro(org, "aaa@example.test")
    _encolar(primera, "aaa@example.test", "OTRA")
    _tarea_que_vence(ana, org, "PLAZO-1", luis)
    dispatch_pending()
    entrega_avisos.guardar(Entrega(luis))
    _volver_hoy(luis)
    _pausar(ana, luis)

    def enviar(**correo: str) -> bool:
        # Mientras la pasada general va por la primera, sale el resumen de Luis a su hora.
        if correo["to_addr"] == "aaa@example.test":
            assert enviar_resumenes_a_su_hora() == 1
        return True

    correos.side_effect = enviar
    send_pending_digests("daily")
    send_pending_digests("immediate")

    assert sorted(_a(correos)) == ["aaa@example.test", LUIS]
    assert _sin_salir() == 0


def test_lo_que_se_aplaza_porque_su_resumen_se_ha_adelantado_no_caduca(correos, equipo) -> None:
    ana, luis, org = equipo
    primera = crear_miembro(org, "aaa@example.test")
    for frecuencia in ("daily", "immediate"):
        _encolar(primera, "aaa@example.test", f"OTRA-{frecuencia}", frecuencia)
    _tarea_que_vence(ana, org, "PLAZO-1", luis)
    dispatch_pending()
    # Esta coincidencia lleva en la cola más de lo que se reintenta un correo que falla.
    _encolar(luis, LUIS, "VIEJA", "immediate", datetime.now(UTC) - timedelta(days=5))
    with connect() as c:
        c.execute("UPDATE pending_digests SET frequency = 'immediate' WHERE user_id = %s", (ana,))
    entrega_avisos.guardar(Entrega(luis))
    _volver_hoy(luis)
    _pausar(ana, luis)

    def enviar(**correo: str) -> bool:
        if correo["to_addr"] == "aaa@example.test" and _a(correos).count(LUIS) == 0:
            assert enviar_resumenes_a_su_hora() == 1
        return True

    correos.side_effect = enviar
    send_pending_digests("immediate")
    assert _a(correos) == ["aaa@example.test", LUIS]

    send_pending_digests("immediate")
    assert _a(correos) == ["aaa@example.test", LUIS, LUIS]
    assert "VIEJA" in correos.call_args.kwargs["texto"]


def test_el_reintento_del_evento_no_repite_a_quien_le_llego_en_el_resumen(correos, equipo) -> None:
    ana, luis, org = equipo
    eva = crear_miembro(org, "eva@example.test")
    _al_momento(eva)
    correos.return_value = False
    _tarea_que_vence(ana, org, "PLAZO-1", eva)
    dispatch_pending()
    correos.reset_mock()
    correos.return_value = True

    _pausar(ana, luis)
    assert send_pending_digests("daily") == 1
    dispatch_pending()
    assert _a(correos) == [LUIS, "eva@example.test"]


def test_si_el_correo_al_relevo_falla_y_se_va_el_plazo_vuelve_a_la_persona(correos, equipo) -> None:
    ana, luis, org = equipo
    _tarea_que_vence(ana, org)
    dispatch_pending()
    _pausar(ana, luis)
    correos.return_value = False
    with pytest.raises(EnvioDeCorreoFallido):
        send_pending_digests("daily")

    _sacar_de(org, luis)
    correos.return_value = True
    assert send_pending_digests("immediate") == 1
    assert _a(correos) == [LUIS, ANA]


@pytest.mark.parametrize(
    "motivo", ["sin_acceso", "tambien_en_pausa", "lo_tiene_apagado", "su_correo_rebota"]
)
def test_lo_encolado_se_queda_con_la_persona_si_al_relevo_no_le_puede_llegar(
    correos, equipo, motivo: str
) -> None:
    ana, luis, org = equipo
    _tarea_que_vence(ana, org)
    dispatch_pending()
    _pausar(ana, luis)
    if motivo == "sin_acceso":
        # Siguen compartiendo un equipo, pero no la organización de ese plazo.
        otro = crear_organizacion("otro-equipo")
        for persona in (ana, luis):
            OrganizationRepository().add_membership(otro, persona, "member")
        _sacar_de(org, luis)
    if motivo == "tambien_en_pausa":
        _pausar(luis)
    if motivo == "lo_tiene_apagado":
        _apagar_el_correo(luis)
    if motivo == "su_correo_rebota":
        _suprimir(LUIS)

    assert send_pending_digests("daily") == 1
    assert _a(correos) == [ANA]


def test_un_plazo_no_espera_al_resumen_de_quien_esta_en_pausa(correos, equipo) -> None:
    """Con los ajustes de fábrica, que mandan los plazos en el resumen diario."""
    ana, _, org = equipo
    _tarea_que_vence(ana, org, "PLAZO-ANTES")
    dispatch_pending()
    _pausar(ana)
    _encolar(ana, ANA, "LO-DEMAS")

    assert send_pending_digests("daily") == 1
    texto = correos.call_args.kwargs["texto"]
    assert "PLAZO-ANTES" in correos.call_args.kwargs["html"]
    assert "LO-DEMAS" not in texto
    _tarea_que_vence(ana, org, "PLAZO-DURANTE")
    dispatch_pending()
    assert _a(correos) == [ANA, ANA]
    assert [f["licitacion_id"] for f in WatchlistRepository().load_pending_digests("daily")] == [
        "LO-DEMAS"
    ]


@pytest.mark.parametrize("antes_de_tiempo", [False, True])
def test_quien_no_quiere_resumen_recibe_al_volver_lo_de_la_pausa(
    correos, equipo, antes_de_tiempo: bool
) -> None:
    ana, _, _ = equipo
    hoy = hoy_peninsular()
    entrega_avisos.guardar(
        Entrega(ana, resumen_dias=(), pausa_hasta=hoy + timedelta(days=7)),
    )
    _encolar(ana, ANA, "EN-PAUSA")
    if antes_de_tiempo:
        # Lo de esa misma mañana también lo juntó la pausa.
        _encolar(ana, ANA, "HOY-EN-PAUSA", cuando=datetime.now(UTC))
    assert send_pending_digests("daily") == 0
    if antes_de_tiempo:
        entrega_avisos.guardar(Entrega(ana, resumen_dias=()))
    else:
        _volver_hoy(ana)
    _encolar(ana, ANA, "YA-DE-VUELTA", cuando=datetime.now(UTC) + timedelta(seconds=1))

    assert send_pending_digests("daily") == 1
    texto = correos.call_args.kwargs["texto"]
    assert "Contrato EN-PAUSA" in texto
    assert ("Contrato HOY-EN-PAUSA" in texto) is antes_de_tiempo
    assert "YA-DE-VUELTA" not in texto
    assert WatchlistRepository().load_pending_digests("daily") == []

    # Lo que llega después no es de la pausa, aunque hoy vuelva a tocar los ajustes.
    _encolar(ana, ANA, "MAS-TARDE", cuando=datetime.now(UTC))
    entrega_avisos.guardar(Entrega(ana, resumen_dias=(), resumen_hora=9))
    assert send_pending_digests("daily") == 0


@pytest.mark.parametrize("motivo", ["sin_relevo", "se_fue", "tambien_en_pausa"])
def test_sin_relevo_que_valga_el_plazo_vuelve_a_la_persona(correos, equipo, motivo: str) -> None:
    ana, luis, org = equipo
    _pausar(ana, None if motivo == "sin_relevo" else luis)
    if motivo == "se_fue":
        _sacar_de(org, luis)
    if motivo == "tambien_en_pausa":
        _pausar(luis)
    _tarea_que_vence(ana, org)
    dispatch_pending()

    assert _a(correos) == [ANA]


def test_lo_que_no_es_un_plazo_se_encola_aunque_fuera_al_momento(correos, equipo) -> None:
    ana, _, org = equipo
    _pausar(ana)
    sembrar_licitacion(id_externo="CALIENTE", titulo="Soporte SAP")
    append_domain_event(
        "perfil.caliente",
        1,
        "licitacion",
        {
            "id_externo": "CALIENTE",
            "organization_id": org,
            "score": 88,
            "seguidores": [{"user_id": ana, "organization_id": org}],
        },
        organization_id=org,
    )
    dispatch_pending()

    correos.assert_not_called()
    assert _campanas() == {ana}
    assert [f["licitacion_id"] for f in WatchlistRepository().load_pending_digests("daily")] == [
        "CALIENTE"
    ]


def test_no_se_guarda_una_pausa_eterna_ni_un_relevo_de_fuera(equipo) -> None:
    ana, _, _ = equipo
    ajena = crear_usuario("otra@example.test")
    hoy = ahora_peninsular().date()
    casos: list[Entrega] = [
        Entrega(ana, pausa_hasta=hoy),
        Entrega(ana, pausa_hasta=hoy + timedelta(days=91)),
        Entrega(ana, relevo_user_id=ajena),
        Entrega(ana, relevo_user_id=ana),
    ]
    for entrega in casos:
        with pytest.raises(ValueError):
            entrega_avisos.guardar(entrega)
    assert notification_settings.leer(ana) is None


def test_quien_estrena_hora_pasada_empieza_manana(correos, equipo) -> None:
    ana, _, _ = equipo
    entrega_avisos.guardar(Entrega(ana, resumen_hora=8), LUNES)
    assert notification_settings.leer(ana).resumen_enviado_el == date(2026, 11, 2)
    _encolar(ana, ANA, "NUEVA")
    assert enviar_resumenes_a_su_hora(LUNES) == 0
    assert enviar_resumenes_a_su_hora(LUNES + timedelta(hours=21)) == 1
