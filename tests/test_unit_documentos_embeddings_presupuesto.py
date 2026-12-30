"""Topes de reloj y fallos inesperados del job de pliegos (pliegos.yml).

Del run #65 (2026-09-15) al #73 (2026-09-23) el job se canceló nueve noches
seguidas por el ``timeout-minutes`` del workflow: el fetch y el embed no tenían
más límite que el número de documentos y tardaban lo que tardaran, así que las
fases de después no llegaban a correr. A la vez, 64 documentos con bytes NUL se
reintentaban cada noche, porque un fallo inesperado no sacaba la fila de
``pending``.

Sin BD: repositorio, fetcher y encoder se sustituyen, y el reloj del job es una
secuencia fija de lecturas. Lo que se prueba es el bucle de cada fase.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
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
    run,
)


def _reloj(*lecturas: float) -> SimpleNamespace:
    """Sustituto del ``time`` del job: cada ``monotonic()`` devuelve la siguiente.

    Solo se reemplaza la referencia del módulo del job; ``time.monotonic``
    global lo usan más módulos y no debe verse afectado.
    """
    secuencia: Iterator[float] = iter(lecturas)
    return SimpleNamespace(monotonic=lambda: next(secuencia))


def _docs(n: int) -> list[dict[str, Any]]:
    return [
        {"id": i, "licitacion_id": f"EXP-{i}", "uri": f"https://x/{i}.pdf"} for i in range(1, n + 1)
    ]


def _extraidos(*ids: int) -> list[dict[str, Any]]:
    return [{"id": i, "licitacion_id": f"EXP-{i}"} for i in ids]


class TestPresupuestoAgotado:
    def test_sin_tope_nunca_se_agota(self) -> None:
        assert _presupuesto_agotado(0.0, None) is False
        assert _presupuesto_agotado(0.0, 0) is False

    def test_se_agota_al_llegar_al_tope(self) -> None:
        with patch.object(documentos_embeddings, "time", _reloj(599.0, 600.0)):
            assert _presupuesto_agotado(0.0, 600) is False
            assert _presupuesto_agotado(0.0, 600) is True


# ── Fase fetch ────────────────────────────────────────────────────────────


@pytest.fixture()
def repo_fetch() -> Iterator[MagicMock]:
    repo = MagicMock()
    # La fase revive descargas fallidas antes de elegir el lote; aquí no hay
    # ninguna. Sin fijarlo, el ``MagicMock`` que devuelve cuenta como 1.
    repo.revivir_descargas_fallidas.return_value = 0
    repo.navarra_para_revalidar.return_value = []
    with (
        patch("db.repositories.documentos.DocumentosRepository", return_value=repo),
        # Un hilo por plataforma: el reloj de estos tests es una secuencia fija.
        patch.object(settings, "PLIEGO_FETCH_HILOS", 1),
    ):
        yield repo


class TestFetchConTope:
    def test_revalida_sin_ampliar_el_lote(self, repo_fetch: MagicMock) -> None:
        repo_fetch.list_pendientes.return_value = _docs(10)
        repo_fetch.navarra_para_revalidar.return_value = [
            {"id": 100, "uri": "https://x/100", "sha256_previo": "a"}
        ]
        with patch("scraper.document_fetcher.fetch_and_extract", return_value="extracted") as fetch:
            _run_fetch_phase(limit=10)
        assert [c.args[0]["id"] for c in fetch.call_args_list] == [*range(1, 10), 100]

    def test_agotado_el_tope_lo_que_queda_se_aplaza(self, repo_fetch: MagicMock) -> None:
        repo_fetch.list_pendientes.return_value = _docs(5)

        # Arranque de la fase y una lectura antes de cada documento: el
        # tercero ya llega pasado el tope.
        with (
            patch.object(documentos_embeddings, "time", _reloj(0.0, 0.0, 500.0, 1300.0)),
            patch("scraper.document_fetcher.fetch_and_extract", return_value="extracted") as fetch,
        ):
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

    def test_sin_tope_procesa_el_lote_entero(self, repo_fetch: MagicMock) -> None:
        repo_fetch.list_pendientes.return_value = _docs(3)

        with patch("scraper.document_fetcher.fetch_and_extract", return_value="extracted") as fetch:
            counts = _run_fetch_phase(limit=3)

        assert fetch.call_count == 3
        assert counts["aplazados"] == 0


class TestFetchPorPlataforma:
    """Cada plataforma tiene su cola y sus hilos (2026-12-25)."""

    @staticmethod
    def _de(host: str, *ids: int) -> list[dict[str, Any]]:
        return [{"id": i, "licitacion_id": f"EXP-{i}", "uri": f"https://{host}/{i}"} for i in ids]

    def test_una_plataforma_parada_no_frena_a_la_otra(self, repo_fetch: MagicMock) -> None:
        """El documento de PLACSP no acaba hasta que la catalana ha vaciado su cola:
        en serie, o con una cola común de un hilo, esto se quedaría esperando."""
        repo_fetch.list_pendientes.return_value = [
            *self._de("contrataciondelestado.es", 1),
            *self._de("contractaciopublica.cat", 2, 3),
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

        with patch("scraper.document_fetcher.fetch_and_extract", side_effect=_descarga):
            counts = _run_fetch_phase(limit=3)

        assert (counts["extracted"], counts["error"], counts["aplazados"]) == (3, 0, 0)
        assert orden == [2, 3]  # dentro de la plataforma manda el orden de la cola

    def test_los_hilos_de_una_plataforma_se_solapan(
        self, repo_fetch: MagicMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "PLIEGO_FETCH_HILOS", 2)
        repo_fetch.list_pendientes.return_value = self._de("contrataciondelestado.es", 1, 2)
        juntos = threading.Barrier(2, timeout=10)

        def _descarga(_doc: dict[str, Any]) -> str:
            juntos.wait()  # solo pasa si las dos descargas están en marcha a la vez
            return "extracted"

        with patch("scraper.document_fetcher.fetch_and_extract", side_effect=_descarga):
            assert _run_fetch_phase(limit=2)["extracted"] == 2

    def test_con_el_circuito_abierto_espera_y_a_la_tercera_lo_deja(
        self, repo_fetch: MagicMock
    ) -> None:
        """Antes la cola entera se gastaba en saltos: cada uno cuesta milisegundos."""
        repo_fetch.list_pendientes.return_value = self._de("ted.europa.eu", *range(1, 11))
        circuito = MagicMock(current_state="open", reset_timeout=60)
        circuito.name = "ted"
        esperas: list[float] = []

        with (
            patch("scraper.resilience.breaker_para_url", return_value=circuito),
            patch.object(documentos_embeddings.time, "sleep", esperas.append),
            patch("scraper.document_fetcher.fetch_and_extract", return_value="skipped") as fetch,
        ):
            counts = _run_fetch_phase(limit=10)

        assert fetch.call_count == 3
        assert esperas == [60, 60]
        assert (counts["skipped"], counts["aplazados"]) == (3, 7)

    def test_la_espera_no_pasa_del_tope_de_la_fase(self, repo_fetch: MagicMock) -> None:
        repo_fetch.list_pendientes.return_value = self._de("ted.europa.eu", 1, 2)
        circuito = MagicMock(current_state="open", reset_timeout=300)
        circuito.name = "ted"
        esperas: list[float] = []
        # Arranque, antes del primero, cálculo de la espera y antes del segundo.
        reloj = _reloj(0.0, 0.0, 1100.0, 1200.0)
        reloj.sleep = esperas.append

        with (
            patch("scraper.resilience.breaker_para_url", return_value=circuito),
            patch.object(documentos_embeddings, "time", reloj),
            patch("scraper.document_fetcher.fetch_and_extract", return_value="skipped"),
        ):
            counts = _run_fetch_phase(limit=2, max_seconds=1200)

        assert esperas == [100.0]
        assert counts["aplazados"] == 1


class TestFalloInesperadoSaleDePending:
    def test_el_documento_se_marca_error_con_la_causa(self, repo_fetch: MagicMock) -> None:
        repo_fetch.list_pendientes.return_value = _docs(2)
        nul = ValueError("PostgreSQL text fields cannot contain NUL (0x00) bytes")

        with patch("scraper.document_fetcher.fetch_and_extract", side_effect=[nul, "extracted"]):
            counts = _run_fetch_phase(limit=2)

        assert (counts["error"], counts["extracted"]) == (1, 1)
        repo_fetch.mark_error.assert_called_once()
        assert repo_fetch.mark_error.call_args.args == (1,)
        assert "NUL" in repo_fetch.mark_error.call_args.kwargs["error_detail"]

    def test_sin_conexiones_libres_el_documento_sigue_pendiente(self, repo_fetch: MagicMock):
        repo_fetch.list_pendientes.return_value = _docs(1)
        with patch("scraper.document_fetcher.fetch_and_extract", side_effect=PoolTimeout("lleno")):
            assert _run_fetch_phase(limit=1)["error"] == 1
        repo_fetch.mark_error.assert_not_called()

    def test_si_marcar_el_error_tambien_falla_el_lote_sigue(self, repo_fetch: MagicMock) -> None:
        """Con la BD caída el UPDATE falla igual: el documento se queda
        ``pending`` y lo reintenta el lote siguiente, pero el resto sigue."""
        repo_fetch.list_pendientes.return_value = _docs(2)
        repo_fetch.mark_error.side_effect = ConnectionError("BD caída")

        with patch(
            "scraper.document_fetcher.fetch_and_extract",
            side_effect=[RuntimeError("inesperado"), "extracted"],
        ):
            counts = _run_fetch_phase(limit=2)

        assert (counts["error"], counts["extracted"]) == (1, 1)


# ── Fase embed ────────────────────────────────────────────────────────────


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
    def test_agotado_el_tope_los_documentos_quedan_para_el_lote_siguiente(
        self, repo_embed: MagicMock
    ) -> None:
        repo_embed.list_chunks_sin_vector.return_value = _extraidos(1, 2, 3)

        with patch.object(documentos_embeddings, "time", _reloj(0.0, 0.0, 950.0)):
            counts = _run_embed_phase(limit=3, max_seconds=900)

        assert counts["documentos_procesados"] == 1
        assert counts["aplazados"] == 2
        assert repo_embed.guardar_vectores.call_count == 1

    def test_el_reembedding_solo_usa_lo_que_sobra(
        self, repo_embed: MagicMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Los documentos sin vector van primero y comparten el mismo tope."""
        monkeypatch.setattr(settings, "EMBEDDING_VERSION", "v-test", raising=False)
        repo_embed.list_chunks_sin_vector.return_value = _extraidos(1)
        repo_embed.documentos_con_embedding_obsoleto.return_value = _extraidos(2, 3)

        with patch.object(documentos_embeddings, "time", _reloj(0.0, 0.0, 950.0)):
            counts = _run_embed_phase(limit=3, max_seconds=900)

        assert counts["documentos_procesados"] == 1
        assert counts["reembebidos"] == 0
        assert counts["aplazados"] == 2


class TestChunkConTope:
    def test_un_documento_ilegible_no_corta_el_lote_y_el_tope_aplaza(
        self, repo_embed: MagicMock
    ) -> None:
        repo_embed.list_extracted_without_chunks.return_value = _extraidos(1, 2, 3)
        repo_embed.get.side_effect = [RuntimeError("fila rota"), {"texto": "palabra " * 500}]

        with (
            patch.object(documentos_embeddings, "_CHUNK_HILOS", 1),
            patch.object(documentos_embeddings, "time", _reloj(0.0, 0.0, 10.0, 301.0)),
        ):
            counts = _run_chunk_phase(limit=3, max_seconds=300)

        assert (counts["error"], counts["documentos_procesados"], counts["aplazados"]) == (1, 1, 1)

    def test_el_tope_es_el_mismo_reloj_para_todos_los_hilos(self, repo_embed: MagicMock) -> None:
        """Con un reloj por hilo, cada uno empezaría de cero y trocearía el suyo."""
        repo_embed.list_extracted_without_chunks.return_value = _extraidos(*range(20))
        lecturas = [0.0]
        reloj = SimpleNamespace(monotonic=lambda: lecturas.pop() if lecturas else 301.0)

        with patch.object(documentos_embeddings, "time", reloj):
            counts = _run_chunk_phase(limit=20, max_seconds=300)

        assert counts["aplazados"] == 20
        repo_embed.replace_chunks.assert_not_called()

    def test_sin_conexiones_libres_el_documento_se_reintenta_entero(
        self, repo_embed: MagicMock
    ) -> None:
        """Guardarlo sin páginas lo daría por hecho y sus citas no las tendrían nunca."""
        repo_embed.list_extracted_without_chunks.return_value = _extraidos(1)
        repo_embed.inicios_de_pagina.side_effect = PoolTimeout("sin conexiones")

        counts = _run_chunk_phase(limit=1)

        assert counts["error"] == 1
        repo_embed.replace_chunks.assert_not_called()

    def test_trocea_varios_documentos_a_la_vez_y_suma_todos(self, repo_embed: MagicMock) -> None:
        """De uno en uno, la barrera no se llenaría y todos acabarían en error."""
        hilos = documentos_embeddings._CHUNK_HILOS
        barrera = threading.Barrier(hilos, timeout=5)

        def leer(_id: int) -> dict[str, str]:
            barrera.wait()
            return {"texto": "corto"}

        repo_embed.list_extracted_without_chunks.return_value = _extraidos(*range(2 * hilos))
        repo_embed.get.side_effect = leer

        counts = _run_chunk_phase(limit=2 * hilos)

        assert counts["error"] == 0
        assert counts["documentos_procesados"] == counts["chunks_creados"] == 2 * hilos
        troceados = [llamada.args[0] for llamada in repo_embed.replace_chunks.call_args_list]
        assert sorted(troceados) == list(range(2 * hilos))


# ── run() ─────────────────────────────────────────────────────────────────


def test_run_pasa_a_cada_fase_su_tope_de_settings() -> None:
    with (
        patch.object(settings, "PLIEGO_FETCH_MAX_SECONDS", 11),
        patch.object(settings, "PLIEGO_CHUNK_MAX_SECONDS", 15),
        patch.object(settings, "PLIEGO_EMBED_MAX_SECONDS", 22),
        patch.object(settings, "PLIEGO_FACTS_MAX_SECONDS", 33),
        patch.object(settings, "PLIEGO_RELECTURA_MAX_SECONDS", 38),
        patch.object(settings, "PLIEGO_TECH_SIGNAL_MAX_SECONDS", 44),
        patch.object(documentos_embeddings, "_run_calidad_phase", return_value=None),
        patch.object(documentos_embeddings, "_abiertas_que_casan_reglas", return_value=[]),
        patch.object(documentos_embeddings, "_run_fetch_phase", return_value={}) as fetch,
        patch.object(documentos_embeddings, "_run_chunk_phase", return_value={}) as chunk,
        patch.object(documentos_embeddings, "_run_embed_phase", return_value={}) as embed,
        patch.object(documentos_embeddings, "_run_facts_phase", return_value={}) as facts,
        patch.object(documentos_embeddings, "_run_tech_signal_phase", return_value={}) as tech,
        patch.object(documentos_embeddings, "_run_resumen_pregen_phase", return_value={}),
        patch.object(documentos_embeddings, "_run_memoria_organizacion_phase", return_value={}),
        patch("services.modelos_llm.segundo_lector", return_value="otro/modelo"),
    ):
        run()

    assert fetch.call_args.kwargs["max_seconds"] == 11
    assert chunk.call_args.kwargs["max_seconds"] == 15
    assert embed.call_args.kwargs["max_seconds"] == 22
    nuevas, relectura = facts.call_args_list
    assert (nuevas.kwargs["max_seconds"], relectura.kwargs["max_seconds"]) == (33, 38)
    assert relectura.kwargs["relectura"] is True
    assert tech.call_args.kwargs["max_seconds"] == 44


# ── Fase tech_signal ──────────────────────────────────────────────────────


class TestTechSignalConTope:
    def test_agotado_el_tope_se_aplaza_el_resto_y_solo_se_funde_lo_puntuado(self) -> None:
        senal = MagicMock()
        senal.list_licitaciones_pending_signal.return_value = ["L1", "L2", "L3"]

        # Arranque de la fase y una lectura antes de cada licitación: la
        # segunda ya llega pasado el tope.
        with (
            patch("db.repositories.documentos.DocumentosRepository"),
            patch(
                "db.repositories.tecnologia_pliego.TecnologiaPliegoRepository", return_value=senal
            ),
            patch("scraper.lineage.current_filter_version", return_value="v-test"),
            patch("services.tech_signal.score_documents", return_value={"SAP": 1.0}),
            patch(
                "services.tech_signal.merge_doc_signals", return_value={"licitaciones_merged": 1}
            ) as merge,
            patch.object(documentos_embeddings, "time", _reloj(0.0, 0.0, 700.0)),
        ):
            counts = documentos_embeddings._run_tech_signal_phase(limit=3, max_seconds=600)

        assert (counts["scored"], counts["aplazados"]) == (1, 2)
        assert senal.upsert_signals.call_count == 1
        # Las aplazadas no se puntuaron: no hay señal nueva que fundir.
        assert merge.call_args.kwargs["licitacion_ids"] == ["L1"]


# ── Texto que Postgres no acepta ──────────────────────────────────────────


class TestTextoParaPostgres:
    def test_quita_los_nul(self) -> None:
        # UTF-16 leído como texto de un byte: el caso típico de un PDF roto.
        assert _texto_para_postgres("T\x00e\x00x\x00t\x00o\x00") == "Texto"

    def test_sustituye_los_surrogates_sueltos(self) -> None:
        saneado = _texto_para_postgres("importe \udbc0 euros")

        assert saneado == "importe � euros"
        saneado.encode("utf-8")  # lo que psycopg hace al enviarlo: ya no lanza

    def test_el_texto_limpio_no_cambia(self) -> None:
        limpio = "Pliego — 1.500 € (IVA incl.)\n¿Plazo? 30 días \U0001f4c4"
        assert _texto_para_postgres(limpio) == limpio

    def test_sanear_por_paginas_da_lo_mismo_que_sanear_el_texto_unido(self) -> None:
        """Es lo que mantiene los offsets de página cuadrando con ``texto``."""
        paginas = ["a\x00b", "\udbc0c", "d\x00\x00", ""]

        por_paginas = "\n".join(_texto_para_postgres(p) for p in paginas)

        assert por_paginas == _texto_para_postgres("\n".join(paginas))
