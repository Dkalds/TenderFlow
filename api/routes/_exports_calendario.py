"""Calendario ICS de compromisos: contenido, enlace firmado y suscripción (Feature D)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Security,
    status,
)
from fastapi.responses import Response
from fastapi.security import APIKeyHeader

from api.auth import validate_api_key_credential
from api.concurrency import run_db
from api.routes.dual_auth import require_any_auth
from api.tenancy import resolver_organizacion
from db.audit import log_event
from db.repositories.watchlist import WatchlistRepository
from observability.logging import get_logger
from services.access_grants import acceso_oauth_permitido
from services.plazos_pliego import PLAZOS_LEGALES
from services.plazos_pursuits import hitos_pendientes
from shared.audit_events import EXPORT_CALENDAR_LINK_CREATED
from shared.dates import a_fecha, hoy_peninsular, instante_de_plazo
from shared.dto import CalendarioEnlace
from shared.export_safety import quitar_no_xml
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter()


def _ics_escape(value: str) -> str:
    """Escapa caracteres especiales segun RFC 5545 para valores de texto."""
    value = quitar_no_xml(value)  # Tampoco iCalendar admite los de control.
    value = value.replace("\\", "\\\\")
    value = value.replace(";", "\\;")
    value = value.replace(",", "\\,")
    value = value.replace("\n", "\\n")
    value = value.replace("\r", "")
    return value


def _ics_fold(line: str) -> str:
    """Aplica el folding de lineas RFC 5545 (max 75 octetos por linea)."""
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return line
    result = []
    offset = 0
    while offset < len(encoded):
        chunk = encoded[offset : offset + 75]
        result.append(chunk.decode("utf-8", errors="replace"))
        offset += 75
    return "\r\n ".join(result)


def _safe_ics_url(value: object) -> str | None:
    """Return an HTTPS URI suitable for a URL property, never a new ICS line."""
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate or any(ord(char) < 32 or ord(char) == 127 for char in candidate):
        return None
    parsed = urlsplit(candidate)
    if (
        parsed.scheme.lower() != "https"
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    return candidate


def _generate_ics(items: list[dict[str, Any]], cal_name: str = "Outvey") -> str:
    """Genera contenido ICS (iCalendar) para una lista de eventos.

    Cada item debe tener: uid, dtstart (str ISO), summary, description, url.
    """
    now = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Outvey//ES",
        f"X-WR-CALNAME:{_ics_escape(cal_name)}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for item in items:
        uid = _ics_escape(str(item.get("uid", "")))
        fecha = a_fecha(item.get("dtstart"))
        if fecha is None:
            continue
        instante = instante_de_plazo(item["dtstart"])
        summary = _ics_escape(str(item.get("summary", "")))
        description = _ics_escape(str(item.get("description", "")))
        url = _safe_ics_url(item.get("url"))

        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{now}",
            f"DTSTART:{instante:%Y%m%dT%H%M%SZ}"
            if instante
            else f"DTSTART;VALUE=DATE:{fecha:%Y%m%d}",
            f"SUMMARY:{summary}",
        ]
        if description:
            lines.append(f"DESCRIPTION:{description}")
        if url is not None:
            lines.append(f"URL:{url}")
        lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")
    return "\r\n".join(_ics_fold(ln) for ln in lines) + "\r\n"


_repo_watchlist = WatchlistRepository()


_API_KEY_OPCIONAL = APIKeyHeader(name="X-API-Key", auto_error=False)
_PREFIJO_FIRMA_CALENDARIO = b"calendario-ics:"
_MAX_EVENTOS_CALENDARIO = 2000


def _firma_calendario(user_id: int) -> str:
    """Firma HMAC del usuario para el enlace de suscripción (``kid.sig``)."""
    from shared.signing import sign

    return sign(_PREFIJO_FIRMA_CALENDARIO + str(int(user_id)).encode("ascii"))


def _verificar_firma_calendario(user_id: int, token: str) -> bool:
    from shared.signing import verify

    return verify(_PREFIJO_FIRMA_CALENDARIO + str(int(user_id)).encode("ascii"), token)


def _eventos_calendario(
    user_id: int,
    organization_id: int,
    *,
    max_events: int = _MAX_EVENTOS_CALENDARIO,
) -> list[dict[str, Any]]:
    """Eventos ICS del usuario: pursuits abiertos primero, favoritos después.

    Un expediente que es a la vez pursuit y favorito sale una sola vez, como
    pursuit: es el que lleva responsable y próxima acción.

    ``organization_id`` no es decorativa: los favoritos se leen con el mismo
    predicado de visibilidad que ``GET /watchlist/items``. Hasta 2026-09 esta
    función ejecutaba su propio SQL en la ruta, filtrando sólo por la clave
    del usuario —sin organización ni visibilidad— y lo hacía además desde
    un endpoint alcanzable con un enlace firmado de larga vida, sin sesión.

    Acotado a ``max_events`` (2000 por defecto) para evitar calendarios
    desbocados en cuentas con muchos expedientes o favoritos.
    """
    from db.repositories.pursuits import PursuitRepository

    events: list[dict[str, Any]] = []
    con_pursuit: set[str] = set()
    for row in PursuitRepository().calendar_rows(user_id):
        if len(events) >= max_events:
            break
        id_ext = str(row.get("licitacion_id", ""))
        con_pursuit.add(id_ext)
        titulo = str(row.get("titulo") or id_ext)[:200]
        url = str(row.get("url") or "")
        organizacion = str(row.get("organization_name") or "")
        pursuit_id = int(row["pursuit_id"])
        descripcion = f"Oportunidad #{pursuit_id}"
        if organizacion:
            descripcion += f" · {organizacion}"
        if row.get("fecha_limite"):
            events.append(
                {
                    "uid": f"pursuit-{pursuit_id}-plazo@tenderflow",
                    "dtstart": row["fecha_limite"],
                    "summary": f"Plazo: {titulo}",
                    "description": f"{descripcion} · Licitacion: {id_ext}",
                    "url": url,
                }
            )
        if row.get("next_action_due"):
            accion = str(row.get("next_action") or "Próxima acción")[:120]
            events.append(
                {
                    "uid": f"pursuit-{pursuit_id}-accion@tenderflow",
                    "dtstart": str(row["next_action_due"])[:10],
                    "summary": f"Acción: {accion} · {titulo}",
                    "description": f"{descripcion} · Licitacion: {id_ext}",
                    "url": url,
                }
            )
        if row.get("fecha_fin"):
            events.append(
                {
                    "uid": f"pursuit-{pursuit_id}-fin@tenderflow",
                    "dtstart": str(row["fecha_fin"])[:10],
                    "summary": f"Fin contrato: {titulo}",
                    "description": f"{descripcion} · Licitacion: {id_ext}",
                    "url": url,
                }
            )

    if len(events) < max_events:
        # Los demás plazos del pliego. Solo los que tienen fecha, y el calculado
        # lo dice en el título: en un calendario ajeno nadie ve la agenda.
        for pendiente in hitos_pendientes(hoy_peninsular(), miembro_user_id=user_id):
            if len(events) >= max_events:
                break
            fila, hito = pendiente.fila, pendiente.hito
            if hito.fecha is None:
                continue
            titulo = str(fila["titulo"] or fila["licitacion_id"])[:200]
            calculado = " (fecha calculada)" if hito.origen_fecha == "calculada" else ""
            pagina = f", página {hito.cita.page_number}" if hito.cita else ""
            origen = hito.explicacion or "Fecha escrita en el pliego."
            fuente = "Plazo legal" if hito.tipo in PLAZOS_LEGALES else f"Pliego{pagina}"
            events.append(
                {
                    "uid": f"pursuit-{fila['pursuit_id']}-hito-{hito.clave}@tenderflow",
                    "dtstart": hito.fecha.isoformat(),
                    "summary": f"{hito.nombre[:120]}{calculado}: {titulo}",
                    "description": f"Oportunidad #{fila['pursuit_id']} · "
                    f"{fila['organization_name']} · Licitacion: {fila['licitacion_id']}\n"
                    f"{fuente}: {hito.texto[:500]}\n{origen}",
                    "url": fila["url"] or "",
                }
            )

        for favorito in _repo_watchlist.calendar_items(user_id, organization_id):
            if len(events) >= max_events:
                break
            id_ext = str(favorito.get("id_externo", ""))
            if id_ext in con_pursuit:
                continue
            titulo = str(favorito.get("titulo") or id_ext)[:200]
            url = str(favorito.get("url") or "")
            for field, label in (("fecha_limite", "Plazo"), ("fecha_fin", "Fin contrato")):
                raw = favorito.get(field)
                if not raw:
                    continue
                events.append(
                    {
                        "uid": f"{id_ext}-{field}@tenderflow",
                        "dtstart": str(raw) if field == "fecha_limite" else str(raw)[:10],
                        "summary": f"{label}: {titulo}",
                        "description": f"Favorito · Licitacion: {id_ext}",
                        "url": url,
                    }
                )
    return events[:max_events]


async def _organizacion_del_calendario(user_id: int) -> int:
    """Organización con la que se leen los favoritos del calendario.

    Siempre la **personal** del usuario, y por una razón concreta: el enlace de
    suscripción es una URL firmada que no lleva —ni puede llevar sin invalidar
    los enlaces ya emitidos— un ``organization_id``. Si el contador de
    ``/calendario/enlace`` y el contenido de ``/calendario.ics`` resolvieran la
    organización de formas distintas, el usuario vería un número que no
    corresponde con su calendario. Los pursuits, que son el grueso del ICS, no
    dependen de esto: se leen por ``user_id``.
    """
    organization_id, _rol = await resolver_organizacion(user_id, None)
    return organization_id


@router.get(
    "/calendario/enlace",
    response_model=CalendarioEnlace,
    summary="Enlace de suscripción al calendario de compromisos",
)
async def calendario_enlace(
    response: Response,
    ctx: Principal = Depends(require_any_auth),
) -> CalendarioEnlace:
    """Ruta firmada para suscribirse desde Google/Apple/Outlook, y cuántos
    eventos devolvería hoy. El cliente antepone su propio origen: el mismo
    host que sirve la consola proxya ``/api`` a esta API."""
    from urllib.parse import urlencode

    # El cuerpo es una credencial bearer: ningún caché, ni el del navegador.
    response.headers["Cache-Control"] = "private, no-store"

    user_id = int(ctx["user_id"])
    organization_id = await _organizacion_del_calendario(ctx["user_id"])
    eventos = await run_db(_eventos_calendario, user_id, organization_id)
    query = urlencode({"u": user_id, "t": _firma_calendario(user_id)})
    # Emitir el enlace firmado es dar acceso sin sesión al calendario: se
    # anota como cualquier otra credencial. La firma no viaja al rastro.
    await run_db(
        log_event,
        event_type=EXPORT_CALENDAR_LINK_CREATED,
        user_id=user_id,
        resource=f"user:{user_id}",
        detail={"organization_id": organization_id, "eventos": len(eventos)},
    )
    return CalendarioEnlace(path=f"/api/v1/exports/calendario.ics?{query}", eventos=len(eventos))


@router.get(
    "/calendario.ics",
    summary="Calendario ICS con los plazos de pursuits y favoritos",
    # response_class=Response evita el content application/json {} por defecto
    # (es un .ics; su contrato lo declara `responses`).
    response_class=Response,
    responses={
        200: {"content": {"text/calendar": {}}, "description": "Archivo iCalendar (.ics)"},
        401: {"description": "Token invalido o ausente"},
    },
    include_in_schema=True,
)
async def calendario_ics(
    api_key_raw: str | None = Security(_API_KEY_OPCIONAL),
    u: int | None = Query(default=None, ge=1, description="Usuario del enlace firmado"),
    t: str | None = Query(default=None, max_length=200, description="Firma del enlace"),
    background_tasks: BackgroundTasks = BackgroundTasks(),
) -> Response:
    """Exporta un archivo .ics con los plazos que importan: los de los pursuits
    abiertos del usuario (fecha límite y próxima acción) y los de sus favoritos.

    Dos formas de autenticarse:

    - Cabecera ``X-API-Key`` (la de siempre; scripts y clientes que admiten
      cabeceras).
    - Enlace firmado ``?u=<user_id>&t=<firma>`` (ver :func:`_firma_calendario`).
      Google Calendar, Apple Calendar y Outlook **no** envían cabeceras
      personalizadas al suscribirse a una URL, así que hasta 2026-09 este
      endpoint era inservible para los tres y ningún componente lo enlazaba.
      La firma es una capacidad acotada a este endpoint: no abre sesión, no es
      una API key y sólo devuelve fechas de compromisos. Un enlace filtrado se
      revoca rotando ``SIGNING_KEY`` (``shared/signing``, con ``kid``).
    """
    from db.users import get_user_by_id

    def _titular_del_enlace(titular_id: int) -> Mapping[str, object] | None:
        """La cuenta, si hoy podría iniciar sesión: la misma regla que su clave de API."""
        cuenta = get_user_by_id(titular_id)
        if cuenta is None or not (
            cuenta["is_admin"] or acceso_oauth_permitido(str(cuenta["email"] or ""))
        ):
            return None
        return cuenta

    user_id: int | None = None
    owner: Mapping[str, object] | None = None
    if api_key_raw:
        ctx = await validate_api_key_credential(
            api_key_raw,
            method="GET",
            path="/api/v1/exports/calendario.ics",
            background_tasks=background_tasks,
        )
        if not ctx.has_scope("pursuits:read"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Acceso denegado. Exportar el tablero requiere también el scope pursuits:read.",
            )
        user_id = ctx.user_id
        owner = ctx.owner
    elif u is not None and t and _verificar_firma_calendario(u, t):
        user_id = u
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Token invalido o ausente"
        )

    # Todo el trabajo de BD y serialización ICS va al threadpool: este endpoint
    # lo consumen clientes de calendario que refrescan solos cada pocos minutos.
    if owner is None:
        owner = await run_db(_titular_del_enlace, user_id)
    if owner is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="API key owner unavailable"
        )

    owner_id = int(str(owner["id"]))
    organization_id = await _organizacion_del_calendario(owner_id)

    def _construir_ics() -> tuple[bytes, int]:
        events = _eventos_calendario(owner_id, organization_id)
        contenido = _generate_ics(events, cal_name="Outvey - Compromisos").encode("utf-8")
        return contenido, len(events)

    ics_bytes, n_events = await run_db(_construir_ics)
    log.info("calendario_ics_export", user_id=owner_id, events=n_events)
    return Response(
        content=ics_bytes,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="outvey.ics"',
            # Con el enlace firmado no hay cookie ni cabecera: el middleware de
            # ETag no la ve como autenticada y no pondría ninguna directiva, así
            # que un proxy intermedio podría guardar el calendario de alguien.
            "Cache-Control": "private, no-store",
        },
    )
