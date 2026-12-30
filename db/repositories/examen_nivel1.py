"""El examen de «¿es TI?» que leen dos modelos del pliego, y la sombra del modelo.

Las reglas viven en ``services/examen_nivel1.py`` y ``services/ml/nivel1_ciclo.py``
(ADR-045); aquí solo se guarda y se lee. Todo sale de la reserva
(:func:`db.repositories.ml_dataset.reservada_sql`), que nunca entrena.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Final, Literal, TypedDict, cast

from config import CPV_PREFIXES_TI
from db.database import connect, connect_read
from db.repositories.base import rows_to_dicts
from db.repositories.feedback import FUENTE_REVISION_TI
from db.repositories.ml_dataset import (
    REVISION_TI_VIGENTE_SQL,
    poblacion_clasificador_sql,
    reserva_sql,
    reservada_sql,
)

Clase = Literal["ti", "ajeno"]
#: ``dificil`` es donde el modelo puede aportar algo: CPV de informática y ninguna
#: palabra del diccionario.
Estrato = Literal["dificil", "con_keyword", "resto"]
ESTRATOS: Final[tuple[Estrato, ...]] = ("dificil", "con_keyword", "resto")

_CPV_TI: Final = "(^|[^0-9])(" + "|".join(CPV_PREFIXES_TI) + ")[0-9]{6}"
_ESTRATO: Final = (
    "CASE WHEN COALESCE(l.tecnologia, '') <> '' THEN 'con_keyword' "
    f"WHEN COALESCE(l.cpv, '') ~ '{_CPV_TI}' THEN 'dificil' ELSE 'resto' END"
)
_CON_PLIEGO: Final = (
    "EXISTS (SELECT 1 FROM documentos d WHERE d.licitacion_id = l.id_externo "
    "AND d.tipo = 'technical' AND d.status = 'extracted' AND d.retirado_at IS NULL)"
)
#: Sin los negativos sembrados: son de entrenar y no los ve nadie.
_SERVIDA: Final = poblacion_clasificador_sql(sembrados=False)
#: La mitad de la reserva que elige umbrales y juzga al etiquetado diario.
_TUNE: Final = f"(mod({reserva_sql()} / 10, 2) = 0)"
#: Lo que esa mitad puede examinar: sin etiqueta diaria no sirve para juzgarla.
TUNE_CON_PLIEGO_SQL: Final = f"({_SERVIDA} AND {_CON_PLIEGO} AND {reservada_sql()} AND {_TUNE})"
#: Quien no contesta tres veces a un pliego no lo va a hacer a la cuarta.
_MAX_INTENTOS: Final = 3


class Lectura(TypedDict):
    lectores: str
    clase: Clase | None
    lectura_a: bool | None
    lectura_b: bool | None


class EjemploExamen(TypedDict):
    id_externo: str
    fuente: str
    fecha_publicacion: str | None
    titulo: str | None
    descripcion: str | None
    cpv: str | None
    tecnologia: str | None
    estrato: Estrato
    #: La mitad que elige umbrales y juzga las etiquetas; la otra es el holdout.
    tune: bool
    leido: bool
    lectura_a: bool | None
    lectura_b: bool | None
    humano: bool | None


class Cobertura(TypedDict):
    fuente: str
    poblacion: int
    con_pliego: int


# ── Lecturas ────────────────────────────────────────────────────────────────


def guardar_lectura(
    licitacion_id: str,
    lectores: str,
    *,
    clase: Clase | None,
    lecturas: tuple[bool | None, bool | None] | None,
) -> None:
    """Guarda lo que leyeron los dos; ``None`` si alguno no llegó a contestar."""
    a, b = lecturas or (None, None)
    with connect() as c:
        c.execute(
            "INSERT INTO examen_nivel1 "
            "(licitacion_id, lectores, clase, lectura_a, lectura_b, completa) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (licitacion_id, lectores) DO UPDATE SET "
            "lectura_a = excluded.lectura_a, lectura_b = excluded.lectura_b, "
            "completa = excluded.completa, intentos = examen_nivel1.intentos + 1, "
            "leido_at = now()",
            (licitacion_id, lectores, clase, a, b, lecturas is not None),
        )


def controles() -> list[Lectura]:
    """Las lecturas completas de los pliegos de CPV inequívoco, de todas las parejas."""
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(
                "SELECT lectores, clase, lectura_a, lectura_b FROM examen_nivel1 "
                "WHERE clase IS NOT NULL AND completa"
            )
        )
    return [cast("Lectura", f) for f in filas]


def cerradas(licitacion_ids: Sequence[str], lectores: str) -> set[str]:
    """Cuáles de estos expedientes no hay que volver a preguntar a esa pareja."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT licitacion_id FROM examen_nivel1 WHERE licitacion_id = ANY(%s) "
            "AND lectores = %s AND (completa OR intentos >= %s)",
            (list(licitacion_ids), lectores, _MAX_INTENTOS),
        ).fetchall()
    return {str(f[0]) for f in filas}


def pendientes(lectores: str, aptas: Sequence[str], cuotas: Mapping[Estrato, int]) -> list[str]:
    """Expedientes de la reserva con pliego por leer, mezclados según ``cuotas``.

    No vuelve a salir lo que ya leyó una pareja de ``aptas``. El orden dentro de cada
    estrato es estable y no depende de la fecha ni de la fuente.
    """
    valores = [cuotas.get(e, 0) for e in ESTRATOS]
    with connect_read() as c:
        filas = c.execute(
            f"""
            WITH por_leer AS (
                SELECT l.id_externo, {_ESTRATO} AS estrato,
                       row_number() OVER (
                           PARTITION BY {_ESTRATO} ORDER BY md5(l.id_externo)
                       ) AS n
                FROM licitaciones l
                WHERE {reservada_sql()} AND {_SERVIDA} AND {_CON_PLIEGO}
                  AND NOT EXISTS (
                      SELECT 1 FROM examen_nivel1 e WHERE e.licitacion_id = l.id_externo
                      AND ((e.completa AND e.lectores = ANY(%s))
                           OR (e.lectores = %s AND (e.completa OR e.intentos >= %s)))
                  )
            ), cuota (estrato, tope) AS (
                SELECT * FROM unnest(%s::text[], %s::int[])
            )
            SELECT p.id_externo FROM por_leer p JOIN cuota q USING (estrato)
            WHERE p.n <= q.tope ORDER BY p.n::float8 / q.tope, p.id_externo
            """,  # Interpola solo predicados constantes; los valores van como parámetro.
            (list(aptas), lectores, _MAX_INTENTOS, list(ESTRATOS), valores),
        ).fetchall()
    return [str(f[0]) for f in filas]


def ejemplos(aptas: Sequence[str]) -> list[EjemploExamen]:
    """Lo que hay en la reserva con lectura de una pareja de ``aptas`` o con humana."""
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(
                f"""
                WITH humano AS ({REVISION_TI_VIGENTE_SQL}), lectura AS (
                    SELECT DISTINCT ON (e.licitacion_id)
                           e.licitacion_id, e.lectura_a, e.lectura_b
                    FROM examen_nivel1 e
                    WHERE e.completa AND e.clase IS NULL AND e.lectores = ANY(%s)
                    ORDER BY e.licitacion_id, e.leido_at DESC, e.lectores
                )
                SELECT l.id_externo, l.fuente, l.fecha_publicacion, l.titulo, l.descripcion,
                       l.cpv, l.tecnologia, {_ESTRATO} AS estrato,
                       {_TUNE} AS tune,
                       x.licitacion_id IS NOT NULL AS leido, x.lectura_a, x.lectura_b,
                       h.relevante = 1 AS humano
                FROM licitaciones l
                LEFT JOIN lectura x ON x.licitacion_id = l.id_externo
                LEFT JOIN humano h ON h.expediente = l.id_externo
                WHERE (x.licitacion_id IS NOT NULL OR h.expediente IS NOT NULL)
                  AND {reservada_sql()} AND {_SERVIDA}
                ORDER BY l.id_externo
                """,  # Interpola solo predicados constantes; los valores van como parámetro.
                (FUENTE_REVISION_TI, list(aptas)),
            )
        )
    return [cast("EjemploExamen", f) for f in filas]


def poblacion_por_estrato() -> dict[str, int]:
    """Cuántos expedientes de cada estrato puntúa el modelo: el peso real de cada uno."""
    with connect_read() as c:
        filas = c.execute(
            f"SELECT {_ESTRATO}, count(*) FROM licitaciones l WHERE {_SERVIDA} GROUP BY 1"
        ).fetchall()
    return {str(e): int(n) for e, n in filas}


def cobertura() -> list[Cobertura]:
    """Por fuente, cuánto se puntúa y cuánto tiene pliego que leer.

    Lo que no lo tiene no se puede examinar, y el informe lo dice por fuente.
    """
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(
                "SELECT regexp_replace(COALESCE(l.fuente, ''), '_[0-9]+$', '') AS fuente, "
                f"count(*) AS poblacion, count(*) FILTER (WHERE {_CON_PLIEGO}) AS con_pliego "
                f"FROM licitaciones l WHERE {_SERVIDA} "
                "GROUP BY 1 ORDER BY 2 DESC, 1"
            )
        )
    return [cast("Cobertura", f) for f in filas]


def ultimos_detalles(evento: str, cuantos: int) -> list[str]:
    """El ``detail`` de los últimos ``ops_events`` de ese tipo, el más nuevo primero."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT detail FROM ops_events WHERE event_type = %s ORDER BY ts DESC LIMIT %s",
            (evento, cuantos),
        ).fetchall()
    return [str(f[0]) for f in filas]


# ── Sombra ──────────────────────────────────────────────────────────────────


def sin_sombra(version: int) -> list[dict[str, Any]]:  # filas psycopg heterogéneas
    """Expedientes de la reserva que ``version`` aún no ha puntuado."""
    with connect_read() as c:
        return rows_to_dicts(
            c.execute(
                "SELECT l.id_externo, l.fuente, l.titulo, l.descripcion, l.cpv "
                f"FROM licitaciones l WHERE {reservada_sql()} "
                f"AND {_SERVIDA} AND NOT EXISTS ("
                "  SELECT 1 FROM nivel1_sombra s "
                "  WHERE s.version = %s AND s.licitacion_id = l.id_externo)",
                (version,),
            )
        )


def guardar_sombra(version: int, pares: Sequence[tuple[str, float]]) -> None:
    if not pares:
        return
    with connect() as c:
        c.executemany(
            "INSERT INTO nivel1_sombra (version, licitacion_id, proba) VALUES (%s, %s, %s) "
            "ON CONFLICT (version, licitacion_id) DO NOTHING",
            [(version, lic, p) for lic, p in pares],
        )


def sombra(version: int) -> dict[str, float]:
    with connect_read() as c:
        filas = c.execute(
            "SELECT licitacion_id, proba FROM nivel1_sombra WHERE version = %s", (version,)
        ).fetchall()
    return {str(lic): float(p) for lic, p in filas}


def sombra_desde(version: int) -> datetime | None:
    """Desde cuándo puntúa ``version`` en paralelo."""
    with connect_read() as c:
        fila = c.execute(
            "SELECT min(computed_at) FROM nivel1_sombra WHERE version = %s", (version,)
        ).fetchone()
    return cast("datetime | None", fila[0]) if fila else None


def purgar_sombra(conservar: Sequence[int]) -> int:
    """Borra lo que puntuaron las versiones que ya no se comparan con nada."""
    with connect() as c:
        cur = c.execute("DELETE FROM nivel1_sombra WHERE NOT version = ANY(%s)", (list(conservar),))
        return int(cur.rowcount or 0)


def desfase_servido(version: int) -> float:
    """Qué parte de los ``ml_proba`` de la reserva no son los que da ``version``.

    Cerca de 0 si se sirve ella. Alta, si cambió la activa y la columna aún trae lo de
    la anterior: hay que recalcularla. Un título corregido también suma, poco.
    """
    with connect_read() as c:
        fila = c.execute(
            "SELECT count(*), count(*) FILTER (WHERE abs(l.ml_proba - s.proba) > 1e-6) "
            "FROM nivel1_sombra s JOIN licitaciones l ON l.id_externo = s.licitacion_id "
            "WHERE s.version = %s AND l.ml_proba IS NOT NULL",
            (version,),
        ).fetchone()
    return int(fila[1]) / int(fila[0]) if fila and fila[0] else 0.0
