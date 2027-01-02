"""Serving de retención: población sin features, features por índice y horizonte.

Sin Postgres. Las features del índice de serving tienen que ser bit a bit las de
``tests/referencia_retencion.py``: el modelo recibe los floats que se validaron.
"""

from __future__ import annotations

import inspect
import random
from datetime import date, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from dateutil.relativedelta import relativedelta

import services.ml.retencion_labels as rl
import services.ml.scoring as scoring
from config import settings
from db.repositories.renovaciones import (
    HORIZONTE_RENOVACIONES_MAX_MESES,
    rango_vencimiento_sql,
)
from services.dedupe import normalize_organo
from services.ml.retencion_model import RetencionModel
from shared.cpv import cpv4 as _cpv4
from shared.model_integrity import ArtefactoIncompatible
from tests.referencia_retencion import features_de_referencia
from tests.retencion_comun import (
    RepoRetencion,
    adjudicacion,
    columnas_vacias,
    con_hora,
    eventos_de,
    fila_aleatoria,
    por_fecha,
)

_HOY = "2026-09-24"
# Adjudicaciones del mismo día que el ancla, con hora: ``"2026-09-24 09:00" <
# "2026-09-24"`` es falso, así que no cuentan como pasado.
_FECHAS_CON_HORA = (
    "2026-09-24 09:00",
    "2026-09-24",
    "2026-09-23T23:59:00",
    "2026-09-23 23:59",
    "2026-09-25 00:00:01",
)


def _dia(offset_dias: int, hoy: str = _HOY) -> str:
    return (date.fromisoformat(hoy) + timedelta(days=offset_dias)).isoformat()


def _historico_raro(semilla: int, n: int = 700) -> list[dict[str, Any]]:
    """Histórico aleatorio (determinista) con todos los casos raros a la vez.

    Los ``licitacion_id`` se repiten (multi-lote) y hay fechas con hora y fines
    fuera y dentro de la ventana.
    """
    rnd = random.Random(semilla)
    filas: list[dict[str, Any]] = []
    for i in range(n):
        dado = rnd.random()
        if dado < 0.08:
            fecha = rnd.choice(_FECHAS_CON_HORA)
        else:
            fecha = _dia(rnd.randrange(0, 3920), "2016-01-01")
            if dado < 0.2:
                fecha = con_hora(rnd, fecha)
        fin = _dia(rnd.randrange(-400, 2000)) if rnd.random() < 0.75 else None
        filas.append(fila_aleatoria(rnd, f"L{rnd.randrange(n // 2)}", fecha, fin, f"Servicio {i}"))
    return por_fecha(filas)


def _con_su_referencia(
    adjudicaciones: list[dict[str, Any]], eventos: dict[str, dict[str, int]], months_ahead: int
) -> list[rl.ParRetencion]:
    """Las filas de serving, ya comprobadas contra la referencia una a una."""
    desde, hasta = rl.ventana_vencimientos(months_ahead, hoy=_HOY)
    vencimientos = rl._vencimientos(adjudicaciones, desde=desde, hasta=hasta)

    filas = rl.vencimientos_con_features(
        adjudicaciones, months_ahead=months_ahead, hoy=_HOY, eventos=eventos
    )

    assert [(f.licitacion_id, f.features) for f in filas] == [
        (
            v.licitacion_id,
            features_de_referencia(
                adjudicaciones,
                eventos,
                adj=v.adj,
                ancla=_HOY,
                ancla_dt=rl._fecha_dt(_HOY),
                organo_n=v.organo_n,
                cpv4=v.cpv4,
                empresa_id=v.empresa_id,
            ),
        )
        for v in vencimientos
    ]
    return filas


def _poblacion_de_referencia(
    adjudicaciones: list[dict[str, Any]], *, desde: str, hasta: str
) -> list[tuple[Any, ...]]:
    """La población recorriendo el histórico: la primera fila válida por expediente y empresa."""
    filas: dict[tuple[str, int], tuple[Any, ...]] = {}
    for adj in adjudicaciones:
        fin = str(adj["fecha_fin_efectiva"] or "")[:10]
        cpv4 = _cpv4(adj["cpv"])
        if (
            adj["empresa_id"] is not None
            and normalize_organo(adj["organo"])
            and cpv4
            and desde <= fin <= hasta
        ):
            clave = (str(adj["licitacion_id"]), int(adj["empresa_id"]))
            filas.setdefault(clave, (*clave, fin, cpv4, str(adj["organo"])))
    return list(filas.values())


# ── Paridad de las features y de la población ────────────────────────────────


@pytest.mark.parametrize("months_ahead", [12, 60])
@pytest.mark.parametrize("semilla", [1, 2, 3, 5, 8, 13])
def test_las_features_de_serving_son_exactamente_las_de_la_referencia(semilla, months_ahead):
    """Igualdad EXACTA, no ``approx``: ``sum()`` de floats es compensada desde
    Python 3.12, y un índice que acumulara con ``+=`` daría otro último bit."""
    adjudicaciones = _historico_raro(semilla)

    filas = _con_su_referencia(adjudicaciones, eventos_de(adjudicaciones), months_ahead)

    assert len(filas) >= 10, "el sintético tiene que poblar la ventana"
    assert columnas_vacias([f.features for f in filas]) == []
    assert any(f.features["n_modificaciones"] for f in filas)


def test_la_paridad_cubre_los_casos_raros_escritos_a_mano():
    adjudicaciones = [
        # empresa 0 (falsy) con dos contratos previos en el mismo órgano.
        adjudicacion("E0-A", 0, "2019-03-01", nombre="Cero SL", importe_adjudicado=10_000.5),
        adjudicacion("E0-B", 0, "2021-03-01", nombre="Cero SL", importe_adjudicado=20_000.25),
        # empresa 1 en dos órganos: cada relación cuenta por separado.
        adjudicacion("E1-MAD", 1, "2018-01-01", importe_adjudicado=33_333.33),
        adjudicacion(
            "E1-TOL", 1, "2018-06-01", organo="Diputación de Toledo", importe_adjudicado=44_444.44
        ),
        # Sin empresa del maestro: entra en el HHI por nombre, nunca en una relación.
        adjudicacion("SIN-EMP", None, "2020-01-01", nombre="Libre SA"),
        # Órgano None, CPV sin 4 dígitos e importes None/0: fuera de lo que toca.
        adjudicacion("SIN-ORG", 1, "2020-02-01", organo=None),
        adjudicacion("CPV-CORTO", 1, "2020-03-01", cpv="7"),
        adjudicacion("IMP-NONE", 1, "2020-04-01", importe_adjudicado=None),
        adjudicacion("IMP-CERO", 1, "2020-05-01", importe_adjudicado=0),
        # El mismo día del ancla con hora (fuera) y la víspera con hora (dentro).
        adjudicacion("MISMO-DIA", 1, f"{_HOY} 09:00", importe_adjudicado=1_000_000.0),
        adjudicacion("VISPERA", 1, f"{_dia(-1)} 23:59", importe_adjudicado=7_777.77),
        # Vencimientos dentro de la ventana, uno por relación.
        adjudicacion("V-E0", 0, "2023-01-01", _dia(100), nombre="Cero SL"),
        adjudicacion("V-E1-MAD", 1, "2023-02-01", _dia(200)),
        adjudicacion("V-E1-TOL", 1, "2023-03-01", _dia(300), organo="DIPUTACION DE TOLEDO"),
        # Multi-lote: el primer lote (sin empresa) no pasa; el segundo sí.
        adjudicacion("V-LOTES", None, "2023-04-01", _dia(150)),
        adjudicacion("V-LOTES", 2, "2023-04-02", _dia(150)),
        # Fuera de la población: sin empresa, sin órgano, CPV inválido, ya vencido.
        adjudicacion("X-SIN-EMP", None, "2023-05-01", _dia(50)),
        adjudicacion("X-SIN-ORG", 3, "2023-05-02", _dia(50), organo=None),
        adjudicacion("X-CPV", 3, "2023-05-03", _dia(50), cpv="ABCD1234"),
        adjudicacion("X-VENCIDO", 3, "2020-05-04", _dia(-1)),
    ]
    eventos = {"V-E0": {"modificacion": 2, "prorroga": 1}}

    por_id = {
        f.licitacion_id: f for f in _con_su_referencia(por_fecha(adjudicaciones), eventos, 12)
    }

    assert {lic: f.features["contratos_previos_organo"] for lic, f in por_id.items()} == {
        # empresa_id 0 cuenta como empresa: E0-A, E0-B y el propio V-E0.
        "V-E0": 3.0,
        # E1-MAD, CPV-CORTO, IMP-NONE, IMP-CERO, VISPERA y el propio V-E1-MAD. Ni
        # SIN-ORG ni MISMO-DIA (el orden dentro del día no es observable).
        "V-E1-MAD": 6.0,
        # La otra grafía normaliza igual: E1-TOL y el propio V-E1-TOL.
        "V-E1-TOL": 2.0,
        "V-LOTES": 1.0,
    }
    assert por_id["V-E0"].features["n_modificaciones"] == 2.0
    assert por_id["V-LOTES"].empresa_id == 2


@pytest.mark.parametrize("semilla", [1, 4, 9])
def test_la_poblacion_es_la_de_antes_y_no_trae_features(semilla):
    adjudicaciones = _historico_raro(semilla)
    desde, hasta = rl.ventana_vencimientos(60, hoy=_HOY)

    filas = rl.vencimientos_proximos(adjudicaciones, months_ahead=60, hoy=_HOY)

    assert filas, "el sintético tiene que poblar la ventana"
    assert [
        (f.licitacion_id, f.empresa_id, f.fecha_fin, f.cpv4, f.organo) for f in filas
    ] == _poblacion_de_referencia(adjudicaciones, desde=desde, hasta=hasta)
    assert all((f.features, f.label, f.sucesor_id) == ({}, -1, "") for f in filas)


def test_se_puntuan_tambien_los_que_estan_en_prorroga():
    """Renovaciones los enseña: sin riesgo valdrían cero en el orden por oportunidad."""
    historico = [
        adjudicacion("EN-PRORROGA", 1, _dia(-800), _dia(-60), en_prorroga=True),
        adjudicacion("ACABADO", 2, _dia(-790), _dia(-60), en_prorroga=False),
        adjudicacion("VENCE", 3, _dia(-700), _dia(60), en_prorroga=False),
    ]
    filas = rl.vencimientos_proximos(historico, months_ahead=12, hoy=_HOY)
    assert {f.licitacion_id for f in filas} == {"EN-PRORROGA", "VENCE"}


def test_sin_vencimientos_no_se_cargan_los_eventos():
    with patch.object(rl, "_eventos_por_licitacion", side_effect=AssertionError("no")):
        assert rl.vencimientos_con_features([], months_ahead=12, hoy=_HOY) == []


# ── Ventana y horizonte ──────────────────────────────────────────────────────


def test_la_sql_de_la_vista_suma_meses_de_calendario():
    """``ventana_vencimientos`` es el espejo en Python de esta SQL: si cambia una,
    tiene que cambiar la otra."""
    sql = rango_vencimiento_sql()
    assert "CURRENT_DATE" in sql
    assert "INTERVAL '1 month'" in sql


@pytest.mark.parametrize("meses", [1, 6, 12, 25, HORIZONTE_RENOVACIONES_MAX_MESES])
def test_la_ventana_usa_meses_de_calendario_como_la_vista(meses):
    """Cada día de un año bisiesto, contra ``relativedelta`` (misma regla que
    Postgres: recorta al último día del mes). Con meses de 30 días, lo que vencía
    justo antes del aniversario salía en la vista sin riesgo."""
    for offset in range(366):
        hoy = date(2028, 1, 1) + timedelta(days=offset)
        desde, hasta = rl.ventana_vencimientos(meses, hoy=hoy.isoformat())
        borde_vista = hoy + relativedelta(months=meses)

        assert desde == hoy.isoformat()
        assert date.fromisoformat(hasta) - borde_vista == timedelta(days=rl.MARGEN_VENTANA_DIAS)


def test_la_ruta_y_el_scoring_comparten_el_horizonte_maximo():
    """Si la ruta admite más meses de los que se puntúan, lo de más allá sale sin
    riesgo (NULL) y con score 0 en el orden «score»."""
    from api.routes.competitive import get_renovaciones, get_renovaciones_resumen

    for ruta in (get_renovaciones, get_renovaciones_resumen):
        consulta = inspect.signature(ruta).parameters["months"].default
        topes = [m.le for m in consulta.metadata if hasattr(m, "le")]
        assert topes == [HORIZONTE_RENOVACIONES_MAX_MESES], ruta.__name__

    defecto = inspect.signature(scoring.score_predicciones_retencion).parameters["months_ahead"]
    assert defecto.default == HORIZONTE_RENOVACIONES_MAX_MESES


# ── El batch: una carga, sin features en baseline, resueltos y escritura ─────


def _historico_batch() -> list[dict[str, Any]]:
    """Pares pasados en dos segmentos y tres vencimientos próximos.

    ``V-RESUELTO`` vence dentro de dos meses y su segmento ya se re-licitó hace
    diez días (``V-RESUELTO-SIG``, otra empresa): está resuelto. ``V-FIEL`` y
    ``V-LEJANO`` no.
    """

    def adj(lic: str, empresa: int, fecha: str, fin: str | None, organo: str) -> dict[str, Any]:
        return adjudicacion(lic, empresa, fecha, fin, organo=organo, titulo=f"Servicio {lic}")

    # El batch ancla en el reloj: una fecha fija acabaría fuera de la ventana.
    hoy = date.today().isoformat()
    fiel, rotatorio = "Ayuntamiento de Fidelia", "Diputacion de Rotacion"
    filas = [
        adj("V-FIEL", 7, _dia(-700, hoy), _dia(90, hoy), fiel),
        adj("V-RESUELTO", 7, _dia(-700, hoy), _dia(60, hoy), rotatorio),
        adj("V-RESUELTO-SIG", 99, _dia(-10, hoy), None, rotatorio),
        # Más allá del año: el horizonte es el de la vista.
        adj("V-LEJANO", 7, _dia(-400, hoy), _dia(365 * 3, hoy), fiel),
    ]
    for i in range(5):
        fecha, fin, sig = f"{2000 + 5 * i}-01-01", f"{2002 + 5 * i}-01-01", f"{2002 + 5 * i}-04-01"
        filas += [
            adj(f"F{i}", 7, fecha, fin, fiel),
            adj(f"F{i}-SIG", 7, sig, None, fiel),
            adj(f"R{i}", 7, fecha, fin, rotatorio),
            adj(f"R{i}-SIG", 99, sig, None, rotatorio),
        ]
    return por_fecha(filas)


class _ModeloFalso:
    """``RetencionModel`` de mentira: probabilidad fija, y registra lo que recibe."""

    def __init__(self) -> None:
        self.recibidas: list[Any] = []

    def predict_proba_retencion(self, pares):
        self.recibidas = list(pares)
        return [0.8] * len(pares)


def _correr_batch(
    *,
    activa: dict[str, Any] | None = None,
    artefacto: str | None = "retencion_model.pkl",
    modelo: _ModeloFalso | Exception | None = None,
    repo: RepoRetencion | None = None,
    excluir_resueltos: bool = False,
    historico: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], RepoRetencion]:
    """Una corrida del batch sin BD, que carga el histórico una sola vez.

    ``modelo`` es lo que devuelve ``RetencionModel.load``, o lo que lanza.
    """
    repo = repo or RepoRetencion()
    adjudicaciones = _historico_batch() if historico is None else historico
    with (
        patch.object(settings, "ML_RETENCION_EXCLUIR_RESUELTOS", excluir_resueltos),
        patch.object(rl, "_cargar_adjudicaciones", return_value=adjudicaciones) as carga,
        patch.object(rl, "_eventos_por_licitacion", return_value={}) as eventos,
        patch("db.model_registry.get_active", return_value=activa),
        patch("services.ml.model_artifacts.resolve_active_artifact", return_value=artefacto),
        patch.object(RetencionModel, "load", side_effect=[modelo]),
        patch.object(scoring, "PrediccionesRepository", return_value=repo),
        patch("services.ml.calibration.PrediccionesRepository", return_value=repo),
    ):
        resultado = scoring.score_predicciones_retencion()
    assert carga.call_count == 1
    # Los eventos solo alimentan features: sin modelo no se consultan.
    assert eventos.call_count == int(isinstance(modelo, _ModeloFalso))
    return resultado, repo


_TODOS = {"V-FIEL", "V-RESUELTO", "V-LEJANO"}


def test_el_baseline_no_calcula_features():
    prohibido = AssertionError("el baseline no debe calcular features")
    with (
        patch.object(rl, "_IndiceServing", side_effect=prohibido),
        patch.object(rl, "vencimientos_con_features", side_effect=prohibido),
    ):
        resultado, repo = _correr_batch()

    assert resultado["status"] == "baseline"
    assert resultado["serving"] == "baseline"
    assert resultado["model_version"] == "baseline"
    # En la tabla el baseline va con model_version NULL (lo que distingue la UI).
    assert {(f[0], f[4]) for f in repo.llamadas[0][0]} == {(lic, None) for lic in _TODOS}


def test_con_modelo_activo_se_sirve_el_modelo_con_sus_features():
    modelo = _ModeloFalso()
    resultado, repo = _correr_batch(activa={"version": 7}, modelo=modelo)

    assert resultado["status"] == "ok"
    assert resultado["serving"] == "modelo"
    assert resultado["model_version"] == 7
    assert resultado["degradado"] is None
    assert resultado["tasa_global"] is None
    assert modelo.recibidas
    assert all(set(p.features) == set(rl.FEATURE_COLUMNS_RETENCION) for p in modelo.recibidas)
    filas, _ = repo.llamadas[0]
    assert {(f[0], f[2], f[3], f[4]) for f in filas} == {(lic, 0.8, 0.2, 7) for lic in _TODOS}


@pytest.mark.parametrize(
    ("fallo", "motivo"),
    [
        ({"artefacto": None}, "artefacto_irresoluble"),
        # Un .pkl que esta versión de scikit-learn no sabe leer no tumba el batch.
        ({"modelo": ArtefactoIncompatible("No module named '_loss'")}, "artefacto_incompatible"),
    ],
    ids=["irresoluble", "de otra versión"],
)
def test_un_modelo_activo_que_no_carga_degrada_al_baseline(fallo, motivo):
    resultado, repo = _correr_batch(activa={"version": 7}, **fallo)

    assert resultado["status"] == resultado["serving"] == "baseline"
    assert resultado["degradado"] == motivo
    assert repo.llamadas[0][0]
    assert all(fila[4] is None for fila in repo.llamadas[0][0])


def test_la_corrida_comparte_computed_at_y_declara_lo_que_hizo():
    """``guardar_retencion`` purga lo anterior al ``computed_at``: con otro en las
    filas, se llevaría las recién escritas o dejaría vivas las viejas."""
    resultado, repo = _correr_batch(repo=RepoRetencion(purgadas=440))

    [(filas, computed_at)] = repo.llamadas
    assert computed_at == resultado["computed_at"]
    assert {fila[5] for fila in filas} == {computed_at}
    assert resultado["purgadas"] == 440
    assert resultado["filas"] == len(filas) == 3
    assert repo.historico == filas
    desde, hasta = rl.ventana_vencimientos(HORIZONTE_RENOVACIONES_MAX_MESES)
    assert resultado["horizonte_meses"] == HORIZONTE_RENOVACIONES_MAX_MESES
    assert resultado["ventana"] == {"desde": desde, "hasta": hasta}


def test_sin_la_tabla_del_historico_se_sirve_igual():
    """El código puede llegar antes que la migración: v201 solo sirve para medir."""

    class _SinTabla(RepoRetencion):
        def registrar_retencion(self, filas):
            raise RuntimeError("relation does not exist")

        historico_retencion = registrar_retencion

    resultado, repo = _correr_batch(repo=_SinTabla())

    assert resultado["status"] == "baseline"
    assert len(repo.llamadas[0][0]) == 3
    assert resultado["calibracion"]["status"] == "error"


@pytest.mark.parametrize(
    ("excluir", "servidos"), [(False, _TODOS), (True, _TODOS - {"V-RESUELTO"})]
)
def test_los_resueltos_se_cuentan_siempre_y_se_excluyen_solo_con_el_flag(excluir, servidos):
    resultado, repo = _correr_batch(excluir_resueltos=excluir)

    assert resultado["resueltos_detectados"] == 1
    assert resultado["excluidos"] == 3 - len(servidos)
    assert resultado["filas"] == len(servidos)
    assert {fila[0] for fila in repo.llamadas[0][0]} == servidos


def test_por_defecto_los_resueltos_no_se_excluyen():
    assert type(settings).model_fields["ML_RETENCION_EXCLUIR_RESUELTOS"].default is False


def test_sin_vencimientos_no_escribe_nada():
    resultado, repo = _correr_batch(historico=[])

    assert resultado["status"] == "sin_vencimientos"
    assert resultado["filas"] == 0
    assert repo.llamadas == []
