"""Qué títulos son la misma compra y cuál es la convocatoria que se relanza, sin BD.

Los títulos son de expedientes reales leídos en producción el 2027-01-02, o variaciones
de ellos.
"""

from __future__ import annotations

import pytest

from db.repositories.relanzamientos import FilaCandidata
from services.relanzamientos import emparejar, misma_compra
from shared.events import CATALOGO

_LIMPIEZA = "Servicio de limpieza de los edificios municipales y colegios públicos"


@pytest.mark.parametrize(
    ("titulo", "otro", "misma"),
    [
        pytest.param(_LIMPIEZA, _LIMPIEZA.upper(), True, id="mayusculas"),
        pytest.param(
            _LIMPIEZA,
            "Contrato del servicio de limpieza de edificios municipales y colegios publicos",
            True,
            id="solo-cambian-palabras-vacias-y-tildes",
        ),
        pytest.param(
            _LIMPIEZA, "Servicio de limpieza de las playas y zonas verdes", False, id="otra-cosa"
        ),
        pytest.param("Limpieza viaria", "Limpieza viaria", False, id="titulo-demasiado-corto"),
        pytest.param(
            "Obras de reforma del pabellón polideportivo, lote 2",
            "Obras de reforma del pabellón polideportivo, lote 3",
            False,
            id="un-numero-distinto-en-cada-uno",
        ),
    ],
)
def test_misma_compra_por_el_titulo(titulo, otro, misma):
    assert misma_compra(titulo, 100_000.0, otro, 100_000.0) is misma


def test_un_titulo_casi_igual_solo_vale_con_el_mismo_presupuesto():
    titulo = "Suministro e instalación de equipos de climatización en el centro cívico municipal"
    otro = f"{titulo} (segunda convocatoria)".replace(" e instalación", " instalación")
    segunda = f"{titulo} bis"
    assert misma_compra(segunda, 100_000.0, titulo, 100_500.0)
    assert not misma_compra(segunda, 100_000.0, titulo, 120_000.0)
    # Con las mismas palabras sí puede cambiar: subir el presupuesto es lo normal tras un desierto.
    assert misma_compra(titulo, 120_000.0, titulo, 100_000.0)
    assert misma_compra(otro, 120_000.0, titulo, 100_000.0)


_SOPORTE = "Soporte microinformático (CAU) para la Autoridad Portuaria de Bilbao"


@pytest.mark.parametrize(
    "nueva",
    [
        # Publicada con 210.000 € tras la de 180.000 €.
        f"{_SOPORTE} (segunda licitación).",
        f"{_SOPORTE}. -2ª convocatoria-",
        f"{_SOPORTE}, 2.ª convocatoria",
        f"{_SOPORTE} (segunda convocatoria por haberse declarado desierta la anterior licitación)",
        f"{_SOPORTE} (segunda licitación, por quedar desierta la primera convocatoria)",
        f"{_SOPORTE} (licitación tras desierto)",
        f"Segona convocatòria: {_SOPORTE}",
        f"Nova licitació de {_SOPORTE}",
    ],
)
def test_decir_que_es_la_segunda_no_resta_parecido(nueva):
    assert misma_compra(nueva, 210_000.0, _SOPORTE, 180_000.0)


@pytest.mark.parametrize(
    ("nueva", "anterior"),
    [
        # Compras sucesivas de un sistema dinámico: el ordinal es lo que las distingue.
        (
            "Suministro de material y equipos informáticos (3ª Licitación)",
            "Suministro de material y equipos informáticos (2ª Licitación)",
        ),
        # «Segunda» a secas es parte del objeto.
        (
            "Urbanización del sector norte y accesos al polígono, segunda fase",
            "Urbanización del sector norte y accesos al polígono, primera fase",
        ),
    ],
)
def test_un_ordinal_que_distingue_la_compra_si_cuenta(nueva, anterior):
    assert not misma_compra(nueva, 120_000.0, anterior, 100_000.0)


@pytest.mark.parametrize(
    ("esta", "otra"),
    [
        ("edificio B", "edificio A"),
        ("lote C", "lote B"),
        ("lot. C", "lot. B"),
        ("fase II", "fase I"),
        ("fase V", "fase I"),
        ("fase III", "fase II"),
        ("segunda fase", "primera fase"),
    ],
)
def test_la_letra_o_el_romano_de_una_parte_distingue_la_compra(esta, otra):
    obra = "Reforma de la climatización del pabellón polideportivo municipal, "
    assert not misma_compra(obra + esta, 100_000.0, obra + otra, 100_000.0)
    assert not misma_compra(obra + esta, 180_000.0, obra + otra, 100_000.0)
    # La misma parte sí vuelve a salir, también con otro presupuesto.
    assert misma_compra(obra + esta, 180_000.0, obra + esta, 100_000.0)


def test_la_conjuncion_no_nombra_una_parte():
    titulo = "Limpieza de la zona e instalaciones, edificio y colegios municipales"
    sin_conjuncion = "Limpieza de zona, instalaciones, edificio, colegios municipales"
    assert misma_compra(titulo, 180_000.0, sin_conjuncion, 100_000.0)


def test_el_ajuste_del_aviso_no_da_por_cierto_lo_que_se_deduce():
    assert CATALOGO["licitacion.relanzada"].etiqueta_ajustes.startswith("Parece que ")


def _candidata(anterior_id: str, *, fallida: bool, titulo: str = _LIMPIEZA) -> FilaCandidata:
    return FilaCandidata(
        licitacion_id="NUEVA",
        titulo=_LIMPIEZA,
        presupuesto=100_000.0,
        anterior_id=anterior_id,
        anterior_titulo=titulo,
        anterior_presupuesto=100_000.0,
        anterior_fallida=fallida,
    )


def test_se_relanza_la_convocatoria_inmediata():
    """Las filas vienen de la más reciente a la más antigua."""
    desierta, adjudicada = _candidata("A", fallida=True), _candidata("B", fallida=False)
    assert emparejar([desierta, adjudicada]) == {"NUEVA": "A"}
    assert emparejar([adjudicada, desierta]) == {}
    # Otra compra del mismo órgano por medio no corta la cadena.
    otra = _candidata("C", fallida=False, titulo="Limpieza de las playas y zonas verdes")
    assert emparejar([otra, desierta]) == {"NUEVA": "A"}
