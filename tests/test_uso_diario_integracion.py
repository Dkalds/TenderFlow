"""Los totales diarios de uso (``uso_diario``) contra Postgres.

Lo que se fija: que cada evento de la web y cada correo que sale suman en el día,
y que no poder contar no rompe ni la respuesta ni el envío.
"""

from __future__ import annotations

import re
from unittest.mock import patch

from db.database import connect_read
from db.events import append_domain_event
from db.repositories import uso_diario
from scheduler.jobs.event_dispatch import dispatch_pending
from scheduler.watchlist_alerts import send_pending_digests
from shared.dates import hoy_peninsular
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar
from tests.usuarios import crear_miembro, crear_usuario_con_organizacion

_SITIO = "https://app.example.test"


def _totales() -> dict[tuple[str, str, str], int]:
    with connect_read() as c:
        filas = c.execute(
            "SELECT evento, propiedad, valor, n FROM uso_diario WHERE dia = %s", (hoy_peninsular(),)
        ).fetchall()
    return {(f[0], f[1], f[2]): f[3] for f in filas}


def _digest_pendiente(correo: str, regla: int) -> None:
    insertar(
        "pending_digests",
        user_key=f"clave-{correo}",
        user_id=None,
        recipient_email=correo,
        entry_id=regla,
        licitacion_id="USO-1",
        frequency="daily",
        matched_at="2026-12-29",
    )


def test_cada_evento_de_la_web_suma_en_su_dia(client, auth):
    for espacio in ("radar", "radar", "mercado"):
        respuesta = client.post(
            "/api/v1/telemetria/eventos",
            json={
                "evento": "espacio_abierto",
                "propiedades": {"espacio": espacio, "email": "a@b.c"},
            },
            headers=auth,
        )
        assert respuesta.status_code == 204

    assert _totales() == {
        ("espacio_abierto", "", ""): 3,
        ("espacio_abierto", "espacio", "radar"): 2,
        ("espacio_abierto", "espacio", "mercado"): 1,
    }


def test_los_correos_enviados_se_cuentan_y_llevan_su_marca(tmp_db):
    sembrar_licitacion("USO-1", "Soporte SAP", estado="PUB", fecha_limite="2027-03-01")
    _digest_pendiente("uno@uso.test", 1)
    _digest_pendiente("dos@uso.test", 2)
    actor, org_id = crear_usuario_con_organizacion("actor@uso.test")
    responsable = crear_miembro(org_id, "responsable@uso.test")
    for pursuit_id in (1, 2):
        append_domain_event(
            "pursuit.assigned",
            pursuit_id,
            "pursuit",
            {
                "pursuit_id": pursuit_id,
                "licitacion_id": "USO-1",
                "actor_user_id": actor,
                "responsible_user_id": responsable,
                "titulo": "Soporte SAP",
            },
            organization_id=org_id,
            actor_id=actor,
        )

    with (
        patch("services.app_urls.frontend_base_url", return_value=_SITIO),
        # Uno de los dos resúmenes no sale: no cuenta.
        patch(
            "scheduler.watchlist_alerts.enviar_email_transaccional", side_effect=[True, False]
        ) as resumen,
        patch("observability.alerts.enviar_email_transaccional", return_value=True) as aviso,
    ):
        assert send_pending_digests("daily") == 1
        dispatch_pending()

    assert _totales() == {("resumen_enviado", "", ""): 1, ("aviso_enviado", "", ""): 2}

    def marcas(envio) -> list[str]:
        patron = r"/detalle\?lic=USO-1&correo=(\S+)\.ficha\n"
        return [re.search(patron, c.kwargs["texto"]).group(1) for c in envio.call_args_list]

    assert re.fullmatch(r"resumen\.\d{10}-daily", marcas(resumen)[0])
    # Los dos avisos salen en la misma pasada y son correos distintos.
    assert len(set(marcas(aviso))) == 2
    assert all(re.fullmatch(r"aviso\.\d{10}-\d{1,2}", m) for m in marcas(aviso))


def test_no_poder_contar_no_rompe_la_respuesta(client, auth, monkeypatch):
    def _caida():
        raise RuntimeError("sin base")

    monkeypatch.setattr(uso_diario, "connect", _caida)
    respuesta = client.post(
        "/api/v1/telemetria/eventos", json={"evento": "vista_guardada"}, headers=auth
    )
    assert respuesta.status_code == 204
