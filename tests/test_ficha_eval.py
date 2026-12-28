"""Eval de la ficha del pliego: emparejamiento y métricas.

Hechos mínimos escritos a mano. Lo que se prueba es el código que decide si un
hecho extraído «es» uno del golden —no la calidad de ningún modelo—, porque un
emparejador generoso convierte cualquier extractor en uno bueno.
"""

from __future__ import annotations

from typing import Any

import pytest

from services.rag.fact_sheet import ExtraccionHechos
from services.rag.ficha_eval import (
    agregar,
    cobertura_selector,
    comparar_clave,
    comprobar_minimos,
    emparejar,
    medir_caso,
    minimos_desde,
)
from services.rag.ficha_golden import Caso, CasoGolden, modelo_de
from shared.tender_facts import FactItem, TenderFactSheet

_CITA_PRECIO = "El criterio precio tendrá una ponderación del 60 por ciento del total"
_CITA_CALIDAD = "La calidad técnica de la oferta se valorará con hasta cuarenta puntos"
_CITA_PLAZO = "La reducción del plazo de ejecución se puntuará de forma proporcional"

#: Campos obligatorios de algunas familias, para poder escribir hechos mínimos.
_RELLENO: dict[str, dict[str, Any]] = {
    "award_criteria": {"name": "Criterio"},
    "certifications": {"name": "Certificación"},
    "critical_deadlines": {"name": "Hito"},
    "required_documents": {"name": "Documento"},
    "rate_cards": {"role": "Perfil"},
    "budget_breakdown": {"concept": "Partida"},
}


def _hecho(
    familia: str, cita: str = _CITA_PRECIO, pagina: int = 3, documento: int = 7, **campos: Any
) -> FactItem:
    return modelo_de(familia).model_validate(
        {
            "description": "Hecho de prueba",
            "confidence": 0.9,
            "evidence": [{"documento_id": documento, "page_number": pagina, "quote": cita}],
            **_RELLENO.get(familia, {}),
            **campos,
        }
    )


def _peso(
    peso: float, nombre: str = "Criterio", cita: str = _CITA_PRECIO, **donde: int
) -> FactItem:
    return _hecho("award_criteria", cita, weight_pct=peso, name=nombre, **donde)


def _solvencia(cita: str = _CITA_PRECIO) -> FactItem:
    """Una familia sin clave: solo la cita puede unir dos hechos."""
    return _hecho("technical_solvency", cita)


def _comparar_en_los_dos_sentidos(familia: str, a: dict[str, Any], b: dict[str, Any]) -> set[str]:
    uno, otro = _hecho(familia, **a), _hecho(familia, **b)
    return {comparar_clave(familia, uno, otro), comparar_clave(familia, otro, uno)}


@pytest.mark.parametrize(
    ("familia", "campo", "a", "b", "esperado"),
    [
        ("award_criteria", "weight_pct", 60, 60.2, "igual"),
        ("award_criteria", "weight_pct", 60, 61, "distinta"),
        ("award_criteria", "name", "Precio", "Oferta económica (precio)", "igual"),
        ("award_criteria", "name", "Precio", "Memoria técnica", "distinta"),
        ("certifications", "name", "ISO 27001", "ISO/IEC 27001:2022", "igual"),
        ("certifications", "name", "ISO 9001", "ISO 27001", "distinta"),
        ("lots", "lot_number", "Lote 1", "1", "igual"),
        ("lots", "lot_number", "1", "2", "distinta"),
        # Una letra de lote no es una palabra vacía.
        ("lots", "lot_number", "Lote A", "A", "igual"),
        ("lots", "lot_number", "Lote A", "Lote Y", "distinta"),
        # Sustituir una palabra no es parafrasear: es otro requisito.
        ("certifications", "name", "ENS categoría media", "ENS categoría alta", "distinta"),
        ("certifications", "name", "ISO/IEC 27001:2022", "ISO/IEC 27017:2022", "distinta"),
        (
            "required_documents",
            "name",
            "Declaración responsable de solvencia",
            "Declaración responsable del grupo",
            "distinta",
        ),
        ("price_formula", "formula_type", "otra", "proporcional_inversa", "distinta"),
        ("economic_solvency", "amount_eur", None, 5000.0, "sin_comparar"),
        ("economic_solvency", "amount_eur", 5000.0, 5010.0, "igual"),
        ("economic_solvency", "amount_eur", 5000.0, 50000.0, "distinta"),
        ("team_requirements", "minimum_years", 5, 5, "sin_comparar"),
        ("critical_deadlines", "date_value", "2026-11-30", "2026-12-01", "distinta"),
        ("budget_breakdown", "amount_eur", 100.0, 200.0, "distinta"),
    ],
)
def test_comparar_clave_por_un_campo(
    familia: str, campo: str, a: Any, b: Any, esperado: str
) -> None:
    assert _comparar_en_los_dos_sentidos(familia, {campo: a}, {campo: b}) == {esperado}


_INVERSA = {"formula_type": "proporcional_inversa"}


@pytest.mark.parametrize(
    ("familia", "comun", "a", "b", "esperado"),
    [
        # El peso y la fecha deciden aunque los nombres no se parezcan.
        ("award_criteria", {"weight_pct": 60}, {"name": "A"}, {"name": "B"}, "igual"),
        ("critical_deadlines", {"date_value": "2026-11-30"}, {"name": "A"}, {"name": "B"}, "igual"),
        ("lots", {"amount_eur": 1000.0}, {}, {"lot_number": "1"}, "igual"),
        ("price_formula", _INVERSA, {"max_points": 60}, {}, "igual"),
        ("price_formula", _INVERSA, {"max_points": 60}, {"max_points": 40}, "distinta"),
        ("technical_solvency", {}, {}, {}, "sin_comparar"),
        (
            "team_requirements",
            {"minimum_years": 5},
            {"role": "Jefe"},
            {"role": "Jefe SAP"},
            "igual",
        ),
        (
            "team_requirements",
            {"role": "Jefe de proyecto"},
            {"minimum_years": 5},
            {"minimum_years": 10},
            "distinta",
        ),
        (
            "rate_cards",
            {"max_rate_eur_hour": 50},
            {"role": "Consultor SAP senior"},
            {"role": "Consultor SAP junior"},
            "distinta",
        ),
        (
            "rate_cards",
            {"role": "Consultor"},
            {"max_rate_eur_hour": 50},
            {"max_rate_eur_hour": 50.1},
            "igual",
        ),
    ],
)
def test_comparar_clave_por_dos_campos(
    familia: str, comun: dict[str, Any], a: dict[str, Any], b: dict[str, Any], esperado: str
) -> None:
    assert _comparar_en_los_dos_sentidos(familia, comun | a, comun | b) == {esperado}


def _afirmar_emparejado(
    familia: str,
    extraido: FactItem,
    positivo: FactItem,
    esperado: str,
    negativo: FactItem | None = None,
) -> None:
    negativos = [negativo] if negativo else []
    emparejamiento = emparejar(familia, [extraido], [positivo], negativos, completo=True)

    (par,) = emparejamiento.pares
    casado = {"acierto": positivo, "valor_distinto": positivo, "error_confirmado": negativo}
    assert (par.resultado, par.golden) == (esperado, casado.get(esperado))
    # Solo un acierto cubre al positivo: leer mal su dato lo deja omitido.
    assert emparejamiento.omitidos == ([] if esperado == "acierto" else [positivo])


@pytest.mark.parametrize(
    ("extraido", "esperado"),
    [
        pytest.param(_peso(60, cita=_CITA_CALIDAD, pagina=4), "acierto", id="pagina_contigua"),
        pytest.param(_peso(60, cita=_CITA_CALIDAD, pagina=5), "falso_positivo", id="lejana"),
        pytest.param(
            _peso(60, cita=_CITA_CALIDAD, documento=8), "falso_positivo", id="otro_documento"
        ),
        pytest.param(_peso(40), "valor_distinto", id="misma_cita_otro_peso"),
    ],
)
def test_un_criterio_casa_por_su_clave_cerca_o_por_la_cita(
    extraido: FactItem, esperado: str
) -> None:
    _afirmar_emparejado("award_criteria", extraido, _peso(60), esperado)


@pytest.mark.parametrize(
    ("extraido", "golden", "esperado"),
    [
        pytest.param(_CITA_PRECIO, _CITA_PRECIO, "acierto", id="misma_cita"),
        pytest.param(_CITA_CALIDAD, _CITA_PRECIO, "falso_positivo", id="solo_la_misma_pagina"),
        pytest.param(
            "El criterio precio tendrá una ponderación... del total",
            _CITA_PRECIO,
            "acierto",
            id="abreviada_con_elipsis",
        ),
        pytest.param(
            "Certificados de buena ejecución expedidos en los últimos tres años "
            "por el destinatario",
            "Relación de los principales servicios realizados en los últimos tres años, "
            "con importes y fechas",
            "falso_positivo",
            id="coletilla_comun",
        ),
        pytest.param(
            "Se exige una garantía definitiva del cinco por ciento",
            "Se exige solvencia técnica acreditada",
            "falso_positivo",
            id="coincidencia_corta",
        ),
    ],
)
def test_sin_dato_que_comparar_solo_une_la_cita(extraido: str, golden: str, esperado: str) -> None:
    _afirmar_emparejado("technical_solvency", _solvencia(extraido), _solvencia(golden), esperado)


def test_sin_dato_que_comparar_la_misma_frase_en_otra_pagina_no_casa() -> None:
    frase = "del presupuesto base de licitación"
    _afirmar_emparejado(
        "guarantees",
        _hecho("guarantees", f"Garantía complementaria de hasta un 5 por ciento {frase}", 44),
        _hecho("guarantees", f"Garantía definitiva: 5 por ciento {frase}, IVA excluido", 10),
        "falso_positivo",
    )


@pytest.mark.parametrize(
    ("cita", "esperado"),
    # Con la misma cita sí casa: no hay dato que contradiga al del golden.
    [(_CITA_CALIDAD, "falso_positivo"), (_CITA_PRECIO, "acierto")],
    ids=["otra_cita", "misma_cita"],
)
def test_un_importe_ausente_no_casa_solo_por_la_pagina(cita: str, esperado: str) -> None:
    sin_importe = _hecho("economic_solvency", cita, amount_eur=None)
    golden = _hecho("economic_solvency", amount_eur=5000.0)
    _afirmar_emparejado("economic_solvency", sin_importe, golden, esperado)


@pytest.mark.parametrize(
    ("extraido", "bueno", "original", "esperado"),
    [
        pytest.param(_peso(40), _peso(60), _peso(40), "error_confirmado", id="repite_el_peso"),
        # Un valor malo que nadie había visto: mismo sitio, otro dato.
        pytest.param(_peso(55), _peso(60), _peso(40), "valor_distinto", id="otro_error"),
        pytest.param(
            _peso(60, "Precio"),
            _peso(60, "Calidad técnica"),
            _peso(60, "Precio"),
            "error_confirmado",
            id="repite_el_nombre_con_el_mismo_peso",
        ),
        pytest.param(
            _peso(40, "Mejoras", _CITA_CALIDAD),
            _peso(40, "Precio"),
            _peso(40, "Mejoras", _CITA_CALIDAD),
            "error_confirmado",
            id="inventado_junto_a_otro_positivo_de_la_pagina",
        ),
    ],
)
def test_repetir_un_error_conocido_no_es_acierto(
    extraido: FactItem, bueno: FactItem, original: FactItem, esperado: str
) -> None:
    _afirmar_emparejado("award_criteria", extraido, bueno, esperado, original)


@pytest.mark.parametrize(
    ("importe", "esperado"), [(100000.0, "error_confirmado"), (120000.0, "acierto")]
)
def test_un_corregido_en_el_segundo_campo_de_la_clave(importe: float, esperado: str) -> None:
    # El primer campo (el número de lote) no cambió: el importe malo no puede
    # colarse como acierto.
    extraido, bueno, original = (
        _hecho("lots", lot_number="1", amount_eur=eur) for eur in (importe, 120000.0, 100000.0)
    )
    _afirmar_emparejado("lots", extraido, bueno, esperado, original)


def test_dos_criterios_del_mismo_peso_en_la_misma_pagina_casan_cada_uno_con_el_suyo() -> None:
    calidad, plazo = _peso(10, "Calidad", _CITA_CALIDAD), _peso(10, "Plazo", _CITA_PLAZO)

    emparejamiento = emparejar(
        "award_criteria", [plazo, calidad], [calidad, plazo], [], completo=True
    )

    assert [par.resultado for par in emparejamiento.pares] == ["acierto", "acierto"]
    assert emparejamiento.pares[0].golden is plazo
    assert emparejamiento.pares[1].golden is calidad
    assert emparejamiento.omitidos == []


@pytest.mark.parametrize("completo", [True, False])
def test_un_hecho_repetido_solo_acierta_una_vez(completo: bool) -> None:
    # Un duplicado casa con algo ya etiquetado. Como `sin_juzgar` iría a revisión
    # y, al marcarlo correcto, el golden tendría dos positivos idénticos.
    precio = _peso(60)
    pares = emparejar("award_criteria", [precio, precio], [precio], [], completo=completo).pares

    assert [par.resultado for par in pares] == ["acierto", "duplicado"]


def test_un_error_conocido_repetido_dos_veces_es_error_las_dos() -> None:
    malo = _peso(25, "Inventado")
    pares = emparejar("award_criteria", [malo, malo], [], [malo], completo=False).pares

    assert [(par.resultado, par.golden) for par in pares] == [("error_confirmado", malo)] * 2


def test_sin_hechos_extraidos_todos_los_positivos_quedan_omitidos() -> None:
    emparejamiento = emparejar("award_criteria", [], [_peso(60)], [], completo=True)

    assert (emparejamiento.pares, emparejamiento.omitidos) == ([], [_peso(60)])


# ── Métricas, mínimos y cobertura del selector ──────────────────────────────

Etiquetados = list[tuple[str, FactItem]]

_POSITIVOS: Etiquetados = [
    ("correcto", _peso(60, "Precio")),
    ("correcto", _peso(30, "Calidad", _CITA_CALIDAD)),
    ("añadido", _peso(10, "Plazo", _CITA_PLAZO)),
]
_EXTRAIDOS = [
    _peso(60, "Precio"),
    _peso(30, "Calidad", _CITA_CALIDAD),
    # Mismo sitio, otro dato.
    _peso(15, "Plazo", _CITA_PLAZO),
    # No casa con nada del golden.
    _peso(5, "Mejoras", "Se valorarán las mejoras ofertadas sin coste adicional", pagina=9),
]


def _caso(criterios: Etiquetados, *, completo: bool, **otras_familias: Etiquetados) -> Caso:
    golden = CasoGolden.model_validate(
        {
            "licitacion_id": "EXP-1",
            "completo": completo,
            "capturado_el": "2026-10-11",
            "extraction_version": "tender-facts-v6",
            "model": "modelo-x",
            "status_origen": "extracted",
            "hechos": {
                familia: [
                    {"veredicto": veredicto, "hecho": hecho.model_dump(mode="json")}
                    for veredicto, hecho in etiquetados
                ]
                for familia, etiquetados in {"award_criteria": criterios, **otras_familias}.items()
            },
        }
    )
    return Caso(nombre="caso", golden=golden, paginas=[])


def _extraccion(
    *criterios: FactItem, invalidos: int = 0, inverificables: int = 0
) -> ExtraccionHechos:
    return ExtraccionHechos(
        facts=TenderFactSheet.model_validate(
            {"award_criteria": [c.model_dump(mode="json") for c in criterios]}
        ),
        invalidos=invalidos,
        inverificables=inverificables,
        seleccionadas=[],
    )


def test_caso_completo_precision_y_cobertura() -> None:
    resultado = medir_caso(
        _caso(_POSITIVOS, completo=True), _extraccion(*_EXTRAIDOS, invalidos=2, inverificables=1)
    )

    total = resultado.por_familia["award_criteria"]
    assert (total.extraidos, total.positivos, total.aciertos) == (4, 3, 2)
    assert (total.valor_distinto, total.falsos_positivos, total.sin_juzgar) == (1, 1, 0)
    assert (total.precision, total.cobertura) == (0.5, pytest.approx(2 / 3))
    assert (resultado.invalidos, resultado.inverificables, resultado.fallo) == (2, 1, None)
    assert resultado.pendientes == []
    vacia = resultado.por_familia["lots"]
    assert (vacia.precision, vacia.cobertura) == (None, None)


def test_en_un_caso_parcial_lo_no_revisado_no_es_error_y_sale_en_pendientes() -> None:
    resultado = medir_caso(_caso(_POSITIVOS, completo=False), _extraccion(*_EXTRAIDOS))

    total = resultado.por_familia["award_criteria"]
    assert (total.aciertos, total.valor_distinto) == (2, 1)
    assert (total.sin_juzgar, total.falsos_positivos) == (1, 0)
    ((familia, pendiente),) = resultado.pendientes
    assert familia == "award_criteria"
    assert pendiente.evidence[0].page_number == 9


def test_un_negativo_del_golden_cuenta_como_error_confirmado() -> None:
    inventado = _peso(5, "Mejoras", _CITA_PLAZO)
    caso = _caso([*_POSITIVOS[:2], ("incorrecto", inventado)], completo=False)

    total = medir_caso(caso, _extraccion(inventado)).por_familia["award_criteria"]

    assert (total.positivos, total.errores_confirmados, total.aciertos) == (2, 1, 0)


def test_un_duplicado_cuenta_contra_la_precision_y_no_va_a_pendientes() -> None:
    precio = _EXTRAIDOS[0]
    resultado = medir_caso(_caso(_POSITIVOS[:1], completo=False), _extraccion(precio, precio))

    total = resultado.por_familia["award_criteria"]
    assert (total.aciertos, total.duplicados, total.sin_juzgar) == (1, 1, 0)
    assert total.precision == 0.5
    assert resultado.pendientes == []
    assert (total + total).duplicados == 2


def test_una_extraccion_fallida_cuenta_sus_positivos_como_omitidos() -> None:
    resultado = medir_caso(_caso(_POSITIVOS, completo=True), None, fallo="respuesta vacía")
    informe = agregar([resultado])

    assert resultado.fallo == "respuesta vacía"
    assert informe.casos_fallidos == 1
    assert informe.totales["cobertura_completos"] == 0.0
    assert informe.totales["precision_completos"] is None


def test_una_extraccion_sin_hechos_se_cuenta_como_vacia_y_no_como_fallida() -> None:
    caso = _caso(_POSITIVOS, completo=True)
    vacia = medir_caso(caso, _extraccion())
    fallida = medir_caso(caso, None, fallo="caído")
    normal = medir_caso(caso, _extraccion(*_EXTRAIDOS))

    informe = agregar([vacia, fallida, normal])

    assert (informe.extracciones_vacias, informe.casos_fallidos) == (1, 1)


def test_agregar_separa_completos_de_parciales() -> None:
    completo = medir_caso(_caso(_POSITIVOS, completo=True), _extraccion(*_EXTRAIDOS, invalidos=1))
    parcial = medir_caso(
        _caso(_POSITIVOS, completo=False), _extraccion(_EXTRAIDOS[0], inverificables=2)
    )

    informe = agregar([completo, parcial])

    assert (informe.n_completos, informe.n_parciales, informe.casos_fallidos) == (1, 1, 0)
    assert (informe.invalidos, informe.inverificables) == (1, 2)
    assert informe.completos["award_criteria"].extraidos == 4
    assert informe.parciales["award_criteria"].extraidos == 1
    assert informe.totales == {
        "precision_completos": 0.5,
        "cobertura_completos": pytest.approx(2 / 3),
        "conservados_parciales": pytest.approx(1 / 3),
    }


def test_sin_casos_completos_los_totales_son_none() -> None:
    parcial = medir_caso(_caso(_POSITIVOS, completo=False), _extraccion())

    assert agregar([parcial]).totales == {
        "precision_completos": None,
        "cobertura_completos": None,
        "conservados_parciales": 0.0,
    }
    assert agregar([]).totales["conservados_parciales"] is None


@pytest.mark.parametrize(
    ("totales", "faltas"),
    [
        ({"precision": 0.8}, []),
        ({"precision": 0.7}, []),
        ({"precision": 0.6}, ["precision: 0.600 está por debajo del mínimo 0.7"]),
        ({"precision": None}, ["precision: sin población (mínimo 0.7)"]),
        ({}, ["precision: no se ha medido (mínimo 0.7)"]),
    ],
)
def test_comprobar_minimos(totales: dict[str, float | None], faltas: list[str]) -> None:
    assert comprobar_minimos(totales, {"precision": 0.7}) == faltas


@pytest.mark.parametrize(("documento", "cubiertos"), [(7, 1), (8, 0)])
def test_cobertura_selector_cuenta_el_positivo_si_su_pagina_entro(
    documento: int, cubiertos: int
) -> None:
    caso = _caso(
        [("correcto", _peso(60)), ("correcto", _peso(40, pagina=12)), ("incorrecto", _peso(5))],
        completo=False,
    )

    assert cobertura_selector(caso, [{"documento_id": documento, "page_number": 3}]) == {
        "award_criteria": (cubiertos, 2)
    }


def test_las_paginas_de_la_pasada_de_documentos_solo_cubren_documentos() -> None:
    caso = _caso(
        [("correcto", _peso(60, pagina=6))],
        completo=False,
        required_documents=[("correcto", _hecho("required_documents", pagina=6))],
    )
    general = [{"documento_id": 7, "page_number": 3}]
    documentos = [{"documento_id": 7, "page_number": 6}]

    assert cobertura_selector(caso, general) == {
        "required_documents": (0, 1),
        "award_criteria": (0, 1),
    }
    # La segunda llamada solo pide documentos: un criterio en esa página no
    # llega a extraerse por haberla visto.
    assert cobertura_selector(caso, general, documentos=documentos) == {
        "required_documents": (1, 1),
        "award_criteria": (0, 1),
    }


def test_minimos_desde_toma_la_peor_ejecucion_menos_dos_puntos() -> None:
    ejecuciones = [
        {"precision_completos": 0.80, "cobertura_completos": 0.61, "conservados_parciales": 0.9},
        {"precision_completos": 0.74, "cobertura_completos": 0.65, "conservados_parciales": 0.9},
        {"precision_completos": 0.79, "cobertura_completos": 0.6049, "conservados_parciales": 0.01},
    ]

    assert minimos_desde(ejecuciones, selector=0.9) == {
        "precision_completos": 0.72,
        "cobertura_completos": 0.584,
        "conservados_parciales": 0.0,
        "selector_cobertura": 0.9,
    }


def test_minimos_desde_no_inventa_un_minimo_sin_poblacion() -> None:
    sin_completos = {
        "precision_completos": None,
        "cobertura_completos": None,
        "conservados_parciales": 0.9,
    }

    with pytest.raises(ValueError, match="precision_completos"):
        minimos_desde([sin_completos], selector=0.9)
