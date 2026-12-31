"""Lo que Ajustes deja hacer con la cuenta propia: nombre, sesiones y clientes MCP."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from api.app import app
from db.database import connect
from db.mcp_oauth import guardar_cliente, guardar_token, obtener_token
from tests.concesiones import conceder
from tests.escenarios import PASSWORD, abrir_sesion


def _otra_sesion_de(email: str) -> TestClient:
    otro = TestClient(app)
    entra = otro.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert entra.status_code == 200, entra.text
    return otro


def test_cerrar_las_demas_deja_abierta_la_propia(client):
    sesion = abrir_sesion("demas-sesiones@example.com", client)
    ajena = abrir_sesion("no-es-suya@example.com")
    movil, portatil = _otra_sesion_de(sesion.email), _otra_sesion_de(sesion.email)
    abiertas = len(sesion.get("/me/sessions").json()["items"])
    assert abiertas >= 3

    cerradas = sesion.delete("/me/sessions")

    assert cerradas.status_code == 200, cerradas.text
    assert cerradas.json()["sessions_revoked"] == abiertas - 1
    for otro in (movil, portatil):
        assert otro.get("/api/v1/me/sessions").status_code == 401
    (queda,) = sesion.get("/me/sessions").json()["items"]
    assert queda["actual"] is True
    assert queda["last_seen_at"]
    assert ajena.get("/me/sessions").status_code == 200


def test_cerrar_una_sesion_solo_cierra_esa_y_solo_la_cierra_su_duena(client):
    """Los ids públicos se pueden enumerar: el de otra persona es un 404 que no cierra nada."""
    sesion = abrir_sesion("una-sesion@example.com", client)
    ajena = abrir_sesion("otra-persona@example.com")
    movil, portatil = _otra_sesion_de(sesion.email), _otra_sesion_de(sesion.email)
    (id_movil,) = [s["id"] for s in movil.get("/api/v1/me/sessions").json()["items"] if s["actual"]]

    assert ajena.delete(f"/me/sessions/{id_movil}").status_code == 404
    assert movil.get("/api/v1/me/sessions").status_code == 200

    assert sesion.delete(f"/me/sessions/{id_movil}").status_code == 204
    assert movil.get("/api/v1/me/sessions").status_code == 401
    assert portatil.get("/api/v1/me/sessions").status_code == 200
    assert sesion.get("/me/sessions").status_code == 200


def test_cambiar_el_nombre(client):
    sesion = abrir_sesion("mi-nombre@example.com", client)

    cambiada = sesion.patch("/me/account", json={"display_name": "  Ana   Pérez "})

    assert cambiada.status_code == 200, cambiada.text
    assert cambiada.json() == {
        "email": "mi-nombre@example.com",
        "display_name": "Ana Pérez",
        "cargo": None,
        "has_password": True,
        "oauth_provider": None,
    }
    assert sesion.get("/me/account").json()["display_name"] == "Ana Pérez"
    for malo in ("   ", "x" * 101):
        assert sesion.patch("/me/account", json={"display_name": malo}).status_code == 422


def test_el_cargo_se_ve_en_el_equipo_y_cambiar_el_nombre_no_lo_toca(client):
    sesion = abrir_sesion("mi-cargo@example.com", client)

    puesto = sesion.patch(
        "/me/account", json={"display_name": "Ana", "cargo": "  Responsable de  preventa "}
    )
    assert puesto.json()["cargo"] == "Responsable de preventa"
    organizacion = sesion.get("/organizations").json()[0]["id"]
    (miembro,) = sesion.get(f"/organizations/{organizacion}/members").json()
    assert miembro["cargo"] == "Responsable de preventa"

    # Un cliente que no conoce el campo no lo borra; mandarlo vacío, sí.
    assert sesion.patch("/me/account", json={"display_name": "Eva"}).json()["cargo"] == (
        "Responsable de preventa"
    )
    quitado = sesion.patch("/me/account", json={"display_name": "Eva", "cargo": " "})
    assert quitado.json()["cargo"] is None
    largo = {"display_name": "Eva", "cargo": "x" * 101}
    assert sesion.patch("/me/account", json=largo).status_code == 422


def _conectar_cliente(user_id: int, familia: str, nombre: str) -> str:
    cliente, token = f"cliente-{familia}", f"refresh-{familia}"
    guardar_cliente(cliente, nombre, ["https://cliente.example/cb"], {})
    guardar_token(
        token,
        kind="refresh",
        client_id=cliente,
        user_id=user_id,
        family_id=familia,
        scopes=[],
        datos=None,
        expires_at=datetime.now(UTC) + timedelta(days=30),
    )
    return token


def test_ver_y_desconectar_un_cliente_mcp(client):
    duena = abrir_sesion("mcp-duena@example.com", client)
    otra = abrir_sesion("mcp-otra@example.com")
    uno = _conectar_cliente(duena.user_id, "familia-uno", "Claude")
    dos = _conectar_cliente(duena.user_id, "familia-dos", "Un IDE")

    vistos = duena.get("/me/mcp-clients").json()["items"]
    assert {c["client_name"] for c in vistos} == {"Claude", "Un IDE"}
    assert uno not in str(vistos)
    assert otra.get("/me/mcp-clients").json()["items"] == []

    # Quien no es su dueño recibe lo mismo que ante un id inventado.
    assert otra.delete("/me/mcp-clients/familia-uno").status_code == 404
    assert obtener_token(uno, "refresh") is not None

    assert duena.delete("/me/mcp-clients/familia-uno").status_code == 204
    assert obtener_token(uno, "refresh") is None
    assert obtener_token(dos, "refresh") is not None
    (queda,) = duena.get("/me/mcp-clients").json()["items"]
    assert queda["id"] == "familia-dos"


def test_conectar_un_asistente_solo_se_ofrece_encendido_y_dice_que_lo_impide(client, monkeypatch):
    sesion = abrir_sesion("mcp-conectar@example.com", client)
    monkeypatch.setattr("services.access_grants.oauth_email_allowed", lambda _email: False)

    def conectar():
        return sesion.get("/me/mcp-clients").json()["connect"]

    monkeypatch.setenv("MCP_PUBLIC_URL", "https://mcp.example/")
    assert conectar() is None
    monkeypatch.setenv("MCP_CLIENTES_ENABLED", "true")
    url = "https://mcp.example/equipo/mcp"
    # El login del MCP es con Google: sin acceso concedido, la conexión fallaría.
    assert conectar() == {"url": url, "blocked_reason": "no_google_access"}
    conceder("email", sesion.email)
    assert conectar() == {"url": url, "blocked_reason": None}
    with connect() as c:
        c.execute("UPDATE users SET oauth_provider = 'microsoft' WHERE id = %s", (sesion.user_id,))
    assert conectar() == {"url": url, "blocked_reason": "other_provider"}
    # Encendido pero sin URL pública configurada: no hay nada que pegar.
    monkeypatch.setenv("MCP_PUBLIC_URL", "")
    assert conectar() is None


def test_rotar_conserva_el_limite_de_la_clave(client):
    sesion = abrir_sesion("tier-rotado@example.com", client)
    key_id = sesion.post("/me/keys", json={"name": "Volcado"}).json()["id"]
    with connect() as c:
        c.execute("UPDATE api_keys SET tier = 'pro' WHERE id = %s", (key_id,))

    assert sesion.post("/me/keys/rotate", params={"key_id": key_id}).status_code == 201

    nueva = next(c for c in sesion.get("/me/keys").json()["items"] if c["id"] != key_id)
    assert nueva["tier"] == "pro"
