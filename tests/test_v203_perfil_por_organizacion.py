"""v203: una persona tiene un perfil de puntuación en cada organización.

Lo que se fija: que la clave nueva admite el segundo perfil sin tocar el
primero, que una fila sin organización acaba en la personal de su dueño, y que
ni la ida ni la vuelta eligen por su cuenta qué fila se pierde.

Caso de uso: CU-17 (``docs/casos-de-uso.md``).
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from types import ModuleType
from typing import Any
from unittest.mock import patch

import psycopg
import pytest

from db.database import connect
from db.repositories.user_profiles import (
    delete_own_user_profile,
    delete_user_profile,
    get_user_profile,
    list_own_user_profiles,
    upsert_user_profile,
)
from tests.conftest import _pg_test_url


def _migracion() -> Any:
    return importlib.import_module("db.alembic.versions.v203_perfil_por_organizacion")


def _correr(funcion: str, ejecutar: Any, *, dialecto: str = "postgresql") -> None:
    modulo = _migracion()
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.execute.side_effect = ejecutar
        getattr(modulo, funcion)()


def test_encadena_con_v202() -> None:
    assert _migracion().revision == "v203_perfil_por_organizacion"
    assert _migracion().down_revision == "v202_retirar_feature_store"


def test_fuera_de_postgres_no_emite_nada() -> None:
    emitido: list[str] = []
    _correr("upgrade", emitido.append, dialecto="sqlite")
    _correr("downgrade", emitido.append, dialecto="sqlite")
    assert emitido == []


# ── Postgres ────────────────────────────────────────────────────────────────


@pytest.fixture()
def en_dos_organizaciones(tmp_db: tuple[ModuleType, Any]) -> tuple[int, int, int]:
    """``(user_id, organización personal, organización compartida)`` de una persona."""
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    user_id = int(
        create_user(
            email="dos@v203.test",
            password_hash="test-hash",  # pragma: allowlist secret -- literal de test
            display_name="Dos",
        )
    )
    repo = OrganizationRepository()
    personal = int(repo.ensure_personal_organization(user_id)["id"])
    return user_id, personal, int(repo.create_organization("Equipo", user_id)["id"])


@pytest.fixture()
def conexion_suelta(en_dos_organizaciones: tuple[int, int, int]) -> Iterator[Any]:
    """Conexión propia sobre el schema del test, para correr la migración."""
    with connect() as c:
        esquema = c.execute("SELECT current_schema()").fetchone()[0]
    with psycopg.connect(_pg_test_url(), autocommit=True) as conn:
        conn.execute("SELECT set_config('search_path', %s, false)", (f"{esquema}, public",))
        yield conn


def _clave(c: Any) -> str:
    return str(
        c.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = 'user_profiles'::regclass AND contype = 'p'"
        ).fetchone()[0]
    )


def test_guardar_en_una_organizacion_no_toca_la_otra(
    en_dos_organizaciones: tuple[int, int, int],
) -> None:
    user_id, personal, equipo = en_dos_organizaciones

    upsert_user_profile({"afinidad_keywords": ["sap"]}, personal, user_id=user_id)
    upsert_user_profile({"afinidad_keywords": ["oracle"]}, equipo, "organization", user_id=user_id)
    upsert_user_profile({"afinidad_keywords": ["azure"]}, equipo, "organization", user_id=user_id)

    def palabras(organizacion: int) -> Any:
        perfil = get_user_profile(organizacion, user_id=user_id)
        return perfil and perfil["afinidad_keywords"]

    assert palabras(personal) == ["sap"]
    assert palabras(equipo) == ["azure"]
    # El export (Art. 15) los lleva todos, no uno cualquiera.
    assert [p["organization_id"] for p in list_own_user_profiles(user_id=user_id)] == sorted(
        [personal, equipo]
    )

    delete_own_user_profile(equipo, user_id=user_id)
    assert get_user_profile(equipo, user_id=user_id) is None
    assert palabras(personal) == ["sap"]


def test_el_borrado_gdpr_se_los_lleva_todos(en_dos_organizaciones: tuple[int, int, int]) -> None:
    user_id, personal, equipo = en_dos_organizaciones
    for organizacion in (personal, equipo):
        upsert_user_profile({"importe_min": 1}, organizacion, user_id=user_id)

    assert delete_user_profile("sin-clave", user_id=user_id) is True
    assert list_own_user_profiles(user_id=user_id) == []


def test_borrar_la_organizacion_se_lleva_lo_guardado_en_ella_y_nada_mas(
    en_dos_organizaciones: tuple[int, int, int],
) -> None:
    """Es lo que avisa el diálogo de Equipo antes de confirmar."""
    from db.repositories.organizations import OrganizationRepository

    user_id, personal, equipo = en_dos_organizaciones
    with connect() as c:
        for organizacion in (personal, equipo):
            upsert_user_profile({"importe_min": 1}, organizacion, user_id=user_id)
            c.execute(
                "INSERT INTO watchlist_items (user_key, user_id, id_externo, organization_id) "
                "VALUES ('k', %s, %s, %s)",
                (user_id, f"EXP-{organizacion}", organizacion),
            )
            c.execute(
                "INSERT INTO watchlist_rules (user_key, user_id, keyword, organization_id, "
                "created_at) VALUES ('k', %s, 'sap', %s, '2026-12-26')",
                (user_id, organizacion),
            )

    assert OrganizationRepository().borrar(equipo) is True

    with connect() as c:
        for tabla in ("user_profiles", "watchlist_items", "watchlist_rules"):
            quedan = c.execute(
                f"SELECT organization_id FROM {tabla}"  # noqa: S608 -- nombre literal del test
            ).fetchall()
            assert [fila[0] for fila in quedan] == [personal], tabla


@pytest.mark.schema_propio  # cambia la PK de una tabla y la restaura
def test_ida_y_vuelta_con_una_fila_sin_organizacion(
    conexion_suelta: Any, en_dos_organizaciones: tuple[int, int, int]
) -> None:
    c = conexion_suelta
    user_id, personal, _ = en_dos_organizaciones
    nueva = _clave(c)

    with c.transaction():
        _correr("downgrade", c.execute)
    assert _clave(c) == "PRIMARY KEY (user_id)"
    c.execute(
        "INSERT INTO user_profiles (user_id, importe_min, updated_at) VALUES (%s, 7, '2026-12-26')",
        (user_id,),
    )

    with c.transaction():
        _correr("upgrade", c.execute)
    assert _clave(c) == nueva == "PRIMARY KEY (user_id, organization_id)"
    assert c.execute("SELECT organization_id, importe_min FROM user_profiles").fetchall() == [
        (personal, 7)
    ]


@pytest.mark.schema_propio  # cambia la PK de una tabla
def test_sin_organizacion_a_la_que_ir_aborta_sin_cambiar_la_clave(
    conexion_suelta: Any, en_dos_organizaciones: tuple[int, int, int]
) -> None:
    c = conexion_suelta
    user_id, personal, _ = en_dos_organizaciones
    with c.transaction():
        _correr("downgrade", c.execute)
    c.execute("DELETE FROM organizations WHERE id = %s", (personal,))
    c.execute(
        "INSERT INTO user_profiles (user_id, updated_at) VALUES (%s, '2026-12-26')", (user_id,)
    )

    with pytest.raises(psycopg.errors.NotNullViolation), c.transaction():
        _correr("upgrade", c.execute)

    assert _clave(c) == "PRIMARY KEY (user_id)"
    assert c.execute("SELECT count(*) FROM user_profiles").fetchone() == (1,)


@pytest.mark.schema_propio  # intenta cambiar la PK de una tabla
def test_la_vuelta_no_elige_que_perfil_se_pierde(
    conexion_suelta: Any, en_dos_organizaciones: tuple[int, int, int]
) -> None:
    c = conexion_suelta
    user_id, personal, equipo = en_dos_organizaciones
    for organizacion in (personal, equipo):
        upsert_user_profile({"importe_min": 1}, organizacion, user_id=user_id)

    with pytest.raises(psycopg.errors.UniqueViolation), c.transaction():
        _correr("downgrade", c.execute)

    assert _clave(c) == "PRIMARY KEY (user_id, organization_id)"
    assert len(list_own_user_profiles(user_id=user_id)) == 2
