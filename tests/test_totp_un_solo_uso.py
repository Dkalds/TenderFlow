"""Un código TOTP vale una sola vez (RFC 6238 §5.2), contra Postgres y con reloj fijo.

La ventana de ±1 período hacía que el mismo código abriera durante unos 90
segundos tantas veces como se presentara.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from db.totp import save_totp_secret, use_totp_code

_SECRETO = "JBSWY3DPEHPK3PXP"  # pragma: allowlist secret
_OTRO = "KRSXG5CTMVRXEZLU"  # pragma: allowlist secret
_CONTADOR = 58_000_000


def _codigo(contador: int, secreto: str = _SECRETO) -> str:
    """El código de una app de autenticación, calculado sin ``db.totp``."""
    clave = base64.b32decode(secreto)
    resumen = hmac.new(clave, contador.to_bytes(8, "big"), hashlib.sha1).digest()
    pos = resumen[-1] & 0x0F
    return f"{(int.from_bytes(resumen[pos : pos + 4], 'big') & 0x7FFF_FFFF) % 1_000_000:06d}"


@pytest.fixture(autouse=True)
def _alta(tmp_db, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "time", lambda: _CONTADOR * 30 + 7.0)
    save_totp_secret(1, _SECRETO, confirmed=True)


def test_el_mismo_codigo_no_vale_dos_veces() -> None:
    assert use_totp_code(1, _SECRETO, _codigo(_CONTADOR)) is True
    assert use_totp_code(1, _SECRETO, _codigo(_CONTADOR)) is False


def test_el_siguiente_vale_y_despues_ninguno_anterior() -> None:
    assert use_totp_code(1, _SECRETO, _codigo(_CONTADOR)) is True
    assert use_totp_code(1, _SECRETO, _codigo(_CONTADOR + 1)) is True
    # Los dos siguen dentro de la ventana de ±1 período.
    assert use_totp_code(1, _SECRETO, _codigo(_CONTADOR)) is False
    assert use_totp_code(1, _SECRETO, _codigo(_CONTADOR - 1)) is False


@pytest.mark.parametrize(("desfase", "vale"), [(-2, False), (-1, True), (1, True), (2, False)])
def test_la_ventana_de_tolerancia_no_cambia(desfase: int, vale: bool) -> None:
    assert use_totp_code(1, _SECRETO, _codigo(_CONTADOR + desfase)) is vale


def test_dos_peticiones_a_la_vez_con_el_mismo_codigo_solo_pasa_una() -> None:
    salida = Barrier(2)

    def presentar() -> bool:
        salida.wait(timeout=10)
        return use_totp_code(1, _SECRETO, _codigo(_CONTADOR))

    with ThreadPoolExecutor(2) as hilos:
        futuros = [hilos.submit(presentar) for _ in range(2)]
        assert sorted(f.result(timeout=20) for f in futuros) == [False, True]


def test_un_secreto_nuevo_empieza_sin_codigos_gastados() -> None:
    assert use_totp_code(1, _SECRETO, _codigo(_CONTADOR + 1)) is True

    save_totp_secret(1, _OTRO, confirmed=True)

    assert use_totp_code(1, _OTRO, _codigo(_CONTADOR, _OTRO)) is True


def test_sin_secreto_guardado_no_hay_nada_que_gastar() -> None:
    assert use_totp_code(2, _SECRETO, _codigo(_CONTADOR)) is False
