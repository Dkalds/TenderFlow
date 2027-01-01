"""Usuarios, organizaciones y sesiones simuladas que comparten los tests.

Las altas necesitan Postgres (``tmp_db``/``api_db``). Para una cuenta con sesión
de verdad, ``tests/escenarios.py``; para una clave de API, ``tests/claves.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

#: ``password_hash`` sintético: estas cuentas no inician sesión por contraseña.
_HASH_DE_PRUEBA = "-".join(("hash", "de", "prueba"))


def crear_usuario(email: str, nombre: str | None = None) -> int:
    """Da de alta un usuario y devuelve su ``users.id``."""
    from db.users import create_user

    return create_user(
        email=email,
        password_hash=_HASH_DE_PRUEBA,
        display_name=nombre or email.split("@")[0],
    )


def crear_usuario_con_organizacion(email: str) -> tuple[int, int]:
    """``(user_id, organization_id)`` de un usuario con su organización personal."""
    from db.repositories.organizations import OrganizationRepository

    user_id = crear_usuario(email)
    return user_id, int(OrganizationRepository().ensure_personal_organization(user_id)["id"])


def crear_miembro(organization_id: int, email: str) -> int:
    """Da de alta un usuario como miembro activo de esa organización."""
    from db.repositories.organizations import OrganizationRepository

    user_id = crear_usuario(email)
    OrganizationRepository().add_membership(organization_id, user_id, "member")
    return user_id


def crear_organizacion(nombre: str) -> int:
    """Una organización compartida nueva, con un propietario propio."""
    from db.repositories.organizations import OrganizationRepository

    owner = crear_usuario(f"{nombre}@example.test", nombre)
    return int(OrganizationRepository().create_organization(nombre, owner)["id"])


def principal_de_sesion(user_id: int, **campos: Any) -> dict[str, Any]:
    """El principal que ``require_any_auth`` devuelve para una sesión."""
    return {
        "user_id": user_id,
        "auth_method": "session",
        "user_key": f"user-{user_id}",
        "email": f"u{user_id}@example.test",
        "is_admin": False,
        **campos,
    }


def administrador_recien_entrado(user_id: int) -> dict[str, Any]:
    """Un administrador al que ``require_recent_session`` deja pasar."""
    ahora = datetime.now(UTC).isoformat()
    return principal_de_sesion(user_id, is_admin=True, authenticated_at=ahora)


@contextmanager
def autenticado_como(principal: Any, *dependencias: Any) -> Iterator[None]:
    """Sustituye la autenticación de la app por ``principal`` y la restaura al salir.

    ``principal`` es el dict que devuelve la dependencia, o un callable que lo
    decide en cada petición. Sin ``dependencias``, sustituye ``require_any_auth``.
    """
    from api.app import app
    from api.routes.dual_auth import require_any_auth

    previos = dict(app.dependency_overrides)
    doble = principal if callable(principal) else lambda: principal
    app.dependency_overrides.update(dict.fromkeys(dependencias or (require_any_auth,), doble))
    try:
        yield
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previos)
