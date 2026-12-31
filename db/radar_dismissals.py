"""Persistencia de los descartes del Radar (tabla ``radar_dismissals``).

El Radar guardaba los descartes en ``React.useState``, así que el triaje se
perdía al recargar (invariante 2 de ``docs/frontend-data-invariants.md``: el
estado de usuario es server-side). Este módulo es su respaldo.

Desde ``v103`` un descarte puede **caducar** (F5.6): ``hasta`` dice cuándo
deja de aplicar y ``accion`` si el usuario silenció («no me interesa por
ahora») o pospuso («recuérdamelo»). ``hasta IS NULL`` sigue siendo el descarte
permanente de siempre, que es lo que tienen todas las filas anteriores.

**Todas** las consultas filtran por identidad. La tabla es user-scoped y el
repositorio se defiende solo: no delega el control de propiedad en la ruta que
lo llame, que es justo el hueco de aislamiento que
``tests/test_user_key_sql_isolation.py`` audita.

Desde v225 cada organización tiene su triaje. Una decisión de equipo lleva
``user_id`` nulo: el autor no es el dueño. Restaurar cierra la decisión sin
perder el historial y retira solo su puntero en ``follows``.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Final, TypedDict

from psycopg.errors import ForeignKeyViolation

from db.database import connect, connect_read
from db.repositories import follows
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.follows import DescarteVigente, FollowRow

#: Predicado «este descarte sigue en pie». Se escribe una sola vez porque lo
#: comparten la lectura del Radar y la del recordatorio, y dos grafías del
#: mismo juicio es como el resumen acabó contradiciendo al Radar
#: (ver ``shared/estados.py``, mismo argumento).
VIGENTE_SQL: Final = "restaurado_at IS NULL AND (hasta IS NULL OR hasta > now())"
VISIBLE_SQL: Final = "(rd.user_id = %s OR rd.user_id IS NULL) AND rd.organization_id = %s"

#: Predicado de identidad dual. Parámetros: ``(user_id, user_key, user_id)``.
_IDENT = "(user_id = %s OR (user_key = %s AND (user_id IS NULL OR %s::int IS NULL)))"

# La misma expresión al decidir y al consultar. No cuentan las fechas de
# extracción ni el orden de ingesta. CASE solo lee la condición elegida.
_FOTO = """
to_jsonb(sha256(convert_to((CASE rd.revisar_si
 WHEN 'plazo' THEN to_jsonb(l.fecha_limite)
 WHEN 'presupuesto' THEN jsonb_build_array(l.importe_base_sin_iva, l.importe_con_iva,
                                            l.importe, l.importe_tipo)
 WHEN 'tecnologia' THEN jsonb_build_array(l.tecnologia, l.ml_tech_principal)
 WHEN 'lotes' THEN (SELECT jsonb_agg(jsonb_build_array(numero, titulo, cpv, importe,
                                                       importe_tipo, fecha_limite)
                                     ORDER BY numero) FROM lotes WHERE licitacion_id = rd.id_externo)
 WHEN 'solvencia' THEN (SELECT jsonb_agg(jsonb_build_array(lote_numero, clase, tipo_codigo,
                         descripcion, umbral_importe, moneda) ORDER BY lote_numero, orden)
                         FROM licitacion_solvencia WHERE licitacion_id = rd.id_externo)
 WHEN 'documentos' THEN (SELECT jsonb_agg(jsonb_build_array(tipo, uri, source_hash, sha256)
                          ORDER BY tipo, uri, source_hash, sha256)
                          FROM documentos WHERE licitacion_id = rd.id_externo
                          AND tipo <> 'acta' AND retirado_at IS NULL)
 WHEN 'capacidad' THEN jsonb_build_array(
    (SELECT jsonb_agg(jsonb_build_array(rol, anios, cantidad) ORDER BY rol)
     FROM organization_team_profiles WHERE organization_id = rd.organization_id),
    (SELECT jsonb_agg(jsonb_build_array(nombre, tipo, ambito, vigente_hasta) ORDER BY nombre)
     FROM organization_certifications WHERE organization_id = rd.organization_id),
    (SELECT jsonb_agg(jsonb_build_array(ejercicio, importe_eur) ORDER BY ejercicio)
     FROM organization_revenues WHERE organization_id = rd.organization_id),
    (SELECT jsonb_agg(jsonb_build_array(organo, importe_eur, anio, tecnologia, expediente_id)
                       ORDER BY organo, importe_eur, anio, tecnologia, expediente_id)
     FROM organization_references WHERE organization_id = rd.organization_id))
END)::text, 'UTF8')))
"""


class Decision(TypedDict):
    id_externo: str
    titulo: str | None
    equipo: bool
    autor_id: int | None
    creado: datetime
    motivo: str | None
    revisar_si: str | None
    cambio: bool
    accion: str | None
    hasta: datetime | None
    restaurado_at: datetime | None
    restaurado_por: int | None
    vigente: bool


def historial(*, user_id: int, organization_id: int) -> list[Decision]:
    """Decisiones propias y corporativas; detectar un cambio nunca las reabre."""
    with connect_read() as c:
        return typed_rows(
            Decision,
            rows_to_dicts(
                c.execute(
                    "SELECT rd.id_externo, l.titulo, rd.user_id IS NULL AS equipo, rd.autor_id, "
                    "rd.created_at AS creado, rd.motivo, rd.revisar_si, rd.accion, rd.hasta, "
                    "rd.restaurado_at, rd.restaurado_por, "
                    f"({VIGENTE_SQL}) AS vigente, "
                    f"({VIGENTE_SQL} AND rd.revisar_si IS NOT NULL "
                    f"AND rd.foto IS DISTINCT FROM ({_FOTO})) AS cambio "
                    "FROM radar_dismissals rd LEFT JOIN licitaciones l ON l.id_externo = rd.id_externo "
                    f"WHERE {VISIBLE_SQL} ORDER BY rd.created_at DESC, rd.id DESC",
                    (user_id, organization_id),
                )
            ),
        )


def add(
    id_externo: str,
    *,
    score: int | None = None,
    banda: str | None = None,
    hasta: str | None = None,
    accion: str | None = None,
    organization_id: int | None = None,
    desglose: dict[str, float] | None = None,
    user_id: int,
    equipo: bool = False,
    motivo: str | None = None,
    revisar_si: str | None = None,
) -> FollowRow | None:
    """Marca una licitación como descartada por el usuario.

    ``score`` y ``banda`` son la puntuación que el usuario tenía **delante** al
    descartar, no la de ahora. Se guardan porque son irrecuperables: el score se
    calcula en vivo sobre el universo del día y los pesos del perfil, así que
    preguntárselo mañana al motor daría otro número (revisión ``v93``). Son
    opcionales para que un cliente que no los mande siga pudiendo descartar: el
    triaje no puede depender de la telemetría.

    ``hasta`` (ISO-8601) y ``accion`` implementan silenciar y posponer (F5.6).

    ``desglose`` (``v169``) es el desglose por dimensión de ese mismo score, con
    la forma de ``pursuits.desglose_al_abrir``: es lo que deja a la propuesta
    de pesos comparar lo que se descarta con lo que se abre. Igual que el score,
    solo se escribe la primera vez.

    **Aquí sí se reescribe** una fila existente, al revés que el ``DO NOTHING``
    original. El motivo del ``DO NOTHING`` era conservar el score del primer
    descarte —la puntuación que motivó la decisión— y eso se mantiene:
    ``score`` y ``banda`` sólo se escriben si la fila no los tenía
    (``COALESCE`` sobre el valor viejo). Una decisión temporal admite otra
    fecha. Para pasar de definitiva a temporal hay que restaurar primero.

    El equipo decide una sola vez. Para cambiar una decisión justificada
    primero se restaura: un segundo POST no puede borrar el motivo ni el aviso.
    """
    # Mismo serializador que `pursuits.desglose_al_abrir`
    # (`services/pursuits.py::_serializar_desglose`): las dos columnas se leen
    # con el mismo código.
    desglose_json = json.dumps(desglose, ensure_ascii=False, sort_keys=True) if desglose else None
    propietario = None if equipo else user_id
    with connect() as c:
        vigente = c.execute(
            "INSERT INTO radar_dismissals "
            "  (user_key, user_id, id_externo, score, banda, hasta, accion, organization_id, "
            "   desglose, autor_id, motivo, revisar_si, foto) "
            "SELECT clave_legada_de_usuario(%s), %s, rd.id_externo, %s, %s, %s, %s, "
            f"rd.organization_id, %s, %s, %s, rd.revisar_si, {_FOTO} "
            "FROM (VALUES (%s::text, %s::int, %s::text)) rd(id_externo, organization_id, revisar_si) "
            "LEFT JOIN licitaciones l ON l.id_externo = rd.id_externo "
            "ON CONFLICT (user_id, organization_id, id_externo) WHERE restaurado_at IS NULL "
            "DO UPDATE SET "
            "  score = COALESCE(radar_dismissals.score, EXCLUDED.score), "
            "  banda = COALESCE(radar_dismissals.banda, EXCLUDED.banda), "
            "  desglose = COALESCE(radar_dismissals.desglose, EXCLUDED.desglose), "
            "  hasta = EXCLUDED.hasta, accion = EXCLUDED.accion, "
            "  motivo = COALESCE(radar_dismissals.motivo, EXCLUDED.motivo), "
            "  revisar_si = COALESCE(radar_dismissals.revisar_si, EXCLUDED.revisar_si), "
            "  foto = CASE WHEN radar_dismissals.revisar_si IS NULL THEN EXCLUDED.foto "
            "              ELSE radar_dismissals.foto END "
            "WHERE (radar_dismissals.user_id IS NOT NULL OR "
            " (radar_dismissals.motivo = EXCLUDED.motivo AND "
            " radar_dismissals.revisar_si IS NOT DISTINCT FROM EXCLUDED.revisar_si)) "
            "AND (radar_dismissals.hasta IS NOT NULL OR EXCLUDED.hasta IS NULL) RETURNING id",
            (
                propietario,
                propietario,
                score,
                banda,
                hasta,
                accion,
                desglose_json,
                user_id,
                motivo,
                id_externo,
                organization_id,
                revisar_si,
            ),
        ).fetchone()
        if not vigente:
            return None
        # La tabla histórica admite organizaciones ya desaparecidas; follows tiene FK.
        c.execute("SAVEPOINT copia_radar")
        try:
            return follows.sincronizar_descarte(c, propietario, organization_id, id_externo, hasta)
        except ForeignKeyViolation:
            c.execute("ROLLBACK TO SAVEPOINT copia_radar")
            if equipo or follows.lectura_desde_follows():
                raise
            return None


def remove(
    id_externo: str, *, user_id: int, organization_id: int | None = None, equipo: bool = False
) -> bool:
    """Cierra solo la decisión solicitada. Sin ámbito, no adivina entre dos."""
    propietario = None if equipo else user_id
    with connect() as c:
        if organization_id is None:
            if equipo:
                return False
            filas = c.execute(
                "SELECT organization_id FROM radar_dismissals WHERE user_id = %s "
                "AND id_externo = %s AND restaurado_at IS NULL LIMIT 2",
                (user_id, id_externo),
            ).fetchall()
            if len(filas) != 1:
                return False
            organization_id = filas[0][0]
        params = (propietario, organization_id, id_externo)
        cerrada = c.execute(
            "UPDATE radar_dismissals SET restaurado_at = now(), restaurado_por = %s "
            "WHERE user_id IS NOT DISTINCT FROM %s AND organization_id IS NOT DISTINCT FROM %s "
            "AND id_externo = %s AND restaurado_at IS NULL RETURNING id",
            (user_id, *params),
        ).fetchone()
        puntero = c.execute(
            "DELETE FROM follows WHERE target_type = 'licitacion' AND kind = 'descartar' "
            "AND user_id IS NOT DISTINCT FROM %s AND organization_id IS NOT DISTINCT FROM %s "
            "AND target_id = %s AND visibility = %s",
            (*params, "organization" if equipo else "private"),
        )
        return bool(cerrada or puntero.rowcount > 0)


def delete_all_for_user(user_key: str, *, user_id: int | None = None) -> int:
    """Borra todos los descartes del usuario, vigentes o caducados (GDPR).

    Son dato personal (ADR-030 §D) y se van con la persona. Devuelve filas
    borradas.
    """
    with connect() as c:
        if user_id is not None:
            for columna in ("autor_id", "restaurado_por"):
                c.execute(
                    f"UPDATE radar_dismissals SET {columna} = NULL WHERE {columna} = %s "
                    "AND user_id IS NULL",
                    (user_id,),
                )
        cur = c.execute(
            f"DELETE FROM radar_dismissals WHERE {_IDENT}",
            (user_id, user_key, user_id),
        )
        return int(cur.rowcount)


def descartado_el(
    id_externo: str, *, user_id: int, organization_ids: Sequence[int]
) -> datetime | None:
    """Cuándo lo descartó esa persona o su equipo, si el descarte sigue en pie.

    Sin el motivo: para soporte basta la fecha, y el texto es de quien lo escribió.
    """
    with connect_read() as c:
        fila = c.execute(
            "SELECT MAX(rd.created_at) FROM radar_dismissals rd WHERE rd.id_externo = %s "
            "AND (rd.user_id = %s OR (rd.user_id IS NULL AND rd.organization_id = ANY(%s))) "
            f"AND {VIGENTE_SQL}",
            (id_externo, user_id, list(organization_ids)),
        ).fetchone()
    return fila[0] if fila else None


def list_ids(*, user_id: int, organization_id: int | None = None) -> list[str]:
    """``id_externo`` descartados **y vigentes**, recientes primero.

    Un descarte caducado no se borra: se deja de aplicar. Conservarlo es lo que
    permite responder «esto ya lo silenciaste dos veces» y lo que hace que la
    reaparición sea un hecho observable en la tabla y no un borrado que nadie
    puede auditar. La limpieza, si algún día hace falta, es retención — no
    lectura.

    Con ``FOLLOWS_LECTURA`` encendido la pertenencia sale de ``follows``
    (ADR-031 §B, fase 2): los ids de :func:`list_detalle`, que ya lee de allí.
    """
    filas = list_detalle(user_id=user_id, organization_id=organization_id)
    return list(dict.fromkeys(d["id_externo"] for d in filas))


def list_detalle(*, user_id: int, organization_id: int | None = None) -> list[DescarteVigente]:
    """Los descartes vigentes con su fecha y acción, para pintarlos.

    El Radar necesita distinguir «silenciada hasta el 6 de octubre» de
    «descartada», y con :func:`list_ids` no puede: sólo devuelve ids.

    Sin organización, solo lo propio de todas las organizaciones.

    Con ``FOLLOWS_LECTURA`` encendido, qué está descartado y hasta cuándo lo
    decide ``follows``; esta tabla sólo aporta acción, score y banda (ver
    :func:`db.repositories.follows.descartes_desde_follows`).
    """
    if follows.lectura_desde_follows():
        return follows.descartes_desde_follows(user_id=user_id, organization_id=organization_id)
    alcance = VISIBLE_SQL if organization_id is not None else "rd.user_id = %s"
    with connect_read() as c:
        cur = c.execute(
            "SELECT id_externo, hasta, accion, score, banda FROM radar_dismissals rd "
            f"WHERE {alcance} AND {VIGENTE_SQL} ORDER BY created_at DESC",
            (user_id, organization_id) if organization_id is not None else (user_id,),
        )
        return follows.a_descartes(cur.fetchall())


def exportar_de_usuario(user_id: int, *, limit: int) -> list[dict[str, object]]:
    """Descartes del usuario con su motivo (RGPD Art. 15/20), también los ya cerrados.

    Incluye las decisiones de equipo que firmó: no tienen dueño (``user_id``
    nulo), pero el motivo lo escribió él. De las que firmó un compañero
    salen solo las que el usuario restauró, sin el contenido, que no es suyo. De
    un equipo que ya dejó queda la constancia de que decidió, no el contenido
    (ver ``PursuitRepository.export_personal_data``).
    """
    suya = "(rd.user_id IS NOT NULL OR COALESCE(rd.autor_id = yo.id, FALSE))"
    legible = (
        f"CASE WHEN rd.user_id IS NOT NULL OR ({suya} AND EXISTS (SELECT 1 "
        "FROM organization_memberships m WHERE m.organization_id = rd.organization_id "
        "AND m.user_id = yo.id AND m.status = 'active')) THEN rd.{0} END AS {0}"
    )
    contenido = ("motivo", "revisar_si", "score", "banda", "desglose")
    columnas = ", ".join(legible.format(c) for c in contenido)
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(
                "SELECT rd.id_externo, rd.organization_id, rd.user_id IS NULL AS equipo, "
                f"{suya} AS decidido_por_mi, "
                "COALESCE(rd.restaurado_por = yo.id, FALSE) AS restaurado_por_mi, "
                f"rd.accion, rd.hasta, rd.created_at, rd.restaurado_at, {columnas} "
                "FROM radar_dismissals rd CROSS JOIN (VALUES (%s::int)) yo(id) "
                "WHERE rd.user_id = yo.id "
                "OR (rd.user_id IS NULL AND yo.id IN (rd.autor_id, rd.restaurado_por)) "
                "ORDER BY rd.id DESC LIMIT %s",
                (user_id, limit),
            )
        )
    return [
        {k: v.isoformat() if isinstance(v, datetime) else v for k, v in fila.items()}
        for fila in filas
    ]


class PospuestoVencido(TypedDict):
    """Un aplazamiento vencido pendiente de aviso (:func:`pospuestos_vencidos`)."""

    id_externo: str
    hasta: str | None
    organization_id: int | None
    user_id: int


def pospuestos_vencidos(*, desde_iso: str) -> list[PospuestoVencido]:
    """Aplazamientos que han vencido desde ``desde_iso`` y aún no se avisaron.

    Es lo que consume el job de recordatorios (F5.6: «el recordatorio llega
    como alerta en la fecha elegida»). Se acota por ventana inferior y no se
    marca nada aquí: la idempotencia la da la identidad única de
    ``user_notifications`` (``user_id``, ``licitacion_id``, ``type``), igual
    que en el resto de productores de alertas. Sin esa ventana, cada pasada
    del job recorrería todos los aplazamientos vencidos de la historia para
    que el ``ON CONFLICT`` los descartara uno a uno.

    Sólo ``accion = 'posponer'``: silenciar es «no me lo enseñes», y avisar de
    que ha vuelto a la bandeja sería exactamente lo contrario de lo que el
    usuario pidió.
    """
    with connect_read() as c:
        cur = c.execute(
            "SELECT id_externo, hasta, organization_id, user_id "
            "FROM radar_dismissals "
            "WHERE accion = 'posponer' AND hasta IS NOT NULL AND restaurado_at IS NULL "
            "  AND hasta <= now() AND hasta >= %s "
            "ORDER BY hasta",
            (desde_iso,),
        )
        return [
            {
                "id_externo": str(row[0]),
                "hasta": row[1].isoformat() if row[1] is not None else None,
                "organization_id": int(row[2]) if row[2] is not None else None,
                # Solo se permiten aplazamientos personales.
                "user_id": int(row[3]),
            }
            for row in cur.fetchall()
        ]


def descartes_por_banda(organization_id: int) -> dict[str, int]:
    """Decisiones permanentes con banda conocida, sin silencios ni aplazamientos."""
    with connect_read() as c:
        rows = c.execute(
            "SELECT banda, count(*) FROM radar_dismissals WHERE organization_id = %s "
            "AND restaurado_at IS NULL AND accion IS NULL AND hasta IS NULL "
            "AND banda IS NOT NULL GROUP BY banda",
            (organization_id,),
        )
        return {str(banda): int(n) for banda, n in rows.fetchall()}


def descartes_con_desglose(
    organization_id: int, *, causas_retirada: Sequence[str] = (), limit: int = 2000
) -> list[str]:
    """Desgloses (JSON) de los descartes permanentes hechos desde la organización.

    Es parte del lado «no encaja» de la propuesta de pesos por triaje
    (``services/pursuits_pesos.py::get_weights_proposal``); el resto son las
    oportunidades retiradas por una de ``causas_retirada``, y por eso se deja
    fuera el descarte de una licitación que ya cuenta como retirada.

    Solo ``accion IS NULL`` —el descarte de siempre—: silenciar es «ahora no» y
    posponer es trabajo aplazado, y ninguno de los dos dice que la licitación no
    encaje. Solo las filas con ``organization_id`` y desglose: las anteriores a
    ``v169`` no lo tienen y no se pueden reconstruir. Los más recientes primero,
    para que el tope se quede con el triaje de ahora.
    """
    with connect_read() as c:
        cur = c.execute(
            "SELECT rd.desglose FROM radar_dismissals rd "
            "WHERE rd.organization_id = %s AND rd.restaurado_at IS NULL AND rd.accion IS NULL "
            "AND rd.hasta IS NULL AND rd.desglose IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM pursuits p "
            "WHERE p.organization_id = rd.organization_id AND p.licitacion_id = rd.id_externo "
            "AND p.status = 'withdrawn' AND p.outcome_reason_code = ANY(%s) "
            "AND p.desglose_al_abrir IS NOT NULL) "
            "ORDER BY rd.created_at DESC LIMIT %s",
            (organization_id, list(causas_retirada), max(1, min(int(limit), 20000))),
        )
        return [str(row[0]) for row in cur.fetchall()]
