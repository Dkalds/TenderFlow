"""Una clave de API personal vale mientras su titular pueda entrar.

Contra Postgres: la concesión se lee en la misma consulta que la clave.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import api.auth as auth
from api.routes._exports_calendario import _firma_calendario
from config import settings
from db.access_grants import is_access_granted, revoke_access
from db.database import connect
from db.repositories.organizations import OrganizationRepository
from db.users import set_admin
from services.access_grants import titular_con_acceso
from tests.claves import clave_de_prueba
from tests.usuarios import crear_usuario

pytestmark = pytest.mark.usefixtures("tmp_db")


@pytest.fixture(autouse=True)
def _solo_cuentan_las_concesiones(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con las dos listas vacías, ``dev`` deja entrar a cualquiera."""
    monkeypatch.setattr(settings, "OAUTH_ALLOWED_EMAILS", "nadie@en-la-lista.example")
    monkeypatch.setattr(settings, "OAUTH_ALLOWED_DOMAINS", "")


def _conceder(kind: str, value: str) -> int:
    with connect() as c:
        fila = c.execute(
            "INSERT INTO access_grants (kind, value, active) VALUES (%s, %s, TRUE) RETURNING id",
            (kind, value),
        ).fetchone()
    return int(fila[0])


def _estado(clave: str) -> int:
    try:
        auth._validar_credencial(clave, "GET", "/api/v1/licitaciones")
    except HTTPException as exc:
        return exc.status_code
    return 200


@pytest.mark.parametrize(
    ("kind", "value"), [("email", "ana@cliente.example"), ("domain", "cliente.example")]
)
def test_revocar_la_concesion_corta_la_clave_personal(kind: str, value: str) -> None:
    concesion = _conceder(kind, value)
    clave = clave_de_prueba("volcado", user_id=crear_usuario("Ana@Cliente.example"))
    assert _estado(clave) == 200

    revoke_access(concesion)

    assert _estado(clave) == 401


def test_el_enlace_del_calendario_se_corta_con_la_concesion(client: TestClient) -> None:
    concesion = _conceder("email", "ana@cliente.example")
    ana = crear_usuario("ana@cliente.example")
    enlace = {"u": ana, "t": _firma_calendario(ana)}

    def estado() -> int:
        return client.get("/api/v1/exports/calendario.ics", params=enlace).status_code

    assert estado() == 200
    revoke_access(concesion)
    assert estado() == 401
    set_admin(ana, True)
    assert estado() == 200


def test_quien_conserva_otra_via_de_entrada_conserva_su_clave(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    concesion = _conceder("email", "ana@cliente.example")
    _conceder("domain", "cliente.example")
    clave = clave_de_prueba("volcado", user_id=crear_usuario("ana@cliente.example"))

    revoke_access(concesion)
    assert _estado(clave) == 200  # la del dominio

    estatica = clave_de_prueba("estática", user_id=crear_usuario("eva@socio.example"))
    assert _estado(estatica) == 401
    monkeypatch.setattr(settings, "OAUTH_ALLOWED_DOMAINS", "socio.example")
    assert _estado(estatica) == 200


def test_la_clave_de_un_administrador_no_depende_de_la_lista() -> None:
    """Igual que en el login: es la salida de emergencia."""
    admin = crear_usuario("operadora@outvey.example")
    set_admin(admin, True)

    assert _estado(clave_de_prueba("panel", user_id=admin)) == 200


def test_la_clave_de_organizacion_sobrevive_a_quien_la_creo() -> None:
    """Es de la organización, no de la persona (ADR-030 §D)."""
    concesion = _conceder("email", "ana@cliente.example")
    ana = crear_usuario("ana@cliente.example")
    org = int(OrganizationRepository().create_organization("Cliente", ana)["id"])
    clave = auth.create_api_key("equipo", user_id=ana, organization_id=org)

    revoke_access(concesion)

    assert _estado(clave) == 200


@pytest.mark.schema_propio
def test_si_no_se_puede_leer_la_concesion_es_503_y_no_401() -> None:
    _conceder("email", "ana@cliente.example")
    clave = clave_de_prueba("volcado", user_id=crear_usuario("ana@cliente.example"))
    with connect() as c:
        c.execute("ALTER TABLE access_grants RENAME TO access_grants_caida")

    assert _estado(clave) == 503


@pytest.mark.parametrize(
    "email",
    [
        "ana@cliente.example",
        "  ANA@Cliente.Example ",
        "otra@cliente.example",
        "ana@otro.example",
        "x@evil.example@cliente.example",
        "x@cliente.example@evil.example",
        "@cliente.example",
        "cliente.example",
    ],
)
@pytest.mark.parametrize(
    ("kind", "value"), [("email", "ana@cliente.example"), ("domain", "cliente.example")]
)
def test_la_clave_y_el_login_deciden_lo_mismo(kind: str, value: str, email: str) -> None:
    """La consulta de la clave repite la regla de ``is_access_granted`` en SQL."""
    _conceder(kind, value)
    clave = clave_de_prueba("paridad", user_id=crear_usuario(email))
    fila = auth._api_key_repo.lookup_for_auth(auth.hash_api_key(clave))

    assert fila is not None and fila["owner"] is not None
    assert titular_con_acceso(fila["owner"], concedido=fila["concedido"]) is is_access_granted(
        email
    )
