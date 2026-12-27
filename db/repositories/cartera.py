"""Persistencia de la cartera de contratos (F4.3) y de las plantillas de
organización (F6.4).

Las dos son de organización. La cartera además es **derivada**: cada fila es la
continuación de una oportunidad ganada, no un registro paralelo que alguien
tenga que mantener al día.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any, TypedDict

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows

__all__ = [
    "CarteraRepository",
    "ContratoCarteraRow",
    "FilaCartera",
    "FuenteGanadaRow",
    "PlantillasRepository",
    "VencimientoCarteraRow",
]


# Formas de las filas, con los tipos de columna del esquema: fechas en texto
# ISO, ``importe_adjudicado`` en ``double precision`` y ``awarded_amount_eur``
# en ``numeric``. Las cubren ``tests/test_cartera*.py`` contra Postgres.


class FilaCartera(TypedDict):
    """Una fila de ``contratos_cartera`` (``get`` y el ``RETURNING`` de ``upsert``)."""

    id: int
    organization_id: int
    pursuit_id: int
    licitacion_id: str
    fecha_inicio: str | None
    fecha_fin_efectiva: str | None
    fecha_fin_origen: str | None
    importe_adjudicado: float | None
    prorrogas_aplicadas: int
    renovacion_pursuit_id: int | None
    created_at: str
    updated_at: str


class ContratoCarteraRow(FilaCartera):
    """Una fila de :meth:`CarteraRepository.list_for_organization`: con la licitación."""

    titulo: str
    organo_contratacion: str | None
    tecnologia: str | None
    cpv: str | None
    ccaa: str | None
    url: str | None


class FuenteGanadaRow(TypedDict):
    """Una fila de :meth:`CarteraRepository.fuentes_ganadas`.

    Las ``cartera_*`` vienen de un ``LEFT JOIN``: ``None`` si la oportunidad
    aún no tiene contrato en cartera.
    """

    pursuit_id: int
    organization_id: int
    licitacion_id: str
    lote_numero: str | None
    awarded_amount_eur: Decimal | None
    fecha_fin: str | None
    fecha_inicio: str | None
    duracion_valor: float | None
    duracion_unidad: str | None
    fecha_adjudicacion: str | None
    importe_adjudicaciones: float | None
    prorrogas: int
    cartera_id: int | None
    cartera_fecha_inicio: str | None
    cartera_fecha_fin_efectiva: str | None
    cartera_fecha_fin_origen: str | None
    cartera_importe_adjudicado: float | None
    cartera_prorrogas_aplicadas: int | None


class VencimientoCarteraRow(TypedDict):
    """Una fila de :meth:`CarteraRepository.vencen_entre`."""

    id: int
    organization_id: int
    pursuit_id: int
    licitacion_id: str
    #: El ``WHERE`` exige ``IS NOT NULL``.
    fecha_fin_efectiva: str
    renovacion_pursuit_id: int | None
    titulo: str
    organo_contratacion: str | None
    #: ``LEFT JOIN`` a ``pursuits``.
    responsible_user_id: int | None


class CarteraRepository:
    """Contratos ganados que siguen en ejecución."""

    def list_for_organization(self, organization_id: int) -> list[ContratoCarteraRow]:
        """La cartera, con lo que hace falta para pintarla y para decidir.

        Une contra `licitaciones` porque la cartera se lee por órgano y por
        tecnología, y guardar esos campos duplicados aquí los dejaría viejos en
        cuanto la ingesta corrigiera uno. ``ccaa`` y ``url`` van por lo mismo:
        la agenda de Mi Pipeline acota los contratos por CCAA y enlaza al
        expediente.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT c.id, c.organization_id, c.pursuit_id, c.licitacion_id, "
                "       c.fecha_inicio, c.fecha_fin_efectiva, c.fecha_fin_origen, "
                "       c.importe_adjudicado, c.prorrogas_aplicadas, "
                "       c.renovacion_pursuit_id, c.created_at, c.updated_at, "
                "       l.titulo, l.organo_contratacion, l.tecnologia, l.cpv, "
                "       l.ccaa, l.url "
                "FROM contratos_cartera c "
                "JOIN licitaciones l ON l.id_externo = c.licitacion_id "
                "WHERE c.organization_id = %s "
                "ORDER BY c.fecha_fin_efectiva NULLS LAST, c.id",
                (organization_id,),
            )
            return typed_rows(ContratoCarteraRow, rows_to_dicts(cur))

    def upsert(
        self,
        *,
        organization_id: int,
        pursuit_id: int,
        licitacion_id: str,
        fecha_inicio: str | None,
        fecha_fin_efectiva: str | None,
        fecha_fin_origen: str | None,
        importe_adjudicado: float | None,
        prorrogas_aplicadas: int = 0,
    ) -> FilaCartera:
        """Crea o actualiza la entrada de cartera de una oportunidad ganada.

        Idempotente por ``pursuit_id``. El ``DO UPDATE`` es lo que permite que
        una prórroga registrada después mueva la fecha de fin sin que nadie
        borre y vuelva a crear la fila — y sin perder ``renovacion_pursuit_id``,
        que no se toca aquí.
        """
        ahora = now_utc_iso()
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO contratos_cartera "
                "(organization_id, pursuit_id, licitacion_id, fecha_inicio, "
                " fecha_fin_efectiva, fecha_fin_origen, importe_adjudicado, "
                " prorrogas_aplicadas, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (pursuit_id) DO UPDATE SET "
                "  fecha_inicio = EXCLUDED.fecha_inicio, "
                "  fecha_fin_efectiva = EXCLUDED.fecha_fin_efectiva, "
                "  fecha_fin_origen = EXCLUDED.fecha_fin_origen, "
                "  importe_adjudicado = EXCLUDED.importe_adjudicado, "
                "  prorrogas_aplicadas = EXCLUDED.prorrogas_aplicadas, "
                "  updated_at = EXCLUDED.updated_at "
                "RETURNING id, organization_id, pursuit_id, licitacion_id, fecha_inicio, "
                "  fecha_fin_efectiva, fecha_fin_origen, importe_adjudicado, "
                "  prorrogas_aplicadas, renovacion_pursuit_id, created_at, updated_at",
                (
                    organization_id,
                    pursuit_id,
                    licitacion_id,
                    fecha_inicio,
                    fecha_fin_efectiva,
                    fecha_fin_origen,
                    importe_adjudicado,
                    prorrogas_aplicadas,
                    ahora,
                    ahora,
                ),
            )
            filas = typed_rows(FilaCartera, rows_to_dicts(cur))
        return filas[0]

    def marcar_renovacion(
        self, *, organization_id: int, cartera_id: int, renovacion_pursuit_id: int
    ) -> bool:
        """Ata la oportunidad de renovación al contrato. ``False`` si ya tenía.

        El ``IS NULL`` en el ``WHERE`` es la idempotencia de «preparar
        renovación»: dos clics seguidos no crean dos oportunidades, porque el
        segundo no encuentra fila que actualizar y el servicio lo lee así.
        """
        with connect() as conn:
            cur = conn.execute(
                "UPDATE contratos_cartera SET renovacion_pursuit_id = %s, updated_at = %s "
                "WHERE organization_id = %s AND id = %s AND renovacion_pursuit_id IS NULL",
                (renovacion_pursuit_id, now_utc_iso(), organization_id, cartera_id),
            )
            return bool(cur.rowcount > 0)

    def fijar_fecha_fin(self, *, organization_id: int, cartera_id: int, fecha_fin: str) -> bool:
        """Guarda una fecha de fin puesta a mano. ``False`` si la fila no es suya.

        El origen pasa a ``manual``, que es lo que impide que la
        resincronización diaria la pise (``services.cartera.accion_para``): una
        fecha que alguien corrigió no puede volver sola a la que se derivó.
        """
        with connect() as conn:
            cur = conn.execute(
                "UPDATE contratos_cartera "
                "SET fecha_fin_efectiva = %s, fecha_fin_origen = 'manual', updated_at = %s "
                "WHERE organization_id = %s AND id = %s",
                (fecha_fin, now_utc_iso(), organization_id, cartera_id),
            )
            return bool(cur.rowcount > 0)

    def get(self, organization_id: int, cartera_id: int) -> FilaCartera | None:
        """Una entrada de cartera dentro de su organización, o ``None``."""
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT id, organization_id, pursuit_id, licitacion_id, fecha_inicio, "
                "       fecha_fin_efectiva, fecha_fin_origen, importe_adjudicado, "
                "       prorrogas_aplicadas, renovacion_pursuit_id, created_at, updated_at "
                "FROM contratos_cartera WHERE organization_id = %s AND id = %s",
                (organization_id, cartera_id),
            )
            filas = typed_rows(FilaCartera, rows_to_dicts(cur))
        return filas[0] if filas else None

    def fuentes_ganadas(
        self,
        *,
        organization_id: int | None = None,
        pursuit_id: int | None = None,
    ) -> list[FuenteGanadaRow]:
        """Oportunidades ganadas con lo que hace falta para derivar su contrato.

        Trae, por cada ``pursuits.status = 'won'``, los campos de la licitación
        de los que sale la fecha de fin (publicada, inicio + duración), la
        primera adjudicación como inicio de último recurso —la misma prioridad
        que ``services/competitive/renovaciones.py``—, el número de prórrogas
        que ``contract_events`` registró y la fila de cartera que ya exista,
        para que el llamador pueda decir qué cambia antes de escribir.

        Sin filtros recorre todas las organizaciones: es lo que usan el
        backfill y la resincronización diaria, que corren sin ámbito.
        """
        clauses = ["p.status = 'won'"]
        params: list[object] = []
        if organization_id is not None:
            clauses.append("p.organization_id = %s")
            params.append(organization_id)
        if pursuit_id is not None:
            clauses.append("p.id = %s")
            params.append(pursuit_id)
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT p.id AS pursuit_id, p.organization_id, p.licitacion_id, "
                "       p.lote_numero, p.awarded_amount_eur, "
                "       l.fecha_fin, l.fecha_inicio, l.duracion_valor, l.duracion_unidad, "
                "       (SELECT MIN(a.fecha_adjudicacion) FROM adjudicaciones a "
                "         WHERE a.licitacion_id = p.licitacion_id) AS fecha_adjudicacion, "
                # Solo si hay una adjudicación: con varias no se sabe cuál es la
                # propia. DISTINCT porque una UTE deja una fila por miembro.
                "       (SELECT CASE WHEN COUNT(*) = 1 THEN MAX(x.importe_adjudicado) END "
                "          FROM (SELECT DISTINCT a.lote_id, a.importe_adjudicado "
                "                  FROM adjudicaciones a "
                "                 WHERE a.licitacion_id = p.licitacion_id) x) "
                "         AS importe_adjudicaciones, "
                "       (SELECT COUNT(*) FROM contrato_eventos e "
                "         WHERE e.licitacion_id = p.licitacion_id AND e.tipo = 'prorroga') "
                "         AS prorrogas, "
                "       c.id AS cartera_id, c.fecha_inicio AS cartera_fecha_inicio, "
                "       c.fecha_fin_efectiva AS cartera_fecha_fin_efectiva, "
                "       c.fecha_fin_origen AS cartera_fecha_fin_origen, "
                "       c.importe_adjudicado AS cartera_importe_adjudicado, "
                "       c.prorrogas_aplicadas AS cartera_prorrogas_aplicadas "
                "FROM pursuits p "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                "LEFT JOIN contratos_cartera c ON c.pursuit_id = p.id "
                "WHERE " + " AND ".join(clauses) + " ORDER BY p.id",
                tuple(params),
            )
            return typed_rows(FuenteGanadaRow, rows_to_dicts(cur))

    def vencen_entre(self, *, desde_iso: str, hasta_iso: str) -> list[VencimientoCarteraRow]:
        """Contratos cuyo fin efectivo cae en la ventana. Lo usa el job de avisos.

        Trae al responsable de la oportunidad ganada: es a quien se avisa.
        """
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT c.id, c.organization_id, c.pursuit_id, c.licitacion_id, "
                "       c.fecha_fin_efectiva, c.renovacion_pursuit_id, "
                "       l.titulo, l.organo_contratacion, p.responsible_user_id "
                "FROM contratos_cartera c "
                "JOIN licitaciones l ON l.id_externo = c.licitacion_id "
                "LEFT JOIN pursuits p ON p.id = c.pursuit_id "
                "WHERE c.fecha_fin_efectiva IS NOT NULL "
                "  AND c.fecha_fin_efectiva >= %s AND c.fecha_fin_efectiva < %s "
                "ORDER BY c.fecha_fin_efectiva",
                (desde_iso, hasta_iso),
            )
            return typed_rows(VencimientoCarteraRow, rows_to_dicts(cur))


class PlantillasRepository:
    """Reglas, vistas y etiquetas que hereda un miembro nuevo (F6.4).

    También guarda la plantilla de tareas por etapa (F4.6, ``tipo='tareas'``):
    misma tabla de organización y mismo ``contenido_json``, sin migración.
    ``aplicar_plantillas`` la ignora porque no se aplica a un miembro, sino a
    una oportunidad.
    """

    def list_for_organization(
        self, organization_id: int, tipo: str | None = None
    ) -> list[dict[str, Any]]:
        clauses = ["organization_id = %s"]
        params: list[object] = [organization_id]
        if tipo is not None:
            clauses.append("tipo = %s")
            params.append(tipo)
        with connect_read() as conn:
            cur = conn.execute(
                "SELECT id, organization_id, tipo, nombre, contenido_json, "
                "       created_by_user_id, created_at "
                "FROM plantillas_organizacion WHERE " + " AND ".join(clauses) + " ORDER BY id",
                tuple(params),
            )
            filas = rows_to_dicts(cur)
        for fila in filas:
            try:
                fila["contenido"] = json.loads(str(fila.pop("contenido_json")))
            except (TypeError, ValueError, json.JSONDecodeError):
                fila["contenido"] = {}
        return filas

    def create(
        self,
        *,
        organization_id: int,
        tipo: str,
        nombre: str,
        contenido: dict[str, Any],
        user_id: int | None,
    ) -> int:
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO plantillas_organizacion "
                "(organization_id, tipo, nombre, contenido_json, created_by_user_id, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (
                    organization_id,
                    tipo,
                    nombre.strip(),
                    json.dumps(contenido, ensure_ascii=False, sort_keys=True),
                    user_id,
                    now_utc_iso(),
                ),
            )
            fila = cur.fetchone()
        return int(fila[0])

    def reemplazar(
        self,
        *,
        organization_id: int,
        tipo: str,
        nombre: str,
        contenido: dict[str, Any],
        user_id: int | None,
    ) -> None:
        """Deja **una** plantilla de ese tipo: borra las anteriores e inserta.

        Para los tipos que son una sola pieza por organización (F4.6: la
        plantilla de tareas). Va en una transacción para que un lector
        concurrente vea la plantilla vieja o la nueva, nunca ninguna.
        """
        with connect() as conn:
            conn.execute(
                "DELETE FROM plantillas_organizacion WHERE organization_id = %s AND tipo = %s",
                (organization_id, tipo),
            )
            conn.execute(
                "INSERT INTO plantillas_organizacion "
                "(organization_id, tipo, nombre, contenido_json, created_by_user_id, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    organization_id,
                    tipo,
                    nombre.strip(),
                    json.dumps(contenido, ensure_ascii=False, sort_keys=True),
                    user_id,
                    now_utc_iso(),
                ),
            )

    def delete(self, organization_id: int, plantilla_id: int) -> bool:
        with connect() as conn:
            cur = conn.execute(
                "DELETE FROM plantillas_organizacion WHERE organization_id = %s AND id = %s",
                (organization_id, plantilla_id),
            )
            return bool(cur.rowcount > 0)

    def reservar_aplicacion(self, organization_id: int, user_id: int) -> bool:
        """``True`` si es la primera vez que se aplica a este miembro.

        La idempotencia se resuelve **con la clave única, no comprobando
        antes**: entre un ``SELECT`` y un ``INSERT`` caben dos activaciones
        simultáneas de la misma membresía, y el resultado serían las reglas
        duplicadas que F6.4 dice explícitamente que no puede haber.
        """
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO plantillas_aplicadas "
                "(organization_id, user_id, aplicada_en, copias) "
                "VALUES (%s, %s, %s, 0) "
                "ON CONFLICT (organization_id, user_id) DO NOTHING",
                (organization_id, user_id, now_utc_iso()),
            )
            return bool(cur.rowcount > 0)

    def registrar_copias(self, organization_id: int, user_id: int, copias: int) -> None:
        with connect() as conn:
            conn.execute(
                "UPDATE plantillas_aplicadas SET copias = %s "
                "WHERE organization_id = %s AND user_id = %s",
                (copias, organization_id, user_id),
            )
