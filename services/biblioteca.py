"""Biblioteca de documentos de la organización: subir una vez, usar en cada oferta.

Los adjuntos cuelgan de una oportunidad, así que el equipo volvía a buscar el
mismo certificado, el mismo currículo y la misma memoria en cada licitación.

Las reglas de fichero —lista blanca, tope, saneado del nombre, cuota y enlace
firmado— son las de ``services/pursuit_attachments.py``; aquí solo está lo que
cambia:

- **Borrar borra de verdad.** Puede haber currículos: se va el binario y se va la
  fila. Lo ya copiado a una oportunidad es un adjunto aparte y se queda.
- **La clave del objeto es aleatoria**, no la huella: con la huella, volver a
  subir un fichero mientras alguien lo borra podía dejar la fila nueva sin
  binario, o el binario de un currículo sin fila que lo señale.
- **Usarlo en una oferta es copiarlo** (:func:`adjuntar`), por el mismo camino
  que una subida.

No se indexan para el RAG: ADR-040 pide permiso por fichero y aquí no se ofrece.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import date
from typing import Final

from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
from db.repositories.organization_documents import (
    Documento,
    OrganizationDocumentsRepository,
    TopeDeDocumentosAlcanzado,
)
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_attachments import (
    Adjunto,
    CuotaDeDocumentosSuperada,
    PursuitAttachmentsRepository,
)
from observability.logging import get_logger
from services import pursuit_attachments as adjuntos
from services.documentacion_caducidad import estado_de
from services.organizations import alcance_resuelto
from shared.dates import hoy_peninsular
from shared.dto import (
    CertificacionEnlazada,
    DocumentoBibliotecaIn,
    DocumentoBibliotecaOut,
    TipoDocumentoBiblioteca,
)
from shared.object_store import ObjectStoreError, get_object_store
from shared.tenant_context import tenant_scope

log = get_logger(__name__)

_repo = OrganizationDocumentsRepository()

#: Otro dominio que el de los adjuntos: un token de uno no abre el otro.
_PREFIJO_FIRMA: Final = b"organization-document:v1:"

#: shortcut: el listado no se pagina porque está acotado aquí; paginarlo si un
#: cliente necesita más.
MAX_DOCUMENTOS: Final = 500


class DocumentoRepetido(adjuntos.AttachmentError):
    """Ese mismo fichero ya está en la biblioteca."""


class BibliotecaLlena(adjuntos.AttachmentError):
    """La organización ya tiene :data:`MAX_DOCUMENTOS` documentos."""


def _llena() -> BibliotecaLlena:
    return BibliotecaLlena(
        f"La biblioteca ya tiene {MAX_DOCUMENTOS} documentos, que es su tope. "
        "Borra los que ya no uses."
    )


def _blob_key(organization_id: int) -> str:
    """``adjuntos/{org}/biblioteca/{uuid}``: bajo el prefijo de su organización."""
    return f"{adjuntos.attachments_prefix()}{int(organization_id)}/biblioteca/{uuid.uuid4().hex}"


def _plegar(nombre: str) -> str:
    return " ".join(nombre.casefold().split())


def _componer(filas: list[Documento], organization_id: int) -> list[DocumentoBibliotecaOut]:
    declaradas: dict[str, CertificacionEnlazada] = {}
    if any(fila["tipo"] == "certificado" for fila in filas):
        perfil = OrganizationCapabilitiesRepository().get(organization_id)
        for cert in perfil["certificaciones"]:
            declaradas.setdefault(
                _plegar(cert["nombre"]),
                CertificacionEnlazada(nombre=cert["nombre"], vigente_hasta=cert["vigente_hasta"]),
            )
    # El mismo hoy que la vigencia del perfil de capacidad: las dos tarjetas van juntas.
    hoy = hoy_peninsular()
    documentos: list[DocumentoBibliotecaOut] = []
    for fila in filas:
        estado, dias = estado_de(fila["vigente_hasta"], hoy)
        enlazada = (
            declaradas.get(_plegar(fila["titulo"])) if fila["tipo"] == "certificado" else None
        )
        documentos.append(
            DocumentoBibliotecaOut.model_validate(
                {**fila, "estado": estado, "dias_restantes": dias, "certificacion": enlazada}
            )
        )
    return documentos


def _uno(documento_id: int, organization_id: int) -> DocumentoBibliotecaOut | None:
    fila = _repo.get(documento_id, organization_id=organization_id)
    return _componer([fila], organization_id)[0] if fila else None


def listar(
    user_id: int, organization_id: int, *, tipo: TipoDocumentoBiblioteca | None = None
) -> list[DocumentoBibliotecaOut]:
    """Los documentos de la organización, por la próxima caducidad."""
    with alcance_resuelto(user_id, organization_id) as (resuelta, _role):
        return _componer(_repo.list_for_organization(resuelta, tipo=tipo), resuelta)


def _titulo(titulo: str | None, filename: str) -> str:
    """El título dado o, sin él, el nombre del fichero sin su extensión."""
    limpio = (titulo or "").replace("\x00", "").strip() or filename.rpartition(".")[0]
    if len(limpio) > 300:
        raise adjuntos.AttachmentError("El título no puede pasar de 300 caracteres.")
    return limpio


def subir(
    user_id: int,
    organization_id: int,
    *,
    tipo: TipoDocumentoBiblioteca,
    titulo: str | None,
    vigente_hasta: date | None,
    filename: str,
    content_type: str,
    data: bytes,
) -> DocumentoBibliotecaOut | None:
    """Valida, guarda el binario y registra la fila. `viewer` no sube."""
    with alcance_resuelto(user_id, organization_id, write=True) as (resuelta, _role):
        nombre, content_type = adjuntos.validar(
            filename=filename, content_type=content_type, size_bytes=len(data)
        )
        titulo = _titulo(titulo, nombre)
        huella = hashlib.sha256(data).hexdigest()
        # Rechazo temprano, antes de gastar la subida; los topes los decide el alta,
        # bajo cerrojo. El repetido no: dos subidas simultáneas del mismo fichero
        # pasan las dos y se borra una.
        cuantos, repetido = _repo.antes_de_subir(resuelta, sha256=huella)
        if repetido is not None:
            raise DocumentoRepetido(f"Ese mismo fichero ya está en la biblioteca: «{repetido}».")
        if cuantos >= MAX_DOCUMENTOS:
            raise _llena()

        almacen = adjuntos.almacen_con_hueco(resuelta, len(data))
        clave = _blob_key(resuelta)
        almacen.put(clave, data, content_type=content_type)
        try:
            documento_id = _repo.create(
                organization_id=resuelta,
                tipo=tipo,
                titulo=titulo,
                vigente_hasta=vigente_hasta,
                blob_key=clave,
                filename=nombre,
                content_type=content_type,
                size_bytes=len(data),
                sha256=huella,
                uploaded_by_user_id=user_id,
                max_bytes=adjuntos.max_bytes_por_organizacion(),
                max_documentos=MAX_DOCUMENTOS,
            )
        except Exception as exc:
            # Nadie más conoce esta clave: sin fila, el binario quedaría suelto.
            almacen.delete(clave)
            if isinstance(exc, CuotaDeDocumentosSuperada):
                raise adjuntos.sin_hueco() from exc
            if isinstance(exc, TopeDeDocumentosAlcanzado):
                raise _llena() from exc
            raise
        log.info(
            "organization_document_subido",
            organization_id=resuelta,
            documento_id=documento_id,
            tipo=tipo,
            bytes=len(data),
        )
        return _uno(documento_id, resuelta)


def corregir(
    user_id: int, organization_id: int, documento_id: int, body: DocumentoBibliotecaIn
) -> DocumentoBibliotecaOut | None:
    """Cambia título, tipo y vigencia. ``None`` si no existe o no es suyo."""
    with alcance_resuelto(user_id, organization_id, write=True) as (resuelta, _role):
        cambiado = _repo.update(
            documento_id,
            organization_id=resuelta,
            titulo=body.titulo,
            tipo=body.tipo,
            vigente_hasta=body.vigente_hasta,
            actor_user_id=user_id,
        )
        return _uno(documento_id, resuelta) if cambiado else None


def borrar(user_id: int, organization_id: int, documento_id: int) -> bool:
    """Borra el binario y la fila. ``False`` si no existía o no era suyo.

    El binario primero: si el almacén falla, la fila sigue y se puede repetir. Al
    revés, un currículo quedaría en el bucket sin que nadie supiera que está.
    """
    with alcance_resuelto(user_id, organization_id, write=True) as (resuelta, _role):
        fila = _repo.get(documento_id, organization_id=resuelta)
        if fila is None:
            return False
        almacen = get_object_store()
        if not almacen.enabled:
            raise adjuntos.AttachmentStoreUnavailable(
                "No hay almacén de documentos configurado, así que el fichero no se puede "
                "borrar: el documento se queda como está."
            )
        almacen.delete(fila["blob_key"])
        borrado = _repo.delete(documento_id, organization_id=resuelta, actor_user_id=user_id)
        log.info(
            "organization_document_borrado", organization_id=resuelta, documento_id=documento_id
        )
        return borrado


def purgar_personal(user_id: int) -> int:
    """Borra la biblioteca de la organización **personal** al borrar la cuenta (RGPD Art. 17).

    Esa organización sobrevive a la cuenta sin nadie que entre en ella, así que
    un currículo se quedaría ahí para siempre. Las compartidas no se tocan: sus
    documentos son del equipo. Con cada documento se van sus copias en
    oportunidades de esa misma organización, que se reconocen por la huella; los
    adjuntos que no están en la biblioteca se quedan.

    Se llama **después** de anonimizar la cuenta y revocar sus credenciales: el
    almacén puede tardar un minuto en no contestar. Por lo mismo, su primer fallo
    da el resto por pendiente sin intentarlo.

    Devuelve cuántos documentos quedan por borrar. Su fila se conserva con la
    clave y la huella, así que volver a anonimizar la cuenta los reintenta.
    """
    organization_id = OrganizationRepository().personal_de(user_id)
    if organization_id is None:
        return 0
    pendientes = 0
    with tenant_scope(organization_id):
        filas = _repo.list_for_organization(organization_id, tipo=None)
        for hechos, fila in enumerate(filas):
            try:
                _borrar_con_copias(fila, user_id)
            except Exception as exc:  # degradar: la cuenta ya no existe, se dice y se sigue
                del_almacen = isinstance(exc, ObjectStoreError | adjuntos.AttachmentError)
                pendientes += len(filas) - hechos if del_almacen else 1
                log.error(
                    "biblioteca_personal_purga_fallida",
                    organization_id=organization_id,
                    documento_id=fila["id"],
                    pendientes=pendientes,
                    error=str(exc)[:200],
                )
                if del_almacen:
                    break
    if filas:
        log.info(
            "biblioteca_personal_purgada",
            organization_id=organization_id,
            documentos=len(filas),
            pendientes=pendientes,
        )
    return pendientes


def _borrar_con_copias(fila: Documento, user_id: int) -> None:
    """Las copias primero: sin la fila de la biblioteca ya no se sabría cuáles son."""
    almacen = get_object_store()
    if not almacen.enabled:
        raise adjuntos.AttachmentStoreUnavailable("No hay almacén de documentos.")
    organization_id = fila["organization_id"]
    copias = PursuitAttachmentsRepository()
    for adjunto_id, clave in copias.copias_de(organization_id, fila["sha256"]):
        almacen.delete(clave)
        copias.borrar_del_todo(adjunto_id, organization_id=organization_id)
    almacen.delete(fila["blob_key"])
    _repo.delete(fila["id"], organization_id=organization_id, actor_user_id=user_id)


def exportar_personal(user_id: int) -> list[dict[str, object]]:
    """Las fichas de la biblioteca personal para el export RGPD: sin ficheros ni claves."""
    organization_id = OrganizationRepository().personal_de(user_id)
    if organization_id is None:
        return []
    with tenant_scope(organization_id):
        filas = _repo.list_for_organization(organization_id, tipo=None)
    return [{k: v for k, v in fila.items() if k != "blob_key"} for fila in filas]


def enlace(user_id: int, organization_id: int, documento_id: int) -> adjuntos.EnlaceDescarga | None:
    """Enlace de descarga firmado, si el documento es de su organización."""
    with alcance_resuelto(user_id, organization_id) as (resuelta, _role):
        if _repo.get(documento_id, organization_id=resuelta) is None:
            return None
        return adjuntos.firmar_ruta(
            _PREFIJO_FIRMA,
            documento_id,
            ruta=f"/api/v1/organizations/{resuelta}/documentos/{int(documento_id)}/descargar",
        )


def verificar_descarga(documento_id: int, *, exp: int, token: str) -> bool:
    """``True`` si la firma es de este documento de biblioteca y no ha caducado."""
    return adjuntos.verificar_ruta(_PREFIJO_FIRMA, documento_id, exp=exp, token=token)


def descargar(
    user_id: int, organization_id: int | None, documento_id: int, *, write: bool = False
) -> tuple[Documento, bytes] | None:
    """``(fila, bytes)``, o ``None`` si no existe, no es suyo o falta el binario."""
    with alcance_resuelto(user_id, organization_id, write=write) as (resuelta, _role):
        fila = _repo.get(documento_id, organization_id=resuelta)
        if fila is None:
            return None
        contenido = get_object_store().get(fila["blob_key"])
        if contenido is None:
            log.warning("organization_document_sin_binario", documento_id=documento_id)
            return None
        return fila, contenido


def adjuntar(
    user_id: int, pursuit_id: int, documento_id: int, *, organization_id: int | None = None
) -> Adjunto | None:
    """Copia un documento de la biblioteca como adjunto de una oportunidad.

    Es una subida más: mismas reglas, misma cuota y su propio binario. ``None``
    si el documento no existe en esa organización.
    """
    origen = descargar(user_id, organization_id, documento_id, write=True)
    if origen is None:
        return None
    fila, contenido = origen
    return adjuntos.subir(
        user_id,
        pursuit_id,
        filename=fila["filename"],
        content_type=fila["content_type"],
        data=contenido,
        organization_id=organization_id,
    )
