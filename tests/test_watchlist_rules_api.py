"""Tests de la API /api/v1/watchlist/rules (CRUD + matches + preview).

Fixtures api_db, client heredados de conftest.py. ``api_key`` se sobreescribe
localmente (ver más abajo).
"""

from __future__ import annotations

import pytest


@pytest.fixture()
def api_key(api_db):
    """Override de conftest: vincula la key a un usuario real.

    Esta ruta resuelve organización server-side (``api/tenancy.py``), que
    necesita un ``users.id`` real para ``ensure_personal_organization``. La
    key sin vincular del fixture compartido usa su propio id como
    ``user_id`` postizo (compatibilidad dev/test de
    ``api/routes/dual_auth.py``), que no existe en ``users``.
    """
    from api.auth import create_api_key
    from db.users import create_user

    user_id = create_user(email="watchlist-rules-api@example.test", password_hash="test-hash")
    return create_api_key("test-key", scopes="*", user_id=user_id)


def _auth(api_key: str) -> dict[str, str]:
    return {"X-API-Key": api_key}


def _seed_licitaciones() -> None:
    from db.database import connect

    rows = [
        ("L1", "Implantación SAP", "72000000", 100_000.0),
        ("L2", "Mantenimiento Oracle", "72500000", 5_000.0),
        ("L3", "Obras varias", "45000000", 2_000_000.0),
    ]
    with connect() as c:
        for lic_id, titulo, cpv, importe in rows:
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, cpv, importe, fuente, "
                " fecha_publicacion, fecha_limite, fecha_extraccion) "
                "VALUES (%s, %s, %s, %s, 'placsp', '2026-01-01', '2999-12-31', CURRENT_TIMESTAMP)",
                (lic_id, titulo, cpv, importe),
            )


def test_requires_auth(client):
    assert client.get("/api/v1/watchlist/rules").status_code == 401


def test_crud_roundtrip(client, api_key):
    h = _auth(api_key)

    # crear
    r = client.post(
        "/api/v1/watchlist/rules",
        json={"nombre": "SAP", "keyword": "SAP", "frequency": "weekly"},
        headers=h,
    )
    assert r.status_code == 201
    rid = r.json()["id"]

    # listar (incluye match_count real)
    items = client.get("/api/v1/watchlist/rules", headers=h).json()["items"]
    assert len(items) == 1
    assert items[0]["keyword"] == "SAP"
    assert items[0]["frequency"] == "weekly"
    assert "match_count" in items[0]

    # actualizar
    assert (
        client.put(
            f"/api/v1/watchlist/rules/{rid}",
            json={"keyword": "Oracle"},
            headers=h,
        ).status_code
        == 200
    )
    items = client.get("/api/v1/watchlist/rules", headers=h).json()["items"]
    assert items[0]["keyword"] == "Oracle"

    # borrar
    assert client.delete(f"/api/v1/watchlist/rules/{rid}", headers=h).status_code == 200
    assert client.get("/api/v1/watchlist/rules", headers=h).json()["items"] == []


def test_crear_pausar_y_borrar_dejan_rastro_en_la_organizacion(client, api_key):
    """Sin rastro no constaba quién dejó a cero las reglas (plan 2026-10, B6)."""
    from db.database import connect
    from db.repositories.audit import AuditRepository

    h = _auth(api_key)
    rid = client.post(
        "/api/v1/watchlist/rules", json={"nombre": "SAP", "keyword": "SAP"}, headers=h
    ).json()["id"]
    with connect() as c:
        org = c.execute(
            "SELECT organization_id FROM watchlist_rules WHERE id = %s", (rid,)
        ).fetchone()[0]
    pausa = {"nombre": "SAP", "keyword": "SAP", "active": False}
    assert client.put(f"/api/v1/watchlist/rules/{rid}", json=pausa, headers=h).status_code == 200
    assert client.delete(f"/api/v1/watchlist/rules/{rid}", headers=h).status_code == 200

    rastro = AuditRepository().list_for_organization(org)
    eventos = [e["event_type"] for e in rastro if e["event_type"].startswith("watchlist_rule.")]
    assert eventos == [
        "watchlist_rule.deleted",
        "watchlist_rule.updated",
        "watchlist_rule.created",
    ]
    pausada = next(e for e in rastro if e["event_type"] == "watchlist_rule.updated")
    assert f'"rule_id": {rid}' in pausada["detail"]
    assert '"active": false' in pausada["detail"]


def test_update_guarda_la_visibilidad_y_sin_ella_la_conserva(client, api_key):
    """El PUT aceptaba ``visibility`` y no la escribía: compartir no compartía.

    Omitida, no cambia: el cliente que pausa una regla (``avisos.ts``) no la
    manda, y volverla privada por eso sería otra pérdida silenciosa.
    """
    from db.database import connect

    h = _auth(api_key)
    rid = client.post(
        "/api/v1/watchlist/rules", json={"nombre": "SAP", "keyword": "SAP"}, headers=h
    ).json()["id"]

    def visibilidad() -> str:
        with connect() as c:
            fila = c.execute(
                "SELECT visibility FROM watchlist_rules WHERE id = %s", (rid,)
            ).fetchone()
        return str(fila[0])

    url = f"/api/v1/watchlist/rules/{rid}"
    compartir = {"keyword": "SAP", "visibility": "organization"}
    assert client.put(url, json=compartir, headers=h).status_code == 200
    assert visibilidad() == "organization"

    pausar = {"keyword": "SAP", "active": False}
    assert client.put(url, json=pausar, headers=h).status_code == 200
    assert visibilidad() == "organization"

    privada = {"keyword": "SAP", "visibility": "private"}
    assert client.put(url, json=privada, headers=h).status_code == 200
    assert visibilidad() == "private"


def test_update_inexistente_404(client, api_key):
    r = client.put("/api/v1/watchlist/rules/9999", json={"keyword": "x"}, headers=_auth(api_key))
    assert r.status_code == 404


def test_importe_maximo_provincia_y_cierre_van_y_vuelven(client, api_key):
    """Lo que manda «Crear alerta» desde el Investigador, leído como lo lee la
    tarjeta; al pausarla se reenvía la regla entera y no puede perder nada."""
    h = _auth(api_key)
    ambito = {
        "max_importe": 500_000.0,
        "provincia": "Sevilla",
        "cierre_desde": "2027-01-01",
        "cierre_hasta": "2027-12-31",
    }
    alta = client.post("/api/v1/watchlist/rules", json={"keyword": "SAP", **ambito}, headers=h)
    assert alta.status_code == 201, alta.text

    def leida() -> dict[str, object]:
        (regla,) = client.get("/api/v1/watchlist/rules", headers=h).json()["items"]
        return {campo: regla[campo] for campo in ambito}

    assert leida() == ambito
    url = f"/api/v1/watchlist/rules/{alta.json()['id']}"
    client.put(url, json={"keyword": "SAP", **ambito, "active": False}, headers=h)
    assert leida() == ambito
    client.put(url, json={"keyword": "SAP"}, headers=h)
    assert leida() == dict.fromkeys(ambito)


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"provincia": "Sebilla"},
        {"provincia": "Sevilla", "ccaa": "Galicia"},
        {"min_importe": 200, "max_importe": 100},
        {"cierre_desde": "2027-02-01", "cierre_hasta": "2027-01-01"},
        {"cierre_desde": "mañana"},
    ],
)
def test_un_criterio_que_no_casaria_con_nada_se_rechaza(client, api_key, cuerpo):
    for ruta in ("/api/v1/watchlist/rules", "/api/v1/watchlist/rules/preview"):
        r = client.post(ruta, json={"keyword": "SAP", **cuerpo}, headers=_auth(api_key))
        assert r.status_code == 422, r.text


def test_todas_las_provincias_del_catalogo_se_pueden_vigilar(client, api_key):
    h = _auth(api_key)
    provincias = client.get("/api/v1/meta/filters", headers=h).json()["provincia"]
    assert {"nombre": "Sevilla", "ccaa": "Andalucía"} in provincias
    for provincia in provincias:
        r = client.post(
            "/api/v1/watchlist/rules/preview",
            json={"provincia": provincia["nombre"], "ccaa": provincia["ccaa"]},
            headers=h,
        )
        assert r.status_code == 200, provincia
    # El selector sin red ofrece las comunidades sin tilde: es la misma.
    sin_tilde = {"provincia": "Sevilla", "ccaa": "Andalucia"}
    r = client.post("/api/v1/watchlist/rules/preview", json=sin_tilde, headers=h)
    assert r.status_code == 200, r.text


def test_preview_cuenta_matches(client, api_key):
    _seed_licitaciones()
    r = client.post("/api/v1/watchlist/rules/preview", json={"cpv": "72"}, headers=_auth(api_key))
    assert r.status_code == 200
    assert r.json()["total"] == 2  # L1 + L2 (cpv 72*)


def test_matches_de_una_regla(client, api_key):
    _seed_licitaciones()
    h = _auth(api_key)
    rid = client.post("/api/v1/watchlist/rules", json={"keyword": "SAP"}, headers=h).json()["id"]

    data = client.get(f"/api/v1/watchlist/rules/{rid}/matches", headers=h).json()
    assert data["total"] == 1  # solo L1 (título SAP)
    assert [it["id_externo"] for it in data["items"]] == ["L1"]
