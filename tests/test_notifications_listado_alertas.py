"""``db.notifications.listar_alertas``: la lista completa de la campana («Ver todas»)."""

from __future__ import annotations

from typing import Any

import pytest

from db.notifications import (
    alertas_de_usuario,
    contar_alertas_sin_leer,
    insert_user_notification,
    insert_user_notifications,
    listar_alertas,
    marcar_alertas_leidas,
)
from shared.identity import user_key_from_email
from tests.usuarios import crear_organizacion, crear_usuario


@pytest.fixture()
def org(tmp_db) -> int:
    return crear_organizacion("equipo-campana")


@pytest.fixture()
def ana(tmp_db) -> int:
    return crear_usuario("ana@campana.test")


def _aviso(db: Any, user_id: int, org: int, n: int, *, leida: bool = False) -> int:
    assert insert_user_notification(
        user_id=user_id,
        type_=f"rule_match:{n}",
        title=f"Aviso {n}",
        body=None,
        licitacion_id=f"EXP-{n}",
        organization_id=org,
        # Marcas fijas: el orden no puede depender de la velocidad del test.
        created_at=f"2026-10-{n:02d}T09:00:00+00:00",
    )
    with db.connect() as c:
        return int(
            c.execute(
                "UPDATE user_notifications SET read_at = %s WHERE type = %s AND user_id = %s "
                "RETURNING id",
                ("2026-10-20T10:00:00+00:00" if leida else None, f"rule_match:{n}", user_id),
            ).fetchone()[0]
        )


def _oportunidad(db: Any, org: int, n: int, lote: str | None = None) -> int:
    with db.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) "
            "VALUES (%s, 'Expediente', '2026-10-01') ON CONFLICT DO NOTHING",
            (f"EXP-{n}",),
        )
        return int(
            c.execute(
                "INSERT INTO pursuits (organization_id, licitacion_id, lote_numero, status, "
                "created_at, updated_at) "
                "VALUES (%s, %s, %s, 'identified', '2026-10-01', '2026-10-01') RETURNING id",
                (org, f"EXP-{n}", lote),
            ).fetchone()[0]
        )


def _titulos(pagina: Any) -> list[str]:
    return [alerta["title"] for alerta in pagina["items"]]


def test_filtra_por_leidas_y_cuenta_cada_universo(db, org, ana):
    for n in range(1, 6):
        _aviso(db, ana, org, n, leida=n > 3)

    todas = listar_alertas(org, user_id=ana, estado="todas", limit=10, offset=0)
    assert (todas["total"], todas["sin_leer"]) == (5, 3)
    # Cronológico, lo más reciente arriba.
    assert _titulos(todas) == [f"Aviso {n}" for n in (5, 4, 3, 2, 1)]

    sin_leer = listar_alertas(org, user_id=ana, estado="sin_leer", limit=10, offset=0)
    assert sin_leer["total"] == 3
    assert set(_titulos(sin_leer)) == {"Aviso 1", "Aviso 2", "Aviso 3"}
    assert all(a["read_at"] is None for a in sin_leer["items"])

    leidas = listar_alertas(org, user_id=ana, estado="leidas", limit=10, offset=0)
    # `sin_leer` es el número del distintivo: no depende del filtro.
    assert (leidas["total"], leidas["sin_leer"]) == (2, 3)


def test_pagina_sin_saltos_aunque_cambie_el_estado_de_lectura(db, org, ana):
    ids = {n: _aviso(db, ana, org, n) for n in range(1, 6)}

    primera = listar_alertas(org, user_id=ana, estado="todas", limit=2, offset=0)
    assert _titulos(primera) == ["Aviso 5", "Aviso 4"]

    # Abrir uno de la primera página no reordena: la segunda sigue donde estaba.
    marcar_alertas_leidas([ids[5]], org, user_id=ana)
    segunda = listar_alertas(org, user_id=ana, estado="todas", limit=2, offset=2)
    assert _titulos(segunda) == ["Aviso 3", "Aviso 2"]
    assert (segunda["total"], segunda["sin_leer"]) == (5, 4)


def test_no_mezcla_personas_ni_organizaciones(db, org, ana):
    _aviso(db, ana, org, 1)
    _aviso(db, crear_usuario("bea@campana.test"), org, 2)
    _aviso(db, ana, crear_organizacion("otro-equipo"), 3)

    pagina = listar_alertas(org, user_id=ana, estado="todas", limit=10, offset=0)
    assert _titulos(pagina) == ["Aviso 1"]
    assert (pagina["total"], pagina["sin_leer"]) == (1, 1)


@pytest.mark.parametrize("con_organizacion", [True, False])
def test_marcar_por_id_no_toca_el_aviso_de_otra_persona_del_equipo(db, org, ana, con_organizacion):
    """Los ids llegan del cliente: marcar el ajeno haría desaparecer un aviso que nadie leyó."""
    bea = crear_usuario("bea@campana.test")
    ids = [_aviso(db, ana, org, 1), _aviso(db, bea, org, 2)]

    marcar_alertas_leidas(ids, org if con_organizacion else None, user_id=ana)

    assert contar_alertas_sin_leer(org, user_id=ana) == 0
    assert contar_alertas_sin_leer(org, user_id=bea) == 1


@pytest.mark.parametrize("lotes", [[None], ["1", "2"]], ids=["una", "una por lote"])
def test_trae_la_oportunidad_del_expediente_sin_duplicar_la_alerta(db, org, ana, lotes):
    """Mismo enlace que la vista previa. Dos lotes del mismo expediente son dos pursuits."""
    _aviso(db, ana, org, 7)
    primera = min([_oportunidad(db, org, 7, lote) for lote in lotes])

    pagina = listar_alertas(org, user_id=ana, estado="todas", limit=10, offset=0)
    assert pagina["total"] == 1
    assert [a["pursuit_id"] for a in pagina["items"]] == [primera]
    vista_previa = alertas_de_usuario(organization_id=org, user_id=ana)
    assert [a["pursuit_id"] for a in vista_previa] == [primera]


def test_una_alerta_sin_id_es_de_quien_tiene_hoy_su_correo(org, ana):
    """La mitad legacy (ADR-030): una alerta que el backfill no resolvió se
    lee por la clave del correo **actual**, que calcula la base."""
    assert insert_user_notification(
        user_key=user_key_from_email("ana@campana.test", ana),
        type_="rule_match:1",
        title="Aviso sin id",
        body=None,
        licitacion_id="EXP-1",
        organization_id=org,
    )

    assert listar_alertas(org, user_id=ana, estado="todas", limit=10, offset=0)["total"] == 1
    otra = crear_usuario("otra@campana.test")
    assert listar_alertas(org, user_id=otra, estado="todas", limit=10, offset=0)["total"] == 0


def test_varias_alertas_en_una_conexion_son_idempotentes(org, ana):
    """``insert_user_notifications`` (el job de reglas): cuenta solo lo que inserta."""
    filas = [("EXP-1", "uno"), ("EXP-2", None)]
    comunes = {
        "type_": "rule_match",
        "title": "Regla",
        "organization_id": org,
        "user_key": user_key_from_email("ana@campana.test", ana),
    }

    assert insert_user_notifications(filas=filas, **comunes) == 2
    assert insert_user_notifications(filas=[*filas, ("EXP-3", "tres")], **comunes) == 1
    assert insert_user_notifications(filas=[], **comunes) == 0
    assert listar_alertas(org, user_id=ana)["total"] == 3


def test_agrupadas_un_disparo_de_regla_es_una_entrada(db, org, ana):
    """Cada disparo se lee, cuenta y pagina como uno; lo que no es de regla no se junta."""

    def _disparo(titulo: str, dia: int, *expedientes: str) -> None:
        insert_user_notifications(
            type_="rule_match",
            title=titulo,
            filas=[(e, f"Título {e}") for e in expedientes],
            organization_id=org,
            user_id=ana,
            created_at=f"2026-11-{dia:02d}T09:00:00+00:00",
        )

    _disparo("2 para «SAP»", 1, "A", "B")
    _disparo("2 para «SAP»", 2, "C", "D")  # mismo título, otro día
    _disparo("1 para «ERP»", 2, "E")  # misma hora, otra regla
    for n in (3, 4):
        _aviso(db, ana, org, n)

    pagina = listar_alertas(org, user_id=ana, agrupadas=True)
    assert pagina["total"] == pagina["sin_leer"] == 5
    assert sorted(len(a["ids"]) for a in pagina["items"]) == [1, 1, 1, 2, 2]
    grupo = next(a for a in pagina["items"] if a["created_at"].startswith("2026-11-01"))
    # Habla de la primera del disparo, que es la publicada más tarde.
    assert (grupo["id"], grupo["licitacion_id"]) == (min(grupo["ids"]), "A")

    # A medio leer sigue sin leer, y la segunda página no repite ni salta.
    marcar_alertas_leidas(grupo["ids"][:1], org, user_id=ana)
    assert listar_alertas(org, user_id=ana, agrupadas=True)["sin_leer"] == 5
    marcar_alertas_leidas(grupo["ids"], org, user_id=ana)
    leidas = listar_alertas(org, user_id=ana, estado="leidas", agrupadas=True)
    assert [a["id"] for a in leidas["items"]] == [grupo["id"]]
    assert (leidas["total"], leidas["sin_leer"]) == (1, 4)
    vistos = [
        a["id"]
        for desde in range(0, 6, 2)
        for a in listar_alertas(org, user_id=ana, limit=2, offset=desde, agrupadas=True)["items"]
    ]
    assert vistos == [a["id"] for a in pagina["items"]]

    # Sin pedirlo, la bandeja sigue siendo una fila por licitación.
    sueltas = listar_alertas(org, user_id=ana)
    assert sueltas["total"] == 7
    assert all(a["ids"] == [a["id"]] for a in sueltas["items"])
