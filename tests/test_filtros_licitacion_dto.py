"""``FiltrosLicitacion`` y las dependencias del listado no pueden separarse.

El repositorio recibe el objeto entero, pero la query HTTP se declara parámetro
a parámetro en las dos dependencias de ``api/routes/licitaciones/listado.py``
(sus descripciones son contrato OpenAPI). Este test impide que un campo nuevo
del modelo se quede sin su ``Query`` en una de las dos rutas: el filtro
existiría en el repositorio y ningún cliente podría pedirlo.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError

from api.routes.licitaciones.listado import _filtros_cursor, _filtros_offset
from db.repositories.licitaciones import LicitacionRepository
from shared.dto import FiltrosLicitacion

#: Todos los campos salvo los que resuelve la ruta (``organization_id`` → la
#: organización validada de la etiqueta); ``etiqueta_id`` conserva su nombre público.
_CAMPOS_DE_QUERY = {
    "etiqueta" if campo == "etiqueta_id" else campo
    for campo in FiltrosLicitacion.model_fields
    if campo != "etiqueta_organization_id"
}


@pytest.mark.parametrize(
    ("dependencia", "no_ofrece"),
    [
        # El listado por offset se retira el 2027-01-15: no estrena filtros.
        (_filtros_offset, {"ids"}),
        # El cursor nunca ofreció la tecnología predicha.
        (_filtros_cursor, {"tecnologia_predicha", "min_proba_tech"}),
    ],
)
def test_el_listado_declara_todos_los_filtros(
    dependencia: Callable[..., Any], no_ofrece: set[str]
) -> None:
    parametros = set(inspect.signature(dependencia).parameters) - {"ctx", "organization_id"}
    assert parametros == _CAMPOS_DE_QUERY - no_ofrece


def test_un_filtro_mal_escrito_falla_en_vez_de_ignorarse() -> None:
    with pytest.raises(ValidationError):
        FiltrosLicitacion(ccca="Madrid")  # type: ignore[call-arg]  # es justo lo que se prueba


def test_sin_filtros_es_el_listado_entero() -> None:
    assert len(LicitacionRepository._base_filters()) == len(
        LicitacionRepository._base_filters(FiltrosLicitacion())
    )
