"""Reencolado de documentos cuyo fallo ya no lo sería: qué filas toca el ``UPDATE`` y cuáles no."""

from __future__ import annotations

import pytest

from db.database import DocumentoReferencia, connect
from db.repositories.documentos import DocumentosRepository
from scraper._document_extractors import supported_content_types
from scripts import reencolar_documentos_no_soportados as script
from tests.escenarios import sembrar_licitacion

_DOCX_MAL_ESCRITO = "application/vnd.openxmlformatsofficedocument.wordprocessingml.document"
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_ODT = "application/vnd.oasis.opendocument.text"
_HTML_NO_SOPORTADO = "content-type no soportado: 'text/html'"

# {caso: (status, content_type, size_bytes, error_detail)}
_NO_SOPORTADOS = {
    "docx_unsupported": ("unsupported", _DOCX_MAL_ESCRITO, 1, "content-type no soportado: x"),
    "docx_error_legacy": ("error", _DOCX_MAL_ESCRITO, 1, "content-type no soportado: x"),
    "odt_error_legacy": ("error", _ODT, 1, "content-type no soportado: x"),
    "zip_unsupported": ("unsupported", "application/zip", 1, "ZIP sin PDF ni DOCX procesables"),
    "xlsx_unsupported": ("unsupported", _XLSX, 1, "content-type no soportado: x"),
    "xls_unsupported": ("unsupported", "application/vnd.ms-excel", 1, "content-type no soportado"),
    "pdf_roto": ("error", "application/pdf", 1, "PDF cifrado — extracción no soportada en v1"),
    "descarga_fallida": ("error", None, None, "descarga fallida: 500"),
    "extraido": ("extracted", "application/pdf", 1, None),
}
_SE_LEEN_YA = [
    "docx_unsupported",
    "docx_error_legacy",
    "odt_error_legacy",
    "zip_unsupported",
    "xlsx_unsupported",
]

# Lo que se guardó como documento siendo un rechazo, y lo que solo se le parece.
_RECHAZOS = {
    # La página «Request Rejected» del cortafuegos de PLACSP.
    "placsp": ("unsupported", "text/html", 245, _HTML_NO_SOPORTADO),
    # El reto del WAF de TED: un 202 vacío.
    "ted": ("unsupported", "text/html", 0, _HTML_NO_SOPORTADO),
    "sin_tamano": ("unsupported", "text/html", None, _HTML_NO_SOPORTADO),
    # Un HTML que alguien publicó de verdad: sigue sin leerse.
    "html_de_verdad": ("unsupported", "text/html", 54_000, _HTML_NO_SOPORTADO),
    "otro_formato": (
        "unsupported",
        "text/html",
        120,
        "content-type no soportado: 'application/xml'",
    ),
    "ya_es_fallo": (
        "error",
        "text/html",
        245,
        "descarga fallida: el cortafuegos rechazó la petición",
    ),
}

# Los cuatro primeros los dejaba pypdf; los demás son de pypdfium2.
_FALLOS_DE_PDF = {
    "cifrado": "PDF cifrado — extracción no soportada en v1",
    "corrupto": "PDF corrupto o ilegible: Stream has ended unexpectedly",
    "paginas": "PDF excede el máximo de 250 páginas",
    "tiempo": "PDF excede el tiempo máximo de extracción (30 segundos)",
    "corrupto_pdfium": "PDF corrupto o ilegible: Failed to load (PDFium: Data format error).",
    "cifrado_pdfium": "PDF cifrado: pide una contraseña para abrirlo",
    "texto_pdfium": "PDF excede el máximo de texto extraíble permitido",
}


@pytest.fixture
def repo(tmp_db):
    return DocumentosRepository()


def _sembrar(repo, casos) -> None:
    """Una licitación con un documento por caso, en el estado que toca."""
    sembrar_licitacion("EXP-1", "Contrato")
    repo.upsert_meta(
        "EXP-1",
        [
            DocumentoReferencia(tipo="additional", uri=f"https://x.example/{n}", source_hash=n)
            for n in casos
        ],
    )
    with connect() as c:
        for nombre, fila in casos.items():
            c.execute(
                "UPDATE documentos SET status = %s, content_type = %s, size_bytes = %s, "
                "error_detail = %s WHERE source_hash = %s",
                (*fila, nombre),
            )


def _estados() -> dict[str, tuple[str, str | None]]:
    """``{caso: (status, error_detail)}`` de lo que hay en la tabla."""
    with connect() as c:
        filas = c.execute("SELECT source_hash, status, error_detail FROM documentos").fetchall()
    return {f[0]: (f[1], f[2]) for f in filas}


def _tras_reencolar(casos, reencolados) -> dict[str, tuple[str, str | None]]:
    """Los reencolados, en ``pending`` y sin error; el resto, donde estaba."""
    return {
        n: ("pending", None) if n in reencolados else (fila[0], fila[3])
        for n, fila in casos.items()
    }


def test_aplicar_reencola_solo_los_formatos_que_ya_se_leen(repo):
    _sembrar(repo, _NO_SOPORTADOS)

    filas = repo.reencolar_formatos_soportados(supported_content_types(), aplicar=False)
    assert sum(f["total"] for f in filas) == 5
    assert {(f["content_type"], f["status"]) for f in filas} >= {
        (_DOCX_MAL_ESCRITO, "unsupported"),
        (_DOCX_MAL_ESCRITO, "error"),
    }
    assert _estados() == _tras_reencolar(_NO_SOPORTADOS, [])  # contar no escribe

    filas = repo.reencolar_formatos_soportados(supported_content_types(), aplicar=True)
    assert sum(f["total"] for f in filas) == 5
    assert _estados() == _tras_reencolar(_NO_SOPORTADOS, _SE_LEEN_YA)
    assert {d["source_hash"] for d in repo.list_pendientes(limit=100)} == set(_SE_LEEN_YA)

    assert repo.reencolar_formatos_soportados(supported_content_types(), aplicar=True) == []


@pytest.mark.parametrize(
    ("opcion", "casos", "reencolados", "dice"),
    [
        ([], _NO_SOPORTADOS, _SE_LEEN_YA, "Se reencolarían 5 documentos"),
        (
            ["--fallos-pypdf"],
            {n: ("error", "application/pdf", 1, d) for n, d in _FALLOS_DE_PDF.items()},
            ["cifrado", "corrupto", "paginas", "tiempo"],
            "Se reencolarían 4 PDF",
        ),
        (
            ["--rechazados"],
            _RECHAZOS,
            ["placsp", "ted", "sin_tamano"],
            "Se reencolarían 3 documentos",
        ),
    ],
    ids=["formatos", "fallos-pypdf", "rechazados"],
)
def test_el_script_por_defecto_no_escribe(repo, capsys, opcion, casos, reencolados, dice):
    _sembrar(repo, casos)

    assert script.main(opcion) == 0
    salida = capsys.readouterr().out
    assert dice in salida
    # La pista nombra el comando sin opción, que en los otros modos sería otra cosa.
    assert ("APLICAR=1" in salida) is (opcion == [])
    assert _estados() == _tras_reencolar(casos, [])

    assert script.main([*opcion, "--aplicar"]) == 0
    assert dice.replace("Se reencolarían", "Reencolados") in capsys.readouterr().out
    assert _estados() == _tras_reencolar(casos, reencolados)

    # Idempotente: lo reencolado ya no está.
    assert script.main([*opcion, "--aplicar"]) == 0
    assert "Reencolados 0 " in capsys.readouterr().out
