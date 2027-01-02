"""Los plazos que da la ley al cerrar: recurrir lo perdido y el preaviso de prórroga de lo ganado."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from db.database import connect
from scraper._document_extractors import _extract_docx_paginas
from services.condiciones_oficiales import sumar_dias_habiles
from services.deadline_reminders import check_hitos_del_pliego
from services.renovaciones_prorroga import sumar_meses
from shared.dates import hoy_peninsular
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    declarar_nif,
    exigir,
    hecho,
    mover,
    presentar,
    sembrar_adjudicacion,
    sembrar_documento,
    sembrar_ficha,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")

_PROPIO, _RIVAL = "B12345674", "A58818501"


@pytest.fixture
def sesion(client, api_db) -> Sesion:
    return abrir_sesion("plazos-legales@example.com", client)


def _plazos_legales(sesion: Sesion) -> dict[str, dict[str, Any]]:
    items = exigir(sesion.get("/pursuits/agenda"))["items"]
    return {i["hito"]["nombre"]: i for i in items if i["due_kind"] == "plazo_legal"}


def _avisos() -> list[dict[str, Any]]:
    with connect() as c:
        filas = c.execute(
            "SELECT payload_json::jsonb FROM domain_events "
            "WHERE event_type = 'plazo.recordatorio' ORDER BY id"
        ).fetchall()
    return [f[0] for f in filas]


def _calendario(sesion: Sesion) -> str:
    enlace = sesion.get("/exports/calendario/enlace").json()
    return str(sesion.client.get(enlace["path"]).text.replace("\r\n ", ""))


def _notificada_para_que_venza_pronto(hoy: date) -> date:
    """Una notificación cuyos 15 días hábiles acaban dentro de la semana que viene."""
    dia = hoy - timedelta(days=1)
    while (sumar_dias_habiles(dia, 15) - hoy).days > 7:
        dia -= timedelta(days=1)
    return dia


def test_cu57_al_perder_dice_que_recurso_cabe_hasta_cuando_y_pide_el_expediente(sesion):
    """CU-57 — de la estimación a la fecha de la notificación, el escrito y «no vamos a recurrir»."""
    hoy = hoy_peninsular()
    adjudicada = hoy - timedelta(days=3)
    sembrar_licitacion(
        "EXP-PERDIDO",
        "Soporte SAP",
        estado="ADJ",
        tipo_contrato="2",
        valor_estimado=250_000.0,
        nuts_code="ES300",
        tramitacion="1",
        fecha_limite=(hoy - timedelta(days=60)).isoformat(),
    )
    declarar_nif(sesion, _PROPIO, razon_social="Consultora Zeta, S. L.")
    pid = abrir_oportunidad(sesion, "EXP-PERDIDO")["id"]
    presentar(sesion, pid, offer_price_eur=200_000)
    assert exigir(sesion.get(f"/pursuits/{pid}"))["recurso_adjudicacion"] is None
    assert _plazos_legales(sesion) == {}

    # Sale adjudicado a otra: antes de cerrarla ya dice qué cabe, desde lo publicado.
    sembrar_adjudicacion(
        "EXP-PERDIDO", "RIVAL SA", nif=_RIVAL, fecha_adjudicacion=adjudicada.isoformat()
    )
    estimado = exigir(sesion.get(f"/pursuits/{pid}"))["recurso_adjudicacion"]
    assert (estimado["clase"], estimado["estimado"]) == ("especial", True)
    assert estimado["vence"] == sumar_dias_habiles(adjudicada, 15).isoformat()
    [fila] = _plazos_legales(sesion).values()
    assert (fila["due_date"], fila["status"]) == (estimado["vence"], "submitted")
    assert "Es una estimación" in fila["hito"]["explicacion"]

    # Cerrada como perdida, la empresa pone cuándo se lo notificaron.
    perdida = mover(sesion, pid, status="lost", outcome_reason_code="precio")
    manana = (hoy + timedelta(days=1)).isoformat()
    mover(sesion, pid, 422, recurso={"notificada_el": manana})
    notificada = _notificada_para_que_venza_pronto(hoy)
    cierta = mover(sesion, pid, recurso={"notificada_el": notificada.isoformat()})
    recurso = cierta["recurso_adjudicacion"]
    vence = sumar_dias_habiles(notificada, 15)
    assert (recurso["estimado"], recurso["vence"]) == (False, vence.isoformat())
    assert cierta["version"] == perdida["version"]

    # La agenda, el recordatorio y el calendario dicen el mismo día.
    [fila] = _plazos_legales(sesion).values()
    assert (fila["due_date"], fila["hito"]["tipo"]) == (vence.isoformat(), "recurso")
    assert check_hitos_del_pliego() == 1
    [aviso] = _avisos()
    assert aviso["vence"] == vence.isoformat()
    assert aviso["detalle"].count("Recurso especial en materia de contratación") == 1
    ics = _calendario(sesion)
    assert "SUMMARY:Fin del plazo para recurrir (fecha calculada): Soporte SAP" in ics
    assert "Plazo legal: Recurso especial" in ics

    # El escrito sale con lo que ya se sabe; solo queda lo que nadie puede poner por ti.
    escrito = f"/pursuits/{pid}/kit/documentos/acceso_expediente"
    vista = exigir(sesion.get(escrito))
    assert (vista["modelos_pliego"], vista["modelos_sin_comprobar"]) == ([], False)
    campos = {h["campo"] for h in vista["faltan"]}
    assert not campos & {"órgano de contratación", "fecha de la notificación de la adjudicación"}
    descarga = sesion.get(f"{escrito}.docx")
    assert descarga.status_code == 200, descarga.text
    texto = "\n".join(_extract_docx_paginas(descarga.content))
    for dato in (
        "Ayuntamiento de Pruebas",
        "Consultora Zeta, S. L.",
        _PROPIO,
        "EXP-PERDIDO",
        "artículo 52 de la Ley 9/2017",
        "cinco días hábiles",
    ):
        assert dato in texto

    # «No vamos a recurrir» lo quita de la agenda y del calendario; la ficha lo recuerda.
    descartado = {"notificada_el": notificada.isoformat(), "descartado": True}
    ficha = mover(sesion, pid, recurso=descartado)["recurso_adjudicacion"]
    assert (ficha["descartado"], ficha["vence"]) == (True, vence.isoformat())
    assert _plazos_legales(sesion) == {}
    assert "recurrir" not in _calendario(sesion)
    mover(sesion, pid, recurso={"notificada_el": notificada.isoformat()})
    assert len(_plazos_legales(sesion)) == 1

    # Otra organización ni lo ve ni lo cambia.
    ajena = abrir_sesion("ajena-recurso@example.com")
    assert _plazos_legales(ajena) == {}
    ajeno = ajena.patch(f"/pursuits/{pid}", json={"recurso": {"descartado": True}})
    assert ajeno.status_code in (403, 404)


@pytest.mark.parametrize(
    ("campos", "dias"),
    [({"fondos_codigos": "EU,PRTR"}, 10), ({"fondos_codigos": "EU,PRTR", "fuente": "ted"}, None)],
    ids=["fondos-europeos", "ted"],
)
def test_cu57_la_estimacion_nunca_se_pasa_de_tarde(sesion, campos, dias):
    """CU-57 — cuenta la primera adjudicación publicada, 10 días con fondos europeos y TED no vale."""
    hoy = hoy_peninsular()
    sembrar_licitacion(
        "EXP-UE", "Soporte SAP", estado="ADJ", tipo_contrato="2", valor_estimado=250_000.0, **campos
    )
    declarar_nif(sesion, _PROPIO)
    pid = abrir_oportunidad(sesion, "EXP-UE")["id"]
    presentar(sesion, pid, offer_price_eur=200_000)
    primera, ultima = hoy - timedelta(days=5), hoy - timedelta(days=1)
    for dia in (ultima, primera):
        sembrar_adjudicacion("EXP-UE", "RIVAL SA", nif=_RIVAL, fecha_adjudicacion=dia.isoformat())

    ficha = exigir(sesion.get(f"/pursuits/{pid}"))
    recurso = ficha["recurso_adjudicacion"]
    # La fecha que enseña la ficha sigue siendo la última.
    assert ficha["adjudicacion"]["fecha_adjudicacion"] == ultima.isoformat()
    assert recurso["plazo"] == "10 días naturales"
    if dias is None:
        assert (recurso["vence"], recurso["estimado"]) == (None, False)
        assert _plazos_legales(sesion) == {}
        return
    vence = (primera + timedelta(days=dias)).isoformat()
    assert (recurso["desde"], recurso["vence"]) == (primera.isoformat(), vence)
    [fila] = _plazos_legales(sesion).values()
    assert fila["due_date"] == vence


def test_cu57_sin_adjudicacion_publicada_dice_el_recurso_y_no_inventa_la_fecha(sesion):
    """CU-57 — por debajo del umbral quedan los ordinarios; sin fechas, no hay plazo que recordar."""
    sembrar_licitacion(
        "EXP-PEQUENO", "Licencias", tipo_contrato="1", valor_estimado=40_000.0, nuts_code="ES300"
    )
    pid = abrir_oportunidad(sesion, "EXP-PEQUENO")["id"]
    presentar(sesion, pid, offer_price_eur=30_000)
    recurso = mover(sesion, pid, status="lost", outcome_reason_code="precio")[
        "recurso_adjudicacion"
    ]
    assert (recurso["clase"], recurso["plazo"]) == ("ordinario", "un mes")
    assert (recurso["vence"], recurso["estimado"]) == (None, False)
    assert _plazos_legales(sesion) == {}

    # Si nadie ganó a la empresa, no hay nada que recurrir.
    sembrar_licitacion("EXP-DESIERTO", "Licencias", tipo_contrato="1", valor_estimado=40_000.0)
    otro = abrir_oportunidad(sesion, "EXP-DESIERTO")["id"]
    presentar(sesion, otro, offer_price_eur=30_000)
    cerrado = mover(sesion, otro, status="lost", outcome_reason_code="desierto_o_anulado")
    assert cerrado["recurso_adjudicacion"] is None


def test_cu58_el_contrato_ganado_dice_hasta_cuando_pueden_avisarte_de_la_prorroga(sesion):
    """CU-58 — la fecha sale en el contrato, en la agenda, en el aviso y en el calendario."""
    hoy = hoy_peninsular()
    for exp in ("EXP-PRORROGA", "EXP-SIN-PRORROGA"):
        sembrar_licitacion(exp, f"Contrato {exp}", ccaa="Galicia")
        pid = abrir_oportunidad(sesion, exp)["id"]
        presentar(sesion, pid, offer_price_eur=200_000)
        mover(sesion, pid, status="won", awarded_amount_eur=200_000)
    clausula = "Prórroga de 12 meses, con un preaviso mínimo de 3 meses"
    documento = sembrar_documento("EXP-PRORROGA")
    sembrar_ficha("EXP-PRORROGA", extensions=[hecho(documento, clausula, 9)])

    def contratos() -> dict[str, dict[str, Any]]:
        return {c["licitacion_id"]: c for c in exigir(sesion.get("/pursuits/cartera"))}

    # Sin fecha de fin no hay desde dónde contar: no se enseña ninguna.
    assert all(c["preaviso_prorroga"] is None for c in contratos().values())
    assert _plazos_legales(sesion) == {}

    fin = sumar_meses((hoy + timedelta(days=5)).isoformat(), 3)
    for contrato in contratos().values():
        exigir(sesion.patch(f"/pursuits/cartera/{contrato['id']}", json={"fecha_fin": fin}))
    vistos = contratos()
    assert vistos["EXP-SIN-PRORROGA"]["preaviso_prorroga"] is None
    preaviso = vistos["EXP-PRORROGA"]["preaviso_prorroga"]
    limite = sumar_meses(fin, -3)
    assert (preaviso["fecha_limite"], preaviso["pasado"]) == (limite, False)
    assert (preaviso["origen"], preaviso["meses_prorroga"]) == ("pliego", 12)
    assert preaviso["cita"]["page_number"] == 9
    assert "no te obliga" in preaviso["explicacion"]

    [fila] = _plazos_legales(sesion).values()
    assert (fila["licitacion_id"], fila["due_date"]) == ("EXP-PRORROGA", limite)
    assert fila["hito"]["tipo"] == "preaviso_prorroga"
    assert fila["hito"]["expediente_pliego"] == "EXP-PRORROGA"
    assert check_hitos_del_pliego() == 1
    [aviso] = _avisos()
    assert (aviso["vence"], aviso["licitacion_id"]) == (limite, "EXP-PRORROGA")
    assert "SUMMARY:Fin del preaviso de prórroga (fecha calculada)" in _calendario(sesion)

    # Pasada la fecha, el contrato dice qué significa y la agenda deja de recordarlo.
    contrato = vistos["EXP-PRORROGA"]
    pronto = (hoy + timedelta(days=20)).isoformat()
    exigir(sesion.patch(f"/pursuits/cartera/{contrato['id']}", json={"fecha_fin": pronto}))
    pasado = contratos()["EXP-PRORROGA"]["preaviso_prorroga"]
    assert pasado["pasado"] is True
    assert "El plazo para avisarte acabó" in pasado["explicacion"]
    assert _plazos_legales(sesion) == {}
