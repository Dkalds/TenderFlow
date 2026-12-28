"""S2.1/S2.2 — permisos y persistencia de la identidad fiscal y la capacidad.

Integración: lo que se comprueba es SQL real (los únicos parciales de ``v111``,
el reemplazo transaccional de ``v112`` y el enlace con el maestro de empresas).

Resolver la organización y exigir el rol es trabajo del *handler*: los permisos
se prueban llamando a la corrutina, y la persistencia, a las funciones privadas
(``_leer_nifs``, ``_escribir_capacidad``…), que ya reciben la organización resuelta.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import HTTPException

from api.routes.organizations_capacidad import (
    _escribir_capacidad,
    _escribir_nifs,
    _leer_capacidad,
    _leer_nifs,
    get_organization_capabilities,
    get_organization_nifs,
    put_organization_capabilities,
)
from db.repositories.organization_nifs import OrganizationNifRepository
from db.repositories.organizations import OrganizationRepository
from services.pursuit_awards import identidad_fiscal, sugerir_resultado
from shared.dates import hoy_peninsular
from shared.dto import (
    OrganizationCapabilities,
    OrganizationCapabilitiesOut,
    OrganizationNif,
    OrganizationNifsIn,
    OrganizationNifsOut,
    PursuitAdjudicatario,
)
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario, crear_usuario_con_organizacion

# detect-secrets los lee como cadenas hexadecimales de alta entropía.
_NIF_AJENO = "A87654323"  # pragma: allowlist secret
_NIF_PROPIO = "B12345674"  # pragma: allowlist secret

_CAPACIDAD = {
    "certificaciones": [
        {"nombre": "ISO/IEC 27001", "ambito": "company", "vigente_hasta": "2027-01-01"}
    ],
    "facturacion": [{"ejercicio": 2025, "importe_eur": 1200000}],
    "referencias": [
        {
            "organo": "Ayuntamiento de Vigo",
            "importe_eur": 350000,
            "anio": 2024,
            "tecnologia": "SAP",
        }
    ],
    "perfiles_equipo": [{"rol": "Jefe de proyecto", "anios": 9, "cantidad": 2}],
}


@pytest.fixture()
def equipo(tmp_db) -> tuple[int, int]:
    """``(owner, organización)``."""
    return crear_usuario_con_organizacion("owner@example.test")


def _miembro(organizacion: int, rol: str) -> int:
    user_id = crear_usuario(f"{rol}@example.test")
    OrganizationRepository().add_membership(organizacion, user_id, rol)
    return user_id


def _guardar_nifs(equipo: tuple[int, int], *nifs: OrganizationNif) -> OrganizationNifsOut:
    owner, organizacion = equipo
    return _escribir_nifs(organizacion, OrganizationNifsIn(nifs=list(nifs)), actor_user_id=owner)


def _guardar_capacidad(organizacion: int, perfil: dict[str, Any]) -> OrganizationCapabilitiesOut:
    return _escribir_capacidad(organizacion, OrganizationCapabilities.model_validate(perfil))


def _put_capacidad(user_id: int, organizacion: int) -> OrganizationCapabilitiesOut:
    """El handler completo: resolución de tenencia, rol y escritura."""
    return asyncio.run(
        put_organization_capabilities(
            organizacion, OrganizationCapabilities.model_validate(_CAPACIDAD), {"user_id": user_id}
        )
    )


# ── Identidad fiscal ───────────────────────────────────────────────────────


def test_put_nifs_normaliza_y_persiste(equipo):
    guardado = _guardar_nifs(
        equipo,
        OrganizationNif(nif="b-12.345.674", razon_social="Acme SL", principal=True),
        OrganizationNif(nif=_NIF_AJENO, razon_social="Acme Filial SL"),
    )

    # El orden de lectura es «principal primero, luego por NIF».
    assert [fila.nif for fila in guardado.nifs] == [_NIF_PROPIO, _NIF_AJENO]
    assert guardado.nifs[0].principal is True
    assert guardado.nifs[0].razon_social == "Acme SL"
    assert set(OrganizationNifRepository().nifs(equipo[1])) == {_NIF_PROPIO, _NIF_AJENO}


@pytest.mark.parametrize(
    ("nifs", "motivo"),
    [
        pytest.param([_NIF_PROPIO, _NIF_AJENO], None, id="dos-principales"),
        pytest.param(["ñ$%&"], None, id="forma"),
        pytest.param(["B12345678"], "letra de control", id="control"),  # pragma: allowlist secret
        pytest.param(["DE123456789"], "DNI, NIE ni CIF", id="ue"),  # pragma: allowlist secret
    ],
)
def test_put_nifs_rechaza_lo_invalido(equipo, nifs, motivo):
    with pytest.raises(ValueError, match=motivo):
        _guardar_nifs(equipo, *(OrganizationNif(nif=nif, principal=True) for nif in nifs))


def test_los_nifs_solo_los_ve_owner_o_admin(equipo):
    """Un viewer es miembro de pleno derecho y aun así no ve la identidad fiscal."""
    owner, organizacion = equipo
    viewer = _miembro(organizacion, "viewer")

    with pytest.raises(HTTPException) as rechazo:
        asyncio.run(get_organization_nifs(organizacion, {"user_id": viewer}))
    assert rechazo.value.status_code == 403

    # El owner sí: el 403 es del rol y no de que la ruta no funcione.
    leido = asyncio.run(get_organization_nifs(organizacion, {"user_id": owner}))
    assert leido.organization_id == organizacion


def test_el_resultado_sugerido_sale_del_nif_declarado(equipo):
    """NIF propio → won, ajeno → lost; sin NIFs declarados no se propone nada."""
    propio = [PursuitAdjudicatario(nombre="Acme SL", nif=_NIF_PROPIO)]
    ajeno = [PursuitAdjudicatario(nombre="Otra SL", nif=_NIF_AJENO)]
    assert sugerir_resultado(propio, identidad_fiscal(equipo[1])) is None

    _guardar_nifs(equipo, OrganizationNif(nif=_NIF_PROPIO, principal=True))

    identidad = identidad_fiscal(equipo[1])
    assert sugerir_resultado(propio, identidad) == "won"
    assert sugerir_resultado(ajeno, identidad) == "lost"


def test_el_nif_se_enlaza_con_el_empresa_id_canonico(equipo, db):
    """Sin ese enlace, «contra quién» listaría a la propia organización."""
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO empresas (nombre_canonico, nif_canonico) VALUES (%s, %s)",
            ("ACME SL", _NIF_PROPIO),
        )
    _guardar_nifs(equipo, OrganizationNif(nif=_NIF_PROPIO))

    assert _leer_nifs(equipo[1]).nifs[0].empresa_id is not None
    identidad = identidad_fiscal(equipo[1])
    assert identidad.empresa_ids
    assert identidad.reconoce(empresa_ids=list(identidad.empresa_ids)) is True


# ── Perfil de capacidad ────────────────────────────────────────────────────


@pytest.mark.parametrize("rol", ["owner", "admin"])
def test_owner_y_admin_escriben_el_perfil_de_capacidad(equipo, rol):
    owner, organizacion = equipo
    actor = owner if rol == "owner" else _miembro(organizacion, rol)

    guardado = _put_capacidad(actor, organizacion)

    assert [c.nombre for c in guardado.certificaciones] == ["ISO/IEC 27001"]
    assert guardado.facturacion[0].importe_eur == 1200000
    assert len(guardado.referencias) == 1
    assert guardado.campos_incompletos == []
    assert guardado.updated_at is not None


def test_viewer_lee_pero_no_escribe_el_perfil_de_capacidad(equipo):
    organizacion = equipo[1]
    viewer = _miembro(organizacion, "viewer")
    _guardar_capacidad(organizacion, _CAPACIDAD)

    leido = asyncio.run(get_organization_capabilities(organizacion, {"user_id": viewer}))
    assert len(leido.perfiles_equipo) == 1

    with pytest.raises(HTTPException) as rechazo:
        _put_capacidad(viewer, organizacion)
    assert rechazo.value.status_code == 403


def test_el_perfil_declara_lo_que_falta_y_el_put_lo_reemplaza_entero(equipo):
    """No acumula: lo que la pantalla manda es lo que queda."""
    organizacion = equipo[1]
    vacio = _leer_capacidad(organizacion)
    assert set(vacio.campos_incompletos) == set(_CAPACIDAD)
    assert vacio.updated_at is None

    _guardar_capacidad(organizacion, _CAPACIDAD)
    reemplazado = _guardar_capacidad(
        organizacion, {"facturacion": [{"ejercicio": 2025, "importe_eur": 10}]}
    )

    assert reemplazado.certificaciones == []
    assert len(reemplazado.facturacion) == 1
    assert "referencias" in reemplazado.campos_incompletos


def test_el_tipo_se_guarda_y_las_vigencias_salen_ordenadas(equipo):
    """La pestaña Organización pinta el estado de cada documento con lo que
    calcula el servidor, ordenado por la próxima caducidad."""
    # El «hoy» de la ruta: con el de UTC fallaba en la última hora del día.
    hoy = hoy_peninsular()

    guardado = _guardar_capacidad(
        equipo[1],
        {
            "certificaciones": [
                {"nombre": "ISO 9001", "vigente_hasta": (hoy + timedelta(days=400)).isoformat()},
                {"nombre": "ROLECE", "tipo": "rolece"},
                {
                    "nombre": "Certificado AEAT",
                    "tipo": "corriente_aeat",
                    "vigente_hasta": (hoy + timedelta(days=10)).isoformat(),
                },
            ]
        },
    )

    assert {c.nombre: c.tipo for c in guardado.certificaciones} == {
        "Certificado AEAT": "corriente_aeat",
        "ISO 9001": "certificacion_tecnica",
        "ROLECE": "rolece",
    }
    assert [(v.nombre, v.estado, v.dias_restantes) for v in guardado.vigencias] == [
        ("Certificado AEAT", "caduca_pronto", 10),
        ("ISO 9001", "vigente", 400),
        ("ROLECE", "sin_caducidad", None),
    ]
    # Lo mismo al leer, no solo al guardar.
    assert _leer_capacidad(equipo[1]).vigencias == guardado.vigencias


def test_solo_papeleo_sigue_echando_en_falta_las_certificaciones(equipo):
    """«Certificaciones» incompleta es lo que hace que el go/no-go diga
    «desconocido»: la AEAT sola no la completa."""
    guardado = _guardar_capacidad(
        equipo[1], {"certificaciones": [{"nombre": "Certificado AEAT", "tipo": "corriente_aeat"}]}
    )

    assert "certificaciones" in guardado.campos_incompletos
    assert [v.categoria for v in guardado.vigencias] == ["administrativa"]


def test_las_adjudicaciones_propias_recientes_se_proponen_como_referencias(equipo, db):
    """Lo ganado en tres años con un NIF propio, sin lo ajeno, lo viejo ni lo ya declarado."""
    for id_externo, nif, dias, importe in (
        ("REF-RECIENTE", "B-1234567-4", 200, 480000.0),
        ("REF-DECLARADA", _NIF_PROPIO, 300, 90000.0),
        ("REF-VIEJA", _NIF_PROPIO, 4 * 365, 700000.0),
        ("REF-AJENA", _NIF_AJENO, 100, 999000.0),
    ):
        fecha = (datetime.now(UTC) - timedelta(days=dias)).date().isoformat()
        sembrar_licitacion(
            id_externo,
            "Soporte SAP",
            organo_contratacion="Ayuntamiento de Lugo",
            tecnologia="SAP, ERP",
            fecha_publicacion=fecha,
        )
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, importe_adjudicado, "
                " fecha_adjudicacion, fecha_extraccion) VALUES (%s, %s, %s, %s, %s, %s)",
                (id_externo, "Acme SL", nif, importe, fecha, fecha),
            )

    assert _leer_capacidad(equipo[1]).referencias_sugeridas == []

    _guardar_nifs(equipo, OrganizationNif(nif=_NIF_PROPIO, principal=True))
    declarada = {"organo": "Ayuntamiento de Lugo", "anio": 2025, "expediente_id": "REF-DECLARADA"}
    leido = _guardar_capacidad(equipo[1], {"referencias": [declarada]})

    (sugerida,) = leido.referencias_sugeridas
    assert sugerida.expediente_id == "REF-RECIENTE"
    assert sugerida.organo == "Ayuntamiento de Lugo"
    assert sugerida.importe_eur == 480000.0
    assert sugerida.tecnologia == "SAP"
    assert [r.expediente_id for r in leido.referencias] == ["REF-DECLARADA"]
