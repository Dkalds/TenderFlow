"""Entrenamiento de retención sin coste cuadrático, y la muestra de resueltos.

Los índices con ``bisect`` tienen que dar **exactamente** lo mismo que recorrer el
histórico entero, que queda como referencia aquí y en ``tests/referencia_retencion.py``:
los mismos emparejamientos (también en los empates de distancia) y las mismas features
bit a bit, sobre históricos aleatorios con semilla fija, también cargados fuera de orden.
"""

from __future__ import annotations

import random
from collections import defaultdict
from datetime import date, timedelta
from typing import Any
from unittest.mock import Mock

import pytest

import services.ml.retencion_labels as rl
from services.dedupe import normalize_organo
from shared.cpv import cpv4 as _cpv4
from tests.referencia_retencion import features_de_referencia
from tests.retencion_comun import (
    adjudicacion,
    columnas_vacias,
    con_hora,
    eventos_de,
    fila_aleatoria,
    por_fecha,
)


def _emparejar_viejo(
    adjudicaciones: list[dict[str, Any]],
    *,
    ventana_meses: int = rl.VENTANA_MESES,
    anticipacion_meses: int = rl.VENTANA_ANTICIPACION_MESES,
) -> list[rl._Emparejamiento]:
    """``_emparejar`` recorriendo el segmento entero por vencimiento."""
    paralelos = timedelta(days=rl.VENTANA_PARALELOS_DIAS)
    delta_post = timedelta(days=ventana_meses * 30)
    delta_pre = timedelta(days=anticipacion_meses * 30)
    corte = rl._corte_de_datos(adjudicaciones)

    por_segmento: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for adj in adjudicaciones:
        organo_n = normalize_organo(adj.get("organo"))
        cpv4 = _cpv4(adj.get("cpv"))
        if organo_n and cpv4:
            por_segmento[(organo_n, cpv4)].append(adj)

    emparejados: list[rl._Emparejamiento] = []
    vistos: set[str] = set()
    for adj in adjudicaciones:
        fin = adj.get("fecha_fin_efectiva")
        fin_dt = rl._fecha_opt(fin)
        empresa_id = adj.get("empresa_id")
        organo_n = normalize_organo(adj.get("organo"))
        cpv4 = _cpv4(adj.get("cpv"))
        if fin_dt is None or empresa_id is None or not organo_n or not cpv4:
            continue
        lic_id = str(adj["licitacion_id"])
        if lic_id in vistos:
            continue

        adj_dt = rl._fecha_dt(str(adj["fecha_adjudicacion"]))
        mismo_titulo = [
            c
            for c in por_segmento[(organo_n, cpv4)]
            if c["licitacion_id"] != adj["licitacion_id"] and c["titulo"] == adj["titulo"]
        ]
        candidatas = [
            c
            for c in mismo_titulo
            if str(c["fecha_adjudicacion"]) > str(adj["fecha_adjudicacion"])
            and -delta_pre <= rl._fecha_dt(str(c["fecha_adjudicacion"])) - fin_dt <= delta_post
        ]
        if not candidatas or any(
            abs(rl._fecha_dt(str(c["fecha_adjudicacion"])) - adj_dt) <= paralelos
            for c in mismo_titulo
        ):
            continue
        sucesora = min(
            candidatas,
            key=lambda c: (
                abs(rl._fecha_dt(str(c["fecha_adjudicacion"])) - fin_dt),
                c.get("empresa_id") != empresa_id,
            ),
        )
        vistos.add(lic_id)
        ganadoras = [
            c.get("empresa_id")
            for c in candidatas
            if c["licitacion_id"] == sucesora["licitacion_id"]
        ]
        if empresa_id not in ganadoras and None in ganadoras:
            continue

        ancla_dt = min(fin_dt, rl._fecha_dt(str(sucesora["fecha_adjudicacion"])))
        emparejados.append(
            rl._Emparejamiento(
                adj=adj,
                sucesora=sucesora,
                licitacion_id=lic_id,
                sucesor_id=str(sucesora["licitacion_id"]),
                empresa_id=int(empresa_id),
                organo_n=organo_n,
                cpv4=cpv4,
                fin=str(fin),
                ancla=ancla_dt.strftime("%Y-%m-%d"),
                ancla_dt=ancla_dt,
                label=1 if empresa_id in ganadoras else 0,
                ventana_cerrada=fin_dt + delta_post <= corte,
            )
        )
    return emparejados


# Sin palabras en común: dos títulos se parecen del todo o nada.
_TITULOS = ("soporte", "licencias", "servidores", "cartografía")
# Fines que ``_fecha_opt`` descarta, y un centinela que desbordaría la ventana.
_FINES_RAROS = ("no-fecha", "0019-12-10", "9999-12-31")


def _historico(semilla: int, n: int = 600, *, ordenado: bool = True) -> list[dict[str, Any]]:
    """Histórico aleatorio (determinista) con los casos raros a la vez.

    Fechas y fines caen en una rejilla semanal: así hay candidatas a la misma
    distancia del fin, que es donde el desempate tiene que coincidir con ``min()``.
    Los ``licitacion_id`` se repiten (multi-lote).
    """
    rnd = random.Random(semilla)
    filas: list[dict[str, Any]] = []
    for _ in range(n):
        dia = date(2016, 1, 4) + timedelta(weeks=rnd.randrange(0, 520))
        fecha = con_hora(rnd, dia.isoformat()) if rnd.random() < 0.15 else dia.isoformat()
        dado = rnd.random()
        fin: str | None = None
        if dado < 0.03:
            fin = rnd.choice(_FINES_RAROS)
        elif dado < 0.85:
            fin = (dia + timedelta(weeks=rnd.randrange(-4, 220))).isoformat()
        lic_id = f"L{rnd.randrange(n * 2 // 3)}"
        filas.append(fila_aleatoria(rnd, lic_id, fecha, fin, rnd.choice(_TITULOS)))
    if ordenado:
        return por_fecha(filas)
    # Una carga que no sale en el orden de texto de Python (otra collation).
    rnd.shuffle(filas)
    return filas


def _argumentos(e: rl._Emparejamiento, excluir: frozenset[str]) -> dict[str, Any]:
    return {
        "adj": e.adj,
        "ancla": e.ancla,
        "ancla_dt": e.ancla_dt,
        "organo_n": e.organo_n,
        "cpv4": e.cpv4,
        "empresa_id": e.empresa_id,
        "excluir_licitaciones": excluir,
    }


_con_semillas = pytest.mark.parametrize("semilla", [1, 2, 3, 5, 8])
_en_cualquier_orden = pytest.mark.parametrize(
    "ordenado", [True, False], ids=["en-orden", "desordenado"]
)


@_en_cualquier_orden
@_con_semillas
def test_el_emparejamiento_por_ventana_es_el_de_la_referencia(semilla, ordenado):
    adjudicaciones = _historico(semilla, ordenado=ordenado)

    nuevo = rl._emparejar(adjudicaciones)
    viejo = _emparejar_viejo(adjudicaciones)

    assert nuevo == viejo
    # La misma fila, no otra con el mismo contenido.
    assert all(
        a.sucesora is b.sucesora and a.adj is b.adj for a, b in zip(nuevo, viejo, strict=True)
    )
    assert len(nuevo) >= 30, "el sintético tiene que emparejar"
    assert {e.label for e in nuevo} == {0, 1}
    assert {e.ventana_cerrada for e in nuevo} == {True, False}


@pytest.mark.parametrize("primera", ["ANTES", "DESPUES"])
def test_los_empates_de_distancia_se_resuelven_como_min(primera):
    """Dos candidatas a la misma distancia del fin: gana la primera de la carga."""
    original = adjudicacion("ORIG", 1, "2020-01-06", "2022-01-03")
    empatadas = [
        adjudicacion("ANTES", 2, "2021-12-27"),  # 7 días antes del fin
        adjudicacion("DESPUES", 3, "2022-01-10"),  # 7 días después
    ]
    empatadas.sort(key=lambda a: a["licitacion_id"] != primera)

    nuevo = rl._emparejar([original, *empatadas])

    assert nuevo == _emparejar_viejo([original, *empatadas])
    assert nuevo[0].sucesor_id == primera


@pytest.mark.parametrize(("ventana", "anticipacion"), [(6, 0), (24, 12)])
def test_la_paridad_vale_con_otras_ventanas(ventana, anticipacion):
    adjudicaciones = _historico(13)
    assert rl._emparejar(
        adjudicaciones, ventana_meses=ventana, anticipacion_meses=anticipacion
    ) == _emparejar_viejo(adjudicaciones, ventana_meses=ventana, anticipacion_meses=anticipacion)


@_en_cualquier_orden
@_con_semillas
def test_las_features_del_indice_son_exactamente_las_de_antes(semilla, ordenado):
    """Igualdad EXACTA, no ``approx``: el modelo entrena con los mismos floats."""
    adjudicaciones = _historico(semilla, ordenado=ordenado)
    eventos = eventos_de(adjudicaciones)
    indice = rl._IndiceHistorico(adjudicaciones)
    casos = [
        _argumentos(e, excluir)
        for e in _emparejar_viejo(adjudicaciones)
        for excluir in (frozenset({e.sucesor_id}), frozenset())
    ]

    features = [indice.features(eventos, **caso) for caso in casos]

    assert features == [features_de_referencia(adjudicaciones, eventos, **caso) for caso in casos]
    assert columnas_vacias(features) == []


@_con_semillas
def test_la_paridad_vale_con_anclas_que_empatan_con_fechas_del_historico(semilla):
    """Anclas que son una fecha del histórico, con y sin hora, y fuera de rango."""
    adjudicaciones = _historico(semilla)
    eventos = eventos_de(adjudicaciones)
    indice = rl._IndiceHistorico(adjudicaciones)
    rnd = random.Random(semilla)
    anclas = [str(a["fecha_adjudicacion"]) for a in rnd.sample(adjudicaciones, 40)]
    anclas += [a[:10] for a in anclas] + ["1990-01-01", "2100-01-01"]

    for ancla in anclas:
        adj = rnd.choice(adjudicaciones)
        argumentos: dict[str, Any] = {
            "adj": adj,
            "ancla": ancla,
            "ancla_dt": rl._fecha_dt(ancla),
            "organo_n": normalize_organo("Ayuntamiento de Madrid"),
            "cpv4": rnd.choice(("7200", "7220", "4800", "4500", "9999")),
            "empresa_id": rnd.choice((0, 1, 2, 3)),
            "excluir_licitaciones": frozenset({str(adj["licitacion_id"])}),
        }
        assert indice.features(eventos, **argumentos) == features_de_referencia(
            adjudicaciones, eventos, **argumentos
        )


def test_construir_pares_usa_el_indice_y_da_las_features_de_antes(monkeypatch):
    adjudicaciones = _historico(21)
    eventos = eventos_de(adjudicaciones)
    monkeypatch.setattr(rl, "_cargar_adjudicaciones", lambda: adjudicaciones)
    monkeypatch.setattr(rl, "_eventos_por_licitacion", lambda: eventos)
    indexado = Mock(wraps=rl._IndiceHistorico)
    monkeypatch.setattr(rl, "_IndiceHistorico", indexado)

    pares = rl.construir_pares()

    # Una vez por entrenamiento, no una por par.
    indexado.assert_called_once_with(adjudicaciones)
    assert pares
    assert {p.licitacion_id: p.features for p in pares} == {
        e.licitacion_id: features_de_referencia(
            adjudicaciones, eventos, **_argumentos(e, frozenset({e.sucesor_id}))
        )
        for e in _emparejar_viejo(adjudicaciones)
        if e.ventana_cerrada
    }


# ── Muestra de resueltos ─────────────────────────────────────────────────────

_HOY = "2024-06-03"


def _dia(offset: int) -> str:
    return (date.fromisoformat(_HOY) + timedelta(days=offset)).isoformat()


def _resueltos_de_scoring(adjudicaciones: list[dict[str, Any]], months_ahead: int) -> set[str]:
    """Lo que ``_separar_resueltos`` cuenta: ``con_sucesora`` ∩ población."""
    poblacion = {
        p.licitacion_id
        for p in rl.vencimientos_proximos(adjudicaciones, months_ahead=months_ahead, hoy=_HOY)
    }
    return set(rl.etiquetas_por_segmento(adjudicaciones).con_sucesora) & poblacion


def test_muestra_resueltos_saca_los_que_tienen_sucesora_y_no_los_demas(monkeypatch):
    adjudicaciones = por_fecha(
        [
            # Vence en 100 días y el órgano ya lo re-licitó hace un mes.
            adjudicacion("CON-SUC", 1, "2020-01-01", _dia(100)),
            adjudicacion("SUCESORA", 2, _dia(-30)),
            # Vence en 200 días y nadie lo ha re-licitado: su segmento está solo.
            adjudicacion("SIN-SUC", 2, "2020-02-01", _dia(200), cpv="48000000"),
            # Con sucesora, pero venció hace años: no está en la población.
            adjudicacion("VENCIDO", 3, "2015-01-01", "2017-01-01", cpv="45000000"),
            adjudicacion("SUC-VENCIDO", 3, "2017-02-01", cpv="45000000"),
        ]
    )
    monkeypatch.setattr(rl, "_cargar_adjudicaciones", lambda: adjudicaciones)

    [muestra] = rl.muestra_resueltos(50, months_ahead=12, hoy=_HOY)

    assert (muestra["original"], muestra["sucesor"], muestra["label"]) == ("CON-SUC", "SUCESORA", 0)
    # La ventana aún no ha terminado: el scoring lo cuenta igual y aquí sale.
    assert muestra["ventana_cerrada"] is False
    assert _resueltos_de_scoring(adjudicaciones, 12) == {"CON-SUC"}


@pytest.mark.parametrize("semilla", [1, 2, 3])
def test_muestra_resueltos_coincide_con_los_resueltos_del_scoring(monkeypatch, semilla):
    adjudicaciones = _historico(semilla)
    monkeypatch.setattr(rl, "_cargar_adjudicaciones", lambda: adjudicaciones)

    originales = [m["original"] for m in rl.muestra_resueltos(10_000, months_ahead=60, hoy=_HOY)]

    assert originales, "el sintético tiene que tener resueltos"
    assert sorted(originales) == sorted(_resueltos_de_scoring(adjudicaciones, 60))


def test_muestra_resueltos_es_determinista_y_respeta_n(monkeypatch):
    adjudicaciones = _historico(5)
    monkeypatch.setattr(rl, "_cargar_adjudicaciones", lambda: adjudicaciones)

    primera = rl.muestra_resueltos(3, months_ahead=60, hoy=_HOY)

    assert len(primera) == 3
    assert primera == rl.muestra_resueltos(3, months_ahead=60, hoy=_HOY)
