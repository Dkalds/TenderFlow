"""Scope taxonomy and request-to-scope authorization policy.

Sessions represent an interactive user and are authorized by the route's
resource ownership checks.  API keys are machine credentials, so every API-key
request must additionally satisfy a narrowly-defined scope.  Keeping this map
central prevents a newly-added ``require_any_auth`` route from accidentally
becoming reachable by a read-only key.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# Transitional aliases for keys issued before the scope taxonomy was made
# exhaustive.  They deliberately grant only their corresponding read surface;
# they never imply a write, account, or administrative capability.
_LEGACY_SCOPE_ALIASES: dict[str, frozenset[str]] = {
    "data:read": frozenset({"read:licitaciones", "licitaciones:read"}),
    "licitaciones:read": frozenset({"data:read", "read:licitaciones"}),
    "watchlist:read": frozenset({"read:watchlist"}),
}

# POST **de lectura** bajo /licitaciones: el cuerpo transporta criterios que no
# caben en query string (multi-CCAA, multi-tecnología, listas de hasta 100 ids),
# no un cambio de estado. Se enumeran uno a uno —y no por prefijo— para que la
# excepción no se contagie a un endpoint mutante que mañana cuelgue del mismo
# subárbol: ampliar esta lista tiene que ser una decisión, no un descuido.
_LICITACIONES_READ_POSTS: frozenset[str] = frozenset(
    {
        "/api/v1/licitaciones/search",
        "/api/v1/licitaciones/bulk-get",
    }
)

# La misma excepción para los POST de lectura que llevan **path param**, que por
# construcción no pueden casar contra el conjunto de arriba: se compara por
# igualdad y su path lleva un identificador dentro.
#
# Sólo hay uno, y su clasificación se verificó siguiendo el handler hasta la BD:
# `/resumen` (api/routes/ask.py) lee el anuncio y los fragmentos de pliego ya
# persistidos y los transforma en tokens; todos sus accesos van por
# `connect_read` y no hay ningún upsert — su propio docstring declara «sin
# caché». Que llame a un LLM y cueste dinero no lo hace escritura: ese coste lo
# acotan el presupuesto por sujeto y el rate limit, que son otros mecanismos. Y
# la ruta ya se autoprotege además con `_check_ask_scope`, que exige `ask:read`.
#
# El patrón termina anclado en `/resumen$` **a propósito**: su vecina
# `/{id}/ficha-pliego/extract-async` cuelga del mismo subárbol y sí muta —su job
# escribe en `documentos`, `tender_fact_sheets` y las señales de tecnología, y
# sobrescribe la ficha vigente—, así que un patrón
# por prefijo la habría dejado al alcance de `data:read`, el scope por defecto
# de toda API key nueva. Es justo el hueco que ramificar por verbo cerraba.
_LICITACIONES_READ_POST_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^/api/v1/licitaciones/.+/resumen$"),
)

# Sub-rutas bajo `/licitaciones/{id}` que cruzan el anuncio con la capacidad,
# el NIF o el historial de oportunidades (`pursuits`) de la organización activa:
# pertenecen al tablero (`pursuits:read`), no al `licitaciones:read` que hereda
# toda API key por defecto (`data:read`). `marco` no está: sus admitidos son públicos y
# la ruta calla cuál es la organización a la clave que no lee el tablero.
_LICITACIONES_PURSUITS_GET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^/api/v1/licitaciones/.+/(?:checklist|historial-propio|dossier\.pdf|competencia-esperada)$"
    ),
)

# «Contra mí» cruza a un competidor con las oportunidades de la organización: es
# del tablero, no del `competitive:read` de su prefijo.
_CONTRA_MI_PATTERN: re.Pattern[str] = re.compile(r"^/api/v1/competitive/empresas/[^/]+/contra-mi$")

# El rastro de auditoría de una organización (``GET /organizations/{id}/audit``)
# es la superficie más sensible del subárbol: enumera quién hizo qué. Que una
# API key de lectura del tablero (``pursuits:read``, lo que recibe cualquier
# clave que lea oportunidades) lo alcanzara sería conceder más de lo que el
# dueño creyó dar, así que tiene scope propio y se resuelve **antes** que el
# prefijo genérico de ``/organizations``. Lleva el id en medio del path, así
# que se casa por regex, como los POST de lectura de ``/licitaciones``.
_ORGANIZATION_AUDIT_PATTERN: re.Pattern[str] = re.compile(r"^/api/v1/organizations/[^/]+/audit$")


@dataclass(frozen=True)
class _ReglaPrefijo:
    """Regla declarativa de scope por prefijo de ruta.

    Cuando ``write_scope`` es ``None``, ``read_scope`` aplica a cualquier método.
    """

    prefijos: tuple[str, ...]
    read_scope: str
    write_scope: str | None = None

    def coincide(self, path: str) -> bool:
        return path.startswith(self.prefijos)

    def resolver(self, *, is_read: bool) -> str:
        if self.write_scope is None or is_read:
            return self.read_scope
        return self.write_scope


# Rutas exactas cuyo scope no depende del método HTTP (salvo `/api/v1/me`,
# que distingue DELETE). Ninguna solapa con un prefijo de mayor precedencia.
_EXACT_SCOPES: Mapping[str, str] = {
    "/api/v1/me/data": "account:read",
    "/api/v1/auth/logout-all": "account:write",
    "/api/v1/search/global": "pursuits:read",
}

# Reglas ordenadas por familia y especificidad: gana la primera coincidencia.
# Los prefijos más concretos preceden a su raíz (`/me/keys/rotate` → `/me/keys`
# → `/me/`; `/organizations/go-no-go` → `/organizations`; `/empresas/reviews` →
# `/empresas`).
_PREFIX_SCOPE_RULES: tuple[_ReglaPrefijo, ...] = (
    # ── Cuenta y credenciales (`/me/*`) ─────────────────────────────────────
    _ReglaPrefijo(("/api/v1/me/keys/rotate",), "api_keys:rotate"),
    _ReglaPrefijo(("/api/v1/me/keys",), "api_keys:read"),
    _ReglaPrefijo(("/api/v1/me/profile",), "profile:read", "profile:write"),
    _ReglaPrefijo(
        ("/api/v1/me/notification-preferences",),
        "notifications:read",
        "notifications:write",
    ),
    _ReglaPrefijo(("/api/v1/me/",), "account:read", "account:write"),
    # ── Organizaciones y tablero corporativo ────────────────────────────────
    # Escribir bajo /organizations es administrar el equipo (`organizations:manage`):
    # con `pursuits:write` un robo de la clave del CRM bastaría para añadir miembros.
    # Los pesos del go/no-go son configuración del tablero y se quedan en `pursuits:write`.
    _ReglaPrefijo(("/api/v1/organizations/go-no-go",), "pursuits:read", "pursuits:write"),
    _ReglaPrefijo(("/api/v1/organizations",), "pursuits:read", "organizations:manage"),
    # `/cuentas`, `/organos` y `/etiquetas` devuelven datos del tablero
    # (`oportunidades`): no caen en el `data:*` por defecto.
    _ReglaPrefijo(
        ("/api/v1/pursuits", "/api/v1/cuentas", "/api/v1/organos", "/api/v1/etiquetas"),
        "pursuits:read",
        "pursuits:write",
    ),
    # ── Operación y administración ──────────────────────────────────────────
    # Listar flags es lectura; cambiar rollout es sensible y queda en `admin`.
    _ReglaPrefijo(("/api/v1/feature-flags",), "feature_flags:read", "admin"),
    _ReglaPrefijo(("/api/v1/admin", "/api/v1/security", "/api/v1/webhooks"), "admin"),
    # ── Consultas, exports, analítica y catálogo ────────────────────────────
    _ReglaPrefijo(("/api/v1/exports", "/api/v1/investigador/exportar"), "exports:read"),
    # `/investigador/preguntar` solo lee y, como `/ask`, gasta IA.
    _ReglaPrefijo(("/api/v1/ask", "/api/v1/investigador"), "ask:read"),
    _ReglaPrefijo(("/api/v1/analytics",), "analytics:read"),
    _ReglaPrefijo(("/api/v1/empresas/reviews",), "admin"),
    _ReglaPrefijo(("/api/v1/empresas",), "empresas:read"),
    # ── Recursos del usuario (lectura/escritura por verbo) ──────────────────
    # `/follows` (ADR-031) comparte los scopes de `/watchlist`.
    _ReglaPrefijo(("/api/v1/watchlist", "/api/v1/follows"), "watchlist:read", "watchlist:write"),
    _ReglaPrefijo(("/api/v1/notifications",), "notifications:read", "notifications:write"),
    _ReglaPrefijo(("/api/v1/saved-filters",), "saved_filters:read", "saved_filters:write"),
    _ReglaPrefijo(("/api/v1/competitive",), "competitive:read", "competitive:write"),
    _ReglaPrefijo(("/api/v1/feedback",), "feedback:read", "feedback:write"),
    _ReglaPrefijo(("/api/v1/models",), "models:read"),
)


# Las claves de API de una organización se gestionan y se listan con el mismo
# permiso: el listado dice qué integraciones tiene el equipo y qué abre cada una,
# y `pursuits:read` lo lleva cualquier clave que lea oportunidades.
_ORGANIZATION_KEYS_PATTERN: re.Pattern[str] = re.compile(
    r"^/api/v1/organizations/[^/]+/api-keys(?:/|$)"
)

#: Lo que puede conceder una clave de organización (RFC 2026-12-26): el dato y el
#: trabajo del equipo. Nada de la cuenta de su responsable (``account:*``,
#: ``watchlist:*``, ``notifications:*``…) ni de administración.
ScopeDeOrganizacion = Literal[
    "analytics:read",
    "competitive:read",
    "data:read",
    "empresas:read",
    "exports:read",
    "licitaciones:read",
    "pursuits:read",
    "pursuits:write",
]

#: Rutas personales que caen bajo un scope de los de arriba. Leen por persona, en
#: todas sus organizaciones, así que atar la clave a una no las acota.
_RUTAS_PERSONALES: tuple[str, ...] = (
    "/api/v1/exports/calendario",
    "/api/v1/analytics/resumen/desde-mi-ultima-visita",
    "/api/v1/analytics/resumen/novedades",
    # Puntúa con el perfil y los descartes de una persona: con la clave del
    # equipo, el ranking cambiaría cada vez que cambiara su responsable.
    "/api/v1/analytics/scoring",
    "/api/v1/licitaciones/en-plazo",
    # Lee y reescribe el perfil de scoring, que es uno por persona.
    "/api/v1/pursuits/weights-proposal",
    # Incluye lo que cada uno vigila en privado, con su correo.
    "/api/v1/competitive/watchlist",
    "/api/v1/radar/dismissals",
    # Filtra por el perfil de una persona, como el scoring.
    "/api/v1/radar/subcontratas",
)


#: Rutas que ninguna clave abre, ni personal ni de organización: el coste y el
#: margen de la oferta y su revisión; los documentos del kit, que llevan el NIF y el nombre y
#: contacto de quien firma; y la biblioteca, que guarda currículos (copiar uno a un
#: adjunto también lo sacaría). Con ``pursuits:read`` las leerían claves creadas
#: antes de que existieran, sin que nadie lo hubiera decidido. Tampoco el enlace del
#: calendario, que abre sin credencial: sobrevive a la clave que lo pidiera, y revocarla
#: no lo cerraría. Los avisos push son del navegador que los activa, y una clave no lo es.
_SOLO_SESION_PATTERN: re.Pattern[str] = re.compile(
    r"^/api/v1/(?:pursuits/[^/]+/(?:costes|kit/(?:documentos|control)|adjuntos/desde-biblioteca)"
    r"|organizations/[^/]+/documentos|exports/calendario/enlace"
    r"|me/notification-preferences/push)(?:/|$)"
)

#: Los enlaces de comité también abren sin credencial, pero solo crearlos pide sesión: la
#: lista no trae el enlace, y revocarlo es cerrarlo.
_ENLACES_DE_COMITE_PATTERN: re.Pattern[str] = re.compile(
    r"^/api/v1/pursuits/[^/]+/enlaces-compartidos(?:/|$)"
)


def solo_con_sesion(method: str, path: str) -> bool:
    """¿Esta operación exige la sesión de una persona, sea cual sea la clave?"""
    if _ENLACES_DE_COMITE_PATTERN.match(path):
        return method.upper() not in _READ_METHODS | {"DELETE"}
    return _SOLO_SESION_PATTERN.match(path) is not None


def abierta_a_clave_de_organizacion(method: str, path: str) -> bool:
    """¿Puede llamar a esta operación una clave de organización?"""
    return not path.startswith(_RUTAS_PERSONALES) and not solo_con_sesion(method, path)


def _es_post_de_lectura_de_licitaciones(path: str) -> bool:
    """¿Este POST bajo /licitaciones sólo lee?

    Dos mecanismos porque hay dos formas de path: literal (igualdad, barato) y
    con parámetro (regex). Ninguno es un prefijo, para que la excepción no se
    contagie a un endpoint mutante que mañana cuelgue del mismo subárbol.
    """
    return path in _LICITACIONES_READ_POSTS or any(
        patron.match(path) for patron in _LICITACIONES_READ_POST_PATTERNS
    )


def _scope_licitaciones(path: str, *, is_read: bool) -> str:
    """Política del subárbol ``/api/v1/licitaciones`` (ramificado por verbo y sub-ruta).

    ``POST .../ficha-pliego/extract-async`` muta y exige ``licitaciones:write``; las
    sub-rutas corporativas (checklist, historial-propio, dossier.pdf,
    competencia-esperada) exigen ``pursuits:read``; los POST de lectura
    declarados mantienen ``licitaciones:read``.
    """
    if is_read and any(patron.match(path) for patron in _LICITACIONES_PURSUITS_GET_PATTERNS):
        return "pursuits:read"
    if is_read or _es_post_de_lectura_de_licitaciones(path):
        return "licitaciones:read"
    return "licitaciones:write"


def required_scope_for_request(method: str, path: str) -> str:
    """Return the single least-privilege scope required for an API-key request."""
    normalized_path = path.rstrip("/") or "/"
    normalized_method = method.upper()
    is_read = normalized_method in _READ_METHODS

    # Account and credential management are never covered by generic data
    # scopes.  Account deletion additionally requires a recent cookie session
    # at the route level.
    if normalized_path == "/api/v1/me":
        return "account:delete" if normalized_method == "DELETE" else "account:read"
    if (exacto := _EXACT_SCOPES.get(normalized_path)) is not None:
        return exacto
    if _ORGANIZATION_AUDIT_PATTERN.match(normalized_path):
        return "audit:read"
    if _ORGANIZATION_KEYS_PATTERN.match(normalized_path):
        return "organizations:manage"
    if _CONTRA_MI_PATTERN.match(normalized_path):
        return "pursuits:read"
    if normalized_path.startswith("/api/v1/licitaciones"):
        return _scope_licitaciones(normalized_path, is_read=is_read)

    for regla in _PREFIX_SCOPE_RULES:
        if regla.coincide(normalized_path):
            return regla.resolver(is_read=is_read)

    return "data:read" if is_read else "data:write"


def has_scope(scopes: Iterable[str], required_scope: str) -> bool:
    """Return whether *scopes* grants *required_scope* without wildcard aliases."""
    available = frozenset(scope.strip() for scope in scopes if scope and scope.strip())
    if "*" in available or required_scope in available:
        return True
    return bool(available & _LEGACY_SCOPE_ALIASES.get(required_scope, frozenset()))


def scopes_del_principal(principal: Mapping[str, object]) -> frozenset[str]:
    """Scopes de la API key del principal, sea cual sea la forma en que lleguen."""
    crudos = principal.get("scopes", "")
    if isinstance(crudos, str):
        return frozenset(scope.strip() for scope in crudos.split(",") if scope.strip())
    if isinstance(crudos, (set, frozenset, list, tuple)):
        return frozenset(str(scope).strip() for scope in crudos if str(scope).strip())
    return frozenset()


def lee_el_tablero(principal: Mapping[str, object]) -> bool:
    """¿Puede leer las oportunidades de su organización, llame a la ruta que llame?

    Una sesión, sí; una API key, solo con ``pursuits:read``. Cada ruta pide un único
    scope: las que además enseñan algo del tablero lo comprueban con esto.
    """
    return principal.get("auth_method") != "api_key" or has_scope(
        scopes_del_principal(principal), "pursuits:read"
    )


def organizacion_para_citas(principal: Mapping[str, object]) -> int | None:
    """Organización cuyos documentos propios puede citar una respuesta, o ``None``.

    Una sesión cita los de su organización activa. Una API key solo si además
    puede leer oportunidades (``pursuits:read``): los adjuntos cuelgan de
    ellas, y ni ``ask:read`` ni ``licitaciones:write`` los abrían hasta ADR-040.
    Lo usan las dos superficies que enseñan esas citas: ``/ask`` y el guion.
    """
    organizacion = principal.get("organization_id")
    if not isinstance(organizacion, int) or isinstance(organizacion, bool):
        return None
    return organizacion if lee_el_tablero(principal) else None
