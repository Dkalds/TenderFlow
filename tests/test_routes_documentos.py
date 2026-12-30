"""GET /api/v1/licitaciones/{id}/documentos."""

from __future__ import annotations

from typing import Any

import pytest

from db.database import DocumentoReferencia
from db.repositories.documentos import DocumentosRepository
from tests.escenarios import sembrar_licitacion

RUTA = "/api/v1/licitaciones/DOC001/documentos"


@pytest.fixture
def documentos(client, auth):
    """Siembra el expediente con esos pliegos y devuelve los que lista la API."""

    def _documentos(*pliegos: DocumentoReferencia, **campos: Any) -> list[dict[str, Any]]:
        sembrar_licitacion("DOC001", "Test licitacion", **{"estado": "PUB", **campos})
        DocumentosRepository().upsert_meta("DOC001", list(pliegos))
        r = client.get(RUTA, headers=auth)
        assert r.status_code == 200
        assert r.json()["id_externo"] == "DOC001"
        return r.json()["items"]

    return _documentos


def test_sin_documentos_la_lista_va_vacia_exista_o_no_el_expediente(client, auth, documentos):
    r = client.get("/api/v1/licitaciones/NOPE-DOC/documentos", headers=auth)
    assert (r.status_code, r.json()["items"]) == (200, [])
    assert documentos() == []


def test_llegan_los_metadatos_sin_el_texto_y_en_orden_documental(documentos):
    """El orden lo fija el backend: la UI pinta la lista tal cual, con el PCAP delante."""
    legal, tecnico = documentos(
        DocumentoReferencia(tipo="technical", uri="https://x/ppt.pdf"),
        DocumentoReferencia(tipo="legal", uri="https://x/pcap.pdf", filename="PCAP.pdf"),
    )
    assert (legal["tipo"], tecnico["tipo"]) == ("legal", "technical")
    assert (legal["uri"], legal["filename"]) == ("https://x/pcap.pdf", "PCAP.pdf")
    assert legal["status"] == "pending"
    assert legal["sin_publicar"] is False
    assert "texto" not in legal


def test_el_visor_distingue_consultar_la_lista_y_descargar_el_binario(client, auth, documentos):
    pcap = DocumentoReferencia(tipo="legal", uri="https://x/pcap.pdf")

    def comprobado() -> tuple[str | None, str | None]:
        cuerpo = client.get(RUTA, headers=auth).json()
        return cuerpo["comprobado_at"], cuerpo["items"][0]["comprobado_at"]

    (doc,) = documentos(pcap)
    assert comprobado() == (None, None)

    repo = DocumentosRepository()
    repo.upsert_meta("DOC001", [pcap], origen="pscp", lista_completa=True)
    lista, binario = comprobado()
    assert lista and binario is None

    repo.mark_extracted(doc["id"], texto="pliego", sha256="a", desde_origen=True)
    descargado = comprobado()[1]
    assert descargado
    # Volver a leer el binario guardado no lo comprueba en su fuente.
    repo.mark_extracted(doc["id"], texto="otro extractor", sha256="a")
    assert comprobado()[1] == descargado


def test_un_pliego_sin_publicar_va_marcado(documentos):
    """PLACSP lo anuncia antes de servirlo: la ficha no puede ofrecer un enlace que da 500."""
    uri = (
        "https://contrataciondelestado.es/FileSystem/servlet/"
        "GetDocumentByIdServlet?cifrado=C&DocumentIdParam=T"
    )
    (pliego,) = documentos(DocumentoReferencia(tipo="legal", uri=uri), tipos_anuncio="DOC_CN")
    assert pliego["sin_publicar"] is True


def test_sin_credencial_no_se_listan(client):
    assert client.get(RUTA).status_code == 401
