"""Qué midió cada modelo de NVIDIA en cada tarea, y los casos con los que se mide.

La elección vive en ``services/modelos_llm.py``; aquí solo se guarda y se lee.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal

from db.database import connect, connect_read

Tarea = Literal["etiquetado", "fichas"]
Estado = Literal["apto", "lento", "descartado"]


@dataclass(frozen=True)
class Evaluacion:
    """Lo que salió de probar un modelo en una tarea."""

    modelo: str
    tarea: Tarea
    estado: Estado
    #: Aciertos de 0 a 1; ``None`` si no llegó a contestar nada.
    medida: float | None
    casos: int
    latencia_s: float | None
    motivo: str | None


@dataclass(frozen=True)
class ModeloEvaluado(Evaluacion):
    evaluado_at: datetime
    titular_desde: datetime | None = None
    #: La mejor medida que ha tenido un titular de esta tarea, desde que se puntúa así; 0 si
    #: aún no hay ninguna.
    referencia: float | None = None


def listar() -> list[ModeloEvaluado]:
    """Todas las filas, por tarea y de mejor a peor medida."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT modelo, tarea, estado, medida, casos, latencia_s, motivo, evaluado_at, "
            "titular_desde, referencia FROM llm_modelos "
            "ORDER BY tarea, medida DESC NULLS LAST, latencia_s NULLS LAST, modelo"
        ).fetchall()
    return [ModeloEvaluado(*f) for f in filas]


def guardar(e: Evaluacion) -> None:
    """Escribe la evaluación sin tocar quién es el titular."""
    with connect() as c:
        c.execute(
            "INSERT INTO llm_modelos "
            "(modelo, tarea, estado, medida, casos, latencia_s, motivo, evaluado_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, now()) "
            "ON CONFLICT (modelo, tarea) DO UPDATE SET estado = excluded.estado, "
            "medida = excluded.medida, casos = excluded.casos, "
            "latencia_s = excluded.latencia_s, motivo = excluded.motivo, "
            "evaluado_at = excluded.evaluado_at",
            (e.modelo, e.tarea, e.estado, e.medida, e.casos, e.latencia_s, e.motivo),
        )


def poner_titular(tarea: Tarea, modelo: str, *, referencia: float) -> None:
    """Hace titular de ``tarea`` a ``modelo``, que ya tiene que estar evaluado."""
    with connect() as c:
        c.execute(
            "UPDATE llm_modelos SET titular_desde = NULL, referencia = NULL "
            "WHERE tarea = %s AND titular_desde IS NOT NULL",
            (tarea,),
        )
        c.execute(
            "UPDATE llm_modelos SET titular_desde = now(), referencia = %s "
            "WHERE tarea = %s AND modelo = %s",
            (referencia, tarea, modelo),
        )


# ── Casos de prueba ─────────────────────────────────────────────────────────

#: Un CPV de equipos o redes, y si lleva otros, que sean también de informática.
_CPV_TI: Final = (
    r"^30[23][0-9-]*(\|\|(30[23]|324|48|72)[0-9-]*)*$|^324[0-9-]*(\|\|(30[23]|324|48|72)[0-9-]*)*$"
)
_CPV_AJENO: Final = (
    r"^(45|60|15|55|33|90|03|09|34)[0-9-]*(\|\|(45|60|15|55|33|90|03|09|34)[0-9-]*)*$"
)
#: Obras y suministros que en el corpus son de informática pese a su CPV: un CPD,
#: un cableado, un equipo médico digital. Sin esto, la clase «ajeno» sale sucia.
_TITULO_DUDOSO: Final = (
    r"inform[aàá]tic|software|cpd|proceso de datos|telecom|cablead|\m(red(es)?|xarx.*)\M|scada"
    r"|digital|intel\S{0,3}gent"
    r"|tecnol[oó]g|simulador|\mdatos\M|electr[oó]nic|aplicaci|sistema|licencia|web|internet"
)


def casos_lectura(*, es_ti: bool, limite: int, desde: int = 0) -> list[str]:
    """Expedientes con pliego técnico cuyo CPV no deja duda de si son de informática.

    El orden es estable: todos los modelos responden a los mismos casos, y
    repetir la batería dentro de un mes la repite casi igual. ``desde`` salta los
    primeros: con los que se eligió a un lector no se le puede volver a medir.
    """
    filtro, parametros = (
        ("l.cpv ~ %s", (_CPV_TI,))
        if es_ti
        else ("l.cpv ~ %s AND l.titulo !~* %s", (_CPV_AJENO, _TITULO_DUDOSO))
    )
    with connect_read() as c:
        filas = c.execute(
            "SELECT l.id_externo FROM licitaciones l "
            f"WHERE {filtro} AND EXISTS ("
            "  SELECT 1 FROM documentos d WHERE d.licitacion_id = l.id_externo "
            "  AND d.tipo = 'technical' AND d.status = 'extracted' AND d.retirado_at IS NULL"
            ") ORDER BY md5(l.id_externo) LIMIT %s OFFSET %s",
            (*parametros, limite, desde),
        ).fetchall()
    return [str(f[0]) for f in filas]


def casos_fichas(*, limite: int) -> list[tuple[str, list[float]]]:
    """Expedientes con pliego y los pesos de sus criterios según el anuncio oficial.

    Solo los que se comparan sin interpretar: sin lotes, sin subcriterios y con
    una suma de 100.
    """
    with connect_read() as c:
        filas = c.execute(
            "SELECT k.licitacion_id, array_agg(k.peso_pct::float8 ORDER BY k.orden) "
            "FROM licitacion_criterios_adjudicacion k "
            "WHERE EXISTS ("
            "  SELECT 1 FROM documentos d WHERE d.licitacion_id = k.licitacion_id "
            "  AND d.tipo = 'legal' AND d.status = 'extracted' AND d.retirado_at IS NULL"
            # Uno dividido puede publicar sus criterios sin decir de qué lote son.
            ") AND NOT EXISTS (SELECT 1 FROM lotes l WHERE l.licitacion_id = k.licitacion_id) "
            "GROUP BY k.licitacion_id "
            "HAVING count(*) >= 2 AND count(k.peso_pct) = count(*) "
            "AND count(k.lote_numero) = 0 AND count(k.padre_orden) = 0 "
            "AND sum(k.peso_pct) BETWEEN 99 AND 101 "
            "ORDER BY md5(k.licitacion_id) LIMIT %s",
            (limite,),
        ).fetchall()
    return [(str(f[0]), [float(p) for p in f[1]]) for f in filas]
