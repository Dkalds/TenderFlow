"""Correos en la consola: los que salieron, los que fallaron y los que esperan."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr

from api.routes.admin_correos import componer_dias
from db.database import connect
from db.events import append_domain_event, claim_channel, complete_channel, release_channel
from shared.dates import hoy_peninsular
from tests.claves import clave_de_prueba, dueno_de_prueba
from tests.recorridos import insertar
from tests.usuarios import crear_usuario_con_organizacion

RUTA = "/api/v1/admin/correos"

HOY = date(2026, 12, 31)
_AYER = HOY - timedelta(days=1)


def test_lo_no_medido_no_sale_como_cero() -> None:
    contados = (_AYER, {(_AYER, "resumen_enviado"): 3})
    eventos = (_AYER, {(_AYER, "enviado"): 5, (HOY, "rebote"): 1})

    *_, antes, ayer, hoy = componer_dias(HOY, contados, eventos, proveedor_informa=True)
    # Antes de que se contara no hay cifra; desde entonces, un día sin correos sí es cero.
    assert (antes.resumenes, antes.aceptados, antes.rebotes) == (None, None, None)
    assert (ayer.resumenes, ayer.avisos, ayer.aceptados, ayer.rebotes) == (3, 0, 5, 0)
    assert (hoy.resumenes, hoy.rebotes, hoy.quejas) == (0, 1, 0)

    callado = componer_dias(HOY, contados, eventos, proveedor_informa=False)
    assert {(d.rebotes, d.quejas) for d in callado} == {(None, None)}


@pytest.fixture()
def admin(client) -> dict[str, str]:
    clave = clave_de_prueba("ops", scopes="*", user_id=dueno_de_prueba("admin", admin=True))
    return {"X-API-Key": clave}


def _hace(horas: int) -> str:
    return (datetime.now(UTC) - timedelta(hours=horas)).isoformat()


def _digest(user_id: int, licitacion: str, horas: int, **campos: Any) -> None:
    fila = {"entry_id": 1, "frequency": "daily", "matched_at": _hace(horas), **campos}
    insertar(
        "pending_digests",
        user_key=f"uk-{user_id}",
        user_id=user_id,
        recipient_email="privada@correos.test",
        licitacion_id=licitacion,
        **fila,
    )


def _aviso(organizacion: int) -> int:
    payload = {
        "pursuit_id": 1,
        "licitacion_id": "L",
        "actor_user_id": 1,
        "responsible_user_id": 2,
    }
    return append_domain_event(
        "pursuit.assigned", 1, "pursuit", payload, organization_id=organizacion
    )


def test_la_consola_dice_que_salio_que_fallo_y_que_espera(client, admin) -> None:
    ana, org_ana = crear_usuario_con_organizacion("ana@correos.test")
    luis, _ = crear_usuario_con_organizacion("luis@correos.test")
    hoy = hoy_peninsular()
    with connect() as c:
        c.execute(
            "INSERT INTO uso_diario (dia, evento, propiedad, valor, n) VALUES (%s, %s, '', '', 4)",
            (hoy, "resumen_enviado"),
        )
    insertar("email_eventos", proveedor="smtp", tipo="enviado")
    for detalle in ("resumen:network", "resumen:network", "contrasena:recipient_rejected"):
        insertar("ops_events", ts=_hace(0), event_type="correo_fallido", detail=detalle)
    insertar("ops_events", ts=_hace(24 * 9), event_type="correo_fallido", detail="aviso:smtp")
    # Dos de Ana, una fuera de plazo; una de Luis; y otra que ya salió.
    _digest(ana, "L1", 50)
    _digest(ana, "L2", 1)
    _digest(luis, "L3", 1)
    _digest(luis, "L4", 500, sent=1)
    # El que falló libera su reclamo y no deja fila; el completado ya no espera.
    fallido, completado = _aviso(org_ana), _aviso(org_ana)
    for evento in (fallido, completado):
        assert claim_channel(evento, "digest")
    release_channel(fallido, "digest")
    complete_channel(completado, "digest")

    resp = client.get(RUTA, headers=admin)

    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    assert len(cuerpo["dias"]) == 7
    de_hoy = cuerpo["dias"][-1]
    assert (de_hoy["dia"], de_hoy["resumenes"], de_hoy["avisos"]) == (hoy.isoformat(), 4, 0)
    assert de_hoy["aceptados"] == 1
    assert cuerpo["proveedor_informa"] is False
    assert (de_hoy["rebotes"], de_hoy["quejas"]) == (None, None)
    assert [(f["tipo"], f["motivo"], f["n"]) for f in cuerpo["fallos"]] == [
        ("resumen", "network", 2),
        ("contrasena", "recipient_rejected", 1),
    ]
    en_cola = cuerpo["resumenes_en_cola"]
    assert (en_cola["pendientes"], en_cola["atrasados"], en_cola["usuarios"]) == (3, 1, 2)
    assert en_cola["desde"] < _hace(49)
    avisos = cuerpo["avisos_en_cola"]
    assert (avisos["pendientes"], avisos["atrasados"], avisos["organizaciones"]) == (1, 0, 1)
    assert "@" not in resp.text


@pytest.mark.parametrize(
    ("backend", "secreto", "informa"),
    [
        ("smtp", "whsec_c2VjcmV0bw==", False),
        ("resend", "", False),
        ("resend", "whsec_c2VjcmV0bw==", True),  # pragma: allowlist secret -- literal de test
    ],
)
def test_el_proveedor_informa_solo_con_su_webhook_puesto(
    client, admin, monkeypatch, backend: str, secreto: str, informa: bool
) -> None:
    from config.settings import settings

    monkeypatch.setattr(settings, "EMAIL_BACKEND", backend)
    monkeypatch.setattr(settings, "EMAIL_WEBHOOK_SECRET", SecretStr(secreto))

    assert client.get(RUTA, headers=admin).json()["proveedor_informa"] is informa


def test_quien_no_es_admin_no_ve_los_correos(client) -> None:
    resp = client.get(RUTA, headers={"X-API-Key": clave_de_prueba("curioso", scopes="*")})
    assert resp.status_code == 403
