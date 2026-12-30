"""ADR-030 fase 3: alertas, lecturas, preferencias, vistas y seguimientos son de un ``user_id``.

Lo garantizan los índices únicos parciales de la base. Una fila sin id sigue
valiendo por la clave de su correo (``clave_legada_de_usuario``).
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest

from db.database import connect, now_utc_iso
from shared.identity import user_key_from_email
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario, crear_usuario_con_organizacion

_CORREO = "persona@identidad.test"


@pytest.fixture()
def persona(tmp_db: Any) -> tuple[int, int, str]:
    """``(user_id, organization_id, clave legada)``."""
    user_id, org = crear_usuario_con_organizacion(_CORREO)
    return user_id, org, user_key_from_email(_CORREO, user_id)


def _filas(tabla: str, columnas: str, user_id: int) -> list[tuple[Any, ...]]:
    with connect() as c:
        return [
            tuple(f)
            for f in c.execute(
                f"SELECT user_key, {columnas} FROM {tabla} WHERE user_id = %s ORDER BY id",  # noqa: S608 -- literales del test
                (user_id,),
            ).fetchall()
        ]


def _alerta(org: int, **extra: Any) -> bool:
    from db.notifications import insert_user_notification

    base = {"type_": "deadline_7", "title": "Plazo", "body": None, "licitacion_id": "LIC-1"}
    return insert_user_notification(**{**base, "organization_id": org, **extra})


@pytest.mark.parametrize(
    "email", ["simple@example.com", "MixedCase@Example.COM", "  con.espacios@example.com  ", None]
)
def test_la_funcion_da_la_clave_de_python(tmp_db: Any, email: str | None) -> None:
    with connect() as c:
        user_id = int(
            c.execute(
                "INSERT INTO users (email, password_hash, created_at) "
                "VALUES (%s, 'h', %s) RETURNING id",
                (email, now_utc_iso()),
            ).fetchone()[0]
        )
        clave, sin_usuario = c.execute(
            "SELECT clave_legada_de_usuario(%s), clave_legada_de_usuario(%s)",
            (user_id, user_id + 1000),
        ).fetchone()
    assert clave == user_key_from_email(email, user_id)
    assert sin_usuario is None


# ── Alertas ─────────────────────────────────────────────────────────────────


def test_con_user_id_la_alerta_nace_sin_clave_y_la_base_impide_el_duplicado(
    persona: tuple[int, int, str],
) -> None:
    user_id, org, _ = persona

    assert _alerta(org, user_id=user_id, user_key="clave-vieja") is True
    assert _alerta(org, user_id=user_id, user_key="clave-nueva") is False
    assert _alerta(org, user_id=user_id) is False
    # Otro tipo u otro expediente sí son alertas distintas.
    assert _alerta(org, user_id=user_id, type_="deadline_1") is True
    assert _alerta(org, user_id=user_id, licitacion_id="LIC-2") is True

    assert _filas("user_notifications", "licitacion_id, type", user_id) == [
        (None, "LIC-1", "deadline_7"),
        (None, "LIC-1", "deadline_1"),
        (None, "LIC-2", "deadline_7"),
    ]


def test_una_fila_antigua_con_clave_e_id_frena_a_la_nueva(persona: tuple[int, int, str]) -> None:
    from db.notifications import mark_read

    user_id, org, _ = persona
    with connect() as c:
        c.execute(
            "INSERT INTO user_notifications "
            "(user_key, user_id, created_at, type, title, licitacion_id, organization_id) "
            "VALUES ('k-fase2', %s, %s, 'deadline_7', 'Plazo', 'LIC-1', %s)",
            (user_id, now_utc_iso(), org),
        )
        c.execute(
            "INSERT INTO notification_reads (user_key, user_id, notification_id, read_at) "
            "VALUES ('k-fase2', %s, 'LIC-1', %s)",
            (user_id, now_utc_iso()),
        )

    assert _alerta(org, user_id=user_id) is False
    mark_read("LIC-1", user_id=user_id)

    assert _filas("user_notifications", "licitacion_id", user_id) == [("k-fase2", "LIC-1")]
    assert _filas("notification_reads", "notification_id", user_id) == [("k-fase2", "LIC-1")]


def test_una_alerta_sin_id_no_se_repite_y_es_de_quien_tiene_hoy_ese_correo(
    persona: tuple[int, int, str],
) -> None:
    from db.notifications import alertas_de_usuario

    user_id, org, clave = persona
    assert _alerta(org, user_key=clave) is True
    assert _alerta(org, user_key=clave) is False

    assert [a["licitacion_id"] for a in alertas_de_usuario(10, org, user_id=user_id)] == ["LIC-1"]
    assert alertas_de_usuario(10, org, user_id=crear_usuario("ajeno@identidad.test")) == []


def test_el_borrado_gdpr_se_lleva_la_alerta_sin_clave(persona: tuple[int, int, str]) -> None:
    from services.gdpr import anonymize_user_data, export_user_notifications

    user_id, org, _ = persona
    assert _alerta(org, user_id=user_id) is True

    assert [a["licitacion_id"] for a in export_user_notifications(user_id)] == ["LIC-1"]
    anonymize_user_data(user_key_from_email("despues@identidad.test", user_id), user_id=user_id)
    assert _filas("user_notifications", "licitacion_id", user_id) == []


def test_la_campana_lee_una_alerta_escrita_solo_con_user_id(
    persona: tuple[int, int, str],
) -> None:
    from db.notifications import (
        alertas_de_usuario,
        contar_alertas_sin_leer,
        listar_alertas,
        marcar_todas_alertas_leidas,
    )

    user_id, org, _ = persona
    otro = crear_usuario("otro@identidad.test")
    assert _alerta(org, user_id=user_id) is True

    assert [a["licitacion_id"] for a in alertas_de_usuario(10, org, user_id=user_id)] == ["LIC-1"]
    assert listar_alertas(org, user_id=user_id, estado="sin_leer")["total"] == 1
    assert contar_alertas_sin_leer(org, user_id=user_id) == 1
    assert alertas_de_usuario(10, org, user_id=otro) == []
    assert contar_alertas_sin_leer(org, user_id=otro) == 0

    marcar_todas_alertas_leidas(org, user_id=user_id)
    assert contar_alertas_sin_leer(org, user_id=user_id) == 0
    assert listar_alertas(org, user_id=user_id, estado="leidas")["total"] == 1


# ── Marcas de lectura, preferencias y vistas ────────────────────────────────


def test_leer_y_visitar_dos_veces_deja_una_fila_de_cada(persona: tuple[int, int, str]) -> None:
    from db.notifications import (
        MARCA_VISITA,
        get_last_seen_ts,
        get_unread_ids,
        marcar_visita,
        mark_read,
    )

    user_id, _, _ = persona
    mark_read("LIC-1", user_id=user_id)
    mark_read("LIC-1", user_id=user_id)
    primera = marcar_visita(user_id=user_id)
    segunda = marcar_visita(user_id=user_id)

    assert _filas("notification_reads", "notification_id", user_id) == [
        (None, "LIC-1"),
        (None, MARCA_VISITA),
    ]
    assert get_last_seen_ts(user_id=user_id) == segunda >= primera
    assert get_unread_ids(["LIC-1", "LIC-2"], user_id=user_id) == ["LIC-2"]


def test_una_marca_sin_id_se_lee_por_la_clave_del_correo_actual(
    persona: tuple[int, int, str],
) -> None:
    """Y no la de otro id que lleve la misma clave."""
    from db.notifications import get_last_seen_ts, get_unread_ids

    user_id, _, clave = persona
    otro = crear_usuario("otro@identidad.test")
    with connect() as c:
        c.execute(
            "INSERT INTO notification_reads (user_key, user_id, notification_id, read_at) VALUES "
            "(%s, NULL, 'LIC-1', '2026-11-01T10:00:00+00:00'), "
            "(%s, %s, 'LIC-2', '2026-11-02T10:00:00+00:00')",
            (clave, clave, otro),
        )

    assert get_unread_ids(["LIC-1", "LIC-2"], user_id=user_id) == ["LIC-2"]
    assert str(get_last_seen_ts(user_id=user_id)).startswith("2026-11-01")


def test_la_preferencia_del_id_gana_a_una_mas_reciente_sin_id(
    persona: tuple[int, int, str],
) -> None:
    """Se siembra por SQL: la app ya no tiene escritor de preferencias."""
    from services.notifications import modo_email_de

    user_id, _, clave = persona
    with connect() as c:
        c.execute(
            "INSERT INTO user_event_prefs (user_key, user_id, event_type, modo, updated_at) VALUES "
            "(NULL, %s, 'pursuit.assigned', 'daily', '2026-11-01T10:00:00+00:00'), "
            "(%s, NULL, 'pursuit.assigned', 'off', '2026-11-02T10:00:00+00:00')",
            (user_id, clave),
        )

    assert modo_email_de("pursuit.assigned", user_id=user_id) == "daily"


def test_guardar_una_vista_no_la_duplica_ni_choca_con_una_sin_id(
    persona: tuple[int, int, str],
) -> None:
    from db.saved_filters import list_saved_filters, save_filter

    user_id, org, clave = persona
    save_filter("Mi vista", '{"q":"a"}', org, user_id=user_id)
    save_filter("Mi vista", '{"q":"b"}', org, user_id=user_id)
    vistas = list_saved_filters(org, user_id=user_id)
    assert [(v["name"], v["filters_json"]) for v in vistas] == [("Mi vista", '{"q":"b"}')]

    # El UPDATE alcanza también la vista sin resolver y no puede adoptarla.
    with connect() as c:
        c.execute(
            "INSERT INTO saved_filters "
            "(user_key, name, filters_json, created_at, organization_id, visibility) "
            "VALUES (%s, 'Mi vista', '{}', %s, %s, 'private')",
            (clave, now_utc_iso(), org),
        )
    save_filter("Mi vista", '{"q":"c"}', org, user_id=user_id)
    assert _filas("saved_filters", "filters_json", user_id) == [(None, '{"q":"c"}')]


# ── Seguimientos ────────────────────────────────────────────────────────────


def test_un_correo_reutilizado_puede_seguir_lo_mismo_que_su_antiguo_dueno(
    persona: tuple[int, int, str],
) -> None:
    from db.repositories.watchlist import WatchlistRepository
    from db.watchlist_empresas import WatchlistEmpresaEntry, add_entry

    sembrar_licitacion("EXP-REUSO", "Servicio SAP")
    antigua, org_antigua, _ = persona
    with connect() as c:
        empresa_id = int(
            c.execute(
                "INSERT INTO empresas (nombre_canonico) VALUES ('ACME SL') RETURNING empresa_id"
            ).fetchone()[0]
        )

    def seguir(user_id: int, org: int) -> None:
        favorito = WatchlistRepository().add_item(user_id, "EXP-REUSO", org)
        assert favorito["user_id"] == user_id
        entrada = WatchlistEmpresaEntry(user_id=user_id, empresa_id=empresa_id, organization_id=org)
        assert add_entry(entrada) is not None

    seguir(antigua, org_antigua)
    with connect() as c:
        c.execute("UPDATE users SET email = 'otro@example.test' WHERE id = %s", (antigua,))
    # La cuenta nueva hereda la clave del correo y sigue lo mismo.
    nueva, org_nueva = crear_usuario_con_organizacion(_CORREO)
    seguir(nueva, org_nueva)

    with connect() as c:
        seguidores = c.execute(
            "SELECT user_id FROM follows WHERE target_type = 'licitacion' "
            "AND target_id = 'EXP-REUSO' ORDER BY user_id"
        ).fetchall()
    assert [int(f[0]) for f in seguidores] == sorted([antigua, nueva])


def test_el_descarte_guarda_la_clave_del_correo_de_entonces(persona: tuple[int, int, str]) -> None:
    from db import radar_dismissals

    user_id, _, clave = persona
    radar_dismissals.add("EXP-1", score=80, user_id=user_id)
    with connect() as c:
        c.execute("UPDATE users SET email = 'nuevo@identidad.test' WHERE id = %s", (user_id,))
    radar_dismissals.add("EXP-1", score=10, accion="silenciar", user_id=user_id)

    with connect() as c:
        filas = c.execute("SELECT user_key, score, accion FROM radar_dismissals").fetchall()
    assert [tuple(f) for f in filas] == [(clave, 80, "silenciar")]


def test_las_filas_sin_id_siguen_siendo_unicas_por_clave(tmp_db: Any) -> None:
    sembrar_licitacion("EXP-SIN-ID", "Servicio SAP")
    insertar = "INSERT INTO watchlist_items (user_key, id_externo) VALUES ('clave', 'EXP-SIN-ID')"
    with connect() as c:
        c.execute(insertar)
    with pytest.raises(psycopg.errors.UniqueViolation), connect() as c:
        c.execute(insertar)
