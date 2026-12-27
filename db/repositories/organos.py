"""Persistencia del maestro de órganos de contratación (C1.2, ADR-032, D22).

Todo el SQL del maestro vive aquí (ADR-022). La lógica de resolución —qué
grafías son el mismo órgano, cuándo hace falta que lo mire un humano— está en
``services/organos.py``: es dominio, no persistencia.

El esquema lo crea ``v114``; ``licitaciones.organo_id`` lo añade ``v115``.
"""

from __future__ import annotations

from typing import TypedDict

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import decision_automatica_sql, rows_to_dicts, typed_rows


class OrganoClave(TypedDict):
    """Lo que ``services/organos.py`` lee de un órgano resuelto: su id y su
    grafía canónica plegada, para no registrar como alias la misma grafía."""

    organo_id: int
    nombre_normalizado: str


#: Columnas de :class:`OrganoClave`, en el orden del ``SELECT``.
COLUMNAS_ORGANO_CLAVE: tuple[str, ...] = tuple(OrganoClave.__annotations__)


def _columnas(alias: str) -> str:
    return ", ".join(f"{alias}.{col}" for col in COLUMNAS_ORGANO_CLAVE)


def get_by_dir3(dir3: str) -> OrganoClave | None:
    """Órgano por su código DIR3. Es la resolución sin ambigüedad."""
    with connect_read() as c:
        filas = typed_rows(
            OrganoClave,
            rows_to_dicts(
                c.execute(
                    f"SELECT {_columnas('o')} FROM organos o WHERE o.dir3 = %s LIMIT 1",
                    (dir3,),
                )
            ),
        )
    return filas[0] if filas else None


def get_by_nombre_normalizado(nombre_normalizado: str) -> OrganoClave | None:
    """Órgano por su nombre normalizado, mirando también los alias.

    Los alias importan: el maestro guarda **una** grafía canónica, y las demás
    llegan por `organo_aliases`. Sin consultarlos, cada variante crearía un
    órgano nuevo y el maestro no serviría de nada.
    """
    with connect_read() as c:
        filas = typed_rows(
            OrganoClave,
            rows_to_dicts(
                c.execute(
                    f"SELECT {_columnas('o')} FROM organos o "
                    "WHERE o.nombre_normalizado = %s "
                    "UNION ALL "
                    f"SELECT {_columnas('o')} FROM organos o "
                    "JOIN organo_aliases a ON a.organo_id = o.organo_id "
                    "WHERE a.alias_normalizado = %s "
                    "LIMIT 1",
                    (nombre_normalizado, nombre_normalizado),
                )
            ),
        )
    return filas[0] if filas else None


def crear(
    *,
    nombre_canonico: str,
    nombre_normalizado: str,
    dir3: str | None = None,
    ccaa: str | None = None,
    tipo: str | None = None,
    url_perfil: str | None = None,
) -> int:
    """Crea un órgano y devuelve su id. Idempotente por DIR3 y por nombre.

    El `ON CONFLICT DO NOTHING` más el `SELECT` de rescate cubren la carrera
    entre dos lotes del backfill: los índices únicos de `v114` son la garantía
    real, y este código solo evita que la carrera sea un error.
    """
    ahora = now_utc_iso()
    with connect() as c:
        c.execute(
            "INSERT INTO organos "
            "(dir3, nombre_canonico, nombre_normalizado, ccaa, tipo, url_perfil, "
            " created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT DO NOTHING",
            (dir3, nombre_canonico, nombre_normalizado, ccaa, tipo, url_perfil, ahora, ahora),
        )
        fila = c.execute(
            "SELECT organo_id FROM organos WHERE nombre_normalizado = %s",
            (nombre_normalizado,),
        ).fetchone()
    if not fila:
        raise RuntimeError(f"no se pudo crear ni recuperar el órgano {nombre_normalizado!r}")
    return int(fila[0])


def anadir_alias(
    organo_id: int,
    *,
    alias_normalizado: str,
    alias_original: str | None = None,
    dir3_variante: str | None = None,
    fuente: str = "",
    confianza: float = 1.0,
) -> None:
    """Registra una grafía del órgano. Idempotente por `(organo_id, alias)`."""
    with connect() as c:
        c.execute(
            "INSERT INTO organo_aliases "
            "(organo_id, alias_normalizado, alias_original, dir3_variante, fuente, "
            " confianza, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT DO NOTHING",
            (
                organo_id,
                alias_normalizado,
                alias_original,
                dir3_variante,
                fuente,
                confianza,
                now_utc_iso(),
            ),
        )


def encolar_revision(
    *,
    nombre_original: str,
    alias_normalizado: str,
    dir3: str | None = None,
    candidato_organo_id: int | None = None,
    score: float = 0.0,
) -> None:
    """Encola una fusión dudosa para que la decida un humano.

    Dos organismos distintos pueden tener nombres casi idénticos —los «Servicio
    de Salud» de dos comunidades— y fusionarlos junta dos historiales de
    contratación que no son el mismo. Ese error no se detecta mirando la ficha,
    así que no se decide solo.
    """
    with connect() as c:
        c.execute(
            "INSERT INTO organo_review_queue "
            "(nombre_original, alias_normalizado, dir3, candidato_organo_id, score, "
            " status, created_at) "
            "VALUES (%s, %s, %s, %s, %s, 'pending', %s) "
            "ON CONFLICT DO NOTHING",
            (nombre_original, alias_normalizado, dir3, candidato_organo_id, score, now_utc_iso()),
        )


def revision_pendiente_count() -> int:
    """Tamaño de la cola de revisión humana. Se publica en `/analytics/quality`."""
    with connect_read() as c:
        fila = c.execute(
            "SELECT COUNT(*) FROM organo_review_queue WHERE status = 'pending'"
        ).fetchone()
    return int(fila[0] or 0) if fila else 0


class RevisionPendienteRow(TypedDict):
    """Una fila de :func:`listar_pendientes`."""

    id: int
    nombre_original: str
    alias_normalizado: str
    dir3: str | None
    candidato_organo_id: int | None
    score: float
    created_at: str
    #: ``LEFT JOIN`` al maestro: ``None`` sin candidato.
    candidato_nombre: str | None
    candidato_dir3: str | None
    status: str
    #: ``auto:<regla>`` si la decidió ``services.organos_revision``.
    resolved_by: str | None
    resolved_at: str | None


class RevisionResueltaRow(TypedDict):
    """El ``RETURNING`` de :func:`resolver_revision`."""

    id: int
    nombre_original: str
    alias_normalizado: str
    dir3: str | None
    candidato_organo_id: int | None
    nombre_plano: str
    #: ``pending``, o lo que había decidido una regla y ahora se corrige.
    status_previo: str


class GrafiaSinResolver(TypedDict):
    """Una fila de :func:`grafias_sin_resolver`."""

    nombre: str
    expedientes: int
    ccaa: str | None


class CandidatoOrgano(TypedDict):
    """Una fila de :func:`candidatos_por_palabras`."""

    organo_id: int
    nombre_normalizado: str


def listar_pendientes(*, limit: int = 200) -> list[RevisionPendienteRow]:
    """Lo que se puede decidir: lo pendiente y, detrás, lo que decidió una regla.

    Lo más reciente primero. La lee ``GET /admin/revision/organos``; el candidato
    llega con su nombre para que la decisión se tome viendo las dos grafías. Lo
    que decidió una persona no sale: desde aquí no se reabre.
    """
    with connect_read() as c:
        return typed_rows(
            RevisionPendienteRow,
            rows_to_dicts(
                c.execute(
                    "SELECT q.id, q.nombre_original, q.alias_normalizado, q.dir3, "
                    "       q.candidato_organo_id, q.score, q.created_at, "
                    "       o.nombre_canonico AS candidato_nombre, o.dir3 AS candidato_dir3, "
                    "       q.status, q.resolved_by, q.resolved_at "
                    "FROM organo_review_queue q "
                    "LEFT JOIN organos o ON o.organo_id = q.candidato_organo_id "
                    f"WHERE q.status = 'pending' OR {decision_automatica_sql('q')} "
                    "ORDER BY q.status = 'pending' DESC, q.created_at DESC, q.id DESC LIMIT %s",
                    (limit,),
                )
            ),
        )


#: Estados con los que se cierra un ítem de la cola.
ESTADOS_RESUELTOS = ("accepted", "rejected")


def resolver_revision(
    revision_id: int, *, status: str, resolved_by: str
) -> RevisionResueltaRow | None:
    """Cierra un ítem de la cola y devuelve lo que hace falta para aplicarlo.

    Solo uno **pendiente** o uno que decidió una regla (``auto:…``): lo que
    decidió una persona no se reabre. Reclama la fila con ``FOR UPDATE``: de dos
    decisiones simultáneas sobre el mismo ítem solo una la recibe, y la otra
    ``None``. Los efectos (alias, órgano nuevo, asignación) los aplica después
    ``services.organos.decidir_revision``, que con ``status_previo`` sabe si
    además tiene que deshacer los de la regla.

    ``nombre_plano`` es ``lower(btrim(nombre_original))``: el mismo predicado con
    el que :func:`asignar_a_licitaciones` encuentra la grafía cruda en
    ``licitaciones``. No sirve ``alias_normalizado``, que es la forma plegada
    para comparar órganos y no aparece tal cual en ninguna fila.
    """
    if status not in ESTADOS_RESUELTOS:
        raise ValueError(f"estado de cierre inválido: {status!r}")
    with connect() as c:
        filas = typed_rows(
            RevisionResueltaRow,
            rows_to_dicts(
                c.execute(
                    "WITH previa AS (SELECT id, status FROM organo_review_queue "
                    f"  WHERE id = %s AND (status = 'pending' OR {decision_automatica_sql()}) "
                    "  FOR UPDATE) "
                    "UPDATE organo_review_queue q "
                    "SET status = %s, resolved_at = %s, resolved_by = %s "
                    "FROM previa WHERE q.id = previa.id "
                    "RETURNING q.id, q.nombre_original, q.alias_normalizado, q.dir3, "
                    "          q.candidato_organo_id, previa.status AS status_previo, "
                    "          lower(btrim(q.nombre_original)) AS nombre_plano",
                    (revision_id, status, now_utc_iso(), resolved_by),
                )
            ),
        )
    return filas[0] if filas else None


def ids_plataforma_de_grafia(grafia: str) -> set[str]:
    """Los ``ID_PLATAFORMA`` que PLACSP da al órgano en las filas con esa grafía exacta.

    Es el identificador del perfil del contratante: 14 o 15 dígitos. El resto de
    lo que guarda ``organo_ref_fuente`` (NIF, texto libre de las agregadas) no
    identifica a un órgano: una administración entera comparte su NIF.
    """
    with connect_read() as c:
        filas = c.execute(
            "SELECT DISTINCT organo_ref_fuente FROM licitaciones "
            "WHERE organo_contratacion = %s AND organo_ref_fuente ~ '^[0-9]{14,15}$'",
            (grafia,),
        ).fetchall()
    return {str(f[0]) for f in filas}


def ids_plataforma_de_organo(organo_id: int) -> set[str]:
    """Como :func:`ids_plataforma_de_grafia`, de las filas ya asignadas a un órgano."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT DISTINCT organo_ref_fuente FROM licitaciones "
            "WHERE organo_id = %s AND organo_ref_fuente ~ '^[0-9]{14,15}$'",
            (organo_id,),
        ).fetchall()
    return {str(f[0]) for f in filas}


def grafias_de_organo(organo_id: int) -> list[str]:
    """Las formas de escribir el nombre en las licitaciones de un órgano."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT DISTINCT organo_contratacion FROM licitaciones "
            "WHERE organo_id = %s AND organo_contratacion IS NOT NULL",
            (organo_id,),
        ).fetchall()
    return [str(f[0]) for f in filas]


def mover_grafia(origen: int, destino: int, *, grafia: str, limit: int) -> int:
    """Pasa un lote de licitaciones con esa grafía de un órgano a otro."""
    with connect() as c:
        cur = c.execute(
            "UPDATE licitaciones SET organo_id = %s "
            "WHERE id_externo IN ("
            "  SELECT id_externo FROM licitaciones "
            "  WHERE organo_id = %s AND organo_contratacion = %s LIMIT %s"
            ")",
            (destino, origen, grafia, limit),
        )
        return int(cur.rowcount)


def quitar_alias(organo_id: int, alias_normalizado: str) -> None:
    """Retira una grafía del órgano: la próxima vez no resuelve a él."""
    with connect() as c:
        c.execute(
            "DELETE FROM organo_aliases WHERE organo_id = %s AND alias_normalizado = %s",
            (organo_id, alias_normalizado),
        )


def absorber(origen: int, destino: int) -> None:
    """Funde *origen*, ya sin licitaciones, en *destino*: alias, cuentas y la fila.

    Hay que borrar la fila: :func:`get_by_nombre_normalizado` mira el maestro
    antes que los alias, y con ella ahí la grafía seguiría resolviendo a *origen*.
    """
    with connect() as c:
        c.execute(
            "INSERT INTO organo_aliases (organo_id, alias_normalizado, alias_original, "
            " dir3_variante, fuente, confianza, created_at) "
            "SELECT %s, alias_normalizado, alias_original, dir3_variante, fuente, "
            "       confianza, created_at FROM organo_aliases WHERE organo_id = %s "
            "ON CONFLICT DO NOTHING",
            (destino, origen),
        )
        c.execute(
            "UPDATE cuenta_organos SET organo_id = %s WHERE organo_id = %s", (destino, origen)
        )
        c.execute(
            "UPDATE organo_review_queue SET candidato_organo_id = %s "
            "WHERE candidato_organo_id = %s AND status <> 'pending'",
            (destino, origen),
        )
        c.execute(
            "DELETE FROM organos o WHERE o.organo_id = %s "
            "AND NOT EXISTS (SELECT 1 FROM licitaciones l WHERE l.organo_id = o.organo_id)",
            (origen,),
        )


def asignar_a_licitaciones(organo_id: int, *, nombre_normalizado: str, limit: int) -> int:
    """Asigna `organo_id` a un lote de licitaciones con esa grafía y sus variantes.

    Por lotes porque la tabla tiene ~706k filas: un `UPDATE` de una sola pasada
    mantiene un lock largo sobre la tabla núcleo y bloquea la ingesta en curso.

    Iguala por `lower(btrim(...))`, que ningún índice acota: mira todas las
    filas. Es para una decisión humana suelta, que solo tiene el nombre
    encolado; quien resuelve grafías en bucle usa :func:`asignar_grafia_exacta`.
    """
    with connect() as c:
        cur = c.execute(
            "UPDATE licitaciones SET organo_id = %s "
            "WHERE id_externo IN ("
            "  SELECT id_externo FROM licitaciones "
            "  WHERE organo_id IS NULL AND organo_contratacion IS NOT NULL "
            "    AND lower(btrim(organo_contratacion)) = %s "
            "  LIMIT %s"
            ")",
            (organo_id, nombre_normalizado, limit),
        )
        return int(cur.rowcount) if hasattr(cur, "rowcount") else 0


def asignar_grafia_exacta(organo_id: int, *, grafia: str, limit: int) -> int:
    """Asigna `organo_id` a un lote de licitaciones con esa grafía, tal cual está escrita.

    Iguala por el texto crudo para usar `idx_organo`. No deja variantes atrás:
    :func:`grafias_sin_resolver` devuelve cada forma de escribirlo en su fila.
    """
    with connect() as c:
        cur = c.execute(
            "UPDATE licitaciones SET organo_id = %s "
            "WHERE id_externo IN ("
            "  SELECT id_externo FROM licitaciones "
            "  WHERE organo_id IS NULL AND organo_contratacion = %s "
            "  LIMIT %s"
            ")",
            (organo_id, grafia, limit),
        )
        return int(cur.rowcount)


def grafias_sin_resolver(*, limit: int = 5_000) -> list[GrafiaSinResolver]:
    """Grafías distintas de `organo_contratacion` que aún no tienen `organo_id`.

    Ordenadas por volumen: resolver primero las que más expedientes arrastran
    hace que la cobertura suba rápido y que el delta sea visible desde el primer
    lote.

    Las que ya esperan una decisión humana no salen: siguen sin `organo_id`
    hasta que alguien decide, y volver a mirarlas en cada pasada solo gastaba
    hueco del ``LIMIT``. Al decidir, ``services.organos.decidir_revision`` las
    asigna con este mismo ``lower(btrim(...))``.

    La cola admite varias filas de un nombre, una por candidato, y decidir una
    no cierra las otras: si el nombre ya está en el maestro o en sus alias (lo
    que mira :func:`get_by_nombre_normalizado`), la grafía sale y se resuelve.
    """
    with connect_read() as c:
        return typed_rows(
            GrafiaSinResolver,
            rows_to_dicts(
                c.execute(
                    "SELECT organo_contratacion AS nombre, "
                    "       COUNT(*) AS expedientes, "
                    "       MAX(ccaa) AS ccaa "
                    "FROM licitaciones "
                    "WHERE organo_id IS NULL AND organo_contratacion IS NOT NULL "
                    "  AND btrim(organo_contratacion) <> '' "
                    "  AND NOT EXISTS ("
                    "    SELECT 1 FROM organo_review_queue q "
                    "    WHERE q.status = 'pending' "
                    "      AND lower(btrim(q.nombre_original)) = lower(btrim(organo_contratacion)) "
                    "      AND NOT EXISTS (SELECT 1 FROM organos o "
                    "                      WHERE o.nombre_normalizado = q.alias_normalizado) "
                    "      AND NOT EXISTS (SELECT 1 FROM organo_aliases a "
                    "                      WHERE a.alias_normalizado = q.alias_normalizado)"
                    "  ) "
                    "GROUP BY organo_contratacion "
                    "ORDER BY COUNT(*) DESC LIMIT %s",
                    (limit,),
                )
            ),
        )


def cobertura(*, fuente: str | None = None, desde: str | None = None) -> dict[str, int]:
    """Cuántos expedientes tienen `organo_id` resuelto.

    Es la métrica del criterio de aceptación de C1.2 (≥ 95 % de PLACSP en los
    últimos doce meses), y por eso acepta acotar por fuente y por fecha en vez
    de devolver solo el total.
    """
    condiciones = ["organo_contratacion IS NOT NULL"]
    params: list[object] = []
    if fuente:
        condiciones.append("fuente = %s")
        params.append(fuente)
    if desde:
        # Desplegado, y no `COALESCE(...) >= %s`, para que use `idx_fecha_pub`.
        condiciones.append(
            "(fecha_publicacion >= %s OR (fecha_publicacion IS NULL AND fecha_extraccion >= %s))"
        )
        params += [desde, desde]
    where = " AND ".join(condiciones)
    with connect_read() as c:
        fila = c.execute(
            "SELECT COUNT(*) AS total, "
            "  COUNT(organo_id) AS resueltos "
            f"FROM licitaciones WHERE {where}",
            params,
        ).fetchone()
    total = int(fila[0] or 0) if fila else 0
    resueltos = int(fila[1] or 0) if fila else 0
    return {"total": total, "resueltos": resueltos, "sin_resolver": total - resueltos}


def candidatos_por_palabras(palabras: list[str], *, limit: int = 50) -> list[CandidatoOrgano]:
    """Órganos cuyo nombre normalizado contiene alguna de *palabras*.

    Acota el conjunto contra el que `services/organos.py` calcula similitud:
    comparar contra el maestro entero en cada grafía sería O(n) por resolución y
    el backfill no terminaría. Perder un candidato que no comparte ninguna
    palabra larga no cuesta nada — su similitud Jaccard sería 0 de todos modos.

    Primero los que comparten más: «general» o «servicio» casan con miles, y sin
    orden el ``LIMIT`` podía dejar fuera justo al gemelo.
    """
    if not palabras:
        return []
    condiciones = " OR ".join(["nombre_normalizado LIKE %s"] * len(palabras))
    coincidencias = " + ".join(["(nombre_normalizado LIKE %s)::int"] * len(palabras))
    patrones = [f"%{p}%" for p in palabras]
    params: list[object] = [*patrones, *patrones, limit]
    with connect_read() as c:
        return typed_rows(
            CandidatoOrgano,
            rows_to_dicts(
                c.execute(
                    f"SELECT organo_id, nombre_normalizado FROM organos WHERE {condiciones} "
                    f"ORDER BY {coincidencias} DESC, organo_id LIMIT %s",
                    params,
                )
            ),
        )
