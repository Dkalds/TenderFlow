"""Líneas de coste de una oferta (v218).

Es lo más sensible que guarda una oportunidad: lo que le cuesta a la empresa
ejecutar lo que oferta. Por eso vive en su tabla y su repositorio, fuera de
``PursuitRow`` —de donde beben la exportación, el tablero, la ficha en PDF y los
webhooks—, y la RLS de ``pursuit_cost_lines`` no tiene paso franco: sin
``app.organization_id`` fijada no se lee ni se escribe nada.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Literal, TypedDict

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.pursuits import (
    _LOTE_DEL_PURSUIT_JOIN,
    PursuitConcurrencyError,
    PursuitRepository,
)


class LineaCosteRow(TypedDict):
    """Una línea: cantidad por coste unitario **o** porcentaje (CHECK de v218)."""

    categoria: str
    concepto: str
    cantidad: Decimal | None
    coste_unitario_eur: Decimal | None
    porcentaje: Decimal | None


class LineaDeCartera(LineaCosteRow):
    pursuit_id: int


class OfertaRow(TypedDict):
    """Lo que hace falta de la oportunidad para leer un coste: precio y presupuesto."""

    version: int
    licitacion_id: str
    lote_numero: str | None
    #: ``None`` con ``lote_numero`` puesto: el pliego ya no publica ese lote.
    lote_id: int | None
    offer_price_eur: Decimal | None
    lote_importe: float | None
    lote_importe_tipo: Literal["sin_iva", "con_iva", "desconocido"] | None
    importe: float | None
    importe_tipo: str | None
    importe_base_sin_iva: float | None


class PursuitCostsRepository:
    """Lee y reemplaza las líneas de coste de una oportunidad."""

    #: Entrada del historial de la ficha. Lleva **cuántas** líneas hay, nunca un
    #: importe: el historial lo leen la exportación de datos personales, el feed
    #: de Dirección y el MCP.
    EVENT_TYPE = "pursuit.costs_updated"

    def por_oportunidad(
        self, organization_id: int, ids: list[int]
    ) -> dict[int, list[LineaCosteRow]]:
        agrupadas: dict[int, list[LineaCosteRow]] = {}
        if not ids:
            return agrupadas
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT pursuit_id, categoria, concepto, cantidad, coste_unitario_eur, porcentaje "
                "FROM pursuit_cost_lines WHERE organization_id = %s AND pursuit_id = ANY(%s)",
                (organization_id, ids),
            )
            for linea in typed_rows(LineaDeCartera, rows_to_dicts(cur)):
                agrupadas.setdefault(linea["pursuit_id"], []).append(linea)
        return agrupadas

    def get_oferta(self, organization_id: int, pursuit_id: int) -> OfertaRow | None:
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT p.version, p.licitacion_id, p.lote_numero, lo.id AS lote_id, "
                "p.offer_price_eur, lo.importe AS lote_importe, "
                "lo.importe_tipo AS lote_importe_tipo, "
                "l.importe, l.importe_tipo, l.importe_base_sin_iva "
                "FROM pursuits p "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                + _LOTE_DEL_PURSUIT_JOIN
                + "WHERE p.organization_id = %s AND p.id = %s",
                (organization_id, pursuit_id),
            )
            filas = typed_rows(OfertaRow, rows_to_dicts(cur))
        return filas[0] if filas else None

    def list_lines(self, organization_id: int, pursuit_id: int) -> list[LineaCosteRow]:
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT categoria, concepto, cantidad, coste_unitario_eur, porcentaje "
                "FROM pursuit_cost_lines "
                "WHERE organization_id = %s AND pursuit_id = %s ORDER BY posicion, id",
                (organization_id, pursuit_id),
            )
            return typed_rows(LineaCosteRow, rows_to_dicts(cur))

    def replace_lines(
        self,
        *,
        organization_id: int,
        pursuit_id: int,
        actor_user_id: int,
        expected_version: int,
        lineas: Sequence[LineaCosteRow],
    ) -> bool:
        """Reemplaza el conjunto entero. ``False`` si la oportunidad no existe.

        Sube ``pursuits.version`` en la misma transacción y con la versión en el
        ``WHERE``: ese ``UPDATE`` es a la vez el cerrojo y la comprobación, así
        que dos personas guardando a la vez no pueden mezclar sus líneas.
        """
        ahora = now_utc_iso()
        with connect() as conn:
            subida = conn.execute(
                "UPDATE pursuits SET version = version + 1, updated_at = %s, "
                "updated_by_user_id = %s "
                "WHERE organization_id = %s AND id = %s AND version = %s RETURNING id",
                (ahora, actor_user_id, organization_id, pursuit_id, expected_version),
            ).fetchone()
            if subida is None:
                existe = conn.execute(
                    "SELECT 1 FROM pursuits WHERE organization_id = %s AND id = %s",
                    (organization_id, pursuit_id),
                ).fetchone()
                if existe is None:
                    return False
                raise PursuitConcurrencyError("La oportunidad fue modificada por otra persona.")
            conn.execute(
                "DELETE FROM pursuit_cost_lines WHERE organization_id = %s AND pursuit_id = %s",
                (organization_id, pursuit_id),
            )
            if lineas:
                conn.executemany(
                    "INSERT INTO pursuit_cost_lines (pursuit_id, organization_id, posicion, "
                    "categoria, concepto, cantidad, coste_unitario_eur, porcentaje, "
                    "updated_by_user_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    [
                        (
                            pursuit_id,
                            organization_id,
                            posicion,
                            linea["categoria"],
                            linea["concepto"],
                            linea["cantidad"],
                            linea["coste_unitario_eur"],
                            linea["porcentaje"],
                            actor_user_id,
                        )
                        for posicion, linea in enumerate(lineas)
                    ],
                )
            PursuitRepository._append_event(
                conn,
                pursuit_id=pursuit_id,
                organization_id=organization_id,
                event_type=self.EVENT_TYPE,
                actor_user_id=actor_user_id,
                payload={"lineas": len(lineas)},
                idempotency_key=None,
                created_at=ahora,
            )
        return True
