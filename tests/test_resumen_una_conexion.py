"""Las peticiones de Resumen que encadenan lecturas usan un solo ámbito de lectura.

Con organización resuelta, cada ``connect_read`` suelto cuesta tres viajes a la
base (``BEGIN; SET LOCAL``, la consulta y ``ROLLBACK``). Sin cachés, la
puntuación encadena 16, la banda «desde tu última visita» cinco y las capacidades
cuatro, así que se agrupan con ``db.connection.lecturas_agrupadas``. Nada más lo delataría:
sin agrupar, la respuesta es la misma y solo tarda más.
"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

import db.connection as conn_mod
from db.database import connect
from shared.tenant_context import tenant_scope


@pytest.fixture()
def equipo(client) -> tuple[int, dict[str, str]]:
    """``(organization_id, cabeceras)`` de una organización con NIF y una oportunidad viva."""
    from api.auth import create_api_key
    from db.repositories.organization_nifs import OrganizationNifRepository
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    user_id = create_user(
        email="una-conexion@example.test",
        password_hash="test-hash",  # pragma: allowlist secret
        display_name="Una conexión",
    )
    organization_id = int(OrganizationRepository().create_organization("Equipo", user_id)["id"])
    OrganizationNifRepository().replace_all(
        organization_id,
        nifs=[{"nif": "B12345674", "razon_social": "Equipo SL", "principal": True}],
        actor_user_id=user_id,
    )
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, estado, organo_contratacion, "
            "importe, cpv, fecha_limite, fecha_extraccion) "
            "VALUES ('UNA-1', 'Soporte', 'PUB', 'Órgano', 1000, '72000000', %s, '2026-09-01')",
            ((datetime.now(UTC) + timedelta(days=20)).isoformat(),),
        )
    clave = create_api_key("una-conexion", scopes="*", user_id=user_id)
    return organization_id, {"X-API-Key": clave}


@pytest.mark.parametrize(
    "url",
    [
        "/api/v1/analytics/scoring?exclude_dismissed=true&organization_id={org}",
        "/api/v1/analytics/resumen/desde-mi-ultima-visita?organization_id={org}",
        "/api/v1/organizations/{org}/capabilities",
    ],
)
def test_las_lecturas_de_la_peticion_abren_un_solo_ambito(client, equipo, monkeypatch, url):
    organization_id, cabeceras = equipo
    ambitos = 0
    real = conn_mod._begin_tenant_scope_read

    def _contar(conn, **kwargs):
        nonlocal ambitos
        abierto = real(conn, **kwargs)
        ambitos += abierto
        return abierto

    monkeypatch.setattr(conn_mod, "_begin_tenant_scope_read", _contar)

    respuesta = client.get(url.format(org=organization_id), headers=cabeceras)

    assert respuesta.status_code == 200, respuesta.text
    assert ambitos == 1


@pytest.mark.parametrize("organization_id", [None, 7])
def test_si_se_corta_la_conexion_del_grupo_la_siguiente_lectura_pide_otra(tmp_db, organization_id):
    """Cada fuente va en su ``try``: un corte pierde una lectura, no las que quedan."""
    ambito = nullcontext() if organization_id is None else tenant_scope(organization_id)
    with ambito, conn_mod.lecturas_agrupadas():
        with conn_mod.connect_read() as c:
            pid = c.execute("SELECT pg_backend_pid()").fetchone()[0]
        with connect() as otra:
            otra.execute("SELECT pg_terminate_backend(%s, 5000)", (pid,))
        with pytest.raises(psycopg.OperationalError), conn_mod.connect_read() as c:
            c.execute("SELECT 1")

        with conn_mod.connect_read() as c:
            fila = c.execute("SELECT current_setting('app.organization_id', true)").fetchone()
    assert (fila[0] or None) == (organization_id and str(organization_id))
