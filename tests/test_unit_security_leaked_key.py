"""``POST /security/leaked-key`` no bloquea el event loop ni martillea a GitHub.

La ruta no tiene auth previa: la firma se verifica con claves que se descargan de GitHub.
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2 as httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException

from api.routes import security


def _descarga_caida(
    monkeypatch: pytest.MonkeyPatch, cache: tuple[float, dict[str, str]] | None
) -> MagicMock:
    get = MagicMock(side_effect=httpx.ConnectError("caido"))
    monkeypatch.setattr(security.httpx, "get", get)
    monkeypatch.setattr(security, "_github_keys_cache", cache)
    return get


def test_tras_un_fallo_no_se_reintenta_la_descarga_en_cada_peticion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get = _descarga_caida(monkeypatch, None)
    for _ in range(3):
        with pytest.raises(Exception):  # noqa: B017 -- el error concreto da igual aquí
            security._github_public_key("k1")

    assert get.call_count == 1


def test_si_falla_el_refresco_se_siguen_usando_las_claves_anteriores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get = _descarga_caida(monkeypatch, (0.0, {"k1": "PEM"}))
    assert [security._github_public_key("k1") for _ in range(2)] == ["PEM", "PEM"]
    assert get.call_count == 1


def test_solo_pasa_la_firma_de_github_sobre_ese_cuerpo(monkeypatch: pytest.MonkeyPatch) -> None:
    clave = ec.generate_private_key(ec.SECP256R1())
    pem = clave.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    monkeypatch.setattr(security, "_github_keys_cache", (math.inf, {"k1": pem.decode()}))
    firma = base64.b64encode(clave.sign(b"cuerpo", ec.ECDSA(hashes.SHA256()))).decode()

    security._verify_github_signature("k1", firma, b"cuerpo")

    for identificador, enviada, cuerpo in [
        (None, firma, b"cuerpo"),
        ("k1", None, b"cuerpo"),
        ("k1", firma, b"otro cuerpo"),
        ("k1", "no es base64", b"cuerpo"),
        ("desconocida", firma, b"cuerpo"),
    ]:
        with pytest.raises(HTTPException) as rechazo:
            security._verify_github_signature(identificador, enviada, cuerpo)
        assert rechazo.value.status_code == 403


def test_la_firma_y_la_revocacion_corren_fuera_del_event_loop() -> None:
    fuera: list[str] = []

    def _anotar(paso: str) -> bool:
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()
        fuera.append(paso)
        return True

    cuerpo = json.dumps([{"token": "lic_x", "type": "t", "url": "u"}]).encode()
    peticion = SimpleNamespace(body=AsyncMock(return_value=cuerpo))
    with (
        patch.object(security, "_verify_github_signature", lambda *_a: _anotar("firma")),
        patch("api.auth.revoke_api_key", lambda _hash: _anotar("revocar")),
        patch("api.auth.hash_api_key", return_value="h" * 64),
        patch("db.audit.log_event"),
    ):
        resultado = asyncio.run(security.leaked_key_notification(peticion, "id", "firma"))  # type: ignore[arg-type]  # doble de Request: solo se usa .body()

    assert resultado[0]["label"] == "true_positive"
    assert fuera == ["firma", "revocar"]
