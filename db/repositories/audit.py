"""Repository para audit_log: lecturas para la API y la exportación RGPD.

La escritura y la verificación de la cadena hash viven en ``db/audit.py``
(ADR-022, «Entidades con las dos caras»).
"""

from __future__ import annotations

import json
from typing import TypedDict

from db.database import connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from observability.logging import get_logger
from shared.audit_events import API_KEY_REVOKED, AUTH_LOGIN_FAILED, FAMILIAS

log = get_logger(__name__)

#: Las familias que solo escriben las rutas de administración de la plataforma,
#: los scripts de operación (``script:<nombre>``) y las reglas automáticas
#: (``auto:<regla>``).
EVENTOS_ADMINISTRACION: frozenset[str] = frozenset().union(
    *(FAMILIAS[familia] for familia in ("user", "acceso", "email", "configuracion", "operacion"))
)

#: Predicado de identidad dual (v129). Parámetros: ``(user_id, user_key, user_id)``.
_IDENT = "(user_id = %s OR (user_key = %s AND (user_id IS NULL OR %s::int IS NULL)))"

#: ``db.audit.log_event`` antepone al detalle estos campos, separados por
#: `` | `` y siempre en cabeza; lo que sigue al último de ellos es el payload
#: libre (JSON o texto) del llamante.
_SEPARADOR = " | "
_CLAVES_ESTRUCTURADAS = frozenset({"event", "outcome", "ip", "resource"})


def descomponer_detalle(detail: str) -> dict[str, str]:
    """Separa el ``detail`` persistido en sus campos de cabecera y el payload.

    Devuelve ``event``/``outcome``/``ip``/``resource`` (los que haya) y, bajo
    ``detail``, el resto de la cadena sin tocar. Un payload que contuviera
    `` | `` no se parte: solo se consumen los prefijos reconocidos y solo
    mientras vengan seguidos desde el principio.
    """
    partes = detail.split(_SEPARADOR)
    campos: dict[str, str] = {}
    indice = len(partes)
    for posicion, parte in enumerate(partes):
        clave, separador, valor = parte.partition("=")
        if not separador or clave not in _CLAVES_ESTRUCTURADAS:
            indice = posicion
            break
        campos[clave] = valor
    campos["detail"] = _SEPARADOR.join(partes[indice:])
    return campos


def patron_recurso_organizacion(organization_id: int) -> str:
    """Regex (POSIX, sirve también en ``re``) de los eventos de una organización.

    Anclada a la **cabecera** que escribe ``db.audit.componer_detalle``
    (``event | outcome | [ip |] resource=...``): el recurso solo cuenta si ocupa
    su sitio en la cabecera. Antes bastaba un `` | resource=org:7 | `` en
    cualquier parte de ``detail`` —el nombre de una API key o de un webhook
    llega ahí— para plantar un evento en el rastro de otra organización. Los
    campos de cabecera no pueden contener ``|`` (el escritor lo quita), así que
    ``[^|]*`` no se desborda hacia el payload. Filas anteriores a la defensa del
    escritor también quedan cubiertas: el filtro no mira su payload.
    """
    return (
        r"^event=[^|]* \| outcome=[^|]* \| (ip=[^|]* \| )?"
        rf"resource=(org|organization):{int(organization_id)}( \||$)"
    )


class _FilaAuditOrganizacion(TypedDict):
    """El SELECT de :meth:`AuditRepository.list_for_organization`."""

    id: int
    user_key: str
    #: ``NULL`` en filas anteriores a v129 o con la columna aún sin migrar.
    user_id: int | None
    action: str
    detail: str
    created_at: str


class EntradaAudit(TypedDict):
    """Una entrada del rastro en la forma de ``shared.dto.AuditEntryOut``."""

    id: int
    ts: str
    event_type: str
    actor_user_id: int | None
    outcome: str
    resource: str | None
    detail: str


class _FilaAuditAdministracion(_FilaAuditOrganizacion):
    """El SELECT de :meth:`AuditRepository.list_administracion`."""

    actor: str | None


class EntradaAdministracion(EntradaAudit):
    """Una entrada del rastro de administración, con el actor ya nombrado."""

    actor: str | None


def _actor_user_id(fila: _FilaAuditOrganizacion) -> int | None:
    """Actor como ``users.id``: la columna de v129 y, si falta, la clave en texto."""
    if (user_id := fila["user_id"]) is not None:
        return int(user_id)
    clave = str(fila.get("user_key") or "")
    clave = clave.removeprefix("user:")
    return int(clave) if clave.isdigit() else None


def _proyectar_entrada(fila: _FilaAuditOrganizacion) -> EntradaAudit:
    """Forma que publica ``shared.dto.AuditEntryOut``; el DTO la valida."""
    campos = descomponer_detalle(str(fila.get("detail") or ""))
    return {
        "id": int(fila["id"]),
        "ts": str(fila["created_at"]),
        "event_type": str(fila["action"]),
        "actor_user_id": _actor_user_id(fila),
        "outcome": campos.get("outcome", ""),
        "resource": campos.get("resource"),
        "detail": campos["detail"],
    }


class FalloDeEntrada(TypedDict):
    """Un ``auth.login_failed`` de una cuenta: cuándo, por qué y por dónde entraba."""

    cuando: str
    motivo: str | None
    #: ``google`` o ``microsoft``; ``None`` si fue con contraseña.
    proveedor: str | None


class AuditRepository:
    """Acceso de lectura a la tabla ``audit_log``."""

    def fallos_de_entrada(self, user_id: int, *, limit: int) -> list[FalloDeEntrada]:
        """Los últimos intentos de entrar que se rechazaron a esa cuenta."""
        with connect_read() as c:
            filas = c.execute(
                "SELECT created_at, detail FROM audit_log "
                f"WHERE action = %s AND {_IDENT} ORDER BY id DESC LIMIT %s",
                (AUTH_LOGIN_FAILED, user_id, str(user_id), user_id, limit),
            ).fetchall()
        fallos: list[FalloDeEntrada] = []
        for cuando, detalle in filas:
            try:
                datos = json.loads(descomponer_detalle(str(detalle or ""))["detail"])
            except ValueError:
                datos = {}
            if not isinstance(datos, dict):
                datos = {}
            fallos.append(
                {
                    "cuando": str(cuando),
                    "motivo": datos.get("reason"),
                    "proveedor": datos.get("provider"),
                }
            )
        return fallos

    def export_by_user_key(
        self,
        user_key: str,
        user_id: int | None = None,
        *,
        strict: bool = False,
    ) -> list[dict[str, object]]:
        """Exporta el audit log del usuario (GDPR).

        Con ``user_id`` la lectura es dual: cubre lo escrito bajo la clave del
        correo anterior y lo que los llamadores nuevos anotan ya por id.
        Con ``strict=True`` (usado por ``GET /me/data``) propaga fallos de BD
        en lugar de devolver ``[]`` y producir un ZIP silenciosamente incompleto.
        """
        with connect_read() as c:
            try:
                cur = c.execute(
                    f"SELECT * FROM audit_log WHERE {_IDENT} ORDER BY created_at DESC LIMIT 1000",  # SELECT *: export RGPD: la fila entera es el contrato
                    (user_id, user_key, user_id),
                )
                return rows_to_dicts(cur)
            except Exception:
                # Export GDPR: con strict=True el error se propaga para abortar
                # con 503 y no entregar un archivo silenciosamente incompleto.
                log.warning("audit_export_by_user_key_failed", exc_info=True)
                if strict:
                    raise
                return []

    def export_mcp(self, user_id: int, *, limit: int) -> list[dict[str, object]]:
        """Las llamadas de la persona al MCP (GDPR). Propaga el fallo de BD.

        Solo por ``user_id``: la cadena del MCP nació con él en todas sus filas.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT * FROM mcp_audit_log WHERE user_id = %s "  # SELECT *: export RGPD: la fila entera es el contrato
                "ORDER BY id DESC LIMIT %s",
                (user_id, limit),
            )
            return rows_to_dicts(cur)

    def list_for_organization(
        self,
        organization_id: int,
        *,
        desde: str | None = None,
        hasta: str | None = None,
        cursor: tuple[str, int] | None = None,
        limit: int = 50,
    ) -> list[EntradaAudit]:
        """Rastro de una organización, del más reciente al más antiguo.

        ``audit_log`` no tiene columna de organización (no hay slot de
        migración): los eventos de organización se escriben con
        ``resource="org:<id>"`` dentro de ``detail`` (``shared/audit_events``)
        y aquí se recuperan con una regex anclada a la cabecera y a los
        separadores (:func:`patron_recurso_organizacion`), para que ``org:12`` no
        case con ``org:123`` ni un ``resource=org:12`` del payload cuente. Es un barrido por organización, no
        por usuario: quién puede pedirlo lo decide la ruta (owner/admin), y
        ``tests/test_user_key_sql_isolation.py`` lo documenta como tal.

        ``desde``/``hasta`` son ISO (``created_at`` es texto ISO en UTC, así
        que la comparación lexicográfica es la cronológica); ``hasta`` es
        exclusivo. ``cursor`` es ``(created_at, id)`` de la última fila vista.

        También casa ``resource="organization:<id>"``: es como escriben los
        pesos del go/no-go (``services/go_no_go_puntuacion.py``) y la propuesta
        de pesos aplicada (``services/pursuits_pesos.py``). Son configuración de la
        organización y quedaban fuera de su rastro; leer las dos formas recupera
        también lo ya persistido, que cambiar solo el escritor no arreglaría.
        """
        clausulas = ["detail ~ %s"]
        params: list[object] = [patron_recurso_organizacion(organization_id)]
        if desde:
            clausulas.append("created_at >= %s")
            params.append(desde)
        if hasta:
            clausulas.append("created_at < %s")
            params.append(hasta)
        if cursor is not None:
            clausulas.append("(created_at, id) < (%s, %s)")
            params.extend(cursor)
        params.append(limit)
        with connect_read() as c:
            cur = c.execute(
                "SELECT id, user_key, user_id, action, detail, created_at "
                "FROM audit_log WHERE " + " AND ".join(clausulas) + " "
                "ORDER BY created_at DESC, id DESC LIMIT %s",
                params,
            )
            filas = typed_rows(_FilaAuditOrganizacion, rows_to_dicts(cur))
        return [_proyectar_entrada(fila) for fila in filas]

    def list_administracion(
        self, *, limit: int = 50, offset: int = 0
    ) -> tuple[list[EntradaAdministracion], int]:
        """Lo que hicieron los administradores, lo último primero, y cuántas hay.

        Barrido de toda la instancia a propósito: quién puede pedirlo lo decide
        la ruta (``require_admin``). Solo entran los eventos de
        :data:`EVENTOS_ADMINISTRACION` y las claves revocadas **desde
        administración**: ``api_key.revoked`` lo escribe también quien revoca la
        suya en Ajustes, y esa es actividad de una persona, no de la instancia.

        El nombre del actor se lee de ``users`` al consultar: el registro guarda
        el id (ADR-030 §D), así que una cuenta anonimizada vuelve sin nombre. Las
        filas que solo llevan el id en ``user_key`` se resuelven igual que en
        :func:`_actor_user_id`; sin eso, un administrador vigente saldría como
        una cuenta anonimizada.
        """
        donde = "WHERE (a.action = ANY(%s) OR (a.action = %s AND a.detail LIKE %s))"
        params: tuple[object, ...] = (
            sorted(EVENTOS_ADMINISTRACION),
            API_KEY_REVOKED,
            '%"origen": "administracion"%',
        )
        with connect_read() as c:
            cur = c.execute(
                "SELECT a.id, a.user_key, a.user_id, a.action, a.detail, a.created_at, "
                "       COALESCE(NULLIF(u.display_name, ''), u.email, "
                "                substring(a.user_key FROM '^(?:script|auto):.+$')) AS actor "
                "FROM audit_log a LEFT JOIN users u ON u.id = COALESCE("
                "  a.user_id, substring(a.user_key FROM '^(?:user:)?([0-9]{1,9})$')::int) "
                f"{donde} ORDER BY a.created_at DESC, a.id DESC LIMIT %s OFFSET %s",
                (*params, limit, offset),
            )
            filas = typed_rows(_FilaAuditAdministracion, rows_to_dicts(cur))
            total = c.execute(f"SELECT COUNT(*) FROM audit_log a {donde}", params).fetchone()
        return (
            [{**_proyectar_entrada(fila), "actor": fila["actor"]} for fila in filas],
            int(total[0]) if total else 0,
        )
