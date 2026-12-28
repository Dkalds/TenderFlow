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


def _llm(*respuestas: dict[str, Any] | None) -> Any:
    """El modelo contesta una respuesta por llamada; ``None`` es un stream vacío."""
    return patch.object(
        fs,
        "stream_llm_response",
        side_effect=[iter([json.dumps(r)] if r is not None else []) for r in respuestas],
    )


def _extraer(paginas: list[dict[str, Any]] = _PAGINAS) -> fs.ExtraccionHechos:
    return fs.extraer_hechos(paginas, licitacion_id="EXP-1", model="modelo-x")


def test_extraer_hechos_no_toca_los_repositorios_y_llama_una_vez() -> None:
    sin_bd = AssertionError("el núcleo de la extracción no puede usar un repositorio")

    with (
        patch.object(fs, "DocumentosRepository", side_effect=sin_bd),
        patch.object(fs, "TenderFactSheetsRepository", side_effect=sin_bd),
        _llm({"award_criteria": [_CRITERIO]}) as llm,
    ):
        resultado = _extraer()

    assert [c.weight_pct for c in resultado.facts.award_criteria] == [60]
    assert (resultado.invalidos, resultado.inverificables) == (0, 0)
    assert resultado.seleccionadas == _PAGINAS
    # Sin páginas de documentación no hay segunda pasada.
    assert llm.call_count == 1


def test_extraer_hechos_cuenta_los_dos_tipos_de_descarte() -> None:
    cita_inventada = {**_CRITERIO, **_hecho(1, "esta frase no aparece en ninguna página")}

    with _llm({"award_criteria": [_SIN_NOMBRE, cita_inventada, _CRITERIO]}):
        resultado = _extraer()

    assert (resultado.invalidos, resultado.inverificables) == (1, 1)
    assert len(resultado.facts.award_criteria) == 1


def test_extraer_hechos_sin_texto_lanza_value_error() -> None:
    with _llm() as llm, pytest.raises(ValueError, match="No hay texto por página"):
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


def test_las_dos_llamadas_de_la_ficha_caben_en_el_lock_del_job() -> None:
    from config.settings import JOBS_LOCK_TTL_SEGUNDOS_DEFAULT

    assert 2 * fs._TOPE_LLAMADA_SEGUNDOS < JOBS_LOCK_TTL_SEGUNDOS_DEFAULT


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

    with _llm(general, dedicada) as llm:
        resultado = _extraer(_PAGINAS_CON_SOBRES)

    assert llm.call_count == 2
    segunda = llm.call_args_list[1].kwargs
    assert segunda["question"] == fs._DOCUMENTS_QUESTION
    assert [c["page_number"] for c in segunda["docs"][0]["chunks"]] == [6]
    # El DEUC de la pasada dedicada manda (con su sobre); el de la general no se repite.
    assert [(d.name, d.scope) for d in resultado.facts.required_documents] == [
        ("DEUC", "sobre_a"),
        ("Compromiso de constitución de UTE", "sobre_a"),
    ]
    assert len(resultado.facts.award_criteria) == 1


def test_si_la_pasada_de_documentos_falla_queda_la_ficha_general() -> None:
    with _llm({"required_documents": [_documento("DEUC", "Contendrá el DEUC")]}, None):
        resultado = _extraer(_PAGINAS_CON_SOBRES)

    assert [d.name for d in resultado.facts.required_documents] == ["DEUC"]


def test_los_descartes_de_la_pasada_de_documentos_cuentan() -> None:
    dedicada = {"required_documents": [_documento("Inventado", "frase que no está en el pliego")]}

    with _llm({"award_criteria": [_CRITERIO]}, dedicada):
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

    with _llm({"award_criteria": [_CRITERIO]}, {"required_documents": []}) as llm:
        _extraer(paginas)

    chunks = llm.call_args_list[1].kwargs["docs"][0]["chunks"]
    # La 1 no habla de documentación ni entra como portada; la 4 no cabe
    # después de la 3, que puntúa más.
    assert [c["page_number"] for c in chunks] == [2, 3]


def test_la_pregunta_de_documentos_cabe_en_el_limite() -> None:
    from llm.client import MAX_INTERNAL_QUESTION_LEN

    assert len(fs._DOCUMENTS_QUESTION) <= MAX_INTERNAL_QUESTION_LEN
