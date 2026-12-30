"""A qué handler llega cada endpoint que recibe un ``id_externo`` con '/' en la ruta.

Los expedientes de PLACSP traen ids con barras y espacios. El front los manda con
``encodeURIComponent``, pero uvicorn decodifica el ``%2F`` *antes* del enrutado, así que
una ruta con el conversor por defecto (``[^/]+``) no casa. Y ``:path``, que sí casa, es
voraz: el detalle se traga sus sub-rutas si se registra antes que ellas, y responde 200
desde el handler equivocado. Por eso se comprueba el handler y no solo que no haya 404.

El arreglo nunca es quitarle el ``:path`` al detalle: es devolver ``router_detalle`` al
final del registro en ``api/app.py``. Los invariantes estructurales los fija
``tests/test_licitaciones_identificador.py``.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import pytest
from starlette.testclient import TestClient


def _handler(metodo: str, url: str) -> str | None:
    """El handler al que resuelve el router, o ``None`` si ninguna ruta casó.

    Sin BD ni credenciales: el 401 se emite después de resolver la ruta.
    """
    from api.app import app

    ruta: Any = None

    async def sonda(scope, receive, send):
        nonlocal ruta
        await app(scope, receive, send)
        ruta = scope.get("route")

    cliente = TestClient(sonda, raise_server_exceptions=False)
    cliente.request(metodo, url, json={} if metodo == "POST" else None)
    return getattr(getattr(ruta, "endpoint", None), "__name__", None)


@pytest.mark.parametrize("id_externo", ["PA-S 2026/000058", "SIMPLE-123"])
@pytest.mark.parametrize(
    ("metodo", "plantilla", "handler"),
    [
        ("GET", "licitaciones/{}", "get_licitacion"),
        ("GET", "licitaciones/{}/documentos", "get_documentos"),
        ("GET", "licitaciones/{}/similares", "get_similares"),
        ("GET", "licitaciones/{}/explain", "explain_licitacion"),
        ("GET", "licitaciones/{}/ficha-pliego", "get_tender_fact_sheet"),
        ("POST", "licitaciones/{}/ficha-pliego/extract", "extract_tender_fact_sheet"),
        ("GET", "licitaciones/{}/tech-scores", "get_tech_scores"),
        ("GET", "licitaciones/{}/tecnologias", "get_tecnologias"),
        ("GET", "licitaciones/{}/eventos", "get_timeline"),
        ("GET", "licitaciones/{}/prediccion-baja", "get_prediccion_baja"),
        ("GET", "licitaciones/{}/escenarios-precio", "get_escenarios_precio"),
        ("POST", "licitaciones/{}/resumen", "resumen_licitacion"),
        # Deshacen un POST que recibe el id en el cuerpo: sin `:path`, lo marcado sobre
        # un expediente de PLACSP no se podía desmarcar.
        ("DELETE", "radar/dismissals/{}", "delete_dismissal"),
        ("DELETE", "watchlist/items/{}", "delete_item"),
    ],
)
def test_el_id_llega_entero_a_su_handler(
    metodo: str, plantilla: str, handler: str, id_externo: str
) -> None:
    url = f"/api/v1/{plantilla.format(quote(id_externo, safe=''))}"
    assert _handler(metodo, url) == handler


@pytest.mark.parametrize(
    ("metodo", "ruta", "handler"),
    [
        ("DELETE", "watchlist/rules/123", "delete_rule_route"),
        ("GET", "watchlist/rules/123/matches", "get_rule_matches"),
        ("GET", "watchlist/feed.xml", "watchlist_feed"),
        ("GET", "radar/dismissals", "get_dismissals"),
    ],
)
def test_las_vecinas_no_quedan_ensombrecidas(metodo: str, ruta: str, handler: str) -> None:
    assert _handler(metodo, f"/api/v1/{ruta}") == handler
