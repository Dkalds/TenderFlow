"""¿Se pueden usar las etiquetas del LLM para entrenar? (spec §3.5).

Solo si coinciden con las humanas: ≥ 0,90 en «¿es TI?», con la calibración de
``services.consenso_llm`` (precisión, exhaustividad y mínimo por clase), y
≥ 0,80 de F1 en cada familia con soporte suficiente en el golden.
"""

from __future__ import annotations

import pytest

from services.ml.acuerdo_llm import RespuestaLlm, medir_acuerdo
from services.ml.golden_ti import EjemploGoldenTi


def _golden(
    id_: str,
    es_ti: bool,
    familias: tuple[str, ...] = (),
    fabricantes: tuple[str, ...] = (),
) -> EjemploGoldenTi:
    return EjemploGoldenTi(
        id_externo=id_,
        fuente="pscp",
        fecha="2026-09-01",
        titulo="t",
        descripcion="",
        cpv=None,
        es_ti=es_ti,
        familias=familias,
        fabricantes=fabricantes,
        etiquetado_por="humano",
        etiquetado_at="2026-09-28",
        split="holdout",
    )


#: Los «no» que hacen falta para que un golden pueda ser apto, y su respuesta.
_NEGATIVOS = [_golden(f"N{i}", False) for i in range(16)]
_RESPUESTAS_NEGATIVOS = {g.id_externo: RespuestaLlm(False, frozenset()) for g in _NEGATIVOS}


@pytest.mark.parametrize(
    ("positivos", "negativos"), [(0, 1), (0, 12), (0, 500), (5, 95), (20, 400)]
)
def test_un_llm_que_siempre_dice_no_no_es_apto(positivos: int, negativos: int) -> None:
    """Con pocos «sí» en el golden, decir siempre «no» acierta el 95 %."""
    golden = [_golden(f"G{i}", i < positivos) for i in range(positivos + negativos)]
    respuestas = {g.id_externo: RespuestaLlm(False, frozenset()) for g in golden}

    acuerdo = medir_acuerdo(golden, respuestas)

    assert acuerdo.acuerdo_es_ti is not None and acuerdo.acuerdo_es_ti >= 0.90
    assert acuerdo.apto is False
    assert acuerdo.motivos


@pytest.mark.parametrize(("positivos", "negativos"), [(144, 16), (450, 50)])
def test_un_llm_que_siempre_dice_si_tampoco_es_apto(positivos: int, negativos: int) -> None:
    golden = [_golden(f"G{i}", i < positivos) for i in range(positivos + negativos)]
    respuestas = {g.id_externo: RespuestaLlm(True, frozenset()) for g in golden}

    acuerdo = medir_acuerdo(golden, respuestas)

    assert acuerdo.acuerdo_es_ti == 0.9
    assert acuerdo.apto is False
    assert any(m.startswith("es_ti=no exhaustividad") for m in acuerdo.motivos)


def test_sin_los_dos_tipos_de_ejemplo_no_es_apto() -> None:
    golden = [_golden(f"G{i}", True) for i in range(40)]
    respuestas = {g.id_externo: RespuestaLlm(True, frozenset()) for g in golden}

    acuerdo = medir_acuerdo(golden, respuestas)

    assert acuerdo.apto is False
    assert "40 positivas y 0 negativas" in acuerdo.motivos[0]


def test_acuerdo_perfecto_es_apto() -> None:
    golden = [_golden(f"G{i}", True, ("DESARROLLO",)) for i in range(16)]
    respuestas = {g.id_externo: RespuestaLlm(True, frozenset({"DESARROLLO"})) for g in golden}
    acuerdo = medir_acuerdo(golden + _NEGATIVOS, respuestas | _RESPUESTAS_NEGATIVOS)
    assert acuerdo.acuerdo_es_ti == 1.0
    assert acuerdo.f1_por_familia == {"DESARROLLO": 1.0}
    assert acuerdo.apto is True


def test_por_debajo_del_umbral_de_es_ti_no_es_apto() -> None:
    golden = [_golden(f"G{i}", True) for i in range(10)]
    respuestas = {g.id_externo: RespuestaLlm(i >= 2, frozenset()) for i, g in enumerate(golden)}
    acuerdo = medir_acuerdo(golden, respuestas)
    assert acuerdo.acuerdo_es_ti == 0.8
    assert acuerdo.apto is False
    assert any("es_ti" in m for m in acuerdo.motivos)


def test_una_familia_con_poco_soporte_no_decide() -> None:
    golden = [_golden("G0", True, ("GIS",))] + [_golden(f"G{i}", True) for i in range(1, 16)]
    respuestas = {g.id_externo: RespuestaLlm(True, frozenset()) for g in golden}
    acuerdo = medir_acuerdo(golden + _NEGATIVOS, respuestas | _RESPUESTAS_NEGATIVOS)
    assert "GIS" in acuerdo.sin_soporte
    assert "GIS" not in acuerdo.f1_por_familia
    assert acuerdo.apto is True


def test_sin_respuesta_del_llm_no_cuenta() -> None:
    golden = [_golden("G0", True), _golden("G1", False)]
    respuestas = {"G0": RespuestaLlm(True, frozenset()), "G1": RespuestaLlm(None, frozenset())}
    acuerdo = medir_acuerdo(golden, respuestas)
    assert acuerdo.n_comparables == 1


def test_una_familia_que_solo_afirma_el_llm_tambien_se_juzga() -> None:
    """El soporte cuenta aciertos y errores (tp + fp + fn), no solo los
    positivos humanos: si no, una familia que el LLM afirma y ningún humano
    confirma nunca se evaluaría y el informe la certificaría sin mirarla."""
    golden = [_golden(f"G{i}", True) for i in range(20)]
    respuestas = {
        g.id_externo: RespuestaLlm(True, frozenset({"GIS"} if i < 15 else set()))
        for i, g in enumerate(golden)
    }

    acuerdo = medir_acuerdo(golden + _NEGATIVOS, respuestas | _RESPUESTAS_NEGATIVOS)

    assert acuerdo.acuerdo_es_ti == 1.0
    assert acuerdo.f1_por_familia == {"GIS": 0.0}
    assert acuerdo.sin_soporte == ()
    assert acuerdo.apto is False
    assert acuerdo.motivos == ("GIS f1 0.00 < 0.80",)


def test_una_familia_del_llm_con_pocos_casos_va_a_sin_soporte() -> None:
    golden = [_golden(f"G{i}", True) for i in range(20)]
    respuestas = {
        g.id_externo: RespuestaLlm(True, frozenset({"GIS"} if i < 3 else set()))
        for i, g in enumerate(golden)
    }

    acuerdo = medir_acuerdo(golden + _NEGATIVOS, respuestas | _RESPUESTAS_NEGATIVOS)

    assert acuerdo.sin_soporte == ("GIS",)
    assert acuerdo.f1_por_familia == {}
    assert acuerdo.apto is True


def test_un_fabricante_no_es_una_familia() -> None:
    """La F1 por familia es del nivel 2, las categorías. El LLM nombra también
    fabricantes (nivel 3, que se detecta por diccionario) y el golden los
    guarda aparte, en ``fabricantes``: contarlos aquí suspendería al LLM por
    acertar el fabricante."""
    golden = [_golden(f"G{i}", True, fabricantes=("SAP",)) for i in range(16)]
    respuestas = {g.id_externo: RespuestaLlm(True, frozenset({"SAP"})) for g in golden}

    acuerdo = medir_acuerdo(golden + _NEGATIVOS, respuestas | _RESPUESTAS_NEGATIVOS)

    assert acuerdo.f1_por_familia == {}
    assert acuerdo.sin_soporte == ()
    assert acuerdo.apto is True
