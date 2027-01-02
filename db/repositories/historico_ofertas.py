"""Buscar los expedientes de una hoja de ofertas pasadas y darlas de alta (CU-59).

El alta no es la de ``PursuitRepository.create``: aquella publica ``pursuit.created``
en el outbox, y de ahí salen avisos, correos y webhooks. Una oferta de hace tres años
no es noticia para nadie, así que aquí solo se escribe la fila y su evento del ledger,
``pursuit.imported``.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Sequence
from typing import TypedDict

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows

# Privados a propósito: el expediente y las dos referencias de la URL se sacan de la
# fila igual que en el detector de duplicados.
from db.repositories.dedupe import _EXPEDIENTE_NATURAL_SQL, _ID_EVL_SQL, _UUID_FICHA_SQL
from shared.identidad_placsp import (
    FUENTE_AGREGADAS,
    expediente_sin_codigo_entidad_sql,
    tramos_expediente_sql,
)


class ExpedienteRow(TypedDict):
    """Un expediente que casa con alguna fila. ``pedido`` es el id por el que casó."""

    pedido: str
    pedido_url: str | None
    id_externo: str
    titulo: str | None
    organo_contratacion: str | None
    estado: str | None
    fecha_publicacion: str | None
    fecha_limite: str | None
    fecha_inicio: str | None
    fecha_fin: str | None
    duracion_valor: float | None
    duracion_unidad: str | None


class AdjudicacionRow(TypedDict):
    """Lo adjudicado de un lote, o del expediente entero con ``lote_numero`` ``None``."""

    licitacion_id: str
    lote_numero: str | None
    fecha: str | None
    importe: float | None


class OfertaPasada(TypedDict):
    """Las columnas de ``pursuits`` que trae una fila importada."""

    licitacion_id: str
    lote_numero: str | None
    responsible_user_id: int | None
    status: str
    decision: str
    decision_reason: str | None
    outcome: str
    offer_price_eur: float | None
    awarded_amount_eur: float | None
    outcome_reason: str | None
    outcome_reason_code: str | None
    identified_at: str
    submitted_at: str | None
    closed_at: str | None
    #: Ya había adjudicación publicada al importarla: no se avisa de que la hay.
    adjudicacion_publicada: bool


def buscar_expedientes(
    *,
    tramos: Collection[str] = (),
    ids: Collection[str] = (),
    id_evls: Collection[str] = (),
    fichas: Collection[str] = (),
) -> list[ExpedienteRow]:
    """Los expedientes que casan con alguna referencia; de un duplicado, su canónico.

    ``tramos`` son los de ``shared.identidad_placsp.tramos_expediente`` unidos con
    puntos; ``id_evls`` y ``fichas``, los de un enlace de PLACSP o de la plataforma
    catalana. Con solo ``ids`` va por clave primaria.

    Coste: las demás referencias no tienen índice y recorren la tabla (1,4 s sobre
    150.000 filas en producción, 2027-01-02), una vez por vista previa y no por fila.
    """
    condiciones: list[str] = []
    params: list[object] = []
    if tramos:
        natural = _EXPEDIENTE_NATURAL_SQL
        sin_codigo = expediente_sin_codigo_entidad_sql(natural)
        condiciones.append(
            f"({tramos_expediente_sql(natural)} = ANY(%s) OR (l.fuente = '{FUENTE_AGREGADAS}' "
            f"AND {tramos_expediente_sql(sin_codigo)} = ANY(%s)))"
        )
        params += [list(tramos), list(tramos)]
    if id_evls:
        condiciones.append(f"{_ID_EVL_SQL} = ANY(%s)")
        params.append(list(id_evls))
    if fichas:
        condiciones.append(f"{_UUID_FICHA_SQL} = ANY(%s)")
        params.append(list(fichas))
    casan = [
        f"SELECT l.id_externo, l.url, l.id_externo FROM licitaciones l WHERE {c}"
        for c in condiciones
    ]
    if ids:
        casan += [
            "SELECT l.id_externo, l.url, l.id_externo FROM licitaciones l "
            "WHERE l.id_externo = ANY(%s)",
            # El id que tuvo antes de una re-key: un enlace guardado hace meses.
            "SELECT v.id_anterior, NULL, v.id_externo FROM licitaciones_id_anterior v "
            "WHERE v.id_anterior = ANY(%s)",
        ]
        params += [list(ids), list(ids)]
    if not casan:
        return []
    with connect_read() as conn:
        cur = conn.execute(
            f"WITH casan (pedido, url, id) AS ({' UNION '.join(casan)}) "
            "SELECT casan.pedido, casan.url AS pedido_url, l.id_externo, l.titulo, "
            "       l.organo_contratacion, l.estado, l.fecha_publicacion, l.fecha_limite, "
            "       l.fecha_inicio, l.fecha_fin, l.duracion_valor, l.duracion_unidad "
            "FROM casan "
            "LEFT JOIN LATERAL (SELECT d.canonical_id FROM licitaciones_duplicados d "
            "  WHERE d.licitacion_id = casan.id AND d.status = 'confirmed' "
            "  ORDER BY d.confianza DESC LIMIT 1) canonica ON TRUE "
            "JOIN licitaciones l ON l.id_externo = COALESCE(canonica.canonical_id, casan.id) "
            "ORDER BY l.fecha_publicacion DESC NULLS LAST, l.id_externo",
            tuple(params),
        )
        return typed_rows(ExpedienteRow, rows_to_dicts(cur))


def lotes_de(ids: Sequence[str]) -> dict[str, set[str]]:
    """Los números de lote publicados de cada expediente; el que no tiene no sale."""
    lotes: dict[str, set[str]] = {}
    if ids:
        with connect_read() as conn:
            filas = conn.execute(
                "SELECT licitacion_id, numero FROM lotes WHERE licitacion_id = ANY(%s)",
                (list(ids),),
            ).fetchall()
        for licitacion_id, numero in filas:
            lotes.setdefault(str(licitacion_id), set()).add(str(numero))
    return lotes


def adjudicaciones_de(ids: Sequence[str]) -> list[AdjudicacionRow]:
    """Cuándo y por cuánto se adjudicó cada lote.

    El importe, solo si es uno: una UTE lo repite en la fila de cada miembro, pero dos
    distintos en el mismo lote no dicen cuál es el de quien pregunta.
    """
    if not ids:
        return []
    with connect_read() as conn:
        cur = conn.execute(
            "SELECT a.licitacion_id, lo.numero AS lote_numero, "
            "       MIN(a.fecha_adjudicacion) AS fecha, "
            "       CASE WHEN COUNT(DISTINCT a.importe_adjudicado) = 1 "
            "            THEN MAX(a.importe_adjudicado)::float8 END AS importe "
            "FROM adjudicaciones a LEFT JOIN lotes lo ON lo.id = a.lote_id "
            "WHERE a.licitacion_id = ANY(%s) GROUP BY 1, 2",
            (list(ids),),
        )
        return typed_rows(AdjudicacionRow, rows_to_dicts(cur))


def existentes(organization_id: int, ids: Sequence[str]) -> dict[tuple[str, str | None], int]:
    """Las oportunidades que la organización ya tiene de esos expedientes, por lote.

    Cuenta también la que se abrió desde un duplicado confirmado suyo (el anuncio de TED):
    la hoja casa con el canónico, y sin esto la misma oferta entraría dos veces.
    """
    if not ids:
        return {}
    with connect_read() as conn:
        filas = conn.execute(
            # La del propio expediente, la última: es la que manda si están las dos.
            "SELECT d.canonical_id, p.lote_numero, p.id, 0 AS orden FROM pursuits p "
            "JOIN licitaciones_duplicados d "
            "  ON d.licitacion_id = p.licitacion_id AND d.status = 'confirmed' "
            "WHERE p.organization_id = %(org)s AND d.canonical_id = ANY(%(ids)s) "
            "UNION ALL SELECT licitacion_id, lote_numero, id, 1 FROM pursuits "
            "WHERE organization_id = %(org)s AND licitacion_id = ANY(%(ids)s) "
            "ORDER BY orden",
            {"org": organization_id, "ids": list(ids)},
        ).fetchall()
    return {
        (str(lic), None if lote is None else str(lote)): int(id_) for lic, lote, id_, _ in filas
    }


def importar(
    organization_id: int, actor_user_id: int, ofertas: Sequence[OfertaPasada]
) -> dict[tuple[str, str | None], int]:
    """Da de alta las que no existan y devuelve las creadas. Todas o ninguna.

    La que ya exista se deja como está: la protegen los índices únicos de ``v110``, así
    que repetir la importación, o pulsar dos veces a la vez, no duplica ni pisa nada.
    """
    if not ofertas:
        return {}
    ahora = now_utc_iso()
    with connect() as conn:
        filas = conn.execute(
            "WITH ofertas AS (SELECT * FROM jsonb_to_recordset(%(ofertas)s::jsonb) AS o("
            "  licitacion_id text, lote_numero text, responsible_user_id int, status text, "
            "  decision text, decision_reason text, outcome text, offer_price_eur numeric, "
            "  awarded_amount_eur numeric, outcome_reason text, outcome_reason_code text, "
            "  identified_at text, submitted_at text, closed_at text, "
            "  adjudicacion_publicada boolean)), "
            "nuevas AS ("
            "  INSERT INTO pursuits (organization_id, created_by_user_id, updated_by_user_id, "
            "    created_at, updated_at, licitacion_id, lote_numero, responsible_user_id, status, "
            "    decision, decision_reason, outcome, offer_price_eur, awarded_amount_eur, "
            "    outcome_reason, outcome_reason_code, identified_at, submitted_at, closed_at) "
            "  SELECT %(org)s, %(actor)s, %(actor)s, %(ahora)s, %(ahora)s, licitacion_id, "
            "    lote_numero, responsible_user_id, status, decision, decision_reason, outcome, "
            "    offer_price_eur, awarded_amount_eur, outcome_reason, outcome_reason_code, "
            "    identified_at, submitted_at, closed_at FROM ofertas "
            "  ON CONFLICT DO NOTHING RETURNING id, licitacion_id, lote_numero), "
            "ledger AS ("
            "  INSERT INTO pursuit_events (pursuit_id, organization_id, event_type, "
            "    actor_user_id, payload_json, created_at) "
            "  SELECT n.id, %(org)s, 'pursuit.imported', %(actor)s, jsonb_build_object("
            "    'licitacion_id', o.licitacion_id, 'lote_numero', o.lote_numero, "
            "    'status', o.status, 'adjudicacion_publicada', o.adjudicacion_publicada)::text, "
            "    %(ahora)s "
            "  FROM nuevas n JOIN ofertas o ON o.licitacion_id = n.licitacion_id "
            "    AND o.lote_numero IS NOT DISTINCT FROM n.lote_numero) "
            "SELECT licitacion_id, lote_numero, id FROM nuevas",
            {
                "ofertas": json.dumps(list(ofertas)),
                "org": organization_id,
                "actor": actor_user_id,
                "ahora": ahora,
            },
        ).fetchall()
    return {(str(lic), None if lote is None else str(lote)): int(id_) for lic, lote, id_ in filas}
