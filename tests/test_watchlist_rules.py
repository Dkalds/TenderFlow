"""Tests del CRUD de reglas de watchlist por criterio (services/watchlist_rules).

Cubre persistencia server-side, aislamiento por usuario y toggle activo/pausado.
El matching y el job de alertas se testean en increments posteriores.
"""

from __future__ import annotations

import pytest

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


@pytest.fixture()
def db(tmp_db):
    db_mod, _ = tmp_db
    return db_mod


def _usuario(nombre: str) -> int:
    """Usuario real: las reglas se identifican por ``user_id`` (v181)."""
    from db.users import create_user

    return create_user(
        email=f"{nombre}@example.test",
        password_hash="test-hash",  # pragma: allowlist secret -- literal de test
        display_name=nombre,
    )


def test_create_and_list_roundtrip(db):
    a = _usuario("user-a")
    rid = create_rule(a, WatchlistRule(nombre="SAP Madrid", keyword="SAP", ccaa="Madrid"))
    assert rid > 0

    rules = list_rules(a)
    assert len(rules) == 1
    assert rules[0].id == rid
    assert rules[0].nombre == "SAP Madrid"
    assert rules[0].keyword == "SAP"
    assert rules[0].ccaa == "Madrid"
    assert rules[0].frequency == "daily"  # default
    assert rules[0].active is True


def test_list_aislado_por_usuario(db):
    a, b = _usuario("user-a"), _usuario("user-b")
    create_rule(a, WatchlistRule(keyword="SAP"))
    create_rule(b, WatchlistRule(keyword="Oracle"))

    assert [r.keyword for r in list_rules(a)] == ["SAP"]
    assert [r.keyword for r in list_rules(b)] == ["Oracle"]


def test_update_modifica_campos(db):
    a = _usuario("user-a")
    rid = create_rule(a, WatchlistRule(keyword="SAP", min_importe=1000.0))
    ok = update_rule(
        a,
        rid,
        WatchlistRule(
            keyword="SAP S/4HANA",
            cpv="72000000",
            min_importe=5000.0,
            frequency="weekly",
        ),
    )
    assert ok is True

    rule = list_rules(a)[0]
    assert rule.keyword == "SAP S/4HANA"
    assert rule.cpv == "72000000"
    assert rule.min_importe == pytest.approx(5000.0)
    assert rule.frequency == "weekly"


def test_update_de_otro_usuario_no_aplica(db):
    a, b = _usuario("user-a"), _usuario("user-b")
    rid = create_rule(a, WatchlistRule(keyword="SAP"))
    ok = update_rule(b, rid, WatchlistRule(keyword="HACKED"))
    assert ok is False
    assert list_rules(a)[0].keyword == "SAP"


def test_delete_remueve_solo_la_propia(db):
    a, b = _usuario("user-a"), _usuario("user-b")
    rid = create_rule(a, WatchlistRule(keyword="SAP"))
    assert delete_rule(b, rid) is False  # no es del user-b
    assert len(list_rules(a)) == 1
    assert delete_rule(a, rid) is True
    assert list_rules(a) == []


# ── matching sobre el dataset ─────────────────────────────────────────────────


def _insert_lic(c, lic_id, *, titulo="Lic", descripcion=None, cpv=None, importe=None, ccaa=None):
    c.execute(
        "INSERT INTO licitaciones "
        "(id_externo, titulo, descripcion, cpv, importe, ccaa, fuente, "
        " fecha_publicacion, fecha_limite, fecha_extraccion) "
        "VALUES (%s, %s, %s, %s, %s, %s, 'placsp', '2026-01-01', '2999-12-31', CURRENT_TIMESTAMP)",
        (lic_id, titulo, descripcion, cpv, importe, ccaa),
    )


def _seed_licitaciones():
    from db.database import connect

    with connect() as c:
        _insert_lic(
            c,
            "L1",
            titulo="Implantación SAP S/4HANA",
            cpv="72000000",
            importe=100_000.0,
            ccaa="Madrid",
        )
        _insert_lic(
            c,
            "L2",
            titulo="Mantenimiento Oracle",
            cpv="72500000",
            importe=5_000.0,
            ccaa="Madrid",
        )
        _insert_lic(
            c,
            "L3",
            titulo="Obras varias",
            descripcion="incluye módulo SAP",
            cpv="45000000",
            importe=2_000_000.0,
            ccaa="Cataluña",
        )


def test_cada_filtro_de_la_regla_cuenta_lo_suyo(db):
    """Una sola siembra para todos los filtros: solo leen.

    La caja de la keyword importa porque el corpus escribe los acrónimos en
    mayúsculas ("SAP", "ERP") y el usuario los teclea como le sale. Con ``LIKE``
    (sensible a caja en Postgres) una regla "sap" devolvía 0 sin error ni log:
    badge a 0, pestaña vacía y —lo caro— el job de alertas mudo, porque
    ``matches_since`` comparte el predicado.
    """
    _seed_licitaciones()
    casos: list[tuple[str, WatchlistRule, int]] = [
        # CPV deja de ser control muerto: prefijo "72" → L1 y L2 (no L3 con 45).
        ("cpv 72", WatchlistRule(cpv="72"), 2),
        ("cpv 45", WatchlistRule(cpv="45"), 1),
        # min_importe no se pierde tras un top-20 cliente: 50k deja fuera a L2 (5k).
        ("importe", WatchlistRule(min_importe=50_000.0), 2),
        ("ccaa", WatchlistRule(ccaa="Cataluña"), 1),
        # keyword SAP + cpv 72 → solo L1 (L3 tiene SAP pero cpv 45).
        ("keyword y cpv", WatchlistRule(keyword="SAP", cpv="72"), 1),
        # "SAP" está en el título de L1 y en la descripción de L3, en cualquier caja.
        *((k, WatchlistRule(keyword=k), 2) for k in ("sap", "SAP", "Sap", "sAp")),
        # "módulo SAP" vive solo en la descripción de L3; el OR de descripción
        # también tiene que ser insensible, no solo el del título.
        ("solo en la descripción", WatchlistRule(keyword="módulo sap"), 1),
    ]

    contados = {nombre: count_matches(regla) for nombre, regla, _ in casos}
    assert contados == {nombre: esperado for nombre, _, esperado in casos}


def test_list_matches_devuelve_campos(db):
    _seed_licitaciones()
    rows = list_matches(WatchlistRule(cpv="72"))
    assert {r["id_externo"] for r in rows} == {"L1", "L2"}
    assert "titulo" in rows[0]
    assert "importe" in rows[0]


# ── corte temporal del job de alertas ─────────────────────────────────────────


@pytest.mark.parametrize("keyword", ["sap", "SAP"])
def test_matches_since_ignora_la_caja(db, keyword):
    """El job de alertas usa ``matches_since``: si la caja lo silencia, no
    dispara nunca. Se comprueba aparte del conteo, no por delegación."""
    _seed_licitaciones()
    rows = matches_since(WatchlistRule(keyword=keyword), "2025-12-31")
    assert {r["id_externo"] for r in rows} == {"L1", "L3"}


def test_matches_since_respeta_el_corte_temporal_con_caja_cruzada(db):
    _seed_licitaciones()
    # El corte es por cuándo entró en la base, y todo el seed entra hoy: uno
    # posterior no devuelve nada aunque la keyword case en minúsculas. Hasta
    # 2026-12 se medía con la fecha de publicación (2026-01-01), que dejaba sin
    # avisar lo que llega tarde y sigue en plazo.
    assert matches_since(WatchlistRule(keyword="sap"), "2999-01-01") == []


def test_matches_since_incluye_el_dia_del_corte(db):
    """El corte es inclusivo, y de eso depende que el job de alertas dispare.

    Con ``>`` una licitación que entró justo en el corte quedaba fuera para
    siempre, porque la ventana solo avanza. La deduplicación la hace el
    anti-join contra ``user_notifications``, no esta desigualdad.
    """
    from db.database import connect

    with connect() as c:
        for lic_id, entro in (
            ("EN-EL-CORTE", "2026-03-10T00:00:00+00:00"),
            ("UN-SEGUNDO-ANTES", "2026-03-09T23:59:59+00:00"),
        ):
            _insert_lic(c, lic_id, titulo="Soporte SAP")
            c.execute(
                "UPDATE licitaciones SET primera_extraccion = %s WHERE id_externo = %s",
                (entro, lic_id),
            )

    # El job pasa el día; con el instante exacto se ve la igualdad, que comparada
    # como texto un día suelto no distingue.
    for desde in ("2026-03-10", "2026-03-10T00:00:00+00:00"):
        rows = matches_since(WatchlistRule(keyword="sap"), desde)
        assert [r["id_externo"] for r in rows] == ["EN-EL-CORTE"], desde


# ── conteo acotado del listado ────────────────────────────────────────────────


def test_count_matches_bounded_coincide_con_el_exacto_bajo_el_tope(db):
    _seed_licitaciones()
    reglas = [WatchlistRule(keyword="sap"), WatchlistRule(cpv="72"), WatchlistRule()]
    assert count_matches_bounded(reglas) == [2, 2, 3]


def test_count_matches_bounded_satura_en_el_tope(db, monkeypatch):
    """Por encima del techo el número deja de ser exacto y se queda en el tope
    (la UI lo pinta «999+»). Se baja el tope en vez de sembrar 1.000 filas."""
    _seed_licitaciones()
    monkeypatch.setattr(watchlist_rules_repo, "MATCH_COUNT_CAP", 2)
    assert count_matches_bounded([WatchlistRule()]) == [2]  # hay 3, se corta en 2


def test_count_matches_bounded_lista_vacia_no_pide_conexion(monkeypatch):
    def _no_deberia_abrirse() -> None:
        raise AssertionError("sin reglas no se pide conexión al pool")

    monkeypatch.setattr(watchlist_rules_repo, "connect_read", _no_deberia_abrirse)
    assert count_matches_bounded([]) == []
