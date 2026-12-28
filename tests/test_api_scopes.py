"""Regression tests for the centralized API-key authorization policy."""

from __future__ import annotations

import pytest

from api.scopes import has_scope, required_scope_for_request


def test_sensitive_routes_require_explicit_scopes() -> None:
    assert required_scope_for_request("GET", "/api/v1/me/data") == "account:read"
    assert required_scope_for_request("GET", "/api/v1/me/sessions") == "account:read"
    assert required_scope_for_request("POST", "/api/v1/auth/logout-all") == "account:write"
    assert required_scope_for_request("GET", "/api/v1/me/consultas-recientes") == "account:read"
    assert required_scope_for_request("POST", "/api/v1/me/consultas-recientes") == "account:write"
    assert (
        required_scope_for_request("GET", "/api/v1/me/notification-preferences")
        == "notifications:read"
    )
    assert (
        required_scope_for_request("PUT", "/api/v1/me/notification-preferences")
        == "notifications:write"
    )
    assert (
        required_scope_for_request("GET", "/api/v1/licitaciones/EXP-1/checklist") == "pursuits:read"
    )
    assert (
        required_scope_for_request("GET", "/api/v1/licitaciones/EXP-1/historial-propio")
        == "pursuits:read"
    )
    assert (
        required_scope_for_request("GET", "/api/v1/licitaciones/EXP-1/dossier.pdf")
        == "pursuits:read"
    )
    assert required_scope_for_request("GET", "/api/v1/search/global") == "pursuits:read"
    assert required_scope_for_request("DELETE", "/api/v1/me") == "account:delete"
    assert required_scope_for_request("POST", "/api/v1/me/keys/rotate") == "api_keys:rotate"
    assert required_scope_for_request("POST", "/api/v1/webhooks") == "admin"
    assert required_scope_for_request("GET", "/api/v1/feature-flags") == "feature_flags:read"
    assert required_scope_for_request("PUT", "/api/v1/feature-flags") == "admin"
    assert required_scope_for_request("POST", "/api/v1/empresas/reviews/42/resolve") == "admin"


def test_read_scope_never_implies_write_scope() -> None:
    assert required_scope_for_request("GET", "/api/v1/watchlist/items") == "watchlist:read"
    assert required_scope_for_request("POST", "/api/v1/watchlist/items") == "watchlist:write"
    assert not has_scope(frozenset({"watchlist:read"}), "watchlist:write")


def test_legacy_aliases_are_read_only() -> None:
    assert has_scope(frozenset({"data:read"}), "licitaciones:read")
    assert not has_scope(frozenset({"data:read"}), "data:write")


def test_licitaciones_branches_by_method() -> None:
    """El subárbol /licitaciones no es de solo lectura.

    ``POST .../ficha-pliego/extract-async`` encola una descarga de pliegos contra
    PLACSP y una llamada al LLM que sobrescribe la ficha vigente; con la rama sin
    ramificar pedía ``licitaciones:read`` como cualquier GET.
    """
    assert required_scope_for_request("GET", "/api/v1/licitaciones") == "licitaciones:read"
    assert (
        required_scope_for_request("GET", "/api/v1/licitaciones/ABC-1/ficha-pliego")
        == "licitaciones:read"
    )
    assert (
        required_scope_for_request("POST", "/api/v1/licitaciones/ABC-1/ficha-pliego/extract-async")
        == "licitaciones:write"
    )


def test_default_api_key_scope_cannot_reach_the_extract_route() -> None:
    """Mecanismo exacto del 403 de ``api/auth.py``: ``data:read`` —el scope por
    defecto de toda API key nueva— es alias de ``licitaciones:read`` y no debe
    alcanzar la ruta mutante y cara."""
    for scopes in (frozenset({"data:read"}), frozenset({"licitaciones:read"})):
        assert not has_scope(scopes, "licitaciones:write")


def test_read_only_posts_of_licitaciones_stay_readable() -> None:
    """``search`` y ``bulk-get`` son POST porque el criterio no cabe en query
    string, no porque muten nada: son superficie pública documentada y exigirles
    ``licitaciones:write`` las rompería sin cerrar ningún hueco."""
    assert required_scope_for_request("POST", "/api/v1/licitaciones/search") == "licitaciones:read"
    assert (
        required_scope_for_request("POST", "/api/v1/licitaciones/bulk-get") == "licitaciones:read"
    )
    assert has_scope(frozenset({"data:read"}), "licitaciones:read")


def test_licitaciones_write_has_no_legacy_alias() -> None:
    """La excepción de ``search``/``bulk-get`` se compara por igualdad exacta:
    ninguna ruta que cuelgue de ellas hereda el permiso de lectura."""
    assert (
        required_scope_for_request("POST", "/api/v1/licitaciones/search/reindex")
        == "licitaciones:write"
    )
    assert not has_scope(frozenset({"read:licitaciones"}), "licitaciones:write")


def test_el_resumen_es_lectura_aunque_lleve_path_param() -> None:
    """``POST /licitaciones/{id}/resumen`` sólo lee, y por eso no exige ``write``.

    Lee el anuncio y los fragmentos de pliego ya persistidos y los transforma en
    tokens: todos sus accesos van por ``connect_read`` y no hay ningún upsert.
    Que llame a un LLM y cueste dinero no lo convierte en escritura — el coste
    lo acotan el presupuesto por sujeto y el rate limit, que son otros
    mecanismos, y la ruta se autoprotege además con ``ask:read``.

    Hace falta un patrón y no la lista de igualdad porque el path lleva el
    identificador dentro, así que nunca podría casar por igualdad.
    """
    assert (
        required_scope_for_request("POST", "/api/v1/licitaciones/EXP-1/resumen")
        == "licitaciones:read"
    )
    # `id_externo` de PLACSP con barras (p.ej. `PA-S 2026/000058`): el `:path`
    # de la ruta las admite, y la excepción tiene que seguirlas admitiendo.
    assert (
        required_scope_for_request("POST", "/api/v1/licitaciones/PA-S 2026/000058/resumen")
        == "licitaciones:read"
    )


def test_la_extraccion_de_ficha_sigue_exigiendo_escritura() -> None:
    """La vecina de ``/resumen`` en el mismo subárbol sí muta, y no puede colarse.

    ``ficha-pliego/extract-async`` encola un trabajo que descarga documentos de
    PLACSP, marca las filas de ``documentos`` y **sobrescribe la ficha
    vigente**. Es el hueco que motivó ramificar por verbo: con la
    regla anterior quedaba al alcance de ``data:read``, el scope por defecto de
    toda API key nueva.

    Por eso el patrón de ``/resumen`` va anclado en ``$`` y no es un prefijo.
    """
    assert (
        required_scope_for_request("POST", "/api/v1/licitaciones/EXP-1/ficha-pliego/extract-async")
        == "licitaciones:write"
    )
    # Una ruta mutante que colgara de un path con «resumen» dentro tampoco hereda.
    assert (
        required_scope_for_request("POST", "/api/v1/licitaciones/EXP-1/resumen/extract")
        == "licitaciones:write"
    )
    assert not has_scope(frozenset({"data:read"}), "licitaciones:write")


def test_administrar_la_organizacion_no_cuelga_de_pursuits_write() -> None:
    """Miembros, invitaciones, traspaso, NIF, plantillas y salir exigen
    `organizations:manage`: `pursuits:write` es la clave de un integrador de CRM
    (mueve oportunidades), y su robo no debe poder añadir miembros ni traspasar
    la propiedad."""
    for method, path in (
        ("POST", "/api/v1/organizations"),
        ("POST", "/api/v1/organizations/5/members"),
        ("PUT", "/api/v1/organizations/5/members/9"),
        ("POST", "/api/v1/organizations/5/transfer-ownership"),
        ("POST", "/api/v1/organizations/5/leave"),
        ("POST", "/api/v1/organizations/5/invitations/3/resend"),
        ("DELETE", "/api/v1/organizations/5/invitations/3"),
        ("POST", "/api/v1/organizations/invitations/accept"),
        ("PUT", "/api/v1/organizations/5/settings"),
        ("PUT", "/api/v1/organizations/5/nifs"),
    ):
        assert required_scope_for_request(method, path) == "organizations:manage", (method, path)
    assert not has_scope(frozenset({"pursuits:write"}), "organizations:manage")
    assert not has_scope(frozenset({"pursuits:read", "data:write"}), "organizations:manage")
    assert has_scope(frozenset({"organizations:manage"}), "organizations:manage")


def test_leer_la_organizacion_y_ajustar_el_go_no_go_siguen_en_pursuits() -> None:
    assert required_scope_for_request("GET", "/api/v1/organizations/5/members") == "pursuits:read"
    assert required_scope_for_request("GET", "/api/v1/organizations/5/nifs") == "pursuits:read"
    assert (
        required_scope_for_request("PUT", "/api/v1/organizations/go-no-go/weights")
        == "pursuits:write"
    )


@pytest.mark.parametrize("raiz", ["/api/v1/cuentas", "/api/v1/etiquetas"])
def test_cuentas_y_etiquetas_son_del_tablero_no_de_data(raiz: str) -> None:
    """`GET /cuentas/{id}` devuelve las oportunidades de la cuenta: con
    `data:read` —el scope por defecto de toda clave nueva— saltaba `pursuits:read`."""
    assert required_scope_for_request("GET", raiz) == "pursuits:read"
    assert required_scope_for_request("GET", f"{raiz}/12") == "pursuits:read"
    assert required_scope_for_request("POST", raiz) == "pursuits:write"
    assert required_scope_for_request("DELETE", f"{raiz}/12") == "pursuits:write"
    assert not has_scope(frozenset({"data:read"}), "pursuits:read")


def test_ninguna_ruta_corporativa_cae_en_los_scopes_por_defecto() -> None:
    """El guardarraíl que pedía la auditoría: las rutas que devuelven datos de la
    organización (tablero, equipo, cuentas, etiquetas) no pueden resolverse a
    `data:*`, que es lo que concede una clave por defecto."""
    from api.app import app
    from api.rutas import rutas_planas

    corporativas = (
        "/api/v1/pursuits",
        "/api/v1/organizations",
        "/api/v1/cuentas",
        "/api/v1/etiquetas",
    )
    vistas = 0
    for ruta in rutas_planas(app.routes):
        if not ruta.plantilla.startswith(corporativas):
            continue
        for method in ruta.metodos:
            scope = required_scope_for_request(method, ruta.plantilla)
            assert not scope.startswith("data:"), (method, ruta.plantilla, scope)
            vistas += 1
    assert vistas > 20, "el barrido no vio las rutas esperadas"


_METODOS_DE_LECTURA = ("GET", "HEAD", "OPTIONS")
_METODOS_DE_ESCRITURA = ("POST", "PUT", "PATCH", "DELETE")


@pytest.mark.parametrize(
    ("ruta", "lectura", "escritura"),
    [
        ("/api/v1/me/profile", "profile:read", "profile:write"),
        ("/api/v1/me/notification-preferences", "notifications:read", "notifications:write"),
        ("/api/v1/me/consultas-recientes", "account:read", "account:write"),
        ("/api/v1/pursuits/3", "pursuits:read", "pursuits:write"),
        ("/api/v1/organizations/5/members", "pursuits:read", "organizations:manage"),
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
    """HEAD y OPTIONS leen como GET; cualquier otro verbo pide el scope de escribir.

    Una clave de lectura que alcanzara un POST, o una de escritura que no
    pudiera leer, rompe el contrato de mínimo privilegio en un sentido u otro.
    """
    for method in _METODOS_DE_LECTURA:
        assert required_scope_for_request(method, ruta) == lectura, method
    for method in _METODOS_DE_ESCRITURA:
        assert required_scope_for_request(method, ruta) == escritura, method


@pytest.mark.parametrize(
    ("ruta", "scope"),
    [
        ("/api/v1/me/keys", "api_keys:read"),
        ("/api/v1/organizations/5/audit", "audit:read"),
        ("/api/v1/admin/jobs", "admin"),
        ("/api/v1/security/events", "admin"),
        ("/api/v1/webhooks/7", "admin"),
        ("/api/v1/empresas/reviews", "admin"),
        ("/api/v1/ask", "ask:read"),
        ("/api/v1/exports/csv", "exports:read"),
        ("/api/v1/analytics/overview", "analytics:read"),
        ("/api/v1/empresas/B12345678", "empresas:read"),
        ("/api/v1/models", "models:read"),
    ],
)
def test_las_superficies_de_un_solo_scope_piden_el_suyo(ruta: str, scope: str) -> None:
    """Ni las rutas de administración ni las de lectura especializada caen en el
    ``data:read`` por defecto, que tiene toda API key nueva."""
    assert required_scope_for_request("GET", ruta) == scope


def test_el_audit_de_la_organizacion_no_se_lee_con_pursuits_read() -> None:
    """Enumera quién hizo qué: una clave que lee el tablero no lo alcanza, y solo
    casa el path exacto, no una sub-ruta."""
    assert required_scope_for_request("GET", "/api/v1/organizations/5/audit") == "audit:read"
    assert required_scope_for_request("GET", "/api/v1/organizations/5/audit/x") == "pursuits:read"
    assert not has_scope(frozenset({"pursuits:read"}), "audit:read")


def test_la_barra_final_no_cambia_el_scope() -> None:
    """``/me/`` es ``/me``: con la barra, borrar la cuenta no puede bajar a un
    scope de cuenta genérico."""
    assert required_scope_for_request("DELETE", "/api/v1/me/") == "account:delete"
    assert required_scope_for_request("GET", "/api/v1/me/") == "account:read"
    assert required_scope_for_request("get", "/api/v1/watchlist/") == "watchlist:read"


@pytest.mark.parametrize(
    ("clave", "requerido"),
    [
        ("licitaciones:read", "data:read"),
        ("read:licitaciones", "data:read"),
        ("data:read", "licitaciones:read"),
        ("read:licitaciones", "licitaciones:read"),
        ("read:watchlist", "watchlist:read"),
    ],
)
def test_los_alias_heredados_conceden_su_lectura(clave: str, requerido: str) -> None:
    """Las claves emitidas antes de la taxonomía actual siguen leyendo lo que leían."""
    assert has_scope(frozenset({clave}), requerido)


def test_el_comodin_concede_cualquier_scope() -> None:
    """``*`` es el scope de las claves de administración y de las filas sin scopes."""
    assert has_scope(["*"], "admin")
    assert has_scope([" * "], "organizations:manage")
    assert not has_scope(["", "  "], "admin")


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
    from api.scopes import scopes_del_principal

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
    """Una sesión sin scopes cita los de su organización; una API key necesita
    ``pursuits:read``; un ``organization_id`` que no es un entero no es ninguna."""
    from api.scopes import organizacion_para_citas

    assert organizacion_para_citas(principal) == esperada
