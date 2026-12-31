"""Sub-rutas de la cuenta propia: quién soy, cómo entro y qué clientes MCP tengo.

``GET /auth/me`` ya da nombre y correo, pero lo pide el marco en cada carga y no
dice cómo entra la persona. Eso solo lo mira Mi perfil, así que va aparte en vez
de engordar la lectura más caliente de la sesión.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from api.concurrency import run_db
from api.routes.dual_auth import id_del_actor, require_any_auth, require_recent_session
from config.settings import mcp_cliente_url
from db.audit import log_event
from db.mcp_oauth import listar_sesiones_usuario, revocar_familia_de_usuario
from db.users import get_user_by_id, set_cargo, set_display_name
from observability.logging import get_logger
from services.access_grants import acceso_oauth_permitido
from shared.audit_events import AUTH_MCP_CLIENT_REVOKED, ORG_MCP_CLIENT_DISCONNECTED
from shared.dto.primitivas import SafeStr
from shared.identity import Principal, actor_del_principal

log = get_logger(__name__)
router = APIRouter()


class MyAccountOut(BaseModel):
    """Los datos de la cuenta que se enseñan y editan en Mi perfil, pestaña Mi cuenta."""

    email: str | None = None
    display_name: str | None = None
    cargo: str | None = Field(default=None, description="El que ve su equipo")
    has_password: bool = Field(description="Si puede entrar con correo y contraseña")
    oauth_provider: str | None = Field(
        default=None, description="Proveedor vinculado (`google`, `microsoft`); `null` si ninguno"
    )


class MyAccountUpdate(BaseModel):
    """Lo editable de la cuenta. El correo no: es con lo que se entra."""

    display_name: SafeStr = Field(max_length=100)
    cargo: SafeStr | None = Field(
        default=None,
        max_length=100,
        description="Vacío lo quita. Si no viaja, se queda como estaba",
    )

    @field_validator("display_name")
    @classmethod
    def _limpio(cls, valor: str) -> str:
        limpio = " ".join(valor.split())
        if not limpio:
            raise ValueError("El nombre no puede quedar vacío.")
        return limpio

    @field_validator("cargo")
    @classmethod
    def _cargo_limpio(cls, valor: str | None) -> str | None:
        return " ".join((valor or "").split()) or None


class McpClientOut(BaseModel):
    """Un cliente MCP (Claude, un IDE…) con acceso vivo a la cuenta."""

    id: str
    client_name: str | None = None
    #: Los tokens se rotan y los gastados no cuentan: es la última renovación, no
    #: el día en que se conectó.
    renewed_at: datetime
    expires_at: datetime
    organization_id: int | None = Field(
        default=None,
        description="La única organización que puede consultar; `null` en el acceso de administración",
    )
    organization_name: str | None = None
    connected_at: datetime | None = Field(
        default=None, description="Cuándo se autorizó; `null` en el acceso de administración"
    )


class McpConnectOut(BaseModel):
    """Cómo conectar un asistente propio (Claude, ChatGPT…) a mi organización."""

    url: str = Field(description="La URL que se pega en el asistente")
    blocked_reason: Literal["other_provider", "no_google_access"] | None = Field(
        default=None,
        description=(
            "Por qué esta cuenta no podría autorizarlo: entra con otro proveedor, o su correo "
            "no tiene concedido el acceso con Google. `null` si puede"
        ),
    )


class McpClientsResult(BaseModel):
    items: list[McpClientOut] = Field(default_factory=list)
    connect: McpConnectOut | None = Field(
        default=None, description="`null` si conectar un asistente no está disponible"
    )


def _leer_cuenta(user_id: int) -> MyAccountOut:
    fila = get_user_by_id(user_id)
    if fila is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cuenta no encontrada.")
    return MyAccountOut(
        email=fila["email"],
        display_name=fila["display_name"],
        cargo=fila["cargo"],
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
    summary="Cambiar mi nombre y mi cargo",
    responses={404: {"description": "La cuenta no existe o está dada de baja"}},
)
async def update_my_account(
    body: MyAccountUpdate,
    ctx: Principal = Depends(require_any_auth),
) -> MyAccountOut:
    """Cambia el nombre y el cargo con los que el equipo ve a la persona.

    Entrar después con Google o Microsoft no lo pisa: el proveedor solo rellena
    el nombre de una cuenta que no lo tiene.
    """
    user_id = int(ctx["user_id"])
    await run_db(set_display_name, user_id, body.display_name)
    if "cargo" in body.model_fields_set:
        await run_db(set_cargo, user_id, body.cargo)
    return await run_db(_leer_cuenta, user_id)


def _como_conectar(user_id: int) -> McpConnectOut | None:
    """La URL del MCP de clientes y si esta cuenta pasaría su login con Google."""
    url = mcp_cliente_url()
    fila = get_user_by_id(user_id) if url else None
    if fila is None:
        return None
    motivo: Literal["other_provider", "no_google_access"] | None = None
    if fila["oauth_provider"] not in (None, "", "google"):
        motivo = "other_provider"
    elif not acceso_oauth_permitido(fila["email"] or ""):
        motivo = "no_google_access"
    return McpConnectOut(url=url, blocked_reason=motivo)


@router.get("/me/mcp-clients", summary="Clientes MCP conectados a mi cuenta")
async def list_my_mcp_clients(ctx: Principal = Depends(require_any_auth)) -> McpClientsResult:
    """Los clientes que pueden consultar Outvey en nombre de la persona, y cómo añadir otro.

    Hasta 2026-12 solo los veía el operador, con ``scripts/mcp_revocar.py``.
    """
    user_id = int(ctx["user_id"])
    filas = await run_db(listar_sesiones_usuario, user_id)
    return McpClientsResult(
        connect=await run_db(_como_conectar, user_id),
        items=[
            McpClientOut.model_validate(
                {**fila, "id": fila["family_id"], "renewed_at": fila["created_at"]}
            )
            for fila in filas
            # Un code sin canjear no tiene familia y no es un cliente conectado.
            if fila["family_id"] is not None
        ],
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
    # Antes de revocar: después la familia ya no sale en la lista.
    familias = await run_db(listar_sesiones_usuario, user_id)
    if not await run_db(revocar_familia_de_usuario, user_id, client_id):
        # 404 y no 403: distinguirlos diría si el id existe.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cliente no encontrado.")
    familia = next((f for f in familias if f["family_id"] == client_id), None)
    if familia is not None and familia["organization_id"] is not None:
        # Conectarlo quedó en el rastro de la organización: desconectarlo también.
        await run_db(
            log_event,
            event_type=ORG_MCP_CLIENT_DISCONNECTED,
            actor=actor_del_principal(ctx),
            user_id=id_del_actor(ctx),
            resource=f"org:{familia['organization_id']}",
            detail={"cliente": familia["client_name"]},
        )
    await run_db(
        log_event,
        event_type=AUTH_MCP_CLIENT_REVOKED,
        actor=actor_del_principal(ctx),
        user_id=id_del_actor(ctx),
        resource=f"user:{user_id}",
        detail={"origen": "ajustes"},
    )
    log.info("mcp_client_revoked", user_id=user_id)
