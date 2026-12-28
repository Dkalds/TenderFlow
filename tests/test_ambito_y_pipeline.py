"""F6.1 (ámbito de mercado), F4.1 (valor ponderado) y F3.1 (motivos de pérdida).

Los tres comparten una idea que aquí se prueba explícitamente: **el supuesto
viaja con la cifra**. El ámbito dice de qué capa sale cada restricción, el
valor ponderado publica las probabilidades con las que se calculó, y el
reparto de pérdidas se abstiene por debajo del mínimo en vez de publicar un
porcentaje sobre tres casos.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from services.ambito_mercado import resolver_ambito
from services.pursuits_metricas import (
    MINIMO_PERDIDAS_POR_MOTIVO,
    SIN_CODIFICAR,
    PipelinePonderado,
    _perdidas_por_motivo,
    _por_estado,
    _trimestre,
    _valor_ponderado,
)
from services.pursuits_reglas import MOTIVOS_PERDIDA
from shared.dto import PROBABILIDADES_ETAPA_DEFAULT, OrganizationSettings

# ── F6.1 ────────────────────────────────────────────────────────────────────


class TestPrecedenciaDelAmbito:
    def test_sin_nada_no_hay_restriccion(self) -> None:
        ambito = resolver_ambito(None, None)
        assert ambito.procedencia == {}
        assert ambito.cpvs == []

    def test_solo_organizacion(self) -> None:
        ambito = resolver_ambito(None, OrganizationSettings(tecnologias=["SAP"], cpvs=["72"]))
        assert ambito.tecnologias == ["SAP"]
        assert ambito.cpvs == ["72"]
        assert ambito.procedencia == {"tecnologias": "organizacion", "cpvs": "organizacion"}

    def test_solo_perfil_personal(self) -> None:
        ambito = resolver_ambito({"cpvs": ["48"]}, None)
        assert ambito.cpvs == ["48"]
        assert ambito.procedencia == {"cpvs": "personal"}

    def test_el_perfil_gana_a_la_organizacion(self) -> None:
        """La regla del plan, literal: personal → organización → global."""
        ambito = resolver_ambito({"cpvs": ["48"]}, OrganizationSettings(cpvs=["72"]))
        assert ambito.cpvs == ["48"]
        assert ambito.procedencia["cpvs"] == "personal"

    def test_la_precedencia_es_campo_a_campo(self) -> None:
        """No es «un bloque o el otro»: quien fija sus CPVs conserva el rango
        de importe del equipo sin tener que copiarlo a mano."""
        ambito = resolver_ambito(
            {"cpvs": ["48"]},
            OrganizationSettings(cpvs=["72"], importe_min=100_000),
        )
        assert ambito.cpvs == ["48"]
        assert ambito.importe_min == 100_000
        assert ambito.procedencia == {"cpvs": "personal", "importe_min": "organizacion"}

    def test_lista_vacia_del_perfil_no_anula_la_organizacion(self) -> None:
        """Vacío es «sin preferencia», no «ninguno»."""
        ambito = resolver_ambito({"cpvs": []}, OrganizationSettings(cpvs=["72"]))
        assert ambito.cpvs == ["72"]
        assert ambito.procedencia["cpvs"] == "organizacion"

    def test_un_cero_explicito_del_perfil_si_gana(self) -> None:
        """`importe_min = 0` es una decisión («me valen todos»), no un hueco."""
        ambito = resolver_ambito({"importe_min": 0}, OrganizationSettings(importe_min=500_000))
        assert ambito.importe_min == 0.0
        assert ambito.procedencia["importe_min"] == "personal"

    def test_la_procedencia_solo_lista_lo_que_restringe(self) -> None:
        ambito = resolver_ambito(None, OrganizationSettings(cpvs=["72"]))
        assert set(ambito.procedencia) == {"cpvs"}


class TestValidacionDeAjustes:
    def test_rango_de_importe_invertido(self) -> None:
        with pytest.raises(ValidationError, match="importe_max"):
            OrganizationSettings(importe_min=500_000, importe_max=100_000)

    def test_listas_sin_duplicados_ni_vacios(self) -> None:
        ajustes = OrganizationSettings(cpvs=["72", "72", "  ", "48"])
        assert ajustes.cpvs == ["72", "48"]

    def test_seis_conceptos_de_ambito(self) -> None:
        """La métrica de cierre del plan: de 1 campo de ámbito a 6 conceptos."""
        campos = set(OrganizationSettings.model_fields)
        assert {
            "tecnologias",
            "cpvs",
            "ccaas",
            "importe_min",
            "importe_max",
            "tipos_organo",
            "procedimientos_excluidos",
        } <= campos


# ── F4.1 ────────────────────────────────────────────────────────────────────


class TestProbabilidadesPorEtapa:
    def test_defaults_de_d34(self) -> None:
        ajustes = OrganizationSettings()
        assert ajustes.probabilidad_de("identified") == 10
        assert ajustes.probabilidad_de("submitted") == 60

    def test_la_organizacion_puede_editarlas(self) -> None:
        ajustes = OrganizationSettings(probabilidades_etapa={"submitted": 80})
        assert ajustes.probabilidad_de("submitted") == 80
        # Las que no toca conservan el default, no se pierden.
        assert ajustes.probabilidad_de("identified") == 10

    def test_una_etapa_terminal_no_puntua(self) -> None:
        """Contar lo ganado aquí lo sumaría dos veces: ya está en
        `awarded_amount_eur`."""
        assert OrganizationSettings().probabilidad_de("won") == 0
        assert OrganizationSettings().probabilidad_de("lost") == 0

    def test_etapa_inventada_se_rechaza(self) -> None:
        """Guardarla en silencio dejaría al admin creyendo que configuró algo."""
        with pytest.raises(ValidationError, match="Etapa desconocida"):
            OrganizationSettings(probabilidades_etapa={"vendida": 90})

    def test_porcentaje_fuera_de_rango(self) -> None:
        with pytest.raises(ValidationError, match="entre 0 y 100"):
            OrganizationSettings(probabilidades_etapa={"submitted": 150})


def _fila(status: str, importe: float | None, deadline: str | None = None) -> dict[str, Any]:
    return {"status": status, "tender_importe": importe, "tender_deadline": deadline}


class TestValorPonderado:
    def test_calculo_a_mano(self) -> None:
        """Fixture de ocho oportunidades con el valor calculado a mano.

        100k×10 % + 200k×20 % + 300k×30 % + 400k×50 % + 500k×60 %
        = 10k + 40k + 90k + 200k + 300k = 640.000 €.
        """
        rows = [
            _fila("identified", 100_000),
            _fila("qualifying", 200_000),
            _fila("go_no_go", 300_000),
            _fila("preparing", 400_000),
            _fila("submitted", 500_000),
            # Las tres terminales no son pipeline.
            _fila("won", 900_000),
            _fila("lost", 900_000),
            _fila("withdrawn", 900_000),
        ]
        pipeline = _valor_ponderado(rows, OrganizationSettings())
        assert pipeline.valor == 640_000.0
        assert pipeline.sin_importe == 0
        assert pipeline.con_importe == 5

    def test_publica_las_probabilidades_usadas(self) -> None:
        """Sin los supuestos, «640.000 € de pipeline» no es reproducible."""
        pipeline = _valor_ponderado([_fila("submitted", 100_000)], OrganizationSettings())
        assert pipeline.probabilidades == {"submitted": PROBABILIDADES_ETAPA_DEFAULT["submitted"]}

    def test_respeta_la_configuracion_de_la_organizacion(self) -> None:
        ajustes = OrganizationSettings(probabilidades_etapa={"submitted": 100})
        pipeline = _valor_ponderado([_fila("submitted", 100_000)], ajustes)
        assert pipeline.valor == 100_000.0
        assert pipeline.probabilidades == {"submitted": 100}

    def test_una_etapa_al_cero_por_ciento_sigue_abierta(self) -> None:
        """Sin contarla, la pantalla decía que no había oportunidades abiertas."""
        ajustes = OrganizationSettings(probabilidades_etapa={"submitted": 0})
        pipeline = _valor_ponderado([_fila("submitted", 100_000)], ajustes)
        assert (pipeline.valor, pipeline.con_importe) == (0.0, 1)
        assert pipeline.probabilidades == {"submitted": 0}

    def test_sin_importe_se_cuenta_aparte_y_no_como_cero(self) -> None:
        """Tratarlo como cero baja el pipeline en silencio."""
        pipeline = _valor_ponderado(
            [_fila("submitted", None), _fila("submitted", 100_000)], OrganizationSettings()
        )
        assert pipeline.valor == 60_000.0
        assert pipeline.sin_importe == 1

    def test_con_precio_ofertado_cuenta_la_oferta_y_no_el_presupuesto(self) -> None:
        """Ofertar un 20 % a la baja no puede dejar la previsión en el presupuesto."""
        ofertada = {**_fila("submitted", 100_000), "offer_price_eur": Decimal("80000")}
        # Con oferta y sin importe publicado también hay cifra.
        solo_oferta = {**_fila("submitted", None), "offer_price_eur": Decimal("10000")}
        pipeline = _valor_ponderado([ofertada, solo_oferta], OrganizationSettings())
        assert pipeline.valor == 54_000.0
        assert (pipeline.con_importe, pipeline.con_oferta, pipeline.sin_importe) == (2, 2, 0)

    def test_sin_presentar_con_el_plazo_pasado_no_se_puede_ganar(self) -> None:
        """Una identificada vencida de 1 M€ sumaba 100.000 € para siempre."""
        hoy = date(2026, 12, 26)
        rows = [
            _fila("identified", 1_000_000, "2026-12-25"),
            _fila("identified", 1_000_000, "2026-12-26"),  # hoy todavía se presenta
            _fila("submitted", 100_000, "2026-11-01"),  # presentada: el plazo ya no cuenta
        ]
        pipeline = _valor_ponderado(rows, OrganizationSettings(), hoy)
        assert pipeline.valor == 160_000.0
        assert pipeline.plazo_vencido == 1

    def test_prevision_por_trimestre(self) -> None:
        pipeline = _valor_ponderado(
            [
                _fila("submitted", 100_000, "2026-11-15"),
                _fila("submitted", 200_000, "2027-02-01"),
            ],
            OrganizationSettings(),
        )
        assert pipeline.prevision == {"2026-Q4": 60_000.0, "2027-Q1": 120_000.0}
        assert round(sum(pipeline.prevision.values()), 2) == pipeline.valor

    def test_sin_fecha_no_entra_en_la_prevision_pero_si_en_el_valor(self) -> None:
        """La oportunidad existe aunque no se sepa cuándo se resolverá."""
        pipeline = _valor_ponderado([_fila("submitted", 100_000, None)], OrganizationSettings())
        assert pipeline.valor == 60_000.0
        assert pipeline.prevision == {}

    def test_pipeline_vacio(self) -> None:
        assert _valor_ponderado([], OrganizationSettings()) == PipelinePonderado(
            0.0, {}, 0, 0, 0, 0, {}
        )

    @pytest.mark.parametrize(
        ("fecha", "esperado"),
        [
            ("2026-01-01", "2026-Q1"),
            ("2026-03-31", "2026-Q1"),
            ("2026-04-01", "2026-Q2"),
            ("2026-12-31", "2026-Q4"),
        ],
    )
    def test_limites_de_trimestre(self, fecha: str, esperado: str) -> None:
        assert _trimestre(fecha) == esperado

    def test_fecha_malformada_no_tiene_trimestre(self) -> None:
        assert _trimestre("n/d") is None
        assert _trimestre("2026-13-45") is None
        assert _trimestre(None) is None

    def test_el_formato_espanol_si_tiene_trimestre(self) -> None:
        """DD/MM/YYYY lo publican varios conectores y `shared/dates` lo entiende.

        Tratarlo como malformado dejaba fuera de la previsión trimestral a
        oportunidades con fecha perfectamente conocida.
        """
        assert _trimestre("01/10/2026") == "2026-Q4"


class TestPorEstado:
    HOY = date(2026, 11, 16)

    def test_un_elemento_por_estado_en_su_orden_con_ceros(self) -> None:
        reparto = _por_estado([_fila("qualifying", None), _fila("qualifying", None)], self.HOY)
        assert [e.estado for e in reparto] == [
            "identified",
            "qualifying",
            "go_no_go",
            "preparing",
            "submitted",
            "won",
            "lost",
            "withdrawn",
        ]
        assert {e.estado: e.n for e in reparto if e.n} == {"qualifying": 2}

    def test_proximo_cierre_es_el_plazo_mas_cercano_que_no_ha_pasado(self) -> None:
        rows = [
            _fila("identified", None, "2026-11-15"),  # ayer: ya no cierra
            _fila("identified", None, "2026-12-18"),
            _fila("identified", None, "16/11/2026"),  # hoy cuenta
            _fila("identified", None, None),
        ]
        identificada = _por_estado(rows, self.HOY)[0]
        assert identificada.n == 4
        assert identificada.proximo_cierre == self.HOY

    def test_sin_plazo_por_delante_no_hay_cierre(self) -> None:
        reparto = _por_estado([_fila("submitted", None, "2026-01-01")], self.HOY)
        assert reparto[4].n == 1
        assert reparto[4].proximo_cierre is None

    def test_presentada_o_cerrada_no_tiene_cierre_aunque_el_plazo_siga_abierto(self) -> None:
        rows = [_fila("submitted", None, "2026-11-20"), _fila("won", None, "2026-11-20")]
        reparto = {e.estado: e for e in _por_estado(rows, self.HOY)}
        assert reparto["submitted"].n == 1
        assert reparto["submitted"].proximo_cierre is None
        assert reparto["won"].proximo_cierre is None

    def test_importe_por_estado_sin_ponderar_y_con_su_hueco_declarado(self) -> None:
        rows = [
            _fila("preparing", 100_000),
            _fila("preparing", 50_000.5),
            _fila("preparing", None),
            _fila("submitted", 10_000),
        ]
        reparto = {e.estado: e for e in _por_estado(rows, self.HOY)}
        assert (reparto["preparing"].importe_eur, reparto["preparing"].sin_importe) == (
            150_000.5,
            1,
        )
        assert (reparto["submitted"].importe_eur, reparto["submitted"].sin_importe) == (10_000, 0)
        assert (reparto["identified"].importe_eur, reparto["identified"].sin_importe) == (0, 0)

    def test_un_estado_desconocido_no_cuenta_en_ninguno(self) -> None:
        assert sum(e.n for e in _por_estado([_fila("vendida", None)], self.HOY)) == 0


# ── F3.1 ────────────────────────────────────────────────────────────────────


def _perdida(codigo: str | None) -> dict[str, Any]:
    return {"outcome": "lost", "outcome_reason_code": codigo}


class TestPerdidasPorMotivo:
    def test_se_abstiene_por_debajo_del_minimo(self) -> None:
        """«60 % por precio» sobre tres casos es ruido con forma de conclusión."""
        rows = [_perdida("precio")] * (MINIMO_PERDIDAS_POR_MOTIVO - 1)
        assert _perdidas_por_motivo(rows) == []

    def test_reparte_con_porcentaje(self) -> None:
        rows = [_perdida("precio")] * 3 + [_perdida("tecnica")] * 2
        reparto = _perdidas_por_motivo(rows)
        assert [(r.motivo, r.n) for r in reparto] == [("precio", 3), ("tecnica", 2)]
        assert reparto[0].pct == 0.6

    def test_los_sin_codigo_se_cuentan_aparte(self) -> None:
        """No se reparten entre los motivos: los inflarían."""
        rows = [_perdida("precio")] * 3 + [_perdida(None)] * 2
        motivos = {r.motivo for r in _perdidas_por_motivo(rows)}
        assert SIN_CODIFICAR in motivos

    def test_orden_determinista(self) -> None:
        """Dos consultas idénticas no pueden devolver órdenes distintos."""
        rows = [_perdida("tecnica")] * 2 + [_perdida("precio")] * 2 + [_perdida("plazo")]
        reparto = [r.motivo for r in _perdidas_por_motivo(rows)]
        assert reparto == ["precio", "tecnica", "plazo"]

    def test_las_ganadas_no_entran(self) -> None:
        rows = [_perdida("precio")] * 5 + [{"outcome": "won", "outcome_reason_code": None}] * 10
        reparto = _perdidas_por_motivo(rows)
        assert sum(r.n for r in reparto) == 5

    def test_una_desierta_no_es_una_perdida(self) -> None:
        """No la ganó nadie: repartirla entre los motivos la contaba como derrota."""
        rows = [_perdida("precio")] * 5 + [_perdida("desierto_o_anulado")] * 5
        reparto = _perdidas_por_motivo(rows)
        assert [(r.motivo, r.n, r.pct) for r in reparto] == [("precio", 5, 1.0)]

    def test_las_retiradas_llevan_su_propio_reparto(self) -> None:
        """Retirarse no es perder: ninguno de los dos repartos cuenta al otro."""
        rows = [_perdida("precio")] * 5 + [
            {"outcome": "cancelled", "outcome_reason_code": codigo}
            for codigo in ("sin_capacidad", "sin_capacidad", "no_encaja", None, "no_presentada")
        ]
        assert [r.motivo for r in _perdidas_por_motivo(rows)] == ["precio"]
        assert [(r.motivo, r.n) for r in _perdidas_por_motivo(rows, outcome="cancelled")] == [
            ("sin_capacidad", 2),
            ("no_encaja", 1),
            ("no_presentada", 1),
            (SIN_CODIFICAR, 1),
        ]

    def test_los_motivos_salen_del_contrato(self) -> None:
        """Una lista paralela sería lo primero en quedarse vieja."""
        assert set(MOTIVOS_PERDIDA) == {
            "precio",
            "tecnica",
            "solvencia",
            "plazo",
            "desierto_o_anulado",
            "no_presentada",
            "otro",
        }
        assert SIN_CODIFICAR not in MOTIVOS_PERDIDA
