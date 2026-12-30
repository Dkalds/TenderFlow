"""Guardarraíl: ningún ``async def`` de la API puede bloquear el event loop.

La persistencia es síncrona: llamada directamente desde un ``async def`` corre
sobre el loop y, mientras dura, no responde **ningún** endpoint (``/health``
incluido). Ruff, mypy y los tests funcionales no lo ven: la respuesta es la
correcta. El idioma es agrupar lo síncrono en una función anidada y despacharla
con un solo ``await run_db(...)`` (``api/concurrency.py``).

Se recorren los ``async def`` de ``api/routes/`` (subpaquetes incluidos) y de los
módulos de primer nivel de ``api/``, mirando solo su cuerpo propio. Es violación
llamar **sin** ``await`` a ``connect``/``connect_read`` o a cualquier nombre
importado de ``db.*`` o ``services.*``. ``_PURE_CALLS`` exime lo que no hace I/O.

Límites: no sigue llamadas a helpers del propio módulo ni distingue una query de
1 ms de una de 5 s; ``api/middleware.py`` tiene sus propios tests.

``shared/cache.py`` y ``api/cache_http.py`` tienen su regla, porque no importan
``db`` ni ``services``: ni E/S de Redis ni (de)serialización de la respuesta en
el loop. ``_MemoryBackend`` queda fuera: es un ``dict`` con un lock.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_ROUTES_DIR = _REPO_ROOT / "api" / "routes"
_ROUTE_FILES = sorted(_ROUTES_DIR.rglob("*.py"))
_API_TOP_FILES = [p for p in (_REPO_ROOT / "api").glob("*.py") if p.name != "middleware.py"]

# Corre antes de que el proceso acepte tráfico: no hay petición a la que bloquear.
_ARRANQUE = frozenset({"api/app.py::lifespan"})

_SYNC_PACKAGES = frozenset({"db", "services"})
_CONNECT_CALLS = frozenset({"connect", "connect_read"})

# Nombres que vienen de db/services pero NO hacen I/O. Exentos con motivo.
_PURE_CALLS = frozenset(
    {
        # Modelos Pydantic/dataclasses: construir o validar no toca la BD.
        "EventoFeedItem",
        "EventosFeedResult",
        "EventosPorTipo",
        "FiltrosRenovaciones",
        "LicitacionesFilters",
        "RenovacionesResult",
        "RenovacionesResumenResult",
        "ResumenHoyFilters",
        "WatchlistEmpresaEntry",
        # Instanciar el repositorio no abre conexión; la abren sus métodos.
        "TecnologiaPliegoRepository",
        # Fecha y hora actuales, sin BD.
        "get_export_filename",
        "now_utc_iso",
        "now_utc",
        # `db.idempotency.scope`: concatena endpoint e identidad.
        "idem_scope",
        # Enlaces de descarga: un HMAC-SHA256 sobre veinte bytes.
        "firmar_descarga",
        "verificar_descarga",
        # Prefijo del hash que ya está en la fila leída.
        "session_public_id",
        # Vacía la memoización del diccionario de tecnologías bajo un lock.
        "invalidar",
        # sha256 de datos ya cargados.
        "resumen_cache_key",
        # `services.investigador.busqueda.preparar`: expresiones regulares sobre la consulta.
        "preparar_consulta",
        # Formatea `f"job:{job_id}"`.
        "clave_cache_export",
        # Fija un `ContextVar` que leen las lecturas despachadas después con `run_db`.
        "fijar_techo_de_sentencia",
    }
)


def _own_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Nodos del cuerpo propio, sin bajar a funciones anidadas ni lambdas: ese
    es justo el destino correcto del trabajo síncrono."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):
            continue
        yield child
        yield from _own_nodes(child)


def _call_name(node: ast.Call) -> str:
    """Nombre punteado del invocado (``_repo.get_by_id``, ``connect``…)."""
    parts: list[str] = []
    current: ast.AST = node.func
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
    return ".".join(reversed(parts))


def _sync_names(tree: ast.AST) -> set[str]:
    """Nombres importados de ``db.*``/``services.*``, también dentro de funciones."""
    return {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and node.module
        and node.module.split(".")[0] in _SYNC_PACKAGES
        for alias in node.names
    }


def _unawaited_calls(scope: ast.AST) -> list[ast.Call]:
    nodes = list(_own_nodes(scope))
    awaited = {id(node.value) for node in nodes if isinstance(node, ast.Await)}
    return [node for node in nodes if isinstance(node, ast.Call) and id(node) not in awaited]


def _iter_async_scopes(
    node: ast.AST, prefix: str = ""
) -> Iterator[tuple[str, ast.AsyncFunctionDef]]:
    """``(qualname, nodo)`` de cada ``async def``, incluidos los anidados."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            qualname = f"{prefix}{child.name}"
            if isinstance(child, ast.AsyncFunctionDef):
                yield qualname, child
            yield from _iter_async_scopes(child, prefix=f"{qualname}.")


def _scan_file(path: Path) -> set[str]:
    """Identificadores ``ruta::qualname`` con trabajo bloqueante en el loop."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    sync_names = _sync_names(tree)

    violations: set[str] = set()
    for qualname, scope in _iter_async_scopes(tree):
        for name in map(_call_name, _unawaited_calls(scope)):
            root, leaf = name.split(".")[0], name.split(".")[-1]
            if {root, leaf} & _PURE_CALLS:
                continue
            if leaf in _CONNECT_CALLS or root in sync_names:
                violations.add(f"{path.relative_to(_REPO_ROOT).as_posix()}::{qualname}")
    return violations


_CACHE_FILES = (_REPO_ROOT / "shared" / "cache.py", _REPO_ROOT / "api" / "cache_http.py")
_CACHE_FACTORIES = frozenset({"get_cache", "aget_cache"})

#: Métodos de E/S de los backends: desde un ``async def`` van por su variante ``a*``.
_CACHE_IO_METHODS = frozenset(
    {"get", "set", "delete", "keys", "clear", "get_respuesta", "set_respuesta"}
)

#: (De)serialización de la respuesta: CPU proporcional a su tamaño.
_SERIALIZATION_CALLS = frozenset({"json.dumps", "json.loads"})
_SERIALIZATION_LEAVES = frozenset(
    {
        "model_dump",
        "model_dump_json",
        "dump_json",
        "validate_python",
        "model_validate",
        "model_validate_json",
        "to_json",
        "jsonable_encoder",
    }
)


def _cache_backend_names(scope: ast.AST) -> set[str]:
    """Variables del ``async def`` a las que se asigna un backend de caché."""
    names: set[str] = set()
    for node in _own_nodes(scope):
        if not isinstance(node, ast.Assign | ast.AnnAssign):
            continue
        value = node.value.value if isinstance(node.value, ast.Await) else node.value
        if isinstance(value, ast.Call) and _call_name(value) in _CACHE_FACTORIES:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names.update(t.id for t in targets if isinstance(t, ast.Name))
    return names


def _cache_violation(node: ast.Call, qualname: str, backends: set[str]) -> bool:
    name = _call_name(node)
    # `get_cache` construye el backend la primera vez, y con Redis eso es un PING.
    if name == "get_cache" or name in _SERIALIZATION_CALLS:
        return True
    receiver, _, leaf = name.rpartition(".")
    if leaf in _SERIALIZATION_LEAVES or receiver in backends:
        return True
    # El cliente Redis (`self._r.get`, `self._r.scan`…).
    if receiver.count(".") == 1 and receiver.endswith("._r"):
        return True
    return (
        receiver == "self" and qualname.startswith("_RedisBackend.") and leaf in _CACHE_IO_METHODS
    )


def _scan_cache_source(source: str, rel: str) -> tuple[set[str], set[str]]:
    """``(violaciones, async defs examinados)`` de un módulo de caché."""
    violations: set[str] = set()
    scanned: set[str] = set()
    for qualname, scope in _iter_async_scopes(ast.parse(source, filename=rel)):
        if qualname.startswith("_MemoryBackend."):
            continue
        scanned.add(qualname)
        backends = _cache_backend_names(scope)
        if any(_cache_violation(node, qualname, backends) for node in _unawaited_calls(scope)):
            violations.add(f"{rel}::{qualname}")
    return violations, scanned


def test_async_handlers_do_not_block_the_event_loop() -> None:
    """Sin allowlist: no hay deuda que congelar."""
    found: set[str] = set()
    for path in [*_ROUTE_FILES, *_API_TOP_FILES]:
        found |= _scan_file(path)

    assert not found - _ARRANQUE, (
        "async def con trabajo síncrono sobre el event loop. Agrupá las llamadas en una "
        "función anidada y despachala con un solo `await run_db(_work)` "
        "(api/concurrency.py), como api/routes/watchlist_rules.py::post_rule."
    )


def test_el_barrido_entra_en_los_subpaquetes_de_routes() -> None:
    """Si el barrido volviera a ser de un solo nivel, esto lo delataría."""
    assert [p for p in _ROUTE_FILES if p.parent != _ROUTES_DIR]


def test_los_wrappers_async_de_la_cache_no_bloquean_el_event_loop() -> None:
    violations: set[str] = set()
    scanned: set[str] = set()
    for cache_file in _CACHE_FILES:
        rel = cache_file.relative_to(_REPO_ROOT).as_posix()
        v, s = _scan_cache_source(cache_file.read_text(encoding="utf-8"), rel)
        violations |= v
        scanned |= s

    # Sin esto el test podría pasar por no haber examinado nada.
    assert "cache_response.decorator.wrapper" in scanned
    assert {"_RedisBackend.aget_respuesta", "_RedisBackend.aset_respuesta"} <= scanned

    assert not violations, (
        "async def de la caché con E/S de Redis o (de)serialización en el event loop. Usá los "
        "métodos `a*` del backend (`aget_respuesta`, `aset`…) o `anyio.to_thread.run_sync`."
    )


def test_la_regla_de_la_cache_detecta_el_wrapper_antiguo() -> None:
    antiguo = """
async def wrapper(*args, **kwargs):
    cache = get_cache(namespace)
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    result = await func(*args, **kwargs)
    val = result.model_dump()
    cache.set(cache_key, val, ttl=ttl)
    return result


class _RedisBackend:
    async def aget(self, key):
        return self.get(key)

    async def ping(self):
        return self._r.ping()
"""
    violations, _ = _scan_cache_source(antiguo, "antiguo.py")
    assert violations == {
        "antiguo.py::wrapper",
        "antiguo.py::_RedisBackend.aget",
        "antiguo.py::_RedisBackend.ping",
    }
