"""API y MCP sin BD ni red: exports, scopes, trabajo fuera del event loop, caché de ask."""

from __future__ import annotations

import asyncio
import inspect
import io
import json
import threading
from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import openpyxl
import pytest
from fastapi import BackgroundTasks, HTTPException, Request, Response
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.utilities.func_metadata import func_metadata
from mcp.types import TextContent

import api.routes._exports_calendario as calendario
import api.routes._exports_tablero as tablero
import api.routes.exports as exports
import services.exports as svc_exports
from api.auth import AuthContext
from api.routes import ask, me, watchlist_feed
from api.routes.auth import oauth
from api.scopes import required_scope_for_request
from db.repositories.api_keys import ApiKeyRepository
from db.repositories.audit import AuditRepository
from mcp_server import envoltura
from mcp_server.auth import proveedor
from mcp_server.tools import dominio

_SESION = {"user_id": 7, "email": "u@example.test", "auth_method": "session"}


def _espia(hilos: list[int], fn: Callable[..., Any]) -> Callable[..., Any]:
    """``fn`` apuntando en ``hilos`` desde qué hilo se la llama."""

    def _llamada(*args: Any, **kwargs: Any) -> Any:
        hilos.append(threading.get_ident())
        return fn(*args, **kwargs)

    return _llamada


# Exports y calendario


def _descargar(**parametros: Any) -> Response:
    """Llama al handler sin HTTP: cada parámetro por defecto es el valor de su ``Query``."""
    firma = inspect.signature(exports.download_export).parameters
    base = {nombre: p.default.default for nombre, p in firma.items() if nombre != "_user"}
    return asyncio.run(exports.download_export(**{**base, **parametros}, _user=_SESION))


def test_el_pdf_de_oportunidades_se_rechaza_en_vez_de_encolar_licitaciones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    encolado = AsyncMock()
    monkeypatch.setattr(exports, "_encolar_export_pdf", encolado)
    monkeypatch.setattr(exports, "jobs_export_umbral_filas", lambda: 100)

    with pytest.raises(HTTPException) as exc:
        _descargar(recurso="pursuits", format="pdf", limit=50000)

    assert exc.value.status_code == 400
    assert "CSV o Excel" in exc.value.detail
    encolado.assert_not_called()


def test_el_export_de_oportunidades_es_de_la_organizacion_pedida(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    render = MagicMock(return_value=(b"id\n1\n", "text/csv; charset=utf-8", 1))
    monkeypatch.setattr(svc_exports, "render_pursuits_export", render)
    monkeypatch.setattr(tablero, "log_event", MagicMock())
    monkeypatch.setattr("api.tenancy.resolve_organization", lambda _u, oid, **_: (oid, "member"))

    assert _descargar(recurso="pursuits", organization_id=42).status_code == 200
    assert render.call_args.args == (7,)
    assert render.call_args.kwargs["organization_id"] == 42


@pytest.mark.parametrize("formato", ["csv", "excel"])
def test_por_lote_incluye_las_columnas_de_lote(
    monkeypatch: pytest.MonkeyPatch, formato: str
) -> None:
    fila = {"id_externo": "EXP-LOTE-1", "titulo": "Contrato multi-lote"}
    lote = {
        "lote_numero": "1",
        "lote_titulo": "Lote Infraestructura",
        "lote_cpv": "72200000",
        "lote_importe": 120000.0,
        "lote_fecha_limite": "2026-06-01",
    }
    monkeypatch.setattr(exports, "log_event", MagicMock())
    with (
        patch("services.licitaciones.fetch_for_pdf", return_value=[fila]),
        patch(
            "db.repositories.licitaciones.licitaciones_por_lote", return_value=[{**fila, **lote}]
        ),
    ):
        cuerpo = bytes(_descargar(format=formato, por_lote=True).body)

    if formato == "csv":
        cabecera, valores = (
            linea.split(";") for linea in cuerpo.decode("utf-8-sig").splitlines()[:2]
        )
    else:
        hoja = openpyxl.load_workbook(io.BytesIO(cuerpo)).active
        assert hoja is not None
        cabecera, valores = ([str(c.value) for c in fila_xlsx] for fila_xlsx in hoja[1:2])
    assert lote.keys() <= set(cabecera)
    assert "Lote Infraestructura" in valores


def test_el_calendario_tiene_techo_y_al_llenarse_no_lee_los_favoritos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pursuits = [
        {
            "pursuit_id": i,
            "licitacion_id": f"EXP-{i}",
            "titulo": f"Titulo {i}",
            "organization_name": "Org",
            "fecha_limite": "2026-08-01",
            "next_action_due": "2026-07-15",
            "next_action": "Revisar",
            "fecha_fin": "2027-08-01",
            "url": "",
        }
        for i in range(10)
    ]
    favoritos = MagicMock(return_value=[])
    monkeypatch.setattr(calendario._repo_watchlist, "calendar_items", favoritos)
    with patch("db.repositories.pursuits.PursuitRepository.calendar_rows", return_value=pursuits):
        assert len(calendario._eventos_calendario(1, 2, max_events=5)) == 5
    favoritos.assert_not_called()


def _clave_con_dueno(*scopes: str) -> AuthContext:
    return AuthContext(
        key_hash="h",
        key_id=1,
        scopes=frozenset(scopes),
        user_id=7,
        owner={"id": 7, "email": "a@example.test"},
    )


def test_el_ics_se_construye_fuera_del_event_loop_y_sin_releer_al_dueno(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    evento = {
        "uid": "u-1",
        "dtstart": "2026-09-01",
        "summary": "Plazo",
        "description": "Detalle",
        "url": "",
    }
    lectura: list[int] = []
    ics: list[int] = []
    ctx = _clave_con_dueno("exports:read", "pursuits:read")
    monkeypatch.setattr(calendario, "validate_api_key_credential", AsyncMock(return_value=ctx))
    monkeypatch.setattr(calendario, "_organizacion_del_calendario", AsyncMock(return_value=1))
    monkeypatch.setattr(
        calendario, "_eventos_calendario", _espia(lectura, lambda _uid, _oid: [evento])
    )
    monkeypatch.setattr(calendario, "_generate_ics", _espia(ics, calendario._generate_ics))

    with patch("db.users.get_user_by_id") as releer_dueno:
        resp = asyncio.run(
            calendario.calendario_ics(
                api_key_raw="k-valid", u=None, t=None, background_tasks=BackgroundTasks()
            )
        )

    releer_dueno.assert_not_called()
    assert resp.status_code == 200
    assert b"BEGIN:VCALENDAR" in bytes(resp.body)
    assert lectura and ics
    assert threading.get_ident() not in lectura + ics


def test_el_feed_reutiliza_el_dueno_ya_resuelto(monkeypatch: pytest.MonkeyPatch) -> None:
    releer_dueno = MagicMock()
    monkeypatch.setattr(watchlist_feed, "get_user_by_id", releer_dueno)
    monkeypatch.setattr(
        watchlist_feed, "resolver_organizacion", AsyncMock(return_value=(10, "owner"))
    )
    monkeypatch.setattr(watchlist_feed, "generate_atom_feed", lambda *_a, **_k: "<feed/>")

    resp = asyncio.run(
        watchlist_feed.watchlist_feed(
            ctx=_clave_con_dueno("watchlist:read"), organization_id=None, limit=10
        )
    )
    assert (resp.status_code, bytes(resp.body)) == (200, b"<feed/>")
    releer_dueno.assert_not_called()


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("POST", "/api/v1/me/data", "account:read"),
        ("GET", "/api/v1/me", "account:read"),
        ("POST", "/api/v1/me", "account:read"),
        ("POST", "/api/v1/me/keys", "api_keys:read"),
        ("DELETE", "/api/v1/me/sessions/abc", "account:write"),
        ("POST", "/api/v1/organizations/5/audit", "audit:read"),
        ("GET", "/api/v1/organizations/go-no-go/weights", "pursuits:read"),
        ("POST", "/api/v1/security/client-error", "admin"),
        ("GET", "/api/v1/webhooks", "admin"),
        ("POST", "/api/v1/ask", "ask:read"),
        ("POST", "/api/v1/investigador/preguntar", "ask:read"),
        ("GET", "/api/v1/licitaciones/EXP-1/competencia-esperada", "pursuits:read"),
        ("POST", "/api/v1/licitaciones/EXP-1/checklist", "licitaciones:write"),
        ("POST", "/api/v1/models/activate", "models:read"),
        ("post", "/api/v1/desconocido", "data:write"),
        ("HEAD", "/", "data:read"),
    ],
)
def test_scope_de_las_rutas_que_no_mira_test_api_scopes(
    method: str, path: str, expected: str
) -> None:
    assert required_scope_for_request(method, path) == expected


# OAuth: el state se verifica fuera del event loop


def test_el_callback_de_oauth_verifica_el_state_en_un_hilo(monkeypatch: pytest.MonkeyPatch) -> None:
    hilos: list[int] = []
    monkeypatch.setattr(oauth, "verify_oauth_state", _espia(hilos, lambda _state: False))
    peticion = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/auth/oauth/google/callback",
            "headers": [],
            "client": ("127.0.0.1", 12345),
        }
    )
    resp = asyncio.run(
        oauth.google_callback(
            code="c", state="bad", response=Response(), request=peticion, pkce_verifier="v"
        )
    )
    assert resp.status_code == 302
    assert hilos and threading.get_ident() not in hilos


def test_el_proveedor_mcp_mira_la_allowlist_una_vez_y_verifica_el_state_en_un_hilo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    permitido = MagicMock(return_value=True)
    usuario = {
        "id": 9,
        "email": "Admin@Empresa.ES",
        "is_admin": 1,
        "deactivated_at": None,
        "oauth_provider": "google",
        "oauth_sub": "sub-1",
    }
    prov = proveedor.ProveedorOutvey(
        almacen=MagicMock(),
        google=MagicMock(),
        usuarios=lambda _email: usuario,
        acceso_permitido=permitido,
        totp_requerido=lambda _uid: False,
    )
    assert prov._resolver_admin("admin@empresa.es", "sub-1") == (9, "", False)
    permitido.assert_called_once()

    hilos: list[int] = []
    monkeypatch.setattr(proveedor, "verify_oauth_state", _espia(hilos, lambda _state: False))
    with pytest.raises(proveedor.AuthorizeError):
        asyncio.run(prov.iniciar_consentimiento("bad-state", "code", None))
    assert hilos and threading.get_ident() not in hilos


# /me/data: un fallo de BD aborta con 503, nunca un ZIP incompleto


@pytest.fixture()
def bd_caida() -> MagicMock:
    conectar = MagicMock()
    conectar.return_value.__enter__.return_value.execute.side_effect = RuntimeError("bd caida")
    return conectar


def test_los_repositorios_del_export_propagan_el_fallo_de_bd(bd_caida: MagicMock) -> None:
    with (
        patch("db.repositories.api_keys.connect_read", bd_caida),
        pytest.raises(RuntimeError, match="bd caida"),
    ):
        ApiKeyRepository().get_all_for_user(7)

    with patch("db.repositories.audit.connect_read", bd_caida):
        assert AuditRepository().export_by_user_key("u:7", 7) == []
        with pytest.raises(RuntimeError, match="bd caida"):
            AuditRepository().export_by_user_key("u:7", 7, strict=True)


@pytest.mark.parametrize("repositorio", ["api_keys", "audit"])
def test_me_data_con_la_bd_caida_es_503(
    monkeypatch: pytest.MonkeyPatch, bd_caida: MagicMock, repositorio: str
) -> None:
    for nombre in (
        "export_watchlist",
        "export_watchlist_items",
        "export_follows",
        "export_watchlist_rules",
        "export_saved_filters",
        "export_user_notifications",
        "export_feedback",
        "export_user_profiles",
    ):
        monkeypatch.setattr(me, nombre, lambda *_a, **_k: [])
    monkeypatch.setattr(me, "export_collaboration_data", lambda _uid: {})
    monkeypatch.setattr(me, "export_account_data", lambda _uid: {})
    if repositorio == "audit":
        monkeypatch.setattr(me._key_repo, "get_all_for_user", lambda _uid: [])
    else:
        monkeypatch.setattr(me, "export_audit_log", lambda *_a, **_k: [])

    with (
        patch(f"db.repositories.{repositorio}.connect_read", bd_caida),
        pytest.raises(HTTPException) as exc,
    ):
        me.export_my_data(_SESION)
    assert exc.value.status_code == 503


# Herramientas del MCP


@pytest.mark.parametrize(
    ("campo", "limites"),
    [
        ("texto", {"maxLength": 500}),
        ("limite", {"default": 20, "minimum": 1, "maximum": 50}),
        ("desplazamiento", {"default": 0, "minimum": 0, "maximum": 10_000}),
    ],
)
def test_la_firma_y_el_modelo_de_buscar_licitaciones_comparten_limites(
    campo: str, limites: dict[str, int]
) -> None:
    tool = envoltura.herramienta(
        "buscar_licitaciones",
        dominio.buscar_licitaciones,
        dominio.SalidaBuscarLicitaciones,
        texto_de_terceros=True,
    )
    for modelo in (func_metadata(tool).arg_model, dominio._EntradaBuscarLicitaciones):
        assert limites.items() <= modelo.model_json_schema()["properties"][campo].items()


def test_la_envoltura_prepara_y_audita_fuera_del_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    acceso = AccessToken(
        token="t", client_id="c", scopes=["tenderflow:leer"], expires_at=None, subject="7"
    )
    preparar: list[int] = []
    auditar: list[int] = []
    monkeypatch.setattr(envoltura, "get_access_token", lambda: acceso)
    monkeypatch.setattr(
        envoltura, "_preparar_respuesta", _espia(preparar, envoltura._preparar_respuesta)
    )
    monkeypatch.setattr(proveedor, "registrar_mcp", _espia(auditar, lambda *_a, **_k: None))
    salida = {"total": 1, "resultados": [{"id": "EXP-1"}], "aviso": "solo keywords"}

    def _tool(texto: str) -> dict[str, Any]:
        return salida

    envuelta = envoltura.herramienta(
        "buscar_licitaciones", _tool, dominio.SalidaBuscarLicitaciones, texto_de_terceros=True
    )
    resultado = asyncio.run(envuelta(texto="SAP"))

    esperado = {envoltura.MARCA_NO_CONFIABLE: True, **salida}
    assert resultado.structured_content == esperado
    (bloque,) = resultado.content
    assert isinstance(bloque, TextContent)
    assert json.loads(bloque.text) == esperado
    assert preparar and len(auditar) == 1
    assert threading.get_ident() not in preparar + auditar


def test_ask_sirve_la_segunda_vez_de_cache_y_atribuye_el_gasto_una_vez() -> None:
    datos: dict[str, object] = {}
    cache = MagicMock()
    cache.aget = AsyncMock(side_effect=datos.get)
    cache.set = lambda key, value, ttl=60.0: datos.update({key: value})

    def _respuesta(**_kwargs: object) -> Iterator[str]:
        yield "Respuesta "
        yield "cacheable."

    async def _preguntar() -> list[str]:
        pregunta = ask.AskRequest(question="¿Cuál es el importe máximo?")
        return [trozo async for trozo in await ask._stream_ask(pregunta, "user:7", "42")]

    with (
        patch("shared.cache.aget_cache", AsyncMock(return_value=cache)),
        patch.object(ask, "_prepare_ask_context", return_value=([], "general", [], False)),
        patch("llm.client.stream_llm_response", side_effect=_respuesta) as llm,
        patch("llm.budget.bind_budget_subject") as sujeto,
        patch("llm.budget.bind_budget_org") as organizacion,
    ):
        primera, segunda = asyncio.run(_preguntar()), asyncio.run(_preguntar())

    llm.assert_called_once()
    sujeto.assert_called_once_with("user:7")
    organizacion.assert_called_once_with("42")
    assert any('"ask_meta"' in e for e in primera)
    assert any("Respuesta " in e for e in primera)
    assert any("Respuesta cacheable." in e for e in segunda)
    assert primera[-1] == segunda[-1] == "data: [DONE]\n\n"
