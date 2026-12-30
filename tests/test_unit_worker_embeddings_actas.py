"""El handler de embeddings por expediente no trocea ni embebe las actas.

El acta de la mesa no es pliego (spec de las puntuaciones del acta, §3.3). Sin BD:
el repositorio y el motor de embeddings van parchados.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from config.settings import settings
from db.repositories.documentos import TIPO_ACTA
from scheduler.worker import ejecutar_embeddings_expediente


def _ejecutar(*tipos: str) -> tuple[dict[str, object], MagicMock]:
    """El handler sobre un documento extraído de cada tipo, con ids desde el 1."""
    repo = MagicMock()
    repo.list_by_licitacion.return_value = [
        {"id": i, "tipo": tipo, "status": "extracted"} for i, tipo in enumerate(tipos, start=1)
    ]
    repo.count_chunks.return_value = 0
    repo.get.side_effect = lambda documento_id: {"texto": f"texto {documento_id}"}
    repo.replace_chunks.side_effect = lambda _documento_id, trozos, _embeddings, **_: len(trozos)
    repo.inicios_de_pagina.return_value = [(0, 7)]
    with (
        patch("db.repositories.documentos.DocumentosRepository", return_value=repo),
        patch("services.embeddings.embeddings_masivos_disponibles", return_value=True),
        patch("services.embeddings.encode_texts", return_value=[[0.1]]),
        patch("services.rag.chunking.chunk_text_with_offsets", return_value=[("trozo", 0)]),
    ):
        resultado = ejecutar_embeddings_expediente(MagicMock(payload={"licitacion_id": "EXP-1"}))
    return dict(resultado), repo


@pytest.mark.parametrize(
    ("tipos", "troceados"),
    [(["legal", TIPO_ACTA, "technical"], [1, 3]), ([TIPO_ACTA], [])],
    ids=["entre-pliegos", "solo-actas"],
)
def test_el_handler_de_embeddings_no_trocea_actas(tipos, troceados):
    resultado, repo = _ejecutar(*tipos)

    assert [llamada.args[0] for llamada in repo.replace_chunks.call_args_list] == troceados
    n = len(troceados)
    assert resultado == {"licitacion_id": "EXP-1", "documentos": n, "chunks": n}


def test_el_handler_guarda_la_pagina_y_la_version_del_vector():
    """Sin ellas, embeber a demanda lo ya troceado borraba las páginas de sus citas."""
    _, repo = _ejecutar("legal")

    guardado = repo.replace_chunks.call_args.kwargs
    assert guardado["paginas"] == [7]
    assert guardado["embedding_model"] == settings.EMBEDDING_MODEL
    assert guardado["embedding_version"] == settings.EMBEDDING_VERSION


def test_un_documento_que_falla_deja_el_job_para_reintento():
    with (
        patch("scheduler.jobs.documentos_embeddings._paginas_del_documento", side_effect=OSError),
        pytest.raises(RuntimeError, match="1 documentos"),
    ):
        _ejecutar("legal")
