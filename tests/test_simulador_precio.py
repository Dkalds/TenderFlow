"""F2.2 — simulador de puntuación de la oferta.

Los puntos están calculados a mano en cada test. Es lo que pide el criterio de
aceptación y lo único que sirve: un test que recalcule la fórmula con el mismo
código que prueba no comprueba nada.

Lo segundo que se fija aquí es la **abstención**: sin fórmula, con una fórmula
que no se sabe calcular o sin puntos que repartir, el simulador dice por qué y
no aproxima. Aproximar acierta casi siempre y falla justo en el pliego raro,
que es donde alguien se juega el margen.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from services.simulador_precio import simular
from shared.tender_facts import EvidenceRef, PriceFormulaFact


def _formula(**kwargs: object) -> PriceFormulaFact:
    """Fórmula con una evidencia válida: ninguna familia viaja sin cita."""
    base: dict[str, object] = {
        "description": "Puntuación del criterio precio",
        "confidence": 0.9,
        "evidence": [
            EvidenceRef(documento_id=1, page_number=3, quote="se valorará la baja ofertada")
        ],
    }
    base.update(kwargs)
    return PriceFormulaFact(**base)  # type: ignore[arg-type]  # kwargs tipados por el modelo


class TestProporcionalInversa:
    def test_puntos_calculados_a_mano(self) -> None:
        """45 puntos, la mayor baja esperada es el 20 %.

        Con una baja del 10 %: 45 × (0,10 / 0,20) = 22,5.
        Con una del 20 %: 45 × 1 = 45.
        """
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=45)],
            bajas=[0.10, 0.20],
            baja_mayor_esperada=0.20,
        )
        assert [e.puntos for e in sim.escenarios] == [22.5, 45.0]

    def test_no_pasa_del_maximo(self) -> None:
        """Bajar más que el rival no da más de lo que reparte el criterio."""
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=45)],
            bajas=[0.40],
            baja_mayor_esperada=0.20,
        )
        assert sim.escenarios[0].puntos == 45.0

    def test_si_nadie_baja_todos_empatan_arriba(self) -> None:
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=45)],
            bajas=[0.0],
            baja_mayor_esperada=0.0,
        )
        assert sim.escenarios[0].puntos == 45.0

    def test_sin_rival_esperado_usa_la_baja_mas_alta_simulada(self) -> None:
        """Supuesto conservador: alguien bajará tanto como el peor escenario."""
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=45)],
            bajas=[0.10, 0.20],
        )
        assert [e.puntos for e in sim.escenarios] == [22.5, 45.0]

    def test_los_escenarios_salen_ordenados(self) -> None:
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=45)],
            bajas=[0.20, 0.05, 0.10],
            baja_mayor_esperada=0.20,
        )
        assert [e.baja for e in sim.escenarios] == [0.05, 0.10, 0.20]


class TestInversaPrecio:
    def test_puntos_calculados_a_mano(self) -> None:
        """40 puntos, la mejor baja esperada es el 20 %.

        Precio con baja del 10 %: 0,90; el más bajo: 0,80.
        40 × 0,80 / 0,90 = 35,555… → 35,56. Con la del 20 %: 40.
        """
        sim = simular(
            "EXP-1",
            [_formula(formula_type="inversa_precio", max_points=40)],
            bajas=[0.10, 0.20],
            baja_mayor_esperada=0.20,
        )
        assert [e.puntos for e in sim.escenarios] == [35.56, 40.0]

    def test_no_es_la_proporcional_a_la_baja(self) -> None:
        """La misma baja da 20 puntos con `proporcional_inversa`: no son intercambiables."""
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=40)],
            bajas=[0.10],
            baja_mayor_esperada=0.20,
        )
        assert sim.escenarios[0].puntos == 20.0

    def test_mejorar_la_mejor_baja_da_el_maximo(self) -> None:
        sim = simular(
            "EXP-1",
            [_formula(formula_type="inversa_precio", max_points=40)],
            bajas=[0.30, 1.0],
            baja_mayor_esperada=0.20,
        )
        assert [e.puntos for e in sim.escenarios] == [40.0, 40.0]

    def test_sin_baja_frente_a_un_rival(self) -> None:
        """Baja 0 contra un rival al 25 %: 40 × 0,75 / 1 = 30."""
        sim = simular(
            "EXP-1",
            [_formula(formula_type="inversa_precio", max_points=40)],
            bajas=[0.0],
            baja_mayor_esperada=0.25,
        )
        assert sim.escenarios[0].puntos == 30.0

    def test_hueco_contra_el_rival(self) -> None:
        """Bajo el 10 % contra un rival al 20 %: 35,56 − 40 = −4,44."""
        sim = simular(
            "EXP-1",
            [_formula(formula_type="inversa_precio", max_points=40)],
            bajas=[0.10],
            baja_referencia=0.20,
            baja_mayor_esperada=0.20,
        )
        assert sim.hueco_vs_referencia == -4.44


class TestPorTramos:
    def test_escalones(self) -> None:
        """Tramos: ≥5 % → 10 pts, ≥10 % → 20, ≥15 % → 30. Máximo 30."""
        formula = _formula(
            formula_type="lineal_por_tramos",
            max_points=30,
            params={"0.05": 10, "0.10": 20, "0.15": 30},
        )
        sim = simular("EXP-1", [formula], bajas=[0.03, 0.05, 0.12, 0.30])
        assert [e.puntos for e in sim.escenarios] == [0.0, 10.0, 20.0, 30.0]

    def test_por_debajo_del_primer_tramo_no_puntua(self) -> None:
        formula = _formula(formula_type="lineal_por_tramos", max_points=30, params={"0.10": 30})
        sim = simular("EXP-1", [formula], bajas=[0.05])
        assert sim.escenarios[0].puntos == 0.0

    def test_un_tramo_por_encima_del_maximo_se_recorta(self) -> None:
        """El extractor puede leer mal un tramo; el máximo manda."""
        formula = _formula(formula_type="lineal_por_tramos", max_points=30, params={"0.10": 999})
        sim = simular("EXP-1", [formula], bajas=[0.15])
        assert sim.escenarios[0].puntos == 30.0


class TestTemeridad:
    def test_marca_las_bajas_temerarias(self) -> None:
        formula = _formula(
            formula_type="con_umbral_temeridad", max_points=40, umbral_temeridad=0.25
        )
        sim = simular("EXP-1", [formula], bajas=[0.20, 0.30], baja_mayor_esperada=0.30)
        assert [e.temeraria for e in sim.escenarios] == [False, True]

    def test_no_las_excluye_por_su_cuenta(self) -> None:
        """Una temeraria justificada se acepta; decidirlo no le toca al simulador."""
        formula = _formula(
            formula_type="con_umbral_temeridad", max_points=40, umbral_temeridad=0.25
        )
        sim = simular("EXP-1", [formula], bajas=[0.30], baja_mayor_esperada=0.30)
        assert sim.escenarios[0].puntos == 40.0

    def test_sin_umbral_ninguna_es_temeraria(self) -> None:
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=40)],
            bajas=[0.50],
        )
        assert sim.escenarios[0].temeraria is False

    def test_umbral_cero_no_es_un_umbral(self) -> None:
        """Un 0 marcaría temeraria cualquier baja; es el extractor rellenando el campo."""
        formula = _formula(formula_type="proporcional_inversa", max_points=40, umbral_temeridad=0)
        sim = simular("EXP-1", [formula], bajas=[0.05, 0.25])
        assert [e.temeraria for e in sim.escenarios] == [False, False]


class TestTemeridadSobreLaMedia:
    """Art. 85 RGLCAP: temeraria la baja que supera en X puntos a la media."""

    @staticmethod
    def _sobre_media() -> PriceFormulaFact:
        return _formula(
            formula_type="con_umbral_temeridad",
            max_points=40,
            umbral_temeridad=0.10,
            umbral_temeridad_sobre="media_ofertas",
        )

    def test_el_umbral_es_la_media_mas_el_margen(self) -> None:
        """Media del 12 % y margen de 10 puntos: temeraria por encima del 22 %.

        «Más de» diez puntos: la baja que se queda justo en el 22 % no lo es.
        """
        sim = simular("EXP-1", [self._sobre_media()], bajas=[0.20, 0.22, 0.25], baja_media=0.12)
        assert [e.temeraria for e in sim.escenarios] == [False, False, True]
        assert sim.umbral_temeridad == 0.22
        assert sim.temeridad_sobre_media is True

    def test_sin_media_no_se_marca_contra_el_margen(self) -> None:
        """Antes un margen de 0,10 se leía como «temeraria desde el 10 %»."""
        sim = simular("EXP-1", [self._sobre_media()], bajas=[0.15, 0.40])
        assert [e.temeraria for e in sim.escenarios] == [False, False]
        assert sim.umbral_temeridad is None
        assert sim.temeridad_sobre_media is True

    def test_el_umbral_sobre_el_presupuesto_ignora_la_media(self) -> None:
        formula = _formula(
            formula_type="con_umbral_temeridad",
            max_points=40,
            umbral_temeridad=0.25,
            umbral_temeridad_sobre="presupuesto",
        )
        sim = simular("EXP-1", [formula], bajas=[0.20, 0.30], baja_media=0.05)
        assert [e.temeraria for e in sim.escenarios] == [False, True]
        assert sim.umbral_temeridad == 0.25
        assert sim.temeridad_sobre_media is False


class TestHuecoContraElRival:
    def test_ventaja_positiva(self) -> None:
        """Bajo el 20 % contra un rival que baja el 10 %: 45 - 22,5 = +22,5."""
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=45)],
            bajas=[0.20],
            baja_referencia=0.10,
            baja_mayor_esperada=0.20,
        )
        assert sim.hueco_vs_referencia == 22.5

    def test_desventaja_negativa(self) -> None:
        """El signo es lo informativo: hay que compensar en juicio de valor."""
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=45)],
            bajas=[0.10],
            baja_referencia=0.20,
            baja_mayor_esperada=0.20,
        )
        assert sim.hueco_vs_referencia == -22.5

    def test_el_rival_que_baja_mas_es_la_mejor_oferta(self) -> None:
        """Como llama la ruta: sin `baja_mayor_esperada`, solo tu baja y la del rival.

        Bajo el 10 % y el rival el 20 %: la mejor oferta es la suya.
        Inversa al precio: 40 × 0,80 / 0,90 = 35,56; el rival, 40; hueco −4,44.
        Antes la mejor baja era la mía y salía 40 contra 40, hueco 0.
        """
        sim = simular(
            "EXP-1",
            [_formula(formula_type="inversa_precio", max_points=40)],
            bajas=[0.10],
            baja_referencia=0.20,
        )
        assert sim.escenarios[0].puntos == 35.56
        assert sim.hueco_vs_referencia == -4.44

    def test_el_rival_cuenta_tambien_en_la_proporcional_a_la_baja(self) -> None:
        """45 × 0,10 / 0,20 = 22,5 contra 45 del rival: hueco −22,5."""
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=45)],
            bajas=[0.10],
            baja_referencia=0.20,
        )
        assert sim.hueco_vs_referencia == -22.5

    def test_sin_referencia_no_hay_hueco(self) -> None:
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=45)],
            bajas=[0.10],
        )
        assert sim.hueco_vs_referencia is None


class TestAbstencion:
    def test_sin_formula_extraida(self) -> None:
        sim = simular("EXP-1", [], bajas=[0.10])
        assert sim.sin_calculo == "sin_formula"
        assert sim.escenarios == []
        assert sim.puntos_precio is None

    def test_formula_que_no_se_sabe_calcular(self) -> None:
        """`otra` es la salida honesta del extractor; no se aproxima."""
        sim = simular("EXP-1", [_formula(formula_type="otra", max_points=45)], bajas=[0.10])
        assert sim.sin_calculo == "formula_no_calculable"
        assert sim.escenarios == []

    def test_sin_puntos_de_precio_ni_peso(self) -> None:
        sim = simular("EXP-1", [_formula(formula_type="proporcional_inversa")], bajas=[0.10])
        assert sim.sin_calculo == "sin_puntos_de_precio"

    def test_el_peso_del_precio_sirve_de_respaldo_y_se_declara(self) -> None:
        """Un 45 leído del pliego y un 45 inferido del peso no valen lo mismo."""
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa")],
            bajas=[0.10],
            baja_mayor_esperada=0.10,
            peso_precio_pct=45,
        )
        assert sim.sin_calculo is None
        assert sim.puntos_precio == 45.0
        assert sim.puntos_precio_origen == "peso_precio"

    def test_el_pliego_manda_sobre_el_peso(self) -> None:
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=60)],
            bajas=[0.10],
            peso_precio_pct=45,
        )
        assert sim.puntos_precio == 60.0
        assert sim.puntos_precio_origen == "pliego"

    @pytest.mark.parametrize("baja", [-0.1, 1.5])
    def test_bajas_fuera_de_rango_se_descartan(self, baja: float) -> None:
        sim = simular(
            "EXP-1",
            [_formula(formula_type="proporcional_inversa", max_points=45)],
            bajas=[baja, 0.10],
            baja_mayor_esperada=0.10,
        )
        assert [e.baja for e in sim.escenarios] == [0.10]


class TestContrato:
    def test_la_formula_no_viaja_sin_cita(self) -> None:
        """Ninguna familia de la ficha se publica sin evidencia (ADR-014)."""
        formula = _formula(formula_type="proporcional_inversa", max_points=45)
        assert formula.evidence
        assert formula.evidence[0].page_number == 3

    def test_una_clave_que_no_es_un_umbral_no_tira_la_simulacion(self) -> None:
        """`params` admite claves libres: «umbral» no es un tramo y antes era un 500."""
        sim = simular(
            "EXP-1",
            [
                _formula(
                    formula_type="lineal_por_tramos",
                    max_points=30,
                    params={"umbral": 0.25, "0.1": 30},
                )
            ],
            bajas=[0.15],
        )
        assert sim.sin_calculo is None

    def test_por_tramos_sin_ningun_tramo_legible_se_declara_no_calculable(self) -> None:
        sim = simular(
            "EXP-1",
            [_formula(formula_type="lineal_por_tramos", max_points=30, params={"umbral": 0.25})],
            bajas=[0.15],
        )
        assert sim.sin_calculo == "formula_no_calculable"

    def test_el_tipo_se_publica_para_la_telemetria(self) -> None:
        """`simulador_usado.formula_tipo` mide qué fórmulas cubre el extractor."""
        sim = simular(
            "EXP-1",
            [_formula(formula_type="lineal_por_tramos", max_points=30, params={"0.1": 30})],
            bajas=[0.15],
        )
        assert sim.formula_tipo == "lineal_por_tramos"

    def test_sin_calculo_la_respuesta_no_trae_ningun_dato_inventado(self) -> None:
        """Nada de umbral, temeridad sobre la media ni puntos: solo el motivo."""
        sim = simular("EXP-1", [], bajas=[0.10], baja_referencia=0.15, baja_media=0.12)

        assert sim.model_dump() == {
            "licitacion_id": "EXP-1",
            "formula_tipo": None,
            "puntos_precio": None,
            "puntos_precio_origen": "desconocido",
            "peso_de_ted": False,
            "escenarios": [],
            "hueco_vs_referencia": None,
            "baja_referencia": None,
            "umbral_temeridad": None,
            "temeridad_sobre_media": False,
            "baja_media": None,
            "corte_tecnico_puntos": None,
            "corte_tecnico_pct": None,
            "lote_numero": None,
            "sin_calculo": "sin_formula",
        }

    def test_cada_motivo_de_abstencion_esta_en_la_lista_publicada(self) -> None:
        """La UI escribe un texto por motivo: la lista tiene que ser la de los que salen."""
        from services.simulador_precio import MOTIVOS_SIN_CALCULO

        motivos = {
            simular("EXP-1", [], bajas=[0.1]).sin_calculo,
            simular("EXP-1", [_formula(formula_type="otra")], bajas=[0.1]).sin_calculo,
            simular(
                "EXP-1", [_formula(formula_type="proporcional_inversa")], bajas=[0.1]
            ).sin_calculo,
        }
        assert motivos == set(MOTIVOS_SIN_CALCULO)


def test_el_hueco_va_en_centesimas_como_los_puntos() -> None:
    """40 × 0,30 / 0,30 = 40 frente a 40 × 0,10 / 0,30 = 13,333…: 26,67."""
    sim = simular(
        "EXP-1",
        [_formula(formula_type="proporcional_inversa", max_points=40)],
        bajas=[0.30],
        baja_referencia=0.10,
    )
    assert sim.hueco_vs_referencia == 26.67


# ── simular_precio_de: de dónde sale cada dato ──────────────────────────────

_Preparar = Callable[[list[PriceFormulaFact] | None, object], None]


@pytest.fixture
def ficha_y_licitacion(monkeypatch: pytest.MonkeyPatch) -> _Preparar:
    """Sustituye la ficha del pliego y la fila de la licitación."""
    from types import SimpleNamespace

    import services.rag.fact_sheet as fact_sheet
    from db.repositories.licitaciones import LicitacionRepository

    def preparar(formulas: list[PriceFormulaFact] | None, fila: object) -> None:
        ficha = (
            None
            if formulas is None
            else SimpleNamespace(facts=SimpleNamespace(price_formula=formulas))
        )
        monkeypatch.setattr(fact_sheet, "get_fact_sheet", lambda _lic: ficha)

        def get_by_id(_self: object, _lic: str) -> object:
            if isinstance(fila, Exception):
                raise fila
            return fila

        monkeypatch.setattr(LicitacionRepository, "get_by_id", get_by_id)

    return preparar


def test_sin_ficha_del_pliego_es_sin_formula(ficha_y_licitacion: _Preparar) -> None:
    from services.simulador_precio import simular_precio_de

    ficha_y_licitacion(None, {"peso_precio_pct": 40})

    assert simular_precio_de("EXP-1").sin_calculo == "sin_formula"


def test_sin_bajas_pedidas_simula_del_5_al_25_por_ciento(ficha_y_licitacion: _Preparar) -> None:
    from services.simulador_precio import simular_precio_de

    ficha_y_licitacion([_formula(formula_type="proporcional_inversa", max_points=40)], None)

    sim = simular_precio_de("EXP-1")

    assert [e.baja for e in sim.escenarios] == [0.05, 0.10, 0.15, 0.20, 0.25]
    assert sim.puntos_precio_origen == "pliego"


@pytest.mark.parametrize(
    ("fila", "puntos", "origen"),
    [
        ({"peso_precio_pct": 45.0}, 45.0, "peso_precio"),
        ({"peso_precio_pct": None}, None, "desconocido"),
        (None, None, "desconocido"),
        (RuntimeError("bd caída"), None, "desconocido"),
    ],
)
def test_sin_puntos_en_el_pliego_usa_el_peso_del_precio_de_la_licitacion(
    ficha_y_licitacion: _Preparar, fila: object, puntos: float | None, origen: str
) -> None:
    """Y si la licitación no lo tiene, o no se puede leer, no se calcula."""
    from services.simulador_precio import simular_precio_de

    ficha_y_licitacion([_formula(formula_type="proporcional_inversa")], fila)

    sim = simular_precio_de("EXP-1", bajas=[0.10])

    assert (sim.puntos_precio, sim.puntos_precio_origen) == (puntos, origen)


def test_comite_con_peso_ted_y_baja_rival(
    ficha_y_licitacion: _Preparar, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decimal import Decimal

    from db.repositories.licitaciones import LicitacionRepository
    from services.simulador_precio import SupuestoComite, escenario_comite

    ficha_y_licitacion([_formula(formula_type="proporcional_inversa")], {"id_externo": "EXP"})
    monkeypatch.setattr(LicitacionRepository, "peso_precio_ted", lambda self, lic: 40)
    supuesto = SupuestoComite(baja_pct=10, rival_pct=20, tecnica_rival=31)
    caso = escenario_comite("EXP", supuesto, 100_000, Decimal("93000"))
    assert caso.puntos.peso_de_ted
    assert caso.tecnica_para_empatar == 51
    assert (caso.precio_eur, caso.margen_eur) == (90000, -3000)
    sin_base = escenario_comite("EXP", supuesto, None, Decimal("93000"))
    assert sin_base.precio_eur is sin_base.margen_eur is None


def test_simulador_elige_formula_por_lote_y_respeta_corte_tecnico(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """En expedientes multi-lote, el simulador selecciona la fórmula del lote y
    el escenario de comité respeta el umbral técnico eliminatorio (art. 146.3)."""
    from decimal import Decimal
    from types import SimpleNamespace

    import services.rag.fact_sheet as fact_sheet
    from db.repositories.licitaciones import LicitacionRepository
    from services.simulador_precio import SupuestoComite, escenario_comite, simular_precio_de
    from shared.tender_facts import EvidenceRef, WeightedCriterion

    cita = EvidenceRef(documento_id=1, page_number=4, quote="Mínimo 25 puntos técnicos")
    ficha = SimpleNamespace(
        facts=SimpleNamespace(
            price_formula=[
                _formula(formula_type="proporcional_inversa", max_points=40, lot_number="1"),
                _formula(formula_type="inversa_precio", max_points=60, lot_number="2"),
            ],
            award_criteria=[
                WeightedCriterion(
                    name="Memoria técnica",
                    description="Mínimo 50% en juicio de valor",
                    weight_pct=50,
                    criterion_type="judgement",
                    minimum_threshold_pct=50,
                    confidence=0.9,
                    evidence=[cita],
                )
            ],
        )
    )
    monkeypatch.setattr(fact_sheet, "get_fact_sheet", lambda _lic: ficha)
    monkeypatch.setattr(LicitacionRepository, "get_by_id", lambda _self, _lic: None)

    sim_l2 = simular_precio_de(
        "EXP-ML", bajas=[0.10], lote_numero="Lote 2", exigir_formula_unica=True
    )
    assert sim_l2.sin_calculo is None
    assert sim_l2.formula_tipo == "inversa_precio"
    assert sim_l2.puntos_precio == 60.0
    assert sim_l2.corte_tecnico_puntos == 25.0
    assert sim_l2.corte_tecnico_pct == 50.0

    # Empatar con el rival solo exigiría 10 puntos técnicos, pero el corte del
    # art. 146.3 LCSP exige al menos 25 puntos para abrir el sobre económico.
    caso = escenario_comite(
        "EXP-ML",
        SupuestoComite(baja_pct=20, rival_pct=20, tecnica_rival=10),
        100_000,
        Decimal("70000"),
        lote_numero="2",
    )
    assert caso.tecnica_para_empatar == 25.0
