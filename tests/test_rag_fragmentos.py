"""``fragmentos_de_pliego``: ranking y mezcla de chunks con repositorios falsos."""

from __future__ import annotations

from typing import Any

import pytest

from services.rag import fragmentos as modulo
from services.rag.fragmentos import Fragmento, fragmentos_de_pliego


def _chunk(doc: int, idx: int, texto: str, **extra: Any) -> dict[str, Any]:
    return {
        "documento_id": doc,
        "tipo": "legal",
        "filename": f"pliego-{doc}.pdf",
        "chunk_index": idx,
        "texto": texto,
        "page_number": idx + 1,
        **extra,
    }


class _DocumentosFalso:
    def __init__(self) -> None:
        self.chunks: dict[str, list[dict[str, Any]]] = {}

    def list_chunks_by_licitacion(
        self, licitacion_id: str, limit: int = 200
    ) -> list[dict[str, Any]]:
        return self.chunks.get(licitacion_id, [])

    def search_chunks_fts(self, *_a: object, **_kw: object) -> list[dict[str, Any]]:
        return []


class _LicitacionesFalso:
    def __init__(self) -> None:
        self.ids: list[str] = []
        self.solo_con = ""
        self.llamadas: list[tuple[str, int]] = []

    def search_fts_docs(
        self, query: str, *, limit: int = 20, ambito: object = None
    ) -> list[dict[str, Any]]:
        self.llamadas.append((query, limit))
        return [{"id_externo": i} for i in self.ids[:limit] if self.solo_con in query]


@pytest.fixture
def docs(monkeypatch: pytest.MonkeyPatch) -> _DocumentosFalso:
    doble = _DocumentosFalso()
    monkeypatch.setattr(modulo, "_repo_documentos", lambda: doble)
    return doble


@pytest.fixture(autouse=True)
def lics(monkeypatch: pytest.MonkeyPatch, docs: _DocumentosFalso) -> _LicitacionesFalso:
    # Ranking determinista: solapamiento de palabras, sin cargar el modelo.
    monkeypatch.setattr("services.embeddings.embeddings_available", lambda: False)
    doble = _LicitacionesFalso()
    monkeypatch.setattr(modulo, "_repo_licitaciones", lambda: doble)
    return doble


def test_fragmentos_con_expediente_ordena_por_pregunta(docs: _DocumentosFalso) -> None:
    docs.chunks["EXP-1"] = [
        _chunk(1, 0, "Objeto del contrato y plazo de ejecución"),
        _chunk(1, 1, "Requisitos de solvencia económica y técnica del licitador"),
        _chunk(1, 2, "Penalidades por incumplimiento"),
    ]
    res = fragmentos_de_pliego("solvencia técnica", id_externo="EXP-1", limite=3).fragmentos
    assert len(res) == 3
    assert isinstance(res[0], Fragmento)
    assert "solvencia" in res[0].texto
    assert (res[0].id_externo, res[0].documento) == ("EXP-1", "pliego-1.pdf")
    assert (res[0].tipo, res[0].pagina) == ("legal", 2)


def test_fragmentos_sin_expediente_mezcla_y_respeta_limite(
    docs: _DocumentosFalso, lics: _LicitacionesFalso
) -> None:
    for n, i in enumerate("ABC"):
        docs.chunks[i] = [_chunk(n, k, f"texto {i} {k} solvencia") for k in range(6)]
    lics.ids = [*"ABCDEF"]
    res = fragmentos_de_pliego("solvencia", limite=10).fragmentos
    assert len(res) == 10
    assert lics.llamadas == [("solvencia", 5)]
    # Mezcla por rango: los tres expedientes aportan antes de que ninguno aporte su 4.º chunk.
    assert {f.id_externo for f in res[:3]} == {*"ABC"}


@pytest.mark.parametrize("id_externo", ["NADA", None])
def test_fragmentos_sin_chunks_devuelve_lista_vacia(
    lics: _LicitacionesFalso, id_externo: str | None
) -> None:
    lics.ids = ["A"]
    assert fragmentos_de_pliego("lo que sea", id_externo=id_externo).fragmentos == []


def test_fragmentos_sin_coincidencia_completa_reintenta_con_cualquier_termino(
    docs: _DocumentosFalso, lics: _LicitacionesFalso
) -> None:
    docs.chunks["A"] = [_chunk(1, 0, "penalidades por retraso")]
    lics.ids, lics.solo_con = ["A"], " or "

    res = fragmentos_de_pliego("penalidades por retraso en la entrega", limite=3).fragmentos

    assert [f.id_externo for f in res] == ["A"]
    (primera, _), (segunda, _) = lics.llamadas
    assert primera == "penalidades por retraso en la entrega"
    assert set(segunda.split(" or ")) == {"penalidades", "retraso", "entrega"}


def test_fragmentos_con_una_sola_palabra_clave_no_reintenta(lics: _LicitacionesFalso) -> None:
    assert fragmentos_de_pliego("penalidades").fragmentos == []
    assert len(lics.llamadas) == 1


def test_fragmentos_recorta_el_texto_a_1500_e_ignora_los_vacios(docs: _DocumentosFalso) -> None:
    docs.chunks["EXP-1"] = [_chunk(1, 0, "   "), _chunk(1, 1, "solvencia " * 400)]
    [fragmento] = fragmentos_de_pliego("solvencia", id_externo="EXP-1").fragmentos
    assert len(fragmento.texto) == 1500


def test_fragmentos_prioriza_fts_directo_sobre_documento_chunks(
    monkeypatch: pytest.MonkeyPatch, lics: _LicitacionesFalso
) -> None:
    """Sin id_externo, busca directamente en documento_chunks sin depender del título del anuncio."""
    primero = _chunk(1, 0, "Penalidad del 10% por retraso", licitacion_id="EXP-P1")
    segundo = _chunk(2, 0, "Cláusula de retraso grave", licitacion_id="EXP-P2")
    consultas: list[tuple[str, str | None, int]] = []

    class _DocsConFts(_DocumentosFalso):
        def search_chunks_fts(
            self,
            query: str,
            *,
            licitacion_id: str | None = None,
            limit: int = 20,
            ambito: object = None,
        ) -> list[dict[str, Any]]:
            consultas.append((query, licitacion_id, limit))
            return [primero, segundo] if " or " in query else [primero]

    monkeypatch.setattr(modulo, "_repo_documentos", _DocsConFts)

    res = fragmentos_de_pliego("penalidad por retraso", limite=5).fragmentos

    assert [f.id_externo for f in res] == ["EXP-P1", "EXP-P2"]
    assert lics.llamadas == []  # no necesitó caer a búsqueda por anuncio
    assert consultas[0] == ("penalidad por retraso", None, 5)
    assert " or " in consultas[1][0]
