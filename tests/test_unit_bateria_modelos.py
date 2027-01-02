"""La batería que decide para qué sirve un modelo, y la lectura del pliego sin CPV."""

from __future__ import annotations

import itertools
import json
import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace

import httpx2 as httpx
import pytest

from llm.budget import LLMBudgetExceeded
from llm.providers import LLMAuthError, LLMModelUnavailableError
from services import bateria_modelos as bateria
from services import lectura_pliego
from services.bateria_modelos import BATERIAS, Caso, ModeloMudoError, evaluar
from services.llm_tech_labeling import RespuestaVaciaError
from services.rag import fact_sheet
from shared.tender_facts import EvidenceRef, WeightedCriterion

_MODELO = "qwen/qwen4-35b-a3b"


_RELOJ = {"ahora": 0.0, "por_respuesta": 0.0}


def _casos(prueba: Callable[[str, str], int], n: int = 10) -> list[Caso]:
    def _tarda(modelo: str, grupo: str) -> int:
        _RELOJ["ahora"] += _RELOJ["por_respuesta"]
        return prueba(modelo, grupo)

    return [
        Caso(grupo=g, posibles=1, probar=lambda m, g=g: _tarda(m, g))  # type: ignore[misc]  # lambda del test
        for _ in range(n)
        for g in ("si", "no")
    ]


def _siempre() -> bool:
    return True


@pytest.fixture
def reloj(monkeypatch: pytest.MonkeyPatch) -> Callable[[float], None]:
    """Cada respuesta tarda lo que se diga."""

    def _fijar(segundos: float) -> None:
        monkeypatch.setitem(_RELOJ, "por_respuesta", segundos)
        monkeypatch.setattr(bateria.time, "monotonic", lambda: _RELOJ["ahora"])

    return _fijar


def test_un_modelo_rapido_que_acierta_es_apto(reloj) -> None:
    reloj(2.0)
    e = evaluar(_MODELO, "etiquetado", _casos(lambda _m, _g: 1), seguir=_siempre)
    assert e is not None
    assert (e.estado, e.medida, e.casos, e.latencia_s) == ("apto", 1.0, 20, 2.0)


def test_uno_que_acierta_despacio_solo_vale_para_lotes(reloj) -> None:
    reloj(30.0)
    e = evaluar(_MODELO, "etiquetado", _casos(lambda _m, _g: 1), seguir=_siempre)
    assert e is not None and e.estado == "lento"


def test_uno_demasiado_lento_se_descarta_sin_acabar(reloj) -> None:
    reloj(85.0)
    e = evaluar(_MODELO, "etiquetado", _casos(lambda _m, _g: 1), seguir=_siempre)
    assert e is not None
    assert (e.estado, e.casos) == ("descartado", 3)


def test_decir_que_si_a_todo_no_aprueba(reloj) -> None:
    """La media de una clase buena no tapa a la otra, y se corta pronto."""
    reloj(1.0)
    e = evaluar(_MODELO, "etiquetado", _casos(lambda _m, g: int(g == "si")), seguir=_siempre)
    assert e is not None
    assert e.estado == "descartado"
    assert e.casos < 20


def test_una_respuesta_ilegible_es_un_fallo_y_no_corta(reloj) -> None:
    reloj(1.0)
    llamadas = itertools.count()

    def _prueba(_m: str, _g: str) -> int:
        if next(llamadas) == 0:
            raise ValueError("JSON ilegible")
        return 1

    e = evaluar(_MODELO, "etiquetado", _casos(_prueba), seguir=_siempre)
    assert e is not None
    assert (e.estado, e.medida) == ("apto", 0.95)


@pytest.mark.parametrize(
    "fallo",
    [
        RespuestaVaciaError(),
        fact_sheet.RespuestaVaciaError("vacía"),
        TimeoutError("cortada"),
        httpx.RemoteProtocolError("a medias"),
    ],
)
@pytest.mark.parametrize("segundos", [1.0, 90.0])
def test_tres_fallos_seguidos_son_un_modelo_mudo(reloj, segundos: float, fallo: Exception) -> None:
    """Puede ser NVIDIA y no el modelo: ni suspende ni cuenta como lento."""
    reloj(segundos)

    def _falla(_m: str, _g: str) -> int:
        raise fallo

    with pytest.raises(ModeloMudoError, match=type(fallo).__name__):
        evaluar(_MODELO, "etiquetado", _casos(_falla), seguir=_siempre)


def _calla_cada(n: int) -> Callable[[str, str], int]:
    preguntas = itertools.count(1)

    def _prueba(_m: str, _g: str) -> int:
        if next(preguntas) % n == 0:
            raise RespuestaVaciaError
        return 1

    return _prueba


def test_un_silencio_suelto_no_suspende_al_que_acierta(reloj) -> None:
    reloj(1.0)
    e = evaluar(_MODELO, "etiquetado", _casos(_calla_cada(4)), seguir=_siempre)
    assert e is not None
    assert (e.estado, e.medida) == ("apto", 1.0)


def test_con_demasiados_silencios_no_hay_examen(reloj) -> None:
    reloj(1.0)
    with pytest.raises(ModeloMudoError):
        evaluar(_MODELO, "etiquetado", _casos(_calla_cada(2)), seguir=_siempre)


def test_lo_que_no_contesta_no_tapa_un_suspenso(reloj) -> None:
    """Al quitar preguntas, los fallos que quedan pesan más."""
    reloj(1.0)
    respuestas = iter([0, 1, 1, None])

    def _prueba(_m: str) -> int:
        aciertos = next(respuestas)
        if aciertos is None:
            raise RespuestaVaciaError
        return aciertos

    casos = [Caso("pesos", n, _prueba) for n in (4, 1, 1, 3)]
    e = evaluar(_MODELO, "fichas", casos, seguir=_siempre)
    assert e is not None and e.estado == "descartado"


@pytest.mark.parametrize(
    "error", [LLMBudgetExceeded("daily", 5.0, 5.0), LLMAuthError(model=_MODELO, status_code=401)]
)
def test_sin_presupuesto_o_sin_clave_no_se_juzga_al_modelo(error: Exception) -> None:
    def _falla(_m: str, _g: str) -> int:
        raise error

    with pytest.raises(type(error)):
        evaluar(_MODELO, "etiquetado", _casos(_falla), seguir=_siempre)


def test_un_modelo_retirado_se_descarta_al_primer_caso(reloj) -> None:
    reloj(1.0)

    def _retirado(m: str, _g: str) -> int:
        raise LLMModelUnavailableError(model=m, status_code=404)

    e = evaluar(_MODELO, "etiquetado", _casos(_retirado), seguir=_siempre)
    assert e is not None
    assert (e.estado, e.medida, e.casos) == ("descartado", None, 1)


def test_sin_tiempo_no_queda_media_evaluacion(reloj) -> None:
    reloj(1.0)
    quedan = iter([True, True, False])
    casos = _casos(lambda _m, _g: 1)
    assert evaluar(_MODELO, "etiquetado", casos, seguir=lambda: next(quedan)) is None


# ── Lectura del pliego ──────────────────────────────────────────────────────


def _pagina(texto: str, numero: int = 1) -> dict[str, object]:
    return {"texto": texto, "page_number": numero, "documento_id": 1}


def test_el_texto_empieza_en_el_objeto_y_no_lleva_cpv() -> None:
    texto = lectura_pliego.texto_del_pliego(
        [
            _pagina("ÍNDICE\n1. Objeto del contrato ........ 3"),  # type: ignore[list-item]  # solo lo que se lee
            _pagina("Portada con sello", 2),  # type: ignore[list-item]
            _pagina("1. OBJETO. Suministro de portátiles, CPV 30213100-6 y 30230000.", 3),  # type: ignore[list-item]
        ]
    )
    assert texto.startswith("1. OBJETO. Suministro")
    assert "302" not in texto


@pytest.mark.parametrize(
    "codigo",
    ["48000000", "48000000-8", "48000000 - 8", "48.000.000-8", "48 000 000", "72.26.71.00"],
)
def test_el_cpv_se_borra_se_escriba_como_se_escriba(codigo: str) -> None:
    texto = f"Objeto: soporte (CPV {codigo}), firmado el 30.12.2026, lote 2.1.3"
    limpio = lectura_pliego.texto_del_pliego([_pagina(texto)])  # type: ignore[list-item]  # solo lo que se lee
    assert limpio == "Objeto: soporte (CPV ), firmado el 30.12.2026, lote 2.1.3"


def test_encontrar_el_objeto_no_depende_de_lo_largo_del_renglon() -> None:
    """De menos a más: si vuelve a crecer de más, falla en el primero en vez de no acabar."""
    for puntos in (20_000, 100_000):
        pagina = _pagina(f"1{'.' * puntos}x\n1.1. Objeto: soporte")
        inicio = time.process_time()
        texto = lectura_pliego.texto_del_pliego([pagina])  # type: ignore[list-item]  # solo lo que se lee
        assert time.process_time() - inicio < 1, puntos
        assert texto == "1.1. Objeto: soporte"


@pytest.fixture
def responde(monkeypatch: pytest.MonkeyPatch) -> Callable[[object], list[dict[str, object]]]:
    llamadas: list[dict[str, object]] = []

    def _fijar(respuesta: object) -> list[dict[str, object]]:
        def _stream(**kwargs: object) -> Iterator[str]:
            llamadas.append(kwargs)
            yield respuesta if isinstance(respuesta, str) else json.dumps(respuesta)

        monkeypatch.setattr(lectura_pliego, "stream_llm_response", _stream)
        return llamadas

    return _fijar


_TEXTO = "1. Objeto. Suministro de ordenadores portátiles para el Ayuntamiento."


def test_una_lectura_vale_si_su_cita_esta_en_el_pliego(responde) -> None:
    llamadas = responde({"es_ti": True, "cita": "suministro de ordenadores portatiles"})
    assert lectura_pliego.leer(_TEXTO, model=_MODELO) is True
    assert llamadas[0]["fallback"] is False


@pytest.mark.parametrize("cita", ["", "servidores en la nube"])
def test_sin_cita_literal_la_lectura_no_dice_nada(responde, cita: str) -> None:
    responde({"es_ti": True, "cita": cita})
    assert lectura_pliego.leer(_TEXTO, model=_MODELO) is None


def test_un_vacio_no_es_una_respuesta(responde) -> None:
    responde(" ")
    with pytest.raises(RespuestaVaciaError):
        lectura_pliego.leer(_TEXTO, model=_MODELO)


# ── Fichas ──────────────────────────────────────────────────────────────────


def test_los_pesos_se_cuentan_una_vez_cada_uno() -> None:
    criterios = [SimpleNamespace(weight_pct=p) for p in (60.0, 20.2, None, 20.0)]
    assert bateria.pesos_encontrados([60.0, 20.0, 20.0], criterios) == 3
    assert bateria.pesos_encontrados([50.0, 50.0], [SimpleNamespace(weight_pct=50.0)]) == 1


_PLIEGO = (
    "Precio 60 puntos. Calidad 40 puntos: memoria 25 y equipo 15. Plazo de 30 días. "
    "Mejoras: veinte puntos."
)


@pytest.mark.parametrize(
    ("leidos", "aciertos"),
    [
        ("60 40", 2),
        ("60 25 15", 1),  # el 40, por partes: está en el pliego y suma 100
        ("60 40 25 15", 2),  # el bloque y sus partes
        ("60 45 25 15", 0),  # las partes, con un total que no está en el pliego
        ("60 20", 1),  # «veinte puntos», en letra
        ("60 33", 0),  # el pliego no escribe ningún 33
        ("60 40 30", 1),  # el 30 son días: reparte 130
        ("60 40 60 40", 0),
        ("33 7", 0),  # fallar más de lo que vale un pliego no resta a los demás
    ],
)
def test_un_peso_inventado_resta_y_un_desglose_no(monkeypatch, leidos: str, aciertos: int) -> None:
    cita = EvidenceRef(documento_id=1, page_number=1, quote=_PLIEGO)
    criterios = [
        WeightedCriterion(
            name=p,
            description=p,
            confidence=1,
            weight_pct=float(p),
            criterion_type="price" if p == "60" else "judgement",
            evidence=[cita],
        )
        for p in leidos.split()
    ]
    monkeypatch.setattr(fact_sheet, "extraer_criterios", lambda *_a, **_k: criterios)
    # En otra página sí hay un 33 y un 7: lo que cuenta es la que cita.
    paginas = [_pagina(_PLIEGO), _pagina("Cláusula 33. Lote 7.", 2)]
    assert bateria._probar_ficha("x", paginas, [60.0, 40.0], None, _MODELO) == aciertos  # type: ignore[arg-type]  # solo lo que se lee


def test_solo_sirve_el_pliego_que_escribe_sus_pesos() -> None:
    """Un peso que el pliego no dice no lo puede encontrar ningún modelo."""
    pesos = [60.0, 12.5]
    assert bateria.escribe_los_pesos([_pagina("Precio: 60 puntos. Plazo: 12,5 puntos")], pesos)  # type: ignore[list-item]
    assert not bateria.escribe_los_pesos([_pagina("Precio: 160 puntos. Plazo: 12,5")], pesos)  # type: ignore[list-item]


def test_un_pliego_que_una_de_las_dos_preguntas_no_contesto_no_cuenta(monkeypatch) -> None:
    """Contarlo solo para la otra compararía notas de pliegos distintos."""

    def _extraer(_paginas, *, licitacion_id: str, model: str, pregunta: str | None):
        # La vigente falla el pliego 0, justo el que la candidata deja sin contestar.
        if licitacion_id == "0" and pregunta == "Texto":
            raise fact_sheet.RespuestaVaciaError("vacía")
        bien = licitacion_id != ("1" if pregunta == "Texto" else "0")
        return [SimpleNamespace(weight_pct=60.0 if bien else 1.0, evidence=[])]

    guardado: dict[str, object] = {}
    monkeypatch.setattr(
        bateria, "_expedientes_fichas", lambda: [(str(i), [], [60.0]) for i in range(8)]
    )
    monkeypatch.setattr(fact_sheet, "extraer_criterios", _extraer)
    monkeypatch.setattr(bateria.registros, "registrar", lambda *_a, **k: guardado.update(k))
    pregunta = fact_sheet.Pregunta("v-nueva", "Texto")
    assert bateria.examinar_pregunta(pregunta, _MODELO, seguir=_siempre) is False
    assert guardado["datos"] == {"modelo": _MODELO, "medida": 0.8571, "vigente": 1.0}


def test_cada_tarea_tiene_su_vara() -> None:
    assert set(BATERIAS) == {"etiquetado", "fichas"}
