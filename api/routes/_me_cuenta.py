"""Sub-rutas de la cuenta propia: quién soy, cómo entro y qué clientes MCP tengo.

``GET /auth/me`` ya da nombre y correo, pero lo pide el marco en cada carga y no
dice cómo entra la persona. Eso solo lo mira Ajustes, así que va aparte en vez
de engordar la lectura más caliente de la sesión.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from api.concurrency import run_db
from api.routes.dual_auth import id_del_actor, require_any_auth, require_recent_session
from db.audit import log_event
from db.mcp_oauth import listar_sesiones_usuario, revocar_familia_de_usuario
from db.users import get_user_by_id, set_display_name
from observability.logging import get_logger
from shared.audit_events import AUTH_MCP_CLIENT_REVOKED
from shared.identity import Principal, actor_del_principal

log = get_logger(__name__)
router = APIRouter()


class MyAccountOut(BaseModel):
    """Los datos de la cuenta que se enseñan y editan en Ajustes, pestaña Cuenta."""

    email: str | None = None
    display_name: str | None = None
    has_password: bool = Field(description="Si puede entrar con correo y contraseña")
    oauth_provider: str | None = Field(
        default=None, description="Proveedor vinculado (`google`, `microsoft`); `null` si ninguno"
    )


class MyAccountUpdate(BaseModel):
    """Lo editable de la cuenta. El correo no: es con lo que se entra."""

    display_name: str = Field(max_length=100)

    @field_validator("display_name")
    @classmethod
    def _limpio(cls, valor: str) -> str:
        limpio = " ".join(valor.split())
        if not limpio:
            raise ValueError("El nombre no puede quedar vacío.")
        return limpio


class McpClientOut(BaseModel):
    """Un cliente MCP (Claude, un IDE…) con acceso vivo a la cuenta."""

    id: str
    client_name: str | None = None
    #: Los tokens se rotan y los gastados no cuentan: es la última renovación, no
    #: el día en que se conectó.
    renewed_at: datetime
    expires_at: datetime


class McpClientsResult(BaseModel):
    items: list[McpClientOut] = Field(default_factory=list)


def _leer_cuenta(user_id: int) -> MyAccountOut:
    fila = get_user_by_id(user_id)
    if fila is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cuenta no encontrada.")
    return MyAccountOut(
        email=fila["email"],
        display_name=fila["display_name"],
        has_password=bool(fila["password_hash"]),
        oauth_provider=fila["oauth_provider"],
    )


@router.get(
    "/me/account",
    summary="Mi cuenta: nombre, correo y formas de entrar",
    responses={404: {"description": "La cuenta no existe o está dada de baja"}},
)
async def get_my_account(ctx: Principal = Depends(require_any_auth)) -> MyAccountOut:
    """Nombre, correo y si la cuenta tiene contraseña, un proveedor o ambos."""
    return await run_db(_leer_cuenta, int(ctx["user_id"]))


@router.patch(
    "/me/account",
    summary="Cambiar mi nombre",
    responses={404: {"description": "La cuenta no existe o está dada de baja"}},
)
async def update_my_account(
    body: MyAccountUpdate,
    ctx: Principal = Depends(require_any_auth),
) -> MyAccountOut:
    """Cambia el nombre con el que el equipo ve a la persona.

    Entrar después con Google o Microsoft no lo pisa: el proveedor solo rellena
    el nombre de una cuenta que no lo tiene.
    """
    user_id = int(ctx["user_id"])
    await run_db(set_display_name, user_id, body.display_name)
    return await run_db(_leer_cuenta, user_id)


@router.get("/me/mcp-clients", summary="Clientes MCP conectados a mi cuenta")
async def list_my_mcp_clients(ctx: Principal = Depends(require_any_auth)) -> McpClientsResult:
    """Los clientes que pueden consultar TenderFlow en nombre de la persona.

    Hasta 2026-12 solo los veía el operador, con ``scripts/mcp_revocar.py``.
    """
    filas = await run_db(listar_sesiones_usuario, int(ctx["user_id"]))
    return McpClientsResult(
        items=[
            McpClientOut.model_validate(
                {**fila, "id": fila["family_id"], "renewed_at": fila["created_at"]}
            )
            for fila in filas
            # Un code sin canjear no tiene familia y no es un cliente conectado.
            if fila["family_id"] is not None
        ]
    )


@router.delete(
    "/me/mcp-clients/{client_id}",
    summary="Desconectar UN cliente MCP",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        403: {"description": "Requiere una sesión de navegador reciente"},
        404: {"description": "El cliente no existe o no es tuyo"},
    },
)
async def revoke_my_mcp_client(
    client_id: str,
    ctx: Principal = Depends(require_recent_session()),
) -> None:
    """Corta el acceso de un cliente al momento. Los demás siguen conectados."""
    user_id = int(ctx["user_id"])
    if not await run_db(revocar_familia_de_usuario, user_id, client_id):
        # 404 y no 403: distinguirlos diría si el id existe.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cliente no encontrado.")
    await run_db(
        log_event,
        event_type=AUTH_MCP_CLIENT_REVOKED,
        actor=actor_del_principal(ctx),
        user_id=id_del_actor(ctx),
        resource=f"user:{user_id}",
        detail={"origen": "ajustes"},
    )
    log.info("mcp_client_revoked", user_id=user_id)
