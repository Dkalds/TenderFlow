"""Persistencia de las puntuaciones que el acta de la mesa da a cada licitador (v170).

Dos tablas, las dos de mercado (sin ``organization_id``):

* ``acta_extracciones``: una fila por expediente con el resultado de la lectura
  del acta (``ok``, ``sin_tabla``, ``sin_acta``, ``error``) y la versión de la
  extracción que la produjo. Sin ella no se sabe si un expediente sin
  puntuaciones está sin leer o leído y vacío, y se repetiría la llamada al
  modelo en cada pasada.
* ``acta_puntuaciones``: una fila por licitador, criterio y lote, con la página
  y la cita de donde salió.

La escritura es :meth:`PuntuacionesActaRepository.guardar`: reemplaza el
expediente entero en una transacción, así que repetirla no duplica (AGENTS.md
§3.2) y nadie lee un expediente a medio escribir.

Las lecturas que arman la ficha (``get_extraccion``, ``list_puntuaciones``,
``adjudicatarios_por_lote``, ``nombres_de_organizacion``) devuelven los datos
tal como están: normalizar nombres y decidir qué es «mi empresa» es del
servicio, no de la capa que posee el SQL.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Final, Literal, TypedDict, get_args

from db.database import connect, connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.documentos import TIPO_ACTA, _sin_publicar_sql
from db.repositories.organization_nifs import fichas_de_organizacion
from db.sql_fragments import exclude_duplicados_sql
from shared.normalization import normalize_company

ActaStatus = Literal["ok", "sin_tabla", "sin_acta", "error"]

#: Los portales cuya ficha lee ``scraper.actas_plataforma`` sin modelo. Su nombre es
#: el ``acta_extracciones.model`` de esas lecturas.
Portal = Literal["pscp", "euskadi", "andalucia"]
PORTALES: Final[tuple[Portal, ...]] = get_args(Portal)
#: Por dónde empieza ``licitaciones.url`` en cada uno.
PREFIJOS: Final[dict[Portal, str]] = {
    "pscp": "https://contractaciopublica.cat/",
    "euskadi": "https://www.contratacion.euskadi.eus/",
    "andalucia": "https://www.juntadeandalucia.es/",
}


class ActaExtraccionRow(TypedDict):
    """Una fila de ``acta_extracciones``."""

    licitacion_id: str
    status: ActaStatus
    extraction_version: str
    model: str | None
    documentos_leidos: int
    error_detail: str | None
    extracted_at: datetime | None


class PuntuacionNueva(TypedDict):
    """Una puntuación tal como la escribe el job, ya validada contra su cita."""

    lote_numero: str | None
    licitador_nombre: str
    licitador_normalizado: str
    criterio: str | None
    puntos: float | None
    puntos_max: float | None
    es_precio: bool | None
    #: Importe ofertado sin IVA (v256). Solo en la fila del total.
    oferta: float | None
    excluida: bool
    documento_id: int
    pagina: int
    cita: str


class PuntuacionRow(PuntuacionNueva):
    """Una puntuación tal como la lee la ficha."""

    id: int


class ExpedienteActaPendiente(TypedDict):
    """Un expediente cuyo acta toca leer (o volver a leer)."""

    licitacion_id: str
    tiene_acta: bool


class ExpedienteDePortal(TypedDict):
    """Un expediente cuya ficha en el portal del comprador toca leer."""

    licitacion_id: str
    url: str


class LoteDelExpediente(TypedDict):
    """Un lote con lo que se adjudicó sin IVA; todo el contrato va con ``numero`` ``None``."""

    numero: str | None
    titulo: str | None
    adjudicado: float | None


class PuntuacionDeLicitador(TypedDict):
    """Una fila del acta de un licitador, lo que hace falta para su perfil por criterio."""

    licitacion_id: str
    lote_numero: str | None
    puntos: float | None
    puntos_max: float | None
    es_precio: bool | None
    excluida: bool


class AdjudicacionDeLote(TypedDict):
    """Una adjudicación del expediente dentro de :class:`PresentacionRow`."""

    lote_numero: str | None
    nombre: str | None
    importe: float | None
    fecha: str | None


class PresentacionRow(TypedDict):
    """Un lote al que se presentó un licitador, con a quién se adjudicó el expediente."""

    licitacion_id: str
    titulo: str | None
    organo: str | None
    lote_numero: str | None
    oferta: float | None
    excluida: bool
    #: Los nombres normalizados de todos los del lote, también el suyo.
    presentados: list[str]
    adjudicaciones: list[AdjudicacionDeLote]


class AdjudicatarioLote(TypedDict):
    """A quién se adjudicó un lote (``lote_numero`` ``None`` = sin lote resuelto)."""

    lote_numero: str | None
    nombre: str | None
    nif: str | None


_COLUMNAS_EXTRACCION = (
    "licitacion_id, status, extraction_version, model, documentos_leidos, error_detail, "
    "extracted_at"
)
_COLUMNAS_PUNTUACION = (
    "id, lote_numero, licitador_nombre, licitador_normalizado, criterio, puntos, puntos_max, "
    "es_precio, oferta, excluida, documento_id, pagina, cita"
)

# ``extracted_at`` es el instante de una lectura que llegó a una conclusión
# (``ok`` o ``sin_tabla``); con ``error`` o ``sin_acta`` queda en ``NULL``. Va
# pareado con las puntuaciones: las dos se reemplazan juntas o, si lo que falla es
# una relectura (``_RELECTURA_FALLIDA_SQL``), se quedan juntas como estaban.
# ``attempts`` (v193) cuenta las lecturas seguidas en ``error`` o ``sin_tabla``,
# las que ``_PENDIENTES_SQL`` reencola, y vuelve a 0 con ``ok`` o ``sin_acta``.
# ``suma`` es 0 en un ``error`` al que la cola aún le da otro intento: así cuenta
# pasadas, no reintentos de la cola (un corte de un minuto no agota el tope).
# También lo es si la plataforma no sirve el acta: se vuelve a pedir cada pasada.
_UPSERT_EXTRACCION_SQL = (
    "INSERT INTO acta_extracciones "
    "(licitacion_id, status, extraction_version, model, documentos_leidos, error_detail, "
    " extracted_at, updated_at, attempts) "
    "VALUES (%(lic)s, %(status)s, %(version)s, %(model)s, %(docs)s, %(error)s, "
    "        CASE WHEN %(status)s::text IN ('ok', 'sin_tabla') THEN now() END, now(), "
    "        CASE WHEN %(status)s::text IN ('error', 'sin_tabla') THEN %(suma)s ELSE 0 END) "
    "ON CONFLICT (licitacion_id) DO UPDATE SET "
    "  status = EXCLUDED.status, "
    "  extraction_version = EXCLUDED.extraction_version, "
    "  model = EXCLUDED.model, "
    "  documentos_leidos = EXCLUDED.documentos_leidos, "
    "  error_detail = EXCLUDED.error_detail, "
    "  extracted_at = EXCLUDED.extracted_at, "
    "  updated_at = now(), "
    "  attempts = CASE WHEN EXCLUDED.status IN ('error', 'sin_tabla') "
    "                  THEN acta_extracciones.attempts + %(suma)s ELSE 0 END"
)

# Un ``error`` sobre un acta ya leída no dice nada de lo leído: queda la lectura
# anterior con su versión, y solo se anotan el fallo y el intento.
_RELECTURA_FALLIDA_SQL = (
    "UPDATE acta_extracciones "
    "   SET error_detail = %(error)s, updated_at = now(), attempts = attempts + %(suma)s "
    " WHERE licitacion_id = %(lic)s AND status = 'ok'"
)

_INSERT_PUNTUACION_SQL = (
    "INSERT INTO acta_puntuaciones "
    "(licitacion_id, lote_numero, licitador_nombre, licitador_normalizado, criterio, "
    " puntos, puntos_max, es_precio, oferta, excluida, documento_id, pagina, cita) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)

# Las fuentes de ``licitaciones.fuente`` cuya ingesta pasa por
# ``scraper.codice_parser.parse_document_references``, que es lo único que
# referencia las actas (``documentos.tipo = 'acta'``): el feed ``placsp``, su
# carril de ZIP mensuales ``bulk_YYYYMM`` y ``placsp_agregadas`` (misma
# comprobación del prefijo que ``db.sql_fragments.rango_de_fuente_sql``: ``left``
# y no ``LIKE``, que aquí exigiría duplicar el ``%``). Con cualquier otra
# (``pscp``, ``ted``, los RSS autonómicos, ``placsp_menores``…) la ingesta no trae
# ningún acta: marcar ``sin_acta`` allí diría «PLACSP no publicó acta» de un
# expediente que PLACSP ni siquiera lleva. Las de la PSCP las trae después
# ``scraper/actas_plataforma.py`` y las leen ``_PENDIENTES_PORTAL_SQL`` y
# ``_PENDIENTES_MERCADO_SQL``. Alias ``li``, el de ``_PENDIENTES_SQL``.
_FUENTES_CON_ACTAS_SQL = (
    "(li.fuente IN ('placsp', 'placsp_agregadas') OR left(li.fuente, 5) = 'bulk_')"
)

# Un expediente es de la pasada si alguien lo sigue (``pursuits``), viene de una
# fuente que ingiere actas, ya tiene adjudicatario publicado y su lectura del
# acta falta, es de otra versión, falló, dijo «sin acta» y desde entonces llegó
# una, o dijo «sin tabla» y todavía le queda un acta publicable por descargar
# (``_MAX_ACTAS`` por lectura: las de más esperan en ``pending``; mismo
# «publicable» que ``DocumentosRepository.list_pendientes``). Lo que nadie sigue, aunque
# ya se leyera con otra versión, es de ``_PENDIENTES_MERCADO_SQL``, que tiene tope: la
# cola no, y al cambiar de versión se llevaría el mercado entero de una vez.
# ``DISTINCT`` en la subconsulta y no en la consulta: así el ``ORDER BY`` puede usar
# ``x.updated_at`` (lo no leído nunca primero, después lo que lleva más tiempo sin
# intentarse) y el ``LIMIT`` no deja a los nuevos detrás de los ``error`` que se reencolan.
#
# Tope (``attempts``, v193, como ``tender_fact_sheets``): con ``max_intentos``
# lecturas seguidas en ``error`` o ``sin_tabla`` ya no vuelve ni por esos dos
# casos ni por versión; solo si un acta del expediente cambió después de la
# última lectura (``updated_at_ts``, la sombra tipada que mantiene el trigger de
# v159: ``updated_at`` es texto). El minuto de margen es porque las dos fechas
# salen de relojes distintos (la app escribe la del documento, Postgres la de la
# lectura): sin él, un worker adelantado reabriría el tope en cada pasada.
# shortcut: un acta que cambie en el minuto siguiente a la lectura no reabre el
# tope; escribir las dos fechas con el mismo reloj si eso llega a pasar.
_PENDIENTES_SQL = (
    "SELECT l.licitacion_id, "
    "       EXISTS (SELECT 1 FROM documentos d "
    "                WHERE d.licitacion_id = l.licitacion_id AND d.tipo = %(tipo)s) AS tiene_acta "
    "  FROM (SELECT DISTINCT p.licitacion_id FROM pursuits p "
    "          JOIN licitaciones li ON li.id_externo = p.licitacion_id "
    f"        WHERE {_FUENTES_CON_ACTAS_SQL}) l "
    "  LEFT JOIN acta_extracciones x ON x.licitacion_id = l.licitacion_id "
    " WHERE EXISTS (SELECT 1 FROM adjudicaciones a WHERE a.licitacion_id = l.licitacion_id) "
    # Lo que se leyó de la ficha del portal lo relee ``_PENDIENTES_PORTAL_SQL``, sin modelo.
    "   AND (x.status = 'ok' AND x.model = ANY(%(portales)s)) IS NOT TRUE "
    "   AND (x.licitacion_id IS NULL "
    "        OR (x.attempts >= %(max_intentos)s "
    "            AND EXISTS (SELECT 1 FROM documentos d "
    "                         WHERE d.licitacion_id = l.licitacion_id AND d.tipo = %(tipo)s "
    "                           AND d.updated_at_ts > x.updated_at + interval '1 minute')) "
    "        OR (x.attempts < %(max_intentos)s "
    "            AND (x.extraction_version <> %(version)s "
    "                 OR x.status = 'error' "
    "                 OR (x.status = 'sin_acta' "
    "                     AND EXISTS (SELECT 1 FROM documentos d "
    "                                  WHERE d.licitacion_id = l.licitacion_id "
    "                                    AND d.tipo = %(tipo)s)) "
    "                 OR (x.status = 'sin_tabla' "
    "                     AND EXISTS (SELECT 1 FROM documentos d "
    "                                   JOIN licitaciones lic ON lic.id_externo = d.licitacion_id "
    "                                  WHERE d.licitacion_id = l.licitacion_id "
    "                                    AND d.tipo = %(tipo)s AND d.status = 'pending' "
    f"                                   AND NOT {_sin_publicar_sql('d', 'lic')}))))) "
    " ORDER BY x.updated_at NULLS FIRST, l.licitacion_id "
    " LIMIT %(limite)s"
)

# Con una sola oferta no hay quien pierda: ni se pide la ficha ni se gasta modelo.
_CON_COMPETENCIA_SQL = (
    "EXISTS (SELECT 1 FROM adjudicaciones a "
    "         WHERE a.licitacion_id = l.id_externo AND a.n_ofertas_recibidas > 1)"
)
_SEGUIDA_SQL = "EXISTS (SELECT 1 FROM pursuits p WHERE p.licitacion_id = l.id_externo)"
# PLACSP no deja descargar las de ``/wps/wcm/`` (``prioridad_de_acta``).
_DESCARGABLE_SQL = "strpos(d.uri, 'contrataciondelestado.es/wps/wcm/') = 0"
# Un fallo se reintenta otro día, no en la pasada siguiente.
_TOCA_REINTENTAR_SQL = (
    "(x.attempts = 0 "
    " OR (x.attempts < %(max_intentos)s AND x.updated_at < now() - interval '20 hours'))"
)

# Un ``sin_acta`` sin ``model`` lo escribió ``encolar_pendientes`` sin mirar el portal.
_FICHA_SIN_LEER_SQL = "(x.licitacion_id IS NULL OR (x.status = 'sin_acta' AND x.model IS NULL))"

# Las fichas de un portal por leer: la que no se ha leído, la que falló y la
# leída con otra versión. Un acta sin ``origen`` la registró ya esta misma lectura:
# el feed de PLACSP firma las suyas.
_PENDIENTES_PORTAL_SQL = (
    "SELECT l.id_externo AS licitacion_id, l.url "
    "  FROM licitaciones l "
    "  LEFT JOIN acta_extracciones x ON x.licitacion_id = l.id_externo "
    " WHERE l.fuente IN ('pscp', 'placsp_agregadas') AND starts_with(l.url, %(prefijo)s) "
    f"  AND {_CON_COMPETENCIA_SQL} "
    f"  AND ({_SEGUIDA_SQL} OR {exclude_duplicados_sql('l.id_externo')}) "
    f"  AND (({_FICHA_SIN_LEER_SQL} "
    "         AND NOT EXISTS (SELECT 1 FROM documentos d "
    "                          WHERE d.licitacion_id = l.id_externo AND d.tipo = %(tipo)s "
    "                            AND d.origen IS NULL)) "
    "        OR (x.model = %(portal)s "
    "            AND (x.status = 'error' OR x.extraction_version <> %(version)s) "
    f"           AND {_TOCA_REINTENTAR_SQL})) "
    f"ORDER BY {_SEGUIDA_SQL} DESC, l.fecha_pub_d DESC NULLS LAST, l.id_externo "
    " LIMIT %(limite)s"
)

# Lo que leyó el modelo: lo del portal lo relee ``_PENDIENTES_PORTAL_SQL``.
_LEIDA_CON_OTRA_VERSION_SQL = (
    "(x.status = 'ok' AND x.model <> ALL(%(portales)s) AND x.extraction_version <> %(version)s)"
)

# Las actas en PDF del mercado que lee el modelo de noche, las siga alguien o no: las
# que nadie ha leído y las de un expediente cuyo portal dio los nombres y ningún dato
# más (``documentos_leidos = 1``: solo su ficha). Un ``sin_tabla`` vuelve si le queda
# un acta por descargar, como en ``_PENDIENTES_SQL``. Y las que el modelo leyó con otra
# versión: sus filas no se sirven hasta releerlas, y el perfil de sus licitadores las
# perdería. Las fallidas, detrás. ``sin_prefijo`` aparta los expedientes con un acta por
# bajar de un portal que a esta hora no se puede pedir.
_PENDIENTES_MERCADO_SQL = (
    "SELECT l.id_externo "
    "  FROM licitaciones l "
    "  LEFT JOIN acta_extracciones x ON x.licitacion_id = l.id_externo "
    " WHERE EXISTS (SELECT 1 FROM documentos d "
    "                WHERE d.licitacion_id = l.id_externo AND d.tipo = %(tipo)s "
    f"                 AND ((d.status = 'pending' AND {_DESCARGABLE_SQL}) "
    "                       OR (d.status = 'extracted' "
    "                           AND (COALESCE(x.status, 'error') IN ('error', 'sin_acta') "
    f"                               OR {_LEIDA_CON_OTRA_VERSION_SQL}))) "
    "                  AND d.retirado_at IS NULL) "
    "   AND (%(sin_prefijo)s::text IS NULL "
    "        OR NOT EXISTS (SELECT 1 FROM documentos d "
    "                        WHERE d.licitacion_id = l.id_externo AND d.tipo = %(tipo)s "
    "                          AND d.status IN ('pending', 'error') AND d.retirado_at IS NULL "
    "                          AND starts_with(d.uri, %(sin_prefijo)s))) "
    f"  AND (x.status = 'ok' OR {_CON_COMPETENCIA_SQL}) "
    f"  AND ({_SEGUIDA_SQL} OR {exclude_duplicados_sql('l.id_externo')}) "
    "   AND (x.licitacion_id IS NULL "
    "        OR x.status = 'sin_acta' "
    f"       OR (x.status IN ('error', 'sin_tabla') AND {_TOCA_REINTENTAR_SQL}) "
    f"       OR ({_LEIDA_CON_OTRA_VERSION_SQL} AND {_TOCA_REINTENTAR_SQL}) "
    "        OR (x.status = 'ok' AND x.model = ANY(%(portales)s) AND x.documentos_leidos = 1 "
    f"           AND {_TOCA_REINTENTAR_SQL} "
    "            AND NOT EXISTS (SELECT 1 FROM acta_puntuaciones p "
    "                             WHERE p.licitacion_id = l.id_externo "
    "                               AND (p.puntos IS NOT NULL OR p.oferta IS NOT NULL)))) "
    f"ORDER BY (x.error_detail IS NOT NULL), {_SEGUIDA_SQL} DESC, "
    "          l.fecha_pub_d DESC NULLS LAST, l.id_externo "
    " LIMIT %(limite)s"
)

# Las seis formas con que la organización puede aparecer escrita en un acta.
# ``empresa_id`` no es columna de ``organization_nifs``: sus fichas son las de
# ``fichas_de_organizacion``. La
# segunda fuente cubre las adjudicaciones que el maestro ya resolvió a esa
# empresa aunque su NIF se publicara con otra forma (``idx_adj_empresa``). La
# última antes del nombre de la organización es la razón social que la propia
# organización declaró para ese NIF.
_NOMBRES_ORGANIZACION_SQL = (
    "SELECT a.nombre FROM organization_nifs n "
    "  JOIN adjudicaciones a ON a.nif = n.nif "
    " WHERE n.organization_id = %(org)s "
    "UNION "
    "SELECT a.nombre FROM adjudicaciones a WHERE a.empresa_id = ANY(%(fichas)s) "
    "UNION "
    "SELECT e.nombre_canonico FROM empresas e WHERE e.empresa_id = ANY(%(fichas)s) "
    "UNION "
    "SELECT al.alias_normalizado FROM empresa_aliases al WHERE al.empresa_id = ANY(%(fichas)s) "
    "UNION "
    "SELECT n.razon_social FROM organization_nifs n "
    " WHERE n.organization_id = %(org)s AND n.razon_social IS NOT NULL "
    "UNION "
    "SELECT o.name FROM organizations o WHERE o.id = %(org)s "
    "ORDER BY 1"
)


# Los nombres con que una empresa del maestro puede figurar en un acta: el
# canónico, sus alias y el nombre con que se le adjudicó (``idx_adj_empresa``).
_NOMBRES_EMPRESAS_SQL = (
    "SELECT e.nombre_canonico FROM empresas e WHERE e.empresa_id = ANY(%(ids)s) "
    "UNION "
    "SELECT al.alias_normalizado FROM empresa_aliases al WHERE al.empresa_id = ANY(%(ids)s) "
    "UNION "
    "SELECT a.nombre FROM adjudicaciones a WHERE a.empresa_id = ANY(%(ids)s) "
    "ORDER BY 1"
)


class PuntuacionesActaRepository:
    """Lectura y escritura de ``acta_extracciones`` y ``acta_puntuaciones``."""

    def get_extraccion(self, licitacion_id: str) -> ActaExtraccionRow | None:
        """El estado de la lectura del acta del expediente, o ``None`` si no se ha intentado."""
        with connect_read() as conn:
            cur = conn.execute(
                f"SELECT {_COLUMNAS_EXTRACCION} FROM acta_extracciones WHERE licitacion_id = %s",
                (licitacion_id,),
            )
            filas = typed_rows(ActaExtraccionRow, rows_to_dicts(cur))
        return filas[0] if filas else None

    def tiene_actas(self, licitacion_id: str, *, descargables: bool = False) -> bool:
        """Si el expediente tiene al menos un documento de tipo ``acta``.

        ``descargables`` deja fuera las que PLACSP no sirve (:data:`_DESCARGABLE_SQL`).
        """
        with connect_read() as conn:
            fila = conn.execute(
                "SELECT EXISTS (SELECT 1 FROM documentos d WHERE d.licitacion_id = %s "
                f"AND d.tipo = %s{f' AND {_DESCARGABLE_SQL}' if descargables else ''})",
                (licitacion_id, TIPO_ACTA),
            ).fetchone()
        return bool(fila[0]) if fila else False

    def falta_leer_su_ficha(self, licitacion_id: str) -> bool:
        """Si su ficha en el portal del comprador es de las que se leen y no se ha pedido aún."""
        with connect_read() as conn:
            fila = conn.execute(
                "SELECT EXISTS (SELECT 1 FROM licitaciones l "
                "  LEFT JOIN acta_extracciones x ON x.licitacion_id = l.id_externo "
                "  JOIN unnest(%s::text[]) AS prefijo ON starts_with(l.url, prefijo) "
                " WHERE l.id_externo = %s AND l.fuente IN ('pscp', 'placsp_agregadas') "
                f"  AND {_FICHA_SIN_LEER_SQL} AND {_CON_COMPETENCIA_SQL} "
                f"  AND ({_SEGUIDA_SQL} OR {exclude_duplicados_sql('l.id_externo')}))",
                (list(PREFIJOS.values()), licitacion_id),
            ).fetchone()
        return bool(fila[0]) if fila else False

    def list_puntuaciones(self, licitacion_id: str) -> list[PuntuacionRow]:
        """Las puntuaciones del expediente, en el orden en que el job las escribió.

        Ese orden es el del acta (las filas se insertan una tras otra en
        ``guardar``), que es el que una persona espera ver en cada licitador.
        """
        with connect_read() as conn:
            cur = conn.execute(
                f"SELECT {_COLUMNAS_PUNTUACION} FROM acta_puntuaciones "
                "WHERE licitacion_id = %s ORDER BY id",
                (licitacion_id,),
            )
            return typed_rows(PuntuacionRow, rows_to_dicts(cur))

    def guardar(
        self,
        licitacion_id: str,
        *,
        status: ActaStatus,
        extraction_version: str,
        model: str | None,
        documentos_leidos: int,
        error_detail: str | None,
        filas: Sequence[PuntuacionNueva],
        cuenta_intento: bool = True,
    ) -> None:
        """Deja el expediente con esta lectura y estas puntuaciones, y nada más.

        ``cuenta_intento`` en ``False`` deja ``attempts`` como estaba: es el
        ``error`` de un job al que la cola todavía va a reintentar, o el de un
        acta que la plataforma no sirve.

        Una sola transacción: el estado de la extracción se inserta o se
        actualiza, y las puntuaciones del expediente se borran y se vuelven a
        insertar. Repetirla con lo mismo deja lo mismo; con ``filas`` vacías
        (``sin_tabla``, ``sin_acta``, ``error``) deja la extracción y ninguna
        puntuación. Salvo un ``error`` sobre una lectura ``ok``: esa se queda como
        estaba, con su versión, y solo se anotan ``error_detail`` y el intento.

        Dos filas con el mismo lote, licitador y criterio chocan con
        ``uq_acta_puntuaciones_fila`` y la transacción entera se deshace: quien
        llama es quien deduplica.
        """
        parametros = {
            "lic": licitacion_id,
            "status": status,
            "version": extraction_version,
            "model": model,
            "docs": documentos_leidos,
            "error": error_detail,
            "suma": 1 if cuenta_intento else 0,
        }
        with connect() as conn:
            if status == "error" and conn.execute(_RELECTURA_FALLIDA_SQL, parametros).rowcount:
                return
            conn.execute(_UPSERT_EXTRACCION_SQL, parametros)
            conn.execute("DELETE FROM acta_puntuaciones WHERE licitacion_id = %s", (licitacion_id,))
            if filas:
                conn.executemany(
                    _INSERT_PUNTUACION_SQL,
                    [
                        (
                            licitacion_id,
                            fila["lote_numero"],
                            fila["licitador_nombre"],
                            fila["licitador_normalizado"],
                            fila["criterio"],
                            fila["puntos"],
                            fila["puntos_max"],
                            fila["es_precio"],
                            fila["oferta"],
                            fila["excluida"],
                            fila["documento_id"],
                            fila["pagina"],
                            fila["cita"],
                        )
                        for fila in filas
                    ],
                )

    def olvidar(self, licitacion_id: str) -> None:
        """Deja el expediente como si su ficha o su acta no se hubieran leído nunca."""
        with connect() as conn:
            conn.execute("DELETE FROM acta_puntuaciones WHERE licitacion_id = %s", (licitacion_id,))
            conn.execute("DELETE FROM acta_extracciones WHERE licitacion_id = %s", (licitacion_id,))

    def expedientes_pendientes(
        self, *, extraction_version: str, limit: int = 200, max_intentos: int = 3
    ) -> list[ExpedienteActaPendiente]:
        """Expedientes que alguien sigue, ya adjudicados, cuya lectura del acta toca hacer.

        Un expediente con pursuits de dos organizaciones sale una vez: lo que se
        lee es el acta, que es de mercado. Los que nadie sigue son de
        :meth:`actas_de_mercado`.

        Solo de las fuentes que ingieren actas (:data:`_FUENTES_CON_ACTAS_SQL`):
        un expediente de ``pscp`` o de ``ted`` no sale, no tiene fila en
        ``acta_extracciones`` y la ficha no dice nada de actas.

        Salen los que no tienen fila en ``acta_extracciones``, los de otra
        versión de la extracción, los que quedaron en ``error``, los que
        quedaron en ``sin_acta`` cuando desde entonces llegó un documento
        ``acta`` y los que quedaron en ``sin_tabla`` mientras les queda un acta
        publicable por descargar (la lectura baja ``_MAX_ACTAS`` por pasada y
        las de más esperan en ``pending``). ``ok`` y ``sin_tabla`` sin actas
        pendientes de la versión vigente no vuelven.

        Tope (``attempts``, v193): tras ``max_intentos`` pasadas seguidas en
        ``error`` (contado solo cuando la cola agotó sus reintentos) o en
        ``sin_tabla`` ya no vuelve por esos casos ni por versión; solo un acta
        del expediente que cambió después de la última lectura le da otro
        intento. Un ``sin_tabla`` que avanza (3 actas por pasada) también
        cuenta: con el tope de 3 se leen hasta 9 actas por expediente.

        Lee los ``pursuits`` de todas las organizaciones, así que se llama sin
        contexto de tenant (el job del scheduler), no desde el ámbito de una
        petición: con la organización fijada, las políticas RLS de v128 lo
        acotarían a la suya.
        """
        with connect_read() as conn:
            cur = conn.execute(
                _PENDIENTES_SQL,
                {
                    "tipo": TIPO_ACTA,
                    "version": extraction_version,
                    "portales": list(PORTALES),
                    "limite": limit,
                    "max_intentos": max(1, max_intentos),
                },
            )
            return typed_rows(ExpedienteActaPendiente, rows_to_dicts(cur))

    def fichas_por_leer(
        self,
        portal: Portal,
        *,
        prefijo: str,
        extraction_version: str,
        limit: int,
        max_intentos: int = 3,
    ) -> list[ExpedienteDePortal]:
        """Los adjudicados con competencia cuya ficha está en *prefijo* y no se ha leído.

        Primero los que alguien sigue y después los más recientes. Como
        :meth:`expedientes_pendientes`, se llama sin contexto de tenant.
        """
        with connect_read() as conn:
            cur = conn.execute(
                _PENDIENTES_PORTAL_SQL,
                {
                    "portal": portal,
                    "prefijo": prefijo,
                    "tipo": TIPO_ACTA,
                    "version": extraction_version,
                    "limite": limit,
                    "max_intentos": max_intentos,
                },
            )
            return typed_rows(ExpedienteDePortal, rows_to_dicts(cur))

    def actas_de_mercado(
        self,
        *,
        extraction_version: str,
        limit: int,
        max_intentos: int = 3,
        sin_prefijo: str | None = None,
    ) -> list[str]:
        """Los expedientes con un acta en PDF que solo puede leer el modelo, los siga alguien o no.

        Y los que ya leyó con otra versión. Con ``sin_prefijo`` no salen los que obligarían
        a descargar algo de esa dirección. Se llama sin contexto de tenant, como
        :meth:`expedientes_pendientes`.
        """
        with connect_read() as conn:
            filas = conn.execute(
                _PENDIENTES_MERCADO_SQL,
                {
                    "tipo": TIPO_ACTA,
                    "version": extraction_version,
                    "sin_prefijo": sin_prefijo,
                    "portales": list(PORTALES),
                    "limite": limit,
                    "max_intentos": max_intentos,
                },
            ).fetchall()
        return [str(fila[0]) for fila in filas]

    def lotes_del_expediente(self, licitacion_id: str) -> list[LoteDelExpediente]:
        """Los lotes, una fila por adjudicación, y lo adjudicado sin lote con ``numero`` ``None``."""
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT l.numero, l.titulo, a.importe_adjudicado AS adjudicado "
                "FROM lotes l LEFT JOIN adjudicaciones a ON a.lote_id = l.id "
                "WHERE l.licitacion_id = %(lic)s "
                "UNION ALL "
                "SELECT NULL, NULL, importe_adjudicado FROM adjudicaciones "
                "WHERE licitacion_id = %(lic)s AND lote_id IS NULL",
                {"lic": licitacion_id},
            )
            return typed_rows(LoteDelExpediente, rows_to_dicts(cur))

    def adjudicatarios_por_lote(self, licitacion_id: str) -> list[AdjudicatarioLote]:
        """A quién se adjudicó cada lote del expediente (``lote_numero`` ``None`` si no hay lote)."""
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT l.numero AS lote_numero, a.nombre, a.nif "
                "FROM adjudicaciones a LEFT JOIN lotes l ON l.id = a.lote_id "
                "WHERE a.licitacion_id = %s ORDER BY a.id",
                (licitacion_id,),
            )
            return typed_rows(AdjudicatarioLote, rows_to_dicts(cur))

    def nombres_de_empresas(self, empresa_ids: Sequence[int]) -> list[str]:
        """Los nombres con que esas empresas del maestro pueden figurar en un acta, sin normalizar.

        El canónico, los alias y el nombre de sus adjudicaciones. Como en
        :meth:`nombres_de_organizacion`, normalizar y comparar es del servicio.
        """
        if not empresa_ids:
            return []
        with connect_read() as conn:
            filas = conn.execute(_NOMBRES_EMPRESAS_SQL, {"ids": list(empresa_ids)}).fetchall()
        return [str(fila[0]) for fila in filas if fila[0]]

    def puntuaciones_de_licitadores(
        self, normalizados: Sequence[str], *, extraction_version: str
    ) -> list[PuntuacionDeLicitador]:
        """Las filas de las actas leídas con esa versión en que figura alguno de esos licitadores.

        Usa ``idx_acta_puntuaciones_licitador`` (v193).
        """
        if not normalizados:
            return []
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT p.licitacion_id, p.lote_numero, p.puntos, p.puntos_max, p.es_precio, "
                "       p.excluida "
                "FROM acta_puntuaciones p "
                "JOIN acta_extracciones x ON x.licitacion_id = p.licitacion_id "
                "WHERE p.licitador_normalizado = ANY(%s) AND x.extraction_version = %s "
                "ORDER BY p.licitacion_id, p.lote_numero, p.id",
                (list(normalizados), extraction_version),
            )
            return typed_rows(PuntuacionDeLicitador, rows_to_dicts(cur))

    def presentaciones_de_licitadores(
        self, normalizados: Sequence[str], *, extraction_version: str, limit: int
    ) -> list[PresentacionRow]:
        """Los lotes adjudicados a los que se presentaron, lo último adjudicado primero.

        Si los ganó o no lo decide el servicio, que es quien normaliza los nombres. Usa
        ``idx_acta_puntuaciones_licitador`` (v193).
        """
        if not normalizados:
            return []
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT p.licitacion_id, l.titulo, l.organo_contratacion AS organo, "
                "       p.lote_numero, p.oferta, p.excluida, adj.adjudicaciones, "
                "       ARRAY(SELECT q.licitador_normalizado FROM acta_puntuaciones q "
                "              WHERE q.licitacion_id = p.licitacion_id AND q.criterio IS NULL "
                "                AND q.lote_numero IS NOT DISTINCT FROM p.lote_numero"
                "       ) AS presentados "
                "FROM acta_puntuaciones p "
                "JOIN acta_extracciones x ON x.licitacion_id = p.licitacion_id "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                "JOIN LATERAL ("
                "  SELECT max(a.fecha_adjudicacion) AS ultima, json_agg(json_build_object("
                "    'lote_numero', lo.numero, 'nombre', a.nombre, "
                "    'importe', a.importe_adjudicado, 'fecha', a.fecha_adjudicacion) ORDER BY a.id"
                "  ) AS adjudicaciones "
                "  FROM adjudicaciones a LEFT JOIN lotes lo ON lo.id = a.lote_id "
                "  WHERE a.licitacion_id = p.licitacion_id"
                ") adj ON adj.adjudicaciones IS NOT NULL "
                "WHERE p.licitador_normalizado = ANY(%s) AND p.criterio IS NULL "
                "  AND x.extraction_version = %s "
                "ORDER BY adj.ultima DESC NULLS LAST, p.id LIMIT %s",
                (list(normalizados), extraction_version, limit),
            )
            return typed_rows(PresentacionRow, rows_to_dicts(cur))

    def nombres_de_organizacion(self, organization_id: int) -> list[str]:
        """Los nombres con que la organización puede figurar en un acta, sin normalizar.

        Unión de: el nombre con que se adjudicó a los NIF que declaró
        (``adjudicaciones.nombre``), el de las adjudicaciones que el maestro ya
        resolvió a la empresa de esos NIF (``adjudicaciones.empresa_id``), el
        nombre canónico y los alias del maestro de empresas para esos mismos
        NIF, la razón social que la organización declaró junto a cada NIF, y el
        nombre de la propia organización. Normalizarlos y compararlos
        con ``licitador_normalizado`` es del servicio.

        El cruce por NIF es por igualdad (usa ``idx_adj_nif``): una adjudicación
        cuyo NIF se publicó con separadores no aporta su nombre por esa vía, y
        queda cubierta por la resolución a ``empresa_id`` (``idx_adj_empresa``).

        No sale el nombre de una ficha que lleva su NIF y no consta como suya: esa
        adjudicación pudo publicarse con el NIF equivocado.
        """
        with connect_read() as conn:
            fichas = fichas_de_organizacion(conn, organization_id)
            filas = conn.execute(
                _NOMBRES_ORGANIZACION_SQL,
                {"org": organization_id, "fichas": list(fichas.propias.values())},
            ).fetchall()
        return [
            str(fila[0])
            for fila in filas
            if fila[0] and normalize_company(str(fila[0])) not in fichas.nombres_ajenos
        ]
