"""Leer de un certificado qué es y hasta cuándo vale, sin guardar nada."""

from __future__ import annotations

import sys
import time
import zlib
from datetime import date

import pytest

from services import lectura_certificado
from services.lectura_certificado import leer_certificado, leer_pdf
from services.pdf_tabular import construir_pdf_tabular
from shared.texto_pdf import MAX_CARACTERES_POR_PAGINA, primeras_paginas

_AEAT = """Agencia Estatal de Administración Tributaria
CERTIFICADO: Se encuentra al corriente de sus obligaciones tributarias.
El presente certificado tiene una validez de seis meses contados desde su expedición.
Documento firmado electrónicamente. Expedido el 23 de abril de 2026."""

_ENS = """CERTIFICADO DE CONFORMIDAD CON EL ESQUEMA NACIONAL DE SEGURIDAD
Sistema de información de categoría ALTA, conforme al RD 311/2022.
Fecha de certificación inicial      Fecha de expiración
15/03/2025                          14/03/2027"""

_ISO = """Certificado del Sistema de Gestión. AENOR certifica que cumple la norma
UNE-EN ISO/IEC 27001:2023. Integrado con ISO 9001. Alcance según UNE-EN ISO/IEC 27001:2023.
Válido hasta el 30 de junio de 2028"""


@pytest.mark.parametrize(
    ("texto", "tipo", "nombre", "hasta"),
    [
        (_AEAT, "corriente_aeat", "Al corriente con Hacienda", date(2026, 10, 23)),
        (_ENS, "certificacion_tecnica", "ENS, categoría alta", date(2027, 3, 14)),
        (_ISO, "certificacion_tecnica", "ISO 27001", date(2028, 6, 30)),
        (
            "Tesorería General de la Seguridad Social\nNo tiene pendiente de ingreso ninguna "
            "reclamación. Este certificado es válido hasta 02-12-2026.",
            "corriente_seguridad_social",
            "Al corriente con la Seguridad Social",
            date(2026, 12, 2),
        ),
        # Una fecha suelta no es la caducidad: se deja en blanco.
        ("ISO 14001. Madrid, 4 de mayo de 2026", "certificacion_tecnica", "ISO 14001", None),
        ("Factura 2026/14", None, None, None),
        # Negativo: es de Hacienda, pero dice lo contrario.
        (
            "Agencia Estatal de Administración Tributaria\nNo se encuentra al corriente de sus "
            "obligaciones tributarias. Válido hasta el 23 de octubre de 2026",
            None,
            None,
            date(2026, 10, 23),
        ),
        ("Agencia Tributaria. Modelo 390. Declaración resumen anual", None, None, None),
        # El inicio de un periodo no es su final.
        ("ISO 9001. Válido desde el 01/02/2025", "certificacion_tecnica", "ISO 9001", None),
        (
            "ISO 9001. Válido desde el 01/02/2025 al 31/01/2028",
            "certificacion_tecnica",
            "ISO 9001",
            date(2028, 1, 31),
        ),
        (
            "ISO 9001. Válido desde 01/02/2025. Fecha de caducidad: 31/01/2028. "
            "Próxima auditoría: 15/02/2028",
            "certificacion_tecnica",
            "ISO 9001",
            date(2028, 1, 31),
        ),
        # Tablas de tres fechas, en fila y en columna: la caducidad es la última.
        (
            "ISO 9001\nFecha de primera emisión  Fecha de última emisión  Fecha de expiración\n"
            "15/03/2010  20/02/2023  14/03/2026\nPróxima auditoría: 15/02/2027",
            "certificacion_tecnica",
            "ISO 9001",
            date(2026, 3, 14),
        ),
        (
            "ISO 9001\nFecha de primera emisión\nFecha de última emisión\nFecha de expiración\n"
            "15/03/2010\n20/02/2023\n14/03/2026\nMadrid, 20/02/2027",
            "certificacion_tecnica",
            "ISO 9001",
            date(2026, 3, 14),
        ),
        # Entre la cabecera y las fechas cabe otra línea; una fecha suelta no vale.
        (
            "ISO 9001\nFecha de emisión  Fecha de caducidad\nCertificado nº ES-1234\n"
            "01/02/2025  31/01/2028",
            "certificacion_tecnica",
            "ISO 9001",
            date(2028, 1, 31),
        ),
        (
            "ISO 9001\nFecha de emisión  Fecha de expiración\nFirst issued  Valid until\n"
            "ES-1234  01/02/2025  31/01/2028",
            "certificacion_tecnica",
            "ISO 9001",
            date(2028, 1, 31),
        ),
        (
            "ISO 9001\nFecha de emisión  Fecha de caducidad\nVer anexo\nMadrid, 4 de mayo de 2026",
            "certificacion_tecnica",
            "ISO 9001",
            None,
        ),
        # Cada rótulo con su fecha debajo no es una tabla.
        (
            "ISO 9001\nFecha de emisión\n01/02/2025\nFecha de caducidad\n31/01/2028\n"
            "Fecha de la próxima auditoría\n15/02/2028",
            "certificacion_tecnica",
            "ISO 9001",
            date(2028, 1, 31),
        ),
        (
            "Esquema Nacional de Seguridad\nCategoría del sistema: ALTA. Validez hasta 14/03/2027",
            "certificacion_tecnica",
            "ENS, categoría alta",
            date(2027, 3, 14),
        ),
        # Con otro rótulo en medio la fecha es la de ese, y si la buena viene después, vale.
        *(
            (f"ISO 9001\n{texto}", "certificacion_tecnica", "ISO 9001", hasta)
            for texto, hasta in (
                ("Expiry Date: 31 Jan 2028\nIssue Date: 01 Feb 2025", None),
                ("Válido hasta: ver anexo técnico\nFecha de emisión: 01/02/2025", None),
                ("Fecha de caducidad: -\nPróxima auditoría: 15/02/2026", None),
                ("Válido hasta: ver anexo\nMadrid, a 5 de febrero de 2025", None),
                ("Válido desde 01/02/2025. Fecha de emisión: 03/02/2025", None),
                (
                    "Válido hasta su revocación. Fecha de emisión: 01/02/2025. "
                    "Fecha de caducidad: 31/01/2028",
                    date(2028, 1, 31),
                ),
                (
                    "Fecha de emisión inicial  Fecha de caducidad\n01/02/2025  31/01/2028",
                    date(2028, 1, 31),
                ),
                # Una tabla con una sola fecha no dice de qué columna es.
                ("Fecha de emisión  Fecha de caducidad\nMadrid, a 5 de febrero de 2025", None),
                ("Fecha de emisión  Fecha de caducidad\n01/02/2025  Indefinida", None),
                # Manda la columna, no que sea la última.
                (
                    "Emisión  Fecha de caducidad  Próxima auditoría\n"
                    "01/02/2025  31/01/2028  15/02/2028",
                    date(2028, 1, 31),
                ),
                (
                    "Issue date  Expiry date  Next audit\n01/02/2025  31/01/2028  15/02/2028",
                    date(2028, 1, 31),
                ),
                (
                    "Fecha de emisión  Fecha de renovación  Fecha de caducidad\n"
                    "15/03/2010  20/02/2023  Indefinida",
                    None,
                ),
                # Un rótulo en dos idiomas es una sola columna.
                ("Fecha de caducidad / Expiry date\n31/01/2028", date(2028, 1, 31)),
                (
                    "Fecha de emisión / Issue date   Fecha de expiración / Expiry date\n"
                    "01/02/2025   31/01/2028",
                    date(2028, 1, 31),
                ),
                (
                    "Fecha de emisión  Válido hasta (fecha de caducidad)\n01/02/2025  31/01/2028",
                    date(2028, 1, 31),
                ),
                ("Fecha de emisión  Vigencia hasta\n01/02/2025  31/01/2028", date(2028, 1, 31)),
                # Que se nombre una auditoría cerca no estropea la tabla.
                (
                    "Conforme al informe de auditoría\nFecha de emisión  Fecha de caducidad\n"
                    "(sujeto a auditoría anual)\n01/02/2025  31/01/2028",
                    date(2028, 1, 31),
                ),
                (
                    "Fecha de caducidad del certificado expedido por AENOR: 31/01/2028",
                    date(2028, 1, 31),
                ),
                (
                    "Válido hasta (sujeto a las auditorías anuales): 31/01/2028",
                    date(2028, 1, 31),
                ),
                (
                    "Válido desde 01/02/2025 (fecha de emisión) hasta 31/01/2028",
                    date(2028, 1, 31),
                ),
                ("Válido hasta el 31 de enero\nde 2028", date(2028, 1, 31)),
                # La del ciclo anterior ya pasó.
                (
                    "Fecha de caducidad del ciclo anterior: 31-01-2025\n"
                    "Este certificado caduca el: 31-01-2028",
                    date(2028, 1, 31),
                ),
                # Sin fecha propia, la de la línea siguiente es de otra cosa.
                ("Válido hasta: ver anexo\nMadrid, 05/02/2025", None),
                ("Válido hasta: ver anexo\nEn Madrid a 5 de febrero de 2025", None),
                ("Fecha de caducidad: ver anexo\nFecha de aprobación: 05/02/2025", None),
                ("Fecha de caducidad: ver anexo. Fecha: 05/02/2025", None),
                # Una columna que no se reconoce: ya no se sabe cuál es la suya.
                ("Fecha de alta  Fecha de caducidad\n01/02/2025  31/01/2028", None),
                (
                    "Fecha de emisión  Válido desde  Válido hasta\n"
                    "30/01/2025  01/02/2025  31/01/2028",
                    date(2028, 1, 31),
                ),
                (
                    "Initial certification date  Expiry date\n01/02/2025  31/01/2028",
                    date(2028, 1, 31),
                ),
                ("Válido desde  Válido hasta\n01/02/2025  Indefinida", None),
                # Dos fechas tras el rótulo: tampoco.
                ("Fecha de emisión / Fecha de caducidad: 01/02/2025 / 31/01/2028", None),
                (
                    "Validez hasta tres años a partir de la fecha de expedición: 01/02/2025",
                    date(2028, 2, 1),
                ),
                (
                    "Fecha de expiración del último ciclo: 31/01/2025\n"
                    "Fecha de expiración: 31/01/2028",
                    date(2028, 1, 31),
                ),
                # Dos fechas de emisión distintas: no se sabe desde cuál cuenta el plazo.
                (
                    "Informe de auditoría emitido el 01/02/2025. Este certificado, expedido el "
                    "15/03/2025, tiene una validez de dos años",
                    None,
                ),
                (
                    "Primera emisión  Última emisión  Fecha de caducidad\n"
                    "15/03/2010  20/02/2023  Indefinida",
                    None,
                ),
            )
        ),
    ],
)
def test_reconoce_el_documento_y_su_caducidad(texto, tipo, nombre, hasta):
    lectura = leer_certificado([texto])
    assert (lectura.tipo, lectura.nombre, lectura.vigente_hasta) == (tipo, nombre, hasta)


def test_ensena_la_frase_de_la_que_sale_la_fecha():
    assert leer_certificado([_ISO]).cita == "Válido hasta el 30 de junio de 2028"


def test_un_rotulo_repetido_miles_de_veces_no_se_recorre_entero():
    buscadas: list[int] = []
    with pytest.MonkeyPatch.context() as parche:
        parche.setattr(
            lectura_certificado,
            "_fechas_de_la_tabla",
            lambda *_: buscadas.append(1) or [],
        )
        assert leer_certificado(["Fecha de caducidad\n" * 5_000]).vigente_hasta is None
    assert len(buscadas) == 20


def test_una_linea_larguisima_se_recorre_una_sola_vez():
    inicio = time.process_time()
    assert leer_certificado(["fecha caducidad " + "valid" * 40_000]).vigente_hasta is None
    # Son décimas; volviendo atrás en cada «valid» pasaba de diez segundos.
    assert time.process_time() - inicio < 4


def test_un_fichero_que_no_se_puede_leer_no_inventa_nada():
    lectura = leer_pdf(b"%PDF-1.7 roto")
    assert (lectura.tipo, lectura.nombre, lectura.vigente_hasta) == (None, None, None)


def _pdf(contenido: bytes) -> bytes:
    """Una página con ese dibujo. Sin tabla de referencias: PDFium la reconstruye."""
    dibujo = zlib.compress(contenido)
    objetos = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Filter/FlateDecode/Length %d>>stream\n%s\nendstream" % (len(dibujo), dibujo),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    cuerpo = b"".join(b"%d 0 obj%s\nendobj\n" % (n, o) for n, o in enumerate(objetos, start=1))
    return b"%PDF-1.4\n" + cuerpo + b"trailer<</Size 6/Root 1 0 R>>\n%%EOF"


@pytest.mark.skipif(sys.platform != "linux", reason="RLIMIT_AS")
def test_un_pdf_que_pide_demasiada_memoria_no_se_lee():
    texto = b"BT /F1 8 Tf 10 10 Td %sET"
    linea = b"(ISO 9001) Tj "
    assert leer_pdf(_pdf(texto % linea)).nombre == "ISO 9001"
    assert leer_pdf(_pdf(texto % (linea * 100_000))).nombre is None


def test_de_cada_pagina_se_lee_lo_que_cabe_en_una_pagina():
    lineas = b"".join(b"1 0 0 1 9 %d Tm (Certificado ISO 9001) Tj " % n for n in range(9, 789, 9))
    (pagina,) = primeras_paginas(_pdf(b"BT /F1 8 Tf %sET" % (lineas * 20)))
    assert len(pagina) == MAX_CARACTERES_POR_PAGINA


def test_lee_un_pdf_de_verdad():
    pdf = construir_pdf_tabular([{"Válido hasta": "30/06/2027"}], "Certificado ISO 9001")
    lectura = leer_pdf(pdf)
    assert (lectura.nombre, lectura.vigente_hasta) == ("ISO 9001", date(2027, 6, 30))
