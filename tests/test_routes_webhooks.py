"""Las rutas ``/api/v1/webhooks`` contra Postgres, con sesiones de verdad.

Un webhook es de una **organización** (S4.2): lo gestiona quien la administra, y para
las demás no existe. Fuera de aquí: el recorrido (``test_escenario_webhooks.py``,
CU-33), los rechazos SSRF y por scope (``test_api.py``) y la repetición de un alta con la
misma ``Idempotency-Key`` (``test_ola1_fixes.py``).
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from db.database import connect, connect_read
from db.repositories.webhooks import WebhookRepository, crear_entrega
from db.users import set_admin
from shared import crypto
from shared.events import FORMATOS, TIPOS
from tests.escenarios import Sesion, abrir_sesion
from tests.recorridos import crear_equipo, exigir

_URL = "https://hooks.example.com/equipo"
_MOTIVO = "Host resuelve a una dirección no global"

pytestmark = pytest.mark.usefixtures("kdf_barato")


@pytest.fixture(autouse=True)
def _url_valida(monkeypatch):
    monkeypatch.setattr("api.routes.webhooks.validate_outbound_url", lambda url, **_: url)


@pytest.fixture()
def ana(client) -> Sesion:
    """La dueña de su organización; no administra la instancia."""
    return abrir_sesion("ana@example.com", client)


def _crear(sesion: Sesion, **campos: Any) -> dict[str, Any]:
    cuerpo = {"name": "hook", "url": _URL, "event_types": ["*"], **campos}
    return dict(exigir(sesion.post("/webhooks", json=cuerpo), 201))


def _entrega(webhook_id: int, estado: str = "failed") -> int:
    entregada = estado == "delivered"
    delivery_id = crear_entrega(
        webhook_id=webhook_id,
        event_type="pursuit.updated",
        payload_json='{"evento": "pursuit.updated"}',
        delivery_uid=f"uid-{webhook_id}-{estado}",
        estado=estado,
        status_code=200 if entregada else 500,
        success=entregada,
        proximo_intento=None,
        error=None,
    )
    assert delivery_id is not None
    return delivery_id


def _guardado(webhook_id: int) -> list[tuple[Any, ...]]:
    """El webhook y sus entregas tal como están en la base, secreto incluido."""
    with connect_read() as c:
        return c.execute(
            "SELECT w.*, d.id, d.estado, d.proximo_intento FROM webhooks w "
            "LEFT JOIN webhook_deliveries d ON d.webhook_id = w.id WHERE w.id = %s ORDER BY d.id",
            (webhook_id,),
        ).fetchall()


def _reenviar(sesion: Sesion, webhook_id: int, delivery_id: int, codigo: int, **params: Any) -> Any:
    ruta = f"/webhooks/{webhook_id}/deliveries/{delivery_id}/redeliver"
    return exigir(sesion.post(ruta, params=params), codigo)


# ── Alta, detalle, edición y baja ────────────────────────────────────────────


def test_el_alta_da_el_secret_y_ninguna_vista_lo_repite(ana):
    """Antes hacía falta ``is_admin`` de instancia para tener un canal propio."""
    # Se guardan como CSV; la API los da como lista.
    tipos = ["watchlist_match", "watchlist_rule.matched"]
    creado = _crear(ana, event_types=tipos, organization_id=ana.organization_id)
    assert creado["secret"]
    assert (creado["organization_id"], creado["formato"]) == (ana.organization_id, "json")

    (listado,) = exigir(ana.get("/webhooks"))
    for vista in (listado, exigir(ana.get(f"/webhooks/{creado['id']}"))):
        assert (vista["id"], vista["event_types"]) == (creado["id"], tipos)
        assert "secret" not in vista


@pytest.mark.parametrize(
    "cambio", [{"name": "renombrado"}, {"formato": "slack_blocks"}, {}], ids=str
)
def test_el_patch_cambia_solo_lo_que_se_manda(ana, cambio):
    ruta = f"/webhooks/{_crear(ana)['id']}"
    antes = exigir(ana.get(ruta))
    assert exigir(ana.patch(ruta, json=cambio)) == antes | cambio


@pytest.mark.parametrize(
    ("cambio", "pasa_a_ser_suyo"),
    [
        ({"url": "https://hooks.example.com/otro"}, True),
        # La consola puede mandar la ficha entera: la misma URL no es un cambio.
        ({"url": _URL, "name": "renombrado"}, False),
        ({"active": True}, False),
    ],
    ids=["otra-url", "la-misma-url", "sin-url"],
)
def test_el_webhook_se_apaga_cuando_sale_quien_puso_su_url(ana, cambio, pasa_a_ser_suyo):
    """Quien elige el destino es quien lo conoce: al salir, deja de recibir eventos."""
    berta = abrir_sesion("berta@example.com")
    oid = crear_equipo(ana, "Equipo", admin=berta)
    en = {"organization_id": oid}
    ruta = f"/webhooks/{_crear(ana, **en)['id']}"

    editado = exigir(berta.patch(ruta, params=en, json=cambio))
    assert editado["created_by"] == (berta if pasa_a_ser_suyo else ana).user_id

    baja = {"user_id": berta.user_id, "role": "admin", "status": "revoked"}
    exigir(ana.put(f"/organizations/{oid}/members/{berta.user_id}", json=baja))
    assert exigir(ana.get(ruta, params=en))["active"] is not pasa_a_ser_suyo


def test_borrado_deja_de_existir(ana):
    ruta = f"/webhooks/{_crear(ana)['id']}"
    exigir(ana.delete(ruta), 204)
    exigir(ana.get(ruta), 404)


@pytest.mark.parametrize(
    "campo", [{"formato": "carta_certificada"}, {"event_types": ["pursuit.inventado"]}], ids=str
)
def test_fuera_del_catalogo_es_422(ana, campo):
    cuerpo = {"name": "raro", "url": _URL, "event_types": ["*"], **campo}
    exigir(ana.post("/webhooks", json=cuerpo), 422)


def test_event_types_lista_el_catalogo_completo(ana):
    """Declarada después de ``/{webhook_id}``, moría en la validación con un 422."""
    catalogo = exigir(ana.get("/webhooks/event-types"))
    assert set(catalogo["event_types"]) >= TIPOS | {
        "*",
        "pursuit.*",
        "licitacion.*",
        "adjudicacion.*",
    }
    assert set(catalogo["formatos"]) == set(FORMATOS)


# ── Idempotency-Key: la reserva se libera, caduca y es de quien la hizo ──────


@pytest.mark.parametrize(
    "fallo",
    [
        pytest.param({"side_effect": RuntimeError("bd caída")}, id="el_alta_lanza"),
        pytest.param({"return_value": (0, "")}, id="sin_secreto"),
    ],
)
def test_un_alta_fallida_no_deja_la_clave_bloqueada(api_db, fallo):
    """Repetir la misma petición con la misma clave crea el webhook, no da 409."""
    ana = abrir_sesion("ana@example.com", TestClient(app, raise_server_exceptions=False))

    def _alta(codigo: int) -> Any:
        return exigir(
            ana.client.post(
                "/api/v1/webhooks",
                json={"name": "hook", "url": _URL, "event_types": ["*"]},
                headers={**ana.cab, "Idempotency-Key": "alta-que-falla-001"},
            ),
            codigo,
        )

    with patch("api.routes.webhooks._repo.create", **fallo):
        _alta(500)

    creado = _alta(201)
    assert [w["id"] for w in exigir(ana.get("/webhooks"))] == [creado["id"]]


_CLAVE = ("clave", "webhook.create:u")


def _reservar(token: str) -> tuple[bool, dict[str, Any]]:
    return WebhookRepository().idempotency_reserve(*_CLAVE, "huella", token, 60)


def test_solo_quien_reservo_la_clave_puede_liberarla(api_db):
    """Con un token ajeno, dos altas simultáneas acabarían creando dos webhooks."""
    repo = WebhookRepository()
    assert _reservar("t1")[0] is True

    repo.idempotency_release(*_CLAVE, "t2")
    assert _reservar("t2")[0] is False

    repo.idempotency_release(*_CLAVE, "t1")
    assert _reservar("t2")[0] is True


def test_una_reserva_huerfana_caduca_y_su_dueno_ya_no_puede_cerrarla(api_db):
    repo = WebhookRepository()
    assert _reservar("viejo")[0] is True
    assert _reservar("nuevo")[0] is False, "una reserva reciente no se puede quitar"

    hace_dos_minutos = (datetime.now(UTC) - timedelta(minutes=2)).isoformat()
    with connect() as c:
        c.execute("UPDATE idempotency_keys SET created_at = %s", (hace_dos_minutos,))
    assert _reservar("nuevo")[0] is True

    assert repo.idempotency_finalize(*_CLAVE, "viejo", {"id": 1}) is False
    pendiente = {"_pending": True, "_request_fingerprint": "huella", "_reservation_token": "nuevo"}
    assert _reservar("otro") == (False, pendiente)
    assert repo.idempotency_finalize(*_CLAVE, "nuevo", {"id": 2}) is True
    assert _reservar("otro") == (False, {"id": 2})


# ── Tenencia: lo que no es de la organización no existe ──────────────────────


@pytest.mark.parametrize("de_quien", ["de-nadie", "de-otra-organizacion", "de-la-instancia"])
def test_un_webhook_que_no_es_de_la_organizacion_es_404_y_no_se_toca(ana, de_quien):
    """Los de instancia (``organization_id IS NULL``, anteriores a v108) tampoco son de un equipo."""
    webhook_id = entrega = 999_999
    if de_quien == "de-otra-organizacion":
        webhook_id = _crear(abrir_sesion("berta@example.com"))["id"]
        entrega = _entrega(webhook_id)
    elif de_quien == "de-la-instancia":
        webhook_id, _ = WebhookRepository().create(name="i", url=_URL, event_types=["*"])
        entrega = _entrega(webhook_id)
        set_admin(ana.user_id, True)  # ni para quien administra la instancia: van por `/global`
    antes = _guardado(webhook_id)
    ruta = f"/webhooks/{webhook_id}"

    respuestas = {
        "GET": ana.get(ruta),
        "PATCH": ana.patch(ruta, json={"active": False}),
        "DELETE": ana.delete(ruta),
        "ping": ana.post(f"{ruta}/ping"),
        "deliveries": ana.get(f"{ruta}/deliveries"),
        "rotate-secret": ana.post(f"{ruta}/rotate-secret"),
        "redeliver": ana.post(f"{ruta}/deliveries/{entrega}/redeliver"),
    }
    assert {accion: r.status_code for accion, r in respuestas.items()} == dict.fromkeys(
        respuestas, 404
    )
    assert _guardado(webhook_id) == antes
    # Ni en su lista, donde lo suyo sí está.
    propio = _crear(ana)["id"]
    assert [w["id"] for w in exigir(ana.get("/webhooks"))] == [propio]


def test_pedir_la_organizacion_de_otro_es_403(ana):
    ajena = {"organization_id": abrir_sesion("berta@example.com").organization_id}
    exigir(ana.get("/webhooks", params=ajena), 403)
    exigir(ana.post("/webhooks/1/rotate-secret", params=ajena), 403)


def test_un_viewer_ni_rota_ni_reenvia(ana):
    viewer = abrir_sesion("viewer@example.com")
    oid = crear_equipo(ana, "Equipo", viewer=viewer)
    webhook_id = _crear(ana, organization_id=oid)["id"]
    entrega = _entrega(webhook_id)
    antes = _guardado(webhook_id)

    exigir(
        viewer.post(f"/webhooks/{webhook_id}/rotate-secret", params={"organization_id": oid}), 403
    )
    _reenviar(viewer, webhook_id, entrega, 403, organization_id=oid)
    assert _guardado(webhook_id) == antes


def test_la_vista_global_es_del_administrador_de_instancia(ana):
    """Enseña los de TODAS las organizaciones y los de instancia, con su nombre."""
    WebhookRepository().create(name="de-instancia", url=_URL, event_types=["*"])
    _crear(ana, name="de-equipo")
    exigir(ana.get("/webhooks/global"), 403)

    set_admin(ana.user_id, True)
    nombres = {w["name"]: w["organization_name"] for w in exigir(ana.get("/webhooks/global"))}
    equipo = exigir(ana.get("/organizations"))[0]["name"]
    assert nombres == {"de-instancia": None, "de-equipo": equipo}


# ── Ping ─────────────────────────────────────────────────────────────────────


def test_el_ping_sale_como_una_entrega_real_y_queda_en_el_historial(ana, monkeypatch):
    """Con la plantilla elegida y las cabeceras de firma: es lo que se quiere probar antes de activar."""
    enviados: list[tuple[bytes, dict[str, str]]] = []

    def _post(url, payload, headers):
        enviados.append((payload, headers))
        return 200

    monkeypatch.setattr("api.routes.webhooks._post_pinned_webhook", _post)
    creado = _crear(ana, formato="teams_adaptive_card")
    ruta = f"/webhooks/{creado['id']}"
    assert exigir(ana.get(f"{ruta}/deliveries")) == []

    assert exigir(ana.post(f"{ruta}/ping"))["success"] is True

    ((cuerpo, cabeceras),) = enviados
    mensaje = json.loads(cuerpo)
    assert mensaje["type"] == "message"
    assert mensaje["attachments"][0]["content"]["version"] == "1.5"
    firma = crypto.cabeceras_de_firma(
        secret=creado["secret"], body=cuerpo, timestamp=int(cabeceras["X-Webhook-Timestamp"])
    )
    assert firma.items() <= cabeceras.items()
    assert [d["event_type"] for d in exigir(ana.get(f"{ruta}/deliveries"))] == ["ping"]


@pytest.mark.parametrize("donde", ["_validate_webhook_url", "_post_pinned_webhook"])
def test_un_ping_bloqueado_no_cuenta_por_que(ana, monkeypatch, donde):
    """El motivo del bloqueo SSRF va al log: en la respuesta sería un oráculo de la red interna."""

    def _bloquear(*_args: object) -> object:
        raise ValueError(_MOTIVO)

    webhook_id = _crear(ana)["id"]
    monkeypatch.setattr(f"api.routes.webhooks.{donde}", _bloquear)

    respuesta = ana.post(f"/webhooks/{webhook_id}/ping")
    cuerpo = exigir(respuesta)
    assert (cuerpo["success"], cuerpo["error"]) == (False, "La URL del webhook no está permitida.")
    assert "global" not in respuesta.text


# ── La URL: se resuelve fuera del event loop, tras el rol y sin oráculo ──────


def _rechazar(monkeypatch) -> list[bool]:
    """La resolución falla siempre; devuelve si cada una corrió en el event loop."""
    en_el_loop: list[bool] = []

    def _resolver(url: str, **_: object) -> str:
        try:
            asyncio.get_running_loop()
            en_el_loop.append(True)
        except RuntimeError:
            en_el_loop.append(False)
        raise ValueError(_MOTIVO)

    monkeypatch.setattr("api.routes.webhooks.validate_outbound_url", _resolver)
    return en_el_loop


@pytest.mark.parametrize("metodo", ["post", "patch"])
def test_el_rechazo_ssrf_es_un_422_generico_y_resuelve_fuera_del_loop(ana, monkeypatch, metodo):
    cuerpo = {"name": "x", "url": "https://interno.example.test/hook", "event_types": ["*"]}
    ruta = "/webhooks" if metodo == "post" else f"/webhooks/{_crear(ana)['id']}"
    en_el_loop = _rechazar(monkeypatch)

    respuesta = getattr(ana, metodo)(ruta, json=cuerpo)

    exigir(respuesta, 422)
    assert _MOTIVO not in respuesta.text
    assert en_el_loop == [False], "getaddrinfo no puede correr en el event loop"


def test_un_miembro_sin_rol_de_gestion_no_llega_a_resolver(ana, monkeypatch):
    miembro = abrir_sesion("miembro@example.com")
    oid = crear_equipo(ana, "Equipo", member=miembro)
    en_el_loop = _rechazar(monkeypatch)

    cuerpo = {"name": "x", "url": _URL, "event_types": ["*"], "organization_id": oid}
    exigir(miembro.post("/webhooks", json=cuerpo), 403)
    assert en_el_loop == []


# ── Rotar el secret ──────────────────────────────────────────────────────────


def test_rotar_devuelve_cada_vez_un_secret_nuevo_y_queda_auditado(ana):
    creado = _crear(ana)
    ruta = f"/webhooks/{creado['id']}"

    respuestas = [ana.post(f"{ruta}/rotate-secret") for _ in range(2)]

    rotados = [exigir(r) for r in respuestas]
    secretos = [creado["secret"], *(r["secret"] for r in rotados)]
    assert all(secretos) and len(set(secretos)) == 3
    assert [r["id"] for r in rotados] == [creado["id"]] * 2
    datetime.fromisoformat(rotados[0]["rotated_at"])  # ISO 8601 o lanza
    assert respuestas[0].headers["cache-control"] == "no-store", "lleva un secret: no se cachea"
    # El despachador firma desde ahora con el último, y ninguna vista lo repite.
    assert WebhookRepository().get_secret(creado["id"]) == secretos[-1]
    assert "secret" not in exigir(ana.get(ruta))

    with connect_read() as c:
        rastro = c.execute(
            "SELECT detail FROM audit_log WHERE action = 'webhook.secret_rotated'"
        ).fetchall()
    assert len(rastro) == 2
    for (detalle,) in rastro:
        assert f"resource=webhook:{creado['id']}" in detalle
        assert "secret" not in detalle.replace("secret_rotated", "")


# ── Reenviar una entrega ─────────────────────────────────────────────────────


def test_solo_se_reenvia_lo_que_fallo(ana):
    """El historial dice en qué estado está cada una: la UI ofrece reenviar las fallidas."""
    webhook_id = _crear(ana)["id"]
    fallida, entregada = _entrega(webhook_id), _entrega(webhook_id, "delivered")
    historial = exigir(ana.get(f"/webhooks/{webhook_id}/deliveries"))
    assert {d["id"]: d["estado"] for d in historial} == {fallida: "failed", entregada: "delivered"}

    assert _reenviar(ana, webhook_id, fallida, 202) == {"status": "encolada"}
    _reenviar(ana, webhook_id, entregada, 409)

    with connect_read() as c:
        filas = c.execute("SELECT id, estado, proximo_intento FROM webhook_deliveries").fetchall()
    estados = {f[0]: (f[1], f[2] is not None) for f in filas}
    # Sin próximo intento el job de reintento no la recoge.
    assert estados == {fallida: ("pending", True), entregada: ("delivered", False)}


def test_de_un_webhook_inactivo_no_se_reenvia_hasta_reactivarlo(ana):
    """Aceptarlo sería un «encolada» que el reintento descarta sin enviar nada."""
    webhook_id = _crear(ana)["id"]
    fallida = _entrega(webhook_id)
    exigir(ana.patch(f"/webhooks/{webhook_id}", json={"active": False}))
    antes = _guardado(webhook_id)

    assert "inactivo" in _reenviar(ana, webhook_id, fallida, 409)["detail"]
    assert _guardado(webhook_id) == antes

    exigir(ana.patch(f"/webhooks/{webhook_id}", json={"active": True}))
    _reenviar(ana, webhook_id, fallida, 202)


@pytest.mark.parametrize("de", ["el-mismo-equipo", "otra-organizacion"])
def test_la_entrega_de_otro_webhook_es_404_por_el_propio(ana, de):
    """El par (webhook, entrega) tiene que casar: la ruta no es un atajo a cualquier entrega."""
    otra = ana if de == "el-mismo-equipo" else abrir_sesion("berta@example.com")
    uno, otro = _crear(ana)["id"], _crear(otra)["id"]
    entrega = _entrega(otro)
    antes = _guardado(otro)

    _reenviar(ana, uno, entrega, 404)
    assert _guardado(otro) == antes, "un 404 no puede haber reencolado nada"
