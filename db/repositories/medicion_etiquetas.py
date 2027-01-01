"""Lectura para medir las etiquetas de tecnología por licitación.

Solo lectura. La consumen ``services/muestra_tecnologias.py``, la muestra que leen
dos modelos cada semana, y ``scripts/medir_etiquetas_tecnologia.py``, que cuenta
cuántas etiquetas lleva cada licitación y saca una muestra para revisarla a mano.
"""

from __future__ import annotations

from db.database import connect_read
from db.repositories.base import rows_to_dicts
from db.repositories.tecnologia_pliego import SENTINELS
from db.sql_fragments import exclude_duplicados_sql

#: Quién convoca, aunque su órgano no esté en el maestro.
_ORGANO = "COALESCE(l.organo_id::text, lower(btrim(l.organo_contratacion)))"


def expedientes_por_organo(
    *,
    semana: str,
    tramo: int,
    tramos: int,
    despues_de: str,
    por_organo: int,
    anuncian: list[str] | None = None,
) -> list[tuple[str, list[str]]]:
    """``(turno, expedientes)`` de cada órgano al que le toca, en un orden al azar pero fijo.

    Los órganos se reparten en ``tramos`` por hash y cada semana le toca a uno: un mismo
    órgano no repite hasta que han pasado todos. Entran los expedientes con pliego técnico
    leído, lleven o no etiqueta: una palabra apagada ya no la pone y hay que seguir
    midiéndola. ``despues_de`` es el último turno visto. Con ``anuncian``, solo los
    expedientes cuyo anuncio nombra alguna de esas tecnologías.
    """
    sql = (
        "WITH e AS ("
        f"  SELECT l.id_externo, {_ORGANO} AS organo FROM licitaciones l "
        "  WHERE EXISTS (SELECT 1 FROM documentos d WHERE d.licitacion_id = l.id_externo "
        "    AND d.tipo = 'technical' AND d.status = 'extracted' AND d.retirado_at IS NULL) "
        f"  AND {exclude_duplicados_sql('l.id_externo')}"
        "  AND (%(anuncian)s::text[] IS NULL "
        "    OR string_to_array(replace(l.tecnologia, ' ', ''), ',') && %(anuncian)s::text[])"
        "), t AS ("
        "  SELECT id_externo, md5(organo || %(semana)s) AS turno, "
        "    row_number() OVER (PARTITION BY organo ORDER BY md5(id_externo || %(semana)s)) AS n "
        "  FROM e WHERE organo <> '' "
        "  AND ('x' || left(md5(organo), 7))::bit(28)::int %% %(tramos)s = %(tramo)s"
        ") "
        "SELECT turno, array_agg(id_externo ORDER BY n) FROM t "
        "WHERE n <= %(por_organo)s AND turno > %(despues_de)s GROUP BY turno ORDER BY turno"
    )
    with connect_read() as c:
        filas = c.execute(
            sql,
            {
                "semana": semana,
                "tramo": tramo,
                "tramos": tramos,
                "despues_de": despues_de,
                "por_organo": por_organo,
                "anuncian": anuncian,
            },
        ).fetchall()
    return [(str(turno), [str(i) for i in ids]) for turno, ids in filas]


def filas_etiquetas_tecnologia(ids: list[str] | None = None) -> list[dict[str, object]]:
    """Licitaciones con alguna etiqueta, con lo que dice cada fuente.

    Una fila por licitación con ``tecnologia`` o ``ml_tecnologias`` no vacía
    (sin duplicados confirmados). ``ml_scores`` y ``pliego`` traen **todas**
    las filas de ``licitacion_tecnologia_score`` y de
    ``licitacion_tecnologia_pliego`` (sin sentinels), también las que no pasan
    su umbral: contarlas es parte de lo que se mide. Con ``ids``, esas, lleven o no
    etiqueta.
    """
    filtro = (
        "l.id_externo = ANY(%s) "
        if ids is not None
        else "(COALESCE(l.tecnologia, '') <> '' OR COALESCE(l.ml_tecnologias, '') <> '') "
    )
    sql = (
        "SELECT l.id_externo, l.titulo, l.descripcion, l.cpv, l.tecnologia, l.ml_tecnologias, "
        "  COALESCE(("
        "    SELECT json_agg(json_build_object("
        "      'tecnologia', s.tecnologia, 'probabilidad', s.probabilidad, "
        "      'threshold_aplicado', s.threshold_aplicado))"
        "    FROM licitacion_tecnologia_score s WHERE s.licitacion_id = l.id_externo"
        "  ), '[]'::json) AS ml_scores, "
        "  COALESCE(("
        "    SELECT json_agg(json_build_object("
        "      'tecnologia', p.tecnologia, 'method', p.method, 'score', p.score, "
        "      'matched_terms', p.matched_terms))"
        "    FROM licitacion_tecnologia_pliego p "
        "    WHERE p.licitacion_id = l.id_externo AND p.tecnologia <> ALL(%s)"
        "  ), '[]'::json) AS pliego "
        "FROM licitaciones l "
        f"WHERE {filtro}"
        f"AND {exclude_duplicados_sql('l.id_externo')} "
        "ORDER BY l.id_externo"
    )
    with connect_read() as c:
        cur = c.execute(sql, (list(SENTINELS), *([ids] if ids is not None else [])))
        return rows_to_dicts(cur)
