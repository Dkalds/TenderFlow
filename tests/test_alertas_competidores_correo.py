"""Las alertas de competidores van al correo de la cuenta, nunca a uno cualquiera.

Con un ``email`` libre, cualquiera podía apuntar a un tercero a recibir correos.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from db.users import deactivate_user
from db.watchlist_empresas import WatchlistEmpresaEntry, add_entry, list_all
from tests.escenarios import abrir_sesion
from tests.test_competitive import insert_contract, resolve


@pytest.fixture()
def empresa_id(client: TestClient, db) -> int:
    insert_contract(db, "ALR-1", "Rival Alertas SL", nif="B33333333")
    resolve(db)
    with db.connect_read() as c:
        fila = c.execute(
            "SELECT empresa_id FROM empresas WHERE nombre_canonico = %s", ("Rival Alertas SL",)
        ).fetchone()
    return int(fila[0])


def test_en_el_alta_solo_se_acepta_el_correo_propio(client: TestClient, empresa_id: int) -> None:
    sesion = abrir_sesion("propio@example.com", client)

    def _vigilar(email: str) -> int:
        return sesion.post(
            "/competitive/watchlist", json={"empresa_id": empresa_id, "email": email}
        ).status_code

    assert _vigilar("tercero@example.com") == 422
    assert list_all() == []
    assert _vigilar("Propio@Example.com") == 201
    assert [e["email"] for e in list_all()] == ["propio@example.com"]


def test_el_envio_usa_el_correo_de_la_cuenta_y_no_el_guardado(
    client: TestClient, empresa_id: int
) -> None:
    """Una fila de antes del arreglo con un correo ajeno ya no se lo manda a él."""
    sesion = abrir_sesion("cuenta@example.com", client)
    add_entry(
        WatchlistEmpresaEntry(
            user_id=sesion.user_id,
            empresa_id=empresa_id,
            organization_id=sesion.organization_id,
            email="tercero@example.com",
        )
    )
    assert [e["email"] for e in list_all()] == ["cuenta@example.com"]

    deactivate_user(sesion.user_id)
    assert list_all() == []
