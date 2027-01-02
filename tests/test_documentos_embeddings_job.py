"""``scheduler/jobs/documentos_embeddings.py`` contra Postgres, con el modelo sustituido."""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from prometheus_client import REGISTRY

# Registra las series antes de leerlas: el job importa las métricas tarde, dentro
# de cada fase.
import observability.runtime_metrics  # noqa: F401
from config import settings
from db.database import connect
from db.repositories.documentos import SIN_TURNO_DE_OCR, DocumentosRepository
from scheduler.jobs import documentos_embeddings
from scheduler.jobs.documentos_embeddings import (
    _run_chunk_phase,
    _run_embed_phase,
    _run_fetch_phase,
    run,
)
from tests.documentos_comun import sembrar_documento

TEXTO_LARGO = "mantenimiento de la plataforma SAP " * 100


@pytest.fixture
def repo(tmp_db) -> DocumentosRepository:
    return DocumentosRepository()


@pytest.fixture
def encode() -> Iterator[MagicMock]:
    """El motor de embeddings, que el entorno de test no trae instalado."""
    with (
        patch("services.embeddings.embeddings_available", return_value=True),
        patch(
            "services.embeddings.encode_texts",
            side_effect=lambda textos, **_k: np.ones((len(textos), 384), dtype="float32"),
        ) as doble,
    ):
        yield doble


@pytest.fixture
def fetch() -> Iterator[MagicMock]:
    with patch("scraper.document_fetcher.fetch_and_extract", return_value="extracted") as doble:
        yield doble


def _extraido(repo: DocumentosRepository, licitacion_id: str, texto: str = TEXTO_LARGO) -> int:
    documento_id = int(sembrar_documento(licitacion_id)["id"])
    repo.mark_extracted(documento_id, texto=texto, sha256="h")
    return documento_id


def _chunks(documento_id: int) -> tuple[int, int]:
    """Cuántos trozos tiene el documento y cuántos llevan ya vector."""
    with connect() as c:
        fila = c.execute(
            "SELECT (SELECT COUNT(*) FROM documento_chunks WHERE documento_id = %s), "
            "(SELECT COUNT(*) FROM documento_vectores WHERE documento_id = %s)",
            (documento_id, documento_id),
        ).fetchone()
    return fila[0], fila[1]


def _descargados(**valores: int) -> dict[str, int]:
    """El informe de la fase: siempre con todas las claves, también las que van a cero."""
    claves = ("extracted", "error", "skipped", "unsupported", "sin_texto", "aplazados")
    return dict.fromkeys((*claves, "revividos"), 0) | valores


class TestRunFetchPhase:
    def test_cada_documento_cuenta_en_su_resultado(self, repo, fetch):
        assert _run_fetch_phase() == _descargados()
        for i in range(4):
            sembrar_documento(f"EXP-F{i}")
        # Un formato sin parser y un circuito abierto no son un error.
        fetch.side_effect = ["extracted", "error", "unsupported", "skipped"]
        etiquetas = {"status": "extracted"}
        antes = REGISTRY.get_sample_value("documentos_fetched_total", etiquetas) or 0.0

        assert _run_fetch_phase() == _descargados(extracted=1, error=1, unsupported=1, skipped=1)
        assert REGISTRY.get_sample_value("documentos_fetched_total", etiquetas) == antes + 1
        # El estado lo escribe el fetcher; la fase no saca de la cola lo saltado.
        assert len(repo.list_pendientes()) == 4

    def test_lo_revivido_entra_en_el_lote_de_esa_misma_noche(self, repo, fetch):
        ahora = datetime.now(UTC)
        doc = sembrar_documento(
            "EXP-F7", estado="PUB", fecha_limite_ts=(ahora + timedelta(days=10)).isoformat()
        )
        repo.mark_error(doc["id"], error_detail="descarga fallida: Pinned HTTPS request failed")
        with connect() as c:
            c.execute(
                "UPDATE documentos SET created_at = %s, updated_at = %s WHERE id = %s",
                (
                    (ahora - timedelta(days=3)).isoformat(),
                    (ahora - timedelta(days=2)).isoformat(),
                    doc["id"],
                ),
            )

        assert _run_fetch_phase() == _descargados(extracted=1, revividos=1)
        assert [llamada.args[0]["id"] for llamada in fetch.call_args_list] == [doc["id"]]

    def test_un_fallo_al_revivir_no_deja_sin_lote(self, repo, fetch, monkeypatch):
        sembrar_documento()
        monkeypatch.setattr(
            DocumentosRepository,
            "revivir_descargas_fallidas",
            MagicMock(side_effect=RuntimeError("la consulta de revive se cayó")),
        )
        assert _run_fetch_phase() == _descargados(extracted=1)

    def test_una_excepcion_inesperada_saca_el_documento_de_la_cola(self, repo, fetch):
        """Si se quedara ``pending`` se reintentaría cada noche y ocuparía el lote."""
        doc = sembrar_documento()
        fetch.side_effect = RuntimeError("boom")

        assert _run_fetch_phase() == _descargados(error=1)
        assert repo.list_pendientes() == []
        fila = repo.get(doc["id"])
        assert fila["status"] == "error"
        assert "boom" in fila["error_detail"]

    def test_una_excepcion_inesperada_no_quita_lo_leido_a_una_relectura(self, repo, fetch):
        documento_id = int(sembrar_documento()["id"])
        repo.mark_extracted(
            documento_id, texto="leído", sha256="h", error_detail=f"falta a ({SIN_TURNO_DE_OCR})"
        )
        assert repo.reencolar_sin_texto(antes_de="2026-09-08", aplicar=True) == 1
        fetch.side_effect = RuntimeError("boom")

        assert _run_fetch_phase() == _descargados(error=1)
        assert [t["texto"] for t in repo.list_textos_by_licitacion("EXP-DOC")] == ["leído"]


class TestRunChunkPhase:
    def test_sin_motor_de_embeddings_el_pliego_ya_se_busca_por_palabras(self, repo):
        documento_id = _extraido(repo, "EXP-T1")

        with (
            patch("services.embeddings.embeddings_available", return_value=False),
            patch("services.embeddings.encode_texts") as encode,
        ):
            counts = _run_chunk_phase()

        encode.assert_not_called()
        assert counts["documentos_procesados"] == 1
        assert counts["chunks_creados"] > 0
        assert _chunks(documento_id) == (counts["chunks_creados"], 0)
        assert repo.search_chunks_fts("plataforma SAP")[0]["licitacion_id"] == "EXP-T1"
        # La segunda pasada no rehace nada.
        assert _run_chunk_phase()["documentos_procesados"] == 0

    def test_un_documento_en_blanco_se_salta(self, repo):
        _extraido(repo, "EXP-E3", texto="   ")
        counts = _run_chunk_phase()
        assert (counts["sin_texto"], counts["documentos_procesados"]) == (1, 0)


class TestRunEmbedPhase:
    NADA: dict[str, int] = dict.fromkeys(
        (
            "documentos_procesados",
            "chunks_creados",
            "sin_texto",
            "error",
            "reembebidos",
            "aplazados",
        ),
        0,
    )

    def test_pone_el_vector_a_lo_troceado_una_sola_vez(self, repo, encode):
        assert _run_embed_phase() == self.NADA
        documento_id = _extraido(repo, "EXP-E1")
        _run_chunk_phase()
        assert [d["id"] for d in repo.list_chunks_sin_vector()] == [documento_id]
        antes = REGISTRY.get_sample_value("documento_chunks_total") or 0.0

        counts = _run_embed_phase()

        chunks = counts["chunks_creados"]
        assert chunks > 0
        assert counts == {**self.NADA, "documentos_procesados": 1, "chunks_creados": chunks}
        assert _chunks(documento_id) == (chunks, chunks)
        assert repo.list_chunks_sin_vector() == []
        assert REGISTRY.get_sample_value("documento_chunks_total") == antes + chunks

        assert _run_embed_phase() == self.NADA
        encode.assert_called_once()

    def test_solo_lo_que_esta_en_juego_tiene_vector(self, repo, encode):
        """Cerrado el plazo, el vector se va y el texto se queda; una oportunidad
        abierta lo conserva, que su asistente sigue buscando por significado."""
        docs = {exp: _extraido(repo, exp) for exp in ("ABIERTA", "CERRADA", "MIA", "RETIRADO")}
        _run_chunk_phase()
        _run_embed_phase()
        assert all(con_vector for _, con_vector in map(_chunks, docs.values()))
        with connect() as c:
            c.execute(
                "UPDATE licitaciones SET fecha_limite_ts = now() - interval '1 day' "
                "WHERE id_externo IN ('CERRADA', 'MIA')"
            )
            c.execute(
                "INSERT INTO watchlist_items (user_key, id_externo, created_at) "
                "VALUES ('ana@example.com', 'MIA', CURRENT_TIMESTAMP)"
            )
            # Rectificado en origen con el plazo todavía abierto.
            c.execute(
                "UPDATE documentos SET retirado_at = now() WHERE id = %s", (docs["RETIRADO"],)
            )
        encode.reset_mock()

        assert _run_embed_phase() == self.NADA

        encode.assert_not_called()
        conservan = {exp for exp, doc_id in docs.items() if _chunks(doc_id)[1]}
        assert conservan == {"ABIERTA", "MIA"}
        assert all(troceado for troceado, _ in map(_chunks, docs.values()))

    def test_cambiar_de_version_recalcula_sin_duplicar(self, repo, encode, monkeypatch):
        documento_id = _extraido(repo, "EXP-V")
        _run_chunk_phase()
        _run_embed_phase()
        monkeypatch.setattr(settings, "EMBEDDING_VERSION", "v-nueva")

        assert _run_embed_phase()["reembebidos"] == 1

        n, con_vector = _chunks(documento_id)
        assert repo.chunks_por_version() == [{"version": "v-nueva", "n": n}]
        assert con_vector == n

    def test_si_no_se_pueden_retirar_vectores_la_fase_sigue(self, repo, encode, monkeypatch):
        _extraido(repo, "EXP-RV")
        _run_chunk_phase()
        monkeypatch.setattr(
            DocumentosRepository,
            "retirar_vectores_fuera_de_juego",
            MagicMock(side_effect=RuntimeError("consulta caída")),
        )
        assert _run_embed_phase()["documentos_procesados"] == 1

    def test_un_documento_que_falla_no_corta_el_lote(self, repo, encode):
        for licitacion_id in ("EXP-E4", "EXP-E5"):
            _extraido(repo, licitacion_id)
        _run_chunk_phase()
        real = encode.side_effect
        turnos = itertools.count()  # `call_count` puede ir ya por 2: van a la vez

        def _falla_el_primero(textos: Any, **_k: Any) -> Any:
            if next(turnos) == 0:
                raise RuntimeError("modelo no disponible")
            return real(textos)

        encode.side_effect = _falla_el_primero
        counts = _run_embed_phase()
        assert (counts["error"], counts["documentos_procesados"]) == (1, 1)

    def test_sin_el_extra_ml_la_fase_se_salta_sin_contar_errores(self, repo, encode):
        _extraido(repo, "EXP-E6")
        _run_chunk_phase()
        with patch("services.embeddings.embeddings_available", return_value=False):
            assert _run_embed_phase() == self.NADA
        encode.assert_not_called()


def test_run_trocea_y_embebe_en_la_misma_pasada(repo, encode, fetch):
    sembrar_documento("EXP-R1")
    _extraido(repo, "EXP-R2")

    resultado = run()

    assert resultado["fetch"]["extracted"] == 1
    assert resultado["chunk"]["documentos_procesados"] == 1
    assert resultado["embed"]["documentos_procesados"] == 1


def test_run_toma_de_settings_el_lote_y_el_tope_de_cada_fase(monkeypatch):
    """El ``workflow_dispatch`` de pliegos.yml los cambia sin tocar código."""
    esperado = {}
    for i, (fase, ajuste, con_tope) in enumerate(
        (
            ("fetch", "PLIEGO_FETCH", True),
            ("chunk", "PLIEGO_CHUNK", True),
            ("embed", "PLIEGO_EMBED", True),
            ("facts", "PLIEGO_FACTS", True),
            ("tech_signal", "PLIEGO_TECH_SIGNAL", True),
            ("resumen_pregen", "RESUMEN_PREGEN", False),
            ("actas", "PLIEGO_ACTAS", True),
            ("relectura", "PLIEGO_RELECTURA", True),
        ),
        start=2,
    ):
        monkeypatch.setattr(settings, f"{ajuste}_BATCH", i)
        esperado[fase] = {"limit": i}
        if con_tope:
            monkeypatch.setattr(settings, f"{ajuste}_MAX_SECONDS", i * 100)
            esperado[fase]["max_seconds"] = i * 100
    # Las tres colas de pliegos comparten las reglas, leídas una sola vez.
    reglas = MagicMock(side_effect=[["R"]])
    monkeypatch.setattr(documentos_embeddings, "_abiertas_que_casan_reglas", reglas)
    for fase in ("fetch", "chunk", "facts"):
        esperado[fase]["casan_regla"] = ["R"]
    # Sin argumentos: no lee documentos, solo rellena vectores.
    esperado["memoria_organizacion"] = {}
    for fase in esperado.keys() - {"relectura"}:
        # Cada fase sustituida devuelve los argumentos con los que la llamaron.
        monkeypatch.setattr(documentos_embeddings, f"_run_{fase}_phase", lambda **kw: kw)
    # La relectura es la fase de fichas otra vez, con su propio tope.
    esperado["relectura"]["relectura"] = True
    monkeypatch.setattr("services.modelos_llm.segundo_lector", lambda *_: "otro/modelo")
    monkeypatch.setattr(documentos_embeddings, "_run_calidad_phase", lambda: None)

    assert run() == {**esperado, "calidad_fichas": None}
