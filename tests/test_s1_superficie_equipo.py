"""La superficie que S1 promete existe en el frontend, leyendo su fuente.

Fija el acuerdo entre el backend y **la pantalla** entera: atarlo a un fichero convertía
cada troceado en un rojo sin significado. Los botones de cada proveedor y la bandera de
Microsoft los prueban los tests de componente de ``web/src/app/login/__tests__``.
"""

from __future__ import annotations

from pathlib import Path

_WEB = Path(__file__).resolve().parents[1] / "web" / "src" / "app"
_EQUIPO = _WEB / "(dashboard)" / "equipo"


def _codigo(raiz: Path) -> str:
    """Todo el TS/TSX de una pantalla, concatenado."""
    return "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted(raiz.rglob("*.ts*"))
        if "__tests__" not in p.parts
    )


def test_el_login_usa_una_sola_ruta_de_proveedor_y_canjea_la_invitacion() -> None:
    login = _codigo(_WEB / "login")
    assert "/api/v1/auth/oauth/${provider}/authorize" in login
    assert 'searchParams.get("invitacion")' in login
    assert "/api/v1/organizations/invitations/accept" in login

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


def test_equipo_lista_las_invitaciones_pendientes_con_sus_acciones() -> None:
    equipo = _codigo(_EQUIPO)
    assert "Invitaciones pendientes" in equipo
    assert "Reenviar" in equipo
    assert "Revocar" in equipo
    assert "recibe una invitación por" in equipo
    # La frase que describía la limitación que S1.1 elimina.
    assert "ya tienen una cuenta activa en TenderFlow" not in equipo


def test_el_hook_usa_los_tres_endpoints_y_el_tipo_generado() -> None:
    fuente = (_EQUIPO / "_hooks" / "use-invitations.ts").read_text(encoding="utf-8")
    assert "/invitations`" in fuente
    assert "/resend`" in fuente
    assert '"DELETE"' in fuente
    assert 'Schemas["OrganizationInvitationOut"]' in fuente
