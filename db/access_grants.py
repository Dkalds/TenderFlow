"""Persistencia de concesiones dinámicas de acceso OAuth.

Conceder y revocar escriben su fila de ``audit_log`` en la misma transacción
(ADR-039): si la auditoría no se puede escribir, la operación no ocurre. Olvidar
a quien cierra su cuenta no la espera.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from typing import Literal, TypedDict, cast

from db.audit import contar_en_24h, log_event, registrar_evento
from db.connection import _PgConnAdapter
from db.database import connect, connect_read, now_utc_iso
from db.mcp_oauth import revocar_de_usuario_en
from db.repositories import push_subscriptions
from db.repositories.base import rows_to_dicts, typed_rows
from shared.audit_events import (
    ACCESS_GRANT_GRANTED,
    ACCESS_GRANT_REVOKED,
    SOLICITUD_ACCESO_ESTADO,
)
from shared.auth_core import oauth_email_allowed, oauth_email_parts
from shared.concesiones_acceso import AccessGrantKind as AccessGrantKind
from shared.concesiones_acceso import ConcesionInvalida as ConcesionInvalida
from shared.concesiones_acceso import validar_concesion


class AccessGrant(TypedDict):
    id: int
    kind: AccessGrantKind
    value: str
    active: bool
    granted_by: int | None
    #: ``auto:<regla>`` si la concedió una regla y no una persona (v216).
    granted_by_rule: str | None
    created_at: str
    updated_at: str
    revoked_at: str | None


class AccessGrantListado(AccessGrant):
    """Una concesión tal como se lista: con el nombre de quien la concedió."""

    granted_by_name: str | None


class GrantedAccessRequest(TypedDict):
    grant: AccessGrant
    email: str
    previous_state: str


#: Lo que una persona ya decidió sobre alguien y dar el acceso desharía sin avisar.
DecisionPrevia = Literal["acceso_retirado", "cuenta_desactivada"]

#: Por qué :func:`grant_access` no ha escrito nada.
MotivoSinConceder = Literal["ya_activa", DecisionPrevia]


class _InvitadoPor(TypedDict):
    """De quién era la invitación que dio el acceso, para su auditoría."""

    organization_id: int
    #: ``None`` si la cuenta de quien invitó ya no existe.
    invited_by_user_id: int | None


class InvitacionSinAceptar(TypedDict):
    id: int
    email: str
    organization_id: int
    organization_name: str
    invited_by_name: str | None
    created_at: datetime
    expires_at: datetime
    caducada: bool
    decision_previa: DecisionPrevia | None


#: Qué hizo una regla con una solicitud o con un invitado. En las dos primeras la
#: persona entra; ``no_pendiente`` es que ya no hay nada que resolver; las demás
#: la dejan esperando a que decida alguien.
ResolucionPorRegla = Literal["concedida", "ya_entraba", "no_pendiente", "decision_previa", "tope"]

#: Orden que espera :func:`_row_to_grant`.
_COLUMNAS = (
    "id, kind, value, active, granted_by, created_at, updated_at, revoked_at, granted_by_rule"
)

#: La primera sentencia de quien concede, persona o regla, y de quien revoca: sin él,
#: dos trabajos pasarían un tope a la vez, una regla se apropiaría de lo que una
#: persona está concediendo en ese momento, y dos revocaciones simultáneas verían
#: cada una viva la concesión de la otra y no echarían a nadie.
_UNA_CONCESION_A_LA_VEZ = "SELECT pg_advisory_xact_lock(hashtext('acceso_por_regla'))"

#: Una concesión mal escrita se guardaría igual y no dejaría entrar a nadie.
_DOMINIO = r"[\w-]+(\.[\w-]+)+"

#: `ana+x@` y `ana@` son el mismo buzón: comparada la dirección tal cual, a quien se
#: le quitó el acceso le bastaba pedirlo otra vez con una etiqueta.
_BUZON = "regexp_replace(lower({}), '[+][^@]*@', '@')"

#: Expresión SQL con la :data:`DecisionPrevia` sobre ``{kind}`` y ``{valor}``, o NULL.
#: Un dominio solo casa con su propia concesión: ``users.email`` siempre lleva la «@».
_DECISION_PREVIA = (
    "CASE WHEN EXISTS (SELECT 1 FROM users WHERE deactivated_at IS NOT NULL "
    f"  AND {_BUZON.format('users.email')} = {_BUZON.format('{valor}')}) "
    "THEN 'cuenta_desactivada' "
    "WHEN EXISTS (SELECT 1 FROM access_grants WHERE active = FALSE AND kind = {kind} "
    f"  AND {_BUZON.format('value')} = {_BUZON.format('{valor}')}) "
    "THEN 'acceso_retirado' END"
)


def normalize_grant(kind: AccessGrantKind, value: str) -> str:
    normalized = value.strip().lower()
    if kind == "domain":
        normalized = normalized.removeprefix("@")
    if kind == "email" and not re.fullmatch(rf"[^@\s]+@{_DOMINIO}", normalized):
        raise ConcesionInvalida("El email de la concesión no es una dirección válida.")
    if kind == "domain" and not re.fullmatch(_DOMINIO, normalized):
        raise ConcesionInvalida("El dominio de la concesión no es válido.")
    return normalized


def _valor_concedible(kind: AccessGrantKind, value: str) -> str:
    """Valor normalizado de una concesión que sí se puede escribir.

    El criterio de qué no se concede (hoy: el dominio de un proveedor de correo
    público) vive en ``shared/concesiones_acceso.py``; aquí solo se le pregunta.
    Se le pregunta en la función que escribe, y no en la ruta, para que ningún
    llamador pueda saltárselo.
    """
    normalized = normalize_grant(kind, value)
    validar_concesion(kind, normalized)
    return normalized


def is_access_granted(email: str) -> bool:
    partes = oauth_email_parts(email)
    if partes is None:
        # Sin forma de dirección no hay nada que buscar: ni como email ni,
        # sobre todo, como dominio.
        return False
    with connect_read() as connection:
        return _concedido(connection, *partes)


def _concedido(connection: _PgConnAdapter, normalized: str, domain: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM access_grants "
        "WHERE active = TRUE AND ((kind = 'email' AND value = %s) "
        "OR (kind = 'domain' AND value = %s)) LIMIT 1",
        (normalized, domain),
    ).fetchone()
    return row is not None


def concedido_por_regla(email: str) -> bool:
    """¿Esta dirección entra porque la concedió una regla y no una persona?"""
    partes = oauth_email_parts(email)
    if partes is None:
        return False
    with connect_read() as connection:
        fila = connection.execute(
            "SELECT 1 FROM access_grants WHERE kind = 'email' AND value = %s "
            "AND active = TRUE AND granted_by_rule IS NOT NULL",
            (partes[0],),
        ).fetchone()
    return fila is not None


def grant_access_request(
    solicitud_id: int,
    kind: AccessGrantKind,
    *,
    granted_by: int | None,
) -> GrantedAccessRequest | None:
    """Concede y marca la solicitud atendida en una única transacción.

    La auditoría del cambio de estado y de la concesión va en esa misma
    transacción (ADR-039), con ``granted_by`` como actor. Lanza :class:`ConcesionInvalida` si la solicitud no da para esa concesión
    (su correo no tiene forma de dirección, o el dominio no es concedible). La
    transacción se deshace entera: ni concesión ni cambio de estado.
    """
    with connect() as connection:
        connection.execute(_UNA_CONCESION_A_LA_VEZ)
        request_row = connection.execute(
            "SELECT email, estado FROM solicitudes_acceso WHERE id = %s FOR UPDATE",
            (solicitud_id,),
        ).fetchone()
        if request_row is None:
            return None
        email = str(request_row[0]).strip().lower()
        previous_state = str(request_row[1])
        partes = oauth_email_parts(email)
        if partes is None:
            # El dominio se deriva de la dirección: de una que no lo es no se
            # saca ninguno («lo que va tras el último @» sería el de otro).
            raise ConcesionInvalida("El email de la solicitud no es una dirección válida.")
        value = _valor_concedible(kind, partes[0] if kind == "email" else partes[1])
        grant = _conceder(connection, solicitud_id, kind, value, granted_by=granted_by)
    return GrantedAccessRequest(
        grant=grant,
        email=email,
        previous_state=previous_state,
    )


def grant_access(
    kind: AccessGrantKind, value: str, *, granted_by: int | None, volver_a_conceder: bool = False
) -> AccessGrant | MotivoSinConceder:
    """Concede sin partir de una solicitud, con la misma validación y auditoría (ADR-039).

    La solicitud pendiente de esa misma dirección queda atendida. Las de un
    dominio que se concede, no: a quien las envió nadie le ha escrito todavía.

    Devuelve el motivo, sin escribir nada, si esa concesión ya estaba viva, si la
    cuenta está desactivada o si el acceso se retiró. Esto último lo salta
    ``volver_a_conceder``: devolverlo tiene que ser a propósito.
    """
    value = _valor_concedible(kind, value)
    with connect() as connection:
        connection.execute(_UNA_CONCESION_A_LA_VEZ)
        fila = connection.execute(
            f"SELECT {_DECISION_PREVIA.format(kind='%(kind)s', valor='%(valor)s')}, "
            "EXISTS (SELECT 1 FROM access_grants "
            "WHERE kind = %(kind)s AND value = %(valor)s AND active = TRUE)",
            {"kind": kind, "valor": value},
        ).fetchone()
        previa, viva = fila if fila is not None else (None, False)
        if previa == "cuenta_desactivada":
            return "cuenta_desactivada"
        if viva:
            return "ya_activa"
        if previa == "acceso_retirado" and not volver_a_conceder:
            return "acceso_retirado"
        solicitud_id = _solicitud_pendiente(connection, value)
        return _conceder(connection, solicitud_id, kind, value, granted_by=granted_by)


def _solicitud_pendiente(connection: _PgConnAdapter, value: str) -> int | None:
    """La solicitud que esa concesión atiende, bloqueada.

    Un dominio nunca casa: ``email`` siempre lleva la «@».
    """
    fila = connection.execute(
        "SELECT id FROM solicitudes_acceso "
        "WHERE lower(email) = %s AND estado = 'pendiente' FOR UPDATE",
        (value,),
    ).fetchone()
    return int(fila[0]) if fila is not None else None


def _conceder(
    connection: _PgConnAdapter,
    solicitud_id: int | None,
    kind: AccessGrantKind,
    value: str,
    *,
    granted_by: int | None = None,
    regla: str | None = None,
    invitado_por: _InvitadoPor | None = None,
) -> AccessGrant:
    """Escribe la concesión, atiende la solicitud si la hay y lo audita todo.

    El único camino de concesión, sea de una persona (``granted_by``) o de una
    regla (``regla``, ``auto:<nombre>``). Volver a conceder a mano lo que
    concedió una regla la deja a nombre de la persona. ``invitado_por`` solo va a
    la auditoría.
    """
    grant_row = connection.execute(
        "INSERT INTO access_grants (kind, value, active, granted_by, granted_by_rule) "
        "VALUES (%s, %s, TRUE, %s, %s) "
        "ON CONFLICT(kind, value) DO UPDATE SET "
        "active = TRUE, granted_by = excluded.granted_by, "
        "granted_by_rule = excluded.granted_by_rule, "
        "updated_at = NOW(), revoked_at = NULL "
        f"RETURNING {_COLUMNAS}",
        (kind, value, granted_by, regla),
    ).fetchone()
    if grant_row is None:
        raise RuntimeError("No se pudo persistir la concesión")
    grant = _row_to_grant(grant_row)
    if solicitud_id is not None:
        _atender(connection, solicitud_id, granted_by=granted_by, regla=regla)
    registrar_evento(
        connection,
        event_type=ACCESS_GRANT_GRANTED,
        user_id=granted_by,
        actor=regla or "",
        resource=f"access_grant:{grant['id']}",
        detail={"kind": grant["kind"], **(invitado_por or {})},
    )
    return grant


def _atender(
    connection: _PgConnAdapter, solicitud_id: int, *, granted_by: int | None, regla: str | None
) -> None:
    connection.execute(
        "UPDATE solicitudes_acceso SET estado = 'atendida' WHERE id = %s", (solicitud_id,)
    )
    registrar_evento(
        connection,
        event_type=SOLICITUD_ACCESO_ESTADO,
        user_id=granted_by,
        actor=regla or "",
        resource=f"solicitud_acceso:{solicitud_id}",
        detail="atendida",
    )


def resolver_por_regla(
    solicitud_id: int,
    *,
    regla: str,
    ya_entra: bool,
    max_diarias: int,
    max_por_dominio: int,
) -> ResolucionPorRegla:
    """Concede **solo la dirección** de una solicitud pendiente, sin persona delante.

    La regla de quién la merece la aplica ``services/concesion_automatica.py``;
    aquí va lo que tiene que ser atómico con la escritura:

    - una decisión humana anterior en contra (concesión revocada, solicitud
      descartada o cuenta desactivada) no se deshace nunca;
    - ``ya_entra`` (dominio concedido, lista estática) solo atiende la solicitud;
    - los topes de 24 horas, contados y escritos bajo el mismo advisory lock,
      para que dos consumidores no los pasen a la vez. Cada regla gasta los suyos.
    """
    with connect() as connection:
        connection.execute(_UNA_CONCESION_A_LA_VEZ)
        fila = connection.execute(
            "SELECT email FROM solicitudes_acceso "
            "WHERE id = %s AND estado = 'pendiente' FOR UPDATE",
            (solicitud_id,),
        ).fetchone()
        partes = oauth_email_parts(str(fila[0])) if fila is not None else None
        if partes is None:
            return "no_pendiente"
        email, dominio = partes
        if _hay_decision_en_contra(connection, email, dominio):
            return "decision_previa"
        if ya_entra:
            _atender(connection, solicitud_id, granted_by=None, regla=regla)
            return "ya_entraba"
        total, del_dominio = _concedidas_en_24h(connection, regla, dominio)
        if total >= max_diarias or del_dominio >= max_por_dominio:
            return "tope"
        _conceder(
            connection,
            solicitud_id,
            "email",
            _valor_concedible("email", email),
            regla=regla,
        )
    return "concedida"


def conceder_invitado_por_regla(
    invitacion_id: int,
    *,
    regla: str,
    max_diarias: int,
    max_por_organizacion: int,
    max_por_dominio: int,
) -> ResolucionPorRegla:
    """Concede **solo la dirección** de una invitación viva, sin persona delante.

    Lo mismo que :func:`resolver_por_regla` —nunca contra una decisión humana,
    topes bajo el mismo lock, auditoría dentro— para quien invitó un equipo. La
    invitación queda bloqueada: retirada mientras tanto, no concede nada. Si esa
    dirección tenía una solicitud pendiente, queda atendida.

    ``max_por_organizacion`` vale también para la persona que invita, sume los
    equipos que sume: si no, bastaba con crear otra organización.
    """
    with connect() as connection:
        connection.execute(_UNA_CONCESION_A_LA_VEZ)
        fila = connection.execute(
            "SELECT i.email, i.organization_id, i.invited_by_user_id, "
            "EXISTS (SELECT 1 FROM access_grants g WHERE g.active = TRUE "
            "  AND ((g.kind = 'email' AND g.value = lower(i.email)) "
            "  OR (g.kind = 'domain' AND g.value = split_part(lower(i.email), '@', 2)))) "
            "FROM organization_invitations i WHERE i.id = %s AND i.accepted_at IS NULL "
            "AND i.revoked_at IS NULL AND i.expires_at > NOW() FOR UPDATE OF i",
            (invitacion_id,),
        ).fetchone()
        partes = oauth_email_parts(str(fila[0])) if fila is not None else None
        if fila is None or partes is None:
            return "no_pendiente"
        email, dominio = partes
        if fila[3]:
            # Otro equipo, o una persona, se lo dio mientras el trabajo esperaba.
            return "ya_entraba"
        # Antes de mirar las decisiones: si alguien la está descartando, espera a verlo.
        solicitud_id = _solicitud_pendiente(connection, email)
        if _hay_decision_en_contra(connection, email, dominio):
            return "decision_previa"
        invitado_por = _InvitadoPor(organization_id=int(fila[1]), invited_by_user_id=fila[2])
        total, del_dominio = _concedidas_en_24h(connection, regla, dominio)
        if (
            total >= max_diarias
            or del_dominio >= max_por_dominio
            or _por_sus_invitaciones_en_24h(connection, regla, invitado_por) >= max_por_organizacion
        ):
            return "tope"
        _conceder(
            connection,
            solicitud_id,
            "email",
            _valor_concedible("email", email),
            regla=regla,
            invitado_por=invitado_por,
        )
    return "concedida"


def _concedidas_en_24h(connection: _PgConnAdapter, regla: str, dominio: str) -> tuple[int, int]:
    """Cuántas concedió ``regla`` en un día: en total y a ``dominio``."""
    fila = connection.execute(
        "SELECT count(*), count(*) FILTER (WHERE split_part(value, '@', 2) = %s) "
        "FROM access_grants WHERE granted_by_rule = %s "
        "AND created_at >= NOW() - INTERVAL '24 hours'",
        (dominio, regla),
    ).fetchone()
    if fila is None:
        raise RuntimeError("No se pudieron contar las concesiones de la regla")
    return int(fila[0]), int(fila[1])


def _por_sus_invitaciones_en_24h(
    connection: _PgConnAdapter, regla: str, invitado_por: _InvitadoPor
) -> int:
    """Cuántas concedió ``regla`` en un día por ese equipo o por esa persona, lo que sea más.

    Sale de la auditoría de cada concesión (:func:`_conceder`), que sigue ahí
    cuando se borra la organización o la cuenta del invitado; sus invitaciones, no.
    """
    return max(
        contar_en_24h(
            connection, event_type=ACCESS_GRANT_GRANTED, actor=regla, detail={clave: valor}
        )
        for clave, valor in invitado_por.items()
        if valor is not None
    )


def _hay_decision_en_contra(connection: _PgConnAdapter, email: str, dominio: str) -> bool:
    fila = connection.execute(
        "SELECT EXISTS (SELECT 1 FROM access_grants WHERE active = FALSE "
        f"  AND ((kind = 'email' AND {_BUZON.format('value')} = {_BUZON.format('%(email)s')}) "
        "    OR (kind = 'domain' AND value = %(dominio)s))) "
        "OR EXISTS (SELECT 1 FROM solicitudes_acceso WHERE estado = 'descartada' "
        f"  AND {_BUZON.format('email')} = {_BUZON.format('%(email)s')}) "
        "OR EXISTS (SELECT 1 FROM users WHERE deactivated_at IS NOT NULL "
        f"  AND {_BUZON.format('email')} = {_BUZON.format('%(email)s')})",
        {"email": email, "dominio": dominio},
    ).fetchone()
    return fila is None or bool(fila[0])


def _cerrar_a_quien_ya_no_entra(connection: _PgConnAdapter, grant: AccessGrant) -> int:
    """Cierra las sesiones y conexiones del MCP de quien entraba solo por ``grant``.

    La regla es la del login: no toca a un administrador, ni a quien sigue en la
    lista estática o en otra concesión viva. Devuelve a cuántas cuentas.

    shortcut: unas seis sentencias por cuenta, hacerlo en bloque si un dominio pasa
    de cientos. Y mira ``users.email``: a quien entra por Google o Microsoft con una
    dirección que cambió allí después del alta hay que cortarlo desde su ficha.
    """
    # Sin parámetro en la columna: solo hay dos clases y las dos son literales.
    columna = "lower(email)" if grant["kind"] == "email" else "split_part(lower(email), '@', 2)"
    cuentas = connection.execute(
        f"SELECT id, email FROM users WHERE {columna} = %s AND is_admin = 0 ORDER BY id",
        (grant["value"],),
    ).fetchall()
    cerradas = 0
    for user_id, email in cuentas:
        partes = oauth_email_parts(str(email))
        if oauth_email_allowed(str(email)) or (partes and _concedido(connection, *partes)):
            continue
        connection.execute(
            "UPDATE sessions SET revoked = 1, revoked_at = %s WHERE user_id = %s AND revoked = 0",
            (now_utc_iso(), user_id),
        )
        push_subscriptions.dar_de_baja(connection, int(user_id))
        revocar_de_usuario_en(connection, int(user_id))
        cerradas += 1
    return cerradas


def revoke_access(grant_id: int, *, revoked_by: int | None = None) -> AccessGrant | None:
    """Revoca una concesión viva, echa a quien entraba por ella y lo audita (ADR-039).

    Todo en una transacción: si algo falla, el acceso sigue dado y se puede
    repetir. ``revoked_by`` queda en la concesión (v171) y como actor del evento.
    ``None`` si no existe o ya estaba revocada: entonces no se audita nada.
    """
    with connect() as connection:
        connection.execute(_UNA_CONCESION_A_LA_VEZ)
        cursor = connection.execute(
            "UPDATE access_grants SET active = FALSE, revoked_at = NOW(), updated_at = NOW(), "
            "revoked_by = %s "
            "WHERE id = %s AND active = TRUE "
            f"RETURNING {_COLUMNAS}",
            (revoked_by, grant_id),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        grant = _row_to_grant(row)
        registrar_evento(
            connection,
            event_type=ACCESS_GRANT_REVOKED,
            user_id=revoked_by,
            resource=f"access_grant:{grant_id}",
            detail={
                "kind": grant["kind"],
                "cuentas_cerradas": _cerrar_a_quien_ya_no_entra(connection, grant),
            },
        )
    return grant


def olvidar_correo(connection: _PgConnAdapter, email: str) -> int | None:
    """Revoca la concesión de ``email`` y deja de guardar la dirección (RGPD Art. 17).

    En la transacción de quien anonimiza la cuenta. La fila se queda, sin correo,
    para que su rastro siga apuntando a algo; una concesión de dominio no es de
    nadie en concreto y no se toca.

    Devuelve el id de la que estaba viva, para :func:`anotar_olvido` tras el commit:
    el derecho al olvido no espera a la auditoría, al contrario que una revocación.
    """
    fila = connection.execute(
        "SELECT id, active FROM access_grants WHERE kind = 'email' AND value = %s FOR UPDATE",
        (email.strip().lower(),),
    ).fetchone()
    if fila is None:
        return None
    connection.execute(
        "UPDATE access_grants SET value = 'eliminada:' || id, active = FALSE, "
        "revoked_at = COALESCE(revoked_at, NOW()), updated_at = NOW() WHERE id = %s",
        (fila[0],),
    )
    return int(fila[0]) if fila[1] else None


def anotar_olvido(grant_id: int) -> None:
    """El rastro de la concesión que retiró :func:`olvidar_correo`. No lanza."""
    log_event(
        event_type=ACCESS_GRANT_REVOKED,
        resource=f"access_grant:{grant_id}",
        detail={"kind": "email", "motivo": "cuenta_anonimizada"},
    )


def exportar_de_usuario(user_id: int) -> list[dict[str, object]]:
    """La concesión hecha a la dirección de la persona, para el export RGPD."""
    with connect_read() as connection:
        cursor = connection.execute(
            "SELECT g.value, g.active, g.created_at, g.revoked_at "
            "FROM access_grants g JOIN users u ON g.value = lower(btrim(u.email)) "
            "WHERE g.kind = 'email' AND u.id = %s",
            (user_id,),
        )
        return rows_to_dicts(cursor)


def list_access_grants(*, include_inactive: bool = False) -> list[AccessGrantListado]:
    """Concesiones, vivas primero; con ``include_inactive`` también las revocadas.

    ``granted_by_name`` resuelve ``granted_by`` a un nombre legible (nombre de
    pantalla o, si no lo hay, el correo); es ``None`` si no se registró quién
    concedió o esa cuenta ya no existe. Las que vació :func:`olvidar_correo` no salen.
    """
    where = (
        "WHERE NOT starts_with(g.value, 'eliminada:')"
        if include_inactive
        else "WHERE g.active = TRUE"
    )
    with connect_read() as connection:
        rows = connection.execute(
            "SELECT g.id, g.kind, g.value, g.active, g.granted_by, g.created_at, "
            "g.updated_at, g.revoked_at, g.granted_by_rule, COALESCE(u.display_name, u.email) "
            "FROM access_grants g LEFT JOIN users u ON u.id = g.granted_by "
            f"{where} ORDER BY g.active DESC, g.updated_at DESC, g.id DESC"
        ).fetchall()
    return [
        AccessGrantListado(
            **_row_to_grant(row),
            granted_by_name=str(row[9]) if row[9] is not None else None,
        )
        for row in rows
    ]


def get_access_grant(grant_id: int) -> AccessGrant | None:
    """Una concesión, viva o revocada."""
    with connect_read() as connection:
        row = connection.execute(
            f"SELECT {_COLUMNAS} FROM access_grants WHERE id = %s", (grant_id,)
        ).fetchone()
    return _row_to_grant(row) if row is not None else None


def invitaciones_sin_aceptar(*, dias_caducadas: int) -> list[InvitacionSinAceptar]:
    """Invitaciones de todas las organizaciones que nadie ha usado: vivas y recién caducadas.

    Sin el token ni su hash. No cuenta a quien ya es del equipo: añadir a alguien
    por su cuenta no cierra la invitación que tuviera.
    """
    with connect_read() as connection:
        cursor = connection.execute(
            "SELECT i.id, i.email, i.organization_id, o.name AS organization_name, "
            "COALESCE(u.display_name, u.email) AS invited_by_name, "
            "i.created_at, i.expires_at, i.expires_at <= NOW() AS caducada, "
            f"{_DECISION_PREVIA.format(kind="'email'", valor='i.email')} AS decision_previa "
            "FROM organization_invitations i "
            "JOIN organizations o ON o.id = i.organization_id "
            "LEFT JOIN users u ON u.id = i.invited_by_user_id "
            "WHERE i.accepted_at IS NULL AND i.revoked_at IS NULL "
            "AND i.expires_at > NOW() - make_interval(days => %s) "
            "AND NOT EXISTS (SELECT 1 FROM organization_memberships m "
            "  JOIN users p ON p.id = m.user_id "
            "  WHERE m.organization_id = i.organization_id AND m.status = 'active' "
            "  AND lower(p.email) = lower(i.email)) "
            "ORDER BY caducada, i.expires_at, i.id",
            (dias_caducadas,),
        )
        return typed_rows(InvitacionSinAceptar, rows_to_dicts(cursor))


def _row_to_grant(row: Sequence[object]) -> AccessGrant:
    return AccessGrant(
        id=int(cast("int", row[0])),
        kind=cast("AccessGrantKind", row[1]),
        value=str(row[2]),
        active=bool(row[3]),
        granted_by=int(cast("int", row[4])) if row[4] is not None else None,
        created_at=str(row[5]),
        updated_at=str(row[6]),
        revoked_at=str(row[7]) if row[7] is not None else None,
        granted_by_rule=str(row[8]) if row[8] is not None else None,
    )
