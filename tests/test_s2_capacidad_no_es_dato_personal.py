"""S2.2 — el perfil de capacidad es dato corporativo, no personal.

RGPD Art. 17/20 cubren los datos **personales** de quien los pide: exportar el
perfil con la cuenta de un empleado le entregaría información de su empresa, y
borrarlo con ella dejaría al equipo sin el dato con el que contrasta los pliegos.

Se lee el **código** de ``services/gdpr.py`` porque lo que hay que impedir es que
alguien añada mañana la línea que exporta o borra estas tablas.
"""

from __future__ import annotations

import inspect

import pytest

import services.gdpr as gdpr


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
