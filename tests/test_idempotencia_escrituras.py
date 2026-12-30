"""Idempotencia en las escrituras de usuario que no la tenían (C8.4).

La clave la elige el cliente y dos usuarios pueden mandar la misma: lo que más
importa es que su ámbito no permita leer la respuesta de otra cuenta. Además, que
``IDEMPOTENCY_TTL_SECONDS`` se aplique y que las rutas declaren la cabecera.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from config.settings import settings
from db.database import connect
from db.idempotency import _caducada, cached_response, scope, store_response

_PASADA_DEL_TTL = timedelta(seconds=settings.IDEMPOTENCY_TTL_SECONDS + 60)


def test_el_ambito_separa_usuario_organizacion_y_endpoint() -> None:
    """Sin la identidad dentro sería una caché compartida entre cuentas."""
    ambitos = [
        scope("watchlist_items", actor="u1"),
        scope("watchlist_items", actor="u2"),
        scope("watchlist_items", actor="u1", organization_id=1),
        scope("watchlist_items", actor="u1", organization_id=2),
        scope("watchlist_rules", actor="u1"),
    ]
    assert len(set(ambitos)) == len(ambitos)
    assert "u1" in ambitos[0]
    assert scope("watchlist_items", actor="u1") == ambitos[0]


@pytest.mark.parametrize(
    ("edad", "zona", "caducada"),
    [
        pytest.param(timedelta(), UTC, False, id="reciente"),
        pytest.param(timedelta(), None, False, id="naive-se-lee-como-utc"),
        pytest.param(_PASADA_DEL_TTL, UTC, True, id="pasada-del-ttl"),
    ],
)
def test_una_marca_caduca_con_el_ttl(edad: timedelta, zona: object, caducada: bool) -> None:
    marca = (datetime.now(UTC) - edad).replace(tzinfo=zona)  # type: ignore[arg-type]  # UTC o None
    assert _caducada(marca.isoformat()) is caducada


@pytest.mark.parametrize("marca", [None, "", "no es una fecha"])
def test_sin_una_marca_legible_se_reprocesa(marca: str | None) -> None:
    """Servir una respuesta de antigüedad desconocida es peor que repetir el efecto."""
    assert _caducada(marca) is True


@pytest.mark.parametrize("ilegible", [False, True], ids=["pasada-del-ttl", "ilegible"])
def test_una_clave_caducada_se_reemplaza_al_guardar(tmp_db, ilegible: bool) -> None:
    """Con `DO NOTHING` la marca vieja quedaba y cada reintento repetía el efecto."""
    marca = "no es una fecha" if ilegible else (datetime.now(UTC) - _PASADA_DEL_TTL).isoformat()
    store_response("k", "ep", {"v": 1})
    with connect() as c:
        c.execute("UPDATE idempotency_keys SET created_at = %s WHERE idem_key = 'k'", (marca,))
    assert cached_response("k", "ep") is None

    store_response("k", "ep", {"v": 2})

    assert cached_response("k", "ep") == {"v": 2}


def test_una_clave_vigente_no_se_pisa(tmp_db) -> None:
    store_response("k", "ep", {"v": 1})
    store_response("k", "ep", {"v": 2})

    assert cached_response("k", "ep") == {"v": 1}


@pytest.mark.parametrize(
    "ruta", ["watchlist/items", "watchlist/rules", "competitive/watchlist", "radar/dismissals"]
)
def test_la_ruta_declara_la_cabecera_y_es_opcional(ruta: str) -> None:
    from api.app import app

    parametros = app.openapi()["paths"][f"/api/v1/{ruta}"]["post"]["parameters"]
    (cabecera,) = [p for p in parametros if p["name"] == "X-Idempotency-Key"]
    assert cabecera["in"] == "header"
    assert not cabecera.get("required", False)
