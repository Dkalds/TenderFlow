"""Un expediente se direcciona de una sola forma: ``{id_externo:path}``.

Un ``id_externo`` de PLACSP lleva **barras y espacios**. Una barra no cabe en un
segmento de ruta: el servidor ASGI decodifica ``%2F`` a ``/`` *antes* del
routing, así que el conversor por defecto de Starlette (``[^/]+``) no llega a
ver el identificador completo y da 404.

Tres rutas heredadas (``/eventos``, ``/prediccion-baja``, ``/escenarios-precio``)
lo llaman ``{licitacion_id:path}`` **a propósito**: renombrar el parámetro cambia
el OpenAPI, de ahí sale el SDK de Python (``release-sdk.yml``) y el argumento
pasaría a llamarse distinto. Unificarlas exige el ciclo de
``docs/api-design.md`` §«Qué exige retirar una ruta». Hasta entonces la excepción
está **congelada**.

Los primeros tests son estructurales y fallan ante cualquier ruta nueva que se
salga de la convención; los demás recorren el camino real con un id con barra y
con espacio.
"""

from __future__ import annotations

import importlib
import pkgutil
from typing import Any

import pytest

import api.routes.licitaciones as paquete
from api.rutas import rutas_planas
from tests.escenarios import sembrar_licitacion
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

#: Id con barra **y** espacio, como los reales de PLACSP.
ID_CON_BARRA = "PA-S 2026/000058"

_PREFIJO = "/api/v1/licitaciones"
_DETALLE = f"{_PREFIJO}/{{id_externo:path}}"

#: Congeladas hasta que alguien pague el ciclo de deprecación. Es una lista que
#: sólo puede **encoger**.
_EXCEPCIONES_NOMBRE_VIEJO = frozenset(
    f"{_PREFIJO}/{{licitacion_id:path}}/{hijo}"
    for hijo in ("escenarios-precio", "eventos", "prediccion-baja")
)


def _rutas_de_licitaciones() -> list[str]:
    """Plantillas bajo ``/api/v1/licitaciones``, en orden de registro."""
    from api.app import app

    return [r.plantilla for r in rutas_planas(app.routes) if str(r.plantilla).startswith(_PREFIJO)]


def test_toda_ruta_de_expediente_usa_el_mismo_parametro() -> None:
    """``{id_externo:path}`` en todas menos las tres congeladas.

    Nunca ``{id_externo}`` a secas: ese conversor no ve un id con barra.
    """
    # Sólo las que direccionan un expediente concreto; `/licitaciones`,
    # `/cursor`, `/search`, `/comparar` y `/bulk-get` no llevan parámetro.
    desviadas = {
        path
        for path in _rutas_de_licitaciones()
        if path.startswith(f"{_PREFIJO}/{{") and not path.startswith(_DETALLE)
    }
    assert desviadas <= _EXCEPCIONES_NOMBRE_VIEJO, (
        "Estas rutas nombran el expediente de otra forma. Un id_externo real "
        f"({ID_CON_BARRA!r}) lleva barras, así que el parámetro tiene que ser "
        f"{{id_externo:path}} en todas: {sorted(desviadas - _EXCEPCIONES_NOMBRE_VIEJO)}"
    )


def test_el_detalle_glotón_se_registra_el_ultimo() -> None:
    """El catch-all no puede ensombrecer a sus hermanos.

    ``/licitaciones/{id_externo:path}`` casa también con
    ``/licitaciones/X/eventos`` y Starlette se queda con la **primera** ruta que
    case. Por eso su router va aparte y ``api/app.py`` lo incluye el último.
    """
    rutas = _rutas_de_licitaciones()
    assert _DETALLE in rutas, "No existe la ruta de detalle con el conversor :path"
    ultima = len(rutas) - 1 - rutas[::-1].index(_DETALLE)
    assert not rutas[ultima + 1 :], "Registradas tras el detalle: quedan inalcanzables"


def test_el_esquema_publica_el_nombre_viejo_solo_en_las_congeladas() -> None:
    """De este documento sale el SDK: cada parámetro de ruta acaba siendo el
    nombre de un argumento, y cambiarlo rompe a quien llame por keyword."""
    from api.app import app

    # El esquema no lleva el conversor: `{licitacion_id:path}` se publica como
    # `{licitacion_id}`.
    esperadas = {p.replace(":path", "") for p in _EXCEPCIONES_NOMBRE_VIEJO}
    prefijadas = {p for p in app.openapi()["paths"] if "{licitacion_id}" in p}
    assert prefijadas == esperadas


# ── El paquete por familias ─────────────────────────────────────────────────


def test_ninguna_familia_se_queda_sin_incluir() -> None:
    """Un módulo de familia con router y sin ``include_router`` es invisible: el
    módulo importa, pasa mypy y ruff, y sus endpoints sencillamente no existen."""
    registradas = {
        r.plantilla
        for router in (paquete.router, paquete.router_detalle)
        for r in rutas_planas(router.routes)
    }
    huerfanas: list[str] = []
    for info in pkgutil.iter_modules(paquete.__path__):
        modulo = importlib.import_module(f"{paquete.__name__}.{info.name}")
        if info.name.startswith("_") or not hasattr(modulo, "router"):
            continue
        huerfanas += [
            f"{info.name}: {r.plantilla}"
            for r in rutas_planas(modulo.router.routes)
            if r.plantilla not in registradas
        ]

    assert not huerfanas, "Rutas que el paquete no incluye, así que no responden"


def test_el_paquete_sigue_sirviendo_los_nombres_que_el_arbol_importa() -> None:
    """Una reorganización interna no es motivo para cambiar el import a los
    tests y scripts que los toman del paquete."""
    nombres = (
        "AdjudicacionSummary LicitacionDetail LicitacionSummary LoteOut "
        "SUNSET_LISTADO_POR_OFFSET SimilarOut SimilaresResult _get_classifier "
        "get_licitacion router router_detalle"
    )
    assert not set(nombres.split()) - set(vars(paquete)), "El paquete dejó de exportarlos"


# ── Camino real con un id con barra ─────────────────────────────────────────


@pytest.fixture
def pedir(client):
    """GET con sesión sobre el expediente sembrado, con la app arrancada."""
    sembrar_licitacion(ID_CON_BARRA, "Expediente con barra en el identificador")
    principal = principal_de_sesion(crear_usuario("identificador@example.test"))

    def _get(sufijo: str = "", codigo: int = 200, **kwargs: Any) -> Any:
        resp = client.get(f"{_PREFIJO}/{ID_CON_BARRA}{sufijo}", **kwargs)
        assert resp.status_code == codigo, resp.text
        return resp

    with autenticado_como(principal), client:
        yield _get


def test_el_expediente_y_sus_hijos_resuelven_un_id_con_barra_y_espacio(pedir) -> None:
    assert pedir().json()["id_externo"] == ID_CON_BARRA
    assert pedir("/similares").json()["licitacion_id"] == ID_CON_BARRA
    pedir("/documentos")


@pytest.mark.parametrize("hijo", ["eventos", "tecnologias"])
def test_el_detalle_no_se_come_a_sus_hermanos(pedir, hijo) -> None:
    """La otra mitad del riesgo: que el catch-all engulla las sub-rutas.

    Se mira la forma y no el código, que lo puede dar cualquiera de los dos
    handlers: `titulo` lo trae siempre el detalle, e `items` nunca.
    """
    cuerpo = pedir(f"/{hijo}").json()
    assert "items" in cuerpo
    assert "titulo" not in cuerpo


def test_el_detalle_revalida_con_un_solo_etag(pedir) -> None:
    """Una sola implementación de ETag en la ruta, y contesta el 304.

    Con dos (el handler y `ETagMiddleware`) la respuesta salía con **dos**
    valores en la cabecera y la rama 304 del handler no se ejecutaba nunca.
    """
    etag = pedir().headers.get("ETag")
    assert etag
    assert "," not in etag, f"dos implementaciones de ETag otra vez: {etag}"

    segunda = pedir(codigo=304, headers={"If-None-Match": etag})
    assert segunda.headers.get("ETag") == etag
    # El `Cache-Control` lo decide el middleware; lo que importa es que no
    # anuncie frescura para una respuesta autenticada.
    cache = segunda.headers.get("Cache-Control") or ""
    assert "no-cache" in cache, cache
    assert "max-age" not in cache, cache
