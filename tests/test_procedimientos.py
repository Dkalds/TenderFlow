"""Procedimiento, tramitación y tipo de contrato legibles (``shared.procedimientos``)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from services.classification import tipo_contrato_label
from shared.procedimientos import (
    PROCEDIMIENTOS,
    TIPOS_CONTRATO,
    TRAMITACIONES,
    catalogo,
    codigo_tipo_contrato,
    etiqueta_procedimiento,
    etiqueta_tipo_contrato,
    no_catalogados,
    opciones,
    textos_de_tipo_contrato,
)

CORPUS = Path(__file__).parent / "fixtures" / "placsp"


@pytest.mark.parametrize(
    ("codigo", "etiqueta"),
    [
        ("1", "Abierto"),
        ("9", "Abierto simplificado"),
        # La fuente publica `01` y `1` para lo mismo según el emisor.
        ("01", "Abierto"),
        (" 09 ", "Abierto simplificado"),
        (None, "—"),
        ("", "—"),
        ("   ", "—"),
        # Nunca una etiqueta inventada: el código crudo y nada más.
        ("77", "77"),
    ],
)
def test_etiqueta_de_procedimiento(codigo: str | None, etiqueta: str) -> None:
    assert etiqueta_procedimiento(codigo) == etiqueta


@pytest.mark.parametrize(
    ("codigo", "etiqueta"),
    [
        ("2", "Servicios"),
        ("8", "Privado"),
        # El mapa anterior tenía el 40 y el 50 desplazados.
        ("40", "Colaboración público-privada"),
        ("50", "Patrimonial"),
        ("42", "42"),
        (None, "—"),
    ],
)
def test_etiqueta_de_tipo_de_contrato(codigo: str | None, etiqueta: str) -> None:
    assert etiqueta_tipo_contrato(codigo) == etiqueta
    assert tipo_contrato_label(codigo) == etiqueta  # `classification` delega en el catálogo


def test_etiqueta_de_tramitacion() -> None:
    assert TRAMITACIONES["1"].etiqueta == "Ordinaria"
    assert TRAMITACIONES["2"].etiqueta == "Urgente"


@pytest.mark.parametrize(
    ("codigos", "faltan"),
    [
        (["001"], []),
        # Un hueco de cobertura no es un código sin traducir: son dos métricas.
        ([None, "", "  "], []),
        (["1", "77", "77", None, "42", "9"], ["42", "77"]),
    ],
)
def test_no_catalogados(codigos: list[str | None], faltan: list[str]) -> None:
    assert no_catalogados("procedimiento", codigos) == faltan


@pytest.mark.parametrize("familia", ["procedimiento", "tramitacion", "tipo_contrato"])
def test_toda_entrada_tiene_etiqueta_propia_y_descripcion(familia) -> None:
    """La descripción es el tooltip; dos etiquetas iguales harían el filtro ambiguo."""
    entradas = opciones(familia)
    assert all(e.etiqueta.strip() for e in entradas)
    assert [e.codigo for e in entradas if not re.search(r"\S.*\.$", e.descripcion)] == []
    assert len({e.etiqueta for e in entradas}) == len(entradas)


def test_orden_numerico_y_no_lexicografico() -> None:
    codigos = [c.codigo for c in opciones("procedimiento")]
    assert codigos == sorted(codigos, key=int)


def test_catalogo_es_inmutable() -> None:
    with pytest.raises(TypeError):
        catalogo("procedimiento")["1"] = None  # type: ignore[index]  # es lo que se prueba


@pytest.mark.parametrize(
    ("tag", "familia"), [("ProcedureCode", "procedimiento"), ("UrgencyCode", "tramitacion")]
)
def test_todo_codigo_del_corpus_tiene_etiqueta(tag: str, familia) -> None:
    patron = re.compile(rf"<cbc:{tag}\b[^>]*>([^<]*)</cbc:{tag}>")
    codigos: list[str | None] = []
    for xml in CORPUS.glob("*.xml"):
        codigos.extend(patron.findall(xml.read_text(encoding="utf-8")))
    assert codigos, f"el corpus dejó de traer {tag}"
    assert no_catalogados(familia, codigos) == []


def test_el_catalogo_cubre_las_listas_controladas() -> None:
    # SyndicationTenderingProcessCode-2.07 más TenderingProcessCode-2.13.
    assert set(PROCEDIMIENTOS) == {*(str(n) for n in range(1, 15)), "100", "999"}
    # Sin codelist publicada (el listURI del ATOM da 404): LCSP arts. 116/119/120.
    assert set(TRAMITACIONES) == {"1", "2", "3"}
    # SyndicationContractCode-2.07.
    assert set(TIPOS_CONTRATO) == set(
        ["1", "2", "3", "7", "8", "21", "22", "31", "32", "40", "50", "999"]
    )


@pytest.mark.parametrize(
    ("valor", "codigo"),
    [
        ("2", "2"),
        ("02", "2"),
        ("Serveis", "2"),
        ("services", "2"),
        ("Servizos", "2"),
        ("servicios", "2"),
        ("Contracte de serveis especials (annex IV)", "2"),
        ("Subministraments", "1"),
        ("Subministracións", "1"),
        ("supplies", "1"),
        ("Obres", "3"),
        ("works", "3"),
        ("Concessió de serveis", "22"),
        ("Privat d'Administració Pública", "8"),
        ("Administratiu especial", "7"),
        # Lo que no es ningún tipo no se adivina.
        (None, None),
        ("", None),
        ("  ", None),
        ("Altra legislació sectorial", None),
    ],
)
def test_el_tipo_escrito_como_texto_en_la_pscp_y_ted(valor: str | None, codigo: str | None) -> None:
    assert codigo_tipo_contrato(valor) == codigo


def test_cada_texto_lleva_a_su_codigo() -> None:
    textos = {codigo: textos_de_tipo_contrato(codigo) for codigo in TIPOS_CONTRATO}
    assert "serveis" in textos["2"]
    assert [
        (t, c) for c, suyos in textos.items() for t in suyos if codigo_tipo_contrato(t) != c
    ] == []
