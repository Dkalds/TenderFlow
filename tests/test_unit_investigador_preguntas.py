"""De la frase a la respuesta: qué hace el servicio con lo que elige la IA (sin IA ni BD)."""

from __future__ import annotations

import json
import logging
import sys
import threading
from collections.abc import Iterator
from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from db.repositories.investigador_ficha import Listado
from llm.budget import LLMBudgetExceeded
from llm.herramientas import Eleccion, Herramienta, SinEleccion
from llm.prompts import ChatMessage
from services.investigador import preguntas
from shared.dto import (
    AvisoInvestigador,
    Cifra,
    ContratoEncontrado,
    Criba,
    CribaIn,
    Ficha,
    FilaRanking,
    PreguntaIn,
    ResumenRanking,
)

HOY = date(2026, 12, 30)


class _Ia:
    """``elegir_herramienta`` de mentira: devuelve ``eligira`` y apunta lo que recibe."""

    def __init__(self) -> None:
        self.eligira: Eleccion | Exception = Eleccion("buscar", {"tecnologias": ["SAP"]})
        #: Lo que elige cuando razona, si es otra cosa.
        self.razonando: Eleccion | Exception | None = None
        self.llamadas: list[tuple[str, list[ChatMessage], dict[str, Herramienta], float]] = []
        self.razonar: list[bool] = []
        self.topes: list[float | None] = []
        #: Lo que contesta el otro modelo, y los mensajes con que se le pregunta.
        self.reserva: Eleccion | Exception = SinEleccion("proveedor")
        self.a_la_reserva: list[tuple[list[ChatMessage], bool]] = []

    def __call__(
        self,
        system: str,
        messages: list[ChatMessage],
        herramientas: Any,
        *,
        plazo_s: float,
        razonar: bool,
        tope_peticion_s: float | None,
        modelo: str | None = None,
    ) -> Eleccion:
        if modelo is not None:
            self.a_la_reserva.append((messages, razonar))
            if isinstance(self.reserva, Exception):
                raise self.reserva
            return self.reserva
        por_nombre = {h.nombre: h for h in herramientas}
        self.llamadas.append((system, messages, por_nombre, plazo_s))
        self.razonar.append(razonar)
        self.topes.append(tope_peticion_s)
        elige = self.razonando if razonar and self.razonando else self.eligira
        if isinstance(elige, Exception):
            raise elige
        return elige


@pytest.fixture
def ia(monkeypatch: pytest.MonkeyPatch) -> _Ia:
    falsa = _Ia()
    monkeypatch.setattr(preguntas, "elegir_herramienta", falsa)
    monkeypatch.setattr(preguntas, "ministerios", lambda: ["Ministerio de Defensa"])
    preguntas._fichas.clear()
    return falsa


def _contrato(id_externo: str) -> ContratoEncontrado:
    vacios = dict.fromkeys(ContratoEncontrado.model_fields)
    return ContratoEncontrado(
        **vacios | {"id_externo": id_externo, "titulo": "T", "adjudicatarias": [], "dudas": []}
    )


class _Bd:
    def __init__(self) -> None:
        self.listado = Listado([_contrato("a")], 1, [], 0, [])
        self.sin_resolver: list[str] = []
        self.cercanos_pedidos: list[Ficha] = []
        self.firmes: dict[str, list[str]] = {}


@pytest.fixture
def bd(monkeypatch: pytest.MonkeyPatch) -> _Bd:
    falsa = _Bd()

    def listado(ficha: Ficha, firmes: Any, **_: Any) -> Listado:
        falsa.firmes = dict(firmes)
        return falsa.listado

    def cercanos(ficha: Ficha, firmes: Any, **_: Any) -> list[ContratoEncontrado]:
        falsa.cercanos_pedidos.append(ficha)
        return [_contrato("cerca")]

    aviso = AvisoInvestigador(tipo="posibles_repetidos", n=1)
    monkeypatch.setattr(preguntas.repo, "listado", listado)
    monkeypatch.setattr(preguntas.repo, "cercanos", cercanos)
    monkeypatch.setattr(
        preguntas.repo,
        "ranking",
        lambda *_, **__: (
            [FilaRanking(clave="1", nombre="ACME", contratos=2, importe=3.0)],
            ResumenRanking(contratos=2, con_nombre=2, nombres=1, participaciones=2),
            [aviso],
        ),
    )
    monkeypatch.setattr(
        preguntas.repo,
        "cifras",
        lambda *_, **__: ([Cifra(anio=None, valor=7.0, contratos=7)], [aviso]),
    )
    monkeypatch.setattr(preguntas.repo, "nombres_sin_resolver", lambda _: falsa.sin_resolver)
    monkeypatch.setattr(preguntas.repo, "organismos_incluidos", lambda _: ["INTA"])
    monkeypatch.setattr(
        preguntas.tecnologias_diccionario, "vigente", lambda: ({"SAP": ["SAP", "S/4HANA"]}, "v1")
    )
    return falsa


def _traducir(frase: str | None = "contratos de SAP", **resto: Any) -> preguntas.Traduccion:
    return preguntas.traducir(PreguntaIn(frase=frase, **resto), hoy=HOY)


# ── traducir ─────────────────────────────────────────────────────────────


def test_la_ia_rellena_la_ficha(ia: _Ia) -> None:
    ia.eligira = Eleccion(
        "buscar", {"tecnologias": ["SAP"], "ministerio": "Ministerio de Defensa", "baja_min": 20}
    )
    t = _traducir("SAP en defensa con baja superior al 20 %")
    assert t.salida == "resultado"
    assert t.ficha == Ficha(tecnologias=("SAP",), ministerio="Ministerio de Defensa", baja_min=20)
    [(system, mensajes, herramientas, plazo)] = ia.llamadas
    assert "2026-12-30" in system
    assert mensajes == [{"role": "user", "content": "SAP en defensa con baja superior al 20 %"}]
    assert set(herramientas) == {"buscar", "sin_datos", "no_cubierto"}
    assert 19 < plazo <= 20
    assert ia.topes == [4]
    assert ia.razonar == [False]
    campos = herramientas["buscar"].parametros["properties"]
    assert isinstance(campos, dict)
    assert set(campos) == set(Ficha.model_fields)
    assert campos["ministerio"]["enum"] == ["Ministerio de Defensa"]
    assert "SAP" in campos["tecnologias"]["items"]["enum"]


@pytest.mark.parametrize(
    "mala",
    [Eleccion("buscar", {"salida": "gasto"}), SinEleccion("argumentos")],
)
def test_lo_que_sale_mal_se_repite_razonando(ia: _Ia, mala: Eleccion | Exception) -> None:
    ia.eligira = mala
    ia.razonando = Eleccion("buscar", {"salida": "suma_adjudicado"})
    t = _traducir("cuánto se ha adjudicado")
    assert t.ficha == Ficha(salida="suma_adjudicado")
    assert ia.razonar == [False, True]
    assert ia.topes == [4, None]
    assert 19 < ia.llamadas[1][3] <= 20


def test_unas_comillas_de_mas_no_invalidan_la_ficha(ia: _Ia) -> None:
    ia.eligira = Eleccion("buscar", {"tecnologias": '["SAP"]', "salida": '"recuento"'})
    assert _traducir("cuántos de SAP").ficha == Ficha(tecnologias=("SAP",), salida="recuento")
    assert ia.razonar == [False]
    ia.eligira = Eleccion("buscar", {"salida": '"recuento'})
    assert _traducir("otra pregunta").salida == "palabras"


def test_una_lista_sin_comillas_vale_si_es_de_uno(ia: _Ia) -> None:
    ia.eligira = Eleccion("buscar", {"organos": "[Junta de Andalucía]", "tecnologias": "[SAP]"})
    assert _traducir().ficha == Ficha(organos=("Junta de Andalucía",), tecnologias=("SAP",))
    assert ia.razonar == [False]
    # Con comas no se sabe si es un nombre o son dos.
    ia.eligira = Eleccion("buscar", {"organos": "[Consejería de Ciencia, Innovación]"})
    assert _traducir("otra pregunta").salida == "palabras"


def test_un_valor_suelto_vale_por_su_lista_y_al_reves(ia: _Ia) -> None:
    ia.eligira = Eleccion("buscar", {"texto": "prestaciones sociales", "sector": ["sanidad"]})
    assert _traducir().ficha == Ficha(texto=("prestaciones sociales",), sector="sanidad")
    assert ia.razonar == [False]
    ia.eligira = Eleccion("buscar", {"tecnologias": ["Salesforce"]})
    assert _traducir("las de Salesforce").ficha == Ficha(tecnologias=("SALESFORCE",))
    ia.eligira = Eleccion("buscar", {"texto": '["prestaciones'})
    assert _traducir("otra pregunta").salida == "palabras"


@pytest.mark.parametrize("motivo", ["plazo", "proveedor"])
def test_si_no_contesta_no_se_razona(ia: _Ia, motivo: Any) -> None:
    ia.eligira = SinEleccion(motivo)
    assert _traducir().motivo == "ia_no_disponible"
    assert ia.razonar == [False]


@pytest.fixture
def atasco(ia: _Ia, monkeypatch: pytest.MonkeyPatch) -> Iterator[threading.Event]:
    """El modelo de siempre no contesta hasta que se suelta."""
    suelta = threading.Event()

    def elegir(*args: Any, modelo: str | None = None, **kwargs: Any) -> Eleccion:
        if modelo is None:
            suelta.wait(10)
        return ia(*args, modelo=modelo, **kwargs)

    monkeypatch.setattr(preguntas, "elegir_herramienta", elegir)
    monkeypatch.setattr(preguntas, "_ESPERA_RESERVA_S", 0.01)
    yield suelta
    suelta.set()


@pytest.mark.usefixtures("atasco")
def test_si_tarda_se_pregunta_a_otro_modelo_y_gana_el_primero(ia: _Ia) -> None:
    ia.reserva = Eleccion("buscar", {"tecnologias": ["ORACLE"]})
    vigente = Ficha(tecnologias=("SAP",))
    t = _traducir("¿y las de Oracle?", anteriores=("licitaciones de SAP",), ficha=vigente)
    assert t.ficha == Ficha(tecnologias=("ORACLE",))
    # Razona, y sin las frases anteriores: copiaría la respuesta de relleno que llevan.
    [([mensaje], razonar)] = ia.a_la_reserva
    assert razonar
    assert "Ficha vigente" in mensaje["content"]


def test_si_la_reserva_no_sabe_se_espera_al_de_siempre(
    ia: _Ia, atasco: threading.Event, monkeypatch: pytest.MonkeyPatch
) -> None:
    elegir = preguntas.elegir_herramienta

    def suelta_al_preguntar_a_la_reserva(*args: Any, **kwargs: Any) -> Eleccion:
        if kwargs["modelo"] is not None:
            atasco.set()
        return elegir(*args, **kwargs)

    monkeypatch.setattr(preguntas, "elegir_herramienta", suelta_al_preguntar_a_la_reserva)
    ia.reserva = SinEleccion("sin_herramienta")
    assert _traducir().ficha == Ficha(tecnologias=("SAP",))
    assert len(ia.a_la_reserva) == 1


@pytest.mark.usefixtures("atasco")
def test_sin_ficha_en_pantalla_la_reserva_recibe_las_frases(ia: _Ia) -> None:
    ia.reserva = Eleccion("buscar", {"tecnologias": ["SAP"], "ccaa": ["Madrid"]})
    _traducir("¿y en Madrid?", anteriores=("licitaciones de SAP",))
    [(mensajes, _)] = ia.a_la_reserva
    assert mensajes[0]["content"] == "licitaciones de SAP"


@pytest.mark.usefixtures("atasco")
def test_a_los_20_s_se_corta_aunque_nadie_haya_terminado(
    ia: _Ia, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(preguntas, "PLAZO_IA_S", 0.1)
    assert _traducir().motivo == "ia_no_disponible"


def test_los_rescates_a_la_vez_tienen_tope(ia: _Ia, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preguntas, "_rescates", threading.BoundedSemaphore(1))
    ia.eligira = SinEleccion("proveedor")
    for vez in (1, 2):  # Al acabar, cada uno devuelve su hueco.
        assert _traducir(f"pregunta {vez}").salida == "palabras"
        assert len(ia.a_la_reserva) == vez
    assert preguntas._rescates.acquire(timeout=5)
    assert _traducir("otra pregunta").salida == "palabras"
    assert len(ia.a_la_reserva) == 2


def test_si_contesta_pronto_no_se_pregunta_a_nadie_mas(ia: _Ia) -> None:
    assert _traducir().salida == "resultado"
    assert ia.a_la_reserva == []


def test_si_el_de_siempre_falla_contesta_la_reserva(ia: _Ia) -> None:
    ia.eligira = SinEleccion("proveedor")
    ia.reserva = Eleccion("buscar", {"tecnologias": ["SAP"]})
    assert _traducir().ficha == Ficha(tecnologias=("SAP",))


def test_sin_presupuesto_no_se_pregunta_a_la_reserva(ia: _Ia) -> None:
    ia.eligira = LLMBudgetExceeded("daily", 1.0, 1.0)
    assert _traducir().motivo == "presupuesto"
    assert ia.a_la_reserva == []


def test_sin_ministerios_el_campo_no_se_ofrece(ia: _Ia, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preguntas, "ministerios", list)
    _traducir()
    campos = ia.llamadas[0][2]["buscar"].parametros["properties"]
    assert isinstance(campos, dict)
    assert "ministerio" not in campos


@pytest.mark.parametrize("frase", ["SAP", "2024/000123", "placsp:123:EXP-1"])
def test_atajo_sin_ia(ia: _Ia, frase: str) -> None:
    t = _traducir(frase)
    assert (t.salida, t.motivo) == ("palabras", "atajo")
    assert ia.llamadas == []


def test_una_palabra_que_sigue_a_otra_pregunta_no_es_atajo(ia: _Ia) -> None:
    assert _traducir("¿Madrid?", ficha=Ficha(tecnologias=("SAP",))).salida == "resultado"
    assert _traducir("¿Madrid?", anteriores=["contratos de SAP"]).salida == "resultado"
    assert _traducir("2024/000123", ficha=Ficha(tecnologias=("SAP",))).motivo == "atajo"


def test_ficha_sin_frase_no_llama_a_la_ia(ia: _Ia) -> None:
    ficha = Ficha(tecnologias=("SAP",))
    t = _traducir(None, ficha=ficha)
    assert (t.salida, t.ficha) == ("resultado", ficha)
    assert ia.llamadas == []


def test_chip_quitado_no_vuelve(ia: _Ia) -> None:
    _traducir(
        "¿y solo en Madrid?",
        anteriores=["licitaciones de SAP en defensa"],
        ficha=Ficha(tecnologias=("SAP",)),
    )
    mensajes = ia.llamadas[0][1]
    assert [m["role"] for m in mensajes] == ["user", "assistant", "user"]
    assert "defensa" in mensajes[0]["content"]
    ultimo = mensajes[-1]["content"]
    assert ultimo.startswith("¿y solo en Madrid?")
    assert json.loads(ultimo[ultimo.index("{") :]) == {"tecnologias": ["SAP"]}
    assert "defensa" not in ultimo.lower()


_ABIERTAS_2026: dict[str, object] = {
    "tecnologias": ["SAP"],
    "situacion": "admite_ofertas",
    "publicada_desde": "2026-01-01",
}


@pytest.mark.parametrize(
    "frase",
    [
        "cuántas licitaciones de SAP se han publicado en 2026",
        "cuántas licitaciones de SAP se han publicado hasta ahora en 2026",
        "licitaciones de SAP publicadas en el presente año",
        "licitaciones de SAP publicadas en el año en curso",
        "cuántas oportunidades de SAP se han publicado en 2026",
        "licitaciones de SAP de 2026 por procedimiento abierto",
        "licitaciones de gestión de activos publicadas en 2026",
        "publicadas en 2026 con plazo de ejecución de más de un año",
    ],
)
def test_publicada_no_quiere_decir_abierta(ia: _Ia, frase: str) -> None:
    ia.eligira = Eleccion("buscar", _ABIERTAS_2026)
    assert _traducir(frase).ficha == Ficha(tecnologias=("SAP",), publicada_desde=date(2026, 1, 1))


@pytest.mark.parametrize(
    ("frase", "dicho", "queda"),
    [
        ("licitaciones de Andalucía", {"organos": ["Andalucía"]}, {"ccaa": ("Andalucía",)}),
        ("licitaciones en sevilla", {"organos": ["sevilla"]}, {"provincia": ("Sevilla",)}),
        ("licitaciones en Vizcaya", {"organos": ["Vizcaya"]}, {"provincia": ("Bizkaia",)}),
        (
            "contratos del INTA en Madrid",
            {"organos": ["INTA", "Madrid"], "ccaa": ["Madrid"]},
            {"organos": ("INTA",), "ccaa": ("Madrid",)},
        ),
        (
            "licitaciones de la Junta de Andalucía",
            {"organos": ["Junta de Andalucía"]},
            {"organos": ("Junta de Andalucía",)},
        ),
    ],
)
def test_un_lugar_no_es_un_organismo(
    ia: _Ia, frase: str, dicho: dict[str, object], queda: dict[str, Any]
) -> None:
    ia.eligira = Eleccion("buscar", dicho)
    assert _traducir(frase).ficha == Ficha(**queda)


_ESTE_ANIO = {"adjudicada_desde": "2026-01-01", "adjudicada_hasta": "2026-12-30"}


@pytest.mark.parametrize(
    ("frase", "dicho"),
    [
        ("baja media de los contratos de SAP en defensa", {"salida": "baja_media", **_ESTE_ANIO}),
        ("cuánto se ha licitado en 2026", {"salida": "suma_presupuesto", "por_anio": True}),
        ("contratos de SAP con más de un 40 % de baja", {"baja_min": 40, "salida": "recuento"}),
        ("qué ha ganado Accenture", {"empresas": ["Accenture"], "salida": "suma_adjudicado"}),
        ("contratos de SAP en defensa", {"tecnologias": ["SAP"], "salida": "media_adjudicado"}),
        # El importe medio no es la tarifa media.
        ("tarifa media en SAP", {"tecnologias": ["SAP"], "salida": "media_adjudicado"}),
    ],
)
def test_se_quita_lo_que_la_ia_pone_sin_que_se_pida(
    ia: _Ia, frase: str, dicho: dict[str, object]
) -> None:
    ia.eligira = Eleccion("buscar", dicho)
    inventado = {*_ESTE_ANIO, "por_anio"} | (set() if "cuánto" in frase else {"salida"})
    if dicho["salida"] == "baja_media":
        inventado -= {"salida"}
    assert _traducir(frase).ficha == Ficha.model_validate(
        {k: v for k, v in dicho.items() if k not in inventado}
    )


@pytest.mark.parametrize(
    ("frase", "dicho"),
    [
        ("baja media en ciberseguridad este año", {"salida": "baja_media", **_ESTE_ANIO}),
        ("contratos adjudicados desde enero", _ESTE_ANIO),
        ("los últimos contratos de SAP", _ESTE_ANIO),
        ("contratos de SAP que vencen", {"vence_desde": "2026-12-30"}),
        ("contratos de SAP en vigor", {"vence_desde": "2026-12-30"}),
        ("cuántos contratos de SAP hay en vigor", {"salida": "recuento", "vence_desde": HOY}),
        ("cuántos contratos expiran en breve", {"salida": "recuento", "vence_hasta": HOY}),
        ("cuánto se gastó en el Q1", {"salida": "suma_adjudicado", **_ESTE_ANIO}),
        ("¿en qué año se gastó más en SAP?", {"salida": "suma_adjudicado", "por_anio": True}),
        ("¿ha subido el gasto en SAP?", {"salida": "suma_adjudicado", "por_anio": True}),
        ("cómo ha cambiado el gasto", {"salida": "suma_adjudicado", "por_anio": True}),
        ("nº de contratos de SAP", {"salida": "recuento"}),
        ("coste de los contratos de SAP", {"salida": "suma_adjudicado"}),
        ("qué se ha pagado a Indra", {"salida": "suma_adjudicado"}),
        ("evolución de lo gastado en SAP", {"salida": "suma_adjudicado", "por_anio": True}),
        ("cuánto se licitó en 2025 y en 2026", {"salida": "suma_presupuesto", "por_anio": True}),
        ("cuánto se licitó cada año", {"salida": "suma_presupuesto", "por_anio": True}),
        ("número de contratos de SAP", {"salida": "recuento"}),
        ("gasto de Renfe en SAP", {"salida": "suma_adjudicado"}),
        ("importe licitado de SAP", {"salida": "suma_presupuesto"}),
        ("¿cuántos contratos de SAP hay?", {"salida": "recuento"}),
        ("importe medio de los contratos de SAP", {"salida": "media_adjudicado"}),
        ("cuántas ofertas hay de media en SAP", {"salida": "media_ofertas"}),
        ("licitaciones del CPV 72000000", {"cpv": ["72000000"]}),
        ("licitaciones del 72212000", {"cpv": ["72212000"]}),
        ("contratos del código 7221", {"cpv": ["7221"]}),
    ],
)
def test_lo_que_se_pide_se_queda(ia: _Ia, frase: str, dicho: dict[str, object]) -> None:
    ia.eligira = Eleccion("buscar", dicho)
    assert _traducir(frase).ficha == Ficha.model_validate(dicho)


def test_un_cpv_que_nadie_ha_escrito_se_quita(ia: _Ia) -> None:
    """La IA lo deduce de la tecnología, y quien no escribe el código no lo ha pedido."""
    ia.eligira = Eleccion("buscar", {"tecnologias": ["SAP"], "cpv": ["48000000"]})
    assert _traducir("licitaciones de SAP").ficha == Ficha(tecnologias=("SAP",))


@pytest.mark.parametrize(
    ("frase", "se_queda"),
    [
        ("licitaciones abiertas donde el precio pese menos del 40%", False),
        ("licitaciones abiertas de importe menor de 50.000 euros", False),
        ("licitaciones abiertas por contrato menor", True),
        ("licitaciones abiertas, procedimiento abierto simplificado", True),
        ("licitaciones abiertas supersimplificadas", True),
        ("licitaciones abiertas del SDA de Madrid", True),
        ("licitaciones abiertas por concurso de proyectos", True),
        ("licitaciones abiertas de un concurso de limpieza", False),
        ("contratos dados a dedo", True),
    ],
)
def test_abiertas_es_el_plazo_y_no_el_procedimiento(ia: _Ia, frase: str, se_queda: bool) -> None:
    ia.eligira = Eleccion("buscar", {"procedimiento": ["6", "9"], "peso_precio_max": 39})
    procedimiento = ("6", "9") if se_queda else ()
    assert _traducir(frase).ficha == Ficha(procedimiento=procedimiento, peso_precio_max=39)


@pytest.mark.parametrize("frase", ["quítalo y enséñame todos", "ahora sin lo del 72"])
def test_quitar_el_cpv_lo_quita_aunque_no_se_nombre(ia: _Ia, frase: str) -> None:
    ia.eligira = Eleccion("buscar", {"tecnologias": ["SAP"]})
    vigente = Ficha(tecnologias=("SAP",), cpv=("72",))
    assert _traducir(frase, ficha=vigente).ficha == Ficha(tecnologias=("SAP",))


def test_lo_que_ya_estaba_en_pantalla_o_en_las_frases_se_queda(ia: _Ia) -> None:
    dicho = {"salida": "recuento", "por_anio": True, "tecnologias": ["SAP"], **_ESTE_ANIO}
    ia.eligira = Eleccion("buscar", dicho)
    vigente = Ficha.model_validate(dicho)
    assert _traducir("¿y en Madrid?", ficha=vigente).ficha == vigente
    anteriores = ("cuántos contratos de SAP se adjudicaron cada año",)
    assert _traducir("¿y en Sevilla?", anteriores=anteriores).ficha == vigente


@pytest.mark.parametrize(
    ("frase", "quedan"),
    [
        ("¿y de Oracle?", ("ORACLE",)),
        ("¿y de SAP y Oracle?", ("ORACLE", "SAP")),
        ("añade Oracle", ("ORACLE", "SAP")),
        ("o de Oracle", ("ORACLE", "SAP")),
        ("¿y comparado con Oracle?", ("ORACLE", "SAP")),
    ],
)
def test_otra_tecnologia_sustituye_a_la_de_la_pantalla(
    ia: _Ia, frase: str, quedan: tuple[str, ...]
) -> None:
    ia.eligira = Eleccion("buscar", {"tecnologias": ["ORACLE", "SAP"], "sector": "defensa"})
    vigente = Ficha(tecnologias=("SAP",), sector="defensa")
    assert _traducir(frase, ficha=vigente).ficha == Ficha(tecnologias=quedan, sector="defensa")


def test_la_tecnologia_que_se_nombra_por_su_marca_se_queda(ia: _Ia) -> None:
    ia.eligira = Eleccion("buscar", {"tecnologias": ["MICROSOFT", "ORACLE"]})
    ficha = _traducir("¿y Azure y Oracle?", ficha=Ficha(tecnologias=("MICROSOFT",))).ficha
    assert ficha == Ficha(tecnologias=("MICROSOFT", "ORACLE"))


@pytest.mark.parametrize(
    "ahora",
    [
        {"publicada_desde": "2026-01-01", "publicada_hasta": "2026-12-30"},
        {"adjudicada_desde": "2026-01-01", "adjudicada_hasta": "2026-12-31"},
    ],
)
def test_las_fechas_de_la_pantalla_no_cambian_si_no_se_habla_de_ellas(
    ia: _Ia, ahora: dict[str, object]
) -> None:
    vigente = Ficha.model_validate({"salida": "recuento", **_ESTE_ANIO})
    ia.eligira = Eleccion("buscar", {"salida": "recuento", "ccaa": ["Madrid"], **ahora})
    ficha = _traducir("¿y en Madrid?", ficha=vigente).ficha
    assert ficha == vigente.model_copy(update={"ccaa": ("Madrid",)})
    ia.eligira = Eleccion("buscar", {"salida": "recuento"})
    assert _traducir("quita las fechas", ficha=vigente).ficha == Ficha(salida="recuento")


def test_de_una_cifra_se_pasa_a_otra(ia: _Ia) -> None:
    ia.eligira = Eleccion("buscar", {"salida": "suma_presupuesto"})
    vigente = Ficha(salida="suma_adjudicado")
    assert _traducir("¿y lo licitado?", ficha=vigente).ficha == Ficha(salida="suma_presupuesto")


def test_las_abiertas_de_las_frases_anteriores_siguen_abiertas(ia: _Ia) -> None:
    ia.eligira = Eleccion("buscar", {"salida": "recuento", "situacion": "admite_ofertas"})
    t = _traducir("¿y cuántas son en Madrid?", anteriores=("licitaciones de SAP abiertas",))
    assert t.ficha == Ficha(salida="recuento", situacion="admite_ofertas")


@pytest.mark.parametrize("lista", ["['INTA']", "[INTA; ADIF]", "[INTA y ADIF]"])
def test_una_lista_que_no_se_entiende_se_repite(ia: _Ia, lista: str) -> None:
    ia.eligira = Eleccion("buscar", {"organos": lista})
    assert _traducir().salida == "palabras"
    assert len(ia.llamadas) == 2


@pytest.mark.parametrize(
    ("frase", "situacion"),
    [
        ("cuántos contratos de SAP hay en Asturias", None),
        ("cuántas licitaciones de SAP hay abiertas", "admite_ofertas"),
        ("cuántas licitaciones de SAP hay en curso", "admite_ofertas"),
        ("cuántas licitaciones de SAP hay en marcha", "admite_ofertas"),
        ("cuántos concursos abiertos hay", "admite_ofertas"),
        ("cuántas oportunidades de SAP hay", "admite_ofertas"),
    ],
)
def test_un_recuento_no_es_solo_de_las_abiertas(ia: _Ia, frase: str, situacion: Any) -> None:
    ia.eligira = Eleccion("buscar", {"salida": "recuento", "situacion": "admite_ofertas"})
    assert _traducir(frase).ficha == Ficha(salida="recuento", situacion=situacion)


@pytest.mark.parametrize(
    ("frase", "situacion", "queda"),
    [
        ("contratos ganados por pymes", None, "pyme"),
        ("contratos de SAP para pymes", None, None),
        ("contratos para pequeñas empresas", None, None),
        ("contratos ganados por empresas que no sean pymes", None, None),
        ("contratos de SAP sin UTE", None, None),
        ("contratos que no ha ganado ninguna pyme", None, None),
        ("contratos excepto los adjudicados a una pyme", None, None),
        ("contratos sin contar los de las pymes", None, None),
        # Lo que se niega es otra cosa.
        ("contratos sin prórroga ganados por pymes", None, "pyme"),
        ("contratos sin IVA ganados por pymes", None, "pyme"),
        ("contratos adjudicados por menos de 50000 a pymes", None, "pyme"),
        ("contratos sin subcontratar ganados por una UTE", None, "pyme"),
        ("licitaciones abiertas de pymes", "admite_ofertas", None),
    ],
)
def test_solo_filtra_por_como_es_la_ganadora(
    ia: _Ia, frase: str, situacion: Any, queda: Any
) -> None:
    ia.eligira = Eleccion("buscar", {"adjudicataria": "pyme", "situacion": situacion})
    assert _traducir(frase).ficha == Ficha(adjudicataria=queda, situacion=situacion)


@pytest.mark.parametrize(
    ("frase", "situacion"),
    [
        ("licitaciones anuladas en 2026", "anulada"),
        ("licitaciones que quedaron desiertas en 2026", "desierta"),
    ],
)
def test_las_que_no_gano_nadie_se_fechan_por_su_publicacion(
    ia: _Ia, frase: str, situacion: Any
) -> None:
    """No tienen fecha de adjudicación: con ese filtro no saldría ninguna."""
    ia.eligira = Eleccion("buscar", {"situacion": situacion, **_ESTE_ANIO})
    assert _traducir(frase).ficha == Ficha(
        situacion=situacion,
        publicada_desde=date(2026, 1, 1),
        publicada_hasta=date(2026, 12, 30),
    )


def test_una_anulada_sin_fecha_en_la_frase_no_la_lleva(ia: _Ia) -> None:
    ia.eligira = Eleccion("buscar", {"situacion": "anulada", "salida": "recuento", **_ESTE_ANIO})
    sin_fecha = Ficha(situacion="anulada", salida="recuento")
    assert _traducir("cuántas licitaciones anuladas de SAP hay").ficha == sin_fecha


def test_una_respuesta_con_etiquetas_se_repite_razonando(ia: _Ia) -> None:
    """Medido: la lista salió como ``<array>`` y por el camino se perdió la fecha."""
    ia.eligira = Eleccion("buscar", {"organos": ["<array>\n<item>INTA\n</item>"]})
    assert _traducir("licitaciones del INTA").salida == "palabras"
    assert len(ia.llamadas) == 2


@pytest.mark.parametrize(
    "frase",
    [
        "licitaciones de SAP publicadas en 2026 que siguen abiertas",
        "contratos abiertos de SAP publicados en 2026",
        "licitaciones de SAP en plazo publicadas en 2026",
        "licitaciones de SAP publicadas en 2026 que admiten ofertas",
        "licitaciones de SAP de 2026 a las que me puedo presentar",
        "licitaciones de SAP de 2026 a las que puedo licitar",
        "publicadas este mes a las que podamos ofertar",
        "publicadas esta semana a las que llego a tiempo",
        "licitaciones de SAP publicadas en 2026 que no hayan vencido",
        "dónde puedo vender SAP este mes",
    ],
)
def test_publicada_y_abierta_si_lo_dice(ia: _Ia, frase: str) -> None:
    ia.eligira = Eleccion("buscar", _ABIERTAS_2026)
    ficha = _traducir(frase).ficha
    assert ficha is not None
    assert ficha.situacion == "admite_ofertas"


def test_la_fecha_que_ya_estaba_en_pantalla_no_quita_las_abiertas(ia: _Ia) -> None:
    ia.eligira = Eleccion("buscar", _ABIERTAS_2026)
    vigente = Ficha(tecnologias=("SAP",), publicada_desde=date(2026, 1, 1))
    ficha = _traducir("¿y las que me interesan?", ficha=vigente).ficha
    assert ficha == vigente.model_copy(update={"situacion": "admite_ofertas"})


def test_sin_fecha_de_publicacion_abierta_se_respeta(ia: _Ia) -> None:
    ia.eligira = Eleccion("buscar", {"tecnologias": ["SAP"], "situacion": "admite_ofertas"})
    ficha = _traducir("dónde puedo vender SAP").ficha
    assert ficha == Ficha(tecnologias=("SAP",), situacion="admite_ofertas")


def test_las_abiertas_de_la_pantalla_siguen_abiertas(ia: _Ia) -> None:
    ia.eligira = Eleccion("buscar", _ABIERTAS_2026)
    ficha = _traducir(
        "¿y las de 2026?", ficha=Ficha(tecnologias=("SAP",), situacion="admite_ofertas")
    ).ficha
    assert ficha is not None
    assert ficha.situacion == "admite_ofertas"


_EN_PANTALLA = Ficha(tecnologias=("SAP",), sector="defensa")


@pytest.mark.parametrize(
    "frase",
    [
        "Proyectos sap de prestaciones sociales",
        "contratos de Oracle en Andalucía",
        "las últimas licitaciones del INTA",
        "en qué contratos ha ganado Indra",
        "cuánto se ha gastado Renfe en SAP",
        "baja media en ciberseguridad este año",
        "servicios de limpieza en Sevilla",
        "suministro de vacunas en Galicia",
    ],
)
def test_otra_pregunta_no_hereda_los_filtros(ia: _Ia, frase: str) -> None:
    ia.eligira = Eleccion("buscar", {"tecnologias": ["ORACLE"]})
    t = _traducir(frase, anteriores=["SAP en defensa"], ficha=_EN_PANTALLA)
    assert (t.ficha, t.otra_pregunta) == (Ficha(tecnologias=("ORACLE",)), True)
    assert ia.llamadas[0][1] == [{"role": "user", "content": frase}]


@pytest.mark.parametrize(
    "frase",
    [
        "¿y en universidades?",
        "¿y los contratos de Madrid?",
        "solo las licitaciones de 2026",
        "ahora las de Salesforce",
        "Añade también Salesforce",
        "quita lo de SAP",
        "con una baja superior al 20%",
        "las que ganó Indra",
        "¿cuántas son?",
        "¿quién las gana?",
        "¿cuánto ha ganado Indra?",
        "¿Madrid?",
        "¿Salesforce?",
        "¿cuántos de esos contratos son de 2026?",
        "¿cuántos de ellos son de Oracle?",
        "muéstrame solo los contratos de 2026",
        "los mismos contratos en Madrid",
        "lo mismo para Oracle",
        "cambia SAP por Oracle",
        "excluye los contratos menores",
        "sin contratos menores",
        "ahora los contratos de Madrid",
        "los de mantenimiento",
    ],
)
def test_una_coletilla_va_con_la_ficha_en_pantalla(ia: _Ia, frase: str) -> None:
    t = _traducir(frase, anteriores=["SAP en defensa"], ficha=_EN_PANTALLA)
    assert not t.otra_pregunta
    assert '"sector": "defensa"' in ia.llamadas[0][1][-1]["content"]


def test_un_comprador_nuevo_sustituye_al_de_antes(ia: _Ia) -> None:
    ia.eligira = Eleccion(
        "buscar", {"tecnologias": ["SAP"], "sector": "defensa", "organos": ["universidad"]}
    )
    t = _traducir("¿y en universidades?", ficha=_EN_PANTALLA)
    assert t.ficha == Ficha(tecnologias=("SAP",), organos=("universidad",))
    ia.eligira = Eleccion("buscar", {"tecnologias": ["SAP"], "sector": "defensa", "baja_min": 20})
    t = _traducir("con más de un 20% de baja", ficha=_EN_PANTALLA)
    assert t.ficha == Ficha(tecnologias=("SAP",), sector="defensa", baja_min=20)


@pytest.mark.parametrize("frase", ["solo los hospitales", "añade también los hospitales"])
def test_estrechar_no_suelta_al_comprador(ia: _Ia, frase: str) -> None:
    ia.eligira = Eleccion("buscar", {"sector": "defensa", "organos": ["hospital"]})
    t = _traducir(frase, ficha=_EN_PANTALLA)
    assert t.ficha == Ficha(sector="defensa", organos=("hospital",))


def test_sin_filtros_propios_cuenta_lo_que_hay_en_pantalla(ia: _Ia) -> None:
    ia.eligira = Eleccion("buscar", {"salida": "recuento"})
    t = _traducir("¿cuántos contratos son?", ficha=_EN_PANTALLA)
    assert t.ficha == Ficha(tecnologias=("SAP",), sector="defensa", salida="recuento")
    assert not t.otra_pregunta
    ia.eligira = Eleccion("buscar", {})
    t = _traducir("muéstrame los contratos", ficha=t.ficha)
    assert t.ficha == _EN_PANTALLA


@pytest.mark.parametrize(
    "argumentos",
    [
        {"baja_min": 40, "baja_max": 20},
        {"publicada_desde": "2026-02-30"},
        {"vence_hasta": "9999-12-31"},
        {"tecnologias": ["COBOL"]},
        {"inventado": 1},
        {"ministerio": "Ministerio de Magia"},
    ],
)
def test_limites_cruzados_caen_a_palabras(ia: _Ia, argumentos: dict[str, object]) -> None:
    ia.eligira = Eleccion("buscar", argumentos)
    t = _traducir()
    assert (t.salida, t.motivo, t.ficha) == ("palabras", "ia_no_disponible", None)


@pytest.mark.parametrize(
    ("fallo", "motivo"),
    [
        (SinEleccion("plazo"), "ia_no_disponible"),
        (LLMBudgetExceeded("daily", 1.0, 1.0), "presupuesto"),
    ],
)
def test_sin_ia_se_cae_a_palabras_y_no_se_recuerda(ia: _Ia, fallo: Exception, motivo: str) -> None:
    ia.eligira = fallo
    t = _traducir()
    assert (t.salida, t.motivo) == ("palabras", motivo)
    ia.eligira = Eleccion("buscar", {"tecnologias": ["SAP"]})
    assert _traducir().salida == "resultado"


def test_sin_datos_y_no_cubierto(ia: _Ia) -> None:
    ia.eligira = Eleccion("sin_datos", {"motivo": "Solo se publican los ganadores."})
    t = _traducir("qué ofertas perdió Indra")
    assert (t.salida, t.motivo) == ("sin_datos", "Solo se publican los ganadores.")
    ia.eligira = Eleccion("no_cubierto", {"asunto": "requisitos_y_solvencia", "que": "La ISO"})
    t = _traducir("contratos que piden ISO 27001")
    assert (t.salida, t.asunto, t.motivo) == ("no_cubierto", "requisitos_y_solvencia", "La ISO")
    ia.eligira = Eleccion("no_cubierto", {"asunto": "un asunto inventado"})
    t = _traducir("otra cosa")
    assert (t.salida, t.asunto) == ("no_cubierto", "otro")


def test_cache_distingue_ficha_vigente_y_dia(ia: _Ia) -> None:
    assert not _traducir().de_cache
    assert _traducir().de_cache
    assert len(ia.llamadas) == 1
    for codigo in ("ORACLE", "SAP"):
        assert not _traducir("¿y en Madrid?", ficha=Ficha(tecnologias=(codigo,))).de_cache
    _traducir(anteriores=["contratos de Oracle"])
    preguntas.traducir(PreguntaIn(frase="contratos de SAP"), hoy=date(2026, 12, 31))
    assert len(ia.llamadas) == 5


# ── responder ────────────────────────────────────────────────────────────


def _responder(**ficha: Any) -> Any:
    pregunta = PreguntaIn(ficha=Ficha(**ficha))
    return preguntas.responder(pregunta, preguntas.traducir(pregunta, hoy=HOY), hoy=HOY)


def test_listado(bd: _Bd) -> None:
    r = _responder(tecnologias=("SAP",))
    assert r.salida == "resultado"
    assert [c.id_externo for c in r.contratos] == ["a"]
    assert (r.total, r.organismos, r.cercanos) == (1, ["INTA"], [])
    assert r.ficha == Ficha(tecnologias=("SAP",))
    # «sap» a secas puede ser otra cosa: no cuenta como prueba.
    assert bd.firmes == {"SAP": ["s/4hana"]}


def test_la_ficha_que_vuelve_no_lleva_la_comunidad_que_no_filtra(bd: _Bd) -> None:
    """La pantalla la enseña tal cual: «Andalucía o Málaga» sería falso, solo se filtra Málaga."""
    r = _responder(ccaa=("Andalucía", "Madrid"), provincia=("Málaga",))
    assert (r.ficha.ccaa, r.ficha.provincia) == (("Madrid",), ("Málaga",))


def test_cercanos_solo_si_no_hay_ninguno(bd: _Bd) -> None:
    _responder(baja_min=20)
    assert bd.cercanos_pedidos == []
    bd.listado = Listado([], 0, [_contrato("dudoso")], 1, [])
    r = _responder(baja_min=20)
    assert [c.id_externo for c in r.cercanos] == ["cerca"]
    assert [c.id_externo for c in r.dudosos] == ["dudoso"]


def test_nombre_que_no_casa_se_dice_y_no_se_quita(bd: _Bd) -> None:
    bd.sin_resolver = ["Acmé"]
    r = _responder(empresas=("Acmé",))
    assert r.sin_resolver == ["Acmé"]
    assert r.ficha.empresas == ("Acmé",)


def test_lo_que_no_se_ha_tenido_en_cuenta_se_dice(ia: _Ia, bd: _Bd) -> None:
    def sin_cubrir(**pregunta: Any) -> list[str]:
        p = PreguntaIn(**pregunta)
        return preguntas.responder(p, preguntas.traducir(p, hoy=HOY), hoy=HOY).sin_cubrir

    frase = "contratos de SAP para pymes"
    assert sin_cubrir(frase=frase) == ["pymes"]
    # De la caché también, y al quitar un filtro la frase sigue en la caja.
    assert sin_cubrir(frase=frase) == ["pymes"]
    en_pantalla = Ficha(tecnologias=("SAP",))
    assert sin_cubrir(ficha=en_pantalla, anteriores=[frase]) == ["pymes"]
    # Otra pregunta no arrastra lo que pedía la de antes.
    ia.eligira = Eleccion("buscar", {"tecnologias": ["ORACLE"]})
    nueva = {"frase": "licitaciones de Oracle", "anteriores": [frase], "ficha": en_pantalla}
    assert sin_cubrir(**nueva) == []


@pytest.mark.parametrize("salida", ["ranking_empresas", "ranking_organos"])
def test_ranking(bd: _Bd, salida: str) -> None:
    r = _responder(salida=salida)
    assert [f.nombre for f in r.ranking] == ["ACME"]
    assert r.resumen_ranking.nombres == 1
    assert (r.cifras, r.contratos, len(r.avisos)) == ([], [], 1)


@pytest.mark.parametrize("salida", preguntas._CIFRAS)
def test_cifra(bd: _Bd, salida: str) -> None:
    r = _responder(salida=salida)
    assert [c.valor for c in r.cifras] == [7.0]
    assert (r.ranking, r.contratos, len(r.avisos)) == ([], [], 1)


@pytest.mark.parametrize(
    ("campos", "dibujo"),
    [
        ({"tecnologias": ("SAP",), "baja_min": 20}, "reparto"),
        ({"vence_hasta": HOY}, "vencimientos"),
        ({"orden": "vencimiento"}, "vencimientos"),
        ({"salida": "suma_adjudicado"}, "sumandos"),
        ({"salida": "ranking_empresas", "vence_hasta": HOY}, None),
        ({"salida": "baja_media"}, None),
        ({"salida": "media_adjudicado"}, None),
    ],
)
def test_cada_respuesta_tiene_su_dibujo(
    bd: _Bd, monkeypatch: pytest.MonkeyPatch, campos: dict[str, Any], dibujo: str | None
) -> None:
    pedidos: list[str] = []
    for nombre in ("reparto", "vencimientos", "sumandos"):
        monkeypatch.setattr(
            preguntas.repo, nombre, lambda *_, _n=nombre, **__: pedidos.append(_n) or Criba()
        )
    preguntas.dibujar(CribaIn(ficha=Ficha(**campos)), hoy=HOY)
    assert pedidos == ([dibujo] if dibujo else [])


def test_lo_que_no_es_ficha_no_toca_la_base(ia: _Ia) -> None:
    pregunta = PreguntaIn(frase="SAP")
    r = preguntas.responder(pregunta, preguntas.traducir(pregunta, hoy=HOY), hoy=HOY)
    assert (r.salida, r.motivo, r.ficha) == ("palabras", "atajo", None)


def test_el_log_no_lleva_la_frase(
    ia: _Ia, bd: _Bd, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    casos: list[Eleccion | Exception] = [
        Eleccion("buscar", {"empresas": ["Zapatillas"], "baja_min": 20}),
        Eleccion("buscar", {"empresas": ["Zapatillas"], "baja_min": "Zapatillas"}),
        Eleccion("buscar", {"zapatillas": True}),
        Eleccion("sin_datos", {"motivo": "No hay Zapatillas"}),
        Eleccion("no_cubierto", {"asunto": "otro", "que": "Zapatillas"}),
        SinEleccion("argumentos"),
    ]
    for i, caso in enumerate(casos):
        ia.eligira = caso
        pregunta = PreguntaIn(frase=f"contratos de Zapatillas {i}")
        preguntas.responder(pregunta, preguntas.traducir(pregunta, hoy=HOY), hoy=HOY)
    salida = capsys.readouterr()
    registrado = caplog.text + salida.out + salida.err
    assert registrado.count("investigador.pregunta") >= len(casos)
    assert "empresas" in registrado
    assert "apatillas" not in registrado


def test_se_anota_fuera_de_la_excepcion(ia: _Ia, monkeypatch: pytest.MonkeyPatch) -> None:
    """Con una en curso, ``logging`` la vuelca, frase incluida, si un handler falla."""
    en_curso: list[object] = []
    monkeypatch.setattr(
        preguntas.log, "warning", lambda *_, **__: en_curso.append(sys.exc_info()[0])
    )
    ia.eligira = ia.reserva = Eleccion("buscar", {"baja_min": "Zapatillas"})
    assert _traducir().salida == "palabras"
    assert en_curso == [None] * 3


@pytest.mark.parametrize("fallo", [False, True])
def test_flag(monkeypatch: pytest.MonkeyPatch, fallo: bool) -> None:
    vistos: list[tuple[str, str | None]] = []

    def is_enabled(name: str, user_email: str | None = None) -> bool:
        vistos.append((name, user_email))
        if fallo:
            raise RuntimeError
        return True

    monkeypatch.setattr(preguntas, "is_enabled", is_enabled)
    assert preguntas.preguntas_activas("ana@example.com") is not fallo
    assert vistos == [("investigador_preguntas", "ana@example.com")]


def test_con_la_ia_apagada_el_investigador_busca_por_palabras(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(preguntas, "is_enabled", lambda *_a, **_k: True)
    monkeypatch.setattr(
        preguntas, "get_budget_guard", lambda: SimpleNamespace(ia_apagada=lambda: True)
    )
    assert preguntas.preguntas_activas("ana@example.com") is False
