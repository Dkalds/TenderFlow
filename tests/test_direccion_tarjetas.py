"""F4.2 — las tarjetas del cuadro de mando de dirección.

La regla de todo el cuadro: **por debajo del mínimo no hay número**, hay
`valor=None` con una `nota` que dice «sin base» y por qué. Un ciclo de 3 días
sobre un único cierre se toma por cierto; el hueco se pregunta.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

import services.pursuits_metricas as metricas_mod
from services.direccion import (
    MINIMO_CICLO,
    MINIMO_POR_CORTE,
    CorteDireccion,
    CuadroDireccion,
    TarjetaMetrica,
    Ventana,
    cambios_de_evento,
    construir_cuadro,
    desplazamiento_concluyente,
    diferencia_concluyente,
    intervalo_wilson,
    ventana_anterior,
)
from services.direccion_cumbre import GastoPreventa
from services.direccion_prevision import MINIMO_PROBABILIDAD, objetivo_anual
from services.pursuits_metricas import MINIMO_PERDIDAS_POR_MOTIVO, RADAR_QUALITY_MINIMO
from shared.dto import OrganizationSettings


def _dia(anio: int, mes: int = 1, dia: int = 1) -> datetime:
    return datetime(anio, mes, dia, tzinfo=UTC)


#: «Ahora» fijo: la ventana anterior y los días de las listas dependen de él.
AHORA = datetime(2026, 10, 9, 12, tzinfo=UTC)
ESTE_ANIO = Ventana(_dia(2026))
ULTIMOS_12_MESES = Ventana(_dia(2025, 10, 9))


@pytest.fixture(autouse=True)
def _sin_lead_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin histórico por órgano la previsión cae a la fecha límite; el valor no depende de él."""
    monkeypatch.setattr(metricas_mod, "_lead_time_por_organo", lambda _organos: {})


def _cuadro(
    filas: list[dict[str, Any]],
    ajustes: OrganizationSettings | None = None,
    *,
    ventana: Ventana | None = None,
) -> CuadroDireccion:
    return construir_cuadro(
        7, filas, ajustes or OrganizationSettings(), ventana=ventana, ahora=AHORA
    )


def _tarjeta(cuadro: CuadroDireccion, clave: str) -> TarjetaMetrica:
    return next(t for t in cuadro.tarjetas if t.clave == clave)


def _corte(filas: list[dict[str, Any]], clave: str) -> CorteDireccion:
    return next(c for c in _cuadro(filas).cortes if c.clave == clave)


_IDS = iter(range(1, 10_000))


def _cierre(
    outcome: str,
    *,
    dias: int = 30,
    motivo: str | None = None,
    banda: str | None = None,
    inicio: datetime = datetime(2026, 1, 1, 9, tzinfo=UTC),
    importe: float | None = None,
    adjudicado: float | None = None,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "pursuit_id": next(_IDS),
        "licitacion_id": "EXP",
        "titulo": "Soporte",
        "status": outcome,
        "outcome": outcome,
        "identified_at": inicio.isoformat(),
        "closed_at": (inicio + timedelta(days=dias, hours=1)).isoformat(),
        "outcome_reason_code": motivo,
        "banda_al_abrir": banda,
        "tender_importe": importe,
        "awarded_amount_eur": adjudicado,
        **extra,
    }


def _cierres(n: int, outcome: str, **campos: Any) -> list[dict[str, Any]]:
    return [_cierre(outcome, **campos) for _ in range(n)]


def test_preventa_sin_imputar_ceros_y_saldo_solo_al_cerrar_la_cohorte() -> None:
    filas = [
        _cierre("won", adjudicado=1500, decision_at="2026-01-01T11:30:00Z"),
        *_cierres(MINIMO_CICLO, "lost", decision_at="2026-01-01T13:00:00Z"),
    ]
    registros = {
        f["pursuit_id"]: {
            "pursuit_id": f["pursuit_id"],
            "horas": None,
            "coste_eur": Decimal("10"),
            "coste_real_eur": Decimal("1000") if f["outcome"] == "won" else None,
        }
        for f in filas
    }
    cuadro = construir_cuadro(7, filas, OrganizationSettings(), esfuerzos=registros)
    assert {c.saldo_eur for c in cuadro.retrospectiva} == {490, -10}
    datos = cuadro.preventa
    assert datos.horas_hasta_decision == 4
    assert datos.horas is None and datos.con_horas == 0
    assert datos.saldo_eur == 500 - len(filas) * 10
    registros.pop(filas[-1]["pursuit_id"])
    parcial = construir_cuadro(7, filas, OrganizationSettings(), esfuerzos=registros).preventa
    assert parcial.coste_eur == (len(filas) - 1) * 10 and parcial.saldo_eur is None


def test_recomendaciones_por_retiradas_y_descartes_exigen_base() -> None:
    filas = _cierres(MINIMO_PERDIDAS_POR_MOTIVO, "cancelled", motivo="plazo")
    assert not _cuadro(filas[:-1]).recomendaciones
    cuadro = construir_cuadro(
        7, filas, OrganizationSettings(), descartes={"Caliente": 7, "Tibia": 3}
    )
    assert "antelación" in cuadro.recomendaciones[0]
    assert "7" in cuadro.recomendaciones[1]


def _abierta(status: str, importe: float | None) -> dict[str, Any]:
    return {
        "status": status,
        "outcome": "pending",
        "identified_at": "2026-08-01T09:00:00+00:00",
        "tender_importe": importe,
        "tender_deadline": "2026-10-15",
        "tender_organo": "Ayuntamiento",
    }


def test_sin_datos_las_cuatro_tarjetas_salen_en_orden_y_sin_base() -> None:
    """Lo ganado, el éxito, lo que viene y el tiempo. Un cuadro vacío no enseña ceros."""
    cuadro = _cuadro([])
    assert [t.clave for t in cuadro.tarjetas] == [
        "importe_adjudicado",
        "tasa_exito",
        "valor_ponderado",
        "ciclo_dias",
    ]
    for tarjeta in cuadro.tarjetas:
        assert tarjeta.universo
        assert tarjeta.unidad in ("eur", "dias", "pct")
        assert tarjeta.valor is None
        assert tarjeta.nota is not None and tarjeta.nota.startswith("Sin base")


class TestValorPonderado:
    def test_pondera_con_las_probabilidades_de_la_organizacion(self) -> None:
        ajustes = OrganizationSettings(probabilidades_etapa={"preparing": 50})
        filas = [_abierta("preparing", 100_000), _abierta("preparing", None)]
        cuadro = _cuadro(filas, ajustes, ventana=ESTE_ANIO)
        tarjeta = _tarjeta(cuadro, "valor_ponderado")
        assert (tarjeta.valor, tarjeta.unidad) == (50_000, "eur")
        # La que no tiene importe no cuenta como cero, y se declara.
        assert tarjeta.n == 1
        assert tarjeta.nota == "No se cuentan: 1 abierta sin importe comparable."
        assert cuadro.probabilidades_etapa_usadas == {"preparing": 50}
        assert cuadro.prevision_trimestral  # la previsión viaja con la cifra
        # El pipeline es una foto: no se compara con el periodo anterior.
        assert tarjeta.depende_del_periodo is False
        assert tarjeta.n_anterior is None and tarjeta.delta is None

    @pytest.mark.parametrize(
        "filas",
        [[_abierta("preparing", None)], _cierres(3, "won")],
        ids=["abierta-sin-importe", "cerradas"],
    )
    def test_sin_pipeline_con_importe_es_sin_base_no_cero(self, filas: Any) -> None:
        tarjeta = _tarjeta(_cuadro(filas), "valor_ponderado")
        assert (tarjeta.valor, tarjeta.n) == (None, 0)
        assert tarjeta.nota is not None and tarjeta.nota.startswith("Sin base")


@pytest.mark.parametrize(
    ("filas", "valor", "n"),
    [
        pytest.param(
            _cierres(MINIMO_CICLO - 1, "won", dias=10), None, MINIMO_CICLO - 1, id="bajo-el-minimo"
        ),
        pytest.param(
            [_cierre("won", dias=d) for d in (10, 20, 30)]
            + [_cierre("lost", dias=d) for d in (40, 300)],
            30,
            5,
            id="mediana-de-ganadas-y-perdidas",
        ),
        pytest.param(
            _cierres(MINIMO_CICLO, "won", dias=10) + _cierres(10, "cancelled", dias=200),
            10,
            MINIMO_CICLO,
            id="las-retiradas-no-cuentan",
        ),
        pytest.param(_cierres(10, "won", closed_at=None), None, 0, id="sin-fecha-de-cierre"),
    ],
)
def test_ciclo(filas: Any, valor: float | None, n: int) -> None:
    tarjeta = _tarjeta(_cuadro(filas), "ciclo_dias")
    assert (tarjeta.valor, tarjeta.n) == (valor, n)
    assert (tarjeta.unidad, tarjeta.n_minimo) == ("dias", MINIMO_CICLO)


class TestPerdidas:
    def test_por_debajo_del_minimo_no_hay_reparto(self) -> None:
        cuadro = _cuadro(_cierres(MINIMO_PERDIDAS_POR_MOTIVO - 1, "lost", motivo="precio"))
        assert cuadro.perdidas_por_motivo == []
        assert cuadro.perdidas_n_minimo == MINIMO_PERDIDAS_POR_MOTIVO
        assert cuadro.perdidas == MINIMO_PERDIDAS_POR_MOTIVO - 1

    def test_reparto_y_cuantas_no_tienen_motivo(self) -> None:
        sin_motivo = [_cierre("lost", dias=40 + i) for i in range(2)]
        cuadro = _cuadro(_cierres(3, "lost", motivo="precio") + sin_motivo)
        assert [(p.motivo, p.n) for p in cuadro.perdidas_por_motivo] == [
            ("precio", 3),
            ("sin_codificar", 2),
        ]
        assert (cuadro.perdidas, cuadro.perdidas_sin_motivo) == (5, 2)
        # Las sin motivo se listan para codificarlas, la más reciente primero.
        assert [p.pursuit_id for p in cuadro.perdidas_sin_motivo_muestra] == [
            f["pursuit_id"] for f in reversed(sin_motivo)
        ]


@pytest.mark.parametrize(
    ("rol", "entero"), [("viewer", False), ("member", False), ("owner", True), ("admin", True)]
)
def test_el_feed_es_para_todos_y_el_rol_decide_los_eventos_de_administracion(
    monkeypatch: pytest.MonkeyPatch, rol: str, entero: bool
) -> None:
    import db.repositories.cuentas as cuentas_mod
    import services.direccion as direccion_mod

    llamada: dict[str, Any] = {}

    @contextmanager
    def _alcance(_user_id: int, _organization_id: int | None) -> Iterator[tuple[int, str]]:
        yield 7, rol

    def _feed(_self: Any, organization_id: int, **kwargs: Any) -> list[dict[str, Any]]:
        llamada.update(kwargs, organization_id=organization_id)
        return [
            {
                "id": 3,
                "pursuit_id": 1,
                "licitacion_id": "EXP-1",
                "titulo": "Soporte SAP",
                "event_type": "pursuit.created",
                "actor": "Ana",
                "created_at": "2026-09-01T10:00:00+00:00",
            }
        ]

    monkeypatch.setattr(direccion_mod, "alcance_resuelto", _alcance)
    monkeypatch.setattr(cuentas_mod.ActividadRepository, "feed", _feed)

    feed = direccion_mod.actividad_de_organizacion(5, organization_id=7)
    assert [i.evento for i in feed.items] == ["pursuit.created"]
    assert llamada["incluir_admin"] is entero
    assert llamada["organization_id"] == 7
    assert feed.filtrado_por_rol is not entero


class TestRadar:
    def test_sin_banda_sellada_no_hay_medida(self) -> None:
        cuadro = _cuadro(_cierres(20, "won"))
        assert cuadro.radar_quality is None
        assert cuadro.radar_ordena_bien is None

    @pytest.mark.parametrize(
        ("caliente", "tibia", "ordena", "suficientes"),
        [
            pytest.param((12, 8), (4, 16), True, 2, id="baja"),
            pytest.param((4, 16), (12, 8), False, 2, id="invertida"),
            # Con diez cierres por banda, 6 frente a 2 todavía cabe en el azar. La
            # pantalla lo distingue de «faltan bandas» por cuántas son suficientes.
            pytest.param((6, 4), (2, 8), None, 2, id="puede-ser-azar"),
            pytest.param((5, 5), (6, 4), None, 2, id="casi-igual"),
            pytest.param(
                (RADAR_QUALITY_MINIMO, 0), (0, RADAR_QUALITY_MINIMO - 1), None, 1, id="una-banda"
            ),
        ],
    )
    def test_solo_da_veredicto_si_la_escalera_se_sostiene(
        self,
        caliente: tuple[int, int],
        tibia: tuple[int, int],
        ordena: bool | None,
        suficientes: int,
    ) -> None:
        cuadro = _cuadro(
            [
                fila
                for banda, (ganadas, perdidas) in (("Caliente", caliente), ("Tibia", tibia))
                for fila in _cierres(ganadas, "won", banda=banda)
                + _cierres(perdidas, "lost", banda=banda)
            ]
        )
        assert cuadro.radar_ordena_bien is ordena
        assert cuadro.radar_quality is not None
        assert sum(b.suficiente for b in cuadro.radar_quality.bandas) == suficientes

    def test_una_desierta_no_es_un_fallo_del_radar(self) -> None:
        filas = _cierres(10, "won", banda="Caliente")
        filas += _cierres(10, "lost", banda="Caliente", motivo="desierto_o_anulado")
        calidad = _cuadro(filas).radar_quality
        assert calidad is not None
        assert (calidad.bandas[0].precision, calidad.bandas[0].resueltas) == (1.0, 10)
        assert calidad.bandas[0].cerradas == 20


class TestVentana:
    """La ventana de Dirección es de **cierres**: un resultado es del periodo en que se cerró."""

    def test_cuenta_por_fecha_de_cierre_no_de_alta(self) -> None:
        filas = [
            _cierre("won", inicio=_dia(2024, 9), dias=760),  # se cerró dentro
            _cierre("won", inicio=_dia(2025), dias=10),  # se cerró antes
            _cierre("won", closed_at=None),  # solo cuenta en el histórico
        ]
        cuadro = _cuadro(filas, ventana=ULTIMOS_12_MESES)
        assert (cuadro.cierres, cuadro.cierres_historico) == (1, 3)
        assert _cuadro(filas[2:]).cierres == 1

    @pytest.mark.parametrize(
        ("ventana", "anterior"),
        [
            # «Este año» se compara con enero-octubre del pasado, no con el año entero.
            pytest.param(ESTE_ANIO, Ventana(_dia(2025), AHORA.replace(year=2025)), id="este-anio"),
            pytest.param(
                Ventana(_dia(2023, 10, 9), AHORA),
                Ventana(_dia(2023, 10, 9) - (AHORA - _dia(2023, 10, 9)), _dia(2023, 10, 9)),
                id="mas-de-un-anio-contra-la-contigua",
            ),
            pytest.param(
                Ventana(_dia(2028, 2, 29), _dia(2028, 6)),
                Ventana(_dia(2027, 2, 28), _dia(2027, 6)),
                id="29-de-febrero",
            ),
            pytest.param(Ventana(), None, id="historico"),
            pytest.param(Ventana(_dia(1)), None, id="anio-1"),
        ],
    )
    def test_ventana_anterior(self, ventana: Ventana, anterior: Ventana | None) -> None:
        assert ventana_anterior(ventana, AHORA) == anterior

    def test_el_historico_no_se_compara(self) -> None:
        cuadro = _cuadro(_cierres(6, "won"))
        assert cuadro.anterior_desde is None
        assert all(t.n_anterior is None and t.delta is None for t in cuadro.tarjetas)


class TestComparacion:
    def test_cada_tarjeta_trae_el_anterior_la_diferencia_y_si_se_sostiene(self) -> None:
        # Este año: 4 de 5 ganadas. El mismo periodo del año pasado: 1 de 5.
        este, pasado = _dia(2026, 3), _dia(2025, 3)
        filas = _cierres(4, "won", inicio=este, dias=20, adjudicado=100_000)
        filas += _cierres(1, "lost", inicio=este, dias=40)
        filas += _cierres(1, "won", inicio=pasado, dias=30, adjudicado=50_000)
        filas += _cierres(4, "lost", inicio=pasado, dias=60)
        cuadro = _cuadro(filas, ventana=ESTE_ANIO)
        assert cuadro.anterior_desde == _dia(2025)

        tasa = _tarjeta(cuadro, "tasa_exito")
        assert (tasa.valor, tasa.anterior, tasa.delta) == pytest.approx((0.8, 0.2, 0.6))
        assert tasa.n_anterior == 5
        # Sesenta puntos que con cinco cierres aún pueden ser azar.
        assert tasa.delta_concluyente is False

        importe = _tarjeta(cuadro, "importe_adjudicado")
        assert (importe.valor, importe.anterior, importe.delta) == (400_000, 50_000, 350_000)
        # Un importe es una suma, no una muestra.
        assert importe.delta_concluyente is None

        ciclo = _tarjeta(cuadro, "ciclo_dias")
        assert ciclo.mejor_si == "baja"
        assert ciclo.delta is not None and ciclo.delta < 0
        assert ciclo.delta_concluyente is True

    def test_sin_base_en_el_anterior_no_hay_diferencia(self) -> None:
        filas = _cierres(5, "won", inicio=_dia(2026, 3))
        filas += _cierres(1, "lost", inicio=_dia(2025, 3))
        tasa = _tarjeta(_cuadro(filas, ventana=ESTE_ANIO), "tasa_exito")
        assert (tasa.valor, tasa.anterior, tasa.n_anterior, tasa.delta) == (1.0, None, 1, None)


def test_ganada_sin_importe_no_cuenta_como_cero() -> None:
    filas = [_cierre("won", adjudicado=100_000), _cierre("won")]
    importe = _tarjeta(_cuadro(filas), "importe_adjudicado")
    assert (importe.valor, importe.n) == (100_000, 1)
    assert importe.nota is not None and "sin importe" in importe.nota


def test_la_tasa_no_se_publica_bajo_el_minimo_ni_cuenta_las_retiradas() -> None:
    tasa = _tarjeta(_cuadro(_cierres(MINIMO_POR_CORTE - 1, "won")), "tasa_exito")
    assert tasa.valor is None
    assert tasa.nota is not None and tasa.nota.startswith("Sin base")

    con_retiradas = _cierres(5, "won") + _cierres(5, "cancelled")
    assert _tarjeta(_cuadro(con_retiradas), "tasa_exito").valor == 1.0


def test_intervalo_de_wilson() -> None:
    """Con cinco cierres, un 60 % cabe entre un 23 % y un 88 %; en el extremo no colapsa."""
    assert intervalo_wilson(3, 5) == pytest.approx((0.231, 0.882), abs=1e-3)
    bajo, alto = intervalo_wilson(5, 5)
    assert alto == 1.0
    assert 0 < bajo < 1


class TestCortes:
    def test_cuatro_cortes_en_orden(self) -> None:
        assert [c.clave for c in _cuadro([]).cortes] == [
            "tecnologia",
            "tramo_importe",
            "procedimiento",
            "organo",
        ]

    def test_los_campos_anteriores_siguen_en_la_respuesta(self) -> None:
        """Quitar `win_rate_por_*` rompería el contrato: siguen, ya en la ventana."""
        de = {"tender_tecnologia": "SAP", "tender_organo": "Madrid"}
        filas = _cierres(5, "won", **de) + _cierres(1, "lost", inicio=_dia(2020), **de)
        cuadro = _cuadro(filas, ventana=ULTIMOS_12_MESES)
        assert [(c.clave, c.n, c.valor) for c in cuadro.win_rate_por_tecnologia] == [
            ("SAP", 5, 1.0)
        ]
        assert [(c.clave, c.n) for c in cuadro.win_rate_por_organo] == [("Madrid", 5)]

    def test_las_filas_sin_base_van_aparte_con_sus_cierres(self) -> None:
        filas = _cierres(5, "won", tender_organo="Madrid")
        filas += [_cierre("lost", tender_organo=f"Órgano {i}") for i in range(3)]
        organo = _corte(filas, "organo")
        assert [c.clave for c in organo.filas] == ["Madrid"]
        assert len(organo.filas_sin_base) == 3
        assert organo.cierres_sin_base == 3
        assert all(c.valor is None and c.intervalo_bajo is None for c in organo.filas_sin_base)

    def test_posicion_solo_cuando_el_intervalo_queda_a_un_lado(self) -> None:
        # Media de la organización: 50 %. CRM tiene base, pero no se distingue de ella.
        filas = _cierres(10, "won", tender_tecnologia="SAP")
        filas += _cierres(10, "lost", tender_tecnologia="ORACLE")
        filas += _cierres(3, "won", tender_tecnologia="CRM")
        filas += _cierres(3, "lost", tender_tecnologia="CRM")
        tecnologia = _corte(filas, "tecnologia")
        assert {c.clave: c.posicion for c in tecnologia.filas} == {
            "SAP": "por_encima",
            "ORACLE": "por_debajo",
            "CRM": "en_linea",
        }
        assert tecnologia.media == pytest.approx(0.5)

    def test_sin_media_publicada_no_hay_posicion(self) -> None:
        filas = _cierres(5, "won", tender_tecnologia="SAP")
        assert _corte(filas, "tecnologia").media == 1.0  # cinco cierres: ya se publica
        sin_media = _corte(filas[:4], "tecnologia")
        assert sin_media.media is None
        assert all(c.posicion is None for c in sin_media.filas + sin_media.filas_sin_base)

    def test_tramos_de_importe_en_su_orden_y_con_etiqueta(self) -> None:
        filas = _cierres(5, "won", importe=2_000_000)
        filas += _cierres(5, "lost", importe=50_000)
        filas += _cierres(5, "lost", importe=None)
        tramo = _corte(filas, "tramo_importe")
        assert [c.clave for c in tramo.filas] == ["hasta_100k", "desde_1m", "sin_importe"]
        assert tramo.filas[0].etiqueta == "Menos de 100.000 €"

    def test_el_procedimiento_se_agrupa_por_su_etiqueta(self) -> None:
        """La fuente publica ``01`` y ``1`` para el mismo procedimiento."""
        filas = _cierres(3, "won", tender_procedimiento="1")
        filas += _cierres(2, "lost", tender_procedimiento="01")
        assert [c.n for c in _corte(filas, "procedimiento").filas] == [5]

    def test_un_contrato_de_dos_tecnologias_cuenta_en_las_dos(self) -> None:
        """«SAP», «SAP,DESARROLLO» y «DESARROLLO,SAP» eran tres filas sin base."""
        filas = _cierres(2, "won", tender_tecnologia="SAP")
        filas += _cierres(2, "lost", tender_tecnologia="SAP,DESARROLLO")
        filas += _cierres(1, "won", tender_tecnologia="DESARROLLO, SAP")
        tecnologia = _corte(filas, "tecnologia")
        assert [(c.clave, c.n, c.valor) for c in tecnologia.filas] == [("SAP", 5, 0.6)]
        assert [(c.clave, c.n) for c in tecnologia.filas_sin_base] == [("DESARROLLO", 3)]
        assert tecnologia.filas_solapadas is True

    def test_los_cierres_sin_base_no_se_cuentan_dos_veces(self) -> None:
        tecnologia = _corte(_cierres(4, "won", tender_tecnologia="SAP,DESARROLLO"), "tecnologia")
        assert len(tecnologia.filas_sin_base) == 2
        assert tecnologia.cierres_sin_base == 4

    def test_el_mismo_organo_escrito_de_varias_formas_es_una_fila(self) -> None:
        maestro = {"tender_organo_id": 9, "tender_organo_canonico": "Ayuntamiento de Málaga"}
        filas = _cierres(1, "won", tender_organo="AYUNTAMIENTO DE MALAGA", **maestro)
        filas += _cierres(2, "won", tender_organo="Ayto. de Málaga", **maestro)
        # Sin resolver todavía, pero escrito como una que sí lo está.
        filas += _cierres(2, "lost", tender_organo="Ayuntamiento de Málaga")
        organo = _corte(filas, "organo")
        assert [(c.clave, c.n) for c in organo.filas] == [("Ayuntamiento de Málaga", 5)]
        assert organo.filas_solapadas is False

    def test_sin_maestro_se_agrupa_por_el_nombre_plegado(self) -> None:
        filas = _cierres(3, "won", tender_organo="Diputación de León")
        filas += _cierres(2, "won", tender_organo="DIPUTACION DE LEON")
        assert [(c.clave, c.n) for c in _corte(filas, "organo").filas] == [
            ("Diputación de León", 5)
        ]


class TestDesiertasYRetiradas:
    def test_una_desierta_no_baja_la_tasa_ni_entra_en_los_cortes(self) -> None:
        filas = _cierres(5, "won", tender_tecnologia="SAP")
        filas += _cierres(4, "lost", motivo="desierto_o_anulado", tender_tecnologia="SAP")
        cuadro = _cuadro(filas)
        assert _tarjeta(cuadro, "tasa_exito").valor == 1.0
        assert _tarjeta(cuadro, "ciclo_dias").n == 5
        assert (cuadro.cierres, cuadro.perdidas, cuadro.desiertas) == (5, 0, 4)
        assert _corte(filas, "tecnologia").filas[0].n == 5

    def test_las_retiradas_de_la_ventana_con_su_motivo(self) -> None:
        filas = _cierres(4, "cancelled", motivo="sin_capacidad")
        filas += _cierres(1, "cancelled", motivo="no_encaja")
        vieja = _cierre("cancelled", inicio=_dia(2020))
        cuadro = _cuadro([*filas, vieja], ventana=ULTIMOS_12_MESES)
        assert cuadro.retiradas == 5
        assert [(r.motivo, r.n) for r in cuadro.retiradas_por_motivo] == [
            ("sin_capacidad", 4),
            ("no_encaja", 1),
        ]
        assert _cuadro(filas[:2]).retiradas_por_motivo == []


@pytest.mark.parametrize(
    ("proporciones", "concluyente"),
    [
        ((4, 5, 1, 5), False),
        ((12, 20, 4, 20), True),
        ((4, 20, 12, 20), True),
        ((5, 5, 0, 0), False),
    ],
)
def test_diferencia_concluyente(proporciones: tuple[int, int, int, int], concluyente: bool) -> None:
    assert diferencia_concluyente(*proporciones) is concluyente


@pytest.mark.parametrize(
    ("ahora", "antes", "concluyente"),
    [
        ([20, 21, 22, 23, 40], [60, 61, 62, 63, 64], True),
        ([20, 30, 40, 50, 60], [25, 35, 45, 55, 65], False),
        ([30] * 5, [30] * 5, False),  # todas iguales: la varianza es cero
    ],
)
def test_desplazamiento_concluyente(ahora: list[int], antes: list[int], concluyente: bool) -> None:
    assert desplazamiento_concluyente(ahora, antes) is concluyente


class TestObjetivo:
    def test_ganado_en_el_anio_previsto_y_lo_que_falta(self) -> None:
        filas = [
            _cierre("won", adjudicado=100_000),
            _cierre("won"),  # sin importe: se declara, no cuenta como cero
            _cierre("won", adjudicado=900_000, inicio=_dia(2025)),
            _abierta("submitted", 100_000),
        ]
        ajustes = OrganizationSettings(objetivo_anual_eur=400_000)
        # El periodo de la pantalla no lo recorta: el objetivo es del año.
        objetivo = _cuadro(filas, ajustes, ventana=Ventana(_dia(2026, 9))).objetivo
        assert objetivo is not None
        assert (objetivo.anio, objetivo.ganado_eur, objetivo.ganadas_sin_importe) == (
            2026,
            100_000,
            1,
        )
        assert (objetivo.previsto_eur, objetivo.falta_eur, objetivo.pct) == (60_000, 300_000, 0.25)

    def test_lo_presentado_que_ya_debia_estar_adjudicado_cuenta_este_anio(self) -> None:
        """Sigue abierto: si se gana, como pronto se gana ahora."""
        objetivo = objetivo_anual(
            [],
            400_000,
            {"2025-Q4": 10_000.0, "2026-Q4": 20_000.0, "2027-Q1": 40_000.0},
            date(2026, 10, 9),
        )
        assert objetivo.previsto_eur == 30_000

    def test_el_anio_es_el_peninsular_y_sin_objetivo_no_hay_porcentaje(self) -> None:
        """El 31 de diciembre a las 23:30 UTC en la península ya es el año siguiente."""
        fila = _cierre("won", adjudicado=1_000, closed_at="2025-12-31T23:30:00+00:00")
        objetivo = _cuadro([fila]).objetivo
        assert objetivo is not None and objetivo.ganado_eur == 1_000
        assert (objetivo.objetivo_eur, objetivo.pct, objetivo.falta_eur) == (None, None, None)


class TestCumbre:
    """El año contrato a contrato, y las ofertas que todavía lo pueden cambiar."""

    def test_una_entrada_por_contrato_ganado_en_el_orden_en_que_se_cerro(self) -> None:
        filas = [
            _cierre("won", adjudicado=200_000, dias=90, tender_organo="Adif"),
            _cierre("won", adjudicado=100_000, tender_organo="Renfe", tender_tecnologia="SAP, ERP"),
            _cierre("won"),  # sin importe no tiene altura: la cuenta `ganadas_sin_importe`
            _cierre("lost", tender_organo="Aena"),
        ]
        # Como el objetivo, no depende del periodo que se mire.
        cumbre = _cuadro(filas, ventana=Ventana(_dia(2026, 9))).cumbre
        assert cumbre is not None and cumbre.hoy == AHORA.date()
        assert [(c.cliente, c.tecnologia, c.importe_eur, c.fecha) for c in cumbre.ganadas] == [
            ("Renfe", "SAP", 100_000, date(2026, 1, 31)),
            ("Adif", None, 200_000, date(2026, 4, 1)),
        ]

    def test_se_compara_con_el_mismo_dia_del_anio_pasado(self) -> None:
        filas = [
            _cierre("won", adjudicado=500_000),
            _cierre("won", adjudicado=300_000, closed_at="2025-10-09T08:00:00+00:00"),
            _cierre("won", adjudicado=900_000, closed_at="2025-10-10T08:00:00+00:00"),
        ]
        cumbre = _cuadro(filas).cumbre
        assert cumbre is not None
        assert (cumbre.ganado_hace_un_anio_eur, cumbre.delta_eur) == (300_000, 200_000)

    def test_sin_cierres_el_anio_pasado_no_hay_con_que_comparar(self) -> None:
        """Un año sin apuntar no es un año sin ganar."""
        cumbre = _cuadro([_cierre("won", adjudicado=500_000)]).cumbre
        assert cumbre is not None
        assert (cumbre.ganado_hace_un_anio_eur, cumbre.delta_eur) == (None, None)
        perdida = _cierre("lost", closed_at="2025-03-01T08:00:00+00:00")
        con_perdida = _cuadro([_cierre("won", adjudicado=500_000), perdida]).cumbre
        assert con_perdida is not None and con_perdida.ganado_hace_un_anio_eur == 0

    def test_con_una_ganada_sin_importe_no_se_dice_que_vas_por_delante(self) -> None:
        este = _cierre("won", adjudicado=500_000)
        anterior = _cierre("won", adjudicado=300_000, closed_at="2025-03-01T08:00:00+00:00")
        sin_apuntar = _cierre("won", closed_at="2025-04-01T08:00:00+00:00")
        cumbre = _cuadro([este, anterior, sin_apuntar]).cumbre
        assert cumbre is not None
        assert (cumbre.ganado_hace_un_anio_eur, cumbre.delta_eur) == (None, None)
        # Si falta la de este año, lo de hace uno consta y la diferencia no.
        cumbre = _cuadro([este, anterior, _cierre("won")]).cumbre
        assert cumbre is not None
        assert (cumbre.ganado_hace_un_anio_eur, cumbre.delta_eur) == (300_000, None)
        # La que se ganó más tarde el año pasado no entra en la comparación.
        despues = _cierre("won", closed_at="2025-12-01T08:00:00+00:00")
        cumbre = _cuadro([este, anterior, despues]).cumbre
        assert cumbre is not None and cumbre.delta_eur == 200_000

    def test_solo_se_ofrecen_las_presentadas_que_se_resuelven_este_anio(self) -> None:
        def presentada(pid: int, importe: float | None, plazo: str | None) -> dict[str, Any]:
            return {
                **_abierta("submitted", importe),
                "pursuit_id": pid,
                "licitacion_id": f"EXP-{pid}",
                "submitted_at": "2026-09-01T10:00:00+00:00",
                "tender_deadline": plazo,
            }

        filas = [
            presentada(1, 100_000, "2026-10-15"),
            presentada(2, 300_000, "2026-10-15"),
            presentada(3, 900_000, "2027-02-15"),
            presentada(4, None, "2026-10-15"),  # sin importe no suma altura
            presentada(5, 50_000, None),  # sin fecha no consta que sea del año que viene
            {**presentada(6, 700_000, "2026-10-15"), "status": "preparing"},
        ]
        cumbre = _cuadro(filas).cumbre
        assert cumbre is not None
        assert [(c.pursuit_id, c.importe_eur) for c in cumbre.presentadas] == [
            (2, 300_000),
            (1, 100_000),
            (5, 50_000),
        ]
        assert cumbre.presentadas[0].fecha == date(2026, 9, 1)
        assert (cumbre.presentadas_despues, cumbre.presentadas_sin_importe) == (1, 1)

    def test_como_acabaria_con_lo_supuesto_y_con_lo_observado(self) -> None:
        """Con el histórico, cada etapa medida usa su tasa y las demás se quedan igual."""
        filas = _cierres(3, "won", adjudicado=100_000) + _cierres(7, "lost")
        filas += [
            {**_abierta("submitted", 1_000_000), "pursuit_id": 9_001, "licitacion_id": "EXP-9"}
        ]
        cuadro = _cuadro(filas)
        cumbre = cuadro.cumbre
        assert cumbre is not None
        # 60 % supuesto para «presentada»; en los cierres se gana el 30 %.
        assert cumbre.fin_previsto_eur == 900_000
        assert cumbre.fin_historico_eur == 600_000
        pocas = _cuadro([_cierre("won", adjudicado=100_000)]).cumbre
        assert pocas is not None and pocas.fin_historico_eur is None

    @pytest.mark.parametrize(
        ("objetivo", "por_presentar"),
        [
            pytest.param(1_200_000, 2_000_000, id="faltan-600k-ganando-el-30"),
            # Lo previsto (al 60 %) deja el año en 900.000 €, pero ganando como siempre no.
            pytest.param(900_000, 1_000_000, id="lo-previsto-llega-y-el-historico-no"),
            pytest.param(600_000, None, id="ganando-como-siempre-ya-llega"),
            pytest.param(None, None, id="sin-objetivo"),
        ],
    )
    def test_cuanto_hay_que_presentar_para_llegar(
        self, objetivo: float | None, por_presentar: float | None
    ) -> None:
        """Ganando el 30 %, lo presentado (1 M €) deja el año en 600.000 €."""
        filas = _cierres(3, "won", adjudicado=100_000) + _cierres(7, "lost")
        filas.append(
            {**_abierta("submitted", 1_000_000), "pursuit_id": 9_001, "licitacion_id": "EXP-9"}
        )
        ajustes = OrganizationSettings(objetivo_anual_eur=objetivo)
        cumbre = _cuadro(filas, ajustes).cumbre
        assert cumbre is not None and cumbre.por_presentar_eur == por_presentar

    def test_sin_base_o_sin_ganar_nunca_no_se_dice_cuanto_presentar(self) -> None:
        ajustes = OrganizationSettings(objetivo_anual_eur=1_000_000)
        for filas in (_cierres(3, "won", adjudicado=10_000), _cierres(10, "lost")):
            cumbre = _cuadro(filas, ajustes).cumbre
            assert cumbre is not None and cumbre.por_presentar_eur is None

    def test_el_anio_pasado_entero_con_el_objetivo_que_tenia(self) -> None:
        def ganada(importe: float, cierre: str) -> dict[str, Any]:
            return _cierre("won", adjudicado=importe, closed_at=f"{cierre}T10:00:00+00:00")

        filas = [
            ganada(500_000, "2025-03-01"),
            ganada(300_000, "2025-12-30"),
            ganada(200_000, "2024-12-31"),
            ganada(900_000, "2026-02-01"),
            _abierta("submitted", None),
        ]
        cuadro = construir_cuadro(
            7,
            filas,  # type: ignore[arg-type]  # filas de mentira
            OrganizationSettings(objetivo_anual_eur=5_000_000),
            ahora=AHORA,
            objetivo_anio_pasado=700_000,
        )
        pasado = cuadro.anio_anterior
        assert pasado is not None
        objetivo, cumbre = pasado.objetivo, pasado.cumbre
        assert (objetivo.anio, objetivo.objetivo_eur, objetivo.ganado_eur) == (
            2025,
            700_000,
            800_000,
        )
        assert (cumbre.hoy, len(cumbre.ganadas)) == (date(2025, 12, 31), 2)
        # Contra 2024 entero, y sin nada por decidir aunque haya ofertas abiertas.
        assert (cumbre.delta_eur, cumbre.fin_previsto_eur) == (600_000, 800_000)
        assert (cumbre.presentadas, cumbre.presentadas_sin_importe) == ([], 0)

        assert _cuadro([ganada(900_000, "2026-02-01")]).anio_anterior is None


class TestGastoDePreventa:
    def test_reparte_el_coste_segun_como_acabo(self) -> None:
        ganada = _cierre("won", adjudicado=100_000)
        perdida, otra_perdida = _cierres(2, "lost")
        desierta = _cierre("lost", motivo="desierto_o_anulado")
        retirada = _cierre("cancelled")
        sin_apuntar = _cierre("lost")
        fuera = _cierre("won", inicio=_dia(2024), adjudicado=100_000)
        costes = [
            (ganada, 2_000),
            (perdida, 4_000),
            (otra_perdida, 1_000),
            (desierta, 700),
            (retirada, 300),
            (fuera, 9),
        ]
        esfuerzos = {
            f["pursuit_id"]: {
                "pursuit_id": f["pursuit_id"],
                "horas": None,
                "coste_eur": Decimal(coste),
                "coste_real_eur": Decimal(80_000) if f is ganada else None,
            }
            for f, coste in costes
        }

        def gasto_de(*filas: dict[str, Any]) -> GastoPreventa:
            gasto = construir_cuadro(
                7,
                filas,  # type: ignore[arg-type]  # filas de mentira
                OrganizationSettings(),
                ventana=ESTE_ANIO,
                ahora=AHORA,
                esfuerzos=esfuerzos,  # type: ignore[arg-type]  # ídem
            ).gasto_preventa
            assert gasto is not None
            return gasto

        gasto = gasto_de(ganada, perdida, otra_perdida, desierta, retirada, sin_apuntar, fuera)
        assert (gasto.ganadas_eur, gasto.perdidas_eur, gasto.sin_adjudicar_eur) == (
            2_000,
            5_000,
            1_000,
        )
        assert (gasto.total_eur, gasto.parte_sin_ganar, gasto.sin_coste) == (8_000, 0.75, 1)
        assert (gasto.margen_eur, gasto.con_margen) == (20_000, 1)
        # Con cuatro costes, lo gastado se dice y la parte no: una sola oferta la movería.
        cuatro = gasto_de(ganada, perdida, otra_perdida, desierta)
        assert (cuatro.total_eur, cuatro.parte_sin_ganar) == (7_700, None)

    def test_sin_coste_registrado_no_hay_reparto(self) -> None:
        gasto = _cuadro(_cierres(2, "lost")).gasto_preventa
        assert gasto is not None
        assert (gasto.total_eur, gasto.parte_sin_ganar, gasto.margen_eur) == (0, None, None)
        assert gasto.sin_coste == 2


def test_cada_corte_dice_cuantas_se_ganaron_tambien_sin_base() -> None:
    filas = _cierres(4, "won", tender_tecnologia="SAP") + _cierres(
        2, "lost", tender_tecnologia="SAP"
    )
    filas += _cierres(3, "lost", tender_tecnologia="ServiceNow")
    corte = _corte(filas, "tecnologia")
    assert [(f.clave, f.ganadas, f.n) for f in corte.filas] == [("SAP", 4, 6)]
    assert [(f.clave, f.ganadas, f.n) for f in corte.filas_sin_base] == [("ServiceNow", 0, 3)]


def test_las_ganadas_del_periodo_y_las_del_anterior() -> None:
    filas = _cierres(4, "won") + _cierres(3, "lost") + _cierres(2, "won", inicio=_dia(2025))
    cuadro = _cuadro(filas, ventana=ESTE_ANIO)
    assert (cuadro.ganadas, cuadro.cierres) == (4, 7)
    assert (cuadro.ganadas_anterior, cuadro.cierres_anterior) == (2, 2)
    historico = _cuadro(filas)
    assert (historico.ganadas_anterior, historico.cierres_anterior) == (None, None)


class TestProbabilidadesObservadas:
    def test_cuenta_lo_que_paso_por_cada_etapa(self) -> None:
        cerradas = _cierres(4, "won") + _cierres(5, "lost")
        cerradas += _cierres(1, "lost", motivo="desierto_o_anulado")
        retiradas = _cierres(10, "cancelled")
        cuadro = construir_cuadro(
            7,
            cerradas + retiradas,  # type: ignore[arg-type]  # filas de mentira
            OrganizationSettings(probabilidades_etapa={"submitted": 70}),
            ahora=AHORA,
            # Cinco se retiraron preparando la oferta; de las otras no consta la etapa.
            etapas_de_retirada={int(f["pursuit_id"]): "preparing" for f in retiradas[:5]},
        )
        etapas = {p.etapa: p for p in cuadro.probabilidades_etapa}
        assert (etapas["identified"].n, etapas["identified"].observada) == (20, 20)
        assert (etapas["preparing"].n, etapas["preparing"].observada) == (15, 27)
        # Una desierta tampoco factura: cuenta en el denominador.
        assert (etapas["submitted"].n, etapas["submitted"].observada) == (10, 40)
        assert etapas["submitted"].usada == 70

    def test_lo_importado_de_una_hoja_cuenta_solo_entre_lo_presentado(self) -> None:
        """De la hoja no consta cuántas se dejaron antes: en las demás etapas subiría la cifra."""
        del_equipo = _cierres(2, "won") + _cierres(3, "lost") + _cierres(5, "cancelled")
        de_la_hoja = _cierres(8, "won", importada=True) + _cierres(2, "lost", importada=True)
        de_la_hoja += _cierres(4, "cancelled", importada=True)
        etapas = {p.etapa: p for p in _cuadro(del_equipo + de_la_hoja).probabilidades_etapa}
        identificada, presentada = etapas["identified"], etapas["submitted"]
        assert (identificada.ganadas, identificada.n, identificada.observada) == (2, 10, 20)
        assert (presentada.ganadas, presentada.n, presentada.observada) == (10, 15, 67)

    def test_por_debajo_del_minimo_no_se_publica(self) -> None:
        cuadro = _cuadro(_cierres(MINIMO_PROBABILIDAD - 1, "won"))
        assert all(p.observada is None for p in cuadro.probabilidades_etapa)
        assert cuadro.probabilidades_etapa[-1].n == MINIMO_PROBABILIDAD - 1


class TestPendientesDeResultado:
    def test_presentadas_sin_resultado_de_la_mas_antigua_a_la_mas_reciente(self) -> None:
        filas = [
            {
                "pursuit_id": 10 + i,
                "licitacion_id": f"EXP-{i}",
                "titulo": f"Oferta {i}",
                "status": "submitted",
                "outcome": "pending",
                "submitted_at": f"2026-0{i + 1}-15T10:00:00+00:00",
            }
            for i in range(3)
        ]
        cuadro = _cuadro(filas)
        assert cuadro.pendientes_resultado == 3
        primera = cuadro.pendientes_resultado_muestra[0]
        assert (primera.pursuit_id, primera.desde) == (10, "2026-01-15")
        assert primera.dias == (AHORA.date() - date(2026, 1, 15)).days

    def test_la_muestra_tiene_techo_y_el_recuento_no(self) -> None:
        filas = [
            {"pursuit_id": i + 1, "licitacion_id": "E", "status": "submitted", "outcome": None}
            for i in range(20)
        ]
        cuadro = _cuadro(filas)
        assert cuadro.pendientes_resultado == 20
        assert len(cuadro.pendientes_resultado_muestra) < 20


@pytest.mark.parametrize(
    ("payload", "cambios"),
    [
        pytest.param(
            '{"changes": {"status": {"from": "preparing", "to": "submitted"},'
            ' "outcome_reason": {"from": null, "to": "texto libre"},'
            ' "offer_price_eur": {"from": 1, "to": 2}}}',
            [("status", "preparing", "submitted")],
            id="solo-los-campos-enumerados",
        ),
        pytest.param('{"changes": {"status": {"from": "won", "to": "won"}}}', [], id="sin-cambio"),
        pytest.param("{no es json", [], id="ilegible"),
        pytest.param(None, [], id="nulo"),
        pytest.param('{"changes": []}', [], id="forma-inesperada"),
    ],
)
def test_cambios_de_evento(payload: str | None, cambios: list[tuple[str, str, str]]) -> None:
    assert [(c.campo, c.desde, c.hasta) for c in cambios_de_evento(payload)] == cambios
