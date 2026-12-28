"""``scripts/eval_rag_generation.py`` (``make eval-llm``), sin LLM real ni red.

Emula la recuperación sobre el propio golden set y arranca con ``DATABASE_URL``
vacía: antes sembraba las licitaciones falsas en la base que dijera el entorno.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

import scripts.eval_rag_generation as eval_rag
from tests.eval_comun import fijar_database_url, prohibir_conexiones


def test_no_abre_conexiones_aunque_el_entorno_apunte_a_produccion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import db.connection as conexion

    fijar_database_url(monkeypatch)
    intentos = prohibir_conexiones(monkeypatch)
    urls: list[str] = []

    def _llm_falso(*_args: object, **_: object) -> Iterator[str]:
        urls.append(conexion._database_url())
        yield "respuesta simulada"

    monkeypatch.setattr("llm.client.stream_llm_response", _llm_falso)
    golden = eval_rag._load_golden_set()

    assert eval_rag.main(["--limit", str(len(golden))]) == 0

    assert intentos == []
    # La URL de producción no llega a ninguna pregunta: se vació antes de la primera.
    assert urls == [""] * len(golden)


def test_la_recuperacion_emulada_mete_la_licitacion_esperada_en_el_contexto() -> None:
    """Sin la licitación correcta en el contexto, la respuesta no mide al modelo."""
    golden = eval_rag._load_golden_set()
    corpus = eval_rag._corpus(golden)

    for entry in golden:
        docs = eval_rag._recuperar(entry["question"], corpus, eval_rag._TOP_K)
        ids = [d["id_externo"] for d in docs]
        assert len(ids) <= eval_rag._TOP_K
        assert set(entry["expected_ids"]) & set(ids), f"{entry['question']!r} -> {ids}"


def test_citas_de_expediente_separa_las_del_contexto_de_las_ajenas() -> None:
    docs = [{"id_externo": "EVAL-001"}, {"id_externo": "EVAL-008"}]
    texto = (
        "El Ayuntamiento licita [EVAL-001] ([doc:3 p.2]). EVAL-008 va sin corchetes, "
        "y [EXP-2024-001] y [EVAL-020] no estaban en el contexto. [Nota] y [1] no son ids."
    )

    citados, ajenos = eval_rag._citas_de_expediente(texto, docs)

    # Sin corchetes no hay cita; el marcador de pliego, `[Nota]` y `[1]` no son ids.
    assert citados == {"EVAL-001"}
    assert ajenos == ["EVAL-020", "EXP-2024-001"]


def test_el_resumen_cuenta_el_expediente_esperado_los_ajenos_vacias_y_errores(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fijar_database_url(monkeypatch, "")
    # Una respuesta por pregunta del golden set, en orden: EVAL-001, 002, 003 y 004.
    respuestas: Iterator[Any] = iter(
        [
            ["El proyecto Fénix es [EVAL-001], del Ayuntamiento de Zaragoza."],
            [],
            ["Puede ser [EVAL-020] o [EXP-2024-001]."],
            RuntimeError("503 Service temporarily overloaded"),
        ]
    )

    def _llm_falso(*_args: object, **_: object) -> Iterator[str]:
        respuesta = next(respuestas)
        if isinstance(respuesta, Exception):
            raise respuesta
        yield from respuesta

    monkeypatch.setattr("llm.client.stream_llm_response", _llm_falso)

    assert eval_rag.main(["--limit", "4"]) == 0

    assert (
        "Expedientes: el esperado se cita en 1/4 preguntas; 2 id/s ajeno/s al contexto; "
        "1 respuesta/s vacía/s; 1 pregunta/s con error."
    ) in capsys.readouterr().out
