"""v218: qué líneas de coste y qué documentos admite el esquema.

La RLS de las dos tablas la contrasta ``tests/test_rls_tenant_scope_integration.py``;
aquí se fija lo que solo dice esta revisión: que una línea de coste tiene una
única forma de calcular su importe y que el tope de tamaño vive en la base.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

import psycopg
import pytest

from db.database import connect
from shared.tenant_context import tenant_scope


def _migracion() -> Any:
    return importlib.import_module("db.alembic.versions.v218_costes_y_biblioteca")


def test_fuera_de_postgres_no_emite_nada() -> None:
    modulo = _migracion()
    emitido: list[str] = []
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = "sqlite"
        op_falso.execute.side_effect = emitido.append
        modulo.upgrade()
        modulo.downgrade()
    assert emitido == []


@pytest.fixture()
def oportunidad(tmp_db: tuple[ModuleType, Path]) -> tuple[int, int]:
    """``(organization_id, pursuit_id)`` de una oportunidad recién creada."""
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    user_id = int(
        create_user(
            email="costes@v218.test",
            password_hash="test-hash",  # pragma: allowlist secret -- literal de test
            display_name="Costes",
        )
    )
    org = int(OrganizationRepository().ensure_personal_organization(user_id)["id"])
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) "
            "VALUES ('exp-v218', 'Soporte', '2026-12-26')"
        )
        fila = c.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, created_by_user_id, "
            "created_at, updated_at) VALUES (%s, 'exp-v218', %s, '2026-12-26', '2026-12-26') "
            "RETURNING id",
            (org, user_id),
        ).fetchone()
    return org, int(fila[0])


@pytest.mark.parametrize(
    ("cantidad", "unitario", "porcentaje", "valida"),
    [
        (100, 35.5, None, True),
        (None, None, 13, True),
        (100, 35.5, 13, False),
        (100, None, None, False),
        (None, None, None, False),
        (-1, 35.5, None, False),
    ],
)
def test_una_linea_de_coste_tiene_un_solo_importe(
    oportunidad: tuple[int, int],
    cantidad: float | None,
    unitario: float | None,
    porcentaje: float | None,
    valida: bool,
) -> None:
    org, pursuit_id = oportunidad

    def insertar() -> None:
        with tenant_scope(org), connect() as c:
            c.execute(
                "INSERT INTO pursuit_cost_lines (pursuit_id, organization_id, categoria, "
                "concepto, cantidad, coste_unitario_eur, porcentaje) "
                "VALUES (%s, %s, 'otros', 'Línea', %s, %s, %s)",
                (pursuit_id, org, cantidad, unitario, porcentaje),
            )

    if valida:
        insertar()
    else:
        with pytest.raises(psycopg.errors.CheckViolation):
            insertar()


def test_un_documento_no_pasa_del_tope_aunque_el_servicio_lo_olvide(
    oportunidad: tuple[int, int],
) -> None:
    org, _ = oportunidad
    with (
        pytest.raises(psycopg.errors.CheckViolation),
        tenant_scope(org),
        connect() as c,
    ):
        c.execute(
            "INSERT INTO organization_documents (organization_id, tipo, titulo, blob_key, "
            "filename, content_type, size_bytes, sha256) "
            "VALUES (%s, 'curriculum', 'CV', 'k', 'cv.pdf', 'application/pdf', 26214401, %s)",
            (org, "a" * 64),
        )
