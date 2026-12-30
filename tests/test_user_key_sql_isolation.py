"""Toda consulta contra una tabla de usuario filtra por ``user_key`` (AGENTS.md §3.4 y §3.10).

El rol de runtime tiene acceso completo pese a RLS, así que el aislamiento entre
usuarios depende del ``WHERE`` de cada consulta. Heurística sobre el AST, no un
parser SQL: por cada función se juntan sus literales de cadena (sin bajar a las
anidadas) y las constantes de cadena de su módulo o clase que nombra; si ese texto
toca una tabla de usuario con ``FROM``/``JOIN``/``UPDATE`` y no lleva ningún
``user_key =``, es una violación. Sin las constantes, factorizar un ``WHERE`` a un
atributo de clase daría un falso positivo que acabaría en la lista de excepciones.

Lo que no ve: dos sentencias de la misma función con y sin predicado, nombres de
tabla pasados como variable, una constante definida a partir de otra, si el llamador
usa un ``user_key`` opcional, ni los ``INSERT`` (es integridad, no aislamiento).
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

_RAIZ = Path(__file__).resolve().parents[1]

#: Las tablas con columna ``user_key``: ``grep -rn 'sa.Column("user_key"' db/alembic/versions/``.
_TABLAS = (
    "audit_log",
    "notification_reads",
    "pending_digests",
    "saved_filters",
    "watchlist_cpv",
    "watchlist_empresas",
    "watchlist_rules",
    "watchlist_items",
    "user_notifications",
    "user_profiles",
)
_TOCA_TABLA = re.compile(rf'\b(?:FROM|JOIN|UPDATE)\s+"?(?:{"|".join(_TABLAS)})"?\b', re.IGNORECASE)
_PREDICADO = re.compile(r"user_key\s*=", re.IGNORECASE)

_Funcion = ast.FunctionDef | ast.AsyncFunctionDef


def _nodos_propios(nodo: ast.AST) -> Iterator[ast.AST]:
    """Los nodos de ``nodo`` sin bajar a las funciones anidadas, que se miran aparte."""
    for hijo in ast.iter_child_nodes(nodo):
        if not isinstance(hijo, _Funcion):
            yield hijo
            yield from _nodos_propios(hijo)


def _texto(nodo: ast.expr | None) -> str | None:
    """El valor de un literal de cadena; pliega ``+`` y los trozos literales de un f-string."""
    if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
        return nodo.value
    if isinstance(nodo, ast.BinOp) and isinstance(nodo.op, ast.Add):
        izquierda, derecha = _texto(nodo.left), _texto(nodo.right)
        return None if izquierda is None or derecha is None else izquierda + derecha
    if isinstance(nodo, ast.JoinedStr):
        return "".join(_texto(trozo) or "" for trozo in nodo.values)
    return None


def _constantes(cuerpo: list[ast.stmt]) -> dict[str, str]:
    """Las constantes de cadena asignadas en el cuerpo de un módulo, clase o función."""
    encontradas: dict[str, str] = {}
    for sentencia in cuerpo:
        if isinstance(sentencia, ast.Assign | ast.AnnAssign):
            destinos = (
                sentencia.targets if isinstance(sentencia, ast.Assign) else [sentencia.target]
            )
            if (texto := _texto(sentencia.value)) is not None:
                encontradas |= {d.id: texto for d in destinos if isinstance(d, ast.Name)}
    return encontradas


def _funciones(
    nodo: ast.Module | ast.ClassDef | _Funcion,
    prefijo: str = "",
    heredadas: dict[str, str] | None = None,
) -> Iterator[tuple[str, _Funcion, dict[str, str]]]:
    """``(qualname, función, constantes visibles)``; las de la clase tapan a las del módulo."""
    visibles = {**(heredadas or {}), **_constantes(nodo.body)}
    for hijo in ast.iter_child_nodes(nodo):
        if isinstance(hijo, _Funcion):
            yield f"{prefijo}{hijo.name}", hijo, visibles
        if isinstance(hijo, ast.ClassDef | _Funcion):
            yield from _funciones(hijo, f"{prefijo}{hijo.name}.", visibles)


def _sin_predicado(ruta: Path) -> Iterator[str]:
    """``ruta::qualname`` de cada función que toca una tabla de usuario sin ``user_key``."""
    for qualname, funcion, constantes in _funciones(ast.parse(ruta.read_text(encoding="utf-8"))):
        literales, nombres = [], set()
        for nodo in _nodos_propios(funcion):
            if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
                literales.append(nodo.value)
            elif isinstance(nodo, ast.Name):
                nombres.add(nodo.id)
            elif isinstance(nodo, ast.Attribute):
                nombres.add(nodo.attr)
        texto = "\n".join([*literales, *(constantes[n] for n in sorted(nombres & set(constantes)))])
        if _TOCA_TABLA.search(texto) and not _PREDICADO.search(texto):
            yield f"{ruta.relative_to(_RAIZ).as_posix()}::{qualname}"


#: ``__init__.py`` de un repositorio partido en paquete también lleva consultas.
_CAPA_DB = [
    *(f for f in (_RAIZ / "db").glob("*.py") if f.name != "__init__.py"),
    *(
        f
        for f in (_RAIZ / "db/repositories").rglob("*.py")
        if f.name != "__init__.py" or f.parent.parent.name == "repositories"
    ),
]
#: SQL de ``watchlist_rules`` y ``user_notifications`` que vivió fuera de ``db/`` (TID251).
_FUERA_DE_DB = [
    _RAIZ / "services/watchlist_rules.py",
    _RAIZ / "services/notifications.py",
    _RAIZ / "api/routes/watchlist_rules.py",
]

#: Consultas que por diseño no llevan ``user_key``. Solo puede encoger: un hueco de
#: aislamiento se corrige, no se apunta aquí. Ninguna la alcanza una ruta HTTP con
#: identificadores de otro usuario; si eso cambia, la entrada deja de valer.
_BARRIDOS = {
    # Jobs que recorren a todos los usuarios, y las marcas sobre ids de ese barrido.
    "db/repositories/watchlist.py::WatchlistRepository.mark_digests_sent",
    "db/watchlist.py::update_last_notified",
    "db/watchlist_empresas.py::list_all",
    "db/watchlist_empresas.py::update_last_notified",
    "db/repositories/watched_companies.py::WatchedCompanyRepository.list_canonical_nifs",
    "db/repositories/watchlist_rules.py::filas_de_reglas_a_evaluar",
    "db/repositories/watchlist_rules.py::marcar_regla_notificada",
    # El healthcheck cuenta alertas atascadas de toda la instancia: un número, sin identidades.
    "db/repositories/watchlist_rules.py::reglas_sin_evaluar",
    "db/repositories/watchlist.py::WatchlistRepository.digests_sin_enviar",
    # El despachador del outbox lee destinatarios con el id que trae el evento.
    "db/repositories/watchlist_rules.py::fila_de_regla",
    "db/watchlist.py::entradas_por_id",
    "db/events.py::seguidores_de_licitaciones",
    # «¿Este expediente le importa a alguien?»: devuelven un orden o unos ids, no a quién.
    "db/repositories/documentos.py::DocumentosRepository.list_pendientes",
    "db/repositories/documentos.py::DocumentosRepository._por_trocear",
    "db/repositories/documentos.py::DocumentosRepository.retirar_vectores_fuera_de_juego",
    "db/repositories/tender_fact_sheets.py::TenderFactSheetsRepository.list_pending_licitaciones",
    "db/repositories/watchlist_rules.py::filas_de_reglas_activas",
    "db/resumen_pregen.py::licitaciones_seguidas_abiertas",
    "db/repositories/novedades.py::AvisosSeguidosRepository.documentos_nuevos_seguidos",
    "db/repositories/novedades.py::AvisosSeguidosRepository.recursos_seguidos",
    "db/repositories/novedades.py::AvisosSeguidosRepository.recursos_vinculados_tarde",
    # `db/audit.py` recorre enteras las dos cadenas de auditoría y no aparece aquí: el
    # nombre de la tabla le llega en `Cadena.tabla` y este escaneo no lo ve.
    # Rastro de una organización: la frontera es `resource=org:<id>` y el rol owner/admin.
    "db/repositories/audit.py::AuditRepository.list_for_organization",
    # Rastro de administración: la frontera es `require_admin`.
    "db/repositories/audit.py::AuditRepository.list_administracion",
    # «¿Tiene alguna regla esta organización, de quien sea?»: la frontera es la organización.
    "db/repositories/watchlist_rules.py::crear_reglas_por_defecto",
    "db/repositories/organizations.py::OrganizationRepository.para_alerta_por_defecto",
    # Se acotan por `user_id` (ADR-030 fase 3), que es más estricto que la clave.
    "db/repositories/organizations.py::OrganizationRepository._retirar_huellas",
    "db/notifications.py::ultima_visita_ficha",
    "db/repositories/user_profiles.py::list_own_user_profiles",
    "db/repositories/user_profiles.py::delete_own_user_profile",
    # El proveedor de correo dice qué buzón rebotó, y puede ser de reglas de varias personas.
    "db/email_supresion.py::_suprimir",
}


@pytest.mark.parametrize(
    ("ficheros", "permitidas"),
    [(_CAPA_DB, _BARRIDOS), (_FUERA_DE_DB, set())],
    ids=["db", "fuera_de_db"],
)
def test_toda_consulta_a_una_tabla_de_usuario_filtra_por_user_key(
    ficheros: list[Path], permitidas: set[str]
) -> None:
    encontradas = {violacion for fichero in ficheros for violacion in _sin_predicado(fichero)}

    assert not encontradas - permitidas, "consultas sin predicado `user_key`"
    assert not permitidas - encontradas, "excepciones que ya no hacen falta: bórralas"
