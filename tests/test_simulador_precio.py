"""F2.2 — simulador de puntuación de la oferta.

Los puntos están calculados a mano en cada caso: un test que recalcule la fórmula con
el mismo código que prueba no comprueba nada. Lo segundo que se fija es la
**abstención**: lo que no se sabe calcular se dice, no se aproxima.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

import services.rag.fact_sheet as fact_sheet
from db.repositories.licitaciones import LicitacionRepository
from services.rag.valor_en_cita import sin_lo_contradicho
from services.simulador_precio import (
    MOTIVOS_SIN_CALCULO,
    SimulacionPrecio,
    SupuestoComite,
    escenario_comite,
    simular,
    simular_precio_de,
)
from shared.tender_facts import EvidenceRef, PriceFormulaFact, TenderFactSheet, WeightedCriterion


def _formula(
    formula_type: str, max_points: float | None = None, *, cita: str | None = None, **campos
) -> PriceFormulaFact:
    cita = cita or f"se valorará la baja ofertada con hasta {max_points or 'los'} puntos"
    return PriceFormulaFact(
        description="Puntuación del criterio precio",
        confidence=0.9,
        evidence=[EvidenceRef(documento_id=1, page_number=3, quote=cita)],
        formula_type=formula_type,
        max_points=max_points,
        **campos,
    )


def _simular(formula: PriceFormulaFact, *bajas: float, **opciones) -> SimulacionPrecio:
    return simular("EXP-1", [formula], bajas=list(bajas), **opciones)


_PROPORCIONAL = _formula("proporcional_inversa", 45)
_INVERSA = _formula("inversa_precio", 40)
_TRAMOS = _formula("lineal_por_tramos", 30, params={"0.05": 10, "0.10": 20, "0.15": 30})


@pytest.mark.parametrize(
    ("formula", "bajas", "mayor", "puntos"),
    [
        # 45 por (0,10 / 0,20) = 22,5; con la del 20 %, 45.
        pytest.param(_PROPORCIONAL, [0.10, 0.20], 0.20, [22.5, 45.0], id="proporcional"),
        pytest.param(_PROPORCIONAL, [0.40], 0.20, [45.0], id="no-pasa-del-maximo"),
        pytest.param(_PROPORCIONAL, [0.0], 0.0, [45.0], id="si-nadie-baja-todos-arriba"),
        # Supuesto conservador: alguien bajará tanto como el peor escenario.
        pytest.param(_PROPORCIONAL, [0.10, 0.20], None, [22.5, 45.0], id="sin-rival-esperado"),
        # Precios 0,90 y 0,80: 40 por 0,80 / 0,90 = 35,555… (20 con la proporcional).
        pytest.param(_INVERSA, [0.10, 0.20], 0.20, [35.56, 40.0], id="inversa-al-precio"),
        pytest.param(_INVERSA, [0.30, 1.0], 0.20, [40.0, 40.0], id="mejorar-la-mejor-baja"),
        # 40 por 0,75 / 1 = 30.
        pytest.param(_INVERSA, [0.0], 0.25, [30.0], id="sin-baja-frente-a-un-rival"),
        pytest.param(_TRAMOS, [0.03, 0.05, 0.12, 0.30], None, [0.0, 10.0, 20.0, 30.0], id="tramos"),
        # El extractor puede leer mal un tramo; el máximo manda.
        pytest.param(
            _formula("lineal_por_tramos", 30, params={"0.10": 999}),
            [0.15],
            None,
            [30.0],
            id="tramo-por-encima-del-maximo",
        ),
        # ``params`` admite claves libres: «umbral» no es un tramo.
        pytest.param(
            _formula("lineal_por_tramos", 30, params={"umbral": 0.25, "0.1": 30}),
            [0.15],
            None,
            [30.0],
            id="clave-que-no-es-un-tramo",
        ),
    ],
)
def test_puntos_calculados_a_mano(
    formula: PriceFormulaFact, bajas: list[float], mayor: float | None, puntos: list[float]
) -> None:
    sim = _simular(formula, *bajas, baja_mayor_esperada=mayor)
    assert [e.puntos for e in sim.escenarios] == puntos
    assert sim.sin_calculo is None
    assert sim.formula_tipo == formula.formula_type


def test_los_escenarios_salen_ordenados_y_dentro_de_rango() -> None:
    sim = _simular(_PROPORCIONAL, 0.20, 1.5, 0.05, -0.1, 0.10, baja_mayor_esperada=0.20)
    assert [e.baja for e in sim.escenarios] == [0.05, 0.10, 0.20]


@pytest.mark.parametrize(
    ("campos", "media", "bajas", "temerarias", "umbral"),
    [
        pytest.param(
            {"umbral_temeridad": 0.25}, None, [0.20, 0.30], [False, True], 0.25, id="fijo"
        ),
        pytest.param({}, None, [0.50], [False], None, id="sin-umbral"),
        # Un 0 marcaría temeraria cualquier baja; es el extractor rellenando el campo.
        pytest.param({"umbral_temeridad": 0}, None, [0.05, 0.25], [False, False], None, id="cero"),
        pytest.param(
            {"umbral_temeridad": 0.25, "umbral_temeridad_sobre": "presupuesto"},
            0.05,
            [0.20, 0.30],
            [False, True],
            0.25,
            id="sobre-el-presupuesto-ignora-la-media",
        ),
        # Art. 85 RGLCAP, «más de» diez puntos: la que se queda justo en el 22 % no lo es.
        pytest.param(
            {"umbral_temeridad": 0.10, "umbral_temeridad_sobre": "media_ofertas"},
            0.12,
            [0.20, 0.22, 0.25],
            [False, False, True],
            0.22,
            id="media-mas-margen",
        ),
        pytest.param(
            {"umbral_temeridad": 0.10, "umbral_temeridad_sobre": "media_ofertas"},
            None,
            [0.15, 0.40],
            [False, False],
            None,
            id="sin-media-no-se-marca-contra-el-margen",
        ),
    ],
)
def test_temeridad(
    campos: dict[str, object],
    media: float | None,
    bajas: list[float],
    temerarias: list[bool],
    umbral: float | None,
) -> None:
    sim = _simular(_formula("con_umbral_temeridad", 40, **campos), *bajas, baja_media=media)
    assert [e.temeraria for e in sim.escenarios] == temerarias
    assert sim.umbral_temeridad == umbral
    assert sim.temeridad_sobre_media is (campos.get("umbral_temeridad_sobre") == "media_ofertas")
    # Una temeraria justificada se acepta: el simulador la marca, no la excluye.
    assert sim.escenarios[-1].puntos == 40.0


@pytest.mark.parametrize(
    ("formula", "propia", "rival", "mayor", "hueco"),
    [
        pytest.param(_PROPORCIONAL, 0.20, 0.10, 0.20, 22.5, id="ventaja"),
        pytest.param(_PROPORCIONAL, 0.10, 0.20, 0.20, -22.5, id="desventaja"),
        pytest.param(_INVERSA, 0.10, 0.20, 0.20, -4.44, id="inversa"),
        # Como llama la ruta, sin ``baja_mayor_esperada``: el rival es la mejor oferta.
        pytest.param(_INVERSA, 0.10, 0.20, None, -4.44, id="rival-mejor-oferta-inversa"),
        pytest.param(_PROPORCIONAL, 0.10, 0.20, None, -22.5, id="rival-mejor-oferta-proporcional"),
        # 40 menos 13,333…: en centésimas, como los puntos.
        pytest.param(
            _formula("proporcional_inversa", 40), 0.30, 0.10, None, 26.67, id="centesimas"
        ),
        pytest.param(_PROPORCIONAL, 0.10, None, None, None, id="sin-referencia"),
    ],
)
def test_hueco_contra_el_rival(
    formula: PriceFormulaFact,
    propia: float,
    rival: float | None,
    mayor: float | None,
    hueco: float | None,
) -> None:
    sim = _simular(formula, propia, baja_referencia=rival, baja_mayor_esperada=mayor)
    assert sim.hueco_vs_referencia == hueco


def test_el_pliego_manda_sobre_el_peso() -> None:
    sim = _simular(_formula("proporcional_inversa", 60), 0.10, peso_precio_pct=45)
    assert (sim.puntos_precio, sim.puntos_precio_origen) == (60.0, "pliego")


_ABSTENCIONES = [
    (_formula("otra", 45), "formula_no_calculable"),
    (_formula("lineal_por_tramos", 30, params={"umbral": 0.25}), "formula_no_calculable"),
    (_formula("proporcional_inversa"), "sin_puntos_de_precio"),
]


@pytest.mark.parametrize(
    ("formula", "motivo"), _ABSTENCIONES, ids=["otra", "sin-tramo-legible", "sin-puntos-ni-peso"]
)
def test_lo_que_no_se_sabe_calcular_no_se_aproxima(formula: PriceFormulaFact, motivo: str) -> None:
    sim = _simular(formula, 0.10)
    assert sim.sin_calculo == motivo
    assert sim.escenarios == []


def test_sin_formula_la_respuesta_no_trae_ningun_dato_inventado() -> None:
    """Nada de umbral, temeridad sobre la media ni puntos: solo el motivo."""
    sim = simular("EXP-1", [], bajas=[0.10], baja_referencia=0.15, baja_media=0.12)

    assert sim.model_dump() == {
        "licitacion_id": "EXP-1",
        "formula_tipo": None,
        "puntos_precio": None,
        "puntos_precio_origen": "desconocido",
        "peso_de_ted": False,
        "escenarios": [],
        "baja_mejor_oferta": None,
        "hueco_vs_referencia": None,
        "baja_referencia": None,
        "umbral_temeridad": None,
        "temeridad_sobre_media": False,
        "baja_media": None,
        "corte_tecnico_puntos": None,
        "corte_tecnico_pct": None,
        "lote_numero": None,
        "otras_formulas": 0,
        "sin_calculo": "sin_formula",
    }


def test_cada_motivo_de_abstencion_esta_en_la_lista_publicada() -> None:
    """La UI escribe un texto por motivo: la lista tiene que ser la de los que salen."""
    assert {"sin_formula", *(motivo for _, motivo in _ABSTENCIONES)} == set(MOTIVOS_SIN_CALCULO)


# ── simular_precio_de: de dónde sale cada dato ──────────────────────────────


def _preparar(
    monkeypatch: pytest.MonkeyPatch,
    formulas: PriceFormulaFact | list[PriceFormulaFact] | None,
    fila: object,
    criterios: tuple[WeightedCriterion, ...] = (),
) -> None:
    """Sustituye la ficha del pliego y la fila de la licitación."""
    if isinstance(formulas, PriceFormulaFact):
        formulas = [formulas]
    # Como la entrega ``get_fact_sheet``: ya sin lo que contradice su propia cita.
    ficha = formulas and SimpleNamespace(
        facts=sin_lo_contradicho(
            TenderFactSheet(price_formula=formulas, award_criteria=list(criterios))
        )
    )
    monkeypatch.setattr(fact_sheet, "get_fact_sheet", lambda _lic: ficha)

    def get_by_id(_self: object, _lic: str) -> object:
        if isinstance(fila, Exception):
            raise fila
        return fila

    monkeypatch.setattr(LicitacionRepository, "get_by_id", get_by_id)


def test_sin_ficha_del_pliego_es_sin_formula(monkeypatch: pytest.MonkeyPatch) -> None:
    _preparar(monkeypatch, None, {"peso_precio_pct": 40})
    assert simular_precio_de("EXP-1").sin_calculo == "sin_formula"


def test_sin_bajas_pedidas_simula_del_5_al_25_por_ciento(monkeypatch: pytest.MonkeyPatch) -> None:
    _preparar(monkeypatch, _PROPORCIONAL, None)
    sim = simular_precio_de("EXP-1")
    assert [e.baja for e in sim.escenarios] == [0.05, 0.10, 0.15, 0.20, 0.25]
    assert sim.puntos_precio_origen == "pliego"


@pytest.mark.parametrize(
    ("fila", "puntos", "origen", "motivo"),
    [
        ({"peso_precio_pct": 45.0}, 45.0, "peso_precio", None),
        ({"peso_precio_pct": None}, None, "desconocido", "sin_puntos_de_precio"),
        (None, None, "desconocido", "sin_puntos_de_precio"),
        (RuntimeError("bd caída"), None, "desconocido", "sin_puntos_de_precio"),
    ],
)
def test_sin_puntos_en_el_pliego_usa_el_peso_del_precio_de_la_licitacion(
    monkeypatch: pytest.MonkeyPatch,
    fila: object,
    puntos: float | None,
    origen: str,
    motivo: str | None,
) -> None:
    """Y si la licitación no lo tiene, o no se puede leer, no se calcula."""
    _preparar(monkeypatch, _formula("proporcional_inversa"), fila)
    sim = simular_precio_de("EXP-1", bajas=[0.10])
    assert (sim.puntos_precio, sim.puntos_precio_origen) == (puntos, origen)
    assert sim.sin_calculo == motivo


_CITA_TRAMOS = "baja del 5 %, 10 puntos; del 10 %, 20 puntos; del 15 %, 30 puntos"
_CITA_TEMERIDAD = "hasta 45 puntos; temeraria si la baja supera el 20 %"


@pytest.mark.parametrize(
    ("formula", "puntos", "origen", "temeraria", "motivo"),
    [
        (_formula("inversa_precio", 45, cita="hasta 60 puntos"), 50, "peso_precio", False, None),
        (_formula("inversa_precio", 45, cita="según la fórmula"), 50, "peso_precio", False, None),
        (_formula("inversa_precio", 45, cita="hasta 45 puntos"), 45, "pliego", False, None),
        (
            _formula("con_umbral_temeridad", 45, cita=_CITA_TEMERIDAD, umbral_temeridad=0.2),
            45,
            "pliego",
            True,
            None,
        ),
        (
            _formula("con_umbral_temeridad", 45, cita=_CITA_TEMERIDAD, umbral_temeridad=0.1),
            45,
            "pliego",
            False,
            None,
        ),
        (
            _formula("lineal_por_tramos", 30, cita=_CITA_TRAMOS, params={"0.05": 10, "0.15": 30}),
            30,
            "pliego",
            False,
            None,
        ),
        (
            _formula("lineal_por_tramos", 30, cita=_CITA_TRAMOS, params={"0.05": 25, "0.15": 30}),
            None,
            "desconocido",
            False,
            "formula_no_calculable",
        ),
    ],
)
def test_del_pliego_solo_se_calcula_con_cifras_que_estan_en_su_cita(
    monkeypatch: pytest.MonkeyPatch,
    formula: PriceFormulaFact,
    puntos: float | None,
    origen: str,
    temeraria: bool,
    motivo: str | None,
) -> None:
    _preparar(monkeypatch, formula, {"peso_precio_pct": 50})
    sim = simular_precio_de("EXP-1", bajas=[0.22])
    assert (sim.puntos_precio, sim.puntos_precio_origen) == (puntos, origen)
    assert any(e.temeraria for e in sim.escenarios) is temeraria
    assert sim.sin_calculo == motivo


def test_comite_con_peso_ted_y_baja_rival(monkeypatch: pytest.MonkeyPatch) -> None:
    _preparar(monkeypatch, _formula("proporcional_inversa"), {"id_externo": "EXP"})
    monkeypatch.setattr(LicitacionRepository, "peso_precio_ted", lambda _self, _lic: 40)
    supuesto = SupuestoComite(baja_pct=10, rival_pct=20, tecnica_rival=31)

    caso = escenario_comite("EXP", supuesto, 100_000, Decimal("93000"))

    assert caso.puntos.peso_de_ted
    assert caso.tecnica_para_empatar == 51
    assert (caso.precio_eur, caso.margen_eur) == (90000, -3000)
    sin_base = escenario_comite("EXP", supuesto, None, Decimal("93000"))
    assert (sin_base.precio_eur, sin_base.margen_eur) == (None, None)


def _memoria(cita: str, **campos: float) -> WeightedCriterion:
    return WeightedCriterion(
        name="Memoria técnica",
        description="Memoria técnica",
        criterion_type="judgement",
        confidence=0.9,
        evidence=[EvidenceRef(documento_id=1, page_number=4, quote=cita)],
        **campos,
    )


_MITAD = {"weight_pct": 50, "minimum_threshold_pct": 50}


@pytest.mark.parametrize(
    ("memoria", "corte"),
    [
        (_memoria("mínimo de 35 puntos", minimum_threshold_points=35), (35.0, None)),
        (_memoria("según el anexo", minimum_threshold_points=35), (None, None)),
        (_memoria("mínimo de 25 puntos", minimum_threshold_points=35), (None, None)),
        # Los puntos salen del peso y del porcentaje: hacen falta los dos.
        (_memoria("hasta 50 puntos, con un mínimo del 50 %", **_MITAD), (25.0, 50.0)),
        (_memoria("con un mínimo del 60 %", weight_pct=50, minimum_threshold_pct=60), (None, 60.0)),
        (_memoria("hasta 50 puntos", weight_pct=50, minimum_threshold_pct=60), (None, None)),
        # Un mínimo en puntos no es un porcentaje, se escriba en la lengua que se escriba.
        *(
            (_memoria(cita, weight_pct=60, minimum_threshold_pct=30), (None, None))
            for cita in (
                "fins a 60 punts, amb un mínim de 30 punts",
                "ata 60 puntos, cun mínimo de 30 puntos",
                "gehienez 60 puntu, gutxienez 30 puntu",
            )
        ),
    ],
)
def test_el_corte_tecnico_solo_sale_de_cifras_que_estan_en_su_cita(
    monkeypatch: pytest.MonkeyPatch,
    memoria: WeightedCriterion,
    corte: tuple[float | None, float | None],
) -> None:
    _preparar(monkeypatch, _PROPORCIONAL, None, (memoria,))
    sim = simular_precio_de("EXP", bajas=[0.10])
    assert (sim.corte_tecnico_puntos, sim.corte_tecnico_pct) == corte


@pytest.mark.parametrize(
    ("bajas", "rival", "mejor"),
    [([], None, 0.25), ([0.12], None, 0.12), ([0.12], 0.18, 0.18), ([0.12], 0.08, 0.12)],
)
def test_dice_con_que_mejor_oferta_ha_repartido_los_puntos(
    monkeypatch: pytest.MonkeyPatch, bajas: list[float], rival: float | None, mejor: float
) -> None:
    _preparar(monkeypatch, _PROPORCIONAL, None)
    sim = simular_precio_de("EXP", bajas=bajas, baja_referencia=rival)
    assert sim.baja_mejor_oferta == mejor


def test_por_tramos_los_puntos_no_dependen_de_la_mejor_oferta() -> None:
    assert _simular(_TRAMOS, 0.12).baja_mejor_oferta is None


@pytest.mark.parametrize(
    ("lote", "puntos", "otras"),
    [
        # Sin lote se usa la primera, y se dice de cuál es y cuántas más hay.
        pytest.param(None, 40.0, 2, id="sin_lote"),
        pytest.param("1", 40.0, 0, id="la_suya"),
        pytest.param("Lote 3", 60.0, 0, id="la_de_varios_lotes"),
        # La del lote 1 no vale para el 5.
        pytest.param("5", None, 0, id="sin_la_suya_no_usa_la_de_otro"),
    ],
)
def test_la_formula_es_la_del_lote_y_no_la_de_otro(
    monkeypatch: pytest.MonkeyPatch, lote: str | None, puntos: float | None, otras: int
) -> None:
    formulas = [
        _formula("proporcional_inversa", 40, lot_number="1"),
        _formula("inversa_precio", 60, lot_number="2, 3 y 4"),
        _formula("inversa_precio", 50, lot_number="6"),
    ]
    _preparar(monkeypatch, formulas, None)
    sim = simular_precio_de("EXP", lote_numero=lote)
    assert (sim.puntos_precio, sim.otras_formulas) == (puntos, otras)
    assert sim.lote_numero == (lote or "1")
    assert (sim.sin_calculo == "sin_formula") is (puntos is None)


@pytest.mark.parametrize(
    ("rotulo", "lote", "es_la_suya"),
    [
        ("1 a 5", "3", True),
        ("Lotes 1-5", "5", True),
        ("1 a 5", "6", False),
        ("2; 3", "2", True),
        ("1/2", "2", True),
        ("Lote 1: Soporte", "1", True),
        ("Lote 1: 24 a 48 horas", "30", False),
        ("Lote 01", "1", True),
        ("Todos los lotes", "7", True),
        ("Lote III", "lote iii", True),
        ("Lote 12", "1", False),
    ],
)
def test_el_rotulo_del_pliego_puede_nombrar_varios_lotes(
    monkeypatch: pytest.MonkeyPatch, rotulo: str, lote: str, es_la_suya: bool
) -> None:
    _preparar(monkeypatch, [_formula("inversa_precio", 60, lot_number=rotulo)], None)
    sim = simular_precio_de("EXP", lote_numero=lote)
    assert (sim.sin_calculo is None) is es_la_suya


def test_el_comite_dice_cuantas_formulas_le_impiden_calcular(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    formulas = [_formula("proporcional_inversa", 40), _formula("inversa_precio", 60)]
    _preparar(monkeypatch, formulas, None)
    sim = simular_precio_de("EXP", exigir_formula_unica=True)
    assert (sim.sin_calculo, sim.otras_formulas) == ("formula_no_calculable", 1)


def test_por_lote_elige_su_formula_y_el_comite_respeta_el_corte_tecnico(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    memoria = _memoria("Memoria técnica, 50 puntos; mínimo del 50 %", **_MITAD)
    formulas = [
        _formula("proporcional_inversa", 40, lot_number="1"),
        _formula("inversa_precio", 60, lot_number="2"),
    ]
    _preparar(monkeypatch, formulas, None, (memoria,))

    sim = simular_precio_de("EXP", bajas=[0.10], lote_numero="Lote 2", exigir_formula_unica=True)
    assert sim.sin_calculo is None
    assert (sim.formula_tipo, sim.puntos_precio) == ("inversa_precio", 60.0)
    assert (sim.corte_tecnico_puntos, sim.corte_tecnico_pct) == (25.0, 50.0)

    # Empatar con el rival solo exigiría 10 puntos técnicos, pero el corte del
    # art. 146.3 LCSP exige al menos 25 para abrir el sobre económico.
    supuesto = SupuestoComite(baja_pct=20, rival_pct=20, tecnica_rival=10)
    caso = escenario_comite("EXP", supuesto, 100_000, Decimal("70000"), lote_numero="2")
    assert caso.tecnica_para_empatar == 25.0
