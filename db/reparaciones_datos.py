"""SQL de las reparaciones protegidas que borran eventos o sacan filas del radar.

Qué se repara y cómo se comprueba lo decide ``services/reparaciones_datos.py``; las
corre de noche ``scheduler/reprocesos.py``. Toda escritura va por
``db.diario_reparaciones``, que la anota para poder deshacerla.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import TYPE_CHECKING, Final, NamedTuple

from db.database import connect_read
from db.diario_reparaciones import borrar, cambiar
from db.sql_fragments import (
    UNIVERSO_AVISO_MODIFICACION,
    UNIVERSO_FICHA_RETIRADA,
    technology_observed_sql,
    universo_producto_sql,
)

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

# ── Eventos de plazo que no lo son ───────────────────────────────────────────

CAMPOS_DE_PLAZO: Final = ("duracion_unidad", "duracion_valor", "fecha_fin")
#: Un plazo que llega por primera vez no amplía ni recorta el contrato. Hasta el
#: 2026-11-09 ``services/contract_events.py`` lo escribía como evento.
_EVENTO_DE_PRIMER_PLAZO: Final = (
    f"t.campo IN {CAMPOS_DE_PLAZO!r} AND COALESCE(t.valor_antes, '') = '' "
    "AND t.tipo IN ('prorroga', 'modificacion')"
)


def eventos_de_primer_plazo() -> list[int]:
    """Los ids de ``contrato_eventos`` que se escribieron por un plazo que faltaba."""
    with connect_read() as c:
        filas = c.execute(
            f"SELECT t.id FROM contrato_eventos t WHERE {_EVENTO_DE_PRIMER_PLAZO} ORDER BY t.id"
        ).fetchall()
    return [int(f[0]) for f in filas]


def borrar_eventos(conn: _PgConnAdapter, ids: Sequence[int]) -> int:
    return borrar(conn, "contrato_eventos", "t.id = ANY(%s)", (list(ids),))


# ── Historial de importe ─────────────────────────────────────────────────────


def borrar_historial_de_importe(conn: _PgConnAdapter, ids: Sequence[int]) -> tuple[int, int]:
    """Borra esas filas de historial y sus eventos; ``(eventos, filas de historial)``.

    ``contrato_eventos.history_id`` no tiene clave foránea: van primero a mano.
    """
    eventos = borrar(
        conn,
        "contrato_eventos",
        "t.history_id = ANY(%s) AND t.tipo = 'modificacion' AND t.campo = 'importe'",
        (list(ids),),
    )
    historial = borrar(
        conn,
        "licitaciones_history",
        "t.id = ANY(%s) AND t.changed_fields = 'importe'",
        (list(ids),),
    )
    return eventos, historial


def eventos_de_historial(conn: _PgConnAdapter, ids: Sequence[int]) -> int:
    """Cuántos eventos citan esas filas de historial."""
    fila = conn.execute(
        "SELECT count(*) FROM contrato_eventos WHERE history_id = ANY(%s)", (list(ids),)
    ).fetchone()
    return int(fila[0]) if fila else 0


# ── Filas que salen del radar ────────────────────────────────────────────────

#: Por universo de destino, las filas de ``licitaciones`` (alias ``t``) que van a él.
_AVISO_DE_MODIFICACION: Final = (
    "t.fuente = 'ted' AND EXISTS "
    "(SELECT 1 FROM contrato_modificaciones m WHERE m.clave = t.id_externo)"
)
#: Sin marca de la fuente ni universo, quedaron de antes de guardar las dos cosas: la
#: reingesta no las toca porque PSCP ya no las publica. Si volviera a hacerlo, el
#: upsert les pone su universo.
_FICHA_SIN_FUENTE: Final = (
    "t.fuente = 'pscp' AND t.fecha_actualizacion_fuente IS NULL AND t.analysis_universe IS NULL"
)
_POR_RETIRAR: Final = {
    UNIVERSO_AVISO_MODIFICACION: _AVISO_DE_MODIFICACION,
    UNIVERSO_FICHA_RETIRADA: _FICHA_SIN_FUENTE,
}

#: Lo que cambia en la fila: el universo y las otras dos columnas por las que
#: ``universo_producto_sql`` la admite. ``ml_tecnologias`` la vacía el trigger de sus scores.
COLUMNAS_AL_RETIRAR: Final = frozenset({"analysis_universe", "inclusion_reason", "tecnologia"})


def por_retirar(universo: str) -> list[str]:
    """Los ``id_externo`` que van a ``universo`` y aún no están en él."""
    with connect_read() as c:
        filas = c.execute(
            f"SELECT t.id_externo FROM licitaciones t WHERE {_POR_RETIRAR[universo]} "
            "AND t.analysis_universe IS DISTINCT FROM %s ORDER BY t.id_externo",
            (universo,),
        ).fetchall()
    return [str(f[0]) for f in filas]


class AvisoConCpv(NamedTuple):
    """Lo que mira ``scraper.puerta_tecnologica.es_de_otro_sector`` de una fila guardada."""

    id_externo: str
    cpv: str
    titulo: str | None
    #: Solo en TED: en PLACSP es «Id; Órgano; Importe; Estado» y la puerta no la lee.
    descripcion: str | None
    #: ``inclusion_reason``: por qué entró.
    motivo: str | None


def avisos_con_cpv_principal(prefijos: Sequence[str]) -> list[AvisoConCpv]:
    """Los avisos del radar de PLACSP y TED cuyo CPV principal empieza por uno de ``prefijos``.

    Quedan fuera las fuentes donde el CPV no es fiable, que entran con otro universo, y los
    contratos de empresas vigiladas, que no están en el radar por lo que se compra.
    """
    with connect_read() as c:
        filas = c.execute(
            "SELECT l.id_externo, l.cpv, l.titulo, "
            "CASE WHEN l.fuente = 'ted' THEN l.descripcion END, l.inclusion_reason "
            f"FROM licitaciones l WHERE {technology_observed_sql('l')} "
            "AND l.fuente NOT IN ('pscp', 'placsp_menores') AND l.cpv LIKE ANY(%s) "
            "ORDER BY l.id_externo",
            ([f"{p}%" for p in prefijos],),
        ).fetchall()
    return [AvisoConCpv(str(f[0]), str(f[1]), f[2], f[3], f[4]) for f in filas]


def retirar(conn: _PgConnAdapter, ids: Sequence[str], universo: str) -> int:
    """Saca esas licitaciones del radar sin borrarlas."""
    retiradas = cambiar(
        conn,
        "licitaciones",
        {"analysis_universe": universo, "inclusion_reason": None, "tecnologia": None},
        "t.id_externo = ANY(%s)",
        (list(ids),),
    )
    # Diferido, `ml_tecnologias` seguiría puesta cuando se comprueba el lote.
    conn.execute("SET CONSTRAINTS trg_lts_derivar_ml IMMEDIATE")
    borrar(conn, "licitacion_tecnologia_score", "t.licitacion_id = ANY(%s)", (list(ids),))
    return retiradas


def siguen_en_el_radar(conn: _PgConnAdapter, ids: Sequence[str]) -> list[str]:
    filas = conn.execute(
        f"SELECT l.id_externo FROM licitaciones l "
        f"WHERE l.id_externo = ANY(%s) AND {universo_producto_sql('l')}",
        (list(ids),),
    ).fetchall()
    return [str(f[0]) for f in filas]


# ── Totales y presencia ──────────────────────────────────────────────────────

Totales = tuple[int, Decimal | None, int, Decimal | None]


def _totales(conn: _PgConnAdapter, ids: Sequence[str]) -> Totales:
    # `numeric`: una suma de `float8` depende del orden en que salen las filas.
    fila = conn.execute(
        "SELECT (SELECT count(*) FROM licitaciones WHERE id_externo = ANY(%(ids)s)), "
        "(SELECT sum(importe::numeric) FROM licitaciones WHERE id_externo = ANY(%(ids)s)), "
        "(SELECT count(*) FROM adjudicaciones WHERE licitacion_id = ANY(%(ids)s)), "
        "(SELECT sum(importe_adjudicado::numeric) FROM adjudicaciones "
        " WHERE licitacion_id = ANY(%(ids)s))",
        {"ids": list(ids)},
    ).fetchone()
    assert fila is not None  # un SELECT de subconsultas devuelve siempre una fila
    return int(fila[0]), fila[1], int(fila[2]), fila[3]


def mismos_totales(conn: _PgConnAdapter, ids: Sequence[str]) -> bool:
    """¿Siguen los contratos y los importes de esas licitaciones como antes del lote?

    El «antes» se lee por otra conexión, que no ve lo que ``conn`` aún no confirmó.
    """
    with connect_read() as antes:
        return _totales(antes, ids) == _totales(conn, ids)


def hay_licitaciones_de(fuente: str) -> bool:
    with connect_read() as c:
        return (
            c.execute("SELECT 1 FROM licitaciones WHERE fuente = %s LIMIT 1", (fuente,)).fetchone()
            is not None
        )
