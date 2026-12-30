"""``POST /security/leaked-key`` no bloquea el event loop ni martillea a GitHub.

La ruta no tiene auth previa: la firma se verifica descargando las claves de
GitHub con ``httpx.get`` síncrono, y la revocación iba a BD también en el loop.
Además, con la caché vacía tras un fallo, cada POST reintentaba la descarga.
"""

from __future__ import annotations

import asyncio
import base64
import json
from unittest.mock import MagicMock, patch

import httpx2 as httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException

from api.routes import security


@pytest.fixture(autouse=True)
def _cache_vacia(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(security, "_github_keys_cache", None)


def _en_el_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def test_tras_un_fallo_no_se_reintenta_la_descarga_en_cada_peticion() -> None:
    get = MagicMock(side_effect=httpx.ConnectError("caido"))
    with patch.object(security.httpx, "get", get):
        for _ in range(3):
            with pytest.raises(Exception):  # noqa: B017 -- el error concreto da igual aquí
                security._github_public_key("k1")

    assert get.call_count == 1


def test_si_falla_el_refresco_se_siguen_usando_las_claves_anteriores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security, "_github_keys_cache", (0.0, {"k1": "PEM"}))
    get = MagicMock(side_effect=httpx.ConnectError("caido"))
    with patch.object(security.httpx, "get", get):
        assert security._github_public_key("k1") == "PEM"
        assert security._github_public_key("k1") == "PEM"

    assert get.call_count == 1


class _Peticion:
    def __init__(self, cuerpo: bytes) -> None:
        self._cuerpo = cuerpo

    async def body(self) -> bytes:
        return self._cuerpo


def test_la_firma_y_la_revocacion_corren_fuera_del_event_loop() -> None:
    en_el_loop: dict[str, bool] = {}

    def _verifica(*_a: object) -> None:
        en_el_loop["firma"] = _en_el_loop()

    def _revoca(key_hash: str) -> bool:
        en_el_loop["revocar"] = _en_el_loop()
        return True

    cuerpo = json.dumps([{"token": "lic_x", "type": "t", "url": "u"}]).encode()
    with (
        patch.object(security, "_verify_github_signature", _verifica),
        patch("api.auth.revoke_api_key", _revoca),
        patch("api.auth.hash_api_key", return_value="h" * 64),
        patch("db.audit.log_event"),
    ):
        resultado = asyncio.run(
            security.leaked_key_notification(_Peticion(cuerpo), "id", "firma")  # type: ignore[arg-type]  # doble de Request: solo se usa .body()
        )

    assert resultado[0]["label"] == "true_positive"
    assert en_el_loop == {"firma": False, "revocar": False}


# ── La firma de GitHub, verificada de verdad ────────────────────────────────

_CUERPO = json.dumps([{"token": "lic_filtrada", "type": "t", "url": "u"}]).encode()


def _pem(clave: ec.EllipticCurvePrivateKey) -> str:
    return (
        clave.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )


def _firma(clave: ec.EllipticCurvePrivateKey) -> str:
    return base64.b64encode(clave.sign(_CUERPO, ec.ECDSA(hashes.SHA256()))).decode()


def _avisar(identificador: str | None, firma: str | None, cuerpo: bytes) -> list[str]:
    """Llama a la ruta con las claves de GitHub sembradas; devuelve los hashes revocados."""
    revocadas: list[str] = []

    def _revoca(key_hash: str) -> bool:
        revocadas.append(key_hash)
        return True

    with patch("api.auth.revoke_api_key", _revoca), patch("db.audit.log_event"):
        try:
            asyncio.run(
                security.leaked_key_notification(_Peticion(cuerpo), identificador, firma)  # type: ignore[arg-type]  # doble de Request: solo se usa .body()
            )
        except HTTPException as exc:
            assert exc.status_code == 403
            assert revocadas == []
            raise
    return revocadas


@pytest.fixture()
def claves(monkeypatch: pytest.MonkeyPatch) -> dict[str, ec.EllipticCurvePrivateKey]:
    pares = {
        "p256": ec.generate_private_key(ec.SECP256R1()),
        "p384": ec.generate_private_key(ec.SECP384R1()),
    }
    publicas = {nombre: _pem(clave) for nombre, clave in pares.items()}
    monkeypatch.setattr(security, "_github_keys_cache", (float("inf"), publicas))
    return pares


def test_un_aviso_firmado_por_github_revoca_la_clave(
    claves: dict[str, ec.EllipticCurvePrivateKey],
) -> None:
    from api.auth import hash_api_key

    assert _avisar("p256", _firma(claves["p256"]), _CUERPO) == [hash_api_key("lic_filtrada")]


@pytest.mark.parametrize(
    "caso",
    [
        "cuerpo_alterado",
        "sin_firma",
        "sin_identificador",
        "identificador_desconocido",
        "firma_no_base64",
        "firma_de_otra_clave",
        "clave_p384",
    ],
)
def test_un_aviso_sin_firma_valida_no_revoca_nada(
    claves: dict[str, ec.EllipticCurvePrivateKey], caso: str
) -> None:
    """La ruta no pide credenciales: sin esto cualquiera tumbaría claves ajenas."""
    buena = _firma(claves["p256"])
    identificador, firma, cuerpo = {
        "cuerpo_alterado": ("p256", buena, _CUERPO.replace(b"filtrada", b"de-otro")),
        "sin_firma": ("p256", None, _CUERPO),
        "sin_identificador": (None, buena, _CUERPO),
        "identificador_desconocido": ("otra", buena, _CUERPO),
        "firma_no_base64": ("p256", "no es base64", _CUERPO),
        "firma_de_otra_clave": (
            "p256",
            _firma(ec.generate_private_key(ec.SECP256R1())),
            _CUERPO,
        ),
        "clave_p384": ("p384", _firma(claves["p384"]), _CUERPO),
    }[caso]

    with pytest.raises(HTTPException):
        _avisar(identificador, firma, cuerpo)
