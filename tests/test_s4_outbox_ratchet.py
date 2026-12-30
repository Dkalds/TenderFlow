"""Nadie escribe alertas ni digests fuera del despachador del outbox (S4.1).

Un productor que escribe directamente en ``user_notifications`` o en
``pending_digests`` deja un aviso sin evento detrás: no se puede reproducir ni
enrutar a un webhook, y «¿por qué me llegó esto?» no tiene respuesta.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

_RAIZ = Path(__file__).resolve().parents[1]

_DESPACHADOR = "scheduler/jobs/event_dispatch.py"

#: Quién sí escribe: el despachador y el SQL de las dos tablas, la puerta por la
#: que pasa cualquier escritura.
_ADMITIDOS = {
    _DESPACHADOR,
    "db/notifications.py",
    "db/repositories/watchlist.py",
    "services/watchlist.py",
}

#: Llamarlas, o importarlas con otro nombre, es escribir la salida.
_FUNCIONES_PUERTA = {
    "insert_user_notification",
    "insert_user_notifications",
    "store_pending_digest",
    "store_pending_digests",
}

_SQL_DIRECTO = re.compile(
    r"insert\s+into\s+(?:public\.)?(?:user_notifications|pending_digests)\b", re.IGNORECASE
)

_AREAS = (
    "api",
    "config",
    "db",
    "llm",
    "mcp_server",
    "observability",
    "scheduler",
    "scraper",
    "scripts",
    "services",
    "shared",
)


def _escribe_salida_directa(path: Path) -> bool:
    """¿Este módulo escribe una alerta in-app o un digest?

    Se lee el AST, no el texto: una mención en un docstring o un comentario no
    es una escritura. Sí lo son llamar a una puerta, importarla (también con
    alias) y un literal con el ``INSERT`` a mano.
    """
    arbol = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    docstrings = {id(nodo.value) for nodo in ast.walk(arbol) if isinstance(nodo, ast.Expr)}
    for nodo in ast.walk(arbol):
        match nodo:
            case ast.Call(func=ast.Name(id=nombre) | ast.Attribute(attr=nombre)):
                escribe = nombre in _FUNCIONES_PUERTA
            case ast.ImportFrom(names=nombres):
                escribe = any(alias.name in _FUNCIONES_PUERTA for alias in nombres)
            case ast.Constant(value=str(texto)) if id(nodo) not in docstrings:
                escribe = _SQL_DIRECTO.search(texto) is not None
            case _:
                escribe = False
        if escribe:
            return True
    return False


def test_ningun_productor_escribe_alertas_fuera_del_outbox():
    productores = {
        rel
        for area in _AREAS
        for path in (_RAIZ / area).rglob("*.py")
        # Las migraciones no producen alertas y son append-only (AGENTS.md §3.3).
        if not (rel := path.relative_to(_RAIZ).as_posix()).startswith("db/alembic/")
        and rel not in _ADMITIDOS
        and _escribe_salida_directa(path)
    }
    assert not productores, (
        "Estos módulos escriben en user_notifications/pending_digests sin pasar "
        f"por el outbox: {sorted(productores)}. Escribí el evento con "
        f"db.events.append_domain_event y dejá que {_DESPACHADOR} reparta."
    )


def test_el_detector_reconoce_al_despachador():
    """Si dejara de escribir estas salidas, el test de arriba mediría otra cosa."""
    assert _escribe_salida_directa(_RAIZ / _DESPACHADOR)


@pytest.mark.parametrize(
    ("codigo", "escribe"),
    [
        pytest.param(
            '"""Pasa por `insert_user_notification`."""\ninsert_user_notification(user_id=1)',
            True,
            id="llamada-con-mencion-en-docstring",
        ),
        pytest.param(
            '"""Solo la nombra: `insert_user_notification`."""', False, id="solo-docstring"
        ),
        pytest.param('"""Hace INSERT INTO user_notifications."""', False, id="sql-en-un-docstring"),
        pytest.param(
            "# INSERT INTO user_notifications en un comentario", False, id="solo-comentario"
        ),
        pytest.param(
            "from db.notifications import insert_user_notification as avisar",
            True,
            id="import-con-alias",
        ),
        pytest.param(
            "def f(repo):\n    repo.store_pending_digest(user_key='k')",
            True,
            id="llamada-como-atributo",
        ),
        pytest.param(
            "SQL = 'insert into public.pending_digests (a) values (1)'",
            True,
            id="sql-en-minusculas-con-esquema",
        ),
        pytest.param("SQL = 'SELECT 1 FROM user_notifications'", False, id="lectura"),
    ],
)
def test_el_detector_ve_escrituras_y_no_menciones(tmp_path, codigo, escribe):
    modulo = tmp_path / "modulo.py"
    modulo.write_text(codigo, encoding="utf-8")

    assert _escribe_salida_directa(modulo) is escribe
