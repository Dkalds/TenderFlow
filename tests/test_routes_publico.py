"""La superficie pública responde **sin autenticación** y no filtra de más.

Qué filas publica y en qué orden lo cubre ``test_publico_repository.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, get_type_hints

import pytest
from pydantic import ValidationError

from api.routes.publico import _a_dto
from db.repositories.publico import FilaLicitacionPublica, refrescar_vista_canonicas
from shared.dto import LicitacionPublica, LotePublico
from shared.public_ref import codificar_ref
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar

_PUBLICO = "/api/v1/publico"
_EXTRAIDO = "2026-08-01T00:00:00+00:00"


def _ficha(id_externo: str) -> str:
    return f"{_PUBLICO}/licitaciones/{codificar_ref(id_externo)}"


@pytest.fixture()
def corpus(api_db) -> None:
    for id_externo, ccaa, cpv, organo in (
        ("R-01", "Comunidad de Madrid", "72000000", "Ayuntamiento de Segovia"),
        ("R-02", "Comunidad de Madrid", "72000000", "Ayuntamiento de Segovia"),
        ("R-03", "Comunidad de Madrid", "72000000", "Ayuntamiento de Segovia"),
        ("R-04", "Castilla y León", "48000000", "Ayuntamiento de Sepúlveda"),
    ):
        sembrar_licitacion(
            id_externo,
            f"Servicio de mantenimiento de sistemas {id_externo}",
            ccaa=ccaa,
            cpv=cpv,
            organo_contratacion=organo,
            fecha_extraccion=_EXTRAIDO,
        )
    # Título corto: existe en base, pero no es publicable.
    sembrar_licitacion("R-99", "Obras")
    refrescar_vista_canonicas()


@pytest.mark.parametrize(
    "ruta",
    [
        f"{_PUBLICO}/licitaciones",
        f"{_PUBLICO}/hubs",
        f"{_PUBLICO}/sitemap/resumen",
        f"{_PUBLICO}/sitemap/entradas",
        _ficha("R-01"),
    ],
)
def test_las_rutas_publicas_no_piden_credenciales_y_declaran_cache(client, corpus, ruta):
    """Un 401 metería en Google un muro de login; sin caché, el tráfico va a Postgres."""
    respuesta = client.get(ruta)
    assert respuesta.status_code == 200
    # `s-maxage` y no la cabecera a secas: el middleware de ETag pone `no-cache` a todo.
    assert "s-maxage" in respuesta.headers["Cache-Control"]


@pytest.mark.parametrize(
    ("query", "expedientes", "total"),
    [
        ("limit=100", {"R-01", "R-02", "R-03", "R-04"}, 4),
        ("ccaa=comunidad-de-madrid", {"R-01", "R-02", "R-03"}, 3),
        ("cpv=48", {"R-04"}, 1),
        ("organo=ayuntamiento-de-sepulveda", {"R-04"}, 1),
    ],
)
def test_el_listado_filtra_y_deja_fuera_lo_no_publicable(client, corpus, query, expedientes, total):
    cuerpo = client.get(f"{_PUBLICO}/licitaciones?{query}").json()
    assert {item["expediente"] for item in cuerpo["items"]} == expedientes
    assert cuerpo["total"] == total


def test_el_listado_devuelve_total_real_y_no_el_de_la_pagina(client, corpus):
    cuerpo = client.get(f"{_PUBLICO}/licitaciones?limit=2").json()
    assert len(cuerpo["items"]) == 2
    assert (cuerpo["total"], cuerpo["limit"], cuerpo["offset"]) == (4, 2, 0)


@pytest.mark.parametrize(
    "ruta",
    [
        "licitaciones?ccaa=Comunidad de Madrid",  # el slug es [a-z0-9-], no el nombre
        "licitaciones?ccaa=../../etc",
        "licitaciones?cpv=abc",
        "licitaciones?cpv=1",  # mínimo dos dígitos
        "licitaciones?limit=0",
        "licitaciones?limit=101",
        "licitaciones?offset=-1",
        "sitemap/entradas?limit=0",
        "sitemap/entradas?offset=-1",
    ],
)
def test_los_parametros_invalidos_se_rechazan_en_el_borde(client, ruta):
    assert client.get(f"{_PUBLICO}/{ruta}").status_code == 422


def test_la_ficha_lleva_cada_columna_a_su_campo(client):
    """El cuerpo entero, con un valor distinto en cada columna para que un cruce se vea.

    Es también la allowlist: un campo del pipeline propio de más rompe la igualdad.
    ``fuente`` va a ``ted`` para que el ``or "placsp"`` de la ruta no acierte por casualidad.
    """
    iguales = {
        "titulo": "Servicio de mantenimiento de sistemas",
        "descripcion": "Mantenimiento evolutivo del ERP municipal",
        "organo_contratacion": "Ayuntamiento de Segovia",
        "importe": 123456.5,
        "moneda": "EUR",
        "cpv": "72267000",
        "tipo_contrato": "2",
        "estado": "ADJ",
        "procedimiento": "9",
        "tramitacion": "1",
        "duracion_valor": 18.0,
        "duracion_unidad": "MON",
        "provincia": "Segovia",
        "ccaa": "Castilla y León",
        "nuts_code": "ES416",
        "url": "https://example.org/anuncio/R-01",
        "fuente": "ted",
    }
    sembrar_licitacion(
        "R-01",
        **iguales,
        fecha_publicacion="2026-08-03",
        fecha_limite="2026-09-15T13:00:00+00:00",
        fecha_inicio="2026-10-01",
        fecha_fin="2027-09-30",
        fecha_extraccion="2026-08-04T06:30:00+00:00",
    )
    lote = {
        "numero": "1",
        "titulo": "Soporte de segundo nivel",
        "cpv": "72611000",
        "importe": 5000.5,
        "fecha_limite": "2026-09-16T10:00:00+02:00",
    }
    insertar("lotes", licitacion_id="R-01", **lote, fecha_extraccion=_EXTRAIDO)

    respuesta = client.get(_ficha("R-01"))

    assert respuesta.status_code == 200
    assert respuesta.json() == {
        **iguales,
        "ref": codificar_ref("R-01"),
        "expediente": "R-01",
        "organo_slug": "ayuntamiento-de-segovia",
        "en_plazo": False,
        "cpv_nombre": "Servicios de mantenimiento y reparación de software",
        # Sin hora ni zona en la fuente, así que sale sin zona: no se inventa UTC.
        "fecha_publicacion": "2026-08-03T00:00:00",
        "fecha_limite": "2026-09-15T13:00:00Z",
        "fecha_inicio": "2026-10-01T00:00:00",
        "fecha_fin": "2027-09-30T00:00:00",
        "actualizado": "2026-08-04T06:30:00Z",
        "lotes": [lote],
    }


def test_una_fecha_con_el_offset_corto_de_postgres_no_rompe_la_ficha(client):
    """``+00`` a secas es como Postgres escribe un ``timestamptz``; pydantic lo rechaza."""
    sembrar_licitacion(
        "R-01", "Servicio de mantenimiento", fecha_limite="2026-08-01 00:45:48.33444+00"
    )
    insertar(
        "lotes",
        licitacion_id="R-01",
        numero="1",
        fecha_limite="2026-09-01 12:00:00+02",
        fecha_extraccion=_EXTRAIDO,
    )

    respuesta = client.get(_ficha("R-01"))

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["fecha_limite"] == "2026-08-01T00:45:48.334440Z"
    assert cuerpo["lotes"][0]["fecha_limite"] == "2026-09-01T12:00:00+02:00"


_FILA: dict[str, Any] = {
    **dict.fromkeys(get_type_hints(FilaLicitacionPublica)),
    "id_externo": "R-01",
    "titulo": "Servicio de mantenimiento",
    "fuente": "placsp",
    "fecha_extraccion": _EXTRAIDO,
}
_LOTE: dict[str, Any] = {"numero": "1", "titulo": None, "cpv": None, "importe": None}


@pytest.mark.parametrize(
    ("cpv", "nombre"),
    [
        ("48820000", "Servidores"),
        ("48820000-2||72310000-1", "Servidores"),  # con dígito de control y varios códigos
        ("48820009", None),  # no es del vocabulario: no se le pone el de su familia
        (None, None),
    ],
)
def test_el_anuncio_lleva_el_nombre_oficial_de_su_cpv(cpv: str | None, nombre: str | None):
    assert _a_dto({**_FILA, "cpv": cpv}).cpv_nombre == nombre


def _ficha_con(**fecha: str) -> LicitacionPublica:
    return LicitacionPublica(ref="x", expediente="x", titulo="x", fuente="x", **fecha)


@pytest.mark.parametrize(
    "fecha",
    [
        pytest.param("31/12/2026", id="dia-mes-anio"),
        # `PgDateTime` completa el offset antes de parsear: solo aquí se nota si `_fecha`
        # informa de la cadena que recibió en vez de la que vio el parser.
        pytest.param("2026-13-01 00:00:00+00", id="offset-corto-mes-imposible"),
    ],
)
@pytest.mark.parametrize(
    ("campo", "construir", "convertir"),
    [
        *(
            pytest.param(campo, _ficha_con, lambda f, c=columna: _a_dto({**_FILA, c: f}), id=campo)
            for columna, campo in [
                ("fecha_publicacion", "fecha_publicacion"),
                ("fecha_limite", "fecha_limite"),
                ("fecha_inicio", "fecha_inicio"),
                ("fecha_fin", "fecha_fin"),
                ("fecha_extraccion", "actualizado"),
            ]
        ),
        pytest.param(
            "fecha_limite",
            lambda **fecha: LotePublico(numero="1", **fecha),
            lambda f: _a_dto(dict(_FILA), [{**_LOTE, "fecha_limite": f}]),
            id="la_de_un_lote",
        ),
    ],
)
def test_una_fecha_ilegible_dice_en_que_campo_esta(
    campo: str, construir: Callable[..., Any], convertir: Callable[[str], Any], fecha: str
):
    """La ruta convierte las fechas antes de construir el DTO, y el error tiene que ser
    el mismo que daría el constructor: modelo, campo, entrada y texto."""
    with pytest.raises(ValidationError) as del_constructor:
        construir(**{campo: fecha})
    with pytest.raises(ValidationError) as de_la_ruta:
        convertir(fecha)

    assert [error["loc"] for error in de_la_ruta.value.errors()] == [(campo,)]
    assert de_la_ruta.value.errors() == del_constructor.value.errors()
    assert str(de_la_ruta.value) == str(del_constructor.value)


@pytest.mark.parametrize(
    "ref",
    [
        pytest.param("!!!!", id="ilegible"),
        pytest.param("A" * 513, id="demasiado_larga"),
        pytest.param(codificar_ref("NO-EXISTE"), id="no_existe"),
        pytest.param(codificar_ref("R-99"), id="existe_pero_no_es_publicable"),
    ],
)
def test_los_404_son_indistinguibles_entre_si(client, corpus, ref):
    """Distinguirlos filtraría qué expedientes existen pero se ocultan."""
    respuesta = client.get(f"{_PUBLICO}/licitaciones/{ref}")
    assert respuesta.status_code == 404
    assert respuesta.json()["detail"] == "No encontrada."


def test_los_hubs_aplican_el_umbral_de_volumen(client, corpus):
    """Con tres anuncios se entra en el índice; el sitemap anuncia toda página de órgano."""
    cuerpo = client.get(f"{_PUBLICO}/hubs").json()

    assert cuerpo["ccaa"] == [
        {
            "slug": "comunidad-de-madrid",
            "nombre": "Comunidad de Madrid",
            "total": 3,
            "en_plazo": 3,
        }
    ]
    assert [(h["codigo"], h["en_plazo"]) for h in cuerpo["cpv"]] == [("72000000", 3)]
    assert [(h["slug"], h["en_plazo"]) for h in cuerpo["organo"]] == [
        ("ayuntamiento-de-segovia", 3)
    ]
    assert cuerpo["organo_slugs"] == ["ayuntamiento-de-segovia", "ayuntamiento-de-sepulveda"]


def test_el_sitemap_cuenta_lo_publicable_y_trae_lo_justo_para_url_y_lastmod(client, corpus):
    assert client.get(f"{_PUBLICO}/sitemap/resumen").json() == {
        "total": 4,
        "actualizado": _EXTRAIDO,
    }
    entradas = client.get(f"{_PUBLICO}/sitemap/entradas?offset=1&limit=2").json()
    assert [e["ref"] for e in entradas] == [codificar_ref("R-02"), codificar_ref("R-03")]
    assert set(entradas[0]) == {"ref", "ccaa", "titulo", "actualizado"}
