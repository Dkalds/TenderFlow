"""Qué modelo se usa en cada tarea, y cuándo se cambia."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from db.repositories.modelos_llm import ModeloEvaluado
from llm.client import DEFAULT_MODEL, FALLBACK_MODELS
from services import modelos_llm
from services.modelos_llm import degradado, elegir

_AHORA = datetime(2026, 12, 30, tzinfo=UTC)
_A, _B, _C = "nvidia/nemotron-a", "qwen/qwen-b", "google/gemma-c"


def _fila(modelo: str, medida: float | None = 0.9, **campos: object) -> ModeloEvaluado:
    base: dict[str, object] = {
        "tarea": "etiquetado",
        "estado": "apto",
        "casos": 40,
        "latencia_s": 2.0,
        "motivo": None,
        "evaluado_at": _AHORA,
    }
    return ModeloEvaluado(modelo=modelo, medida=medida, **{**base, **campos})  # type: ignore[arg-type]  # campos del test


def _titular(modelo: str, medida: float | None = 0.9, **campos: object) -> ModeloEvaluado:
    return _fila(modelo, medida, **{"titular_desde": _AHORA, "referencia": medida, **campos})


def _todos(_modelo: str) -> bool:
    return True


def _menos(*retirados: str) -> Callable[[str], bool]:
    return lambda modelo: modelo not in retirados


# ── elegir ──────────────────────────────────────────────────────────────────


def test_sin_titular_empieza_el_que_mas_acierta() -> None:
    assert elegir([_fila(_A, 0.88), _fila(_B, 0.95)], sirve=_todos) == (_B, 0.95)


@pytest.mark.parametrize("medida", [0.9, 0.925, 0.95])
def test_hasta_cinco_puntos_mas_no_cambian_al_que_ya_esta(medida: float) -> None:
    """Dos modelos parecidos se turnarían cada semana por un caso."""
    assert elegir([_fila(_B, medida, latencia_s=1.0), _titular(_A, 0.9)], sirve=_todos) is None


def test_se_cambia_por_uno_que_acierta_claramente_mas() -> None:
    assert elegir([_titular(_A, 0.9), _fila(_B, 0.975)], sirve=_todos) == (_B, 0.975)


def test_el_mejor_no_sirve_si_no_contesta() -> None:
    filas = [_titular(_A, 0.87), _fila(_B, 0.95), _fila(_C, 0.93)]
    assert elegir(filas, sirve=_menos(_B)) == (_C, 0.93)


def test_retirado_el_titular_entra_el_mejor_que_quede_aunque_mida_menos() -> None:
    eleccion = elegir([_titular(_A, 0.95), _fila(_B, 0.87), _fila(_C, 0.86)], sirve=_menos(_A))
    assert eleccion == (_B, 0.95), "la referencia recuerda lo que se perdió"


def test_un_titular_que_ya_no_aprueba_se_cambia() -> None:
    filas = [_titular(_A, 0.6, estado="descartado", referencia=0.95), _fila(_B, 0.87)]
    assert elegir(filas, sirve=_todos) == (_B, 0.95)


def test_la_nota_a_medias_de_un_suspenso_no_es_la_referencia() -> None:
    filas = [_titular(_A, 1.0, estado="descartado", referencia=0.9), _fila(_B, 0.9)]
    assert elegir(filas, sirve=_todos) == (_B, 0.9)


_DE_ANTES = {"evaluado_at": modelos_llm.PUNTUA_DESDE["etiquetado"] - timedelta(days=1)}


@pytest.mark.parametrize(
    ("titular", "rival", "eleccion"),
    [
        ({}, {}, (_B, 0.7)),
        (_DE_ANTES, {}, None),
        ({}, _DE_ANTES, None),
        ({"estado": "descartado"}, {}, (_B, 0.7)),
        # No queda otro: entra, pero lo que sacó antes no le sirve de referencia.
        ({"estado": "descartado"}, _DE_ANTES, (_B, 0.0)),
    ],
    ids=["los dos repetidos", "falta el titular", "falta el rival", "suspende", "sin repetir"],
)
def test_una_nota_de_cuando_se_puntuaba_distinto_no_se_compara(titular, rival, eleccion) -> None:
    antes = _DE_ANTES["evaluado_at"]
    viejo = _titular(_A, 0.6, titular_desde=antes, referencia=0.74, **titular)
    assert elegir([viejo, _fila(_B, 0.7, **rival)], sirve=_todos) == eleccion


def test_sin_titular_en_pie_va_antes_el_ya_repetido() -> None:
    filas = [_titular(_A, 0.9), _fila(_B, 0.95, **_DE_ANTES), _fila(_C, 0.86)]
    assert elegir(filas, sirve=_menos(_A)) == (_C, 0.9)


@pytest.mark.parametrize("estado", ["lento", "descartado"])
def test_sin_nadie_apto_no_se_toca_nada(estado: str) -> None:
    assert elegir([_titular(_A), _fila(_B, 0.99, estado=estado)], sirve=_menos(_A)) is None


def test_degradado_es_medir_claramente_menos_que_lo_que_hubo() -> None:
    assert degradado(_titular(_B, 0.87, referencia=0.95))
    assert not degradado(_titular(_B, 0.925, referencia=0.95)), "un caso de cuarenta es ruido"


# ── quién se usa ────────────────────────────────────────────────────────────


@pytest.fixture
def tabla(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """La tabla dice esto y NVIDIA contesta a todos menos a los retirados."""

    def _fijar(*filas: ModeloEvaluado, retirados: tuple[str, ...] = ()) -> None:
        modelos_llm.olvidar()
        monkeypatch.setattr(modelos_llm.repo, "listar", lambda: list(filas))
        monkeypatch.setattr("llm.client.provider_key_available", lambda p: p == "nvidia")
        monkeypatch.setattr("llm.disponibilidad._sondeos", {})
        monkeypatch.setattr(
            "llm.disponibilidad.sondear", lambda m: "unserved" if m in retirados else "ok"
        )

    return _fijar


def test_se_usa_el_titular_de_la_tarea(tabla) -> None:
    tabla(_fila(_B, 0.99), _titular(_A), _titular(_C, tarea="fichas"))
    assert modelos_llm.modelo_para("etiquetado", DEFAULT_MODEL) == _A
    assert modelos_llm.modelo_para("fichas", DEFAULT_MODEL) == _C


def test_si_el_titular_no_contesta_se_usa_otro_sin_esperar_al_relevo(tabla) -> None:
    tabla(_titular(_A), _fila(_C, 0.86), _fila(_B, 0.99, estado="lento"), retirados=(_A,))
    assert modelos_llm.modelo_para("etiquetado", DEFAULT_MODEL) == _C


def test_sin_nada_evaluado_vale_el_configurado(tabla) -> None:
    tabla()
    assert modelos_llm.modelo_para("fichas", DEFAULT_MODEL) == DEFAULT_MODEL


def test_sin_base_de_datos_vale_el_configurado_y_su_relevo(tabla, monkeypatch) -> None:
    tabla(retirados=(DEFAULT_MODEL,))

    def _caida() -> list[ModeloEvaluado]:
        raise RuntimeError("sin BD")

    monkeypatch.setattr(modelos_llm.repo, "listar", _caida)
    assert modelos_llm.modelo_para("fichas", DEFAULT_MODEL) == FALLBACK_MODELS[1]
    assert not modelos_llm.sin_examinar("fichas"), "no se sabe: no es lo mismo que vacía"


def test_sin_examinar_es_la_tabla_leida_y_sin_filas_de_la_tarea(tabla) -> None:
    tabla(_titular(_A))
    assert modelos_llm.sin_examinar("fichas")
    assert not modelos_llm.sin_examinar("etiquetado")


# ── los dos lectores ────────────────────────────────────────────────────────


def test_el_segundo_lector_es_de_otra_familia_y_puede_ser_lento(tabla) -> None:
    tabla(
        _titular("nvidia/nemotron-a"),
        _fila("nvidia/nemotron-b", 0.99),
        _fila("z-ai/glm-lento", 0.93, estado="lento"),
        _fila("google/gemma-malo", 0.5, estado="descartado"),
    )
    assert modelos_llm.lectores() == ("nvidia/nemotron-a", "z-ai/glm-lento")


def test_una_pareja_descartada_da_paso_a_la_siguiente(tabla) -> None:
    tabla(_titular(_A), _fila(_B, 0.95), _fila(_C, 0.93, estado="lento"))
    salvo: set[frozenset[str]] = set()
    parejas = []
    while pareja := modelos_llm.lectores(salvo):
        parejas.append(pareja)
        salvo.add(frozenset(pareja))
    # Las tres que hay, cada una una vez, con el titular mientras quede con quién.
    assert parejas == [(_A, _B), (_A, _C), (_B, _C)]


def test_sin_segunda_familia_no_hay_dos_lectores(tabla) -> None:
    tabla(_titular("nvidia/nemotron-a"), _fila("nvidia/nemotron-b"))
    assert modelos_llm.lectores() is None


def test_un_modelo_que_suspendio_no_lee_aunque_sea_el_configurado(tabla) -> None:
    tabla(_fila(DEFAULT_MODEL, 0.6, estado="descartado"), _fila("z-ai/glm", 0.93, estado="lento"))
    assert modelos_llm.lectores() is None


def test_la_reserva_del_chat_no_lleva_lentos(tabla) -> None:
    tabla(_titular(_A), _fila(_B, 0.95), _fila(_C, 0.99, estado="lento"), _fila(_C, tarea="fichas"))
    assert modelos_llm.aptos("etiquetado") == [_B, _A]
