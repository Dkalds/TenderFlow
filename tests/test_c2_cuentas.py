"""Cuentas y seguridad: lo que el usuario no podía gobernar (C2)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import db.webhooks as wh
from api import middleware
from api.auth import hash_api_key
from api.routes import organizations as rutas_organizacion
from api.routes.me import _validar_scopes
from api.routes.metrics import SCOPE_METRICAS
from api.routes.security import ClientErrorRow
from db.repositories.client_errors import fingerprint
from db.repositories.notification_preferences import (
    AVISOS,
    CANALES,
    EMPRESAS_VIGILADAS,
    FRECUENCIAS,
    INFORME_SEMANAL,
    frecuencia_por_defecto,
    guardar_varias,
)
from db.repositories.webhooks import WebhookRepository, crear_entrega, encolar_reintento
from db.sessions import (
    create_session,
    list_active_sessions,
    revoke_session_by_public_id,
    session_public_id,
)
from llm.budget import BudgetGuard, LLMBudgetExceeded
from scheduler.jobs import build_default_registry
from scheduler.pipeline_runs import CANONICAL_STEPS
from scheduler.retention import COLUMNA_FECHA
from scripts import check_inline_styles
from shared import webhook_retry
from shared.events import CATALOGO
from shared.webhook_retry import MAX_INTENTOS, decidir, espera_para
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

_WEB_SRC = Path(__file__).resolve().parent.parent / "web" / "src"


# ── Sesiones ────────────────────────────────────────────────────────────────


def test_revocar_una_sesion_solo_vale_con_el_id_entero_y_para_su_dueno(db) -> None:
    """Un prefijo casaría con muchas sesiones, y los ids públicos se enumeran."""
    duena, otro = crear_usuario("duena@example.test"), crear_usuario("otro@example.test")
    create_session(duena)
    create_session(duena)
    token_hash = str(list_active_sessions(duena)[0]["token_hash"])
    publico = session_public_id(token_hash)

    assert publico != token_hash
    assert revoke_session_by_public_id(duena, "") is False
    assert revoke_session_by_public_id(duena, publico[:2]) is False
    assert revoke_session_by_public_id(otro, publico) is False
    assert len(list_active_sessions(duena)) == 2

    assert revoke_session_by_public_id(duena, publico) is True
    assert revoke_session_by_public_id(duena, publico) is False
    assert token_hash not in {s["token_hash"] for s in list_active_sessions(duena)}
    assert len(list_active_sessions(duena)) == 1


# ── Presupuesto LLM por organización (C2.9) ─────────────────────────────────


def test_dos_usuarios_de_la_misma_organizacion_comparten_cubo() -> None:
    guard = BudgetGuard(
        daily_limit_usd=100.0,
        monthly_limit_usd=1000.0,
        daily_limit_usd_per_user=50.0,
        daily_limit_usd_per_org=1.5,
        mode="enforce",
    )
    guard.record(1.0, "usuario-a", "org-7")
    guard.check("usuario-a", "org-7")  # 1.0 < 1.5: pasa

    guard.record(1.0, "usuario-b", "org-7")
    assert guard.spent("daily", "org:org-7") == pytest.approx(2.0)
    with pytest.raises(LLMBudgetExceeded) as exc:
        guard.check("usuario-b", "org-7")
    assert exc.value.scope == "org"

    # Ni otra organización ni quien no tiene ninguna heredan el cubo agotado.
    guard.check("usuario-c", "org-9")
    guard.record(10.0, "usuario-d")
    guard.check("usuario-d")


@pytest.mark.parametrize(
    ("ambito", "palabra"), [("org", "organización"), ("user", "cuenta"), ("global", "global")]
)
def test_el_429_dice_que_cubo_se_agoto(ambito: Any, palabra: str) -> None:
    """«Presupuesto agotado» sin ámbito hace creer que el servicio cayó."""
    assert palabra in str(LLMBudgetExceeded("daily", 2.0, 1.0, scope=ambito))


# ── Errores de cliente ──────────────────────────────────────────────────────


def test_la_huella_agrupa_el_mismo_error_y_separa_mensajes_y_rutas() -> None:
    def huella(mensaje: str, ruta: str = "/radar") -> str:
        return fingerprint(mensaje=mensaje, ruta=ruta, origen="onerror")

    base = huella("Cannot read x of undefined at line 4211")
    assert huella("Cannot read x of undefined at line 9873") == base
    assert huella("Network request failed") != base
    assert huella("Cannot read x of undefined at line 4211", ruta="/detalle") != base


def test_la_fila_de_un_error_no_lleva_identidad() -> None:
    prohibidos = {"ip", "email", "user_id", "user_agent", "query"}
    assert prohibidos.isdisjoint(ClientErrorRow.model_fields)


def test_un_error_que_sigue_pasando_no_caduca_por_su_primera_vez() -> None:
    assert COLUMNA_FECHA["client_errors"] == "ultima_vez"


# ── Preferencias de notificación ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("canal", "frecuencia"),
    # El webhook enseña lo que hace el despachador (`resolver_explicita`): entrega.
    [("in_app", "immediate"), ("email", "daily"), ("webhook", "immediate"), ("telepatia", "off")],
)
def test_la_frecuencia_por_defecto(canal: str, frecuencia: str) -> None:
    assert frecuencia_por_defecto(canal) == frecuencia


def test_ajustes_ofrece_todo_lo_que_llega_y_nada_mas() -> None:
    """Un control sin lector no hace nada; un aviso sin control no se puede callar."""
    # Sus frecuencias son de cada regla o entrada, en Mi Watchlist.
    por_regla = {"watchlist_rule.matched", "watchlist_rule.sin_revision", "watchlist_match"}
    personales = {
        spec.tipo: spec
        for spec in CATALOGO.values()
        if {"in_app", "digest"} & set(spec.canales) and spec.tipo not in por_regla
    }
    assert all(spec.clave_ajustes for spec in personales.values())
    claves = {spec.clave_ajustes: spec for spec in personales.values()}
    ofrecidos = {aviso.tipo: aviso for aviso in AVISOS}
    assert set(ofrecidos) == set(claves) | {EMPRESAS_VIGILADAS, INFORME_SEMANAL}

    for clave, spec in claves.items():
        canales = {canal.canal: canal for canal in ofrecidos[str(clave)].canales}
        assert ("in_app" in canales) == ("in_app" in spec.canales), clave
        assert ("email" in canales) == ("digest" in spec.canales), clave
        assert ("webhook" in canales) == spec.webhook_en_ajustes, clave
        assert all(canal.defecto in canal.frecuencias for canal in canales.values()), clave


def test_el_vocabulario_es_cerrado() -> None:
    assert set(FRECUENCIAS) == {"immediate", "daily", "off"}
    assert set(CANALES) == {"email", "in_app", "webhook"}
    with pytest.raises(ValueError, match="frecuencia"):
        guardar_varias(1, [("pursuit.assigned", "email", "a-veces", None)])
    with pytest.raises(ValueError, match="canal"):
        guardar_varias(1, [("pursuit.assigned", "paloma", "off", None)])


# ── Claves de API ───────────────────────────────────────────────────────────


def test_el_cubo_va_por_clave_y_no_expone_ni_el_token_ni_el_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dos claves tras el mismo NAT no comparten cuota."""
    monkeypatch.setattr(middleware, "_tier_de_clave", lambda _hash: (True, 60))

    def cubo(clave: str) -> Any:
        return middleware._tier_bucket(SimpleNamespace(headers={"x-api-key": clave}))  # type: ignore[arg-type]  # solo lee las cabeceras

    assert cubo("clave-a") == (f"apikey:{hash_api_key('clave-a')[:16]}", 60)
    assert cubo("clave-b") != cubo("clave-a")


@pytest.mark.parametrize("scope", ["admin", "*", SCOPE_METRICAS])
def test_los_scopes_reservados_solo_los_concede_un_admin(scope: str) -> None:
    """La clave la pide el usuario: sin esto es escalada servida."""
    with pytest.raises(HTTPException) as exc:
        _validar_scopes(f"{scope},data:read", {"is_admin": False})
    assert exc.value.status_code == 403
    assert _validar_scopes(scope, {"is_admin": True}) == scope
    assert _validar_scopes("data:read", {"is_admin": False}) == "data:read"


# ── Webhooks: criterio de reintento (C2.4) ──────────────────────────────────


@pytest.mark.parametrize(
    ("intento", "minutos"),
    [(1, 0), (2, 1), (3, 2), (4, 4), (5, 8), (6, 16)],
)
def test_el_backoff_es_exponencial_desde_un_minuto(intento: int, minutos: int) -> None:
    assert espera_para(intento) == timedelta(minutes=minutos)


def test_agotados_los_intentos_no_hay_espera_y_el_techo_son_seis_horas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``None`` y no cero: confundirlas haría un bucle."""
    assert espera_para(MAX_INTENTOS + 1) is None
    # Subir el tope de intentos no puede mandar un reintento a dos días vista.
    monkeypatch.setattr(webhook_retry, "MAX_INTENTOS", 20)
    assert espera_para(20) == timedelta(hours=6)


@pytest.mark.parametrize("intentos", range(1, MAX_INTENTOS))
def test_un_fallo_transitorio_se_reintenta_sin_desactivar(intentos: int) -> None:
    decision = decidir(exito=False, intentos_hechos=intentos)
    assert (decision.estado, decision.desactivar) == ("pending", False)
    assert decision.proximo_intento is not None


@pytest.mark.parametrize(
    ("exito", "intentos", "estado", "desactivar"),
    [(True, 4, "delivered", False), (False, MAX_INTENTOS, "failed", True)],
)
def test_el_exito_o_agotar_los_intentos_cierran_la_entrega(
    exito: bool, intentos: int, estado: str, desactivar: bool
) -> None:
    decision = decidir(exito=exito, intentos_hechos=intentos)
    assert (decision.estado, decision.desactivar) == (estado, desactivar)
    assert decision.proximo_intento is None


def test_la_reentrega_no_reinicia_el_contador_ni_toca_lo_entregado(db) -> None:
    """Si lo reiniciara, el botón reintentaría un endpoint muerto sin fin."""
    webhook_id, _ = WebhookRepository().create(
        name="crm", url="https://hook.example.com/x", event_types=["pursuit.updated"]
    )

    def entrega(estado: str) -> int:
        delivery_id = crear_entrega(
            webhook_id=webhook_id,
            event_type="pursuit.updated",
            payload_json="{}",
            delivery_uid=estado,
            estado=estado,
            status_code=500,
            success=False,
            proximo_intento=None,
            error=None,
        )
        assert delivery_id is not None
        with db.connect() as c:
            c.execute("UPDATE webhook_deliveries SET intentos = 4 WHERE id = %s", (delivery_id,))
        return delivery_id

    def fila(delivery_id: int) -> tuple[Any, ...]:
        sql = "SELECT estado, intentos, proximo_intento FROM webhook_deliveries WHERE id = %s"
        with db.connect_read() as c:
            return tuple(c.execute(sql, (delivery_id,)).fetchone())

    ahora = "2026-09-06T00:00:00+00:00"
    fallida, entregada = entrega("failed"), entrega("delivered")

    assert encolar_reintento(fallida, webhook_id=webhook_id, ahora=ahora) == "encolada"
    assert fila(fallida)[:2] == ("pending", 4)
    assert encolar_reintento(entregada, webhook_id=webhook_id, ahora=ahora) == "no_reenviable"
    assert fila(entregada) == ("delivered", 4, None)


# ── Webhooks: la entrega ────────────────────────────────────────────────────


@pytest.fixture()
def salida(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """``db.webhooks`` sin red ni Postgres: ``codigos`` responde, el resto apunta."""
    doble = SimpleNamespace(codigos=[], enviados=[], creadas=[], estados=[])
    conexion = MagicMock()
    consulta = conexion.return_value.__enter__.return_value.execute.return_value
    consulta.fetchone.return_value = ("https://hook.example.com/x", "s3cret")

    def _enviar(*, url: str, headers: dict[str, str], body: bytes, allowed_hosts: Any) -> Any:
        doble.enviados.append((headers, body))
        return doble.codigos.pop(0), None

    for nombre, sustituto in {
        "connect": conexion,
        "validate_outbound_url": lambda *_a, **_k: None,
        "_allowed_webhook_hosts": frozenset,
        "_resolve_secret": lambda _wid, secreto: secreto,
        "_record_delivery": lambda *_a, **_k: None,
        "marcar_webhook_tras_intento": lambda *_a, **_k: None,
        "crear_entrega": lambda **kw: doble.creadas.append(kw) or 1,
        "marcar_para_reintento": lambda _id, **kw: doble.estados.append(kw) or True,
        "_intentar_entrega": _enviar,
    }.items():
        monkeypatch.setattr(wh, nombre, sustituto)
    return doble


@pytest.mark.parametrize(
    ("codigo", "estado", "reintenta"), [(503, "pending", True), (200, "delivered", False)]
)
def test_el_primer_intento_deja_cola_solo_si_falla(
    salida: SimpleNamespace, codigo: int, estado: str, reintenta: bool
) -> None:
    salida.codigos = [codigo]
    entregado = wh.entregar_firmado(
        webhook_id=7,
        url="https://hook.example.com/x",
        stored_secret="s3cret",  # pragma: allowlist secret
        event_type="watchlist_match",
        body=b'{"event":"watchlist_match","data":{"id":1}}',
        momento_iso="2026-09-06T00:00:00+00:00",
        allowed_hosts=frozenset(),
    )
    (creada,), ((cabeceras, cuerpo),) = salida.creadas, salida.enviados

    assert entregado is not reintenta
    assert creada["estado"] == estado
    assert (creada["proximo_intento"] is not None) is reintenta
    # Reconstruir el cuerpo en el reintento cambiaría la firma: se guarda el enviado.
    assert creada["payload_json"].encode("utf-8") == cuerpo
    assert cabeceras["X-Webhook-Delivery"] == creada["delivery_uid"]


_ENTREGA: dict[str, Any] = {
    "id": 42,
    "webhook_id": 7,
    "event_type": "watchlist_match",
    "payload_json": '{"event":"watchlist_match","data":{},"timestamp":"2026-09-06T00:00:00Z"}',
    "delivery_uid": "abc123",
    "intentos": 1,
}


def test_el_reenvio_repite_cuerpo_firma_e_identificador(salida: SimpleNamespace) -> None:
    """Tres fallos y un éxito dejan la entrega entregada, con el **mismo** mensaje."""
    salida.codigos = [503, 503, 503, 200]

    resultados = [wh.reenviar({**_ENTREGA, "intentos": n}) for n in (1, 2, 3, 4)]  # type: ignore[typeddict-item]  # dict de test con las claves de la fila

    assert resultados == [False, False, False, True]
    assert [e["estado"] for e in salida.estados] == ["pending"] * 3 + ["delivered"]
    assert salida.estados[-1]["proximo_intento"] is None
    mensajes = {
        (cabeceras["X-Webhook-Signature"], cabeceras["X-Webhook-Delivery"], cuerpo)
        for cabeceras, cuerpo in salida.enviados
    }
    assert len(mensajes) == 1, "el receptor no podría verificar ni deduplicar"
    assert mensajes.pop()[1] == "abc123"


def test_el_bloqueo_ssrf_no_entra_en_la_cola(
    salida: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reintentar una IP privada seis veces no la vuelve pública."""
    monkeypatch.setattr(wh, "validate_outbound_url", MagicMock(side_effect=ValueError("privada")))

    assert wh.reenviar(_ENTREGA) is False  # type: ignore[arg-type]  # dict de test con las claves de la fila
    assert salida.enviados == []
    (estado,) = salida.estados
    assert (estado["estado"], estado["proximo_intento"]) == ("failed", None)


def test_el_job_de_reintentos_corre_en_el_pipeline() -> None:
    (job,) = [j for j in build_default_registry() if j.name == "webhook_reintentos"]
    assert job.plane == "pipeline"
    # Un job fuera de `CANONICAL_STEPS` es código que en producción no corre.
    assert "webhook_reintentos" in CANONICAL_STEPS


# ── Estilos inline y CSP (C2.8) ─────────────────────────────────────────────


def test_cuenta_los_estilos_que_llegan_al_dom_y_no_los_que_se_pintan_a_png(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Medido: `style={expr}` viola igual que `style={{…}}`; `next/og` no llega al DOM."""
    web = tmp_path / "web" / "src"
    web.mkdir(parents=True)
    (web / "panel.tsx").write_text(
        "// a diferencia de next/og, esto sí llega al DOM\n"
        "<div style={{ width: 1 }} />\n<div style={estilo} />\n<style>{HOJA}</style>\n",
        encoding="utf-8",
    )
    (web / "opengraph-image.tsx").write_text(
        'import { ImageResponse } from "next/og";\n<div style={{ width: 1 }} />\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(check_inline_styles, "_REPO_ROOT", tmp_path)
    monkeypatch.setattr(check_inline_styles, "_WEB_SRC", web)

    assert check_inline_styles.contar() == {"web/src/panel.tsx": 2}


def test_la_altura_de_panel_en_clase_no_se_separa_de_su_constante() -> None:
    """La constante ``ALTO`` y su clase ``min-h-[Npx]`` son dos sitios: van atados."""
    componentes = _WEB_SRC / "app/(dashboard)/resumen/_components/publicaciones"
    fuente = (componentes / "publicaciones-data.ts").read_text(encoding="utf-8")

    declarada = re.search(r"const ALTO = (\d+)", fuente)
    assert declarada
    assert set(re.findall(r"min-h-\[(\d+)px\]", fuente)) == {declarada.group(1)}


def test_borrar_la_organizacion_exige_sesion_reciente(monkeypatch: pytest.MonkeyPatch) -> None:
    """Se lleva trabajo de otras personas y no tiene deshacer: una sesión de hace
    dos días no basta."""
    from api.app import app

    borrar = MagicMock()
    monkeypatch.setattr(rutas_organizacion, "borrar_organizacion", borrar)
    hace_dos_dias = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    antigua = principal_de_sesion(
        5, scopes=["*"], authenticated_at=hace_dos_dias, mfa_required=False
    )

    with autenticado_como(antigua):
        respuesta = TestClient(app, raise_server_exceptions=False).post(
            "/api/v1/organizations/1/delete", json={"confirmacion": "BORRAR"}
        )

    assert respuesta.status_code == 403, respuesta.text
    borrar.assert_not_called()
