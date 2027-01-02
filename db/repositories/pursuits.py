"""Persistencia transaccional de pursuits y su ledger append-only."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from decimal import Decimal
from typing import Any, TypedDict

from db.connection import _PgConnAdapter
from db.database import connect, connect_read, now_utc_iso
from db.events import append_domain_event
from db.repositories.base import ambito_agenda_sql, rows_to_dicts, typed_rows
from db.repositories.relicitacion import DatosProrroga
from db.sql_fragments import (
    BASE_DECLARADA_SQL,
    DATOS_PRORROGA_SQL,
    FECHA_FIN_ORIGEN_SQL,
    FECHA_FIN_SQL,
    FOLD_TABLE,
    PLAZO_EFECTIVO_SQL,
    PRESUPUESTO_DE_LA_BAJA_SQL,
    admite_empresas_sql,
    dia_plazo_sql,
    empresa_key_sql,
    en_prorroga_sql,
    escape_like,
    fecha_sql,
    fold_expr,
    instante_plazo_sql,
    instante_sql,
    iso_guard,
    plazo_vivo_sql,
)
from shared.events import (
    eventos_de_cambio_pursuit,
    payload_asignacion,
    payload_creacion_pursuit,
)

# Importe de una oportunidad: por lote, el de su lote. El del expediente se
# sumaría una vez por cada uno. Si el pliego ya no publica el lote, no hay
# importe. Va con ``_LOTE_DEL_PURSUIT_JOIN``.
_IMPORTE_DEL_PURSUIT_SQL = "CASE WHEN p.lote_numero IS NULL THEN l.importe ELSE lo.importe END"
# Para comparar o sumar solo cuenta la base acreditada de la unidad (ADR-032).
_PRESUPUESTO_DEL_PURSUIT_SQL = (
    "CASE WHEN p.lote_numero IS NULL AND l.importe_base_sin_iva > 0 "
    "AND l.importe_tipo = 'sin_iva' THEN l.importe_base_sin_iva "
    "WHEN lo.importe > 0 AND lo.importe_tipo = 'sin_iva' THEN lo.importe END"
)
_LOTE_DEL_PURSUIT_JOIN = (
    "LEFT JOIN lotes lo ON lo.licitacion_id = p.licitacion_id AND lo.numero = p.lote_numero "
    # En un SDA vivo, la fecha que ya pasó era la de su primera fase: no hay plazo que cumplir.
    f"CROSS JOIN LATERAL (SELECT CASE WHEN {admite_empresas_sql()} "
    f"AND NOT {plazo_vivo_sql(PLAZO_EFECTIVO_SQL)} THEN NULL "
    f"ELSE {PLAZO_EFECTIVO_SQL} END AS limite) plazo "
)
_INSTANTE_PLAZO_SQL = instante_plazo_sql("plazo.limite")
_DIA_PLAZO_SQL = dia_plazo_sql("plazo.limite")

# El LEFT JOIN contra ``lotes`` va por la clave de negocio ``(licitacion_id,
# numero)`` y no por un id guardado: hasta 2026-10 ``db/upsert.py::replace_lotes``
# borraba y reinsertaba los lotes en cada re-ingesta, así que solo el número
# sobrevivía, y las oportunidades ya guardadas persisten número (``v110``). Un lote
# que el pliego deja de publicar da ``lote_id``/``lote_titulo`` NULL sin tocar
# la oportunidad, que conserva el número para el que se abrió.
_PURSUIT_SELECT = (
    "SELECT p.id, p.organization_id, p.licitacion_id, "
    "p.lote_numero, lo.id AS lote_id, lo.titulo AS lote_titulo, "
    "l.titulo AS tender_title, plazo.limite AS tender_deadline, "
    f"{admite_empresas_sql()} AS admite_empresas, "
    # F4.4: el órgano es lo que da la fecha prevista de adjudicación
    # (su lead-time mediano). Viene en la misma consulta porque el
    # tablero necesita el de todas las filas de la página a la vez.
    "l.organo_contratacion AS tender_organo, " + _IMPORTE_DEL_PURSUIT_SQL + " AS tender_importe, "
    f"{_PRESUPUESTO_DEL_PURSUIT_SQL} AS presupuesto_sin_iva, "
    "p.responsible_user_id, u.display_name AS responsible_name, "
    "p.status, p.decision, p.decision_reason, p.offer_price_eur, "
    "p.outcome, p.awarded_amount_eur, p.outcome_reason, p.outcome_reason_code, "
    "p.next_action, p.next_action_due, "
    "p.identified_at, p.decision_at, p.submitted_at, p.closed_at, "
    "p.created_at, p.updated_at, p.version, "
    # Contador del hilo de comentarios en la misma consulta: el tablero lo
    # pinta en cada tarjeta y una llamada por oportunidad no escala (v97).
    "(SELECT COUNT(*) FROM pursuit_comments c "
    " WHERE c.pursuit_id = p.id AND c.deleted_at IS NULL) AS comments_count "
    "FROM pursuits p "
    "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
    + _LOTE_DEL_PURSUIT_JOIN
    + "LEFT JOIN users u ON u.id = p.responsible_user_id "
)

_UPDATABLE_COLUMNS = frozenset(
    {
        "responsible_user_id",
        "status",
        "decision",
        "decision_reason",
        "offer_price_eur",
        "outcome",
        "awarded_amount_eur",
        "outcome_reason",
        "outcome_reason_code",
        "next_action",
        "next_action_due",
        "decision_at",
        "submitted_at",
        "closed_at",
    }
)

# Estados que sacan un pursuit de la agenda: ya no hay trabajo pendiente.
_ESTADOS_TERMINALES_SQL = "('won', 'lost', 'withdrawn')"

# Lo único de un pursuit que se exporta a quien ya no es miembro de su
# organización: dónde y cuándo consta su vínculo personal, no el estado corporativo.
_CAMPOS_DE_VINCULO_PURSUIT = (
    "id",
    "organization_id",
    "licitacion_id",
    "responsible_user_id",
    "created_by_user_id",
    "updated_by_user_id",
    "created_at",
    "updated_at",
)

# Adjudicaciones (alias ``a``) que dicen algo de la oportunidad ``p``. Con
# lote, solo las **de ese lote** —la de otro lote no cierra el suyo—, unidas
# por número como en ``_PURSUIT_SELECT`` porque los ids de ``lotes`` cambian en
# cada re-ingesta. Una adjudicación sin ``lote_id`` no dice de qué lote es y no
# se le atribuye a ninguno. La comparten la agenda y el cierre asistido
# (``open_with_award_rows``): con dos reglas, el aviso «ya está adjudicada»
# llegaba a la oportunidad de un lote que la agenda seguía pintando abierta.
_ADJUDICACION_DEL_PURSUIT_SQL = (
    "a.licitacion_id = p.licitacion_id "
    "AND (p.lote_numero IS NULL OR EXISTS (SELECT 1 FROM lotes la "
    "     WHERE la.id = a.lote_id AND la.licitacion_id = p.licitacion_id "
    "       AND la.numero = p.lote_numero))"
)

# El contrato que anticipa la oportunidad ``p``: una adjudicación suya que ya
# constaba cuando se abrió, de un contrato que entonces seguía vivo o podía estar
# en prórroga. Nadie llegó tarde a esa licitación; se espera la siguiente. La
# comparten la agenda, la ficha y el aviso de cierre por lo mismo que la de
# arriba. Los instantes son
# texto ISO en UTC, y uno sin dato no afirma nada. Basta una de las dos fechas:
# enlazar la adjudicación con su empresa reescribe ``primera_extraccion``
# (``db.empresas._ENLAZAR_SET``), y a veces no se publica la de adjudicación.
_CONTRATO_ANTICIPADO_SQL = (
    "FROM adjudicaciones a WHERE " + _ADJUDICACION_DEL_PURSUIT_SQL + " "
    "AND (a.primera_extraccion <= p.identified_at "
    "     OR LEFT(a.fecha_adjudicacion, 10) < LEFT(p.identified_at, 10)) "
    f"AND (COALESCE({FECHA_FIN_SQL} >= LEFT(p.identified_at, 10), TRUE) "
    f"     OR {en_prorroga_sql(fecha_sql('p.identified_at'))})"
)

_AGENDA_COLUMNAS = (
    "SELECT p.id AS pursuit_id, p.licitacion_id, "
    # Mismo criterio que ``calendar_rows``: dos lotes del mismo expediente son
    # dos compromisos distintos y la agenda los pintaría con el mismo texto.
    "CASE WHEN p.lote_numero IS NULL THEN l.titulo "
    "     ELSE COALESCE(l.titulo, p.licitacion_id) || ' · Lote ' || p.lote_numero "
    "END AS titulo, "
    f"plazo.limite AS tender_deadline, {_PRESUPUESTO_DEL_PURSUIT_SQL} AS importe_eur, "
    # Un cero es que la fuente no lo dio, no un contrato gratis.
    f"NULLIF({_IMPORTE_DEL_PURSUIT_SQL}, 0) AS importe_publicado, "
    "l.organo_contratacion AS organo, l.ccaa, l.tecnologia, l.url, "
    "p.responsible_user_id, u.display_name AS responsible_name, "
    "p.status, p.decision, p.next_action, p.next_action_due, p.version, "
    # Lo que la ingesta sabe del expediente: sin esto la agenda trataba como
    # viva una oportunidad sobre una licitación ya adjudicada.
    "l.estado AS tender_estado, "
    "(SELECT string_agg(DISTINCT a.nombre, ', ') FROM adjudicaciones a "
    " WHERE " + _ADJUDICACION_DEL_PURSUIT_SQL + ") AS adjudicatarios, "
    f"{admite_empresas_sql()} AS admite_empresas, "
    "anticipado.origen IS NOT NULL AS anticipada, "
    "anticipado.fin AS contrato_fin, anticipado.origen AS contrato_fin_origen, "
    f"l.cpv, l.fecha_inicio, {DATOS_PRORROGA_SQL} "
)
_AGENDA_FROM = (
    "FROM pursuits p "
    "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
    + _LOTE_DEL_PURSUIT_JOIN
    + "LEFT JOIN users u ON u.id = p.responsible_user_id "
    # Con varias adjudicaciones manda la que antes acaba.
    f"LEFT JOIN LATERAL (SELECT {FECHA_FIN_SQL} AS fin, {FECHA_FIN_ORIGEN_SQL} AS origen "
    + _CONTRATO_ANTICIPADO_SQL
    + " ORDER BY 1 LIMIT 1) anticipado ON TRUE "
)
_AGENDA_SELECT = _AGENDA_COLUMNAS + _AGENDA_FROM

# Los plazos de una oportunidad (pliego y ley), para la agenda, los recordatorios
# y el calendario: lo de la agenda más a quién avisar y desde qué fechas contar.
_HITO_COLUMNAS = (
    _AGENDA_COLUMNAS + ", p.lote_numero, p.organization_id, o.name AS organization_name, "
    "u.email AS responsible_email, l.fecha_publicacion, l.tipos_anuncio, "
    f"{PLAZO_EFECTIVO_SQL} AS plazo_publicado, "
    "(SELECT MIN(a.fecha_adjudicacion) FROM adjudicaciones a "
    " WHERE " + _ADJUDICACION_DEL_PURSUIT_SQL + ") AS fecha_adjudicacion "
)
_HITO_FROM = _AGENDA_FROM + "JOIN organizations o ON o.id = p.organization_id "


def _ambito_de_hitos_sql(
    organization_id: int | None,
    miembro_user_id: int | None,
    responsible_user_id: int | None,
    tecnologias: Sequence[str] | None,
    ccaas: Sequence[str] | None,
) -> tuple[list[str], list[object]]:
    """Las cláusulas de :meth:`PursuitRepository.hito_rows` que dicen de quién."""
    clauses: list[str] = []
    params: list[object] = []
    if organization_id is not None:
        clauses.append("p.organization_id = %s")
        params.append(organization_id)
    if miembro_user_id is not None:
        clauses.append(
            "EXISTS (SELECT 1 FROM organization_memberships m "
            "        WHERE m.organization_id = p.organization_id "
            "          AND m.user_id = %s AND m.status = 'active')"
        )
        params.append(miembro_user_id)
    if responsible_user_id is not None:
        clauses.append("p.responsible_user_id = %s")
        params.append(responsible_user_id)
    clausula, valores = ambito_agenda_sql("l", tecnologias=tecnologias, ccaas=ccaas)
    return [*clauses, *clausula], [*params, *valores]


# ── Formas de fila ────────────────────────────────────────────────────────
# Una por SELECT, con las claves de sus alias y los tipos que psycopg devuelve
# (``numeric`` → ``Decimal``, ``double precision`` → ``float``; las fechas de
# ``pursuits`` y ``licitaciones`` son ``text`` ISO).


class PursuitRow(TypedDict):
    """Una fila de ``_PURSUIT_SELECT``: la oportunidad con su expediente y lote."""

    id: int
    organization_id: int
    licitacion_id: str
    lote_numero: str | None
    lote_id: int | None
    lote_titulo: str | None
    tender_title: str
    tender_deadline: str | None
    #: Es un SDA que sigue vivo: se entra aunque ``tender_deadline`` no diga cuándo.
    admite_empresas: bool
    tender_organo: str | None
    tender_importe: float | None
    presupuesto_sin_iva: float | None
    responsible_user_id: int | None
    responsible_name: str | None
    status: str
    decision: str
    decision_reason: str | None
    offer_price_eur: Decimal | None
    outcome: str
    awarded_amount_eur: Decimal | None
    outcome_reason: str | None
    outcome_reason_code: str | None
    next_action: str | None
    next_action_due: str | None
    identified_at: str
    decision_at: str | None
    submitted_at: str | None
    closed_at: str | None
    created_at: str
    updated_at: str
    version: int
    comments_count: int


class LoteRow(TypedDict):
    """Un lote de :meth:`PursuitRepository.lote_by_id`."""

    id: int
    numero: str
    titulo: str | None


class AgendaPursuitRow(DatosProrroga):
    """Una fila de ``_AGENDA_SELECT``."""

    pursuit_id: int
    tender_deadline: str | None
    importe_eur: float | None
    importe_publicado: float | None
    organo: str | None
    ccaa: str | None
    tecnologia: str | None
    url: str | None
    responsible_user_id: int | None
    responsible_name: str | None
    status: str
    decision: str
    next_action: str | None
    next_action_due: str | None
    version: int
    tender_estado: str | None
    adjudicatarios: str | None
    #: Es un SDA que sigue vivo: sus adjudicatarios son los admitidos hasta ahora.
    admite_empresas: bool
    #: Se abrió con el contrato ya adjudicado y vivo (``_CONTRATO_ANTICIPADO_SQL``).
    #: ``contrato_fin`` es cuándo acaba ese contrato.
    anticipada: bool
    contrato_fin: str | None
    contrato_fin_origen: str | None


class HitosPursuitRow(AgendaPursuitRow):
    """Una fila de :meth:`PursuitRepository.hito_rows`."""

    organization_id: int
    lote_numero: str | None
    organization_name: str
    responsible_email: str | None
    #: Las tres fechas desde las que el pliego cuenta plazos. ``tipos_anuncio`` dice si
    #: la primera es la del anuncio de licitación; ``plazo_publicado`` es el que trae el
    #: anuncio, también cuando ya no obliga y ``tender_deadline`` no lo da.
    fecha_publicacion: str | None
    tipos_anuncio: str | None
    plazo_publicado: str | None
    fecha_adjudicacion: str | None


class PlazoLegalPursuitRow(HitosPursuitRow):
    """Una fila de :meth:`PursuitRepository.plazo_legal_rows`."""

    outcome_reason_code: str | None
    tipo_contrato: str | None
    valor_estimado: float | None
    nuts_code: str | None
    tramitacion: str | None
    sistema_contratacion: str | None
    prorroga_descripcion: str | None
    fondos_codigos: str | None
    fuente: str | None
    #: La primera fecha de adjudicación publicada que no es futura.
    adjudicada_el: str | None
    adjudicatarios_nif: list[str | None]
    #: Lo último que dijo la empresa sobre recurrir (``RECURSO_EVENT_TYPE``).
    recurso_json: str | None
    #: ``LEFT JOIN`` a ``contratos_cartera``: solo en las ganadas.
    cartera_inicio: str | None
    cartera_fin: str | None
    cartera_fin_origen: str | None
    prorrogas_aplicadas: int | None


class _PursuitEventRaw(TypedDict):
    id: int
    pursuit_id: int
    event_type: str
    actor_user_id: int | None
    payload_json: str
    created_at: str


class PursuitEventRow(TypedDict):
    """Un evento del ledger con su ``payload_json`` ya decodificado."""

    id: int
    pursuit_id: int
    event_type: str
    actor_user_id: int | None
    created_at: str
    payload: object


class MetricRow(TypedDict):
    adjudicatarios: str | None
    """Una fila de :meth:`PursuitRepository.metric_rows`."""

    status: str
    outcome: str
    awarded_amount_eur: Decimal | None
    outcome_reason_code: str | None
    identified_at: str
    decision_at: str | None
    submitted_at: str | None
    closed_at: str | None
    banda_al_abrir: str | None
    tender_importe: float | None
    offer_price_eur: Decimal | None
    tender_deadline: str | None
    tender_organo: str | None
    tender_organo_id: int | None
    tender_organo_canonico: str | None
    tender_tecnologia: str | None
    tender_procedimiento: str | None
    pursuit_id: int
    licitacion_id: str
    titulo: str
    #: Entró desde una hoja de ofertas pasadas (CU-59): no consta por qué etapas pasó.
    importada: bool


class ClosedScoredRow(TypedDict):
    """Una fila de :meth:`PursuitRepository.closed_scored_rows`."""

    id: int
    outcome: str
    desglose_al_abrir: str
    banda_al_abrir: str | None
    closed_at: str | None


class OpenWithAwardRow(TypedDict):
    """Una fila de :meth:`PursuitRepository.open_with_award_rows`."""

    pursuit_id: int
    organization_id: int
    licitacion_id: str
    responsible_user_id: int | None
    responsible_email: str | None
    titulo: str
    tender_estado: str | None
    adjudicatarios: str | None
    importe_total: float | None


class DeadlineRow(TypedDict):
    """Una fila de :meth:`PursuitRepository.deadline_rows`."""

    pursuit_id: int
    organization_id: int
    licitacion_id: str
    lote_numero: str | None
    responsible_user_id: int
    responsible_email: str | None
    next_action: str | None
    next_action_due: str | None
    titulo: str
    fecha_limite: str | None
    fecha_publicacion: str | None


class CalendarRow(TypedDict):
    """Una fila de :meth:`PursuitRepository.calendar_rows`."""

    pursuit_id: int
    licitacion_id: str
    next_action: str | None
    next_action_due: str | None
    organization_name: str
    lote_numero: str | None
    titulo: str
    fecha_limite: str | None
    fecha_fin: str | None
    url: str | None


class OfertaPresentadaRow(TypedDict):
    """Una fila de :meth:`PursuitRepository.ofertas_presentadas`."""

    id: int
    licitacion_id: str
    offer_price_eur: Decimal
    cpv: str | None
    organo_contratacion: str | None
    presupuesto: float


class ExportPursuitRow(TypedDict):
    """Una fila de :meth:`PursuitRepository.export_rows`."""

    id: int
    licitacion_id: str
    tender_title: str
    organo_contratacion: str | None
    cpv: str | None
    tender_deadline: str | None
    responsable: str | None
    status: str
    decision: str
    decision_reason: str | None
    offer_price_eur: Decimal | None
    outcome: str
    awarded_amount_eur: Decimal | None
    outcome_reason: str | None
    next_action: str | None
    next_action_due: str | None
    identified_at: str
    decision_at: str | None
    submitted_at: str | None
    closed_at: str | None
    updated_at: str
    tender_importe: float | None
    tender_url: str | None
    organizacion_id: int
    exportado_en: str


class KitEventRow(TypedDict):
    """Una fila de :meth:`PursuitRepository.kit_events`."""

    actor_user_id: int | None
    payload_json: str
    created_at: str


class FilaActaEventRow(TypedDict):
    """Una fila de :meth:`PursuitRepository.fila_acta_events`."""

    actor_user_id: int | None
    payload_json: str
    created_at: str


class ObligacionEventRow(TypedDict):
    """Una fila de :meth:`PursuitRepository.obligacion_events`, con quién la escribió."""

    id: int
    actor_name: str | None
    payload_json: str
    created_at: str


class PreguntaEventRow(TypedDict):
    """Una fila de :meth:`PursuitRepository.pregunta_events`."""

    actor_user_id: int | None
    payload_json: str
    created_at: str


class CruceCompetidorRow(TypedDict):
    """Una fila de :meth:`PursuitRepository.cruces_con_competidor`.

    Las columnas de ``adjudicaciones`` van por ``LEFT JOIN``: nullable todas.
    """

    licitacion_id: str
    titulo: str
    organo_contratacion: str | None
    #: El del lote perseguido, o el del expediente. Para mostrar.
    importe: float | None
    #: Bases sin IVA de las dos bajas: la de lo que ofertamos y la de lo que se
    #: adjudicó. ``None`` si no consta la que toca.
    presupuesto: float | None
    presupuesto_adjudicado: float | None
    offer_price_eur: Decimal | None
    outcome: str
    importe_adjudicado: float | None
    fecha_adjudicacion: str | None
    adjudicatario_nif: str | None
    adjudicatario_empresa_id: int | None
    adjudicatario_key: str | None


class LimiteLotesRow(TypedDict):
    abiertas: int
    max_oferta: int | None
    max_adjudicacion: int | None


class PursuitConcurrencyError(RuntimeError):
    """Lo leído ya no vale: cambió la versión, o la próxima acción sale de una tarea."""


class Relevo(TypedDict):
    """Lo que pasa de ``de_user_id`` a ``a_user_id`` en una oportunidad."""

    pursuit_id: int
    de_user_id: int
    a_user_id: int
    #: Pasa también la oportunidad, y no solo sus tareas.
    responsable: bool
    #: ``None``: todas las abiertas.
    tarea_ids: list[int] | None


class PursuitRepository:
    """Queries de pursuits siempre limitadas por ``organization_id``."""

    @classmethod
    def relevar(
        cls,
        conn: _PgConnAdapter,
        organization_id: int,
        relevos: Sequence[Relevo],
        *,
        actor_user_id: int,
    ) -> None:
        """Pasa oportunidades y tareas abiertas de una persona a otra, en ``conn``.

        Lo que ya no sea de ``de_user_id`` se queda como está: alguien lo
        reasignó entre que se eligió el relevo y se guardó.
        """
        now = now_utc_iso()
        for relevo in relevos:
            de, a, pursuit_id = relevo["de_user_id"], relevo["a_user_id"], relevo["pursuit_id"]
            conn.execute(
                "UPDATE pursuit_tasks SET responsable_user_id = %s, updated_at = %s "
                "WHERE organization_id = %s AND pursuit_id = %s AND responsable_user_id = %s "
                "AND estado IN ('pendiente', 'en_curso') AND deleted_at IS NULL "
                "AND (%s::bigint[] IS NULL OR id = ANY(%s::bigint[]))",
                (a, now, organization_id, pursuit_id, de, relevo["tarea_ids"], relevo["tarea_ids"]),
            )
            if not relevo["responsable"]:
                continue
            fila = conn.execute(
                "UPDATE pursuits SET responsible_user_id = %s, updated_by_user_id = %s, "
                "updated_at = %s, version = version + 1 "
                "WHERE organization_id = %s AND id = %s AND responsible_user_id = %s "
                "RETURNING version",
                (a, actor_user_id, now, organization_id, pursuit_id, de),
            ).fetchone()
            if fila is None:
                continue
            cls._append_event(
                conn,
                pursuit_id=pursuit_id,
                organization_id=organization_id,
                event_type="pursuit.updated",
                actor_user_id=actor_user_id,
                payload={
                    "changes": {"responsible_user_id": {"from": de, "to": a}},
                    "from_version": int(fila[0]) - 1,
                    "to_version": int(fila[0]),
                },
                idempotency_key=None,
                created_at=now,
            )
            actual = cls._get_scoped(conn, organization_id, pursuit_id=pursuit_id)
            if actual is not None:
                cls._emitir_asignacion(conn, actual, actor_user_id=actor_user_id)

    def licitacion_exists(self, licitacion_id: str) -> bool:
        with connect_read() as conn:
            return (
                conn.execute(
                    "SELECT 1 FROM licitaciones WHERE id_externo = %s",
                    (licitacion_id,),
                ).fetchone()
                is not None
            )

    def limite_de_lotes_superado(
        self, organization_id: int, licitacion_id: str
    ) -> LimiteLotesRow | None:
        """Los lotes abiertos del expediente, si son más de los que deja el anuncio.

        ``LEAST`` se salta los ``NULL``: sin ningún límite publicado no sale fila.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT count(*) AS abiertas, l.max_lotes_oferta AS max_oferta, "
                "l.max_lotes_adjudicacion AS max_adjudicacion "
                "FROM pursuits p JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                "WHERE p.organization_id = %s AND p.licitacion_id = %s "
                "AND p.lote_numero IS NOT NULL AND p.status NOT IN "
                + _ESTADOS_TERMINALES_SQL
                + " GROUP BY l.max_lotes_oferta, l.max_lotes_adjudicacion "
                "HAVING count(*) > LEAST(l.max_lotes_oferta, l.max_lotes_adjudicacion)",
                (organization_id, licitacion_id),
            )
            return next(iter(typed_rows(LimiteLotesRow, rows_to_dicts(cur))), None)

    def abierta(self, organization_id: int, licitacion_id: str, lote_numero: str | None) -> bool:
        """Si la organización ya tiene oportunidad de ese expediente y lote."""
        with connect_read() as conn:
            return (
                conn.execute(
                    "SELECT 1 FROM pursuits WHERE organization_id = %s AND licitacion_id = %s "
                    "AND lote_numero IS NOT DISTINCT FROM %s",
                    (organization_id, licitacion_id, lote_numero),
                ).fetchone()
                is not None
            )

    def lote_by_id(self, licitacion_id: str, lote_id: int) -> LoteRow | None:
        """El lote ``lote_id`` **si pertenece** a ``licitacion_id``, o ``None``.

        La comprobación de pertenencia va en el mismo WHERE a propósito: el
        cliente manda el id que tiene en pantalla y sin este filtro se podría
        abrir una oportunidad del expediente A apuntando a un lote del B.
        Devuelve ``numero``, que es lo que se persiste (los ids de ``lotes`` se
        renumeran en cada re-ingesta; ver ``v110``).
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT id, numero, titulo FROM lotes WHERE id = %s AND licitacion_id = %s",
                (lote_id, licitacion_id),
            )
            rows = typed_rows(LoteRow, rows_to_dicts(cur))
        return rows[0] if rows else None

    def create(
        self,
        *,
        organization_id: int,
        licitacion_id: str,
        responsible_user_id: int | None,
        actor_user_id: int,
        idempotency_key: str | None = None,
        score_al_abrir: int | None = None,
        banda_al_abrir: str | None = None,
        lote_numero: str | None = None,
        desglose_al_abrir: str | None = None,
    ) -> tuple[PursuitRow, bool]:
        """Crea idempotentemente y registra exactamente un evento inicial.

        La unidad es ``(organización, expediente, lote)``: dos lotes distintos
        del mismo expediente son dos oportunidades, y ``lote_numero`` ``NULL``
        es «el expediente completo». Cada caso tiene su índice único parcial
        (``v110``), así que el ``ON CONFLICT`` lleva el mismo predicado que el
        índice sobre el que resuelve — sin él, Postgres no puede inferir el
        árbitro y el INSERT falla.

        ``score_al_abrir``/``banda_al_abrir``/``desglose_al_abrir`` sellan la
        puntuación que motivó la decisión (revisiones ``v93`` y ``v110``). Sólo
        se escriben en el INSERT: si el pursuit ya existía, se conservan los de
        la primera vez, que es cuando alguien decidió de verdad — reescribirlos
        en el camino idempotente falsearía la medida con el score de un momento
        en que nadie decidió nada.
        """
        now = now_utc_iso()
        conflicto = (
            "(organization_id, licitacion_id) WHERE lote_numero IS NULL"
            if lote_numero is None
            else "(organization_id, licitacion_id, lote_numero) WHERE lote_numero IS NOT NULL"
        )
        with connect() as conn:
            existing = self._get_scoped(
                conn,
                organization_id,
                licitacion_id=licitacion_id,
                lote_numero=lote_numero,
            )
            if existing is not None:
                return existing, False

            inserted = conn.execute(
                # `conflicto` lo compone este mismo método a partir de dos
                # literales; ningún valor de usuario entra en el SQL.
                "INSERT INTO pursuits "
                "(organization_id, licitacion_id, lote_numero, responsible_user_id, "
                " identified_at, created_by_user_id, updated_by_user_id, "
                " created_at, updated_at, score_al_abrir, banda_al_abrir, "
                " desglose_al_abrir) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                f"ON CONFLICT {conflicto} DO NOTHING RETURNING id",
                (
                    organization_id,
                    licitacion_id,
                    lote_numero,
                    responsible_user_id,
                    now,
                    actor_user_id,
                    actor_user_id,
                    now,
                    now,
                    score_al_abrir,
                    banda_al_abrir,
                    desglose_al_abrir,
                ),
            ).fetchone()
            was_created = inserted is not None

            pursuit = self._get_scoped(
                conn,
                organization_id,
                licitacion_id=licitacion_id,
                lote_numero=lote_numero,
            )
            if pursuit is None:
                raise RuntimeError("No se pudo crear la oportunidad.")
            if was_created:
                self._append_event(
                    conn,
                    pursuit_id=int(pursuit["id"]),
                    organization_id=organization_id,
                    event_type="pursuit.created",
                    actor_user_id=actor_user_id,
                    payload={
                        "licitacion_id": licitacion_id,
                        "lote_numero": lote_numero,
                        "responsible_user_id": responsible_user_id,
                        "status": "identified",
                    },
                    idempotency_key=idempotency_key,
                    created_at=now,
                )
                # Outbox (ADR-027): en la transacción del INSERT y solo si
                # insertó, así que el reintento idempotente no publica otro.
                append_domain_event(
                    "pursuit.created",
                    int(pursuit["id"]),
                    "pursuit",
                    payload_creacion_pursuit(pursuit),
                    organization_id=organization_id,
                    actor_id=actor_user_id,
                    conn=conn,
                )
                self._emitir_asignacion(conn, pursuit, actor_user_id=actor_user_id)
            return pursuit, was_created

    def get(self, organization_id: int, pursuit_id: int) -> PursuitRow | None:
        with connect_read() as conn:
            return self._get_scoped(conn, organization_id, pursuit_id=pursuit_id)

    def list_scoped(
        self,
        organization_id: int,
        *,
        status: str | None = None,
        responsible_user_id: int | None = None,
        q: str | None = None,
        etiqueta_id: int | None = None,
        plazo_desde: str | None = None,
        plazo_hasta: str | None = None,
        excluir_estados: Sequence[str] = (),
        sin_responsable: bool = False,
        sin_proxima_accion: bool = False,
        accion_vencida_antes_de: str | None = None,
        sin_importe: bool = False,
        licitacion_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[PursuitRow], int]:
        """Página de oportunidades de la organización y el total del conjunto filtrado.

        - ``licitacion_id``: igualdad exacta, para saber desde la ficha si el
          expediente ya tiene oportunidad (``q`` casaría también con prefijos).
        - ``q``: subcadena plegada (sin tildes ni mayúsculas) del título del
          expediente, su referencia o el nombre del responsable. Se escapa: `%`
          y `_` son texto.
        - ``etiqueta_id``: ``EXISTS`` sobre ``etiquetas_aplicadas`` con la
          organización **de la oportunidad** en el predicado, de modo que una
          etiqueta ajena no casa con nada de aquí.
        - ``plazo_desde`` (inclusive) / ``plazo_hasta`` (exclusivo): fechas
          ``YYYY-MM-DD`` contra el plazo efectivo. El guard ISO deja fuera los
          expedientes sin plazo publicado en cuanto se pide cualquiera de las
          dos cotas. Qué estados cuentan lo decide el servicio con
          ``excluir_estados``: aquí no hay regla de negocio.
        - ``accion_vencida_antes_de`` (exclusivo): fecha ``YYYY-MM-DD`` contra
          ``p.next_action_due``.
        - ``sin_importe``: sin precio ofertado ni base sin IVA acreditada. Una sin
          presentar con el plazo pasado no cuenta, como en el valor ponderado
          (``services.pursuits_metricas._valor_ponderado``).

        El conteo lleva los mismos ``JOIN`` que la página porque los filtros de
        texto y plazo miran el expediente y el responsable; con el ``COUNT`` de
        antes, sobre ``pursuits`` a secas, el total no habría podido filtrarse.
        """
        clauses = ["p.organization_id = %s"]
        params: list[object] = [organization_id]
        if status is not None:
            clauses.append("p.status = %s")
            params.append(status)
        if responsible_user_id is not None:
            clauses.append("p.responsible_user_id = %s")
            params.append(responsible_user_id)
        if licitacion_id is not None:
            clauses.append("p.licitacion_id = %s")
            params.append(licitacion_id)
        if q and q.strip():
            patron = f"%{escape_like(q.strip().translate(FOLD_TABLE).lower())}%"
            clauses.append(
                f"({fold_expr('l.titulo')} LIKE %s OR {fold_expr('p.licitacion_id')} LIKE %s "
                f"OR {fold_expr('u.display_name')} LIKE %s)"
            )
            params.extend([patron, patron, patron])
        if etiqueta_id is not None:
            clauses.append(
                "EXISTS (SELECT 1 FROM etiquetas_aplicadas ea "
                "WHERE ea.organization_id = p.organization_id AND ea.etiqueta_id = %s "
                "AND ea.objeto_tipo = 'oportunidad' AND ea.objeto_id = p.id::text)"
            )
            params.append(etiqueta_id)
        if plazo_desde is not None or plazo_hasta is not None:
            clauses.append(iso_guard("plazo.limite"))
            pasado = f"COALESCE(({_INSTANTE_PLAZO_SQL}) <= CURRENT_TIMESTAMP, FALSE)"
            if plazo_desde is not None:
                clauses.append(f"{_DIA_PLAZO_SQL} >= %s AND NOT {pasado}")
                params.append(plazo_desde)
            if plazo_hasta is not None:
                # Solo la ventana «vencido» no lleva inicio.
                extra = f" OR {pasado}" if plazo_desde is None else ""
                clauses.append(f"({_DIA_PLAZO_SQL} < %s{extra})")
                params.append(plazo_hasta)
        if sin_responsable:
            clauses.append("p.responsible_user_id IS NULL")
        if sin_proxima_accion:
            clauses.append("BTRIM(COALESCE(p.next_action, '')) = ''")
        if accion_vencida_antes_de is not None:
            clauses.append(iso_guard("p.next_action_due"))
            clauses.append("p.next_action_due < %s")
            params.append(accion_vencida_antes_de)
        if sin_importe:
            clauses.append(
                f"p.offer_price_eur IS NULL AND ({_PRESUPUESTO_DEL_PURSUIT_SQL}) IS NULL "
                f"AND (p.status = 'submitted' OR COALESCE({plazo_vivo_sql('plazo.limite')}, TRUE))"
            )
        if excluir_estados:
            clauses.append("p.status NOT IN (" + ", ".join(["%s"] * len(excluir_estados)) + ")")
            params.extend(excluir_estados)
        where = " AND ".join(clauses)
        with connect_read() as conn:
            total_row = conn.execute(
                "SELECT COUNT(*) FROM pursuits p "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                f"{_LOTE_DEL_PURSUIT_JOIN}"
                "LEFT JOIN users u ON u.id = p.responsible_user_id "
                "WHERE " + where,
                tuple(params),
            ).fetchone()
            cur = conn.execute(
                _PURSUIT_SELECT
                + " WHERE "
                + where
                + " ORDER BY p.updated_at DESC, p.id DESC LIMIT %s OFFSET %s",
                tuple([*params, limit, offset]),
            )
            items = typed_rows(PursuitRow, rows_to_dicts(cur))
        return items, int(total_row[0] if total_row else 0)

    def agenda_rows(
        self,
        organization_id: int,
        *,
        responsible_user_id: int | None = None,
        tecnologias: Sequence[str] | None = None,
        ccaas: Sequence[str] | None = None,
        limit: int = 500,
    ) -> tuple[list[AgendaPursuitRow], bool]:
        """Pursuits abiertos de la organización con su licitación, para la agenda.

        Devuelve ``(filas, truncado)``: se pide ``limit + 1`` y se recorta, para
        que el servicio pueda declarar el truncamiento en vez de presentar KPIs
        silenciosamente bajos (ADR-014).

        ``tecnologias`` y ``ccaas`` son listas con OR dentro de cada dimensión
        (la barra de ámbito manda varias). La tecnología se busca en el CSV de
        la fila y no por igualdad, como el listado y los agregados: la
        igualdad dejaba fuera los expedientes multi-tecnología.
        """
        clauses = [
            "p.organization_id = %s",
            "p.status NOT IN " + _ESTADOS_TERMINALES_SQL,
        ]
        params: list[object] = [organization_id]
        if responsible_user_id is not None:
            clauses.append("p.responsible_user_id = %s")
            params.append(responsible_user_id)
        clausula, valores = ambito_agenda_sql("l", tecnologias=tecnologias, ccaas=ccaas)
        clauses.extend(clausula)
        params.extend(valores)
        with connect_read() as conn:
            cur = conn.execute(
                _AGENDA_SELECT + " WHERE " + " AND ".join(clauses) + " ORDER BY p.id LIMIT %s",
                tuple([*params, limit + 1]),
            )
            rows = typed_rows(AgendaPursuitRow, rows_to_dicts(cur))
        return rows[:limit], len(rows) > limit

    def hito_rows(
        self,
        *,
        ganadas_desde: str,
        organization_id: int | None = None,
        miembro_user_id: int | None = None,
        responsible_user_id: int | None = None,
        tecnologias: Sequence[str] | None = None,
        ccaas: Sequence[str] | None = None,
        despues_de: int = 0,
        limit: int = 1000,
    ) -> tuple[list[HitosPursuitRow], bool]:
        """Una página de oportunidades cuyo pliego puede fijar todavía algún plazo.

        Por ``id`` ascendente a partir de ``despues_de``, y si quedan más: quien
        llama las recorre todas, porque la que faltara dejaría de avisar sin que
        nadie lo supiera.

        Las abiertas y, a diferencia de la agenda, las **ganadas** cerradas
        desde ``ganadas_desde``: la garantía definitiva y la formalización se
        piden justo entonces.

        Con ``organization_id``, las de esa organización; con
        ``miembro_user_id``, las de todas en las que es miembro activo (el
        calendario); sin ninguno, todas (el despachador de recordatorios).
        """
        clauses = [
            "p.id > %s",
            "(p.status NOT IN " + _ESTADOS_TERMINALES_SQL + " "
            " OR (p.status = 'won' AND LEFT(p.closed_at, 10) >= %s))",
        ]
        params: list[object] = [despues_de, ganadas_desde]
        clausula, valores = _ambito_de_hitos_sql(
            organization_id, miembro_user_id, responsible_user_id, tecnologias, ccaas
        )
        clauses.extend(clausula)
        params.extend(valores)
        with connect_read() as conn:
            cur = conn.execute(
                _HITO_COLUMNAS
                + _HITO_FROM
                # Solo las que tienen algún pliego leído, propio o del
                # expediente del que son republicación: las páginas no se gastan
                # en oportunidades sin plazos que enseñar. Dos EXISTS y no un OR dentro
                # de uno: con el OR, Postgres recorría todas las fichas por oportunidad.
                + "WHERE (EXISTS (SELECT 1 FROM tender_fact_sheets tf "
                "    WHERE tf.licitacion_id = p.licitacion_id) "
                "  OR EXISTS (SELECT 1 FROM licitaciones_duplicados d "
                "    JOIN tender_fact_sheets tf ON tf.licitacion_id = d.canonical_id "
                "    WHERE d.licitacion_id = p.licitacion_id AND d.status = 'confirmed')) "
                "AND " + " AND ".join(clauses) + " ORDER BY p.id LIMIT %s",
                tuple([*params, limit + 1]),
            )
            rows = typed_rows(HitosPursuitRow, rows_to_dicts(cur))
        return rows[:limit], len(rows) > limit

    def plazo_legal_rows(
        self,
        *,
        hoy: str,
        perdidas_desde: str,
        organization_id: int | None = None,
        miembro_user_id: int | None = None,
        responsible_user_id: int | None = None,
        tecnologias: Sequence[str] | None = None,
        ccaas: Sequence[str] | None = None,
        despues_de: int = 0,
        limit: int = 1000,
    ) -> tuple[list[PlazoLegalPursuitRow], bool]:
        """Una página de oportunidades a las que puede correrles un plazo de la ley.

        Las perdidas cerradas desde ``perdidas_desde`` y las presentadas con
        adjudicación publicada (recurso), y las ganadas cuyo contrato no ha
        acabado a ``hoy`` (preaviso de la prórroga). Mismo ámbito y misma
        paginación que :meth:`hito_rows`.
        """
        clausula, valores = _ambito_de_hitos_sql(
            organization_id, miembro_user_id, responsible_user_id, tecnologias, ccaas
        )
        fecha = "LEFT(a.fecha_adjudicacion, 10)"
        de_adjudicaciones = f"FROM adjudicaciones a WHERE {_ADJUDICACION_DEL_PURSUIT_SQL} "
        with connect_read() as conn:
            cur = conn.execute(
                _HITO_COLUMNAS
                + ", p.outcome_reason_code, l.tipo_contrato, l.valor_estimado, l.nuts_code, l.tramitacion, "
                "l.sistema_contratacion, l.prorroga_descripcion, l.fondos_codigos, l.fuente, "
                # La primera que no es futura: con varias adjudicaciones, contar desde la
                # última daría una fecha posterior al fin del plazo de la primera.
                f"(SELECT MIN({fecha}) {de_adjudicaciones} "
                f"   AND {iso_guard('a.fecha_adjudicacion')} AND {fecha} <= %s) AS adjudicada_el, "
                f"ARRAY(SELECT a.nif {de_adjudicaciones}) AS adjudicatarios_nif, "
                "(SELECT e.payload_json FROM pursuit_events e "
                "  WHERE e.organization_id = p.organization_id AND e.pursuit_id = p.id "
                "    AND e.event_type = %s ORDER BY e.id DESC LIMIT 1) AS recurso_json, "
                "cc.fecha_inicio AS cartera_inicio, cc.fecha_fin_efectiva AS cartera_fin, "
                "cc.fecha_fin_origen AS cartera_fin_origen, cc.prorrogas_aplicadas "
                + _HITO_FROM
                + "LEFT JOIN contratos_cartera cc ON cc.pursuit_id = p.id "
                "WHERE p.id > %s AND ("
                "  (p.status = 'lost' AND LEFT(p.closed_at, 10) >= %s) "
                "  OR (p.status = 'submitted' AND EXISTS (SELECT 1 " + de_adjudicaciones + ")) "
                "  OR (p.status = 'won' AND LEFT(cc.fecha_fin_efectiva, 10) >= %s)) "
                + "".join(f"AND {c} " for c in clausula)
                + "ORDER BY p.id LIMIT %s",
                (
                    hoy,
                    self.RECURSO_EVENT_TYPE,
                    despues_de,
                    perdidas_desde,
                    hoy,
                    *valores,
                    limit + 1,
                ),
            )
            rows = typed_rows(PlazoLegalPursuitRow, rows_to_dicts(cur))
        return rows[:limit], len(rows) > limit

    def licitacion_ids(self, organization_id: int) -> set[str]:
        """Licitaciones con pursuit (en cualquier estado) en la organización.

        Un pursuit cerrado también cuenta como triado: la señal no debe
        reaparecer en la agenda por haberse perdido o retirado la oportunidad.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT licitacion_id FROM pursuits WHERE organization_id = %s",
                (organization_id,),
            )
            return {str(row[0]) for row in cur.fetchall()}

    def recuento_por_estado(self, organization_ids: Sequence[int]) -> dict[str, int]:
        """Cuántas oportunidades hay en cada estado, sumando esas organizaciones."""
        with connect_read() as conn:
            filas = conn.execute(
                "SELECT status, COUNT(*) FROM pursuits "
                "WHERE organization_id = ANY(%s) GROUP BY status",
                (list(organization_ids),),
            ).fetchall()
        return {str(estado): int(n) for estado, n in filas}

    def estados_del_expediente(
        self, licitacion_id: str, organization_ids: Sequence[int]
    ) -> list[str]:
        """Estado de cada oportunidad de esas organizaciones sobre ese expediente."""
        with connect_read() as conn:
            filas = conn.execute(
                "SELECT status FROM pursuits "
                "WHERE licitacion_id = %s AND organization_id = ANY(%s) ORDER BY id",
                (licitacion_id, list(organization_ids)),
            ).fetchall()
        return [str(estado) for (estado,) in filas]

    def update(
        self,
        *,
        organization_id: int,
        pursuit_id: int,
        actor_user_id: int,
        changes: Mapping[str, object],
        expected_version: int,
        event_payload: Mapping[str, object],
        idempotency_key: str | None = None,
    ) -> PursuitRow | None:
        """Actualiza y añade el evento en la misma transacción."""
        invalid = set(changes) - _UPDATABLE_COLUMNS
        if invalid:
            raise ValueError(f"Columnas de pursuit no permitidas: {sorted(invalid)}")
        now = now_utc_iso()
        with connect() as conn:
            current = self._get_scoped(conn, organization_id, pursuit_id=pursuit_id)
            if current is None:
                return None
            if idempotency_key and self._event_key_exists(conn, pursuit_id, idempotency_key):
                return current
            if int(current["version"]) != expected_version:
                raise PursuitConcurrencyError("La oportunidad fue modificada por otra persona.")
            if not changes:
                return current

            assignments = [f"{column} = %s" for column in changes]
            values = list(changes.values())
            assignments.extend(
                ["updated_by_user_id = %s", "updated_at = %s", "version = version + 1"]
            )
            values.extend([actor_user_id, now, organization_id, pursuit_id, expected_version])
            sql = (
                "UPDATE pursuits SET "
                + ", ".join(assignments)
                + " WHERE organization_id = %s AND id = %s AND version = %s"
            )
            updated = conn.execute(sql + " RETURNING id", tuple(values)).fetchone()
            did_update = updated is not None
            if not did_update:
                raise PursuitConcurrencyError("La oportunidad fue modificada por otra persona.")
            # Tras el UPDATE, con la fila ya bloqueada: nadie crea una tarea en medio.
            # Lo escrito a mano se perdería al derivar en la siguiente escritura de una.
            if {"next_action", "next_action_due"} & changes.keys() and conn.execute(
                "SELECT 1 FROM pursuit_tasks WHERE organization_id = %s AND pursuit_id = %s "
                "AND estado IN ('pendiente', 'en_curso') AND deleted_at IS NULL LIMIT 1",
                (organization_id, pursuit_id),
            ).fetchone():
                raise PursuitConcurrencyError(
                    "La próxima acción sale de las tareas abiertas: cámbiala en la tarea."
                )
            self._append_event(
                conn,
                pursuit_id=pursuit_id,
                organization_id=organization_id,
                event_type="pursuit.updated",
                actor_user_id=actor_user_id,
                payload=event_payload,
                idempotency_key=idempotency_key,
                created_at=now,
            )
            # `pursuit_events` es el historial de la ficha; el outbox es lo que
            # sale (webhooks). Mismo commit: si el UPDATE se revierte, no se publica.
            for tipo, payload in eventos_de_cambio_pursuit(current, changes):
                append_domain_event(
                    tipo,
                    pursuit_id,
                    "pursuit",
                    payload,
                    organization_id=organization_id,
                    actor_id=actor_user_id,
                    conn=conn,
                )
            resultado = self._get_scoped(conn, organization_id, pursuit_id=pursuit_id)
            if (
                resultado is not None
                and "responsible_user_id" in changes
                and changes["responsible_user_id"] is not None
                and current.get("responsible_user_id") != changes["responsible_user_id"]
            ):
                self._emitir_asignacion(conn, resultado, actor_user_id=actor_user_id)
            return resultado

    def list_events(self, organization_id: int, pursuit_id: int) -> list[PursuitEventRow]:
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT id, pursuit_id, event_type, actor_user_id, payload_json, created_at "
                "FROM pursuit_events WHERE organization_id = %s AND pursuit_id = %s "
                "ORDER BY id",
                (organization_id, pursuit_id),
            )
            filas = typed_rows(_PursuitEventRaw, rows_to_dicts(cur))
        events: list[PursuitEventRow] = []
        for fila in filas:
            payload: object
            try:
                payload = json.loads(str(fila["payload_json"]))
            except (TypeError, json.JSONDecodeError):
                payload = {}
            events.append(
                {
                    "id": fila["id"],
                    "pursuit_id": fila["pursuit_id"],
                    "event_type": fila["event_type"],
                    "actor_user_id": fila["actor_user_id"],
                    "created_at": fila["created_at"],
                    "payload": payload,
                }
            )
        return events

    def metric_rows(
        self,
        organization_id: int,
        *,
        period_from: str | None = None,
        period_to: str | None = None,
    ) -> list[MetricRow]:
        clauses = ["p.organization_id = %s"]
        params: list[object] = [organization_id]
        if period_from is not None:
            clauses.append("p.identified_at >= %s")
            params.append(period_from)
        if period_to is not None:
            clauses.append("p.identified_at < %s")
            params.append(period_to)
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT p.status, p.outcome, p.awarded_amount_eur, p.outcome_reason_code, "
                "p.identified_at, p.decision_at, p.submitted_at, "
                # ``banda_al_abrir`` y ``closed_at`` viajan aquí desde S3.2: la
                # calidad del Radar se calcula sobre exactamente las mismas
                # filas que el resto del embudo, para que las dos cifras de la
                # misma respuesta no puedan hablar de universos distintos.
                "p.closed_at, p.banda_al_abrir, "
                # F4.1: el importe y el plazo de la licitación son lo que
                # convierte el conteo del embudo en euros y en trimestres.
                # Vienen en la misma consulta porque el valor ponderado se
                # calcula sobre exactamente estas filas.
                + _PRESUPUESTO_DEL_PURSUIT_SQL
                + " AS tender_importe, p.offer_price_eur, plazo.limite AS tender_deadline, "
                # F4.2: los cortes del cuadro de mando (tasa de éxito por
                # tecnología, órgano, procedimiento y tramo de importe) salen
                # de esta misma consulta. El órgano viaja con su id del maestro:
                # la fuente escribe el mismo de varias formas.
                "l.organo_contratacion AS tender_organo, "
                "l.organo_id AS tender_organo_id, "
                "o.nombre_canonico AS tender_organo_canonico, "
                "l.tecnologia AS tender_tecnologia, "
                "l.procedimiento AS tender_procedimiento, "
                f"CASE WHEN p.outcome IN ('lost','won') AND NOT {admite_empresas_sql()} THEN "
                "(SELECT string_agg(DISTINCT a.nombre, ', ' ORDER BY a.nombre) FROM adjudicaciones a "
                "WHERE " + _ADJUDICACION_DEL_PURSUIT_SQL + ") END AS adjudicatarios, "
                # Y lo que Dirección enlaza: las presentadas sin resultado y
                # las pérdidas sin motivo se listan para registrarlas, así
                # que viajan con su id y su título (el del lote, como en la
                # agenda, para que dos lotes no se lean como el mismo).
                "p.id AS pursuit_id, p.licitacion_id, "
                "CASE WHEN p.lote_numero IS NULL THEN l.titulo "
                "     ELSE COALESCE(l.titulo, p.licitacion_id) || ' · Lote ' || p.lote_numero "
                "END AS titulo, "
                "EXISTS (SELECT 1 FROM pursuit_events i WHERE i.pursuit_id = p.id "
                "        AND i.event_type = 'pursuit.imported') AS importada "
                "FROM pursuits p "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                + _LOTE_DEL_PURSUIT_JOIN
                + "LEFT JOIN organos o ON o.organo_id = l.organo_id "
                + "WHERE "
                + " AND ".join(clauses),
                tuple(params),
            )
            return typed_rows(MetricRow, rows_to_dicts(cur))

    def etapas_de_retirada(self, organization_id: int) -> dict[int, str]:
        """Etapa desde la que se retiró cada oportunidad retirada, según el ledger.

        La más reciente si hubiera varias. Las retiradas sin ese evento no
        salen: quien llama decide qué hacer con lo que no se sabe.
        """
        with connect_read() as conn:
            filas = conn.execute(
                "SELECT DISTINCT ON (e.pursuit_id) e.pursuit_id, "
                "       e.payload_json::jsonb #>> '{changes,status,from}' "
                "FROM pursuit_events e "
                "JOIN pursuits p ON p.id = e.pursuit_id AND p.organization_id = e.organization_id "
                "WHERE e.organization_id = %s AND p.status = 'withdrawn' "
                "  AND e.event_type = 'pursuit.updated' "
                "  AND e.payload_json::jsonb #>> '{changes,status,to}' = 'withdrawn' "
                "ORDER BY e.pursuit_id, e.id DESC",
                (organization_id,),
            ).fetchall()
        return {int(fila[0]): str(fila[1]) for fila in filas if fila[1]}

    def registro_de_cierres(self, organization_id: int) -> dict[int, str]:
        """Cuándo se **registró** el cierre de cada oportunidad, según el ledger.

        No es ``closed_at``, que es cuándo pasó y una persona puede fechar en el
        pasado. Los cierres anteriores al ledger no salen.
        """
        with connect_read() as conn:
            filas = conn.execute(
                "SELECT DISTINCT ON (e.pursuit_id) e.pursuit_id, e.created_at "
                "FROM pursuit_events e "
                "WHERE e.organization_id = %s AND e.event_type = 'pursuit.updated' "
                "  AND e.payload_json::jsonb #>> '{changes,status,to}' "
                "      IN ('won', 'lost', 'withdrawn') "
                "ORDER BY e.pursuit_id, e.id DESC",
                (organization_id,),
            ).fetchall()
        return {int(fila[0]): str(fila[1]) for fila in filas}

    def closed_scored_rows(
        self,
        organization_id: int,
        *,
        limit: int = 2000,
    ) -> list[ClosedScoredRow]:
        """Oportunidades cerradas con desenlace y desglose sellado (S3.3).

        Sólo ``won``/``lost``: una retirada no llegó a competir (cuenta, según su
        causa, en ``opened_scored_breakdowns``) y una desierta o anulada no la
        ganó nadie.
        Sólo con ``desglose_al_abrir`` informado — las abiertas antes de la
        revisión ``v110`` tienen NULL y no se pueden reconstruir, así que el
        servicio declara sobre cuántas habla en vez de rellenarlas.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT id, outcome, desglose_al_abrir, banda_al_abrir, closed_at "
                "FROM pursuits "
                "WHERE organization_id = %s AND outcome IN ('won', 'lost') "
                "AND COALESCE(outcome_reason_code, '') <> 'desierto_o_anulado' "
                "AND desglose_al_abrir IS NOT NULL "
                "ORDER BY closed_at DESC NULLS LAST, id DESC LIMIT %s",
                (organization_id, max(1, min(int(limit), 20000))),
            )
            return typed_rows(ClosedScoredRow, rows_to_dicts(cur))

    def opened_scored_breakdowns(
        self, organization_id: int, *, causas_retirada: Sequence[str], limit: int = 2000
    ) -> list[tuple[str, bool]]:
        """Desgloses (JSON) de las oportunidades abiertas con desglose sellado.

        Todas, cerradas o no: la propuesta de pesos por triaje mide qué decidió
        abrir el equipo, no cómo acabó. El segundo valor dice si se retiró por
        una de ``causas_retirada``. Las más recientes primero, para que el tope
        se quede con el triaje de ahora.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT desglose_al_abrir, "
                "status = 'withdrawn' AND outcome_reason_code = ANY(%s) "
                "FROM pursuits "
                "WHERE organization_id = %s AND desglose_al_abrir IS NOT NULL "
                "ORDER BY created_at DESC, id DESC LIMIT %s",
                (list(causas_retirada), organization_id, max(1, min(int(limit), 20000))),
            )
            return [(str(row[0]), bool(row[1])) for row in cur.fetchall()]

    def export_personal_data(self, user_id: int) -> dict[str, list[dict[str, Any]]]:
        """Exporta solo filas vinculadas personalmente al usuario.

        De las organizaciones en las que **ya no es miembro activo** (salió, o
        lo echaron) salen solo los campos que lo identifican en la fila —ids,
        autoría y fechas—, no el estado corporativo actual: precios ofertados,
        motivos de decisión, importes adjudicados o el payload de los eventos.
        El derecho de acceso alcanza lo que el sistema guarda *sobre la
        persona*; esa información es de la organización y un ex-miembro no
        tiene por qué seguir descargándola.

        Cada resultado se materializa antes de lanzar la siguiente query: la
        conexión expone un único cursor y ``execute`` lo reemplaza, así que dos
        cursores "vivos" a la vez apuntan al mismo resultado (el último).
        """
        with connect_read() as conn:
            activas = {
                int(fila[0])
                for fila in conn.execute(
                    "SELECT organization_id FROM organization_memberships "
                    "WHERE user_id = %s AND status = 'active'",
                    (user_id,),
                ).fetchall()
            }
            pursuits = rows_to_dicts(
                conn.execute(
                    "SELECT * FROM pursuits WHERE responsible_user_id = %s "  # SELECT *: export RGPD: la fila entera es el contrato
                    "OR created_by_user_id = %s OR updated_by_user_id = %s "
                    "ORDER BY id LIMIT 5000",
                    (user_id, user_id, user_id),
                )
            )
            events = rows_to_dicts(
                conn.execute(
                    "SELECT id, pursuit_id, organization_id, event_type, actor_user_id, "
                    "payload_json, idempotency_key, created_at "
                    "FROM pursuit_events WHERE actor_user_id = %s ORDER BY id LIMIT 5000",
                    (user_id,),
                )
            )
        return {
            "pursuits": [
                fila
                if fila["organization_id"] in activas
                else {c: fila.get(c) for c in _CAMPOS_DE_VINCULO_PURSUIT}
                for fila in pursuits
            ],
            "pursuit_events": [
                fila
                if fila["organization_id"] in activas
                else {**fila, "payload_json": None, "idempotency_key": None}
                for fila in events
            ],
        }

    def anonymize_user_references(self, user_id: int) -> None:
        """Desvincula asignaciones mutables; el ledger permanece inalterado."""
        with connect() as conn:
            conn.execute(
                "UPDATE pursuits SET "
                "responsible_user_id = CASE WHEN responsible_user_id = %s THEN NULL "
                "ELSE responsible_user_id END, "
                "created_by_user_id = CASE WHEN created_by_user_id = %s THEN NULL "
                "ELSE created_by_user_id END, "
                "updated_by_user_id = CASE WHEN updated_by_user_id = %s THEN NULL "
                "ELSE updated_by_user_id END "
                "WHERE responsible_user_id = %s OR created_by_user_id = %s OR updated_by_user_id = %s",
                (user_id, user_id, user_id, user_id, user_id, user_id),
            )

    def es_anticipada(self, pursuit_id: int) -> bool:
        """Si la oportunidad se abrió con el contrato ya adjudicado, a la espera del siguiente."""
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT 1 FROM pursuits p "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                "WHERE p.id = %s AND EXISTS (SELECT 1 " + _CONTRATO_ANTICIPADO_SQL + ")",
                (pursuit_id,),
            )
            return cur.fetchone() is not None

    def plazo_publicado(self, organization_id: int, pursuit_id: int) -> str | None:
        """El plazo del anuncio, también cuando ya no obliga y ``tender_deadline`` no lo da."""
        with connect_read() as conn:
            fila = conn.execute(
                f"SELECT {PLAZO_EFECTIVO_SQL} FROM pursuits p "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                + _LOTE_DEL_PURSUIT_JOIN
                + "WHERE p.organization_id = %s AND p.id = %s",
                (organization_id, pursuit_id),
            ).fetchone()
        return fila[0] if fila else None

    def open_with_award_rows(self, *, limit: int = 500) -> list[OpenWithAwardRow]:
        """Pursuits abiertos con adjudicación publicada **y sin avisar todavía**.

        Es la materia prima del cierre asistido: la ingesta conoce quién se
        llevó el contrato antes de que nadie abra la ficha, y esta consulta es
        la que permite avisarlo. Trae al responsable con su email —si no lo
        tiene es una cuenta anonimizada y no se le avisa—; sin responsable, el
        servicio avisa a la organización.

        Lo ya avisado (su ``adjudicacion.detectada`` en ``domain_events``) se
        descarta aquí y no en el servicio: sigue abierto hasta que alguien lo
        cierra, y filtrado después del ``LIMIT`` acababa llenándolo, de modo
        que las oportunidades de ``id`` mayor no se avisaban nunca. Así el tope
        es solo trabajo por pasada.

        Va por el pool de lectura, a diferencia de ``db.events.get_events``:
        los dos van a la misma base, sin réplica, y cada sentencia ve lo ya
        confirmado. Con una réplica con retraso, esta lectura tendría que pasar
        a ``connect``.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT p.id AS pursuit_id, p.organization_id, p.licitacion_id, "
                "p.responsible_user_id, ru.email AS responsible_email, "
                "l.titulo, l.estado AS tender_estado, "
                "(SELECT string_agg(DISTINCT a.nombre, ', ') FROM adjudicaciones a "
                " WHERE " + _ADJUDICACION_DEL_PURSUIT_SQL + ") AS adjudicatarios, "
                # ``DISTINCT`` por lote: una UTE repite el importe íntegro en la
                # fila de cada miembro.
                "(SELECT SUM(x.importe_adjudicado) FROM "
                "  (SELECT DISTINCT a.lote_id, a.importe_adjudicado FROM adjudicaciones a "
                "    WHERE " + _ADJUDICACION_DEL_PURSUIT_SQL + ") x) AS importe_total "
                "FROM pursuits p "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                "LEFT JOIN users ru ON ru.id = p.responsible_user_id "
                "WHERE p.status NOT IN " + _ESTADOS_TERMINALES_SQL + " "
                "AND EXISTS (SELECT 1 FROM adjudicaciones a "
                "            WHERE " + _ADJUDICACION_DEL_PURSUIT_SQL + ") "
                # Quien anticipa ya sabía que estaba adjudicado: el aviso le
                # pediría cerrar lo que acaba de abrir.
                "AND (p.status = 'submitted' "
                "     OR NOT EXISTS (SELECT 1 " + _CONTRATO_ANTICIPADO_SQL + ")) "
                # En un SDA vivo son las empresas que ya entraron, no el resultado de esta.
                # shortcut: tampoco se avisa de la admisión propia; cruzar aquí los NIF de
                # la organización si alguien lo pide.
                "AND NOT " + admite_empresas_sql() + " "
                "AND NOT EXISTS (SELECT 1 FROM domain_events e "
                "                WHERE e.aggregate_type = 'pursuit' "
                "                  AND e.aggregate_id = p.id::text "
                "                  AND e.event_type = 'adjudicacion.detectada') "
                # La importada de una hoja cuando ya estaba adjudicada: se dijo entonces.
                "AND NOT EXISTS (SELECT 1 FROM pursuit_events i "
                "                WHERE i.pursuit_id = p.id AND i.event_type = 'pursuit.imported' "
                "                  AND i.payload_json::jsonb @> '{\"adjudicacion_publicada\": true}') "
                "ORDER BY p.id LIMIT %s",
                (max(1, min(int(limit), 5000)),),
            )
            return typed_rows(OpenWithAwardRow, rows_to_dicts(cur))

    def deadline_rows(
        self,
        *,
        organization_id: int | None = None,
        desde: str | None = None,
        hasta: str | None = None,
        publicadas_desde: str | None = None,
        limit: int = 5000,
    ) -> list[DeadlineRow]:
        """Pursuits abiertos con responsable y alguna fecha que recordar.

        ``fecha_limite`` es la de presentación del lote o, en su defecto, del expediente;
        ``next_action_due`` la que el propio equipo se puso. Las dos son
        compromisos del pursuit, no del favorito, y hasta 2026-09 ninguna
        generaba recordatorio: sólo los favoritos de la watchlist lo hacían.

        Los tres filtros van **en SQL** y el orden es por fecha, no por
        ``p.id``. Es lo que hace que el ``LIMIT`` sea inofensivo: corta lo más
        lejano en el tiempo, que es lo que a nadie le urge.

        Ordenado por ``p.id`` el tope cortaba por antigüedad de la fila, así
        que un plazo dentro de tres días sobre un pursuit recién creado quedaba
        fuera de la rodaja y su aviso no se enviaba nunca — sin error y sin
        métrica. Le pasaba a los dos llamantes: al informe semanal (T6), cuya
        sección de plazos salía vacía, y al despachador de recordatorios.

        ``organization_id`` acota además por tenant; el despachador lo omite
        porque las quiere todas. ``publicadas_desde`` añade al rango los
        expedientes publicados desde ese día, cierre cuando cierre su
        presentación: el plazo para recurrir los pliegos corre desde la
        publicación, no desde ``fecha_limite``.
        """
        condiciones = [
            "p.status NOT IN " + _ESTADOS_TERMINALES_SQL,
            f"({PLAZO_EFECTIVO_SQL} IS NOT NULL OR p.next_action_due IS NOT NULL)",
        ]
        parametros: list[object] = []
        if organization_id is not None:
            condiciones.append("p.organization_id = %s")
            parametros.append(int(organization_id))
        if desde is not None and hasta is not None:
            # El plazo de presentación puede cambiar de día al pasar a hora
            # peninsular; la acción interna es una fecha sin hora.
            condiciones.append(
                f"({_DIA_PLAZO_SQL} BETWEEN %s AND %s "
                " OR LEFT(p.next_action_due, 10) BETWEEN %s AND %s"
                " OR LEFT(l.fecha_publicacion, 10) >= %s)"
            )
            # Sin `publicadas_desde`, el centinela no casa con ninguna fecha ISO.
            parametros += [desde, hasta, desde, hasta, publicadas_desde or "9999-12-31"]
        parametros.append(max(1, min(int(limit), 20000)))
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT p.id AS pursuit_id, p.organization_id, p.licitacion_id, "
                "p.responsible_user_id, ru.email AS responsible_email, "
                "p.next_action, p.next_action_due, p.lote_numero, "
                "CASE WHEN p.lote_numero IS NULL THEN l.titulo "
                "ELSE COALESCE(l.titulo, p.licitacion_id) || ' · Lote ' || p.lote_numero END AS titulo, "
                f"CASE WHEN p.status <> 'submitted' THEN {PLAZO_EFECTIVO_SQL} END AS fecha_limite, "
                "l.fecha_publicacion "
                "FROM pursuits p "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                "JOIN users ru ON ru.id = p.responsible_user_id "
                f"{_LOTE_DEL_PURSUIT_JOIN}"
                "WHERE " + " AND ".join(condiciones) + " "
                "ORDER BY LEAST("
                f"  COALESCE({_DIA_PLAZO_SQL}, '9999-12-31'),"
                "  COALESCE(LEFT(p.next_action_due, 10), '9999-12-31')"
                ") LIMIT %s",
                tuple(parametros),
            )
            return typed_rows(DeadlineRow, rows_to_dicts(cur))

    def calendar_rows(self, user_id: int) -> list[CalendarRow]:
        """Pursuits abiertos de todas las organizaciones activas del usuario,
        con las fechas que un calendario externo debe mostrar.

        ``titulo`` llega **ya compuesto con el lote** («Título · Lote 3») y no
        como el título pelado del expediente. Desde la revisión ``v110`` un
        mismo expediente puede tener una oportunidad por lote, y el ICS pinta
        una línea por fecha con ese texto: sin el lote, dos compromisos
        distintos aparecen en el calendario del equipo como el mismo evento
        repetido. Se compone aquí porque este SQL es el único sitio donde
        conviven el título y el número del lote, y ``lote_numero`` viaja además
        aparte para quien necesite el dato crudo.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT p.id AS pursuit_id, p.licitacion_id, p.next_action, "
                "p.next_action_due, o.name AS organization_name, "
                "p.lote_numero, "
                "CASE WHEN p.lote_numero IS NULL THEN l.titulo "
                "     ELSE COALESCE(l.titulo, p.licitacion_id) || ' · Lote ' || p.lote_numero "
                "END AS titulo, "
                "plazo.limite AS fecha_limite, l.fecha_fin, l.url "
                "FROM pursuits p "
                "JOIN organization_memberships m ON m.organization_id = p.organization_id "
                "AND m.user_id = %s AND m.status = 'active' "
                "JOIN organizations o ON o.id = p.organization_id "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                f"{_LOTE_DEL_PURSUIT_JOIN}"
                # También sin ninguna fecha: el calendario no la repite como favorito.
                "WHERE p.status NOT IN " + _ESTADOS_TERMINALES_SQL + " "
                "ORDER BY p.id",
                (user_id,),
            )
            return typed_rows(CalendarRow, rows_to_dicts(cur))

    @staticmethod
    def _get_scoped(
        conn: _PgConnAdapter,
        organization_id: int,
        *,
        pursuit_id: int | None = None,
        licitacion_id: str | None = None,
        lote_numero: str | None = None,
    ) -> PursuitRow | None:
        if pursuit_id is not None:
            suffix = " WHERE p.organization_id = %s AND p.id = %s"
            params: tuple[object, ...] = (organization_id, pursuit_id)
        elif licitacion_id is not None:
            # ``IS NOT DISTINCT FROM`` y no ``=``: el caso «expediente
            # completo» es ``lote_numero`` NULL, y ``NULL = NULL`` no encuentra
            # la fila que sí existe — el pursuit se duplicaría en cada intento.
            suffix = (
                " WHERE p.organization_id = %s AND p.licitacion_id = %s "
                "AND p.lote_numero IS NOT DISTINCT FROM %s"
            )
            params = (organization_id, licitacion_id, lote_numero)
        else:
            raise ValueError("Se requiere pursuit_id o licitacion_id.")
        cur = conn.execute(_PURSUIT_SELECT + suffix, params)
        rows = typed_rows(PursuitRow, rows_to_dicts(cur))
        return rows[0] if rows else None

    def ofertas_presentadas(self, organization_id: int) -> list[OfertaPresentadaRow]:
        """Oportunidades con oferta presentada, para «mi baja» (C6.5).

        Una oferta a un lote se compara con el presupuesto de ese lote, y si no
        consta no sale: contra el del expediente parecería una baja enorme.

        El presupuesto es **`importe_base_sin_iva`** y no `importe`: la columna
        genérica mezcla bases desde antes de v113 y el histórico quedó en
        `desconocido` a propósito. Calcular una baja propia sobre una población
        mixta reintroduciría el defecto que ADR-032 corrigió en la del mercado —
        una baja del 21 % que en realidad es el IVA—, y esta cifra se usa para
        decidir a qué precio ofertar.

        Por eso se filtra por `importe_tipo = 'sin_iva'` en vez de caer a
        `importe`: hoy devuelve poco y crecerá con la re-ingesta. Devolver más
        filas a costa de que la media mienta sería el peor cambio posible en un
        número que gobierna una oferta.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT p.id, p.licitacion_id, p.offer_price_eur, "
                "       l.cpv, l.organo_contratacion, "
                + _PRESUPUESTO_DEL_PURSUIT_SQL
                + " AS presupuesto "
                "FROM pursuits p JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                + _LOTE_DEL_PURSUIT_JOIN
                + "WHERE p.organization_id = %s AND p.offer_price_eur IS NOT NULL "
                "  AND " + _PRESUPUESTO_DEL_PURSUIT_SQL + " > 0",
                (organization_id,),
            )
            return typed_rows(OfertaPresentadaRow, rows_to_dicts(cur))

    def export_rows(
        self,
        organization_id: int,
        *,
        status: str | None = None,
        responsible_user_id: int | None = None,
        limit: int = 10_000,
    ) -> list[ExportPursuitRow]:
        """Filas del tablero para el export CSV/Excel (C6.7).

        Mismos filtros que `list_scoped` —el export tiene que traer lo que el
        usuario está viendo, no otra cosa— pero sin paginar y con las columnas
        legibles: nombre del responsable en vez de su id, título del expediente
        en vez de solo su referencia.

        `organizacion_id` y `exportado_en` viajan **como columnas** y no como
        preámbulo del fichero: una línea de cabecera antes de los nombres de
        columna rompe a pandas, a Excel y a cualquier consumidor que espere un
        CSV; una columna la lee todo el mundo y sobrevive a que alguien filtre y
        reenvíe media hoja.
        """
        clauses = ["p.organization_id = %s"]
        params: list[object] = [organization_id]
        if status is not None:
            clauses.append("p.status = %s")
            params.append(status)
        if responsible_user_id is not None:
            clauses.append("p.responsible_user_id = %s")
            params.append(responsible_user_id)
        ahora = now_utc_iso()
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT p.id, p.licitacion_id, l.titulo AS tender_title, "
                "l.organo_contratacion, l.cpv, plazo.limite AS tender_deadline, "
                "u.display_name AS responsable, p.status, p.decision, p.decision_reason, "
                "p.offer_price_eur, p.outcome, p.awarded_amount_eur, p.outcome_reason, "
                "p.next_action, p.next_action_due, p.identified_at, p.decision_at, "
                "p.submitted_at, p.closed_at, p.updated_at, "
                # Importe y enlace del expediente: los pide el CSV para el CRM
                # (F6.3, `services/exports_crm.py`). El export del tablero no
                # los lista en `PURSUIT_COLUMNS` y no cambia.
                + _IMPORTE_DEL_PURSUIT_SQL
                + " AS tender_importe, l.url AS tender_url, "
                "%s AS organizacion_id, %s AS exportado_en "
                "FROM pursuits p "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                + _LOTE_DEL_PURSUIT_JOIN
                + "LEFT JOIN users u ON u.id = p.responsible_user_id "
                "WHERE " + " AND ".join(clauses) + " "
                "ORDER BY p.updated_at DESC, p.id DESC LIMIT %s",
                tuple([organization_id, ahora, *params, max(1, min(int(limit), 50_000))]),
            )
            return typed_rows(ExportPursuitRow, rows_to_dicts(cur))

    @staticmethod
    def _event_key_exists(conn: _PgConnAdapter, pursuit_id: int, idempotency_key: str) -> bool:
        return (
            conn.execute(
                "SELECT 1 FROM pursuit_events WHERE pursuit_id = %s AND idempotency_key = %s",
                (pursuit_id, idempotency_key),
            ).fetchone()
            is not None
        )

    @staticmethod
    def _emitir_asignacion(
        conn: _PgConnAdapter, pursuit: PursuitRow, *, actor_user_id: int
    ) -> None:
        """Escribe ``pursuit.assigned`` en el outbox, **en la transacción de la mutación**.

        Es el patrón outbox de ADR-027: si la asignación se revierte, su evento
        se va con ella, y nadie recibe un «te han asignado» de algo que no pasó.
        Hasta 2026-10 el aviso lo escribía ``services/pursuits.py`` directamente
        en ``user_notifications`` *después* del commit; ahora lo reparte
        ``scheduler/jobs/event_dispatch.py`` hacia la campana, el correo
        (preferencia S4.6) y los webhooks suscritos a ``pursuit.*``.

        Asignarse a uno mismo no es un aviso: no se escribe evento (la regla de
        siempre, que el despachador además repite al excluir al actor).
        """
        responsable = pursuit.get("responsible_user_id")
        if responsable is None or int(responsable) == int(actor_user_id):
            return
        fila = conn.execute(
            "SELECT display_name FROM users WHERE id = %s", (int(actor_user_id),)
        ).fetchone()
        organization_id = int(pursuit["organization_id"])
        append_domain_event(
            "pursuit.assigned",
            int(pursuit["id"]),
            "pursuit",
            payload_asignacion(
                pursuit_id=int(pursuit["id"]),
                licitacion_id=str(pursuit["licitacion_id"]),
                organization_id=organization_id,
                responsible_user_id=int(responsable),
                actor_user_id=int(actor_user_id),
                titulo=pursuit.get("tender_title"),
                actor_nombre=str(fila[0]) if fila and fila[0] else None,
            ),
            organization_id=organization_id,
            actor_id=int(actor_user_id),
            conn=conn,
        )

    @staticmethod
    def _append_event(
        conn: _PgConnAdapter,
        *,
        pursuit_id: int,
        organization_id: int,
        event_type: str,
        actor_user_id: int,
        payload: Mapping[str, object],
        idempotency_key: str | None,
        created_at: str,
    ) -> None:
        conn.execute(
            "INSERT INTO pursuit_events "
            "(pursuit_id, organization_id, event_type, actor_user_id, "
            " payload_json, idempotency_key, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT DO NOTHING",
            (
                pursuit_id,
                organization_id,
                event_type,
                actor_user_id,
                # `default=float`: el importe anterior llega de la BD como Decimal.
                json.dumps(payload, ensure_ascii=False, sort_keys=True, default=float),
                idempotency_key,
                created_at,
            ),
        )

    # ── Kit de presentación (F2.3) ───────────────────────────────────────
    #
    # El estado del checklist vive en el ledger, no en columnas: marcar y
    # desmarcar son eventos, y el estado actual es el último de cada clave.
    # Eso da gratis «quién marcó qué y cuándo», que en un equipo que se reparte
    # la oferta es la mitad del valor del checklist.

    KIT_EVENT_TYPE = "kit_item_marcado"

    def kit_events(self, organization_id: int, pursuit_id: int) -> list[KitEventRow]:
        """Eventos del kit de una oportunidad, en orden de escritura.

        Se devuelven todos y los reduce el servicio: son decenas por
        oportunidad, y un ``DISTINCT ON`` obligaría a extraer la clave de
        dentro del JSON en el ``ORDER BY``, que es más frágil que ordenar por
        ``id`` y quedarse con el último.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT actor_user_id, payload_json, created_at FROM pursuit_events "
                "WHERE organization_id = %s AND pursuit_id = %s AND event_type = %s "
                "ORDER BY id",
                (organization_id, pursuit_id, self.KIT_EVENT_TYPE),
            )
            return typed_rows(KitEventRow, rows_to_dicts(cur))

    def append_kit_event(
        self,
        *,
        organization_id: int,
        pursuit_id: int,
        actor_user_id: int,
        payload: Mapping[str, object],
    ) -> None:
        """Anota un marcado del kit. Sin ``UPDATE``: el ledger es append-only."""
        with connect() as conn:
            self._append_event(
                conn,
                pursuit_id=pursuit_id,
                organization_id=organization_id,
                event_type=self.KIT_EVENT_TYPE,
                actor_user_id=actor_user_id,
                payload=payload,
                idempotency_key=None,
                created_at=now_utc_iso(),
            )

    # ── Filas del acta que la organización confirma como suyas ───────────
    #
    # Mismo patrón que el kit: la confirmación («esta es mi empresa») es un
    # evento del ledger y el estado vigente lo reduce el servicio. Así se sabe
    # quién la dio y cuándo, y deshacerla es otro evento, no un borrado.

    FILA_ACTA_EVENT_TYPE = "fila_acta_confirmada"

    def fila_acta_events(self, organization_id: int, pursuit_id: int) -> list[FilaActaEventRow]:
        """Eventos de fila confirmada de una oportunidad, en orden de escritura."""
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT actor_user_id, payload_json, created_at FROM pursuit_events "
                "WHERE organization_id = %s AND pursuit_id = %s AND event_type = %s "
                "ORDER BY id",
                (organization_id, pursuit_id, self.FILA_ACTA_EVENT_TYPE),
            )
            return typed_rows(FilaActaEventRow, rows_to_dicts(cur))

    def append_fila_acta_event(
        self,
        *,
        organization_id: int,
        pursuit_id: int,
        actor_user_id: int,
        payload: Mapping[str, object],
        idempotency_key: str | None = None,
    ) -> None:
        """Anota una confirmación de fila. Sin ``UPDATE``: el ledger es append-only.

        Con ``idempotency_key``, repetir la petición no anota otro evento: el
        índice parcial ``(pursuit_id, idempotency_key)`` de v61 y el
        ``ON CONFLICT DO NOTHING`` de :meth:`_append_event` lo descartan.
        """
        with connect() as conn:
            self._append_event(
                conn,
                pursuit_id=pursuit_id,
                organization_id=organization_id,
                event_type=self.FILA_ACTA_EVENT_TYPE,
                actor_user_id=actor_user_id,
                payload=payload,
                idempotency_key=idempotency_key,
                created_at=now_utc_iso(),
            )

    # ── Recurrir la adjudicación ─────────────────────────────────────────
    #
    # Cuándo la notificaron y si se descarta recurrir. Cada evento lleva el
    # estado entero, así que el vigente es el último.

    RECURSO_EVENT_TYPE = "recurso_adjudicacion"

    def append_recurso_event(
        self,
        *,
        organization_id: int,
        pursuit_id: int,
        actor_user_id: int,
        payload: Mapping[str, object],
        idempotency_key: str | None = None,
    ) -> None:
        """Anota lo que la empresa dice de recurrir. El ledger es append-only."""
        with connect() as conn:
            self._append_event(
                conn,
                pursuit_id=pursuit_id,
                organization_id=organization_id,
                event_type=self.RECURSO_EVENT_TYPE,
                actor_user_id=actor_user_id,
                payload=payload,
                idempotency_key=idempotency_key,
                created_at=now_utc_iso(),
            )

    # ── Preguntas al órgano (CU-48) ──────────────────────────────────────
    #
    # Igual que el kit: el texto, el estado y la respuesta de cada pregunta son
    # eventos, y corregirlos es otro evento. El estado vigente lo reduce
    # ``services/preguntas_organo.py``.

    PREGUNTA_EVENT_TYPE = "pregunta_organo"

    def pregunta_events(self, organization_id: int, pursuit_id: int) -> list[PreguntaEventRow]:
        """Eventos de las preguntas de una oportunidad, en orden de escritura."""
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT actor_user_id, payload_json, created_at FROM pursuit_events "
                "WHERE organization_id = %s AND pursuit_id = %s AND event_type = %s "
                "ORDER BY id",
                (organization_id, pursuit_id, self.PREGUNTA_EVENT_TYPE),
            )
            return typed_rows(PreguntaEventRow, rows_to_dicts(cur))

    def append_pregunta_event(
        self,
        *,
        organization_id: int,
        pursuit_id: int,
        actor_user_id: int,
        payload: Mapping[str, object],
        idempotency_key: str | None = None,
    ) -> None:
        """Anota un cambio de una pregunta. Sin ``UPDATE``: el ledger es append-only."""
        with connect() as conn:
            self._append_event(
                conn,
                pursuit_id=pursuit_id,
                organization_id=organization_id,
                event_type=self.PREGUNTA_EVENT_TYPE,
                actor_user_id=actor_user_id,
                payload=payload,
                idempotency_key=idempotency_key,
                created_at=now_utc_iso(),
            )

    # ── Obligaciones del contrato ganado ─────────────────────────────────
    #
    # Mismo patrón que el kit: aceptar, descartar, revisar y corregir son
    # eventos, y el estado lo reduce ``services/obligaciones_contrato.py``. La
    # fecha y la persona de la próxima revisión viven en ``pursuit_tasks``; el
    # evento solo guarda su ``tarea_id``. Las dos cosas se escriben juntas, en
    # ``db/repositories/obligaciones_contrato.py``.

    OBLIGACION_EVENT_TYPE = "obligacion_contrato"
    OBLIGACION_TAREA_PREFIJO = "obligacion-tarea:"

    def obligacion_events(
        self, organization_id: int, pursuit_id: int, *, conn: _PgConnAdapter | None = None
    ) -> list[ObligacionEventRow]:
        """Eventos de las obligaciones de un contrato, en orden de escritura.

        Con ``conn``, dentro de esa transacción.
        """
        with nullcontext(conn) if conn is not None else connect_read() as c:
            cur = c.execute(
                "SELECT e.id, u.display_name AS actor_name, e.payload_json, e.created_at "
                "FROM pursuit_events e LEFT JOIN users u ON u.id = e.actor_user_id "
                "WHERE e.organization_id = %s AND e.pursuit_id = %s AND e.event_type = %s "
                "ORDER BY e.id",
                (organization_id, pursuit_id, self.OBLIGACION_EVENT_TYPE),
            )
            return typed_rows(ObligacionEventRow, rows_to_dicts(cur))

    def reservar_evento_unico(
        self,
        *,
        organization_id: int,
        pursuit_id: int,
        actor_user_id: int,
        event_type: str,
        idempotency_key: str,
        payload: Mapping[str, object],
    ) -> bool:
        """Anota un evento que sólo puede existir una vez. ``True`` si es nuevo.

        La unicidad la pone el índice parcial ``(pursuit_id, idempotency_key)``
        de v61 y no un ``SELECT`` previo: entre comprobar y escribir caben dos
        transiciones simultáneas, y lo que se protege aquí (F4.6: instanciar la
        plantilla de tareas) duplicaría el trabajo del equipo si ganaran las dos.
        """
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO pursuit_events "
                "(pursuit_id, organization_id, event_type, actor_user_id, "
                " payload_json, idempotency_key, created_at) "
                "SELECT p.id, p.organization_id, %s, %s, %s, %s, %s "
                "FROM pursuits p WHERE p.id = %s AND p.organization_id = %s "
                "ON CONFLICT DO NOTHING",
                (
                    event_type,
                    actor_user_id,
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    idempotency_key,
                    now_utc_iso(),
                    pursuit_id,
                    organization_id,
                ),
            )
            return bool(getattr(cur, "rowcount", 0))

    def cruces_con_competidor(
        self,
        organization_id: int,
        empresa_keys: Sequence[str],
        *,
        desde_iso: str,
        limit: int = 100,
    ) -> list[CruceCompetidorRow]:
        """F3.2 — expedientes donde coincidimos con un competidor.

        Une **nuestras** oportunidades presentadas con las adjudicaciones
        observadas de lo mismo a lo que ofertamos: con lote, solo las de ese
        lote. El `organization_id` va en el `WHERE`
        y no es opcional: sin él la consulta mezclaría el pipeline de otras
        organizaciones, que es el fallo de aislamiento que más caro sale en un
        producto multi-inquilino.

        Sólo oportunidades **presentadas** (`submitted_at` no nulo): sin haber
        ofertado no hubo cruce, sólo dos empresas mirando el mismo anuncio.

        ``empresa_keys`` son todas las claves del competidor: la de la ficha y
        las de las identidades del maestro que Competencia suma con ella. Con
        una sola, un grupo con dos ids sólo cruzaba las adjudicaciones de uno.
        """
        if not empresa_keys:
            return []
        with connect_read() as conn:
            # La clave del competidor se **calcula** sobre la fila de
            # `adjudicaciones`: `empresas` no tiene ninguna columna que la
            # contenga, y preguntarle por una era el 500 que reproducía el
            # fuzzing de contrato en cuanto la ruta tenía datos. El join a
            # `empresas` sobraba: no se leía nada de esa tabla.
            clave = empresa_key_sql("a")
            cur = conn.execute(
                "SELECT p.licitacion_id, l.titulo, l.organo_contratacion, "
                f"      {_IMPORTE_DEL_PURSUIT_SQL} AS importe, "
                f"      {_PRESUPUESTO_DEL_PURSUIT_SQL} AS presupuesto, "
                # Lo adjudicado tiene su propio lote aunque ofertáramos al
                # expediente entero: este `lo` tapa el de la oportunidad.
                f"      (SELECT CASE WHEN {BASE_DECLARADA_SQL} THEN {PRESUPUESTO_DE_LA_BAJA_SQL} END "
                "        FROM (VALUES (1)) una(fila) LEFT JOIN lotes lo ON lo.id = a.lote_id"
                "       ) AS presupuesto_adjudicado, "
                "       p.offer_price_eur, p.outcome, "
                "       a.importe_adjudicado, a.fecha_adjudicacion, "
                # NIF y `empresa_id` crudos del adjudicatario: la clave de
                # arriba antepone `empresa_id`, así que por sí sola no dice
                # si el adjudicatario es **nuestra** empresa. Con los dos se
                # detecta el cierre perdido que en realidad ganamos.
                "       a.nif AS adjudicatario_nif, a.empresa_id AS adjudicatario_empresa_id, "
                f"      {clave} AS adjudicatario_key "
                "FROM pursuits p "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                f"{_LOTE_DEL_PURSUIT_JOIN}"
                f"LEFT JOIN adjudicaciones a ON {_ADJUDICACION_DEL_PURSUIT_SQL} "
                "WHERE p.organization_id = %s "
                "  AND p.submitted_at IS NOT NULL "
                "  AND p.identified_at >= %s "
                "  AND EXISTS (SELECT 1 FROM adjudicaciones a "
                f"             WHERE {_ADJUDICACION_DEL_PURSUIT_SQL} AND {clave} = ANY(%s)) "
                f"ORDER BY {instante_sql('adjudicaciones', 'fecha_adjudicacion', 'a')} "
                "DESC NULLS LAST, p.id DESC "
                "LIMIT %s",
                (organization_id, desde_iso, list(empresa_keys), limit),
            )
            return typed_rows(CruceCompetidorRow, rows_to_dicts(cur))
