"""CU-42 — los plazos del pliego, en la agenda, en la campana y en el calendario.

El recorrido va por la API con sesión real (``tests/escenarios.py``). Lo único
sembrado es lo que trae la ingesta: el expediente, sus documentos y la ficha.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from db.database import connect
from db.repositories.pursuits import PursuitRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from services.deadline_reminders import check_hitos_del_pliego
from shared.dates import hoy_peninsular
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion

pytestmark = pytest.mark.usefixtures("kdf_barato")


def _documento(licitacion_id: str, *, retirado: bool = False) -> int:
    with connect() as c:
        fila = c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri, filename, retirado_at) "
            "VALUES (%s, 'legal', %s, 'PCAP.pdf', CASE WHEN %s THEN now() END) RETURNING id",
            (licitacion_id, f"https://placsp.example/{licitacion_id}/{retirado}.pdf", retirado),
        ).fetchone()
    return int(fila[0])


def _hecho(documento: int, name: str, texto: str, fecha: date | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "description": texto,
        "confidence": 0.9,
        "date_value": fecha.isoformat() if fecha else None,
        "evidence": [{"documento_id": documento, "page_number": 12, "quote": texto}],
    }


def _ficha(licitacion_id: str, hechos: list[dict[str, Any]]) -> None:
    TenderFactSheetsRepository().upsert(
        licitacion_id=licitacion_id,
        status="extracted",
        extraction_version="test",
        model="test",
        facts={"critical_deadlines": hechos},
        field_count=len(hechos),
        evidence_count=len(hechos),
    )


def _abrir(sesion: Sesion, licitacion_id: str) -> int:
    creada = sesion.post(
        "/pursuits",
        json={"licitacion_id": licitacion_id, "organization_id": sesion.organization_id},
    )
    assert creada.status_code == 201, creada.text
    return int(creada.json()["id"])


def _hitos(sesion: Sesion) -> dict[str, dict[str, Any]]:
    """Las filas ``hito`` de la agenda, por su rótulo."""
    agenda = sesion.get("/pursuits/agenda", params={"organization_id": sesion.organization_id})
    assert agenda.status_code == 200, agenda.text
    return {i["hito"]["nombre"]: i for i in agenda.json()["items"] if i["kind"] == "hito"}


def _avisos() -> list[str]:
    with connect() as c:
        filas = c.execute(
            "SELECT payload_json::jsonb ->> 'aviso' FROM domain_events "
            "WHERE event_type = 'plazo.recordatorio' ORDER BY id"
        ).fetchall()
    return [str(f[0]) for f in filas]


def test_cu42_los_plazos_del_pliego_llegan_a_la_agenda_al_aviso_y_al_calendario(client, api_db):
    """CU-42 — leído, calculado y sin fecha se distinguen; solo avisa lo que tiene fecha."""
    hoy = hoy_peninsular()
    limite = hoy + timedelta(days=12)
    visita = hoy + timedelta(days=1)
    sembrar_licitacion(
        "EXP-PLAZOS",
        "Soporte SAP",
        fecha_limite=f"{limite.isoformat()}T10:00:00+00:00",
        fecha_publicacion=(hoy - timedelta(days=5)).isoformat(),
    )
    doc = _documento("EXP-PLAZOS")
    retirado = _documento("EXP-PLAZOS", retirado=True)
    _ficha(
        "EXP-PLAZOS",
        [
            _hecho(doc, "Visita a las instalaciones", f"Visita el {visita:%d/%m/%Y}", visita),
            _hecho(
                doc,
                "Consultas",
                "Hasta 6 días naturales antes de la fecha límite de presentación de ofertas",
            ),
            _hecho(doc, "Entrega de muestras", "En el lugar que indique el responsable"),
            _hecho(doc, "Garantía definitiva", "10 días hábiles desde el requerimiento"),
            _hecho(doc, "Presentación de ofertas", f"Hasta el {limite:%d/%m/%Y}", limite),
            _hecho(retirado, "Reunión informativa", f"El {visita:%d/%m/%Y}", visita),
        ],
    )
    sesion = abrir_sesion("plazos@example.com", client)
    pursuit_id = _abrir(sesion, "EXP-PLAZOS")

    # La agenda enseña los tres que piden algo hoy. Ni la garantía (no hay
    # oferta), ni la presentación (ya es la fecha de la oportunidad), ni lo que
    # solo está en un documento que el órgano retiró.
    hitos = _hitos(sesion)
    assert set(hitos) == {"Visita", "Fin de consultas", "Muestras o demostración"}

    leido = hitos["Visita"]
    assert (leido["due_date"], leido["banda"], leido["due_kind"]) == (
        visita.isoformat(),
        "semana",
        "hito_pliego",
    )
    assert leido["hito"]["origen_fecha"] == "leida"
    assert leido["hito"]["cita"]["page_number"] == 12
    assert leido["hito"]["expediente_pliego"] == "EXP-PLAZOS"

    calculado = hitos["Fin de consultas"]
    assert calculado["due_date"] == (limite - timedelta(days=6)).isoformat()
    assert calculado["hito"]["origen_fecha"] == "calculada"
    assert "6 días naturales antes del fin del plazo" in calculado["hito"]["explicacion"]

    # Sin fecha: el texto del pliego, en el tramo de su oportunidad.
    sin_fecha = hitos["Muestras o demostración"]
    assert (sin_fecha["due_date"], sin_fecha["urgencia"], sin_fecha["banda"]) == (
        None,
        "sin_fecha",
        "mes",
    )
    assert sin_fecha["hito"]["texto"] == "En el lugar que indique el responsable"

    # Recordatorio: a la persona que lleva la oportunidad, una vez por plazo.
    assert check_hitos_del_pliego() == 2
    assert _avisos() == [
        f"hito_visita-{visita.isoformat()}_1",
        f"hito_consultas-{calculado['due_date']}_7",
    ]
    assert check_hitos_del_pliego() == 0

    # Calendario suscrito: los dos con fecha; el calculado lo dice en el título.
    enlace = sesion.get("/exports/calendario/enlace").json()
    ics = client.get(enlace["path"]).text.replace("\r\n ", "")
    assert "SUMMARY:Visita: Soporte SAP" in ics
    assert "SUMMARY:Fin de consultas (fecha calculada): Soporte SAP" in ics
    assert "Muestras" not in ics

    # Otra organización con la misma ficha a mano no ve nada: no es su oportunidad.
    ajena = abrir_sesion("ajena-plazos@example.com")
    assert _hitos(ajena) == {}
    ics_ajeno = ajena.client.get(ajena.get("/exports/calendario/enlace").json()["path"]).text
    assert "Visita" not in ics_ajeno

    # Con la oferta presentada cambian los que importan: lo de antes ya no pide
    # nada y aparece la garantía, sin fecha porque el requerimiento no consta.
    for cambios in (
        {"decision": "go", "decision_reason": "Encaja", "status": "preparing"},
        {"status": "submitted", "offer_price_eur": 200_000},
    ):
        movida = sesion.patch(f"/pursuits/{pursuit_id}", json=cambios)
        assert movida.status_code == 200, movida.text
    presentada = _hitos(sesion)
    assert set(presentada) == {"Garantía definitiva"}
    garantia = presentada["Garantía definitiva"]
    assert (garantia["due_date"], garantia["banda"]) == (None, "en_resolucion")
    assert garantia["hito"]["texto"] == "10 días hábiles desde el requerimiento"

    # Y perdida, ninguno.
    perdida = sesion.patch(
        f"/pursuits/{pursuit_id}", json={"status": "lost", "outcome_reason_code": "precio"}
    )
    assert perdida.status_code == 200, perdida.text
    assert _hitos(sesion) == {}


def test_cu42_ganada_la_garantia_se_cuenta_desde_la_adjudicacion(client, api_db):
    """CU-42 — recién ganado, lo del adjudicatario sigue en la agenda aunque la oferta se cerró."""
    hoy = hoy_peninsular()
    sembrar_licitacion(
        "EXP-GANADO", "Migración", fecha_limite=(hoy - timedelta(days=60)).isoformat()
    )
    _ficha(
        "EXP-GANADO",
        [
            _hecho(
                _documento("EXP-GANADO"),
                "Garantía definitiva",
                "15 días naturales desde la adjudicación",
            )
        ],
    )
    adjudicada = hoy - timedelta(days=3)
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones "
            "(licitacion_id, nombre, fecha_adjudicacion, fecha_extraccion) VALUES (%s, %s, %s, %s)",
            ("EXP-GANADO", "NOSOTROS SL", adjudicada.isoformat(), hoy.isoformat()),
        )
    sesion = abrir_sesion("ganada-plazos@example.com", client)
    pursuit_id = _abrir(sesion, "EXP-GANADO")
    for cambios in (
        {"decision": "go", "decision_reason": "Encaja", "status": "preparing"},
        {"status": "submitted", "offer_price_eur": 200_000},
        {"status": "won", "awarded_amount_eur": 200_000},
    ):
        movida = sesion.patch(f"/pursuits/{pursuit_id}", json=cambios)
        assert movida.status_code == 200, movida.text

    [garantia] = _hitos(sesion).values()
    assert garantia["due_date"] == (adjudicada + timedelta(days=15)).isoformat()
    assert garantia["hito"]["origen_fecha"] == "calculada"

    # Un contrato ganado hace meses ya no reclama la garantía.
    with connect() as c:
        c.execute(
            "UPDATE pursuits SET closed_at = %s WHERE id = %s",
            ((hoy - timedelta(days=90)).isoformat(), pursuit_id),
        )
    assert _hitos(sesion) == {}


def test_cu42_no_se_cuenta_desde_una_publicacion_que_no_es_la_del_anuncio(client, api_db):
    """CU-42 — ``fecha_publicacion`` solo ancla si es la del anuncio de licitación.

    Con un anuncio previo es la de meses antes, y sin la lista de anuncios puede
    ser la de la última actualización: el plazo saldría mal en los dos casos.
    """
    hoy = hoy_peninsular()
    publicada = hoy - timedelta(days=2)
    sesion = abrir_sesion("anuncio-previo@example.com", client)
    casos = {
        "EXP-CON-ANUNCIO": "DOC_CD,DOC_CN",
        "EXP-CON-PREVIO": "DOC_CN,DOC_PIN_RTL",
        "EXP-SIN-ANUNCIOS": None,
    }
    esperada = (publicada + timedelta(days=10)).isoformat()
    for exp, tipos in casos.items():
        sembrar_licitacion(
            exp,
            exp,
            fecha_limite=(hoy + timedelta(days=30)).isoformat(),
            fecha_publicacion=publicada.isoformat(),
            tipos_anuncio=tipos,
        )
        texto = "10 días naturales desde la publicación del anuncio"
        _ficha(exp, [_hecho(_documento(exp), "Consultas", texto)])
    pursuits = {exp: _abrir(sesion, exp) for exp in casos}

    agenda = sesion.get("/pursuits/agenda", params={"organization_id": sesion.organization_id})
    en_agenda = {
        i["licitacion_id"]: i["due_date"] for i in agenda.json()["items"] if i["kind"] == "hito"
    }
    assert en_agenda == {
        "EXP-CON-ANUNCIO": esperada,
        "EXP-CON-PREVIO": None,
        "EXP-SIN-ANUNCIOS": None,
    }

    # El panel de preguntas dice lo mismo que la agenda.
    en_el_panel = {
        exp: sesion.get(f"/pursuits/{pursuit_id}/preguntas").json()["plazo"]["fecha"]
        for exp, pursuit_id in pursuits.items()
    }
    assert en_el_panel == en_agenda


def test_cu42_avisos_y_calendario_recorren_todas_las_oportunidades(client, api_db, monkeypatch):
    """CU-42 — las oportunidades más antiguas también avisan, por muchas que haya detrás."""
    monkeypatch.setitem(PursuitRepository.hito_rows.__kwdefaults__, "limit", 1)
    visita = hoy_peninsular() + timedelta(days=1)
    sesion = abrir_sesion("muchas@example.com", client)
    for exp in ("EXP-1", "EXP-2", "EXP-3"):
        sembrar_licitacion(exp, exp, fecha_limite=(visita + timedelta(days=20)).isoformat())
        _ficha(exp, [_hecho(_documento(exp), "Visita", f"El {visita:%d/%m/%Y}", visita)])
        _abrir(sesion, exp)

    assert check_hitos_del_pliego() == 3
    enlace = sesion.get("/exports/calendario/enlace").json()
    ics = client.get(enlace["path"]).text.replace("\r\n ", "")
    assert [f"SUMMARY:Visita: EXP-{n}" in ics for n in (1, 2, 3)] == [True, True, True]


def test_cu42_la_republicacion_lee_el_pliego_del_expediente_original(client, api_db):
    """CU-42 — un anuncio TED sin pliegos propios usa los del original, y la cita lo dice."""
    hoy = hoy_peninsular()
    visita = hoy + timedelta(days=5)
    limite = (hoy + timedelta(days=20)).isoformat()
    sembrar_licitacion("EXP-ORIGINAL", "Soporte", fecha_limite=limite)
    sembrar_licitacion("TED-COPIA", "Soporte", fuente="ted", fecha_limite=limite)
    doc = _documento("EXP-ORIGINAL")
    # Una ficha vieja con un plazo que ya no valida no tumba los demás.
    _ficha(
        "EXP-ORIGINAL",
        [_hecho(doc, "Visita", f"El {visita:%d/%m/%Y}", visita), {"name": "roto"}],
    )
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, clave_match, confianza, status) "
            "VALUES ('TED-COPIA', 'EXP-ORIGINAL', 'expediente', 1.0, 'confirmed')"
        )
    sesion = abrir_sesion("ted-plazos@example.com", client)
    _abrir(sesion, "TED-COPIA")

    [fila] = _hitos(sesion).values()
    assert fila["licitacion_id"] == "TED-COPIA"
    assert fila["hito"]["expediente_pliego"] == "EXP-ORIGINAL"
