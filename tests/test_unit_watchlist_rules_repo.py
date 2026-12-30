"""Las reglas de alerta sin BD: el ``UPDATE`` del repositorio y el listado de la ruta.

El ``UPDATE`` se arma con dos piezas que van en el mismo orden: el texto ``SET`` de
``_CAMPOS_SET`` y los valores de ``_valores_set``. Un criterio añadido a una sola escribe
cada valor en la columna de al lado, casi todas ``text``, sin error ninguno.
"""

from __future__ import annotations

from typing import get_type_hints
from unittest.mock import patch

from api.routes import watchlist_rules as ruta
from db.repositories.watchlist_rules import _CAMPOS_SET, _SETS_REGLA, ValoresRegla, _valores_set


def test_los_valores_del_set_van_en_el_orden_de_sus_columnas() -> None:
    # Cada valor es el nombre de su propia clave: si el orden se cruza, no coinciden.
    valores = ValoresRegla(**{campo: campo for campo in _CAMPOS_SET})  # type: ignore[typeddict-item]  # valores centinela de tipo str a propósito
    assert _valores_set(valores) == _CAMPOS_SET


def test_el_set_cubre_exactamente_las_columnas_editables() -> None:
    assert sorted(_CAMPOS_SET) == sorted(get_type_hints(ValoresRegla))
    assert _SETS_REGLA.count("%s") == len(_CAMPOS_SET)


def test_una_regla_compartida_no_se_lista_como_privada() -> None:
    """La ruta reconstruía la regla sin estos dos campos y servía los defaults."""
    comun = {"nombre": "R", "frequency": "daily", "active": 1, "organization_id": 7, "email": None}
    filas = [{**comun, "id": i, "visibility": v} for i, v in enumerate(("organization", "private"))]

    with (
        patch.object(ruta, "list_rules_rows", return_value=filas),
        patch.object(ruta, "count_matches_bounded", return_value=[0, 0]),
    ):
        reglas = ruta._rules_with_counts(user_id=3, organization_id=7)

    assert [(r.visibility, r.organization_id) for r in reglas] == [
        ("organization", 7),
        ("private", 7),
    ]
