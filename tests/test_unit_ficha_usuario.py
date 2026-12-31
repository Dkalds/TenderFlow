"""``services.ficha_usuario``: por qué una persona puede o no entrar, sin BD."""

from __future__ import annotations

from typing import Any

import pytest

from services.ficha_usuario import _fallo_en_claro, diagnosticar_entrada

#: Entra con contraseña y con Google.
_SANA: dict[str, Any] = {
    "activa": True,
    "es_admin": False,
    "concedido": True,
    "con_contrasena": True,
    "proveedor": "google",
    "verificada": True,
    "pausa_s": 0.0,
    "segundo_factor_s": 0.0,
    "correo_suspendido": None,
}
_SOLO_CONTRASENA = {"proveedor": None}


@pytest.mark.parametrize(
    ("cambios", "puede", "codigos"),
    [
        ({}, True, []),
        ({"activa": False, "concedido": False}, False, ["desactivada"]),
        ({"concedido": False}, False, ["sin_acceso"]),
        # Al administrador no se le pide concesión con contraseña, pero sí con Google.
        ({"concedido": False, "es_admin": True}, True, ["sin_acceso"]),
        ({"concedido": False, "es_admin": True, "con_contrasena": False}, False, ["sin_acceso"]),
        ({"con_contrasena": False, "proveedor": None}, False, ["sin_credencial"]),
        ({"verificada": False, **_SOLO_CONTRASENA}, False, ["sin_verificar"]),
        # Google acredita el correo: sin verificar solo se cierra la contraseña.
        ({"verificada": False}, True, ["sin_verificar"]),
        ({"pausa_s": 90.0, **_SOLO_CONTRASENA}, False, ["en_pausa"]),
        ({"pausa_s": 90.0}, True, ["en_pausa"]),
        ({"segundo_factor_s": 200.0}, False, ["segundo_factor_bloqueado"]),
        # Que no se le escriba no le impide entrar.
        ({"correo_suspendido": "rebote"}, True, ["correo_suspendido"]),
        (
            {"concedido": False, "verificada": False, **_SOLO_CONTRASENA},
            False,
            ["sin_acceso", "sin_verificar"],
        ),
    ],
)
def test_puede_entrar_por_la_via_que_le_quede_y_se_dicen_todos_los_motivos(cambios, puede, codigos):
    entrada = diagnosticar_entrada(**{**_SANA, **cambios})

    assert entrada.puede_entrar is puede
    assert [m.codigo for m in entrada.motivos] == codigos


def test_a_quien_le_falta_el_acceso_se_le_da_sin_necesitar_su_solicitud():
    [motivo] = diagnosticar_entrada(**{**_SANA, "concedido": False}).motivos

    assert "«Dar acceso sin solicitud», en Accesos y claves" in motivo.texto


def test_un_intento_fallido_se_lee_sin_conocer_los_codigos():
    assert _fallo_en_claro("bad_password", None) == "Contraseña incorrecta"
    assert _fallo_en_claro("email_not_allowed", "microsoft") == (
        "Sin acceso concedido (con Microsoft)"
    )
    assert _fallo_en_claro(None, None) == "Motivo sin registrar"
