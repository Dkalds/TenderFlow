"""Política central de autorización de las API keys (``api/scopes.py``)."""

from __future__ import annotations

import pytest

from api.scopes import (
    abierta_a_clave_de_organizacion,
    has_scope,
    organizacion_para_citas,
    required_scope_for_request,
    scopes_del_principal,
    solo_con_sesion,
)


@pytest.mark.parametrize(
    ("method", "path", "scope"),
    [
        ("GET", "/api/v1/me/data", "account:read"),
        ("GET", "/api/v1/me/sessions", "account:read"),
        ("POST", "/api/v1/auth/logout-all", "account:write"),
        ("DELETE", "/api/v1/me", "account:delete"),
        ("POST", "/api/v1/me/keys/rotate", "api_keys:rotate"),
        ("POST", "/api/v1/webhooks", "admin"),
        ("POST", "/api/v1/empresas/reviews/42/resolve", "admin"),
        # Cruzan el anuncio con datos de la organización: son del tablero.
        ("GET", "/api/v1/licitaciones/EXP-1/checklist", "pursuits:read"),
        ("GET", "/api/v1/licitaciones/EXP-1/historial-propio", "pursuits:read"),
        ("GET", "/api/v1/licitaciones/EXP-1/dossier.pdf", "pursuits:read"),
        # Los admitidos son públicos: sin `pursuits:read` responde sin decir cuál eres.
        ("GET", "/api/v1/licitaciones/EXP-1/marco", "licitaciones:read"),
        ("GET", "/api/v1/competitive/empresas/B12345674/contra-mi", "pursuits:read"),
        ("GET", "/api/v1/competitive/empresas/B12345674", "competitive:read"),
        ("GET", "/api/v1/search/global", "pursuits:read"),
        ("GET", "/api/v1/licitaciones", "licitaciones:read"),
        ("GET", "/api/v1/licitaciones/ABC-1/ficha-pliego", "licitaciones:read"),
        # POST de lectura: el criterio no cabe en la query string, no mutan nada.
        ("POST", "/api/v1/licitaciones/search", "licitaciones:read"),
        ("POST", "/api/v1/licitaciones/bulk-get", "licitaciones:read"),
        # `/resumen` cuesta dinero pero solo lee; el id de PLACSP puede llevar barras.
        ("POST", "/api/v1/licitaciones/EXP-1/resumen", "licitaciones:read"),
        ("POST", "/api/v1/licitaciones/PA-S 2026/000058/resumen", "licitaciones:read"),
        # `extract-async` sobrescribe la ficha vigente, y nada hereda la excepción por prefijo.
        ("POST", "/api/v1/licitaciones/EXP-1/ficha-pliego/extract-async", "licitaciones:write"),
        ("POST", "/api/v1/licitaciones/EXP-1/resumen/extract", "licitaciones:write"),
        ("POST", "/api/v1/licitaciones/search/reindex", "licitaciones:write"),
        # Los pesos del go/no-go son del tablero, no de administrar el equipo.
        ("PUT", "/api/v1/organizations/go-no-go/weights", "pursuits:write"),
        # El audit enumera quién hizo qué; solo casa el path exacto.
        ("GET", "/api/v1/organizations/5/audit", "audit:read"),
        ("GET", "/api/v1/organizations/5/audit/", "audit:read"),
        ("GET", "/api/v1/organizations/5/audit/x", "pursuits:read"),
        # Con la barra final, borrar la cuenta no baja a un scope de cuenta genérico.
        ("DELETE", "/api/v1/me/", "account:delete"),
        ("GET", "/api/v1/me/", "account:read"),
        ("get", "/api/v1/watchlist/", "watchlist:read"),
        # Superficies de un solo scope: ninguna cae en el `data:read` de toda clave nueva.
        ("GET", "/api/v1/me/keys", "api_keys:read"),
        ("GET", "/api/v1/admin/jobs", "admin"),
        ("GET", "/api/v1/security/events", "admin"),
        ("GET", "/api/v1/webhooks/7", "admin"),
        ("GET", "/api/v1/empresas/reviews", "admin"),
        ("GET", "/api/v1/ask", "ask:read"),
        ("POST", "/api/v1/investigador/preguntar", "ask:read"),
        ("GET", "/api/v1/exports/csv", "exports:read"),
        ("GET", "/api/v1/analytics/overview", "analytics:read"),
        ("GET", "/api/v1/empresas/B12345678", "empresas:read"),
        ("GET", "/api/v1/models", "models:read"),
        # Administrar el equipo exige `organizations:manage`: el robo de la clave
        # del CRM (`pursuits:write`) no debe poder añadir miembros ni traspasar.
        ("POST", "/api/v1/organizations/5/members", "organizations:manage"),
        ("PUT", "/api/v1/organizations/5/members/9", "organizations:manage"),
        ("POST", "/api/v1/organizations/5/transfer-ownership", "organizations:manage"),
        ("POST", "/api/v1/organizations/5/leave", "organizations:manage"),
        ("POST", "/api/v1/organizations/5/invitations/3/resend", "organizations:manage"),
        ("DELETE", "/api/v1/organizations/5/invitations/3", "organizations:manage"),
        ("POST", "/api/v1/organizations/invitations/accept", "organizations:manage"),
        ("PUT", "/api/v1/organizations/5/settings", "organizations:manage"),
        # Hasta listar las claves: dice qué integraciones tiene el equipo y qué abre cada una.
        ("GET", "/api/v1/organizations/5/api-keys", "organizations:manage"),
        ("GET", "/api/v1/organizations/5/api-keys/9", "organizations:manage"),
    ],
)
def test_scope_que_pide_cada_ruta(method: str, path: str, scope: str) -> None:
    assert required_scope_for_request(method, path) == scope


@pytest.mark.parametrize(
    ("ruta", "lectura", "escritura"),
    [
        ("/api/v1/me/profile", "profile:read", "profile:write"),
        ("/api/v1/me/notification-preferences", "notifications:read", "notifications:write"),
        ("/api/v1/me/consultas-recientes", "account:read", "account:write"),
        ("/api/v1/pursuits/3", "pursuits:read", "pursuits:write"),
        ("/api/v1/cuentas", "pursuits:read", "pursuits:write"),
        ("/api/v1/cuentas/12", "pursuits:read", "pursuits:write"),
        ("/api/v1/etiquetas", "pursuits:read", "pursuits:write"),
        ("/api/v1/etiquetas/12", "pursuits:read", "pursuits:write"),
        ("/api/v1/organos/12", "pursuits:read", "pursuits:write"),
        ("/api/v1/organizations/go-no-go/weights", "pursuits:read", "pursuits:write"),
        ("/api/v1/organizations", "pursuits:read", "organizations:manage"),
        ("/api/v1/organizations/5/members", "pursuits:read", "organizations:manage"),
        ("/api/v1/organizations/5/nifs", "pursuits:read", "organizations:manage"),
        ("/api/v1/feature-flags", "feature_flags:read", "admin"),
        ("/api/v1/licitaciones/EXP-1", "licitaciones:read", "licitaciones:write"),
        ("/api/v1/watchlist/items", "watchlist:read", "watchlist:write"),
        ("/api/v1/follows/9", "watchlist:read", "watchlist:write"),
        ("/api/v1/notifications/4", "notifications:read", "notifications:write"),
        ("/api/v1/saved-filters/2", "saved_filters:read", "saved_filters:write"),
        ("/api/v1/competitive/batallas", "competitive:read", "competitive:write"),
        ("/api/v1/feedback", "feedback:read", "feedback:write"),
        ("/api/v1/ruta-sin-familia", "data:read", "data:write"),
    ],
)
def test_cada_familia_separa_su_scope_de_lectura_del_de_escritura(
    ruta: str, lectura: str, escritura: str
) -> None:
    """HEAD y OPTIONS leen como GET; cualquier otro verbo pide el scope de escribir."""
    for method in ("GET", "HEAD", "OPTIONS"):
        assert required_scope_for_request(method, ruta) == lectura, method
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert required_scope_for_request(method, ruta) == escritura, method


@pytest.mark.parametrize(
    ("method", "path", "exige"),
    [
        # Coste, documentos con NIF, currículos y el calendario que abre sin credencial.
        ("GET", "/api/v1/pursuits/5/costes", True),
        ("GET", "/api/v1/pursuits/5/kit/documentos", True),
        ("GET", "/api/v1/pursuits/5/kit/control", True),
        ("POST", "/api/v1/pursuits/5/adjuntos/desde-biblioteca", True),
        ("GET", "/api/v1/organizations/5/documentos/3", True),
        ("GET", "/api/v1/exports/calendario/enlace", True),
        ("GET", "/api/v1/pursuits/5", False),
        # El enlace de comité: crearlo pide sesión; listarlo y cerrarlo, no.
        ("POST", "/api/v1/pursuits/5/enlaces-compartidos", True),
        ("post", "/api/v1/pursuits/5/enlaces-compartidos/", True),
        ("GET", "/api/v1/pursuits/5/enlaces-compartidos", False),
        ("DELETE", "/api/v1/pursuits/5/enlaces-compartidos/3", False),
    ],
)
def test_lo_que_ninguna_clave_abre(method: str, path: str, exige: bool) -> None:
    assert solo_con_sesion(method, path) is exige
    # La clave de organización tampoco, aunque su scope lo cubriera.
    assert abierta_a_clave_de_organizacion(method, path) is not exige


def test_ninguna_ruta_corporativa_cae_en_los_scopes_por_defecto() -> None:
    """Lo que devuelve datos de la organización no puede resolverse a ``data:*``."""
    from api.app import app
    from api.rutas import rutas_planas

    corporativas = (
        "/api/v1/pursuits",
        "/api/v1/organizations",
        "/api/v1/cuentas",
        "/api/v1/etiquetas",
        "/api/v1/organos",
    )
    scopes = {
        (method, ruta.plantilla): required_scope_for_request(method, ruta.plantilla)
        for ruta in rutas_planas(app.routes)
        if ruta.plantilla.startswith(corporativas)
        for method in ruta.metodos
    }
    assert len(scopes) > 20, "el barrido no vio las rutas esperadas"
    assert {r: s for r, s in scopes.items() if s.startswith("data:")} == {}


@pytest.mark.parametrize(
    ("clave", "requerido", "concede"),
    [
        (["audit:read"], "audit:read", True),
        (["organizations:manage"], "organizations:manage", True),
        # Alias de las claves anteriores a la taxonomía actual: solo lectura.
        (["licitaciones:read"], "data:read", True),
        (["read:licitaciones"], "data:read", True),
        (["data:read"], "licitaciones:read", True),
        (["read:licitaciones"], "licitaciones:read", True),
        (["read:watchlist"], "watchlist:read", True),
        (["data:read"], "data:write", False),
        (["data:read"], "licitaciones:write", False),
        (["licitaciones:read"], "licitaciones:write", False),
        (["read:licitaciones"], "licitaciones:write", False),
        (["watchlist:read"], "watchlist:write", False),
        # `data:read` es el scope por defecto: no alcanza el tablero ni la auditoría.
        (["data:read"], "pursuits:read", False),
        (["data:read"], "audit:read", False),
        (["pursuits:read"], "audit:read", False),
        (["pursuits:write"], "organizations:manage", False),
        (["pursuits:read", "data:write"], "organizations:manage", False),
        # `*` es el scope de las claves de administración y de las filas sin scopes.
        (["*"], "admin", True),
        (["*"], "audit:read", True),
        ([" * "], "organizations:manage", True),
        (["", "  "], "admin", False),
    ],
)
def test_has_scope(clave: list[str], requerido: str, concede: bool) -> None:
    assert has_scope(clave, requerido) is concede


@pytest.mark.parametrize(
    ("principal", "scopes"),
    [
        ({"scopes": "ask:read, pursuits:read,,"}, {"ask:read", "pursuits:read"}),
        ({"scopes": ["ask:read", " admin "]}, {"ask:read", "admin"}),
        ({"scopes": {"ask:read"}}, {"ask:read"}),
        ({}, set()),
        ({"scopes": None}, set()),
    ],
)
def test_scopes_del_principal_lee_cadena_coleccion_o_nada(
    principal: dict[str, object], scopes: set[str]
) -> None:
    assert scopes_del_principal(principal) == scopes


@pytest.mark.parametrize(
    ("principal", "esperada"),
    [
        ({"organization_id": 7, "auth_method": "session", "scopes": ""}, 7),
        ({"organization_id": 7, "auth_method": "api_key", "scopes": "pursuits:read"}, 7),
        ({"organization_id": 7, "auth_method": "api_key", "scopes": "ask:read"}, None),
        ({"organization_id": True, "auth_method": "session"}, None),
        ({"organization_id": "7", "auth_method": "session"}, None),
        ({"auth_method": "session"}, None),
    ],
)
def test_solo_una_clave_que_lee_oportunidades_cita_documentos_propios(
    principal: dict[str, object], esperada: int | None
) -> None:
    """Una sesión cita los documentos de su organización; una API key necesita ``pursuits:read``."""
    assert organizacion_para_citas(principal) == esperada
