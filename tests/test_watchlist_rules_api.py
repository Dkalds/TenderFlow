"""La API ``/api/v1/watchlist/rules``; la vista previa y qué casa, en el escenario CU-04."""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect
from db.repositories.audit import AuditRepository
from services.email_digest import token_de_baja
from services.watchlist_rules import WatchlistRule, comprobar_criterios, create_rule, list_rules
from tests.recorridos import exigir
from tests.usuarios import crear_usuario

_RUTA = "/api/v1/watchlist/rules"


def test_requires_auth(client):
    exigir(client.get(_RUTA), 401)


def test_crear_pausar_y_borrar_dejan_rastro_en_la_organizacion(client, auth):
    """Sin rastro no constaba quién dejó a cero las reglas (plan 2026-10, B6)."""
    alta = {"nombre": "SAP", "keyword": "SAP", "frequency": "weekly"}
    rid = exigir(client.post(_RUTA, json=alta, headers=auth), 201)["id"]
    (regla,) = exigir(client.get(_RUTA, headers=auth))["items"]
    assert (alta | {"match_count": 0}).items() <= regla.items()

    pausa = {"keyword": "Oracle", "active": False}
    exigir(client.put(f"{_RUTA}/{rid}", json=pausa, headers=auth))
    (pausada,) = exigir(client.get(_RUTA, headers=auth))["items"]
    assert pausa.items() <= pausada.items()

    exigir(client.delete(f"{_RUTA}/{rid}", headers=auth))
    assert exigir(client.get(_RUTA, headers=auth))["items"] == []

    rastro = [
        e
        for e in AuditRepository().list_for_organization(regla["organization_id"])
        if e["event_type"].startswith("watchlist_rule.")
    ]
    assert [e["event_type"].removeprefix("watchlist_rule.") for e in rastro] == [
        "deleted",
        "updated",
        "created",
    ]
    assert f'"rule_id": {rid}' in rastro[1]["detail"]
    assert '"active": false' in rastro[1]["detail"]


def test_update_guarda_la_visibilidad_y_sin_ella_la_conserva(client, auth):
    """El PUT aceptaba ``visibility`` y no la escribía: compartir no compartía.

    Omitida, no cambia: el cliente que pausa una regla (``avisos.ts``) no la manda.
    """
    rid = exigir(client.post(_RUTA, json={"keyword": "SAP"}, headers=auth), 201)["id"]

    def visibilidad_tras(**cambio: Any) -> str:
        exigir(client.put(f"{_RUTA}/{rid}", json={"keyword": "SAP", **cambio}, headers=auth))
        (regla,) = exigir(client.get(_RUTA, headers=auth))["items"]
        return str(regla["visibility"])

    assert visibilidad_tras(visibility="organization") == "organization"
    assert visibilidad_tras(active=False) == "organization"
    assert visibilidad_tras(visibility="private") == "private"


def test_update_inexistente_404(client, auth):
    exigir(client.put(f"{_RUTA}/9999", json={"keyword": "x"}, headers=auth), 404)


def test_importe_maximo_provincia_y_cierre_van_y_vuelven(client, auth):
    """Lo que manda «Crear alerta» desde el Investigador, leído como lo lee la
    tarjeta; al pausarla se reenvía la regla entera y no puede perder nada."""
    ambito = {
        "max_importe": 500_000.0,
        "provincia": "Sevilla",
        "cierre_desde": "2027-01-01",
        "cierre_hasta": "2027-12-31",
    }
    alta = exigir(client.post(_RUTA, json={"keyword": "SAP", **ambito}, headers=auth), 201)

    def leida() -> dict[str, object]:
        (regla,) = client.get(_RUTA, headers=auth).json()["items"]
        return {campo: regla[campo] for campo in ambito}

    assert leida() == ambito
    url = f"{_RUTA}/{alta['id']}"
    client.put(url, json={"keyword": "SAP", **ambito, "active": False}, headers=auth)
    assert leida() == ambito
    client.put(url, json={"keyword": "SAP"}, headers=auth)
    assert leida() == dict.fromkeys(ambito)


@pytest.mark.parametrize("ruta", [_RUTA, f"{_RUTA}/preview"], ids=["crear", "preview"])
@pytest.mark.parametrize(
    "cuerpo",
    [
        {"provincia": "Sebilla"},
        {"provincia": "Sevilla", "ccaa": "Galicia"},
        {"min_importe": 200, "max_importe": 100},
        {"cierre_desde": "2027-02-01", "cierre_hasta": "2027-01-01"},
        {"cierre_desde": "mañana"},
    ],
    ids=str,
)
def test_un_criterio_que_no_casaria_con_nada_se_rechaza(client, auth, cuerpo, ruta):
    exigir(client.post(ruta, json={"keyword": "SAP", **cuerpo}, headers=auth), 422)


def test_todas_las_provincias_del_catalogo_se_pueden_vigilar(client, auth):
    provincias = client.get("/api/v1/meta/filters", headers=auth).json()["provincia"]
    assert {"nombre": "Sevilla", "ccaa": "Andalucía"} in provincias
    # La validación es una función pura: una petición por provincia no prueba más.
    for provincia in provincias:
        # Lanza ``ValueError`` si no casa con el catálogo.
        comprobar_criterios(WatchlistRule(provincia=provincia["nombre"], ccaa=provincia["ccaa"]))
    # El selector sin red ofrece las comunidades sin tilde: es la misma.
    for ccaa in ("Andalucía", "Andalucia"):
        criterio = {"provincia": "Sevilla", "ccaa": ccaa}
        exigir(client.post(f"{_RUTA}/preview", json=criterio, headers=auth))


@pytest.mark.parametrize(("metodo", "aceptados"), [("GET", {200, 303}), ("POST", {200})])
def test_el_enlace_de_baja_pausa_solo_las_reglas_de_quien_lo_recibio(client, metodo, aceptados):
    """Escribe sin sesión, autorizado solo por la firma: la de Ana no vale para Berta.

    El GET es quien pulsa el pie del digest; el POST, el cliente de correo, que no
    sigue redirecciones (RFC 8058).
    """
    ana, berta = crear_usuario("ana@example.test"), crear_usuario("berta@example.test")
    for persona in (ana, berta):
        create_rule(persona, WatchlistRule(keyword="SAP"))
    with connect() as c:
        filas = c.execute("SELECT user_id, user_key FROM watchlist_rules").fetchall()
    claves = {int(fila[0]): str(fila[1]) for fila in filas}
    firma_de_ana = token_de_baja(claves[ana])

    def baja(persona: int) -> int:
        params = {"k": claves[persona], "t": firma_de_ana}
        return client.request(
            metodo, f"{_RUTA}/baja", params=params, follow_redirects=False
        ).status_code

    def activas() -> list[bool]:
        return [list_rules(persona)[0].active for persona in (ana, berta)]

    assert baja(berta) == 403
    assert activas() == [True, True]

    assert baja(ana) in aceptados
    assert activas() == [False, True]
