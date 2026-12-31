"""Export del tablero (C6.7) y re-entrega de webhooks (C2.4), por sus rutas y sin BD."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from services.organizations import OrganizationAccessError
from tests.usuarios import autenticado_como


@pytest.fixture
def client() -> Iterator[TestClient]:
    from api.app import app
    from api.routes.dual_auth import require_admin, require_any_auth

    admin = {"user_id": 5, "scopes": ["*"], "is_admin": True}
    with autenticado_como(admin, require_any_auth, require_admin):
        yield TestClient(app)


class TestExportDelTablero:
    RUTA = "/api/v1/exports/download?recurso=pursuits"

    @pytest.fixture
    def render(self, monkeypatch: pytest.MonkeyPatch) -> Mock:
        render = Mock(return_value=(b"id,titulo\n1,Uno\n", "text/csv", 1))
        monkeypatch.setattr("services.exports.render_pursuits_export", render)
        monkeypatch.setattr("api.tenancy.resolve_organization", lambda *a, **k: (7, "member"))
        return render

    def test_el_tablero_no_se_exporta_en_pdf(self, client: TestClient) -> None:
        """La maquetación en PDF es la del corpus público, con otras columnas."""
        respuesta = client.get(f"{self.RUTA}&format=pdf")
        assert respuesta.status_code == 400
        assert "CSV o Excel" in respuesta.json()["detail"]

    def test_el_csv_sale_como_adjunto_y_con_los_filtros_del_tablero(
        self, client: TestClient, render: Mock
    ) -> None:
        respuesta = client.get(
            f"{self.RUTA}&format=csv&pursuit_status=ganada&responsible_user_id=9&limit=25"
        )
        assert respuesta.status_code == 200
        assert respuesta.content == b"id,titulo\n1,Uno\n"
        assert "oportunidades_" in respuesta.headers["content-disposition"]
        pedido = {"status": "ganada", "responsible_user_id": 9, "limit": 25}
        assert pedido.items() <= render.call_args.kwargs.items()

    def test_sin_acceso_a_la_organizacion_es_403(
        self, client: TestClient, render: Mock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sin_acceso = Mock(side_effect=OrganizationAccessError("no sos miembro"))
        monkeypatch.setattr("api.tenancy.resolve_organization", sin_acceso)
        assert client.get(f"{self.RUTA}&format=csv").status_code == 403
        render.assert_not_called()


class TestReentregaDeWebhook:
    """La autorización cruzada contra Postgres está en ``tests/test_routes_webhooks.py``."""

    RUTA = "/api/v1/webhooks/1/deliveries/2/redeliver"

    @pytest.fixture(autouse=True)
    def repo(self, monkeypatch: pytest.MonkeyPatch) -> Mock:
        """La organización activa se resuelve a la 7, y el webhook es suyo."""
        repo = Mock()
        repo.get_by_id.return_value = {"id": 1, "active": 1}
        monkeypatch.setattr("api.tenancy.resolve_organization", lambda *a, **k: (7, "owner"))
        monkeypatch.setattr("api.routes.webhooks.log_event", Mock())
        monkeypatch.setattr("api.routes.webhooks._repo", repo)
        return repo

    def test_un_webhook_que_no_es_de_la_organizacion_es_404(
        self, client: TestClient, repo: Mock
    ) -> None:
        repo.get_by_id.return_value = None

        assert client.post(self.RUTA).status_code == 404
        repo.get_by_id.assert_called_once_with(1, organization_id=7)

    @pytest.mark.parametrize(
        ("resultado", "codigo"),
        [
            ("no_existe", 404),
            # Ya completada: «no existe» haría buscar un problema que no hay.
            ("no_reenviable", 409),
            # 202 y no 200: se encola, no se reenvía dentro de la petición.
            ("encolada", 202),
        ],
    )
    def test_el_reintento_se_encola_acotado_a_su_webhook(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch, resultado: str, codigo: int
    ) -> None:
        encolar = Mock(return_value=resultado)
        monkeypatch.setattr("db.repositories.webhooks.encolar_reintento", encolar)

        respuesta = client.post(self.RUTA)

        assert respuesta.status_code == codigo
        if codigo == 202:
            assert respuesta.json() == {"status": "encolada"}
        encolar.assert_called_once()
        assert encolar.call_args.args == (2,)
        assert encolar.call_args.kwargs["webhook_id"] == 1
