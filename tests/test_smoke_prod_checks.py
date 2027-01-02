"""El smoke sintético tiene que tocar la superficie pública, y no perdonarle un 401.

``main`` trata un 401/403 como «el smoke corre sin credenciales, check omitido». Eso es
correcto para lo privado y venenoso para ``/publico``, donde un 403 es justo el fallo
que el prefijo existe para evitar: que el catch-all autenticado de
``/api/v1/licitaciones/{id:path}`` ensombrezca una ruta pública.
"""

from __future__ import annotations

import urllib.error
from typing import Any

import pytest

from api.scopes import required_scope_for_request
from scripts import smoke_prod

# Payload válido por endpoint. La igualdad con CHECKS de más abajo es
# deliberada: un check nuevo obliga a declarar aquí qué respuesta considera
# sana, en vez de colarse sin que nadie describa su forma.
_PAYLOADS: dict[str, Any] = {
    "/api/v1/health/ready": {"status": "ok"},
    "/api/v1/analytics/overview": {"total_licitaciones": 10},
    "/api/v1/analytics/resumen/hoy": {"total_activas": 3},
    "/api/v1/licitaciones/cursor?limit=1": {"items": [{"id": 1}]},
    "/api/v1/analytics/trends?group_by=month": {"series": [{"periodo": "2026-08"}]},
    "/api/v1/publico/sitemap/resumen": {"total": 1200, "actualizado": "2026-08-28"},
    "/api/v1/publico/hubs": {"ccaa": [{"slug": "madrid"}], "cpv": [{"codigo": "72"}]},
    "/api/v1/publico/licitaciones?limit=1": {"items": [{"ref": "abc"}]},
}


@pytest.fixture
def smoke(monkeypatch):
    """Corre ``main`` sin credenciales, con respuestas sanas salvo las que se pasen.

    Un ``int`` en vez de un payload es el código con el que responde ese endpoint.
    """

    def _main(fallos: dict[str, Any], credencial: str | None = None) -> int:
        def _fake(base: str, path: str) -> tuple[int, Any]:
            payload = (_PAYLOADS | fallos)[path]
            if isinstance(payload, int):
                raise urllib.error.HTTPError(base + path, payload, "err", None, None)
            return 200, payload

        monkeypatch.setenv("SMOKE_BASE_URL", "https://api.example.test")
        monkeypatch.delenv("SMOKE_API_KEY", raising=False)
        monkeypatch.delenv("SMOKE_SESSION_COOKIE", raising=False)
        if credencial:
            monkeypatch.setenv(credencial, "valor-de-prueba")
        monkeypatch.setattr(smoke_prod, "_fetch", _fake)
        return smoke_prod.main()

    return _main


def test_cada_check_tiene_payload_de_referencia() -> None:
    assert {path for _, path, _ in smoke_prod.CHECKS} == set(_PAYLOADS)


def test_non_empty_lists_exige_todas_las_listas() -> None:
    validar = smoke_prod._non_empty_lists("ccaa", "cpv")
    assert validar({"ccaa": [1], "cpv": [2]}) is None
    # Una lista vacía deja media superficie pública sin índice.
    assert validar({"ccaa": [1], "cpv": []}) is not None
    assert validar({"ccaa": [], "cpv": [2]}) is not None


@pytest.mark.parametrize(
    "fallos",
    [
        pytest.param({}, id="todo-sano"),
        # Correr el smoke sin secretos no debe teñirlo de rojo.
        pytest.param({"/api/v1/analytics/overview": 403}, id="privado-403-sin-credencial"),
    ],
)
def test_sale_verde(smoke, fallos: dict[str, Any]) -> None:
    assert smoke(fallos) == 0


@pytest.mark.parametrize(
    ("path", "respuesta", "check"),
    [
        # Un corpus público de 0 expedientes es la landing rota, no un dato.
        ("/api/v1/publico/sitemap/resumen", {"total": 0, "actualizado": None}, "publico_sitemap"),
        ("/api/v1/publico/licitaciones?limit=1", 500, "publico_licitaciones"),
        ("/api/v1/publico/hubs", 403, "publico_hubs"),
    ],
)
def test_un_fallo_publico_sale_rojo(smoke, capsys, path: str, respuesta: Any, check: str) -> None:
    assert smoke({path: respuesta}) == 1
    assert check in capsys.readouterr().err


@pytest.mark.parametrize("credencial", ["SMOKE_API_KEY", "SMOKE_SESSION_COOKIE"])
@pytest.mark.parametrize("codigo", [401, 403])
def test_privado_que_rechaza_la_credencial_es_fallo(
    smoke, capsys, credencial: str, codigo: int
) -> None:
    assert smoke({"/api/v1/analytics/overview": codigo}, credencial) == 1

    err = capsys.readouterr().err
    assert f"overview: HTTP {codigo}" in err
    # El fallo nombra la credencial y los permisos que exigen las rutas: una
    # clave nueva nace con `data:read`, que no abre la analítica.
    assert "SMOKE_API_KEY" in err
    privadas = [p for _, p, _ in smoke_prod.CHECKS if "/publico/" not in p and "/health/" not in p]
    for path in privadas:
        assert required_scope_for_request("GET", path.split("?")[0]) in err
