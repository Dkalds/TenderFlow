"""Sesiones, preferencias y claves de ``/me`` contra su contrato, sin Postgres."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any, get_args
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import api.routes.me as rutas
from db.repositories import notification_preferences as prefs
from db.repositories import notification_settings
from tests.usuarios import autenticado_como


def _ctx(**extra: Any) -> dict[str, Any]:
    return {
        "user_id": 5,
        "scopes": ["*"],
        "auth_method": "session",
        "authenticated_at": datetime.now(UTC).isoformat(),
        "mfa_required": False,
        **extra,
    }


@pytest.fixture
def client() -> Iterator[TestClient]:
    from api.app import app

    with autenticado_como(_ctx()):
        yield TestClient(app)


@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo"),
    [
        ("DELETE", "/api/v1/me/sessions/abc123", None),
        ("POST", "/api/v1/me/keys", {"name": "mia"}),
    ],
)
def test_cerrar_sesiones_y_acunar_claves_exige_sesion_reciente(
    client: TestClient, metodo: str, ruta: str, cuerpo: dict[str, Any] | None
) -> None:
    """Es lo primero que haría alguien con una credencial robada."""
    with autenticado_como(_ctx(auth_method="api_key")):
        assert client.request(metodo, ruta, json=cuerpo).status_code == 403


class TestSesiones:
    RUTA = "/api/v1/me/sessions"

    def test_el_listado_no_expone_el_token_ni_el_hash(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sesion = {
            "token_hash": "h" * 64,
            "created_at": "2026-09-01T10:00:00Z",
            "expires_at": "2026-10-01T10:00:00Z",
            "ip": "10.0.0.1",
            "user_agent": "Firefox",
        }
        monkeypatch.setattr(rutas, "list_active_sessions", lambda uid: [sesion])

        cuerpo = client.get(self.RUTA).json()
        assert "h" * 64 not in str(cuerpo)
        assert "token_hash" not in str(cuerpo)
        assert cuerpo["items"][0]["ip"] == "10.0.0.1"

    @pytest.mark.parametrize("con_cookie", [False, True])
    def test_solo_la_sesion_de_esta_peticion_sale_como_actual(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch, con_cookie: bool
    ) -> None:
        """Una petición con API key no tiene sesión: marcar una sería mentir."""
        from api.routes.auth import SESSION_COOKIE

        sesiones = [{"token_hash": "a" * 64}, {"token_hash": "b" * 64}]
        monkeypatch.setattr(rutas, "list_active_sessions", lambda uid: sesiones)
        monkeypatch.setattr("db.sessions._hash_token", lambda token: "b" * 64)
        if con_cookie:
            client.cookies.set(SESSION_COOKIE, "lo-que-sea")

        items = client.get(self.RUTA).json()["items"]
        assert [i["actual"] for i in items] == [False, con_cookie]

    @pytest.mark.parametrize(
        ("revocada", "codigo", "eventos"), [(True, 204, ["auth.session_revoked"]), (False, 404, [])]
    )
    def test_revocar_una_ajena_es_404_y_la_propia_queda_auditada(
        self,
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
        revocada: bool,
        codigo: int,
        eventos: list[str],
    ) -> None:
        """404 y no 403: distinguirlos le diría a un enumerador si el id existe."""
        log_event = Mock()
        monkeypatch.setattr(rutas, "revoke_session_by_public_id", lambda uid, sid: revocada)
        monkeypatch.setattr(rutas, "log_event", log_event)

        assert client.delete(f"{self.RUTA}/abc123").status_code == codigo
        assert [c.kwargs["event_type"] for c in log_event.call_args_list] == eventos


class TestPreferenciasDeNotificacion:
    RUTA = "/api/v1/me/notification-preferences"

    @staticmethod
    def _guardadas(monkeypatch: pytest.MonkeyPatch, *filas: dict[str, Any]) -> None:
        monkeypatch.setattr(prefs, "listar", lambda uid, organization_id=None: list(filas))
        # Sin fila de entrega: la persona no ha tocado ni la pausa ni la hora del resumen.
        monkeypatch.setattr(notification_settings, "leer", lambda uid: None)

    def test_el_contrato_publica_los_defectos_y_el_vocabulario(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._guardadas(monkeypatch)

        cuerpo = client.get(self.RUTA).json()
        assert cuerpo["defaults"] == dict(prefs.DEFECTOS)
        assert len(cuerpo["tipos"]) == len(prefs.TIPOS)
        assert get_args(rutas.CanalNotificacion) == prefs.CANALES
        assert get_args(rutas.FrecuenciaNotificacion) == prefs.FRECUENCIAS

    def test_cada_fila_sale_tal_cual(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Cada canal con cada frecuencia, y tipos y organizaciones distintos: un valor fijo,
        o tomado de otra fila, no reproduce la lista. ``None`` = en todas partes."""
        ambitos = [("daily_summary", 7), ("pursuit.mention", None)]
        filas = [
            {"tipo": tipo, "canal": canal, "frecuencia": frecuencia, "organization_id": org}
            for tipo, org in ambitos
            for canal in prefs.CANALES
            for frecuencia in prefs.FRECUENCIAS
        ]
        self._guardadas(monkeypatch, *filas)

        items = client.get(self.RUTA).json()["items"]
        assert [{campo: i[campo] for campo in filas[0]} for i in items] == filas

    def test_una_fila_fuera_del_vocabulario_hace_fallar_el_get_con_400(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """La ruta no se salta la fila."""
        self._guardadas(
            monkeypatch,
            {"tipo": "daily_summary", "canal": "email", "frecuencia": "daily"},
            {"tipo": "daily_summary", "canal": "sms", "frecuencia": "weekly"},
        )

        respuesta = client.get(self.RUTA)
        assert respuesta.status_code == 400
        assert respuesta.headers["content-type"] == "application/problem+json"

    def test_la_fila_fuera_del_vocabulario_da_los_mismos_errores_que_el_modelo_publico(
        self,
    ) -> None:
        """Lo que promete ``_CanalYFrecuencia``: solo cambia el título."""

        def _errores(modelo: Any) -> list[tuple[Any, ...]]:
            with pytest.raises(ValidationError) as exc:
                modelo.model_validate(
                    {"tipo": "daily_summary", "canal": "sms", "frecuencia": "weekly"}
                )
            assert exc.value.title == modelo.__name__
            return [(e["loc"], e["type"], e["msg"]) for e in exc.value.errors()]

        internos = _errores(rutas._CanalYFrecuencia)
        assert [e[0] for e in internos] == [("canal",), ("frecuencia",)]
        assert internos == _errores(rutas.NotificationPreference)

    def test_el_put_guarda_cada_preferencia_enviada(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        guardar = Mock()
        monkeypatch.setattr(prefs, "guardar_varias", guardar)

        respuesta = client.put(
            self.RUTA,
            json=[
                {"tipo": "daily_summary", "canal": "email", "frecuencia": "daily"},
                {"tipo": "pursuit.mention", "canal": "in_app", "frecuencia": "immediate"},
            ],
        )
        assert respuesta.status_code == 200
        _, lote = guardar.call_args.args
        assert [fila[0] for fila in lote] == ["daily_summary", "pursuit.mention"]

    def test_un_vocabulario_desconocido_es_422(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fallo = ValueError("tipo desconocido: humo")
        monkeypatch.setattr(prefs, "guardar_varias", Mock(side_effect=fallo))

        humo = {"tipo": "humo", "canal": "email", "frecuencia": "daily"}
        assert client.put(self.RUTA, json=[humo]).status_code == 422


class TestCrearClave:
    RUTA = "/api/v1/me/keys"

    @pytest.fixture
    def crear(self, monkeypatch: pytest.MonkeyPatch) -> Mock:
        crear = Mock(return_value="tf_secreto_unico")
        repo = Mock()
        repo.get_by_hash.return_value = {"id": 11, "expires_at": "2026-12-01T00:00:00Z"}
        monkeypatch.setattr(rutas, "create_api_key", crear)
        monkeypatch.setattr(rutas, "ApiKeyRepository", lambda: repo)
        monkeypatch.setattr(rutas, "log_event", Mock())
        return crear

    def test_una_clave_no_concede_mas_permiso_del_que_tiene_quien_la_crea(
        self, client: TestClient, crear: Mock
    ) -> None:
        """Sin esto, cualquiera acuñaría una credencial `admin` desde su propia cuenta."""
        cuerpo = {"name": "mia", "scopes": "admin"}
        assert client.post(self.RUTA, json=cuerpo).status_code == 403
        crear.assert_not_called()

        with autenticado_como(_ctx(is_admin=True)):
            assert client.post(self.RUTA, json=cuerpo).status_code == 201
        assert crear.call_args.kwargs["scopes"] == "admin"

    def test_los_scopes_se_normalizan_y_el_secreto_sale_en_la_creacion(
        self, client: TestClient, crear: Mock
    ) -> None:
        cuerpo = client.post(self.RUTA, json={"name": "mia", "scopes": " read , write ,read "})
        assert crear.call_args.kwargs["scopes"] == "read,write"
        assert cuerpo.json()["api_key"] == "tf_secreto_unico"  # pragma: allowlist secret
        assert cuerpo.json()["id"] == 11

    def test_un_ttl_fuera_de_rango_es_422(self, client: TestClient, crear: Mock) -> None:
        crear.side_effect = ValueError("expires_days por encima de API_KEY_MAX_TTL_DAYS")
        cuerpo = {"name": "mia", "expires_days": 9999}
        assert client.post(self.RUTA, json=cuerpo).status_code == 422
