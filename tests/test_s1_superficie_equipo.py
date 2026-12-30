"""La superficie que S1 promete existe en el frontend, leyendo su fuente.

Fija el acuerdo entre el backend y **la pantalla** entera: atarlo a un fichero convertía
cada troceado en un rojo sin significado. Los botones de cada proveedor, la bandera de
Microsoft y las invitaciones los prueban los tests de componente de ``login`` y ``equipo``.
"""

from __future__ import annotations

from pathlib import Path

_WEB = Path(__file__).resolve().parents[1] / "web" / "src" / "app"


def _codigo(raiz: Path) -> str:
    """Todo el TS/TSX de una pantalla, concatenado."""
    return "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted(raiz.rglob("*.ts*"))
        if "__tests__" not in p.parts
    )


def test_el_login_usa_una_sola_ruta_de_proveedor() -> None:
    login = _codigo(_WEB / "login")
    assert "/api/v1/auth/oauth/${provider}/authorize" in login

    # Un comentario sí puede citar la ruta concreta de un proveedor.
    codigo = [
        linea for linea in login.splitlines() if not linea.lstrip().startswith(("//", "*", "/*"))
    ]
    for proveedor in ("google", "microsoft"):
        assert any(f'"{proveedor}"' in linea for linea in codigo), proveedor
    a_mano = [
        linea
        for linea in codigo
        if "/auth/oauth/google/authorize" in linea or "/auth/oauth/microsoft/authorize" in linea
    ]
    assert a_mano == [], "si el flujo cambia, el proveedor con la URL a mano se queda atrás"


def test_el_tipo_de_la_invitacion_sale_del_cliente_generado() -> None:
    fuente = (_WEB / "(dashboard)/equipo/_hooks/use-invitations.ts").read_text(encoding="utf-8")
    assert 'Schemas["OrganizationInvitationOut"]' in fuente
