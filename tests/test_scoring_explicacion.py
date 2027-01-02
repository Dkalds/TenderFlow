"""F1.3 — la explicación del score en lenguaje claro.

Lo que más importa: **cada número** de una frase se rastrea hasta el desglose o hasta una
señal (ADR-014 aplicado al texto).
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from services.analytics.scoring_explicacion import (
    FLAG_EXPLICACIONES,
    HechosDeFila,
    explicar,
)

# A mano, y no importadas, para que añadir una bandera al scoring sin darle texto rompa
# este fichero: una penalización sin texto es una penalización invisible.
FLAGS_DEL_SCORING = (
    "sin_importe",
    "sin_plazo",
    "sin_titulo",
    "sin_historico_competencia",
    "sin_prediccion",
    "sin_senal_tecnica",
    "fuera_de_rango",
    "organo_anula_frecuente",
)

_SEMANTICA = {"afinidad_metodo": "semantic_embeddings"}
_TODO_A_FAVOR: dict[str, Any] = {
    "score": 73,
    "fraccion": {
        "importe": 0.91,
        "plazo": 1.0,
        "competencia": 0.83,
        "margen": 0.7,
        "afinidad": 0.88,
        "senal_tecnica": 0.95,
    },
    "media_ofertas": 2.4,
    "baja_esperada": 0.12,
}


def _numeros(frases: list[str]) -> set[str]:
    """Todo grupo de dígitos del texto, con su decimal si lo lleva."""
    return set(re.findall(r"\d+(?:,\d+)?", " ".join(frases)))


@pytest.mark.parametrize("score", [0, 82])
def test_siempre_empieza_por_la_puntuacion(score: int) -> None:
    """Sin dimensiones ni flags queda el encabezado, nunca una lista vacía."""
    assert explicar(HechosDeFila(score=score)) == [f"Puntúa {score} sobre 100."]


@pytest.mark.parametrize(
    ("hechos", "esperado"),
    [
        ({"fraccion": {"importe": 0.9}}, "tramo alto"),
        ({"fraccion": {"importe": 0.1}}, "tramo bajo"),
        ({"fraccion": {"plazo": 1.0}}, "cómodo"),
        ({"fraccion": {"plazo": 0.5}}, "justo"),
        ({"fraccion": {"plazo": 0.0}}, "vencido"),
        ({"media_ofertas": 1.5}, "Poca competencia"),
        ({"media_ofertas": 4.0}, "Competencia media"),
        ({"media_ofertas": 8.0}, "Mucha competencia"),
        # Sin redondeos de conveniencia, y sin arrastrar «,0» en los enteros.
        ({"media_ofertas": 2.4}, " 2,4 ofertas"),
        ({"media_ofertas": 2.0}, " 2 ofertas"),
        (
            {"baja_esperada": 0.12, "margen_origen": "baseline"},
            "Baja media del 12 % según el histórico del CPV.",
        ),
        (
            {"baja_esperada": 0.30, "margen_origen": "baseline"},
            "Baja media del 30 % según el histórico del CPV: margen apretado.",
        ),
        ({"fraccion": {"afinidad": 0.9}, **_SEMANTICA}, "similitud semántica"),
        (
            {"fraccion": {"afinidad": 0.9}, "afinidad_metodo": "keyword_cpv_fallback"},
            "coincidencia de palabras y CPV",
        ),
        ({"fraccion": {"senal_tecnica": 0.9}}, "confirmada en los pliegos"),
        ({"fraccion": {"senal_tecnica": 0.1}}, "Evidencia débil"),
    ],
)
def test_cada_dimension_se_dice_con_sus_palabras(hechos: dict[str, Any], esperado: str) -> None:
    (_encabezado, frase) = explicar(HechosDeFila(score=50, **hechos))
    assert esperado in frase


@pytest.mark.parametrize(
    "hechos",
    [
        pytest.param({"fraccion": {"importe": 0.45}}, id="ni_alto_ni_bajo"),
        pytest.param({"media_ofertas": None}, id="competencia_sin_dato"),
        # La mediana del modelo no basta para decir que bajará mucho ni poco.
        pytest.param({"baja_esperada": 0.02, "margen_origen": "modelo"}, id="baja_escasa_estimada"),
        pytest.param({"baja_esperada": 0.30, "margen_origen": "modelo"}, id="baja_alta_estimada"),
        # «No se pudo medir» no es «no encaja».
        pytest.param(
            {"fraccion": {"afinidad": 0.9}, "afinidad_metodo": "unavailable"},
            id="afinidad_sin_metodo",
        ),
        pytest.param({"risk_flags": ("bandera_del_futuro",)}, id="flag_sin_texto"),
    ],
)
def test_lo_que_no_se_sabe_no_se_afirma(hechos: dict[str, Any]) -> None:
    assert explicar(HechosDeFila(score=50, **hechos)) == ["Puntúa 50 sobre 100."]


@pytest.mark.parametrize("flag", FLAGS_DEL_SCORING)
def test_toda_bandera_tiene_frase_y_sin_cifras(flag: str) -> None:
    frase = FLAG_EXPLICACIONES[flag]
    assert explicar(HechosDeFila(score=50, risk_flags=(flag,)))[1:] == [frase]
    assert _numeros([frase]) == set()


def test_la_neutralidad_se_dice_no_se_disimula() -> None:
    assert "neutral" in FLAG_EXPLICACIONES["sin_importe"]


def test_los_huecos_van_tras_las_razones_y_en_el_orden_del_scoring() -> None:
    huecos = ("sin_plazo", "sin_importe")
    frases = explicar(
        HechosDeFila(score=70, fraccion={"importe": 0.9}, media_ofertas=1.5, risk_flags=huecos)
    )
    assert "tramo alto" in frases[1]
    assert frases[-2:] == [FLAG_EXPLICACIONES[flag] for flag in huecos]


@pytest.mark.parametrize(
    "margen_origen", ["modelo", "baseline", "mixto", "sin_predicciones", "desconocido"]
)
@pytest.mark.parametrize(
    "afinidad_metodo", ["semantic_embeddings", "keyword_cpv_fallback", "unavailable"]
)
def test_ningun_numero_sin_origen_declarado(margen_origen: str, afinidad_metodo: str) -> None:
    hechos = HechosDeFila(
        **_TODO_A_FAVOR, margen_origen=margen_origen, afinidad_metodo=afinidad_metodo
    )
    # El score, el 100 de la escala, la media de ofertas y, si es del histórico, la baja.
    historico = margen_origen in ("baseline", "sin_predicciones")
    assert _numeros(explicar(hechos)) == {"73", "100", "2,4"} | ({"12"} if historico else set())


def test_forma_de_las_frases() -> None:
    """Cabe en una tarjeta: el encabezado y como mucho una frase por dimensión."""
    completa = {**_TODO_A_FAVOR, "margen_origen": "modelo", **_SEMANTICA}
    assert len(explicar(HechosDeFila(**completa))) <= 7

    frases = explicar(HechosDeFila(**completa, risk_flags=FLAGS_DEL_SCORING))
    assert all(f.endswith(".") for f in frases), frases
    assert len(frases) == len(set(frases))
