"""``services/analytics/affinity``: similitud por CPV, por texto y topes de keywords."""

from __future__ import annotations

from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from api.routes.me import UserProfileBody
from services.analytics.affinity import (
    MAX_KEYWORDS_AFINIDAD,
    MAX_LONGITUD_KEYWORD,
    _cpv_similarity,
    build_portfolio,
    score_affinity_batch,
)


@pytest.mark.parametrize(
    ("licitacion", "perfil", "esperado"),
    [
        # Raíz de división: es lo que sugiere el campo de «Mi perfil».
        ("72267000", "72000000", 0.8),
        ("72500000", "72000000", 0.8),
        ("48800000", "72000000", 0.0),
        # Grupo: cubre sus clases, no el resto de la división.
        ("72267000", "72200000", 0.8),
        ("72500000", "72200000", 0.0),
        ("72000000", "72000000", 1.0),
        ("72267000", "72267000", 1.0),
        ("72262000", "72267000", 0.8),
        ("72262000", "7226", 0.8),
        ("72212000", "72267000", 0.0),
        # El cero de «30» y «90» es parte de la división, no relleno.
        ("30200000", "30000000", 0.8),
        ("39160000", "30000000", 0.0),
        ("03100000", "03000000", 0.8),
        # Sin CPV no hay nada que comparar.
        (None, "72000000", 0.0),
        ("", "72000000", 0.0),
    ],
)
def test_similitud_por_nivel(licitacion: str | None, perfil: str, esperado: float) -> None:
    assert _cpv_similarity(licitacion, (perfil,)) == esperado


def test_gana_el_mejor_de_varios_y_sin_cpvs_no_hay_similitud() -> None:
    assert _cpv_similarity("72267000", ("72000000", "72267000")) == 1.0
    assert _cpv_similarity("72267000", ()) == 0.0


# ── Puntuación ──────────────────────────────────────────────────────────────


def test_affinity_uses_embeddings_in_one_batch() -> None:
    candidates = pd.DataFrame(
        [
            {"id_externo": "SEM", "titulo": "Conversión de plataforma empresarial"},
            {"id_externo": "OTHER", "titulo": "Servicio de jardinería"},
        ]
    )
    # portfolio, SEM y OTHER: vectores normalizados y deterministas.
    vectors = np.asarray([[1.0, 0.0], [0.9, 0.1], [0.0, 1.0]])

    with (
        patch("services.embeddings.embeddings_available", return_value=True),
        patch("services.embeddings.encode_texts", return_value=vectors) as encode,
    ):
        result = score_affinity_batch(candidates, build_portfolio(keywords=["migración de ERP"]))

    assert result.method == "semantic_embeddings"
    assert result.scores["SEM"] > result.scores["OTHER"]
    encode.assert_called_once()
    assert len(encode.call_args.args[0]) == 3


@pytest.mark.parametrize(
    ("perfil", "licitacion", "esperado"),
    [
        pytest.param(
            {"keywords": ["consultoría", "soporte"], "cpvs": ["72000000"]},
            {"titulo": "Consultoría y soporte de aplicaciones", "cpv": "48000000"},
            0.666667,
            id="dos_keywords",
        ),
        pytest.param(
            {"keywords": ["consultoría", "soporte"], "cpvs": ["72000000"]},
            {"titulo": "Texto sin match", "cpv": "72009999"},
            0.8,
            id="cpv",
        ),
        pytest.param(
            {"keywords": ["sap", "erp"]},
            {"titulo": "Renovación de pasaportes y superposición de capas"},
            0.0,
            id="no_casa_dentro_de_otra_palabra",
        ),
        pytest.param(
            {"keywords": ["sap", "erp"]},
            {"titulo": "Mantenimiento SAP y del ERP corporativo"},
            0.666667,
            id="palabras_enteras",
        ),
        # El título de un pliego rara vez nombra la tecnología.
        pytest.param(
            {"keywords": ["sap"]},
            {
                "titulo": "Mantenimiento del sistema de gestión económica",
                "descripcion": "Incluye el soporte de los módulos SAP del ayuntamiento.",
            },
            0.333333,
            id="tambien_mira_la_descripcion",
        ),
        # Repetir una palabra no es tener más afinidad; son 3 keywords para saturar.
        pytest.param(
            {"keywords": ["sap"]},
            {"titulo": "SAP SAP SAP SAP", "descripcion": "SAP"},
            0.333333,
            id="cuenta_keywords_distintas",
        ),
    ],
)
def test_sin_embeddings_puntua_por_keywords_y_cpv(
    perfil: dict[str, list[str]], licitacion: dict[str, str], esperado: float
) -> None:
    candidatas = pd.DataFrame([{"id_externo": "X", **licitacion}])
    with patch("services.embeddings.embeddings_available", return_value=False):
        result = score_affinity_batch(candidatas, build_portfolio(**perfil))

    assert result.method == "keyword_cpv_fallback"
    assert result.scores == {"X": esperado}


def test_affinity_without_explicit_portfolio_is_unavailable() -> None:
    result = score_affinity_batch(
        pd.DataFrame([{"id_externo": "X", "titulo": "SAP"}]), build_portfolio()
    )
    assert result.method == "unavailable"
    assert result.scores == {}


# ── Tope de keywords: van en una sola alternancia sobre todas las candidatas ──


@pytest.mark.parametrize("keywords", [None, [], [f"kw{i}" for i in range(MAX_KEYWORDS_AFINIDAD)]])
def test_el_perfil_acepta_hasta_el_tope(keywords: list[str] | None) -> None:
    assert UserProfileBody(afinidad_keywords=keywords).afinidad_keywords == keywords


@pytest.mark.parametrize(
    ("keywords", "motivo"),
    [
        (["sap"] * (MAX_KEYWORDS_AFINIDAD + 1), "Máximo 50 keywords"),
        (["x" * (MAX_LONGITUD_KEYWORD + 1)], "60 caracteres"),
    ],
    ids=["demasiadas", "demasiado_larga"],
)
def test_el_perfil_rechaza_lo_que_pasa_del_tope(keywords: list[str], motivo: str) -> None:
    with pytest.raises(ValidationError, match=motivo):
        UserProfileBody(afinidad_keywords=keywords)


def test_el_portfolio_acota_lo_que_ya_estaba_guardado() -> None:
    """Un perfil guardado antes del tope no pasó por el validador; las largas no cuentan."""
    largas = ["x" * (MAX_LONGITUD_KEYWORD + 1)] * 10
    guardadas = [f"kw{i}" for i in range(5_000)]

    portfolio = build_portfolio(keywords=[*largas, *guardadas])

    assert portfolio.keywords == tuple(guardadas[:MAX_KEYWORDS_AFINIDAD])
