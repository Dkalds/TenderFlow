"""Admin — rastro de lo que hicieron los administradores de la plataforma.

Cada acción de ``/ops`` (cambiar un rol, desactivar una cuenta, revocar una
clave, mover una bandera, decidir un duplicado, descartar una entrada de la
cola) se escribe en ``audit_log``, pero solo se podía leer por SQL: el export de
``GET /organizations/{id}/audit`` filtra por organización y estas acciones no
son de ninguna. Con más de un administrador, «quién apagó esto» no tenía
respuesta dentro del producto.

La integridad de la cadena la comprueba ``GET /security/audit/verify``.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from api.concurrency import run_db
from api.pagination import PageParams, pagina
from api.routes.dual_auth import require_admin
from db.repositories.audit import AuditRepository
from shared.dto import AuditEntryOut, Pagina
from shared.identity import Principal

router = APIRouter(prefix="/admin/auditoria", tags=["admin"])

_repo = AuditRepository()


class AccionAdministracion(AuditEntryOut):
    """Una acción de administración, con el nombre de quien la hizo."""

    #: Nombre o correo vigentes del actor, leídos al consultar, o
    #: ``script:<nombre>`` si lo hizo un script de operación y ``auto:<regla>``
    #: si fue una regla. ``None`` si la cuenta se anonimizó o si actuó una clave
    #: sin dueño.
    actor: str | None = None


@router.get(
    "",
    response_model=Pagina[AccionAdministracion],
    summary="Acciones de administración de la plataforma",
    responses={403: {"description": "Requiere permisos de administrador"}},
)
async def listar_acciones(
    page: PageParams = Depends(pagina(20)),
    _admin: Principal = Depends(require_admin),
) -> Pagina[AccionAdministracion]:
    """Cuentas, accesos, claves, configuración, colas del dato e ingesta."""
    filas, total = await run_db(_repo.list_administracion, limit=page.limit, offset=page.offset)
    return Pagina[AccionAdministracion](
        total=total,
        limit=page.limit,
        offset=page.offset,
        items=[AccionAdministracion.model_validate(fila) for fila in filas],
    )
