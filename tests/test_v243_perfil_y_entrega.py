"""v243: lo que no quieres ver, dónde trabajas y cuándo te llegan los avisos.

Caso de uso: CU-17 (``docs/casos-de-uso.md``).
"""

from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import patch

import psycopg
import pytest

from db.alembic.versions import v243_perfil_y_entrega as v243
from db.database import connect
from db.repositories import notification_settings
from db.repositories.notification_settings import Entrega
from db.repositories.organizations import OrganizationRepository
from db.repositories.user_profiles import get_user_profile, upsert_user_profile
from services import gdpr
from tests.conftest import _pg_test_url
from tests.usuarios import crear_miembro, crear_usuario, crear_usuario_con_organizacion


def test_el_perfil_guarda_donde_trabajas_y_lo_que_no_quieres_ver(tmp_db: Any) -> None:
    user_id, organizacion = crear_usuario_con_organizacion("perfil@v243.test")

    upsert_user_profile(
        {"afinidad_keywords": ["sap"], "ccaa": ["Aragón"], "excluidas": ["c++"]},
        organizacion,
        user_id=user_id,
    )

    perfil = get_user_profile(organizacion, user_id=user_id)
    assert perfil is not None
    assert (perfil["ccaa"], perfil["excluidas"]) == (["Aragón"], ["c++"])


def test_lo_compartido_solo_lo_hereda_quien_no_tiene_perfil(tmp_db: Any) -> None:
    """Las palabras que aparta una persona no recortan el Radar de quien tiene el suyo."""
    duena = crear_usuario("duena@v243.test")
    equipo = int(OrganizationRepository().create_organization("Equipo", duena)["id"])
    con_perfil = crear_miembro(equipo, "con-perfil@v243.test")
    sin_perfil = crear_miembro(equipo, "sin-perfil@v243.test")
    upsert_user_profile({"excluidas": ["hardware"]}, equipo, "organization", user_id=duena)
    upsert_user_profile({"afinidad_keywords": ["sap"]}, equipo, user_id=con_perfil)

    heredado = get_user_profile(equipo, user_id=sin_perfil)
    propio = get_user_profile(equipo, user_id=con_perfil)
    assert heredado is not None and heredado["excluidas"] == ["hardware"]
    assert propio is not None and propio["excluidas"] is None


def test_la_entrega_se_guarda_sin_perder_el_ultimo_envio(tmp_db: Any) -> None:
    ana, luis = crear_usuario("ana@v243.test"), crear_usuario("luis@v243.test")
    assert notification_settings.leer(ana) is None

    notification_settings.guardar(Entrega(ana, resumen_dias=(1, 4), resumen_hora=14))
    assert notification_settings.reclamar_resumenes(date(2026, 12, 31), 14) == [ana]
    notification_settings.guardar(
        Entrega(ana, pausa_hasta=date(2027, 1, 7), relevo_user_id=luis, resumen_hora=9)
    )

    assert notification_settings.leer_varias([ana, luis]) == {
        ana: Entrega(
            ana,
            pausa_hasta=date(2027, 1, 7),
            relevo_user_id=luis,
            resumen_hora=9,
            resumen_enviado_el=date(2026, 12, 31),
        )
    }
    assert notification_settings.horas_elegidas() == [9]


def test_borrar_la_cuenta_se_lleva_su_entrega_y_la_quita_de_relevo(tmp_db: Any) -> None:
    ana, luis = crear_usuario("ana@v243.test"), crear_usuario("luis@v243.test")
    notification_settings.guardar(Entrega(ana, relevo_user_id=luis))
    notification_settings.guardar(Entrega(luis, relevo_user_id=ana))
    assert gdpr.export_account_data(luis)["entrega_avisos"][0]["relevo_user_id"] == ana

    gdpr.anonymize_user_data(f"user-{luis}", user_id=luis)

    assert notification_settings.leer(luis) is None
    relevada = notification_settings.leer(ana)
    assert relevada is not None and relevada.relevo_user_id is None


@pytest.mark.usefixtures("tmp_db")
def test_bajar_y_volver_a_subir_conserva_lo_demas() -> None:
    user_id, organizacion = crear_usuario_con_organizacion("ida-y-vuelta@v243.test")
    upsert_user_profile({"cpvs": ["72000000"], "excluidas": ["a"]}, organizacion, user_id=user_id)
    notification_settings.guardar(Entrega(user_id))
    with connect() as c:
        esquema = c.execute("SELECT current_schema()").fetchone()[0]

    with (
        psycopg.connect(_pg_test_url(), autocommit=True) as conn,
        patch.object(v243, "op") as op_falso,
    ):
        conn.execute("SELECT set_config('search_path', %s, false)", (f"{esquema}, public",))
        op_falso.get_bind.return_value.dialect.name = "postgresql"
        op_falso.execute.side_effect = conn.execute
        op_falso.add_column.side_effect = lambda tabla, columna: conn.execute(
            f"ALTER TABLE {tabla} ADD COLUMN {columna.name} TEXT"
        )
        op_falso.drop_column.side_effect = lambda tabla, columna: conn.execute(
            f"ALTER TABLE {tabla} DROP COLUMN {columna}"
        )
        v243.downgrade()
        v243.upgrade()

    perfil = get_user_profile(organizacion, user_id=user_id)
    assert perfil is not None
    assert (perfil["cpvs"], perfil["excluidas"]) == (["72000000"], None)
    assert notification_settings.leer(user_id) is None
