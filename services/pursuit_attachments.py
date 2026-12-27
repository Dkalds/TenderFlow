"""Adjuntos propios de una oportunidad: reglas, almacén y enlace firmado (C6.3).

La pestaña Expediente enseñaba los documentos del pliego y ninguno de los que el
equipo escribe para responderlo. Aquí viven las tres decisiones que hacen que
subir un fichero al producto no sea una vía de entrada:

1. **Qué se acepta.** Lista blanca de tipos y tope de tamaño. Una lista negra
   —«todo menos .exe»— es una carrera que se pierde: basta un formato nuevo.
2. **Cómo se descarga.** Un enlace **firmado y caducado**, no una URL adivinable.
   El binario nunca se sirve desde una ruta que solo dependa del id.
3. **Qué NO se hace con él.** El RAG no lo indexa salvo permiso **por
   fichero**: la columna `indexable` de `v127` nace en `false`, y levantarla
   (:func:`marcar_indexable`) encola su indexado en el almacén propio de la
   organización (`services/memoria_organizacion.py`, ADR-040). Bajarla, o
   retirar el adjunto, borra ese texto en la misma transacción.

El binario va al almacén de objetos de v2 S8.1; la fila, a `pursuit_attachments`.
"""

from __future__ import annotations

import hashlib
import os
import re
import time
from dataclasses import dataclass
from typing import Final

from config.settings_memoria import pursuit_attachment_max_bytes_por_organizacion
from db.repositories.pursuit_attachments import (
    Adjunto,
    CuotaDeDocumentosSuperada,
    PursuitAttachmentExists,
    PursuitAttachmentsRepository,
    TopeDeIndexablesAlcanzado,
)
from db.repositories.pursuits import PursuitRepository
from observability.logging import get_logger
from services.memoria_organizacion import PoliticaIndexado, politica_indexado
from services.organizations import alcance_resuelto
from services.pursuits import PursuitNotFoundError
from shared.object_store import ObjectStore, get_object_store
from shared.tenant_context import tenant_scope

log = get_logger(__name__)


class AttachmentError(Exception):
    """Rechazo de negocio: el llamante lo traduce a 4xx."""


class AttachmentTooLarge(AttachmentError):
    """Supera el tope de tamaño."""


class AttachmentTypeRejected(AttachmentError):
    """El tipo no está en la lista blanca."""


class AttachmentStoreUnavailable(AttachmentError):
    """No hay almacén configurado: sin bucket no se acepta la subida."""


class IndexadoRechazado(AttachmentError):
    """Ese adjunto no se puede marcar indexable: tipo, tamaño o tope de la organización."""


class IndexadoNoDisponible(AttachmentError):
    """La cola de indexado no aceptó el trabajo: es un fallo nuestro, no de la petición."""


#: Tope por fichero. 25 MiB cubre una propuesta con anexos maquetados; por
#: encima, el sitio de un fichero no es una petición HTTP. Duplicado como CHECK
#: en `v127`, a propósito: una ruta nueva que olvide validar choca con la base.
MAX_BYTES: Final = 25 * 1024 * 1024


def max_bytes_por_organizacion() -> int:
    """Cuota por organización (``PURSUIT_ATTACHMENT_MAX_BYTES_POR_ORGANIZACION``).

    Es una sola para los adjuntos y la biblioteca.

    Sin ella, el coste del bucket lo fija un cliente. Se mide con
    `PursuitAttachmentsRepository.ocupacion`, que es una fila, no un listado del
    bucket.

    Configurable porque cuánto se ofrece es una decisión del propietario que
    sigue abierta (backlog, flecos de `funcionalidades-2026-10`); el valor por
    defecto es el que ya regía.
    """
    return pursuit_attachment_max_bytes_por_organizacion()


#: Lista BLANCA de tipos. Lo que se sube a una oportunidad es una propuesta y
#: sus anexos: documentos, hojas, presentaciones, imágenes y el comprimido con
#: el que se presenta. Nada ejecutable, nada con macros por defecto, nada de
#: SVG —que es XML con scripts— y nada de HTML.
TIPOS_PERMITIDOS: Final[dict[str, tuple[str, ...]]] = {
    "application/pdf": (".pdf",),
    "application/msword": (".doc",),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (".docx",),
    "application/vnd.ms-excel": (".xls",),
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": (".xlsx",),
    "application/vnd.ms-powerpoint": (".ppt",),
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": (".pptx",),
    "application/vnd.oasis.opendocument.text": (".odt",),
    "application/vnd.oasis.opendocument.spreadsheet": (".ods",),
    "application/zip": (".zip",),
    "text/plain": (".txt", ".md"),
    "text/csv": (".csv",),
    "image/png": (".png",),
    "image/jpeg": (".jpg", ".jpeg"),
}

#: Prefijo de los adjuntos propios en el bucket. Separado del de los pliegos
#: (`documentos/`) porque su ciclo de vida es el contrario: un pliego es dato
#: público que la retención purga a los 24 meses; esto es dato corporativo que
#: vive mientras viva la organización, y mezclarlos haría que una purga de
#: pliegos pudiera llevarse una propuesta.
DEFAULT_PREFIX: Final = "adjuntos/"

#: Vida del enlace de descarga. Diez minutos: lo que tarda un navegador en
#: abrirlo, no lo que tarda en reenviarse por correo.
TTL_DESCARGA_SEGUNDOS: Final = 600

_PREFIJO_FIRMA: Final = b"pursuit-attachment:v1:"

_NOMBRE_INSEGURO = re.compile(r"[^\w .\-()\[\]áéíóúÁÉÍÓÚñÑüÜ]", re.UNICODE)


def attachments_prefix() -> str:
    """Prefijo configurado para los adjuntos propios."""
    prefijo = os.environ.get("PURSUIT_ATTACHMENT_PREFIX", DEFAULT_PREFIX).strip()
    if prefijo and not prefijo.endswith("/"):
        prefijo += "/"
    return prefijo or DEFAULT_PREFIX


def blob_key(*, organization_id: int, pursuit_id: int, sha256: str) -> str:
    """``adjuntos/{org}/{pursuit}/{sha256}``.

    La organización va **en la clave** y no solo en la fila: si algún día hay
    que borrar todo lo de un cliente sin base de datos delante —una petición de
    supresión del GDPR con la base ya purgada—, el prefijo es la respuesta.

    La huella como nombre deduplica: subir el mismo fichero dos veces a la misma
    oportunidad choca con la unicidad de `blob_key` en vez de gastar el doble.
    """
    return f"{attachments_prefix()}{int(organization_id)}/{int(pursuit_id)}/{sha256}"


def sanear_nombre(filename: str) -> str:
    """Nombre seguro para `Content-Disposition`, sin rutas ni caracteres raros.

    Se queda solo con el nombre base: `../../etc/passwd` y `C:\\algo\\x.pdf` se
    reducen a `passwd` y `x.pdf`. Lo que viaja en una cabecera HTTP no puede
    llevar separadores ni saltos de línea.
    """
    base = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = _NOMBRE_INSEGURO.sub("_", base)
    base = base.lstrip(".") or "adjunto"
    return base[:255]


def _extension(nombre: str) -> str:
    _, _, ext = nombre.rpartition(".")
    return f".{ext.lower()}" if ext and ext != nombre else ""


def validar(*, filename: str, content_type: str, size_bytes: int) -> tuple[str, str]:
    """Aplica lista blanca y topes. Devuelve ``(nombre_saneado, content_type)``.

    El tipo **y** la extensión tienen que concordar. Aceptar un `.exe` porque el
    cliente dijo `application/pdf` sería confiar en la parte de la petición que
    controla quien sube el fichero.
    """
    if size_bytes <= 0:
        raise AttachmentError("El fichero está vacío.")
    if size_bytes > MAX_BYTES:
        raise AttachmentTooLarge(
            f"El fichero ocupa {size_bytes} bytes y el tope es {MAX_BYTES} "
            f"({MAX_BYTES // (1024 * 1024)} MiB)."
        )

    tipo = (content_type or "").split(";", 1)[0].strip().lower()
    extensiones = TIPOS_PERMITIDOS.get(tipo)
    if extensiones is None:
        raise AttachmentTypeRejected(
            f"Tipo no admitido: {tipo or 'desconocido'}. "
            f"Admitidos: {', '.join(sorted(TIPOS_PERMITIDOS))}."
        )

    nombre = sanear_nombre(filename)
    ext = _extension(nombre)
    if ext not in extensiones:
        raise AttachmentTypeRejected(
            f"La extensión {ext or '(ninguna)'} no corresponde a {tipo}. "
            f"Esperada: {' o '.join(extensiones)}."
        )
    return nombre, tipo


@dataclass(frozen=True, slots=True)
class EnlaceDescarga:
    """Ruta firmada y el instante en que deja de valer."""

    path: str
    expira_en: int


def firmar_descarga(attachment_id: int, *, ttl: int = TTL_DESCARGA_SEGUNDOS) -> EnlaceDescarga:
    """Enlace de descarga firmado que caduca.

    La caducidad va **dentro de lo firmado**, no como parámetro aparte: si
    viajara suelta, cambiarla en la URL bastaría para revivir un enlace muerto.
    """
    return firmar_ruta(
        _PREFIJO_FIRMA,
        attachment_id,
        ruta=f"/api/v1/pursuits/adjuntos/{int(attachment_id)}/descargar",
        ttl=ttl,
    )


def verificar_descarga(attachment_id: int, *, exp: int, token: str) -> bool:
    """``True`` si la firma es válida **y** no ha caducado."""
    return verificar_ruta(_PREFIJO_FIRMA, attachment_id, exp=exp, token=token)


def firmar_ruta(
    prefijo: bytes, recurso_id: int, *, ruta: str, ttl: int = TTL_DESCARGA_SEGUNDOS
) -> EnlaceDescarga:
    """``ruta`` con su caducidad y su firma.

    ``prefijo`` separa los dominios: los ids de un adjunto y de un documento de
    la biblioteca coinciden, y sin él el enlace de uno abriría el otro.
    """
    from shared.signing import sign

    expira = int(time.time()) + int(ttl)
    token = sign(_payload(prefijo, recurso_id, expira))
    return EnlaceDescarga(path=f"{ruta}?exp={expira}&t={token}", expira_en=expira)


def verificar_ruta(prefijo: bytes, recurso_id: int, *, exp: int, token: str) -> bool:
    """``True`` si la firma es de ese dominio y ese recurso, **y** no ha caducado."""
    from shared.signing import verify

    if int(exp) < int(time.time()):
        return False
    return verify(_payload(prefijo, recurso_id, int(exp)), token)


def _payload(prefijo: bytes, recurso_id: int, expira: int) -> bytes:
    return prefijo + f"{int(recurso_id)}:{int(expira)}".encode("ascii")


@dataclass(frozen=True, slots=True)
class PoliticaAdjuntos:
    """Lo que la consola tiene que saber **antes** de que alguien elija un fichero.

    Sin esto, la pantalla solo se enteraba de que no había almacén, de que el
    fichero era grande o de que el tipo no valía después de enviar hasta 25 MiB,
    y tenía que llevar su propia copia de la lista blanca para avisar antes. Aquí
    sale de las mismas constantes que aplica :func:`validar`.
    """

    almacen_disponible: bool
    max_bytes: int
    tipos: tuple[tuple[str, tuple[str, ...]], ...]
    #: Topes del indexado (ADR-040): lo que el interruptor dice antes de activarse.
    indexado: PoliticaIndexado


def politica() -> PoliticaAdjuntos:
    """Si el entorno acepta adjuntos, cuánto cabe y qué tipos.

    No depende de la organización: la lista blanca y el tope por fichero son del
    producto, y el almacén, del despliegue. El tope por organización no se
    publica porque su ocupación cuenta también los adjuntos retirados, cuyo
    binario se conserva (v131): una cifra que no baja al borrar se leería como
    un error.
    """
    return PoliticaAdjuntos(
        almacen_disponible=get_object_store().enabled,
        max_bytes=MAX_BYTES,
        tipos=tuple(sorted(TIPOS_PERMITIDOS.items())),
        indexado=politica_indexado(),
    )


def _require_pursuit(organization_id: int, pursuit_id: int) -> None:
    if PursuitRepository().get(organization_id, pursuit_id) is None:
        raise PursuitNotFoundError("Oportunidad no encontrada.")


def listar(user_id: int, pursuit_id: int, *, organization_id: int | None = None) -> list[Adjunto]:
    """Adjuntos de la oportunidad, recientes primero."""
    with alcance_resuelto(user_id, organization_id) as (resuelta, _role):
        _require_pursuit(resuelta, pursuit_id)
        return PursuitAttachmentsRepository().list_for_pursuit(pursuit_id, organization_id=resuelta)


def obtener(
    user_id: int, attachment_id: int, *, organization_id: int | None = None
) -> Adjunto | None:
    """Un adjunto por id, resolviendo aquí la organización.

    Existe para que la ruta no importe `resolve_organization`: el repo obliga a
    que la resolución viva en un servicio o en `api/tenancy.py`, y no repartida
    por los handlers (`tests/test_organization_sql_isolation.py`).
    """
    with alcance_resuelto(user_id, organization_id) as (resuelta, _role):
        return PursuitAttachmentsRepository().get(attachment_id, organization_id=resuelta)


def _exigir_indexable(content_type: str, size_bytes: int) -> None:
    """Lanza :class:`IndexadoRechazado` si ese adjunto no puede indexarse.

    El tope de documentos no se mira aquí: lo comprueba el ``UPDATE`` del
    repositorio, que es donde no hay carrera.
    """
    vigente = politica_indexado()
    if not vigente.disponible:
        raise IndexadoRechazado("El indexado de documentos propios no está activado.")
    if content_type not in vigente.tipos:
        raise IndexadoRechazado(
            "De este tipo de fichero no se puede extraer texto: se indexan PDF, Word "
            "(.docx), OpenDocument, texto y ZIP."
        )
    if size_bytes > vigente.max_bytes:
        raise IndexadoRechazado(
            f"El fichero supera el tope para indexar ({vigente.max_bytes / (1024 * 1024):g} MiB)."
        )


def _encolar_indexado(attachment_id: int, organization_id: int) -> int:
    from services.jobs import TIPO_INDEXADO_ADJUNTO, enqueue

    # Sin deduplicar: un job ya `running` puede haber leído «sin permiso» justo
    # antes de esta reactivación, y devolverlo como equivalente dejaría el
    # adjunto «pendiente» sin nadie que lo indexe. El handler es idempotente.
    return enqueue(
        TIPO_INDEXADO_ADJUNTO,
        {"attachment_id": attachment_id},
        organization_id=organization_id,
        deduplicar=False,
    )


def marcar_indexable(
    user_id: int,
    attachment_id: int,
    *,
    indexable: bool,
    organization_id: int | None = None,
) -> Adjunto | None:
    """Levanta o baja el opt-in del RAG para UN adjunto. `viewer` no escribe.

    Levantarlo comprueba el tipo, el tamaño y el tope de la organización, deja
    el adjunto ``pending`` y encola su indexado. Bajarlo borra su texto y sus
    embeddings en la misma transacción que el permiso. Los dos cambios quedan
    en el rastro de auditoría —lo escribe el repositorio, en esa misma
    transacción (ADR-039 §3)—; repetir el mismo valor no hace nada.
    """
    with alcance_resuelto(user_id, organization_id, write=True) as (resuelta, _role):
        repo = PursuitAttachmentsRepository()
        previa = repo.get(attachment_id, organization_id=resuelta)
        if previa is None:
            return None
        cambia = bool(previa.get("indexable")) != indexable
        if cambia and indexable:
            _exigir_indexable(str(previa["content_type"]), int(previa["size_bytes"]))
        # Con todo alta, no solo si `cambia`: `previa` se leyó fuera de la
        # transacción y otro pudo retirar el permiso entre medias.
        tope = politica_indexado().max_documentos if indexable else None
        try:
            fila = repo.set_indexable(
                attachment_id,
                organization_id=resuelta,
                indexable=indexable,
                actor_user_id=user_id,
                max_indexables=tope,
            )
        except TopeDeIndexablesAlcanzado as exc:
            raise IndexadoRechazado(
                f"Tu organización ya tiene {exc.ya_indexables} documentos indexados, que es su "
                "tope. Desactiva alguno para indexar este."
            ) from exc
        if fila is None or not (cambia and indexable):
            return fila
        try:
            _encolar_indexado(attachment_id, resuelta)
        except Exception as exc:
            from services.jobs import CuotaDeJobsExcedida

            # Sin job, el adjunto diría «pendiente» para siempre: se deshace el
            # permiso (y el rastro lo dice) en vez de prometer un indexado que
            # no viene.
            repo.set_indexable(
                attachment_id,
                organization_id=resuelta,
                indexable=False,
                actor_user_id=user_id,
                motivo="cola_no_disponible",
            )
            log.warning("pursuit_attachment_indexado_no_encolado", error=str(exc)[:200])
            if isinstance(exc, CuotaDeJobsExcedida):
                raise IndexadoRechazado(str(exc)) from exc
            raise IndexadoNoDisponible(
                "No se pudo poner el documento en la cola de indexado. "
                "Vuelve a intentarlo en unos minutos."
            ) from exc
        return fila


def almacen_con_hueco(organization_id: int, size_bytes: int) -> ObjectStore:
    """El almacén, si existe y a la organización le caben ``size_bytes`` más.

    La cuota es una para los adjuntos y la biblioteca (`services/biblioteca.py`).
    Lanza :class:`AttachmentStoreUnavailable` o :class:`AttachmentTooLarge`.

    Es el rechazo temprano, antes de gastar la subida: quien decide es el alta de
    la fila, que lo repite bajo cerrojo (``max_bytes`` de los repositorios).
    """
    almacen = get_object_store()
    if not almacen.enabled:
        # Sin bucket, `NullObjectStore.put` no lanza y devolvería un adjunto que
        # no se puede descargar nunca. Aceptar la subida sería mentir.
        raise AttachmentStoreUnavailable(
            "No hay almacén de objetos configurado: los documentos propios "
            "necesitan DOCUMENT_BLOB_BUCKET o DOCUMENT_BLOB_DIR."
        )
    tope = max_bytes_por_organizacion()
    if PursuitAttachmentsRepository().ocupacion(organization_id)["bytes"] + size_bytes > tope:
        raise sin_hueco()
    return almacen


def sin_hueco() -> AttachmentTooLarge:
    """El rechazo por cuota de la organización."""
    # No invita a retirar adjuntos: desde v131 uno retirado conserva su
    # binario y sigue contando en `ocupacion`. De la biblioteca sí se borra.
    return AttachmentTooLarge(
        "La organización ha llegado a su tope de documentos "
        f"({max_bytes_por_organizacion() / (1024**3):g} GiB entre la biblioteca y los "
        "adjuntos, retirados incluidos). Borra de la biblioteca lo que ya no uses o "
        "escribe a soporte para ampliarlo."
    )


def subir(
    user_id: int,
    pursuit_id: int,
    *,
    filename: str,
    content_type: str,
    data: bytes,
    organization_id: int | None = None,
) -> Adjunto | None:
    """Valida, guarda el binario y registra la fila. ``None`` si el pursuit no es suyo.

    El orden es **binario primero, fila después**. Al revés, un fallo del bucket
    dejaría una fila apuntando a un objeto que no existe, que es lo que el
    usuario vive como una descarga rota; así, lo peor que puede pasar es un
    objeto sin fila, que `purge_keys` recoge.
    """
    # `write=True`: un `viewer` no sube ficheros, igual que no crea tareas.
    with alcance_resuelto(user_id, organization_id, write=True) as (resuelta, _role):
        _require_pursuit(resuelta, pursuit_id)
        organization_id_resuelta = resuelta

        nombre, tipo = validar(filename=filename, content_type=content_type, size_bytes=len(data))

        almacen = almacen_con_hueco(organization_id_resuelta, len(data))
        repo = PursuitAttachmentsRepository()
        huella = hashlib.sha256(data).hexdigest()
        clave = blob_key(
            organization_id=organization_id_resuelta, pursuit_id=pursuit_id, sha256=huella
        )
        almacen.put(clave, data, content_type=tipo)
        try:
            fila = repo.create(
                pursuit_id=pursuit_id,
                organization_id=organization_id_resuelta,
                blob_key=clave,
                filename=nombre,
                content_type=tipo,
                size_bytes=len(data),
                sha256=huella,
                uploaded_by_user_id=user_id,
                max_bytes=max_bytes_por_organizacion(),
            )
        except PursuitAttachmentExists:
            # El objeto ya estaba y el `put` lo ha reescrito con los mismos bytes
            # (misma huella): no hay nada que limpiar.
            raise
        except CuotaDeDocumentosSuperada as exc:
            # Otra subida ocupó el hueco mientras esta viajaba al almacén.
            almacen.delete(clave)
            raise sin_hueco() from exc
        if fila is None:
            # El pursuit no era de esta organización: el objeto que acabamos de
            # escribir no lo referencia nadie, y dejarlo sería filtrar bytes de un
            # intento rechazado en el bucket del cliente.
            almacen.delete(clave)
            return None
        log.info(
            "pursuit_attachment_subido",
            pursuit_id=pursuit_id,
            organization_id=organization_id_resuelta,
            bytes=len(data),
            content_type=tipo,
        )
        return fila


def descargar(
    user_id: int, attachment_id: int, *, organization_id: int | None = None
) -> tuple[Adjunto, bytes] | None:
    """``(fila, bytes)`` del adjunto, o ``None`` si no existe o no es suyo."""
    with alcance_resuelto(user_id, organization_id) as (resuelta, _role):
        repo = PursuitAttachmentsRepository()
        fila = repo.get(attachment_id, organization_id=resuelta)
        if fila is None:
            return None
        contenido = get_object_store().get(str(fila["blob_key"]))
        if contenido is None:
            log.warning(
                "pursuit_attachment_sin_binario",
                attachment_id=attachment_id,
                blob_key=fila["blob_key"],
            )
            return None
        return fila, contenido


def borrar(user_id: int, attachment_id: int, *, organization_id: int | None = None) -> bool:
    """Retira el adjunto de la oportunidad. ``False`` si no existía o no era suyo.

    Desde v131 el borrado es **lógico**: la fila se marca y el objeto del
    almacén **se conserva**. Lo que no se conserva es su texto indexado (v179):
    el repositorio lo borra en la misma transacción. La llamada a ``get_object_store().delete()`` que
    había aquí se retiró a propósito, no por olvido: borrar el binario haría
    irreversible lo que la marca hace reversible, y una restauración daría una
    descarga rota.

    El coste es de almacenamiento y está asumido (ADR sin escribir, decisión de
    v131): quien lo recupere será un barrido de huérfanos, que puede mirar
    ``deleted_at`` y aplicar la retención que se decida. Lo que se compra a
    cambio es que un miembro de la organización ya no pueda destruir el pliego
    anotado de otro con un clic.
    """
    with alcance_resuelto(user_id, organization_id, write=True) as (resuelta, _role):
        clave = PursuitAttachmentsRepository().delete(
            attachment_id, organization_id=resuelta, actor_user_id=user_id
        )
        if clave is None:
            return False
        log.info("pursuit_attachment_borrado", attachment_id=attachment_id, blob_conservado=True)
        return True


def purgar_organizacion(organization_id: int) -> int:
    """Borra del bucket los adjuntos y la biblioteca de una organización (ADR-030 §D).

    Se llama **antes** de borrar la organización: el `ON DELETE CASCADE` se
    lleva las filas, y sin las filas ya no habría forma de saber qué objetos
    quedaron huérfanos.
    """
    from shared.object_store import purge_keys

    # Con ámbito: la RLS de la biblioteca es estricta y sin él sus claves no salen.
    with tenant_scope(organization_id):
        claves = PursuitAttachmentsRepository().keys_de_organizacion(organization_id)
    if not claves:
        return 0
    borrados = purge_keys(claves)
    log.info(
        "pursuit_attachments_purgados",
        organization_id=organization_id,
        claves=len(claves),
        borrados=borrados,
    )
    return borrados
