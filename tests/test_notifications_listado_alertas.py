"""``db.notifications.listar_alertas``: la lista completa de la campana.

Es la lectura de «Ver todas»: lo que el canal ``in_app`` dejó en
``user_notifications`` para una persona en una organización, paginado y con
filtro leído/no leído. Lo que se fija aquí:

- el filtro ``sin_leer``/``leidas``/``todas`` y el total de cada uno;
- ``sin_leer`` cuenta las no leídas aunque el filtro pida otra cosa (es el
  número del distintivo, no el de la página);
- el orden cronológico estable: marcar una como leída no la mueve de página;
- la frontera de persona y de organización.
"""

from __future__ import annotations

import pytest


@pytest.fixture()
def organizaciones(tmp_db) -> tuple[int, int]:
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    duena = create_user(
        email="campana-owner@example.test", password_hash="x"
    )  # pragma: allowlist secret
    repo = OrganizationRepository()
    una = int(repo.create_organization("Equipo campana", duena)["id"])
    otra = int(repo.create_organization("Otro equipo", duena)["id"])
    return una, otra


def _persona(nombre: str) -> int:
    """``users.id`` de ``nombre``, creándolo si falta: la bandeja se lee por id."""
    from db.users import create_user, get_user_by_email

    email = f"{nombre}@campana.test"
    existente = get_user_by_email(email)
    if existente is not None:
        return int(existente["id"])
    return create_user(email=email, password_hash="x")  # pragma: allowlist secret


def _aviso(user_id: int, org: int, n: int, *, leida: bool = False) -> int:
    from db.database import connect
    from db.notifications import insert_user_notification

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
    with connect() as c:
        fila = c.execute(
            "SELECT id FROM user_notifications WHERE type = %s AND user_id = %s",
            (f"rule_match:{n}", user_id),
        ).fetchone()
        assert fila is not None
        if leida:
            c.execute(
                "UPDATE user_notifications SET read_at = %s WHERE id = %s",
                ("2026-10-20T10:00:00+00:00", fila[0]),
            )
    return int(fila[0])


def test_filtra_por_leidas_y_cuenta_cada_universo(organizaciones):
    from db.notifications import listar_alertas

    org, _ = organizaciones
    ana = _persona("ana")
    for n in (1, 2, 3):
        _aviso(ana, org, n)
    for n in (4, 5):
        _aviso(ana, org, n, leida=True)

    todas = listar_alertas(org, user_id=ana, estado="todas", limit=10, offset=0)
    assert todas["total"] == 5
    assert todas["sin_leer"] == 3
    # Cronológico, lo más reciente arriba.
    assert [a["title"] for a in todas["items"]] == [f"Aviso {n}" for n in (5, 4, 3, 2, 1)]

    sin_leer = listar_alertas(org, user_id=ana, estado="sin_leer", limit=10, offset=0)
    assert sin_leer["total"] == 3
    assert {a["title"] for a in sin_leer["items"]} == {"Aviso 1", "Aviso 2", "Aviso 3"}
    assert all(a["read_at"] is None for a in sin_leer["items"])

    leidas = listar_alertas(org, user_id=ana, estado="leidas", limit=10, offset=0)
    assert leidas["total"] == 2
    # El distintivo no depende del filtro.
    assert leidas["sin_leer"] == 3


def test_pagina_sin_saltos_aunque_cambie_el_estado_de_lectura(organizaciones):
    from db.notifications import listar_alertas, marcar_alertas_leidas

    org, _ = organizaciones
    ana = _persona("ana")
    ids = {n: _aviso(ana, org, n) for n in range(1, 6)}

    primera = listar_alertas(org, user_id=ana, estado="todas", limit=2, offset=0)
    assert [a["title"] for a in primera["items"]] == ["Aviso 5", "Aviso 4"]

    # Abrir uno de la primera página no reordena: la segunda sigue donde estaba.
    marcar_alertas_leidas([ids[5]], org, user_id=ana)
    segunda = listar_alertas(org, user_id=ana, estado="todas", limit=2, offset=2)
    assert [a["title"] for a in segunda["items"]] == ["Aviso 3", "Aviso 2"]
    assert segunda["total"] == 5
    assert segunda["sin_leer"] == 4


def test_no_mezcla_personas_ni_organizaciones(organizaciones):
    from db.notifications import listar_alertas

    org, otra = organizaciones
    ana = _persona("ana")
    _aviso(ana, org, 1)
    _aviso(_persona("bea"), org, 2)
    _aviso(ana, otra, 3)

    pagina = listar_alertas(org, user_id=ana, estado="todas", limit=10, offset=0)
    assert [a["title"] for a in pagina["items"]] == ["Aviso 1"]
    assert pagina["total"] == 1
    assert pagina["sin_leer"] == 1


@pytest.mark.parametrize("con_organizacion", [True, False])
def test_marcar_por_id_no_toca_el_aviso_de_otra_persona_del_equipo(
    organizaciones, con_organizacion
):
    """Los ids llegan del cliente: marcar el ajeno haría desaparecer un aviso que nadie leyó."""
    from db.notifications import contar_alertas_sin_leer, marcar_alertas_leidas

    org, _ = organizaciones
    ana, bea = _persona("ana"), _persona("bea")
    ids = [_aviso(ana, org, 1), _aviso(bea, org, 2)]

    marcar_alertas_leidas(ids, org if con_organizacion else None, user_id=ana)

    assert contar_alertas_sin_leer(org, user_id=ana) == 0
    assert contar_alertas_sin_leer(org, user_id=bea) == 1


def test_trae_la_oportunidad_del_expediente_si_existe(organizaciones):
    """Mismo enlace que la vista previa: a la ficha de la oportunidad."""
    from db.database import connect
    from db.notifications import listar_alertas

    org, _ = organizaciones
    ana = _persona("ana")
    _aviso(ana, org, 7)
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) VALUES (%s, %s, %s)",
            ("EXP-7", "Expediente siete", "2026-10-01"),
        )
        fila = c.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, status, created_at, "
            " updated_at) VALUES (%s, %s, 'identified', '2026-10-01', '2026-10-01') RETURNING id",
            (org, "EXP-7"),
        ).fetchone()
    assert fila is not None

    (alerta,) = listar_alertas(org, user_id=ana, estado="todas", limit=10, offset=0)["items"]
    assert alerta["pursuit_id"] == int(fila[0])


def test_expediente_con_dos_oportunidades_no_duplica_la_alerta(organizaciones):
    """Dos lotes del mismo expediente son dos pursuits (v110): la alerta sale una vez."""
    from db.database import connect
    from db.notifications import alertas_de_usuario, listar_alertas

    org, _ = organizaciones
    ana = _persona("ana")
    _aviso(ana, org, 8)
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) VALUES (%s, %s, %s)",
            ("EXP-8", "Expediente ocho", "2026-10-01"),
        )
        ids = [
            c.execute(
                "INSERT INTO pursuits (organization_id, licitacion_id, lote_numero, status, "
                " created_at, updated_at) VALUES (%s, 'EXP-8', %s, 'identified', "
                " '2026-10-01', '2026-10-01') RETURNING id",
                (org, lote),
            ).fetchone()[0]
            for lote in ("1", "2")
        ]

    pagina = listar_alertas(org, user_id=ana, estado="todas", limit=10, offset=0)
    assert len(pagina["items"]) == pagina["total"] == 1
    assert pagina["items"][0]["pursuit_id"] == min(ids)
    (alerta,) = alertas_de_usuario(organization_id=org, user_id=ana)
    assert alerta["pursuit_id"] == min(ids)


def test_una_alerta_sin_id_es_de_quien_tiene_hoy_su_correo(organizaciones):
    """La mitad legacy (ADR-030): una alerta que el backfill no resolvió se
    lee por la clave del correo **actual**, que calcula la base."""
    from db.notifications import insert_user_notification, listar_alertas
    from shared.identity import user_key_from_email

    org, _ = organizaciones
    uid = _persona("dual")
    clave = user_key_from_email("dual@campana.test", uid)
    assert insert_user_notification(
        user_key=clave,
        type_="rule_match:1",
        title="Aviso sin id",
        body=None,
        licitacion_id="EXP-1",
        organization_id=org,
    )

    assert listar_alertas(org, user_id=uid, estado="todas", limit=10, offset=0)["total"] == 1
    otra = _persona("otra")
    assert listar_alertas(org, user_id=otra, estado="todas", limit=10, offset=0)["total"] == 0


def test_varias_alertas_en_una_conexion_son_idempotentes(organizaciones):
    """``insert_user_notifications`` (el job de reglas): cuenta solo lo que inserta.

    Se escribe por clave (un favorito sin ``user_id``) y se lee por el id de
    quien tiene hoy ese correo.
    """
    from db.notifications import insert_user_notifications, listar_alertas
    from shared.identity import user_key_from_email

    una, _ = organizaciones
    uid = _persona("k1")
    filas = [("EXP-1", "uno"), ("EXP-2", None)]
    comunes = {
        "type_": "rule_match",
        "title": "Regla",
        "organization_id": una,
        "user_key": user_key_from_email("k1@campana.test", uid),
    }

    assert insert_user_notifications(filas=filas, **comunes) == 2
    assert insert_user_notifications(filas=[*filas, ("EXP-3", "tres")], **comunes) == 1
    assert insert_user_notifications(filas=[], **comunes) == 0
    assert listar_alertas(una, user_id=uid)["total"] == 3


def test_agrupadas_un_disparo_de_regla_es_una_entrada(organizaciones):
    """Cada disparo se lee, cuenta y pagina como uno; lo que no es de regla no se junta."""
    from db.notifications import insert_user_notifications, listar_alertas, marcar_alertas_leidas

    org, _ = organizaciones
    ana = _persona("ana")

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
        _aviso(ana, org, n)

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
