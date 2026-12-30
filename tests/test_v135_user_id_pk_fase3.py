"""v135 (ADR-030 fase 3): la PK de ``user_profiles`` y ``radar_dismissals`` es ``user_id``.

Lo que la migración promete sobre datos reales. ``tmp_db`` aplica ``alembic
upgrade head`` sobre una base vacía, así que el backfill y el ``RAISE`` se
ejercitan ejecutando el SQL público de la revisión sobre filas sembradas, igual
que hace ``tests/test_user_id_cambio_email_integration.py`` con v129.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_MIGRACION = "db.alembic.versions.v135_user_id_pk_fase3"


def _load() -> Any:
    return importlib.import_module(_MIGRACION)


def _crear_usuario(email: str) -> int:
    from db.database import connect, now_utc_iso

    with connect() as c:
        fila = c.execute(
            "INSERT INTO users (email, password_hash, created_at) VALUES (%s, 'h', %s) "
            "RETURNING id",
            (email, now_utc_iso()),
        ).fetchone()
    return int(fila[0])


def _organizacion_personal(user_id: int) -> int:
    from db.repositories.organizations import OrganizationRepository

    return int(OrganizationRepository().ensure_personal_organization(user_id)["id"])


def test_el_upsert_del_perfil_es_uno_por_usuario_y_no_escribe_clave(
    tmp_db: tuple[ModuleType, Path],
) -> None:
    from db.database import connect
    from db.repositories.user_profiles import get_user_profile, upsert_user_profile

    user_id = _crear_usuario("perfil@v135.test")
    organizacion = _organizacion_personal(user_id)

    upsert_user_profile({"importe_min": 1}, organizacion, user_id=user_id)
    upsert_user_profile({"importe_min": 2}, organizacion, user_id=user_id)

    with connect() as c:
        filas = c.execute(
            "SELECT user_key, importe_min FROM user_profiles WHERE user_id = %s", (user_id,)
        ).fetchall()
    assert [(f[0], f[1]) for f in filas] == [(None, 2)]
    perfil = get_user_profile(organizacion, user_id=user_id)
    assert perfil is not None and perfil["importe_min"] == 2


def test_el_descarte_es_uno_por_usuario_y_expediente(tmp_db: tuple[ModuleType, Path]) -> None:
    """Un cambio de correo entre dos descartes —dos claves distintas del mismo
    usuario— cae en la misma fila: lo impide la PK, no el repositorio."""
    from db import radar_dismissals
    from db.database import connect
    from shared.identity import user_key_from_email

    user_id = _crear_usuario("descarte@v135.test")
    radar_dismissals.add("EXP-1", score=80, user_id=user_id)
    with connect() as c:
        c.execute("UPDATE users SET email = 'nuevo@v135.test' WHERE id = %s", (user_id,))
    radar_dismissals.add("EXP-1", score=10, accion="silenciar", user_id=user_id)

    with connect() as c:
        filas = c.execute(
            "SELECT user_key, score, accion FROM radar_dismissals WHERE user_id = %s",
            (user_id,),
        ).fetchall()
    # La base calcula la clave con el correo de entonces, la misma que daba el
    # principal; no se reescribe, y el score es el de la primera vez (v93).
    clave_vieja = user_key_from_email("descarte@v135.test", user_id)
    assert [(f[0], f[1], f[2]) for f in filas] == [(clave_vieja, 80, "silenciar")]


def test_la_pk_vieja_sigue_casando_para_el_codigo_de_la_fase_2(
    tmp_db: tuple[ModuleType, Path],
) -> None:
    """El índice de transición: un ``ON CONFLICT (user_key)`` como el que hace
    el código anterior sigue siendo SQL válido sobre el schema nuevo."""
    from db.database import connect, now_utc_iso

    user_id = _crear_usuario("transicion@v135.test")
    organizacion = _organizacion_personal(user_id)
    sql = (
        "INSERT INTO user_profiles (user_key, user_id, updated_at, organization_id, visibility) "
        "VALUES (%s, %s, %s, %s, 'private') "
        "ON CONFLICT (user_key) DO UPDATE SET updated_at = excluded.updated_at"
    )
    with connect() as c:
        c.execute(sql, ("k-fase2", user_id, now_utc_iso(), organizacion))
        c.execute(sql, ("k-fase2", user_id, now_utc_iso(), organizacion))
        n = c.execute(
            "SELECT count(*) FROM user_profiles WHERE user_id = %s", (user_id,)
        ).fetchone()[0]
    assert n == 1


def test_una_fila_sin_user_id_ya_no_se_puede_escribir(tmp_db: tuple[ModuleType, Path]) -> None:
    import psycopg

    from db.database import connect, now_utc_iso

    with pytest.raises(psycopg.errors.NotNullViolation), connect() as c:
        c.execute(
            "INSERT INTO user_profiles (user_key, updated_at, visibility) "
            "VALUES ('huerfana', %s, 'private')",
            (now_utc_iso(),),
        )


def test_la_comprobacion_aborta_con_huerfanas(tmp_db: tuple[ModuleType, Path]) -> None:
    """El ``RAISE`` de la migración salta con una fila sin dueño resoluble.

    Sobre el schema ya migrado la columna es ``NOT NULL``, así que se prueba
    el bloque contra una tabla temporal con la misma forma: lo que importa es
    que el ``DO`` aborta, y que su mensaje lleva la consulta para revisarlas.
    """
    import psycopg

    from db.database import connect

    migracion = _load()
    with pytest.raises(psycopg.errors.RaiseException, match="sin user_id"), connect() as c:
        c.execute(
            "CREATE TEMPORARY TABLE v135_prueba (user_key TEXT, user_id INTEGER) ON COMMIT DROP"
        )
        c.execute("INSERT INTO v135_prueba VALUES ('sin-dueno', NULL)")
        c.execute(
            migracion._exigir_vacio(migracion.sql_huerfanas("v135_prueba"), "fila(s) sin user_id")
        )


def test_el_backfill_resuelve_por_la_clave_del_correo(tmp_db: tuple[ModuleType, Path]) -> None:
    """El paso 1 de la migración, sobre una tabla con la forma de la vieja."""
    from db.database import connect
    from shared.identity import user_key_from_email

    migracion = _load()
    user_id = _crear_usuario("Backfill@V135.test")
    clave = user_key_from_email("Backfill@V135.test", user_id)

    with connect() as c:
        c.execute(
            "CREATE TEMPORARY TABLE v135_prueba (user_key TEXT, user_id INTEGER) ON COMMIT DROP"
        )
        c.execute("INSERT INTO v135_prueba VALUES (%s, NULL)", (clave,))
        c.execute(migracion._CREAR_CLAVES)
        c.execute(migracion._SEMBRAR_CLAVES)
        c.execute(migracion.sql_backfill("v135_prueba"))
        fila = c.execute("SELECT user_id FROM v135_prueba").fetchone()
    assert int(fila[0]) == user_id
