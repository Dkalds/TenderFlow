"""Toda ruta deprecada dice por HTTP cuándo se apaga, y lo mismo que su resumen.

Sin BD, la política de ``api.errors`` y el inventario: cada operación
``deprecated`` del OpenAPI está en :data:`_SUNSET_ESPERADO`. Con BD, las cabeceras
que de verdad salen.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi import Response
from fastapi.testclient import TestClient

from api.errors import DEPRECATION_WINDOW_DAYS, deprecate_route, sunset_anunciado

_ENERO, _FEBRERO, _ABRIL = date(2027, 1, 15), date(2027, 2, 1), date(2027, 4, 1)

#: Apagado que cada operación deprecada tiene que anunciar. Fuente: las RFC de
#: retirada (``docs/rfc/2026-09-06-rfc-retirada-endpoints-analitica.md``,
#: ``docs/rfc/2026-10-23-rfc-retirada-campana-antigua-y-stream.md`` y
#: ``docs/rfc/2026-12-31-rfc-retirada-tacrc.md``).
_SUNSET_ESPERADO: dict[tuple[str, str], date] = {
    ("get", "/api/v1/licitaciones"): _ENERO,
    ("get", "/api/v1/analytics/resumen/sankey"): _ENERO,
    ("get", "/api/v1/analytics/resumen/top"): _ENERO,
    ("get", "/api/v1/analytics/compare-periods"): _ENERO,
    ("get", "/api/v1/analytics/forecast/retendering"): _FEBRERO,
    ("post", "/api/v1/notifications/read"): _FEBRERO,
    ("get", "/api/v1/licitaciones/stream"): _FEBRERO,
    ("get", "/api/v1/resoluciones"): _ABRIL,
}
_SUNSET_HTTP = {
    _ENERO: "Fri, 15 Jan 2027 00:00:00 GMT",
    _FEBRERO: "Mon, 01 Feb 2027 00:00:00 GMT",
    _ABRIL: "Thu, 01 Apr 2027 00:00:00 GMT",
}


def test_el_anuncio_deja_la_ventana_completa() -> None:
    limite = datetime.now(UTC).date() + timedelta(days=DEPRECATION_WINDOW_DAYS)
    assert sunset_anunciado(limite) == limite
    with pytest.raises(ValueError, match="ventana de deprecaci"):
        sunset_anunciado(limite - timedelta(days=1))


def test_una_fecha_anunciada_hace_meses_sigue_valiendo() -> None:
    """Medida contra hoy, la deprecación fallaría sola justo al vencer su plazo."""
    anuncio = date(2026, 1, 1)
    apagado = anuncio + timedelta(days=DEPRECATION_WINDOW_DAYS)
    assert sunset_anunciado(apagado, anunciado=anuncio) == apagado


def test_sin_sucesora_no_emite_link_vacio() -> None:
    respuesta = Response()
    deprecate_route(respuesta, sunset=_ENERO)
    assert "Link" not in respuesta.headers
    assert respuesta.headers["Deprecation"] == "true"


@pytest.fixture(scope="module")
def deprecadas() -> dict[tuple[str, str], dict[str, Any]]:
    from api.app import app

    return {
        (metodo, ruta): operacion
        for ruta, operaciones in app.openapi()["paths"].items()
        for metodo, operacion in operaciones.items()
        if isinstance(operacion, dict) and operacion.get("deprecated")
    }


def test_toda_operacion_deprecada_tiene_fecha_de_apagado(deprecadas: dict[Any, Any]) -> None:
    sin_fecha = sorted(set(deprecadas) - set(_SUNSET_ESPERADO))
    assert not sin_fecha, (
        f"Operaciones deprecadas sin fecha de apagado: {sin_fecha}. Declarala con "
        "`sunset_anunciado()` y enviala con `deprecate_route()` (docs/api-design.md)."
    )
    no_deprecadas = sorted(set(_SUNSET_ESPERADO) - set(deprecadas))
    assert not no_deprecadas, f"Con fecha de apagado pero sin `deprecated=True`: {no_deprecadas}"


def test_el_resumen_anuncia_la_misma_fecha_que_la_cabecera(deprecadas: dict[Any, Any]) -> None:
    patron = re.compile(r"\[DEPRECADO (\d{4}-\d{2}-\d{2})\]")
    anunciadas = {
        clave: date.fromisoformat(fecha)
        for clave, operacion in deprecadas.items()
        for fecha in patron.findall(operacion.get("summary") or "")
    }
    assert anunciadas == {clave: _SUNSET_ESPERADO[clave] for clave in anunciadas}


_PERIODOS = {
    "range_a_desde": "2026-01-01",
    "range_a_hasta": "2026-01-31",
    "range_b_desde": "2026-02-01",
    "range_b_hasta": "2026-02-28",
}
_CURSOR = '</api/v1/licitaciones/cursor>; rel="successor-version"'
_RENOVACIONES = '</api/v1/competitive/renovaciones>; rel="successor-version"'
_ALERTAS = '</api/v1/notifications/alerts/read>; rel="successor-version"'
_ANALITICA = '<docs/rfc/2026-09-06-rfc-retirada-endpoints-analitica.md>; rel="deprecation"'
_CAMPANA = '<docs/rfc/2026-10-23-rfc-retirada-campana-antigua-y-stream.md>; rel="deprecation"'
_TACRC = '<docs/rfc/2026-12-31-rfc-retirada-tacrc.md>; rel="deprecation"'


@pytest.mark.parametrize(
    ("metodo", "ruta", "peticion", "enlaces"),
    [
        ("get", "/api/v1/licitaciones", {}, [_CURSOR]),
        ("get", "/api/v1/analytics/resumen/sankey", {}, [_ANALITICA]),
        ("get", "/api/v1/analytics/resumen/top", {}, [_ANALITICA]),
        ("get", "/api/v1/analytics/compare-periods", {"params": _PERIODOS}, [_ANALITICA]),
        ("get", "/api/v1/analytics/forecast/retendering", {}, [_RENOVACIONES, _CAMPANA]),
        ("post", "/api/v1/notifications/read", {"json": {"ids": []}}, [_ALERTAS, _CAMPANA]),
        ("get", "/api/v1/licitaciones/stream", {}, [_CURSOR, _CAMPANA]),
        ("get", "/api/v1/resoluciones", {}, [_TACRC]),
    ],
)
def test_la_ruta_deprecada_envia_sus_cabeceras(
    client: TestClient,
    auth: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    metodo: str,
    ruta: str,
    peticion: dict[str, Any],
    enlaces: list[str],
) -> None:
    async def _stream_corto(*_args: Any) -> Any:
        yield 'event: close\ndata: {"reason": "max_duration_reached"}\n\n'

    monkeypatch.setattr("api.routes.stream._event_generator", _stream_corto)

    # La segunda respuesta de la analítica sale de la caché, que construye la suya
    # propia: ahí se perdería una cabecera puesta en el handler.
    for _ in range(2):
        respuesta = client.request(metodo, ruta, headers=auth, **peticion)
        assert respuesta.status_code == 200, respuesta.text
        assert respuesta.headers["Deprecation"] == "true"
        assert respuesta.headers["Sunset"] == _SUNSET_HTTP[_SUNSET_ESPERADO[metodo, ruta]]
        assert respuesta.headers["Link"].split(", ") == enlaces


def test_resoluciones_sigue_sirviendo_lo_guardado_hasta_su_apagado(
    client: TestClient, auth: dict[str, str]
) -> None:
    """Sin conector, lo que ya había sigue respondiendo con su filtro por sentido."""
    from db.database import connect

    with connect() as c:
        for numero, sentido in (("123/2026", "estimado"), ("124/2026", "desestimado")):
            c.execute(
                "INSERT INTO resoluciones_recurso (tribunal, numero_resolucion, fecha, sentido, "
                " fecha_extraccion) VALUES ('TACRC', %s, '2026-06-25', %s, '2026-06-26')",
                (numero, sentido),
            )

    def pedir(sentido: str) -> Any:
        return client.get("/api/v1/resoluciones", params={"sentido": sentido}, headers=auth)

    assert [r["numero_resolucion"] for r in pedir("estimado").json()["items"]] == ["123/2026"]
    assert pedir("inventado").status_code == 422
