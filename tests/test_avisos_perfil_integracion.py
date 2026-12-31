"""Lo recién publicado que es para cada persona, de la ingesta a la campana y al correo.

CU-04 — sin crear ninguna regla, a quien tiene un perfil le llega lo que encaja con él.
Solo el transporte del correo es un doble.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest

from db.database import get_cursor, set_cursor
from db.events import get_events_by_type
from db.repositories.user_profiles import upsert_user_profile
from scheduler.jobs import event_dispatch
from scheduler.watchlist_alerts import send_pending_digests
from services import avisos_perfil
from services.analytics._scoring_models import ScoringResult
from services.avisos_perfil import CALIENTE, CURSOR_PERFIL, NUEVA, emitir_nuevas_para_ti
from services.notifications import get_user_alerts
from services.watchlist_rules import WatchlistRule, create_rule
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar
from tests.usuarios import crear_miembro, crear_usuario_con_organizacion

_PLAZO = (date.today() + timedelta(days=20)).isoformat()
_SOLO_AFINIDAD = {
    "importe": 0,
    "plazo": 0,
    "competencia": 0,
    "margen": 0,
    "afinidad": 100,
    "senal": 0,
}


def _hace(**tiempo: float) -> str:
    return (datetime.now(UTC) - timedelta(**tiempo)).isoformat()


def _publicar(id_externo: str, titulo: str, **campos: Any) -> None:
    """Un expediente abierto que entró en la base hace una hora."""
    sembrar_licitacion(
        id_externo,
        titulo,
        **{
            "estado": "PUB",
            "fecha_limite": _PLAZO,
            "importe": 200_000.0,
            "primera_extraccion": _hace(hours=1),
            **campos,
        },
    )


def _perfil(user_id: int, org_id: int, *palabras: str, **campos: Any) -> None:
    upsert_user_profile({"afinidad_keywords": list(palabras), **campos}, org_id, user_id=user_id)


def _avisados(tipo: str) -> dict[str, list[int]]:
    return {
        e["payload"]["id_externo"]: sorted(s["user_id"] for s in e["payload"]["seguidores"])
        for e in get_events_by_type(tipo)
    }


@pytest.fixture()
def equipo(tmp_db) -> tuple[int, int, int]:
    """Quien busca SAP, su compañero sin perfil y la organización; el cursor, ya en marcha."""
    ana, org = crear_usuario_con_organizacion("ana@example.test")
    luis = crear_miembro(org, "luis@example.test")
    _perfil(ana, org, "SAP", excluidas=["formación"])
    set_cursor(CURSOR_PERFIL, last_seen_updated=_hace(hours=2))
    return ana, luis, org


def test_la_primera_pasada_no_mira_atras(tmp_db):
    ana, org = crear_usuario_con_organizacion("ana@example.test")
    _perfil(ana, org, "SAP")
    _publicar("P-1", "Soporte SAP")

    assert emitir_nuevas_para_ti() == 0
    assert get_cursor(CURSOR_PERFIL)["last_seen_updated"]


def test_avisa_a_quien_le_encaja_y_una_sola_vez(equipo):
    ana, _luis, _org = equipo
    _publicar("P-SAP", "Soporte SAP del ayuntamiento")
    _publicar("P-CURSO", "Formación en SAP")  # lleva lo que Ana no quiere ver
    _publicar("P-OTRA", "Suministro de mobiliario")
    _publicar("P-VIEJA", "Mantenimiento SAP", primera_extraccion=_hace(days=3))
    _publicar("P-CERRADA", "Licencias SAP", fecha_limite="2025-01-01")

    assert emitir_nuevas_para_ti() == 1
    avisados = _avisados(NUEVA) | _avisados(CALIENTE)
    assert avisados == {"P-SAP": [ana]}

    # Otra pasada sobre lo mismo no lo repite, aunque el cursor vuelva atrás.
    set_cursor(CURSOR_PERFIL, last_seen_updated=_hace(hours=2))
    assert emitir_nuevas_para_ti() == 0


def test_un_perfil_compartido_avisa_a_quien_no_tiene_el_suyo(equipo):
    ana, luis, org = equipo
    upsert_user_profile({"afinidad_keywords": ["SAP"]}, org, visibility="organization", user_id=ana)
    _publicar("P-SAP", "Soporte SAP")

    emitir_nuevas_para_ti()
    assert (_avisados(NUEVA) | _avisados(CALIENTE)) == {"P-SAP": sorted([ana, luis])}


@pytest.mark.parametrize("fallo", ["consulta_cancelada", "perfil_ilegible"])
def test_una_cuenta_que_falla_se_reintenta_sin_repetir_a_las_demas(equipo, monkeypatch, fallo):
    ana, luis, org = equipo
    _perfil(luis, org, "SAP")
    _publicar("P-SAP", "Soporte SAP")
    puntuar = avisos_perfil.get_scoring

    def _falla_luis(filtros, *, organization_id, user_id):
        if user_id == luis:
            if fallo == "perfil_ilegible":
                return ScoringResult()  # lo que da sin poder leerlo: vacío y sin `terminos_perfil`
            raise RuntimeError("consulta cancelada")
        return puntuar(filtros, organization_id=organization_id, user_id=user_id)

    monkeypatch.setattr(avisos_perfil, "get_scoring", _falla_luis)
    antes = get_cursor(CURSOR_PERFIL)["last_seen_updated"]
    assert emitir_nuevas_para_ti() == 1
    assert get_cursor(CURSOR_PERFIL)["last_seen_updated"] == antes

    monkeypatch.setattr(avisos_perfil, "get_scoring", puntuar)
    assert emitir_nuevas_para_ti() == 1
    destinatarios = [
        s["user_id"]
        for tipo in (NUEVA, CALIENTE)
        for e in get_events_by_type(tipo)
        for s in e["payload"]["seguidores"]
    ]
    assert sorted(destinatarios) == sorted([ana, luis])


def test_lo_caliente_sale_al_momento_y_el_resto_en_el_resumen(equipo, monkeypatch):
    """Sin tocar Ajustes: correo inmediato para lo caliente y resumen diario para lo demás."""
    ana, luis, org = equipo
    al_momento = MagicMock(return_value=True)
    monkeypatch.setattr("observability.alerts.enviar_email_transaccional", al_momento)
    resumen = MagicMock(return_value=True)
    monkeypatch.setattr("scheduler.watchlist_alerts.enviar_email_transaccional", resumen)
    monkeypatch.setattr(event_dispatch, "_canal_cache", lambda: None)

    # Luis solo mira la afinidad y tiene su CPV: lo que para Ana es nueva, para él es caliente.
    _perfil(luis, org, "SAP", cpvs=["72267100"], weights=_SOLO_AFINIDAD)
    _publicar(
        "P-SAP",
        "Soporte SAP",
        cpv="72267100",
        organo_contratacion="Ayuntamiento de Pruebas",
    )
    emitir_nuevas_para_ti()
    assert _avisados(CALIENTE) == {"P-SAP": [luis]}
    assert _avisados(NUEVA) == {"P-SAP": [ana]}

    event_dispatch.dispatch_pending()
    assert [c.kwargs["to_addr"] for c in al_momento.call_args_list] == ["luis@example.test"]
    (campana,) = get_user_alerts(user_id=ana, organization_id=org)
    assert campana["title"] == "Nueva para ti: Soporte SAP"
    assert campana["body"].startswith("Ayuntamiento de Pruebas · 200.000 € · cierra el ")

    # Una regla de Ana trae la misma: en el correo sale una vez, en la regla.
    regla = create_rule(ana, WatchlistRule(nombre="Mi SAP", keyword="SAP"), organization_id=org)
    _publicar("P-SAP-2", "Migración SAP", primera_extraccion=_hace(minutes=30))
    set_cursor(CURSOR_PERFIL, last_seen_updated=_hace(minutes=45))
    emitir_nuevas_para_ti()
    event_dispatch.dispatch_pending()
    insertar(
        "pending_digests",
        user_key="clave-ana",
        user_id=ana,
        recipient_email="ana@example.test",
        entry_id=regla,
        licitacion_id="P-SAP",
        frequency="daily",
        matched_at="2026-10-26",
    )
    send_pending_digests("daily")
    (correo,) = (
        c.kwargs for c in resumen.call_args_list if c.kwargs["to_addr"] == "ana@example.test"
    )
    assert "2 licitaciones nuevas de hoy" in correo["subject"]
    assert (
        "2 licitaciones nuevas de hoy para ti y para tus reglas de seguimiento." in correo["texto"]
    )
    assert correo["texto"].count("* Soporte SAP") == 1
    assert "== Nueva para ti (1) ==" in correo["texto"]
    assert "/radar?para_ti=1" in correo["texto"]
