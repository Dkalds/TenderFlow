"""La regla del correo corporativo, sin BD: qué dominio se concede y cuál no.

Lo único sustituido es el resolutor de DNS; la validación de la dirección y la
lectura de los MX son las de ``email-validator``.
"""

from __future__ import annotations

from types import SimpleNamespace

import dns.exception
import dns.resolver
import pytest

from services.concesion_automatica import DominioSinComprobar, _motivo_para_no_conceder
from shared.concesiones_acceso import dominio_abierto, servidor_abierto


@pytest.fixture()
def dns_falso(monkeypatch):
    """Zona de mentira: ``{dominio: [MX…]}``, una excepción, o nada (NXDOMAIN)."""
    zona: dict[str, object] = {}

    def _resolver(dominio: str, tipo: str):
        registro = zona.get(str(dominio))
        if registro is None:
            raise dns.resolver.NXDOMAIN
        if isinstance(registro, Exception):
            raise registro
        assert isinstance(registro, dict)
        if tipo not in registro:
            raise dns.resolver.NoAnswer
        return registro[tipo]

    resolutor = SimpleNamespace(resolve=_resolver, lifetime=None)
    monkeypatch.setattr(dns.resolver, "get_default_resolver", lambda: resolutor)
    return zona


def _mx(*servidores: str) -> dict[str, object]:
    return {"MX": [SimpleNamespace(preference=10, exchange=f"{s}.") for s in servidores]}


@pytest.mark.parametrize(
    "servidor",
    [
        "mail.cliente.es",
        "aspmx.l.google.com",
        "smtp.google.com",
        "cliente-es.mail.protection.outlook.com",
    ],
)
def test_un_dominio_con_correo_propio_o_contratado_se_concede(dns_falso, servidor):
    dns_falso["cliente.es"] = _mx(servidor)
    assert _motivo_para_no_conceder("ana@cliente.es") is None


@pytest.mark.parametrize(
    ("registro", "motivo"),
    [
        pytest.param(None, "dominio_sin_correo", id="no existe"),
        pytest.param(_mx(""), "dominio_sin_correo", id="MX nulo"),
        pytest.param({"TXT": []}, "dominio_sin_correo", id="sin MX ni A"),
        pytest.param(
            {"A": [SimpleNamespace(address="93.184.215.14")]}, "dominio_sin_correo", id="solo web"
        ),
        pytest.param(_mx("gmail-smtp-in.l.google.com"), "correo_publico", id="MX de Gmail"),
        pytest.param(
            _mx("hotmail-fr.olc.protection.outlook.com"), "correo_publico", id="MX de Hotmail"
        ),
        pytest.param(
            _mx("mail.cliente.es", "mail2.mailinator.com"), "correo_publico", id="MX desechable"
        ),
    ],
)
def test_lo_que_no_es_corporativo_se_queda_en_la_cola(dns_falso, registro, motivo):
    if registro is not None:
        dns_falso["cliente.es"] = registro
    assert _motivo_para_no_conceder("ana@cliente.es") == motivo


@pytest.mark.parametrize("fallo", [dns.exception.Timeout(), dns.resolver.NoNameservers()])
def test_si_el_dns_no_contesta_no_se_decide(dns_falso, fallo):
    dns_falso["cliente.es"] = fallo
    with pytest.raises(DominioSinComprobar):
        _motivo_para_no_conceder("ana@cliente.es")


@pytest.mark.parametrize(
    ("email", "motivo"),
    [
        ("ana@gmail.com", "correo_publico"),
        ("ana@yopmail.com", "correo_publico"),
        ("ana@buzon.yopmail.com", "correo_publico"),
        ("ana@[127.0.0.1]", "direccion_no_valida"),
        ("ana@localhost", "direccion_no_valida"),
        ("ana@cliente_raro.es", "direccion_no_valida"),
        ("a..na@cliente.es", "direccion_no_valida"),
    ],
)
def test_se_descarta_sin_preguntar_al_dns(monkeypatch, email, motivo):
    def _nadie_pregunta() -> None:
        raise AssertionError("no hacía falta consultar el DNS")

    monkeypatch.setattr(dns.resolver, "get_default_resolver", _nadie_pregunta)
    assert _motivo_para_no_conceder(email) == motivo


def test_un_dominio_que_imita_a_otro_con_otro_alfabeto_lo_mira_una_persona(dns_falso):
    dns_falso["xn--clente-rwa.es"] = _mx("mail.cliente.es")
    assert _motivo_para_no_conceder("ana@xn--clente-rwa.es") == "direccion_no_valida"


@pytest.mark.parametrize(
    "dominio",
    [
        # Proveedores de fuera y operadores.
        "gmx.fr",
        "yandex.kz",
        "tutamail.com",
        "bk.ru",
        "free.fr",
        "orange.fr",
        "laposte.net",
        "libero.it",
        "sapo.pt",
        "t-online.de",
        "movistar.com",
        "euskalnet.net",
        "tuta.com",
        "terra.es",
        "ya.com",
        # Desechables y alias anónimos.
        "guerrillamail.net",
        "guerrillamail.info",
        "grr.la",
        "1secmail.com",
        "tempmail.net",
        "minuteinbox.com",
        "temp-mail.io",
        "burnermail.io",
        "simplelogin.com",
        "duck.com",
        # Erratas que recoge otro.
        "hotmial.com",
        "gamil.com",
    ],
)
def test_los_buzones_que_puede_abrir_cualquiera_se_quedan_en_la_cola(dominio):
    assert dominio_abierto(dominio)


@pytest.mark.parametrize(
    "servidor",
    [
        "mx01.emig.gmx.net",
        "mailsec.protonmail.ch",
        "mx.zoho.eu",
        "mx.yandex.ru",
        "mail.tutanota.de",
        "mxs.mail.ru",
        "mx1.simplelogin.co",
        "mx.grr.la",
    ],
)
def test_un_dominio_sin_listar_se_reconoce_por_su_servidor(dns_falso, servidor):
    dns_falso["cliente.es"] = _mx(servidor)
    assert _motivo_para_no_conceder("ana@cliente.es") == "correo_publico"


@pytest.mark.parametrize(
    "servidor",
    ["mx1.mail.ovh.net", "mx00.ionos.es", "cliente-es.mail.protection.outlook.com"],
)
def test_el_correo_de_empresa_contratado_no_es_un_servidor_abierto(servidor):
    assert not servidor_abierto(servidor)


def test_parecerse_a_un_proveedor_publico_no_lo_es():
    assert not dominio_abierto("gmail.com.cliente.es")
    assert not dominio_abierto("migmail.com")
    assert dominio_abierto("ALGO.Mailinator.com.")
