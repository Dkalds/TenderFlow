"""Tests unitarios para config.password_policy — validación de fortaleza de contraseñas."""

from __future__ import annotations

import pytest

from config.password_policy import check_account_password, check_password_strength

# ---------------------------------------------------------------------------
# check_password_strength
# ---------------------------------------------------------------------------


def test_strong_password_passes():
    result = check_password_strength("X9$kLm2pQr!sT4vW", min_length=16)
    assert result.is_strong
    assert result.issues == ()
    assert result.summary == "OK"


@pytest.mark.parametrize(
    ("password", "motivo"),
    [
        ("Ab1!", "demasiado corto"),
        ("abcdefgh12345!@#$", "mayúsculas"),
        ("ABCDEFGH12345!@#$", "minúsculas"),
        ("AbCdEfGhIjKlMnOp!", "dígito"),
        ("AbCdEfGhIjKl1234", "especial"),
        ("Deloitte123456.!Xx", "patrón débil conocido: 'deloitte'"),
        ("MyPassword1234!@", "patrón débil conocido: 'password'"),
        ("SuperAdmin1234!@", "patrón débil conocido: 'admin'"),
    ],
    ids=[
        "corta",
        "sin-mayusculas",
        "sin-minusculas",
        "sin-digito",
        "sin-especial",
        "deloitte",
        "password",
        "admin",
    ],
)
def test_una_contrasena_debil_se_rechaza_por_su_motivo(password: str, motivo: str):
    result = check_password_strength(password, min_length=16)
    assert not result.is_strong
    assert motivo in result.summary


def test_disable_complexity_checks():
    """Con todas las checks deshabilitadas, solo valida longitud."""
    result = check_password_strength(
        "a" * 32,
        min_length=32,
        require_mixed_case=False,
        require_digit=False,
        require_special=False,
        check_weak_patterns=False,
    )
    assert result.is_strong


def test_custom_label_in_messages():
    result = check_password_strength("short", min_length=16, label="MY_SECRET")
    assert not result.is_strong
    assert any("MY_SECRET" in i for i in result.issues)


# ---------------------------------------------------------------------------
# check_account_password — la política de las cuentas locales
# ---------------------------------------------------------------------------


def test_account_password_no_exige_caracter_especial():
    """Diez caracteres con mayúsculas, minúsculas y un dígito bastan."""
    result = check_account_password("Registro2026OK")
    assert result.is_strong, result.summary


@pytest.mark.parametrize(
    ("password", "motivo"),
    [
        ("Corta2026", "demasiado corto"),
        ("sinmayusculas2026", "mayúsculas"),
        ("SINMINUSCULAS2026", "minúsculas"),
        ("SinNingunDigito", "dígito"),
        ("MiPassword2026", "patrón débil"),
    ],
)
def test_account_password_rechaza_lo_que_el_alta_ya_rechazaba(password: str, motivo: str):
    result = check_account_password(password)
    assert not result.is_strong
    assert motivo in result.summary


def test_account_password_nombra_el_campo_como_lo_lee_el_usuario():
    """El mensaje llega tal cual a la pantalla: dice «contraseña», no «password»."""
    result = check_account_password("corta")
    assert result.issues
    assert all(issue.startswith("contraseña ") for issue in result.issues)
