#!/usr/bin/env python3
"""¿Puede aplicarse sola esta migración? Solo si es aditiva (ADR-042).

La entrega automática (``.github/workflows/entrega.yml``) aplica una migración
con el código viejo todavía sirviendo, y si el código nuevo sale mal vuelve al
viejo sin deshacer el esquema. Una migración es apta si ese código viejo sigue
funcionando con ella puesta. Aquí se decide eso, y **ante la duda es que no**:
hay una lista de sentencias admitidas y todo lo demás espera a una persona.

Cómo: se ejecuta ``upgrade()`` con un ``op`` que no habla con ninguna base. Las
operaciones de Alembic se renderizan a SQL con su propio modo ``as_sql``; una
consulta (``op.get_bind().execute(...)``) devuelve un valor desconocido, y cada
decisión que dependa de él se explora por las dos ramas, para que un ``DROP``
que solo corre con ciertos datos también se vea. Leer el SQL ``--sql`` de Alembic
no basta: varias migraciones hacen otra cosa en ese modo, y las que consultan la
base ni siquiera corren.

Uso::

    python scripts/clasificar_migracion.py            # la cabeza del repo
    python scripts/clasificar_migracion.py v202 v207  # por prefijo o id entero
    python scripts/clasificar_migracion.py --todas    # el linaje completo

Exit 0 si todas son aditivas, 1 si alguna no lo es. Una migración que necesite un
paso a mano antes del código (un relleno, una operación con ventana) se excluye
declarando ``ENTREGA_AUTOMATICA = False`` en su módulo.
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import io
import re
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


@dataclass(frozen=True, slots=True)
class Veredicto:
    revision: str
    motivos: tuple[str, ...]

    @property
    def aditiva(self) -> bool:
        return not self.motivos


# ── 1. El SQL que emite upgrade(), por todos sus caminos ─────────────────────


class NoEntendida(BaseException):
    """La simulación no puede seguir. ``BaseException``: ningún ``except`` la tapa."""


_MARCA = "«desconocido»"
_MAX_CAMINOS = 256
_MAX_DECISIONES = 40
_MODULOS_ADMITIDOS = {
    "__future__",
    "alembic",
    "collections",
    "datetime",
    "hashlib",
    "logging",
    "re",
    "sqlalchemy",
    "typing",
}


class _Decisor:
    """Repite un prefijo de decisiones y, agotado, contesta ``False``."""

    def __init__(self, prefijo: tuple[bool, ...]) -> None:
        self._prefijo = prefijo
        self.tomadas: list[bool] = []

    def decidir(self) -> bool:
        i = len(self.tomadas)
        if i >= _MAX_DECISIONES:
            raise NoEntendida("un bucle depende de los datos de la base")
        valor = self._prefijo[i] if i < len(self._prefijo) else False
        self.tomadas.append(valor)
        return valor


#: Métodos de un resultado que devuelven el propio resultado, nunca ``None``.
_COLECCIONES = {"all", "fetchall", "fetchmany", "mappings", "scalars", "unique"}


class _Desconocido:
    """Lo que devolvería la base. Todo valor sacado de aquí puede ser ``None``."""

    def __init__(self, decisor: _Decisor) -> None:
        self._d = decisor

    def _valor(self) -> _Desconocido | None:
        return None if self._d.decidir() else _Desconocido(self._d)

    def __getattr__(self, nombre: str) -> Any:
        if nombre.startswith("__"):
            raise AttributeError(nombre)
        if nombre in _COLECCIONES:
            return lambda *a, **k: _Desconocido(self._d)
        if nombre == "rowcount":
            return _Desconocido(self._d)
        return _Metodo(self._d)

    def __getitem__(self, _clave: object) -> _Desconocido | None:
        return self._valor()

    def __iter__(self) -> Iterator[_Desconocido]:
        if self._d.decidir():
            yield _Desconocido(self._d)

    def __bool__(self) -> bool:
        return self._d.decidir()

    def __contains__(self, _x: object) -> bool:
        return self._d.decidir()

    def _comparar(self, _otro: object) -> Any:
        return _Desconocido(self._d)

    __eq__ = __ne__ = __lt__ = __le__ = __gt__ = __ge__ = _comparar
    __hash__ = None  # type: ignore[assignment]  # no sirve de clave: sería adivinar

    def __str__(self) -> str:
        return _MARCA

    __repr__ = __str__

    def __format__(self, _spec: str) -> str:
        return _MARCA


class _Metodo(_Desconocido):
    """Atributo cualquiera: columna de una fila (``fila.x``) o método (``.scalar()``)."""

    def __call__(self, *_a: object, **_k: object) -> _Desconocido | None:
        return self._valor()


class _Conexion:
    """El ``bind`` de mentira: apunta lo que se le pide y contesta desconocido."""

    def __init__(self, dialecto: Any, salida: io.StringIO, decisor: _Decisor) -> None:
        self.dialect = dialecto
        self._salida = salida
        self._d = decisor

    def execute(self, sentencia: Any, *_a: object, **_k: object) -> _Desconocido:
        texto = (
            sentencia
            if isinstance(sentencia, str)
            else str(sentencia.compile(dialect=self.dialect))
        )
        self._salida.write(texto + ";\n")
        return _Desconocido(self._d)

    exec_driver_sql = execute

    def scalar(self, sentencia: Any, *_a: object, **_k: object) -> _Desconocido | None:
        return self.execute(sentencia)._valor()


class _Op:
    """``alembic.op`` que renderiza a SQL en vez de ejecutar."""

    def __init__(self, decisor: _Decisor) -> None:
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        self.salida = io.StringIO()
        contexto = MigrationContext.configure(
            dialect_name="postgresql",
            opts={"as_sql": True, "output_buffer": self.salida, "literal_binds": True},
        )
        self._real = Operations(contexto)
        self._conexion = _Conexion(contexto.dialect, self.salida, decisor)

    def get_bind(self) -> _Conexion:
        return self._conexion

    def get_context(self) -> SimpleNamespace:
        return SimpleNamespace(
            autocommit_block=nullcontext, dialect=self._conexion.dialect, bind=self._conexion
        )

    def __getattr__(self, nombre: str) -> Any:
        return getattr(self._real, nombre)


def _cargar(ruta: Path) -> ModuleType:
    """Una copia propia del módulo: la de Alembic no se toca."""
    spec = importlib.util.spec_from_file_location(f"_clasificar_{ruta.stem}", ruta)
    if spec is None or spec.loader is None:
        raise NoEntendida(f"no se puede cargar {ruta.name}")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _reparos_del_codigo(arbol: ast.Module) -> list[str]:
    """Lo que haría mentir a la simulación, visto en el fuente."""
    reparos: list[str] = []
    for nodo in ast.walk(arbol):
        modulos: list[str] = []
        if isinstance(nodo, ast.Import):
            modulos = [a.name for a in nodo.names]
        elif isinstance(nodo, ast.ImportFrom):
            modulos = [nodo.module or "."]
        reparos += [
            f"importa {m}, que la simulación no conoce"
            for m in modulos
            if m.split(".")[0] not in _MODULOS_ADMITIDOS
        ]
        if isinstance(nodo, ast.Try) and nodo.handlers:
            reparos.append("captura excepciones: qué rama corre depende de la base")
        if isinstance(nodo, ast.Compare):
            for operador, derecha in zip(nodo.ops, nodo.comparators, strict=True):
                es_none = isinstance(derecha, ast.Constant) and derecha.value is None
                if isinstance(operador, ast.Is | ast.IsNot) and not es_none:
                    reparos.append("compara con `is` algo que no es None")
        if isinstance(nodo, ast.Match):
            reparos.append("usa `match`")
    return reparos


def caminos_sql(ruta: Path) -> list[str]:
    """El SQL de ``upgrade()``, una cadena por cada camino que puede tomar."""
    modulo = _cargar(ruta)
    upgrade: Callable[[], None] = modulo.upgrade
    caminos: list[str] = []
    pendientes: list[tuple[bool, ...]] = [()]
    while pendientes:
        if len(caminos) >= _MAX_CAMINOS:
            raise NoEntendida("demasiados caminos posibles")
        prefijo = pendientes.pop()
        decisor = _Decisor(prefijo)
        falso = _Op(decisor)
        modulo.__dict__["op"] = falso
        if "context" in modulo.__dict__:
            modulo.__dict__["context"] = SimpleNamespace(is_offline_mode=lambda: False)
        try:
            upgrade()
        except Exception as exc:
            raise NoEntendida(f"la simulación falla: {type(exc).__name__}: {exc}") from exc
        caminos.append(falso.salida.getvalue())
        for i in range(len(prefijo), len(decisor.tomadas)):
            pendientes.append((*decisor.tomadas[:i], True))
    return caminos


# ── 2. Qué sentencias se admiten ─────────────────────────────────────────────

_LEXICO = re.compile(
    r"""(?P<comentario>--[^\n]*|/\*.*?\*/)
      | (?P<cadena>\b[eE]'(?:[^'\\]|\\.|'')*'|'(?:[^']|'')*'|\$(?P<t>\w*)\$(?P<cuerpo>.*?)\$(?P=t)\$)
      | "(?P<ident>[^"]*)" """,
    re.S | re.X,
)
_ID = r"(?:public\.)?([a-z_][a-z0-9_]*)"
_ANTES_DE_LOCK = re.compile(r"\block_timeout\s*(?:=|\bto\b)\s*\Z", re.I)


def _reemplazo(m: re.Match[str]) -> str:
    if m["comentario"] is not None:
        return " "
    if m["cadena"] is not None:
        if m["cuerpo"] is not None and re.search(r"\bdo\s*$", m.string[: m.start()], re.I):
            return _LEXICO.sub(_reemplazo, m["cuerpo"])
        if _ANTES_DE_LOCK.search(m.string, 0, m.start()):
            return m[0].strip("'")  # el valor decide: `_espera_de_bloqueo` lo lee
        return "§"
    # Un identificador entrecomillado que no es una palabra simple no casará con nada.
    return m["ident"]


_ENVOLTORIO = re.compile(
    r"(?:do )?begin (?=\S)|else |(?:els)?if (?:not )?exists \((select .*?)\) then "
)


def _sin_envoltorio(s: str) -> str:
    """Quita de delante el ``DO $$ BEGIN IF EXISTS (…) THEN`` y deja la sentencia.

    Es la forma en que el repo cierra una tabla nueva (RLS y permisos si existe
    el rol). La condición no se evalúa: lo de dentro se juzga como si corriera
    siempre. Cualquier otra construcción de un bloque se queda y no casa con nada.
    """
    while (m := _ENVOLTORIO.match(s)) and (m[1] is None or _es_lectura(m[1])):
        s = s[m.end() :]
    return s


def partir(sql: str) -> list[str]:
    """Sentencias en minúsculas, sin comentarios y con cada literal hecho ``§``."""
    limpio = _LEXICO.sub(_reemplazo, sql)
    sentencias = (re.sub(r"\s+", " ", s).strip().lower() for s in limpio.split(";"))
    return [_sin_envoltorio(s) for s in sentencias if s]


def _por_comas(texto: str) -> list[str]:
    """Parte por las comas de primer nivel."""
    trozos, nivel, actual = [], 0, ""
    for c in texto:
        nivel += (c == "(") - (c == ")")
        if c == "," and nivel == 0:
            trozos.append(actual.strip())
            actual = ""
        else:
            actual += c
    return [*trozos, actual.strip()]


_INOCUA = re.compile(
    r"begin|commit|end(?: if)?"
    r"|(?:set|reset)(?: local| session)? (?:statement_timeout|work_mem"
    r"|maintenance_work_mem|max_parallel_maintenance_workers"
    r"|idle_in_transaction_session_timeout)(?: ?(?:=|to) ?\S+)?"
    r"|reset lock_timeout"
    rf"|analyze {_ID}"
    r"|comment on .*"
)
_LOCK_TIMEOUT = re.compile(
    r"set(?: local| session)? lock_timeout ?(?:=|to) ?(?:(\d+)(?: ?(ms|s))?|.*)"
)
#: El de migrate.yml (``PGOPTIONS``): más espera encola las lecturas de la API.
_LOCK_MAXIMO_MS = 30_000
_CREA_TABLA = re.compile(rf"create table (?:if not exists )?{_ID} ?\(.*\)")
_CREA_VISTA = re.compile(
    rf"create (?:materialized view(?: if not exists)?|view) {_ID}"
    # Con ella la vista lee con los permisos de quien consulta: es la forma segura.
    r"(?: with \( ?security_invoker ?= ?true ?\))? as (?:\( ?)?select .*"
)
_CREA_INDICE = re.compile(
    rf"create (unique )?index (concurrently )?(?:if not exists )?{_ID} on (?:only )?{_ID}\b.*"
)
_TIRA_INDICE = re.compile(rf"drop index (?:concurrently )?(?:if exists )?{_ID}")
_ALTERA = re.compile(rf"alter table (?:if exists )?(?:only )?{_ID} (.*)")
#: Lo que actúa sobre una tabla: si nació en esta migración, nadie la usa aún.
_SOBRE_TABLA = re.compile(
    rf"(?:alter table (?:only )?{_ID} (?!.*\brename\b).*"  # noqa: S608 -- un patrón, no SQL
    rf"|create (?:unique )?index (?:concurrently )?(?:if not exists )?\w+ on (?:only )?{_ID}\b.*"
    rf"|(?:create|drop) policy (?:if exists )?\w+ on {_ID}\b.*"
    rf"|(?:grant|revoke) [\w, ]+ on (?:table )?{_ID} (?:to|from) .*"
    r"|(?:grant|revoke) [\w, ]+ on sequence (?:public\.)?(\w+)_id_seq (?:to|from) .*"
    rf"|insert into {_ID}\b.*"
    rf"|update (?:only )?{_ID}\b.*"
    rf"|delete from (?:only )?{_ID}\b.*)"
)
#: Una escritura metida dentro de otra sentencia (``WITH x AS (DELETE …)``). Lo que
#: se excluye tras ``update`` es de una FK, un ``ON CONFLICT`` o una política.
_OTRA_ESCRITURA = re.compile(
    r"\b(?:delete from|truncate|insert into|merge into"
    r"|update (?!(?:set|cascade|restrict|no|to|using)\b))"
)

_TIPO = (
    r"(?:text|varchar|character varying|integer|int|bigint|smallint|boolean|bool|real|float"
    r"|double precision|numeric|date|timestamptz|timestamp(?: with(?:out)? time zone)?|jsonb?"
    r"|uuid|bytea|vector|interval)(?: ?\(\d+(?:, ?\d+)?\))?(?:\[\])?"
)
_DEFECTO = rf"(?:§(?: ?:: ?{_TIPO})?|\(?-?\d+(?:\.\d+)?\)?|true|false|now ?\(\)|current_timestamp)"
_COLUMNA = re.compile(
    rf"add (?:column )?(?:if not exists )?(?!constraint\b|primary\b|unique\b|check\b|foreign\b)"
    rf"[a-z_][a-z0-9_]* {_TIPO}((?: (?:not null|null|default {_DEFECTO}))*)"
)
_AJUSTES = re.compile(
    r"(?:re)?set ?\((?:,? ?(?:toast\.)?(?:autovacuum_\w+|fillfactor)(?: ?= ?[\w.§]+)?)+ ?\)"
)

#: Funciones de solo lectura admitidas en un ``SELECT``, más lo que se escribe
#: igual que una llamada sin serlo.
_LLAMADAS_DE_LECTURA = frozenset(
    [
        "to_regclass",
        "to_regtype",
        "count",
        "coalesce",
        "max",
        "min",
        "current_schema",
        "current_schemas",
        "current_setting",
        "format",
        "lower",
        "upper",
        "length",
        "pg_get_indexdef",
        "pg_get_constraintdef",
        "pg_get_viewdef",
        "array_agg",
        "string_agg",
        "unnest",
        "exists",
        "in",
        "any",
        "all",
        "and",
        "or",
        "not",
        "on",
        "where",
        "from",
        "select",
        "as",
        "array",
        "values",
    ]
)
#: Las que además admite lo que se ejecuta al crear una vista o llenar una tabla
#: nueva. Ninguna escribe; ``setval`` o una función propia no están.
_LLAMADAS_DE_CONSULTA = _LLAMADAS_DE_LECTURA | {
    "avg",
    "btrim",
    "chr",
    "conflict",
    "filter",
    "md5",
    "now",
    "nullif",
    "over",
    "regexp_replace",
    "replace",
    "round",
    "row_number",
    "substr",
    "sum",
    "translate",
    "trim",
}
#: Funciones que no fallan con ningún texto. Un índice se recalcula en cada escritura:
#: si su expresión rechaza un valor, el INSERT del código en servicio falla.
_LLAMADAS_DE_INDICE = {
    "btrim",
    "coalesce",
    "length",
    "lower",
    "md5",
    "nullif",
    "regexp_replace",
    "replace",
    "string_to_array",
    "translate",
    "trim",
    "upper",
}
_PARECEN_LLAMADAS = {"and", "in", "include", "not", "or", "where", "with"}
_LLAMADA_INTERIOR = re.compile(r"(?:\b([a-z_][\w.]*) ?)?\(([^()]*)\)")

#: Por qué se para, en el orden en que se busca. Solo cambia el mensaje: lo que
#: no casa con la lista de admitidas se para igual.
_PORQUES: tuple[tuple[str, str], ...] = (
    (r"\bdrop (?:table|column|materialized view|view|schema|type|constraint|not null)\b", "borra"),
    (r"\bdrop\b", "borra"),
    (r"\brename\b", "renombra"),
    (r"^(?:truncate|delete)\b", "borra filas"),
    (r"^update\b", "reescribe filas"),
    (r"\bset not null\b", "exige NOT NULL en una columna que ya existe"),
    (r"\balter column\b.*\btype\b|\bset data type\b", "cambia el tipo de una columna"),
    (r"^insert\b", "escribe filas en una tabla que ya existe"),
    (r"^do\b", "bloque DO: no se analiza lo que hace"),
    (r"^create (?:or replace )?(?:function|trigger|rule)\b", "cambia el comportamiento de la base"),
)


def _es_lectura(s: str) -> bool:
    if not s.startswith("select ") or re.search(
        r"\b(?:into|for (?:no key )?(?:update|share))\b", s
    ):
        return False
    if _OTRA_ESCRITURA.search(s):
        return False
    return _llamadas(s) <= _LLAMADAS_DE_LECTURA


def _llamadas(s: str) -> set[str]:
    """Las funciones que llama, más las palabras que se escriben igual (``in (``)."""
    return set(re.findall(r"([a-z_][\w.]*) ?\(", s))


def _espera_de_bloqueo(m: re.Match[str]) -> str | None:
    """Reparo a un ``SET lock_timeout``: 0 es esperar sin límite."""
    ms = int(m[1] or 0) * (1000 if m[2] == "s" else 1)
    return None if 0 < ms <= _LOCK_MAXIMO_MS else "un lock_timeout que no está entre 1 ms y 30 s"


def _indice_que_puede_fallar(definicion: str) -> bool:
    """Si lo que va tras ``ON tabla`` calcula algo que un valor puede hacer fallar.

    Se admiten columnas, comparaciones y ``_LLAMADAS_DE_INDICE``. Nada de
    aritmética (``1/importe``), casts salvo a texto, ni otras funciones:
    ``to_tsvector`` rechaza un texto largo y una propia puede hacer cualquier cosa.
    """
    # shortcut: no mide el tamaño: un btree sobre un texto de más de 2,7 kB también
    # rechaza el INSERT. Mirar el tipo de la columna si algún día pasa.
    s = re.sub(r"^ using \w+", "", re.sub(r":: ?text\b", "", definicion))
    if re.search(r"[^\w\s(),.=<>§]", s):
        return True
    while m := _LLAMADA_INTERIOR.search(s):
        if m[1] and m[1] not in _LLAMADAS_DE_INDICE | _PARECEN_LLAMADAS:
            return True
        # Un patrón que sale de una columna puede no ser una expresión regular válida.
        if m[1] == "regexp_replace" and set(_por_comas(m[2])[1:]) != {"§"}:
            return True
        s = f"{s[: m.start()]} _ {s[m.end() :]}"
    return False


def _reparo_de_accion(accion: str) -> str | None:
    """Una acción de ``ALTER TABLE`` sobre una tabla que ya está en uso."""
    if _AJUSTES.fullmatch(accion):
        return None
    if columna := _COLUMNA.fullmatch(accion):
        if "not null" in columna[1] and "default" not in columna[1]:
            return "añade una columna NOT NULL sin default"
        return None
    return _porque(accion)


def _porque(s: str) -> str:
    for patron, texto in _PORQUES:
        if re.search(patron, s):
            return texto
    return "no está entre las sentencias admitidas"


def _reparo(s: str, nuevas: set[str], recreados: set[str]) -> str | None:
    """Por qué la sentencia no puede aplicarse sola, o ``None`` si puede."""
    if any(c in s for c in ("'", '"', "/*", "*/", _MARCA)):
        return "no se puede leer entera"
    if _INOCUA.fullmatch(s) or _es_lectura(s):
        return None
    if espera := _LOCK_TIMEOUT.fullmatch(s):
        return _espera_de_bloqueo(espera)
    if vista := _CREA_VISTA.fullmatch(s):
        # Solo el cuerpo: en la cabecera, `with (security_invoker…)` no llama a nada.
        if not _llamadas(s.split(" as ", 1)[1]) <= _LLAMADAS_DE_CONSULTA:
            return "llama a una función que no está entre las de solo lectura"
        return None if vista[1] in nuevas else "crea algo que una migración anterior ya nombra"
    if creada := _CREA_TABLA.fullmatch(s):
        return None if creada[1] in nuevas else "crea algo que una migración anterior ya nombra"
    if sobre := _SOBRE_TABLA.fullmatch(s):
        verbo_quitado = s.split(" ", 2)[2]
        if next(g for g in sobre.groups() if g) in nuevas and not _OTRA_ESCRITURA.search(
            verbo_quitado
        ):
            llena = re.match(rf"(?:insert into|update(?: only)?|delete from(?: only)?) {_ID}", s)
            if llena and not _llamadas(s[llena.end() :]) <= _LLAMADAS_DE_CONSULTA:
                return "llama a una función que no está entre las de solo lectura"
            return None
    if indice := _CREA_INDICE.fullmatch(s):
        if indice[1]:
            return "un índice único puede rechazar lo que escribe el código en servicio"
        if _indice_que_puede_fallar(s[indice.end(4) :]):
            return "un índice cuya expresión puede fallar rechaza lo que se escribe"
        return None if indice[2] else "un índice sin CONCURRENTLY bloquea las escrituras"
    if tirado := _TIRA_INDICE.fullmatch(s):
        return None if tirado[1] in recreados else "borra un índice"
    if alterada := _ALTERA.fullmatch(s):
        reparos = [r for a in _por_comas(alterada[2]) if (r := _reparo_de_accion(a))]
        return reparos[0] if reparos else None
    return _porque(s)


@lru_cache(maxsize=256)
def _fue_unico(indice: str, texto_anterior: str) -> bool:
    patron = rf"unique index[^;]{{0,80}}\b{indice}\b|\b{indice}\b[^)]{{0,200}}unique\s*=\s*true"
    return re.search(patron, texto_anterior, re.I) is not None


def tablas_nuevas(sentencias: Sequence[str], texto_anterior: str) -> set[str]:
    """Las que crean estas sentencias y ninguna migración previa nombra."""
    creadas = {
        m[1] for s in sentencias if (m := _CREA_TABLA.fullmatch(s) or _CREA_VISTA.fullmatch(s))
    }
    return {n for n in creadas if not re.search(rf"\b{n}\b", texto_anterior, re.I)}


def sentencias_con_reparo(sql: str, texto_anterior: str = "") -> list[tuple[str, str]]:
    """``(motivo, sentencia)`` de lo que no puede aplicarse solo; vacío si todo puede.

    ``texto_anterior`` es el fuente de las migraciones previas: una tabla que
    nombran no se da por nueva aunque se cree con ``IF NOT EXISTS``.
    """
    sentencias = partir(sql)
    nuevas = tablas_nuevas(sentencias, texto_anterior)
    con_reparo = []
    for i, s in enumerate(sentencias):
        # Reparar un índice a medias: se tira y se vuelve a crear con el mismo nombre.
        # No vale si fue único: un ON CONFLICT del código en servicio puede apoyarse en él.
        recreados = {
            m[3]
            for x in sentencias[i + 1 :]
            if (tirado := _TIRA_INDICE.fullmatch(s))
            and (m := _CREA_INDICE.fullmatch(x))
            and m[3] == tirado[1]
            and not _fue_unico(m[3], texto_anterior)
        }
        if reparo := _reparo(s, nuevas, recreados):
            con_reparo.append((reparo, s))
    return con_reparo


def clasificar_sql(sql: str, texto_anterior: str = "") -> list[str]:
    """Motivos por los que ese SQL no puede aplicarse solo; vacío si puede."""
    return [f"{reparo}: {s[:120]}" for reparo, s in sentencias_con_reparo(sql, texto_anterior)]


def consulta_de_recuento(sql: str) -> bool:
    """Si es un único ``SELECT COUNT(…)`` que no puede escribir nada."""
    sentencias = partir(sql)
    return (
        len(sentencias) == 1
        and re.match(r"select count ?\(", sentencias[0]) is not None
        and not re.search(r"\b(?:into|for (?:no key )?(?:update|share))\b", sentencias[0])
        and not re.search(r"['\"]|/\*", sentencias[0])
        and not _OTRA_ESCRITURA.search(sentencias[0])
        and _llamadas(sentencias[0]) <= _LLAMADAS_DE_CONSULTA
    )


# ── 3. Una revisión del repo ─────────────────────────────────────────────────


def clasificar(revision: str, ruta: Path, anteriores: Sequence[Path] = ()) -> Veredicto:
    """Veredicto de una migración. Nunca lanza: lo que no se entiende no es aditivo."""
    fuente = ruta.read_text(encoding="utf-8")
    arbol = ast.parse(fuente)
    if re.search(r"^ENTREGA_AUTOMATICA\b.*=\s*False\b", fuente, re.M):
        return Veredicto(revision, ("declara ENTREGA_AUTOMATICA = False",))
    reparos = _reparos_del_codigo(arbol)
    if not reparos:
        texto_anterior = "\n".join(a.read_text(encoding="utf-8") for a in anteriores)
        try:
            for camino in caminos_sql(ruta):
                reparos += clasificar_sql(camino, texto_anterior)
        except NoEntendida as exc:
            reparos.append(str(exc))
    return Veredicto(revision, tuple(dict.fromkeys(reparos)))


def clasificar_revisiones(
    revisiones: Sequence[str],
    grafo: Mapping[str, tuple[str, ...]],
    rutas: Mapping[str, str],
    raiz: Path = _REPO_ROOT,
) -> list[Veredicto]:
    """Veredictos en el orden dado, cada uno contra sus antecesoras."""
    return [
        clasificar(r, raiz / rutas[r], [raiz / rutas[a] for a in antecesoras(r, grafo)])
        for r in revisiones
    ]


def antecesoras(revision: str, grafo: Mapping[str, tuple[str, ...]]) -> set[str]:
    vistas: set[str] = set()
    pila = list(grafo[revision])
    while pila:
        rev = pila.pop()
        if rev not in vistas:
            vistas.add(rev)
            pila.extend(grafo[rev])
    return vistas


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("revisiones", nargs="*", help="ids o prefijos (v207); sin nada, la cabeza")
    parser.add_argument("--todas", action="store_true", help="el linaje completo")
    args = parser.parse_args(argv)

    from db import schema_revision
    from scheduler.generacion_compatible import grafo_del_repo

    grafo, rutas = grafo_del_repo()
    if args.todas:
        elegidas = list(reversed(list(grafo)))
    elif args.revisiones:
        elegidas = []
        for pedida in args.revisiones:
            casan = [r for r in grafo if r == pedida or r.startswith(f"{pedida}_")]
            if len(casan) != 1:
                parser.error(f"{pedida!r} nombra {len(casan)} revisiones")
            elegidas += casan
    else:
        elegidas = list(schema_revision.revisiones_repo()[0])

    veredictos = clasificar_revisiones(elegidas, grafo, rutas)
    for v in veredictos:
        print(f"{'aditiva  ' if v.aditiva else 'A MANO   '} {v.revision}")
        for motivo in v.motivos:
            print(f"            - {motivo}")
    aditivas = sum(v.aditiva for v in veredictos)
    print(f"{aditivas} de {len(veredictos)} pueden aplicarse solas.")
    return 0 if aditivas == len(veredictos) else 1


if __name__ == "__main__":
    sys.exit(main())
