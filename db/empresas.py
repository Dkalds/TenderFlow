"""Persistencia del maestro de empresas (entity resolution).

CRUD sobre ``empresas``, ``empresa_aliases``, ``ute_miembros`` y
``empresa_review_queue``. La lógica de resolución (cadena NIF → alias →
fuzzy) vive en ``services.entity_resolution``; este módulo solo toca BD.

Las funciones aceptan una conexión abierta para poder agrupar el backfill
en transacciones grandes (mismo motivo que ``replace_adjudicaciones_batch``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict, TypeVar

from db.database import connect, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from db.connection import _PgConnAdapter

T = TypeVar("T")


class AdjudicacionSinEmpresa(TypedDict):
    """Adjudicación pendiente de enlazar (:func:`fetch_unlinked`)."""

    id: int
    #: El ``WHERE`` descarta los ``NULL``.
    nombre: str
    nif: str | None
    es_pyme: int | None


class RevisionEmpresa(TypedDict):
    """Entrada pendiente de ``empresa_review_queue`` con su candidato."""

    id: int
    nombre_original: str
    alias_normalizado: str
    nif: str | None
    score: float
    candidato_empresa_id: int | None
    candidato_nombre: str | None
    candidato_nif: str | None
    created_at: str


class EstadisticasResolucion(TypedDict):
    """Cobertura del maestro de empresas sobre ``adjudicaciones``."""

    adjudicaciones_total: int
    adjudicaciones_enlazadas: int
    pct_filas: float
    importe_total: float
    importe_enlazado: float
    pct_importe: float
    empresas: int
    revisiones_pendientes: int


def en_transaccion(fn: Callable[[_PgConnAdapter], T]) -> T:
    """Corre ``fn(conn)`` en una única transacción de escritura y devuelve su resultado.

    Commit al salir; si ``fn`` lanza, rollback y la excepción sigue su curso.
    Es la frontera con la que ``services.entity_resolution`` agrupa un lote
    entero sin abrir conexiones fuera de ``db/`` (ADR-022). ``fn`` no consulta
    con la conexión: solo la reenvía a las funciones de este módulo, que son
    las que la usan.
    """
    with connect() as conn:
        return fn(conn)


@dataclass
class EmpresaCaches:
    """Índices en memoria para resolución en batch.

    ``nif`` mapea NIF normalizado → empresa_id (canónicos y variantes).
    ``alias`` mapea nombre normalizado → empresa_id.
    """

    nif: dict[str, int]
    alias: dict[str, int]
    alias_by_length: dict[int, set[str]]
    nif_canonico: dict[int, str | None]  # empresa_id → nif_canonico actual


def load_caches(conn: _PgConnAdapter) -> EmpresaCaches:
    """Carga los índices NIF/alias de todas las empresas existentes."""
    nif_map: dict[str, int] = {}
    nif_canon: dict[int, str | None] = {}
    for empresa_id, nif in conn.execute("SELECT empresa_id, nif_canonico FROM empresas").fetchall():
        nif_canon[int(empresa_id)] = nif
        if nif:
            nif_map[nif] = int(empresa_id)

    alias_map: dict[str, int] = {}
    for empresa_id, alias, nif_var in conn.execute(
        "SELECT empresa_id, alias_normalizado, nif_variante FROM empresa_aliases"
    ).fetchall():
        alias_map.setdefault(alias, int(empresa_id))
        if nif_var:
            nif_map.setdefault(nif_var, int(empresa_id))
    alias_by_length: dict[int, set[str]] = {}
    for alias in alias_map:
        alias_by_length.setdefault(len(alias), set()).add(alias)
    return EmpresaCaches(
        nif=nif_map,
        alias=alias_map,
        alias_by_length=alias_by_length,
        nif_canonico=nif_canon,
    )


def create_empresa(
    conn: _PgConnAdapter,
    *,
    nombre_canonico: str,
    nif_canonico: str | None = None,
    es_ute: bool = False,
    es_pyme: int | None = None,
) -> int:
    now = now_utc_iso()
    cur = conn.execute(
        "INSERT INTO empresas (nif_canonico, nombre_canonico, es_ute, es_pyme, created_at, updated_at) "
        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING empresa_id",
        (nif_canonico, nombre_canonico, int(es_ute), es_pyme, now, now),
    )
    row = cur.fetchone()
    if row is None:
        raise RuntimeError("No se pudo recuperar empresa_id tras crear la empresa")
    return int(row[0])


def add_alias(
    conn: _PgConnAdapter,
    empresa_id: int,
    alias_normalizado: str,
    *,
    nif_variante: str | None = None,
    fuente: str = "",
    confianza: float = 1.0,
) -> None:
    """Registra una variante vista en fuente. Idempotente (índice único)."""
    conn.execute(
        "INSERT INTO empresa_aliases "
        "(empresa_id, alias_normalizado, nif_variante, fuente, confianza, created_at) "
        "VALUES (%s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (empresa_id, alias_normalizado, COALESCE(nif_variante, '')) DO NOTHING",
        (empresa_id, alias_normalizado, nif_variante, fuente, confianza, now_utc_iso()),
    )


def add_aliases(
    conn: _PgConnAdapter, variantes: Sequence[tuple[int, str, str | None, str]]
) -> None:
    """Como :func:`add_alias`, para todas las variantes de un lote en un viaje.

    Cada variante es ``(empresa_id, alias_normalizado, nif_variante, fuente)``.
    Un solo ``executemany``, que psycopg canaliza: el lote de resolución hacía un
    ``INSERT`` por adjudicación, y con la BD a 95-150 ms del runner eso eran
    minutos (ver ``services.entity_resolution.resolve_unlinked_adjudicaciones``).
    """
    if not variantes:
        return
    ahora = now_utc_iso()
    conn.executemany(
        "INSERT INTO empresa_aliases "
        "(empresa_id, alias_normalizado, nif_variante, fuente, confianza, created_at) "
        "VALUES (%s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (empresa_id, alias_normalizado, COALESCE(nif_variante, '')) DO NOTHING",
        [
            (empresa_id, alias, nif, fuente, 1.0, ahora)
            for empresa_id, alias, nif, fuente in variantes
        ],
    )


def set_nif_canonico_if_null(conn: _PgConnAdapter, empresa_id: int, nif: str) -> bool:
    """Fija el NIF canónico solo si la empresa aún no tiene uno.

    Devuelve True si se actualizó. No pisa un NIF existente: un conflicto
    NIF nuevo vs NIF canónico va a la cola de revisión, no aquí.
    """
    cur = conn.execute(
        "UPDATE empresas SET nif_canonico = %s, updated_at = %s "
        "WHERE empresa_id = %s AND nif_canonico IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM empresas WHERE nif_canonico = %s) "
        "RETURNING empresa_id",
        (nif, now_utc_iso(), empresa_id, nif),
    )
    return cur.fetchone() is not None


def add_ute_member(conn: _PgConnAdapter, ute_empresa_id: int, miembro_empresa_id: int) -> None:
    conn.execute(
        "INSERT INTO ute_miembros (ute_empresa_id, miembro_empresa_id) VALUES (%s, %s) "
        "ON CONFLICT(ute_empresa_id, miembro_empresa_id) DO NOTHING",
        (ute_empresa_id, miembro_empresa_id),
    )


# Enlazar una adjudicación sin empresa le pone la hora del enlace como
# `primera_extraccion` (v185): la alerta de competidores
# (`watchlist_empresas.nuevas_adjudicaciones_de_empresa`) solo la ve desde
# entonces, y con la hora del parseo una alerta pasada entre la ingesta y el
# enlace la dejaría atrás para siempre. El reemplazo conserva el enlace
# (`db.upsert._dedup_adj_rows`), así que una reingesta no vuelve a pasar por aquí.
_ENLAZAR_SET = "SET empresa_id = %s, primera_extraccion = %s"


def link_adjudicaciones(conn: _PgConnAdapter, enlaces: Sequence[tuple[int, int]]) -> None:
    """Enlaza adjudicaciones con su empresa: ``(empresa_id, adjudicacion_id)``, en un viaje."""
    if not enlaces:
        return
    ahora = now_utc_iso()
    conn.executemany(
        f"UPDATE adjudicaciones {_ENLAZAR_SET} WHERE id = %s AND empresa_id IS NULL",
        [(empresa_id, ahora, adj_id) for empresa_id, adj_id in enlaces],
    )


def fetch_unlinked(
    conn: _PgConnAdapter, limit: int, after_id: int = 0, *, fuente: str | None = None
) -> list[AdjudicacionSinEmpresa]:
    """Adjudicaciones sin empresa_id, paginadas por id ascendente.

    ``after_id`` permite avanzar el cursor aunque algunas filas queden sin
    resolver (p. ej. en cola de revisión) y eviten que el lote se vacíe.

    ``fuente`` acota el barrido a las adjudicaciones cuya licitación viene de
    esa fuente; ``None`` recorre la tabla entera. Hasta 2026-08 el parámetro
    no existía y el hook post-ingesta de CADA conector barría la tabla
    completa: ingerir 112 avisos de TED disparaba un recorrido del millón
    largo de filas pendientes de PSCP y agotaba el timeout del step antes de
    llegar a dedupe/eventos de contrato. El barrido global sigue siendo lo
    correcto para el backfill (scripts/backfill_empresas.py), no para el hook.

    El filtro es un semi-join contra ``licitaciones`` porque ``adjudicaciones``
    no tiene columna ``fuente`` propia; la sonda la resuelve
    ``licitaciones_pkey`` (id_externo). ``EXISTS`` y no ``JOIN`` para que el
    plan pueda seguir dirigido por ``adjudicaciones.id`` y respetar el
    ``ORDER BY`` sin sort. Necesita ``idx_lic_fuente`` sobre
    ``licitaciones(fuente)``: sin él el planner elige recorrer ``licitaciones``
    entera (~8,6 s por lote medidos en producción sobre 1,25 M de filas). Ese
    índice está en el linaje desde ``baseline002``/``v37`` pero faltaba en la BD
    de producción; lo repara ``v70_pg_missing_lic_fuente_index``.
    """
    sql = [
        "SELECT a.id, a.nombre, a.nif, a.es_pyme FROM adjudicaciones a ",
        "WHERE a.empresa_id IS NULL AND a.nombre IS NOT NULL AND a.id > %s ",
    ]
    params: list[object] = [after_id]
    if fuente is not None:
        sql.append(
            "AND EXISTS (SELECT 1 FROM licitaciones l "
            "WHERE l.id_externo = a.licitacion_id AND l.fuente = %s) "
        )
        params.append(fuente)
    sql.append("ORDER BY a.id LIMIT %s")
    params.append(limit)

    cur = conn.execute("".join(sql), tuple(params))
    return typed_rows(AdjudicacionSinEmpresa, rows_to_dicts(cur))


def enqueue_review(
    conn: _PgConnAdapter,
    *,
    nombre_original: str,
    alias_normalizado: str,
    nif: str | None,
    candidato_empresa_id: int | None,
    score: float,
) -> None:
    """Encola un match dudoso para revisión humana. Idempotente para pendientes."""
    conn.execute(
        "INSERT INTO empresa_review_queue "
        "(nombre_original, alias_normalizado, nif, candidato_empresa_id, score, status, created_at) "
        "VALUES (%s, %s, %s, %s, %s, 'pending', %s) "
        "ON CONFLICT (alias_normalizado, COALESCE(nif, ''), candidato_empresa_id) "
        "WHERE status = 'pending' DO NOTHING",
        (nombre_original, alias_normalizado, nif, candidato_empresa_id, score, now_utc_iso()),
    )


def pending_review_keys(conn: _PgConnAdapter) -> set[tuple[str, str]]:
    """Claves (alias, nif-o-vacío) con revisión pendiente — para saltarlas en batch."""
    rows = conn.execute(
        "SELECT alias_normalizado, COALESCE(nif, '') FROM empresa_review_queue "
        "WHERE status = 'pending'"
    ).fetchall()
    return {(r[0], r[1]) for r in rows}


def filas_en_revision(conn: _PgConnAdapter) -> int:
    """Adjudicaciones sin empresa cuya identidad normalizada espera revisión.

    Casa ``nombre_normalizado``/``nif_normalizado`` (``v191``, los escribe el
    upsert) con la clave de ``empresa_review_queue``, en la base. Las filas aún
    sin normalizar no cuentan aquí: las cuenta :func:`identidades_sin_resolver`.
    """
    fila = conn.execute(
        "SELECT COUNT(*) FROM adjudicaciones a "
        "JOIN (SELECT DISTINCT alias_normalizado, COALESCE(nif, '') AS nif "
        "      FROM empresa_review_queue WHERE status = 'pending') q "
        "  ON q.alias_normalizado = a.nombre_normalizado "
        " AND q.nif = COALESCE(a.nif_normalizado, '') "
        "WHERE a.empresa_id IS NULL AND a.nombre_normalizado IS NOT NULL"
    ).fetchone()
    return int(fila[0]) if fila else 0


def identidades_sin_resolver(conn: _PgConnAdapter) -> list[tuple[str | None, str | None, int]]:
    """``(nombre, nif, filas)`` de las adjudicaciones sin empresa **ni normalizar**.

    Lo que :func:`filas_en_revision` no puede casar en SQL: filas escritas antes
    de ``v191`` que el backfill aún no ha rellenado, y las que parte
    :data:`_PARTIR_SQL` en la base, sin pasar por el upsert. El healthcheck las
    normaliza en Python; agrupar aquí convierte «una vuelta por adjudicación»
    en «una por identidad distinta».
    """
    filas = conn.execute(
        "SELECT nombre, nif, COUNT(*) FROM adjudicaciones "
        "WHERE empresa_id IS NULL AND nombre_normalizado IS NULL GROUP BY nombre, nif"
    ).fetchall()
    return [(f[0], f[1], int(f[2])) for f in filas]


def normalizar_lote(*, desde_id: int, lote: int) -> tuple[int, int | None]:
    """Normaliza el siguiente lote de adjudicaciones con nombre y sin ``nombre_normalizado``.

    Es el backfill de ``v191`` (``scripts/backfill_adj_normalizado.py``), con la
    misma ``shared.normalization`` que el upsert. Una transacción por lote.
    Devuelve ``(filas escritas, último id)``; ``None`` como id es que no quedaba
    nada desde ``desde_id``. Un nombre que normaliza a ``None`` se queda a
    ``NULL`` y el recorrido sigue por ``id``, así que no se repite.
    """
    from shared.normalization import normalize_company, normalize_nif

    with connect() as conn:
        filas = conn.execute(
            "SELECT id, nombre, nif FROM adjudicaciones "
            "WHERE id > %s AND nombre IS NOT NULL AND nombre_normalizado IS NULL "
            "ORDER BY id LIMIT %s",
            (desde_id, lote),
        ).fetchall()
        if not filas:
            return 0, None
        cur = conn.execute(
            "UPDATE adjudicaciones a SET nombre_normalizado = v.nombre, nif_normalizado = v.nif "
            "FROM unnest(%s::bigint[], %s::text[], %s::text[]) AS v(id, nombre, nif) "
            "WHERE a.id = v.id",
            (
                [int(f[0]) for f in filas],
                [normalize_company(f[1]) for f in filas],
                [normalize_nif(f[2]) for f in filas],
            ),
        )
        return int(cur.rowcount), int(filas[-1][0])


def list_pending_reviews(limit: int = 100) -> list[RevisionEmpresa]:
    with connect() as c:
        cur = c.execute(
            "SELECT q.id, q.nombre_original, q.alias_normalizado, q.nif, q.score, "
            "       q.candidato_empresa_id, e.nombre_canonico AS candidato_nombre, "
            "       e.nif_canonico AS candidato_nif, q.created_at "
            "FROM empresa_review_queue q "
            "LEFT JOIN empresas e ON e.empresa_id = q.candidato_empresa_id "
            "WHERE q.status = 'pending' ORDER BY q.score DESC LIMIT %s",
            (limit,),
        )
        return typed_rows(RevisionEmpresa, rows_to_dicts(cur))


def apply_review(review_id: int, *, accept: bool, resolved_by: str = "") -> int | None:
    """Resuelve una entrada de la cola.

    - accept=True: enlaza el alias al candidato y vincula las adjudicaciones
      pendientes que coincidan con (nombre, nif).
    - accept=False: crea una empresa nueva con ese alias y vincula igual.

    Devuelve el empresa_id final, o None si la entrada no existe / ya resuelta.
    """
    with connect() as c:
        row = c.execute(
            "SELECT nombre_original, alias_normalizado, nif, candidato_empresa_id "
            "FROM empresa_review_queue WHERE id = %s AND status = 'pending'",
            (review_id,),
        ).fetchone()
        if row is None:
            return None
        nombre_original, alias, nif, candidato_id = row

        if accept and candidato_id is not None:
            empresa_id = int(candidato_id)
        else:
            empresa_id = create_empresa(
                c, nombre_canonico=nombre_original.strip(), nif_canonico=nif
            )
        add_alias(c, empresa_id, alias, nif_variante=nif, fuente="review", confianza=1.0)
        if nif:
            set_nif_canonico_if_null(c, empresa_id, nif)

        # Vincular las adjudicaciones que estaban esperando esta decisión
        c.execute(
            f"UPDATE adjudicaciones {_ENLAZAR_SET} "
            "WHERE empresa_id IS NULL AND nombre = %s AND COALESCE(nif, '') = COALESCE(%s, '')",
            (empresa_id, now_utc_iso(), nombre_original, nif),
        )
        c.execute(
            "UPDATE empresa_review_queue SET status = %s, resolved_at = %s, resolved_by = %s "
            "WHERE id = %s",
            ("accepted" if accept else "rejected", now_utc_iso(), resolved_by, review_id),
        )
        return empresa_id


def resolution_stats() -> EstadisticasResolucion:
    """Métricas de cobertura del maestro: filas e importe enlazados."""
    with connect() as c:
        total, linked = c.execute(
            "SELECT COUNT(*), SUM(CASE WHEN empresa_id IS NOT NULL THEN 1 ELSE 0 END) "
            "FROM adjudicaciones"
        ).fetchone()
        imp_total, imp_linked = c.execute(
            "SELECT COALESCE(SUM(importe_adjudicado), 0), "
            "       COALESCE(SUM(CASE WHEN empresa_id IS NOT NULL THEN importe_adjudicado ELSE 0 END), 0) "
            "FROM adjudicaciones"
        ).fetchone()
        n_empresas = c.execute("SELECT COUNT(*) FROM empresas").fetchone()[0]
        n_pending = c.execute(
            "SELECT COUNT(*) FROM empresa_review_queue WHERE status = 'pending'"
        ).fetchone()[0]
    total = int(total or 0)
    linked = int(linked or 0)
    return {
        "adjudicaciones_total": total,
        "adjudicaciones_enlazadas": linked,
        "pct_filas": (linked / total * 100) if total else 0.0,
        "importe_total": float(imp_total or 0),
        "importe_enlazado": float(imp_linked or 0),
        "pct_importe": (float(imp_linked) / float(imp_total) * 100) if imp_total else 0.0,
        "empresas": int(n_empresas),
        "revisiones_pendientes": int(n_pending),
    }


# ── Adjudicatarios compuestos de PSCP ────────────────────────────────────────
#
# Hasta el 2026-11-06 el conector de PSCP guardaba como UN adjudicatario la
# fila que publica varios, con nombres, NIFs e importes unidos por ``||``; la
# resolución de entidades creaba con ella una empresa de nombre y NIF
# compuestos. El parser ya los reparte (``adjudicatarios_de_la_fila``); esto
# arregla lo guardado antes. Mismo criterio que el parser: el NIF solo se
# atribuye si tiene tantas posiciones como nombres, y el importe guardado no se
# reparte (el parser antiguo no sabía leer ``"1||2"``, así que el que hay es
# único para varias empresas y se contaría N veces).

_ADJ_COMPUESTA = "a.nombre LIKE '%||%'"

_PARTES_SQL = (
    "SELECT a.id AS origen, btrim(u.nombre) AS nombre, "
    "       CASE WHEN cardinality(string_to_array(a.nif, '||')) "
    "               = cardinality(string_to_array(a.nombre, '||')) "
    "            THEN nullif(btrim((string_to_array(a.nif, '||'))[u.pos]), '') END AS nif "
    "  FROM adjudicaciones a "
    "  CROSS JOIN LATERAL unnest(string_to_array(a.nombre, '||')) "
    "       WITH ORDINALITY AS u(nombre, pos) "
    f" WHERE {_ADJ_COMPUESTA} AND btrim(u.nombre) <> ''"
)

# Las columnas que no son de cada empresa (lote, fechas, ofertas, territorio)
# se copian; importe, es_pyme y empresa_id quedan a NULL. La resolución de
# entidades enlaza después las filas nuevas por su NIF.
_PARTIR_SQL = (
    f"WITH partes AS ({_PARTES_SQL}) "
    "INSERT INTO adjudicaciones (licitacion_id, nif, nombre, provincia, ccaa, nuts_code, "
    "       fecha_adjudicacion, n_ofertas_recibidas, oferta_minima, oferta_maxima, "
    "       result_code, result_description, fecha_extraccion, primera_extraccion, lote_id) "
    "SELECT a.licitacion_id, p.nif, p.nombre, a.provincia, a.ccaa, a.nuts_code, "
    "       a.fecha_adjudicacion, a.n_ofertas_recibidas, a.oferta_minima, a.oferta_maxima, "
    "       a.result_code, a.result_description, a.fecha_extraccion, "
    "       COALESCE(a.primera_extraccion, a.fecha_extraccion), a.lote_id "
    "  FROM partes p JOIN adjudicaciones a ON a.id = p.origen"
)

# Una empresa compuesta se queda si alguna adjudicación que NO es compuesta la
# referencia (no ocurre, pero borrarla rompería la FK) o si tiene predicciones
# de retención (FK sin cascada). Sus alias, miembros de UTE y candidaturas de
# revisión caen por ``ON DELETE CASCADE``.
_EMPRESAS_COMPUESTAS_SIN_USO = (
    "FROM empresas e WHERE e.nombre_canonico LIKE '%||%' "
    "AND NOT EXISTS (SELECT 1 FROM adjudicaciones a "
    "                 WHERE a.empresa_id = e.empresa_id AND NOT " + _ADJ_COMPUESTA + ") "
    "AND NOT EXISTS (SELECT 1 FROM predicciones_retencion p WHERE p.empresa_id = e.empresa_id)"
)


@dataclass(frozen=True)
class LimpiezaCompuestas:
    """Recuento de :func:`limpiar_adjudicatarios_compuestos`."""

    adjudicaciones_compuestas: int
    adjudicaciones_nuevas: int
    empresas_borradas: int


def limpiar_adjudicatarios_compuestos(*, aplicar: bool) -> LimpiezaCompuestas:
    """Parte las adjudicaciones con varios adjudicatarios y borra las empresas compuestas.

    Sin ``aplicar`` solo cuenta lo que haría. Con él, todo va en una
    transacción: si algo falla no queda ni la mitad partida ni la otra mitad
    sin borrar. Es idempotente: una segunda pasada no encuentra nada.
    """
    with connect() as c:
        compuestas = int(
            c.execute(f"SELECT count(*) FROM adjudicaciones a WHERE {_ADJ_COMPUESTA}").fetchone()[0]
        )
        if not aplicar:
            nuevas = int(c.execute(f"SELECT count(*) FROM ({_PARTES_SQL}) p").fetchone()[0])
            empresas = int(
                c.execute("SELECT count(*) " + _EMPRESAS_COMPUESTAS_SIN_USO).fetchone()[0]
            )
            return LimpiezaCompuestas(compuestas, nuevas, empresas)
        nuevas = c.execute(_PARTIR_SQL).rowcount
        # Las filas nuevas ya no llevan `||`: este DELETE solo ve las de origen.
        c.execute(f"DELETE FROM adjudicaciones a WHERE {_ADJ_COMPUESTA}")
        borradas = c.execute("DELETE " + _EMPRESAS_COMPUESTAS_SIN_USO).rowcount
        return LimpiezaCompuestas(compuestas, int(nuevas), int(borradas))
