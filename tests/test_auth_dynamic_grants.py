"""Allowlist OAuth dinámica sin BD: composición, fail-closed y lo que se decide antes de la tabla.

Los tests con Postgres viven en ``tests/test_access_grants_integration.py``.
"""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from api.routes.auth.comun import _oauth_access_allowed
from db.access_grants import (
    ConcesionInvalida,
    grant_access_request,
    is_access_granted,
    normalize_grant,
)


def test_static_grant_skips_database():
    with (
        patch("services.access_grants.oauth_email_allowed", return_value=True),
        patch("db.access_grants.is_access_granted") as dynamic,
    ):
        assert asyncio.run(_oauth_access_allowed("allowed@example.test")) is True
    dynamic.assert_not_called()


def test_dynamic_grant_allows_email():
    with (
        patch("services.access_grants.oauth_email_allowed", return_value=False),
        patch("db.access_grants.is_access_granted", return_value=True),
    ):
        assert asyncio.run(_oauth_access_allowed("allowed@example.test")) is True


def test_dynamic_allowlist_failure_is_closed():
    with (
        patch("services.access_grants.oauth_email_allowed", return_value=False),
        patch("db.access_grants.is_access_granted", side_effect=RuntimeError("bd caída")),
    ):
        assert asyncio.run(_oauth_access_allowed("unknown@example.test")) is False


@pytest.mark.parametrize(
    "email",
    [
        # Tras el último `@` hay un dominio que sí podría estar concedido.
        "x@evil.com@example.com",
        "@example.com",
        # Sin `@`: es un dominio, no la dirección de nadie.
        "example.com",
        "persona@",
        "@",
        "",
    ],
)
def test_is_access_granted_deniega_sin_consultar_lo_que_no_es_una_direccion(email):
    with patch("db.access_grants.connect_read") as connect_read:
        assert is_access_granted(email) is False
    connect_read.assert_not_called()


def test_normalize_grant_deja_el_valor_como_se_compara():
    assert normalize_grant("email", " Ana@Example.COM ") == "ana@example.com"
    assert normalize_grant("domain", " @Example.COM ") == "example.com"


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("email", "x@evil.com@example.com"),
        ("email", "example.com"),
        ("email", "@example.com"),
        ("email", "persona@"),
        ("email", ""),
        ("email", "ana@localhost"),
        ("email", "ana maria@example.com"),
        ("email", "ana@example.com,"),
        ("domain", "persona@example.com"),
        ("domain", "localhost"),
        ("domain", ""),
        ("domain", "https://example.com"),
        ("domain", "example.com, otro.com"),
        ("domain", ".com"),
    ],
)
def test_normalize_grant_rechaza_lo_que_no_podria_casar_con_nadie(kind, value):
    with pytest.raises(ConcesionInvalida) as error:
        normalize_grant(kind, value)
    # Quien ya capturase ``ValueError`` no se queda sin red.
    assert isinstance(error.value, ValueError)


@pytest.mark.parametrize(
    "email_de_la_solicitud",
    [
        # Conceder este dominio abriría la puerta a cualquier cuenta de Gmail.
        "Quien-Sea@Gmail.com",
        # Sin forma de dirección no hay dominio que conceder.
        "x@evil.com@example.com",
    ],
)
def test_grant_access_request_no_escribe_una_concesion_de_dominio_rechazada(email_de_la_solicitud):
    with patch("db.access_grants.connect") as connect:
        execute = connect.return_value.__enter__.return_value.execute
        execute.return_value.fetchone.return_value = (email_de_la_solicitud, None, "pendiente")
        with pytest.raises(ConcesionInvalida):
            grant_access_request(7, "domain", granted_by=1)

    # El turno y la lectura de la solicitud: ni la concesión ni el cambio de estado.
    turno, lectura = (llamada.args[0] for llamada in execute.call_args_list)
    assert turno.startswith("SELECT pg_advisory_xact_lock(")
    assert lectura.startswith("SELECT email, empresa, estado FROM solicitudes_acceso ")
