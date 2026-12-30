"""F2.6 (guion de oferta), F3.2 (batallas directas), F3.5 (cortes) y F6.5 (hub).

`TestQuePodemosAfirmar` fija lo que el producto puede decir sin conocer el NIF
propio: «nosotros perdimos» sí, «ellos ganaron contra nosotros» no.
"""

from __future__ import annotations

from typing import Any

import pytest

from services.competitive.batallas import (
    MIN_POR_CELDA,
    construir_batallas,
    corte_por_procedimiento,
    corte_por_tramo,
    tramo_de,
)
from services.rag.guion_oferta import (
    GuionCriterio,
    GuionOferta,
    PuntoGuion,
    contar_frases,
    marcar_sin_base,
    validar_esquema,
)
from shared.tender_facts import EvidenceRef

_CITA = EvidenceRef(documento_id=1, page_number=3, quote="el licitador deberá acreditar")


def _guion(*textos: str) -> GuionOferta:
    return GuionOferta(
        licitacion_id="EXP-1",
        criterios=[
            GuionCriterio(
                criterio="Memoria técnica",
                peso_pct=40,
                puntos=[PuntoGuion(texto=t, evidencia=[_CITA]) for t in textos],
            )
        ],
    )


@pytest.mark.parametrize(
    ("texto", "frases"),
    [
        ("Describir la metodología de despliegue.", 1),
        ("Describir el equipo. Incluir certificaciones.", 2),
        ("Plan de formación", 1),
        ("   ", 0),
    ],
)
def test_contar_frases(texto: str, frases: int) -> None:
    assert contar_frases(texto) == frases


def test_un_punto_de_tres_frases_ya_es_prosa() -> None:
    """D33: solo esquema. Devuelve los infractores y no lanza: decide el llamante."""
    guion = _guion("Describir el equipo. Incluir certificaciones.", "Uno. Dos. Tres.", "Correcto.")
    assert validar_esquema(guion) == ["Uno. Dos. Tres."]


@pytest.mark.parametrize(
    ("paginas", "sin_base", "evidencia"),
    [
        pytest.param({(1, 3)}, False, [_CITA], id="la-pagina-existe"),
        pytest.param(set(), True, [], id="la-pagina-no-existe"),
    ],
)
def test_una_cita_a_una_pagina_que_no_existe_no_es_una_cita(
    paginas: set[tuple[int, int]], sin_base: bool, evidencia: list[EvidenceRef]
) -> None:
    """El punto se queda, marcado: puede ser una buena idea sin base en el pliego."""
    original = _guion("Describir el equipo.")
    (punto,) = marcar_sin_base(original, paginas_validas=paginas).criterios[0].puntos

    assert (punto.sin_base, punto.evidencia) == (sin_base, evidencia)
    assert original.criterios[0].puntos[0].sin_base is False


def _cruce(**campos: Any) -> dict[str, Any]:
    base = {
        "licitacion_id": "EXP-1",
        "titulo": "Servicios SAP",
        "importe": 100_000.0,
        "presupuesto": 100_000.0,
        "presupuesto_adjudicado": 100_000.0,
        "offer_price_eur": 85_000.0,
        "importe_adjudicado": 80_000.0,
        "outcome": "lost",
        "adjudicatario_key": "rival",
    }
    return {**base, **campos}


class TestQuePodemosAfirmar:
    @pytest.mark.parametrize(
        ("campos", "resultado"),
        [
            pytest.param({}, "ellos_ganaron", id="adjudicado-al-rival"),
            pytest.param({"adjudicatario_key": "otra_empresa"}, "perdimos", id="gano-un-tercero"),
            pytest.param({"adjudicatario_key": None}, "perdimos", id="sin-adjudicatario"),
            pytest.param({"outcome": "won"}, "ganamos", id="lo-dice-nuestro-cierre"),
            pytest.param({"outcome": "pending"}, "sin_resolver", id="abierta"),
        ],
    )
    def test_ellos_ganaron_solo_si_el_adjudicatario_es_el_rival(
        self, campos: dict[str, Any], resultado: str
    ) -> None:
        assert construir_batallas("rival", [_cruce(**campos)]).batallas[0].resultado == resultado

    def test_declara_que_no_conoce_el_nif_propio(self) -> None:
        """Sin decirlo, un historial lleno de «perdimos» parecería un rival invencible."""
        assert construir_batallas("rival", [_cruce()]).sin_nif_propio is True
        assert construir_batallas("rival", [_cruce()], nif_propio="A1").sin_nif_propio is False


class TestBajasDeLaBatalla:
    def test_calcula_las_dos_bajas(self) -> None:
        batalla = construir_batallas("rival", [_cruce()]).batallas[0]
        assert (batalla.nuestra_baja, batalla.baja_ganadora) == (0.15, 0.2)

    @pytest.mark.parametrize(
        ("campos", "precio_registrado"),
        [
            pytest.param({"offer_price_eur": None}, False, id="sin-nuestro-precio"),
            # El importe a secas no sirve: puede llevar IVA (ADR-032).
            pytest.param({"presupuesto": None}, True, id="sin-presupuesto"),
            pytest.param({"presupuesto": 0}, True, id="presupuesto-cero"),
        ],
    )
    def test_sin_con_que_calcularla_no_hay_baja_pero_la_fila_cuenta(
        self, campos: dict[str, Any], precio_registrado: bool
    ) -> None:
        resultado = construir_batallas("rival", [_cruce(**campos)])
        assert resultado.n == 1
        assert resultado.batallas[0].nuestra_baja is None
        assert resultado.batallas[0].precio_registrado is precio_registrado


@pytest.mark.parametrize(
    ("importe", "esperado"),
    [
        (1_000, "< 15k"),
        (15_000, "15k-60k"),  # el límite inferior es inclusivo
        (20_000, "15k-60k"),
        (100_000, "60k-140k"),
        (500_000, "140k-1M"),
        (5_000_000, "> 1M"),
        (None, None),
        ("n/d", None),
    ],
)
def test_tramo_de_un_importe(importe: object, esperado: str | None) -> None:
    assert tramo_de(importe) == esperado


class TestCortes:
    def test_la_celda_escasa_no_publica_valor_pero_existe(self) -> None:
        corte = corte_por_procedimiento([_cruce(procedimiento="1")] * (MIN_POR_CELDA - 1))
        assert (corte[0].n, corte[0].baja_media) == (MIN_POR_CELDA - 1, None)

    def test_con_el_minimo_publica_ordenado_y_sin_codigos_crudos(self) -> None:
        filas = [
            _cruce(procedimiento=codigo) for codigo in ("9", "1") for _ in range(MIN_POR_CELDA)
        ]
        cortes = corte_por_procedimiento(filas)
        assert [(c.clave, c.baja_media) for c in cortes] == [
            ("Abierto", 0.2),
            ("Abierto simplificado", 0.2),
        ]

    def test_sin_procedimiento_la_fila_no_entra(self) -> None:
        assert corte_por_procedimiento([_cruce(procedimiento=None)] * MIN_POR_CELDA) == []

    def test_corte_por_tramo(self) -> None:
        assert corte_por_tramo([_cruce(importe=500_000.0)] * MIN_POR_CELDA)[0].clave == "140k-1M"
