"""Lecturas de toda la instancia: las métricas de producto y el panel de clientes."""

from __future__ import annotations

from datetime import date
from typing import Any, TypedDict

from db.database import connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import instante_sql


class PersonaFila(TypedDict):
    """Una fila de :meth:`ProductMetricsRepository.personas`."""

    #: ``None`` si la cuenta no está en ninguna organización.
    organization_id: int | None
    role: str | None
    user_id: int
    nombre: str | None
    is_admin: int
    ultimo_uso: str | None


class AccionesSemana(TypedDict):
    """Una fila de :meth:`ProductMetricsRepository.acciones_por_semana`."""

    organization_id: int
    semana: date
    #: Si las hizo un administrador de la plataforma, que también puede ser miembro.
    de_administrador: bool
    acciones: int


class ProductMetricsRepository:
    """Expone filas mínimas; el cálculo y sus denominadores viven en servicio."""

    def pursuit_rows(
        self,
        *,
        period_from: str | None = None,
        period_to: str | None = None,
    ) -> list[dict[str, Any]]:
        # El recorte de periodo va en el ``ON`` del LEFT JOIN, nunca en el
        # ``WHERE``. Es la diferencia entre "no abrió ningún pursuit" y "no
        # existe": en las organizaciones sin match, las columnas de ``p`` valen
        # NULL, así que ``p.identified_at >= %s`` en el WHERE evalúa a UNKNOWN,
        # descarta la fila y degenera el LEFT JOIN en INNER JOIN. El informe con
        # periodo enseñaba entonces sólo a quien usó el producto, que es
        # exactamente al revés de para qué se mira: la señal accionable es el
        # cliente que dejó de abrir pursuits este trimestre, y esa organización
        # tiene que salir con ceros, no desaparecer.
        join_conditions: list[str] = ["p.organization_id = o.id"]
        params: list[object] = []
        if period_from is not None:
            join_conditions.append("p.identified_at >= %s")
            params.append(period_from)
        if period_to is not None:
            join_conditions.append("p.identified_at < %s")
            params.append(period_to)
        on_clause = " AND ".join(join_conditions)
        with connect_read() as conn:
            cur = conn.execute(
                # `on_clause` lo compone este mismo método a partir de
                # literales; los valores del periodo viajan con %s.
                # ``banda_al_abrir`` y ``closed_at`` desde S3.2: la calidad del
                # Radar se mide sobre las mismas filas que el embudo, para que
                # `make product-status` no pueda enseñar dos cifras de la misma
                # organización calculadas sobre universos distintos.
                "SELECT o.id AS organization_id, o.name AS organization_name, p.id, p.status, "
                "p.outcome, p.outcome_reason_code, p.submitted_at, p.awarded_amount_eur, "
                "p.identified_at, p.decision_at, p.closed_at, p.banda_al_abrir "
                "FROM organizations o "
                f"LEFT JOIN pursuits p ON {on_clause} "
                "ORDER BY o.id, p.id",
                tuple(params),
            )
            return rows_to_dicts(cur)

    def personas(self) -> list[PersonaFila]:
        """Cada cuenta viva, una vez por organización, con su último uso.

        El último uso es el más reciente entre la última petición de sus
        sesiones y su último inicio de sesión. Una sesión se purga a los 30 días de
        cerrarla o de caducar: entonces solo queda el inicio, 180 días.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT m.organization_id, m.role, u.id AS user_id, u.is_admin, "
                "  COALESCE(NULLIF(u.display_name, ''), u.email) AS nombre, "
                "  GREATEST("
                "    (SELECT MAX(s.last_seen_at) FROM sessions s WHERE s.user_id = u.id), "
                "    (SELECT MAX(a.logged_in_at) FROM access_log a WHERE a.user_id = u.id)"
                "  ) AS ultimo_uso "
                "FROM users u "
                "LEFT JOIN organization_memberships m ON m.user_id = u.id AND m.status = 'active' "
                "WHERE u.deactivated_at IS NULL "
                "ORDER BY m.organization_id, m.created_at, u.id"
            )
            return typed_rows(PersonaFila, rows_to_dicts(cur))

    def acciones_por_semana(self, desde: date) -> list[AccionesSemana]:
        """Acciones de valor por organización y semana ISO peninsular desde ``desde``.

        Cuenta lo que alguien hizo con una oportunidad: de lo que el plan del
        piloto (§5) llama acción de valor, es lo que queda escrito. Un descarte
        del Radar no está en esa definición. ``checklist_evaluated`` queda fuera:
        lo escribe la API al abrir la pestaña Decisión, y eso es una visita. Y
        ``pursuit.imported``: una hoja de mil ofertas pasadas es una sola acción.
        """
        instante = instante_sql("pursuit_events", "created_at", "e", tipada=True)
        with connect_read() as conn:
            cur = conn.execute(
                "WITH acciones AS ("
                f"  SELECT e.organization_id, {instante} AT TIME ZONE 'Europe/Madrid' AS momento, "
                "         COALESCE(u.is_admin, 0) = 1 AS de_administrador "
                "    FROM pursuit_events e LEFT JOIN users u ON u.id = e.actor_user_id "
                "   WHERE e.event_type NOT IN ('checklist_evaluated', 'pursuit.imported')) "
                "SELECT organization_id, date_trunc('week', momento)::date AS semana, "
                "  de_administrador, COUNT(*) AS acciones "
                "FROM acciones WHERE momento >= %s GROUP BY 1, 2, 3",
                (desde,),
            )
            return typed_rows(AccionesSemana, rows_to_dicts(cur))
