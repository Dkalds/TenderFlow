"""Biblioteca de documentos de la organización (v218).

Los bytes no pasan por aquí: los guarda ``shared/object_store.py`` y la fila
lleva la clave. Toda consulta filtra por ``organization_id`` y además necesita
el ámbito de tenencia puesto: la RLS de esta tabla es estricta, sin él no se lee
ni se escribe nada.

No hay borrado lógico, al contrario que en ``pursuit_attachments``: aquí puede
haber currículos, y borrar uno tiene que borrarlo.

Cada escritura deja su evento en el rastro de la organización **en la misma
transacción** (como el permiso de cita de los adjuntos), con ids y tipo y sin
títulos ni nombres de fichero.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING, TypedDict

from db.audit import registrar_evento
from db.database import connect, connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.pursuit_attachments import cerrar_cuota, exigir_cuota
from shared.audit_events import (
    ORG_DOCUMENT_DELETED,
    ORG_DOCUMENT_UPDATED,
    ORG_DOCUMENT_UPLOADED,
)

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

_SELECT = (
    "SELECT d.id, d.organization_id, d.tipo, d.titulo, d.vigente_hasta, d.blob_key, "
    "d.filename, d.content_type, d.size_bytes, d.sha256, d.uploaded_by_user_id, "
    "u.display_name AS uploaded_by_name, d.created_at "
    "FROM organization_documents d "
    "LEFT JOIN users u ON u.id = d.uploaded_by_user_id "
)


class Documento(TypedDict):
    """Una fila de ``_SELECT``."""

    id: int
    organization_id: int
    tipo: str
    titulo: str
    #: ``NULL`` = sin caducidad declarada.
    vigente_hasta: date | None
    blob_key: str
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    uploaded_by_user_id: int | None
    uploaded_by_name: str | None
    created_at: datetime


class TopeDeDocumentosAlcanzado(Exception):
    """La biblioteca de esa organización ya tiene todos los documentos que admite."""


class OrganizationDocumentsRepository:
    """Acceso a ``organization_documents``."""

    def list_for_organization(self, organization_id: int, *, tipo: str | None) -> list[Documento]:
        """Lo que antes caduca, primero; lo que no declara caducidad, al final."""
        with connect_read() as c:
            return typed_rows(
                Documento,
                rows_to_dicts(
                    c.execute(
                        _SELECT
                        + "WHERE d.organization_id = %s AND (%s::text IS NULL OR d.tipo = %s) "
                        "ORDER BY d.vigente_hasta NULLS LAST, lower(d.titulo), d.id",
                        (organization_id, tipo, tipo),
                    )
                ),
            )

    def get(self, documento_id: int, *, organization_id: int) -> Documento | None:
        with connect_read() as c:
            filas = typed_rows(
                Documento,
                rows_to_dicts(
                    c.execute(
                        _SELECT + "WHERE d.id = %s AND d.organization_id = %s",
                        (documento_id, organization_id),
                    )
                ),
            )
        return filas[0] if filas else None

    def antes_de_subir(self, organization_id: int, *, sha256: str) -> tuple[int, str | None]:
        """``(cuántos documentos hay, título del que ya tiene ese contenido)``."""
        with connect_read() as c:
            fila = c.execute(
                "SELECT COUNT(*), MIN(titulo) FILTER (WHERE sha256 = %s) "
                "FROM organization_documents WHERE organization_id = %s",
                (sha256, organization_id),
            ).fetchone()
        return (int(fila[0]), None if fila[1] is None else str(fila[1])) if fila else (0, None)

    def create(
        self,
        *,
        organization_id: int,
        tipo: str,
        titulo: str,
        vigente_hasta: date | None,
        blob_key: str,
        filename: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        uploaded_by_user_id: int,
        max_bytes: int | None = None,
        max_documentos: int | None = None,
    ) -> int:
        """Registra el documento. Con topes, los comprueba en la misma transacción.

        Lanza :class:`CuotaDeDocumentosSuperada` o :class:`TopeDeDocumentosAlcanzado`
        sin dejar la fila.
        """
        with connect() as c:
            if max_bytes is not None or max_documentos is not None:
                cerrar_cuota(c, organization_id)
            fila = c.execute(
                "INSERT INTO organization_documents "
                "(organization_id, tipo, titulo, vigente_hasta, blob_key, filename, "
                " content_type, size_bytes, sha256, uploaded_by_user_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (
                    organization_id,
                    tipo,
                    titulo,
                    vigente_hasta,
                    blob_key,
                    filename,
                    content_type,
                    size_bytes,
                    sha256,
                    uploaded_by_user_id,
                ),
            ).fetchone()
            documento_id = int(fila[0])
            if max_documentos is not None:
                cuantos = c.execute(
                    "SELECT COUNT(*) FROM organization_documents WHERE organization_id = %s",
                    (organization_id,),
                ).fetchone()
                if int(cuantos[0]) > max_documentos:
                    raise TopeDeDocumentosAlcanzado(organization_id)
            if max_bytes is not None:
                exigir_cuota(c, organization_id, max_bytes)
            _auditar(
                c, ORG_DOCUMENT_UPLOADED, organization_id, documento_id, tipo, uploaded_by_user_id
            )
        return documento_id

    def update(
        self,
        documento_id: int,
        *,
        organization_id: int,
        titulo: str,
        tipo: str,
        vigente_hasta: date | None,
        actor_user_id: int,
    ) -> bool:
        """``False`` si no existe o no es de esa organización."""
        with connect() as c:
            fila = c.execute(
                "UPDATE organization_documents SET titulo = %s, tipo = %s, vigente_hasta = %s "
                "WHERE id = %s AND organization_id = %s RETURNING id",
                (titulo, tipo, vigente_hasta, documento_id, organization_id),
            ).fetchone()
            if fila is None:
                return False
            _auditar(c, ORG_DOCUMENT_UPDATED, organization_id, documento_id, tipo, actor_user_id)
        return True

    def delete(self, documento_id: int, *, organization_id: int, actor_user_id: int) -> bool:
        """Borra la fila. El binario lo borra antes quien llama."""
        with connect() as c:
            fila = c.execute(
                "DELETE FROM organization_documents WHERE id = %s AND organization_id = %s "
                "RETURNING tipo",
                (documento_id, organization_id),
            ).fetchone()
            if fila is None:
                return False
            _auditar(
                c, ORG_DOCUMENT_DELETED, organization_id, documento_id, str(fila[0]), actor_user_id
            )
        return True


def _auditar(
    c: _PgConnAdapter,
    evento: str,
    organization_id: int,
    documento_id: int,
    tipo: str,
    actor_user_id: int,
) -> None:
    registrar_evento(
        c,
        event_type=evento,
        user_id=actor_user_id,
        resource=f"org:{organization_id}",
        detail={"documento_id": documento_id, "tipo": tipo},
    )
