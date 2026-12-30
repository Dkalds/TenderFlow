"""Formatos, OCR y almacén de binarios del fetcher de pliegos (S8.1–S8.3).

Los fixtures binarios viven en ``tests/fixtures/documentos/`` y se generan con
``_generar_fixtures.py``, que documenta qué contiene cada uno.

Dos bloques:

- **Unitario** (sin BD): extracción por formato, convención de página lógica,
  límites del ZIP y la regla de oro del OCR — un PDF con texto no pasa por él.
- **Integración** (``tmp_db``): lo que se persiste. Es donde se comprueba que la
  re-extracción con la fuente caída termina en ``extracted`` leyendo el bucket,
  que ``unsupported`` conserva su content-type y que la purga de retención
  cuenta lo que borra.

``ocrmypdf`` es un binario del sistema y no está en todos los entornos: el
camino real lleva ``skipif`` y el resto usa un doble, que es lo que permite
verificar la **política** (cuándo se invoca y qué se marca) sin depender de que
tesseract esté instalado.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pybreaker
import pytest

import scraper.document_fetcher as df
from scraper.document_fetcher import (
    CONTENT_TYPE_DOCX,
    CONTENT_TYPE_ODT,
    CONTENT_TYPE_PDF,
    CONTENT_TYPE_ZIP,
    DocumentFetchError,
    UnsupportedDocumentError,
    _extract_paginas,
    fetch_and_extract,
    ocr_binario,
    reextract_from_blob,
    supported_content_types,
)
from shared.object_store import (
    document_blob_key,
    get_object_store,
    reset_object_store_cache,
)

FIXTURES = Path(__file__).parent / "fixtures" / "documentos"
FRASE = "Objeto del contrato: mantenimiento de la plataforma SAP"


def _fixture(nombre: str) -> bytes:
    return (FIXTURES / nombre).read_bytes()


@pytest.fixture
def almacen_ficheros(tmp_path, monkeypatch, _sin_almacen_por_defecto):
    """Almacén de objetos sobre disco — la implementación que pide S8.1."""
    monkeypatch.setenv("DOCUMENT_BLOB_DIR", str(tmp_path / "bucket"))
    monkeypatch.delenv("DOCUMENT_BLOB_BACKEND", raising=False)
    monkeypatch.delenv("DOCUMENT_BLOB_BUCKET", raising=False)
    monkeypatch.delenv("DOCUMENT_BLOB_PREFIX", raising=False)
    reset_object_store_cache()
    yield get_object_store()
    reset_object_store_cache()


@pytest.fixture(autouse=True)
def _sin_almacen_por_defecto(monkeypatch):
    """Un test que no pida ``almacen_ficheros`` corre sin bucket, como hoy."""
    monkeypatch.delenv("DOCUMENT_BLOB_DIR", raising=False)
    monkeypatch.delenv("DOCUMENT_BLOB_BUCKET", raising=False)
    reset_object_store_cache()


def _sin_dependencia(monkeypatch, paquete: str) -> None:
    """Simula que una dependencia opcional no está instalada.

    Se fuerza en vez de confiar en el entorno: el test tiene que decir lo mismo
    en el runner de CI (que instala el lock entero) que en una máquina pelada.
    """
    # Con `None` en `sys.modules`, cualquier `import paquete` lanza ImportError,
    # importe como importe el módulo bajo prueba.
    monkeypatch.setitem(sys.modules, paquete, None)


# ── S8.2: formatos ─────────────────────────────────────────────────────────


class TestFormatosSoportados:
    def test_la_lista_declarada_y_el_despacho_no_divergen(self):
        """Cada content-type declarado tiene que tener rama de extracción."""
        for content_type in supported_content_types():
            try:
                df._extraer_paginas_de_tipo(b"", content_type)
            except UnsupportedDocumentError as exc:
                # "no está instalado" es legítimo (extra opcional ausente);
                # "no soportado" significa que el despacho no tiene esa rama.
                assert "no soportado" not in str(exc), (
                    f"{content_type} está declarado y no se despacha"
                )
            except DocumentFetchError:
                pass  # bytes vacíos: el formato se reconoce, el contenido no vale

    def test_docx_produce_paginas_logicas_con_su_texto(self):
        paginas = _extract_paginas(_fixture("pliego.docx"), CONTENT_TYPE_DOCX)
        assert len(paginas) > 1  # 59 párrafos / 40 por página lógica
        assert FRASE in paginas[0].texto
        assert all(p.ocr is False for p in paginas)

    def test_odt_produce_paginas_logicas_con_su_texto(self):
        paginas = _extract_paginas(_fixture("pliego.odt"), CONTENT_TYPE_ODT)
        assert len(paginas) > 1
        assert FRASE in paginas[0].texto

    def test_la_pagina_logica_agrupa_el_numero_declarado_de_parrafos(self):
        """La convención del módulo es lo que ancla los offsets: se fija aquí."""
        paginas = _extract_paginas(_fixture("pliego.docx"), CONTENT_TYPE_DOCX)
        assert paginas[0].texto.count("\n") + 1 == df._PARRAFOS_POR_PAGINA_LOGICA

    def test_zip_expande_los_pdf_y_docx_de_dentro(self):
        paginas = _extract_paginas(_fixture("adjuntos.zip"), CONTENT_TYPE_ZIP)
        texto = "\n".join(p.texto for p in paginas)
        assert FRASE in texto
        assert "CLAUSULAS ADMINISTRATIVAS" in texto  # el DOCX interno

    def test_el_zip_anidado_se_ignora_sin_romper_el_resto(self):
        """Sin recursión: ``04_anexo.zip`` no aporta páginas y no lanza."""
        assert _extract_paginas(_fixture("adjuntos.zip"), CONTENT_TYPE_ZIP)

    def test_zip_con_demasiadas_entradas_se_rechaza(self):
        with pytest.raises(DocumentFetchError, match="supera el máximo"):
            _extract_paginas(_fixture("zip_muchas_entradas.zip"), CONTENT_TYPE_ZIP)

    def test_zip_bomb_se_corta_por_tamaño_descomprimido(self, monkeypatch):
        """El tope no se fía de ``file_size``: la lectura misma va acotada."""
        monkeypatch.setattr(df.settings, "MAX_DOCUMENT_SIZE_BYTES", 1_000_000)
        with pytest.raises(DocumentFetchError, match="descomprimido"):
            _extract_paginas(_fixture("zip_bomb.zip"), CONTENT_TYPE_ZIP)

    def test_content_type_desconocido_es_unsupported_con_su_valor(self):
        with pytest.raises(UnsupportedDocumentError) as exc:
            _extract_paginas(b"\xd0\xcf\x11\xe0", "application/msword")
        assert exc.value.content_type == "application/msword"

    def test_sin_python_docx_el_docx_se_lee_igual(self, monkeypatch):
        """Desde 2026-11 el DOCX se lee con la biblioteca estándar: sin python-docx
        (la imagen de la API) ya no es ``unsupported`` ni se queda pendiente."""
        _sin_dependencia(monkeypatch, "docx")
        paginas = _extract_paginas(_fixture("pliego.docx"), CONTENT_TYPE_DOCX)
        assert FRASE in paginas[0].texto

    def test_sin_odfpy_el_odt_se_lee_igual(self, monkeypatch):
        """Desde 2026-10 el ODT se lee con la biblioteca estándar: sin odfpy
        (la imagen de la API) ya no es ``unsupported`` ni se queda pendiente."""
        _sin_dependencia(monkeypatch, "odf")
        paginas = _extract_paginas(_fixture("pliego.odt"), CONTENT_TYPE_ODT)
        assert FRASE in paginas[0].texto

    def test_docx_corrupto_es_error_no_unsupported(self):
        """Un fichero roto no es un formato sin soporte: no se cuentan juntos."""
        with pytest.raises(DocumentFetchError) as exc:
            _extract_paginas(b"esto no es un docx", CONTENT_TYPE_DOCX)
        assert not isinstance(exc.value, UnsupportedDocumentError)


# ── S8.3: OCR ──────────────────────────────────────────────────────────────


class TestOcr:
    def test_un_pdf_con_texto_no_pasa_por_ocr(self, monkeypatch):
        """Criterio de aceptación de S8.3, y el que ahorra minutos por documento."""
        llamadas: list[bytes] = []
        monkeypatch.setattr(df, "_ocr_pdf", lambda datos: llamadas.append(datos) or None)

        paginas = _extract_paginas(_fixture("pliego_con_texto.pdf"), CONTENT_TYPE_PDF)

        assert llamadas == []
        assert FRASE in paginas[0].texto
        assert all(p.ocr is False for p in paginas)

    def test_un_escaneado_cae_al_ocr_y_marca_las_paginas(self, monkeypatch):
        """Doble de ``ocrmypdf``: devuelve el PDF que sí tiene capa de texto."""
        monkeypatch.setattr(df, "_ocr_pdf", lambda _datos: _fixture("pliego_con_texto.pdf"))

        paginas = _extract_paginas(_fixture("pliego_escaneado.pdf"), CONTENT_TYPE_PDF)

        assert all(p.ocr is True for p in paginas)
        assert FRASE in paginas[0].texto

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
        assert [p.texto for p in paginas] == [
            "Clausula uno",
            "Clausula dos",
            "Clausula tres",
            "Firmado por el alcalde",
        ]
        assert [p.ocr for p in paginas] == [True, True, True, False]

    @pytest.mark.parametrize("ocr", [None, ["solo una"]])
    def test_si_ese_ocr_no_sirve_se_queda_lo_que_habia(self, monkeypatch, ocr):
        """Sin OCR, o con otro número de páginas (descuadraría las citas)."""
        paginas = self._casi_todo_escaneado(monkeypatch, ocr)
        assert [p.texto for p in paginas] == ["", "", "", "Firmado por el alcalde"]

    def test_unas_pocas_paginas_en_blanco_no_mandan_el_pdf_al_ocr(self, monkeypatch):
        monkeypatch.setattr(df, "_extract_pdf_pages", lambda _datos: ["Portada del pliego", ""])
        monkeypatch.setattr(df, "_ocr_pdf", lambda _datos: pytest.fail("no toca OCR"))
        assert len(_extract_paginas(b"%PDF-1.4", CONTENT_TYPE_PDF)) == 2

    def test_con_el_ocr_ocupado_la_fila_se_queda_pendiente(self, monkeypatch, tmp_path):
        falso = tmp_path / "ocrmypdf-falso"
        falso.write_text("")
        monkeypatch.setattr(df.shutil, "which", lambda _nombre: str(falso))
        monkeypatch.setenv("DOCUMENT_OCR_TIMEOUT_SECONDS", "0.01")
        with df._OCR_LOCK, pytest.raises(df.ExtractorAusenteError, match="ocupado"):
            df._ocr_pdf(b"%PDF-1.4")

    def test_sin_ocrmypdf_el_escaneado_degrada_al_error_de_siempre(self, monkeypatch):
        monkeypatch.setattr(df.shutil, "which", lambda _nombre: None)
        with pytest.raises(DocumentFetchError, match="sin texto extraíble"):
            _extract_paginas(_fixture("pliego_escaneado.pdf"), CONTENT_TYPE_PDF)

    def test_el_ocr_se_puede_apagar_por_entorno(self, monkeypatch):
        monkeypatch.setenv("DOCUMENT_OCR_ENABLED", "0")
        assert ocr_binario() is None

    def test_un_fallo_del_binario_no_rompe_el_lote(self, monkeypatch, tmp_path):
        """``ocrmypdf`` que devuelve != 0 degrada: ``None``, no excepción."""
        falso = tmp_path / "ocrmypdf-falso"
        falso.write_text("")
        monkeypatch.setattr(df.shutil, "which", lambda _nombre: str(falso))
        assert df._ocr_pdf(b"%PDF-1.4") is None

    @pytest.mark.parametrize(
        ("valor", "esperado"),
        [
            (None, "spa+eng"),
            ("", "spa+eng"),
            ("cat+spa", "cat+spa"),
            (" eus + eng ", "eus+eng"),
            ("spa+spa", "spa"),
            ("spa+--sidecar=/tmp/x", "spa"),
            ("--output-type=pdfa", "spa+eng"),
        ],
    )
    def test_los_idiomas_se_validan_contra_la_lista_cerrada(self, monkeypatch, valor, esperado):
        """Solo pasan códigos de ``_IDIOMAS_OCR``, en el orden pedido; si no queda ninguno, el defecto."""
        if valor is None:
            monkeypatch.delenv("DOCUMENT_OCR_LANGUAGES", raising=False)
        else:
            monkeypatch.setenv("DOCUMENT_OCR_LANGUAGES", valor)
        assert df._idiomas_ocr() == esperado

    def test_ocrmypdf_recibe_los_idiomas_ya_validados(self, monkeypatch, tmp_path):
        """El valor de la variable no llega a ``argv``: llega lo que queda tras validarlo."""
        monkeypatch.setenv("DOCUMENT_OCR_LANGUAGES", "cat+spa+;rm -rf /")
        monkeypatch.setattr(df.shutil, "which", lambda _nombre: str(tmp_path / "ocrmypdf"))
        comandos = []

        def _run(comando, **_kwargs):
            comandos.append(comando)
            return subprocess.CompletedProcess(comando, 1, b"", b"")

        monkeypatch.setattr(df.subprocess, "run", _run)
        assert df._ocr_pdf(b"%PDF-1.4") is None
        (comando,) = comandos
        assert comando[comando.index("-l") + 1] == "cat+spa"

    @pytest.mark.skipif(ocr_binario() is None, reason="ocrmypdf no instalado en este entorno")
    @pytest.mark.slow
    def test_ocrmypdf_real_extrae_texto_del_escaneado(self):
        paginas = _extract_paginas(_fixture("pliego_escaneado.pdf"), CONTENT_TYPE_PDF)
        assert all(p.ocr is True for p in paginas)
        assert paginas[0].texto.strip()


# ── Persistencia (integración: exige Postgres) ─────────────────────────────


@pytest.fixture
def repo(tmp_db):
    from db.repositories.documentos import DocumentosRepository

    _db_mod, _ = tmp_db
    return DocumentosRepository()


def _seed(
    repo,
    licitacion_id: str = "EXP-S8-1",
    *,
    estado: str | None = None,
    actualizacion: str | None = None,
) -> dict:
    from db.database import DocumentoReferencia, connect

    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, fecha_extraccion, "
            "estado, fecha_actualizacion_fuente) "
            "VALUES (%s, %s, 'placsp', CURRENT_TIMESTAMP, %s, %s)",
            (licitacion_id, f"Contrato {licitacion_id}", estado, actualizacion),
        )
    repo.upsert_meta(
        licitacion_id,
        [
            DocumentoReferencia(
                tipo="legal",
                uri=f"https://placsp.example/{licitacion_id}.pdf",
                filename="PCAP.pdf",
                source_hash=f"hash{licitacion_id.replace('-', '')}",
            )
        ],
    )
    return next(d for d in repo.list_pendientes() if d["licitacion_id"] == licitacion_id)


class TestBinarioConservado:
    def test_la_descarga_guarda_el_binario_bajo_documentos_source_hash(
        self, repo, almacen_ficheros
    ):
        doc = _seed(repo)
        with patch(
            "scraper.document_fetcher._download_bytes",
            return_value=(_fixture("pliego_con_texto.pdf"), CONTENT_TYPE_PDF),
        ):
            assert fetch_and_extract(doc) == "extracted"

        fila = repo.get(doc["id"])
        assert fila is not None
        assert fila["blob_key"] == f"documentos/{doc['source_hash']}"
        assert almacen_ficheros.get(fila["blob_key"]) == _fixture("pliego_con_texto.pdf")

    def test_sin_almacen_configurado_todo_sigue_igual(self, repo):
        """La ausencia de bucket no puede cambiar el resultado de la ingesta."""
        doc = _seed(repo)
        with patch(
            "scraper.document_fetcher._download_bytes",
            return_value=(_fixture("pliego_con_texto.pdf"), CONTENT_TYPE_PDF),
        ):
            assert fetch_and_extract(doc) == "extracted"

        fila = repo.get(doc["id"])
        assert fila is not None and fila["blob_key"] is None

    def test_la_fuente_caida_se_resuelve_leyendo_el_bucket(self, repo, almacen_ficheros):
        """Criterio de aceptación de S8.1: termina en ``extracted``, sin PLACSP."""
        doc = _seed(repo)
        clave = document_blob_key(doc["source_hash"])
        assert clave is not None
        almacen_ficheros.put(clave, _fixture("pliego_con_texto.pdf"))
        repo.mark_blob(doc["id"], blob_key=clave)
        doc = repo.list_pendientes()[0]

        with patch(
            "scraper.document_fetcher._download_bytes",
            side_effect=ValueError("PLACSP no responde"),
        ):
            assert fetch_and_extract(doc) == "extracted"

        fila = repo.get(doc["id"])
        assert fila is not None
        assert fila["status"] == "extracted"
        assert FRASE in (fila["texto"] or "")

    def test_sin_binario_guardado_la_fuente_caida_sigue_siendo_error(self, repo):
        doc = _seed(repo)
        with patch(
            "scraper.document_fetcher._download_bytes",
            side_effect=ValueError("PLACSP no responde"),
        ):
            assert fetch_and_extract(doc) == "error"

    def test_el_breaker_abierto_con_binario_no_desperdicia_el_turno(self, repo, almacen_ficheros):
        doc = _seed(repo)
        clave = document_blob_key(doc["source_hash"])
        assert clave is not None
        almacen_ficheros.put(clave, _fixture("pliego_con_texto.pdf"))
        repo.mark_blob(doc["id"], blob_key=clave)
        doc = repo.list_pendientes()[0]

        with patch(
            "scraper.document_fetcher._download_bytes",
            side_effect=pybreaker.CircuitBreakerError("circuit breaker still open"),
        ):
            assert fetch_and_extract(doc) == "extracted"

    def test_el_breaker_abierto_sin_binario_sigue_dejando_la_fila_pendiente(self, repo):
        """Regresión de v88: no marcar error por una condición del servidor."""
        doc = _seed(repo)
        with patch(
            "scraper.document_fetcher._download_bytes",
            side_effect=pybreaker.CircuitBreakerError("circuit breaker still open"),
        ):
            assert fetch_and_extract(doc) == "skipped"
        fila = repo.get(doc["id"])
        assert fila is not None and fila["status"] == "pending"

    def test_reextract_from_blob_no_toca_la_fuente(self, repo, almacen_ficheros):
        doc = _seed(repo)
        with patch(
            "scraper.document_fetcher._download_bytes",
            return_value=(_fixture("pliego_con_texto.pdf"), CONTENT_TYPE_PDF),
        ):
            fetch_and_extract(doc)

        with patch(
            "scraper.document_fetcher._download_bytes",
            side_effect=AssertionError("la re-extracción no puede volver a la fuente"),
        ):
            assert reextract_from_blob(doc["id"]) == "extracted"

    def test_reextract_sin_binario_dice_missing(self, repo, almacen_ficheros):
        doc = _seed(repo)
        assert reextract_from_blob(doc["id"]) == "missing"


class TestExtractorAusente:
    """La imagen de la API no trae python-docx ni odfpy (traen lxml).

    Hasta 2026-11 un DOCX descargado allí se quedaba ``pending`` para el lote
    (``skipped_no_extra``). Desde que se lee con la biblioteca estándar se
    extrae en el acto, también dentro de un ZIP.
    """

    def test_el_docx_sin_python_docx_se_extrae(self, repo, monkeypatch):
        _sin_dependencia(monkeypatch, "docx")
        doc = _seed(repo)
        with patch(
            "scraper.document_fetcher._download_bytes",
            return_value=(_fixture("pliego.docx"), CONTENT_TYPE_DOCX),
        ):
            assert fetch_and_extract(doc) == "extracted"

        fila = repo.get(doc["id"])
        assert fila is not None
        assert fila["status"] == "extracted"

    def test_sin_pypdfium2_el_pdf_es_error_y_no_un_import_error(self, monkeypatch):
        """pypdfium2 se importa en diferido: si falta, quien extrae recibe el error
        del dominio (que ``fetch_and_extract`` sabe anotar), no un ImportError."""
        _sin_dependencia(monkeypatch, "pypdfium2")
        with pytest.raises(DocumentFetchError, match="pypdfium2 no está instalado"):
            df._extract_pdf_pages_local(b"%PDF-1.4", max_pages=1, max_text_chars=100)

    def test_un_extractor_ausente_sigue_siendo_unsupported(self):
        """Los llamadores que solo extraen no tienen que distinguirlo."""
        assert issubclass(df.ExtractorAusenteError, UnsupportedDocumentError)

    def test_un_extractor_ausente_deja_la_fila_pendiente(self, repo, monkeypatch):
        """Hoy ningún formato lo lanza; si vuelve a hacerlo, la fila no se pierde."""
        doc = _seed(repo)

        def _sin_extractor(content, content_type):
            raise df.ExtractorAusenteError("simulado", content_type=content_type)

        monkeypatch.setattr(df, "_extract_paginas", _sin_extractor)
        with patch(
            "scraper.document_fetcher._download_bytes",
            return_value=(_fixture("pliego.docx"), CONTENT_TYPE_DOCX),
        ):
            assert fetch_and_extract(doc) == "skipped_no_extra"
        fila = repo.get(doc["id"])
        assert fila is not None
        assert fila["status"] == "pending"

    def test_el_zip_no_se_da_por_extraido_sin_una_entrada_ilegible_aqui(self, monkeypatch):
        """Saltarse una entrada que este proceso no sabe leer dejaría el ZIP
        `extracted` sin ella: el ``ExtractorAusenteError`` sube entero."""
        real = df._extraer_paginas_de_tipo

        def _sin_extractor_docx(content, content_type):
            if content_type == CONTENT_TYPE_DOCX:
                raise df.ExtractorAusenteError("simulado", content_type=content_type)
            return real(content, content_type)

        monkeypatch.setattr(df, "_extraer_paginas_de_tipo", _sin_extractor_docx)
        with pytest.raises(df.ExtractorAusenteError):
            _extract_paginas(_fixture("adjuntos.zip"), CONTENT_TYPE_ZIP)


class TestEstadoUnsupported:
    def test_un_formato_sin_soporte_no_se_marca_error(self, repo):
        doc = _seed(repo)
        with patch(
            "scraper.document_fetcher._download_bytes",
            return_value=(b"\xd0\xcf\x11\xe0", "application/msword"),
        ):
            assert fetch_and_extract(doc) == "unsupported"

        fila = repo.get(doc["id"])
        assert fila is not None
        assert fila["status"] == "unsupported"
        assert fila["content_type"] == "application/msword"

    def test_el_desglose_por_formato_separa_lo_no_soportado_de_lo_roto(self, repo):
        doc_ok = _seed(repo, "EXP-S8-OK")
        doc_raro = _seed(repo, "EXP-S8-RARO")
        with patch(
            "scraper.document_fetcher._download_bytes",
            return_value=(_fixture("pliego_con_texto.pdf"), CONTENT_TYPE_PDF),
        ):
            fetch_and_extract(doc_ok)
        with patch(
            "scraper.document_fetcher._download_bytes",
            return_value=(b"\xd0\xcf\x11\xe0", "application/msword"),
        ):
            fetch_and_extract(doc_raro)

        por_formato = {f["content_type"]: f for f in repo.formato_counts()}
        assert por_formato[CONTENT_TYPE_PDF]["extracted"] == 1
        assert por_formato["application/msword"]["unsupported"] == 1
        assert por_formato["application/msword"]["error"] == 0
        assert repo.status_counts()["unsupported"] == 1

    def test_quality_publica_el_desglose_y_la_ocupacion_del_bucket(self, repo, almacen_ficheros):
        doc = _seed(repo)
        with patch(
            "scraper.document_fetcher._download_bytes",
            return_value=(_fixture("pliego_con_texto.pdf"), CONTENT_TYPE_PDF),
        ):
            fetch_and_extract(doc)

        from services.analytics.quality import get_quality

        resultado = get_quality()
        formatos = {f.content_type: f for f in resultado.documentos_por_formato}
        assert formatos[CONTENT_TYPE_PDF].extracted == 1
        assert resultado.blob_store_objetos == 1
        assert resultado.blob_store_bytes == len(_fixture("pliego_con_texto.pdf"))

    def test_quality_no_inventa_un_cero_sin_bucket(self, repo):
        from services.analytics.quality import get_quality

        resultado = get_quality()
        assert resultado.blob_store_objetos is None
        assert resultado.blob_store_bytes is None


class TestPaginasOcrPersistidas:
    def test_la_marca_de_ocr_llega_a_documento_pages(self, repo, monkeypatch):
        monkeypatch.setattr(df, "_ocr_pdf", lambda _datos: _fixture("pliego_con_texto.pdf"))
        doc = _seed(repo)
        with patch(
            "scraper.document_fetcher._download_bytes",
            return_value=(_fixture("pliego_escaneado.pdf"), CONTENT_TYPE_PDF),
        ):
            assert fetch_and_extract(doc) == "extracted"

        paginas = repo.list_pages(doc["id"])
        assert paginas and all(p["ocr"] is True for p in paginas)

    def test_un_pdf_con_texto_persiste_ocr_false(self, repo):
        doc = _seed(repo)
        with patch(
            "scraper.document_fetcher._download_bytes",
            return_value=(_fixture("pliego_con_texto.pdf"), CONTENT_TYPE_PDF),
        ):
            fetch_and_extract(doc)
        assert all(p["ocr"] is False for p in repo.list_pages(doc["id"]))

    def test_la_ficha_cita_con_ocr_true(self, repo, monkeypatch):
        """La procedencia viaja hasta ``EvidenceRef`` (S8.3)."""
        from services.rag.fact_sheet import _validated_evidence
        from shared.tender_facts import EvidenceRef

        monkeypatch.setattr(df, "_ocr_pdf", lambda _datos: _fixture("pliego_con_texto.pdf"))
        doc = _seed(repo)
        with patch(
            "scraper.document_fetcher._download_bytes",
            return_value=(_fixture("pliego_escaneado.pdf"), CONTENT_TYPE_PDF),
        ):
            fetch_and_extract(doc)

        paginas = repo.list_pages_by_licitacion("EXP-S8-1")
        indice = {(int(p["documento_id"]), int(p["page_number"])): p for p in paginas}
        cita = EvidenceRef(documento_id=doc["id"], page_number=1, quote=FRASE)

        validada = _validated_evidence(cita, indice)

        assert validada is not None
        assert validada.ocr is True

    def test_evidence_ref_es_aditivo_y_por_defecto_no_es_ocr(self):
        """El campo es nuevo: una ficha ya persistida se relee sin él."""
        from shared.tender_facts import EvidenceRef

        assert EvidenceRef(documento_id=1, page_number=1, quote="x").ocr is False


class TestRetencionDeBinarios:
    def _preparar(self, repo, almacen, licitacion_id, *, estado, actualizacion):
        doc = _seed(repo, licitacion_id, estado=estado, actualizacion=actualizacion)
        clave = document_blob_key(doc["source_hash"])
        assert clave is not None
        almacen.put(clave, b"binario del pliego")
        repo.mark_blob(doc["id"], blob_key=clave)
        return doc, clave

    def test_purga_los_binarios_de_expedientes_cerrados_y_lo_cuenta(self, repo, almacen_ficheros):
        from scheduler.jobs.retention_cleanup import _purgar_binarios_expedientes_cerrados

        _doc, clave = self._preparar(
            repo,
            almacen_ficheros,
            "EXP-S8-VIEJO",
            estado="ADJ",
            actualizacion="2020-01-01T00:00:00+00:00",
        )

        resultado = _purgar_binarios_expedientes_cerrados(apply=True)

        assert resultado == {"candidatos": 1, "borrados": 1, "claves_olvidadas": 1}
        assert almacen_ficheros.get(clave) is None

    def test_no_purga_expedientes_abiertos_ni_cierres_recientes(self, repo, almacen_ficheros):
        from config.settings import settings
        from scheduler.jobs.retention_cleanup import _purgar_binarios_expedientes_cerrados

        # A un día de cumplir el plazo (meses de 30 días), no una fecha fija: con
        # el tiempo una fecha fija deja de ser reciente.
        plazo = timedelta(days=settings.RETENTION_DOCUMENTO_BLOBS_MESES * 30)
        casi_vencido = (datetime.now(UTC) - plazo + timedelta(days=1)).isoformat()
        self._preparar(
            repo,
            almacen_ficheros,
            "EXP-S8-ABIERTO",
            estado="PUB",
            actualizacion="2020-01-01T00:00:00+00:00",
        )
        self._preparar(
            repo,
            almacen_ficheros,
            "EXP-S8-RECIENTE",
            estado="ADJ",
            actualizacion=casi_vencido,
        )

        assert _purgar_binarios_expedientes_cerrados(apply=True)["candidatos"] == 0

    def test_la_clave_se_olvida_despues_de_borrar_el_objeto(self, repo, almacen_ficheros):
        from scheduler.jobs.retention_cleanup import _purgar_binarios_expedientes_cerrados

        doc, _clave = self._preparar(
            repo,
            almacen_ficheros,
            "EXP-S8-ORDEN",
            estado="RES",
            actualizacion="2019-05-05T00:00:00+00:00",
        )
        _purgar_binarios_expedientes_cerrados(apply=True)

        fila = repo.get(doc["id"])
        assert fila is not None and fila["blob_key"] is None

    def test_el_plazo_sale_del_ajuste_publicado(self, repo, almacen_ficheros, monkeypatch):
        from config.settings import settings
        from scheduler.jobs.retention_cleanup import _purgar_binarios_expedientes_cerrados

        _doc, clave = self._preparar(
            repo,
            almacen_ficheros,
            "EXP-S8-PLAZO-LARGO",
            estado="ADJ",
            actualizacion="2020-01-01T00:00:00+00:00",
        )
        # Mil meses: un cierre de 2020 queda dentro de plazo.
        monkeypatch.setattr(settings, "RETENTION_DOCUMENTO_BLOBS_MESES", 1000)

        assert _purgar_binarios_expedientes_cerrados(apply=True)["candidatos"] == 0
        assert almacen_ficheros.get(clave) is not None

    def test_plazo_cero_desactiva_la_purga_en_vez_de_borrarlo_todo(
        self, repo, almacen_ficheros, monkeypatch
    ):
        from config.settings import settings
        from scheduler.jobs.retention_cleanup import _purgar_binarios_expedientes_cerrados

        _doc, clave = self._preparar(
            repo,
            almacen_ficheros,
            "EXP-S8-SIN-PURGA",
            estado="ADJ",
            actualizacion="2020-01-01T00:00:00+00:00",
        )
        monkeypatch.setattr(settings, "RETENTION_DOCUMENTO_BLOBS_MESES", 0)

        assert _purgar_binarios_expedientes_cerrados(apply=True) == {
            "candidatos": 0,
            "borrados": 0,
            "claves_olvidadas": 0,
        }
        assert almacen_ficheros.get(clave) is not None

    def test_sin_almacen_la_purga_no_hace_nada(self, repo):
        from scheduler.jobs.retention_cleanup import _purgar_binarios_expedientes_cerrados

        assert _purgar_binarios_expedientes_cerrados(apply=True) == {
            "candidatos": 0,
            "borrados": 0,
            "claves_olvidadas": 0,
        }
