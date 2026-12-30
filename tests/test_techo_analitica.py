"""Techo de sentencia de la analítica y 503 de consulta cancelada, sin BD.

Los jobs llaman a las mismas funciones de ``aggregates.py`` sin pasar por la dependencia
de router que fija el techo.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from psycopg.errors import QueryCanceled

import db.connection as conn_mod
from api.errors import TIPO_CONSULTA_CANCELADA, register_exception_handlers
from api.routes.analytics import router as analytics
from api.routes.competitive import router as competitive
from api.techo_analitica import techo_sentencia_analitica
from config import settings


def _app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    con_techo = APIRouter(dependencies=[Depends(techo_sentencia_analitica)])

    # Síncronas a propósito: corren en el threadpool, que es donde leen la BD
    # los handlers reales.
    @con_techo.get("/analitica")
    def analitica() -> int | None:
        return conn_mod._techo_sentencia.get()

    @app.get("/otra")
    def otra() -> int | None:
        return conn_mod._techo_sentencia.get()

    @app.get("/cancelada")
    def cancelada() -> None:
        raise QueryCanceled("canceling statement due to statement timeout")

    app.include_router(con_techo)
    return app


@pytest.mark.parametrize(("setting", "techo"), [(15_000, 15_000), (0, None)])
def test_la_ruta_de_analitica_ve_el_techo_en_su_hilo(
    monkeypatch: pytest.MonkeyPatch, setting: int, techo: int | None
) -> None:
    monkeypatch.setattr(settings, "API_ANALYTICS_STATEMENT_TIMEOUT_MS", setting)
    with TestClient(_app()) as client:
        assert client.get("/analitica").json() == techo
        # Muere con la petición: otra ruta, sin la dependencia, no lo hereda.
        assert client.get("/otra").json() is None


@pytest.mark.parametrize("router", [analytics, competitive], ids=["analytics", "competitive"])
def test_los_routers_de_analitica_llevan_el_techo(router: APIRouter) -> None:
    assert any(d.dependency is techo_sentencia_analitica for d in router.dependencies)


def test_una_consulta_cancelada_es_un_503_que_el_navegador_no_reintenta() -> None:
    with TestClient(_app(), raise_server_exceptions=False) as client:
        respuesta = client.get("/cancelada")

    assert respuesta.status_code == 503
    assert respuesta.headers["content-type"].startswith("application/problem+json")
    assert respuesta.headers["retry-after"] == "30"
    assert respuesta.json()["type"] == TIPO_CONSULTA_CANCELADA
    assert "Acota los filtros" in respuesta.json()["detail"]
    # El frontend lleva su copia del tipo: si divergen, vuelve a reintentar.
    fuente = Path(__file__).resolve().parents[1] / "web" / "src" / "lib" / "query-feedback.ts"
    assert f'"{TIPO_CONSULTA_CANCELADA}"' in fuente.read_text(encoding="utf-8")
