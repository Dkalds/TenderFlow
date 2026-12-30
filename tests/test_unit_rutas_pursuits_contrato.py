"""Las rutas de C2.2, C6.1 y C6.4 contra su contrato de errores, sin Postgres.

**Por qué existe este fichero.** Se daba por hecho que en este repo un test de
ruta levanta base —la fixture `client` cuelga de `api_db`— y por eso estas rutas
se quedaron sin probar. No es cierto para las que son un envoltorio fino: el
servicio se inyecta con `monkeypatch` y la autenticación con
`dependency_overrides`, y entonces lo que se ejercita es exactamente lo que la
ruta aporta —**el mapeo de excepción a código HTTP**— sin tocar una fila.

Y ese mapeo es justo la parte que ningún test cubría y que no se ve leyendo el
código: que salir siendo owner sea 409 y no 403, que un destinatario que no es
miembro sea 404 y no 400, que un estado de tarea inválido sea 422. Un
`except ValueError` de más o de menos no lo detecta mypy, y el fuzzing solo
encuentra el caso que **rompe**, no el que devuelve el código equivocado.

`require_recent_session()` no se sustituye: se le da un contexto de sesión
reciente y se deja correr, para que su comprobación también se ejecute.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient

from services.cartera import CarteraNoEncontradaError
from services.organizations import (
    OrganizationAccessError,
    OrganizationLifecycleError,
    OrganizationMemberNotFoundError,
    OrganizationPermissionError,
)
from services.pursuit_tasks import PursuitTaskNotFoundError
from services.pursuits import PursuitNotFoundError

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

_PUNTUACION = {
    "pursuit_id": 3,
    "organization_id": 7,
    "criterios": _CRITERIOS,
    "total": 4.0,
    "umbral": 3.0,
    "recomendacion": "go",
    "criterios_puntuados": 5,
    "completa": True,
    "decision": None,
    "discrepa": False,
}


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Cliente con la autenticación sustituida y **sin** base de datos.

    El contexto declara sesión reciente y sin MFA pendiente para que las rutas
    protegidas por `require_recent_session()` lleguen a su cuerpo: esa
    dependencia cuelga de `require_any_auth`, así que sustituir la de abajo basta
    y de paso su propia comprobación se ejecuta de verdad.
    """
    from api.app import app
    from api.routes.dual_auth import require_any_auth

    ctx = {
        "user_id": 5,
        "scopes": ["*"],
        "auth_method": "session",
        "authenticated_at": datetime.now(UTC).isoformat(),
        "mfa_required": False,
    }
    app.dependency_overrides[require_any_auth] = lambda: ctx
    try:
        yield TestClient(app, raise_server_exceptions=True)
    finally:
        app.dependency_overrides.clear()


_ORG = "/api/v1/organizations/1"
_TAREAS = "/api/v1/pursuits/3/tasks"
_CARTERA = "/api/v1/pursuits/cartera"
_NUEVO_OWNER = {"nuevo_owner_user_id": 9}
_CRITERIO = {"criterio": "encaje", "puntuacion": 4}


def _caso(
    nombre: str,
    peticion: str,
    cuerpo: dict[str, Any] | None,
    funcion: str,
    exc: Exception,
    codigo: int,
) -> Any:
    return pytest.param(peticion, cuerpo, funcion, exc, codigo, id=nombre)


@pytest.mark.parametrize(
    ("peticion", "cuerpo", "funcion", "exc", "codigo"),
    [
        _caso(
            "traspasar-sin-ser-owner",
            f"POST {_ORG}/transfer-ownership",
            _NUEVO_OWNER,
            "api.routes.organizations.transferir_propiedad",
            OrganizationPermissionError("no sos owner"),
            403,
        ),
        # No es un cuerpo mal formado (400): es un recurso que no está.
        _caso(
            "traspasar-a-quien-no-es-miembro",
            f"POST {_ORG}/transfer-ownership",
            _NUEVO_OWNER,
            "api.routes.organizations.transferir_propiedad",
            OrganizationMemberNotFoundError("invitalo primero"),
            404,
        ),
        # Conflicto con el estado del recurso, no falta de permiso.
        _caso(
            "traspasar-la-personal",
            f"POST {_ORG}/transfer-ownership",
            _NUEVO_OWNER,
            "api.routes.organizations.transferir_propiedad",
            OrganizationLifecycleError("es la personal"),
            409,
        ),
        _caso(
            "salir-sin-ser-miembro",
            f"POST {_ORG}/leave",
            None,
            "api.routes.organizations.salir_de_organizacion",
            OrganizationMemberNotFoundError("no sos"),
            404,
        ),
        # 403 diría «no podés»; 409 dice «no en este estado», que es lo cierto:
        # traspasando primero, sí puede.
        _caso(
            "salir-siendo-el-owner",
            f"POST {_ORG}/leave",
            None,
            "api.routes.organizations.salir_de_organizacion",
            OrganizationLifecycleError("sos el owner"),
            409,
        ),
        _caso(
            "preview-de-borrado-sin-ser-owner",
            f"GET {_ORG}/deletion-preview",
            None,
            "api.routes.organizations.resumen_de_borrado",
            OrganizationPermissionError("no sos owner"),
            403,
        ),
        _caso(
            "borrar-con-confirmacion-incorrecta",
            f"POST {_ORG}/delete",
            {"confirmacion": "si"},
            "api.routes.organizations.borrar_organizacion",
            OrganizationLifecycleError("escribí BORRAR"),
            409,
        ),
        _caso(
            "borrar-una-organizacion-inexistente",
            f"POST {_ORG}/delete",
            {"confirmacion": "BORRAR"},
            "api.routes.organizations.borrar_organizacion",
            OrganizationMemberNotFoundError("no existe"),
            404,
        ),
        _caso(
            "tareas-de-una-oportunidad-ajena",
            f"GET {_TAREAS}",
            None,
            "services.pursuit_tasks.list_tasks",
            PursuitNotFoundError("no existe"),
            404,
        ),
        _caso(
            "tareas-sin-acceso-a-la-organizacion",
            f"GET {_TAREAS}",
            None,
            "services.pursuit_tasks.list_tasks",
            OrganizationAccessError("no sos miembro"),
            403,
        ),
        _caso(
            "un-viewer-no-crea-tareas",
            f"POST {_TAREAS}",
            {"titulo": "Revisar"},
            "services.pursuit_tasks.create_task",
            OrganizationPermissionError("solo lectura"),
            403,
        ),
        # Entidad no procesable y no 400: sintaxis correcta, valor fuera del vocabulario.
        _caso(
            "tarea-con-estado-invalido",
            f"PATCH {_TAREAS}/1",
            {"estado": "terminada"},
            "services.pursuit_tasks.update_task",
            ValueError("estado inválido: terminada"),
            422,
        ),
        _caso(
            "editar-una-tarea-que-no-existe",
            f"PATCH {_TAREAS}/1",
            {"titulo": "Otro"},
            "services.pursuit_tasks.update_task",
            PursuitTaskNotFoundError("no encontrada"),
            404,
        ),
        _caso(
            "borrar-una-tarea-que-no-esta",
            f"DELETE {_TAREAS}/1",
            None,
            "services.pursuit_tasks.delete_task",
            PursuitTaskNotFoundError("no encontrada"),
            404,
        ),
        _caso(
            "un-miembro-raso-no-mueve-los-pesos",
            "PUT /api/v1/organizations/go-no-go/weights",
            {"pesos": {"encaje": 3.0}},
            "services.go_no_go_puntuacion.set_weights",
            OrganizationPermissionError("solo owner"),
            403,
        ),
        _caso(
            "puntuar-una-oportunidad-ajena",
            "PUT /api/v1/pursuits/3/go-no-go",
            _CRITERIO,
            "services.go_no_go_puntuacion.set_score",
            PursuitNotFoundError("no existe"),
            404,
        ),
        _caso(
            "puntuar-un-criterio-desconocido",
            "PUT /api/v1/pursuits/3/go-no-go",
            {"criterio": "suerte", "puntuacion": 4},
            "services.go_no_go_puntuacion.set_score",
            ValueError("criterio desconocido"),
            422,
        ),
        _caso(
            "resumen-de-cartera-de-una-organizacion-ajena",
            f"GET {_CARTERA}/resumen?organization_id=9",
            None,
            "api.routes.pursuits.resumen_de_usuario",
            OrganizationAccessError("no perteneces"),
            403,
        ),
        # Ajeno o inexistente dan lo mismo: la entrada de otro no se confirma.
        _caso(
            "eventos-de-un-contrato-fuera-de-la-cartera",
            f"GET {_CARTERA}/3/eventos",
            None,
            "api.routes.pursuits.eventos_de_contrato",
            CarteraNoEncontradaError("no encontrado"),
            404,
        ),
        # 403 y 404 no son intercambiables: uno dice «no sos de esa organización»
        # y el otro, «ese contrato no está en la tuya».
        _caso(
            "eventos-de-una-organizacion-ajena",
            f"GET {_CARTERA}/3/eventos?organization_id=9",
            None,
            "api.routes.pursuits.eventos_de_contrato",
            OrganizationAccessError("no perteneces"),
            403,
        ),
    ],
)
def test_cada_fallo_del_servicio_sale_con_su_codigo(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    peticion: str,
    cuerpo: dict[str, Any] | None,
    funcion: str,
    exc: Exception,
    codigo: int,
) -> None:
    def _falla(*a: object, **k: object) -> None:
        raise exc

    monkeypatch.setattr(funcion, _falla)
    metodo, ruta = peticion.split(" ")

    assert client.request(metodo, ruta, json=cuerpo).status_code == codigo


class TestTraspasoDePropiedad:
    RUTA = "/api/v1/organizations/1/transfer-ownership"
    CUERPO: ClassVar[dict[str, Any]] = {"nuevo_owner_user_id": 9}

    def test_el_traspaso_bueno_responde_ok(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import api.routes.organizations as rutas

        monkeypatch.setattr(rutas, "transferir_propiedad", lambda **k: None)

        respuesta = client.post(self.RUTA, json=self.CUERPO)
        assert respuesta.status_code == 200
        assert respuesta.json() == {"status": "ok"}


class TestSalida:
    RUTA = "/api/v1/organizations/1/leave"

    def test_la_salida_buena_responde_ok(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import api.routes.organizations as rutas

        monkeypatch.setattr(rutas, "salir_de_organizacion", lambda **k: None)

        assert client.post(self.RUTA).json() == {"status": "ok"}


class TestBorrado:
    PREVIEW = "/api/v1/organizations/1/deletion-preview"
    BORRAR = "/api/v1/organizations/1/delete"

    def test_el_preview_cuenta_lo_que_se_va_a_perder(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import api.routes.organizations as rutas

        # El doble devuelve lo mismo que el repositorio real, adjuntos incluidos:
        # el DTO los tiraba y la advertencia callaba los ficheros del equipo.
        monkeypatch.setattr(
            rutas,
            "resumen_de_borrado",
            lambda **k: {
                "oportunidades": 14,
                "comentarios": 37,
                "miembros": 3,
                "adjuntos": 12,
                "documentos": 5,
            },
        )

        assert client.get(self.PREVIEW).json() == {
            "oportunidades": 14,
            "comentarios": 37,
            "miembros": 3,
            "adjuntos": 12,
            "documentos": 5,
        }

    def test_el_borrado_devuelve_el_recuento_de_lo_borrado(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Es lo que va al registro de auditoría."""
        import api.routes.organizations as rutas

        monkeypatch.setattr(
            rutas,
            "borrar_organizacion",
            lambda **k: {"oportunidades": 2, "comentarios": 5, "miembros": 1},
        )

        respuesta = client.post(self.BORRAR, json={"confirmacion": "BORRAR"})
        assert respuesta.status_code == 200
        assert respuesta.json()["oportunidades"] == 2

    def test_una_sesion_vieja_no_borra_nada(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """El borrado exige sesión reciente: una API key no alcanza."""
        from api.app import app
        from api.routes.dual_auth import require_any_auth

        app.dependency_overrides[require_any_auth] = lambda: {
            "user_id": 5,
            "scopes": ["*"],
            "auth_method": "api_key",
        }
        try:
            c = TestClient(app, raise_server_exceptions=True)
            assert c.post(self.BORRAR, json={"confirmacion": "BORRAR"}).status_code == 403
        finally:
            app.dependency_overrides.clear()


class TestRutasDeTareas:
    LISTA = "/api/v1/pursuits/3/tasks"
    UNA = "/api/v1/pursuits/3/tasks/1"

    def test_rechaza_horas_y_simulacion_incompleta(self, client: TestClient) -> None:
        invalida = {"titulo": "Firma", "horas_estimadas": -1}
        assert client.post(self.LISTA, json=invalida).status_code == 422
        assert client.patch(self.UNA, json={"dependencias": [0]}).status_code == 422
        carga = "/api/v1/pursuits/direccion/carga"
        assert client.get(carga, params={"simular_horas": 8}).status_code == 422
        disponibilidad = {"user_id": 7, "horas_semanales": -1, "ausencias": []}
        respuesta = client.put(carga, json=disponibilidad, params={"organization_id": 7})
        assert respuesta.status_code == 422

    def test_listar_devuelve_las_tareas_tipadas(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import services.pursuit_tasks as svc

        monkeypatch.setattr(svc, "list_tasks", lambda *a, **k: [_TAREA])

        respuesta = client.get(self.LISTA)
        assert respuesta.status_code == 200
        assert respuesta.json()[0]["titulo"] == "Revisar el pliego técnico"

    def test_crear_devuelve_201(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        import services.pursuit_tasks as svc

        monkeypatch.setattr(svc, "create_task", lambda *a, **k: _TAREA)

        assert client.post(self.LISTA, json={"titulo": "Revisar"}).status_code == 201

    def test_un_titulo_vacio_lo_rechaza_el_contrato(self, client: TestClient) -> None:
        """No llega al servicio: lo para el DTO."""
        assert client.post(self.LISTA, json={"titulo": ""}).status_code == 422

    def test_actualizar_devuelve_la_tarea(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import services.pursuit_tasks as svc

        monkeypatch.setattr(svc, "update_task", lambda *a, **k: {**_TAREA, "estado": "hecha"})

        assert client.patch(self.UNA, json={"estado": "hecha"}).json()["estado"] == "hecha"

    def test_borrar_devuelve_204_sin_cuerpo(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import services.pursuit_tasks as svc

        monkeypatch.setattr(svc, "delete_task", lambda *a, **k: None)

        respuesta = client.delete(self.UNA)
        assert respuesta.status_code == 204
        assert respuesta.content == b""


class TestRutasDeGoNoGo:
    PESOS = "/api/v1/organizations/go-no-go/weights"
    PUNTUACION = "/api/v1/pursuits/3/go-no-go"

    def test_los_pesos_salen_con_sus_cinco_criterios(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import services.go_no_go_puntuacion as svc

        monkeypatch.setattr(
            svc,
            "get_weights",
            lambda *a, **k: {"organization_id": 7, "umbral": 3.0, "criterios": _CRITERIOS},
        )

        assert len(client.get(self.PESOS).json()["criterios"]) == 5

    def test_los_pesos_se_guardan_y_se_devuelven(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import services.go_no_go_puntuacion as svc

        monkeypatch.setattr(
            svc,
            "set_weights",
            lambda *a, **k: {"organization_id": 7, "umbral": 3.0, "criterios": _CRITERIOS},
        )

        assert client.put(self.PESOS, json={"pesos": {"encaje": 3.0}}).status_code == 200

    def test_la_puntuacion_viaja_con_la_discrepancia(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import services.go_no_go_puntuacion as svc

        monkeypatch.setattr(
            svc, "get_score", lambda *a, **k: {**_PUNTUACION, "decision": "no_go", "discrepa": True}
        )

        cuerpo = client.get(self.PUNTUACION).json()
        assert cuerpo["discrepa"] is True
        assert cuerpo["recomendacion"] == "go"

    def test_una_puntuacion_fuera_de_rango_la_para_el_contrato(self, client: TestClient) -> None:
        """1..5: no llega al servicio."""
        respuesta = client.put(self.PUNTUACION, json={"criterio": "encaje", "puntuacion": 9})
        assert respuesta.status_code == 422

    def test_puntuar_devuelve_la_ficha_recalculada(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import services.go_no_go_puntuacion as svc

        monkeypatch.setattr(svc, "set_score", lambda *a, **k: _PUNTUACION)

        respuesta = client.put(self.PUNTUACION, json={"criterio": "encaje", "puntuacion": 4})
        assert respuesta.status_code == 200
        assert respuesta.json()["total"] == 4.0


class TestRutasDeCartera:
    """Los dos agregados de la cartera cuando van bien; sus 403 y 404 están en la tabla.

    Que `/cartera/resumen` responda sus totales prueba además que no lo captura
    una ruta con parámetro registrada antes: daría 422.
    """

    RESUMEN = "/api/v1/pursuits/cartera/resumen"
    EVENTOS = "/api/v1/pursuits/cartera/3/eventos"

    _RESUMEN: ClassVar[dict[str, Any]] = {
        "organization_id": 7,
        "contratos_vivos": 4,
        "importe_en_ejecucion_eur": 1_250_000.0,
        "vencen_6_meses": 2,
        "vencen_6_meses_importe_eur": 300_000.0,
        "sin_renovacion_preparada": 1,
    }

    def test_el_resumen_devuelve_los_agregados_tipados(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import api.routes.pursuits as rutas
        from services.cartera import CarteraResumen

        monkeypatch.setattr(
            rutas, "resumen_de_usuario", lambda *a, **k: CarteraResumen(**self._RESUMEN)
        )

        respuesta = client.get(self.RESUMEN)

        assert respuesta.status_code == 200, respuesta.text
        assert respuesta.json() == self._RESUMEN

    def test_los_eventos_salen_en_el_orden_en_que_llegan(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Del más antiguo al más nuevo: la ruta no reordena lo que le dan."""
        import api.routes.pursuits as rutas
        from services.cartera import ContratoEvento

        monkeypatch.setattr(
            rutas,
            "eventos_de_contrato",
            lambda *a, **k: [
                ContratoEvento(fecha="2025-06-01", tipo="formalizacion", descripcion="Formalizado"),
                ContratoEvento(
                    fecha="2026-09-15",
                    tipo="modificacion",
                    descripcion="Modificación al alza",
                    importe_delta_eur=25_000.0,
                ),
            ],
        )

        cuerpo = client.get(self.EVENTOS).json()

        assert [e["fecha"] for e in cuerpo] == ["2025-06-01", "2026-09-15"]
        assert cuerpo[0]["importe_delta_eur"] is None
        assert cuerpo[1]["importe_delta_eur"] == 25_000.0
