"""Escenario de las preguntas al órgano antes de presentar la oferta (CU-48).

Recorrido por la API con sesión real: el pliego y el anuncio se contradicen, el
equipo adopta la duda, anota otra, registra el envío y guarda la respuesta. Ver
``tests/escenarios.py`` y ``docs/casos-de-uso.md``.
"""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from typing import Any

import pytest

from db import connection
from db.database import DocumentoReferencia
from db.repositories.documentos import DocumentoPagina, DocumentosRepository
from db.repositories.pursuits import PursuitRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from services import preguntas_organo
from services.rag.fact_sheet import EXTRACTION_VERSION
from shared.dates import hoy_peninsular
from shared.tender_facts import DeadlineFact, EvidenceRef, TenderFactSheet
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion

pytestmark = pytest.mark.usefixtures("kdf_barato")

EXPEDIENTE = "EXP-PREGUNTAS"
HOY = str(hoy_peninsular())
URL = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl=abc"
PLAZO = "Las ofertas se presentarán hasta el 20 de enero de 2027."
CONSULTAS = "Se podrán formular consultas hasta el 12 de enero de 2027."


def _publicar(licitacion_id: str, filename: str, codigo: str, *paginas: str) -> int:
    repo = DocumentosRepository()
    repo.upsert_meta(
        licitacion_id,
        [
            DocumentoReferencia(
                tipo="legal",
                uri=f"https://ejemplo.test/{codigo}",
                filename=filename,
                source_hash=f"hash-{codigo}",
            )
        ],
        origen="placsp",
    )
    doc_id = next(
        int(d["id"])
        for d in repo.list_by_licitacion(licitacion_id)
        if str(d["filename"]) == filename
    )
    texto = "\n".join(paginas)
    repo.mark_extracted(
        doc_id,
        texto=texto,
        sha256=hashlib.sha256(texto.encode()).hexdigest(),
        pages=[DocumentoPagina(texto=p, ocr=False) for p in paginas],
    )
    return doc_id


def _hito(doc_id: int, nombre: str, texto: str, fecha: date) -> DeadlineFact:
    return DeadlineFact(
        name=nombre,
        description=texto,
        confidence=0.95,
        date_value=fecha,
        evidence=[
            EvidenceRef(
                documento_id=doc_id,
                page_number=1,
                quote=texto,
                start_offset=0,
                end_offset=len(texto),
            )
        ],
    )


def _preparar(sesion: Sesion, organization_id: int | None = None) -> tuple[str, int]:
    """El expediente con su pliego leído, y la oportunidad abierta."""
    sembrar_licitacion(
        EXPEDIENTE, "Soporte de la sede", fecha_limite="2027-01-25T13:00:00+00:00", url=URL
    )
    doc_id = _publicar(EXPEDIENTE, "PCAP.pdf", "pcap", f"{PLAZO}\n{CONSULTAS}")
    ficha = TenderFactSheet(
        critical_deadlines=[
            _hito(doc_id, "Presentación de ofertas", PLAZO, date(2027, 1, 20)),
            _hito(doc_id, "Consultas", CONSULTAS, date(2027, 1, 12)),
        ]
    )
    TenderFactSheetsRepository().upsert(
        licitacion_id=EXPEDIENTE,
        status="extracted",
        extraction_version=EXTRACTION_VERSION,
        model=None,
        facts=ficha.model_dump(mode="json"),
        field_count=2,
        evidence_count=2,
    )
    creada = sesion.post(
        "/pursuits",
        json={
            "licitacion_id": EXPEDIENTE,
            "organization_id": organization_id or sesion.organization_id,
        },
    )
    assert creada.status_code == 201, creada.text
    pursuit_id = int(creada.json()["id"])
    return f"/pursuits/{pursuit_id}/preguntas", doc_id


def _ok(respuesta: Any) -> dict[str, Any]:
    assert respuesta.status_code == 200, respuesta.text
    cuerpo: dict[str, Any] = respuesta.json()
    return cuerpo


def test_cu48_de_la_contradiccion_a_la_respuesta(client, api_db):
    """CU-48: la duda se adopta, se envía fuera, se responde y queda en el historial."""
    ana = abrir_sesion("preguntas@example.com", client)
    ruta, _ = _preparar(ana)

    # Lo que no cuadra, con las dos partes; y hasta cuándo se puede preguntar.
    inicial = _ok(ana.get(ruta))
    assert inicial["preguntas"] == []
    [propuesta] = inicial["propuestas"]
    assert propuesta["codigo"] == "fecha_limite"
    assert [c["fuente"] for c in propuesta["citas"]] == ["PCAP.pdf", "Anuncio"]
    assert inicial["plazo"]["fecha"] == "2027-01-12"
    assert inicial["enlace_oficial"] == URL
    assert inicial["estado_ficha"] == "extraida"
    assert inicial["revision_fallida"] is False

    # Se adopta: deja de proponerse y el texto lo pone el servidor.
    pregunta = _ok(ana.post(ruta, json={"propuesta": propuesta["clave"]}))
    assert (pregunta["estado"], pregunta["texto"]) == ("borrador", propuesta["texto"])
    assert pregunta["citas"] == propuesta["citas"]
    # Un segundo clic no la duplica.
    assert _ok(ana.post(ruta, json={"propuesta": propuesta["clave"]})) == pregunta
    adoptada = _ok(ana.get(ruta))
    assert (adoptada["propuestas"], adoptada["preguntas"]) == ([], [pregunta])

    # Y una duda propia.
    propia = _ok(ana.post(ruta, json={"texto": "  ¿Se puede visitar la sede?  "}))
    assert _ok(ana.get(ruta))["preguntas"] == [pregunta, propia]
    assert (propia["texto"], propia["codigo"]) == ("¿Se puede visitar la sede?", None)

    # La envía la persona: hace falta la fecha, y no puede ser futura.
    una = f"{ruta}/{pregunta['clave']}"
    hoy = hoy_peninsular()
    assert ana.patch(una, json={"estado": "enviada"}).status_code == 422
    futura = {"estado": "enviada", "enviada_el": str(hoy + timedelta(days=1))}
    assert ana.patch(una, json=futura).status_code == 422
    ayer = str(hoy - timedelta(days=1))
    enviada = _ok(ana.patch(una, json={"estado": "enviada", "enviada_el": ayer}))
    assert (enviada["estado"], enviada["enviada_el"]) == ("enviada", ayer)

    # El órgano contesta con un documento nuevo: nadie lo asocia solo.
    nota = _publicar(EXPEDIENTE, "Nota aclaratoria.pdf", "nota", "El plazo acaba el 25 de enero.")
    assert _ok(ana.get(ruta))["preguntas"][0]["documento_id"] is None
    assert ana.patch(una, json={"estado": "respondida"}).status_code == 422
    antes = {
        "estado": "respondida",
        "documento_id": nota,
        "respondida_el": str(hoy - timedelta(days=5)),
    }
    assert ana.patch(una, json=antes).status_code == 422
    respondida = _ok(ana.patch(una, json={**antes, "respondida_el": str(hoy)}))
    assert (respondida["estado"], respondida["documento_id"]) == ("respondida", nota)
    assert respondida["enviada_el"] == ayer

    # Todo queda en la actividad de la oportunidad, con lo que cambió en cada paso.
    detalle = ana.get(ruta.removesuffix("/preguntas")).json()
    pasos = [e["payload"] for e in detalle["events"] if e["event_type"] == "pregunta_organo"]
    assert sorted(str(p["estado"]) for p in pasos) == [
        "borrador",
        "borrador",
        "enviada",
        "respondida",
    ]


def test_descartar_corregir_y_deshacer(client, api_db):
    ana = abrir_sesion("deshacer@example.com", client)
    ruta, _ = _preparar(ana)
    clave = _ok(ana.get(ruta))["propuestas"][0]["clave"]

    descartada = _ok(ana.post(ruta, json={"propuesta": clave, "descartar": True}))
    assert descartada["estado"] == "descartada"
    assert _ok(ana.get(ruta))["propuestas"] == []

    una = f"{ruta}/{clave}"
    assert _ok(ana.patch(una, json={"estado": "borrador"}))["estado"] == "borrador"
    corregida = _ok(ana.patch(una, json={"texto": "¿Qué fecha vale?"}))
    assert corregida["texto"] == "¿Qué fecha vale?"
    assert corregida["citas"]

    hoy = str(hoy_peninsular())
    _ok(
        ana.patch(
            una,
            json={
                "estado": "respondida",
                "enviada_el": hoy,
                "respondida_el": hoy,
                "respuesta": "La del anuncio.",
            },
        )
    )
    # Volver a «enviada» quita la respuesta; volver a borrador, también el envío.
    enviada = _ok(ana.patch(una, json={"estado": "enviada"}))
    assert (enviada["enviada_el"], enviada["respuesta"]) == (hoy, None)
    borrador = _ok(ana.patch(una, json={"estado": "borrador"}))
    assert (borrador["enviada_el"], borrador["respondida_el"]) == (None, None)


@pytest.mark.parametrize(
    ("de_otra", "propio", "queda"),
    [
        # Vuelve a borrador sin haber visto la respuesta que otra acaba de anotar.
        (
            {"estado": "respondida", "respuesta": "Sí.", "respondida_el": HOY},
            {"estado": "borrador"},
            ("borrador", None, None),
        ),
        # Corrige la respuesta sin haber visto que otra la devolvió a borrador.
        (
            {"estado": "borrador"},
            {"estado": "respondida", "respuesta": "Sí.", "respondida_el": HOY},
            ("respondida", "Sí.", HOY),
        ),
    ],
)
def test_dos_cambios_a_la_vez_no_dejan_un_estado_mezclado(
    client, api_db, monkeypatch, de_otra, propio, queda
):
    """El segundo escribe sobre una lectura que el primero ya ha dejado vieja."""
    ana = abrir_sesion("a-la-vez@example.com", client)
    ruta, _ = _preparar(ana)
    clave = _ok(ana.post(ruta, json={"texto": "¿Hay visita?"}))["clave"]
    una = f"{ruta}/{clave}"
    previa = {"estado": "enviada", "enviada_el": HOY}
    if de_otra["estado"] == "borrador":
        previa |= {"estado": "respondida", "respuesta": "No.", "respondida_el": HOY}
    _ok(ana.patch(una, json=previa))

    leer = PursuitRepository.pregunta_events
    viejos: list[Any] = []

    def _guardar(self: PursuitRepository, *args: int) -> Any:
        filas = leer(self, *args)
        viejos.append(filas)
        return filas

    monkeypatch.setattr(PursuitRepository, "pregunta_events", _guardar)
    _ok(ana.patch(una, json=de_otra))
    # La primera lectura del cambio propio es la de antes del cambio ajeno.
    pendientes = [viejos[0]]
    monkeypatch.setattr(
        PursuitRepository,
        "pregunta_events",
        lambda self, *args: pendientes.pop() if pendientes else leer(self, *args),
    )
    _ok(ana.patch(una, json=propio))
    [pregunta] = _ok(ana.get(ruta))["preguntas"]
    assert (pregunta["estado"], pregunta["respuesta"], pregunta["respondida_el"]) == queda


def test_revisar_el_pliego_no_retiene_la_conexion_ni_estorba_a_un_cambio(
    client, api_db, monkeypatch
):
    ana = abrir_sesion("sin-retener@example.com", client)
    ruta, _ = _preparar(ana)
    detectar = preguntas_organo.detectar_dudas
    agrupadas: list[bool] = []

    def _detectar(material: Any) -> Any:
        agrupadas.append(connection._lectura_agrupada.get() is not None)
        return detectar(material)

    monkeypatch.setattr(preguntas_organo, "detectar_dudas", _detectar)
    [propuesta] = _ok(ana.get(ruta))["propuestas"]
    clave = _ok(ana.post(ruta, json={"propuesta": propuesta["clave"]}))["clave"]
    assert agrupadas == [False, False]

    # Anotar una duda propia o cambiar una pregunta no necesita el pliego.
    def _no(*_: object) -> None:
        raise AssertionError("ha leído el pliego")

    monkeypatch.setattr(preguntas_organo, "leer_material", _no)
    _ok(ana.post(ruta, json={"texto": "¿Hay visita?"}))
    _ok(ana.patch(f"{ruta}/{clave}", json={"estado": "enviada", "enviada_el": HOY}))
    assert agrupadas == [False, False]


def test_entradas_que_no_valen(client, api_db):
    ana = abrir_sesion("invalidas@example.com", client)
    ruta, _ = _preparar(ana)
    sembrar_licitacion("EXP-AJENO", "Otro expediente")
    ajeno = _publicar("EXP-AJENO", "Otro.pdf", "otro", "Otro pliego.")
    clave = _ok(ana.post(ruta, json={"texto": "¿Hay visita?"}))["clave"]

    for cuerpo in (
        {},
        {"texto": "   "},
        {"texto": "a", "propuesta": "p:x"},
        {"texto": "a", "descartar": True},
        {"propuesta": "p:fecha_limite:inventada"},
    ):
        assert ana.post(ruta, json=cuerpo).status_code == 422, cuerpo
    for cambio in (
        {},
        {"texto": None},
        {"estado": None},
        # Una respuesta sin decir que está respondida dejaría un borrador contestado.
        {"respuesta": "Sí."},
        {"estado": "respondida", "respondida_el": HOY, "documento_id": ajeno},
    ):
        assert ana.patch(f"{ruta}/{clave}", json=cambio).status_code == 422, cambio
    assert ana.patch(f"{ruta}/m:nadie", json={"texto": "x"}).status_code == 404
    assert ana.get("/pursuits/999999/preguntas").status_code == 404
    assert len(_ok(ana.get(ruta))["preguntas"]) == 1


def test_otra_organizacion_no_ve_ni_escribe_y_lectura_no_escribe(client, api_db):
    ana = abrir_sesion("duena-preguntas@example.com", client)
    oid = int(ana.post("/organizations", json={"name": "Integradora Preguntas"}).json()["id"])
    ruta, _ = _preparar(ana, oid)
    con_org = f"{ruta}?organization_id={oid}"
    clave = _ok(ana.post(con_org, json={"texto": "¿Hay visita?"}))["clave"]
    una = f"{ruta}/{clave}"

    otra = abrir_sesion("rival-preguntas@example.com")
    assert otra.get(ruta).status_code == 404
    assert otra.post(ruta, json={"texto": "x"}).status_code == 404
    assert otra.patch(una, json={"texto": "x"}).status_code == 404
    assert otra.get(con_org).status_code == 403
    assert otra.post(con_org, json={"texto": "x"}).status_code == 403

    lectora = abrir_sesion("lectora-preguntas@example.com")
    alta = ana.post(
        f"/organizations/{oid}/members", json={"email": lectora.email, "role": "viewer"}
    )
    assert alta.status_code == 201, alta.text
    assert len(_ok(lectora.get(con_org))["preguntas"]) == 1
    assert lectora.post(con_org, json={"texto": "x"}).status_code == 403
    cambio = lectora.patch(f"{una}?organization_id={oid}", json={"texto": "x"})
    assert cambio.status_code == 403
    assert _ok(ana.get(con_org))["preguntas"][0]["texto"] == "¿Hay visita?"


def test_si_la_revision_falla_lo_anotado_sigue(client, api_db, monkeypatch):
    ana = abrir_sesion("revision@example.com", client)
    ruta, _ = _preparar(ana)
    clave = _ok(ana.get(ruta))["propuestas"][0]["clave"]
    _ok(ana.post(ruta, json={"texto": "¿Hay visita?"}))

    def _falla(*_: object) -> None:
        raise RuntimeError("sin lectura")

    monkeypatch.setattr("services.preguntas_organo.leer_material", _falla)
    estado = _ok(ana.get(ruta))
    assert estado["revision_fallida"] is True
    assert estado["propuestas"] == []
    assert len(estado["preguntas"]) == 1
    fallo = ana.post(ruta, json={"propuesta": clave})
    assert fallo.status_code == 422
    assert "No se ha podido revisar" in fallo.text
