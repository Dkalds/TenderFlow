"""Consultas de solo lectura para auditar la correspondencia entre el modelo
de dominio y la realidad contractual (Ola 0 del plan de corrección de verdad
del dato — ver docs/IMPROVEMENT_BACKLOG.md).

Solo lectura, sin transformación de negocio: expone números crudos que
consume ``scripts/audit_domain_truth.py``.

``_TECHNOLOGY_OBSERVED`` y ``_EXCLUDE_DUPLICADOS`` eran copias literales de
``db/sql_fragments.py``/``services/dedupe.py``, justificadas porque
``db/`` no puede depender de ``services/`` (capa superior, ADR-024). Desde que
las dos definiciones canónicas viven en ``db/sql_fragments.py`` —el lado
correcto de la frontera— esa justificación ya no existe, y aquí se importan:
una auditoría de la verdad del dato que mide sobre un universo distinto del que
mide el producto no audita nada, y una copia divergente no se ve.

La baja también: se mide la que enseña el producto (``VALID_PAIR_LOTE`` y
``BAJA_PCT_SQL``) y cuántas adjudicaciones quedan fuera. Hasta el 2026-12-30 se medía
una fórmula propia contra ``l.importe`` que ninguna pantalla usaba, y su
violación diaria no decía nada de lo que se veía.
"""

from __future__ import annotations

from typing import Any, TypedDict

from db.connection import connect_read, fila_obligatoria
from db.repositories.base import rows_to_dicts
from db.sql_fragments import (
    BAJA_PCT_SQL,
    BASE_COMPARABLE_SQL,
    TECHNOLOGY_OBSERVED_SQL,
    TOLERANCIA_SOBRECOSTE,
    UNIVERSO_NEGATIVOS_SEMBRADOS,
    VALID_PAIR_LOTE,
    exclude_duplicados_sql,
)
from shared.sistema_contratacion import MARCOS
from shared.tenant_context import tenant_scope

#: Con tantas empresas y el mismo importe se toma por un acuerdo marco, que da a cada
#: una el importe entero, si la fuente no dice que no lo es. De las 1.553 filas marcadas
#: el 2026-12-30, 1.173 eran así.
_EMPRESAS_DE_MARCO = 4
_TECHNOLOGY_OBSERVED = TECHNOLOGY_OBSERVED_SQL
_EXCLUDE_DUPLICADOS = exclude_duplicados_sql("l.id_externo")


def fecha_limite_gap_by_source() -> list[dict[str, Any]]:
    """% de licitaciones sin ``fecha_limite``, por fuente de ingesta.

    Antes del fix de Ola 1, PLACSP (fuente por defecto) debería mostrar
    ~100% — el parser nunca extraía el campo. Sirve como medida directa del
    efecto del fix: repetir tras un backfill y comparar.
    """
    sql = """
        SELECT fuente,
               COUNT(*) AS total,
               COUNT(*) FILTER (WHERE fecha_limite IS NULL) AS sin_fecha_limite,
               ROUND(
                   100.0 * COUNT(*) FILTER (WHERE fecha_limite IS NULL)
                   / NULLIF(COUNT(*), 0),
                   1
               ) AS pct_sin_fecha_limite
        FROM licitaciones
        GROUP BY fuente
        ORDER BY total DESC
    """
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql))


def ute_candidate_stats(sample_size: int = 10) -> dict[str, Any]:
    """Adjudicaciones que comparten ``(licitacion_id, fecha_adjudicacion,
    importe_adjudicado)`` con distinto NIF.

    Proxy de UTE modelada hoy como N filas con el importe íntegro repetido
    (una por ``WinningParty``) en vez de una fila de adjudicación + N
    miembros con reparto — cada fila de un grupo infla el importe atribuido
    al segmento cuando se agrega por empresa (cuota, HHI).

    Un acuerdo marco con varios ganadores deja la misma huella sin ser ese
    defecto: se cuenta aparte, en ``filas_de_marco``.
    """
    group_sql = """
        SELECT g.*,
               COALESCE(l.sistema_contratacion = ANY(%s), FALSE)
               OR (g.empresas_distintas >= %s
                   AND COALESCE(l.sistema_contratacion, '') <> 'ninguno') AS es_marco
        FROM (
            SELECT licitacion_id, fecha_adjudicacion, importe_adjudicado,
                   COUNT(DISTINCT nif) AS empresas_distintas,
                   COUNT(*) AS filas
            FROM adjudicaciones
            WHERE importe_adjudicado IS NOT NULL AND nif IS NOT NULL
            GROUP BY licitacion_id, fecha_adjudicacion, importe_adjudicado
            HAVING COUNT(DISTINCT nif) > 1
        ) g
        JOIN licitaciones l ON l.id_externo = g.licitacion_id
        ORDER BY g.filas DESC
    """
    # El total permite expresar el problema como proporción. Un conteo absoluto
    # de grupos solo crece con el histórico, así que no sirve para un umbral
    # que distinga "la ingesta empeoró" de "hay más datos que ayer".
    total_sql = """
        SELECT COUNT(*) AS total
        FROM adjudicaciones
        WHERE importe_adjudicado IS NOT NULL AND nif IS NOT NULL
    """
    with connect_read() as c:
        todos = rows_to_dicts(c.execute(group_sql, (sorted(MARCOS), _EMPRESAS_DE_MARCO)))
        total_filas = int(rows_to_dicts(c.execute(total_sql))[0]["total"])

    grupos = [g for g in todos if not g["es_marco"]]
    filas_afectadas = sum(int(g["filas"]) for g in grupos)
    return {
        "grupos_candidatos": len(grupos),
        "filas_afectadas": filas_afectadas,
        "filas_de_marco": sum(int(g["filas"]) for g in todos if g["es_marco"]),
        "total_filas": total_filas,
        "pct_filas_afectadas": (
            round(100.0 * filas_afectadas / total_filas, 2) if total_filas else 0.0
        ),
        "muestra": grupos[:sample_size],
    }


def baja_ensenada() -> dict[str, Any]:
    """La baja media que se enseña y cuántas adjudicaciones deja fuera ``VALID_PAIR_LOTE``.

    ``n_pares`` son las que tienen con qué dividir: presupuesto conocido e importe que no
    lo supera más de lo tolerado. ``n_excluidas``, las que de esas no son una puja por el
    total. ``n_adjudicaciones`` cuenta también las que no tienen presupuesto.
    """
    sql = f"""
        SELECT AVG(baja_pct) AS baja_media_pct, COUNT(*) AS n_adjudicaciones,
               COUNT(*) FILTER (WHERE par) AS n_pares,
               COUNT(*) FILTER (WHERE par AND baja_pct IS NULL) AS n_excluidas
        FROM (
            SELECT ({BASE_COMPARABLE_SQL}) > 0 AND a.importe_adjudicado
                       <= ({BASE_COMPARABLE_SQL}) * {TOLERANCIA_SOBRECOSTE} AS par,
                   CASE WHEN {VALID_PAIR_LOTE} THEN {BAJA_PCT_SQL} END AS baja_pct
            FROM adjudicaciones a
            JOIN licitaciones l ON l.id_externo = a.licitacion_id
            LEFT JOIN lotes lo ON lo.id = a.lote_id
            WHERE a.importe_adjudicado > 0
              AND {_TECHNOLOGY_OBSERVED} AND {_EXCLUDE_DUPLICADOS}
        ) t
    """
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql))[0]


def adjudicaciones_con_fecha_imposible() -> dict[str, Any]:
    """Adjudicaciones con ``fecha_adjudicacion`` anterior al año plausible (C4.4).

    La mayoría son ``1899-12-30``: el cero de la epoch de Excel, o sea como PSCP
    exporta una celda vacía. Pasan cualquier validación de formato —cuatro
    cifras, parsean bien— y ganan el ``LEAST(fecha_publicacion,
    fecha_adjudicacion)`` que ancla el dataset de ML, así que la fila entra en el
    train de todos los folds con los acumuladores históricos vacíos.

    Desde C4.4 el conector de PSCP las corta en el origen. Esto cuenta el
    histórico ya escrito, que el conector no puede ver: sin un número que alguien
    mire, "cortado en el origen" es una afirmación sin comprobación.
    """
    from shared.dates import ANIO_MINIMO_PLAUSIBLE

    corte = f"{ANIO_MINIMO_PLAUSIBLE:04d}-01-01"
    with connect_read() as c:
        total = c.execute(
            "SELECT COUNT(*) FROM adjudicaciones "
            "WHERE fecha_adjudicacion IS NOT NULL AND fecha_adjudicacion < %s",
            (corte,),
        ).fetchone()
        por_fuente = c.execute(
            "SELECT l.fuente, COUNT(*) AS filas FROM adjudicaciones a "
            "JOIN licitaciones l ON l.id_externo = a.licitacion_id "
            "WHERE a.fecha_adjudicacion IS NOT NULL AND a.fecha_adjudicacion < %s "
            "GROUP BY l.fuente ORDER BY COUNT(*) DESC",
            (corte,),
        ).fetchall()
    return {
        "antes_de_1990": int(total[0]) if total else 0,
        "corte": corte,
        "por_fuente": [{"fuente": f, "filas": int(n)} for f, n in por_fuente],
    }


def importe_sin_base_declarada(*, desde: str) -> dict[str, Any]:
    """Filas nuevas cuyo importe no dice de qué base es (C1.1, ADR-032).

    ``desde`` es la fecha a partir de la cual una fila cuenta como "nueva": la
    de la migración ``v113``. Las anteriores están en ``desconocido`` por
    construcción —el parser guardaba el número y tiraba la información de qué
    elemento CODICE lo produjo— y exigirles una base sería exigir que el pasado
    se reescriba solo.

    El umbral es **0 sobre las nuevas**: a partir de ``v113`` toda fila con
    importe pasa por un parser que sí sabe de dónde viene. Una fila nueva sin
    tipo significa que hay un camino de escritura que no lo puebla, y ese es
    exactamente el defecto que este control busca.

    Los negativos sembrados para entrenar (``db/semillas.py``) no pasan por
    ningún parser: fuera.
    """
    with connect_read() as c:
        fila = c.execute(
            "SELECT COUNT(*) FILTER (WHERE importe IS NOT NULL) AS con_importe, "
            "  COUNT(*) FILTER (WHERE importe IS NOT NULL AND importe_tipo IS NULL) "
            "    AS sin_tipo, "
            "  COUNT(*) FILTER (WHERE importe_tipo = 'desconocido') AS desconocido, "
            "  COUNT(*) FILTER (WHERE importe_base_sin_iva IS NOT NULL) AS con_base "
            "FROM licitaciones "
            "WHERE COALESCE(primera_extraccion, fecha_extraccion) >= %s "
            "AND analysis_universe IS DISTINCT FROM %s",
            (desde, UNIVERSO_NEGATIVOS_SEMBRADOS),
        ).fetchone()
    if not fila:
        return {"desde": desde, "con_importe": 0, "sin_tipo": 0, "desconocido": 0, "con_base": 0}
    return {
        "desde": desde,
        "con_importe": int(fila[0] or 0),
        "sin_tipo": int(fila[1] or 0),
        "desconocido": int(fila[2] or 0),
        "con_base": int(fila[3] or 0),
    }


# Columnas de fecha guardadas como texto. Las seis primeras son las que
# protege el CHECK de ``v59``; las dos últimas de ``licitaciones`` no lo tienen
# —``fecha_extraccion`` y ``primera_extraccion`` se escriben desde el propio
# scraper, así que nadie vio la necesidad— y por eso se miden aparte: son las
# únicas donde una fecha malformada puede entrar hoy sin que nada la pare.
FECHAS_TEXTO_CON_CHECK: tuple[tuple[str, str], ...] = (
    ("licitaciones", "fecha_publicacion"),
    ("licitaciones", "fecha_limite"),
    ("licitaciones", "fecha_inicio"),
    ("licitaciones", "fecha_fin"),
    ("licitaciones", "fecha_actualizacion_fuente"),
    ("adjudicaciones", "fecha_adjudicacion"),
)
FECHAS_TEXTO_SIN_CHECK: tuple[tuple[str, str], ...] = (
    ("licitaciones", "fecha_extraccion"),
    ("licitaciones", "primera_extraccion"),
)

# Mismo patrón que ``v59``: prefijo ISO-8601, equivalente Postgres del
# ``GLOB '????-??-??*'`` de SQLite. Se re-teclea aquí y no se importa de la
# revisión porque una migración no es API: Alembic la ejecuta una vez y su
# módulo no está pensado para importarse desde runtime.
_ISO_PREFIX = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}"


def fechas_no_iso() -> dict[str, Any]:
    """Cuenta, por columna, las fechas de texto que no empiezan por ISO-8601.

    **Por qué esto no lo cubre ya `iso_guard`.** El fragmento de
    ``db/sql_fragments.py`` es un rango *lexicográfico* (``>= '1900' AND <
    '3000'``), sargable a propósito para poder usar el btree. Un valor como
    ``'20/01/2026'`` entra en ese rango y no es ISO: la guarda que protege las
    consultas calientes es, por diseño, ciega a la mitad de los formatos malos.

    **Por qué el CHECK tampoco.** ``v59`` añadió las restricciones como ``NOT
    VALID``: aplican a toda escritura nueva pero **nunca validaron el histórico**
    —hacerlo VALID habría abortado la migración en producción— y nadie ha
    corrido el ``VALIDATE CONSTRAINT`` que su propio docstring deja escrito.
    Así que este contador es literalmente **el número de filas que hoy impiden
    promover esos seis CHECK**, y por tanto el que hay que ver en cero antes de
    convertir estas columnas a ``timestamptz`` (T2 del plan de arquitectura v2).

    Un NULL no cuenta: ausencia de fecha es otro defecto, y ya lo mide
    ``fecha_limite_gap_by_source``.
    """
    columnas = [(t, c, True) for t, c in FECHAS_TEXTO_CON_CHECK] + [
        (t, c, False) for t, c in FECHAS_TEXTO_SIN_CHECK
    ]
    resultados: list[dict[str, Any]] = []
    total_no_iso = 0

    with connect_read() as c:
        # Una pasada por tabla y no una por columna: son recorridos enteros.
        conteos: dict[tuple[str, str], tuple[int, int]] = {}
        for tabla in dict.fromkeys(t for t, _, _ in columnas):
            propias = [col for t, col, _ in columnas if t == tabla]
            # `NULL !~ patrón` es NULL, así que un NULL no cuenta.
            medidas = ", ".join(f"COUNT(*) FILTER (WHERE {col} !~ %s)" for col in propias)
            sql = f"SELECT COUNT(*), {medidas} FROM {tabla}"
            total, *malas = fila_obligatoria(c.execute(sql, [_ISO_PREFIX] * len(propias)))
            conteos |= {(tabla, col): (total, n) for col, n in zip(propias, malas, strict=True)}

        for tabla, columna, tiene_check in columnas:
            total, no_iso = conteos[tabla, columna]
            total_no_iso += no_iso
            resultados.append(
                {
                    "tabla": tabla,
                    "columna": columna,
                    "tiene_check": tiene_check,
                    "total": total,
                    "no_iso": no_iso,
                    "pct_no_iso": round(100.0 * no_iso / total, 3) if total else 0.0,
                }
            )

    return {"por_columna": resultados, "total_no_iso": total_no_iso}


#: Tipos de ``follows`` cuyo ``target_id`` tiene una tabla maestra contra la que
#: comprobarlo. ``lote``, ``organo`` y ``cpv`` no: ningún camino escribe hoy un
#: ``lote`` y su clave no está fijada; el ``organo`` llega como nombre libre (el
#: seguimiento con efectos es ``cuentas_objetivo``), y no hay catálogo de CPV.
#: Esos se cuentan y salen como «sin comprobar», no como cero huérfanos.
FOLLOW_TIPOS_COMPROBADOS: tuple[str, ...] = ("licitacion", "empresa")


class FollowsPorTipo(TypedDict):
    target_type: str
    total: int
    #: ``None`` si el tipo no tiene tabla maestra: no se comprobó.
    huerfanos: int | None


def follows_huerfanos() -> dict[str, object]:
    """Seguimientos cuyo objetivo ya no existe, por ``target_type`` (ADR-031).

    ``follows.target_id`` es polimórfico y no puede llevar clave foránea, así que
    nada impide que la licitación o la empresa a la que apunta desaparezca (una
    purga, una fusión de empresas). Esto es el control periódico que el ADR pone
    como mitigación.

    ``LEFT JOIN`` y no ``NOT EXISTS`` dentro del ``FILTER``: así el planner puede
    resolverlo como un join y no como una subconsulta por fila. ``empresa_id``
    se compara como texto por lo mismo que en ``empresas_desde_follows``: un
    ``target_id`` no numérico no puede tumbar la consulta con un error de cast.

    Sin ámbito de organización: ``follows`` tiene RLS forzada, y la auditoría
    cuenta las de todas.
    """
    sql = """
        SELECT f.target_type,
               COUNT(*) AS total,
               COUNT(*) FILTER (
                   WHERE (f.target_type = 'licitacion' AND l.id_externo IS NULL)
                      OR (f.target_type = 'empresa' AND e.empresa_id IS NULL)
               ) AS huerfanos
        FROM follows f
        LEFT JOIN licitaciones l
          ON f.target_type = 'licitacion' AND l.id_externo = f.target_id
        LEFT JOIN empresas e
          ON f.target_type = 'empresa' AND e.empresa_id::text = f.target_id
        GROUP BY f.target_type
        ORDER BY f.target_type
    """
    with tenant_scope(None), connect_read() as c:
        filas = rows_to_dicts(c.execute(sql))

    por_tipo: list[FollowsPorTipo] = [
        {
            "target_type": str(f["target_type"]),
            "total": int(f["total"]),
            "huerfanos": (
                int(f["huerfanos"]) if f["target_type"] in FOLLOW_TIPOS_COMPROBADOS else None
            ),
        }
        for f in filas
    ]
    return {
        "por_tipo": por_tipo,
        "total_huerfanos": sum(f["huerfanos"] or 0 for f in por_tipo),
    }
