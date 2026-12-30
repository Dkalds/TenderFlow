"""La prueba semanal de «olvidé mi contraseña» (``scheduler/jobs/recuperacion_contrasena.py``).

La API y la base son las de verdad; se sustituyen el servidor de correo, que entrega
lo que la aplicación le manda en un buzón en memoria, y el salto HTTPS.
"""

from __future__ import annotations

import imaplib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from email import message_from_string
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from config import settings
from db.users import create_user, get_user_by_email, set_admin
from scheduler.jobs import recuperacion_contrasena as prueba
from scheduler.jobs.recuperacion_contrasena import NOMBRE_CUENTA, RecuperacionFallida, probar

_BUZON = "avisos@example.com"
_CUENTA = "avisos+tenderflow-recuperacion@example.com"
_API = "https://api.example.test"


class _Buzon:
    """SMTP e IMAP sobre la misma lista: lo enviado aparece en la bandeja de entrada."""

    def __init__(self) -> None:
        self.correos: list[str] = ["To: otra@example.com\n\nun correo de antes"]
        self.entrega = True
        self.deja_leer = True
        self.solo_lectura = False

    # -- SMTP
    def __call__(self, *_args: object, **_kwargs: object) -> _Buzon:
        return self

    def __enter__(self) -> _Buzon:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def ehlo(self) -> None: ...

    def starttls(self) -> None: ...

    def login(self, _usuario: str, _clave: str) -> None: ...

    def sendmail(self, _de: str, _para: list[str], mensaje: str) -> None:
        if self.entrega:
            self.correos.append(mensaje)

    # -- IMAP
    def abrir(self, host: str, *, ssl_context: Any, timeout: int) -> _Buzon:
        assert host == "imap.example.com"
        assert ssl_context.check_hostname
        assert timeout
        if not self.deja_leer:
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        return self

    def status(self, _carpeta: str, _que: str) -> tuple[str, list[bytes]]:
        return "OK", [f'"INBOX" (UIDNEXT {len(self.correos) + 1})'.encode()]

    def select(self, _carpeta: str, *, readonly: bool) -> tuple[str, list[bytes]]:
        self.solo_lectura = readonly
        return "OK", [b"1"]

    def noop(self) -> None: ...

    def uid(self, orden: str, *args: str) -> tuple[str, list[Any]]:
        if orden == "SEARCH":
            para = args[3].strip('"')
            uids = [
                str(i)
                for i, crudo in enumerate(self.correos, start=1)
                if message_from_string(crudo)["To"] == para
            ]
            return "OK", [" ".join(uids).encode()]
        crudo = self.correos[int(args[0]) - 1].encode()
        return "OK", [(b"1 (BODY[] {n}", crudo), b")"]


class _Reloj:
    """Un reloj que solo avanza cuando alguien espera."""

    def __init__(self) -> None:
        self.ahora = 0.0

    def monotonic(self) -> float:
        return self.ahora

    def sleep(self, segundos: float) -> None:
        self.ahora += segundos


@pytest.fixture()
def buzon(client: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Buzon]:
    from services import app_urls
    from services.rate_limiting import DbRateLimiter

    buzon = _Buzon()
    monkeypatch.setattr("services.rate_limiting.get_rate_limiter", lambda: DbRateLimiter())
    monkeypatch.setattr(app_urls.settings, "CORS_ALLOWED_ORIGINS", "https://app.example")
    # Con una lista puesta, como en producción: sin concesión no se entra.
    monkeypatch.setattr(settings, "OAUTH_ALLOWED_EMAILS", "ana@example.com")
    monkeypatch.setattr(settings, "EMAIL_BACKEND", "smtp")
    monkeypatch.setattr(settings, "ALERT_SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(settings, "ALERT_SMTP_USER", _BUZON)
    monkeypatch.setattr(settings, "ALERT_SMTP_PASSWORD", SecretStr("sintetica"))
    monkeypatch.setattr("observability.mailer.smtplib.SMTP", buzon)
    monkeypatch.setattr(prueba.imaplib, "IMAP4_SSL", buzon.abrir)
    monkeypatch.setattr(prueba, "time", _Reloj())

    @contextmanager
    def https(
        metodo: str, url: str, *, headers: dict[str, str], body: bytes, timeout_seconds: float
    ) -> Iterator[SimpleNamespace]:
        assert timeout_seconds
        r = client.request(metodo, url.removeprefix(_API), headers=headers, content=body)
        yield SimpleNamespace(status_code=r.status_code, iter_content=lambda: iter([r.content]))

    monkeypatch.setattr(prueba, "pinned_https_request", https)
    yield buzon


def test_recorre_todo_y_repite_a_la_semana_siguiente(buzon: _Buzon) -> None:
    assert probar(_API)[0] is True

    cuenta = get_user_by_email(_CUENTA)
    assert cuenta is not None
    assert cuenta["display_name"] == NOMBRE_CUENTA
    primera = cuenta["password_hash"]
    assert buzon.solo_lectura

    # La segunda reutiliza la cuenta y no se confunde con el enlace ya gastado.
    assert probar(_API)[0] is True
    cuenta = get_user_by_email(_CUENTA)
    assert cuenta is not None
    assert cuenta["password_hash"] != primera


def test_si_el_correo_no_llega_falla_aunque_la_api_diga_que_si(buzon: _Buzon) -> None:
    buzon.entrega = False
    with pytest.raises(RecuperacionFallida, match="no llegó"):
        probar(_API)


def test_si_el_buzon_no_deja_leer_comprueba_el_envio_y_lo_dice(buzon: _Buzon) -> None:
    buzon.deja_leer = False
    completa, que = probar(_API)
    assert completa is False
    assert "solo se comprobó" in que


def test_sin_leer_y_sin_envio_es_un_fallo(buzon: _Buzon, monkeypatch: pytest.MonkeyPatch) -> None:
    buzon.deja_leer = False
    monkeypatch.setattr("services.password_reset.enviar_email_transaccional", lambda **_k: False)
    with pytest.raises(RecuperacionFallida, match="no envió"):
        probar(_API)


def test_no_toca_una_cuenta_que_no_es_la_suya(buzon: _Buzon) -> None:
    create_user(email=_CUENTA, password_hash="x", display_name="Otra persona")
    with pytest.raises(RecuperacionFallida, match="otra cuenta"):
        probar(_API)
    assert len(buzon.correos) == 1


def test_una_cuenta_de_servicio_con_permisos_es_un_fallo(
    buzon: _Buzon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("services.access_grants.oauth_email_allowed", lambda _e: True)
    with pytest.raises(RecuperacionFallida, match="retirarle el acceso"):
        probar(_API)

    cuenta = get_user_by_email(_CUENTA)
    assert cuenta is not None
    set_admin(cuenta["id"], True, granted_by=None)
    with pytest.raises(RecuperacionFallida, match="otra cuenta"):
        probar(_API)


def test_el_run_publico_no_cuenta_ni_el_correo_ni_el_enlace(
    buzon: _Buzon, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    avisos: list[str] = []
    monkeypatch.setattr(prueba, "notify", lambda *args, **_k: avisos.append(" ".join(args)))
    monkeypatch.setenv("SMOKE_BASE_URL", _API)

    assert prueba.main() == 0
    # Un fallo ajeno cuyo mensaje cita lo que manejaba.
    monkeypatch.setattr(
        prueba, "_cambiar_y_entrar", lambda _b, correo, token: json.loads(f"{correo} {token}")
    )
    assert prueba.main() == 1

    capturado = capfd.readouterr()
    dicho = capturado.out + capturado.err + "".join(avisos)
    assert "JSONDecodeError" in dicho
    assert avisos
    tokens = [t[1] for c in buzon.correos if (t := prueba._TOKEN_RE.search(_texto(c))) is not None]
    assert len(tokens) == 2
    for secreto in (_CUENTA, _BUZON, "#token=", *tokens):
        assert secreto not in dicho


def _texto(crudo: str) -> str:
    mensaje = message_from_string(crudo)
    parte = mensaje.get_payload(0) if mensaje.is_multipart() else mensaje
    contenido = parte.get_payload(decode=True)  # type: ignore[union-attr]  # stubs de email
    return bytes(contenido).decode()  # type: ignore[arg-type]  # ídem
