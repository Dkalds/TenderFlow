"""Repository para ``documentos``/``documento_chunks`` (plan Pliegos+RAG, F6).

Metadatos + texto extraído de los adjuntos (pliegos) de una licitación —
v56 (``db/alembic/versions/v56_pg_documentos_pgvector.py`` / equivalente
SQLite en ``db/schema.py``). Ciclo de vida por fila: ``pending`` (metadatos
insertados por el parser) → ``downloaded``/``error``/``unsupported`` (F7,
descarga) → ``extracted`` (F7, texto extraído) → chunks + embeddings (F8).

``unsupported`` lo añade ``v103`` y es el estado de un adjunto cuyo formato no
sabemos leer (un ``.doc`` binario, una hoja de cálculo, un ZIP sin nada
procesable dentro). Antes caía en ``error``, mezclado con los PDF corruptos y
las descargas rotas: así no se podía medir cuánta cobertura falta por formato,
que es lo que ``formato_counts`` publica ahora en ``/analytics/quality``.

``v103`` añade también ``documentos.blob_key`` (clave del binario en
``shared/object_store.py``) y ``documento_pages.ocr``.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal, NotRequired, TypedDict

from db.database import DocumentoReferencia, connect, connect_read, now_utc_iso
from db.repositories.base import pg_vector_literal, rows_to_dicts, typed_rows
from db.sql_fragments import (
    columna_nucleo,
    columna_nucleo_sql,
    exclude_duplicados_presentacion_sql,
    instante_sql,
    iso_guard,
    param_instante_sql,
    universo_producto_sql,
)
from observability.logging import get_logger
from shared.dates import instante_utc as _instante
from shared.estados import ESTADOS_CERRADOS, abierta_sql
from shared.sistema_contratacion import BASADOS

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter
    from db.repositories.investigador import Ambito

log = get_logger(__name__)

_MAX_ERROR_DETAIL_LEN = 2000

#: Acta de la mesa de contratación. Entra en ``documentos`` como referencia
#: (``pending``) pero **no** es un pliego: ni la descarga nocturna, ni los
#: chunks, ni el RAG, ni la ficha ni la señal tecnológica la leen. La descarga y
#: la lectura de las actas las pide quien las necesita por tipo
#: (puntuaciones del acta, spec §3.3).
TIPO_ACTA: Final = "acta"

#: Tipos que forman el pliego de una licitación. Es el valor por defecto de
#: quien lee páginas (:meth:`DocumentosRepository.list_pages_by_licitacion`) o
#: descarga bajo demanda (``services.rag.fact_sheet.ensure_documents_ready``):
#: las actas hay que pedirlas por su tipo.
TIPOS_PLIEGO: Final[frozenset[str]] = frozenset({"legal", "technical", "additional"})

#: ``source_hash`` del documento que se guarda como ``additional`` sin ser un
#: anexo: el PDF del anuncio TED (el único de una convocatoria TED sin pareja).
#: El conector construye el hash con él y
#: :meth:`DocumentosRepository.list_pendientes` lo pone con el PCAP y el PPT, no
#: detrás.
PREFIJO_HASH_ANUNCIO_TED: Final = "ted-"

#: ``source_hash`` de la resolución de adjudicación que el CODICE cuelga del anuncio,
#: que PLACSP publica sin hash del contenido.
PREFIJO_HASH_ADJUDICACION: Final = "adjudicacion-"

#: Identidades que nombran el sitio del documento y no sus bytes: dos expedientes
#: pueden compartirlas, así que el binario se guarda por su SHA-256.
PREFIJOS_HASH_SIN_CONTENIDO: Final = (
    "navarra-",
    "euskadi-",
    PREFIJO_HASH_ADJUDICACION,
)

#: Servlet con el que PLACSP sirve los adjuntos de sus expedientes. Un adjunto
#: alojado en otra plataforma no depende de lo que PLACSP haya publicado.
_SERVLET_PLACSP = "/FileSystem/servlet/GetDocumentByIdServlet"

#: La pasada que escribe una fila (``documentos.origen``, v194). Una pasada solo
#: puede dar de baja lo que escribió ella; ``None`` («no se sabe») no se da de
#: baja nunca. La lista es el ``CHECK ck_documentos_origen``; ``tacrc`` sigue en él
#: aunque su conector se retiró el 2026-12-31.
Origen = Literal["placsp", "pscp", "andalucia", "navarra", "ted", "tacrc"]

#: El ``origen`` de una fila escrita antes de v194, por la forma con la que cada
#: pasada compone su identidad o su URI. El orden importa: los prefijos de hash
#: que solo pone una pasada van primero. Un adjunto alojado en la PSCP que llegó
#: por el ATOM de una agregada es de PLACSP, no de la pasada de la PSCP, que solo
#: escribe en filas ``pscp:`` y ``ted:``; y los pliegos de PLACSP que se copiaban
#: a filas ``ted:`` hasta el 2026-11-04 son de PLACSP. Medido el 2026-11-30: las
#: 183.789 filas de producción quedaban atribuidas, ninguna nula.
_ORIGEN_INFERIDO_SQL: Final = (
    "CASE "
    f"WHEN starts_with(source_hash, '{PREFIJO_HASH_ANUNCIO_TED}') THEN 'ted' "
    "WHEN starts_with(source_hash, 'navarra-') THEN 'navarra' "
    "WHEN starts_with(uri, 'https://www.juntadeandalucia.es/haciendayadministracionpublica/"
    "apl/pdc_sirec_documentacion/rest/descargar/documento/') THEN 'andalucia' "
    "WHEN starts_with(uri, 'https://contractaciopublica.cat/portal-api/descarrega-document/') "
    "AND (starts_with(licitacion_id, 'pscp:') OR starts_with(licitacion_id, 'ted:')) "
    "THEN 'pscp' "
    "WHEN starts_with(licitacion_id, 'placsp:') "
    "OR starts_with(licitacion_id, 'placsp_agregadas:') THEN 'placsp' "
    "WHEN starts_with(licitacion_id, 'ted:') AND strpos(uri, 'contrataciondelestado.es') > 0 "
    "THEN 'placsp' "
    "END"
)


def _sin_publicar_sql(doc: str = "d", lic: str = "l") -> str:
    """«PLACSP ha anunciado este documento pero todavía no lo sirve».

    El CODICE referencia el PCAP, el PPT y sus anexos desde que se publica el
    anuncio de licitación (``DOC_CN``), pero el servlet contesta
    ``500 NullPointerException`` a esos enlaces hasta que se publica el pliego
    (``DOC_CD``); en esa ventana la ficha de PLACSP tampoco los lista. Medido
    el 2026-10-04 sobre el feed vivo: de los expedientes abiertos con pliego en
    el servlet, 60 de 60 con ``DOC_CN`` y sin ``DOC_CD`` daban 500, y 100 de
    101 con ``DOC_CD`` respondían. El enlace **no cambia** cuando el pliego se
    publica: el del Banco de España (LIC-10620) daba 500 el 1 de octubre y un
    PDF el día 4, con la misma URI.

    La regla es deliberadamente estrecha, porque fuera de ella los datos no
    acompañan:

    - Solo con ``DOC_CN``. Con anuncio previo y nada más (``DOC_PIN``) hay
      expedientes cuyos documentos sí se descargaron.
    - Solo con el expediente abierto (:func:`shared.estados.abierta_sql`). Uno
      adjudicado o resuelto sin ``DOC_CD`` servía sus pliegos en 28 de 36 casos.
    - Solo si no llegamos a descargarlo: lo ya extraído lo sirvió PLACSP, y un
      hecho manda sobre una inferencia.

    ``strpos`` y no ``LIKE``: el fragmento se incrusta en consultas con
    parámetros, donde un ``%`` literal habría que duplicarlo (mismo motivo que
    en ``v88``). Las comas alrededor casan el código entero, que la lista
    oficial tiene pares como ``DOC_PIN`` / ``DOC_PIN_RTL``. El ``COALESCE``
    hace que el predicado nunca sea ``NULL``: sin ``tipos_anuncio`` (fila
    anterior a ``v138``, o un camino que no lee los anuncios) es falso, y un
    ``NOT`` delante no descarta la fila en silencio.
    """
    anuncios = f"(',' || COALESCE({lic}.tipos_anuncio, '') || ',')"
    return (
        f"({doc}.status IN ('pending', 'error') "
        f"AND strpos({doc}.uri, '{_SERVLET_PLACSP}') > 0 "
        f"AND {abierta_sql(f'{lic}.estado')} "
        f"AND strpos({anuncios}, ',DOC_CN,') > 0 "
        f"AND strpos({anuncios}, ',DOC_CD,') = 0)"
    )


#: Plazo de ofertas abierto: es cuando el pliego sirve para algo y cuando su
#: enlace sigue vivo. Sin esto competía por ``created_at`` con el backfill
#: histórico —el 2026-09-28 había 400 documentos de expedientes abiertos
#: esperando detrás de 35k pendientes, muchos de un backfill reciente—.
_PLAZO_ABIERTO_SQL: Final = "(l.fecha_limite_ts IS NOT NULL AND l.fecha_limite_ts > now())"

#: Mismos niveles que en la ficha, salvo el encaje tecnológico del Radar.
_DEMANDA_SQL: Final = (
    "CASE WHEN EXISTS (SELECT 1 FROM pursuits p WHERE p.licitacion_id = d.licitacion_id "
    "                  AND p.status = 'preparing') THEN -1 "
    "WHEN EXISTS (SELECT 1 FROM pursuits p WHERE p.licitacion_id = d.licitacion_id "
    "             AND p.status NOT IN ('won', 'lost', 'withdrawn')) THEN 0 "
    "WHEN EXISTS (SELECT 1 FROM watchlist_items w WHERE w.id_externo = d.licitacion_id) THEN 1 "
    "WHEN d.licitacion_id = ANY(%s::text[]) THEN 2 "
    f"WHEN {abierta_sql('l.estado')} AND ({_PLAZO_ABIERTO_SQL} "
    f"OR (l.fecha_limite_ts IS NULL AND {iso_guard('l.fecha_limite')} "
    "AND l.fecha_limite >= to_char(current_date, 'YYYY-MM-DD'))) THEN 4 ELSE 5 END"
)

#: Qué expedientes abiertos busca con sus reglas cada organización (``None``, una regla
#: sin organización): ``services.watchlist_rules.abiertas_por_organizacion``.
CasanRegla = Mapping[str, Collection[int | None]]


#: Detrás de ``WITH cola AS (…),``: los primeros ``LIMIT`` de la cola, sin que una
#: organización llene el lote. La cola trae ``licitacion_id``, ``demanda`` y ``puesto``, el
#: orden sin reparto y sin empates. En los niveles que dependen de alguien sale lo primero
#: de cada organización, luego lo segundo de cada una, y así; lo que quieren varias, en el
#: mejor de sus turnos. Favorito y regla comparten nivel. En el resto solo cuenta
#: ``puesto``. ``salida`` numera el resultado. Los parámetros, los de
#: :func:`parametros_de_turnos`, van detrás de los de la cola.
POR_TURNOS_SQL: Final = (
    "interes AS ("
    "  SELECT licitacion_id, organization_id, min(demanda) AS demanda, "
    "         CASE WHEN demanda = 2 THEN 1 ELSE demanda END AS nivel "
    "  FROM (SELECT licitacion_id, organization_id, "
    "               CASE WHEN status = 'preparing' THEN -1 ELSE 0 END AS demanda "
    "        FROM pursuits WHERE status NOT IN ('won', 'lost', 'withdrawn') "
    "        UNION ALL SELECT id_externo, organization_id, 1 FROM watchlist_items "
    "        UNION ALL SELECT r.licitacion_id, r.organization_id, 2 "
    "        FROM unnest(%s::text[], %s::int[]) AS r(licitacion_id, organization_id)) todo "
    "  GROUP BY 1, 2, 4"
    "), turnos AS ("
    "  SELECT puesto, min(turno) AS turno FROM ("
    "    SELECT q.puesto, row_number() OVER ("
    "      PARTITION BY i.nivel, i.organization_id ORDER BY i.demanda, q.puesto) AS turno "
    "    FROM cola q JOIN interes i ON i.licitacion_id = q.licitacion_id "
    "      AND i.nivel = CASE WHEN q.demanda = 2 THEN 1 ELSE q.demanda END) t "
    "  GROUP BY puesto"
    ") SELECT cola.*, row_number() OVER ("
    "    ORDER BY CASE WHEN demanda = 2 THEN 1 ELSE demanda END, turno, puesto) AS salida "
    "  FROM cola LEFT JOIN turnos USING (puesto) ORDER BY salida LIMIT %s"
)


def parametros_de_turnos(
    casan_regla: CasanRegla, limit: int
) -> tuple[list[str], list[int | None], int]:
    """Los parámetros que añade :data:`POR_TURNOS_SQL`."""
    pares = [(lic, org) for lic, orgs in casan_regla.items() for org in orgs]
    return [lic for lic, _ in pares], [org for _, org in pares], limit


#: Nivel de :data:`_DEMANDA_SQL` de lo que ya no está en juego. Sin vector: el
#: índice tiene que caber en memoria (v236) y ese pliego se encuentra por texto.
_FUERA_DE_JUEGO: Final = 5

#: El vector de un fragmento ``dc``. El de ``documento_chunks`` ya no se escribe:
#: vale para el asistente de los expedientes que lo tenían antes de v236.
#: shortcut: ese vector ya no se recalcula, quitar el COALESCE al cambiar de modelo.
_JOIN_VECTOR_SQL: Final = (
    "LEFT JOIN documento_vectores v "
    "ON v.documento_id = dc.documento_id AND v.chunk_index = dc.chunk_index"
)
_VECTOR_SQL: Final = "COALESCE(v.embedding::vector, dc.embedding)"
_VERSION_VECTOR_SQL: Final = "COALESCE(v.embedding_version, dc.embedding_version)"


def registrar_demanda(fase: str, niveles: Iterable[int]) -> None:
    """Distribución efectiva tras LIMIT, sin identificadores ni datos de las reglas."""
    nombres = {
        -2: "relectura",
        -1: "preparacion",
        0: "oportunidad",
        1: "favorito",
        2: "regla",
        3: "radar",
        4: "abierta",
        5: "historico",
    }
    log.info("pliegos_lote", fase=fase, seleccionados=dict(Counter(nombres[n] for n in niveles)))


def _vigente_sql() -> str:
    """«Convocatoria vigente» para quien completa documentos fuera del ATOM.

    Con el plazo de ofertas abierto (hoy incluido) o, si la fuente no lo publica
    —un anuncio previo de TED no lo tiene—, publicada en los últimos 90 días.
    Fuera de eso el pliego ya no sirve para presentarse y no compensa ir a
    buscarlo.

    Lee el plazo con :func:`columna_nucleo_sql`, no ``fecha_limite_ts`` a pelo:
    el 2026-10-02, 680 de las 1.082 convocatorias TED de producción tenían el
    texto y la sombra vacía (el backfill de ``v133`` no ha llegado), y con la
    sombra habrían contado como «sin plazo».
    """
    limite = columna_nucleo_sql("fecha_limite")
    hoy = (
        "current_date"
        if columna_nucleo("fecha_limite") == "fecha_limite_ts"
        else "to_char(current_date, 'YYYY-MM-DD')"
    )
    return f"({limite} >= {hoy} OR ({limite} IS NULL AND l.fecha_pub_d >= current_date - 90))"


def _plazo_cerca_sql(dias: int) -> str:
    limite = columna_nucleo_sql("fecha_limite")
    hasta = f"current_date + {dias}"
    if columna_nucleo("fecha_limite") != "fecha_limite_ts":
        hasta = f"to_char({hasta}, 'YYYY-MM-DD')"
    return f"({limite} < {hasta})"


def _toca_comprobar_sql(marca: str) -> str:
    """Cadencia mínima; la frecuencia real la determina el ciclo del conector."""
    return (
        f"({marca} IS NULL OR {marca} <= now() - CASE "
        f"WHEN l.estado IS DISTINCT FROM 'PUB' OR NOT {_vigente_sql()} THEN interval '72 hours' "
        f"WHEN {_plazo_cerca_sql(4)} THEN interval '4 hours' "
        f"WHEN {_plazo_cerca_sql(8)} THEN interval '12 hours' "
        "ELSE interval '24 hours' END)"
    )


#: Prefijo que ``fetch_and_extract`` pone a todo fallo de *descarga*; un fallo
#: de extracción no lo lleva.
_FALLO_DE_DESCARGA = "descarga fallida:"

#: Prefijo del ``error_detail`` que dejaba un formato sin soporte **antes** de
#: ``v103``, cuando aún no existía ``unsupported`` y todo caía en ``error``. Lo
#: escribe ``scraper/document_fetcher.py`` (``content-type no soportado: …``).
_FORMATO_SIN_SOPORTE = "content-type no soportado:"

#: Cómo empezaba el ``error_detail`` de los PDF que pypdf, el extractor hasta el
#: 2026-12-25, no podía leer y pypdfium2 sí. Los fallos de pypdfium2 empiezan de
#: otra forma o llevan «PDFium», que es lo que los distingue.
_FALLOS_DE_PYPDF = (
    "PDF cifrado — extracción",
    "PDF corrupto o ilegible:",
    # Entero: «…el máximo de texto extraíble» lo sigue escribiendo el de ahora.
    "PDF excede el máximo de 250 páginas",
    "PDF excede el tiempo máximo",
)

#: Lo que lleva el ``error_detail`` de una descarga que el cortafuegos de la
#: plataforma rechazó con su página «Request Rejected» (un 200 con HTML). Lo
#: escribe ``scraper/document_fetcher.py`` y lo busca la ficha para decirlo.
RECHAZO_DEL_CORTAFUEGOS = "el cortafuegos de la plataforma rechazó la petición"

#: Lo que lleva el ``error_detail`` de un ZIP con escaneados a los que no les llegó el
#: OCR. Lo escribe ``scraper/document_fetcher.py`` y lo busca ``reencolar_sin_texto``.
SIN_TURNO_DE_OCR = "sin turno de OCR"
#: Prefijo del ``error_detail`` de un documento ya leído que espera otra lectura con OCR.
_RELECTURA_PEDIDA = "relectura pedida; "

#: Con lo que quedaba una fila cuando el rechazo se guardaba como el documento.
_DETALLE_HTML_NO_SOPORTADO = f"{_FORMATO_SIN_SOPORTE} 'text/html'"
#: Medido el 2026-11-19 sobre las 1.855 filas con ese detalle: las 1.515 de
#: PLACSP pesan entre 1 y 300 bytes (la página de rechazo son 245), las 339 de
#: TED pesan 0 (el reto del WAF) y el único HTML de verdad, más de 2.000.
_MAX_BYTES_DE_UN_RECHAZO = 300


def normalizar_content_type(content_type: str | None) -> str:
    """Forma comparable de un content-type: sin parámetros, minúsculas y sin guiones.

    Sin guiones porque PLACSP mandaba el DOCX como
    ``application/vnd.openxmlformatsofficedocument…`` (sin el guion de
    ``openxmlformats-officedocument``), y ese tipo mal escrito es justo el que
    llevan las ~2.100 filas que el reencolado viene a recuperar. La consulta de
    :meth:`DocumentosRepository.reencolar_formatos_soportados` aplica la misma
    transformación en SQL.
    """
    return (content_type or "").split(";", 1)[0].strip().lower().replace("-", "")


#: Lo que deja escrito un fallo que vino del otro lado: el transporte fijado de
#: ``shared/outbound_http.py`` (un estado HTTP o un corte de red) y, en las
#: filas anteriores a él, el de ``requests``.
_MARCAS_DE_LA_FUENTE = ("Pinned HTTPS", "HTTPSConnectionPool")


def _fallo_achacable_a_la_fuente(error_detail: str | None) -> bool:
    """¿Falló el otro lado —la red o lo que contestó el servidor—, y no nosotros?

    El prefijo de descarga lo llevan también los rechazos de nuestras guardas
    (tamaño, SSRF), y esos no cambian por volver a pedir: un fichero de más de
    50 MB lo seguirá siendo. La lista es de lo que sí se reintenta y no de lo
    que no: así un mensaje que nadie previó se queda sin reintento en vez de
    entrar en uno.
    """
    detalle = error_detail or ""
    return detalle.startswith(_FALLO_DE_DESCARGA) and any(
        marca in detalle for marca in _MARCAS_DE_LA_FUENTE
    )


#: Cuánto se espera entre dos intentos del mismo documento: lo que llevaba dado
#: de alta cuando falló, entre un día y una semana.
_ESPERA_MINIMA = timedelta(days=1)
_ESPERA_MAXIMA = timedelta(days=7)

#: El lote es diario pero no puntual: en septiembre de 2026 arrancó entre las
#: 12:10 y las 17:05 UTC. Sin este margen, una noche que empieza antes que la
#: anterior dejaría el reintento para el día siguiente.
_HOLGURA_DEL_LOTE = timedelta(hours=6)


def _toca_reintentar_descarga(
    creado: str | None, ultimo_fallo: str | None, ahora: datetime
) -> bool:
    """¿Ha pasado ya la espera desde el último intento fallido?

    La espera crece con la edad del documento, así que los intentos se espacian
    al doble: con un lote al día, uno recién llegado se pide los días 1, 2, 4 y
    8, y de ahí en adelante una vez por semana. Un corte de red se recupera la
    noche siguiente y un enlace muerto cuesta siete peticiones en un mes, no
    treinta.

    No hay contador de intentos (sería una columna nueva): la edad al fallar
    hace sus veces. El techo de una semana es para el documento que llegó tarde
    a su primer intento; sin él esperaría lo que llevaba en cola.
    """
    alta = _instante(creado)
    fallo = _instante(ultimo_fallo)
    if alta is None or fallo is None:
        return False
    espera = min(max(fallo - alta, _ESPERA_MINIMA), _ESPERA_MAXIMA) - _HOLGURA_DEL_LOTE
    return ahora - fallo >= espera


@dataclass(frozen=True)
class DocumentoPagina:
    """Una página lógica extraída, y de dónde salió su texto.

    ``ocr=True`` significa que el texto lo transcribió ``ocrmypdf`` desde una
    imagen y no el extractor de texto del PDF. Viaja hasta ``EvidenceRef`` para
    que quien lee una cita de la ficha sepa que puede llevar erratas de
    reconocimiento; el resto del pipeline la trata igual.

    Es el tipo de entrada de :meth:`DocumentosRepository.mark_extracted`, y vive
    aquí —y no en ``scraper/``— porque quien define la forma de una fila es el
    repositorio que la escribe.
    """

    texto: str
    ocr: bool = False


def _como_pagina(pagina: str | DocumentoPagina) -> DocumentoPagina:
    """Acepta el ``list[str]`` histórico además del tipo nuevo."""
    return pagina if isinstance(pagina, DocumentoPagina) else DocumentoPagina(texto=pagina)


# Code points sustitutos (U+D800-U+DFFF): en un ``str`` solo aparecen si el
# texto se decodificó mal, y no se pueden codificar en UTF-8.
_SURROGATES = re.compile("[\ud800-\udfff]")


def _texto_para_postgres(texto: str) -> str:
    """Quita del texto extraído lo que una columna ``text`` de Postgres rechaza.

    Hay dos casos, y los dos salen de extractores de PDF con encodings rotos:
    el byte NUL (``PostgreSQL text fields cannot contain NUL (0x00) bytes``) y
    los surrogates sueltos (``'utf-8' codec can't encode character '\\udbc0'``).
    Cualquiera de los dos tumbaba el ``UPDATE`` entero, y el documento se
    quedaba ``pending`` y se reintentaba cada noche: en septiembre de 2026
    fueron 64 documentos y de 30 a 53 huecos del lote de 300.

    El NUL se elimina, en vez de sustituirse, porque casi siempre es el relleno
    de un texto UTF-16 leído como si fuera de un byte (``T\\x00e\\x00x\\x00t``)
    y lo legible es lo que queda al quitarlo. Cada surrogate pasa a U+FFFD. Las
    dos operaciones son carácter a carácter y no tocan el ``\\n`` que une las
    páginas, así que sanear las páginas y el texto agregado por separado da el
    mismo resultado que sanear el texto ya unido, y los offsets que
    :meth:`DocumentosRepository.mark_extracted` calcula sobre las páginas
    siguen cuadrando con ``texto``.
    """
    return _SURROGATES.sub("�", texto.replace("\x00", ""))


class _DocumentoExistente(TypedDict):
    """Fila de ``documentos`` que lee :meth:`DocumentosRepository.upsert_meta`."""

    id: int
    licitacion_id: str
    tipo: str
    uri: str
    filename: str | None
    source_hash: str | None
    status: str
    error_detail: str | None
    origen: str | None
    retirado: bool


class DocumentoPendiente(TypedDict):
    """Una fila de :meth:`DocumentosRepository.list_pendientes`."""

    id: int
    licitacion_id: str
    tipo: str
    uri: str
    filename: str | None
    content_type: str | None
    size_bytes: int | None
    source_hash: str | None
    blob_key: str | None
    sha256_previo: NotRequired[str]
    #: Ya se leyó y espera otra lectura (:meth:`DocumentosRepository.reencolar_sin_texto`).
    releer: NotRequired[bool]


class PaginaDocumento(TypedDict):
    """Una página de :meth:`DocumentosRepository.paginas_de`."""

    documento_id: int
    page_number: int
    texto: str
    start_offset: int
    end_offset: int
    ocr: bool


class PaginaConCita(TypedDict):
    """Página de un documento de la licitación con lo que hace falta para citarla."""

    documento_id: int
    page_number: int
    texto: str
    start_offset: int
    end_offset: int
    ocr: bool
    tipo: str
    filename: str | None
    uri: str
    comprobado_at: NotRequired[str | None]
    retirado_at: NotRequired[str | None]


class ChunkPliego(TypedDict):
    """Trozo de pliego para el contexto del asistente, en orden documental."""

    documento_id: int
    tipo: str
    filename: str | None
    chunk_index: int
    texto: str
    #: Sin página cuando la fuente no publica el desglose.
    page_number: NotRequired[int | None]


class ChunkCercano(ChunkPliego):
    """Trozo de :meth:`DocumentosRepository.search_chunks_by_embedding`."""

    embedding_version: str | None
    #: Similitud coseno (``1 - distancia``).
    score: float


class TextoDocumento(TypedDict):
    """Texto entero de un documento extraído (fallback sin chunks)."""

    id: int
    tipo: str
    filename: str | None
    texto: str
    paginas: NotRequired[list[list[int]]]


class DocumentoPorTrocear(TypedDict):
    """Documento extraído candidato a chunks (sin ellos, sin vector o con uno obsoleto).

    Sin ``texto``: un pliego pesa 100 KB de media y el lote son miles. Lo lee
    uno a uno quien lo trocea (:meth:`DocumentosRepository.get`).
    """

    id: int
    licitacion_id: str


class ChunksPorVersion(TypedDict):
    """Vectores de una ``embedding_version``."""

    version: str
    n: int


class CoberturaFormato(TypedDict):
    """Documentos de un ``content_type`` por estado (:meth:`formato_counts`)."""

    content_type: str | None
    total: int
    extracted: int
    unsupported: int
    sin_texto: int
    error: int
    pendientes: int


class DocumentoMeta(TypedDict):
    """Una fila de :meth:`DocumentosRepository.list_by_licitacion` (sin ``texto``)."""

    id: int
    tipo: str
    uri: str
    filename: str | None
    content_type: str | None
    size_bytes: int | None
    status: str
    #: Texto ISO: ``documentos.created_at`` no es ``timestamptz``.
    created_at: str
    sin_publicar: bool
    #: La última descarga la rechazó el cortafuegos (:data:`RECHAZO_DEL_CORTAFUEGOS`).
    rechazado: bool
    #: Cuándo la fuente dejó de listarlo (ISO UTC), o ``None`` si sigue vigente.
    retirado_at: str | None
    comprobado_at: NotRequired[str | None]
    listado_comprobado_at: NotRequired[str | None]
    fragmentos: NotRequired[int]
    vectores: NotRequired[int]


class VersionPliego(TypedDict):
    """Una fila de :meth:`DocumentosRepository.versiones_del_pliego`."""

    id: int
    tipo: str
    origen: str | None
    uri: str
    filename: str | None
    status: str
    sha256: str | None
    #: Texto ISO: ``documentos.created_at`` no es ``timestamptz``.
    created_at: str
    #: Cuándo la fuente dejó de listarlo (ISO UTC), o ``None`` si sigue vigente.
    retirado_at: str | None


class ConvocatoriaPscp(TypedDict):
    """Una fila de :meth:`DocumentosRepository.pscp_para_documentos`."""

    id_externo: str
    url: str | None
    condiciones_al_dia: bool
    #: Contrato basado que aún no dice de qué marco cuelga.
    falta_marco: bool


class ConvocatoriaAndalucia(TypedDict):
    """Una fila de :meth:`DocumentosRepository.andalucia_para_documentos`."""

    id_externo: str
    url: str | None


class ConvocatoriaTedSinPliegos(TypedDict):
    """Una fila de :meth:`DocumentosRepository.ted_vigentes_sin_pliegos`."""

    id_externo: str
    url: str | None
    #: La fila cuya ficha lee los pliegos: la canónica si hay pareja, la propia si no.
    destino: str
    #: La ``url`` de la canónica, o ``None`` sin pareja.
    url_destino: str | None


_SQL_DOCUMENTOS_EXISTENTES = (
    "SELECT id, licitacion_id, tipo, uri, filename, source_hash, status, error_detail, "
    "origen, retirado_at IS NOT NULL AS retirado "
    "FROM documentos WHERE licitacion_id = ANY(%s)"
)

#: ``(tipo, uri, filename, source_hash, updated_at, id)`` de un ``UPDATE``.
_FilaActualizar = tuple[str, str, str | None, str | None, str, int]
#: ``(licitacion_id, tipo, uri, filename, source_hash, origen)`` de un ``INSERT``.
_FilaInsertar = tuple[str, str, str, str | None, str | None, Origen | None]


@dataclass
class _PlanDocumentos:
    """Escrituras que necesita una licitación para quedar como dicen sus referencias."""

    updates: list[_FilaActualizar]
    updates_revive: list[_FilaActualizar]
    inserts: list[_FilaInsertar]
    intactas: list[int]
    duplicadas_en_lote: int
    #: Filas que la fuente ya no lista (solo con ``lista_completa``).
    retirar: list[int] = field(default_factory=list)
    #: Filas retiradas que la fuente vuelve a listar.
    reactivar: list[int] = field(default_factory=list)


def _planificar_documentos(
    licitacion_id: str,
    refs: list[DocumentoReferencia],
    existentes: list[_DocumentoExistente],
    ahora: str,
    origen: Origen | None = None,
    *,
    lista_completa: bool = False,
) -> _PlanDocumentos:
    """Reparte las referencias de una licitación contra sus filas existentes.

    Pura: no toca la BD. Las reglas (refresco por hash, adopción por URI o por
    tipo único, inserción y revive) están en el docstring de
    :meth:`DocumentosRepository.upsert_meta`.
    """
    por_hash = {(f["tipo"], f["source_hash"]): f for f in existentes if f["source_hash"]}
    por_uri = {f["uri"]: f for f in existentes}
    legacy_por_tipo: dict[str, list[_DocumentoExistente]] = {}
    for existente in existentes:
        if not existente["source_hash"]:
            legacy_por_tipo.setdefault(existente["tipo"], []).append(existente)
    # ``uri -> id`` de las filas vivas; se mantiene al día según se
    # planifican movimientos, para que dos referencias del mismo lote no
    # se peleen por la misma URI.
    duenio_de_uri = {f["uri"]: f["id"] for f in existentes}

    updates: list[_FilaActualizar] = []
    updates_revive: list[_FilaActualizar] = []
    intactas: list[int] = []
    inserts: list[_FilaInsertar] = []
    huerfanas: list[DocumentoReferencia] = []
    vistas_hash: set[tuple[str, str]] = set()
    vistas_uri: set[str] = set()
    # Filas ya reclamadas por una referencia de este lote: no pueden
    # volver a serlo como candidatas de la adopción por tipo único.
    filas_tocadas: set[int] = set()
    duplicadas_en_lote = 0

    def _planificar(fila: _DocumentoExistente, ref: DocumentoReferencia) -> None:
        """Encola el UPDATE de ``fila`` con los datos de ``ref``."""
        nueva_uri = ref.uri
        ocupante = duenio_de_uri.get(nueva_uri)
        if ocupante is not None and ocupante != fila["id"]:
            # Otra fila de esta licitación ya usa esa URI (el mismo
            # fichero referenciado desde dos bloques del CODICE).
            # Moverla violaría UNIQUE(licitacion_id, uri): conservamos
            # la que tiene y solo actualizamos el resto.
            log.info(
                "documentos_upsert_uri_ocupada",
                licitacion_id=licitacion_id,
                documento_id=fila["id"],
                uri=nueva_uri,
            )
            nueva_uri = fila["uri"]

        cambio_uri = nueva_uri != fila["uri"]
        if cambio_uri:
            duenio_de_uri.pop(fila["uri"], None)
            duenio_de_uri[nueva_uri] = fila["id"]
        filas_tocadas.add(fila["id"])

        if (
            not cambio_uri
            and ref.tipo == fila["tipo"]
            and ref.filename in (None, fila["filename"])
            and ref.source_hash in (None, fila["source_hash"])
        ):
            # La referencia no trae nada que la fila no tenga. Escribirla
            # solo movería ``updated_at``, que en una fila en ``error`` es
            # el momento de su último intento de descarga
            # (:func:`_toca_reintentar_descarga`): la pasada de la PSCP
            # relee las mismas fichas cada ~4 h y su espera no vencería
            # nunca.
            intactas.append(fila["id"])
            return

        revive = (
            cambio_uri
            and fila["status"] == "error"
            and (fila["error_detail"] or "").startswith(_FALLO_DE_DESCARGA)
        )
        destino = updates_revive if revive else updates
        # ``tipo`` se refresca junto al resto: la adopción por URI casa
        # solo por ``uri``, así que sin esto una fila clasificada como
        # 'legal' podría quedarse con el hash de un 'technical'. Es
        # seguro frente a ``uq_documentos_lic_tipo_hash`` porque solo se
        # llega aquí cuando ``(ref.tipo, ref.source_hash)`` no existía
        # entre las filas de la licitación.
        destino.append(
            (ref.tipo, nueva_uri, ref.filename, ref.source_hash, ahora, fila["id"]),
        )

    # ── Pasada 1: refresco por hash y adopción por URI ──────────────
    for ref in refs:
        clave_hash = (ref.tipo, ref.source_hash) if ref.source_hash else None
        if clave_hash is not None and clave_hash in vistas_hash:
            duplicadas_en_lote += 1  # el CODICE repitió la referencia
            continue
        if ref.uri in vistas_uri:
            duplicadas_en_lote += 1
            continue
        if clave_hash is not None:
            vistas_hash.add(clave_hash)
        vistas_uri.add(ref.uri)

        fila = por_hash.get(clave_hash) if clave_hash is not None else None
        if fila is None:
            candidata = por_uri.get(ref.uri)
            # Solo adoptamos si la fila no tenía identidad. Si ya tiene
            # otra distinta, el contenido cambió bajo la misma URI
            # estable: eso es un documento nuevo, no un refresco.
            if candidata is not None and not candidata["source_hash"]:
                fila = candidata
            elif candidata is not None:
                # Misma URI estable, hash distinto: el contenido cambió
                # sin cambiar el enlace. No se toca (pisar el hash
                # ataría la identidad nueva al texto ya extraído del
                # contenido viejo) ni se inserta (violaría el UNIQUE).
                log.info(
                    "documentos_upsert_hash_divergente",
                    licitacion_id=licitacion_id,
                    documento_id=candidata["id"],
                )
                # La fuente sigue listando esa URI: la fila no se da de baja.
                filas_tocadas.add(candidata["id"])
                continue

        if fila is not None:
            _planificar(fila, ref)
        else:
            huerfanas.append(ref)

    # ── Pasada 2: adopción por tipo único, o inserción ──────────────
    huerfanas_por_tipo: dict[str, list[DocumentoReferencia]] = {}
    for ref in huerfanas:
        huerfanas_por_tipo.setdefault(ref.tipo, []).append(ref)

    for tipo, refs_tipo in huerfanas_por_tipo.items():
        # Solo se adoptan filas sin contenido descargado. La adopción
        # por tipo único es una inferencia, no una prueba de identidad
        # como el hash: si la fila ya está ``extracted``, atarle una
        # identidad nueva dejaría el texto (y los chunks) del documento
        # ANTERIOR asociados al documento NUEVO, y de forma permanente
        # —la fila no volvería ni a ``list_pendientes`` (no está
        # 'pending') ni a ``list_extracted_without_chunks`` (ya tiene
        # chunks)—, así que el asistente citaría el pliego viejo
        # mientras la UI enlaza al nuevo. Excluyéndolas, la referencia
        # nueva cae a INSERT y se descarga como lo que es.
        candidatas = [
            f
            for f in legacy_por_tipo.get(tipo, [])
            if f["id"] not in filas_tocadas and f["status"] in ("pending", "error")
        ]
        # Solo cuando el mapeo es 1↔1 e inequívoco. Con dos filas legacy
        # del mismo tipo (los 637 sobrantes que dejó la rotación antes
        # de v88) no hay forma de saber cuál corresponde: se insertan y
        # las viejas quedan relegadas por el orden de list_by_licitacion.
        if len(refs_tipo) == 1 and len(candidatas) == 1 and refs_tipo[0].source_hash:
            _planificar(candidatas[0], refs_tipo[0])
            continue
        inserts.extend(
            (licitacion_id, r.tipo, r.uri, r.filename, r.source_hash, origen) for r in refs_tipo
        )

    # ── Bajas: solo lo de esta pasada, y solo si su lista es entera ──
    # Una lista vacía no da de baja nada: no distingue «no hay documentos» de
    # «la fuente no los ha enseñado esta vez».
    retirar = (
        [
            f["id"]
            for f in existentes
            if f["origen"] == origen and not f["retirado"] and f["id"] not in filas_tocadas
        ]
        if lista_completa and origen is not None and refs
        else []
    )
    reactivar = [f["id"] for f in existentes if f["retirado"] and f["id"] in filas_tocadas]

    return _PlanDocumentos(
        retirar=retirar,
        reactivar=reactivar,
        updates=updates,
        updates_revive=updates_revive,
        inserts=inserts,
        intactas=intactas,
        duplicadas_en_lote=duplicadas_en_lote,
    )


def _escribir_planes(c: _PgConnAdapter, planes: list[_PlanDocumentos]) -> None:
    """Las escrituras de varios planes, un ``executemany`` por tipo de escritura."""
    updates = [u for plan in planes for u in plan.updates]
    updates_revive = [u for plan in planes for u in plan.updates_revive]
    inserts = [i for plan in planes for i in plan.inserts]
    retirar = [i for plan in planes for i in plan.retirar]
    reactivar = [i for plan in planes for i in plan.reactivar]
    if retirar:
        # ``retirado_at IS NULL``: repetir la pasada no mueve la fecha de la baja.
        c.execute(
            "UPDATE documentos SET retirado_at = now() WHERE id = ANY(%s) AND retirado_at IS NULL",
            (retirar,),
        )
    if reactivar:
        c.execute("UPDATE documentos SET retirado_at = NULL WHERE id = ANY(%s)", (reactivar,))
    if updates:
        c.executemany(
            "UPDATE documentos SET tipo = %s, uri = %s, "
            "filename = COALESCE(%s, filename), "
            "source_hash = COALESCE(%s, source_hash), updated_at = %s WHERE id = %s",
            updates,
        )
    if updates_revive:
        c.executemany(
            "UPDATE documentos SET tipo = %s, uri = %s, "
            "filename = COALESCE(%s, filename), "
            "source_hash = COALESCE(%s, source_hash), updated_at = %s, "
            "status = 'pending', error_detail = NULL WHERE id = %s",
            updates_revive,
        )
    if inserts:
        # ``ON CONFLICT DO NOTHING`` sin árbitro: así lo absorben tanto
        # el UNIQUE de la URI como el índice de identidad de v88 si dos
        # procesos ingieren la misma licitación a la vez.
        c.executemany(
            "INSERT INTO documentos (licitacion_id, tipo, uri, filename, source_hash, origen) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            inserts,
        )


def _log_plan(licitacion_id: str, referencias: int, plan: _PlanDocumentos) -> None:
    log.info(
        "documentos_upsert",
        licitacion_id=licitacion_id,
        referencias=referencias,
        insertados=len(plan.inserts),
        refrescados=len(plan.updates),
        sin_cambios=len(plan.intactas),
        revividos=len(plan.updates_revive),
        duplicadas_en_lote=plan.duplicadas_en_lote,
        retirados=len(plan.retirar),
        reactivados=len(plan.reactivar),
    )


class DocumentosRepository:
    """Acceso a la tabla ``documentos`` (TID251: SQL nuevo solo aquí)."""

    def upsert_meta(
        self,
        licitacion_id: str,
        refs: list[DocumentoReferencia],
        *,
        origen: Origen | None = None,
        lista_completa: bool = False,
    ) -> int:
        """Inserta o refresca los metadatos de los adjuntos de una licitación.

        Idempotente, pero **por identidad de documento y no por URI** (v88). La
        distinción importa porque los enlaces de PLACSP llevan un token que la
        plataforma re-emite: hasta v88 el conflicto se resolvía sobre
        ``UNIQUE(licitacion_id, uri)``, así que el mismo pliego con token nuevo
        no era "el mismo" y cada rotación insertaba una fila más (262 grupos
        duplicados en producción). Ahora la identidad es
        ``(licitacion_id, tipo, source_hash)`` —el ``cbc:DocumentHash`` del
        CODICE, que depende del contenido y no del token—.

        Se resuelve leyendo primero las filas de la licitación y repartiendo las
        referencias en Python, en lugar de encadenar ``UPDATE``s a ciegas: hace
        falta ver el conjunto entero para no violar ``UNIQUE(licitacion_id,
        uri)`` al mover una URI y para decidir las adopciones. Son ~4 viajes por
        licitación (el ``SELECT`` más los buckets no vacíos, que psycopg
        canaliza), frente a 1 antes. Para varias licitaciones a la vez, como en
        la ingesta, :meth:`upsert_meta_batch` lo hace con un viaje por paso.

        Cuatro destinos posibles para cada referencia:

        1. **Refresco por hash** — ya existe una fila con ese
           ``(tipo, source_hash)``: se le actualiza la URI (token nuevo) y el
           nombre. El ``status`` no se toca salvo por la regla de revive de
           abajo; en particular un documento ya ``extracted`` conserva su texto,
           porque el mismo hash significa el mismo contenido.
        2. **Adopción por URI** — la fila existe con esa URI exacta pero sin
           ``source_hash`` (fila anterior a v88): se le rellena la identidad.
        3. **Adopción por tipo único** — la referencia trae hash, no casa por
           hash ni por URI, y hay **exactamente una** fila legacy de ese tipo y
           **exactamente una** referencia huérfana de ese tipo. El mapeo es
           inequívoco, así que se adopta y de paso se repara su enlace muerto.
           Sin este caso, cada re-scrape de una fila legacy con token rotado
           insertaría un duplicado — y un backfill histórico completo los
           insertaría a decenas de miles de golpe.
        4. **Inserción** — todo lo demás.

        **Revive**: si el enlace cambió y la fila estaba en ``error`` por un
        fallo de *descarga* (``error_detail`` con el prefijo
        ``descarga fallida:`` que pone ``fetch_and_extract``), vuelve a
        ``pending``. Un token nuevo es exactamente lo que arregla un 500 del
        servlet. No reviven los fallos de *extracción* —content-type no
        soportado, PDF cifrado, escaneado sin OCR—, que no llevan ese prefijo:
        con esos, un enlace nuevo da el mismo resultado y el documento entraría
        en un ciclo perpetuo de reintento consumiendo el lote diario. El fallo
        de descarga cuyo enlace **no** cambia no revive aquí: lo reintenta, con
        espera, :meth:`revivir_descargas_fallidas`.

        Una referencia que no trae nada nuevo para su fila no la escribe: volver
        a ver un documento no es actualizarlo, y ``updated_at`` se queda en el
        último cambio de verdad.

        *origen* es la pasada que llama (:data:`Origen`) y se guarda en las filas
        que inserta; una fila existente conserva el suyo.

        **Bajas** (``retirado_at``, v194). Con ``lista_completa=True`` quien
        llama afirma que *refs* es todo lo que la fuente lista hoy para esta
        licitación —leyó la fuente entera y sin error—, y las filas de **su
        mismo origen** que ninguna referencia reclama quedan retiradas: no se
        borran, dejan de leerse como pliego vigente. Tres cosas lo acotan: sin
        *origen* no se da de baja nada (una fila de otra pasada, o de origen
        desconocido, no es suya); una lista vacía tampoco (no distingue «no hay
        documentos» de «no los he visto»); y una fila retirada que la fuente
        vuelve a listar se reactiva, con o sin ``lista_completa``. Repetir la
        pasada no cambia nada: la fecha de la baja es la de la primera.

        Devuelve el número de referencias procesadas (no distingue insertadas de
        refrescadas; el detalle va al log ``documentos_upsert``).
        """
        if not refs:
            return 0
        ahora = now_utc_iso()
        with connect() as c:
            existentes = typed_rows(
                _DocumentoExistente,
                rows_to_dicts(c.execute(_SQL_DOCUMENTOS_EXISTENTES, ([licitacion_id],))),
            )
            plan = _planificar_documentos(
                licitacion_id, refs, existentes, ahora, origen, lista_completa=lista_completa
            )
            _escribir_planes(c, [plan])
            if lista_completa:
                self._marcar_listados(c, [licitacion_id])
        _log_plan(licitacion_id, len(refs), plan)
        return len(refs)

    def upsert_meta_batch(
        self,
        docs_por_lic: dict[str, list[DocumentoReferencia]],
        *,
        origen: Origen | None = None,
        lista_completa: bool = False,
    ) -> dict[str, Exception]:
        """:meth:`upsert_meta` para varias licitaciones con una conexión.

        Devuelve las licitaciones que no se pudieron escribir, con su error; las
        demás quedan escritas. Hasta 2026-10 la ingesta llamaba a
        :meth:`upsert_meta` una vez por licitación: una transacción y ~4 viajes
        a la BD cada una, cientos por flush (el bulk tardaba más de dos horas por
        mes, ``db/repositories/reproceso_lotes.py``). Ahora es un ``SELECT`` para
        todas, la misma planificación por licitación en Python y tres
        ``executemany`` para todo el lote.

        El fail-open sigue siendo **por licitación**: si la escritura conjunta
        falla, se deshace (``SAVEPOINT``) y se repite una a una, cada una en su
        propio ``SAVEPOINT``, para que una fila problemática no deje sin
        documentos al resto del lote. Un error al leer, o al abrir la conexión,
        se propaga: no hay ninguna licitación escrita de la que presumir.
        """
        pendientes = {lic: refs for lic, refs in docs_por_lic.items() if refs}
        if not pendientes:
            return {}

        ahora = now_utc_iso()
        fallos: dict[str, Exception] = {}
        with connect() as c:
            existentes: dict[str, list[_DocumentoExistente]] = {lic: [] for lic in pendientes}
            for fila in typed_rows(
                _DocumentoExistente,
                rows_to_dicts(c.execute(_SQL_DOCUMENTOS_EXISTENTES, (list(pendientes),))),
            ):
                existentes[fila["licitacion_id"]].append(fila)

            planes: dict[str, _PlanDocumentos] = {}
            for lic, refs in pendientes.items():
                try:
                    planes[lic] = _planificar_documentos(
                        lic, refs, existentes[lic], ahora, origen, lista_completa=lista_completa
                    )
                except Exception as exc:
                    log.warning("documentos_upsert_plan_fallido", licitacion_id=lic, exc_info=True)
                    fallos[lic] = exc

            c.execute("SAVEPOINT documentos_lote")
            try:
                _escribir_planes(c, list(planes.values()))
            except Exception:
                # No es un fallo todavía: se repite una a una para aislar la que
                # lo provocó. Se registra para que el camino lento se vea.
                log.warning("documentos_upsert_lote_reintento", n=len(planes), exc_info=True)
                c.execute("ROLLBACK TO SAVEPOINT documentos_lote")
                for lic, plan in list(planes.items()):
                    c.execute("SAVEPOINT documentos_uno")
                    try:
                        _escribir_planes(c, [plan])
                    except Exception as exc:
                        log.warning(
                            "documentos_upsert_licitacion_fallida", licitacion_id=lic, exc_info=True
                        )
                        c.execute("ROLLBACK TO SAVEPOINT documentos_uno")
                        fallos[lic] = exc
                        del planes[lic]
                    else:
                        c.execute("RELEASE SAVEPOINT documentos_uno")
            else:
                c.execute("RELEASE SAVEPOINT documentos_lote")
            if lista_completa or origen == "andalucia":
                self._marcar_listados(c, list(planes))

        for lic, plan in planes.items():
            _log_plan(lic, len(pendientes[lic]), plan)
        return fallos

    @staticmethod
    def _marcar_listados(c: _PgConnAdapter, ids: list[str]) -> None:
        c.execute(
            "UPDATE licitaciones SET documentos_comprobado_at = clock_timestamp() "
            "WHERE id_externo = ANY(%s)",
            (ids,),
        )

    def navarra_para_revalidar(
        self, *, limit: int, licitaciones: Sequence[str] | None = None
    ) -> list[DocumentoPendiente]:
        """Máximo ocho binarios por ciclo, sin actas, cerrados ni retirados."""
        if limit <= 0:
            return []
        with connect_read() as c:
            cur = c.execute(
                "SELECT d.id, d.licitacion_id, d.tipo, d.uri, d.filename, d.content_type, "
                "d.size_bytes, d.source_hash, d.blob_key, d.sha256 AS sha256_previo "
                "FROM documentos d JOIN licitaciones l ON l.id_externo = d.licitacion_id "
                "WHERE d.origen = 'navarra' AND d.retirado_at IS NULL AND d.tipo <> 'acta' "
                "AND d.sha256 IS NOT NULL AND d.status IN ('extracted', 'sin_texto', 'unsupported') "
                "AND (%s OR d.licitacion_id = ANY(%s)) AND l.estado = 'PUB' "
                f"AND {_vigente_sql()} AND {_toca_comprobar_sql('d.comprobado_at')} "
                f"ORDER BY {_plazo_cerca_sql(4)} DESC NULLS LAST, d.comprobado_at NULLS FIRST, "
                "d.id LIMIT %s",
                (licitaciones is None, list(licitaciones or ()), min(limit, 8)),
            )
            return typed_rows(DocumentoPendiente, rows_to_dicts(cur))

    def comprobar_navarra(self, documento_id: int, previo: str, actual: str) -> int | None:
        """CAS: una lectura concurrente no puede retirar dos veces la misma versión."""
        with connect() as c:
            if previo == actual:
                fila = c.execute(
                    "UPDATE documentos SET comprobado_at = now() WHERE id = %s AND sha256 = %s "
                    "AND retirado_at IS NULL AND origen = 'navarra' RETURNING id",
                    (documento_id, previo),
                ).fetchone()
                return documento_id if fila else None
            # Los UNIQUE de URI y de identidad incluyen las bajas. El fragmento
            # no viaja al servidor; se conservan id, páginas, chunks y blob anteriores.
            fila = c.execute(
                "SELECT licitacion_id, tipo, uri, filename, source_hash FROM documentos "
                "WHERE id = %s AND sha256 = %s AND retirado_at IS NULL "
                "AND origen = 'navarra' FOR UPDATE",
                (documento_id, previo),
            ).fetchone()
            if not fila:
                return None
            c.execute(
                "UPDATE documentos SET retirado_at = now(), uri = uri || '#tf-version-' || id, "
                "source_hash = source_hash || '#tf-version-' || id WHERE id = %s",
                (documento_id,),
            )
            nueva = c.execute(
                "INSERT INTO documentos (licitacion_id, tipo, uri, filename, source_hash, origen, "
                "comprobado_at, sha256) VALUES (%s, %s, %s, %s, %s, 'navarra', now(), %s) "
                "RETURNING id",
                (*fila, actual),
            ).fetchone()
            assert nueva is not None
            return int(nueva[0])

    def revivir_descargas_fallidas(self) -> int:
        """Devuelve a ``pending`` las descargas fallidas a las que les toca otro intento.

        El revive de :meth:`upsert_meta` exige que cambie la URI. Deja fuera el
        corte de red y el enlace del servlet que vuelve a responder con la misma
        URI: el 2026-10-04, 10 de los 27 expedientes abiertos con documentos en
        error de descarga respondían ya 200. Sin este método, esos fallos eran
        definitivos.

        Lo llama el lote nocturno antes de elegir sus documentos, no la ingesta.
        La re-emisión del expediente no sirve de disparador. Medidas 62 pasadas
        de la ingesta (2026-09-18 a 2026-10-04): el 55 % de los expedientes del
        ATOM salió en una sola y ninguno en más de 7, así que la mayoría de los
        fallos no tendría segunda oportunidad; y la pasada de la PSCP relee las
        mismas fichas cada vez (68 expedientes en 5 de 5), así que los suyos la
        tendrían todas las noches.

        Tres condiciones, y las tres acotan:

        - El fallo vino de la fuente (:func:`_fallo_achacable_a_la_fuente`).
        - El plazo de ofertas sigue abierto y el expediente no está cerrado. Es
          el mismo «plazo abierto» que pone estas filas al principio de
          :meth:`list_pendientes`, y lo que da fin a los reintentos: sin fecha
          límite no se revive.
        - Ha vencido la espera (:func:`_toca_reintentar_descarga`).

        Devuelve cuántas filas ha revivido.
        """
        ahora = datetime.now(UTC)
        with connect() as c:
            cur = c.execute(
                "SELECT d.id, d.created_at, d.updated_at, d.error_detail "
                "FROM documentos d "
                "JOIN licitaciones l ON l.id_externo = d.licitacion_id "
                "WHERE d.status = 'error' AND d.retirado_at IS NULL "
                # ``starts_with`` y no ``LIKE``: sin comodines que escapar.
                f"AND starts_with(d.error_detail, '{_FALLO_DE_DESCARGA}') "
                f"AND {abierta_sql('l.estado')} "
                "AND l.fecha_limite_ts > now()"
            )
            candidatas = rows_to_dicts(cur)
            ids = [
                int(fila["id"])
                for fila in candidatas
                if _fallo_achacable_a_la_fuente(fila["error_detail"])
                and _toca_reintentar_descarga(fila["created_at"], fila["updated_at"], ahora)
            ]
            if ids:
                marcadores = ", ".join(["%s"] * len(ids))
                c.execute(
                    "UPDATE documentos SET status = 'pending', error_detail = NULL, "
                    # ``status = 'error'`` otra vez: entre el SELECT y el UPDATE la
                    # ficha bajo demanda pudo haberlo extraído.
                    f"updated_at = %s WHERE status = 'error' AND id IN ({marcadores})",
                    (now_utc_iso(), *ids),
                )
        log.info("documentos_descargas_revividas", candidatas=len(candidatas), revividas=len(ids))
        return len(ids)

    def list_pendientes(
        self, limit: int = 100, *, casan_regla: CasanRegla | None = None
    ) -> list[DocumentoPendiente]:
        """Documentos con ``status='pending'``, priorizados por relevancia.

        Delante de todos, las relecturas pedidas (``releer``): no están ``pending``
        porque su texto se sigue usando (:meth:`reencolar_sin_texto`), son pocas y
        alguien las lanzó a mano.

        El backlog (155.000 documentos el 2026-11-09, 89.000 de ellos
        ``additional``) se drena por lotes diarios pequeños frente al feed
        PLACSP diario, así que el orden decide qué se procesa primero:
        0. En preparación, otras oportunidades abiertas, favoritos y coincidencias
           de alertas activas, por turnos de organización (:data:`POR_TURNOS_SQL`),
           y demás expedientes abiertos con plazo.
        1. PCAP y PPT (``legal``, ``technical``) antes que los anexos
           (``additional``): son lo que se lee, se busca y alimenta la ficha.
           El anuncio TED es ``additional`` sin ser un anexo
           (:data:`PREFIJO_HASH_ANUNCIO_TED`) y va con ellos. Lo de 0 entra
           entero, anexos incluidos. Así una licitación puede bajar el pliego
           noches antes que sus anexos: la señal de tecnología la vuelve a
           puntuar cuando llegan
           (``TecnologiaPliegoRepository.list_licitaciones_pending_signal``).
        2. Licitaciones con ``tecnologia`` (keyword match en título) o
           ``ml_tecnologias`` (clasificador) no vacíos van primero -- son las
           que la categorización necesita antes de nada.
        3. Dentro de cada grupo, más recientes primero: los enlaces de PLACSP
           usan tokens rotativos que caducan (~82% de los antiguos), así que
           el backlog viejo tiene tasa de error de descarga alta y queda al
           final -- newest-first evita gastar el lote diario en URIs muertas.

        Quedan fuera los documentos que PLACSP ha anunciado sin publicarlos
        todavía (:func:`_sin_publicar_sql`). Son justo los que el orden pondría
        primero —plazo abierto, recién llegados— y todos contestan 500: cada
        uno gastaba cuatro reintentos, acababa en ``error`` sin nada que lo
        reviviera (el enlace no cambia al publicarse el pliego) y, con cinco
        seguidos, abría el circuito de PLACSP y el resto del lote se saltaba
        (255 documentos el 2026-10-01, 139 el 2026-09-28). No se pierden: siguen
        ``pending`` y entran solos cuando la re-emisión del expediente trae el
        ``DOC_CD`` o cuando el expediente se cierra.

        Quedan fuera las actas de la mesa (``tipo='acta'``): no son pliego y
        solo se descargan cuando alguien las pide por su tipo, no en la pasada
        nocturna (spec de las puntuaciones del acta, §3.3).
        """
        casan_regla = casan_regla or {}
        cola = (
            "SELECT id, licitacion_id, demanda, row_number() OVER (ORDER BY demanda, "
            "  pliego DESC, tecnologia DESC, ml DESC, created_at DESC, id DESC) AS puesto "
            "FROM (SELECT d.id, d.licitacion_id, d.created_at, "
            # PCAP y PPT antes que anexos: con un lote por noche, el
            # 2026-11-09 esperaban 66.000 detrás de una cola que los
            # mezclaba con 89.000 `additional` por fecha de alta.
            "  (d.tipo IN ('legal', 'technical') "
            "   OR starts_with(coalesce(d.source_hash, ''), %s)) AS pliego, "
            "  (l.tecnologia IS NOT NULL AND l.tecnologia != '') AS tecnologia, "
            "  (l.ml_tecnologias IS NOT NULL AND l.ml_tecnologias != '') AS ml, "
            # La relectura pedida es un nivel aparte, sin organización: no entra en turnos.
            f"  CASE WHEN starts_with(d.error_detail, '{_RELECTURA_PEDIDA}') THEN -2 "
            f"   ELSE {_DEMANDA_SQL} END AS demanda "
            "  FROM documentos d "
            "  JOIN licitaciones l ON l.id_externo = d.licitacion_id "
            "  WHERE (d.status = 'pending' "
            f"  OR starts_with(d.error_detail, '{_RELECTURA_PEDIDA}')) "
            # Las actas no se descargan en la pasada nocturna (spec §3.3), ni
            # lo que la fuente ya retiró.
            "  AND d.tipo <> 'acta' AND d.retirado_at IS NULL "
            f"  AND NOT {_sin_publicar_sql()}) candidatos"
        )
        with connect_read() as c:
            cur = c.execute(
                # ``blob_key``/``source_hash`` viajan con la fila porque el
                # fetcher los necesita en el camino de fallo (recuperar el
                # binario del almacén) y en el de éxito (calcular la clave), y
                # una consulta extra por documento multiplicaría por dos los
                # viajes del lote.
                "SELECT d.id, d.licitacion_id, d.tipo, d.uri, d.filename, "
                "d.content_type, d.size_bytes, d.source_hash, d.blob_key, lote.demanda, "
                "lote.demanda = -2 AS releer "
                f"FROM (WITH cola AS ({cola}), {POR_TURNOS_SQL}) lote "
                "JOIN documentos d ON d.id = lote.id ORDER BY lote.salida",
                (
                    PREFIJO_HASH_ANUNCIO_TED,
                    list(casan_regla),
                    *parametros_de_turnos(casan_regla, max(1, min(int(limit), 10_000))),
                ),
            )
            rows = rows_to_dicts(cur)
            registrar_demanda("descarga", [r.pop("demanda") for r in rows])
            return typed_rows(DocumentoPendiente, rows)

    def list_pendientes_de(
        self, licitacion_ids: Sequence[str], limit: int = 60
    ) -> list[DocumentoPendiente]:
        """Documentos ``pending`` de esas licitaciones, el PCAP y el PPT por delante.

        Lo que la ingesta descarga en la misma pasada en que lo registra
        (``scraper.documentos_plataforma.descargar_pliegos``). Mismas
        exclusiones que :meth:`list_pendientes`: ni actas ni lo que PLACSP
        anuncia sin publicar. Primero los dos pliegos de **todas** y luego los
        anexos, por orden de alta: con el presupuesto corto, cada expediente
        se queda con su pliego antes de que ninguno baje un anexo.

        Solo lo que nunca se ha bajado (``fetched_at``): un ``pending`` que ya
        se descargó es un escaneado que la ingesta, sin OCR, devolvió a la cola
        (:meth:`reencolar_escaneado`), o uno reencolado a mano. Son del lote
        nocturno; aquí se bajarían otra vez en cada pasada para nada.
        """
        if not licitacion_ids:
            return []
        with connect_read() as c:
            cur = c.execute(
                "SELECT d.id, d.licitacion_id, d.tipo, d.uri, d.filename, "
                "d.content_type, d.size_bytes, d.source_hash, d.blob_key "
                "FROM documentos d "
                "JOIN licitaciones l ON l.id_externo = d.licitacion_id "
                "WHERE d.licitacion_id = ANY(%s) AND d.status = 'pending' "
                "AND d.fetched_at IS NULL AND d.tipo <> 'acta' AND d.retirado_at IS NULL "
                f"AND NOT {_sin_publicar_sql()} "
                "ORDER BY (d.tipo IN ('legal', 'technical')) DESC, d.id "
                "LIMIT %s",
                (list(licitacion_ids), max(1, min(int(limit), 1000))),
            )
            return typed_rows(DocumentoPendiente, rows_to_dicts(cur))

    def con_pliego_a_mano(self, licitacion_ids: Sequence[str]) -> set[str]:
        """Las de esas licitaciones con algún pliego leído ya, o por bajar y publicado.

        Es a las que se les puede pedir la ficha ahora. Mismas exclusiones que
        :meth:`list_pendientes_de`: pedirla sin pliego dejaría una ficha
        ``failed`` por algo que no es un fallo.
        """
        if not licitacion_ids:
            return set()
        with connect_read() as c:
            filas = c.execute(
                "SELECT DISTINCT d.licitacion_id "
                "FROM documentos d "
                "JOIN licitaciones l ON l.id_externo = d.licitacion_id "
                "WHERE d.licitacion_id = ANY(%s) "
                "AND d.tipo <> 'acta' AND d.retirado_at IS NULL "
                "AND (d.status = 'extracted' OR (d.status = 'pending' "
                f"AND d.fetched_at IS NULL AND NOT {_sin_publicar_sql()}))",
                (list(licitacion_ids),),
            ).fetchall()
        return {str(fila[0]) for fila in filas}

    def list_by_licitacion(
        self,
        licitacion_id: str,
        limit: int | None = None,
        offset: int = 0,
        *,
        incluir_retirados: bool = False,
        con_cobertura: bool = False,
    ) -> list[DocumentoMeta]:
        """Metadatos de los documentos de una licitación, para mostrarlos en el
        detalle de la UI (bloque "Documentos") y para el contexto del asistente
        IA. Excluye ``texto`` (puede ser muy pesado y solo lo usa el pipeline
        RAG internamente).

        Orden: pliego administrativo → técnico → adicional (el mismo criterio
        documental que ya usan ``list_chunks_by_licitacion`` y
        ``list_textos_by_licitacion``) y, dentro de cada tipo, **el más reciente
        primero**. Ese ``DESC`` no es cosmético: los enlaces de PLACSP llevan
        token rotativo y hasta que ``upsert_meta`` supo refrescar por
        ``source_hash`` cada rotación insertaba una fila nueva, así que un
        ``created_at`` ascendente enseñaba primero la copia más vieja, que es
        justo la que ya ha caducado. ``id`` desempata las filas de un mismo
        lote, cuyo ``created_at`` es idéntico.

        Cada fila lleva ``sin_publicar``: PLACSP la ha anunciado pero todavía
        no la sirve (:func:`_sin_publicar_sql`). Con él la ficha no ofrece un
        enlace que contesta 500 y la extracción bajo demanda no lo intenta. El
        ``LEFT JOIN`` conserva el contrato de antes —documentos de una
        licitación que no está en ``licitaciones``—; sin fila no hay anuncios
        que leer y la marca sale falsa.

        Los retirados por la fuente (``retirado_at``, v194) no salen: quien lee
        esta lista para el asistente o la ficha estructurada no debe ver un
        pliego sustituido. Con ``incluir_retirados`` salen al final, con su
        fecha de baja: es lo que pide el bloque «Documentos», que los enseña
        aparte, y lo que resuelve la cita de una ficha hecha antes de la baja.

        ``limit=None`` conserva el listado completo para llamadores internos
        como ``fact_sheet``; la ruta HTTP pasa un techo explícito.
        """
        columnas = join = ""
        if con_cobertura:
            columnas = ", cobertura.fragmentos, cobertura.vectores "
            join = (
                "LEFT JOIN LATERAL (SELECT count(*) AS fragmentos, "
                f"count({_VECTOR_SQL}) AS vectores "
                f"FROM documento_chunks dc {_JOIN_VECTOR_SQL} "
                "WHERE dc.documento_id = d.id) cobertura ON true "
            )
        sql = (
            "SELECT d.id, d.tipo, d.uri, d.filename, d.content_type, d.size_bytes, "
            f"d.status, d.created_at, {_sin_publicar_sql()} AS sin_publicar, "
            "to_char(l.documentos_comprobado_at AT TIME ZONE 'UTC', "
            '\'YYYY-MM-DD"T"HH24:MI:SS"Z"\') AS listado_comprobado_at, '
            "to_char(d.comprobado_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') "
            "AS comprobado_at, "
            "(d.status = 'error' AND strpos(d.error_detail, %s) > 0) IS TRUE AS rechazado, "
            "to_char(d.retirado_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') "
            f"AS retirado_at {columnas} "
            "FROM documentos d "
            "LEFT JOIN licitaciones l ON l.id_externo = d.licitacion_id "
            f"{join}"
            "WHERE d.licitacion_id = %s AND (%s OR d.retirado_at IS NULL) "
            "ORDER BY d.retirado_at IS NOT NULL, "
            "CASE d.tipo WHEN 'legal' THEN 0 WHEN 'technical' THEN 1 ELSE 2 END, "
            f"{instante_sql('documentos', 'created_at', 'd')} DESC, d.id"
        )
        params: list[object] = [RECHAZO_DEL_CORTAFUEGOS, licitacion_id, incluir_retirados]
        if limit is not None:
            sql += " LIMIT %s OFFSET %s"
            params.extend([max(1, int(limit)), max(0, int(offset))])
        elif offset > 0:
            sql += " OFFSET %s"
            params.append(int(offset))
        with connect_read() as c:
            cur = c.execute(sql, tuple(params))
            return typed_rows(DocumentoMeta, rows_to_dicts(cur))

    def ted_vigentes_sin_documentos(self, limit: int = 300) -> list[str]:
        """Convocatorias TED vigentes, sin pareja confirmada y sin ningún documento.

        Son las que reciben el PDF de su anuncio como documento propio
        (``scraper.documentos_plataforma.completar_documentos_ted``). «Vigente»
        es :func:`_vigente_sql`. La pareja ``confirmed`` se excluye porque su
        ficha lee los pliegos de la canónica; una ``pending`` no, porque puede
        ser otro contrato y entonces el anuncio es lo único que la describe.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT l.id_externo FROM licitaciones l "
                "WHERE l.fuente = 'ted' AND l.estado IN ('PUB', 'PRE') "
                f"AND {_vigente_sql()} "
                "AND NOT EXISTS (SELECT 1 FROM licitaciones_duplicados x "
                "    WHERE x.licitacion_id = l.id_externo AND x.status = 'confirmed') "
                "AND NOT EXISTS (SELECT 1 FROM documentos d WHERE d.licitacion_id = l.id_externo) "
                "ORDER BY l.fecha_pub_d DESC NULLS LAST, l.id_externo "
                "LIMIT %s",
                (max(1, min(int(limit), 1000)),),
            )
            return [str(fila[0]) for fila in cur.fetchall()]

    def ted_vigentes_sin_pliegos(self, limit: int = 100) -> list[ConvocatoriaTedSinPliegos]:
        """Convocatorias TED vigentes cuya ficha no enseña ningún pliego.

        Las que van a pedirlos al portal de origen
        (``scraper.documentos_plataforma.completar_pliegos_ted_en_origen``). La
        ficha de un aviso lee los documentos de ``destino``: su canónica si
        tiene pareja ``confirmed`` (``services.dedupe.expediente_del_pliego``),
        él mismo si no. «Sin pliegos» es que ``destino`` no tiene más documento
        que el anuncio TED (:data:`PREFIJO_HASH_ANUNCIO_TED`): con pareja o sin
        ella, y la pareja puede ser una agregada navarra o riojana, que llegan
        sin documentos. Solo ``PUB``: un anuncio previo no tiene pliegos.

        También vuelven las que solo tienen anexos o pliegos del portal:
        pueden publicar el PCAP después del DEUC o rectificarlo.

        Unas decenas de filas sobre ``idx_lic_fuente``; la pareja es a lo sumo
        una (``licitacion_id`` es la clave de ``licitaciones_duplicados``).
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT l.id_externo, l.url, COALESCE(x.canonical_id, l.id_externo) AS destino, "
                "CASE WHEN x.canonical_id IS NOT NULL THEN destino.url END AS url_destino "
                "FROM licitaciones l "
                "LEFT JOIN licitaciones_duplicados x "
                "    ON x.licitacion_id = l.id_externo AND x.status = 'confirmed' "
                "JOIN licitaciones destino ON destino.id_externo = COALESCE(x.canonical_id, l.id_externo) "
                "WHERE l.fuente = 'ted' AND l.estado = 'PUB' "
                f"AND {_vigente_sql()} "
                f"AND {_toca_comprobar_sql('destino.documentos_comprobado_at')} "
                "AND NOT EXISTS (SELECT 1 FROM documentos d "
                "    WHERE d.licitacion_id = COALESCE(x.canonical_id, l.id_externo) "
                "    AND d.retirado_at IS NULL AND d.tipo IN ('legal', 'technical') "
                "    AND COALESCE(d.origen, '') NOT IN ('navarra', 'andalucia')) "
                f"ORDER BY {_plazo_cerca_sql(4)} DESC NULLS LAST, "
                "destino.documentos_comprobado_at NULLS FIRST, l.fecha_pub_d DESC NULLS LAST, "
                "l.id_externo "
                "LIMIT %s",
                (max(1, min(int(limit), 1000)),),
            )
            return typed_rows(ConvocatoriaTedSinPliegos, rows_to_dicts(cur))

    def ted_con_pliegos_en_cola(self, prefijos_uri: Sequence[str], limit: int = 100) -> list[str]:
        """Expedientes de convocatorias TED vigentes con pliegos del portal de origen sin bajar.

        Lo que una pasada registró y no llegó a descargar
        (``scraper.documentos_plataforma.descargar_pliegos``): con un adjunto
        escrito pueden no salir aún en :meth:`ted_vigentes_sin_pliegos`, y sin esto
        esperaban al lote nocturno detrás de toda su cola. Devuelve el
        ``destino`` de cada aviso, como aquel.

        Se reconocen por dónde bajan, no por quién los escribió: entran también
        los de una agregada andaluza emparejada que registró su propio conector
        (``completar_documentos_andalucia``), que son los pliegos de esa misma
        convocatoria TED. «Sin bajar» es ``pending`` y sin ``fetched_at``, como
        en :meth:`list_pendientes_de`.

        *prefijos_uri* son literales (``https://host/``): van a un ``LIKE``, y
        un ``_`` o un ``%`` dentro casarían de más. Mismo recorrido que
        :meth:`ted_vigentes_sin_pliegos`, por ``idx_lic_fuente``.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT DISTINCT COALESCE(x.canonical_id, l.id_externo) AS destino "
                "FROM licitaciones l "
                "LEFT JOIN licitaciones_duplicados x "
                "    ON x.licitacion_id = l.id_externo AND x.status = 'confirmed' "
                "WHERE l.fuente = 'ted' AND l.estado = 'PUB' "
                f"AND {_vigente_sql()} "
                "AND EXISTS (SELECT 1 FROM documentos d "
                "    WHERE d.licitacion_id = COALESCE(x.canonical_id, l.id_externo) "
                "    AND d.status = 'pending' AND d.fetched_at IS NULL "
                "    AND d.uri LIKE ANY(%s)) "
                "ORDER BY destino LIMIT %s",
                ([f"{prefijo}%" for prefijo in prefijos_uri], max(1, min(int(limit), 1000))),
            )
            return [str(fila[0]) for fila in cur.fetchall()]

    def pscp_para_documentos(
        self, limit: int = 200, *, dias_refresco: int = 21, dias_cambio: int | None = 7
    ) -> list[ConvocatoriaPscp]:
        """Expedientes tecnológicos de la PSCP cuya ficha toca leer.

        ``condiciones_al_dia`` dice si sus criterios, solvencia o garantía, que
        salen de la misma ficha, se leyeron después del último cambio en origen.
        De un expediente cerrado basta con que estén: lo que cambia es su fase,
        no lo que pedía el anuncio. ``falta_marco`` dice si es un contrato basado
        sin ``marco_ref``, que sale de la misma ficha.

        Vigentes (``PUB`` con plazo, :func:`_vigente_sql`): las que no tienen
        documentos o no tienen las condiciones al día y, de las demás, las
        publicadas en los últimos *dias_refresco* días: en ese margen llegan las
        rectificaciones de pliegos y el anuncio TED que la ficha cita, que es
        con lo que se empareja el aviso TED
        (``services.dedupe.marcar_republicaciones_ted``).

        El resto (plazo vencido, evaluación, adjudicación, formalización,
        ejecución, anulación), solo si le falta alguna de esas cosas y no tiene
        pareja ``confirmed``, cuya ficha lee los pliegos de la canónica
        (``services.dedupe.expediente_del_pliego``). Hasta el 2026-11-09 no se
        leían: de lo publicado en 2026 tenían documentos el 0,2 % de los
        resueltos y el 0,7 % de los adjudicados, frente al 71 % y el 49 % de
        PLACSP, que los trae en el ATOM en cualquier fase. Entran los que
        cambiaron en origen (``fecha_actualizacion_fuente``, el ``:updated_at``
        de Socrata) en los últimos *dias_cambio* días: un expediente sin anuncio
        en la plataforma no tiene pliegos, y sin ventana se releería en cada
        pasada. Con ``None`` entran todos: es el barrido de
        ``scripts/backfill_documentos_pscp.py``. Las agregadas, los anuncios
        previos y las consultas preliminares no tienen pliego y no entran: el
        2026-11-09, 16 fichas agregadas de 16 tenían una sola fase y ningún
        documento.

        Las vigentes primero, sin documentos delante y después sin condiciones al
        día: el presupuesto no da para releer las recientes y además llegar a las
        que faltan. Detrás, las cerradas: los basados sin marco delante, porque las que
        no tienen pliegos siguen siendo candidatas y taparían el barrido, y de la que
        cambió más recientemente a la más antigua. Ese orden protege el
        refresco de las vigentes: un retoque masivo del dataset (el 2026-07-13
        movió el ``:updated_at`` de 79.435 filas PSCP) mete en la ventana miles
        de cerradas, que así solo se llevan lo que sobre del presupuesto.

        El corte es el universo del listado
        (:func:`db.sql_fragments.universo_producto_sql`): el tecnológico **más**
        lo que la puerta de PSCP guarda solo por su CPV (``inclusion_reason =
        'cpv_ti_universe'``, ``scraper.connectors.pscp.INCLUSION_CPV_TI``). Su
        anuncio TED entra también por CPV: el 2026-10-02 eran 48 de las 122
        convocatorias vigentes, y sin leer su ficha el aviso TED se quedaba sin
        pliegos. Leer la de un contrato de limpieza no serviría a nadie.
        """
        reciente = "TRUE"
        desde: tuple[str, ...] = ()
        if dias_cambio is not None:
            # shortcut: una cerrada sin anuncio, o cuyo anuncio no trae condiciones,
            # se relee en cada pasada (cada 4 h) durante dias_cambio días; cambiarlo
            # por una marca de fase leída cuando se guarden también las actas de PSCP.
            cambio = instante_sql("licitaciones", "fecha_actualizacion_fuente", "l")
            reciente = f"COALESCE({cambio} >= {param_instante_sql()}, FALSE)"
            desde = ((datetime.now(UTC) - timedelta(days=max(0, int(dias_cambio)))).isoformat(),)
        # Sin plazo ni fecha, `_vigente_sql` es NULL: la fila se perdería de las dos ramas.
        vigente = f"COALESCE(l.estado = 'PUB' AND {_vigente_sql()}, FALSE)"
        # Las dos fechas son ISO en UTC, así que se comparan como texto.
        al_dia = " OR ".join(
            f"EXISTS (SELECT 1 FROM {tabla} k WHERE k.licitacion_id = l.id_externo "
            f"AND (NOT {vigente} "
            "     OR k.fecha_extraccion >= COALESCE(l.fecha_actualizacion_fuente, '')))"
            for tabla in (
                "licitacion_criterios_adjudicacion",
                "licitacion_solvencia",
                "licitacion_garantias",
            )
        )
        with connect_read() as c:
            cur = c.execute(
                "SELECT l.id_externo, l.url, l.condiciones_al_dia, l.falta_marco FROM ("
                "  SELECT l.id_externo, l.url, l.fecha_pub_d, l.fecha_actualizacion_fuente, "
                f"  {_plazo_cerca_sql(8)} AS cerca, "
                f"  {_toca_comprobar_sql('l.documentos_comprobado_at')} AS toca, "
                f"  {vigente} AS vigente, "
                f"  {reciente} AS reciente, "
                # Un acta (``scraper.actas_plataforma``) no es un pliego: no lo da por leído.
                "  NOT EXISTS (SELECT 1 FROM documentos d "
                "      WHERE d.licitacion_id = l.id_externo AND d.tipo <> 'acta') AS sin_documentos, "
                f"  ({al_dia}) AS condiciones_al_dia, "
                "  COALESCE(l.sistema_contratacion = ANY(%s) AND l.marco_ref IS NULL, FALSE) "
                "    AS falta_marco "
                "  FROM licitaciones l "
                # Sin COALESCE, `NULL NOT IN (…)` dejaría fuera una fila sin estado.
                "  WHERE l.fuente = 'pscp' AND COALESCE(l.estado, '') NOT IN ('AGR', 'PRE', 'CPM') "
                f"  AND {universo_producto_sql('l')}"
                ") l "
                "WHERE l.toca AND ((l.vigente AND (l.sin_documentos OR NOT l.condiciones_al_dia OR l.cerca "
                "    OR l.falta_marco OR l.fecha_pub_d >= current_date - %s::int)) "
                "OR (NOT l.vigente AND l.reciente "
                "    AND (l.sin_documentos OR NOT l.condiciones_al_dia OR l.falta_marco) "
                "    AND NOT EXISTS (SELECT 1 FROM licitaciones_duplicados x "
                "        WHERE x.licitacion_id = l.id_externo AND x.status = 'confirmed'))) "
                "ORDER BY l.vigente DESC, (l.vigente AND l.cerca) DESC NULLS LAST, "
                "(NOT l.vigente AND l.falta_marco) DESC, "
                "l.sin_documentos DESC, l.condiciones_al_dia, "
                "l.fecha_actualizacion_fuente DESC NULLS LAST, l.fecha_pub_d DESC NULLS LAST, "
                "l.id_externo "
                "LIMIT %s",
                # Hasta 50.000: el barrido lee el atraso entero en una sola lista.
                (
                    *desde,
                    list(BASADOS),
                    max(0, int(dias_refresco)),
                    max(1, min(int(limit), 50_000)),
                ),
            )
            return typed_rows(ConvocatoriaPscp, rows_to_dicts(cur))

    def andalucia_para_documentos(
        self, limit: int = 60, *, dias_refresco: int = 21
    ) -> list[ConvocatoriaAndalucia]:
        """Convocatorias vigentes de la Junta de Andalucía, agregadas en PLACSP, cuya ficha toca leer.

        Su CODICE agregado no referencia documentos; la ficha del Perfil de
        Contratante sí (``scraper.documentos_plataforma.completar_documentos_andalucia``).
        Las que aún no tienen documentos y, de las que sí, las publicadas en los
        últimos *dias_refresco* días, que es cuando llegan las rectificaciones.
        Solo vigentes: adjudicado, el expediente ya no enseña sus pliegos. Sin las
        que son duplicado ``confirmed`` de otra fila, cuyos pliegos ya lee su
        canónica. Unas decenas de filas sobre ``idx_lic_fuente``.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT l.id_externo, l.url FROM ("
                "  SELECT l.id_externo, l.url, l.fecha_pub_d, "
                f"  {_plazo_cerca_sql(8)} AS cerca, "
                "  NOT EXISTS (SELECT 1 FROM documentos d "
                "      WHERE d.licitacion_id = l.id_externo AND d.tipo <> 'acta') AS sin_documentos "
                "  FROM licitaciones l "
                "  WHERE l.fuente = 'placsp_agregadas' AND l.estado = 'PUB' "
                f"  AND {_toca_comprobar_sql('l.documentos_comprobado_at')} "
                "  AND l.url LIKE %s "
                f"  AND {_vigente_sql()} "
                "  AND NOT EXISTS (SELECT 1 FROM licitaciones_duplicados x "
                "      WHERE x.licitacion_id = l.id_externo AND x.status = 'confirmed')"
                ") l "
                "WHERE l.sin_documentos OR l.cerca OR l.fecha_pub_d >= current_date - %s::int "
                "ORDER BY l.cerca DESC NULLS LAST, l.sin_documentos DESC, l.fecha_pub_d DESC NULLS LAST, l.id_externo "
                "LIMIT %s",
                (
                    "https://www.juntadeandalucia.es/%",
                    max(0, int(dias_refresco)),
                    max(1, min(int(limit), 1000)),
                ),
            )
            return typed_rows(ConvocatoriaAndalucia, rows_to_dicts(cur))

    def mark_downloaded(
        self,
        documento_id: int,
        *,
        filename: str | None,
        content_type: str | None,
        size_bytes: int | None,
        sha256: str | None,
        desde_origen: bool = False,
    ) -> None:
        """Descarga completada — metadatos del binario, texto aún pendiente."""
        with connect() as c:
            c.execute(
                "UPDATE documentos SET status = 'downloaded', filename = %s, "
                "content_type = %s, size_bytes = %s, sha256 = %s, fetched_at = %s, "
                "comprobado_at = CASE WHEN %s THEN now() ELSE comprobado_at END, "
                "updated_at = %s WHERE id = %s",
                (
                    filename,
                    content_type,
                    size_bytes,
                    sha256,
                    now_utc_iso(),
                    desde_origen,
                    now_utc_iso(),
                    documento_id,
                ),
            )

    def mark_extracted(
        self,
        documento_id: int,
        *,
        texto: str,
        sha256: str,
        pages: Sequence[str | DocumentoPagina] | None = None,
        content_type: str | None = None,
        size_bytes: int | None = None,
        filename: str | None = None,
        desde_origen: bool = False,
        error_detail: str | None = None,
    ) -> None:
        """Texto extraído con éxito. ``sha256`` es del binario descargado —
        usado por el job de embeddings (F8) para saber si el contenido cambió
        entre corridas (skip si el hash no varió, delete+reinsert si sí).

        Cuando ``pages`` está presente, persiste texto por página y offsets
        absolutos sobre ``texto`` en la misma transacción. Reintentar reemplaza
        el conjunto completo y no duplica evidencia.

        Cada página puede ser una cadena (comportamiento histórico: ``ocr``
        queda en ``false``) o un :class:`DocumentoPagina`, que además dice si el
        texto salió del OCR.

        ``content_type``/``size_bytes``/``filename`` son los metadatos del
        binario descargado. Se aceptan aquí —y no solo en
        :meth:`mark_downloaded`, que en el camino de éxito no se llega a
        llamar— porque si no el ``content_type`` de un documento **bien
        extraído** se quedaba en ``NULL`` para siempre y el desglose por
        formato de S8.2 (:meth:`formato_counts`) metía todos los aciertos en el
        cubo «desconocido»: medía la cobertura que falta contra un denominador
        que no incluía la que sí hay. ``None`` conserva el valor actual
        (``COALESCE``): quien no los sepa no los borra.

        ``error_detail`` dice qué falta de un documento que se leyó en parte (una
        entrada de un ZIP, unas páginas sin OCR); ``None`` borra el que hubiera.

        ``texto`` y el de cada página pasan por :func:`_texto_para_postgres`
        antes de calcular offsets: un NUL o un surrogate suelto hacían fallar
        el ``UPDATE`` entero.
        """
        texto = _texto_para_postgres(texto)
        with connect() as c:
            # Releído con otro texto: sin chunks, `list_extracted_without_chunks` lo trocea.
            c.execute(
                "DELETE FROM documento_chunks WHERE documento_id = %s AND EXISTS ("
                "SELECT 1 FROM documentos WHERE id = %s AND texto IS DISTINCT FROM %s)",
                (documento_id, documento_id, texto),
            )
            c.execute(
                "UPDATE documentos SET status = 'extracted', texto = %s, sha256 = %s, "
                "content_type = coalesce(%s, content_type), "
                "size_bytes = coalesce(%s, size_bytes), "
                "filename = coalesce(%s, filename), "
                "comprobado_at = CASE WHEN %s THEN now() ELSE comprobado_at END, "
                "error_detail = %s, fetched_at = %s, updated_at = %s WHERE id = %s",
                (
                    texto,
                    sha256,
                    content_type,
                    size_bytes,
                    filename,
                    desde_origen,
                    # Los nombres de dentro de un ZIP los escribe quien lo hizo.
                    _texto_para_postgres(error_detail)[:_MAX_ERROR_DETAIL_LEN]
                    if error_detail
                    else None,
                    now_utc_iso(),
                    now_utc_iso(),
                    documento_id,
                ),
            )
            if pages is not None:
                c.execute(
                    "DELETE FROM documento_pages WHERE documento_id = %s",
                    (documento_id,),
                )
                page_rows: list[tuple[int, int, str, int, int, bool]] = []
                offset = 0
                for page_number, page in enumerate(pages, start=1):
                    pagina = _como_pagina(page)
                    texto_pagina = _texto_para_postgres(pagina.texto)
                    start_offset = offset
                    end_offset = start_offset + len(texto_pagina)
                    page_rows.append(
                        (
                            documento_id,
                            page_number,
                            texto_pagina,
                            start_offset,
                            end_offset,
                            pagina.ocr,
                        )
                    )
                    offset = end_offset + 1  # separador ``\n`` del texto agregado
                if page_rows:
                    c.executemany(
                        "INSERT INTO documento_pages "
                        "(documento_id, page_number, texto, start_offset, end_offset, ocr) "
                        "VALUES (%s, %s, %s, %s, %s, %s)",
                        page_rows,
                    )

    def versiones_del_pliego(self, licitacion_id: str) -> list[VersionPliego]:
        """Los documentos del pliego, **también los retirados**, del más antiguo al más nuevo.

        Para comparar una versión con la que la sustituyó hace falta lo que
        :meth:`list_by_licitacion` no trae: la pasada que la escribió y la huella
        del fichero. Las actas no son pliego y no salen.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT d.id, d.tipo, d.origen, d.uri, d.filename, d.status, d.sha256, "
                "d.created_at, "
                "to_char(d.retirado_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') "
                "AS retirado_at "
                "FROM documentos d "
                "WHERE d.licitacion_id = %s AND d.tipo = ANY(%s) "
                f"ORDER BY {instante_sql('documentos', 'created_at', 'd')}, d.id",
                (licitacion_id, list(TIPOS_PLIEGO)),
            )
            return typed_rows(VersionPliego, rows_to_dicts(cur))

    def paginas_de(self, documento_ids: Sequence[int]) -> dict[int, list[PaginaDocumento]]:
        """Páginas y offsets de varios documentos, en orden; sin páginas, sin clave."""
        with connect_read() as c:
            cur = c.execute(
                "SELECT documento_id, page_number, texto, start_offset, end_offset, ocr "
                "FROM documento_pages WHERE documento_id = ANY(%s) "
                "ORDER BY documento_id, page_number",
                (list(documento_ids),),
            )
            filas = typed_rows(PaginaDocumento, rows_to_dicts(cur))
        paginas: dict[int, list[PaginaDocumento]] = {}
        for fila in filas:
            paginas.setdefault(fila["documento_id"], []).append(fila)
        return paginas

    def inicios_de_pagina(self, documento_id: int) -> list[tuple[int, int]]:
        """``[(start_offset, page_number)]`` del documento, sin el texto.

        Trocear ya lee ``documentos.texto``: con :meth:`paginas_de` bajaría el
        pliego entero por segunda vez para quedarse con dos enteros por página.
        """
        with connect_read() as c:
            filas = c.execute(
                "SELECT start_offset, page_number FROM documento_pages "
                "WHERE documento_id = %s ORDER BY page_number",
                (documento_id,),
            ).fetchall()
        return [(int(inicio), int(pagina)) for inicio, pagina in filas]

    def list_pages_by_licitacion(
        self,
        licitacion_id: str,
        *,
        tipos: frozenset[str] = TIPOS_PLIEGO,
        incluir_retirados: bool = False,
    ) -> list[PaginaConCita]:
        """Páginas de los documentos de una licitación, con metadatos de cita.

        Por defecto solo las de los pliegos (:data:`TIPOS_PLIEGO`): la ficha, la
        señal tecnológica y el guion de oferta leen pliegos y no deben ver el
        acta de la mesa (spec §3.3). Quien lee actas pide ``tipos={TIPO_ACTA}``.

        ``incluir_retirados`` es para el visor de páginas, que abre la versión
        sustituida al comparar; quien alimenta la ficha o el asistente no lo pide.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT dp.documento_id, dp.page_number, dp.texto, "
                "dp.start_offset, dp.end_offset, dp.ocr, d.tipo, d.filename, d.uri, "
                "to_char(d.comprobado_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') "
                "AS comprobado_at, "
                "to_char(d.retirado_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') "
                "AS retirado_at "
                "FROM documento_pages dp "
                "JOIN documentos d ON d.id = dp.documento_id "
                "WHERE d.licitacion_id = %s AND d.tipo = ANY(%s) "
                "AND (%s OR d.retirado_at IS NULL) "
                "ORDER BY d.id, dp.page_number",
                (licitacion_id, list(tipos), incluir_retirados),
            )
            return typed_rows(PaginaConCita, rows_to_dicts(cur))

    def paginas_con_anexo(self, licitacion_id: str) -> list[PaginaConCita]:
        """Las páginas de los pliegos que nombran un anexo, para buscar sus modelos.

        El filtro va en SQL: un pliego trae cientos de páginas y los modelos
        están en unas pocas.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT dp.documento_id, dp.page_number, dp.texto, "
                "dp.start_offset, dp.end_offset, dp.ocr, d.tipo, d.filename, d.uri "
                "FROM documento_pages dp "
                "JOIN documentos d ON d.id = dp.documento_id "
                "WHERE d.licitacion_id = %s AND d.tipo = ANY(%s) AND d.retirado_at IS NULL "
                "AND dp.texto ILIKE '%%anexo%%' "
                "ORDER BY d.id, dp.page_number",
                (licitacion_id, list(TIPOS_PLIEGO)),
            )
            return typed_rows(PaginaConCita, rows_to_dicts(cur))

    def mark_error(self, documento_id: int, *, error_detail: str) -> None:
        """Descarga o extracción fallida — no rompe el resto del batch."""
        with connect() as c:
            c.execute(
                "UPDATE documentos SET status = 'error', error_detail = %s, "
                "updated_at = %s WHERE id = %s",
                (error_detail[:_MAX_ERROR_DETAIL_LEN], now_utc_iso(), documento_id),
            )

    def mark_unsupported(
        self,
        documento_id: int,
        *,
        content_type: str | None,
        error_detail: str,
    ) -> None:
        """Formato que no sabemos leer (``v103``).

        Es un estado **terminal por diseño**, como ``error``: reintentarlo con
        la misma versión del extractor daría el mismo resultado y el documento
        se comería el lote diario una y otra vez (el mismo razonamiento que la
        regla de revive de ``upsert_meta``). Lo que sí cambia frente a ``error``
        es que se conserva el ``content_type``, así que el día que se añada el
        formato se sabe exactamente cuántas filas resucitar y de qué tipo.
        """
        self._marcar_ilegible(documento_id, "unsupported", content_type, error_detail)

    def mark_sin_texto(
        self,
        documento_id: int,
        *,
        content_type: str | None,
        error_detail: str,
    ) -> None:
        """PDF escaneado sin capa de texto que el OCR no pudo leer (``v161``).

        Terminal como ``unsupported`` y por el mismo motivo: reintentarlo con el
        mismo proceso daría lo mismo. Se distingue de ``error`` para que la
        ficha y ``/analytics/quality`` digan «escaneado, falta OCR» en vez de
        «falló la descarga», y para que el día que el proceso tenga OCR se
        sepa qué filas re-extraer (las que además tienen ``blob_key`` no
        necesitan volver a la fuente).
        """
        self._marcar_ilegible(documento_id, "sin_texto", content_type, error_detail)

    def _marcar_ilegible(
        self, documento_id: int, status: str, content_type: str | None, detalle: str
    ) -> None:
        with connect() as c:
            c.execute(
                "UPDATE documentos SET status = %s, content_type = %s, "
                "error_detail = %s, updated_at = %s WHERE id = %s",
                (
                    status,
                    content_type,
                    detalle[:_MAX_ERROR_DETAIL_LEN],
                    now_utc_iso(),
                    documento_id,
                ),
            )

    def reencolar_escaneado(self, documento_id: int) -> None:
        """Devuelve a ``pending`` un ``sin_texto`` que marcó un proceso sin OCR.

        ``sin_texto`` es terminal porque el mismo proceso daría lo mismo; la
        ingesta no tiene OCR y el lote nocturno sí, así que lo que ella no pudo
        leer no está leído (``scraper.documentos_plataforma.descargar_pliegos``).
        """
        with connect() as c:
            c.execute(
                "UPDATE documentos SET status = 'pending', error_detail = NULL, "
                "updated_at = %s WHERE id = %s AND status = 'sin_texto'",
                (now_utc_iso(), documento_id),
            )

    def reencolar_formatos_soportados(
        self, content_types: Iterable[str], *, aplicar: bool
    ) -> list[dict[str, Any]]:
        """Devuelve a ``pending`` los documentos sin soporte cuyo formato ya se lee.

        ``unsupported`` es terminal a propósito (ver :meth:`mark_unsupported`):
        nada lo saca de ahí salvo esto, que se ejecuta **a mano** cuando el
        extractor aprende un formato. Entran dos grupos:

        - ``status = 'unsupported'`` (``v103`` en adelante);
        - ``status = 'error'`` con ``error_detail`` «content-type no soportado:»,
          que es como quedaba el mismo caso antes de ``v103``. Un ``error`` de
          descarga o un PDF roto no lleva ese prefijo y no se toca.

        y de ellos, solo los que tienen un ``content_type`` de *content_types*,
        comparado con :func:`normalizar_content_type` (por eso entra el DOCX
        mal escrito de PLACSP). Un tipo que sigue sin leerse (XLSX, HTML, RAR)
        se queda donde está: reencolarlo gastaría una descarga para volver al
        mismo sitio.

        Con ``aplicar=False`` solo cuenta. Devuelve, por ``(content_type,
        status)`` de origen, cuántas filas casan (o se reencolaron).
        """
        normalizados = sorted({normalizar_content_type(ct) for ct in content_types} - {""})
        if not normalizados:
            return []
        marcadores = ", ".join(["%s"] * len(normalizados))
        filtro = (
            "(status = 'unsupported' "
            f"OR (status = 'error' AND starts_with(error_detail, '{_FORMATO_SIN_SOPORTE}'))) "
            "AND replace(lower(btrim(split_part(content_type, ';', 1))), '-', '') "
            f"IN ({marcadores})"
        )
        if not aplicar:
            with connect_read() as c:
                cur = c.execute(
                    "SELECT content_type, status, COUNT(*) AS total FROM documentos "
                    f"WHERE {filtro} GROUP BY content_type, status "
                    "ORDER BY total DESC, content_type, status",
                    tuple(normalizados),
                )
                return rows_to_dicts(cur)

        with connect() as c:
            # El ``status`` de origen se devuelve desde la subconsulta: tras el
            # UPDATE la fila ya es ``pending`` y el informe no sabría de dónde vino.
            cur = c.execute(
                "UPDATE documentos d SET status = 'pending', error_detail = NULL, "
                "updated_at = %s "
                "FROM (SELECT id, status AS status_previo FROM documentos "
                f"      WHERE {filtro}) previo "
                "WHERE d.id = previo.id "
                "RETURNING d.content_type, previo.status_previo",
                (now_utc_iso(), *normalizados),
            )
            conteo: dict[tuple[str | None, str], int] = {}
            for content_type, status_previo in cur.fetchall():
                clave = (content_type, str(status_previo))
                conteo[clave] = conteo.get(clave, 0) + 1
        log.info("documentos_reencolados", total=sum(conteo.values()), tipos=len(conteo))
        return [
            {"content_type": ct, "status": st, "total": n}
            for (ct, st), n in sorted(conteo.items(), key=lambda kv: (-kv[1], str(kv[0])))
        ]

    def reencolar_sin_texto(self, *, antes_de: str, aplicar: bool) -> int:
        """Pone en la cola lo escaneado por lo que el OCR no llegó a pasar.

        ``sin_texto`` es terminal por la misma razón que ``unsupported``: leerlo
        otra vez con el mismo proceso daría lo mismo. Hay dos excepciones, y la
        próxima pasada de ``pliegos.yml`` les aplica el OCR:

        - los ``sin_texto`` leídos antes de ``antes_de``, cuando el runner no lo
          tenía, vuelven a ``pending``;
        - los ZIP con escaneados que se quedaron :data:`SIN_TURNO_DE_OCR`, también los
          ``extracted`` por sus otras entradas, se marcan con :data:`_RELECTURA_PEDIDA`.
          No cambian de estado: lo leído se sigue usando hasta que
          ``scraper.document_fetcher`` lo sustituya por algo mejor.

        Los demás ya lo intentaron y se quedan. Solo se lanza a mano: un ZIP que
        vuelva a quedarse sin turno no entra solo en la cola otra vez. Con
        ``aplicar=False`` solo cuenta.
        """
        sin_turno = "strpos(coalesce(error_detail, ''), %s) > 0"
        filtro = (
            f"NOT starts_with(coalesce(error_detail, ''), '{_RELECTURA_PEDIDA}') "
            "AND (status = 'sin_texto' AND coalesce(fetched_at, updated_at) < %s "
            f"OR status IN ('sin_texto', 'extracted') AND {sin_turno} "
            # Lo que `list_pendientes` no devuelve no se releería nunca.
            "AND tipo <> 'acta' AND retirado_at IS NULL)"
        )
        if not aplicar:
            with connect_read() as c:
                fila = c.execute(
                    f"SELECT count(*) FROM documentos WHERE {filtro}",
                    (antes_de, SIN_TURNO_DE_OCR),
                ).fetchone()
            return int(fila[0]) if fila else 0
        with connect() as c:
            cur = c.execute(
                # ``updated_at`` no se mueve en lo marcado: rehace la ficha, y no hay
                # nada nuevo que leer.
                "UPDATE documentos d SET "
                "status = CASE WHEN m.marcar THEN d.status ELSE 'pending' END, "
                "updated_at = CASE WHEN m.marcar THEN d.updated_at ELSE %s END, "
                "error_detail = CASE WHEN m.marcar "
                f"THEN '{_RELECTURA_PEDIDA}' || d.error_detail END "
                f"FROM (SELECT id, {sin_turno} AS marcar FROM documentos WHERE {filtro}) m "
                "WHERE d.id = m.id",
                (now_utc_iso(), SIN_TURNO_DE_OCR, antes_de, SIN_TURNO_DE_OCR),
            )
            total = int(cur.rowcount or 0)
        log.info("documentos_sin_texto_reencolados", total=total, antes_de=antes_de)
        return total

    def cerrar_relectura(self, documento_id: int) -> None:
        """Quita de la cola una relectura que no mejoró el texto; lo demás se queda igual.

        El motivo (:data:`SIN_TURNO_DE_OCR`) sigue ahí, así que
        :meth:`reencolar_sin_texto` puede volver a pedirla.
        """
        with connect() as c:
            c.execute(
                "UPDATE documentos SET error_detail = substr(error_detail, %s) "
                f"WHERE id = %s AND starts_with(error_detail, '{_RELECTURA_PEDIDA}')",
                (len(_RELECTURA_PEDIDA) + 1, documento_id),
            )

    def reencolar_fallos_de_pypdf(self, *, aplicar: bool) -> int:
        """Devuelve a ``pending`` los PDF que pypdf no supo leer (:data:`_FALLOS_DE_PYPDF`).

        Medido el 2026-12-25 sobre 20 de ellos: 13 se leen con pypdfium2, uno va al
        OCR y los otros seis no eran PDF (RAR, 7z, OLE), que ahora acaban en
        ``unsupported`` con su formato. Uno que vuelva a fallar no se repite: su
        detalle nuevo ya no casa. Con ``aplicar=False`` solo cuenta.
        """
        filtro = (
            "status = 'error' AND error_detail ^@ ANY(%s) AND strpos(error_detail, 'PDFium') = 0"
        )
        prefijos = list(_FALLOS_DE_PYPDF)
        if not aplicar:
            with connect_read() as c:
                fila = c.execute(
                    f"SELECT count(*) FROM documentos WHERE {filtro}", (prefijos,)
                ).fetchone()
            return int(fila[0]) if fila else 0
        with connect() as c:
            cur = c.execute(
                "UPDATE documentos SET status = 'pending', error_detail = NULL, updated_at = %s "
                f"WHERE {filtro}",
                (now_utc_iso(), prefijos),
            )
            total = int(cur.rowcount or 0)
        log.info("documentos_fallos_de_pypdf_reencolados", total=total)
        return total

    def reencolar_rechazos_del_cortafuegos(self, *, aplicar: bool) -> int:
        """Devuelve a ``pending`` lo que se guardó como documento siendo un rechazo.

        Antes de que el fetcher los reconociera, el cortafuegos de PLACSP (un
        200 con una página de 245 bytes, del 2026-11-03 al 15) y el reto del
        WAF de TED (un 202 vacío) quedaban ``unsupported`` por ``text/html``,
        que es terminal. Hoy son un fallo de descarga que se reintenta; estas
        filas son las que se marcaron antes. Se reconocen por el tamaño
        (:data:`_MAX_BYTES_DE_UN_RECHAZO`): un HTML que alguien publicó de
        verdad sigue sin leerse y no se toca. Con ``aplicar=False`` solo cuenta.
        """
        filtro = "status = 'unsupported' AND error_detail = %s AND coalesce(size_bytes, 0) <= %s"
        parametros = (_DETALLE_HTML_NO_SOPORTADO, _MAX_BYTES_DE_UN_RECHAZO)
        if not aplicar:
            with connect_read() as c:
                fila = c.execute(
                    f"SELECT count(*) FROM documentos WHERE {filtro}", parametros
                ).fetchone()
            return int(fila[0]) if fila else 0
        with connect() as c:
            cur = c.execute(
                "UPDATE documentos SET status = 'pending', error_detail = NULL, updated_at = %s "
                f"WHERE {filtro}",
                (now_utc_iso(), *parametros),
            )
            total = int(cur.rowcount or 0)
        log.info("documentos_rechazos_reencolados", total=total)
        return total

    # ── Binario conservado en el almacén de objetos (v103, S8.1) ─────────

    def mark_blob(self, documento_id: int, *, blob_key: str, sha256: str | None = None) -> None:
        """Anota dónde quedó guardado el binario del adjunto y su huella.

        La huella va aquí y no solo en :meth:`mark_extracted`: lo que aún no se
        ha podido leer también se recupera del almacén, y se compara con ella.
        ``None`` conserva la que hubiera.

        No toca ``status``: guardar el binario es ortogonal al ciclo de vida de
        la extracción (puede haberse guardado y haber fallado la extracción, y
        justo entonces es cuando más falta hace).
        """
        with connect() as c:
            c.execute(
                "UPDATE documentos SET blob_key = %s, sha256 = coalesce(%s, sha256), "
                "updated_at = %s WHERE id = %s",
                (blob_key, sha256, now_utc_iso(), documento_id),
            )

    def list_blobs_de_expedientes_cerrados(
        self, cutoff_iso: str, *, limit: int = 1000
    ) -> list[dict[str, Any]]:
        """Binarios purgables: expediente cerrado y sin novedades desde ``cutoff_iso``.

        «Cerrado hace más de N meses» no se puede medir de forma directa: no hay
        columna con la fecha de cierre. Se usa la última señal que la fuente dio
        sobre el expediente (``fecha_actualizacion_fuente``, y en su defecto la
        publicación o la extracción), que para un expediente ya resuelto es el
        momento en que dejó de moverse. Es una aproximación, y por eso el filtro
        de estado va primero: purgar el binario de un expediente **abierto**
        sería el error caro; hacerlo tarde para uno cerrado, no.

        Sólo devuelve filas con ``blob_key``: sin binario guardado no hay nada
        que purgar.
        """
        cerrados = ", ".join(["%s"] * len(ESTADOS_CERRADOS))
        with connect_read() as c:
            cur = c.execute(
                "SELECT d.id, d.blob_key FROM documentos d "
                "JOIN licitaciones l ON l.id_externo = d.licitacion_id "
                "WHERE d.blob_key IS NOT NULL "
                # Marcadores, no literales: los estados salen de ``shared.estados``.
                f"AND l.estado IN ({cerrados}) "
                "AND coalesce(l.fecha_actualizacion_fuente, l.fecha_publicacion, "
                "             l.fecha_extraccion) < %s "
                "ORDER BY d.id LIMIT %s",
                (*ESTADOS_CERRADOS, cutoff_iso, max(1, min(int(limit), 10000))),
            )
            return rows_to_dicts(cur)

    def clear_blob_keys(self, documento_ids: Iterable[int]) -> int:
        """Olvida la clave de los binarios ya borrados del almacén.

        Se hace **después** de borrar en el bucket: si el proceso muere entre
        las dos operaciones, la fila conserva una clave muerta y la purga
        siguiente la vuelve a intentar (``delete`` devuelve ``False`` y no pasa
        nada). Al revés se perdería la referencia y el objeto quedaría huérfano
        en el bucket para siempre.
        """
        ids = [int(i) for i in documento_ids]
        if not ids:
            return 0
        marcadores = ", ".join(["%s"] * len(ids))
        with connect() as c:
            c.execute(
                "UPDATE documentos SET blob_key = NULL, updated_at = %s "
                f"WHERE id IN ({marcadores})",
                (now_utc_iso(), *ids),
            )
        return len(ids)

    def get(self, documento_id: int) -> dict[str, Any] | None:
        """Fila completa por id (incluye ``texto``) — usado por el job de embeddings."""
        with connect_read() as c:
            cur = c.execute(
                "SELECT id, licitacion_id, tipo, uri, filename, content_type, "
                "size_bytes, sha256, source_hash, texto, status, error_detail, storage_key, "
                "blob_key, fetched_at, created_at, updated_at FROM documentos WHERE id = %s",
                (documento_id,),
            )
            rows = rows_to_dicts(cur)
            return rows[0] if rows else None

    def rellenar_origen_lote(self, *, desde_id: int, lote: int) -> tuple[int, int | None]:
        """Rellena ``origen`` en el siguiente lote de filas (el backfill de v194).

        Lo llama ``scripts/backfill_documentos_origen.py``. Una transacción por
        lote: un ``UPDATE`` de toda la tabla bloquearía a quien lee los pliegos.
        Atribuye cada fila a la pasada que la escribió por la forma con la que
        cada una compone su identidad o su URI (:data:`_ORIGEN_INFERIDO_SQL`);
        lo que no se reconoce se queda nulo y no se dará de baja nunca. Solo
        toca filas sin ``origen``: repetirlo no cambia nada.

        Devuelve ``(filas escritas, último id del lote)``; ``None`` como id es
        que no quedaba nada desde ``desde_id``.
        """
        with connect() as c:
            fila = c.execute(
                "WITH lote AS ("
                "  SELECT id, licitacion_id, uri, source_hash FROM documentos "
                "  WHERE id > %s ORDER BY id LIMIT %s"
                "), escritas AS ("
                "  UPDATE documentos d SET origen = x.origen "
                f"  FROM (SELECT id, {_ORIGEN_INFERIDO_SQL} AS origen FROM lote) x "
                "  WHERE d.id = x.id AND d.origen IS NULL AND x.origen IS NOT NULL "
                "  RETURNING 1"
                ") SELECT (SELECT count(*) FROM escritas), (SELECT max(id) FROM lote)",
                (desde_id, max(1, int(lote))),
            ).fetchone()
        if fila is None or fila[1] is None:
            return 0, None
        return int(fila[0]), int(fila[1])

    # ── documento_chunks (F8: chunking + embeddings) ────────────────────

    def list_extracted_without_chunks(
        self, limit: int = 50, *, casan_regla: CasanRegla | None = None
    ) -> list[DocumentoPorTrocear]:
        """Documentos con texto extraído que aún no tienen chunks generados.

        Selección deliberadamente simple ("sin chunks" = candidato): la
        idempotencia entre corridas la da esta misma condición (`NOT EXISTS`).
        Un documento ya chunkeado solo vuelve a aparecer aquí si se relee y su
        texto cambia, porque :meth:`mark_extracted` le quita los chunks.

        Primero lo que alguien mira o puede ofertar (:data:`_DEMANDA_SQL`, por
        turnos de organización) y, dentro, lo más reciente. Hasta el 2026-12-25 salía por antigüedad, con
        más entradas que salidas: nada descargado desde el 28 de septiembre
        llegó a tener chunks.

        Quedan fuera las actas de la mesa (``tipo='acta'``): no son pliego y no
        se trocean ni se embeben (spec de las puntuaciones del acta, §3.3).
        """
        return self._por_trocear(
            "NOT EXISTS (SELECT 1 FROM documento_chunks dc WHERE dc.documento_id = d.id)",
            limit,
            casan_regla or {},
        )

    def list_chunks_sin_vector(self, limit: int = 50) -> list[DocumentoPorTrocear]:
        """Documentos en juego ya troceados cuyos chunks esperan su embedding.

        Mira solo el primer chunk: ``guardar_vectores`` escribe los de un
        documento en una transacción, y así cada documento cuesta una lectura
        por ``UNIQUE(documento_id, chunk_index)`` en vez de cientos.
        """
        return self._por_trocear(
            "EXISTS (SELECT 1 FROM documento_chunks dc WHERE dc.documento_id = d.id "
            "        AND dc.chunk_index = 0) "
            "AND NOT EXISTS (SELECT 1 FROM documento_vectores v WHERE v.documento_id = d.id "
            "                AND v.chunk_index = 0)",
            limit,
        )

    def _por_trocear(
        self, condicion: str, limit: int, casan_regla: CasanRegla | None = None
    ) -> list[DocumentoPorTrocear]:
        """Pliegos extraídos que cumplen *condicion* (SQL constante de esta clase).

        Sin ``casan_regla`` es la cola del vector, que deja fuera el histórico.
        """
        en_juego = "" if casan_regla is not None else f"WHERE demanda < {_FUERA_DE_JUEGO} "
        cola = (
            "SELECT id, licitacion_id, demanda, "
            "  row_number() OVER (ORDER BY demanda, updated_at DESC, id DESC) AS puesto FROM ("
            f"SELECT d.id, d.licitacion_id, d.updated_at, {_DEMANDA_SQL} AS demanda "
            "FROM documentos d "
            "JOIN licitaciones l ON l.id_externo = d.licitacion_id "
            "WHERE d.status = 'extracted' AND d.tipo <> 'acta' AND d.retirado_at IS NULL "
            f"AND {condicion}) candidatos {en_juego}"
        )
        with connect_read() as c:
            cur = c.execute(
                "SELECT id, licitacion_id, demanda "
                f"FROM (WITH cola AS ({cola}), {POR_TURNOS_SQL}) lote ORDER BY salida",
                (
                    list(casan_regla or {}),
                    *parametros_de_turnos(casan_regla or {}, max(1, min(int(limit), 10_000))),
                ),
            )
            rows = rows_to_dicts(cur)
            fase = "troceado" if casan_regla is not None else "vector"
            registrar_demanda(fase, [r.pop("demanda") for r in rows])
            return typed_rows(DocumentoPorTrocear, rows)

    def abiertos_sin_trocear(self, antes_de: str) -> int:
        """Pliegos de expedientes con el plazo abierto, extraídos antes de
        *antes_de* (ISO) y que el buscador en pliegos sigue sin ver.

        ``MATERIALIZED`` para abrir el texto solo de los que no tienen chunks, un
        puñado: con todo junto, Postgres leía antes el de los miles que sí.
        """
        with connect_read() as c:
            row = c.execute(
                "WITH sin_trocear AS MATERIALIZED ("
                "SELECT d.id FROM documentos d "
                "JOIN licitaciones l ON l.id_externo = d.licitacion_id "
                "WHERE d.status = 'extracted' AND d.tipo <> 'acta' AND d.retirado_at IS NULL "
                f"AND {_PLAZO_ABIERTO_SQL} AND d.updated_at < %s "
                "AND NOT EXISTS (SELECT 1 FROM documento_chunks dc WHERE dc.documento_id = d.id)) "
                "SELECT COUNT(*) FROM sin_trocear s JOIN documentos d ON d.id = s.id "
                # Un documento en blanco no tendrá chunks nunca.
                "WHERE btrim(d.texto, E' \\t\\r\\n\\f') <> ''",
                (antes_de,),
            ).fetchone()
            return int(row[0] if row else 0)

    def replace_chunks(
        self,
        documento_id: int,
        chunks: list[str],
        *,
        paginas: list[int | None] | None = None,
    ) -> int:
        """Reemplaza (delete+insert) los chunks de un documento, solo el texto.

        Con eso ya se buscan por palabras; el vector lo pone después quien vacía
        :meth:`list_chunks_sin_vector`, y los que hubiera caen en cascada con el
        texto del que salieron. ``paginas`` (C5.3) alinea 1:1 con ``chunks`` y
        puede llevar ``None`` donde el documento no tenga páginas persistidas.

        Transaccional dentro de una sola conexión: el DELETE corre primero,
        así que un fallo a mitad de los INSERTs no deja un estado "medio
        chunkeado" que pase el filtro `NOT EXISTS` de
        ``list_extracted_without_chunks`` — la siguiente corrida reintenta el
        documento completo desde cero (delete+reinsert es idempotente frente
        a reintentos, cumple el mismo contrato que pedía comparar por sha256
        sin necesitar una columna nueva en el schema).
        """
        if paginas is not None and len(paginas) != len(chunks):
            raise ValueError(
                f"paginas ({len(paginas)}) y chunks ({len(chunks)}) deben tener la misma longitud"
            )

        with connect() as c:
            c.execute("DELETE FROM documento_chunks WHERE documento_id = %s", (documento_id,))
            if not chunks:
                return 0
            c.executemany(
                "INSERT INTO documento_chunks (documento_id, chunk_index, texto, page_number) "
                "VALUES (%s, %s, %s, %s)",
                [
                    (documento_id, i, texto, paginas[i] if paginas is not None else None)
                    for i, texto in enumerate(chunks)
                ],
            )
        return len(chunks)

    def textos_de_chunks(self, documento_id: int) -> list[str]:
        """El texto de los chunks de un documento, en orden de ``chunk_index``."""
        with connect_read() as c:
            cur = c.execute(
                "SELECT texto FROM documento_chunks WHERE documento_id = %s ORDER BY chunk_index",
                (documento_id,),
            )
            return [str(fila[0]) for fila in cur.fetchall()]

    def guardar_vectores(
        self, documento_id: int, embeddings: Sequence[Sequence[float]], *, embedding_version: str
    ) -> int:
        """Guarda el vector de cada chunk de un documento, en el orden de :meth:`textos_de_chunks`.

        ``embedding_version`` marca de qué espacio vectorial es cada fila (C5.7):
        dos modelos no comparten geometría y ``<=>`` entre vectores de espacios
        distintos devuelve un orden que no significa nada.
        """
        with connect() as c:
            c.executemany(
                "INSERT INTO documento_vectores "
                "(documento_id, chunk_index, embedding, embedding_version) "
                "VALUES (%s, %s, %s::halfvec, %s) "
                "ON CONFLICT (documento_id, chunk_index) DO UPDATE SET "
                "embedding = EXCLUDED.embedding, embedding_version = EXCLUDED.embedding_version",
                [
                    (documento_id, i, pg_vector_literal(vector), embedding_version)
                    for i, vector in enumerate(embeddings)
                ],
            )
        return len(embeddings)

    def retirar_vectores_fuera_de_juego(self) -> int:
        """Quita los vectores de lo que ya no está en juego. Devuelve cuántos.

        Es lo que mantiene el índice en memoria. El texto se queda, y si el
        expediente vuelve a estar en juego se calculan otra vez.
        """
        with connect() as c:
            cur = c.execute(
                "DELETE FROM documento_vectores WHERE documento_id IN ("
                "SELECT d.id FROM documentos d "
                "JOIN licitaciones l ON l.id_externo = d.licitacion_id "
                "WHERE EXISTS (SELECT 1 FROM documento_vectores v WHERE v.documento_id = d.id) "
                f"AND (d.retirado_at IS NOT NULL OR {_DEMANDA_SQL} >= {_FUERA_DE_JUEGO}))",
                ([],),
            )
            return int(cur.rowcount)

    def documentos_con_embedding_obsoleto(
        self, version_vigente: str, *, limit: int = 50
    ) -> list[DocumentoPorTrocear]:
        """Documentos cuyos vectores no están en la versión vigente (C5.7).

        Es la contraparte de ``list_extracted_without_chunks``: aquel busca
        documentos **sin** índice, este busca los que lo tienen desactualizado.
        Separados porque el primero es el camino normal del pipeline y este solo
        tiene trabajo cuando alguien cambia de modelo.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT d.id, d.licitacion_id FROM documentos d "
                "WHERE d.status = 'extracted' AND EXISTS ("
                "  SELECT 1 FROM documento_vectores v "
                "  WHERE v.documento_id = d.id AND v.embedding_version <> %s"
                ") ORDER BY d.updated_at LIMIT %s",
                (version_vigente, max(1, min(int(limit), 1000))),
            )
            return typed_rows(DocumentoPorTrocear, rows_to_dicts(cur))

    def chunks_por_version(self) -> list[ChunksPorVersion]:
        """`[{version, n}]` de los chunks con embedding. Lo imprime el informe.

        Sin esta cuenta, «cambiar de modelo» es una operación sin progreso
        visible: no habría forma de saber cuánto queda ni si el job avanza.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT embedding_version AS version, COUNT(*) AS n "
                "FROM documento_vectores GROUP BY 1 ORDER BY 2 DESC"
            )
            return typed_rows(ChunksPorVersion, rows_to_dicts(cur))

    # ── Lectura para el contexto LLM (resumen IA + chat contextualizado) ─
    # ``list_by_licitacion`` (más arriba) sirve tanto al bloque Documentos de
    # la UI como al contexto del asistente IA.

    def list_chunks_by_licitacion(
        self, licitacion_id: str, limit: int = 200, *, repartir: bool = False
    ) -> list[ChunkPliego]:
        """Chunks de pliego de una licitación en orden documental.

        Orden: legal → technical → additional, y dentro de cada documento por
        ``chunk_index``. Con ``repartir`` el primer fragmento de cada pliego va
        antes que el segundo de cualquiera, para no agotar el límite en un PCAP.
        """
        primero = "dc.chunk_index, " if repartir else ""
        with connect_read() as c:
            cur = c.execute(
                "SELECT dc.documento_id, d.tipo, d.filename, dc.chunk_index, dc.texto, "
                "dc.page_number "
                "FROM documento_chunks dc JOIN documentos d ON d.id = dc.documento_id "
                # El acta no es pliego: no alimenta el contexto del asistente
                # (spec §3.3).
                "WHERE d.licitacion_id = %s AND d.tipo <> 'acta' AND d.retirado_at IS NULL "
                f"ORDER BY {primero}"
                "CASE d.tipo WHEN 'legal' THEN 0 WHEN 'technical' THEN 1 ELSE 2 END, "
                "dc.documento_id, dc.chunk_index LIMIT %s",
                (licitacion_id, max(1, min(int(limit), 1000))),
            )
            return typed_rows(ChunkPliego, rows_to_dicts(cur))

    def search_chunks_fts(
        self,
        query: str,
        *,
        licitacion_id: str | None = None,
        max_por_expediente: int = 3,
        limit: int = 20,
        limite_candidatos: int = 2000,
        ambito: Ambito | None = None,
    ) -> list[dict[str, object]]:
        """Busca directamente en ``documento_chunks.search_vector`` (índice GIN de v56).

        Con ``licitacion_id`` recorre todos los chunks de ese expediente sin tope
        previo (los documentos tardíos ya no quedan fuera de un ``LIMIT 200``).
        Sin ``licitacion_id`` busca en todo el corpus de pliegos (acotando los
        candidatos iniciales a ``limite_candidatos`` para que términos frecuentes
        no disparen el ``statement_timeout``), excluye duplicados de presentación
        y toma a lo sumo ``max_por_expediente`` chunks por expediente para que un
        solo pliego largo no acapare toda la respuesta.

        Los candidatos no se ordenan antes de acotarlos: obliga a leer todas las
        coincidencias del GIN (medido en ``investigador.licitaciones_con_pasaje``). Por
        eso cada fila dice en ``recortado`` si casaban más de los que se puntuaron, y
        ``ambito`` filtra **antes** del tope. Con ``licitacion_id`` no se aplica ninguno.
        """
        limpia = query.strip()
        if not limpia:
            return []
        tope = max(1, min(int(limit), 100))
        with connect_read() as c:
            if licitacion_id is not None:
                cur = c.execute(
                    "WITH q AS (SELECT websearch_to_tsquery('spanish', %s) AS tsq) "
                    "SELECT d.licitacion_id, dc.documento_id, d.tipo, d.filename, "
                    "       dc.chunk_index, dc.texto, dc.page_number, "
                    "       ts_rank_cd(dc.search_vector, q.tsq) AS rank "
                    "FROM documento_chunks dc "
                    "JOIN documentos d ON d.id = dc.documento_id "
                    "CROSS JOIN q "
                    "WHERE d.licitacion_id = %s AND d.tipo <> 'acta' AND d.retirado_at IS NULL "
                    "  AND COALESCE(dc.texto, '') <> '' "
                    "  AND numnode(q.tsq) > 0 "
                    "  AND dc.search_vector @@ q.tsq "
                    "ORDER BY rank DESC, dc.documento_id, dc.chunk_index "
                    "LIMIT %s",
                    (limpia, licitacion_id, tope),
                )
                return rows_to_dicts(cur)

            por_exp = max(1, min(int(max_por_expediente), tope))
            cand_tope = max(tope, min(int(limite_candidatos), 5000))
            excl_dup = exclude_duplicados_presentacion_sql("d.licitacion_id")
            clausulas, valores = ambito.sql("l") if ambito is not None else ([], [])
            join_ambito = (
                "  JOIN licitaciones l ON l.id_externo = d.licitacion_id " if clausulas else ""
            )
            en_ambito = "".join(f"    AND {clausula} " for clausula in clausulas)
            cur = c.execute(
                "WITH q AS (SELECT websearch_to_tsquery('spanish', %s) AS tsq), "
                "candidatos AS MATERIALIZED ( "
                "  SELECT d.licitacion_id, dc.documento_id, d.tipo, d.filename, "
                "         dc.chunk_index, dc.texto, dc.page_number, "
                "         ts_rank_cd(dc.search_vector, q.tsq) AS rank "
                "  FROM documento_chunks dc "
                "  JOIN documentos d ON d.id = dc.documento_id "
                f"{join_ambito}"
                "  CROSS JOIN q "
                "  WHERE d.tipo <> 'acta' AND d.retirado_at IS NULL "
                "    AND COALESCE(dc.texto, '') <> '' "
                "    AND numnode(q.tsq) > 0 "
                "    AND dc.search_vector @@ q.tsq "
                f"    AND {excl_dup} "
                f"{en_ambito}"
                "  LIMIT %s "
                "), "
                "numerados AS ( "
                "  SELECT *, row_number() OVER ( "
                "      PARTITION BY licitacion_id "
                "      ORDER BY rank DESC, documento_id, chunk_index "
                "  ) AS puesto "
                "  FROM candidatos "
                ") "
                "SELECT licitacion_id, documento_id, tipo, filename, "
                "       chunk_index, texto, page_number, rank, "
                "       (SELECT count(*) FROM candidatos) > %s AS recortado "
                "FROM numerados "
                "WHERE puesto <= %s "
                "ORDER BY puesto, rank DESC, licitacion_id, documento_id, chunk_index "
                "LIMIT %s",
                # Uno más que el tope: así se sabe si sobraban.
                (limpia, *valores, cand_tope + 1, cand_tope, por_exp, tope),
            )
            return rows_to_dicts(cur)

    def search_chunks_by_embedding(
        self,
        licitacion_id: str,
        embedding: Sequence[float],
        *,
        limit: int = 24,
        embedding_version: str | None = None,
    ) -> list[ChunkCercano]:
        """Chunks de la licitación ordenados por cercanía coseno a ``embedding``.

        Es el camino de serving del plan Pliegos+RAG F8: los embeddings que
        persiste el job nocturno (:data:`_VECTOR_SQL`) se consultan con el
        operador ``<=>`` de pgvector en vez de re-embeber los candidatos en
        Python por request. ``score`` es similitud coseno (1 - distancia),
        comparable con los umbrales de ``services.embeddings``.

        Sin tope de candidatos: el índice recorre todos los chunks de la
        licitación, así que los documentos tardíos de expedientes grandes ya no
        quedan fuera del ranking por un LIMIT previo.

        ``embedding_version`` (C5.7) acota la búsqueda al espacio vectorial
        vigente. **Con caída a la versión anterior**: si el expediente todavía no
        se ha re-embebido, filtrar sin más lo dejaría sin retrieval durante toda
        la migración —peor que servir vectores de la versión previa, que al menos
        son consistentes entre sí—. Lo que no se hace nunca es mezclarlas en la
        misma consulta: el orden resultante no significaría nada.
        """
        vec = pg_vector_literal(embedding)
        tope = max(1, min(int(limit), 200))
        base = (
            "SELECT dc.documento_id, d.tipo, d.filename, dc.chunk_index, dc.texto, "
            f"dc.page_number, {_VERSION_VECTOR_SQL} AS embedding_version, "
            f"1 - ({_VECTOR_SQL} <=> %s::vector) AS score "
            "FROM documento_chunks dc JOIN documentos d ON d.id = dc.documento_id "
            f"{_JOIN_VECTOR_SQL} "
            # El acta no es pliego: no entra en el RAG (spec §3.3). Va en ``base``
            # y por eso vale para la consulta con versión y para su caída.
            f"WHERE d.licitacion_id = %s AND {_VECTOR_SQL} IS NOT NULL AND d.tipo <> 'acta' "
            "AND d.retirado_at IS NULL "
        )
        cola = f"ORDER BY {_VECTOR_SQL} <=> %s::vector LIMIT %s"
        with connect_read() as c:
            if embedding_version:
                cur = c.execute(
                    base + f"AND {_VERSION_VECTOR_SQL} = %s " + cola,
                    (vec, licitacion_id, embedding_version, vec, tope),
                )
                filas = typed_rows(ChunkCercano, rows_to_dicts(cur))
                if filas:
                    return filas
            cur = c.execute(base + cola, (vec, licitacion_id, vec, tope))
            return typed_rows(ChunkCercano, rows_to_dicts(cur))

    def list_textos_by_licitacion(
        self,
        licitacion_id: str,
        limit: int = 10,
        *,
        sin_chunks: bool = False,
        palabras: Sequence[str] = (),
    ) -> list[TextoDocumento]:
        """Texto completo de los documentos ya extraídos de una licitación.

        Con ``sin_chunks`` trae únicamente lo pendiente de trocear y los
        offsets para poder citar páginas sin leer el texto otra vez.
        """
        columnas = filtro = ""
        params: list[object] = [licitacion_id]
        if sin_chunks:
            columnas = (
                ", ARRAY(SELECT ARRAY[p.start_offset, p.end_offset, p.page_number] "
                "FROM documento_pages p WHERE p.documento_id = documentos.id "
                "ORDER BY p.page_number) AS paginas "
            )
            filtro = (
                "AND NOT EXISTS (SELECT 1 FROM documento_chunks dc "
                "WHERE dc.documento_id = documentos.id) "
            )
        if palabras:
            # Que el límite no oculte el único anexo que contiene la cláusula.
            filtro += "AND texto ILIKE ANY(%s::text[]) "
            params.append([f"%{p}%" for p in palabras])
        params.append(max(1, min(int(limit), 100)))
        with connect_read() as c:
            cur = c.execute(
                f"SELECT id, tipo, filename, texto {columnas} FROM documentos "
                # Fuera el acta: este texto es contexto de pliego (spec §3.3).
                "WHERE licitacion_id = %s AND status = 'extracted' AND texto IS NOT NULL "
                "AND tipo <> 'acta' AND retirado_at IS NULL "
                f"{filtro}"
                "ORDER BY CASE tipo WHEN 'legal' THEN 0 WHEN 'technical' THEN 1 ELSE 2 END, id "
                "LIMIT %s",
                params,
            )
            return typed_rows(TextoDocumento, rows_to_dicts(cur))

    def status_counts(self) -> dict[str, int]:
        """Recuento de ``documentos`` por ``status`` + total de chunks.

        Usado por el reporting del job de embeddings (antes vivía como SQL
        inline en un heredoc de ``pliegos.yml``). Devuelve siempre las claves
        conocidas del ciclo de vida, con 0 cuando no hay filas, para que el
        formato del informe no dependa de los datos.

        Los estados cuentan **solo pliegos**: las actas de la mesa
        (``tipo='acta'``) quedan ``pending`` por diseño hasta que alguien las
        pide, y contadas ahí el ``pending`` del informe del cron crecería sin
        parar con documentos que la pasada nocturna nunca descarga (spec §3.3).
        Van aparte, en ``actas``.
        """
        counts = {
            "total": 0,
            "pending": 0,
            "downloaded": 0,
            "extracted": 0,
            "error": 0,
            # v103: formato no soportado. Se declara como el resto para que el
            # informe del cron tenga siempre la misma forma.
            "unsupported": 0,
            # v161: PDF escaneado sin texto y sin OCR que lo leyera.
            "sin_texto": 0,
            "actas": 0,
        }
        with connect_read() as c:
            cur = c.execute(
                "SELECT status, COUNT(*) FROM documentos WHERE tipo <> 'acta' GROUP BY status"
            )
            for status, n in cur.fetchall():
                counts[str(status)] = int(n)
                counts["total"] += int(n)
            row = c.execute("SELECT COUNT(*) FROM documentos WHERE tipo = 'acta'").fetchone()
            counts["actas"] = int(row[0] if row else 0)
            row = c.execute("SELECT COUNT(*) FROM documento_chunks").fetchone()
            counts["chunks"] = int(row[0] if row else 0)
            row = c.execute("SELECT COUNT(*) FROM documentos WHERE blob_key IS NOT NULL").fetchone()
            counts["con_binario"] = int(row[0] if row else 0)
        return counts

    def formato_counts(self) -> list[CoberturaFormato]:
        """Desglose de ``documentos`` por ``content_type`` (S8.2).

        Es la métrica que dice cuánta cobertura falta y de qué formato: sin
        ella, «un DOCX no se lee» era una anécdota y no un número. El
        ``content_type`` puede ser ``NULL`` en las filas que nunca llegaron a
        descargarse (el parser sólo conoce la URI), y se publica como tal en
        vez de inventarle un valor.

        Orden por volumen descendente: el formato que más falta hace es el que
        más filas tiene esperando.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT content_type, COUNT(*) AS total, "
                "COUNT(*) FILTER (WHERE status = 'extracted') AS extracted, "
                "COUNT(*) FILTER (WHERE status = 'unsupported') AS unsupported, "
                "COUNT(*) FILTER (WHERE status = 'sin_texto') AS sin_texto, "
                "COUNT(*) FILTER (WHERE status = 'error') AS error, "
                # Las actas pending no son cobertura que falte: no se descargan
                # en la pasada nocturna (spec §3.3).
                "COUNT(*) FILTER (WHERE status IN ('pending', 'downloaded') "
                "                 AND tipo <> 'acta') AS pendientes "
                "FROM documentos GROUP BY content_type ORDER BY total DESC, content_type"
            )
            return typed_rows(CoberturaFormato, rows_to_dicts(cur))
