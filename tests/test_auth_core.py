"""Tests para shared/auth_core.py — nonce store, OAuth state, verify_password."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import bcrypt
import pytest
from argon2.exceptions import VerifyMismatchError
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from pydantic import SecretStr

from config import settings
from shared import auth_core, identity
from shared.auth_core import (
    _RedisNonceStore,
    _TTLCacheNonceStore,
    csv_set,
    generate_oauth_state,
    generate_pkce_pair,
    hash_password,
    oauth_email_allowed,
    oauth_email_is_admin,
    oauth_email_parts,
    oauth_state_nonce,
    verify_google_id_token,
    verify_oauth_state,
    verify_password,
)


@pytest.fixture(autouse=True)
def _nonce_store_limpio(monkeypatch: pytest.MonkeyPatch) -> None:
    """El almacén es un singleton del proceso; por defecto, sin Redis."""
    monkeypatch.setattr(auth_core, "_nonce_store", None)
    monkeypatch.setattr(settings, "REDIS_URL", "")


def _store_sin_cachetools() -> _TTLCacheNonceStore:
    with patch.dict("sys.modules", {"cachetools": None}):
        return _TTLCacheNonceStore(ttl=60)


class TestTTLCacheNonceStore:
    @pytest.mark.parametrize(
        "crear", [lambda: _TTLCacheNonceStore(ttl=60), _store_sin_cachetools], ids=["ttl", "dict"]
    )
    def test_add_dice_si_el_nonce_era_nuevo(self, crear: Callable[[], _TTLCacheNonceStore]):
        store = crear()
        assert not store.contains("n1")
        assert store.add("n1", 60) is True
        assert store.contains("n1")
        assert store.add("n1", 60) is False
        assert not store.contains("n2")

    def test_sin_cachetools_un_nonce_caducado_se_olvida(self):
        store = _store_sin_cachetools()
        store.add("viejo", -10)
        store.add("vigente", 60)
        assert not store.contains("viejo")
        assert store.contains("vigente")


class TestRedisNonceStore:
    @pytest.fixture()
    def store(self) -> Iterator[Any]:
        with patch("redis.Redis"):
            yield _RedisNonceStore("redis://localhost")

    @pytest.mark.parametrize("existe", [0, 1])
    def test_contains_pregunta_a_redis(self, store, existe):
        store._client.exists.return_value = existe
        assert store.contains("nonce123") is bool(existe)
        store._client.exists.assert_called_once_with("oauth_nonce:nonce123")

    @pytest.mark.parametrize(("respuesta", "nuevo"), [(True, True), (None, False)])
    def test_add_devuelve_el_veredicto_del_set_nx(self, store, respuesta, nuevo):
        """``SET NX`` devuelve ``None`` si otro proceso ya registró el nonce."""
        store._client.set.return_value = respuesta
        assert store.add("nonce_xyz", 600) is nuevo
        store._client.set.assert_called_once_with("oauth_nonce:nonce_xyz", "1", nx=True, ex=600)

    def test_con_redis_caido_decide_la_memoria_del_proceso(self, store):
        """Fail-closed: el replay se sigue detectando dentro del proceso."""
        store._client.exists.side_effect = store._client.set.side_effect = ConnectionError("down")
        assert not store.contains("nonce_c")
        assert store.add("nonce_c", 600) is True
        assert store.contains("nonce_c")
        assert store.add("nonce_c", 600) is False

    def test_el_replay_se_detecta_si_redis_cae_despues_del_add(self, store):
        store.add("replay_nonce", 600)
        store._client.exists.side_effect = ConnectionError("down")
        assert store.contains("replay_nonce")


class TestGetNonceStore:
    def test_sin_redis_es_el_de_memoria(self):
        assert isinstance(auth_core._get_nonce_store(), _TTLCacheNonceStore)

    @pytest.mark.parametrize(
        ("secreto", "contrasena"),
        [("s3cr3to", "s3cr3to"), ("", None)],  # pragma: allowlist secret
    )
    def test_con_redis_pasa_la_contrasena(self, monkeypatch, secreto, contrasena):
        """Con ``REDIS_PASSWORD`` fuera de la URL el almacén no se queda en NOAUTH."""
        monkeypatch.setattr(settings, "REDIS_URL", "redis://redis.interno:6379/0")
        monkeypatch.setattr(settings, "REDIS_PASSWORD", SecretStr(secreto))
        with patch("shared.auth_core._RedisNonceStore") as redis_store:
            assert auth_core._get_nonce_store() is redis_store.return_value
        redis_store.assert_called_once_with("redis://redis.interno:6379/0", password=contrasena)

    def test_si_redis_falla_cae_al_de_memoria(self, monkeypatch):
        monkeypatch.setattr(settings, "REDIS_URL", "redis://bad-host:6379/0")
        with patch("shared.auth_core._RedisNonceStore", side_effect=Exception("conn failed")):
            assert isinstance(auth_core._get_nonce_store(), _TTLCacheNonceStore)

    def test_si_no_se_puede_leer_config_cae_al_de_memoria(self):
        with patch.dict("sys.modules", {"config": None}):
            assert isinstance(auth_core._get_nonce_store(), _TTLCacheNonceStore)


class TestOAuthState:
    @pytest.fixture(autouse=True)
    def _clave(self, monkeypatch):
        monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr("test-key-32-chars-exactly-ok!!"))

    def test_el_mismo_state_no_vale_dos_veces(self):
        state = generate_oauth_state()
        assert verify_oauth_state(state) is True
        assert verify_oauth_state(state) is False

    def test_se_rechaza_si_otro_proceso_registro_el_nonce_antes(self):
        """``contains`` aún dice «no» pero ``add`` pierde la carrera: es un replay."""
        perdedor = MagicMock()
        perdedor.contains.return_value = False
        perdedor.add.return_value = False
        with patch("shared.auth_core._get_nonce_store", return_value=perdedor):
            assert verify_oauth_state(generate_oauth_state()) is False

    def test_firma_alterada_o_caducado(self):
        state = generate_oauth_state()
        assert verify_oauth_state(state[:-4] + "0000") is False
        assert verify_oauth_state(state, max_age=0) is False

    @pytest.mark.parametrize("state", ["", "bad:format", "nonce:notanumber:sig"])
    def test_mal_formado(self, state):
        assert verify_oauth_state(state) is False

    def test_el_nonce_solo_se_extrae_del_formato_esperado(self):
        nonce = oauth_state_nonce(generate_oauth_state())
        assert nonce is not None
        assert len(nonce) == 32
        assert oauth_state_nonce("not:a:nonce") is None


@pytest.fixture()
def jwks_get() -> Iterator[MagicMock]:
    """``httpx.get`` sustituido, con la caché de claves vacía antes y después."""
    identity.reset_oidc_caches()
    with patch("httpx.get") as get:
        yield get
    identity.reset_oidc_caches()


@pytest.fixture()
def google_firmante(jwks_get: MagicMock) -> Callable[..., str]:
    """Clave RSA efímera servida como JWKS de Google; devuelve un firmador de claims."""
    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numeros = clave.public_key().public_numbers()

    def _b64u(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    def _uint(valor: int) -> str:
        return _b64u(valor.to_bytes((valor.bit_length() + 7) // 8, "big"))

    # Sin "x5c": el endpoint v3 de Google no lo trae, y exigirlo tumbaba todo login.
    jwk = {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": "kid-g"}
    jwks_get.return_value.json.return_value = {
        "keys": [{**jwk, "n": _uint(numeros.n), "e": _uint(numeros.e)}]
    }

    def _firmar(**overrides: object) -> str:
        claims = {
            "iss": "https://accounts.google.com",
            "aud": "client-id",
            "sub": "google-subject",
            "exp": int(time.time()) + 300,
            "email_verified": True,
            "nonce": "n-1",
            **overrides,
        }
        header = _b64u(json.dumps({"alg": "RS256", "kid": "kid-g"}).encode())
        cuerpo = _b64u(json.dumps(claims).encode())
        firma = clave.sign(f"{header}.{cuerpo}".encode(), padding.PKCS1v15(), hashes.SHA256())
        return f"{header}.{cuerpo}.{_b64u(firma)}"

    return _firmar


@pytest.mark.parametrize("iss", ["accounts.google.com", "https://accounts.google.com"])
def test_verify_google_id_token_acepta_los_dos_emisores_de_google(google_firmante, jwks_get, iss):
    claims = verify_google_id_token(
        google_firmante(iss=iss), audience="client-id", expected_nonce="n-1"
    )

    assert claims is not None
    assert (claims["iss"], claims["sub"]) == (iss, "google-subject")
    jwks_get.assert_called_once()
    assert jwks_get.call_args.args == (auth_core._GOOGLE_JWKS_URL,)


@pytest.mark.parametrize(
    ("claims", "aceptado"),
    [
        ({"iss": "https://evil.example"}, False),
        ({"iss": "https://accounts.google.com.evil.example"}, False),
        ({"iss": ""}, False),
        # El genérico exige el booleano; Google sigue aceptando también ``"true"``.
        ({"email_verified": "true"}, True),
        ({"email_verified": False}, False),
        ({"email_verified": "false"}, False),
        ({"email_verified": None}, False),
    ],
)
def test_verify_google_id_token_emisor_y_email_verified(google_firmante, claims, aceptado):
    token = google_firmante(**claims)

    resultado = verify_google_id_token(token, audience="client-id", expected_nonce="n-1")
    assert (resultado is not None) is aceptado


class TestVerifyPassword:
    def test_empty_hash_returns_false(self):
        assert verify_password("test", "") is False

    @pytest.mark.parametrize("error", [VerifyMismatchError(), RuntimeError("boom")])
    def test_un_error_de_argon2_no_verifica(self, error):
        with patch("argon2.PasswordHasher") as hasher:
            hasher.return_value.verify.side_effect = error
            assert verify_password("x", "$argon2id$hash") is False

    def test_un_error_de_bcrypt_no_verifica(self):
        with patch("bcrypt.checkpw", side_effect=Exception("bad")):
            assert verify_password("x", "$2b$12$somehash") is False

    def test_argon2_verifica_de_verdad_un_hash_de_hash_password(self):
        almacenado = hash_password("correcta horse battery")

        assert almacenado.startswith("$argon2id$")
        assert verify_password("correcta horse battery", almacenado) is True
        assert verify_password("otra", almacenado) is False

    def test_sin_argon2_un_hash_argon2_no_verifica_ni_cae_a_bcrypt(self):
        almacenado = hash_password("secreta")
        with (
            patch.dict("sys.modules", {"argon2": None, "argon2.exceptions": None}),
            patch("bcrypt.checkpw") as checkpw,
        ):
            assert verify_password("secreta", almacenado) is False
        checkpw.assert_not_called()

    def test_sin_argon2_hash_password_cae_a_bcrypt_verificable(self):
        # rounds=4: el coste del KDF no es lo que se comprueba aquí.
        with (
            patch.dict("sys.modules", {"argon2": None}),
            patch("bcrypt.gensalt", return_value=bcrypt.gensalt(rounds=4)),
        ):
            almacenado = hash_password("secreta")

        assert almacenado.startswith("$2b$")
        assert verify_password("secreta", almacenado) is True
        assert verify_password("otra", almacenado) is False


def test_csv_set():
    assert csv_set("Alice@Example.COM, bob@test.org, ") == {"alice@example.com", "bob@test.org"}


class TestOAuthEmailAllowed:
    @pytest.fixture()
    def ajustar(self, monkeypatch) -> Callable[..., None]:
        def _ajustar(env: str, emails: str = "", dominios: str = "") -> None:
            monkeypatch.setattr(settings, "ENV", env)
            monkeypatch.setattr(settings, "OAUTH_ALLOWED_EMAILS", emails)
            monkeypatch.setattr(settings, "OAUTH_ALLOWED_DOMAINS", dominios)

        return _ajustar

    @pytest.mark.parametrize(
        ("emails", "dominios", "email", "permitido"),
        [
            ("admin@test.com", "", "admin@test.com", True),
            ("", "allowed.com", "user@allowed.com", True),
            ("other@test.com", "other.com", "user@bad.com", False),
        ],
    )
    def test_lista_estatica(self, ajustar, emails, dominios, email, permitido):
        ajustar("dev", emails, dominios)
        assert oauth_email_allowed(email) is permitido

    @pytest.mark.parametrize("entorno", ["prod", "staging"])
    def test_listas_vacias_fuera_de_desarrollo_deniegan(self, ajustar, entorno):
        """Vacío significa «mira ``access_grants``»: con ``True``, el callback no
        consultaría la tabla y el login quedaría abierto."""
        ajustar(entorno)
        assert oauth_email_allowed("anyone@test.com") is False

    @pytest.mark.parametrize(
        "email",
        [
            # Tras el último `@` hay un dominio permitido, pero la dirección no es de ese dominio.
            "x@evil.com@example.com",
            "@example.com",
            # Sin `@` no hay dirección, aunque la cadena coincida con una entrada.
            "example.com",
            "persona@",
            "@",
            "",
        ],
    )
    def test_lo_que_no_tiene_forma_de_direccion_se_deniega(self, ajustar, email):
        ajustar("prod", "example.com,persona@", "example.com")
        assert oauth_email_allowed(email) is False

    @pytest.mark.parametrize(("entorno", "dominios"), [("prod", "*"), ("dev", "")])
    def test_ni_el_comodin_ni_desarrollo_aceptan_una_direccion_mal_formada(
        self, ajustar, entorno, dominios
    ):
        ajustar(entorno, dominios=dominios)
        assert oauth_email_allowed("x@evil.com@example.com") is False
        assert oauth_email_allowed("persona@example.com") is True


@pytest.mark.parametrize(
    ("email", "partes"),
    [
        ("  Ana@Example.COM ", ("ana@example.com", "example.com")),
        ("x@evil.com@example.com", None),
        ("example.com", None),
        ("@example.com", None),
        ("persona@", None),
        ("@", None),
        ("", None),
        ("   ", None),
    ],
)
def test_oauth_email_parts(email, partes):
    """Una dirección es exactamente un ``@`` con algo a cada lado."""
    assert oauth_email_parts(email) == partes


def test_oauth_email_is_admin(monkeypatch):
    monkeypatch.setattr(settings, "OAUTH_ADMIN_EMAILS", "admin@test.com,boss@test.com")
    assert oauth_email_is_admin("Admin@Test.COM") is True
    assert oauth_email_is_admin("user@test.com") is False


def test_el_challenge_pkce_es_el_s256_del_verifier():
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) > 10
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == challenge
