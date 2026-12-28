"""Binarios, descargas y filas de ``documentos`` que comparten los tests de pliegos."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

from db.database import DocumentoReferencia
from db.repositories.documentos import DocumentosRepository
from scraper.document_fetcher import CONTENT_TYPE_PDF, _extract_paginas
from tests.escenarios import sembrar_licitacion

#: Está en la primera página de los pliegos de ``tests/fixtures/documentos``
#: (los genera ``_generar_fixtures.py``).
FRASE = "Objeto del contrato: mantenimiento de la plataforma SAP"


def binario(nombre: str) -> bytes:
    return (Path(__file__).parent / "fixtures" / "documentos" / nombre).read_bytes()


def zip_de(entradas: dict[str, bytes], *, comprimir: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", comprimir) as archivo:
        for nombre, datos in entradas.items():
            archivo.writestr(nombre, datos)
    return buffer.getvalue()


def texto_de(contenido: bytes, content_type: str | None) -> str:
    return "\n".join(p.texto for p in _extract_paginas(contenido, content_type))


def descarga(respuesta: bytes | Exception, content_type: str = CONTENT_TYPE_PDF) -> Any:
    """La fuente contesta ``respuesta`` (o falla con ella) a cualquier descarga."""

    def contestar(_uri: str) -> tuple[bytes, str]:
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta, content_type

    return patch("scraper.document_fetcher._download_bytes", contestar)


def sembrar_documento(licitacion_id: str = "EXP-DOC", **campos: Any) -> dict[str, Any]:
    """Un expediente con un pliego ``legal`` pendiente; ``campos`` van a la licitación."""
    sembrar_licitacion(licitacion_id, f"Contrato {licitacion_id}", **campos)
    repo = DocumentosRepository()
    repo.upsert_meta(
        licitacion_id,
        [
            DocumentoReferencia(
                tipo="legal",
                uri=f"https://placsp.example/{licitacion_id}.pdf",
                filename="PCAP.pdf",
                source_hash=f"hash{licitacion_id.replace('-', '')}",
            )
        ],
    )
    return next(d for d in repo.list_pendientes() if d["licitacion_id"] == licitacion_id)
