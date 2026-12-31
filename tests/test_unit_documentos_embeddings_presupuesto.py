"""Topes de reloj y fallos inesperados del job de pliegos: el bucle de cada fase.

Sin BD: repositorio, fetcher y encoder se sustituyen, y el reloj del job es una
secuencia fija de lecturas.
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from psycopg_pool import PoolTimeout

# Ligado antes de parchear el repositorio (ver tests/test_llm_tech_labeling.py).
import services.tech_signal  # noqa: F401
from config import settings
from db.repositories.documentos import _texto_para_postgres
from scheduler.jobs import documentos_embeddings
from scheduler.jobs.documentos_embeddings import (
    _presupuesto_agotado,
    _run_chunk_phase,
    _run_embed_phase,
    _run_fetch_phase,
    _run_tech_signal_phase,
)
from services import embeddings


@pytest.fixture()
def reloj(monkeypatch: pytest.MonkeyPatch) -> Callable[..., SimpleNamespace]:
    """Sustituye el ``time`` del job (no el global): cada ``monotonic()`` da la siguiente
    lectura. Las fases leen una al arrancar y otra antes de cada elemento."""

    def _poner(*lecturas: float) -> SimpleNamespace:
        secuencia = iter(lecturas)
        falso = SimpleNamespace(monotonic=lambda: next(secuencia))
        monkeypatch.setattr(documentos_embeddings, "time", falso)
        return falso

    return _poner


def _docs(*ids: int, host: str = "x") -> list[dict[str, Any]]:
    return [{"id": i, "licitacion_id": f"EXP-{i}", "uri": f"https://{host}/{i}"} for i in ids]


def test_presupuesto_agotado(reloj) -> None:
    assert _presupuesto_agotado(0.0, None) is False
    assert _presupuesto_agotado(0.0, 0) is False
    reloj(599.0, 600.0)
    assert _presupuesto_agotado(0.0, 600) is False
    assert _presupuesto_agotado(0.0, 600) is True


@pytest.fixture()
def repo_fetch(monkeypatch: pytest.MonkeyPatch) -> Iterator[MagicMock]:
    # Un hilo por plataforma: el reloj de estos tests es una secuencia fija.
    monkeypatch.setattr(settings, "PLIEGO_FETCH_HILOS", 1)
    repo = MagicMock()
    # Sin fijarlo, el ``MagicMock`` que devuelve cuenta como 1.
    repo.revivir_descargas_fallidas.return_value = 0
    repo.navarra_para_revalidar.return_value = []
    with patch("db.repositories.documentos.DocumentosRepository", return_value=repo):
        yield repo


@pytest.fixture()
def fetch() -> Iterator[MagicMock]:
    with patch("scraper.document_fetcher.fetch_and_extract", return_value="extracted") as doble:
        yield doble


class TestFetch:
    def test_revalida_sin_ampliar_el_lote(self, repo_fetch, fetch) -> None:
        repo_fetch.list_pendientes.return_value = _docs(*range(1, 11))
        repo_fetch.navarra_para_revalidar.return_value = _docs(100)

        _run_fetch_phase(limit=10)

        assert [c.args[0]["id"] for c in fetch.call_args_list] == [*range(1, 10), 100]

    def test_agotado_el_tope_lo_que_queda_se_aplaza(self, repo_fetch, fetch, reloj) -> None:
        repo_fetch.list_pendientes.return_value = _docs(1, 2, 3, 4, 5)
        reloj(0.0, 0.0, 500.0, 1300.0)

        counts = _run_fetch_phase(limit=5, max_seconds=1200)

        assert fetch.call_count == 2
        assert counts == {
            "extracted": 2,
            "error": 0,
            "skipped": 0,
            "unsupported": 0,
            "sin_texto": 0,
            "aplazados": 3,
            "revividos": 0,
        }
        # Aplazar no es fallar: la fila sigue `pending` para el lote siguiente.
        repo_fetch.mark_error.assert_not_called()

    def test_sin_tope_procesa_el_lote_entero(self, repo_fetch, fetch) -> None:
        repo_fetch.list_pendientes.return_value = _docs(1, 2, 3)
        counts = _run_fetch_phase(limit=3)
        assert fetch.call_count == 3
        assert counts["aplazados"] == 0

    def test_una_plataforma_parada_no_frena_a_la_otra(self, repo_fetch, fetch) -> None:
        """El documento de PLACSP no acaba hasta que la catalana ha vaciado su cola:
        en serie, o con una cola común de un hilo, esto se quedaría esperando."""
        repo_fetch.list_pendientes.return_value = [
            *_docs(1, host="contrataciondelestado.es"),
            *_docs(2, 3, host="contractaciopublica.cat"),
        ]
        catalana_vacia = threading.Event()
        orden: list[int] = []

        def _descarga(doc: dict[str, Any]) -> str:
            if doc["id"] == 1:
                return "extracted" if catalana_vacia.wait(10) else "error"
            orden.append(doc["id"])
            if doc["id"] == 3:
                catalana_vacia.set()
            return "extracted"

        fetch.side_effect = _descarga
        counts = _run_fetch_phase(limit=3)

        assert (counts["extracted"], counts["error"], counts["aplazados"]) == (3, 0, 0)
        assert orden == [2, 3]  # dentro de la plataforma manda el orden de la cola

    def test_los_hilos_de_una_plataforma_se_solapan(self, repo_fetch, fetch, monkeypatch) -> None:
        monkeypatch.setattr(settings, "PLIEGO_FETCH_HILOS", 2)
        repo_fetch.list_pendientes.return_value = _docs(1, 2, host="contrataciondelestado.es")
        juntos = threading.Barrier(2, timeout=10)

        def _descarga(_doc: dict[str, Any]) -> str:
            juntos.wait()  # solo pasa si las dos descargas están en marcha a la vez
            return "extracted"

        fetch.side_effect = _descarga
        assert _run_fetch_phase(limit=2)["extracted"] == 2

    @pytest.mark.parametrize(
        ("documentos", "pausa", "lecturas", "esperas", "saltados"),
        [
            # A la tercera lo deja: antes la cola entera se gastaba en saltos.
            (10, 60, [0.0] * 6, [60, 60], 3),
            # La espera no pasa del tope de la fase. Lecturas: arranque, antes del
            # primero, cálculo de la espera y antes del segundo.
            (2, 300, [0.0, 0.0, 1100.0, 1200.0], [100.0], 1),
        ],
        ids=["tres_saltos", "tope_de_la_fase"],
    )
    def test_con_el_circuito_abierto_espera(
        self, repo_fetch, fetch, reloj, documentos, pausa, lecturas, esperas, saltados
    ) -> None:
        repo_fetch.list_pendientes.return_value = _docs(
            *range(1, documentos + 1), host="ted.europa.eu"
        )
        circuito = MagicMock(current_state="open", reset_timeout=pausa)
        circuito.name = "ted"
        dormido: list[float] = []
        reloj(*lecturas).sleep = dormido.append
        fetch.return_value = "skipped"

        with patch("scraper.resilience.breaker_para_url", return_value=circuito):
            counts = _run_fetch_phase(limit=documentos, max_seconds=1200)

        assert dormido == esperas
        assert fetch.call_count == saltados
        assert (counts["skipped"], counts["aplazados"]) == (saltados, documentos - saltados)

    def test_un_fallo_inesperado_marca_error_con_la_causa(self, repo_fetch, fetch) -> None:
        repo_fetch.list_pendientes.return_value = _docs(1, 2)
        nul = ValueError("PostgreSQL text fields cannot contain NUL (0x00) bytes")
        fetch.side_effect = [nul, "extracted"]

        counts = _run_fetch_phase(limit=2)

        assert (counts["error"], counts["extracted"]) == (1, 1)
        repo_fetch.mark_error.assert_called_once()
        assert repo_fetch.mark_error.call_args.args == (1,)
        assert "NUL" in repo_fetch.mark_error.call_args.kwargs["error_detail"]

    def test_sin_conexiones_libres_el_documento_sigue_pendiente(self, repo_fetch, fetch) -> None:
        repo_fetch.list_pendientes.return_value = _docs(1)
        fetch.side_effect = PoolTimeout("lleno")
        assert _run_fetch_phase(limit=1)["error"] == 1
        repo_fetch.mark_error.assert_not_called()

    def test_si_marcar_el_error_tambien_falla_el_lote_sigue(self, repo_fetch, fetch) -> None:
        repo_fetch.list_pendientes.return_value = _docs(1, 2)
        repo_fetch.mark_error.side_effect = ConnectionError("BD caída")
        fetch.side_effect = [RuntimeError("inesperado"), "extracted"]
        counts = _run_fetch_phase(limit=2)
        assert (counts["error"], counts["extracted"]) == (1, 1)


@pytest.fixture()
def repo_embed() -> Iterator[MagicMock]:
    repo = MagicMock()
    repo.inicios_de_pagina.return_value = []
    repo.get.return_value = {"texto": "palabra " * 500}
    repo.documentos_con_embedding_obsoleto.return_value = []
    repo.replace_chunks.side_effect = lambda _id, chunks, **_k: len(chunks)
    repo.textos_de_chunks.return_value = ["palabra"]
    repo.guardar_vectores.side_effect = lambda _id, embeddings, **_k: len(embeddings)
    with (
        patch("db.repositories.documentos.DocumentosRepository", return_value=repo),
        patch("services.embeddings.embeddings_available", return_value=True),
        patch(
            "services.embeddings.encode_texts",
            side_effect=lambda texts, **_kw: np.zeros((len(texts), 4), dtype="float32"),
        ),
    ):
        yield repo


class TestEmbedConTope:
    @pytest.fixture(autouse=True)
    def un_hilo(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """El reloj de estos tests es una secuencia fija."""
        monkeypatch.setattr(documentos_embeddings, "_HILOS_DOCUMENTOS", 1)

    def test_agotado_el_tope_quedan_para_el_lote_siguiente(self, repo_embed, reloj) -> None:
        repo_embed.list_chunks_sin_vector.return_value = _docs(1, 2, 3)
        reloj(0.0, 0.0, 950.0)

        counts = _run_embed_phase(limit=3, max_seconds=900)

        assert (counts["documentos_procesados"], counts["aplazados"]) == (1, 2)
        assert repo_embed.guardar_vectores.call_count == 1

    def test_el_reembedding_solo_usa_lo_que_sobra(self, repo_embed, reloj, monkeypatch) -> None:
        """Los documentos sin vector van primero y comparten el mismo tope."""
        monkeypatch.setattr(settings, "EMBEDDING_VERSION", "v-test", raising=False)
        repo_embed.list_chunks_sin_vector.return_value = _docs(1)
        repo_embed.documentos_con_embedding_obsoleto.return_value = _docs(2, 3)
        reloj(0.0, 0.0, 950.0)

        counts = _run_embed_phase(limit=3, max_seconds=900)

        assert counts["documentos_procesados"] == 1
        assert (counts["reembebidos"], counts["aplazados"]) == (0, 2)

    def test_pone_vectores_a_varios_documentos_a_la_vez(self, repo_embed, monkeypatch) -> None:
        """En serie la CPU esperaba parada a la red: 15 vectores por segundo el 2026-12-31."""
        monkeypatch.setattr(documentos_embeddings, "_HILOS_DOCUMENTOS", 4)
        barrera = threading.Barrier(4, timeout=5)

        def guardar(_id: int, embeddings: Any, **_k: Any) -> int:
            barrera.wait()  # de uno en uno no se llenaría y todos acabarían en error
            return len(embeddings)

        repo_embed.list_chunks_sin_vector.return_value = _docs(*range(8))
        repo_embed.guardar_vectores.side_effect = guardar

        counts = _run_embed_phase(limit=8)

        assert (counts["documentos_procesados"], counts["error"]) == (8, 0)


def test_varios_hilos_cargan_el_modelo_una_sola_vez(monkeypatch) -> None:
    cargas: list[str] = []

    def _cargar(nombre: str) -> SimpleNamespace:
        cargas.append(nombre)
        time.sleep(0.05)  # lo justo para que los demás hilos lleguen a pedirlo
        return SimpleNamespace(encode=lambda textos, **_k: np.zeros((len(textos), 4)))

    falso = SimpleNamespace(SentenceTransformer=_cargar)
    monkeypatch.setitem(sys.modules, "sentence_transformers", falso)
    embeddings._load_model.cache_clear()
    try:
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _: embeddings.encode_texts(["pliego"]), range(4)))
    finally:
        embeddings._load_model.cache_clear()
    assert len(cargas) == 1


class TestChunkConTope:
    def test_un_documento_ilegible_no_corta_el_lote_y_el_tope_aplaza(
        self, repo_embed, reloj, monkeypatch
    ) -> None:
        repo_embed.list_extracted_without_chunks.return_value = _docs(1, 2, 3)
        repo_embed.get.side_effect = [RuntimeError("fila rota"), {"texto": "palabra " * 500}]
        monkeypatch.setattr(documentos_embeddings, "_HILOS_DOCUMENTOS", 1)
        reloj(0.0, 0.0, 10.0, 301.0)

        counts = _run_chunk_phase(limit=3, max_seconds=300)

        assert (counts["error"], counts["documentos_procesados"], counts["aplazados"]) == (1, 1, 1)

    def test_el_tope_es_el_mismo_reloj_para_todos_los_hilos(self, repo_embed, reloj) -> None:
        """Con un reloj por hilo, cada uno empezaría de cero y trocearía el suyo."""
        repo_embed.list_extracted_without_chunks.return_value = _docs(*range(20))
        reloj(0.0, *[301.0] * 40)

        assert _run_chunk_phase(limit=20, max_seconds=300)["aplazados"] == 20
        repo_embed.replace_chunks.assert_not_called()

    def test_sin_conexiones_libres_el_documento_se_reintenta_entero(self, repo_embed) -> None:
        """Guardarlo sin páginas lo daría por hecho y sus citas no las tendrían nunca."""
        repo_embed.list_extracted_without_chunks.return_value = _docs(1)
        repo_embed.inicios_de_pagina.side_effect = PoolTimeout("sin conexiones")

        assert _run_chunk_phase(limit=1)["error"] == 1
        repo_embed.replace_chunks.assert_not_called()

    def test_trocea_varios_documentos_a_la_vez_y_suma_todos(self, repo_embed) -> None:
        """De uno en uno, la barrera no se llenaría y todos acabarían en error."""
        hilos = documentos_embeddings._HILOS_DOCUMENTOS
        barrera = threading.Barrier(hilos, timeout=5)

        def leer(_id: int) -> dict[str, str]:
            barrera.wait()
            return {"texto": "corto"}

        repo_embed.list_extracted_without_chunks.return_value = _docs(*range(2 * hilos))
        repo_embed.get.side_effect = leer

        counts = _run_chunk_phase(limit=2 * hilos)

        assert counts["error"] == 0
        assert counts["documentos_procesados"] == counts["chunks_creados"] == 2 * hilos
        troceados = [llamada.args[0] for llamada in repo_embed.replace_chunks.call_args_list]
        assert sorted(troceados) == list(range(2 * hilos))


def test_tech_signal_agotado_el_tope_solo_funde_lo_puntuado(reloj) -> None:
    senal = MagicMock()
    senal.list_licitaciones_pending_signal.return_value = ["L1", "L2", "L3"]
    reloj(0.0, 0.0, 700.0)

    with (
        patch("db.repositories.documentos.DocumentosRepository"),
        patch("db.repositories.tecnologia_pliego.TecnologiaPliegoRepository", return_value=senal),
        patch("scraper.lineage.current_filter_version", return_value="v-test"),
        patch("services.tech_signal.score_documents", return_value={"SAP": 1.0}),
        patch(
            "services.tech_signal.merge_doc_signals", return_value={"licitaciones_merged": 1}
        ) as merge,
    ):
        counts = _run_tech_signal_phase(limit=3, max_seconds=600)

    assert (counts["scored"], counts["aplazados"]) == (1, 2)
    assert senal.upsert_signals.call_count == 1
    # Las aplazadas no se puntuaron: no hay señal nueva que fundir.
    assert merge.call_args.kwargs["licitacion_ids"] == ["L1"]


_LIMPIO = "Pliego — 1.500 € (IVA incl.)\n¿Plazo? 30 días \U0001f4c4"


@pytest.mark.parametrize(
    ("texto", "saneado"),
    [
        # UTF-16 leído como texto de un byte: el caso típico de un PDF roto.
        ("T\x00e\x00x\x00t\x00o\x00", "Texto"),
        ("importe \udbc0 euros", "importe \ufffd euros"),
        (_LIMPIO, _LIMPIO),
    ],
    ids=["nul", "surrogate_suelto", "limpio"],
)
def test_texto_para_postgres(texto: str, saneado: str) -> None:
    assert _texto_para_postgres(texto) == saneado
    saneado.encode("utf-8")  # lo que psycopg hace al enviarlo


def test_sanear_por_paginas_da_lo_mismo_que_sanear_el_texto_unido() -> None:
    """Es lo que mantiene los offsets de página cuadrando con ``texto``."""
    paginas = ["a\x00b", "\udbc0c", "d\x00\x00", ""]
    por_paginas = "\n".join(_texto_para_postgres(p) for p in paginas)
    assert por_paginas == _texto_para_postgres("\n".join(paginas))
