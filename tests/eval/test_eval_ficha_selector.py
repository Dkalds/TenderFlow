"""Eval determinista de la ficha del pliego: integridad de los casos y selector.

Sin LLM, sin base de datos y sin red: la mitad que puede vivir en CI. La precisión
y la cobertura de la extracción se miden a mano con ``make eval-ficha``
(``docs/plans/2026-10-eval-ficha-pliego.md``).

1. **Los casos no se pudren.** Sin veredictos pendientes, y con la cita de cada
   hecho cierto literalmente en su página.
2. **El selector de páginas no pierde lo que importa.** Lo que no entra en el
   contexto del modelo no se puede extraer. El mínimo (``minimos.json``) solo sube.

Mientras no haya casos, los dos tests de datos se saltan; en cuanto existe
``minimos.json`` ya no pueden: un control que se salta en silencio no es verde.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from services.rag.fact_sheet import _select_document_pages, _select_pages, _validated_evidence
from services.rag.ficha_eval import cobertura_selector
from services.rag.ficha_golden import (
    FAMILIAS,
    Caso,
    leer_caso,
    leer_pendientes,
    listar_casos,
    positivos,
    sin_revisar,
)
from tests.eval.test_eval_rag import _publicar
from tests.eval_comun import crear_caso, criterio

_RAIZ = Path(__file__).resolve().parents[1] / "fixtures" / "fichas"
_MINIMOS = "minimos.json"
_SIN_CASOS = "aún no hay casos capturados (docs/plans/2026-10-eval-ficha-pliego.md §8)"


def _casos_o_skip(raiz: Path) -> list[Caso]:
    """Los casos de ``raiz``; sin ninguno, se salta o falla según haya mínimos."""
    carpetas = listar_casos(raiz)
    if carpetas:
        return [leer_caso(carpeta) for carpeta in carpetas]
    if (raiz / _MINIMOS).is_file():
        pytest.fail(
            f"Hay {_MINIMOS} en {raiz} pero ningún caso: los mínimos se midieron sobre "
            "casos que ya no están. Recupéralos; no borres los mínimos para que esto pase."
        )
    pytest.skip(_SIN_CASOS)


def _problemas_de_integridad(caso: Caso, pendientes: int = 0) -> list[str]:
    """Lo que impide medir contra un caso. Lista vacía si está sano."""
    problemas: list[str] = []
    if faltan := sin_revisar(caso.golden) + pendientes:
        problemas.append(f"{caso.nombre}: {faltan} hechos sin veredicto")
    indice = {(int(p["documento_id"]), int(p["page_number"])): p for p in caso.paginas}
    for familia, hechos in positivos(caso.golden).items():
        for hecho in hechos:
            # Sobre una copia: `_validated_evidence` corrige la página en sitio.
            if not any(
                _validated_evidence(cita.model_copy(), indice) is not None
                for cita in hecho.evidence
            ):
                problemas.append(
                    f"{caso.nombre}: un hecho cierto de {familia} no tiene ninguna cita "
                    f"literal en sus páginas («{hecho.description[:60]}»)"
                )
    return problemas


def _cobertura(casos: list[Caso]) -> dict[str, tuple[int, int]]:
    """Cobertura del selector sumada por familia sobre todos los casos."""
    suma: dict[str, tuple[int, int]] = {}
    for caso in casos:
        for familia, (cubiertos, total) in cobertura_selector(
            caso,
            _select_pages(caso.paginas),
            documentos=_select_document_pages(caso.paginas),
        ).items():
            previos = suma.get(familia, (0, 0))
            suma[familia] = (previos[0] + cubiertos, previos[1] + total)
    return suma


# ── La política y las comprobaciones, sobre casos sintéticos ────────────────


def test_sin_casos_ni_minimos_se_salta(tmp_path: Path) -> None:
    with pytest.raises(pytest.skip.Exception, match="aún no hay casos"):
        _casos_o_skip(tmp_path)


def test_con_minimos_y_sin_casos_falla(tmp_path: Path) -> None:
    (tmp_path / _MINIMOS).write_text("{}", encoding="utf-8")

    with pytest.raises(pytest.fail.Exception, match="ningún caso"):
        _casos_o_skip(tmp_path)


def test_con_casos_se_devuelven_y_uno_sano_no_tiene_problemas(tmp_path: Path) -> None:
    crear_caso(tmp_path, "b")
    crear_caso(tmp_path, "a")

    casos = _casos_o_skip(tmp_path)

    assert [caso.nombre for caso in casos] == ["a", "b"]
    assert _problemas_de_integridad(casos[0]) == []
    # Un pendiente sin resolver también impide medir contra él.
    assert len(_problemas_de_integridad(casos[0], pendientes=2)) == 1


def test_un_veredicto_sin_resolver_es_un_problema(tmp_path: Path) -> None:
    assert len(_problemas_de_integridad(leer_caso(crear_caso(tmp_path, "a", veredicto=None)))) == 1


def test_una_cita_que_ya_no_esta_en_la_pagina_es_un_problema(tmp_path: Path) -> None:
    ausente = criterio(60, "Precio", "Esta frase nunca estuvo en el pliego capturado")

    (problema,) = _problemas_de_integridad(leer_caso(crear_caso(tmp_path, "a", hechos=[ausente])))

    assert "award_criteria" in problema and "cita" in problema


def test_la_cobertura_cuenta_el_hecho_cuya_pagina_no_cabe_en_el_contexto(tmp_path: Path) -> None:
    # Cuarenta y una páginas densas: el selector se queda con cuarenta, y la
    # que cita el hecho —sin un solo término puntuable— es la que se cae.
    densa = "criterios de adjudicación solvencia garantía penalidades " * 20
    textos = {**dict.fromkeys(range(1, 42), densa), 99: "Lorem ipsum dolor."}
    paginas = [
        {"documento_id": 7, "page_number": n, "tipo": "additional", "texto": texto}
        for n, texto in textos.items()
    ]
    hecho = criterio(60, "Precio", "Lorem ipsum dolor", pagina=99)
    fuera = leer_caso(crear_caso(tmp_path, "fuera", hechos=[hecho], paginas=paginas))
    dentro = leer_caso(crear_caso(tmp_path, "dentro"))

    assert _cobertura([fuera]) == {"award_criteria": (0, 1)}
    assert _cobertura([fuera, dentro]) == {"award_criteria": (2, 3)}


def test_los_scripts_y_este_test_miran_la_misma_carpeta_y_los_hooks_la_excluyen() -> None:
    from scripts import capturar_ficha_golden, eval_ficha, revisar_ficha_golden

    for script in (capturar_ficha_golden, revisar_ficha_golden, eval_ficha):
        assert script.RAIZ_POR_DEFECTO == _RAIZ
    # Bajo `tests/fixtures/`, que codespell y detect-secrets excluyen
    # (`.pre-commit-config.yaml`): el texto de un pliego real no es prosa del proyecto.
    repo = Path(__file__).resolve().parents[2]
    assert _RAIZ.relative_to(repo).as_posix() == "tests/fixtures/fichas"


# ── Los casos reales ────────────────────────────────────────────────────────


def test_integridad_de_los_casos() -> None:
    problemas = [
        problema
        for caso in _casos_o_skip(_RAIZ)
        for problema in _problemas_de_integridad(caso, len(leer_pendientes(_RAIZ / caso.nombre)))
    ]

    assert problemas == []


def test_cobertura_del_selector() -> None:
    casos = _casos_o_skip(_RAIZ)
    ruta_minimos = _RAIZ / _MINIMOS
    if not ruta_minimos.is_file():
        pytest.skip(
            "hay casos pero aún no se ha fijado la base "
            "(python scripts/eval_ficha.py --fijar-minimos)"
        )
    minimo = json.loads(ruta_minimos.read_text(encoding="utf-8"))["minimos"]["selector_cobertura"]

    por_familia = _cobertura(casos)
    cubiertos = sum(c for c, _ in por_familia.values())
    total = sum(t for _, t in por_familia.values())
    lineas = [f"Selector de la ficha: {cubiertos}/{total} positivos con su página en contexto"]
    lineas += [
        f"  {familia:20} {por_familia[familia][0]:>4} / {por_familia[familia][1]}"
        for familia in FAMILIAS
        if familia in por_familia
    ]
    _publicar("\n".join(lineas))

    assert total > 0, "ningún caso tiene hechos ciertos: no hay nada que medir"
    assert cubiertos / total >= minimo, (
        f"El selector cubre {cubiertos}/{total} = {cubiertos / total:.4f}, por debajo del "
        f"mínimo {minimo}. Si el cambio es una mejora medida, sube el mínimo en el mismo "
        "cambio; no lo bajes para que pase."
    )
