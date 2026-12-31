"""``/admin/tareas`` por HTTP: quién entra, qué enseña y qué rastro deja lanzar una.

Qué decide si una se lanza o está atrasada va sin BD en ``test_unit_tareas_automaticas.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect_read
from services import tareas_automaticas as tareas
from tests.claves import clave_de_prueba, dueno_de_prueba

_RUTA = "/api/v1/admin/tareas"
_AHORA = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)


@pytest.fixture
def admin(api_db: object) -> dict[str, str]:
    clave = clave_de_prueba("admin", scopes="*", user_id=dueno_de_prueba(admin=True))
    return {"X-API-Key": clave}


def _rastro() -> list[tuple[Any, ...]]:
    with connect_read() as c:
        filas = c.execute("SELECT action, detail FROM audit_log WHERE action = 'task.launched'")
        return [tuple(f) for f in filas.fetchall()]


def test_solo_para_administradores(client, auth):
    with patch.object(tareas, "lanzar") as lanzar:
        assert client.get(_RUTA, headers=auth).status_code == 403
        assert client.post(f"{_RUTA}/smoke.yml/lanzar", headers=auth).status_code == 403
    lanzar.assert_not_called()


def test_el_listado_lleva_el_estado_y_las_versiones(client, admin):
    pliegos = next(t for t in tareas.TAREAS if t.workflow == "pliegos.yml")
    tablero = tareas.Tablero(
        github="ok",
        consultado_at=_AHORA,
        tareas=(
            tareas.EstadoTarea(
                pliegos, leida=True, atrasada=True, ultima_at=_AHORA, resultado="fallo", url="u"
            ),
        ),
        versiones=tareas.Versiones(
            api="a1b2c3d",
            mcp=None,
            integrado="fffffff",
            entrega=tareas.Entrega("a1b2c3d", _AHORA, en_curso=False, resultado="fallo", url="u"),
        ),
    )
    with patch.object(tareas, "tablero", return_value=tablero):
        cuerpo = client.get(_RUTA, headers=admin).json()

    (tarea,) = cuerpo["tareas"]
    assert (tarea["workflow"], tarea["cada"]) == ("pliegos.yml", "cada día")
    assert (tarea["lanzable"], tarea["atrasada"], tarea["resultado"]) == (True, True, "fallo")
    # Su rojo puede ser solo el de la auditoría de dependencias.
    assert tarea["texto_si_falla"] == "Falló una parte"
    assert cuerpo["versiones"]["integrado"] == "fffffff"
    assert cuerpo["versiones"]["entrega"]["commit"] == "a1b2c3d"


def test_sin_credencial_responde_y_lo_dice(client, admin):
    """Fuera de producción no hay ninguna: es el caso real de este entorno."""
    tareas.olvidar_lectura()
    cuerpo = client.get(_RUTA, headers=admin).json()
    tareas.olvidar_lectura()

    assert cuerpo["github"] == "sin_conexion"
    assert len(cuerpo["tareas"]) == len(tareas.TAREAS)
    assert not any(t["leida"] for t in cuerpo["tareas"])


@pytest.mark.parametrize(
    "workflow",
    [
        "migrate.yml",
        "entrega.yml",
        "operaciones-datos.yml",
        # Está en la lista, pero no se lanza desde aquí.
        "ml-entrenar.yml",
    ],
)
def test_lo_que_no_esta_en_la_lista_no_se_lanza(client, admin, workflow: str):
    with patch.object(tareas, "lanzar") as lanzar:
        assert client.post(f"{_RUTA}/{workflow}/lanzar", headers=admin).status_code == 404
    lanzar.assert_not_called()


def test_lanzar_queda_en_la_auditoria(client, admin):
    with patch.object(tareas, "lanzar", return_value="lanzada") as lanzar:
        resp = client.post(f"{_RUTA}/smoke.yml/lanzar", headers=admin)

    assert resp.status_code == 202, resp.text
    assert "Sondear la API" in resp.json()["detalle"]
    assert lanzar.call_args.args[0].workflow == "smoke.yml"
    ((_, detalle),) = _rastro()
    assert "workflow:smoke.yml" in detalle
    assert "success" in detalle


@pytest.mark.parametrize(
    ("resultado", "estado", "texto"),
    [
        ("en_curso", 409, "en marcha"),
        ("deshabilitada", 409, "desactivada"),
        ("hace_un_momento", 429, "Se acaba de intentar lanzar"),
        ("sin_respuesta", 502, "GitHub no responde o no acepta la credencial"),
        ("rechazada", 502, "permiso"),
        ("sin_conexion", 503, "no está conectada"),
    ],
)
def test_por_que_no_se_lanzo(client, admin, resultado: str, estado: int, texto: str):
    with patch.object(tareas, "lanzar", return_value=resultado):
        resp = client.post(f"{_RUTA}/smoke.yml/lanzar", headers=admin)

    assert resp.status_code == estado
    assert texto in resp.json()["detail"]
    assert resp.headers.get("Retry-After") == ("60" if estado == 429 else None)
    # Solo se apunta lo que llegó a pedirse a GitHub.
    assert ["failure" in detalle for _, detalle in _rastro()] == (
        [True] if resultado == "rechazada" else []
    )
