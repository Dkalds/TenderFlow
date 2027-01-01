"""Escenario de la documentación acreditativa: declararla y enterarse antes de que caduque.

El aviso no lo pide nadie: lo escribe el paso ``documentacion_avisos`` del
cierre de la pasada y lo reparte el despachador del outbox. El escenario los
corre a mano, en ese orden, como lo haría la pasada.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from shared.dates import hoy_peninsular
from tests.escenarios import abrir_sesion
from tests.recorridos import bandeja, crear_equipo, exigir

pytestmark = pytest.mark.usefixtures("kdf_barato")

# El «hoy» de la aplicación, que el test fija: sin eso fallaba si la pasada cruzaba medianoche.
HOY = hoy_peninsular()


def _dentro_de(dias: int) -> str:
    return (HOY + timedelta(days=dias)).isoformat()


def test_cu30_la_documentacion_avisa_antes_de_caducar_a_quien_la_renueva(
    client, api_db, monkeypatch
):
    """CU-30 — tipos de documento, estado por vigencia y avisos de caducidad una sola vez."""
    from scheduler.jobs.event_dispatch import dispatch_pending
    from scheduler.pipeline_pasos_impl import _run_documentacion_avisos
    from services.documentacion_caducidad import emitir_avisos_de_caducidad

    monkeypatch.setattr("api.routes.organizations_capacidad.hoy_peninsular", lambda: HOY)
    monkeypatch.setattr("services.documentacion_caducidad.hoy_peninsular", lambda: HOY)

    duena = abrir_sesion("docs-duena@example.com", client, nombre="Duena")
    admin = abrir_sesion("docs-admin@example.com", nombre="Admin")
    miembro = abrir_sesion("docs-miembro@example.com", nombre="Miembro")
    oid = crear_equipo(duena, "Integradora Docs", admin=admin, member=miembro)
    ruta = f"/organizations/{oid}/capabilities"

    # La documentación administrativa no la acredita una persona.
    de_persona = {"nombre": "AEAT", "tipo": "corriente_aeat", "ambito": "team"}
    exigir(duena.put(ruta, json={"certificaciones": [de_persona]}), 422)

    aeat = {
        "nombre": "Certificado AEAT",
        "tipo": "corriente_aeat",
        "vigente_hasta": _dentro_de(20),
    }
    seguridad_social = {
        "nombre": "Certificado Seguridad Social",
        "tipo": "corriente_seguridad_social",
        "vigente_hasta": _dentro_de(-3),
    }
    perfil = {
        "certificaciones": [
            {"nombre": "ISO/IEC 27001", "vigente_hasta": _dentro_de(400)},
            aeat,
            seguridad_social,
            {"nombre": "Inscripción ROLECE", "tipo": "rolece"},
        ]
    }
    exigir(duena.put(ruta, json=perfil))

    # Cualquiera del equipo ve el estado de cada documento, por la próxima caducidad.
    vigencias = exigir(miembro.get(ruta))["vigencias"]
    assert [(v["nombre"], v["estado"], v["dias_restantes"]) for v in vigencias] == [
        ("Certificado Seguridad Social", "caducado", -3),
        ("Certificado AEAT", "caduca_pronto", 20),
        ("ISO/IEC 27001", "vigente", 400),
        ("Inscripción ROLECE", "sin_caducidad", None),
    ]

    # La admin no quiere estos avisos en la campana: lo dice en Ajustes.
    apagado = {"tipo": "organizacion.documento_caduca", "canal": "in_app", "frecuencia": "off"}
    exigir(admin.put("/me/notification-preferences", json=[apagado]))

    # El cierre: el paso diario escribe en el outbox y el despachador reparte.
    assert _run_documentacion_avisos() == "ok"
    dispatch_pending()

    avisos = {a["title"]: a for a in bandeja(duena, oid)["items"]}
    assert set(avisos) == {
        "Caduca en 20 días: Certificado AEAT",
        "Ha caducado: Certificado Seguridad Social",
    }
    assert all(a["type"].startswith("documentacion_caduca:") for a in avisos.values())
    assert all(a["licitacion_id"] is None and not a["read"] for a in avisos.values())
    # Ni a quien lo apagó ni a quien no puede renovarlo.
    assert bandeja(admin, oid)["items"] == []
    assert bandeja(miembro, oid)["items"] == []

    # Una vez por umbral y documento: otra pasada el mismo día no repite.
    assert emitir_avisos_de_caducidad() == 0

    # Renovado: deja de estar a punto de caducar y no hay nada que avisar.
    aeat["vigente_hasta"] = _dentro_de(300)
    renovado = exigir(duena.put(ruta, json=perfil))["vigencias"]
    assert {v["nombre"]: v["estado"] for v in renovado}["Certificado AEAT"] == "vigente"
    assert emitir_avisos_de_caducidad() == 0
