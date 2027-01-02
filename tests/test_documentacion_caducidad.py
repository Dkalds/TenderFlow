"""Caducidad de la documentación acreditativa, sin BD (``services/documentacion_caducidad.py``).

El mismo juicio sirve a la pestaña Organización y al paso del cierre que avisa.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from scheduler import pipeline_pasos_impl
from scheduler.pipeline_runs import CANONICAL_STEPS, STEP_DEPS, step_tier
from services import documentacion_caducidad
from services.documentacion_caducidad import (
    categoria_de,
    clave_documento,
    emitir_avisos_de_caducidad,
    estado_de,
    texto_aviso,
    umbral_cruzado,
    vigencias,
)
from shared.dto import OrganizationCertification

HOY = date(2026, 10, 12)


def _en(dias: int) -> date:
    return HOY + timedelta(days=dias)


@pytest.mark.parametrize(
    ("dias", "umbral", "estado"),
    [
        (None, None, "sin_caducidad"),
        (61, None, "vigente"),
        (60, 60, "caduca_pronto"),
        (31, 60, "caduca_pronto"),
        (30, 30, "caduca_pronto"),
        (8, 30, "caduca_pronto"),
        (7, 7, "caduca_pronto"),
        # El último día de vigencia todavía vale: no ha caducado.
        (0, 7, "caduca_pronto"),
        (-1, 0, "caducado"),
        (-400, 0, "caducado"),
    ],
)
def test_umbral_mas_cercano_y_estado(dias, umbral, estado):
    """Solo el umbral más próximo: una pasada que llega tarde no avisa tres veces."""
    vigente_hasta = None if dias is None else _en(dias)
    assert umbral_cruzado(vigente_hasta, HOY) == umbral
    assert estado_de(vigente_hasta, HOY) == (estado, dias)


@pytest.mark.parametrize(
    ("tipo", "categoria"),
    [
        ("certificacion_tecnica", "tecnica"),
        ("corriente_aeat", "administrativa"),
        ("corriente_seguridad_social", "administrativa"),
        ("rolece", "administrativa"),
        ("clasificacion_empresarial", "administrativa"),
    ],
)
def test_categoria_tecnica_o_administrativa(tipo, categoria):
    assert categoria_de(tipo) == categoria


def test_la_clave_del_documento_no_depende_de_mayusculas_ni_espacios():
    """El PUT reemplaza el perfil entero: la fila cambia de id, el documento no."""
    clave = clave_documento("certificacion_tecnica", "iso/iec 27001")
    assert clave_documento("certificacion_tecnica", "  ISO/IEC  27001 ") == clave
    assert clave_documento("corriente_aeat", "iso/iec 27001") != clave


@pytest.mark.parametrize(
    ("dias", "titulo"),
    [(20, "Caduca en 20 días"), (1, "Caduca mañana"), (0, "Caduca hoy"), (-3, "Ha caducado")],
)
def test_texto_del_aviso(dias, titulo):
    encabezado, detalle = texto_aviso("Certificado AEAT", _en(dias), dias)
    assert encabezado == titulo
    assert "Certificado AEAT" in detalle
    assert _en(dias).isoformat() in detalle


def test_vigencias_ordenadas_por_la_proxima_caducidad():
    """Lo caducado primero y lo que no declara caducidad al final."""
    seguridad_social = "corriente_seguridad_social"
    declarados = [
        OrganizationCertification(nombre="ISO 9001", vigente_hasta=_en(200)),
        OrganizationCertification(nombre="ROLECE", tipo="rolece", vigente_hasta=None),
        OrganizationCertification(nombre="AEAT", tipo="corriente_aeat", vigente_hasta=_en(20)),
        OrganizationCertification(nombre="SS", tipo=seguridad_social, vigente_hasta=_en(-2)),
    ]

    assert [
        (f.nombre, f.estado, f.dias_restantes, f.categoria) for f in vigencias(declarados, HOY)
    ] == [
        ("SS", "caducado", -2, "administrativa"),
        ("AEAT", "caduca_pronto", 20, "administrativa"),
        ("ISO 9001", "vigente", 200, "tecnica"),
        ("ROLECE", "sin_caducidad", None, "administrativa"),
    ]


def test_un_documento_administrativo_no_se_acredita_por_una_persona():
    """La AEAT certifica a la empresa: declararla como título del equipo es un error."""
    with pytest.raises(ValueError, match="empresa"):
        OrganizationCertification(nombre="AEAT", tipo="corriente_aeat", ambito="team")


def test_una_fila_guardada_sin_tipo_es_certificacion_tecnica():
    antigua = OrganizationCertification.model_validate({"nombre": "ENS", "ambito": "company"})
    assert antigua.tipo == "certificacion_tecnica"


def test_el_paso_diario_va_antes_del_reparto_y_es_advisory():
    """Antes de `event_dispatch` para que el aviso salga en la misma pasada; un fallo
    lo recupera la siguiente y no puede tumbar la ingesta."""
    assert CANONICAL_STEPS.index("documentacion_avisos") < CANONICAL_STEPS.index("event_dispatch")
    assert step_tier("documentacion_avisos") == "advisory"
    assert "documentacion_avisos" not in STEP_DEPS


def test_el_paso_corre_una_vez_al_dia(monkeypatch):
    ventanas: list[tuple[str, int]] = []
    llamadas: list[str] = []

    def _periodico(nombre, ttl, fn):
        ventanas.append((nombre, ttl))
        fn()
        return "ok"

    monkeypatch.setattr(pipeline_pasos_impl, "_run_periodic", _periodico)
    monkeypatch.setattr(
        documentacion_caducidad,
        "emitir_avisos_de_caducidad",
        lambda: llamadas.append("emitir") or 3,
    )

    assert pipeline_pasos_impl._run_documentacion_avisos() == "ok"
    assert ventanas == [("documentacion_avisos", pipeline_pasos_impl._VENTANA_DIARIA_SEGUNDOS)]
    assert llamadas == ["emitir"]


# ── El productor, con la BD sustituida ───────────────────────────────────────


@pytest.fixture
def outbox(monkeypatch) -> dict[str, Any]:
    """Documentos y miembros de mentira, y un outbox en memoria."""
    estado: dict[str, Any] = {"documentos": [], "miembros": {}, "eventos": []}

    def append(event_type, aggregate_id, aggregate_type, payload, *, organization_id=None):
        estado["eventos"].append(
            {
                "event_type": event_type,
                "aggregate": (aggregate_type, aggregate_id),
                "payload": payload,
                "organization_id": organization_id,
            }
        )

    def get(aggregate_type, aggregate_id, *, event_type=None, limit=1000):
        return [
            e
            for e in estado["eventos"]
            if e["aggregate"] == (aggregate_type, aggregate_id)
            and event_type in (None, e["event_type"])
        ]

    monkeypatch.setattr("db.events.append_domain_event", append)
    monkeypatch.setattr("db.events.get_events", get)
    monkeypatch.setattr(
        "db.repositories.organization_capabilities.OrganizationCapabilitiesRepository."
        "documentos_que_caducan_hasta",
        lambda _self, _hasta: estado["documentos"],
    )
    monkeypatch.setattr(
        "db.repositories.organizations.OrganizationRepository.list_members",
        lambda _self, org: estado["miembros"].get(org, []),
    )
    return estado


def _miembro(user_id: int, role: str = "owner") -> dict:
    return {"user_id": user_id, "status": "active", "role": role}


def _documento(org: int, nombre: str, vigente_hasta: object, tipo: str | None = None) -> dict:
    return {
        "organization_id": org,
        "nombre": nombre,
        "tipo": tipo,
        "vigente_hasta": vigente_hasta,
    }


def test_dos_documentos_de_la_misma_organizacion_y_fecha_avisan_cada_uno(outbox):
    outbox["miembros"] = {1: [_miembro(5)]}
    outbox["documentos"] = [
        _documento(1, "ISO 9001", _en(20)),
        _documento(1, "ROLECE", _en(20), "rolece"),
    ]

    assert emitir_avisos_de_caducidad(HOY) == 2
    assert emitir_avisos_de_caducidad(HOY) == 0  # el mismo umbral no se repite

    primero, segundo = (e["payload"] for e in outbox["eventos"])
    assert primero["documento_id"] != segundo["documento_id"]
    # Sin tipo es una certificación técnica, que es lo que guarda el perfil por defecto.
    assert (primero["tipo"], primero["categoria"]) == ("certificacion_tecnica", "tecnica")
    assert primero["seguidores"] == [{"user_id": 5, "organization_id": 1}]
    # El agregado ya está escrito en producción: cambiarlo reenvía todos los avisos.
    assert {e["aggregate"][0] for e in outbox["eventos"]} == {"documento_organizacion"}


def test_una_organizacion_sin_quien_renueve_no_corta_el_barrido(outbox):
    outbox["miembros"] = {1: [_miembro(4, "member")], 2: [_miembro(6)]}
    outbox["documentos"] = [_documento(org, "ISO 9001", _en(5)) for org in (1, 2)]

    assert emitir_avisos_de_caducidad(HOY) == 1
    assert [e["organization_id"] for e in outbox["eventos"]] == [2]


@pytest.mark.parametrize(
    ("vigente_hasta", "umbrales"),
    [
        (f"{_en(25).isoformat()}T23:00:00+00:00", [30]),
        (_en(-1).isoformat(), [0]),
        ("", []),
    ],
)
def test_la_fecha_de_la_fila_puede_llegar_como_texto_con_hora(outbox, vigente_hasta, umbrales):
    outbox["miembros"] = {1: [_miembro(5)]}
    outbox["documentos"] = [_documento(1, "AEAT", vigente_hasta, "aeat")]

    emitir_avisos_de_caducidad(HOY)

    assert [e["payload"]["umbral"] for e in outbox["eventos"]] == umbrales
