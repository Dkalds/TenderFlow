"""``/ask`` con varios expedientes, sin BD: contrato, reparto del contexto y declaración."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from api.routes._ask_contexto import _prepare_ask_context, _presupuesto_por_expediente
from api.routes._ask_schemas import AskRequest
from llm.prompts import (
    build_context_block,
    build_system_prompt,
    context_chars_for,
    excerpt_chars_for,
    prompt_version,
)
from services.rag.citas import evento_sources


class TestContrato:
    @pytest.mark.parametrize(
        ("cuerpo", "expedientes"),
        [
            ({"id_externo": "A"}, ["A"]),
            ({}, []),
            ({"id_externo": "A", "ids_externos": ["B", " A ", "C"]}, ["A", "B", "C"]),
            ({"ids_externos": ["", "B"]}, ["B"]),
        ],
    )
    def test_combina_y_deduplica_en_orden(
        self, cuerpo: dict[str, Any], expedientes: list[str]
    ) -> None:
        assert AskRequest(question="¿plazo?", **cuerpo).expedientes() == expedientes

    @pytest.mark.parametrize(
        "cuerpo",
        [
            {"ids_externos": ["A", "B", "C", "D"]},
            {"id_externo": "Z", "ids_externos": ["A", "B", "C"]},
        ],
    )
    def test_como_mucho_tres(self, cuerpo: dict[str, Any]) -> None:
        with pytest.raises(ValidationError):
            AskRequest(question="¿plazo?", **cuerpo)


class TestPresupuesto:
    @pytest.mark.parametrize("n", [2, 3])
    def test_caben_todos_en_el_contexto(self, n: int) -> None:
        max_chars, max_chunks = _presupuesto_por_expediente(n)
        por_anuncio = excerpt_chars_for("comparacion") + 600
        assert n * (max_chars + por_anuncio) <= context_chars_for("comparacion")
        assert max_chunks >= 3

    def test_con_mas_expedientes_toca_menos_a_cada_uno(self) -> None:
        assert _presupuesto_por_expediente(3)[0] < _presupuesto_por_expediente(2)[0]


def _ctx(id_externo: str, *, n_chunks: int = 2, truncated: bool = False) -> dict[str, Any]:
    return {
        "detail": {
            "titulo": f"Contrato {id_externo}",
            "organo_contratacion": "Órgano",
            "descripcion": "x" * 5000,
        },
        "documentos": [],
        "chunks": [
            {
                "documento_id": ord(id_externo[0]) * 100 + i,
                "page_number": i + 1,
                "chunk_index": i,
                "texto": "t" * 900,
            }
            for i in range(n_chunks)
        ],
        "has_pliego_text": n_chunks > 0,
        "truncated": truncated,
    }


def _preparar(ids: list[str], existen: str, truncado: str = "") -> tuple[Any, MagicMock]:
    """Prepara el contexto de ``ids``; solo hay ficha para los de ``existen``."""

    def _build(id_externo: str, _q: str, **_kw: object) -> Any:
        if id_externo in existen:
            return _ctx(id_externo, truncated=id_externo == truncado)
        return None

    with (
        patch("services.rag.context.build_licitacion_context", side_effect=_build) as build,
        patch("api.routes._ask_contexto._retrieve_docs", return_value=[]),
    ):
        return _prepare_ask_context(AskRequest(question="¿plazo?", ids_externos=ids)), build


class TestContexto:
    def test_tres_expedientes_son_una_comparacion(self) -> None:
        (docs, mode, declarados, _fallida), build = _preparar(["A", "B", "C"], "ABC", truncado="C")

        assert mode == "comparacion"
        assert [d["id_externo"] for d in docs] == ["A", "B", "C"]
        # Cada chunk sabe de qué expediente es: es lo que deja citar por expediente.
        assert {c["id_externo"] for c in docs[2]["chunks"]} == {"C"}
        # Todos con el presupuesto repartido, no el de un expediente.
        max_chars, max_chunks = _presupuesto_por_expediente(3)
        assert [c.kwargs for c in build.call_args_list] == [
            {"max_chars": max_chars, "max_chunks": max_chunks}
        ] * 3
        assert [d["truncado"] for d in declarados] == [False, False, True]
        assert all(d["encontrado"] for d in declarados)

    @pytest.mark.parametrize(
        ("ids", "existen", "modo", "encontrados"),
        [
            ("ABC", "AC", "comparacion", [True, False, True]),
            # Si solo existe uno, es una pregunta sobre ese.
            ("AB", "A", "licitacion", [True, False]),
            # Si no existe ninguno, cae al corpus.
            ("AB", "", "general", [False, False]),
        ],
    )
    def test_un_expediente_que_no_existe_se_declara(
        self, ids: str, existen: str, modo: str, encontrados: list[bool]
    ) -> None:
        (docs, mode, declarados, _fallida), _build = _preparar(list(ids), existen)

        assert mode == modo
        assert [d["id_externo"] for d in docs] == list(existen)
        assert [d["encontrado"] for d in declarados] == encontrados
        assert declarados[1] == {"id_externo": "B", "encontrado": False}

    def test_un_solo_id_en_la_lista_es_el_camino_de_siempre(self) -> None:
        (_docs, mode, declarados, _fallida), build = _preparar(["A"], "A")

        assert mode == "licitacion"
        assert declarados == []
        # Sin reparto: el presupuesto de un expediente entero.
        assert build.call_args.kwargs == {}

    def test_el_bloque_lleva_los_tres_expedientes_sin_cortar(self) -> None:
        """Lo que el reparto protege: sin él, el tercero se quedaba fuera."""
        max_chars, max_chunks = _presupuesto_por_expediente(3)
        docs = []
        for id_externo in ("A", "B", "C"):
            ctx = _ctx(id_externo, n_chunks=max_chunks)
            caben = max_chars // len(ctx["chunks"][0]["texto"])
            docs.append(
                {"id_externo": id_externo, **ctx["detail"], "chunks": ctx["chunks"][:caben]}
            )
        bloque = build_context_block(
            docs,
            [],
            max_chars=context_chars_for("comparacion"),
            excerpt_chars=excerpt_chars_for("comparacion"),
        )
        assert "[contexto truncado]" not in bloque
        assert all(f"[{i}]" in bloque for i in ("A", "B", "C"))


class TestPromptYCitas:
    def test_prompt_propio(self) -> None:
        texto = build_system_prompt("comparacion", has_corpus_context=True)
        assert "expediente" in texto and "[doc:N p.M]" in texto
        # Un ID entre paréntesis no es la cita que se pide.
        assert "titulada con su ID entre corchetes" in texto
        assert "nunca pongas el ID entre paréntesis" in texto
        assert prompt_version("comparacion") != prompt_version("licitacion")

    def test_las_citas_dicen_de_que_expediente_son(self) -> None:
        chunks = [
            {"documento_id": 10, "page_number": 1, "texto": "a", "id_externo": "A"},
            {"documento_id": 20, "page_number": 3, "texto": "b", "id_externo": "B"},
        ]
        evento = evento_sources("Uno [doc:10 p.1], otro [doc:20 p.3].", chunks)
        assert [s["id_externo"] for s in evento["sources"]] == ["A", "B"]

    def test_sin_expediente_la_clave_no_viaja(self) -> None:
        evento = evento_sources("x [doc:10]", [{"documento_id": 10, "texto": "a"}])
        assert "id_externo" not in evento["sources"][0]
