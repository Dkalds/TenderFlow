"""El cierre del embudo de acceso: a quién se avisa, cuándo y con qué.

Quien pide acceso recibe un correo cuando el operador lo pide y no antes, pulsar dos
veces no le escribe dos veces, un SMTP caído no convierte una aprobación buena en un
error, y el aviso al operador no depende de que haya un webhook configurado.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import DEFAULT, MagicMock, patch

import pytest

from api.app import app
from observability.alerts import _entregar_email, enviar_email_transaccional
from services.rate_limiting import DbRateLimiter
from services.solicitudes_acceso import (
    avisar_operador_de_solicitud,
    notificar_acceso_concedido,
    url_de_login,
)
from tests.usuarios import autenticado_como, principal_de_sesion

RUTA = "/api/v1/admin/solicitudes-acceso"
_CORREO = "ana@empresa.example"
_LOGIN = "https://x.example/login"


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    return TestClient(app)


@pytest.mark.parametrize(
    ("cors", "oauth", "esperada"),
    [
        ("https://app.example, https://otro.example", "", "https://app.example/login"),
        (
            "",
            "https://app.example/api/v1/auth/oauth/google/callback",
            "https://app.example/login",
        ),
        # Mejor un correo sin botón que un botón a ninguna parte.
        ("", "", None),
    ],
    ids=["primer-origen-cors", "origen-del-callback", "sin-configuracion"],
)
def test_url_de_login(cors, oauth, esperada):
    ajustes = SimpleNamespace(CORS_ALLOWED_ORIGINS=cors, OAUTH_REDIRECT_URI=oauth)
    with patch("services.app_urls.settings", ajustes):
        assert url_de_login() == esperada


class TestCorreoDeAcceso:
    @pytest.fixture(autouse=True)
    def enviar(self):
        with (
            patch("services.solicitudes_acceso.url_de_login", return_value=_LOGIN),
            patch("services.solicitudes_acceso.enviar_email_transaccional") as enviar,
        ):
            enviar.return_value = True
            yield enviar

    def test_ofrece_crear_la_cuenta_con_el_correo_puesto_y_tambien_google(self, enviar):
        """RFC 2026-10-21. Los enlaces van en las dos partes del multipart."""
        assert notificar_acceso_concedido(email="ana+tf@empresa.example", empresa="Empresa SL")

        kwargs = enviar.call_args.kwargs
        assert kwargs["to_addr"] == "ana+tf@empresa.example"
        assert "acceso" in kwargs["subject"].lower()
        alta = f"{_LOGIN}?modo=registro&email=ana%2Btf%40empresa.example"
        assert alta in kwargs["texto"]
        assert alta.replace("&", "&amp;") in kwargs["html"]
        assert f"Google: {_LOGIN}" in kwargs["texto"]
        assert f'href="{_LOGIN}"' in kwargs["html"]

    @pytest.mark.parametrize("login", [_LOGIN, None], ids=["con-boton", "sin-url-de-login"])
    def test_escapa_el_nombre_de_empresa_en_el_html(self, enviar, login):
        """`empresa` es texto que escribió un desconocido en un formulario público."""
        with patch("services.solicitudes_acceso.url_de_login", return_value=login):
            assert notificar_acceso_concedido(email=_CORREO, empresa="<script>alert(1)</script>")

        html_generado = enviar.call_args.kwargs["html"]
        assert "<script>" not in html_generado
        assert "&lt;script&gt;" in html_generado

    def test_un_smtp_caido_no_lanza(self, enviar):
        """La solicitud ya está marcada cuando esto corre: no puede reventar."""
        enviar.return_value = False
        assert notificar_acceso_concedido(email=_CORREO) is False

    def test_no_registra_la_direccion_completa(self):
        with patch("services.solicitudes_acceso.log") as log:
            notificar_acceso_concedido(email=_CORREO)

        registrado = log.info.call_args.kwargs
        assert registrado["dominio"] == "empresa.example"
        assert _CORREO not in str(registrado)


@pytest.mark.parametrize(
    ("enviar", "destinatario", "registrado"),
    [
        (lambda to, **k: enviar_email_transaccional(to_addr=to, **k), _CORREO, "empresa.example"),
        # El buzón de una alerta es configuración del despliegue: saber a cuál salió
        # es lo que hace diagnosticable un correo que no llega.
        (
            lambda to, **k: _entregar_email(recipient=to, **k),
            "ops@outvey.example",
            "ops@outvey.example",
        ),
    ],
    ids=["producto-solo-el-dominio", "alerta-de-operacion"],
)
def test_que_direccion_registra_el_transporte(enviar, destinatario, registrado):
    ajustes = SimpleNamespace(
        EMAIL_BACKEND="smtp",
        EMAIL_FROM="",
        EMAIL_FROM_NAME="Outvey",
        EMAIL_REPLY_TO="",
        ALERT_SMTP_USER="bot@outvey.example",
        ALERT_SMTP_PASSWORD=SimpleNamespace(get_secret_value=lambda: "clave-de-app"),
        ALERT_SMTP_HOST="smtp.example",
        ALERT_SMTP_PORT=587,
    )
    with (
        patch("config.settings", ajustes),
        patch("smtplib.SMTP"),
        patch("observability.alerts.log") as log,
    ):
        assert enviar(destinatario, subject="asunto", texto="hola", html="<p>hola</p>") is True

    assert log.info.call_args.kwargs["to"] == registrado
    if registrado != destinatario:
        assert destinatario not in str(log.info.call_args)


class TestAvisoAlOperador:
    """El formulario que lo dispara es público, anónimo y sin captcha: se agrupa.

    Un aviso por solicitud lo convertía en un amplificador de correo contra el único
    buzón remitente del proyecto, el mismo que envía las alertas de infraestructura.
    """

    @pytest.fixture(autouse=True)
    def limiter(self):
        limiter = MagicMock()
        limiter.check.return_value = True
        with patch("services.rate_limiting.get_rate_limiter", return_value=limiter):
            yield limiter

    @pytest.fixture(autouse=True)
    def notify(self):
        with patch("services.solicitudes_acceso.notify") as notify:
            yield notify

    @staticmethod
    def _avisar() -> bool:
        return avisar_operador_de_solicitud(
            solicitud_id=7, empresa="Empresa SL", origen="landing", pendientes=3
        )

    def test_no_propaga_si_el_canal_falla(self, notify):
        """Corre después de responderle al visitante: su alta ya está hecha."""
        notify.side_effect = RuntimeError("smtp")
        assert self._avisar() is False

    def test_no_incluye_datos_de_contacto(self, notify):
        """El aviso dice que hay algo que atender, no quién lo pide."""
        self._avisar()
        enviado = str(notify.call_args)
        assert "@" not in enviado
        assert "Empresa SL" in enviado

    def test_el_segundo_aviso_de_la_ventana_no_escribe(self, limiter, notify):
        limiter.check.side_effect = [True, False]
        assert [self._avisar(), self._avisar()] == [True, False]
        assert notify.call_count == 1

    def test_la_clave_del_bucket_es_global_y_no_por_ip(self, limiter):
        """El recurso que se protege es un buzón: con clave por IP basta rotar de origen."""
        self._avisar()
        assert limiter.check.call_args.args[0] == "aviso_solicitudes"
        assert limiter.check.call_args.kwargs["max_calls"] == 1
        assert limiter.check.call_args.kwargs["window_seconds"] >= 600

    def test_un_limiter_caido_no_silencia_el_aviso(self, limiter, notify):
        """El fallo que se acepta al degradar es el ruido, nunca el silencio."""
        limiter.check.side_effect = RuntimeError("backend caído")
        assert self._avisar() is True
        notify.assert_called_once()

    def test_una_bd_de_cuotas_caida_no_silencia_el_aviso(self, notify):
        """El limiter real no lanza: con la BD caída deniega, y al resto lo sigue denegando."""
        with (
            patch("db.rate_limits._connect", side_effect=RuntimeError("BD caída")),
            patch("services.rate_limiting.get_rate_limiter", DbRateLimiter),
        ):
            assert self._avisar() is True
            assert DbRateLimiter().check("api:ip:203.0.113.9", max_calls=120) is False
        notify.assert_called_once()


class TestPatchNotifica:
    @pytest.fixture(autouse=True)
    def ruta(self):
        """La ruta con sus colaboradores doblados: solicitud pendiente de alguien que ya entra."""
        ahora = datetime.now(UTC).isoformat()
        with (
            autenticado_como(principal_de_sesion(1, is_admin=True, authenticated_at=ahora)),
            patch.multiple(
                "api.routes.admin_solicitudes",
                actualizar_estado=DEFAULT,
                log_event=DEFAULT,
                obtener_solicitud=DEFAULT,
                grant_access_request=DEFAULT,
                notificar_acceso_concedido=DEFAULT,
                _oauth_access_allowed=DEFAULT,
            ) as dobles,
        ):
            ruta = SimpleNamespace(**dobles)
            ruta.actualizar_estado.return_value = True
            ruta.obtener_solicitud.return_value = self._solicitud("pendiente")
            ruta.notificar_acceso_concedido.return_value = True
            ruta._oauth_access_allowed.return_value = True
            yield ruta

    @staticmethod
    def _solicitud(estado: str) -> dict[str, object]:
        return {"id": 7, "email": _CORREO, "empresa": "Empresa SL", "estado": estado}

    @staticmethod
    def _patch(client, **body: object) -> dict[str, object]:
        resp = client.patch(f"{RUTA}/7", json=body)
        assert resp.status_code == 200
        return resp.json()

    @pytest.mark.parametrize(
        "body",
        [{"estado": "atendida"}, {"estado": "descartada", "notificar": True}],
        ids=["sin-pedirlo", "descartar-nunca-escribe"],
    )
    def test_sin_aviso_no_lee_ni_escribe_a_nadie(self, client, ruta, body):
        assert self._patch(client, **body) == {"status": "ok", "notificado": None, "grant_id": None}
        ruta.obtener_solicitud.assert_not_called()
        ruta.notificar_acceso_concedido.assert_not_called()

    @pytest.mark.parametrize("sale", [True, False])
    def test_con_acceso_efectivo_el_aviso_sale_y_se_reporta(self, client, ruta, sale):
        """Si el correo no sale, el operador tiene que saber que no ha avisado a nadie."""
        ruta.notificar_acceso_concedido.return_value = sale

        cuerpo = self._patch(client, estado="atendida", notificar=True)

        assert cuerpo == {"status": "ok", "notificado": sale, "grant_id": None}
        ruta._oauth_access_allowed.assert_awaited_once_with(_CORREO)
        ruta.notificar_acceso_concedido.assert_called_once_with(email=_CORREO, empresa="Empresa SL")

    def test_no_reenvia_a_quien_ya_estaba_atendido(self, client, ruta):
        ruta.obtener_solicitud.return_value = self._solicitud("atendida")

        assert self._patch(client, estado="atendida", notificar=True)["notificado"] is False
        ruta.notificar_acceso_concedido.assert_not_called()

    def test_sin_acceso_efectivo_no_promete_la_entrada(self, client, ruta):
        """``notificar`` sin ``conceder`` no habilita: el login daría ``email_not_allowed``."""
        ruta._oauth_access_allowed.return_value = False

        # Se pidió y no salió: `False`, no `None`. Sin concesión.
        assert self._patch(client, estado="atendida", notificar=True) == {
            "status": "ok",
            "notificado": False,
            "grant_id": None,
        }
        ruta.notificar_acceso_concedido.assert_not_called()
        ruta._oauth_access_allowed.assert_awaited_once_with(_CORREO)
        # El cambio de estado se aplica igual, con su rastro.
        ruta.actualizar_estado.assert_called_once_with(7, "atendida")
        assert ruta.log_event.call_args.kwargs["event_type"] == "solicitud_acceso.estado"

    def test_al_conceder_no_hace_falta_volver_a_preguntar(self, client, ruta):
        """La concesión se acaba de escribir en esta misma petición: ya es efectiva."""
        ruta.grant_access_request.return_value = {
            "grant": {"id": 11},
            "email": _CORREO,
            "empresa": "Empresa SL",
            "previous_state": "pendiente",
        }

        cuerpo = self._patch(client, estado="atendida", conceder="email", notificar=True)

        assert cuerpo == {"status": "ok", "notificado": True, "grant_id": 11}
        ruta._oauth_access_allowed.assert_not_awaited()
        ruta.notificar_acceso_concedido.assert_called_once_with(email=_CORREO, empresa="Empresa SL")
