"""Qué licitación parece volver a sacar otra que no se adjudicó: ``relanzamientos``.

Aquí está el SQL: las candidatas que comparten órgano, sector, presupuesto y fechas.
Cuál es la misma compra lo decide ``services/relanzamientos.py``, que es también quien
llama a :func:`sustituir` con el resultado entero en cada pasada.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from db.database import connect, connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import (
    ORIGEN_DE_FUENTE_SQL,
    abierta_hoy_sql,
    exclude_duplicados_presentacion_sql,
    fecha_sql,
    motivo_de_la_anterior_sql,
    motivo_fallida_sql,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from shared.dto import MotivoFallida

#: Días desde que acabó el plazo de la anterior. Más allá, el mismo título con el mismo
#: presupuesto suele ser la renovación anual (pares a 245-358 días, leídos el 2027-01-02).
DIAS_PARA_RELANZAR = 180

#: Candidatas que se traen por pasada: 2.900 en producción el 2027-01-02.
MAX_CANDIDATAS = 100_000


class FilaCandidata(TypedDict):
    """Una licitación y una anterior del mismo órgano que podría ser la misma compra."""

    licitacion_id: str
    titulo: str
    presupuesto: float
    anterior_id: str
    anterior_titulo: str
    anterior_presupuesto: float
    #: La anterior acabó sin contrato.
    anterior_fallida: bool


def candidatas() -> list[FilaCandidata]:
    """Las que tienen alguna anterior fallida, con **todas** sus anteriores parecidas.

    Todas, y no solo las fallidas, porque vale la inmediata: si entre la desierta y
    esta hubo otra convocatoria, la que se relanza es esa. De la más reciente a la más
    antigua. El parecido es un filtro previo para no traer el producto de cada órgano;
    quien decide es el servicio. ``word_similarity`` trae el título corto que la nueva
    repite entero con un «(segunda convocatoria por haberse declarado desierta…)» detrás.

    Dos fuentes publican el mismo concurso con días de diferencia, y no siempre está
    emparejado: de otra fuente solo es anterior la que ya había cerrado su plazo.
    shortcut: la copia de la anterior que no dice su resultado todavía la tapa; 0 casos en
    1.010 pares el 2027-01-02. Mirar si los hay al medir el emparejado (backlog).

    TED no cuenta como anterior fallida: cada aviso suyo es una fila, y la del anuncio
    se queda en ``PUB`` cuando la del resultado dice que no se adjudicó.
    """
    parecidas = (
        "a.organo_id = n.organo_id AND a.sector = n.sector AND a.publicada < n.publicada "
        "AND (a.origen = n.origen OR n.publicada > a.limite) "
        "AND n.publicada <= GREATEST(a.limite, a.publicada) + %s "
        "AND n.presupuesto BETWEEN a.presupuesto * 0.5 AND a.presupuesto * 2 "
        "AND (similarity(a.titulo, n.titulo) > 0.5 OR word_similarity(a.titulo, n.titulo) > 0.9)"
    )
    with connect_read() as c:
        cur = c.execute(
            "WITH filas AS MATERIALIZED ("
            "  SELECT l.id_externo, l.organo_id, l.titulo, left(l.cpv, 2) AS sector, "
            f"        {ORIGEN_DE_FUENTE_SQL} AS origen, "
            "         COALESCE(l.importe_base_sin_iva, l.importe) AS presupuesto, "
            f"        {fecha_sql('l.fecha_publicacion')} AS publicada, "
            f"        {fecha_sql('l.fecha_limite')} AS limite, "
            f"        l.fuente <> 'ted' AND {motivo_fallida_sql('l')} IS NOT NULL AS fallida "
            "  FROM licitaciones l "
            "  WHERE l.organo_id IS NOT NULL "
            "    AND COALESCE(l.importe_base_sin_iva, l.importe) > 0 "
            "    AND COALESCE(l.estado, '') NOT IN ('AGR', 'PRE', 'CPM') "
            f"   AND {exclude_duplicados_presentacion_sql('l.id_externo')}"
            "), nuevas AS MATERIALIZED ("
            "  SELECT DISTINCT n.id_externo FROM filas a "
            f"  JOIN filas n ON {parecidas} WHERE a.fallida"
            ") "
            "SELECT n.id_externo AS licitacion_id, n.titulo, n.presupuesto, "
            "       a.id_externo AS anterior_id, a.titulo AS anterior_titulo, "
            "       a.presupuesto AS anterior_presupuesto, a.fallida AS anterior_fallida "
            "FROM nuevas JOIN filas n USING (id_externo) "
            f"JOIN filas a ON {parecidas} "
            "ORDER BY n.id_externo, a.publicada DESC, a.id_externo DESC LIMIT %s",
            (DIAS_PARA_RELANZAR, DIAS_PARA_RELANZAR, MAX_CANDIDATAS),
        )
        return typed_rows(FilaCandidata, rows_to_dicts(cur))


def sustituir(pares: Mapping[str, str]) -> int:
    """Deja la tabla con ``{licitación: la anterior}`` y devuelve cuántos pares son nuevos."""
    nuevas, anteriores = list(pares), list(pares.values())
    with connect() as c:
        c.execute(
            "DELETE FROM relanzamientos r WHERE NOT EXISTS ("
            "SELECT 1 FROM unnest(%s::text[], %s::text[]) AS p(nueva, anterior) "
            "WHERE p.nueva = r.licitacion_id AND p.anterior = r.anterior_id)",
            (nuevas, anteriores),
        )
        return (
            c.execute(
                "INSERT INTO relanzamientos (licitacion_id, anterior_id) "
                "SELECT p.nueva, p.anterior "
                "FROM unnest(%s::text[], %s::text[]) AS p(nueva, anterior) "
                "ON CONFLICT (licitacion_id) DO NOTHING",
                (nuevas, anteriores),
            ).rowcount
            or 0
        )


class FilaConvocatoria(TypedDict):
    """Lo que la ficha compara entre la convocatoria anterior y la nueva."""

    id_externo: str
    titulo: str
    #: ``None`` si se adjudicó o sigue abierta.
    motivo: MotivoFallida | None
    fecha_publicacion: str | None
    fecha_limite: str | None
    importe: float | None
    importe_base_sin_iva: float | None
    importe_tipo: str | None


def par_de(licitacion_id: str) -> tuple[FilaConvocatoria, FilaConvocatoria] | None:
    """``(la anterior, esta)`` si ``licitacion_id`` parece volver a sacar otra."""
    with connect_read() as c:
        cur = c.execute(
            "SELECT l.id_externo, l.titulo, "
            f"{motivo_fallida_sql('l')} AS motivo, l.fecha_publicacion, l.fecha_limite, "
            "l.importe, l.importe_base_sin_iva, l.importe_tipo "
            "FROM relanzamientos r "
            "JOIN licitaciones l ON l.id_externo IN (r.anterior_id, r.licitacion_id) "
            "WHERE r.licitacion_id = %s ORDER BY l.id_externo = r.licitacion_id",
            (licitacion_id,),
        )
        filas = typed_rows(FilaConvocatoria, rows_to_dicts(cur))
    return (filas[0], filas[1]) if filas else None


class FilaRelanzada(TypedDict):
    """Una licitación abierta que parece volver a sacar otra, para avisar a quien la seguía."""

    licitacion_id: str
    titulo: str
    fecha_limite: str
    anterior_id: str
    motivo: MotivoFallida


def relanzadas_abiertas() -> list[FilaRelanzada]:
    """Las que aún admiten ofertas (33 en producción el 2027-01-02, contando por estado)."""
    with connect_read() as c:
        cur = c.execute(
            "SELECT * FROM (SELECT r.licitacion_id, l.titulo, l.fecha_limite, r.anterior_id, "
            f"{motivo_de_la_anterior_sql('r.licitacion_id')} AS motivo "
            "FROM relanzamientos r JOIN licitaciones l ON l.id_externo = r.licitacion_id "
            f"WHERE {abierta_hoy_sql('l')}) x WHERE motivo IS NOT NULL ORDER BY licitacion_id"
        )
        return typed_rows(FilaRelanzada, rows_to_dicts(cur))
