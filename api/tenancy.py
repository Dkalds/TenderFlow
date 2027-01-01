"""Frontera de tenencia — resuelve la organización activa como dependency.

``resolve_organization`` (services/organizations.py) ya sabe caer a la
organización personal del usuario cuando no se especifica ninguna; el bug
histórico no era esa función, sino que 6 de los 7 route files que aceptan
``organization_id`` solo la invocaban dentro de ``if organization_id is not
None:`` -- omitirlo (el default del cliente) saltaba la resolución entera y
dejaba pasar ``None`` hasta el repositorio, que en ese caso cae a una query
sin filtro de organización. ``services/pursuits.py`` es el único sitio que ya
lo hacía bien: resuelve siempre, nunca solo "si el cliente lo mandó". Este
módulo es ese mismo patrón, empaquetado para las rutas GET/DELETE (query
param, vía ``require_organization``) y POST/PUT (organization_id en el body,
vía ``resolve_organization_ctx`` llamado explícitamente con ese valor).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import Depends, HTTPException, Query, status

from api.concurrency import run_db
from api.routes.dual_auth import require_any_auth
from api.scopes import lee_el_tablero
from services.organizations import resolve_organization
from shared.identity import Principal
from shared.tenant_context import set_organization


def exigir_lectura_del_tablero(ctx: Principal) -> None:
    """403 a una API key sin ``pursuits:read``; las sesiones pasan.

    Para lo que enseña el tablero desde una ruta que pide otro scope: los exports,
    el filtro por etiqueta, la banda del equipo en el Resumen. El permiso lo pide el
    dato, no la ruta que lo enseña.
    """
    if not lee_el_tablero(ctx):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado. Los datos del equipo requieren también el scope pursuits:read.",
        )


async def alcanza_el_tablero(ctx: Principal = Depends(require_any_auth)) -> bool:
    """:func:`~api.scopes.lee_el_tablero` como dependency.

    Una respuesta cacheada por persona la comparten su sesión y sus claves: como
    argumento del handler entra en la clave de caché y las separa.
    """
    return lee_el_tablero(ctx)


async def resolve_organization_ctx(
    ctx: Principal,
    organization_id: int | None,
    *,
    write: bool = False,
    roles: frozenset[str] | None = None,
) -> Principal:
    """Resuelve la organización (o la personal por defecto) y valida el rol.

    Traduce el rechazo de dominio (sin membresía, o viewer intentando
    escribir) a HTTP 403. Con ``roles``, además, el rol del principal en la
    organización tiene que estar en el conjunto: es el escalón para las rutas
    que exigen owner o admin y no solo membresía (los webhooks, cuya URL es un
    secreto portador). Devuelve ``ctx`` enriquecido con
    ``organization_id``/``organization_role`` ya resueltos -- nunca ``None``.

    Además deja la organización resuelta en ``shared.tenant_context`` para el
    resto de la petición: cada transacción que abra ``db/connection.py`` a
    partir de aquí emite ``SET LOCAL app.organization_id`` y las políticas
    RLS de ``v128`` actúan de respaldo del filtro de los repositorios
    (ADR-034). La resolución en sí corre **antes** de fijar el ámbito, sin
    respaldo: lee ``organization_memberships``, que está fuera de las
    políticas precisamente para poder resolver membresías entre
    organizaciones.

    No se guarda el token ni se restaura al salir: la dependency y el handler
    corren en la tarea de asyncio de la petición, que nace con una copia del
    contexto y muere con la respuesta, así que el valor no puede filtrarse a
    otra petición. Y no hay un único punto de salida donde restaurarlo — esta
    función se usa como dependency (GET/DELETE) y llamada a mano desde
    handlers POST/PUT.
    """
    resolved_id, role = await resolver_organizacion(
        ctx["user_id"], organization_id, write=write, roles=roles
    )
    return {**ctx, "organization_id": resolved_id, "organization_role": role}


async def resolver_organizacion(
    user_id: int,
    organization_id: int | None,
    *,
    write: bool = False,
    roles: frozenset[str] | None = None,
) -> tuple[int, str]:
    """El núcleo de :func:`resolve_organization_ctx`, para quien solo tiene un id.

    Lo usan las rutas que autentican por su cuenta (feed Atom, calendario ICS)
    y no tienen un :class:`~shared.identity.Principal` completo: devuelve
    ``(organization_id, rol)`` con las mismas comprobaciones y el mismo
    ``set_organization``.
    """
    try:
        resolved_id, role = await run_db(
            resolve_organization, int(user_id), organization_id, write=write
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if roles is not None and role not in roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requiere el rol {' o '.join(sorted(roles))} en la organización.",
        )
    set_organization(resolved_id)
    return resolved_id, role


def require_organization(
    *, write: bool = False, roles: frozenset[str] | None = None
) -> Callable[..., Awaitable[Principal]]:
    """Dependency para rutas GET/DELETE: ``organization_id`` viaja en la query.

    Para POST/PUT donde ``organization_id`` viaja en el body del request,
    usar ``resolve_organization_ctx`` directamente dentro del handler con
    ``body.organization_id`` -- una dependency no puede ver un campo de un
    modelo Pydantic que FastAPI resuelve por separado.
    """

    async def _dependency(
        organization_id: int | None = Query(
            default=None,
            ge=1,
            description="Organización activa; por defecto la personal del usuario.",
        ),
        ctx: Principal = Depends(require_any_auth),
    ) -> Principal:
        return await resolve_organization_ctx(ctx, organization_id, write=write, roles=roles)

    _dependency.__name__ = f"require_organization_write_{write}"
    return _dependency
