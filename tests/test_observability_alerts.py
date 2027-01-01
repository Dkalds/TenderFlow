"""``observability.alerts``: qué se avisa, a quién y cada cuánto.

El transporte (SMTP, sus errores y los proveedores HTTP) está en ``test_mailer.py``.
"""

from __future__ import annotations

import json
import smtplib
from unittest.mock import MagicMock, patch

import pytest
from pydantic import SecretStr

import db.job_locks as job_locks
from config import settings
from observability import alerts, ops_events
from observability.alerts import AlertLevel, _build_html, notify


@pytest.fixture()
def smtp(monkeypatch) -> MagicMock:
    """``_send_smtp`` entrega; el nivel mínimo es ``warn``."""
    doble = MagicMock(return_value=True)
    monkeypatch.setattr(alerts, "_send_smtp", doble)
    monkeypatch.setattr(settings, "ALERT_MIN_LEVEL", "warn")
    return doble


@pytest.fixture()
def ventanas(monkeypatch) -> MagicMock:
    """``acquire``/``release`` de ``db.job_locks``: su SQL lo cubre ``test_job_locks.py``."""
    doble = MagicMock()
    doble.acquire.return_value = True
    monkeypatch.setattr(job_locks, "acquire", doble.acquire)
    monkeypatch.setattr(job_locks, "release", doble.release)
    return doble


# ── Nivel mínimo ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("minimo", "nivel", "enviado"),
    [
        ("error", AlertLevel.WARN, None),
        ("warn", AlertLevel.INFO, None),
        ("warn", AlertLevel.WARN, AlertLevel.WARN),
        ("warn", AlertLevel.CRITICAL, AlertLevel.CRITICAL),
        ("warn", "error", AlertLevel.ERROR),
        # Lo emite el monitor de deriva: sin su entrada salía como aviso.
        ("warn", "crit", AlertLevel.CRITICAL),
        ("warn", "critical", AlertLevel.CRITICAL),
        ("warn", "desconocido", AlertLevel.WARN),
    ],
)
def test_se_envia_desde_el_nivel_minimo(monkeypatch, smtp, minimo, nivel, enviado):
    monkeypatch.setattr(settings, "ALERT_MIN_LEVEL", minimo)
    notify(nivel, "título", "cuerpo", count=3)
    assert [c.args[:2] for c in smtp.call_args_list] == ([(enviado, "título")] if enviado else [])


# ── El correo ───────────────────────────────────────────────────────────────


def _configurar_correo(monkeypatch, configurado: bool) -> None:
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "dest@example.com" if configurado else "")
    monkeypatch.setattr(settings, "ALERT_SMTP_USER", "sender@example.com" if configurado else "")
    clave = "-".join(("clave", "de", "app")) if configurado else ""
    monkeypatch.setattr(settings, "ALERT_SMTP_PASSWORD", SecretStr(clave))


@pytest.mark.parametrize("fallo", [OSError("sin red"), smtplib.SMTPAuthenticationError(535, b"")])
def test_un_fallo_del_correo_no_lanza_y_dice_que_no_salio(monkeypatch, fallo):
    _configurar_correo(monkeypatch, True)
    with patch("smtplib.SMTP", side_effect=fallo):
        assert alerts._send_smtp(AlertLevel.ERROR, "t", "b", {}) is False


@pytest.mark.parametrize("configurado", [True, False])
def test_el_aviso_sale_a_la_direccion_de_operacion(monkeypatch, configurado):
    _configurar_correo(monkeypatch, configurado)
    with patch("smtplib.SMTP") as conexion:
        salio = alerts._send_smtp(AlertLevel.ERROR, "Test error", "algo falló", {"run_id": "abc"})
    assert salio is configurado
    servidor = conexion.return_value.__enter__.return_value
    destinatarios = [c.args[1] for c in servidor.sendmail.call_args_list]
    assert destinatarios == ([["dest@example.com"]] if configurado else [])
    assert conexion.called is configurado


def test_el_html_lleva_titulo_cuerpo_contexto_y_el_color_del_nivel():
    html = _build_html(AlertLevel.WARN, "Mi título", "Descripción del error", {"run": "r1"})
    for texto in ("Mi título", "Descripción del error", "run", "r1", "#e6a817"):
        assert texto in html
    assert "#8b0000" in _build_html(AlertLevel.CRITICAL, "t", "b", {})


def test_build_html_escapa_el_texto_de_terceros():
    """Título, cuerpo y contexto llevan texto del formulario público o del feed:
    un `<a href>` inyectado saldría con el remitente legítimo."""
    enlace = '<a href="https://evil.example/login">Revisar solicitud</a>'
    html = _build_html(
        AlertLevel.INFO,
        f"Empresa {enlace}",
        f"Hola {enlace}",
        {f"clave {enlace}": f'<img src="https://evil.example/p.gif"> {enlace}'},
    )
    assert "<a href" not in html
    assert "<img" not in html
    assert "&lt;a href=&quot;https://evil.example/login&quot;&gt;" in html


# ── Deduplicación con ventana de cooldown ───────────────────────────────────


def _avisar(nivel: str = "error") -> str:
    return notify(nivel, "t", "b", dedup_key="monitor:crit", cooldown_s=3600)


def test_notify_con_dedup_abre_la_ventana_y_envia(smtp, ventanas):
    assert _avisar() == "enviada"
    smtp.assert_called_once()
    ventanas.acquire.assert_called_once_with(
        "alert:monitor:crit", ttl_seconds=3600, holder="observability.alerts"
    )
    ventanas.release.assert_not_called()  # el correo salió: la ventana se queda


def test_notify_dentro_de_la_ventana_no_envia(monkeypatch, smtp, ventanas):
    ventanas.acquire.return_value = False
    log = MagicMock()
    monkeypatch.setattr(alerts, "log", log)
    assert _avisar() == "suprimida_cooldown"
    smtp.assert_not_called()
    assert log.info.call_args.args[0] == "alert_suppressed_cooldown"
    log.log.assert_not_called()  # tampoco la línea "alert": suprimida en los dos canales


def test_notify_si_la_tabla_de_locks_falla_envia_igual(monkeypatch, smtp, ventanas):
    """Fail-open: un aviso repetido es un fastidio, uno perdido es el fallo."""
    ventanas.acquire.side_effect = RuntimeError("db caída")
    log = MagicMock()
    monkeypatch.setattr(alerts, "log", log)
    assert _avisar() == "enviada"
    smtp.assert_called_once()
    assert log.warning.call_args.args[0] == "alert_cooldown_unavailable"


def test_notify_bajo_el_nivel_minimo_no_gasta_la_ventana(smtp, ventanas):
    assert _avisar("info") == "suprimida_nivel"
    smtp.assert_not_called()
    ventanas.acquire.assert_not_called()


def test_notify_sin_los_dos_parametros_no_deduplica(smtp, ventanas):
    assert notify("error", "t", "b") == "enviada"
    assert notify("error", "t", "b", dedup_key="monitor:crit") == "enviada"
    assert smtp.call_count == 2
    ventanas.acquire.assert_not_called()


def test_notify_suelta_la_ventana_si_el_correo_no_sale(smtp, ventanas):
    """Un SMTP caído un día no puede callar la alerta el resto de la semana."""
    smtp.return_value = False
    assert _avisar() == "fallida"
    ventanas.release.assert_called_once_with("alert:monitor:crit", holder="observability.alerts")


# ── El rastro que lee la consola ────────────────────────────────────────────


def _guardados() -> list[dict[str, object]]:
    return [
        json.loads(str(e["detail"]))
        for e in ops_events._buffer
        if e["event_type"] == alerts.AVISO_OPERADOR
    ]


@pytest.mark.parametrize(
    ("en_ventana", "sale", "resultado"),
    [(False, True, "enviada"), (False, False, "fallida"), (True, True, "suprimida_cooldown")],
)
def test_cada_aviso_se_guarda_sin_su_cuerpo_ni_su_contexto(
    smtp, ventanas, en_ventana, sale, resultado
):
    smtp.return_value = sale
    ventanas.acquire.return_value = not en_ventana
    notify(
        "error", "t", "ana@example.com", dedup_key="monitor:crit", cooldown_s=60, quien="ana@x.com"
    )
    assert _guardados() == [
        {"nivel": "error", "titulo": "t", "clave": "monitor:crit", "resultado": resultado}
    ]


def test_no_se_guarda_lo_que_no_llega_al_operador(smtp, ventanas):
    """Bajo el nivel mínimo no se avisó a nadie; con ``to_addr`` es el correo de una persona."""
    notify("info", "bajo el nivel")
    notify("error", "Tu alerta tiene novedades", to_addr="ana@example.com")
    assert _guardados() == []


def test_el_cuerpo_del_correo_de_una_persona_no_va_al_log(smtp, ventanas, monkeypatch):
    log = MagicMock()
    monkeypatch.setattr(alerts, "log", log)
    notify("error", "t", "lo que vigila Ana", to_addr="ana@example.com")
    assert "lo que vigila Ana" not in str(log.mock_calls)


def test_si_el_cuerpo_se_calla_en_el_log_su_clave_no_se_guarda(smtp, ventanas):
    notify("error", "t", "b", dedup_key=["SECRETO_A"], cooldown_s=60, cuerpo_en_log=False)
    assert [a["clave"] for a in _guardados()] == [None]
