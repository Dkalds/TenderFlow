"""El núcleo de la extracción de la ficha, sin base de datos.

``extraer_hechos`` es lo que el eval de la ficha ejecuta sobre los casos del
golden: tiene que ser el mismo camino que producción —selector, prompt,
validación de citas— y no puede abrir una conexión, porque el eval arranca sin
``DATABASE_URL``.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest

import services.rag.fact_sheet as fs
from services.rag._fact_sheet_parsing import _DOC_MAX_CONTEXT_CHARS

_TEXTO = "El criterio precio tendrá una ponderación del 60 por ciento."
_TEXTO_SOBRES = (
    "Sobre nº1: Documentación General. Contendrá el DEUC. En caso de UTE se aportará "
    "el compromiso de constitución de la UTE."
)


def _pagina(numero: int, texto: str) -> dict[str, Any]:
    return {"documento_id": 7, "page_number": numero, "tipo": "legal", "texto": texto}


_PAGINAS = [_pagina(1, _TEXTO)]
_PAGINAS_CON_SOBRES = [*_PAGINAS, _pagina(6, _TEXTO_SOBRES)]


def _hecho(pagina: int, cita: str, **campos: Any) -> dict[str, Any]:
    return {
        "description": "Hecho",
        "confidence": 0.9,
        "evidence": [{"documento_id": 7, "page_number": pagina, "quote": cita}],
        **campos,
    }


def _documento(nombre: str, cita: str, sobre: str = "sobre_a") -> dict[str, Any]:
    return _hecho(6, cita, name=nombre, scope=sobre, subsanable=None)


_SIN_NOMBRE = _hecho(1, "tendrá una ponderación del 60 por ciento", weight_pct=60)
_CRITERIO = {**_SIN_NOMBRE, "name": "Precio"}


def _llm(
    general: dict[str, Any] | None,
    criterios: dict[str, Any] | None = None,
    documentos: dict[str, Any] | None = None,
) -> Any:
    """Lo que contesta el modelo a cada pregunta; ``None`` es un stream vacío.

    Por pregunta y no por orden: las dos pasadas dedicadas van a la vez.
    """
    dedicadas = {fs._CRITERIA_QUESTION: criterios, fs._DOCUMENTS_QUESTION: documentos}

    def _contesta(*, question: str, **_: object) -> Iterator[str]:
        respuesta = dedicadas.get(question, general)
        return iter([json.dumps(respuesta)] if respuesta is not None else [])

    return patch.object(fs, "stream_llm_response", side_effect=_contesta)


def _paginas_enviadas(llm: Any, pregunta: str) -> list[int]:
    (llamada,) = [c.kwargs for c in llm.call_args_list if c.kwargs["question"] == pregunta]
    return [c["page_number"] for c in llamada["docs"][0]["chunks"]]


def _extraer(paginas: list[dict[str, Any]] = _PAGINAS) -> fs.ExtraccionHechos:
    return fs.extraer_hechos(paginas, licitacion_id="EXP-1", model="modelo-x")


def test_extraer_hechos_no_toca_los_repositorios_ni_llama_de_mas() -> None:
    sin_bd = AssertionError("el núcleo de la extracción no puede usar un repositorio")

    with (
        patch.object(fs, "DocumentosRepository", side_effect=sin_bd),
        patch.object(fs, "TenderFactSheetsRepository", side_effect=sin_bd),
        _llm({"award_criteria": [_CRITERIO]}, {"award_criteria": [_CRITERIO]}) as llm,
    ):
        resultado = _extraer()

    assert [c.weight_pct for c in resultado.facts.award_criteria] == [60]
    assert (resultado.invalidos, resultado.inverificables) == (0, 0)
    assert resultado.seleccionadas == _PAGINAS
    # Sin páginas de documentación no hay pasada de documentos.
    assert llm.call_count == 2


def test_extraer_hechos_cuenta_los_dos_tipos_de_descarte() -> None:
    cita_inventada = {**_CRITERIO, **_hecho(1, "esta frase no aparece en ninguna página")}

    with _llm({"award_criteria": [_SIN_NOMBRE, cita_inventada, _CRITERIO]}):
        resultado = _extraer()

    assert (resultado.invalidos, resultado.inverificables) == (1, 1)
    assert len(resultado.facts.award_criteria) == 1


def test_extraer_hechos_sin_texto_lanza_value_error() -> None:
    with _llm(None) as llm, pytest.raises(ValueError, match="No hay texto por página"):
        _extraer([_pagina(1, "   ")])

    llm.assert_not_called()


def test_respuesta_vacia_del_modelo_lanza_value_error() -> None:
    with _llm(None), pytest.raises(ValueError, match="respuesta vacía"):
        _extraer()


def test_un_stream_que_no_acaba_se_corta_al_tope_y_se_cierra() -> None:
    """Un proveedor que manda tokens sin parar no ocupa el hilo más que el tope."""
    cerrado = threading.Event()

    def _stream_eterno(**_: object) -> Iterator[str]:
        try:
            while True:
                time.sleep(0.01)
                yield "{"
        finally:
            cerrado.set()

    inicio = time.monotonic()
    with (
        patch.object(fs, "_TOPE_LLAMADA_SEGUNDOS", 0.05),
        patch.object(fs, "stream_llm_response", side_effect=_stream_eterno),
        pytest.raises(TimeoutError, match="superó el tope"),
    ):
        _extraer()

    assert time.monotonic() - inicio < 2
    assert cerrado.is_set(), "el stream cortado tiene que cerrarse para que el proveedor pare"


def test_sin_tokens_y_con_la_parada_activa_es_tiempo_no_proveedor() -> None:
    def _cliente_parado(*, stop: threading.Event, **_: object) -> Iterator[str]:
        assert stop.wait(2), "el tope no activó la parada del cliente"
        return iter([])

    with (
        patch.object(fs, "_TOPE_LLAMADA_SEGUNDOS", 0.05),
        patch.object(fs, "stream_llm_response", side_effect=_cliente_parado),
        pytest.raises(TimeoutError),
    ):
        _extraer()


def test_las_llamadas_de_la_ficha_caben_en_el_lock_del_job() -> None:
    from config.settings import JOBS_LOCK_TTL_SEGUNDOS_DEFAULT

    # Dos tandas: la general, y las dos dedicadas a la vez.
    tandas = 2 * fs._TOPE_LLAMADA_SEGUNDOS
    assert tandas < fs._TOPE_FICHA_SEGUNDOS < JOBS_LOCK_TTL_SEGUNDOS_DEFAULT


def test_las_dos_pasadas_dedicadas_van_a_la_vez() -> None:
    juntas = threading.Barrier(2, timeout=5)

    def _contesta(*, question: str, **_: object) -> Iterator[str]:
        if question in (fs._CRITERIA_QUESTION, fs._DOCUMENTS_QUESTION):
            juntas.wait()
        return iter([json.dumps({"award_criteria": [_CRITERIO]})])

    with patch.object(fs, "stream_llm_response", side_effect=_contesta):
        _extraer(_PAGINAS_CON_SOBRES)

    assert not juntas.broken


# ── Pasada de criterios de adjudicación ─────────────────────────────────────

_TEXTO_CUADRO = (
    "Criterios de adjudicación. Precio: 60 puntos. Plan de trabajo: 25 puntos. Equipo: 15 puntos."
)
_PAGINAS_CON_CUADRO = [_pagina(1, "Portada"), _pagina(8, _TEXTO_CUADRO)]


def _del_cuadro(nombre: str, peso: float | None, cita: str) -> dict[str, Any]:
    return _hecho(8, cita, name=nombre, weight_pct=peso)


_RESUMIDO = _del_cuadro("Criterios de adjudicación", None, "Criterios de adjudicación.")
_CUADRO = [
    _del_cuadro("Precio", 60, "Precio: 60 puntos."),
    _del_cuadro("Plan de trabajo", 25, "Plan de trabajo: 25 puntos."),
    _del_cuadro("Equipo", 15, "Equipo: 15 puntos."),
]


def test_los_criterios_salen_de_su_propia_pasada() -> None:
    """La general los resume en uno sin peso; la dedicada, con sus páginas, da cada uno."""
    with _llm({"award_criteria": [_RESUMIDO]}, {"award_criteria": _CUADRO}) as llm:
        resultado = _extraer(_PAGINAS_CON_CUADRO)

    assert _paginas_enviadas(llm, fs._CRITERIA_QUESTION) == [8]
    assert [c.weight_pct for c in resultado.facts.award_criteria] == [60, 25, 15]


_BLOQUE = _del_cuadro("Criterios técnicos", 40, "Plan de trabajo: 25 puntos. Equipo: 15 puntos.")


@pytest.mark.parametrize(
    "dedicada",
    [
        None,
        {"award_criteria": []},
        {"award_criteria": _CUADRO[:1]},
        {"award_criteria": [*_CUADRO, _BLOQUE]},
    ],
    ids=["falla", "vacia", "reparte menos", "cuenta un bloque y sus partes"],
)
def test_si_la_pasada_de_criterios_no_mejora_quedan_los_de_la_general(dedicada) -> None:
    with _llm({"award_criteria": _CUADRO}, dedicada):
        resultado = _extraer(_PAGINAS_CON_CUADRO)

    assert [c.weight_pct for c in resultado.facts.award_criteria] == [60, 25, 15]


@pytest.mark.parametrize(("lotes", "quedan"), [(1, 3), (2, 4)])
def test_una_general_que_pasa_de_100_solo_se_queda_si_hay_lotes(lotes: int, quedan: int) -> None:
    lots = [_hecho(8, "Criterios de adjudicación.", lot_number=str(n)) for n in range(1, lotes + 1)]
    general = {"award_criteria": [*_CUADRO, _BLOQUE], "lots": lots}
    with _llm(general, {"award_criteria": _CUADRO}):
        resultado = _extraer(_PAGINAS_CON_CUADRO)

    assert len(resultado.facts.award_criteria) == quedan


def test_el_examen_de_modelos_tampoco_cuenta_el_total_de_un_bloque() -> None:
    precio = {**_CUADRO[0], "criterion_type": "price"}
    with _llm({"award_criteria": [precio, *_CUADRO[1:], _BLOQUE]}):
        criterios = fs.extraer_criterios(_PAGINAS_CON_CUADRO, licitacion_id="x", model="m")

    assert [c.weight_pct for c in criterios] == [60, 25, 15]


@pytest.mark.parametrize(("leidos", "en_duda"), [(3, 0), (1, 1)])
def test_lo_dudoso_de_la_general_solo_se_olvida_si_ya_estan_los_100(
    leidos: int, en_duda: int
) -> None:
    dudoso = _del_cuadro("Memoria", 40, "Memoria técnica: 40 puntos.")
    with _llm({"award_criteria": [dudoso]}, {"award_criteria": _CUADRO[:leidos]}):
        resultado = _extraer(_PAGINAS_CON_CUADRO)

    assert resultado.inverificables == en_duda
    assert len(resultado.facts.award_criteria) == leidos


def test_un_peso_que_su_cita_no_trae_se_queda_sin_valor() -> None:
    """El modelo cuadra los 100 con un peso que no ha leído."""
    inventado = _del_cuadro("Oferta", 15, "Criterios de adjudicación.")
    with _llm({"award_criteria": []}, {"award_criteria": [*_CUADRO[:2], inventado]}):
        resultado = _extraer(_PAGINAS_CON_CUADRO)

    assert [c.weight_pct for c in resultado.facts.award_criteria] == [60, 25, None]


def test_a_igualdad_de_puntos_no_gana_el_resumen() -> None:
    sin_peso = [{**c, "weight_pct": None} for c in _CUADRO]
    with _llm({"award_criteria": sin_peso}, {"award_criteria": [_RESUMIDO]}):
        resultado = _extraer(_PAGINAS_CON_CUADRO)

    assert [c.name for c in resultado.facts.award_criteria] == [
        "Precio",
        "Plan de trabajo",
        "Equipo",
    ]


@pytest.mark.parametrize(
    ("leidos", "quedan"),
    [
        ("j45 f55 j12 j15 j10 p25 f10 f5 f5 f5 f5", "j12 j15 j10 p25 f10 f5 f5 f5 f5"),
        ("f70 p30 f30 f10 j30", "p30 f30 f10 j30"),
        ("p80 q20 q10 q5 q5", "p80 q10 q5 q5"),
        ("p50 j60 j40 f30 f20", "p50 j60 j40 f30 f20"),
        ("j50 f10 p40 q50", "j50 f10 p40 q50"),
        ("p60 j20 j10 j10", "p60 j20 j10 j10"),
        ("p50 f50 j25 j15 j10", "p50 f50 j25 j15 j10"),
        ("f60 f30 f20 f10 j10", "f60 f30 f20 f10 j10"),
        ("p60 j20 j10 j10 f10", "p60 j20 j10 j10 f10"),
        ("p60 j40 p60 j25 j15", "p60 j40 p60 j25 j15"),
        ("f60 j40 p40 f15", "j40 p40 f15"),
        ("f10 f20 j45 p5 f50 j45 p5", "f10 f20 j45 p5 f50 j45 p5"),
    ],
    ids=[
        "los dos bloques, a uno le falta una parte",
        "el bloque sin partes se queda",
        "para al llegar a 100, aunque 5 + 5 sumen el 10",
        "el precio no es el total de las fórmulas",
        "dos que valen lo mismo no son un bloque y su parte",
        "sin pasar de 100 no se toca",
        "quitarlo no basta, sobra otro",
        "el precio leído como fórmula",
        "sobran menos puntos de los que tiene",
        "dos lotes, cada uno con sus criterios",
        "al bloque le falta una parte: quedan 95",
        "dos lotes a medias: no se quitan en cadena",
    ],
)
def test_de_una_que_pasa_de_100_se_quita_el_total_de_cada_bloque(leidos: str, quedan: str) -> None:
    tipos = {"j": "judgement", "f": "automatic", "p": "price", "q": "quality"}
    criterios = [
        fs.WeightedCriterion(
            name=x, description=x, confidence=1, weight_pct=float(x[1:]), criterion_type=tipos[x[0]]
        )
        for x in leidos.split()
    ]
    assert [c.name for c in fs._sin_totales(criterios)] == quedan.split()


@pytest.mark.parametrize("lotes", [1, 2])
def test_la_general_sin_sus_totales_gana_a_una_dedicada_mas_corta(lotes: int) -> None:
    """Se queda el umbral eliminatorio del bloque. Los lotes comparten los mismos criterios."""
    partes = [
        {**c, "criterion_type": t}
        for c, t in zip(_CUADRO, ("price", "judgement", "judgement"), strict=True)
    ]
    bloque = {**_BLOQUE, "criterion_type": "judgement", "minimum_threshold_points": 20}
    lots = [_hecho(8, "Criterios de adjudicación.", lot_number=str(n)) for n in range(1, lotes + 1)]
    with _llm({"award_criteria": [bloque, *partes], "lots": lots}, {"award_criteria": _CUADRO[:1]}):
        resultado = _extraer(_PAGINAS_CON_CUADRO)

    leidos = [(c.weight_pct, c.minimum_threshold_points) for c in resultado.facts.award_criteria]
    assert leidos == [(60, None), (25, None), (15, None), (None, 20)]


def test_a_una_general_que_pasa_de_100_le_gana_una_a_la_que_le_falta_algo() -> None:
    """192 puntos con los dos bloques y sus partes, frente a 92 sin contar nada dos veces."""
    general = {"award_criteria": [*_CUADRO, _BLOQUE]}
    with _llm(general, {"award_criteria": _CUADRO[:2]}):
        resultado = _extraer(_PAGINAS_CON_CUADRO)

    assert [c.weight_pct for c in resultado.facts.award_criteria] == [60, 25]


def test_a_igual_distancia_de_100_gana_la_que_no_cuenta_doble() -> None:
    plan = _del_cuadro("Plan", 35, "Plan de trabajo: 25 puntos.")  # su cita no trae el 35
    general = {"award_criteria": [*_CUADRO, _BLOQUE]}
    with _llm(general, {"award_criteria": [_CUADRO[0], plan]}):
        resultado = _extraer(_PAGINAS_CON_CUADRO)

    assert [c.weight_pct for c in resultado.facts.award_criteria] == [60, None]


@pytest.mark.parametrize("bloques", [1, 3], ids=["140", "220"])
@pytest.mark.parametrize("dedicada", [_CUADRO[2:], [_RESUMIDO]], ids=["15 puntos", "sin pesos"])
def test_una_general_que_pasa_de_100_no_la_cambia_una_lectura_a_medias(bloques, dedicada) -> None:
    general = {"award_criteria": [*_CUADRO, *[_BLOQUE] * bloques]}
    with _llm(general, {"award_criteria": dedicada}):
        resultado = _extraer(_PAGINAS_CON_CUADRO)

    assert len(resultado.facts.award_criteria) == 3 + bloques


def test_el_umbral_eliminatorio_de_la_general_no_se_pierde() -> None:
    juicio = {**_BLOQUE, "minimum_threshold_points": 25}
    with _llm({"award_criteria": [_CUADRO[0], juicio]}, {"award_criteria": _CUADRO}):
        resultado = _extraer(_PAGINAS_CON_CUADRO)

    leidos = [(c.weight_pct, c.minimum_threshold_points) for c in resultado.facts.award_criteria]
    assert leidos == [(60, None), (25, None), (15, None), (None, 25)]


def test_la_pasada_de_criterios_no_tapa_una_respuesta_cortada() -> None:
    """Lo demás del pliego no se leyó: sin segundo lector se reintenta, no se guarda."""
    entera = json.dumps({"award_criteria": _CUADRO[:2]})

    def _contesta(*, question: str, **_: object) -> Iterator[str]:
        criterios = json.dumps({"award_criteria": _CUADRO})
        yield criterios if question == fs._CRITERIA_QUESTION else entera[:-20]

    with (
        patch.object(fs, "stream_llm_response", side_effect=_contesta),
        patch("services.modelos_llm.sin_examinar", return_value=False),
        patch("services.modelos_llm.segundo_lector", return_value=None),
        pytest.raises(fs.RespuestaCortadaError),
    ):
        _extraer(_PAGINAS_CON_CUADRO)


# ── Pasada de documentos a presentar (v7) ───────────────────────────────────


def test_la_pasada_de_documentos_va_aparte_y_se_fusiona_sin_repetir() -> None:
    general = {
        "award_criteria": [_CRITERIO],
        "required_documents": [_documento("deuc ", "Contendrá el DEUC", "otro")],
    }
    dedicada = {
        "required_documents": [
            _documento("DEUC", "Contendrá el DEUC"),
            _documento("Compromiso de constitución de UTE", "compromiso de constitución de la UTE"),
        ]
    }

    with _llm(general, None, dedicada) as llm:
        resultado = _extraer(_PAGINAS_CON_SOBRES)

    assert llm.call_count == 3
    assert _paginas_enviadas(llm, fs._DOCUMENTS_QUESTION) == [6]
    # El DEUC de la pasada dedicada manda (con su sobre); el de la general no se repite.
    assert [(d.name, d.scope) for d in resultado.facts.required_documents] == [
        ("DEUC", "sobre_a"),
        ("Compromiso de constitución de UTE", "sobre_a"),
    ]
    assert len(resultado.facts.award_criteria) == 1


def test_si_la_pasada_de_documentos_falla_queda_la_ficha_general() -> None:
    with _llm({"required_documents": [_documento("DEUC", "Contendrá el DEUC")]}, None, None):
        resultado = _extraer(_PAGINAS_CON_SOBRES)

    assert [d.name for d in resultado.facts.required_documents] == ["DEUC"]


def test_los_descartes_de_la_pasada_de_documentos_cuentan() -> None:
    dedicada = {"required_documents": [_documento("Inventado", "frase que no está en el pliego")]}

    with _llm({"award_criteria": [_CRITERIO]}, None, dedicada):
        resultado = _extraer(_PAGINAS_CON_SOBRES)

    assert resultado.inverificables == 1
    assert resultado.facts.required_documents == []


def test_la_pasada_de_documentos_ordena_por_terminos_y_respeta_su_presupuesto() -> None:
    paginas = [
        _pagina(1, _TEXTO),
        _pagina(2, "declaración responsable"),
        _pagina(3, "Sobre nº 1: DEUC y declaración responsable."),
        _pagina(4, "DEUC " + "x" * _DOC_MAX_CONTEXT_CHARS),
    ]

    with _llm({"award_criteria": [_CRITERIO]}, None, {"required_documents": []}) as llm:
        _extraer(paginas)

    # La 1 no habla de documentación ni entra como portada; la 4 no cabe
    # después de la 3, que puntúa más.
    assert _paginas_enviadas(llm, fs._DOCUMENTS_QUESTION) == [2, 3]


@pytest.mark.parametrize("pregunta", [fs._DOCUMENTS_QUESTION, fs._CRITERIA_QUESTION])
def test_las_preguntas_dedicadas_caben_en_el_limite(pregunta: str) -> None:
    from llm.client import MAX_INTERNAL_QUESTION_LEN

    assert len(pregunta) <= MAX_INTERNAL_QUESTION_LEN
