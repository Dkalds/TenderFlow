"""Formatos, OCR, almacén de binarios y su retención en el fetcher de pliegos (S8.1–S8.3).

``ocrmypdf`` es un binario del sistema: el camino real lleva ``skipif`` y el
resto usa un doble, que prueba la política (cuándo se invoca y qué se marca).
"""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pybreaker
import pytest

import scraper.document_fetcher as df
from db.repositories.documentos import DocumentosRepository
from scheduler.jobs.retention_cleanup import _purgar_binarios_expedientes_cerrados
from scraper._document_extractors import (
    _PARRAFOS_POR_PAGINA_LOGICA,
    CONTENT_TYPE_DOCX,
    CONTENT_TYPE_ODT,
    CONTENT_TYPE_PDF,
    CONTENT_TYPE_ZIP,
    DocumentFetchError,
    UnsupportedDocumentError,
    supported_content_types,
)
from scraper.document_fetcher import (
    _extract_paginas,
    fetch_and_extract,
    ocr_binario,
    reextract_from_blob,
)
from services.analytics.quality import get_quality
from shared.object_store import document_blob_key, get_object_store, reset_object_store_cache
from tests.documentos_comun import FRASE, binario, descarga, sembrar_documento, texto_de

PLIEGO = binario("pliego_con_texto.pdf")
ESCANEADO = binario("pliego_escaneado.pdf")


@pytest.fixture(autouse=True)
def _sin_almacen_por_defecto(monkeypatch):
    for var in ("DIR", "BUCKET", "BACKEND", "PREFIX"):
        monkeypatch.delenv(f"DOCUMENT_BLOB_{var}", raising=False)
    reset_object_store_cache()


@pytest.fixture
def almacen(tmp_path, monkeypatch, _sin_almacen_por_defecto):
    """Almacén de objetos sobre disco."""
    monkeypatch.setenv("DOCUMENT_BLOB_DIR", str(tmp_path / "bucket"))
    reset_object_store_cache()
    yield get_object_store()
    reset_object_store_cache()


# ── Formatos ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("content_type", sorted(supported_content_types()))
def test_cada_formato_declarado_se_despacha(content_type):
    """Con bytes vacíos: el formato se reconoce, el contenido no vale."""
    with pytest.raises(DocumentFetchError) as exc:
        df._extraer_paginas_de_tipo(b"", content_type)
    assert "no soportado" not in str(exc.value)


@pytest.mark.parametrize(
    ("nombre", "content_type"),
    [("pliego.docx", CONTENT_TYPE_DOCX), ("pliego.odt", CONTENT_TYPE_ODT)],
)
def test_un_documento_sin_paginas_se_parte_en_paginas_logicas(nombre, content_type):
    """El número de párrafos por página ancla los offsets de las citas."""
    paginas = _extract_paginas(binario(nombre), content_type)
    assert len(paginas) > 1
    assert FRASE in paginas[0].texto
    assert paginas[0].texto.count("\n") + 1 == _PARRAFOS_POR_PAGINA_LOGICA
    assert not any(p.ocr for p in paginas)


def test_zip_expande_los_pdf_y_docx_de_dentro():
    """El ZIP anidado que también trae se ignora sin romper el resto."""
    texto = texto_de(binario("adjuntos.zip"), CONTENT_TYPE_ZIP)
    assert FRASE in texto
    assert "CLAUSULAS ADMINISTRATIVAS" in texto  # el DOCX interno


def test_zip_con_demasiadas_entradas_se_rechaza():
    with pytest.raises(DocumentFetchError, match="supera el máximo"):
        _extract_paginas(binario("zip_muchas_entradas.zip"), CONTENT_TYPE_ZIP)


def test_zip_bomb_se_corta_por_tamaño_descomprimido(monkeypatch):
    """El tope no se fía de ``file_size``: la lectura misma va acotada."""
    monkeypatch.setattr(df.settings, "MAX_DOCUMENT_SIZE_BYTES", 1_000_000)
    with pytest.raises(DocumentFetchError, match="descomprimido"):
        _extract_paginas(binario("zip_bomb.zip"), CONTENT_TYPE_ZIP)


def test_sin_pypdfium2_el_pdf_es_error_y_no_un_import_error(monkeypatch):
    """Se importa en diferido: quien extrae recibe el error del dominio."""
    monkeypatch.setitem(sys.modules, "pypdfium2", None)  # `import` lanza ImportError
    with pytest.raises(DocumentFetchError, match="pypdfium2 no está instalado"):
        df._extract_pdf_pages_local(b"%PDF-1.4", max_pages=1, max_text_chars=100)


# ── OCR ─────────────────────────────────────────────────────────────────────


class TestOcr:
    def test_un_pdf_con_texto_no_pasa_por_ocr(self, monkeypatch):
        """El que ahorra minutos por documento."""
        monkeypatch.setattr(df, "_ocr_pdf", lambda _datos: pytest.fail("no toca OCR"))
        paginas = _extract_paginas(PLIEGO, CONTENT_TYPE_PDF)
        assert FRASE in paginas[0].texto
        assert not any(p.ocr for p in paginas)

    @staticmethod
    def _casi_todo_escaneado(monkeypatch, ocr) -> list[df.PaginaExtraida]:
        """Tres páginas en blanco y la hoja de firma, que sí trae texto."""
        lecturas = iter([["", "", "", "Firmado por el alcalde"], ocr])
        monkeypatch.setattr(df, "_extract_pdf_pages", lambda _datos: next(lecturas))
        monkeypatch.setattr(df, "_ocr_pdf", lambda _datos: None if ocr is None else b"%PDF-ocr")
        return _extract_paginas(b"%PDF-1.4", CONTENT_TYPE_PDF)

    def test_un_escaneado_con_hoja_de_firma_lee_por_ocr_solo_lo_vacio(self, monkeypatch):
        paginas = self._casi_todo_escaneado(
            monkeypatch, ["Clausula uno", "Clausula dos", "Clausula tres", "F1rmado p0r"]
        )
        assert [(p.texto, p.ocr) for p in paginas] == [
            ("Clausula uno", True),
            ("Clausula dos", True),
            ("Clausula tres", True),
            ("Firmado por el alcalde", False),
        ]

    @pytest.mark.parametrize("ocr", [None, ["solo una"]])
    def test_si_ese_ocr_no_sirve_se_queda_lo_que_habia(self, monkeypatch, ocr):
        """Sin OCR, o con otro número de páginas (descuadraría las citas)."""
        paginas = self._casi_todo_escaneado(monkeypatch, ocr)
        assert [p.texto for p in paginas] == ["", "", "", "Firmado por el alcalde"]

    def test_unas_pocas_paginas_en_blanco_no_mandan_el_pdf_al_ocr(self, monkeypatch):
        monkeypatch.setattr(df, "_extract_pdf_pages", lambda _datos: ["Portada del pliego", ""])
        monkeypatch.setattr(df, "_ocr_pdf", lambda _datos: pytest.fail("no toca OCR"))
        assert len(_extract_paginas(b"%PDF-1.4", CONTENT_TYPE_PDF)) == 2

    def test_sin_ocrmypdf_el_escaneado_es_un_pdf_sin_texto(self, monkeypatch):
        monkeypatch.setattr(df.shutil, "which", lambda _nombre: None)
        with pytest.raises(df.PdfSinTextoError, match="sin texto extraíble"):
            _extract_paginas(ESCANEADO, CONTENT_TYPE_PDF)

    def test_el_ocr_se_puede_apagar_por_entorno(self, monkeypatch):
        monkeypatch.setattr(df.shutil, "which", lambda _nombre: "/usr/bin/ocrmypdf")
        assert ocr_binario() == "/usr/bin/ocrmypdf"
        monkeypatch.setenv("DOCUMENT_OCR_ENABLED", "0")
        assert ocr_binario() is None

    @pytest.fixture
    def ocrmypdf_roto(self, monkeypatch, tmp_path):
        falso = tmp_path / "ocrmypdf-falso"
        falso.write_text("")
        monkeypatch.setattr(df.shutil, "which", lambda _nombre: str(falso))

    @pytest.mark.usefixtures("ocrmypdf_roto")
    def test_un_fallo_del_binario_no_rompe_el_lote(self):
        assert df._ocr_pdf(b"%PDF-1.4") is None

    @pytest.mark.usefixtures("ocrmypdf_roto")
    def test_con_el_ocr_ocupado_la_fila_se_queda_pendiente(self, monkeypatch):
        monkeypatch.setenv("DOCUMENT_OCR_TIMEOUT_SECONDS", "0.01")
        with df._OCR_LOCK, pytest.raises(df.ExtractorAusenteError, match="ocupado"):
            df._ocr_pdf(b"%PDF-1.4")

    @pytest.mark.parametrize(
        ("valor", "esperado"),
        [
            (None, "spa+eng"),
            ("", "spa+eng"),
            ("cat+spa", "cat+spa"),
            (" eus + eng ", "eus+eng"),
            ("spa+spa", "spa"),
            ("cat+spa+;rm -rf /", "cat+spa"),
            ("spa+--sidecar=/tmp/x", "spa"),
            ("--output-type=pdfa", "spa+eng"),
        ],
    )
    @pytest.mark.usefixtures("ocrmypdf_roto")
    def test_ocrmypdf_solo_recibe_idiomas_de_la_lista_cerrada(self, monkeypatch, valor, esperado):
        if valor is None:
            monkeypatch.delenv("DOCUMENT_OCR_LANGUAGES", raising=False)
        else:
            monkeypatch.setenv("DOCUMENT_OCR_LANGUAGES", valor)
        comandos = []

        def _run(comando, **_kwargs):
            comandos.append(comando)
            return subprocess.CompletedProcess(comando, 1, b"", b"")

        monkeypatch.setattr(df.subprocess, "run", _run)
        assert df._ocr_pdf(b"%PDF-1.4") is None
        (comando,) = comandos
        assert comando[comando.index("-l") + 1] == esperado

    @pytest.mark.skipif(ocr_binario() is None, reason="ocrmypdf no instalado en este entorno")
    @pytest.mark.slow
    def test_ocrmypdf_real_extrae_texto_del_escaneado(self):
        paginas = _extract_paginas(ESCANEADO, CONTENT_TYPE_PDF)
        assert all(p.ocr is True for p in paginas)
        assert paginas[0].texto.strip()


# ── Lo que se persiste ──────────────────────────────────────────────────────


@pytest.fixture
def repo(tmp_db) -> DocumentosRepository:
    return DocumentosRepository()


def _guardado(repo, almacen, licitacion_id: str = "EXP-DOC", **campos):
    """Un documento pendiente que ya tiene su binario en el almacén."""
    doc = sembrar_documento(licitacion_id, **campos)
    clave = document_blob_key(doc["source_hash"])
    almacen.put(clave, PLIEGO)
    repo.mark_blob(doc["id"], blob_key=clave)
    return repo.get(doc["id"])


class TestBinarioConservado:
    def test_se_guarda_bajo_su_source_hash_y_se_reextrae_sin_la_fuente(self, repo, almacen):
        doc = sembrar_documento()
        assert reextract_from_blob(doc["id"]) == "missing"
        with descarga(PLIEGO):
            assert fetch_and_extract(doc) == "extracted"

        assert repo.get(doc["id"])["blob_key"] == f"documentos/{doc['source_hash']}"
        assert almacen.get(f"documentos/{doc['source_hash']}") == PLIEGO
        assert not any(p["ocr"] for p in repo.paginas_de([doc["id"]])[doc["id"]])
        with descarga(AssertionError("la re-extracción no puede volver a la fuente")):
            assert reextract_from_blob(doc["id"]) == "extracted"

        calidad = get_quality()
        assert {f.content_type: f.extracted for f in calidad.documentos_por_formato} == {
            CONTENT_TYPE_PDF: 1
        }
        assert (calidad.blob_store_objetos, calidad.blob_store_bytes) == (1, len(PLIEGO))

    def test_sin_almacen_se_extrae_igual_y_no_se_inventa_un_cero(self, repo):
        doc = sembrar_documento()
        with descarga(PLIEGO):
            assert fetch_and_extract(doc) == "extracted"

        assert repo.get(doc["id"])["blob_key"] is None
        calidad = get_quality()
        assert (calidad.blob_store_objetos, calidad.blob_store_bytes) == (None, None)

    @pytest.mark.parametrize(
        "fallo",
        [ValueError("PLACSP no responde"), pybreaker.CircuitBreakerError("still open")],
        ids=["fuente-caida", "circuito-abierto"],
    )
    def test_la_fuente_caida_se_resuelve_leyendo_el_bucket(self, repo, almacen, fallo):
        doc = _guardado(repo, almacen)
        with descarga(fallo):
            assert fetch_and_extract(doc) == "extracted"
        assert FRASE in repo.get(doc["id"])["texto"]


def _sin_extractor_de_docx(monkeypatch) -> None:
    real = df._extraer_paginas_de_tipo

    def extraer(content, content_type):
        if content_type == CONTENT_TYPE_DOCX:
            raise df.ExtractorAusenteError("simulado", content_type=content_type)
        return real(content, content_type)

    monkeypatch.setattr(df, "_extraer_paginas_de_tipo", extraer)


def test_un_extractor_ausente_deja_la_fila_pendiente(repo, monkeypatch):
    """Hoy ningún formato lo lanza; si vuelve a hacerlo, la fila no se pierde."""
    _sin_extractor_de_docx(monkeypatch)
    doc = sembrar_documento()
    with descarga(binario("pliego.docx"), CONTENT_TYPE_DOCX):
        assert fetch_and_extract(doc) == "skipped_no_extra"
    assert repo.get(doc["id"])["status"] == "pending"


def test_el_zip_no_se_da_por_extraido_sin_una_entrada_ilegible_aqui(monkeypatch):
    _sin_extractor_de_docx(monkeypatch)
    with pytest.raises(df.ExtractorAusenteError) as exc:
        _extract_paginas(binario("adjuntos.zip"), CONTENT_TYPE_ZIP)
    # Los llamadores que solo extraen no tienen que distinguirlo.
    assert isinstance(exc.value, UnsupportedDocumentError)


def test_la_marca_de_ocr_llega_a_la_pagina_y_a_la_cita_de_la_ficha(repo, monkeypatch):
    from services.rag.fact_sheet import _validated_evidence
    from shared.tender_facts import EvidenceRef

    monkeypatch.setattr(df, "_ocr_pdf", lambda _datos: PLIEGO)
    doc = sembrar_documento()
    with descarga(ESCANEADO):
        assert fetch_and_extract(doc) == "extracted"

    paginas = repo.list_pages_by_licitacion("EXP-DOC")
    assert FRASE in paginas[0]["texto"]
    assert all(p["ocr"] is True for p in repo.paginas_de([doc["id"]])[doc["id"]])
    cita = EvidenceRef(documento_id=doc["id"], page_number=1, quote=FRASE)
    assert cita.ocr is False  # una ficha guardada sin el campo se relee sin él
    validada = _validated_evidence(
        cita, {(int(p["documento_id"]), int(p["page_number"])): p for p in paginas}
    )
    assert validada is not None and validada.ocr is True


# ── Retención de los binarios ───────────────────────────────────────────────

_ANTIGUO = "2020-01-01T00:00:00+00:00"
_NADA = {"candidatos": 0, "borrados": 0, "claves_olvidadas": 0}


@pytest.mark.parametrize("estado", ["ADJ", "RES"])
def test_purga_los_binarios_de_expedientes_cerrados(repo, almacen, estado):
    doc = _guardado(repo, almacen, estado=estado, fecha_actualizacion_fuente=_ANTIGUO)

    assert _purgar_binarios_expedientes_cerrados() == {
        "candidatos": 1,
        "borrados": 1,
        "claves_olvidadas": 1,
    }
    assert almacen.get(doc["blob_key"]) is None
    assert repo.get(doc["id"])["blob_key"] is None


@pytest.mark.parametrize(
    ("estado", "actualizado", "meses"),
    [
        ("PUB", _ANTIGUO, 24),
        # A un día de cumplir el plazo, que cuenta meses de 30 días.
        ("ADJ", (datetime.now(UTC) - timedelta(days=24 * 30 - 1)).isoformat(), 24),
        ("ADJ", _ANTIGUO, 1000),
        # Cero desactiva la purga en vez de borrarlo todo.
        ("ADJ", _ANTIGUO, 0),
    ],
    ids=["abierto", "cierre-reciente", "plazo-largo", "plazo-cero"],
)
def test_no_purga_lo_que_sigue_dentro_de_plazo(
    repo, almacen, monkeypatch, estado, actualizado, meses
):
    monkeypatch.setattr(df.settings, "RETENTION_DOCUMENTO_BLOBS_MESES", meses)
    doc = _guardado(repo, almacen, estado=estado, fecha_actualizacion_fuente=actualizado)

    assert _purgar_binarios_expedientes_cerrados() == _NADA
    assert almacen.get(doc["blob_key"]) is not None


def test_sin_almacen_la_purga_no_hace_nada(repo):
    assert _purgar_binarios_expedientes_cerrados() == _NADA
