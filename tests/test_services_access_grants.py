"""Quién entra por OAuth y qué no se puede conceder por dominio."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from db.access_grants import ConcesionInvalida
from services.access_grants import acceso_oauth_permitido
from shared.concesiones_acceso import DOMINIOS_DE_CORREO_PUBLICO, validar_concesion

#: Escrita otra vez a propósito: quitar un dominio de la constante tiene que romper un test.
_PROVEEDORES_PUBLICOS = (
    "gmail.com",
    "googlemail.com",
    "outlook.com",
    "outlook.es",
    "hotmail.com",
    "hotmail.es",
    "live.com",
    "msn.com",
    "yahoo.com",
    "yahoo.es",
    "icloud.com",
    "me.com",
    "proton.me",
    "protonmail.com",
    "gmx.com",
    "gmx.es",
    "aol.com",
    "zoho.com",
    "yandex.com",
    "mail.com",
    "telefonica.net",
    "movistar.es",
    "orange.es",
    "ono.com",
)


def test_la_lista_es_la_que_se_decidio():
    assert frozenset(_PROVEEDORES_PUBLICOS) == DOMINIOS_DE_CORREO_PUBLICO


@pytest.mark.parametrize(
    "dominio",
    # Con los de país y los desechables, que no están en la constante sino en las listas.
    [
        *_PROVEEDORES_PUBLICOS,
        "hotmail.fr",
        "yahoo.fr",
        "vodafone.es",
        "yopmail.com",
        "x.yopmail.com",
    ],
)
def test_de_un_proveedor_publico_se_concede_el_email_y_no_el_dominio(dominio):
    validar_concesion("email", f"quien-sea@{dominio}")
    with pytest.raises(ConcesionInvalida) as rechazo:
        validar_concesion("domain", dominio)

    # El mensaje llega tal cual al administrador (422): qué dominio es y qué hacer.
    mensaje = str(rechazo.value)
    assert dominio in mensaje
    assert "email" in mensaje.lower()


@pytest.mark.parametrize(
    "dominio",
    # Parecerse a un proveedor público no es serlo.
    ["empresa.example", "gmail.com.empresa.example", "migmail.com"],
)
def test_el_dominio_de_una_empresa_se_concede(dominio):
    validar_concesion("domain", dominio)


@pytest.mark.parametrize(
    ("estatica", "dinamica", "permitido", "consultas"),
    [
        pytest.param(True, None, True, 0, id="la_lista_estatica_basta_sin_tocar_la_base"),
        pytest.param(False, {"return_value": True}, True, 1, id="concesion_dinamica"),
        pytest.param(False, {"return_value": False}, False, 1, id="sin_concesion"),
        pytest.param(False, {"side_effect": RuntimeError("bd caída")}, False, 1, id="fail_closed"),
    ],
)
def test_acceso_oauth_permitido(estatica, dinamica, permitido, consultas):
    with (
        patch("services.access_grants.oauth_email_allowed", return_value=estatica),
        patch("db.access_grants.is_access_granted", **(dinamica or {})) as consultar,
    ):
        assert acceso_oauth_permitido("ana@empresa.example") is permitido
    assert [llamada.args for llamada in consultar.call_args_list] == (
        [("ana@empresa.example",)] * consultas
    )
