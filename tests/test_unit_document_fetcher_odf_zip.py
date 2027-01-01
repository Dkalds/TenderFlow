"""OpenDocument con la biblioteca estándar (sin ``odfpy``) y ZIP endurecido.

Los binarios se construyen aquí para que cada caso diga exactamente qué trae el
fichero: un ``DOCTYPE``, una entrada con ``..``, una bomba.
"""

from __future__ import annotations

import sys
import tracemalloc
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from scraper import _document_extractors, _lectura
from scraper._document_extractors import (
    CONTENT_TYPE_ODP,
    CONTENT_TYPE_ODS,
    CONTENT_TYPE_ODT,
    CONTENT_TYPE_ZIP,
    DocumentFetchError,
    UnsupportedDocumentError,
    _resolver_content_type,
    supported_content_types,
)
from scraper.document_fetcher import _extract_paginas, extraer_paginas
from tests.documentos_comun import texto_de, zip_de

_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"'
)


def _odf(cuerpo: str, *, mimetype: str = CONTENT_TYPE_ODT, prologo: str = "") -> bytes:
    """Un documento OpenDocument mínimo con *cuerpo* dentro de ``office:body``."""
    contenido = (
        f'<?xml version="1.0" encoding="UTF-8"?>{prologo}'
        f"<office:document-content {_NS}><office:body>{cuerpo}</office:body>"
        "</office:document-content>"
    )
    return zip_de({"mimetype": mimetype.encode(), "content.xml": contenido.encode()})


def _odt(texto: str) -> bytes:
    return _odf(f"<office:text><text:p>{texto}</text:p></office:text>")


def _celda(*parrafos: str) -> str:
    dentro = "".join(f"<text:p>{p}</text:p>" for p in parrafos)
    return f"<table:table-cell>{dentro}</table:table-cell>"


def _fila(*celdas: str) -> str:
    return f"<table:table-row>{''.join(celdas)}</table:table-row>"


class TestOpenDocument:
    @pytest.mark.parametrize(
        ("content_type", "cuerpo", "texto"),
        [
            pytest.param(
                CONTENT_TYPE_ODT,
                "<office:text><text:h>PLIEGO DE PRESCRIPCIONES</text:h>"
                "<text:p>Objeto:<text:s/>mantenimiento<text:s text:c='2'/>SAP</text:p>"
                "<text:p>Plazo<text:tab/>24 meses<text:line-break/>prorrogable</text:p>"
                "<text:p/></office:text>",
                "PLIEGO DE PRESCRIPCIONES\nObjeto: mantenimiento  SAP\n"
                "Plazo\t24 meses\nprorrogable",
                id="parrafos-encabezados-y-espacios",
            ),
            pytest.param(
                CONTENT_TYPE_ODT,
                "<office:text><table:table>"
                + _fila(_celda("Criterio"), _celda("Puntos"))
                + _fila(_celda("Precio", "(fórmula)"), _celda(), _celda("60"))
                + "</table:table></office:text>",
                "Criterio | Puntos\nPrecio (fórmula) | 60",
                id="filas-de-tabla",
            ),
            pytest.param(
                CONTENT_TYPE_ODT,
                "<office:text><text:tracked-changes><text:changed-region><text:deletion>"
                "<text:p>importe anterior 1.000 €</text:p>"
                "</text:deletion></text:changed-region></text:tracked-changes>"
                "<text:p>Importe: 2.000 €"
                "<office:annotation><text:p>comentario interno</text:p></office:annotation>"
                "</text:p></office:text>",
                "Importe: 2.000 €",
                id="sin-lo-borrado-ni-los-comentarios",
            ),
            pytest.param(
                CONTENT_TYPE_ODS,
                "<office:spreadsheet><table:table>"
                + _fila(_celda("Lote 1"), _celda("120.000"))
                + "</table:table></office:spreadsheet>",
                "Lote 1 | 120.000",
                id="ods",
            ),
            pytest.param(
                CONTENT_TYPE_ODP,
                "<office:presentation><draw:page><draw:frame><draw:text-box>"
                "<text:p>Arquitectura propuesta</text:p>"
                "</draw:text-box></draw:frame></draw:page></office:presentation>",
                "Arquitectura propuesta",
                id="odp",
            ),
        ],
    )
    def test_texto_que_se_extrae(self, monkeypatch, content_type, cuerpo, texto):
        monkeypatch.setitem(sys.modules, "odf", None)  # `import odf` lanza ImportError
        assert texto_de(_odf(cuerpo, mimetype=content_type), content_type) == texto

    @pytest.mark.parametrize("mimetype", [CONTENT_TYPE_ODT, CONTENT_TYPE_ODS, CONTENT_TYPE_ODP])
    def test_la_firma_distingue_los_tres_formatos(self, mimetype):
        binario = _odf("<office:text/>", mimetype=mimetype)
        assert _resolver_content_type(binario, "application/octet-stream") == mimetype
        assert mimetype in supported_content_types()

    @pytest.mark.parametrize(
        ("contenido", "mensaje"),
        [
            # Sin DTD no hay entidades que expandir.
            (
                _odf(
                    "<office:text><text:p>&b;</text:p></office:text>",
                    prologo='<!DOCTYPE lol [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>',
                ),
                "DOCTYPE",
            ),
            (zip_de({"mimetype": CONTENT_TYPE_ODT.encode()}), r"content\.xml"),
            (_odf("<office:text><text:p>sin cerrar</office:text>"), "ODT corrupto"),
            (b"no es un zip", "ODT"),
            (_odf("<office:text/>"), "sin texto"),
            # El ``content.xml`` pasa por el mismo tope que una entrada de ZIP.
            (_odt("a" * 400_000), "ratio de compresión"),
        ],
        ids=["doctype", "sin-content-xml", "xml-roto", "no-es-un-zip", "vacio", "bomba"],
    )
    def test_un_odt_ilegible_es_error_y_no_un_formato_sin_soporte(
        self, monkeypatch, contenido, mensaje
    ):
        monkeypatch.setattr(_document_extractors, "_ZIP_RATIO_UMBRAL_BYTES", 1024)
        with pytest.raises(DocumentFetchError, match=mensaje) as exc:
            _extract_paginas(contenido, CONTENT_TYPE_ODT)
        assert not isinstance(exc.value, UnsupportedDocumentError)

    def test_los_espacios_repetidos_cuentan_para_el_tope_de_texto(self):
        contenido = _odt("<text:s text:c='1000'/>" * 40_000)
        with _pico_de_memoria() as pico, pytest.raises(DocumentFetchError, match="máximo de texto"):
            _extract_paginas(contenido, CONTENT_TYPE_ODT)
        assert pico[0] < 30_000_000  # expandidos son 40 MB, y otros 40 al juntarlos

    def test_un_documento_alineado_con_espacios_se_lee(self, monkeypatch):
        monkeypatch.setattr(_document_extractors.settings, "MAX_DOCUMENT_TEXT_CHARS", 200)
        contenido = _odt("</text:p><text:p>".join(["<text:s text:c='100'/>Partida"] * 10))
        assert _extract_paginas(contenido, CONTENT_TYPE_ODT)[0].texto == "\n".join(["Partida"] * 10)


@contextmanager
def _pico_de_memoria() -> Iterator[list[int]]:
    """El pico, en bytes, de lo que reserva Python dentro del bloque."""
    pico = [0]
    tracemalloc.start()
    try:
        yield pico
    finally:
        pico[0] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()


class TestZip:
    def test_un_directorio_enorme_no_se_carga_para_saber_el_formato(self):
        archivo = zip_de({f"{n}.txt": b"" for n in range(20_000)})
        with _pico_de_memoria() as pico:
            assert _resolver_content_type(archivo, CONTENT_TYPE_ODT) == CONTENT_TYPE_ZIP
        assert pico[0] < 1_000_000
        with pytest.raises(DocumentFetchError, match="20000 entradas"):
            _extract_paginas(archivo, CONTENT_TYPE_ZIP)

    def test_cada_entrada_lleva_su_separador_y_solo_cuentan_los_documentos(self):
        archivo = zip_de({"b/anexo.odt": _odt("Pliego en ODT"), "a/leeme.txt": b"no se procesa"})
        assert texto_de(archivo, CONTENT_TYPE_ZIP) == "── b/anexo.odt ──\nPliego en ODT"

    def test_las_rutas_con_traversal_o_absolutas_se_ignoran(self):
        malo = _odt("no debe salir")
        archivo = zip_de(
            {
                "../../etc/evil.odt": malo,
                "/abs/evil.odt": malo,
                "dir/../../evil.odt": malo,
                "C:\\evil.odt": malo,
                "..\\..\\evil.odt": malo,
                "__MACOSX/._pliego.odt": malo,
                "pliego.odt": _odt("sí debe salir"),
                # Las carpetas con barra invertida de Windows sí se leen.
                "Pliegos\\PPT.odt": _odt("pliego en carpeta"),
            }
        )
        texto = texto_de(archivo, CONTENT_TYPE_ZIP)
        assert "sí debe salir" in texto
        assert "pliego en carpeta" in texto
        assert "no debe salir" not in texto

    @pytest.mark.parametrize(
        "entradas",
        [{"../evil.odt": _odt("x")}, {"anidado.zip": zip_de({"pliego.odt": _odt("x")})}],
        ids=["solo-rutas-peligrosas", "zip-dentro-del-zip"],
    )
    def test_un_zip_sin_nada_que_abrir_es_unsupported(self, entradas):
        with pytest.raises(UnsupportedDocumentError):
            _extract_paginas(zip_de(entradas), CONTENT_TYPE_ZIP)

    def test_zip_bomb_pequena_se_corta_por_ratio(self, monkeypatch):
        """2 MB de ceros comprimen a ~2 KB: ratio ~1000:1, muy por encima del tope."""
        monkeypatch.setattr(_document_extractors, "_ZIP_RATIO_UMBRAL_BYTES", 64 * 1024)
        archivo = zip_de({"pliego.pdf": b"%PDF-" + b"\x00" * 2_000_000})
        with pytest.raises(DocumentFetchError, match="ratio de compresión"):
            _extract_paginas(archivo, CONTENT_TYPE_ZIP)

    def test_el_tope_por_entrada_corta_sin_leerla_si_la_cabecera_ya_lo_confiesa(self, monkeypatch):
        """Aunque quede presupuesto para el ZIP entero."""
        monkeypatch.setattr(_lectura, "_ZIP_MAX_BYTES_POR_ENTRADA", 10_000)
        archivo = zip_de(
            {"pliego.pdf": b"%PDF-" + bytes(range(256)) * 100}, comprimir=zipfile.ZIP_STORED
        )
        leidas: list[str] = []
        original = zipfile.ZipFile.open

        def _espia(self, nombre, *args, **kwargs):
            leidas.append(getattr(nombre, "filename", nombre))
            return original(self, nombre, *args, **kwargs)

        monkeypatch.setattr(zipfile.ZipFile, "open", _espia)
        with pytest.raises(DocumentFetchError, match="descomprimido"):
            _extract_paginas(archivo, CONTENT_TYPE_ZIP)
        assert leidas == []

    @pytest.mark.parametrize("caso", ["version", "nombre", "cifrado"])
    def test_un_zip_que_la_biblioteca_no_abre_es_un_error_del_documento(self, caso):
        """Ni corta el lote ni, dentro de otro ZIP, se lleva a los demás documentos."""
        roto = zip_de({"mimetype": b"application/zip", "ñ.odt": b"nada"})
        if caso == "nombre":
            roto = roto.replace("ñ".encode(), b"\xc3\xc3")
        else:
            # Los campos van en la cabecera local y, dos bytes más allá, en la central.
            campo, valor = {"version": (4, 0xFF), "cifrado": (6, 0x09)}[caso]
            crudo = bytearray(roto)
            for firma, salto in ((b"PK\x03\x04", campo), (b"PK\x01\x02", campo + 2)):
                crudo[crudo.find(firma) + salto] = valor
            roto = bytes(crudo)

        with pytest.raises(DocumentFetchError):
            extraer_paginas(roto, None)
        archivo = zip_de({"a.odt": roto, "b.odt": _odt("texto")})
        assert [p.texto for p in extraer_paginas(archivo, None)] == ["── b.odt ──\ntexto"]

    def test_el_nombre_utf8_sin_bandera_se_recupera(self):
        """Muchos compresores de Windows escriben UTF-8 sin la bandera 0x800."""
        crudo = bytearray(zip_de({"Pliego técnico.odt": _odt("texto")}))
        # La cabecera local es la primera firma del fichero y la central la última:
        # en medio está el ODT, que es otro ZIP con sus propias firmas.
        for bandera in (crudo.find(b"PK\x03\x04") + 6, crudo.rfind(b"PK\x01\x02") + 8):
            crudo[bandera + 1] &= ~0x08
        assert texto_de(bytes(crudo), CONTENT_TYPE_ZIP).startswith("── Pliego técnico.odt ──")
