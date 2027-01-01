"""S2.2 — el perfil de capacidad es dato corporativo, no personal.

RGPD Art. 17/20 cubren los datos **personales** de quien los pide: exportar el
perfil con la cuenta de un empleado le entregaría información de su empresa, y
borrarlo con ella dejaría al equipo sin el dato con el que contrasta los pliegos.

Leer el **código** de ``services/gdpr.py`` impide que alguien añada mañana ahí la línea
que exporta o borra estas tablas. El último test ejecuta el export y el borrado contra
la BD: es el que ve un ``DELETE`` añadido en un repositorio al que ese servicio llama.

La organización **personal** es otra cosa: no hay empresa ni equipo detrás, y sus NIF son
de su dueño. Se exportan y se borran con su cuenta (``tests/test_gdpr_cadena.py``).
"""

from __future__ import annotations

import inspect
import json

import pytest

import services.gdpr as gdpr
from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
from db.repositories.organization_nifs import OrganizationNifRepository
from db.repositories.organizations import OrganizationRepository
from shared.identity import user_key_from_email
from tests.usuarios import crear_usuario

_NIF = "B12345674"  # pragma: allowlist secret


@pytest.mark.parametrize(
    "tabla",
    [
        # Perfil de capacidad (v112) e identidad fiscal (v111).
        "organization_capabilities",
        "organization_certifications",
        "organization_revenues",
        "organization_references",
        "organization_team_profiles",
        "organization_nifs",
    ],
)
def test_el_servicio_gdpr_no_alcanza_las_tablas_de_capacidad(tabla: str) -> None:
    assert tabla not in inspect.getsource(gdpr)


@pytest.mark.parametrize("funcion", [gdpr.export_collaboration_data, gdpr.anonymize_user_data])
def test_ni_el_export_ni_la_anonimizacion_nombran_la_capacidad(funcion) -> None:
    fuente = inspect.getsource(funcion).lower()
    for palabra in ("capabilit", "certificacion", "nif"):
        assert palabra not in fuente


def test_la_capacidad_no_sale_en_el_export_y_sobrevive_al_borrado_de_quien_la_declaro(db) -> None:
    email = "duena@example.com"
    duena = crear_usuario(email)
    organizaciones = OrganizationRepository()
    org = int(organizaciones.create_organization("Consultora", duena)["id"])
    nifs, capacidad = OrganizationNifRepository(), OrganizationCapabilitiesRepository()
    nifs.replace_all(org, nifs=[{"nif": _NIF, "principal": True}], actor_user_id=duena)
    capacidad.replace(
        org,
        certificaciones=[{"nombre": "ISO-DE-LA-EMPRESA"}],
        facturacion=[{"ejercicio": 2025, "importe_eur": 7_654_321}],
        referencias=[{"organo": "ORGANO-DE-REFERENCIA", "anio": 2025}],
        perfiles_equipo=[{"rol": "ROL-DE-PLANTILLA", "anios": 5, "cantidad": 2}],
    )
    antes = capacidad.get(org)
    assert all(antes.values())

    export = json.dumps(
        [gdpr.export_collaboration_data(duena), gdpr.export_account_data(duena)], default=str
    )
    # Es el export de verdad, no uno vacío: la membresía sí es suya.
    assert "Consultora" in export
    corporativos = (
        _NIF,
        "ISO-DE-LA-EMPRESA",
        "7654321",
        "ORGANO-DE-REFERENCIA",
        "ROL-DE-PLANTILLA",
    )
    assert [dato for dato in corporativos if dato in export] == []

    gdpr.anonymize_user_data(user_key_from_email(email, duena), user_id=duena)

    assert organizaciones.export_memberships_for_user(duena) == []
    assert nifs.nifs(org) == [_NIF]
    assert capacidad.get(org) == antes
