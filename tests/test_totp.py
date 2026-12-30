"""``db/totp.py`` contra Postgres: secreto, códigos de un solo uso y de recuperación."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from db import totp
from db.database import connect, now_utc_iso
from db.totp import (
    confirm_totp,
    delete_totp,
    generate_recovery_codes,
    get_totp_secret,
    has_confirmed_totp,
    is_totp_required,
    save_totp_secret,
    use_recovery_code,
    use_totp_code,
)

pytestmark = pytest.mark.usefixtures("tmp_db", "kdf_barato")


def _totp(secreto: str, *, confirmado: bool) -> dict[str, object]:
    return {"secret": secreto, "confirmed": confirmado}


def test_el_secreto_se_guarda_cifrado_se_confirma_se_sustituye_y_se_borra():
    assert get_totp_secret(1) is None

    save_totp_secret(1, "PRIMERO")
    assert get_totp_secret(1) == _totp("PRIMERO", confirmado=False)
    assert is_totp_required(1) is False
    with connect() as c:
        guardado = c.execute("SELECT secret FROM totp_secrets WHERE user_id = 1").fetchone()[0]
    assert guardado.startswith("gAAAAA")  # prefijo de Fernet

    confirm_totp(1)
    assert get_totp_secret(1) == _totp("PRIMERO", confirmado=True)
    assert is_totp_required(1) is True

    save_totp_secret(1, "SEGUNDO")
    assert get_totp_secret(1) == _totp("SEGUNDO", confirmado=False)
    save_totp_secret(1, "TERCERO", confirmed=True)
    assert get_totp_secret(1) == _totp("TERCERO", confirmado=True)

    delete_totp(1)
    assert get_totp_secret(1) is None


def test_el_secreto_generado_no_se_acorta():
    assert len(totp.generate_totp_secret()) >= 16


def test_un_secreto_anterior_al_cifrado_se_lee_tal_cual():
    with connect() as c:
        c.execute(
            "INSERT INTO totp_secrets (user_id, secret, confirmed, created_at) "
            "VALUES (99, 'LEGACY_PLAIN_SECRET', 1, %s)",
            (now_utc_iso(),),
        )

    assert get_totp_secret(99) == _totp("LEGACY_PLAIN_SECRET", confirmado=True)


def test_has_confirmed_totp_sin_descifrar_el_secreto(monkeypatch):
    """El MCP no tiene ``TOTP_ENCRYPTION_KEY``: saber que hay TOTP no puede depender de descifrar."""
    assert has_confirmed_totp(1) is False  # sin fila
    save_totp_secret(1, "UNCONF")
    assert has_confirmed_totp(1) is False  # sin confirmar
    confirm_totp(1)
    assert has_confirmed_totp(1) is True

    def no_descifra(_: str) -> str:
        raise totp.TOTPDecryptionError("sin clave")

    monkeypatch.setattr(totp, "decrypt_totp_secret", no_descifra)
    assert totp.is_totp_required(1) is False  # el descifrado fallido lo oculta...
    assert has_confirmed_totp(1) is True  # ...y esta función no se entera


def test_cada_codigo_de_recuperacion_vale_una_vez():
    codes = generate_recovery_codes(1)
    assert [len(c) for c in codes] == [16] * 10  # 8 bytes en hexadecimal
    assert use_recovery_code(1, "totally_wrong_code") is False
    assert use_recovery_code(1, codes[0]) is True
    assert use_recovery_code(1, codes[0]) is False


_SECRETO = "JBSWY3DPEHPK3PXP"  # pragma: allowlist secret
_OTRO = "KRSXG5CTMVRXEZLU"  # pragma: allowlist secret
_CONTADOR = 58_000_000


def _codigo(contador: int, secreto: str = _SECRETO) -> str:
    """El código de una app de autenticación, calculado sin ``db.totp``."""
    clave = base64.b32decode(secreto)
    resumen = hmac.new(clave, contador.to_bytes(8, "big"), hashlib.sha1).digest()
    pos = resumen[-1] & 0x0F
    return f"{(int.from_bytes(resumen[pos : pos + 4], 'big') & 0x7FFF_FFFF) % 1_000_000:06d}"


def _usar(contador: int) -> bool:
    return use_totp_code(1, _SECRETO, _codigo(contador))


class TestUnSoloUso:
    """RFC 6238 §5.2: la ventana de ±1 período hacía que el mismo código abriera durante
    unos 90 segundos tantas veces como se presentara."""

    @pytest.fixture(autouse=True)
    def _alta(self, tmp_db, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(time, "time", lambda: _CONTADOR * 30 + 7.0)
        save_totp_secret(1, _SECRETO, confirmed=True)

    def test_ni_el_mismo_ni_uno_anterior_vuelven_a_valer(self) -> None:
        assert _usar(_CONTADOR) is True
        assert _usar(_CONTADOR) is False
        assert _usar(_CONTADOR + 1) is True
        # Los dos siguen dentro de la ventana de ±1 período.
        assert _usar(_CONTADOR) is False
        assert _usar(_CONTADOR - 1) is False

    @pytest.mark.parametrize(("desfase", "vale"), [(-2, False), (-1, True), (1, True), (2, False)])
    def test_la_ventana_de_tolerancia_no_cambia(self, desfase: int, vale: bool) -> None:
        assert _usar(_CONTADOR + desfase) is vale

    def test_dos_peticiones_a_la_vez_con_el_mismo_codigo_solo_pasa_una(self) -> None:
        salida = Barrier(2)

        def presentar() -> bool:
            salida.wait(timeout=10)
            return _usar(_CONTADOR)

        with ThreadPoolExecutor(2) as hilos:
            futuros = [hilos.submit(presentar) for _ in range(2)]
            assert sorted(f.result(timeout=20) for f in futuros) == [False, True]

    def test_un_secreto_nuevo_empieza_sin_codigos_gastados(self) -> None:
        assert _usar(_CONTADOR + 1) is True

        save_totp_secret(1, _OTRO, confirmed=True)

        assert use_totp_code(1, _OTRO, _codigo(_CONTADOR, _OTRO)) is True

    def test_sin_secreto_guardado_no_hay_nada_que_gastar(self) -> None:
        assert use_totp_code(2, _SECRETO, _codigo(_CONTADOR)) is False
