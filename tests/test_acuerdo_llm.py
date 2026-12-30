"""¿Se pueden usar las etiquetas del LLM para entrenar? (spec §3.5).

Solo si coinciden con las humanas: ≥ 0,90 en «¿es TI?», con la calibración de
``services.consenso_llm`` (precisión, exhaustividad y mínimo por clase), y
≥ 0,80 de F1 en cada familia con soporte suficiente en el golden.
"""

from __future__ import annotations

from typing import Any

import pytest

from services.ml.acuerdo_llm import AcuerdoLlm, RespuestaLlm, medir_acuerdo
from services.ml.golden_ti import EjemploGoldenTi


def _golden(id_: str, es_ti: bool, **campos: Any) -> EjemploGoldenTi:
    return EjemploGoldenTi(
        **{
            "id_externo": id_,
            "fuente": "pscp",
            "fecha": "2026-09-01",
            "titulo": "t",
            "descripcion": "",
            "cpv": None,
            "es_ti": es_ti,
            "familias": (),
            "fabricantes": (),
            "etiquetado_por": "humano",
            "etiquetado_at": "2026-09-28",
            "split": "holdout",
            **campos,
        }
    )


def _siempre(respuesta: bool, *, positivos: int, negativos: int) -> AcuerdoLlm:
    """El acuerdo de un LLM que contesta lo mismo a todo."""
    golden = [_golden(f"G{i}", i < positivos) for i in range(positivos + negativos)]
    return medir_acuerdo(
        golden, {g.id_externo: RespuestaLlm(respuesta, frozenset()) for g in golden}
    )


@pytest.mark.parametrize(
    ("positivos", "negativos"), [(0, 1), (0, 12), (0, 500), (5, 95), (20, 400)]
)
def test_un_llm_que_siempre_dice_no_no_es_apto(positivos: int, negativos: int) -> None:
    """Con pocos «sí» en el golden, decir siempre «no» acierta el 95 %."""
    acuerdo = _siempre(False, positivos=positivos, negativos=negativos)

    assert acuerdo.acuerdo_es_ti is not None and acuerdo.acuerdo_es_ti >= 0.90
    assert acuerdo.apto is False
    assert acuerdo.motivos


@pytest.mark.parametrize(("positivos", "negativos"), [(144, 16), (450, 50)])
def test_un_llm_que_siempre_dice_si_tampoco_es_apto(positivos: int, negativos: int) -> None:
    acuerdo = _siempre(True, positivos=positivos, negativos=negativos)

    assert acuerdo.acuerdo_es_ti == 0.9
    assert acuerdo.apto is False
    assert any(m.startswith("es_ti=no exhaustividad") for m in acuerdo.motivos)


def test_sin_los_dos_tipos_de_ejemplo_no_es_apto() -> None:
    acuerdo = _siempre(True, positivos=40, negativos=0)

    assert acuerdo.apto is False
    assert "40 positivas y 0 negativas" in acuerdo.motivos[0]


def test_por_debajo_del_umbral_de_es_ti_no_es_apto() -> None:
    golden = [_golden(f"G{i}", True) for i in range(10)]
    respuestas = {g.id_externo: RespuestaLlm(i >= 2, frozenset()) for i, g in enumerate(golden)}
    acuerdo = medir_acuerdo(golden, respuestas)
    assert acuerdo.acuerdo_es_ti == 0.8
    assert acuerdo.apto is False
    assert any("es_ti" in m for m in acuerdo.motivos)


def test_sin_respuesta_del_llm_no_cuenta() -> None:
    golden = [_golden("G0", True), _golden("G1", False)]
    respuestas = {"G0": RespuestaLlm(True, frozenset()), "G1": RespuestaLlm(None, frozenset())}
    assert medir_acuerdo(golden, respuestas).n_comparables == 1


@pytest.mark.parametrize(
    ("humano", "llm", "f1_por_familia", "sin_soporte", "motivos"),
    [
        pytest.param(
            [{"familias": ("DESARROLLO",)}] * 16,
            [{"DESARROLLO"}] * 16,
            {"DESARROLLO": 1.0},
            (),
            (),
            id="acuerdo_perfecto",
        ),
        pytest.param(
            [{"familias": ("GIS",)}] + [{}] * 15, [set()] * 16, {}, ("GIS",), (), id="poco_soporte"
        ),
        # El soporte cuenta también los falsos positivos: sin ellos, una familia que
        # solo afirma el LLM se certificaría sin mirarla.
        pytest.param(
            [{}] * 20,
            [{"GIS"}] * 15 + [set()] * 5,
            {"GIS": 0.0},
            (),
            ("GIS f1 0.00 < 0.80",),
            id="solo_la_afirma_el_llm",
        ),
        pytest.param(
            [{}] * 20,
            [{"GIS"}] * 3 + [set()] * 17,
            {},
            ("GIS",),
            (),
            id="la_afirma_el_llm_en_pocos_casos",
        ),
        # Los fabricantes son nivel 3 y se detectan por diccionario: no se juzgan aquí.
        pytest.param([{"fabricantes": ("SAP",)}] * 16, [{"SAP"}] * 16, {}, (), (), id="fabricante"),
    ],
)
def test_acuerdo_por_familia(
    humano: list[dict[str, Any]],
    llm: list[set[str]],
    f1_por_familia: dict[str, float],
    sin_soporte: tuple[str, ...],
    motivos: tuple[str, ...],
) -> None:
    golden = [_golden(f"G{i}", True, **etiquetas) for i, etiquetas in enumerate(humano)]
    respuestas = {f"G{i}": RespuestaLlm(True, frozenset(f)) for i, f in enumerate(llm)}
    # Los «no» que hacen falta para que un golden pueda ser apto.
    for i in range(16):
        golden.append(_golden(f"N{i}", False))
        respuestas[f"N{i}"] = RespuestaLlm(False, frozenset())

    acuerdo = medir_acuerdo(golden, respuestas)

    assert acuerdo.acuerdo_es_ti == 1.0
    assert acuerdo.f1_por_familia == f1_por_familia
    assert acuerdo.sin_soporte == sin_soporte
    assert acuerdo.motivos == motivos
    assert acuerdo.apto is (not motivos)
