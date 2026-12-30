"""Verificación genérica de ``id_token`` OIDC (``shared.identity``), con tokens firmados."""

from __future__ import annotations

import inspect
import time
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from shared import identity
from tests.oidc_comun import CLIENT_ID, DISCOVERY, NONCE, TENANT, claims_de_entra, firmar
from tests.oidc_comun import clave_rsa as clave_rsa


def _verificar(token: str, **cambios: Any) -> dict[str, Any] | None:
    esperado = {
        "jwks_uri": DISCOVERY["jwks_uri"],
        "issuer": DISCOVERY["issuer"],
        "audience": CLIENT_ID,
        "expected_nonce": NONCE,
        "email_verified_claim": "xms_edov",
    }
    return identity.verify_oidc_id_token(token, **{**esperado, **cambios})


def test_acepta_un_token_bien_firmado_de_un_tenant_cualquiera(clave_rsa):
    emitidos = claims_de_entra()

    assert _verificar(firmar(clave_rsa, emitidos)) == emitidos
    # El segundo se verifica con las claves en caché.
    assert _verificar(firmar(clave_rsa, emitidos)) == emitidos


def test_rechaza_una_firma_de_otra_clave(clave_rsa):
    intrusa = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    assert _verificar(firmar(intrusa, claims_de_entra())) is None


def test_rechaza_un_kid_desconocido(clave_rsa):
    assert _verificar(firmar(clave_rsa, claims_de_entra(), kid="kid-que-no-existe")) is None


@pytest.mark.parametrize(
    "cambios",
    [
        # La plantilla `{tenantid}` se rellena con el `tid` del token.
        pytest.param({"iss": "https://login.microsoftonline.com/otro/v2.0"}, id="iss-de-otro-tid"),
        # `hmac.compare_digest` con `str` lanza TypeError ante un no ASCII.
        pytest.param({"iss": "https://login.microsoftonline.com/ñ/v2.0"}, id="iss-no-ascii"),
        pytest.param({"aud": "otra-aplicacion"}, id="audiencia-ajena"),
        pytest.param({"aud": [CLIENT_ID, "otra"]}, id="varias-audiencias-sin-azp"),
        # Emitido para otra aplicación, aunque nos nombre entre las audiencias.
        pytest.param({"aud": [CLIENT_ID, "otra"], "azp": "otra"}, id="azp-ajeno"),
        pytest.param({"nonce": "otro"}, id="nonce-distinto"),
        pytest.param({"sub": ""}, id="sub-vacio"),
        pytest.param({"exp": int(time.time()) - 3600}, id="caducado"),
        pytest.param({"exp": "mañana"}, id="exp-ilegible"),
        pytest.param({"exp": None}, id="exp-nulo"),
        # El correo tiene que constar como verificado (ADR-037), y solo vale el
        # booleano JSON: ante una cadena o un número se rechaza.
        pytest.param({"xms_edov": None}, id="sin-xms_edov"),
        pytest.param({"xms_edov": False}, id="xms_edov-falso"),
        pytest.param({"xms_edov": "true"}, id="xms_edov-cadena"),
        pytest.param({"xms_edov": 1}, id="xms_edov-numero"),
    ],
)
def test_rechaza_un_token_firmado_con_un_claim_que_no_cuadra(clave_rsa, cambios):
    assert _verificar(firmar(clave_rsa, claims_de_entra(**cambios))) is None


@pytest.mark.parametrize(
    "cambios",
    [{"aud": [CLIENT_ID]}, {"aud": [CLIENT_ID, "otra"], "azp": CLIENT_ID}],
    ids=["lista-con-una-audiencia", "azp-propio"],
)
def test_admite_una_lista_de_audiencias_emitida_para_la_aplicacion(clave_rsa, cambios):
    assert _verificar(firmar(clave_rsa, claims_de_entra(**cambios))) is not None


@pytest.mark.parametrize(
    ("iss", "entra"),
    [
        ("https://otro.example", True),
        (f"https://login.microsoftonline.com/{TENANT}/v2.0", True),
        ("https://tercero.example", False),
    ],
)
def test_admite_una_coleccion_de_emisores_con_plantilla(clave_rsa, iss, entra):
    emisores = ("https://otro.example", DISCOVERY["issuer"])
    token = firmar(clave_rsa, claims_de_entra(iss=iss))

    assert (_verificar(token, issuer=emisores) is not None) is entra


def test_sin_claim_exigido_no_se_mira_ninguno(clave_rsa):
    """Un proveedor que acredita el correo por otra vía lo dice pasando ``None``."""
    token = firmar(clave_rsa, claims_de_entra(xms_edov=None))

    assert _verificar(token, email_verified_claim=None) is not None


def test_el_claim_exigido_es_obligatorio_en_la_firma_de_la_funcion():
    """Sin valor por defecto: quien añada un proveedor tiene que decidirlo."""
    parametro = inspect.signature(identity.verify_oidc_id_token).parameters["email_verified_claim"]
    assert parametro.default is inspect.Parameter.empty
    assert parametro.kind is inspect.Parameter.KEYWORD_ONLY


def test_el_documento_de_descubrimiento_se_cachea(monkeypatch):
    """Una llamada por TTL: si no, cada login saldría a la red del proveedor."""
    url = "https://ejemplo.test/.well-known/x"
    llamadas: list[str] = []

    def _fake(pedida: str) -> dict[str, Any]:
        llamadas.append(pedida)
        return {"issuer": "https://ejemplo.test", "jwks_uri": "https://ejemplo.test/keys"}

    identity.reset_oidc_caches()
    monkeypatch.setattr(identity, "_http_get_json", _fake)

    assert identity.fetch_discovery_document(url) == identity.fetch_discovery_document(url)
    assert llamadas == [url]
