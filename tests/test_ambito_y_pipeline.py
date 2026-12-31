"""F6.1 (ámbito de mercado), F4.1 (valor ponderado) y F3.1 (motivos de pérdida).

Los tres comparten una idea: **el supuesto viaja con la cifra**. El ámbito dice de
qué capa sale cada restricción, el valor ponderado publica sus probabilidades y el
reparto de pérdidas se abstiene por debajo del mínimo.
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


@pytest.mark.parametrize(
    ("perfil", "ajustes", "campos", "procedencia"),
    [
        pytest.param(None, None, {"cpvs": []}, {}, id="sin-nada-no-hay-restriccion"),
        pytest.param(
            None,
            {"tecnologias": ["SAP"], "cpvs": ["72"]},
            {"tecnologias": ["SAP"], "cpvs": ["72"]},
            {"tecnologias": "organizacion", "cpvs": "organizacion"},
            id="solo-organizacion",
        ),
        pytest.param(
            {"cpvs": ["48"]}, None, {"cpvs": ["48"]}, {"cpvs": "personal"}, id="solo-perfil"
        ),
        # No es «un bloque o el otro»: quien fija sus CPVs conserva el importe del equipo.
        pytest.param(
            {"cpvs": ["48"]},
            {"cpvs": ["72"], "importe_min": 100_000},
            {"cpvs": ["48"], "importe_min": 100_000},
            {"cpvs": "personal", "importe_min": "organizacion"},
            id="el-perfil-gana-campo-a-campo",
        ),
        # Vacío es «sin preferencia», no «ninguno».
        pytest.param(
            {"cpvs": []},
            {"cpvs": ["72"]},
            {"cpvs": ["72"]},
            {"cpvs": "organizacion"},
            id="lista-vacia-no-anula-la-organizacion",
        ),
        # `importe_min = 0` es una decisión («me valen todos»), no un hueco.
        pytest.param(
            {"importe_min": 0},
            {"importe_min": 500_000},
            {"importe_min": 0.0},
            {"importe_min": "personal"},
            id="un-cero-explicito-gana",
        ),
    ],
)
def test_precedencia_del_ambito(perfil, ajustes, campos, procedencia) -> None:
    ambito = resolver_ambito(perfil, OrganizationSettings(**ajustes) if ajustes else None)
    assert {campo: getattr(ambito, campo) for campo in campos} == campos
    assert ambito.procedencia == procedencia


def test_listas_sin_duplicados_ni_vacios() -> None:
    assert OrganizationSettings(cpvs=["72", "72", "  ", "48"]).cpvs == ["72", "48"]


@pytest.mark.parametrize(
    ("ajustes", "mensaje"),
    [
        ({"importe_min": 500_000, "importe_max": 100_000}, "importe_max"),
        # Guardarla en silencio dejaría al admin creyendo que configuró algo.
        ({"probabilidades_etapa": {"vendida": 90}}, "Etapa desconocida"),
        ({"probabilidades_etapa": {"submitted": 150}}, "entre 0 y 100"),
    ],
    ids=["rango-invertido", "etapa-inventada", "porcentaje-fuera-de-rango"],
)
def test_ajustes_invalidos_se_rechazan(ajustes, mensaje) -> None:
    with pytest.raises(ValidationError, match=mensaje):
        OrganizationSettings(**ajustes)


# ── F4.1 ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("editadas", "esperado"),
    [
        # Las terminales no puntúan: lo ganado ya está en `awarded_amount_eur`.
        ({}, {"identified": 10, "submitted": 60, "won": 0, "lost": 0}),
        # Las que la organización no toca conservan el default.
        ({"submitted": 80}, {"identified": 10, "submitted": 80}),
    ],
    ids=["defaults-de-d34", "editadas"],
)
def test_probabilidades_por_etapa(editadas, esperado) -> None:
    ajustes = OrganizationSettings(probabilidades_etapa=editadas)
    assert {etapa: ajustes.probabilidad_de(etapa) for etapa in esperado} == esperado


def _fila(status: str, importe: float | None, deadline: str | None = None) -> dict[str, Any]:
    return {"status": status, "tender_importe": importe, "tender_deadline": deadline}


class TestValorPonderado:
    def test_calculo_a_mano(self) -> None:
        """100k×10 % + 200k×20 % + 300k×30 % + 400k×50 % + 500k×60 % = 640.000 €."""
        abiertas = ("identified", "qualifying", "go_no_go", "preparing", "submitted")
        rows = [_fila(etapa, 100_000 * i) for i, etapa in enumerate(abiertas, 1)]
        # Las tres terminales no son pipeline.
        rows += [_fila(etapa, 900_000) for etapa in ("won", "lost", "withdrawn")]
        pipeline = _valor_ponderado(rows, OrganizationSettings())
        assert pipeline.valor == 640_000.0
        assert pipeline.sin_importe == 0
        assert pipeline.con_importe == 5
        assert pipeline.probabilidades == {e: PROBABILIDADES_ETAPA_DEFAULT[e] for e in abiertas}
        # Sin fecha no se sabe cuándo se resolverán, pero existen.
        assert pipeline.prevision == {}

    # Al 0 % la oportunidad sigue abierta: sin contarla, la pantalla decía que no había.
    @pytest.mark.parametrize(("pct", "valor"), [(100, 100_000.0), (0, 0.0)])
    def test_usa_y_publica_las_probabilidades_de_la_organizacion(self, pct, valor) -> None:
        ajustes = OrganizationSettings(probabilidades_etapa={"submitted": pct})
        pipeline = _valor_ponderado([_fila("submitted", 100_000)], ajustes)
        assert (pipeline.valor, pipeline.con_importe) == (valor, 1)
        assert pipeline.probabilidades == {"submitted": pct}

    def test_sin_importe_se_cuenta_aparte_y_no_como_cero(self) -> None:
        pipeline = _valor_ponderado(
            [_fila("submitted", None), _fila("submitted", 100_000)], OrganizationSettings()
        )
        assert pipeline.valor == 60_000.0
        assert pipeline.sin_importe == 1

    def test_con_precio_ofertado_cuenta_la_oferta_y_no_el_presupuesto(self) -> None:
        ofertada = {**_fila("submitted", 100_000), "offer_price_eur": Decimal("80000")}
        # Con oferta y sin importe publicado también hay cifra.
        solo_oferta = {**_fila("submitted", None), "offer_price_eur": Decimal("10000")}
        pipeline = _valor_ponderado([ofertada, solo_oferta], OrganizationSettings())
        assert pipeline.valor == 54_000.0
        assert (pipeline.con_importe, pipeline.con_oferta, pipeline.sin_importe) == (2, 2, 0)
        assert pipeline.por_etapa == {"submitted": 90_000.0}

    def test_sin_presentar_con_el_plazo_pasado_no_se_puede_ganar(self) -> None:
        """Una identificada vencida de 1 M€ sumaba 100.000 € para siempre."""
        rows = [
            _fila("identified", 1_000_000, "2026-12-25"),
            _fila("identified", 1_000_000, "2026-12-26"),  # hoy todavía se presenta
            _fila("submitted", 100_000, "2026-11-01"),  # presentada: el plazo ya no cuenta
        ]
        pipeline = _valor_ponderado(rows, OrganizationSettings(), date(2026, 12, 26))
        assert pipeline.valor == 160_000.0
        assert pipeline.plazo_vencido == 1
        # Con sus probabilidades, el reparto por etapa da la misma cifra.
        assert pipeline.por_etapa == {"identified": 1_000_000.0, "submitted": 100_000.0}
        assert pipeline.valor == sum(
            importe * pipeline.probabilidades[etapa] / 100
            for etapa, importe in pipeline.por_etapa.items()
        )

    def test_prevision_por_trimestre(self) -> None:
        pipeline = _valor_ponderado(
            [_fila("submitted", 100_000, "2026-11-15"), _fila("submitted", 200_000, "2027-02-01")],
            OrganizationSettings(),
        )
        assert pipeline.prevision == {"2026-Q4": 60_000.0, "2027-Q1": 120_000.0}
        assert pipeline.valor == 180_000.0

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
        ("01/10/2026", "2026-Q4"),  # DD/MM/YYYY lo publican varios conectores
        ("n/d", None),
        ("2026-13-45", None),
        (None, None),
    ],
)
def test_trimestre(fecha: str | None, esperado: str | None) -> None:
    assert _trimestre(fecha) == esperado


class TestPorEstado:
    HOY = date(2026, 11, 16)

    def test_un_elemento_por_estado_en_su_orden_con_ceros(self) -> None:
        rows = [_fila("qualifying", None), _fila("qualifying", None), _fila("vendida", None)]
        # «vendida» no es un estado: no cuenta en ninguno.
        assert [(e.estado, e.n) for e in _por_estado(rows, self.HOY)] == [
            ("identified", 0),
            ("qualifying", 2),
            ("go_no_go", 0),
            ("preparing", 0),
            ("submitted", 0),
            ("won", 0),
            ("lost", 0),
            ("withdrawn", 0),
        ]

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

    @pytest.mark.parametrize(
        ("estado", "plazo"),
        [
            ("identified", "2026-01-01"),
            ("submitted", "2026-01-01"),
            # Presentada o cerrada no tiene cierre aunque el plazo siga abierto.
            ("submitted", "2026-11-20"),
            ("won", "2026-11-20"),
        ],
    )
    def test_sin_nada_que_presentar_no_hay_cierre(self, estado: str, plazo: str) -> None:
        reparto = {e.estado: e for e in _por_estado([_fila(estado, None, plazo)], self.HOY)}
        assert (reparto[estado].n, reparto[estado].proximo_cierre) == (1, None)

    def test_importe_por_estado_sin_ponderar_y_con_su_hueco_declarado(self) -> None:
        rows = [
            _fila("preparing", 100_000),
            _fila("preparing", 50_000.5),
            _fila("preparing", None),
            _fila("submitted", 10_000),
        ]
        reparto = {e.estado: (e.importe_eur, e.sin_importe) for e in _por_estado(rows, self.HOY)}
        assert reparto["preparing"] == (150_000.5, 1)
        assert reparto["submitted"] == (10_000, 0)
        assert reparto["identified"] == (0, 0)


# ── F3.1 ────────────────────────────────────────────────────────────────────


def _cerradas(outcome: str, *codigos: str | None) -> list[dict[str, Any]]:
    return [{"outcome": outcome, "outcome_reason_code": codigo} for codigo in codigos]


@pytest.mark.parametrize(
    ("codigos", "esperado"),
    [
        # «60 % por precio» sobre tres casos es ruido con forma de conclusión.
        pytest.param(["precio"] * (MINIMO_PERDIDAS_POR_MOTIVO - 1), [], id="bajo-el-minimo"),
        # No se reparten entre los motivos: los inflarían.
        pytest.param(
            ["precio"] * 3 + [None] * 2,
            [("precio", 3, 0.6), (SIN_CODIFICAR, 2, 0.4)],
            id="sin-codigo-aparte",
        ),
        pytest.param(
            ["tecnica"] * 2 + ["precio"] * 2 + ["plazo"],
            [("precio", 2, 0.4), ("tecnica", 2, 0.4), ("plazo", 1, 0.2)],
            id="por-frecuencia-y-a-igualdad-por-nombre",
        ),
        # No la ganó nadie: repartirla entre los motivos la contaba como derrota.
        pytest.param(
            ["precio"] * 5 + ["desierto_o_anulado"] * 5, [("precio", 5, 1.0)], id="desiertas-fuera"
        ),
    ],
)
def test_reparto_de_perdidas_por_motivo(codigos, esperado) -> None:
    reparto = _perdidas_por_motivo(_cerradas("lost", *codigos))
    assert [(r.motivo, r.n, r.pct) for r in reparto] == esperado


def test_perdidas_ganadas_y_retiradas_no_se_mezclan() -> None:
    rows = [
        *_cerradas("lost", *["precio"] * 5),
        *_cerradas("won", *[None] * 10),
        *_cerradas(
            "cancelled", "sin_capacidad", "sin_capacidad", "no_encaja", None, "no_presentada"
        ),
    ]
    assert [(r.motivo, r.n) for r in _perdidas_por_motivo(rows)] == [("precio", 5)]
    assert [(r.motivo, r.n) for r in _perdidas_por_motivo(rows, outcome="cancelled")] == [
        ("sin_capacidad", 2),
        ("no_encaja", 1),
        ("no_presentada", 1),
        (SIN_CODIFICAR, 1),
    ]


def test_los_motivos_salen_del_contrato() -> None:
    """Una lista paralela sería lo primero en quedarse vieja."""
    esperados = "precio tecnica solvencia plazo desierto_o_anulado no_presentada otro"
    assert set(MOTIVOS_PERDIDA) == set(esperados.split())
    assert SIN_CODIFICAR not in MOTIVOS_PERDIDA
