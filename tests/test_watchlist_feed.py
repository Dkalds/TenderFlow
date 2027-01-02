"""La credencial del feed Atom de las alertas (``GET /watchlist/feed.xml``).

El recorrido feliz está en ``tests/test_escenario_feed_alertas.py``. El feed es la única
ruta que acepta la clave en la URL, así que es la que más fácil abre de más.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

import pytest

from tests.claves import clave_de_prueba
from tests.escenarios import abrir_sesion, sembrar_licitacion
from tests.recorridos import exigir, maquina, navegador

pytestmark = pytest.mark.usefixtures("kdf_barato")

_RUTA = "/api/v1/watchlist/feed.xml"


def _feed(token: str, codigo: int, **parametros: Any) -> str:
    """El feed con la clave en ``?token=``, que es como lo pide un lector."""
    respuesta = navegador().get(_RUTA, params={"token": token, **parametros})
    assert respuesta.status_code == codigo, respuesta.text
    return str(respuesta.text)


def test_la_clave_abre_solo_las_reglas_de_su_titular(client):
    sembrar_licitacion("EXP-A", "Software de A", cpv="72200000", fecha_limite="2999-12-31")
    ana, berta = abrir_sesion("feed-a@example.com", client), abrir_sesion("feed-b@example.com")
    exigir(ana.post("/watchlist/rules", json={"nombre": "Software", "cpv": "72"}), 201)
    de_ana, de_berta = (
        clave_de_prueba("Feed", scopes="watchlist:read", user_id=sesion.user_id)
        for sesion in (ana, berta)
    )

    # La cabecera vale igual que el token.
    por_cabecera = maquina(de_ana).get(_RUTA)
    assert por_cabecera.status_code == 200, por_cabecera.text
    assert "urn:licitacion:EXP-A" in por_cabecera.text
    assert "urn:licitacion:EXP-A" in _feed(de_ana, 200)
    assert "urn:licitacion:EXP-A" not in _feed(de_berta, 200)
    # Pedir la organización de otra persona.
    _feed(de_ana, 403, organization_id=berta.organization_id)


def test_el_feed_es_xml_valido_con_cualquier_titulo(client):
    """Un título llega como lo publica la fuente, a veces con caracteres de control."""
    titulo = "Software <y> soporte\x0bde gestión\x02"
    sembrar_licitacion("EXP-A", titulo, cpv="72200000", fecha_limite="2999-12-31")
    ana = abrir_sesion("feed-xml@example.com", client)
    exigir(ana.post("/watchlist/rules", json={"nombre": "Software", "cpv": "72"}), 201)
    clave = clave_de_prueba("Feed", scopes="watchlist:read", user_id=ana.user_id)

    feed = ET.fromstring(_feed(clave, 200))  # noqa: S314 -- XML propio
    titulos = [t.text for t in feed.iter("{http://www.w3.org/2005/Atom}title")]
    assert titulos == ["Alertas de Outvey", "Software <y> soporte\nde gestión"]


def test_lo_que_llega_hoy_no_cae_del_feed_por_haberse_publicado_antes(client):
    """Cada regla elige las suyas por llegada: cortar luego por publicación las tiraba."""
    for lic_id, cpv, publicada, llegada in (
        ("TARDE", "72200000", "2026-04-01", "2026-06-02T08:00:00+00:00"),
        ("ANTES", "45000000", "2026-05-01", "2026-05-01T08:00:00+00:00"),
    ):
        sembrar_licitacion(
            lic_id,
            f"Expediente {lic_id}",
            cpv=cpv,
            fecha_publicacion=publicada,
            primera_extraccion=llegada,
            fecha_limite="2999-12-31",
        )
    ana = abrir_sesion("feed-tarde@example.com", client)
    for cpv in ("72", "45"):
        exigir(ana.post("/watchlist/rules", json={"nombre": cpv, "cpv": cpv}), 201)
    clave = clave_de_prueba("Feed", scopes="watchlist:read", user_id=ana.user_id)

    feed = _feed(clave, 200, limit=1)
    assert "urn:licitacion:TARDE" in feed
    assert "urn:licitacion:ANTES" not in feed
    assert "<updated>2026-06-02T08:00:00Z</updated>" in feed


def test_sin_el_scope_o_sin_clave_valida_no_abre(client):
    """La clave que nace por defecto (``data:read``) lee el mercado, no lo personal."""
    ana = abrir_sesion("feed-sin-scope@example.com", client)
    creada = exigir(ana.post("/me/keys", json={"name": "Feed"}), 201)

    _feed(creada["api_key"], 403)
    _feed("no-es-una-clave", 401)
