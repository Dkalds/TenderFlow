"""Firma v2 con sello de tiempo y material de rotación (Ola 1 · Webhooks), sin Postgres.

Fijan el **contrato con el receptor**: la receta de ``docs/integraciones/webhooks.md``
la copian integraciones ajenas, y un cambio de un carácter en el separador las
rompería a todas en silencio. La entrega y el reintento están en ``tests/test_webhooks.py``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime

import pytest

import db.webhooks as wh
from api.scopes import required_scope_for_request
from shared import crypto

# Vector fijo. Si cambia, cambia el contrato con los receptores: no se «arregla»
# el test, se abre un RFC (política de AGENTS.md §5, contrato público).
_SECRET = "whsec_test_0123456789"  # pragma: allowlist secret
_CUERPO = b'{"event":"watchlist_match","data":{"id":1},"timestamp":"2026-09-14T10:00:00+00:00"}'
_SELLO = 1789380000
_CABECERAS = {
    "X-Webhook-Signature": (
        "sha256="
        "4050ceacee47716349fef0cce53d2ecd6eb22b28b41901a58bae21f1ab42aae5"  # pragma: allowlist secret
    ),
    "X-Webhook-Timestamp": str(_SELLO),
    "X-Webhook-Signature-V2": (
        "v2="
        "99da46ec8f21db95b672e6add98f2e0a8ff301fbc51f480f905122d47417dbcd"  # pragma: allowlist secret
    ),
}


def _verificar_como_el_doc(
    secret: str, cabeceras: dict[str, str], cuerpo: bytes, *, ahora: float
) -> bool:
    """La receta Python de ``docs/integraciones/webhooks.md``, con el reloj inyectado."""
    try:
        timestamp = int(cabeceras["X-Webhook-Timestamp"])
    except (KeyError, ValueError):
        return False
    if abs(ahora - timestamp) > crypto.VENTANA_REPLAY_S:
        return False
    esperada = hmac.new(
        secret.encode("utf-8"), f"{timestamp}.".encode("ascii") + cuerpo, hashlib.sha256
    ).hexdigest()
    recibida = cabeceras.get("X-Webhook-Signature-V2", "").removeprefix("v2=")
    return hmac.compare_digest(esperada, recibida)


def test_el_vector_de_firma() -> None:
    assert crypto.cabeceras_de_firma(secret=_SECRET, body=_CUERPO, timestamp=_SELLO) == _CABECERAS


def test_otro_sello_cambia_la_v2_y_no_la_v1() -> None:
    """Es lo que distingue una firma con replay de una sin él."""
    otras = crypto.cabeceras_de_firma(secret=_SECRET, body=_CUERPO, timestamp=_SELLO + 1)
    assert otras["X-Webhook-Signature"] == _CABECERAS["X-Webhook-Signature"]
    assert otras["X-Webhook-Signature-V2"] != _CABECERAS["X-Webhook-Signature-V2"]


@pytest.mark.parametrize(
    ("secret", "cuerpo", "sello", "ahora", "vale"),
    [
        pytest.param(_SECRET, _CUERPO, _SELLO, _SELLO + 299, True, id="dentro-de-la-ventana"),
        pytest.param(_SECRET, _CUERPO, _SELLO, _SELLO + 301, False, id="replay"),
        pytest.param(_SECRET, _CUERPO, _SELLO, _SELLO - 301, False, id="del-futuro"),
        pytest.param("otro", _CUERPO, _SELLO, _SELLO, False, id="otro-secret"),
        pytest.param(_SECRET, _CUERPO + b" ", _SELLO, _SELLO, False, id="otro-cuerpo"),
        # Va sobre los bytes crudos: re-serializar el JSON da otra firma.
        pytest.param(
            _SECRET,
            json.dumps(json.loads(_CUERPO)).encode(),
            _SELLO,
            _SELLO,
            False,
            id="cuerpo-reserializado",
        ),
        # El ataque que la v1 no ve: mismo cuerpo, sello «fresco» inventado.
        pytest.param(_SECRET, _CUERPO, _SELLO + 600, _SELLO + 600, False, id="sello-manipulado"),
    ],
)
def test_la_receta_del_receptor(
    secret: str, cuerpo: bytes, sello: int, ahora: int, vale: bool
) -> None:
    cabeceras = {**_CABECERAS, "X-Webhook-Timestamp": str(sello)}
    assert _verificar_como_el_doc(secret, cabeceras, cuerpo, ahora=ahora) is vale


@pytest.mark.parametrize(
    "marca",
    [
        "2026-09-14T10:00:00+00:00",
        "2026-09-14T10:00:00Z",
        "2026-09-14T10:00:00.999999+00:00",
        "2026-09-14 10:00:00+00",  # offset corto de Postgres
        "2026-09-14T10:00:00",  # sin zona: UTC, como escribe now_utc_iso
        "2026-09-14T12:00:00+02:00",
        datetime(2026, 9, 14, 10, 0, tzinfo=UTC),
    ],
    ids=str,
)
def test_segundos_unix_de_formatos_equivalentes(marca: str | datetime) -> None:
    assert crypto.segundos_unix(marca) == _SELLO


def test_una_marca_que_no_es_fecha_lanza() -> None:
    with pytest.raises(ValueError):
        crypto.segundos_unix("ayer por la tarde")


class TestMaterialDeRotacion:
    _CLAVE = "clave-maestra-de-prueba-32-caracteres!!"  # pragma: allowlist secret

    @pytest.mark.parametrize(
        "guardado", [crypto.DERIVED_SECRET_SENTINEL, "derived:v2:", "secreto-legacy-en-claro"]
    )
    def test_sin_rotar_no_hay_material(self, guardado: str) -> None:
        assert crypto.material_de_secreto(guardado) is None

    def test_el_sentinel_rotado_lleva_el_material_y_sigue_siendo_derivado(self) -> None:
        sentinel = crypto.sentinel_rotado("abc")
        assert sentinel == "derived:v2:abc"
        assert crypto.is_derived_secret(sentinel)
        assert crypto.material_de_secreto(sentinel) == "abc"

    def test_un_material_vacio_no_es_una_rotacion(self) -> None:
        with pytest.raises(ValueError):
            crypto.sentinel_rotado("")

    def test_v1_resuelve_igual_que_antes(self) -> None:
        """Los webhooks creados antes de la rotación siguen firmando igual."""
        assert crypto.resolve_derived_secret(
            self._CLAVE, 7, crypto.DERIVED_SECRET_SENTINEL
        ) == crypto.derive_webhook_secret(self._CLAVE, 7)

    def test_el_material_cambia_el_secreto(self) -> None:
        rotado = crypto.resolve_derived_secret(self._CLAVE, 7, crypto.sentinel_rotado("m1"))
        assert rotado == crypto.derive_webhook_secret(self._CLAVE, 7, "m1")
        assert rotado != crypto.derive_webhook_secret(self._CLAVE, 7)
        assert rotado != crypto.resolve_derived_secret(self._CLAVE, 7, crypto.sentinel_rotado("m2"))
        assert rotado != crypto.derive_webhook_secret(self._CLAVE, 8, "m1")

    def test_el_material_nuevo_es_aleatorio_y_url_safe(self) -> None:
        a, b = crypto.nuevo_material_de_secreto(), crypto.nuevo_material_de_secreto()
        assert a != b
        assert len(a) == 22 and a.replace("-", "").replace("_", "").isalnum()


def test_rotar_exige_admin_con_api_key() -> None:
    assert required_scope_for_request("POST", "/api/v1/webhooks/1/rotate-secret") == "admin"


_AHORA = datetime(2026, 9, 14, 11, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("entrega", "sello"),
    [
        pytest.param(
            {"created_at": "2026-09-14T10:00:05+00:00", "payload_json": _CUERPO.decode()},
            _SELLO + 5,
            id="created_at",
        ),
        # Filas anteriores a esta cabecera y llamantes que no lo traen.
        pytest.param({"payload_json": _CUERPO.decode()}, _SELLO, id="el-del-cuerpo"),
        pytest.param({"created_at": "??", "payload_json": _CUERPO.decode()}, _SELLO, id="ilegible"),
        # Sellar con ahora: peor que el sello original, mejor que no reenviar.
        pytest.param({"payload_json": '{"text":"slack"}'}, _SELLO + 3600, id="cuerpo-sin-sello"),
        pytest.param({"payload_json": "no es json"}, _SELLO + 3600, id="cuerpo-que-no-es-json"),
    ],
)
def test_de_donde_sale_el_sello_de_una_entrega(
    monkeypatch: pytest.MonkeyPatch, entrega: dict[str, str], sello: int
) -> None:
    monkeypatch.setattr(wh, "now_utc", lambda: _AHORA)
    assert wh._timestamp_de_entrega(entrega) == sello
