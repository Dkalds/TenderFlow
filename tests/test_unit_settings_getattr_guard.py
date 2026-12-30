"""Ratchet: ``getattr(settings, "X", default)`` sobre un campo que no existe.

``Settings`` usa ``extra="ignore"``: una variable de entorno que la clase no declare
se descarta en silencio, y el ``getattr`` cae siempre al default. Un test con
``settings`` mockeado no lo ve, porque a un ``Mock`` le existe cualquier atributo.
"""

from __future__ import annotations

import re
from pathlib import Path

from config.settings import Settings

_RAIZ = Path(__file__).resolve().parent.parent

# Allowlist y no denylist: recorrer la raíz entera barrería ``.venv/`` y los worktrees.
_PAQUETES_DE_PRODUCCION: tuple[str, ...] = (
    "api",
    "config",
    "db",
    "llm",
    "mcp_server",
    "observability",
    "scheduler",
    "scraper",
    "services",
    "shared",
)

# Directorios de raíz con ``.py`` que no son producción. No filtra: distingue un paquete
# nuevo que nadie añadió al guard de un directorio excluido a conciencia.
_NO_PRODUCCION: frozenset[str] = frozenset(
    {
        ".claude",
        ".venv",
        "dashboard",
        "graphify-out",
        "node_modules",
        "scripts",
        "tests",
        "web",
    }
)

# Acepta tanto ``settings`` como el alias ``_settings`` (shared/auth_core.py).
_PATRON = re.compile(r"getattr\(\s*_?settings\s*,\s*[\"']([A-Za-z_][A-Za-z0-9_]*)[\"']")


def _referencias() -> dict[str, set[str]]:
    """Cada nombre referenciado por getattr, con los ficheros que lo usan."""
    encontrados: dict[str, set[str]] = {}
    for paquete in _PAQUETES_DE_PRODUCCION:
        for ruta in (_RAIZ / paquete).rglob("*.py"):
            texto = ruta.read_text(encoding="utf-8", errors="ignore")
            for nombre in _PATRON.findall(texto):
                encontrados.setdefault(nombre, set()).add(ruta.relative_to(_RAIZ).as_posix())
    return encontrados


def _huerfanos(referencias: dict[str, set[str]]) -> dict[str, list[str]]:
    """Las referencias a nombres que ``Settings`` no declara, con sus ficheros."""
    declarados = set(Settings.model_fields) | {n for n in dir(Settings) if not n.startswith("__")}
    return {
        nombre: sorted(ficheros)
        for nombre, ficheros in referencias.items()
        if nombre not in declarados
    }


def test_ningun_getattr_de_settings_apunta_a_un_campo_inexistente() -> None:
    huerfanos = _huerfanos(_referencias())

    assert not huerfanos, (
        "Estos getattr(settings, ...) apuntan a campos que Settings no declara, "
        "así que su variable de entorno se descarta en silencio y el default gana "
        f"siempre: {huerfanos}. Declaralos en config/settings.py."
    )


def test_la_allowlist_de_paquetes_no_se_queda_atras() -> None:
    """Un directorio de raíz con Python sin clasificar obliga a decidir si se despliega."""
    con_python = {
        hijo.name
        for hijo in _RAIZ.iterdir()
        if hijo.is_dir() and next(hijo.rglob("*.py"), None) is not None
    }
    sin_clasificar = sorted(con_python - set(_PAQUETES_DE_PRODUCCION) - _NO_PRODUCCION)
    sueltos = sorted(ruta.name for ruta in _RAIZ.glob("*.py"))

    assert not sin_clasificar and not sueltos, (
        "Hay Python en la raíz del repo que el guard no clasifica. Directorios: "
        f"{sin_clasificar}; módulos sueltos: {sueltos}. Añadilos a "
        "_PAQUETES_DE_PRODUCCION si su código se despliega, o a _NO_PRODUCCION "
        "si no."
    )


def test_el_guard_detecta_un_campo_inexistente() -> None:
    """El guard tiene que fallar con el bug presente, o no vale nada."""
    referencias = {
        "CAMPO_QUE_NO_EXISTE_JAMAS": {"api/inventado.py"},
        "FORWARDED_ALLOW_IPS": {"api/middleware.py"},
    }
    assert _huerfanos(referencias) == {"CAMPO_QUE_NO_EXISTE_JAMAS": ["api/inventado.py"]}


def test_el_escaner_encuentra_los_getattr_reales() -> None:
    """Un escáner que no encuentra nada es indistinguible de un repo limpio."""
    referencias = _referencias()

    assert len(referencias) > 20, f"El escáner solo encontró {len(referencias)} referencias"
    assert "api/middleware.py" in referencias["FORWARDED_ALLOW_IPS"]
