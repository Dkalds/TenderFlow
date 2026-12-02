"""Caducidad de la documentación acreditativa: el juicio puro (sin BD).

``services/documentacion_caducidad.py`` decide, para un documento declarado en
el perfil de capacidad, en qué estado está, qué umbral de aviso ha cruzado y
con qué texto se avisa. Se prueba entero sin base de datos: el mismo juicio
sirve a la pestaña Organización y al paso del cierre que avisa.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from services.documentacion_caducidad import (
    UMBRALES_DIAS,
    categoria_de,
    clave_documento,
    estado_de,
    texto_aviso,
    umbral_cruzado,
    vigencias,
)
from shared.dto import OrganizationCertification

HOY = date(2026, 10, 12)


def _en(dias: int) -> date:
    return HOY + timedelta(days=dias)


def test_los_umbrales_son_los_del_producto():
    """60, 30 y 7 días antes, y al caducar (0)."""
    assert UMBRALES_DIAS == (60, 30, 7, 0)


@pytest.mark.parametrize(
    ("vigente_hasta", "umbral"),
    [
        (None, None),
        (_en(61), None),
        (_en(60), 60),
        (_en(31), 60),
        (_en(30), 30),
        (_en(8), 30),
        (_en(7), 7),
        # El último día de vigencia todavía vale: no ha caducado.
        (_en(0), 7),
        (_en(-1), 0),
        (_en(-400), 0),
    ],
)
def test_umbral_cruzado_es_el_mas_cercano(vigente_hasta, umbral):
    """Solo el umbral más próximo: una pasada que llega tarde no avisa tres veces."""
    assert umbral_cruzado(vigente_hasta, HOY) == umbral


@pytest.mark.parametrize(
    ("vigente_hasta", "estado", "dias"),
    [
        (None, "sin_caducidad", None),
        (_en(61), "vigente", 61),
        (_en(60), "caduca_pronto", 60),
        (_en(0), "caduca_pronto", 0),
        (_en(-1), "caducado", -1),
    ],
)
def test_estado_y_dias_restantes(vigente_hasta, estado, dias):
    assert estado_de(vigente_hasta, HOY) == (estado, dias)


def test_categoria_tecnica_o_administrativa():
    assert categoria_de("certificacion_tecnica") == "tecnica"
    for tipo in (
        "corriente_aeat",
        "corriente_seguridad_social",
        "rolece",
        "clasificacion_empresarial",
    ):
        assert categoria_de(tipo) == "administrativa"


def test_la_clave_del_documento_no_depende_de_mayusculas_ni_espacios():
    """El PUT reemplaza el perfil entero: la fila cambia de id, el documento no."""
    a = clave_documento("certificacion_tecnica", "  ISO/IEC  27001 ")
    b = clave_documento("certificacion_tecnica", "iso/iec 27001")
    assert a == b
    assert a != clave_documento("corriente_aeat", "iso/iec 27001")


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
    """Lo caducado primero (lo más urgente), después por fecha, y lo que no
    declara caducidad al final: no tiene fecha con la que competir."""
    declarados = [
        OrganizationCertification(nombre="ISO 9001", vigente_hasta=_en(200)),
        OrganizationCertification(nombre="ROLECE", tipo="rolece", vigente_hasta=None),
        OrganizationCertification(nombre="AEAT", tipo="corriente_aeat", vigente_hasta=_en(20)),
        OrganizationCertification(
            nombre="Seguridad Social", tipo="corriente_seguridad_social", vigente_hasta=_en(-2)
        ),
    ]

    filas = vigencias(declarados, HOY)

    assert [f.nombre for f in filas] == ["Seguridad Social", "AEAT", "ISO 9001", "ROLECE"]
    assert [f.estado for f in filas] == ["caducado", "caduca_pronto", "vigente", "sin_caducidad"]
    assert [f.dias_restantes for f in filas] == [-2, 20, 200, None]
    assert [f.categoria for f in filas] == [
        "administrativa",
        "administrativa",
        "tecnica",
        "administrativa",
    ]


def test_un_documento_administrativo_no_se_acredita_por_una_persona():
    """La AEAT certifica a la empresa: declararla como título del equipo es un error."""
    with pytest.raises(ValueError, match="empresa"):
        OrganizationCertification(nombre="AEAT", tipo="corriente_aeat", ambito="team")


def test_lo_guardado_antes_de_v147_es_certificacion_tecnica():
    """Retrocompatible: una fila sin tipo valida y se lee como certificación técnica."""
    antigua = OrganizationCertification.model_validate({"nombre": "ENS", "ambito": "company"})
    assert antigua.tipo == "certificacion_tecnica"


# ── Paso del cierre (ADR-012) ───────────────────────────────────────────────


def test_el_paso_diario_va_antes_del_reparto_y_es_advisory():
    """Antes de `event_dispatch` para que el aviso salga en la misma pasada.

    Advisory: los avisos tienen semanas de margen y la ventana es diaria; un
    fallo lo recupera la pasada siguiente y no puede tumbar la ingesta.
    """
    from scheduler.pipeline_runs import CANONICAL_STEPS, STEP_DEPS, step_tier

    assert CANONICAL_STEPS.index("documentacion_avisos") < CANONICAL_STEPS.index("event_dispatch")
    assert step_tier("documentacion_avisos") == "advisory"
    assert "documentacion_avisos" not in STEP_DEPS


def test_el_paso_corre_una_vez_al_dia(monkeypatch):
    """Cadencia propia: la pasada corre cada cuatro horas, el aviso es diario."""
    import scheduler.pipeline_pasos_impl as pipeline
    from services import documentacion_caducidad

    ventanas: list[tuple[str, int]] = []
    llamadas: list[str] = []

    def _periodico(nombre, ttl, fn):
        ventanas.append((nombre, ttl))
        fn()
        return "ok"

    monkeypatch.setattr(pipeline, "_run_periodic", _periodico)
    monkeypatch.setattr(
        documentacion_caducidad,
        "emitir_avisos_de_caducidad",
        lambda: llamadas.append("emitir") or 3,
    )

    assert pipeline._run_documentacion_avisos() == "ok"
    assert ventanas == [("documentacion_avisos", 24 * 60 * 60)]
    assert llamadas == ["emitir"]


# ── El productor, con la BD sustituida ───────────────────────────────────────


@pytest.fixture
def outbox(monkeypatch):
    """Documentos y miembros de mentira, y un outbox en memoria."""
    import db.events as eventos
    from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
    from db.repositories.organizations import OrganizationRepository

    estado: dict = {"documentos": [], "miembros": {}, "eventos": []}

    def append(event_type, aggregate_id, aggregate_type, payload, *, organization_id=None):
        estado["eventos"].append(
            {
                "event_type": event_type,
                "aggregate_type": aggregate_type,
                "aggregate_id": aggregate_id,
                "payload": payload,
                "organization_id": organization_id,
            }
        )

    def get(aggregate_type, aggregate_id, *, event_type=None, limit=1000):
        return [
            e
            for e in estado["eventos"]
            if (e["aggregate_type"], e["aggregate_id"]) == (aggregate_type, aggregate_id)
            and event_type in (None, e["event_type"])
        ]

    monkeypatch.setattr(eventos, "append_domain_event", append)
    monkeypatch.setattr(eventos, "get_events", get)
    monkeypatch.setattr(
        OrganizationCapabilitiesRepository,
        "documentos_que_caducan_hasta",
        lambda _self, _hasta: estado["documentos"],
    )
    monkeypatch.setattr(
        OrganizationRepository,
        "list_members",
        lambda _self, org: estado["miembros"].get(org, []),
    )
    return estado


def _owner(user_id: int) -> dict:
    return {"user_id": user_id, "status": "active", "role": "owner"}


def test_dos_documentos_de_la_misma_organizacion_y_fecha_avisan_cada_uno(outbox):
    from services.documentacion_caducidad import emitir_avisos_de_caducidad

    outbox["miembros"] = {1: [_owner(5)]}
    outbox["documentos"] = [
        {"organization_id": 1, "nombre": "ISO 9001", "tipo": None, "vigente_hasta": _en(20)},
        {"organization_id": 1, "nombre": "ROLECE", "tipo": "rolece", "vigente_hasta": _en(20)},
    ]

    assert emitir_avisos_de_caducidad(HOY) == 2
    assert emitir_avisos_de_caducidad(HOY) == 0  # el mismo umbral no se repite

    primero, segundo = (e["payload"] for e in outbox["eventos"])
    assert primero["documento_id"] != segundo["documento_id"]
    # Sin tipo es una certificación técnica, que es lo que guarda el perfil por defecto.
    assert (primero["tipo"], primero["categoria"]) == ("certificacion_tecnica", "tecnica")
    assert primero["seguidores"] == [{"user_id": 5, "organization_id": 1}]
    # El agregado ya está escrito en producción: cambiarlo reenvía todos los avisos.
    assert {e["aggregate_type"] for e in outbox["eventos"]} == {"documento_organizacion"}


def test_una_organizacion_sin_quien_renueve_no_corta_el_barrido(outbox):
    from services.documentacion_caducidad import emitir_avisos_de_caducidad

    outbox["miembros"] = {
        1: [{"user_id": 4, "status": "active", "role": "member"}],
        2: [_owner(6)],
    }
    outbox["documentos"] = [
        {"organization_id": 1, "nombre": "ISO 9001", "tipo": None, "vigente_hasta": _en(5)},
        {"organization_id": 2, "nombre": "ISO 9001", "tipo": None, "vigente_hasta": _en(5)},
    ]

    assert emitir_avisos_de_caducidad(HOY) == 1
    assert [e["organization_id"] for e in outbox["eventos"]] == [2]


@pytest.mark.parametrize(
    ("vigente_hasta", "umbral"),
    [
        (f"{_en(25).isoformat()}T23:00:00+00:00", 30),
        (f"{_en(-1).isoformat()}", 0),
        ("", None),
    ],
)
def test_la_fecha_de_la_fila_puede_llegar_como_texto_con_hora(outbox, vigente_hasta, umbral):
    from services.documentacion_caducidad import emitir_avisos_de_caducidad

    outbox["miembros"] = {1: [_owner(5)]}
    outbox["documentos"] = [
        {"organization_id": 1, "nombre": "AEAT", "tipo": "aeat", "vigente_hasta": vigente_hasta}
    ]

    emitir_avisos_de_caducidad(HOY)

    assert [e["payload"]["umbral"] for e in outbox["eventos"]] == (
        [] if umbral is None else [umbral]
    )
