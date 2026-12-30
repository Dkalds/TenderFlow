"""Las rutas de organizaciones, tareas, go/no-go y cartera, sin Postgres.

El servicio se inyecta con ``monkeypatch`` y la autenticación con
``autenticado_como``: lo que se ejercita es lo que la ruta aporta, sobre todo **qué
código HTTP recibe cada excepción**, que es lo que la consola lee para decidir qué
decir. Las reglas tienen sus tests en los de cada servicio.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from services.cartera import (
    CarteraNoEncontradaError,
    CarteraResumen,
    ContratoCartera,
    ContratoEvento,
    FechaFinInvalidaError,
)
from services.organizations import (
    OrganizationAccessError,
    OrganizationLifecycleError,
    OrganizationMemberNotFoundError,
    OrganizationPermissionError,
)
from services.pursuit_tasks import PursuitTaskNotFoundError
from services.pursuits import PursuitNotFoundError
from tests.usuarios import autenticado_como

_ORG = "/api/v1/organizations/1"
_PESOS = "/api/v1/organizations/go-no-go/weights"
_TAREAS = "/api/v1/pursuits/3/tasks"
_PUNTOS = "/api/v1/pursuits/3/go-no-go"
_CARTERA = "/api/v1/pursuits/cartera"
_CARGA = "/api/v1/pursuits/direccion/carga"

#: Cada operación: la función del servicio que llama la ruta y una petición válida.
_OPERACIONES: dict[str, tuple[str, str, str, dict[str, Any] | None]] = {
    "traspasar": (
        "api.routes.organizations.transferir_propiedad",
        "POST",
        f"{_ORG}/transfer-ownership",
        {"nuevo_owner_user_id": 9},
    ),
    "salir": ("api.routes.organizations.salir_de_organizacion", "POST", f"{_ORG}/leave", None),
    "previa-del-borrado": (
        "api.routes.organizations.resumen_de_borrado",
        "GET",
        f"{_ORG}/deletion-preview",
        None,
    ),
    "borrar-organizacion": (
        "api.routes.organizations.borrar_organizacion",
        "POST",
        f"{_ORG}/delete",
        {"confirmacion": "BORRAR"},
    ),
    "listar-tareas": ("services.pursuit_tasks.list_tasks", "GET", _TAREAS, None),
    "crear-tarea": ("services.pursuit_tasks.create_task", "POST", _TAREAS, {"titulo": "Revisar"}),
    "cambiar-tarea": (
        "services.pursuit_tasks.update_task",
        "PATCH",
        f"{_TAREAS}/1",
        {"estado": "terminada"},
    ),
    "borrar-tarea": ("services.pursuit_tasks.delete_task", "DELETE", f"{_TAREAS}/1", None),
    "leer-pesos": ("services.go_no_go_puntuacion.get_weights", "GET", _PESOS, None),
    "guardar-pesos": (
        "services.go_no_go_puntuacion.set_weights",
        "PUT",
        _PESOS,
        {"pesos": {"encaje": 3.0}},
    ),
    "leer-puntuacion": ("services.go_no_go_puntuacion.get_score", "GET", _PUNTOS, None),
    "puntuar": (
        "services.go_no_go_puntuacion.set_score",
        "PUT",
        _PUNTOS,
        {"criterio": "encaje", "puntuacion": 4},
    ),
    "resumen-cartera": (
        "api.routes._pursuits_cartera.resumen_de_usuario",
        "GET",
        f"{_CARTERA}/resumen?organization_id=9",
        None,
    ),
    "eventos-cartera": (
        "api.routes._pursuits_cartera.eventos_de_contrato",
        "GET",
        f"{_CARTERA}/3/eventos?organization_id=9",
        None,
    ),
    "fecha-fin": (
        "api.routes._pursuits_cartera.fijar_fecha_fin",
        "PATCH",
        f"{_CARTERA}/11?organization_id=7",
        {"fecha_fin": "2027-06-30"},
    ),
}

_TAREA = {
    "id": 1,
    "pursuit_id": 3,
    "organization_id": 7,
    "titulo": "Revisar el pliego técnico",
    "responsable_user_id": None,
    "responsable_name": None,
    "vence": "2026-10-01",
    "estado": "pendiente",
    "created_at": "2026-09-08T10:00:00Z",
    "updated_at": "2026-09-08T10:00:00Z",
}
_CRITERIOS = [
    {"criterio": c, "etiqueta": c.title(), "invertido": c == "riesgo", "peso": 1.0}
    for c in ("encaje", "capacidad", "competencia", "rentabilidad", "riesgo")
]
_CONFIGURACION = {"organization_id": 7, "umbral": 3.0, "criterios": _CRITERIOS}
_PUNTUACION = {
    **_CONFIGURACION,
    "pursuit_id": 3,
    "total": 4.0,
    "recomendacion": "go",
    "criterios_puntuados": 5,
    "completa": True,
    "decision": None,
    "discrepa": False,
}
_RECUENTO = {"oportunidades": 14, "comentarios": 37, "miembros": 3, "adjuntos": 12, "documentos": 5}


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Con sesión reciente: la comprobación de ``require_recent_session()`` corre de verdad."""
    from api.app import app

    sesion = {
        "user_id": 5,
        "scopes": ["*"],
        "auth_method": "session",
        "authenticated_at": datetime.now(UTC).isoformat(),
        "mfa_required": False,
    }
    with autenticado_como(sesion):
        yield TestClient(app)


def _pedir(client: TestClient, monkeypatch: pytest.MonkeyPatch, operacion: str, doble: Mock) -> Any:
    """La petición válida de ``operacion``, con ``doble`` en el sitio de su servicio."""
    servicio, metodo, ruta, cuerpo = _OPERACIONES[operacion]
    monkeypatch.setattr(servicio, doble)
    return client.request(metodo, ruta, json=cuerpo)


@pytest.mark.parametrize(
    ("operacion", "fallo", "codigo"),
    [
        ("traspasar", OrganizationPermissionError, 403),
        # Un recurso que no está, no un cuerpo mal formado.
        ("traspasar", OrganizationMemberNotFoundError, 404),
        ("traspasar", OrganizationLifecycleError, 409),
        ("salir", OrganizationMemberNotFoundError, 404),
        # El owner: 409 y no 403, porque traspasando primero sí puede.
        ("salir", OrganizationLifecycleError, 409),
        ("previa-del-borrado", OrganizationPermissionError, 403),
        ("borrar-organizacion", OrganizationLifecycleError, 409),
        ("borrar-organizacion", OrganizationMemberNotFoundError, 404),
        ("listar-tareas", PursuitNotFoundError, 404),
        ("listar-tareas", OrganizationAccessError, 403),
        ("crear-tarea", OrganizationPermissionError, 403),
        ("cambiar-tarea", ValueError, 422),
        ("cambiar-tarea", PursuitTaskNotFoundError, 404),
        ("borrar-tarea", PursuitTaskNotFoundError, 404),
        pytest.param(
            "guardar-pesos",
            OrganizationPermissionError,
            403,
            id="un_miembro_raso_no_mueve_los_pesos",
        ),
        ("puntuar", PursuitNotFoundError, 404),
        ("puntuar", ValueError, 422),
        ("resumen-cartera", OrganizationAccessError, 403),
        # Ajeno o inexistente dan lo mismo: la entrada de otro no se confirma.
        ("eventos-cartera", CarteraNoEncontradaError, 404),
        ("eventos-cartera", OrganizationAccessError, 403),
        ("fecha-fin", CarteraNoEncontradaError, 404),
        ("fecha-fin", FechaFinInvalidaError, 422),
        ("fecha-fin", OrganizationAccessError, 403),
        ("fecha-fin", OrganizationPermissionError, 403),
    ],
)
def test_cada_fallo_del_servicio_tiene_su_codigo(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    operacion: str,
    fallo: type[Exception],
    codigo: int,
) -> None:
    respuesta = _pedir(client, monkeypatch, operacion, Mock(side_effect=fallo("el motivo")))

    assert respuesta.status_code == codigo
    if operacion == "fecha-fin":
        assert respuesta.json()["detail"] == "el motivo"


@pytest.mark.parametrize(
    ("operacion", "devuelve", "codigo", "contiene"),
    [
        ("traspasar", None, 200, {"status": "ok"}),
        ("salir", None, 200, {"status": "ok"}),
        # Adjuntos y documentos incluidos: la advertencia no puede callar los ficheros.
        ("previa-del-borrado", _RECUENTO, 200, _RECUENTO),
        ("borrar-organizacion", _RECUENTO, 200, {"oportunidades": 14}),
        ("crear-tarea", _TAREA, 201, {"titulo": "Revisar el pliego técnico"}),
        ("cambiar-tarea", {**_TAREA, "estado": "hecha"}, 200, {"estado": "hecha"}),
        ("guardar-pesos", _CONFIGURACION, 200, {"organization_id": 7}),
        (
            "leer-puntuacion",
            {**_PUNTUACION, "decision": "no_go", "discrepa": True},
            200,
            {"discrepa": True, "recomendacion": "go"},
        ),
        ("puntuar", _PUNTUACION, 200, {"total": 4.0}),
    ],
)
def test_lo_que_devuelve_el_servicio_sale_en_la_respuesta(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    operacion: str,
    devuelve: Any,
    codigo: int,
    contiene: dict[str, Any],
) -> None:
    respuesta = _pedir(client, monkeypatch, operacion, Mock(return_value=devuelve))

    assert respuesta.status_code == codigo, respuesta.text
    assert contiene.items() <= respuesta.json().items()


def test_los_pesos_salen_con_sus_cinco_criterios(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    respuesta = _pedir(client, monkeypatch, "leer-pesos", Mock(return_value=_CONFIGURACION))
    assert len(respuesta.json()["criterios"]) == 5


def test_listar_y_borrar_tareas(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    listado = _pedir(client, monkeypatch, "listar-tareas", Mock(return_value=[_TAREA]))
    assert listado.status_code == 200
    assert listado.json()[0]["titulo"] == "Revisar el pliego técnico"

    borrado = _pedir(client, monkeypatch, "borrar-tarea", Mock(return_value=None))
    assert borrado.status_code == 204
    assert borrado.content == b""


@pytest.mark.parametrize(
    ("operacion", "cuerpo"),
    [
        ("crear-tarea", {"titulo": ""}),
        ("puntuar", {"criterio": "encaje", "puntuacion": 9}),
        ("fecha-fin", {}),
        ("fecha-fin", {"fecha_fin": None}),
        ("fecha-fin", {"fecha_fin": "31/12/2027"}),
        # El origen no se elige: una fecha puesta por esta ruta es `manual`.
        ("fecha-fin", {"fecha_fin": "2027-06-30", "fecha_fin_origen": "publicada"}),
    ],
)
def test_un_cuerpo_invalido_no_llega_al_servicio(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, operacion: str, cuerpo: dict[str, Any]
) -> None:
    servicio, metodo, ruta, _ = _OPERACIONES[operacion]
    doble = Mock()
    monkeypatch.setattr(servicio, doble)

    assert client.request(metodo, ruta, json=cuerpo).status_code == 422
    doble.assert_not_called()


@pytest.mark.parametrize(
    ("metodo", "ruta", "pedido"),
    [
        ("POST", _TAREAS, {"json": {"titulo": "Firma", "horas_estimadas": -1}}),
        ("PATCH", f"{_TAREAS}/1", {"json": {"dependencias": [0]}}),
        ("GET", _CARGA, {"params": {"simular_horas": 8}}),
        (
            "PUT",
            f"{_CARGA}?organization_id=7",
            {"json": {"user_id": 7, "horas_semanales": -1, "ausencias": []}},
        ),
    ],
    ids=["horas-negativas", "dependencia-cero", "simulacion-incompleta", "disponibilidad-negativa"],
)
def test_rechaza_horas_y_simulacion_incompleta(
    client: TestClient, metodo: str, ruta: str, pedido: dict[str, Any]
) -> None:
    assert client.request(metodo, ruta, **pedido).status_code == 422


def test_borrar_la_organizacion_exige_sesion_reciente(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Una API key no alcanza."""
    doble = Mock()
    with autenticado_como({"user_id": 5, "scopes": ["*"], "auth_method": "api_key"}):
        respuesta = _pedir(client, monkeypatch, "borrar-organizacion", doble)
    assert respuesta.status_code == 403
    doble.assert_not_called()


def test_el_resumen_de_la_cartera_no_lo_captura_la_ruta_del_contrato(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`resumen` es un segmento literal: con `{cartera_id}` registrada antes daría 422."""
    resumen = {
        "organization_id": 7,
        "contratos_vivos": 4,
        "importe_en_ejecucion_eur": 1_250_000.0,
        "vencen_6_meses": 2,
        "vencen_6_meses_importe_eur": 300_000.0,
        "sin_renovacion_preparada": 1,
    }
    doble = Mock(return_value=CarteraResumen(**resumen))

    respuesta = _pedir(client, monkeypatch, "resumen-cartera", doble)

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json() == resumen


def test_los_eventos_salen_en_el_orden_en_que_llegan(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    eventos = [
        ContratoEvento(fecha="2025-06-01", tipo="formalizacion", descripcion="Formalizado"),
        ContratoEvento(
            fecha="2026-09-15",
            tipo="modificacion",
            descripcion="Modificación al alza",
            importe_delta_eur=25_000.0,
        ),
    ]

    cuerpo = _pedir(client, monkeypatch, "eventos-cartera", Mock(return_value=eventos)).json()

    assert [(e["fecha"], e["importe_delta_eur"]) for e in cuerpo] == [
        ("2025-06-01", None),
        ("2026-09-15", 25_000.0),
    ]


def test_fijar_la_fecha_de_fin_devuelve_el_contrato_como_queda(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    fijar = Mock(
        return_value=ContratoCartera(
            id=11,
            organization_id=7,
            pursuit_id=3,
            licitacion_id="LIC-1",
            fecha_fin_efectiva="2027-06-30",
            fecha_fin_origen="manual",
            relicitacion_desde="2026-12-30",
            relicitacion_hasta="2027-03-30",
        )
    )

    respuesta = _pedir(client, monkeypatch, "fecha-fin", fijar)

    assert respuesta.status_code == 200, respuesta.text
    # La ruta no le pasa texto al servicio: la fecha llega ya como fecha.
    fijar.assert_called_once_with(5, 11, date(2027, 6, 30), organization_id=7)
    cuerpo = respuesta.json()
    assert (cuerpo["fecha_fin_efectiva"], cuerpo["fecha_fin_origen"]) == ("2027-06-30", "manual")
    # La ventana viaja en la misma respuesta: la fila la pinta sin otra petición.
    assert cuerpo["relicitacion_desde"] == "2026-12-30"
