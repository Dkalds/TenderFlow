"""La API ``/api/v1/watchlist/rules``; la vista previa y qué casa, en el escenario CU-04."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlencode

import httpx2 as httpx
import pytest

from db.database import connect
from db.repositories import watchlist_rules as repo
from db.repositories.audit import AuditRepository
from db.repositories.organizations import OrganizationRepository
from services.email_digest import token_de_baja
from services.watchlist_rules import (
    WatchlistRule,
    asegurar_alerta_por_defecto,
    comprobar_criterios,
    create_rule,
    list_rules,
)
from shared.dto import OrganizationSettings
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


def _duena_y_tope(client, auth, monkeypatch, tope: int) -> tuple[int, int]:
    """El tope rebajado, y una regla ya creada: ``(persona, id de la regla)``."""
    monkeypatch.setattr(repo, "MAX_REGLAS_POR_PERSONA", tope, raising=False)
    rid = exigir(client.post(_RUTA, json={"keyword": "SAP"}, headers=auth), 201)["id"]
    with connect() as c:
        [persona] = c.execute(
            "SELECT user_id FROM watchlist_rules WHERE id = %s", (rid,)
        ).fetchone()
    return int(persona), rid


def test_el_tope_de_reglas_es_por_persona_y_suma_sus_organizaciones(client, auth, monkeypatch):
    persona, rid = _duena_y_tope(client, auth, monkeypatch, 2)
    otra_org = OrganizationRepository().create_organization("Segunda", persona)["id"]
    en_la_otra = {"keyword": "SAP", "organization_id": otra_org}
    exigir(client.post(_RUTA, json=en_la_otra, headers=auth), 201)

    rechazo = exigir(client.post(_RUTA, json={"keyword": "ERP"}, headers=auth), 409)
    assert "2 reglas" in rechazo["detail"]
    # Una pausada ocupa sitio, y el tope no impide editar ni volver a encender lo que ya hay.
    for activa in (False, True):
        cambio = {"keyword": "SAP", "active": activa}
        exigir(client.put(f"{_RUTA}/{rid}", json=cambio, headers=auth))
        exigir(client.post(_RUTA, json=en_la_otra, headers=auth), 409)
    # A nadie más le quita sitio.
    assert create_rule(crear_usuario("otra@example.test"), WatchlistRule(keyword="SAP"))

    exigir(client.delete(f"{_RUTA}/{rid}", headers=auth))
    exigir(client.post(_RUTA, json={"keyword": "ERP"}, headers=auth), 201)


@pytest.mark.parametrize("cambio", [{"role": "viewer"}, {"status": "suspended"}])
def test_el_tope_cuenta_las_reglas_que_la_persona_puede_borrar(client, auth, monkeypatch, cambio):
    persona, _ = _duena_y_tope(client, auth, monkeypatch, 2)
    organizaciones = OrganizationRepository()
    equipo = organizaciones.create_organization("Equipo", crear_usuario("jefa@example.test"))["id"]
    membresia = {"role": "member", "status": "active"}
    organizaciones.add_membership(equipo, persona, **membresia)
    create_rule(persona, WatchlistRule(keyword="SAP"), organization_id=equipo)
    exigir(client.post(_RUTA, json={"keyword": "ERP"}, headers=auth), 409)

    organizaciones.add_membership(equipo, persona, **membresia | cambio)
    exigir(client.post(_RUTA, json={"keyword": "ERP"}, headers=auth), 201)


def test_se_evaluan_como_mucho_las_del_tope_y_antes_las_que_cuentan(tmp_db, monkeypatch):
    """Las que la persona solo puede leer ocupan el sitio que dejen las suyas."""
    monkeypatch.setattr(repo, "MAX_REGLAS_POR_PERSONA", 2)
    organizaciones = OrganizationRepository()
    persona, jefa = (crear_usuario(f"{n}@example.test") for n in ("persona", "jefa"))

    def en_equipo(nombre: str, dueno: int = persona, **regla: Any) -> list[int]:
        equipo = organizaciones.create_organization(nombre, jefa)["id"]
        organizaciones.add_membership(equipo, persona, role="member", status="active")
        ids = [
            create_rule(dueno, WatchlistRule(keyword=k, **regla), organization_id=equipo)
            for k in ("SAP", "ERP")
        ]
        organizaciones.add_membership(equipo, persona, role="viewer", status="active")
        return ids

    def evaluadas() -> set[int]:
        a_evaluar = {int(r["id"]) for r in repo.filas_de_reglas_a_evaluar()}
        assert a_evaluar == {r["id"] for r in repo.filas_de_reglas_activas()}
        futuro = dict.fromkeys(("inmediatas", "diarias", "semanales"), "2999-01-01")
        assert repo.reglas_sin_evaluar(**futuro) == len(a_evaluar)
        return a_evaluar

    primeras = en_equipo("Primera")
    en_equipo("Segunda")
    assert evaluadas() == set(primeras)
    # Una en pausa no ocupa sitio, y las de otra persona no compiten con estas.
    en_equipo("Tercera", active=False)
    ajenas = en_equipo("Cuarta", jefa)
    assert evaluadas() == {*primeras, *ajenas}

    propia = create_rule(persona, WatchlistRule(keyword="CRM"))
    assert evaluadas() == {primeras[0], propia, *ajenas}
    # La alerta por defecto va aparte, también aquí.
    suya = int(organizaciones.create_organization("Con ámbito", persona)["id"])
    ambito = OrganizationSettings(tecnologias=["SAP"])
    por_defecto = asegurar_alerta_por_defecto(suya, persona, ambito)
    assert por_defecto and evaluadas() == {primeras[0], propia, *ajenas, *por_defecto}


def test_por_encima_del_tope_una_pausada_no_se_vuelve_a_encender(client, auth, monkeypatch):
    """Encender una regla exige que quepa en el tope; editarla en pausa, no."""
    _, rid = _duena_y_tope(client, auth, monkeypatch, 2)
    exigir(client.post(_RUTA, json={"keyword": "ERP"}, headers=auth), 201)
    pausa = {"keyword": "SAP", "active": False}
    exigir(client.put(f"{_RUTA}/{rid}", json=pausa, headers=auth))

    monkeypatch.setattr(repo, "MAX_REGLAS_POR_PERSONA", 1)
    exigir(client.put(f"{_RUTA}/{rid}", json=pausa | {"active": True}, headers=auth), 409)
    exigir(client.put(f"{_RUTA}/{rid}", json=pausa | {"keyword": "HANA"}, headers=auth))


def test_la_alerta_por_defecto_no_gasta_el_tope(client, auth, monkeypatch):
    persona, _ = _duena_y_tope(client, auth, monkeypatch, 2)
    org = int(OrganizationRepository().create_organization("Con ámbito", persona)["id"])
    ambito = OrganizationSettings(tecnologias=["SAP", "ORACLE", "SALESFORCE"])
    assert len(asegurar_alerta_por_defecto(org, persona, ambito)) == 3

    exigir(client.post(_RUTA, json={"keyword": "ERP"}, headers=auth), 201)
    exigir(client.post(_RUTA, json={"keyword": "CRM"}, headers=auth), 409)


def test_dos_altas_a_la_vez_no_pasan_del_tope(tmp_db, monkeypatch):
    monkeypatch.setattr(repo, "MAX_REGLAS_POR_PERSONA", 3, raising=False)
    persona = crear_usuario("prisas@example.test")
    salida = threading.Barrier(8)

    def alta(n: int) -> bool:
        salida.wait(timeout=10)
        try:
            return bool(create_rule(persona, WatchlistRule(keyword=f"SAP {n}")))
        except Exception as exc:
            assert "3 reglas" in str(exc)
            return False

    with ThreadPoolExecutor(8) as hilos:
        assert sum(hilos.map(alta, range(8))) == 3
    assert len(list_rules(persona)) == 3


def test_importe_maximo_provincia_y_cierre_van_y_vuelven(client, auth):
    """Lo que manda «Crear alerta» desde el Investigador, leído como lo lee la
    tarjeta; al pausarla se reenvía la regla entera y no puede perder nada."""
    ambito = {
        "max_importe": 500_000.0,
        "provincia": "Sevilla",
        "cierre_desde": "2027-01-01",
        "cierre_hasta": "2027-12-31",
        "solo_relanzadas": True,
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
    assert leida() == dict.fromkeys(ambito) | {"solo_relanzadas": False}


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


def test_la_baja_pausa_solo_las_reglas_de_quien_recibio_el_enlace_y_solo_al_confirmarla(
    client, monkeypatch
):
    """Escribe sin sesión, autorizado solo por la firma: la de Ana no vale para Berta.

    El GET es el enlace del pie, que también abren los filtros de correo: solo lleva a la
    página que confirma. El POST es esa página o el cliente de correo, que no sigue
    redirecciones (RFC 8058).
    """
    monkeypatch.setattr("config.settings.CORS_ALLOWED_ORIGINS", "https://app.example.test")
    ana, berta = crear_usuario("ana@example.test"), crear_usuario("berta@example.test")
    for persona in (ana, berta):
        create_rule(persona, WatchlistRule(keyword="SAP"))
    with connect() as c:
        filas = c.execute("SELECT user_id, user_key FROM watchlist_rules").fetchall()
    claves = {int(fila[0]): str(fila[1]) for fila in filas}
    firma_de_ana = token_de_baja(claves[ana])

    def baja(metodo: str, persona: int) -> httpx.Response:
        params = {"k": claves[persona], "t": firma_de_ana}
        return client.request(metodo, f"{_RUTA}/baja", params=params, follow_redirects=False)

    def activas() -> list[bool]:
        return [list_rules(persona)[0].active for persona in (ana, berta)]

    abierto = baja("GET", ana)
    assert abierto.status_code == 303
    assert abierto.headers["location"] == "https://app.example.test/baja-correo?" + urlencode(
        {"k": claves[ana], "t": firma_de_ana}
    )
    assert activas() == [True, True]

    exigir(baja("POST", berta), 403)
    assert activas() == [True, True]

    exigir(baja("POST", ana))
    assert activas() == [False, True]
