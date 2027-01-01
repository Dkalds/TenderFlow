"""Webhooks salientes contra Postgres: qué se guarda, cómo se firma y qué se reintenta.

El vector de la firma, sin BD, está en ``tests/test_unit_webhook_firma_v2.py``.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest

from config import settings
from db import webhooks as wh
from db.database import connect
from db.events import append_domain_event, count_pending_events
from db.repositories.webhooks import WebhookRepository, crear_entrega, pendientes_de_reintento
from scheduler.jobs import event_dispatch
from shared import crypto

_CLAVE = "clave-maestra-de-prueba-32-caracteres!!"  # pragma: allowlist secret
_MOMENTO = "2026-09-14T10:00:00+00:00"

repo = WebhookRepository()

pytestmark = pytest.mark.usefixtures("tmp_db")


@pytest.fixture(params=["", _CLAVE], ids=["sin-clave-maestra", "con-clave-maestra"])
def clave(request, monkeypatch) -> str:
    """Sin clave maestra (dev) el secret se guarda en claro; con ella, un sentinel."""
    _poner_clave(monkeypatch, request.param)
    return str(request.param)


def _poner_clave(monkeypatch, valor: str) -> None:
    for modulo in ("db.webhooks", "db.repositories.webhooks"):
        monkeypatch.setattr(f"{modulo}._get_webhook_master_key", lambda: valor)


@pytest.fixture()
def post(dns_de_example_com):
    """La salida HTTP, que responde 200."""
    with patch("db.webhooks.pinned_https_request", return_value=MagicMock(status_code=200)) as p:
        yield p


def _crear(**campos: object) -> tuple[int, str]:
    datos = {"name": "hook", "url": "https://example.com/hook", "event_types": ["watchlist_match"]}
    return repo.create(**{**datos, **campos})


def _leer(webhook_id: int) -> dict:
    return next(w for w in repo.list_all() if w["id"] == webhook_id)


def _columna(webhook_id: int) -> str:
    with connect() as c:
        fila = c.execute("SELECT secret FROM webhooks WHERE id = %s", (webhook_id,)).fetchone()
    return str(fila[0])


def _entregar(webhook_id: int) -> bool:
    """Una entrega como la hace el despachador: fila de suscriptor + ``entregar_firmado``."""
    fila = next(f for f in repo.list_active_subscribers() if f["id"] == webhook_id)
    return wh.entregar_firmado(
        webhook_id=webhook_id,
        url=str(fila["url"]),
        stored_secret=str(fila["secret"]),
        event_type="watchlist_match",
        body=b'{"event":"watchlist_match","data":{"id":1}}',
        momento_iso=_MOMENTO,
    )


# ── El secret: qué queda en la columna y con qué se firma ────────────────────


def test_se_firma_con_el_secret_que_tiene_el_receptor_y_tras_rotar_con_el_nuevo(clave, post):
    webhook_id, inicial = _crear()
    assert len(inicial) > 16
    assert _columna(webhook_id) == (crypto.DERIVED_SECRET_SENTINEL if clave else inicial)
    assert _entregar(webhook_id) is True

    nuevo, _ = repo.rotate_secret(webhook_id)
    assert nuevo != inicial
    assert repo.get_secret(webhook_id) == nuevo
    if clave:
        columna = _columna(webhook_id)
        assert columna.startswith(crypto.DERIVED_SECRET_SENTINEL_V2_PREFIX)
        assert nuevo not in columna, "la columna no puede contener nada firmable"
    assert _entregar(webhook_id) is True

    assert post.call_count == 2
    for llamada, secret in zip(post.call_args_list, (inicial, nuevo), strict=True):
        firma = crypto.cabeceras_de_firma(
            secret=secret,
            body=llamada.kwargs["body"],
            timestamp=crypto.segundos_unix(_MOMENTO),
        )
        assert firma.items() <= llamada.kwargs["headers"].items()


def test_un_webhook_legacy_sale_de_la_rotacion_derivado(monkeypatch):
    """La «rotación manual» que RFC 049 dejaba pendiente para los secrets en claro."""
    _poner_clave(monkeypatch, "")
    webhook_id, en_claro = _crear()
    _poner_clave(monkeypatch, _CLAVE)

    rotado, _ = repo.rotate_secret(webhook_id)
    assert _columna(webhook_id).startswith(crypto.DERIVED_SECRET_SENTINEL_V2_PREFIX)
    assert repo.get_secret(webhook_id) == rotado != en_claro


def test_sin_la_clave_maestra_no_sale_nada_y_la_entrega_espera(post, monkeypatch):
    _poner_clave(monkeypatch, _CLAVE)
    webhook_id, _ = _crear()
    post.return_value.status_code = 503
    assert _entregar(webhook_id) is False
    (pendiente,) = pendientes_de_reintento(ahora="2999-01-01T00:00:00+00:00")
    post.reset_mock()

    _poner_clave(monkeypatch, "")  # el proceso que despacha no la tiene
    with pytest.raises(ValueError, match="master_key"):
        _entregar(webhook_id)
    assert wh.reenviar(pendiente) is False
    assert repo.get_secret(webhook_id) is None

    post.assert_not_called()
    # Ni gasta intentos ni cuenta como fallo del receptor: sale cuando haya clave.
    assert pendientes_de_reintento(ahora="2999-01-01T00:00:00+00:00") == [pendiente]
    assert _leer(webhook_id)["failure_count"] == 0


def test_rotar_fuera_de_la_organizacion_no_encuentra_la_fila():
    webhook_id, _ = _crear(organization_id=11)
    assert repo.rotate_secret(webhook_id, organization_id=12) is None
    assert repo.rotate_secret(999_999) is None
    assert repo.rotate_secret(webhook_id, organization_id=11) is not None


# ── La entrega y su reintento ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:9999/hook", "https://10.0.0.1.nip.io/hook"], ids=["ip", "rebinding"]
)
def test_un_destino_privado_se_rechaza_tambien_al_entregar(post, url):
    """No solo en el alta y el ping: cierra la ventana TOCTOU del DNS."""
    webhook_id, _ = _crear(url=url)

    assert _entregar(webhook_id) is False
    post.assert_not_called()
    assert _leer(webhook_id)["failure_count"] == 1


@pytest.mark.parametrize("entorno", ["prod", "staging"])
def test_sin_lista_de_hosts_no_sale_nada_en_produccion(post, monkeypatch, entorno):
    """Ni lo nuevo ni lo que ya esperaba: las dos salidas leen la misma lista."""
    webhook_id, _ = _crear()
    post.return_value.status_code = 503
    assert _entregar(webhook_id) is False
    (pendiente,) = pendientes_de_reintento(ahora="2999-01-01T00:00:00+00:00")
    post.reset_mock()
    monkeypatch.setattr(settings, "WEBHOOK_ALLOWED_HOSTS", "")
    monkeypatch.setattr(settings, "ENV", entorno)

    with pytest.raises(ValueError, match="WEBHOOK_ALLOWED_HOSTS"):
        _entregar(webhook_id)
    assert wh.reenviar(pendiente) is False

    post.assert_not_called()
    # Ni gasta intentos ni cuenta como fallo del receptor.
    assert pendientes_de_reintento(ahora="2999-01-01T00:00:00+00:00") == [pendiente]
    assert _leer(webhook_id)["failure_count"] == 0


def test_sin_lista_de_hosts_el_evento_espera_y_sale_cuando_la_hay(post, monkeypatch):
    """Los reparte el proceso que toque: a uno mal configurado no se le pierde ninguno."""
    webhook_id, _ = _crear(event_types=["ficha.extraida"])
    for i in range(wh._MAX_FAILURES_BEFORE_DISABLE):
        append_domain_event("ficha.extraida", f"LIC-{i}", "licitacion", {"id_externo": f"LIC-{i}"})
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(settings, "WEBHOOK_ALLOWED_HOSTS", "")

    event_dispatch.dispatch_pending()
    post.assert_not_called()
    assert count_pending_events() == wh._MAX_FAILURES_BEFORE_DISABLE
    assert _leer(webhook_id)["active"] == 1

    monkeypatch.setattr(settings, "WEBHOOK_ALLOWED_HOSTS", "example.com")
    event_dispatch.dispatch_pending()
    assert post.call_count == wh._MAX_FAILURES_BEFORE_DISABLE
    assert count_pending_events() == 0


def test_los_reintentos_van_por_turnos_de_organizacion():
    primero, _ = _crear(organization_id=11)
    segundo, _ = _crear(organization_id=11)
    ajeno, _ = _crear(organization_id=12)
    for minuto, webhook_id in enumerate((primero, primero, segundo, ajeno)):
        crear_entrega(
            webhook_id=webhook_id,
            event_type="watchlist_match",
            payload_json="{}",
            delivery_uid=f"uid-{minuto}",
            estado="pending",
            status_code=503,
            success=False,
            proximo_intento=f"2026-12-01T00:0{minuto}:00+00:00",
            error=None,
        )

    lote = pendientes_de_reintento(ahora="2999-01-01T00:00:00+00:00", limit=2)

    assert [entrega["webhook_id"] for entrega in lote] == [primero, ajeno]


def test_el_reintento_reenvia_la_misma_entrega_con_su_sello_original(post, monkeypatch):
    """El sello sale de ``webhook_deliveries.created_at``: con uno regenerado, el mismo
    evento tendría dos firmas v2 y el reintento quedaría fuera de la ventana del receptor."""
    webhook_id, _ = _crear()
    post.return_value.status_code = 503
    assert _entregar(webhook_id) is False
    primera = post.call_args.kwargs

    (entrega,) = pendientes_de_reintento(ahora="2999-01-01T00:00:00+00:00")
    sello = int(primera["headers"]["X-Webhook-Timestamp"])
    assert crypto.segundos_unix(entrega["created_at"]) == sello == crypto.segundos_unix(_MOMENTO)
    assert primera["headers"]["X-Webhook-Delivery"] == entrega["delivery_uid"]

    # El reloj avanza un día entre el primer intento y el reintento.
    manana = wh.now_utc() + timedelta(days=1)
    monkeypatch.setattr(wh, "now_utc", lambda: manana)
    post.return_value.status_code = 200
    assert wh.reenviar(entrega) is True
    segunda = post.call_args.kwargs

    assert segunda["body"] == primera["body"]
    iguales = ["Timestamp", "Signature", "Signature-V2", "Delivery"]
    for cabecera in (f"X-Webhook-{sufijo}" for sufijo in iguales):
        assert segunda["headers"][cabecera] == primera["headers"][cabecera], cabecera

    with connect() as c:
        estado = c.execute(
            "SELECT estado, intentos FROM webhook_deliveries WHERE id = %s", (entrega["id"],)
        ).fetchone()
    assert tuple(estado) == ("delivered", 2)


def test_un_webhook_desactivado_no_recibe_lo_que_quedo_pendiente(post):
    """Quien lo apaga deja de mandar datos a esa dirección, también por el reintento."""
    webhook_id, _ = _crear()
    post.return_value.status_code = 503
    assert _entregar(webhook_id) is False
    (pendiente,) = pendientes_de_reintento(ahora="2999-01-01T00:00:00+00:00")
    post.reset_mock()
    repo.update(webhook_id, name=None, url=None, event_types=None, active=False)

    assert wh.reenviar(pendiente) is False

    post.assert_not_called()
    assert pendientes_de_reintento(ahora="2999-01-01T00:00:00+00:00") == []
    # En el historial, para poder reenviarla a mano si se vuelve a activar.
    assert [e["estado"] for e in repo.list_deliveries(webhook_id)] == ["failed"]


def test_los_fallos_seguidos_desactivan_el_webhook_y_un_exito_los_borra():
    webhook_id, _ = _crear()
    for _ in range(3):
        wh._record_delivery(webhook_id, 500, False)
    assert _leer(webhook_id)["failure_count"] == 3

    wh._record_delivery(webhook_id, 200, True)
    assert _leer(webhook_id)["failure_count"] == 0

    for _ in range(wh._MAX_FAILURES_BEFORE_DISABLE):
        wh._record_delivery(webhook_id, 500, False)
    hook = _leer(webhook_id)
    assert hook["active"] == 0
    assert hook["failure_count"] >= wh._MAX_FAILURES_BEFORE_DISABLE


# ── El repositorio ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "cambio",
    [
        {},  # sin `SET` no hay UPDATE que emitir
        {"url": "https://otro.example/h"},
        {"event_types": ["watchlist_match", "tender_closing"]},  # CSV en la tabla
        {"active": False},  # 0/1 en la tabla
    ],
    ids=str,
)
def test_update_cambia_solo_lo_que_se_le_pasa(cambio):
    webhook_id, _ = _crear()
    antes = _leer(webhook_id)
    campos = dict.fromkeys(("name", "url", "event_types", "active"))

    assert repo.update(webhook_id, **{**campos, **cambio}) is True
    assert _leer(webhook_id) == {**antes, **cambio}


def test_update_de_un_id_inexistente_devuelve_false():
    assert repo.update(999_999, name="x", url=None, event_types=None, active=None) is False


@pytest.mark.schema_propio  # tira `webhook_deliveries`
def test_list_deliveries_degrada_a_vacio_si_la_consulta_falla():
    """Un error al leer el historial no tumba la respuesta."""
    webhook_id, _ = _crear()
    with connect() as conn:
        conn.execute("DROP TABLE webhook_deliveries")

    assert repo.list_deliveries(webhook_id) == []
