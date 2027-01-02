"""Repository de conteo de matches de reglas de watchlist.

Existe por una razón muy concreta: el listado de reglas (``GET
/api/v1/watchlist/rules``) necesita un número por regla para el badge de la
tarjeta, y el conteo exacto no es pagable. Un ``SELECT COUNT(*) FROM
licitaciones WHERE titulo ILIKE '%kw%' OR descripcion ILIKE '%kw%'`` recorre
~1,6M filas de forma secuencial —``descripcion`` no tiene índice trigram— y el
listado lo hacía **una vez por regla**, cada una con su propia conexión del
pool. Con N reglas: N escaneos completos y N conexiones dentro de una sola
petición HTTP, contra un ``statement_timeout`` de 30 s.

La respuesta es acotar: se cuenta sobre un subselect con ``LIMIT``
(:data:`MATCH_COUNT_CAP`), de modo que el planner puede parar en cuanto reúne
esas filas en vez de agotar la tabla, y todas las reglas comparten **una** sola
conexión. El precio es que el número deja de ser exacto por encima del tope; la
UI lo muestra como «999+», que es toda la precisión que una tarjeta puede
aprovechar (el conteo exacto sigue disponible en el detalle de la regla).

ADR-022: el SQL vive en ``db/``. Las cláusulas del filtro las construye
``services.watchlist_rules._rule_clauses`` sobre la misma tabla de
``db.models``; aquí solo se envuelven en la forma acotada y se ejecutan.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any, Literal, NotRequired, TypedDict

from psycopg import Connection
from psycopg.rows import TupleRow
from sqlalchemy import (
    Select,
    TextClause,
    and_,
    func,
    literal,
    literal_column,
    or_,
    select,
    text,
)

from db.database import connect, connect_read
from db.events import append_domain_event
from db.models import compile_query, licitaciones
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.licitaciones.filtros import Clausula, Columna
from db.sql_fragments import (
    cortes_publicacion_noticia,
    dia_plazo_sql,
    instante_plazo_sql,
    instante_sql,
    param_instante_sql,
    plazo_vivo_sql,
)
from db.terminos_busqueda import a_core
from observability.logging import get_logger
from shared.types import JsonDict

log = get_logger(__name__)

# Techo del conteo. 1.000 es suficiente para que el badge distinga «pocas»,
# «bastantes» y «demasiadas»; por encima, el usuario necesita afinar la regla,
# no un dígito más.
MATCH_COUNT_CAP = 1000

#: Tipo de notificación in-app que escribe el job de alertas. Es la mitad de la
#: clave de deduplicación; la otra mitad son ``user_key`` y ``licitacion_id``.
TIPO_NOTIFICACION_REGLA = "rule_match"

#: La regla es tuya por ``user_id`` o, si no lo tiene, por la clave legada que
#: ``clave_legada_de_usuario`` (v181, ADR-030 fase 3) calcula con tu correo
#: actual. Recibe siempre el par ``(user_id, user_id)``.
_IDENT = "(user_id = %s OR (user_id IS NULL AND user_key = clave_legada_de_usuario(%s)))"


def plazo_vigente(hoy: date) -> Clausula:
    """El día sin hora sigue vivo; la hora con zona se compara con el reloj."""
    return and_(
        licitaciones.c.fecha_limite >= (hoy - timedelta(days=1)).isoformat(),
        text(plazo_vivo_sql("licitaciones.fecha_limite", ":wr_hoy")).bindparams(
            wr_hoy=hoy.isoformat()
        ),
    )


def margen_al_publicarse(dias: int) -> Clausula:
    """Margen en días peninsulares; si constan dos horas, el plazo debe seguir vivo."""
    limite = "licitaciones.fecha_limite"
    publicacion = "licitaciones.fecha_publicacion"
    return text(  # nosemgrep: avoid-sqlalchemy-text -- columnas constantes, margen enlazado
        f"(nucleo_iso_a_timestamptz({dia_plazo_sql(limite)})"
        f" - nucleo_iso_a_timestamptz({dia_plazo_sql(publicacion)}))"
        " >= make_interval(days => :wr_dias)"
        f" AND COALESCE(({instante_plazo_sql(limite)}) > ({instante_plazo_sql(publicacion)}), TRUE)"
    ).bindparams(wr_dias=dias)


def ofertas_esperadas_hasta(maximo: int) -> Clausula:
    """Se esperan ``maximo`` ofertas o menos. Sin estimación no casa: no se sabe cuántas."""
    return a_core(
        "EXISTS (SELECT 1 FROM ofertas_esperadas e "
        "WHERE e.licitacion_id = licitaciones.id_externo AND e.estimacion <= %s)",
        [maximo],
    )


def evaluar_criterios(
    ids: list[str], criterios: dict[str, Clausula], sin_duplicadas: Clausula
) -> list[JsonDict]:
    """Para explicar exclusiones, evaluar cada criterio por separado en la misma consulta."""
    stmt = select(
        licitaciones.c.id_externo,
        licitaciones.c.fecha_publicacion,
        licitaciones.c.fecha_limite,
        literal_column("licitaciones.primera_extraccion").label("primera_extraccion"),
        *(func.coalesce(condicion, False).label(nombre) for nombre, condicion in criterios.items()),
    ).where(licitaciones.c.id_externo.in_(ids), sin_duplicadas)
    sql, params = compile_query(stmt)
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql, params))


def _bounded_count_stmt(clauses: Sequence[Clausula]) -> Select[int]:
    """``SELECT count(*) FROM (SELECT 1 FROM licitaciones WHERE … LIMIT cap)``.

    El ``LIMIT`` va dentro del subselect a propósito: puesto fuera limitaría la
    fila del resultado (siempre una) y no ahorraría ni un tuple del escaneo.
    """
    inner = select(literal(1)).select_from(licitaciones)
    if clauses:
        inner = inner.where(and_(*clauses))
    return select(func.count()).select_from(inner.limit(MATCH_COUNT_CAP).subquery())


def bounded_match_counts(clauses_per_rule: Sequence[Sequence[Clausula]]) -> list[int]:
    """Conteo acotado de cada regla, todas sobre la MISMA conexión.

    Devuelve una lista alineada con ``clauses_per_rule``. Cada valor está
    saturado en :data:`MATCH_COUNT_CAP`: alcanzarlo significa «al menos tantas»,
    no «exactamente tantas».
    """
    if not clauses_per_rule:
        # Un usuario sin reglas no debe llegar a pedir conexión al pool.
        return []
    counts: list[int] = []
    with connect_read() as c:
        for clauses in clauses_per_rule:
            sql, params = compile_query(_bounded_count_stmt(clauses))
            row = c.execute(sql, params).fetchone()
            counts.append(int(row[0]) if row else 0)
    return counts


def daily_match_counts(clauses: Sequence[Clausula], *, desde_iso: str) -> dict[str, int]:
    """``{día ISO: n}`` de las coincidencias publicadas desde ``desde_iso``.

    Agrega **en SQL** y por día. La versión anterior vivía en ``services/`` y
    traía una fila por coincidencia para contarlas en Python: el preview existe
    justo para reglas amplias —«¿cuánto correo me va a llegar?»—, así que su
    peor caso es también el más probable, y era un ``fetchall()`` sin ``LIMIT``
    sobre ocho semanas del corpus, en un endpoint que sólo pide estar
    autenticado. Aquí el resultado está acotado por construcción: como mucho un
    día distinto por día de la ventana.

    Por día y no por semana con ``date_trunc``: ``fecha_publicacion`` es TEXT
    con filas legacy malformadas (v59), así que ``substr`` no puede fallar
    mientras que un ``CAST`` a fecha revienta la consulta entera por una fila de
    2019 en DD/MM/YYYY. Agrupar los días en semanas es aritmética, y la hace el
    llamante.

    ADR-022: las cláusulas del filtro las construye
    ``services.watchlist_rules._rule_clauses``; aquí sólo se agrupan y ejecutan.
    """
    # Los índices van como literales SQL, no como parámetros: un `%s` sin tipo
    # es lo que hizo que la primera versión de esta consulta —con `date_trunc`—
    # muriera en «could not determine data type of parameter $1».
    dia = func.substr(licitaciones.c.fecha_publicacion, literal_column("1"), literal_column("10"))
    stmt = (
        select(dia.label("dia"), func.count().label("n"))
        .select_from(licitaciones)
        .where(and_(*clauses, licitaciones.c.fecha_publicacion >= desde_iso))
        .group_by(dia)
    )
    sql, params = compile_query(stmt)
    with connect_read() as c:
        filas = c.execute(sql, params).fetchall()
    return {str(fila[0]): int(fila[1]) for fila in filas}


# ── Matches todavía no notificados ────────────────────────────────────────────
#
# El job de alertas (``scheduler/watchlist_rules_alerts.py``) necesita «lo nuevo
# desde la última vez». Durante meses eso se resolvió con un corte temporal
# solo, y el corte solo no puede ser correcto: la ventana avanza en cada
# evaluación —haya o no matches— mientras la columna de publicación tiene
# granularidad de día, así que en cuanto una regla se evalúa el día D, todo lo
# publicado ese mismo día queda fuera de su próxima ventana para siempre. Con
# el carril diario corriendo a las 00:0x UTC, el día D no ha publicado nada
# todavía cuando la ventana se cierra sobre él: la regla no volvía a disparar
# nunca más después de su primera evaluación.
#
# La corrección tiene tres partes y hacen falta las tres:
#
#   1. El corte mira **cuándo entró la fila en la base** (:func:`_llego_desde`)
#      y no cuándo dice la fuente que se publicó: una de cada cinco altas de
#      tecnología llega con más de dos días de retraso y aún en plazo (407 de
#      2.257 en un mes de producción, medido el 2026-12-27), y por
#      ``fecha_publicacion`` ninguna se avisaba.
#   2. Es **inclusivo** (``>=``) y con unos días de gracia hacia atrás.
#   3. Como consecuencia la ventana **se solapa a propósito**, así que quien
#      decide qué es «nuevo» ya no puede ser la fecha: es el anti-join contra
#      ``user_notifications``, que es además la misma verdad que ya imponía el
#      ``UNIQUE(user_key, licitacion_id, type)`` de la revisión v48. Antes esa
#      unicidad solo actuaba en el INSERT, es decir demasiado tarde: las filas
#      ya notificadas gastaban el ``LIMIT`` y desplazaban a las que sí eran
#      nuevas.
#
# El anti-join va por ``user_key`` y no por ``rule_id`` a propósito: replica
# exactamente la clave del índice único, así que no cambia qué se notifica —
# solo evita que el tope se gaste en filas cuyo INSERT iba a ser un no-op.


def _llego_desde(desde: str) -> Clausula:
    """Entró en la base desde ``desde`` y todavía es noticia.

    «Todavía es noticia» es que siga en plazo o que se publicara hace poco
    (:func:`~db.sql_fragments.cortes_publicacion_noticia`): sin esa segunda mitad,
    una carga histórica —expedientes viejos sin fecha límite que entran hoy—
    avisaría de todos.

    ``primera_extraccion`` la escribe el upsert solo al insertar, así que una
    reingesta no la mueve. El ``COALESCE`` cubre la fila que no la tenga, como en
    ``db/watchlist_empresas.py``.

    Sin índice propio: ``fecha_limite`` y ``fecha_publicacion`` tienen el suyo y
    el ``OR`` se resuelve combinándolos, que deja unos miles de filas.
    """
    # El paréntesis separa el nombre del bind del `::timestamptz` que lleva detrás
    # con las sombras encendidas: pegados, `text()` no lo reconoce.
    marcador = param_instante_sql().replace("%s", "(:wr_desde)")
    entro = text(  # nosemgrep: avoid-sqlalchemy-text -- columnas fijas; `desde` va como bind
        f"COALESCE({instante_sql('licitaciones', 'primera_extraccion', 'licitaciones')}, "
        f"{instante_sql('licitaciones', 'fecha_extraccion', 'licitaciones')}) >= {marcador}"
    ).bindparams(wr_desde=desde)
    # Prefiltro indexable: la regla comprueba después el instante exacto del cierre.
    plazo, publicada = cortes_publicacion_noticia(desde)
    return and_(
        entro,
        or_(licitaciones.c.fecha_limite >= plazo, licitaciones.c.fecha_publicacion >= publicada),
    )


def _sin_notificar(user_id: int) -> TextClause:
    """``NOT EXISTS`` contra las notificaciones ya escritas para ese usuario.

    Se escribe con ``text()`` y no con una tabla de ``db.models`` porque
    ``user_notifications`` no está declarada allí y declararla entera para dos
    columnas de un anti-join sería más superficie de la que resuelve. Los
    valores viajan como bind params, nunca interpolados.

    La identidad es la de v181: se descartan las alertas del ``user_id`` y
    también las escritas sin id bajo la clave de un correo anterior, que
    ``clave_legada_de_usuario`` calcula en la base y es lo que replica el
    índice único.
    """
    return text(
        "NOT EXISTS ("
        " SELECT 1 FROM user_notifications n"
        " WHERE (n.user_id = :wr_user_id"
        "        OR (n.user_id IS NULL"
        "            AND n.user_key = clave_legada_de_usuario(:wr_user_id)))"
        "   AND n.type = :wr_tipo"
        "   AND n.licitacion_id = licitaciones.id_externo"
        ")"
    ).bindparams(wr_user_id=user_id, wr_tipo=TIPO_NOTIFICACION_REGLA)


def _stmt_matches(
    clauses: Sequence[Clausula],
    columns: Sequence[Columna],
    *,
    desde: str | None,
    limit: int,
    user_id: int | None,
    despues_de: str | None = None,
) -> Select[*tuple[object, ...]]:
    condiciones = list(clauses)
    if desde:
        # Inclusivo: ver el bloque de arriba. La deduplicación la hace el
        # anti-join, no el operador de comparación.
        condiciones.append(_llego_desde(desde))
    if user_id is not None:
        condiciones.append(_sin_notificar(user_id))
    if despues_de is not None:
        condiciones.append(licitaciones.c.id_externo > despues_de)
    stmt = select(*columns).select_from(licitaciones)
    if condiciones:
        stmt = stmt.where(and_(*condiciones))
    # Por la clave primaria: el cursor de página necesita un orden total, y
    # `fecha_publicacion` se repite y puede faltar.
    return stmt.order_by(licitaciones.c.id_externo).limit(limit)


def _tabla_ausente(exc: Exception) -> bool:
    """¿El error es «no existe user_notifications» y no otra cosa?

    Mismo criterio que ``scheduler/healthcheck.py``: cada motor y cada locale
    redacta el mensaje a su manera, y tragarse cualquier excepción convertiría
    un fallo real de BD en «cero matches», que es justo el modo de fallo mudo
    que esta función existe para eliminar.
    """
    mensaje = str(exc).lower()
    return "user_notifications" in mensaje and (
        "does not exist" in mensaje or "no existe" in mensaje or "no such table" in mensaje
    )


def matches_pendientes(
    clauses: Sequence[Clausula],
    columns: Sequence[Columna],
    *,
    desde: str | None,
    limit: int,
    user_id: int | None = None,
    despues_de: str | None = None,
) -> list[dict[str, Any]]:
    """Matches de una regla que todavía no se han notificado a ``user_id``.

    Una página por ``id_externo``; ``despues_de`` es el último de la anterior.

    Con ``user_id=None`` se comporta como un listado con corte temporal
    inclusivo y sin anti-join: es lo que consumen los tests que no ejercen el
    job. La vista previa y el feed no pasan por aquí (:func:`listar_matches`).

    Las cláusulas del filtro las construye ``services.watchlist_rules`` sobre la
    misma tabla de ``db.models``; aquí se componen y se ejecutan (ADR-022).
    """
    stmt = _stmt_matches(
        clauses, columns, desde=desde, limit=limit, user_id=user_id, despues_de=despues_de
    )
    sql, params = compile_query(stmt)
    with connect_read() as c:
        try:
            return rows_to_dicts(c.execute(sql, params))
        except Exception as exc:
            if user_id is None or not _tabla_ausente(exc):
                raise
    # BD legacy sin la revisión v48: se degrada al listado sin anti-join en vez
    # de dejar al usuario sin alertas. El INSERT posterior ya tolera lo mismo.
    log.warning("watchlist_matches_sin_tabla_notificaciones")
    sql, params = compile_query(
        _stmt_matches(
            clauses, columns, desde=desde, limit=limit, user_id=None, despues_de=despues_de
        )
    )
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql, params))


# ── Filas de las reglas y su email de entrega ────────────────────────────────
#
# Estas dos funciones vivían dentro de ``api/routes/watchlist_rules.py``, con
# ``connect``/``connect_read`` importados en el router (ADR-022: el SQL vive en
# ``db/``; el fichero estaba en la whitelist TID251). La lectura tenía además
# la misma rama fail-open que se retira en el resto de repositorios: sin
# ``organization_id`` caía a ``WHERE user_key = %s``, sin ámbito.

_RULE_COLS = (
    "id, user_key, user_id, nombre, keyword, cpv, min_importe, ccaa, "
    "frequency, active, last_notified_at, email, organization_id, visibility, "
    "tecnologia, organo, procedimiento, tipo_contrato, banda_min, plazo_min_dias, "
    "max_importe, provincia, cierre_desde, cierre_hasta, "
    "ccaas, provincias, cpvs, tecnologias, excluir_organos, excluir_cpvs, webhook_id, "
    "max_ofertas_esperadas, solo_relanzadas"
)

#: Mismo SELECT sin las columnas de la revisión v47/v64. Existe para bases sin
#: migrar (tests contra schema viejo, entornos a medio desplegar): sin él, un
#: `UndefinedColumn` abortaría el job de alertas en vez de degradarse.
_RULE_COLS_LEGACY = (
    "id, user_key, nombre, keyword, cpv, min_importe, ccaa, frequency, active, last_notified_at"
)


def list_rules_rows(user_id: int, organization_id: int) -> list[dict[str, Any]]:
    """Solo la propia suscripción y el responsable; nunca el correo de otra persona."""
    with connect_read() as c:
        cur = c.execute(
            f"WITH visibles AS (SELECT {_COLS_REGLA}, {_IDENT} AS propia, "
            "email, ultimo_aviso_equipo FROM watchlist_rules WHERE organization_id = %s "
            f"AND (visibility = 'organization' OR {_IDENT})) "
            "SELECT r.*, m.user_id IS NOT NULL AS suscrita, m.solo_urgentes, "
            "m.escalado_desde IS NOT NULL AS escalado, "
            "a.user_id AS responsable_id, NULLIF(u.display_name, u.email) AS responsable_nombre, "
            "a.revisada_hasta = r.ultimo_aviso_equipo AS revisada "
            "FROM visibles r "
            "LEFT JOIN watchlist_rule_members m ON m.rule_id = r.id "
            "AND m.organization_id = r.organization_id AND m.user_id = %s "
            "LEFT JOIN watchlist_rule_members a ON a.rule_id = r.id "
            "AND a.organization_id = r.organization_id AND a.responsable "
            "LEFT JOIN users u ON u.id = a.user_id ORDER BY r.id",
            (user_id, user_id, organization_id, user_id, user_id, user_id),
        )
        filas = rows_to_dicts(cur)
    for fila in filas:
        if not fila["propia"]:
            fila["email"] = None
    return filas


AccionEquipo = Literal[
    "suscribir", "urgentes", "baja", "asumir", "soltar", "revisar", "escalar", "no_escalar"
]


def participar_en_regla(
    user_id: int,
    organization_id: int,
    rule_id: int,
    accion: AccionEquipo,
    ultimo_aviso: int | None,
) -> Literal["ok", "ausente", "conflicto"]:
    """La regla serializa reparto, baja, cambio de visibilidad y toma de responsabilidad."""
    clave = (rule_id, organization_id, user_id)
    with connect() as c:
        miembro = c.execute(
            "SELECT 1 FROM organization_memberships WHERE organization_id = %s AND user_id = %s "
            "AND status = 'active' AND role <> 'viewer' FOR SHARE",
            (organization_id, user_id),
        ).fetchone()
        if not miembro:
            return "ausente"
        regla = c.execute(
            f"SELECT {_IDENT}, ultimo_aviso_equipo FROM watchlist_rules "
            "WHERE id = %s AND organization_id = %s AND visibility = 'organization' FOR UPDATE",
            (user_id, user_id, rule_id, organization_id),
        ).fetchone()
        if not regla:
            return "ausente"
        propia, aviso = regla
        if propia and accion in ("baja", "suscribir", "urgentes", "escalar", "no_escalar"):
            return "conflicto"
        if accion == "baja" or (propia and accion == "soltar"):
            c.execute(
                "DELETE FROM watchlist_rule_members "
                "WHERE rule_id = %s AND organization_id = %s AND user_id = %s",
                clave,
            )
        elif accion in ("suscribir", "urgentes"):
            c.execute(
                "INSERT INTO watchlist_rule_members (rule_id, organization_id, user_id, solo_urgentes) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT (rule_id, user_id) DO UPDATE "
                "SET solo_urgentes = excluded.solo_urgentes, suscrita_desde = clock_timestamp() "
                "WHERE watchlist_rule_members.solo_urgentes <> excluded.solo_urgentes",
                (*clave, accion == "urgentes"),
            )
        elif accion in ("escalar", "no_escalar"):
            cur = c.execute(
                "UPDATE watchlist_rule_members SET escalado_desde = CASE WHEN %s "
                "THEN COALESCE(escalado_desde, clock_timestamp()) END, "
                "aviso_pendiente = CASE WHEN %s THEN aviso_pendiente END, "
                "escalar_el = CASE WHEN %s THEN escalar_el END "
                "WHERE rule_id = %s AND organization_id = %s AND user_id = %s",
                (accion == "escalar", accion == "escalar", accion == "escalar", *clave),
            )
            if not cur.rowcount:
                return "conflicto"
        elif accion == "asumir":
            # Asumir no suscribe: el titular ya recibe sus propios avisos.
            if propia:
                c.execute(
                    "INSERT INTO watchlist_rule_members "
                    "(rule_id, organization_id, user_id, responsable) "
                    "VALUES (%s, %s, %s, TRUE) ON CONFLICT DO NOTHING",
                    clave,
                )
            cur = c.execute(
                "UPDATE watchlist_rule_members SET responsable = TRUE "
                "WHERE rule_id = %s AND organization_id = %s AND user_id = %s "
                "AND NOT EXISTS (SELECT 1 FROM watchlist_rule_members "
                "WHERE rule_id = %s AND responsable AND user_id <> %s)",
                (*clave, rule_id, user_id),
            )
            if not cur.rowcount:
                return "conflicto"
        elif accion == "soltar":
            c.execute(
                "UPDATE watchlist_rule_members SET responsable = FALSE, revisada_hasta = NULL "
                "WHERE rule_id = %s AND organization_id = %s AND user_id = %s AND responsable",
                clave,
            )
        else:
            if ultimo_aviso is None or aviso != ultimo_aviso:
                return "conflicto"
            cur = c.execute(
                "UPDATE watchlist_rule_members SET revisada_hasta = %s "
                "WHERE rule_id = %s AND organization_id = %s AND user_id = %s AND responsable",
                (ultimo_aviso, *clave),
            )
            if not cur.rowcount:
                return "conflicto"
            c.execute(
                "UPDATE watchlist_rule_members SET aviso_pendiente = NULL, escalar_el = NULL "
                "WHERE rule_id = %s AND organization_id = %s AND aviso_pendiente IS NOT NULL",
                (rule_id, organization_id),
            )
    return "ok"


def encolar_escalados(reglas: list[int]) -> None:
    """Una vez por ciclo sin revisar, también en pasadas sin coincidencias nuevas."""
    if not reglas:
        return
    with connect() as c:
        vencidos = c.execute(
            "UPDATE watchlist_rule_members SET escalar_el = NULL "
            "WHERE rule_id = ANY(%s) AND escalar_el <= now() AND escalado_desde IS NOT NULL "
            "RETURNING rule_id, organization_id, aviso_pendiente",
            (reglas,),
        ).fetchall()
        for regla, organizacion, aviso in vencidos:
            append_domain_event(
                "watchlist_rule.sin_revision",
                regla,
                "watchlist_rule",
                {"rule_id": regla, "aviso": aviso},
                organization_id=organizacion,
                conn=c,
            )


def exportar_participaciones(user_id: int) -> list[dict[str, object]]:
    with connect_read() as c:
        return rows_to_dicts(
            c.execute(
                "SELECT rule_id, organization_id, suscrita_desde::text, solo_urgentes, "
                "responsable, revisada_hasta, escalado_desde::text, escalar_el::text, "
                "aviso_pendiente FROM watchlist_rule_members WHERE user_id = %s",
                (user_id,),
            )
        )


def _columna_ausente(exc: Exception) -> bool:
    """¿El error es «falta una columna de watchlist_rules» y no otra cosa?

    El código anterior capturaba ``Exception`` a secas y reintentaba la query
    corta ante cualquier fallo: un error de conexión o un timeout se convertía
    en «este usuario no tiene reglas con email», que es indistinguible de la
    verdad para quien mira la pantalla.
    """
    mensaje = str(exc).lower()
    return "column" in mensaje or "columna" in mensaje


def set_rule_email(user_id: int, rule_id: int, email: str) -> None:
    """Fija el destinatario de una regla propia. No-op si no es del usuario."""
    with connect() as c:
        c.execute(
            f"UPDATE watchlist_rules SET email = %s WHERE id = %s AND {_IDENT}",
            (email, rule_id, user_id, user_id),
        )


# ── CRUD de las reglas y ejecución del matching ──────────────────────────────
#
# Vivían en ``services/watchlist_rules.py`` con ``connect``/``connect_read``
# importados en el servicio (whitelist TID251) y ocho ``noqa: S608``. ADR-022:
# el SQL vive en ``db/``. El servicio conserva el modelo de dominio
# (``WatchlistRule``), la normalización del órgano y la construcción de las
# cláusulas del filtro; aquí se escriben las sentencias y se ejecutan. El
# comportamiento es el mismo, sentencia a sentencia.
#
# Las f-strings de este bloque solo interpolan constantes del módulo
# (``_IDENT``, ``_COLS_REGLA``, ``_SETS_REGLA``): ningún valor de usuario llega
# al texto SQL, todos viajan como ``%s``. Por eso no es inyección y el ``S608``
# de ``db/**`` está desactivado en ``pyproject.toml``.


class ValoresRegla(TypedDict):
    """Columnas editables de una regla, tal y como se escriben en la tabla.

    ``active`` va como entero (0/1) porque así lo guarda la columna; la
    conversión desde el ``bool`` del modelo la hace el servicio.
    """

    nombre: str | None
    keyword: str | None
    cpv: str | None
    min_importe: float | None
    ccaa: str | None
    frequency: str
    active: int
    tecnologia: str | None
    organo: str | None
    organo_norm: str | None
    procedimiento: str | None
    tipo_contrato: str | None
    banda_min: str | None
    plazo_min_dias: int | None
    max_importe: float | None
    provincia: str | None
    cierre_desde: date | None
    cierre_hasta: date | None
    ccaas: list[str] | None
    provincias: list[str] | None
    cpvs: list[str] | None
    tecnologias: list[str] | None
    excluir_organos: list[str] | None
    excluir_cpvs: list[str] | None
    webhook_id: int | None
    max_ofertas_esperadas: int | None
    solo_relanzadas: bool


#: Proyección de una regla para el modelo de dominio. Una sola constante para
#: las dos ramas del listado: cuando eran dos literales, añadir un criterio
#: obligaba a acordarse de los dos, y el que se olvidara devolvía la regla sin
#: ese filtro — es decir, una regla más ancha de la que el usuario escribió.
_COLS_REGLA = (
    "id, nombre, keyword, cpv, min_importe, ccaa, frequency, active, "
    "organization_id, visibility, tecnologia, organo, procedimiento, "
    "tipo_contrato, banda_min, plazo_min_dias, "
    "max_importe, provincia, cierre_desde, cierre_hasta, "
    "ccaas, provincias, cpvs, tecnologias, excluir_organos, excluir_cpvs, webhook_id, "
    "max_ofertas_esperadas, solo_relanzadas"
)


class FilaRegla(TypedDict):
    """``_COLS_REGLA``: los criterios de una regla, tal como están en la tabla.

    ``frequency``, ``visibility`` y ``banda_min`` son texto en la columna; el
    vocabulario cerrado lo valida ``WatchlistRule`` al construirse.
    """

    id: int
    user_id: NotRequired[int | None]
    nombre: str | None
    keyword: str | None
    cpv: str | None
    min_importe: float | None
    ccaa: str | None
    frequency: str
    #: ``INTEGER`` 0/1, no ``BOOLEAN``.
    active: int
    organization_id: int | None
    visibility: str
    tecnologia: str | None
    organo: str | None
    procedimiento: str | None
    tipo_contrato: str | None
    banda_min: str | None
    plazo_min_dias: int | None
    max_importe: float | None
    provincia: str | None
    cierre_desde: date | None
    cierre_hasta: date | None
    ccaas: list[str] | None
    provincias: list[str] | None
    cpvs: list[str] | None
    tecnologias: list[str] | None
    excluir_organos: list[str] | None
    excluir_cpvs: list[str] | None
    webhook_id: int | None
    max_ofertas_esperadas: int | None
    solo_relanzadas: bool


#: Columnas que reescribe ``actualizar_regla``, en el orden de :func:`_valores_set`.
_CAMPOS_SET: tuple[str, ...] = (
    "nombre",
    "keyword",
    "cpv",
    "min_importe",
    "ccaa",
    "frequency",
    "active",
    "tecnologia",
    "organo",
    "organo_norm",
    "procedimiento",
    "tipo_contrato",
    "banda_min",
    "plazo_min_dias",
    "max_importe",
    "provincia",
    "cierre_desde",
    "cierre_hasta",
    "ccaas",
    "provincias",
    "cpvs",
    "tecnologias",
    "excluir_organos",
    "excluir_cpvs",
    "webhook_id",
    "max_ofertas_esperadas",
    "solo_relanzadas",
)
_SETS_REGLA = ", ".join(f"{campo} = %s" for campo in _CAMPOS_SET)


def _valores_set(valores: ValoresRegla) -> tuple[object, ...]:
    """Valores de ``valores`` en el orden de :data:`_CAMPOS_SET`.

    Explícito y no ``valores[campo] for campo in _CAMPOS_SET``: un ``TypedDict``
    no admite indexarse con una clave que no sea literal sin perder el tipado.
    ``test_unit_watchlist_rules_repo`` fija que los dos órdenes coinciden.
    """
    return (
        valores["nombre"],
        valores["keyword"],
        valores["cpv"],
        valores["min_importe"],
        valores["ccaa"],
        valores["frequency"],
        valores["active"],
        valores["tecnologia"],
        valores["organo"],
        valores["organo_norm"],
        valores["procedimiento"],
        valores["tipo_contrato"],
        valores["banda_min"],
        valores["plazo_min_dias"],
        valores["max_importe"],
        valores["provincia"],
        valores["cierre_desde"],
        valores["cierre_hasta"],
        valores["ccaas"],
        valores["provincias"],
        valores["cpvs"],
        valores["tecnologias"],
        valores["excluir_organos"],
        valores["excluir_cpvs"],
        valores["webhook_id"],
        valores["max_ofertas_esperadas"],
        valores["solo_relanzadas"],
    )


_INSERT_REGLA = (
    "INSERT INTO watchlist_rules "
    "(user_key, user_id, nombre, keyword, cpv, min_importe, ccaa, "
    " frequency, active, organization_id, visibility, "
    " tecnologia, organo, organo_norm, procedimiento, tipo_contrato, "
    " banda_min, plazo_min_dias, max_importe, provincia, "
    " cierre_desde, cierre_hasta, "
    " ccaas, provincias, cpvs, tecnologias, excluir_organos, excluir_cpvs, webhook_id, "
    " max_ofertas_esperadas, solo_relanzadas, email) "
    # La columna ``user_key`` sigue escribiéndose, derivada del ``user_id``
    # (v181): la leen el enlace de baja y el payload de ``watchlist_rule.matched``.
    "VALUES (clave_legada_de_usuario(%s), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
    "        %s,%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
    "RETURNING id"
)


def _insertar_en(
    c: Connection[TupleRow],
    user_id: int,
    valores: ValoresRegla,
    *,
    organization_id: int | None,
    visibility: str,
    email: str | None = None,
) -> int:
    """El ``INSERT`` de una regla sobre una conexión ya abierta.

    Separado de :func:`insertar_regla` para que :func:`crear_reglas_por_defecto`
    pueda insertar varias reglas dentro de **su** transacción, la que bloquea
    la fila de la organización.
    """
    row = c.execute(
        _INSERT_REGLA,
        (
            user_id,
            user_id,
            valores["nombre"],
            valores["keyword"],
            valores["cpv"],
            valores["min_importe"],
            valores["ccaa"],
            valores["frequency"],
            valores["active"],
            organization_id,
            visibility,
            valores["tecnologia"],
            valores["organo"],
            valores["organo_norm"],
            valores["procedimiento"],
            valores["tipo_contrato"],
            valores["banda_min"],
            valores["plazo_min_dias"],
            valores["max_importe"],
            valores["provincia"],
            valores["cierre_desde"],
            valores["cierre_hasta"],
            valores["ccaas"],
            valores["provincias"],
            valores["cpvs"],
            valores["tecnologias"],
            valores["excluir_organos"],
            valores["excluir_cpvs"],
            valores["webhook_id"],
            valores["max_ofertas_esperadas"],
            valores["solo_relanzadas"],
            email,
        ),
    ).fetchone()
    return int(row[0]) if row else 0


#: Reglas de una persona entre todas sus organizaciones, en pausa incluidas. Cada una
#: es una evaluación en el cierre, que es de todos, y otra al abrir Mi Watchlist.
MAX_REGLAS_POR_PERSONA = 50


class TopeDeReglasAlcanzado(Exception):
    """La persona ya tiene las reglas que caben; el mensaje es para ella."""

    def __init__(self) -> None:
        super().__init__(
            f"Has llegado al máximo de {MAX_REGLAS_POR_PERSONA} reglas entre todas tus "
            "organizaciones. Borra alguna que ya no uses."
        )


#: La regla no es de una organización donde ``{persona}`` solo lee o de la que salió.
_PUEDE_BORRARLA = (
    "(organization_id IS NULL OR EXISTS (SELECT 1 FROM organization_memberships m "
    "  WHERE m.organization_id = watchlist_rules.organization_id AND m.user_id = {persona} "
    "    AND m.status = 'active' AND m.role <> 'viewer'))"
)

#: Se creó sola. Recibe la ruta de su marca, :data:`_RUTA_POR_DEFECTO`.
_POR_DEFECTO = (
    "EXISTS (SELECT 1 FROM organizations o WHERE o.id = watchlist_rules.organization_id "
    "  AND CASE WHEN pg_input_is_valid(o.settings_json, 'jsonb') "
    "      THEN o.settings_json::jsonb #> %s @> to_jsonb(watchlist_rules.id) END)"
)


def _exigir_hueco(c: Connection[TupleRow], user_id: int, *, nuevas: int) -> None:
    """Lanza :class:`TopeDeReglasAlcanzado` si con ``nuevas`` más se pasa del tope.

    El cerrojo por persona dura lo que la transacción: en READ COMMITTED dos altas a la
    vez no se ven al contar. Cuentan las que la persona puede borrar, salvo la alerta por
    defecto, que nadie pidió. Las demás no gastan sitio, pero tampoco se evalúan más de
    las que caben (:data:`_DENTRO_DEL_TOPE`).
    """
    c.execute("SELECT pg_advisory_xact_lock(hashtext('tope_reglas:' || %s))", (user_id,))
    fila = c.execute(
        f"SELECT COUNT(*) FROM watchlist_rules WHERE {_IDENT} "
        f"AND {_PUEDE_BORRARLA.format(persona='%s')} AND NOT {_POR_DEFECTO}",
        (user_id, user_id, user_id, _RUTA_POR_DEFECTO),
    ).fetchone()
    if fila and int(fila[0]) + nuevas > MAX_REGLAS_POR_PERSONA:
        raise TopeDeReglasAlcanzado


def insertar_regla(
    user_id: int,
    valores: ValoresRegla,
    *,
    organization_id: int | None = None,
    visibility: str = "private",
) -> int:
    """Persiste una regla nueva y devuelve su id.

    Lanza :class:`TopeDeReglasAlcanzado` si la persona ya tiene las que caben.
    """
    with connect() as c:
        _exigir_hueco(c, user_id, nuevas=1)
        return _insertar_en(
            c,
            user_id,
            valores,
            organization_id=organization_id,
            visibility=visibility,
        )


# ── Alerta por defecto de una organización (D53, B1 del plan 2026-10) ────────

#: Clave de ``organizations.settings_json`` que deja constancia de que la
#: organización ya recibió su alerta por defecto. Sin ella, quien borra la
#: regla y vuelve a guardar los ajustes la vería reaparecer: la baja tiene que
#: ser definitiva. ``services.organizations.ajustes_guardados`` solo lee las
#: claves que declara ``OrganizationSettings``, así que esta no llega al GET, y
#: el ``PUT`` fusiona en vez de reemplazar, así que tampoco la borra.
MARCA_ALERTA_POR_DEFECTO = "alerta_por_defecto"
_RUTA_POR_DEFECTO = [MARCA_ALERTA_POR_DEFECTO, "reglas"]


def crear_reglas_por_defecto(
    organization_id: int,
    user_id: int,
    valores: Sequence[ValoresRegla],
    *,
    email: str,
    creada_en: str,
) -> list[int]:
    """Inserta las reglas por defecto si la organización no tiene ninguna.

    Devuelve los ids creados, o ``[]`` si no tocaba: la organización no existe,
    ya tiene alguna regla (de cualquier miembro) o ya recibió su alerta por
    defecto alguna vez (:data:`MARCA_ALERTA_POR_DEFECTO`).

    Todo en **una** transacción que empieza bloqueando la fila de la
    organización (``FOR UPDATE``, el mismo cerrojo que toma
    ``OrganizationRepository.update_settings``): dos guardados simultáneos de
    los ajustes no pueden ver los dos «cero reglas» y crear dos juegos.
    """
    if not valores:
        return []
    with connect() as c:
        fila = c.execute(
            "SELECT settings_json FROM organizations WHERE id = %s FOR UPDATE",
            (organization_id,),
        ).fetchone()
        if fila is None:
            return []
        ajustes: dict[str, object] = {}
        if fila[0]:
            try:
                leido = json.loads(str(fila[0]))
                ajustes = leido if isinstance(leido, dict) else {}
            except (json.JSONDecodeError, TypeError):
                ajustes = {}
        if MARCA_ALERTA_POR_DEFECTO in ajustes:
            return []
        if c.execute(
            "SELECT 1 FROM watchlist_rules WHERE organization_id = %s LIMIT 1",
            (organization_id,),
        ).fetchone():
            return []
        ids = [
            _insertar_en(
                c,
                user_id,
                v,
                organization_id=organization_id,
                visibility="private",
                email=email,
            )
            for v in valores
        ]
        ajustes[MARCA_ALERTA_POR_DEFECTO] = {
            "reglas": ids,
            "user_id": user_id,
            "creada_en": creada_en,
        }
        # Sin tocar `updated_at`: la marca no es configuración que alguien
        # haya cambiado, y la fecha de los ajustes la enseña la consola.
        c.execute(
            "UPDATE organizations SET settings_json = %s WHERE id = %s",
            (json.dumps(ajustes, ensure_ascii=False), organization_id),
        )
    return ids


def filas_de_reglas(user_id: int, organization_id: int | None = None) -> list[FilaRegla]:
    """Reglas del usuario (o visibles en la organización), más recientes primero.

    Sin ``organization_id``: las del usuario. Con él: las de esa organización
    que son del usuario o se compartieron con ella (``visibility``).
    """
    with connect_read() as c:
        if organization_id is None:
            cur = c.execute(
                f"SELECT {_COLS_REGLA} FROM watchlist_rules WHERE {_IDENT} "
                "ORDER BY created_at DESC, id DESC",
                (user_id, user_id),
            )
        else:
            cur = c.execute(
                f"SELECT {_COLS_REGLA} FROM watchlist_rules "
                "WHERE organization_id = %s "
                f"AND (visibility = 'organization' OR {_IDENT}) "
                "ORDER BY created_at DESC, id DESC",
                (organization_id, user_id, user_id),
            )
        return typed_rows(FilaRegla, rows_to_dicts(cur))


class FilaReglaRecibida(FilaRegla):
    """Una regla que avisa a una persona: suya, o de su equipo si se suscribió."""

    created_at: str
    #: Última evaluación, casara algo o no; no es la fecha del último aviso.
    last_notified_at: str | None
    email: str | None
    propia: bool
    #: Solo en las del equipo.
    suscrita_desde: datetime | None
    solo_urgentes: bool | None


def reglas_que_recibe(user_id: int) -> list[FilaReglaRecibida]:
    """Las reglas que avisan a esa persona, activas o en pausa, más recientes primero.

    Una regla compartida solo llega a quien se suscribió y sigue en la
    organización; verla en la lista del equipo no basta para recibir sus avisos.
    """
    with connect_read() as c:
        cur = c.execute(
            f"SELECT {_COLS_REGLA}, user_id, created_at, last_notified_at, email, "
            f"{_IDENT} AS propia, s.suscrita_desde, s.solo_urgentes "
            "FROM watchlist_rules LEFT JOIN ("
            "  SELECT wm.rule_id, wm.suscrita_desde, wm.solo_urgentes "
            "  FROM watchlist_rule_members wm JOIN organization_memberships m "
            "  ON m.organization_id = wm.organization_id AND m.user_id = wm.user_id "
            "  WHERE wm.user_id = %s AND m.status = 'active') s ON s.rule_id = id "
            f"WHERE {_IDENT} OR (s.rule_id IS NOT NULL AND visibility = 'organization') "
            "ORDER BY created_at DESC, id DESC",
            (user_id, user_id, user_id, user_id, user_id),
        )
        return typed_rows(FilaReglaRecibida, rows_to_dicts(cur))


#: Una regla activa que todavía avisa a alguien. La privada deja de hacerlo si su
#: dueño salió de la organización o tiene la cuenta de baja: el resumen lleva la
#: capacidad del equipo. La compartida sigue, por los compañeros suscritos.
_REGLA_VIVA = (
    "active = 1 AND (user_id IS NULL OR organization_id IS NULL OR visibility = 'organization' "
    " OR EXISTS (SELECT 1 FROM organization_memberships m JOIN users u ON u.id = m.user_id "
    "   WHERE m.organization_id = watchlist_rules.organization_id "
    "     AND m.user_id = watchlist_rules.user_id "
    "     AND m.status = 'active' AND u.deactivated_at IS NULL))"
)

#: De las activas de cada persona, :data:`MAX_REGLAS_POR_PERSONA`: primero las que gastan
#: tope, así que esas entran siempre; luego las vivas. Las que se crearon solas van aparte.
#: Recibe ``(_RUTA_POR_DEFECTO, MAX_REGLAS_POR_PERSONA)``.
_DENTRO_DEL_TOPE = (
    "id = ANY(ARRAY(SELECT id FROM (SELECT id, row_number() OVER ("
    f"  PARTITION BY COALESCE(user_id::text, user_key), {_POR_DEFECTO} "
    f"  ORDER BY {_PUEDE_BORRARLA.format(persona='watchlist_rules.user_id')} DESC, "
    f"    ({_REGLA_VIVA}) DESC, id) AS puesto "
    "  FROM watchlist_rules WHERE active = 1) por_persona WHERE puesto <= %s))"
)


def filas_de_reglas_activas() -> list[FilaRegla]:
    """Las reglas activas de **todos** los usuarios, por id y con el tope de cada uno.

    Barrido global a propósito: lo usa la priorización nocturna de la ficha del
    pliego (``scheduler/jobs/documentos_embeddings.py``), que pregunta «¿este
    expediente le importa a alguien?». El id resuelve el perfil del Radar
    para las reglas privadas; no se lee el correo.
    """
    with connect_read() as c:
        cur = c.execute(
            f"SELECT {_COLS_REGLA}, user_id FROM watchlist_rules "
            f"WHERE active = 1 AND {_DENTRO_DEL_TOPE} ORDER BY id",
            (_RUTA_POR_DEFECTO, MAX_REGLAS_POR_PERSONA),
        )
        return typed_rows(FilaRegla, rows_to_dicts(cur))


#: Primero la que más lleva sin evaluarse. La que nunca se evaluó cuenta desde el alta.
_MAS_ESPERA = "COALESCE(last_notified_at, created_at), id"


def filas_de_reglas_a_evaluar() -> list[dict[str, Any]]:
    """Las reglas activas con dueño y correo de entrega, para el job de avisos.

    Primero la que más lleva sin evaluarse. De cada persona, las que caben en el tope.

    A diferencia de :func:`filas_de_reglas_activas`, trae ``user_key``,
    ``email`` y ``last_notified_at``: el job decide a quién avisar y cuándo.
    En una base sin v47/v64/v109 cae a la proyección corta en vez de romper.
    """
    with connect_read() as c:
        try:
            cur = c.execute(
                f"SELECT {_RULE_COLS} FROM watchlist_rules "
                f"WHERE {_REGLA_VIVA} AND {_DENTRO_DEL_TOPE} ORDER BY {_MAS_ESPERA}",
                (_RUTA_POR_DEFECTO, MAX_REGLAS_POR_PERSONA),
            )
            return rows_to_dicts(cur)
        except Exception as exc:
            if not _columna_ausente(exc):
                raise
    with connect_read() as c:
        cur = c.execute(
            f"SELECT {_RULE_COLS_LEGACY} FROM watchlist_rules WHERE active = 1 "
            f"ORDER BY {_MAS_ESPERA}"
        )
        return rows_to_dicts(cur)


def reglas_sin_evaluar(*, inmediatas: str, diarias: str, semanales: str) -> int:
    """Reglas activas cuya última evaluación es anterior al límite de su frecuencia.

    ``last_notified_at`` avanza en cada evaluación, haya coincidencias o no. Las
    reglas sin ``user_id`` o fuera del tope no cuentan: el job no las evalúa.
    """
    with connect_read() as c:
        total: int = c.execute(
            "SELECT COUNT(*) FROM watchlist_rules "
            f"WHERE {_REGLA_VIVA} AND {_DENTRO_DEL_TOPE} AND user_id IS NOT NULL "
            "  AND COALESCE(last_notified_at, created_at) < CASE frequency "
            "    WHEN 'immediate' THEN %s WHEN 'weekly' THEN %s ELSE %s END",
            (_RUTA_POR_DEFECTO, MAX_REGLAS_POR_PERSONA, inmediatas, semanales, diarias),
        ).fetchone()[0]
    return total


def fila_de_regla(rule_id: int) -> JsonDict | None:
    """Una regla por id, con dueño, correo y frecuencia, o ``None`` si ya no existe.

    La lee el despachador al repartir ``watchlist_rule.matched``: el correo y la
    frecuencia no viajan en el evento, que también sale por webhook. Sin correo
    si la cuenta del dueño está de baja.
    """
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(
                f"SELECT {_RULE_COLS}, EXISTS (SELECT 1 FROM users u "
                "  WHERE u.id = watchlist_rules.user_id AND u.deactivated_at IS NOT NULL) AS de_baja "
                "FROM watchlist_rules WHERE id = %s",
                (rule_id,),
            )
        )
    if not filas:
        return None
    if filas[0].pop("de_baja"):
        filas[0]["email"] = None
    return filas[0]


def marcar_regla_notificada(rule_id: int, ts: str) -> None:
    """Apunta cuándo se avisó por última vez de una regla."""
    with connect() as c:
        c.execute(
            "UPDATE watchlist_rules SET last_notified_at = %s WHERE id = %s",
            (ts, rule_id),
        )


def actualizar_regla(
    user_id: int,
    rule_id: int,
    valores: ValoresRegla,
    organization_id: int | None = None,
    visibility: str | None = None,
) -> bool:
    """Reescribe una regla propia. ``False`` si no existe o no es del usuario.

    ``visibility=None`` deja la que tenga: quien pausa una regla no la manda. Volver a
    encender una lanza :class:`TopeDeReglasAlcanzado` si la persona se pasa del tope.
    """
    # COALESCE: sin visibilidad nueva, la columna se queda como estaba.
    sets = (*_valores_set(valores), visibility)
    sql_sets = f"{_SETS_REGLA}, visibility = COALESCE(%s, visibility)"
    if visibility == "private":
        sql_sets += ", ultimo_aviso_equipo = NULL"
    with connect() as c:
        if (
            valores["active"]
            and c.execute(
                f"SELECT 1 FROM watchlist_rules WHERE id = %s AND {_IDENT} AND active = 0",
                (rule_id, user_id, user_id),
            ).fetchone()
        ):
            _exigir_hueco(c, user_id, nuevas=0)
        if organization_id is None:
            cur = c.execute(
                f"UPDATE watchlist_rules SET {sql_sets} WHERE id = %s AND {_IDENT}",
                (*sets, rule_id, user_id, user_id),
            )
        else:
            cur = c.execute(
                f"UPDATE watchlist_rules SET {sql_sets} "
                f"WHERE id = %s AND {_IDENT} AND organization_id = %s",
                (*sets, rule_id, user_id, user_id, organization_id),
            )
        actualizada = bool(cur.rowcount > 0)
        if actualizada and visibility == "private":
            c.execute("DELETE FROM watchlist_rule_members WHERE rule_id = %s", (rule_id,))
        return actualizada


def borrar_regla(user_id: int, rule_id: int, organization_id: int | None = None) -> bool:
    """Borra una regla propia. ``False`` si no existe o no es del usuario."""
    with connect() as c:
        if organization_id is None:
            cur = c.execute(
                f"DELETE FROM watchlist_rules WHERE id = %s AND {_IDENT}",
                (rule_id, user_id, user_id),
            )
        else:
            cur = c.execute(
                f"DELETE FROM watchlist_rules WHERE id = %s AND {_IDENT} AND organization_id = %s",
                (rule_id, user_id, user_id, organization_id),
            )
        return bool(cur.rowcount > 0)


def borrar_reglas_de_usuario(user_id: int) -> int:
    """Borra todas las reglas del usuario (GDPR). Filas borradas."""
    with connect() as c:
        c.execute("DELETE FROM watchlist_rule_members WHERE user_id = %s", (user_id,))
        cur = c.execute(
            f"DELETE FROM watchlist_rules WHERE {_IDENT}",
            (user_id, user_id),
        )
        return int(cur.rowcount)


def pausar_reglas_de_usuario(user_key: str) -> int:
    """Pone ``active = 0`` en las reglas activas con esa clave. Cuántas pausó.

    Es la baja del enlace del pie de un digest y por eso sigue siendo **por
    clave**: los correos ya enviados llevan la ``user_key`` firmada, no un
    ``user_id``, y la firma autoriza a la clave sin sesión. Pausa todas las
    filas que la llevan, tengan ``user_id`` o no.
    """
    with connect() as c:
        cur = c.execute(
            "UPDATE watchlist_rules SET active = 0 WHERE user_key = %s AND active = 1",
            (user_key,),
        )
        return int(cur.rowcount)


def ids_que_casan(clauses: Sequence[Clausula], *, limit: int) -> list[str]:
    """``id_externo`` de hasta ``limit`` licitaciones que cumplen ``clauses``."""
    stmt = select(licitaciones.c.id_externo).select_from(licitaciones)
    if clauses:
        stmt = stmt.where(and_(*clauses))
    sql, params = compile_query(stmt.order_by(licitaciones.c.id_externo).limit(limit))
    with connect_read() as c:
        return [str(row[0]) for row in c.execute(sql, params).fetchall()]


def contar_matches(clauses: Sequence[Clausula]) -> int:
    """Conteo EXACTO de las licitaciones que cumplen ``clauses``.

    Escaneo completo: es la fuente del total del detalle y de la vista previa.
    Para el badge del listado está :func:`bounded_match_counts`.
    """
    stmt = select(func.count()).select_from(licitaciones)
    if clauses:
        stmt = stmt.where(and_(*clauses))
    sql, params = compile_query(stmt)
    with connect_read() as c:
        row = c.execute(sql, params).fetchone()
    return int(row[0]) if row else 0


def listar_matches(
    clauses: Sequence[Clausula], columns: Sequence[Columna], *, limit: int
) -> list[dict[str, Any]]:
    """Las ``limit`` licitaciones más recientes que cumplen ``clauses``.

    Cuenta también cuándo llegó: por publicación, lo que la fuente trae tarde
    quedaba detrás del corte el mismo día en que se avisa de ello.
    """
    stmt = select(*columns).select_from(licitaciones)
    if clauses:
        stmt = stmt.where(and_(*clauses))
    reciente = func.greatest(
        licitaciones.c.fecha_publicacion, literal_column("licitaciones.primera_extraccion")
    )
    stmt = stmt.order_by(reciente.desc()).limit(limit)
    sql, params = compile_query(stmt)
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql, params))
