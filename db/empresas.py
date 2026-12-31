"""Persistencia del maestro de empresas (entity resolution).

CRUD sobre ``empresas``, ``empresa_aliases``, ``ute_miembros`` y
``empresa_review_queue``. La lógica de resolución (cadena NIF → alias →
fuzzy) vive en ``services.entity_resolution``; este módulo solo toca BD.

Las funciones aceptan una conexión abierta para poder agrupar el backfill
en transacciones grandes (mismo motivo que ``replace_adjudicaciones_batch``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, NamedTuple, TypedDict

from db.connection import en_transaccion as en_transaccion
from db.database import connect, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import es_ute_sql
from shared.normalization import (
    nif_de_relleno,
    nif_de_ute,
    nif_identificador,
    normalize_nif,
    parse_ute_members,
    sin_prefijo_pais,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from db.connection import _PgConnAdapter

#: Prefijo de ``empresa_review_queue.resolved_by`` cuando decidió una regla y no
#: una persona: ``auto:<regla>`` (``services.empresas_dudosas``).
AUTO = "auto:"


class AdjudicacionSinEmpresa(TypedDict):
    """Adjudicación pendiente de enlazar (:func:`fetch_unlinked`)."""

    id: int
    #: El ``WHERE`` descarta los ``NULL``.
    nombre: str
    nif: str | None
    es_pyme: int | None


class RevisionEmpresa(TypedDict):
    """Entrada de ``empresa_review_queue`` con su candidato."""

    id: int
    nombre_original: str
    alias_normalizado: str
    nif: str | None
    score: float
    candidato_empresa_id: int | None
    candidato_nombre: str | None
    candidato_nif: str | None
    created_at: str
    #: ``pending``, ``accepted`` (unida al candidato) o ``rejected`` (separada).
    status: str
    resolved_at: str | None
    #: La regla que la decidió; ``None`` si está pendiente.
    regla: str | None


#: Qué parte de la cola se lista: lo que espera, o lo que decidió una regla y
#: nadie ha revisado todavía, todo junto o solo lo que unió o lo que separó.
EstadoRevision = Literal["pendientes", "automaticas", "unidas", "separadas"]


@dataclass
class CandidataEmpresa:
    """Lo que hace falta saber de una ficha para decidir si otra es la misma."""

    empresa_id: int
    nombre: str
    nif_canonico: str | None = None
    #: ``(alias normalizado, NIF con el que llegó)``. El NIF puede ir enmascarado:
    #: aquí es un indicio junto a su nombre, no una clave.
    variantes: set[tuple[str, str | None]] = field(default_factory=set)
    es_ute: bool = False
    #: Los NIF que una persona unió a esta ficha en la cola (:func:`unidas_por_persona`).
    unidos_por_persona: set[str] = field(default_factory=set)


class DecisionAutomatica(NamedTuple):
    """Una decisión tomada al entrar, para dejarla en la cola ya resuelta."""

    nombre_original: str
    alias_normalizado: str
    nif: str | None
    candidato_empresa_id: int
    score: float
    unida: bool
    regla: str
    empresa_resuelta_id: int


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


@dataclass
class EmpresaCaches:
    """Índices en memoria para resolución en batch.

    ``nif`` mapea NIF normalizado → empresa_id (canónicos y variantes), sin los
    de relleno ni los enmascarados, que no son clave de nadie.
    ``alias`` mapea nombre normalizado → empresa_id; si lo comparten una empresa y
    una UTE («Acme UTE» se normaliza como «Acme»), la empresa. ``alias_ute``, solo
    las UTE.
    """

    nif: dict[str, int]
    alias: dict[str, int]
    alias_by_length: dict[int, set[str]]
    nif_canonico: dict[int, str | None]  # empresa_id → nif_canonico actual
    utes: set[int] = field(default_factory=set)
    alias_ute: dict[str, int] = field(default_factory=dict)
    #: Los que guarda la ficha de una UTE sin ser de UTE, que no llevan a ella, y los
    #: guardados con ``ES`` delante. Se corrigen al reconocer a su empresa.
    nif_por_corregir: set[str] = field(default_factory=set)
    #: ``(ficha, NIF)`` de :func:`unidas_por_persona`.
    unidas_por_persona: set[tuple[int, str]] = field(default_factory=set)

    def anotar_alias(self, alias: str, empresa_id: int) -> None:
        """Registra el nombre sin quitárselo a quien ya lo tiene."""
        if empresa_id in self.utes:
            self.alias_ute.setdefault(alias, empresa_id)
        titular = self.alias.get(alias)
        if titular is None:
            self.alias_by_length.setdefault(len(alias), set()).add(alias)
        if titular is None or (titular in self.utes and empresa_id not in self.utes):
            self.alias[alias] = empresa_id


def _es_ute(marcada: bool, nif: str | None, nombre: str | None) -> bool:
    """La ficha es de una UTE. Con el NIF de una empresa, la marca sola no basta."""
    return bool(parse_ute_members(nombre)) or (marcada and (not nif or nif_de_ute(nif)))


def unidas_por_persona(conn: _PgConnAdapter) -> set[tuple[int, str]]:
    """``(ficha, NIF)`` que una persona unió en la cola: ninguna regla los separa."""
    return {
        (int(empresa_id), sin_prefijo_pais(nif))
        for empresa_id, nif in conn.execute(
            "SELECT COALESCE(q.empresa_resuelta_id, q.candidato_empresa_id), q.nif "
            "FROM empresa_review_queue q "
            f"WHERE q.status = 'accepted' AND q.nif IS NOT NULL AND NOT {_AUTOMATICA_SQL} "
            "AND COALESCE(q.empresa_resuelta_id, q.candidato_empresa_id) IS NOT NULL"
        ).fetchall()
    }


def load_caches(conn: _PgConnAdapter) -> EmpresaCaches:
    """Carga los índices NIF/alias de todas las empresas existentes."""
    caches = EmpresaCaches(
        nif={},
        alias={},
        alias_by_length={},
        nif_canonico={},
        unidas_por_persona=unidas_por_persona(conn),
    )
    for empresa_id, nif, marcada, nombre in conn.execute(
        f"SELECT e.empresa_id, e.nif_canonico, {es_ute_sql('e')}, "
        f"       CASE WHEN {es_ute_sql('e')} THEN e.nombre_canonico END FROM empresas e"
    ).fetchall():
        caches.nif_canonico[int(empresa_id)] = nif
        es_ute = _es_ute(marcada, nif, nombre)
        if es_ute:
            caches.utes.add(int(empresa_id))
        if not nif or nif_de_relleno(nif):
            continue
        clave = sin_prefijo_pais(nif)
        de_un_socio = es_ute and not nif_de_ute(nif)
        if de_un_socio or clave != nif:
            caches.nif_por_corregir.add(clave)
        # Entre la ficha con prefijo y la que no lo lleva, manda esta.
        if not de_un_socio and (clave == nif or clave not in caches.nif):
            caches.nif[clave] = int(empresa_id)

    decididos = set(caches.nif)
    for empresa_id, alias, nif_var in conn.execute(
        "SELECT empresa_id, alias_normalizado, nif_variante FROM empresa_aliases"
    ).fetchall():
        caches.anotar_alias(alias, int(empresa_id))
        if not nif_var or nif_de_relleno(nif_var):
            continue
        clave = sin_prefijo_pais(nif_var)
        if (int(empresa_id), clave) in caches.unidas_por_persona and clave not in decididos:
            # Lo que unió una persona manda sobre las demás variantes.
            caches.nif[clave] = int(empresa_id)
            decididos.add(clave)
        # Con una UTE se publica a veces el NIF de un socio: no lleva a la UTE.
        elif int(empresa_id) not in caches.utes or nif_de_ute(clave):
            caches.nif.setdefault(clave, int(empresa_id))
    return caches


def cargar_candidatas(
    conn: _PgConnAdapter, *, alias: Collection[str] = (), ids: Collection[int] = ()
) -> list[CandidataEmpresa]:
    """Fichas con alguno de esos nombres normalizados, más las de ``ids``.

    Aparte de :func:`load_caches`, que se carga entera en cada lote: aquí van el
    nombre y todas las variantes, y solo hacen falta para las pocas que dudan.
    """
    if not alias and not ids:
        return []
    fichas: dict[int, CandidataEmpresa] = {}
    for empresa_id, nombre, nif, marcada, variante, nif_variante in conn.execute(
        f"SELECT e.empresa_id, e.nombre_canonico, e.nif_canonico, {es_ute_sql('e')}, "
        "       a.alias_normalizado, a.nif_variante "
        "FROM empresas e LEFT JOIN empresa_aliases a ON a.empresa_id = e.empresa_id "
        "WHERE e.empresa_id IN (SELECT unnest(%s::int[]) UNION "
        "      SELECT empresa_id FROM empresa_aliases WHERE alias_normalizado = ANY(%s)) "
        "ORDER BY e.empresa_id",
        (list(ids), list(alias)),
    ).fetchall():
        ficha = fichas.setdefault(
            int(empresa_id),
            CandidataEmpresa(
                int(empresa_id), str(nombre), nif, es_ute=_es_ute(marcada, nif, nombre)
            ),
        )
        if variante:
            ficha.variantes.add((variante, nif_variante))
    for empresa_id, nif in unidas_por_persona(conn):
        if empresa_id in fichas:
            fichas[empresa_id].unidos_por_persona.add(nif)
    return list(fichas.values())


def create_empresa(
    conn: _PgConnAdapter,
    *,
    nombre_canonico: str,
    nif_canonico: str | None = None,
    es_ute: bool = False,
    es_pyme: int | None = None,
) -> int:
    """Da de alta una ficha. Un NIF de relleno o enmascarado se queda a ``NULL``.

    Con un NIF de UTE nace marcada como tal, diga lo que diga su nombre.
    """
    if nif_de_relleno(nif_canonico):
        nif_canonico = None
    now = now_utc_iso()
    cur = conn.execute(
        "INSERT INTO empresas (nif_canonico, nombre_canonico, es_ute, es_pyme, created_at, updated_at) "
        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING empresa_id",
        (
            nif_canonico,
            nombre_canonico,
            int(es_ute or nif_de_ute(nif_canonico)),
            es_pyme,
            now,
            now,
        ),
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

    Devuelve True si se actualizó. No pisa un NIF existente, salvo que sea el mismo
    con ``ES`` delante: un conflicto NIF nuevo vs NIF canónico va a la cola de
    revisión, no aquí. Uno de relleno o enmascarado no se guarda nunca. Uno de UTE
    marca la ficha como UTE, y una UTE no recibe otro. Si el de la empresa lo guardaba
    la ficha de una UTE, se le quita.
    """
    if nif_de_relleno(nif):
        return False
    ahora = now_utc_iso()
    de_ute = int(nif_de_ute(nif))
    grafias = _grafias(nif)
    # `es_ute <= 0` deja fuera a las UTE; `<= 1`, a ninguna.
    puede_recibirlo = (
        "e.empresa_id = %s AND e.es_ute <= %s AND (e.nif_canonico IS NULL OR e.nif_canonico = %s)"
    )
    destino = (empresa_id, de_ute, f"ES{nif}")
    if not de_ute:
        guardado = conn.execute(
            "SELECT u.empresa_id, u.nombre_canonico FROM empresas u, empresas e "
            "WHERE u.nif_canonico = ANY(%s) AND u.es_ute = 1 AND u.empresa_id <> e.empresa_id "
            f"AND {puede_recibirlo}",
            (grafias, *destino),
        ).fetchall()
        utes = [int(id_) for id_, nombre in guardado if parse_ute_members(nombre)]
        if utes:
            conn.execute(
                "UPDATE empresas SET nif_canonico = NULL, updated_at = %s "
                "WHERE empresa_id = ANY(%s)",
                (ahora, utes),
            )
    cur = conn.execute(
        "UPDATE empresas e SET nif_canonico = %s, es_ute = GREATEST(e.es_ute, %s), "
        f"      updated_at = %s WHERE {puede_recibirlo} "
        "AND NOT EXISTS (SELECT 1 FROM empresas o "
        "                 WHERE o.nif_canonico = ANY(%s) AND o.empresa_id <> e.empresa_id) "
        "RETURNING e.empresa_id",
        (nif, de_ute, ahora, *destino, grafias),
    )
    return cur.fetchone() is not None


def _grafias(nif: str) -> list[str]:
    """Las formas en que una ficha puede tener guardado ese NIF: sin prefijo y con ``ES``."""
    return [nif, f"ES{nif}"]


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
    """Encola un match que aún no se puede decidir. Idempotente para pendientes."""
    conn.execute(
        "INSERT INTO empresa_review_queue "
        "(nombre_original, alias_normalizado, nif, candidato_empresa_id, score, status, created_at) "
        "VALUES (%s, %s, %s, %s, %s, 'pending', %s) "
        "ON CONFLICT (alias_normalizado, COALESCE(nif, ''), candidato_empresa_id) "
        "WHERE status = 'pending' DO NOTHING",
        (nombre_original, alias_normalizado, nif, candidato_empresa_id, score, now_utc_iso()),
    )


def registrar_decisiones(conn: _PgConnAdapter, decisiones: Sequence[DecisionAutomatica]) -> None:
    """Deja en la cola, ya resuelto, lo que una regla decidió sin encolarlo.

    Es el rastro que permite consultarlo y deshacerlo (:func:`apply_review`).
    """
    if not decisiones:
        return
    ahora = now_utc_iso()
    conn.executemany(
        "INSERT INTO empresa_review_queue "
        "(nombre_original, alias_normalizado, nif, candidato_empresa_id, score, status, "
        " created_at, resolved_at, resolved_by, empresa_resuelta_id) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        [
            (
                d.nombre_original,
                d.alias_normalizado,
                d.nif,
                d.candidato_empresa_id,
                d.score,
                "accepted" if d.unida else "rejected",
                ahora,
                ahora,
                f"{AUTO}{d.regla}",
                d.empresa_resuelta_id,
            )
            for d in decisiones
        ],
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


def normalizar_lote(
    *, desde_id: int, lote: int, solo_vacias: bool = True
) -> tuple[int, int | None]:
    """Normaliza el siguiente lote de adjudicaciones con nombre y sin ``nombre_normalizado``.

    Es el backfill de ``v191`` (``scripts/backfill_adj_normalizado.py``), con la
    misma ``shared.normalization`` que el upsert. Una transacción por lote.
    Devuelve ``(filas escritas, último id)``; ``None`` como id es que no quedaba
    nada desde ``desde_id``. Un nombre que normaliza a ``None`` se queda a
    ``NULL`` y el recorrido sigue por ``id``, así que no se repite.

    Con ``solo_vacias=False`` revisa todas y reescribe las que la regla actual
    normaliza de otra forma: es lo que corre ``scheduler/reprocesos.py``.
    """
    from shared.normalization import normalize_company

    vacias = "AND nombre_normalizado IS NULL " if solo_vacias else ""
    with connect() as conn:
        filas = conn.execute(
            "SELECT id, nombre, nif FROM adjudicaciones "
            f"WHERE id > %s AND nombre IS NOT NULL {vacias}"
            "ORDER BY id LIMIT %s",
            (desde_id, lote),
        ).fetchall()
        if not filas:
            return 0, None
        cur = conn.execute(
            "UPDATE adjudicaciones a SET nombre_normalizado = v.nombre, nif_normalizado = v.nif "
            "FROM unnest(%s::bigint[], %s::text[], %s::text[]) AS v(id, nombre, nif) "
            "WHERE a.id = v.id AND (a.nombre_normalizado, a.nif_normalizado) "
            "IS DISTINCT FROM (v.nombre, v.nif)",
            (
                [int(f[0]) for f in filas],
                [normalize_company(f[1]) for f in filas],
                [normalize_nif(f[2]) for f in filas],
            ),
        )
        return int(cur.rowcount), int(filas[-1][0])


#: Decidida por una regla y sin que nadie la haya confirmado ni deshecho.
_AUTOMATICA_SQL = f"starts_with(COALESCE(q.resolved_by, ''), '{AUTO}')"

_FILTRO_REVISIONES_SQL: dict[EstadoRevision, str] = {
    "pendientes": "WHERE q.status = 'pending'",
    "automaticas": f"WHERE {_AUTOMATICA_SQL}",
    "unidas": f"WHERE {_AUTOMATICA_SQL} AND q.status = 'accepted'",
    "separadas": f"WHERE {_AUTOMATICA_SQL} AND q.status = 'rejected'",
}


def contar_reviews(estado: EstadoRevision = "pendientes") -> int:
    """Cuántas entradas tiene esa parte de la cola, quepan o no en una página."""
    with connect() as c:
        fila = c.execute(
            f"SELECT COUNT(*) FROM empresa_review_queue q {_FILTRO_REVISIONES_SQL[estado]}"
        ).fetchone()
    return int(fila[0]) if fila else 0


def list_reviews(
    limit: int | None = 100, estado: EstadoRevision = "pendientes", offset: int = 0
) -> list[RevisionEmpresa]:
    """La cola: lo que espera, o lo que decidió una regla. ``limit=None`` la trae entera."""
    orden = "q.score DESC, q.id" if estado == "pendientes" else "q.resolved_at DESC, q.id DESC"
    with connect() as c:
        cur = c.execute(
            "SELECT q.id, q.nombre_original, q.alias_normalizado, q.nif, q.score, "
            "       q.candidato_empresa_id, e.nombre_canonico AS candidato_nombre, "
            "       e.nif_canonico AS candidato_nif, q.created_at, q.status, q.resolved_at, "
            f"      CASE WHEN {_AUTOMATICA_SQL} "
            f"           THEN substr(q.resolved_by, {len(AUTO) + 1}) END AS regla "
            "FROM empresa_review_queue q "
            "LEFT JOIN empresas e ON e.empresa_id = q.candidato_empresa_id "
            f"{_FILTRO_REVISIONES_SQL[estado]} ORDER BY {orden} LIMIT %s OFFSET %s",
            (limit, offset),
        )
        return typed_rows(RevisionEmpresa, rows_to_dicts(cur))


def _adjudicaciones_de_la_identidad(
    conn: _PgConnAdapter, *, nombre: str, alias: str, nif: str | None, empresa_id: int | None
) -> list[int]:
    """Ids de las adjudicaciones de ``empresa_id`` con ese nombre y ese NIF.

    Casa por la identidad normalizada, que es la clave de la cola: con el texto
    crudo se quedaban sin enlazar las grafías de un mismo nombre y las filas cuyo
    NIF la cola guarda a ``NULL`` por no identificar a nadie. ``nombre`` cubre las
    que aún no tienen ``nombre_normalizado``. ``ES`` delante no hace otro NIF.
    """
    ambito = "empresa_id IS NULL" if empresa_id is None else "empresa_id = %s"
    parametros = () if empresa_id is None else (empresa_id,)
    filas = conn.execute(
        f"SELECT id, nif FROM adjudicaciones WHERE {ambito} "
        "AND (nombre_normalizado = %s OR nombre = %s)",
        (*parametros, alias, nombre),
    ).fetchall()
    clave = nif_identificador(nif)
    return [
        int(adj_id)
        for adj_id, nif_adj in filas
        if normalize_nif(nif_adj) == nif
        or (nif_identificador(nif_adj) == clave and (clave or nif is None))
    ]


def mover_adjudicaciones(conn: _PgConnAdapter, destinos: Sequence[tuple[int, int]]) -> None:
    """Pasa adjudicaciones ya enlazadas a otra ficha: ``(adjudicacion_id, empresa_id)``.

    No toca ``primera_extraccion``: son contratos ya vistos, y quien sigue a la
    empresa de destino no tiene que recibirlos como nuevos. Las predicciones de
    retención de la ficha de origen se borran (las recalcula el scoring) y las del
    histórico, que se miden contra el desenlace, siguen a su adjudicación.
    """
    if not destinos:
        return
    movidas = conn.execute(
        "UPDATE adjudicaciones a SET empresa_id = v.destino "
        "FROM (SELECT o.id, o.empresa_id AS origen, d.destino "
        "        FROM unnest(%s::bigint[], %s::int[]) AS d(id, destino) "
        "        JOIN adjudicaciones o ON o.id = d.id) v "
        "WHERE a.id = v.id AND v.origen IS DISTINCT FROM v.destino "
        "RETURNING a.licitacion_id, v.origen, v.destino",
        ([d[0] for d in destinos], [d[1] for d in destinos]),
    ).fetchall()
    ternas = sorted({(str(lic), int(origen), int(destino)) for lic, origen, destino in movidas})
    if not ternas:
        return
    columnas = ([t[0] for t in ternas], [t[1] for t in ternas], [t[2] for t in ternas])
    conn.execute(
        "DELETE FROM predicciones_retencion p "
        "USING unnest(%s::text[], %s::int[]) AS v(licitacion_id, origen) "
        "WHERE p.licitacion_id = v.licitacion_id AND p.empresa_id = v.origen "
        "AND NOT EXISTS (SELECT 1 FROM adjudicaciones a "
        "                 WHERE a.licitacion_id = v.licitacion_id AND a.empresa_id = v.origen)",
        columnas[:2],
    )
    # Dos fichas pueden recibir la misma predicción (dos lotes repartidos): va a una.
    conn.execute(
        "UPDATE predicciones_retencion_historico p SET empresa_id = v.destino "
        "FROM (SELECT licitacion_id, origen, min(destino) AS destino "
        "        FROM unnest(%s::text[], %s::int[], %s::int[]) AS t(licitacion_id, origen, destino) "
        "       GROUP BY licitacion_id, origen) v "
        "WHERE p.licitacion_id = v.licitacion_id AND p.empresa_id = v.origen "
        "AND NOT EXISTS (SELECT 1 FROM adjudicaciones a "
        "                 WHERE a.licitacion_id = v.licitacion_id AND a.empresa_id = v.origen) "
        "AND NOT EXISTS (SELECT 1 FROM predicciones_retencion_historico h "
        "                 WHERE h.licitacion_id = p.licitacion_id AND h.empresa_id = v.destino "
        "                   AND h.model_version = p.model_version)",
        columnas,
    )


def _ficha_propia(
    conn: _PgConnAdapter, *, nombre: str, alias: str, nif: str | None, candidato_id: int | None
) -> int:
    """Ficha para quien no es el candidato: la que ya tenga esa identidad, o una nueva.

    El NIF que identifica a otra ficha manda aunque el nombre difiera, también si
    es una variante que alguien unió a mano: darlo de alta otra vez chocaría con
    el índice único de ``nif_canonico`` o se lo quitaría a esa ficha. La de una UTE
    no vale para la empresa que trae su propio NIF, salvo que las uniera una persona.
    """
    clave = nif_identificador(nif)
    grafias = _grafias(clave) if clave else []
    es_empresa = bool(nif) and not nif_de_ute(nif) and not parse_ute_members(nombre)
    existentes = conn.execute(
        f"SELECT f.empresa_id, {es_ute_sql('e')}, e.nif_canonico, e.nombre_canonico FROM ("
        " SELECT empresa_id, 0 AS orden FROM empresas WHERE nif_canonico = ANY(%s) "
        " UNION ALL "
        " SELECT empresa_id, 1 FROM empresa_aliases WHERE nif_variante = ANY(%s) "
        " UNION ALL "
        " SELECT empresa_id, 2 FROM empresa_aliases "
        "  WHERE alias_normalizado = %s AND COALESCE(nif_variante, '') = COALESCE(%s, '')"
        ") f JOIN empresas e ON e.empresa_id = f.empresa_id "
        "WHERE f.empresa_id IS DISTINCT FROM %s ORDER BY f.orden, f.empresa_id",
        (grafias, grafias, alias, nif, candidato_id),
    ).fetchall()
    for existente, *ficha in existentes:
        identidad = (int(existente), clave or nif)
        ute_ajena = es_empresa and _es_ute(*ficha)
        if not ute_ajena or identidad in unidas_por_persona(conn):
            return int(existente)
    empresa_id = create_empresa(conn, nombre_canonico=nombre.strip())
    if clave:
        set_nif_canonico_if_null(conn, empresa_id, clave)
    return empresa_id


def _soltar_identidad(conn: _PgConnAdapter, empresa_id: int, alias: str, nif: str | None) -> None:
    """Quita de una ficha el alias y el NIF que le puso una decisión que se deshace.

    La ficha se queda aunque no conserve contratos: puede seguirla alguien.
    """
    conn.execute(
        "DELETE FROM empresa_aliases WHERE empresa_id = %s AND alias_normalizado = %s "
        "AND COALESCE(nif_variante, '') = ANY(%s)",
        (empresa_id, alias, _grafias(nif or "")),
    )
    if nif:
        conn.execute(
            "UPDATE empresas SET nif_canonico = NULL, updated_at = %s "
            "WHERE empresa_id = %s AND nif_canonico = ANY(%s)",
            (now_utc_iso(), empresa_id, _grafias(nif)),
        )


def apply_review(
    review_id: int, *, accept: bool, resolved_by: str = "", candidato_id: int | None = None
) -> int | None:
    """Resuelve una entrada de la cola, o corrige lo que decidió una regla.

    - accept=True: enlaza el alias al candidato y vincula las adjudicaciones
      pendientes que coincidan con (nombre, nif).
    - accept=False: la lleva a una ficha propia con ese alias y vincula igual.

    Sobre una entrada que resolvió una regla (``auto:…``), una persona confirma
    (misma decisión: solo queda a su nombre) o deshace (la contraria: se mueven
    las adjudicaciones, el alias y el NIF). Lo que decidió una persona no se
    vuelve a tocar, ni a mano ni por regla.

    ``candidato_id`` sustituye al candidato guardado cuando quien decide ha
    encontrado una ficha mejor con ese mismo nombre.

    Devuelve el empresa_id final, o None si la entrada no existe / ya resuelta.
    """
    por_regla = resolved_by.startswith(AUTO)
    with connect() as c:
        row = c.execute(
            "SELECT q.nombre_original, q.alias_normalizado, q.nif, q.candidato_empresa_id, "
            "       q.status, q.empresa_resuelta_id "
            "FROM empresa_review_queue q WHERE q.id = %s "
            f"AND (q.status = 'pending' OR (%s AND {_AUTOMATICA_SQL})) FOR UPDATE",
            (review_id, not por_regla),
        ).fetchone()
        if row is None:
            return None
        nombre_original, alias, nif, candidato_guardado, status, resuelta_id = row
        candidato = candidato_id if candidato_id is not None else candidato_guardado
        nuevo_status = "accepted" if accept else "rejected"
        clave = nif_identificador(nif)
        # Un «ORG0002» no se guarda junto al nombre: no dice nada de nadie.
        variante = clave or (nif if nif and "*" in nif else None)

        if status == nuevo_status and resuelta_id is not None:
            empresa_id = int(resuelta_id)
        else:
            origen = int(resuelta_id) if status != "pending" and resuelta_id is not None else None
            if origen is not None:
                _soltar_identidad(c, origen, alias, variante)
            empresa_id = (
                int(candidato)
                if accept and candidato is not None
                else _ficha_propia(
                    c, nombre=nombre_original, alias=alias, nif=variante, candidato_id=candidato
                )
            )
            add_alias(c, empresa_id, alias, nif_variante=variante, fuente="review", confianza=1.0)
            if clave:
                set_nif_canonico_if_null(c, empresa_id, clave)

            # Vincular las adjudicaciones que estaban esperando esta decisión y,
            # si deshace otra, las que aquella llevó a la ficha equivocada.
            esperaban = _adjudicaciones_de_la_identidad(
                c, nombre=nombre_original, alias=alias, nif=nif, empresa_id=None
            )
            link_adjudicaciones(c, [(empresa_id, adj_id) for adj_id in esperaban])
            if origen is not None:
                mal_puestas = _adjudicaciones_de_la_identidad(
                    c, nombre=nombre_original, alias=alias, nif=nif, empresa_id=origen
                )
                mover_adjudicaciones(c, [(adj_id, empresa_id) for adj_id in mal_puestas])
        c.execute(
            "UPDATE empresa_review_queue SET status = %s, resolved_at = %s, resolved_by = %s, "
            "       candidato_empresa_id = %s, empresa_resuelta_id = %s "
            "WHERE id = %s",
            (nuevo_status, now_utc_iso(), resolved_by, candidato, empresa_id, review_id),
        )
        return empresa_id


def resolution_stats() -> EstadisticasResolucion:
    """Métricas de cobertura del maestro: filas e importe enlazados."""
    with connect() as c:
        total, linked, imp_total, imp_linked = c.execute(
            "SELECT COUNT(*), COUNT(empresa_id), COALESCE(SUM(importe_adjudicado), 0), "
            "       COALESCE(SUM(importe_adjudicado) FILTER (WHERE empresa_id IS NOT NULL), 0) "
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
