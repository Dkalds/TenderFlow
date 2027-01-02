"""Lo que se cerró sin adjudicar: tabla ``resultados_sin_adjudicar``.

La escriben los conectores con el resultado que publica la fuente, por lote cuando
lo dice. Va aparte de ``adjudicaciones`` porque allí cada fila es un ganador.

Escritura idempotente (AGENTS.md §3.2): cada lectura sustituye la foto anterior del
expediente, o la de los lotes que trae, así que un lote desierto que luego se adjudica
deja de constar aquí, y al revés.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts
from db.sql_fragments import abierta_hoy_sql, motivo_sin_adjudicar_sql
from shared.dto import LoteSinAdjudicar

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from shared.dto import MotivoSinAdjudicar


@dataclass(frozen=True)
class ResultadoSinAdjudicar:
    """Un lote, o el expediente entero si ``lote_numero`` está vacío, que nadie ganó."""

    licitacion_id: str
    motivo: MotivoSinAdjudicar
    lote_numero: str = ""
    #: Lo que dice la fuente, en sus palabras o con su código.
    descripcion: str | None = None
    fecha: str | None = None
    num_ofertas: int | None = None


def reemplazar_de_expedientes(
    por_licitacion: Mapping[str, Sequence[ResultadoSinAdjudicar]],
    lotes_leidos: Mapping[str, Collection[str]] | None = None,
    faltan_lotes: Collection[str] = frozenset(),
) -> int:
    """Deja los resultados de cada expediente como los trae su última lectura.

    Una lista vacía borra los que hubiera: la fuente los da ya por adjudicados. Los de
    ``lotes_leidos`` llegan a trozos (PSCP, una fila por lote): solo se sustituyen los de
    esos lotes y el del expediente entero. ``faltan_lotes`` son los expedientes con lotes
    que no se guardan; de los que llegan a trozos sigue valiendo lo que ya se supiera. Un
    expediente que no está en ``licitaciones`` (el upsert descartó su fila) no se escribe,
    para que la clave ajena no tumbe el lote.
    """
    if not por_licitacion:
        return 0
    # Por clave: PSCP puede traer dos filas del mismo lote.
    filas = list(
        {(r.licitacion_id, r.lote_numero): r for rs in por_licitacion.values() for r in rs}.values()
    )
    parciales = lotes_leidos or {}
    leidos = [(lic, lote) for lic, lotes in parciales.items() for lote in lotes]
    with connect() as c:
        borradas = c.execute(
            "DELETE FROM resultados_sin_adjudicar WHERE licitacion_id = ANY(%s) "
            "AND (licitacion_id <> ALL(%s) OR lote_numero = '' OR (licitacion_id, lote_numero) "
            "IN (SELECT * FROM unnest(%s::text[], %s::text[]))) "
            "RETURNING licitacion_id, faltan_lotes",
            (
                list(por_licitacion),
                list(parciales),
                [lic for lic, _ in leidos],
                [lote for _, lote in leidos],
            ),
        ).fetchall()
        if not filas:
            return 0
        faltaban = {lic for lic, faltan in borradas if faltan and lic in parciales}
        return (
            c.execute(
                "INSERT INTO resultados_sin_adjudicar "
                "(licitacion_id, lote_numero, motivo, descripcion, fecha, num_ofertas, "
                "faltan_lotes, fecha_extraccion) "
                "SELECT v.*, v.lic = ANY(%s), %s FROM unnest(%s::text[], %s::text[], %s::text[], "
                "%s::text[], %s::date[], %s::integer[]) "
                "AS v(lic, lote, motivo, descripcion, fecha, ofertas) "
                "JOIN licitaciones l ON l.id_externo = v.lic",
                (
                    [lic for lic in por_licitacion if lic in faltan_lotes or lic in faltaban],
                    now_utc_iso(),
                    [r.licitacion_id for r in filas],
                    [r.lote_numero for r in filas],
                    [r.motivo for r in filas],
                    [r.descripcion for r in filas],
                    [r.fecha for r in filas],
                    [r.num_ofertas for r in filas],
                ),
            ).rowcount
            or 0
        )


def marcar_faltan_lotes(ids: Collection[str]) -> None:
    """Apunta que esos expedientes tienen lotes sin guardar, en lo que ya esté escrito.

    shortcut: si el lote descartado llegó días antes que el primer resultado no queda
    apuntado, y el expediente puede constar desierto hasta la relectura siguiente. Guardar
    la marca en su propia tabla si alguno de esos llega a un aviso.
    """
    with connect() as c:
        c.execute(
            "UPDATE resultados_sin_adjudicar SET faltan_lotes = TRUE "
            "WHERE licitacion_id = ANY(%s) AND NOT faltan_lotes",
            (list(ids),),
        )


def sin_adjudicar_de(licitacion_id: str) -> list[LoteSinAdjudicar]:
    """Lo que nadie ganó en un expediente, con los lotes en su orden.

    Nada si se puede presentar oferta: el concurso se reabrió, y lo guardado es de antes.
    """
    with connect_read() as c:
        cur = c.execute(
            "SELECT NULLIF(r.lote_numero, '') AS lote_numero, r.motivo, "
            "to_char(r.fecha, 'YYYY-MM-DD') AS fecha, r.num_ofertas AS n_ofertas_recibidas "
            "FROM resultados_sin_adjudicar r JOIN licitaciones l ON l.id_externo = r.licitacion_id "
            f"WHERE r.licitacion_id = %s AND {abierta_hoy_sql('l')} IS NOT TRUE "
            "ORDER BY length(r.lote_numero), r.lote_numero",
            (licitacion_id,),
        )
        return [LoteSinAdjudicar.model_validate(fila) for fila in rows_to_dicts(cur)]


def motivos_de_expedientes(ids: Collection[str]) -> dict[str, MotivoSinAdjudicar]:
    """``{id_externo: motivo}`` de los que acabaron enteros sin adjudicar."""
    if not ids:
        return {}
    motivo = motivo_sin_adjudicar_sql("l")
    with connect_read() as c:
        filas = c.execute(
            "SELECT id_externo, motivo FROM "
            f"(SELECT l.id_externo, {motivo} AS motivo "
            "FROM licitaciones l WHERE l.id_externo = ANY(%s)) x WHERE motivo IS NOT NULL",
            (list(ids),),
        ).fetchall()
    return {str(f[0]): f[1] for f in filas}
