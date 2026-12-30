"""Tests unitarios (sin BD ni red) para los arreglos y refactorizaciones de API y MCP."""

from __future__ import annotations

import asyncio
import inspect
import io
import json
import threading
from collections.abc import Iterator, Mapping
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import openpyxl
import pytest
from fastapi import BackgroundTasks, HTTPException, Request, Response
from mcp.server.auth.provider import AccessToken
from mcp.types import TextContent

from api.auth import AuthContext
from api.scopes import required_scope_for_request

# ── 1. Exports: pursuits+pdf, organization_id, por_lote y calendario ICS ─────


def _params_download(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "format": "csv",
        "recurso": "licitaciones",
        "pursuit_status": None,
        "responsible_user_id": None,
        "q": None,
        "estado": None,
        "ccaa": None,
        "tecnologia": None,
        "fecha_desde": None,
        "fecha_hasta": None,
        "importe_min": None,
        "importe_max": None,
        "provincia": None,
        "procedimiento": None,
        "solo_abiertas": False,
        "cierre_desde": None,
        "cierre_hasta": None,
        "organo_q": None,
        "limit": 100,
        "organization_id": None,
        "por_lote": False,
    }
    base.update(overrides)
    return base


def test_download_export_pursuits_pdf_alto_limit_no_encola_licitaciones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """recurso=pursuits + format=pdf con limit > umbral rechaza en vez de encolar licitaciones."""
    import api.routes.exports as rutas

    encolado = AsyncMock()
    monkeypatch.setattr(rutas, "_encolar_export_pdf", encolado)
    monkeypatch.setattr(rutas, "jobs_export_umbral_filas", lambda: 100)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            rutas.download_export(
                **_params_download(recurso="pursuits", format="pdf", limit=50000),
                _user={"user_id": 7, "auth_method": "session"},
            )
        )

    assert exc.value.status_code == 400
    assert "CSV o Excel" in exc.value.detail
    encolado.assert_not_called()


def test_download_export_pursuits_propaga_organization_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """organization_id llega hasta render_pursuits_export y no se pierde al default."""
    import api.routes._exports_tablero as tablero
    import api.routes.exports as rutas
    import services.exports as svc

    recibidos: list[dict[str, Any]] = []

    def _render(user_id: int, **kwargs: Any) -> tuple[bytes, str, int]:
        recibidos.append({"user_id": user_id, **kwargs})
        return b"id\n1\n", "text/csv; charset=utf-8", 1

    async def _run_inline(fn: Any, *args: Any, **kwargs: Any) -> Any:
        return fn(*args, **kwargs)

    monkeypatch.setattr(svc, "render_pursuits_export", _render)
    monkeypatch.setattr(tablero, "run_db", _run_inline)
    monkeypatch.setattr(tablero, "log_event", lambda **_: None)

    resp = asyncio.run(
        rutas.download_export(
            **_params_download(recurso="pursuits", format="csv", organization_id=42),
            _user={"user_id": 7, "auth_method": "session"},
        )
    )

    assert resp.status_code == 200
    assert recibidos[0]["user_id"] == 7
    assert recibidos[0]["organization_id"] == 42


@pytest.mark.parametrize("formato", ["csv", "excel"])
def test_download_export_por_lote_incluye_columnas_de_lote(
    monkeypatch: pytest.MonkeyPatch,
    formato: str,
) -> None:
    """por_lote=True conserva los campos lote_* en el CSV y el Excel descargados."""
    import api.routes.exports as rutas

    fila_base = {"id_externo": "EXP-LOTE-1", "titulo": "Contrato multi-lote"}
    filas_lote = [
        {
            "id_externo": "EXP-LOTE-1",
            "titulo": "Contrato multi-lote",
            "organo_contratacion": "Ministerio X",
            "importe": 300000.0,
            "cpv": "72000000",
            "estado": "PUB",
            "ccaa": "Madrid",
            "fecha_publicacion": "2026-05-01",
            "fecha_limite": "2026-06-01",
            "url": "https://placsp.example/EXP-LOTE-1",
            "lote_numero": "1",
            "lote_titulo": "Lote Infraestructura",
            "lote_cpv": "72200000",
            "lote_importe": 120000.0,
            "lote_fecha_limite": "2026-06-01",
        }
    ]

    async def _run_inline(fn: Any, *args: Any, **kwargs: Any) -> Any:
        return fn(*args, **kwargs)

    monkeypatch.setattr(rutas, "run_db", _run_inline)
    monkeypatch.setattr(rutas, "log_event", lambda **_: None)

    with (
        patch("services.licitaciones.fetch_for_pdf", return_value=[fila_base]),
        patch("db.repositories.licitaciones.licitaciones_por_lote", return_value=filas_lote),
    ):
        resp = asyncio.run(
            rutas.download_export(
                **_params_download(format=formato, por_lote=True),
                _user={"user_id": 7, "auth_method": "session"},
            )
        )

    esperadas = {
        "lote_numero",
        "lote_titulo",
        "lote_cpv",
        "lote_importe",
        "lote_fecha_limite",
    }
    if formato == "csv":
        texto = bytes(resp.body).decode("utf-8-sig")
        cabecera = set(texto.splitlines()[0].split(";"))
        assert esperadas <= cabecera
        assert "Lote Infraestructura" in texto
    else:
        wb = openpyxl.load_workbook(io.BytesIO(bytes(resp.body)))
        ws = wb.active
        assert ws is not None
        cabecera_xlsx = {str(c.value) for c in ws[1]}
        assert esperadas <= cabecera_xlsx
        valores_fila = [c.value for c in ws[2]]
        assert "Lote Infraestructura" in valores_fila


def test_eventos_calendario_aplica_techo_explicito(monkeypatch: pytest.MonkeyPatch) -> None:
    """_eventos_calendario acota la cantidad de eventos devueltos."""
    import api.routes._exports_calendario as rutas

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
    favoritos_llamado = False

    def _favs(*_a: object, **_k: object) -> list[dict[str, Any]]:
        nonlocal favoritos_llamado
        favoritos_llamado = True
        return []

    monkeypatch.setattr(rutas._repo_watchlist, "calendar_items", _favs)
    with patch("db.repositories.pursuits.PursuitRepository.calendar_rows", return_value=pursuits):
        eventos = rutas._eventos_calendario(1, 2, max_events=5)

    assert len(eventos) == 5
    assert favoritos_llamado is False


def test_calendario_ics_construye_ics_fuera_del_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """calendario_ics despacha tanto la lectura como _generate_ics fuera del event loop."""
    import api.routes._exports_calendario as rutas

    hilo_loop = threading.get_ident()
    hilos_vistos: dict[str, int] = {}

    def _eventos(_uid: int, _oid: int) -> list[dict[str, Any]]:
        hilos_vistos["eventos"] = threading.get_ident()
        return [
            {
                "uid": "u-1",
                "dtstart": "2026-09-01",
                "summary": "Plazo",
                "description": "Detalle",
                "url": "",
            }
        ]

    generar_orig = rutas._generate_ics

    def _generar(items: list[dict[str, Any]], cal_name: str = "Tenderflow") -> str:
        hilos_vistos["ics"] = threading.get_ident()
        return generar_orig(items, cal_name=cal_name)

    async def _org(_uid: int) -> int:
        return 1

    async def _validar(*_a: object, **_k: object) -> AuthContext:
        return AuthContext(
            key_hash="h",
            key_id=1,
            scopes=frozenset({"exports:read", "pursuits:read"}),
            user_id=7,
            owner={"id": 7, "email": "a@example.test"},
        )

    def _no_debe_llamarse(_uid: int) -> Any:
        raise AssertionError("get_user_by_id no debe llamarse cuando ctx.owner ya viene resuelto")

    monkeypatch.setattr(rutas, "validate_api_key_credential", _validar)
    monkeypatch.setattr(rutas, "_organizacion_del_calendario", _org)
    monkeypatch.setattr(rutas, "_eventos_calendario", _eventos)
    monkeypatch.setattr(rutas, "_generate_ics", _generar)

    with patch("db.users.get_user_by_id", side_effect=_no_debe_llamarse):
        resp = asyncio.run(
            rutas.calendario_ics(
                api_key_raw="k-valid", u=None, t=None, background_tasks=BackgroundTasks()
            )
        )

    assert resp.status_code == 200
    assert b"BEGIN:VCALENDAR" in bytes(resp.body)
    assert hilos_vistos["eventos"] != hilo_loop
    assert hilos_vistos["ics"] != hilo_loop


# ── 2. Scopes: equivalencia de reglas declarativas ───────────────────────────


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        # Cuenta y credenciales
        ("GET", "/api/v1/me/data", "account:read"),
        ("POST", "/api/v1/me/data", "account:read"),
        ("GET", "/api/v1/me", "account:read"),
        ("POST", "/api/v1/me", "account:read"),
        ("DELETE", "/api/v1/me", "account:delete"),
        ("DELETE", "/api/v1/me/", "account:delete"),
        ("POST", "/api/v1/auth/logout-all", "account:write"),
        ("POST", "/api/v1/me/keys/rotate", "api_keys:rotate"),
        ("GET", "/api/v1/me/keys", "api_keys:read"),
        ("POST", "/api/v1/me/keys", "api_keys:read"),
        ("GET", "/api/v1/me/profile", "profile:read"),
        ("PUT", "/api/v1/me/profile", "profile:write"),
        ("GET", "/api/v1/me/notification-preferences", "notifications:read"),
        ("PATCH", "/api/v1/me/notification-preferences", "notifications:write"),
        ("GET", "/api/v1/me/sessions", "account:read"),
        ("DELETE", "/api/v1/me/sessions/abc", "account:write"),
        # Organizaciones y tablero
        ("GET", "/api/v1/organizations/5/audit", "audit:read"),
        ("POST", "/api/v1/organizations/5/audit", "audit:read"),
        ("GET", "/api/v1/organizations/go-no-go/weights", "pursuits:read"),
        ("PUT", "/api/v1/organizations/go-no-go/weights", "pursuits:write"),
        ("GET", "/api/v1/organizations/5/members", "pursuits:read"),
        ("POST", "/api/v1/organizations/5/members", "organizations:manage"),
        ("GET", "/api/v1/pursuits/1", "pursuits:read"),
        ("PATCH", "/api/v1/pursuits/1", "pursuits:write"),
        ("GET", "/api/v1/cuentas/1", "pursuits:read"),
        ("POST", "/api/v1/cuentas", "pursuits:write"),
        ("GET", "/api/v1/etiquetas", "pursuits:read"),
        ("DELETE", "/api/v1/etiquetas/1", "pursuits:write"),
        # Operación y administración
        ("GET", "/api/v1/feature-flags", "feature_flags:read"),
        ("PUT", "/api/v1/feature-flags/x", "admin"),
        ("GET", "/api/v1/admin/users", "admin"),
        ("POST", "/api/v1/security/client-error", "admin"),
        ("GET", "/api/v1/webhooks", "admin"),
        ("POST", "/api/v1/empresas/reviews/1/resolve", "admin"),
        ("GET", "/api/v1/empresas/1", "empresas:read"),
        # Consultas, exports, analítica y licitaciones
        ("POST", "/api/v1/ask", "ask:read"),
        ("POST", "/api/v1/investigador/preguntar", "ask:read"),
        ("GET", "/api/v1/exports/download", "exports:read"),
        ("GET", "/api/v1/analytics/overview", "analytics:read"),
        ("GET", "/api/v1/licitaciones/EXP-1/checklist", "pursuits:read"),
        ("GET", "/api/v1/licitaciones/EXP-1/competencia-esperada", "pursuits:read"),
        ("POST", "/api/v1/licitaciones/EXP-1/checklist", "licitaciones:write"),
        ("POST", "/api/v1/licitaciones/search", "licitaciones:read"),
        ("POST", "/api/v1/licitaciones/bulk-get", "licitaciones:read"),
        ("POST", "/api/v1/licitaciones/PA-S 2026/001/resumen", "licitaciones:read"),
        ("POST", "/api/v1/licitaciones/EXP-1/ficha-pliego/extract-async", "licitaciones:write"),
        ("GET", "/api/v1/search/global", "pursuits:read"),
        # Recursos de usuario y fallback
        ("GET", "/api/v1/watchlist/items", "watchlist:read"),
        ("POST", "/api/v1/watchlist/items", "watchlist:write"),
        ("GET", "/api/v1/follows", "watchlist:read"),
        ("DELETE", "/api/v1/follows/1", "watchlist:write"),
        ("GET", "/api/v1/notifications", "notifications:read"),
        ("POST", "/api/v1/notifications/read", "notifications:write"),
        ("GET", "/api/v1/saved-filters", "saved_filters:read"),
        ("POST", "/api/v1/saved-filters", "saved_filters:write"),
        ("GET", "/api/v1/competitive/bajas", "competitive:read"),
        ("POST", "/api/v1/competitive/bajas", "competitive:write"),
        ("GET", "/api/v1/feedback", "feedback:read"),
        ("POST", "/api/v1/feedback", "feedback:write"),
        ("GET", "/api/v1/models", "models:read"),
        ("POST", "/api/v1/models/activate", "models:read"),
        ("get", "/api/v1/publico/resumen", "data:read"),
        ("post", "/api/v1/desconocido", "data:write"),
        ("HEAD", "/", "data:read"),
    ],
)
def test_required_scope_for_request_reglas_clave(method: str, path: str, expected: str) -> None:
    assert required_scope_for_request(method, path) == expected


# ── 3. OAuth async state verification y dedupe de allowlist en MCP ──────────


def test_oauth_callback_despacha_verify_oauth_state_fuera_del_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from api.routes.auth import oauth

    hilo_loop = threading.get_ident()
    hilos_verify: list[int] = []

    def _verify(_state: str) -> bool:
        hilos_verify.append(threading.get_ident())
        return False

    monkeypatch.setattr(oauth, "verify_oauth_state", _verify)
    req = Request(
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
            code="c", state="bad", response=Response(), request=req, pkce_verifier="v"
        )
    )

    assert resp.status_code == 302
    assert hilos_verify and hilos_verify[0] != hilo_loop


def test_mcp_proveedor_reutiliza_allowlist_y_verifica_state_en_hilo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mcp_server.auth import proveedor as mod

    allowlist_calls: list[str] = []

    def _permitido(email: str) -> bool:
        allowlist_calls.append(email)
        return True

    prov = mod.ProveedorTenderFlow(
        almacen=MagicMock(),
        google=MagicMock(),
        usuarios=lambda _e: {
            "id": 9,
            "email": "Admin@Empresa.ES",
            "is_admin": 1,
            "deactivated_at": None,
            "oauth_provider": "google",
            "oauth_sub": "sub-1",
        },
        acceso_permitido=_permitido,
        totp_requerido=lambda _uid: False,
    )

    user_id, motivo, requiere_totp = prov._resolver_admin("admin@empresa.es", "sub-1")
    assert (user_id, motivo, requiere_totp) == (9, "", False)
    assert len(allowlist_calls) == 1

    # completar_login despacha verify_oauth_state fuera del event loop
    hilo_loop = threading.get_ident()
    hilos_verify: list[int] = []

    def _verify(_state: str) -> bool:
        hilos_verify.append(threading.get_ident())
        return False

    monkeypatch.setattr(mod, "verify_oauth_state", _verify)
    with pytest.raises(mod.AuthorizeError):
        asyncio.run(prov.iniciar_consentimiento("bad-state", "code", None))
    assert hilos_verify and hilos_verify[0] != hilo_loop


# ── 4. watchlist_feed reutiliza owner y /me/data + get_all_for_user ─────────


def test_watchlist_feed_reutiliza_owner_ya_resuelto(monkeypatch: pytest.MonkeyPatch) -> None:
    from api.routes import watchlist_feed as mod

    def _no_llamar(_uid: int) -> Any:
        raise AssertionError("get_user_by_id no debe ejecutarse si ctx.owner ya vino resuelto")

    async def _org(_uid: int, _oid: int | None) -> tuple[int, str]:
        return 10, "owner"

    async def _run_inline(fn: Any, *args: Any, **kwargs: Any) -> Any:
        return fn(*args, **kwargs)

    monkeypatch.setattr(mod, "get_user_by_id", _no_llamar)
    monkeypatch.setattr(mod, "resolver_organizacion", _org)
    monkeypatch.setattr(mod, "run_db", _run_inline)
    monkeypatch.setattr(mod, "generate_atom_feed", lambda *_a, **_k: "<feed/>")

    ctx = AuthContext(
        key_hash="h",
        key_id=1,
        scopes=frozenset({"watchlist:read"}),
        user_id=7,
        owner={"id": 7, "email": "u@example.test"},
    )
    resp = asyncio.run(mod.watchlist_feed(ctx=ctx, organization_id=None, limit=10))
    assert resp.status_code == 200
    assert bytes(resp.body) == b"<feed/>"


def test_get_all_for_user_propaga_error_bd_y_me_data_no_entrega_zip_incompleto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from api.routes import me
    from db.repositories.api_keys import ApiKeyRepository

    with patch("db.repositories.api_keys.connect_read") as mock_conn:
        mock_conn.return_value.__enter__ = MagicMock(side_effect=RuntimeError("pg caido"))
        mock_conn.return_value.__exit__ = MagicMock(return_value=False)
        with pytest.raises(RuntimeError, match="pg caido"):
            ApiKeyRepository().get_all_for_user(7)

    monkeypatch.setattr(
        me._key_repo,
        "get_all_for_user",
        MagicMock(side_effect=RuntimeError("pg caido")),
    )
    with pytest.raises(HTTPException) as exc:
        me.export_my_data({"user_id": 7, "email": "u@example.test", "auth_method": "session"})
    assert exc.value.status_code == 503


def test_audit_export_strict_propaga_error_bd_y_me_data_devuelve_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Un fallo de BD en AuditRepository aborta /me/data con 503 (nunca 200 incompleto)."""
    from api.routes import me
    from db.repositories.audit import AuditRepository

    class _ConnFalla:
        def execute(self, *_a: object, **_k: object) -> Any:
            raise RuntimeError("audit_log caido")

    with patch("db.repositories.audit.connect_read") as mock_conn:
        mock_conn.return_value.__enter__ = MagicMock(return_value=_ConnFalla())
        mock_conn.return_value.__exit__ = MagicMock(return_value=False)
        # Retrocompatible con strict=False
        assert AuditRepository().export_by_user_key("u:7", 7) == []
        # Con strict=True propaga la excepción de BD
        with pytest.raises(RuntimeError, match="audit_log caido"):
            AuditRepository().export_by_user_key("u:7", 7, strict=True)

    for nombre in (
        "export_watchlist",
        "export_watchlist_items",
        "export_follows",
        "export_watchlist_rules",
        "export_saved_filters",
        "export_user_notifications",
        "export_feedback",
    ):
        monkeypatch.setattr(me, nombre, lambda *a, **k: [])
    monkeypatch.setattr(me, "export_user_profiles", lambda *a, **k: [])
    monkeypatch.setattr(me, "export_collaboration_data", lambda uid: {})
    monkeypatch.setattr(me, "export_account_data", lambda uid: {})
    monkeypatch.setattr(me._key_repo, "get_all_for_user", lambda uid: [])

    with patch("db.repositories.audit.connect_read") as mock_conn:
        mock_conn.return_value.__enter__ = MagicMock(return_value=_ConnFalla())
        mock_conn.return_value.__exit__ = MagicMock(return_value=False)
        with pytest.raises(HTTPException) as exc:
            me.export_my_data({"user_id": 7, "email": "u@example.test", "auth_method": "session"})
    assert exc.value.status_code == 503


# ── 5. MCP envoltura (offload a hilo) y dominio (límites compartidos) ───────


def test_dominio_limites_compartidos_entre_firma_y_modelo() -> None:
    from mcp.server.mcpserver.utilities.func_metadata import func_metadata

    from mcp_server import envoltura
    from mcp_server.tools import dominio

    tool = envoltura.herramienta(
        "buscar_licitaciones",
        dominio.buscar_licitaciones,
        dominio.SalidaBuscarLicitaciones,
        texto_de_terceros=True,
    )
    props = func_metadata(tool).arg_model.model_json_schema()["properties"]
    modelo_schema = dominio._EntradaBuscarLicitaciones.model_json_schema()["properties"]

    assert props["texto"]["maxLength"] == dominio._MAX_TEXTO_BUSQUEDA
    assert modelo_schema["texto"]["maxLength"] == dominio._MAX_TEXTO_BUSQUEDA

    assert props["limite"]["default"] == dominio._LIMITE_BUSQUEDA_DEFECTO
    assert props["limite"]["minimum"] == dominio._LIMITE_BUSQUEDA_MIN
    assert props["limite"]["maximum"] == dominio._LIMITE_BUSQUEDA_MAX
    assert modelo_schema["limite"]["maximum"] == dominio._LIMITE_BUSQUEDA_MAX

    assert props["desplazamiento"]["maximum"] == dominio._MAX_DESPLAZAMIENTO
    assert modelo_schema["desplazamiento"]["maximum"] == dominio._MAX_DESPLAZAMIENTO

    firma = inspect.signature(dominio.buscar_licitaciones, eval_str=True)
    assert firma.parameters["limite"].default == dominio._LIMITE_BUSQUEDA_DEFECTO
    assert firma.parameters["desplazamiento"].default == dominio._DESPLAZAMIENTO_DEFECTO


def test_envoltura_valida_serializa_y_audita_fuera_del_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mcp_server import envoltura
    from mcp_server.auth import proveedor
    from mcp_server.tools.dominio import SalidaBuscarLicitaciones

    hilo_loop = threading.get_ident()
    hilos: dict[str, int] = {}
    auditadas: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    acceso = AccessToken(
        token="t", client_id="c", scopes=["tenderflow:leer"], expires_at=None, subject="7"
    )
    monkeypatch.setattr(envoltura, "get_access_token", lambda: acceso)

    preparar_orig = envoltura._preparar_respuesta

    def _preparar_spy(
        resultado: Mapping[str, Any], validador: Any, *, texto_de_terceros: bool
    ) -> Any:
        hilos["preparar"] = threading.get_ident()
        return preparar_orig(resultado, validador, texto_de_terceros=texto_de_terceros)

    def _registrar_spy(*args: Any, **kwargs: Any) -> None:
        hilos["auditoria"] = threading.get_ident()
        auditadas.append((args, kwargs))

    monkeypatch.setattr(envoltura, "_preparar_respuesta", _preparar_spy)
    monkeypatch.setattr(proveedor, "registrar_mcp", _registrar_spy)

    def _tool_sync(texto: str) -> dict[str, Any]:
        return {"total": 1, "resultados": [{"id": "EXP-1"}], "aviso": "solo keywords"}

    envuelta = envoltura.herramienta(
        "buscar_licitaciones",
        _tool_sync,
        SalidaBuscarLicitaciones,
        texto_de_terceros=True,
    )

    resultado = asyncio.run(envuelta(texto="SAP"))

    esperado = {
        envoltura.MARCA_NO_CONFIABLE: True,
        "total": 1,
        "resultados": [{"id": "EXP-1"}],
        "aviso": "solo keywords",
    }
    assert resultado.structured_content == esperado
    (bloque,) = resultado.content
    assert isinstance(bloque, TextContent)
    assert json.loads(bloque.text) == esperado
    assert hilos["preparar"] != hilo_loop
    assert hilos["auditoria"] != hilo_loop
    assert len(auditadas) == 1


# ── 6. Ask: fases extraídas preservan flujo SSE, caché y presupuesto ─────────


def test_stream_ask_preserva_cache_y_atribucion_presupuesto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from api.routes import ask

    class _CacheMemoria:
        def __init__(self) -> None:
            self._datos: dict[str, object] = {}

        async def aget(self, key: str) -> object:
            return self._datos.get(key)

        def set(self, key: str, value: object, ttl: float = 60.0) -> None:
            self._datos[key] = value

    cache_falsa = _CacheMemoria()

    async def _aget_cache(_namespace: str = "default") -> _CacheMemoria:
        return cache_falsa

    sujetos: list[str | None] = []
    orgs: list[str | None] = []
    llamadas_llm = 0

    def _fake_stream(**_kwargs: object) -> Iterator[str]:
        nonlocal llamadas_llm
        llamadas_llm += 1
        yield "Respuesta "
        yield "cacheable."

    async def _correr() -> tuple[list[str], list[str]]:
        req = ask.AskRequest(question="¿Cuál es el importe máximo?")
        gen1 = await ask._stream_ask(req, "user:7", "42")
        ev1 = [chunk async for chunk in gen1]
        gen2 = await ask._stream_ask(req, "user:7", "42")
        ev2 = [chunk async for chunk in gen2]
        return ev1, ev2

    with (
        patch("shared.cache.aget_cache", side_effect=_aget_cache),
        patch.object(ask, "_prepare_ask_context", return_value=([], "general", [], False)),
        patch("llm.client.stream_llm_response", side_effect=_fake_stream),
        patch("llm.budget.bind_budget_subject", side_effect=sujetos.append),
        patch("llm.budget.bind_budget_org", side_effect=orgs.append),
    ):
        ev1, ev2 = asyncio.run(_correr())

    assert llamadas_llm == 1  # segunda llamada servida desde caché
    assert sujetos == ["user:7"]
    assert orgs == ["42"]
    assert any('"ask_meta"' in e for e in ev1)
    assert any("Respuesta " in e for e in ev1)
    assert any("Respuesta cacheable." in e for e in ev2)
    assert ev1[-1] == "data: [DONE]\n\n"
    assert ev2[-1] == "data: [DONE]\n\n"
