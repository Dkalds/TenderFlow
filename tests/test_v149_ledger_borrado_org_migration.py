"""v149: el ledger se va con la organización, y con nada más.

El trigger append-only de ``pursuit_events`` solo deja pasar el ``DELETE`` en
cascada de una organización que ya no existe (``POST /organizations/{id}/delete``).
"""

from __future__ import annotations

import psycopg
import pytest

from db.database import connect
from tests.escenarios import abrir_sesion, sembrar_licitacion


@pytest.fixture()
def org_con_historia(client, api_db) -> int:
    sembrar_licitacion("EXP-LEDGER-1", "Mantenimiento con historia")
    sesion = abrir_sesion("ledger@example.com", client)
    oid = sesion.post("/organizations", json={"name": "Equipo con ledger"}).json()["id"]
    pid = sesion.post(
        "/pursuits", json={"licitacion_id": "EXP-LEDGER-1", "organization_id": oid}
    ).json()["id"]
    movida = sesion.patch(
        f"/pursuits/{pid}", params={"organization_id": oid}, json={"status": "qualifying"}
    )
    assert movida.status_code == 200, movida.text
    assert _eventos(oid) > 0
    return int(oid)


def _eventos(oid: int) -> int:
    with connect() as c:
        fila = c.execute(
            "SELECT count(*) FROM pursuit_events WHERE organization_id = %s", (oid,)
        ).fetchone()
    return int(fila[0])


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM pursuit_events WHERE organization_id = %s",
        "UPDATE pursuit_events SET payload_json = '{}' WHERE organization_id = %s",
        "DELETE FROM pursuits WHERE organization_id = %s",
    ],
    ids=["evento-suelto", "reescritura", "oportunidad-sola"],
)
def test_con_la_organizacion_viva_el_ledger_no_se_toca(org_con_historia: int, sql: str) -> None:
    antes = _eventos(org_con_historia)
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"), connect() as c:
        c.execute(sql, (org_con_historia,))
    assert _eventos(org_con_historia) == antes


def test_borrar_la_organizacion_se_lleva_su_ledger(org_con_historia: int) -> None:
    with connect() as c:
        c.execute("DELETE FROM organizations WHERE id = %s", (org_con_historia,))
    assert _eventos(org_con_historia) == 0
