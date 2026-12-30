"""El historial «contra mí» usa el NIF declarado por la organización.

Fija el cableado, no la lógica de ``construir_batallas``
(``tests/test_guion_batallas_hub.py``).
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from services.competitive.batallas import batallas_de_usuario
from services.organizations import OrganizationAccessError
from services.pursuit_awards import IdentidadFiscal

# `batallas_de_usuario` importa las dos dentro de la función: se parchean en su origen.
_RESOLVER = "services.organizations.resolve_organization"
_IDENTIDAD = "services.pursuit_awards.identidad_fiscal"
_CRUCE = {
    "licitacion_id": "LIC-1",
    "titulo": "Servicio de mantenimiento",
    "organo_contratacion": "Órgano",
    "fecha_adjudicacion": "2026-05-01",
    "importe": 100000.0,
    "offer_price_eur": 90000.0,
    "importe_adjudicado": 85000.0,
    "outcome": "lost",
    "adjudicatario_key": "rival",
}


@pytest.mark.parametrize(
    ("lectura", "sin_nif_propio"),
    [
        pytest.param(
            {"return_value": IdentidadFiscal(frozenset({"B12345678"}), frozenset({42}))},
            False,
            id="nif_declarado",
        ),
        pytest.param({"return_value": IdentidadFiscal()}, True, id="sin_nifs"),
        # Un fallo al leerlo degrada al aviso, no tumba el historial.
        pytest.param({"side_effect": RuntimeError("BD caída")}, True, id="lectura_fallida"),
    ],
)
def test_el_aviso_de_nif_desconocido_solo_sale_si_no_se_conoce(
    lectura: dict[str, Any], sin_nif_propio: bool
) -> None:
    with (
        patch(_RESOLVER, return_value=(7, "owner")) as resolver,
        patch(
            "db.repositories.pursuits.PursuitRepository.cruces_con_competidor",
            return_value=[_CRUCE],
        ),
        patch(_IDENTIDAD, **lectura) as identidad,
    ):
        resultado = batallas_de_usuario(3, "rival", organization_id=9)

    resolver.assert_called_once_with(3, 9, write=False)
    # La identidad se lee de la organización resuelta, no de la pedida.
    identidad.assert_called_once_with(7)
    assert resultado.sin_nif_propio is sin_nif_propio
    assert resultado.n == 1


def test_pedir_una_organizacion_ajena_sigue_siendo_un_403() -> None:
    """El degradado del NIF no puede tragarse un fallo de permisos."""
    with (
        patch(_RESOLVER, side_effect=OrganizationAccessError("No perteneces a esa organización.")),
        pytest.raises(OrganizationAccessError),
    ):
        batallas_de_usuario(3, "rival", organization_id=99)
