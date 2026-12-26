"""El proceso desechable de cada PDF, con procesos de verdad.

Los demás módulos sustituyen ``get_context`` por dobles. Aquí se recorre el
camino de ``pliegos.yml`` entero: ``run_cli`` activa ``forkserver`` y cada PDF
nace de él. Va en un proceso aparte porque el servidor de forks es estado del
proceso, y con el job como ``__main__`` porque así lo lanza ``python -m``: es lo
que hace que cada hijo lo vuelva a ejecutar.
"""

from __future__ import annotations

import json
import multiprocessing
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import scraper.document_fetcher as df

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
    df._pdf_extraction_worker = _atascado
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

    esperado = df._extract_pdf_pages_local(
        (ROOT / "tests/fixtures/documentos/pliego_con_texto.pdf").read_bytes(),
        max_pages=250,
        max_text_chars=2_000_000,
    )
    assert visto["paginas"] == [esperado, esperado]
    assert visto["escaneado"].startswith("PdfSinTextoError")
    assert "corrupto o ilegible" in visto["roto"]

    assert "tiempo máximo" in visto["corte"]
    assert visto["vivos"] == [], "el proceso atascado sigue vivo tras el corte"

    # Precargar el propio job haría que runpy avisara en cada PDF del lote.
    assert "RuntimeWarning" not in proc.stderr


def test_sin_forkserver_sigue_spawn(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(df, "_metodo_de_proceso", "spawn")
    monkeypatch.setattr(multiprocessing, "get_all_start_methods", lambda: ["spawn"])
    df.usar_forkserver()
    assert df._metodo_de_proceso == "spawn"
