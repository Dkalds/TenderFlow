"""``services/watchlist_rules`` contra Postgres: guardar reglas y con qué casan.

El ciclo de vida en cualquier orden, y el matching contra un oráculo, están en
``tests/test_watchlist_rules_maquina_property.py``.
"""

from __future__ import annotations

import re

import pytest

from db.database import connect_read
from db.repositories import watchlist_rules as watchlist_rules_repo
from services.watchlist_rules import (
    WatchlistRule,
    count_matches,
    count_matches_bounded,
    create_rule,
    delete_rule,
    list_matches,
    list_rules,
    matches_since,
    update_rule,
)
from shared.estados import ESTADOS_CERRADOS
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario


def test_cada_persona_guarda_edita_y_borra_solo_sus_reglas(tmp_db):
    ana, berta = crear_usuario("ana@example.test"), crear_usuario("berta@example.test")
    rid = create_rule(ana, WatchlistRule(nombre="SAP Madrid", keyword="SAP", ccaa="Madrid"))
    create_rule(berta, WatchlistRule(keyword="Oracle"))

    (regla,) = list_rules(ana)
    assert (regla.id, regla.nombre, regla.keyword, regla.ccaa) == (
        rid,
        "SAP Madrid",
        "SAP",
        "Madrid",
    )
    assert (regla.frequency, regla.active) == ("daily", True)  # los valores por defecto

    assert update_rule(berta, rid, WatchlistRule(keyword="HACKED")) is False
    assert delete_rule(berta, rid) is False
    assert list_rules(ana) == [regla]

    nueva = {
        "keyword": "SAP S/4HANA",
        "cpv": "72000000",
        "min_importe": 5000.0,
        "frequency": "weekly",
    }
    assert update_rule(ana, rid, WatchlistRule(**nueva)) is True
    (regla,) = list_rules(ana)
    assert nueva.items() <= regla.model_dump().items()

    assert delete_rule(ana, rid) is True
    assert list_rules(ana) == []
    assert [r.keyword for r in list_rules(berta)] == ["Oracle"]


@pytest.fixture()
def corpus(tmp_db) -> None:
    for lic_id, titulo, descripcion, cpv, importe, ccaa in (
        ("L1", "Implantación SAP S/4HANA", None, "72000000", 100_000.0, "Madrid"),
        ("L2", "Mantenimiento Oracle", None, "72500000", 5_000.0, "Madrid"),
        ("L3", "Obras varias", "incluye módulo SAP", "45000000", 2_000_000.0, "Cataluña"),
    ):
        sembrar_licitacion(
            lic_id,
            titulo,
            descripcion=descripcion,
            cpv=cpv,
            importe=importe,
            ccaa=ccaa,
            fecha_publicacion="2026-01-01",
            fecha_limite="2999-12-31",
            primera_extraccion="2026-06-01T00:00:00+00:00",
            fecha_extraccion="2026-07-01T00:00:00+00:00",  # una reingesta no cuenta como entrada
        )


@pytest.mark.parametrize(
    ("criterios", "esperadas"),
    [
        ({}, ["L1", "L2", "L3"]),
        # En el título o en la descripción, y sin distinguir la caja: con `LIKE`,
        # una regla «sap» daba cero sin error y el job de alertas callaba.
        ({"keyword": "SAP"}, ["L1", "L3"]),
        ({"keyword": "sAp"}, ["L1", "L3"]),
        ({"keyword": "módulo sap"}, ["L3"]),
        ({"cpv": "72"}, ["L1", "L2"]),
        ({"cpv": "45"}, ["L3"]),
        ({"min_importe": 50_000.0}, ["L1", "L3"]),
        ({"ccaa": "Cataluña"}, ["L3"]),
        ({"keyword": "SAP", "cpv": "72"}, ["L1"]),
    ],
    ids=str,
)
def test_con_que_casa_una_regla(corpus, criterios, esperadas):
    regla = WatchlistRule(**criterios)

    casan = list_matches(regla)
    assert sorted(r["id_externo"] for r in casan) == esperadas
    assert {"titulo", "importe"} <= set(casan[0])
    # Con ella la pantalla marca como nuevo lo mismo que avisa el job.
    assert casan[0]["primera_extraccion"] == "2026-06-01T00:00:00+00:00"
    assert count_matches(regla) == len(esperadas)
    assert count_matches_bounded([regla]) == [len(esperadas)]
    # El job de alertas usa `matches_since`: se comprueba aparte, no por delegación.
    assert sorted(r["id_externo"] for r in matches_since(regla, "2025-12-31")) == esperadas


def test_lo_que_llega_tarde_no_se_queda_detras_del_corte(corpus):
    """Por fecha de publicación salía la última, y con un tope no llegaba a la pantalla."""
    sembrar_licitacion(
        "TARDE",
        "Publicada antes y cargada hoy",
        fecha_publicacion="2025-12-01",
        fecha_limite="2999-12-31",
        primera_extraccion="2026-06-02T00:00:00+00:00",
    )
    sembrar_licitacion(
        "RECIENTE",
        "Publicada después de todas",
        fecha_publicacion="2026-06-03",
        fecha_limite="2999-12-31",
        primera_extraccion=None,
    )
    primeras = list_matches(WatchlistRule(), limit=2)
    assert [r["id_externo"] for r in primeras] == ["RECIENTE", "TARDE"]


@pytest.mark.parametrize(
    ("desde", "esperadas"),
    [
        ("2026-06-01", ["L1", "L3"]),  # el job pasa el día
        # Con el instante exacto se ve la igualdad, que un día suelto, comparado
        # como texto, no distingue.
        ("2026-06-01T00:00:00+00:00", ["L1", "L3"]),
        ("2026-06-01T00:00:01+00:00", []),
        ("2026-06-02", []),
    ],
)
def test_matches_since_corta_por_cuando_entro_e_incluye_el_corte(corpus, desde, esperadas):
    """Con ``>``, lo que entró justo en el corte quedaba fuera para siempre."""
    filas = matches_since(WatchlistRule(keyword="sap"), desde)
    assert sorted(r["id_externo"] for r in filas) == esperadas


def test_count_matches_bounded_satura_en_el_tope(corpus, monkeypatch):
    """Por encima del techo se queda en el tope (la UI lo pinta «999+»)."""
    monkeypatch.setattr(watchlist_rules_repo, "MATCH_COUNT_CAP", 2)
    assert count_matches_bounded([WatchlistRule(), WatchlistRule(cpv="45")]) == [2, 1]


def test_el_indice_de_lo_abierto_sin_plazo_filtra_por_los_mismos_estados(tmp_db):
    """Con otra lista, Postgres deja de usarlo y cada recuento vuelve a leer el histórico."""
    with connect_read() as c:
        definicion = c.execute(
            "SELECT pg_get_indexdef('idx_lic_abiertas_sin_plazo'::regclass)"
        ).fetchone()[0]
    assert tuple(re.findall(r"'([A-Z]+)'::text", definicion)) == ESTADOS_CERRADOS


def test_count_matches_bounded_lista_vacia_no_pide_conexion(monkeypatch):
    def _no_deberia_abrirse() -> None:
        raise AssertionError("sin reglas no se pide conexión al pool")

    monkeypatch.setattr(watchlist_rules_repo, "connect_read", _no_deberia_abrirse)
    assert count_matches_bounded([]) == []
