"""El proceso desechable de cada documento, con procesos de verdad.

El del lote recorre el camino de ``pliegos.yml``: ``run_cli`` activa ``forkserver``
y cada documento nace de él. Va en un proceso aparte porque el servidor de forks es
estado del proceso, y con el job como ``__main__`` porque así lo lanza ``python -m``.
"""

from __future__ import annotations

import io
import json
import multiprocessing
import os
import subprocess
import sys
import time
import zlib
from pathlib import Path

import openpyxl
import pytest

import scraper.document_fetcher as df
from scraper import _lectura
from scraper._document_extractors import CONTENT_TYPE_ODT
from scraper._lectura import leer
from tests.documentos_comun import binario, zip_de

ROOT = Path(__file__).resolve().parent.parent


def _atascado(*_args: object) -> None:
    """Un parser que no vuelve. A nivel de módulo: el hijo lo importa por nombre."""
    time.sleep(120)


_LOTE = r"""
import importlib.util, json, sys
from multiprocessing import forkserver
from pathlib import Path

import db.database
import scheduler.jobs.documentos_embeddings as job
import scraper.document_fetcher as df
from tests.test_unit_document_fetcher_procesos import _atascado

sys.modules["__main__"].__spec__ = importlib.util.find_spec(job.__name__)
df.settings.ENV = "prod"
fixtures = Path("tests/fixtures/documentos")
visto = {"antes": df._metodo_de_proceso}


def error_de(contenido):
    try:
        df._extract_pdf_pages(contenido)
    except df.DocumentFetchError as exc:
        return f"{type(exc).__name__}: {exc}"


def lote():
    pdf = (fixtures / "pliego_con_texto.pdf").read_bytes()
    visto["paginas"] = [df._extract_pdf_pages(pdf) for _ in range(2)]
    visto["escaneado"] = error_de((fixtures / "pliego_escaneado.pdf").read_bytes())
    visto["roto"] = error_de(b"%PDF-roto")
    df.proceso_de_lectura = _atascado
    df.settings.DOCUMENT_EXTRACTION_TIMEOUT_SECONDS = 1
    visto["corte"] = error_de(pdf)
    servidor = forkserver._forkserver._forkserver_pid
    visto["servidor"] = servidor is not None
    if servidor:
        visto["vivos"] = Path(f"/proc/{servidor}/task/{servidor}/children").read_text().split()
    return {"fetch": {}, "facts": {}}


db.database.init_db = lambda: None
job.run = lote
visto["salida"] = job.run_cli()
visto["despues"] = df._metodo_de_proceso
print(json.dumps(visto))
"""


@pytest.mark.skipif(sys.platform != "linux", reason="forkserver y /proc: el runner es Linux")
def test_el_lote_nocturno_lee_cada_pdf_en_un_proceso_del_servidor_de_forks():
    proc = subprocess.run(
        [sys.executable, "-c", _LOTE],
        cwd=ROOT,
        env={**os.environ, "ENV": "dev", "DATABASE_URL": "", "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr[-4000:]
    visto = json.loads(proc.stdout.splitlines()[-1])

    # Importar el módulo no cambia nada: la API y el worker siguen con ``spawn``.
    assert (visto["antes"], visto["despues"], visto["salida"]) == ("spawn", "forkserver", 0)
    assert visto["servidor"]

    esperado = leer(binario("pliego_con_texto.pdf"), df.CONTENT_TYPE_PDF)
    assert visto["paginas"] == [esperado, esperado]
    assert visto["escaneado"].startswith("PdfSinTextoError")
    assert "corrupto o ilegible" in visto["roto"]

    assert "tiempo máximo" in visto["corte"]
    assert visto["vivos"] == [], "el proceso atascado sigue vivo tras el corte"

    # Precargar el propio job haría que runpy avisara en cada PDF del lote.
    assert "RuntimeWarning" not in proc.stderr


def _excel() -> bytes:
    libro = openpyxl.Workbook()
    libro.active.append(["Consultor SAP", 1800])
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def _plano(trazos: int) -> bytes:
    """Un PDF de una página con ese número de líneas dibujadas."""
    dibujo = zlib.compress(b"0 0 m 9 9 l S\n" * trazos + b"BT /F1 9 Tf (Plano general) Tj ET")
    objetos = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 99 99]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Filter/FlateDecode/Length %d>>stream\n%s\nendstream" % (len(dibujo), dibujo),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    # Sin tabla de referencias: PDFium la reconstruye.
    cuerpo = b"".join(b"%d 0 obj%s\nendobj\n" % (n, o) for n, o in enumerate(objetos, start=1))
    return b"%PDF-1.4\n" + cuerpo + b"trailer<</Size 6/Root 1 0 R>>\n%%EOF"


_DOCUMENTOS = {
    "pdf": lambda: binario("pliego_con_texto.pdf"),
    "docx": lambda: binario("pliego.docx"),
    "odt": lambda: binario("pliego.odt"),
    "xlsx": _excel,
    "zip": lambda: binario("adjuntos.zip"),
}


@pytest.mark.parametrize("formato", _DOCUMENTOS)
def test_en_produccion_cada_documento_se_lee_igual_y_con_un_solo_plazo(monkeypatch, formato):
    contenido = _DOCUMENTOS[formato]()
    en_local = df.extraer_paginas(contenido, None)
    monkeypatch.setattr(df.settings, "ENV", "prod")
    assert df.extraer_paginas(contenido, None) == en_local

    # Menos de lo que tarda en nacer con ``spawn``: el ZIP se corta entero, no por entradas.
    monkeypatch.setattr(df, "_metodo_de_proceso", "spawn")
    monkeypatch.setattr(df.settings, "DOCUMENT_EXTRACTION_TIMEOUT_SECONDS", 0.01)
    with pytest.raises(df.DocumentFetchError, match="tiempo máximo"):
        df.extraer_paginas(contenido, None)


_MEMORIA = r"""
import resource

import scraper.document_fetcher as df
from tests.test_unit_document_fetcher_procesos import _plano

if __name__ == "__main__":
    df.settings.ENV = "prod"
    assert df.extraer_paginas(_plano(300_000), None)[0].texto == "Plano general"
    try:
        df.extraer_paginas(_plano(3_000_000), None)
    except df.DocumentFetchError:
        print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024)
"""


@pytest.mark.skipif(sys.platform != "linux", reason="RLIMIT_AS y ru_maxrss en KiB")
def test_un_documento_que_pide_demasiada_memoria_es_error_de_ese_documento():
    # En un proceso aparte: ``RUSAGE_CHILDREN`` es el mayor de todos los hijos que haya
    # tenido el proceso, y el de pytest tiene los de otros tests.
    proc = subprocess.run(
        [sys.executable, "-c", _MEMORIA],
        cwd=ROOT,
        env={**os.environ, "ENV": "dev", "DATABASE_URL": "", "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr[-4000:]
    assert 0 < int(proc.stdout) < 768 * 1024 * 1024


def _leer_zip_con_atascos(content: bytes, *resto: int) -> object:
    """``leer_zip`` con un lector que no vuelve en los ODT."""
    original = _lectura.leer
    _lectura.leer = lambda datos, tipo: (
        _atascado() if tipo == CONTENT_TYPE_ODT else original(datos, tipo)
    )
    return _lectura.leer_zip(content, *resto)


def _separadores(paginas: list[df.PaginaExtraida]) -> list[str]:
    return [p.texto.split("\n")[0] for p in paginas if p.texto.startswith("── ")]


@pytest.mark.skipif(sys.platform != "linux", reason="RLIMIT_AS")
def test_un_adjunto_que_pide_demasiada_memoria_no_se_lleva_a_los_demas_del_zip(monkeypatch):
    docx = binario("pliego.docx")
    archivo = zip_de({"1.docx": docx, "2.pdf": _plano(3_000_000), "3.docx": docx})
    monkeypatch.setattr(df.settings, "ENV", "prod")
    sin_leer: list[str] = []
    paginas = df._extract_paginas(archivo, df.CONTENT_TYPE_ZIP, sin_leer)
    assert _separadores(paginas) == ["── 1.docx ──", "── 3.docx ──"]
    assert [aviso.split(" (")[0] for aviso in sin_leer] == ["2.pdf"]


def test_un_zip_se_queda_con_lo_leido_antes_de_agotar_su_tiempo(monkeypatch):
    docx, odt = binario("pliego.docx"), binario("pliego.odt")
    archivo = zip_de({"1.docx": docx, "2.odt": odt, "3.docx": docx, "4.odt": odt, "5.docx": docx})
    monkeypatch.setattr(df, "leer_zip", _leer_zip_con_atascos)
    monkeypatch.setattr(df.settings, "ENV", "prod")
    monkeypatch.setattr(df.settings, "DOCUMENT_EXTRACTION_TIMEOUT_SECONDS", 4)
    sin_leer: list[str] = []
    inicio = time.monotonic()
    paginas = df._extract_paginas(archivo, df.CONTENT_TYPE_ZIP, sin_leer)
    # Dos plazos para todo el ZIP, más lo que tarde en morir cada proceso.
    assert time.monotonic() - inicio < 11
    assert _separadores(paginas) == ["── 1.docx ──", "── 3.docx ──"]
    # Al quinto no le llegó el turno, y también se dice.
    assert [aviso.split(" (")[0] for aviso in sin_leer] == ["2.odt", "4.odt", "1 más"]


def test_el_ocr_de_un_zip_corre_fuera_del_proceso_y_con_un_presupuesto(monkeypatch):
    archivo = zip_de(
        {
            "1.pdf": binario("pliego_escaneado.pdf"),
            "2.docx": binario("pliego.docx"),
            "3.pdf": binario("pliego_escaneado.pdf"),
        }
    )
    leidos = []

    def ocr(contenido: bytes) -> bytes:
        leidos.append(contenido)
        return binario("pliego_con_texto.pdf")

    monkeypatch.setattr(df, "_ocr_pdf", ocr)
    monkeypatch.setattr(df.settings, "ENV", "prod")
    paginas = df.extraer_paginas(archivo, None)
    assert leidos == [binario("pliego_escaneado.pdf")] * 2
    assert paginas[0].texto.startswith("── 1.pdf ──")
    assert (paginas[0].ocr, paginas[-1].ocr, any(not p.ocr for p in paginas)) == (True, True, True)

    # Leer el primero ya lo agota: el segundo escaneado se queda sin leer.
    leidos.clear()
    monkeypatch.setenv("DOCUMENT_OCR_TIMEOUT_SECONDS", "0.001")
    sin_leer: list[str] = []
    paginas = df._extract_paginas(archivo, df.CONTENT_TYPE_ZIP, sin_leer)
    assert len(leidos) == 1
    assert _separadores(paginas) == ["── 1.pdf ──", "── 2.docx ──"]
    assert sin_leer == ["3.pdf (sin turno de OCR)"]


def test_un_zip_de_escaneados_ilegible_dice_si_alguno_se_quedo_sin_turno(monkeypatch):
    archivo = zip_de({f"{n}.pdf": binario("pliego_escaneado.pdf") for n in (1, 2)})
    monkeypatch.setattr(df, "_ocr_pdf", lambda _datos: time.sleep(0.05))
    monkeypatch.setenv("DOCUMENT_OCR_TIMEOUT_SECONDS", "0.04")
    with pytest.raises(df.PdfSinTextoError, match="sin turno de OCR"):
        df.extraer_paginas(archivo, None)

    monkeypatch.setenv("DOCUMENT_OCR_TIMEOUT_SECONDS", "600")
    with pytest.raises(df.PdfSinTextoError) as sin_ocr:
        df.extraer_paginas(archivo, None)
    assert "sin turno de OCR" not in str(sin_ocr.value)


def test_sin_forkserver_sigue_spawn(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(df, "_metodo_de_proceso", "spawn")
    monkeypatch.setattr(multiprocessing, "get_all_start_methods", lambda: ["spawn"])
    df.usar_forkserver()
    assert df._metodo_de_proceso == "spawn"
