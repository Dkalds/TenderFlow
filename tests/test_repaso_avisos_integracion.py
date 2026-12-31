"""Mi perfil › Avisos: qué me habría llegado, qué plazos vienen y el correo de prueba.

CU-19 — por la API, con Postgres. Solo el transporte del correo es un doble.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest

from db.database import connect
from db.repositories.notification_settings import Entrega
from db.repositories.watchlist import WatchlistRepository
from services import entrega_avisos, repaso_avisos
from services.repaso_avisos import repasar
from shared.dates import hoy_peninsular
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import exigir, insertar
from tests.usuarios import crear_miembro

#: Miércoles, a las 12:00 en la península.
MIERCOLES = datetime(2026, 11, 4, 11, 0, tzinfo=UTC)
AVISOS = "/me/notification-preferences"


@pytest.fixture()
def ana(client) -> Sesion:
    sesion = abrir_sesion("ana@example.com", client)
    exigir(sesion.put("/me/profile", json={"afinidad_keywords": ["SAP"]}))
    return sesion


@pytest.fixture()
def correo(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    envio = MagicMock(return_value=True)
    monkeypatch.setattr(repaso_avisos, "enviar_email_transaccional", envio)
    return envio


def _publicar(id_externo: str, visto: datetime, **campos: Any) -> None:
    sembrar_licitacion(
        id_externo,
        campos.pop("titulo", f"Soporte SAP {id_externo}"),
        **{
            "estado": "PUB",
            "importe": 200_000.0,
            "fecha_limite": (hoy_peninsular() + timedelta(days=40)).isoformat(),
            "primera_extraccion": visto.isoformat(),
            **campos,
        },
    )


def _elegir(sesion: Sesion, tipo: str, canal: str, frecuencia: str) -> None:
    exigir(sesion.put(AVISOS, json=[{"tipo": tipo, "canal": canal, "frecuencia": frecuencia}]))


def _repaso(sesion: Sesion) -> dict[str, Any]:
    return repasar(sesion.user_id, sesion.organization_id, MIERCOLES).model_dump(mode="json")


def test_reparte_lo_que_era_para_ella_segun_sus_ajustes(ana):
    _publicar("R-1", MIERCOLES - timedelta(days=1))
    _publicar("R-2", MIERCOLES - timedelta(days=1, hours=1))
    _publicar("R-3", MIERCOLES - timedelta(days=9))
    _publicar("VIEJA", MIERCOLES - timedelta(days=20))
    _publicar("AJENA", MIERCOLES - timedelta(days=1), titulo="Limpieza de edificios")

    todas = {"perfil.caliente", "perfil.nueva"}
    for tipo in todas:
        _elegir(ana, tipo, "email", "daily")
    repaso = _repaso(ana)
    assert {a["id_externo"] for a in repaso["avisos"]} == {"R-1", "R-2", "R-3"}
    # Dos vistas el martes después de la pasada de la mañana van en el mismo correo.
    assert (repaso["total"], repaso["en_resumen"], repaso["correos"]) == (3, 3, 2)

    for tipo in todas:
        _elegir(ana, tipo, "email", "immediate")
    assert (_repaso(ana)["al_momento"], _repaso(ana)["correos"]) == (3, 0)

    # Sin correo queda la campana; sin la campana, nada, pero el total no cambia.
    for tipo in todas:
        _elegir(ana, tipo, "email", "off")
    assert _repaso(ana)["solo_en_la_app"] == 3
    for tipo in todas:
        _elegir(ana, tipo, "in_app", "off")
    assert (_repaso(ana)["avisos"], _repaso(ana)["total"]) == ([], 3)


def test_los_correos_siguen_los_dias_y_la_hora_elegidos(ana):
    for tipo in ("perfil.caliente", "perfil.nueva"):
        _elegir(ana, tipo, "email", "daily")
    # Lunes y martes a las 12:00, hora peninsular.
    _publicar("L", MIERCOLES - timedelta(days=2))
    _publicar("M", MIERCOLES - timedelta(days=1))
    entrega_avisos.guardar(Entrega(ana.user_id, resumen_hora=14), MIERCOLES)
    assert _repaso(ana)["correos"] == 2
    entrega_avisos.guardar(Entrega(ana.user_id, resumen_dias=(5,), resumen_hora=14), MIERCOLES)
    assert _repaso(ana)["correos"] == 1
    entrega_avisos.guardar(Entrega(ana.user_id, resumen_dias=()), MIERCOLES)
    repaso = _repaso(ana)
    assert (repaso["correos"], repaso["solo_en_la_app"]) == (0, 2)


def test_los_plazos_que_vienen_son_los_de_sus_favoritas_y_oportunidades(ana):
    hoy = hoy_peninsular()
    for id_externo, dias in (("FAV", 8), ("LEJOS", 15), ("LLEVA", 14), ("AJENA", 3)):
        _publicar(
            id_externo,
            datetime.now(UTC) - timedelta(days=60),
            fecha_limite=(hoy + timedelta(days=dias)).isoformat(),
            organo_contratacion="ENAIRE",
        )
    for id_externo in ("FAV", "LEJOS"):
        WatchlistRepository().add_item(ana.user_id, id_externo, ana.organization_id)
    otra = crear_miembro(ana.organization_id, "luis@example.com")
    for licitacion, responsable in (("LLEVA", ana.user_id), ("AJENA", otra)):
        insertar(
            "pursuits",
            organization_id=ana.organization_id,
            licitacion_id=licitacion,
            responsible_user_id=responsable,
            status="qualifying",
        )

    plazos = exigir(ana.get(f"{AVISOS}/repaso"))["plazos"]
    assert [(p["id_externo"], p["organo_contratacion"]) for p in plazos] == [
        ("FAV", "ENAIRE"),
        ("LLEVA", "ENAIRE"),
    ]
    assert plazos[0]["dia"] == (hoy + timedelta(days=8)).isoformat()


def test_la_entrega_se_guarda_y_se_lee_con_las_preferencias(ana):
    assert exigir(ana.get(AVISOS))["entrega"] == {
        "pausa_hasta": None,
        "relevo_user_id": None,
        "resumen_dias": [1, 2, 3, 4, 5, 6, 7],
        "resumen_hora": None,
    }
    luis = crear_miembro(ana.organization_id, "luis@example.com")
    elegida = {
        "pausa_hasta": (hoy_peninsular() + timedelta(days=7)).isoformat(),
        "relevo_user_id": luis,
        "resumen_dias": [1, 3],
        "resumen_hora": 14,
    }
    assert exigir(ana.put(f"{AVISOS}/entrega", json=elegida)) == elegida
    assert exigir(ana.get(AVISOS))["entrega"] == elegida

    # Quitar la pausa quita también a quien relevaba.
    sin_pausa = exigir(ana.put(f"{AVISOS}/entrega", json={**elegida, "pausa_hasta": None}))
    assert (sin_pausa["pausa_hasta"], sin_pausa["relevo_user_id"]) == (None, None)

    # Un relevo que ya no está en el equipo no se enseña: los plazos los recibe ella, y
    # devolverlo tal cual con otro cambio daría un error.
    exigir(ana.put(f"{AVISOS}/entrega", json=elegida))
    with connect() as c:
        c.execute(
            "UPDATE organization_memberships SET status = 'revoked' WHERE user_id = %s", (luis,)
        )
    assert exigir(ana.get(AVISOS))["entrega"] == {**elegida, "relevo_user_id": None}

    ayer = (hoy_peninsular() - timedelta(days=1)).isoformat()
    for mala in ({"pausa_hasta": ayer}, {"resumen_dias": [8]}, {"resumen_hora": 24}):
        assert ana.put(f"{AVISOS}/entrega", json={**elegida, **mala}).status_code == 422


def test_la_prueba_llega_a_su_correo_con_lo_ultimo_que_era_para_ella(ana, correo):
    assert ana.post(f"{AVISOS}/prueba").status_code == 409
    correo.assert_not_called()

    _publicar("ULTIMA", datetime.now(UTC) - timedelta(days=1))
    assert exigir(ana.post(f"{AVISOS}/prueba")) == {"enviado": True}
    assert correo.call_args.kwargs["to_addr"] == "ana@example.com"
    assert "Soporte SAP ULTIMA" in correo.call_args.kwargs["texto"]

    correo.return_value = False
    assert exigir(ana.post(f"{AVISOS}/prueba")) == {"enviado": False}
