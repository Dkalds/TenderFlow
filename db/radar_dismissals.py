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

Desde v129 (ADR-030 fase 2) la fila lleva ``user_id`` junto a ``user_key`` y
la lectura es dual (ver ``db/repositories/watchlist.py``). Desde v135 (fase 3)
la PK es ``(user_id, id_externo)``: :func:`add` exige ``user_id`` y es un
único upsert por esa clave. Las lecturas y :func:`remove` solo reciben
``user_id``: toda fila lo tiene, así que la mitad legacy del predicado dual no
encontraba nada más. :func:`add` sigue escribiendo la clave (la compara
``scripts/check_follows_paridad.py``) y :func:`delete_all_for_user`, el
borrado GDPR, sigue aceptándola.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final, TypedDict

from db.database import connect, connect_read

if TYPE_CHECKING:
    from db.repositories.follows import DescarteVigente

#: Predicado «este descarte sigue en pie». Se escribe una sola vez porque lo
#: comparten la lectura del Radar y la del recordatorio, y dos grafías del
#: mismo juicio es como el resumen acabó contradiciendo al Radar
#: (ver ``shared/estados.py``, mismo argumento).
VIGENTE_SQL: Final = "(hasta IS NULL OR hasta > now())"

#: Predicado de identidad dual. Parámetros: ``(user_id, user_key, user_id)``.
_IDENT = "(user_id = %s OR (user_key = %s AND (user_id IS NULL OR %s::int IS NULL)))"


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
) -> None:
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
    (``COALESCE`` sobre el valor viejo). Lo que sí manda es la **última**
    decisión de vigencia: quien silencia treinta días algo que había
    descartado, o vuelve a posponer lo que ya venció, está diciendo cuándo
    quiere volver a verlo, y un ``DO NOTHING`` lo ignoraría en silencio.

    Desde v135 (ADR-030 fase 3) la PK es ``(user_id, id_externo)``, así que
    ``user_id`` es obligatorio y un solo ``ON CONFLICT`` encuentra el descarte
    aunque se hubiera escrito bajo otra clave: ya no hace falta localizarlo
    antes por identidad dual. La columna ``user_key`` se sigue llenando —y la
    de la fila existente no se toca— mientras exista, pero ya no la pasa el
    llamador: la calcula la base con ``clave_legada_de_usuario(user_id)``
    (v181), el mismo valor que ``shared.identity.user_key_from_email`` daba al
    principal. ``follows`` va por ``user_id`` desde v181, y a
    ``user_notifications`` el recordatorio de :func:`pospuestos_vencidos` ya
    llega por ``user_id`` (v162).
    """
    # Mismo serializador que `pursuits.desglose_al_abrir`
    # (`services/pursuits.py::_serializar_desglose`): las dos columnas se leen
    # con el mismo código.
    desglose_json = json.dumps(desglose, ensure_ascii=False, sort_keys=True) if desglose else None
    with connect() as c:
        c.execute(
            "INSERT INTO radar_dismissals "
            "  (user_key, user_id, id_externo, score, banda, hasta, accion, organization_id, "
            "   desglose) "
            "VALUES (clave_legada_de_usuario(%s), %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (user_id, id_externo) DO UPDATE SET "
            "  score = COALESCE(radar_dismissals.score, EXCLUDED.score), "
            "  banda = COALESCE(radar_dismissals.banda, EXCLUDED.banda), "
            "  desglose = COALESCE(radar_dismissals.desglose, EXCLUDED.desglose), "
            "  hasta = EXCLUDED.hasta, "
            "  accion = EXCLUDED.accion, "
            "  organization_id = COALESCE("
            "    EXCLUDED.organization_id, radar_dismissals.organization_id)",
            (
                user_id,
                user_id,
                id_externo,
                score,
                banda,
                hasta,
                accion,
                organization_id,
                desglose_json,
            ),
        )

    # Escritura doble hacia `follows` (ADR-031 §B, fase aditiva): un descarte es
    # seguir con signo negativo, y es una de las tres tablas que alimentan la
    # unificada. Va FUERA del `with`, con la fila ya confirmada, y no lanza
    # nunca (ver `db/repositories/follows.py::registrar`): mientras `follows`
    # sea una copia, un fallo suyo no puede impedir que el usuario descarte.
    from db.repositories import follows as _follows

    if user_id is None:
        # `follows` se teclea por id (v181); sin él no hay copia que mantener.
        return
    _follows.registrar(
        user_id=user_id,
        organization_id=organization_id,
        target_type="licitacion",
        target_id=id_externo,
        kind="descartar",
        hasta=hasta,
    )


def remove(id_externo: str, *, user_id: int) -> bool:
    """Deshace un descarte. ``True`` si había algo que deshacer."""
    from db.repositories import follows as _follows

    with connect() as c:
        cur = c.execute(
            "DELETE FROM radar_dismissals WHERE user_id = %s AND id_externo = %s",
            (user_id, id_externo),
        )
        borrado = bool(cur.rowcount > 0)

    # Se limpia `follows` aunque no hubiera nada que borrar aquí: si las dos
    # tablas divergieron, esta es la ocasión de volver a cuadrarlas, y dejar un
    # descarte huérfano en `follows` sería peor que el no-op.
    _follows.olvidar(
        user_id=user_id,
        target_type="licitacion",
        target_id=id_externo,
        kind="descartar",
    )
    return borrado


def delete_all_for_user(user_key: str, *, user_id: int | None = None) -> int:
    """Borra todos los descartes del usuario, vigentes o caducados (GDPR).

    Son dato personal (ADR-030 §D) y se van con la persona. Devuelve filas
    borradas.
    """
    with connect() as c:
        cur = c.execute(
            f"DELETE FROM radar_dismissals WHERE {_IDENT}",
            (user_id, user_key, user_id),
        )
        return int(cur.rowcount)


def list_ids(*, user_id: int) -> list[str]:
    """``id_externo`` descartados **y vigentes**, recientes primero.

    Un descarte caducado no se borra: se deja de aplicar. Conservarlo es lo que
    permite responder «esto ya lo silenciaste dos veces» y lo que hace que la
    reaparición sea un hecho observable en la tabla y no un borrado que nadie
    puede auditar. La limpieza, si algún día hace falta, es retención — no
    lectura.

    Con ``FOLLOWS_LECTURA`` encendido la pertenencia sale de ``follows``
    (ADR-031 §B, fase 2): los ids de :func:`list_detalle`, que ya lee de allí.
    """
    from db.repositories import follows as _follows

    if _follows.lectura_desde_follows():
        return [d["id_externo"] for d in _follows.descartes_desde_follows(user_id=user_id)]
    with connect_read() as c:
        cur = c.execute(
            "SELECT id_externo FROM radar_dismissals "
            f"WHERE user_id = %s AND {VIGENTE_SQL} ORDER BY created_at DESC",
            (user_id,),
        )
        return [str(row[0]) for row in cur.fetchall()]


def list_detalle(*, user_id: int) -> list[DescarteVigente]:
    """Los descartes vigentes con su fecha y acción, para pintarlos.

    El Radar necesita distinguir «silenciada hasta el 6 de octubre» de
    «descartada», y con :func:`list_ids` no puede: sólo devuelve ids.

    Una fila por expediente: la PK es ``(user_id, id_externo)`` desde v135.

    Con ``FOLLOWS_LECTURA`` encendido, qué está descartado y hasta cuándo lo
    decide ``follows``; esta tabla sólo aporta acción, score y banda (ver
    :func:`db.repositories.follows.descartes_desde_follows`).
    """
    from db.repositories import follows as _follows

    if _follows.lectura_desde_follows():
        return _follows.descartes_desde_follows(user_id=user_id)
    with connect_read() as c:
        cur = c.execute(
            "SELECT id_externo, hasta, accion, score, banda FROM radar_dismissals "
            f"WHERE user_id = %s AND {VIGENTE_SQL} ORDER BY created_at DESC",
            (user_id,),
        )
        filas = cur.fetchall()
        return [
            {
                "id_externo": str(row[0]),
                "hasta": row[1].isoformat() if row[1] is not None else None,
                "accion": row[2],
                "score": row[3],
                "banda": row[4],
            }
            for row in filas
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
            "WHERE accion = 'posponer' AND hasta IS NOT NULL "
            "  AND hasta <= now() AND hasta >= %s "
            "ORDER BY hasta",
            (desde_iso,),
        )
        return [
            {
                "id_externo": str(row[0]),
                "hasta": row[1].isoformat() if row[1] is not None else None,
                "organization_id": int(row[2]) if row[2] is not None else None,
                # Parte de la PK desde v135: nunca es nulo.
                "user_id": int(row[3]),
            }
            for row in cur.fetchall()
        ]


def descartes_por_banda(organization_id: int) -> dict[str, int]:
    """Decisiones permanentes con banda conocida, sin silencios ni aplazamientos."""
    with connect_read() as c:
        rows = c.execute(
            "SELECT banda, count(*) FROM radar_dismissals WHERE organization_id = %s "
            "AND accion IS NULL AND hasta IS NULL AND banda IS NOT NULL GROUP BY banda",
            (organization_id,),
        )
        return {str(banda): int(n) for banda, n in rows.fetchall()}


def descartes_con_desglose(organization_id: int, *, limit: int = 2000) -> list[str]:
    """Desgloses (JSON) de los descartes permanentes hechos desde la organización.

    Es la mitad «no encaja» de la propuesta de pesos por triaje
    (``services/pursuits_pesos.py::get_weights_proposal``); la otra mitad son las
    oportunidades abiertas con desglose.

    Solo ``accion IS NULL`` —el descarte de siempre—: silenciar es «ahora no» y
    posponer es trabajo aplazado, y ninguno de los dos dice que la licitación no
    encaje. Solo las filas con ``organization_id`` y desglose: las anteriores a
    ``v169`` no lo tienen y no se pueden reconstruir. Los más recientes primero,
    para que el tope se quede con el triaje de ahora.
    """
    with connect_read() as c:
        cur = c.execute(
            "SELECT desglose FROM radar_dismissals "
            "WHERE organization_id = %s AND accion IS NULL AND desglose IS NOT NULL "
            "ORDER BY created_at DESC LIMIT %s",
            (organization_id, max(1, min(int(limit), 20000))),
        )
        return [str(row[0]) for row in cur.fetchall()]
