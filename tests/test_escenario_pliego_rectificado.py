"""Escenario del pliego que cambia mientras se prepara la oferta (CU-47).

Recorrido por la API con sesión real y las versiones del pliego escritas por el
mismo camino que la ingesta. Ver ``tests/escenarios.py`` y
``docs/casos-de-uso.md``.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from db.database import DocumentoReferencia, connect
from db.repositories.documentos import DocumentoPagina, DocumentosRepository
from tests.escenarios import abrir_sesion, sembrar_licitacion

pytestmark = pytest.mark.usefixtures("kdf_barato")

EXPEDIENTE = "placsp:EXP-RECTIFICADO"
SERVLET = "https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet?doc="

PORTADA = "PLIEGO DE CLÁUSULAS ADMINISTRATIVAS PARTICULARES\nServicio de soporte de la sede."
PLAZO = (
    "3. Plazo de presentación. Las proposiciones se presentarán en el plazo de {} días naturales"
    " desde la publicación del anuncio."
)
PENALIDADES = (
    "7. Penalidades. El incumplimiento del tiempo de respuesta se penalizará con 200 euros por"
    " cada hora de retraso."
)


def _ref(tipo: str, codigo: str, filename: str) -> DocumentoReferencia:
    return DocumentoReferencia(
        tipo=tipo, uri=f"{SERVLET}{codigo}", filename=filename, source_hash=f"hash-{codigo}"
    )


def _publicar(refs: list[DocumentoReferencia]) -> dict[str, int]:
    """Una pasada de la ingesta: lo que ya no está en la lista queda retirado."""
    repo = DocumentosRepository()
    repo.upsert_meta(EXPEDIENTE, refs, origen="placsp", lista_completa=True)
    return {str(d["filename"]): d["id"] for d in repo.list_by_licitacion(EXPEDIENTE)}


def _leer(documento_id: int, *paginas: str, ocr: bool = False) -> None:
    texto = "\n".join(paginas)
    DocumentosRepository().mark_extracted(
        documento_id,
        texto=texto,
        sha256=hashlib.sha256(texto.encode()).hexdigest(),
        pages=[DocumentoPagina(texto=p, ocr=ocr) for p in paginas],
    )


def _envejecer(dias: int) -> None:
    """Los documentos que hay ahora mismo llegaron hace ``dias``."""
    with connect() as conn:
        conn.execute(
            "UPDATE documentos SET created_at_ts = now() - make_interval(days => %s), "
            "created_at = (now() - make_interval(days => %s))::text WHERE licitacion_id = %s",
            (dias, dias, EXPEDIENTE),
        )


def test_cu22_preguntar_con_un_pliego_sin_trocear_y_otro_retirado(client, api_db, monkeypatch):
    """CU-22: el asistente cita la página vigente y declara también lo pendiente."""
    sembrar_licitacion(EXPEDIENTE, "Soporte de la sede")
    sesion = abrir_sesion("consulta@example.com", client)
    anterior = _publicar([_ref("legal", "a1", "PCAP.pdf")])["PCAP.pdf"]
    _leer(anterior, "Penalidades de 300 euros")
    repo = DocumentosRepository()
    repo.replace_chunks(anterior, ["Penalidades de 300 euros"], paginas=[1])
    ids = _publicar([_ref("legal", "a2", "Nuevo.pdf"), _ref("technical", "t1", "PPT.pdf")])
    nuevo = ids["Nuevo.pdf"]
    _leer(nuevo, PORTADA, PENALIDADES)
    monkeypatch.setattr("services.embeddings.embeddings_available", lambda: False)
    monkeypatch.setattr(
        "llm.client.stream_llm_response",
        lambda **kwargs: iter(["200 euros ", f"[doc:{nuevo} p.2]."]),
    )
    resp = sesion.post(
        "/ask", json={"id_externo": EXPEDIENTE, "question": "¿Qué penalidades hay?", "force": True}
    )
    assert resp.status_code == 200, resp.text
    eventos = [
        json.loads(linea[6:]) for linea in resp.text.splitlines() if linea.startswith("data: {")
    ]
    cobertura = eventos[0]["ask_meta"]["cobertura"]
    assert {d["filename"]: d["incluidos"] for d in cobertura} == {"Nuevo.pdf": 1, "PPT.pdf": 0}
    [cita] = eventos[-1]["sources"]
    assert (cita["documento_id"], cita["page_number"]) == (nuevo, 2)
    assert "200 euros" in cita["cita"]
    assert "300 euros" not in resp.text


def test_cu47_que_cambio_cuando_rectifican_el_pliego(client, api_db):
    """CU-47: la rectificación llega y se ve qué cambió, dónde y qué hay de nuevo."""
    sembrar_licitacion(
        EXPEDIENTE, "Soporte de la sede", fecha_limite="2027-01-25T13:00:00+00:00", importe=90_000.0
    )
    sesion = abrir_sesion("rectificado@example.com", client)
    ruta = f"/licitaciones/{EXPEDIENTE}/cambios-pliego"

    # Recién publicado: no hay nada que comparar y se dice así.
    ids = _publicar([_ref("legal", "a1", "PCAP.pdf"), _ref("technical", "t1", "PPT.pdf")])
    pcap = ids["PCAP.pdf"]
    _leer(pcap, PORTADA, PLAZO.format(15), PENALIDADES)
    _envejecer(10)
    inicial = sesion.get(ruta)
    assert inicial.status_code == 200, inicial.text
    assert inicial.json() == {
        "id_externo": EXPEDIENTE,
        "con_documentos": True,
        "comparaciones": [],
        "sin_sustituto": [],
        "documentos_nuevos": [],
        "cambios_anuncio": [],
        "acciones": [],
    }

    # El órgano amplía el plazo: sustituye el PCAP y publica una nota aparte.
    ids = _publicar(
        [
            _ref("legal", "a2", "PCAP_rectificado.pdf"),
            _ref("technical", "t1", "PPT.pdf"),
            _ref("additional", "n1", "Nota aclaratoria.pdf"),
        ]
    )
    nuevo = ids["PCAP_rectificado.pdf"]
    # La misma cláusula, ahora en la primera página.
    _leer(nuevo, f"{PORTADA}\n{PLAZO.format(20)}", PENALIDADES)
    with connect() as conn:
        conn.execute(
            "INSERT INTO licitaciones_history "
            "(id_externo, captured_at, source, snapshot_json, changed_fields) "
            "VALUES (%s, '2026-12-10T08:00:00+00:00', 'placsp', %s, 'fecha_limite')",
            (
                EXPEDIENTE,
                json.dumps({"fecha_limite": "2027-01-20T13:00:00+00:00", "importe": 90_000.0}),
            ),
        )

    r = sesion.get(ruta).json()
    assert "vencimientos" in r["acciones"][0]
    assert any("kit" in accion for accion in r["acciones"])
    [comparacion] = r["comparaciones"]
    assert comparacion["estado"] == "con_cambios"
    assert (comparacion["anterior"]["id"], comparacion["nueva"]["id"]) == (pcap, nuevo)
    [cambio] = comparacion["cambios"]
    assert (cambio["tipo"], cambio["familia"], cambio["cambia_cifra"]) == (
        "modificada",
        "plazo",
        True,
    )
    assert [t["texto"] for t in cambio["antes"] if t["cambia"]] == ["15"]
    assert [t["texto"] for t in cambio["despues"] if t["cambia"]] == ["20"]
    assert (cambio["cita_antes"]["page_number"], cambio["cita_despues"]["page_number"]) == (2, 1)
    # La nota complementa, no sustituye: documento nuevo y no diff.
    assert [d["filename"] for d in r["documentos_nuevos"]] == ["Nota aclaratoria.pdf"]
    assert [(c["campo"], c["antes"][:10], c["despues"][:10]) for c in r["cambios_anuncio"]] == [
        ("fecha_limite", "2027-01-20", "2027-01-25")
    ]

    # Y la página de la versión retirada se puede abrir con la cláusula marcada.
    cita = cambio["cita_antes"]
    pagina = sesion.get(
        f"/licitaciones/{EXPEDIENTE}/documentos/{pcap}/paginas/{cita['page_number']}",
        params={"inicio": cita["start_offset"], "fin": cita["end_offset"]},
    )
    assert pagina.status_code == 200, pagina.text
    marcado = pagina.json()
    assert "15 días" in marcado["texto"][marcado["resaltado_inicio"] : marcado["resaltado_fin"]]


def test_cu47_una_version_escaneada_se_declara_no_comparable(client, api_db):
    """CU-47: con OCR no se inventa un diff."""
    sembrar_licitacion(EXPEDIENTE, "Soporte de la sede")
    sesion = abrir_sesion("escaneado@example.com", client)
    ids = _publicar([_ref("legal", "a1", "PCAP.pdf")])
    _leer(ids["PCAP.pdf"], PORTADA, PLAZO.format(15))
    _envejecer(10)
    ids = _publicar([_ref("legal", "a2", "PCAP.pdf")])
    _leer(ids["PCAP.pdf"], PORTADA, PLAZO.format(20), ocr=True)

    [c] = sesion.get(f"/licitaciones/{EXPEDIENTE}/cambios-pliego").json()["comparaciones"]
    assert (c["estado"], c["motivo_nueva"], c["cambios"]) == ("no_comparable", "ocr", [])


def test_cu47_sin_sesion_no_se_sirve(client, api_db):
    """CU-47: los cambios del pliego piden sesión, como la ficha."""
    assert client.get(f"/api/v1/licitaciones/{EXPEDIENTE}/cambios-pliego").status_code == 401
