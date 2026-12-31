"""El campo ``source`` de /search/semantic y la fusión que hay detrás, sin BD.

La fusión sobre ``documento_chunks`` vive en ``tests/test_search_semantic_hybrid.py``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

import services.investigador.busqueda as busqueda
from api.routes.search import SemanticHit, SemanticSearchResponse
from db.search_backend import fusion_weights
from services.investigador.busqueda import (
    FUENTE_FUSION,
    FUENTE_LITERAL,
    FUENTE_TEXTO,
    FUENTES,
    Resultado,
    combinar,
)

_SOURCE_LABEL_TS = (
    Path(__file__).resolve().parents[1]
    / "web/src/app/(dashboard)/investigador/_lib/source-label.ts"
)


@pytest.mark.parametrize("tabla", ["SOURCE_LABELS", "SOURCE_HINTS"])
def test_la_ui_etiqueta_exactamente_las_fuentes_del_backend(tabla: str) -> None:
    ts = _SOURCE_LABEL_TS.read_text(encoding="utf-8")
    cuerpo = re.search(rf"export const {tabla}[^=]*=\s*{{(.*?)}};", ts, re.DOTALL)
    assert cuerpo, f"No se encontró {tabla} en source-label.ts"
    claves = re.findall(r"^\s*([a-z_]+):", cuerpo.group(1), re.MULTILINE)
    assert set(claves) == set(FUENTES)


def test_openapi_describe_todas_las_fuentes() -> None:
    desc = SemanticSearchResponse.model_fields["source"].description or ""
    assert all(fuente in desc for fuente in FUENTES)


@pytest.mark.parametrize(
    ("alpha", "pesos"),
    [
        # Multiplicar por 1.0 es exacto: el ranking de /ask no se mueve ni un ULP.
        (None, (1.0, 1.0)),
        (0.5, (1.0, 1.0)),
        (0.0, (2.0, 0.0)),
        (1.0, (0.0, 2.0)),
        (0.9, pytest.approx((0.2, 1.8))),
    ],
)
def test_fusion_weights(alpha: float | None, pesos: tuple[float, float]) -> None:
    assert fusion_weights(alpha) == pesos


@pytest.mark.parametrize("alpha", [-0.1, 1.1, 2.0])
def test_un_alpha_fuera_de_rango_es_error(alpha: float) -> None:
    with pytest.raises(ValueError):
        fusion_weights(alpha)


# ── combinar: la fusión completa la lista del texto, no la sustituye ─────────


def _doc(id_externo: str, rrf: float = 0.03, texto: str = "fragmento del pliego") -> dict[str, Any]:
    chunks = [{"chunk_id": 1, "chunk_index": 0, "texto": texto}]
    return {"id_externo": id_externo, "rrf_score": rrf, "chunks": chunks}


def _hit(id_externo: str, *ausentes: str) -> dict[str, Any]:
    return {
        "id_externo": id_externo,
        "fecha_limite": "2026-11-30T14:00:00",
        "coincide_en": ["anuncio"],
        "terminos_ausentes": list(ausentes),
        "score": 0.5 if ausentes else 1.0,
        "pasaje": None,
    }


@pytest.fixture(autouse=True)
def pedidas(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """``anuncios_por_id`` sin BD: todo existe menos «BORRADO». Devuelve lo que se le pide."""
    pedidas: list[list[str]] = []
    vacias = dict.fromkeys(SemanticHit.model_fields)

    def _por_id(ids: list[str], _ambito: object) -> dict[str, dict[str, Any]]:
        pedidas.append(list(ids))
        return {
            i: {**vacias, "id_externo": i, "titulo": "T", "fecha_limite": "2026-12-01"}
            for i in ids
            if i != "BORRADO"
        }

    monkeypatch.setattr(busqueda.repo, "anuncios_por_id", _por_id)
    return pedidas


@pytest.mark.parametrize(
    ("texto", "fuente", "nuevo", "ids", "resultante"),
    [
        pytest.param(
            [_hit("A"), _hit("P", "sap")],
            FUENTE_TEXTO,
            "N",
            ["A", "P", "N"],
            FUENTE_FUSION,
            id="tras lo parcial",
        ),
        pytest.param(
            [_hit("L")],
            FUENTE_LITERAL,
            "N",
            ["L", "N"],
            FUENTE_FUSION,
            id="tras una subcadena",
        ),
        pytest.param(
            [_hit("A")],
            FUENTE_TEXTO,
            "BORRADO",
            ["A"],
            FUENTE_TEXTO,
            id="ya no existe: no se inventa",
        ),
    ],
)
def test_donde_va_lo_que_trae_la_fusion(
    texto: list[dict[str, Any]], fuente: str, nuevo: str, ids: list[str], resultante: str
) -> None:
    res = combinar(Resultado(texto, fuente), [_doc(nuevo)], 10)

    assert [h["id_externo"] for h in res.hits] == ids
    assert res.fuente == resultante


def test_lo_parecido_no_echa_de_la_pagina_lo_que_casa_en_parte() -> None:
    """Con diez parecidos delante, «soporte en youtrack» no enseñaba el de Youtrack."""
    por_texto = Resultado([_hit(f"P{i}", "sap") for i in range(10)], FUENTE_TEXTO)

    # Y si no cabe ninguno, la respuesta no dice que los lleve.
    assert combinar(por_texto, [_doc(f"N{i}") for i in range(10)], 10) is por_texto


def test_lo_que_solo_trae_la_fusion_dice_por_que_y_trae_su_plazo() -> None:
    fusion = [_doc("N", texto="  mantenimiento\n del ERP  ")]
    (hit,) = combinar(Resultado([], FUENTE_TEXTO), fusion, 10).hits

    assert "rrf_score" not in hit
    # El fragmento que lo trajo es lo que ``/ask`` puede citar de él.
    assert [c["texto"] for c in hit["chunks"]] == ["  mantenimiento\n del ERP  "]
    publicado = SemanticHit.model_validate(hit)
    assert publicado.coincide_en == ["significado"]
    assert publicado.fecha_limite == "2026-12-01"
    assert publicado.pasaje is not None
    assert [t.model_dump() for t in publicado.pasaje.tramos] == [
        {"texto": "mantenimiento del ERP", "resaltado": False}
    ]


def test_lo_que_casa_por_texto_y_por_significado_lo_dice_sin_moverse(
    pedidas: list[list[str]],
) -> None:
    res = combinar(Resultado([_hit("A"), _hit("B")], FUENTE_TEXTO), [_doc("B")], 10)

    assert [h["id_externo"] for h in res.hits] == ["A", "B"]
    assert res.hits[1]["coincide_en"] == ["anuncio", "significado"]
    assert res.hits[1]["fecha_limite"] == "2026-11-30T14:00:00"
    assert pedidas == []  # nada nuevo que leer de la BD
    assert res.fuente == FUENTE_FUSION


@pytest.mark.parametrize(
    ("fusion", "scores"), [((0.04, 0.02), [1.0, 0.5]), ((0.0,), [0.0])], ids=["mejor", "todos-cero"]
)
def test_el_score_de_lo_nuevo_se_escala_al_mejor_de_la_fusion(
    fusion: tuple[float, ...], scores: list[float]
) -> None:
    docs = [_doc(f"N{i}", rrf) for i, rrf in enumerate(fusion)]
    assert [h["score"] for h in combinar(Resultado([], FUENTE_TEXTO), docs, 10).hits] == scores


@pytest.mark.parametrize(
    "fusion",
    [
        pytest.param([], id="sin fusión"),
        # Sin fragmento no vino de la lista vectorial: lo léxico ya lo ordena el
        # motor de texto, y llamarlo «parecido» sería mentir.
        pytest.param(
            [{"id_externo": i, "rrf_score": 0.03, "chunks": []} for i in ("X", "A")],
            id="solo por su lado léxico",
        ),
    ],
)
def test_sin_significado_la_lista_del_texto_queda_igual(
    fusion: list[dict[str, Any]], pedidas: list[list[str]]
) -> None:
    original = Resultado([_hit("A")], FUENTE_TEXTO)

    assert combinar(original, fusion, 10) is original
    assert pedidas == []
