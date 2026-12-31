"""``api/errores_registrados.py``: qué queda de un fallo de la API y qué no puede romper."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from psycopg.errors import QueryCanceled

from api import errores_registrados
from db.repositories.client_errors import listar
from services import tareas_automaticas
from tests.claves import clave_de_prueba, dueno_de_prueba

_RUTA = "/api/v1/admin/tareas"


@pytest.fixture
def escritor() -> Iterator[None]:
    """El hilo que escribe, como lo arranca el ``lifespan``."""
    errores_registrados.arrancar()
    yield
    errores_registrados.detener()


@pytest.fixture
def api(api_db: object) -> TestClient:
    """La aplicación entera, con la respuesta 500 que ve un cliente."""
    from api.app import app

    clave = clave_de_prueba("admin", scopes="*", user_id=dueno_de_prueba(admin=True))
    return TestClient(app, raise_server_exceptions=False, headers={"X-API-Key": clave})


def _falla(api: TestClient, exc: Exception) -> int:
    with patch.object(tareas_automaticas, "lanzar", side_effect=exc):
        return api.post(f"{_RUTA}/smoke.yml/lanzar?correo=ana@example.test").status_code


def _guardados(minimo: int = 1) -> list[dict[str, Any]]:
    limite = time.monotonic() + 5
    while time.monotonic() < limite:
        filas = listar(fuente="api")
        if sum(f["ocurrencias"] for f in filas) >= minimo:
            return filas
        time.sleep(0.02)
    return listar(fuente="api")


def test_un_500_deja_la_clase_la_plantilla_y_el_commit_y_nada_mas(api, escritor, monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", "a1b2c3d" + "0" * 33)

    assert _falla(api, RuntimeError("la clave de ana@example.test es s3cr3t0")) == 500
    assert _falla(api, RuntimeError("otra")) == 500

    (fila,) = _guardados(minimo=2)
    assert (fila["mensaje"], fila["ruta"], fila["origen"], fila["build"]) == (
        "RuntimeError",
        "POST /api/v1/admin/tareas/{workflow}/lanzar",
        "api",
        "a1b2c3d",
    )
    assert fila["ocurrencias"] == 2
    for ajeno in ("ana@example.test", "s3cr3t0", "smoke.yml"):
        assert ajeno not in str(fila)


def test_una_consulta_cancelada_tambien_se_guarda(api, escritor):
    assert _falla(api, QueryCanceled("SELECT con parámetros")) == 503
    (fila,) = _guardados()
    assert fila["mensaje"] == "QueryCanceled"


def test_un_rechazo_normal_no_es_un_fallo(api, escritor):
    assert api.post(f"{_RUTA}/no-existe.yml/lanzar").status_code == 404
    errores_registrados.detener()  # espera a que la cola se vacíe
    assert listar(fuente="api") == []


def test_con_la_base_colgada_la_respuesta_sale_igual(api, escritor):
    suelta = threading.Event()
    with patch.object(errores_registrados, "registrar", side_effect=lambda **_k: suelta.wait(10)):
        inicio = time.monotonic()
        assert [_falla(api, RuntimeError("x")) for _ in range(3)] == [500, 500, 500]
        tardo = time.monotonic() - inicio
        suelta.set()
        errores_registrados.detener()
    assert tardo < 3


def test_lo_que_falla_al_guardar_ni_se_reintenta_ni_para_el_hilo(api, escritor):
    guardar = MagicMock(side_effect=[OSError("base caída"), None])
    with patch.object(errores_registrados, "registrar", guardar):
        assert _falla(api, RuntimeError("x")) == 500
        assert _falla(api, RuntimeError("x")) == 500
        errores_registrados.detener()
    assert guardar.call_count == 2


def test_lo_que_no_cabe_en_la_cola_se_pierde_sin_esperar(monkeypatch):
    # Sin hilo que la vacíe, pero dada por arrancada.
    monkeypatch.setattr(errores_registrados, "_hilo", MagicMock())
    scope = {"type": "http", "method": "GET"}
    try:
        for _ in range(errores_registrados._EN_COLA + 5):
            errores_registrados.anotar(scope, RuntimeError("x"))
        assert errores_registrados._cola.qsize() == errores_registrados._EN_COLA
    finally:
        while not errores_registrados._cola.empty():
            errores_registrados._cola.get_nowait()


def test_sin_ruta_que_case_no_se_guarda_lo_que_mando_el_cliente(monkeypatch):
    """El método es texto libre de quien pregunta, igual que la URL."""
    monkeypatch.setattr(errores_registrados, "_hilo", MagicMock())
    errores_registrados.anotar({"method": "ANA", "path": "/ana"}, RuntimeError("x"))
    assert errores_registrados._cola.get_nowait() == ("RuntimeError", "sin ruta")


def test_sin_el_hilo_no_se_acumula_nada():
    errores_registrados.anotar({"method": "GET"}, RuntimeError("x"))
    assert errores_registrados._cola.empty()
