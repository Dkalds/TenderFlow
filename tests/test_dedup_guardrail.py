"""Guardrail: el dedupe cross-fuente en las queries analíticas.

El dedupe (``services/dedupe.py``) marca como ``confirmed`` las licitaciones
repetidas entre fuentes. Una consulta de competencia o ML que agregue sobre
``licitaciones`` o ``adjudicaciones`` sin excluirlas infla en silencio cuota de
mercado, HHI, renovaciones y datasets de entrenamiento (ADR-009).

Se comprueba por función: si su código hace ``FROM/JOIN`` de esas tablas, tiene
que usar también ``exclude_duplicados_sql`` o una guarda equivalente
(:func:`_module_guard_names`), o estar en ``_ALLOWLIST`` con su motivo. Se lee el
AST y no el texto: docstrings y comentarios ni guardan una query ni la crean.

El listado paginado del API sigue otra regla, la de presentación de ADR-026
(``tests/test_listado_esconde_duplicados.py``). Por eso los ficheros de ``db/`` se
escanean uno a uno y no el directorio: el CRUD llenaría ``_ALLOWLIST``.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

_SCANNED_DIRS = ("services/competitive", "services/ml")

# Módulos de ``db/`` con SQL analítico migrado desde ``services/`` (ADR-022). Uno
# nuevo se añade aquí en el mismo cambio que lo crea: si no, sale del escáner.
_SCANNED_FILES = (
    "db/repositories/renovaciones.py",
    "db/repositories/bajas.py",
    "db/repositories/adjudicaciones.py",
    "db/repositories/ml_dataset.py",
    "db/repositories/mercado.py",
    "db/repositories/predicciones.py",
)

# ``\b`` tras el nombre descarta ``licitaciones_duplicados``, ``licitaciones_history``…
_TABLE_REF = re.compile(
    r"\b(?:FROM|JOIN)\s+(?:licitaciones|adjudicaciones)\b",
    re.IGNORECASE,
)

_GUARD_CALL = "exclude_duplicados_sql"
#: Reconoce la subconsulta de dedupe escrita a mano.
_GUARD_TABLE = "licitaciones_duplicados"

# "modulo.funcion" -> motivo. Solo puede encoger.
_ALLOWLIST: dict[str, str] = {
    "adjudicaciones.list_paginated": (
        "CRUD del API: lista las filas tal como están en la fuente, no agrega nada."
    ),
    "adjudicaciones.list_for_licitacion": (
        "CRUD del API sobre un expediente ya elegido. Si se marca como duplicado "
        "después de abrirse como pursuit, su ficha perdería los adjudicatarios."
    ),
    "adjudicaciones.completitud_por_fuente": (
        "Mide qué trae cada fuente, no qué contratos hay: una fila duplicada sigue "
        "siendo una fila que esa fuente publicó con o sin el dato."
    ),
    "ml_dataset.filas_pendientes_ml_tecnologias": (
        "Población de puntuación por fila: una duplicada sin puntuar mostraría el "
        "resumen vacío en su ficha. La dedupe se aplica al agregar, no al etiquetar."
    ),
    "ml_dataset.guardar_scores_tecnologia": (
        "Escritura: el EXISTS solo comprueba que la licitación siga existiendo. "
        "Escribe las filas que filas_pendientes_ml_tecnologias seleccionó."
    ),
    "predicciones.purgar_cerradas": (
        "Purga: un expediente duplicado también tiene que perder su fila vieja, o "
        "quedaría para siempre en la tabla que la señal de margen carga entera."
    ),
    "predicciones.purgar_sin_adjudicar": "Purga gemela de purgar_cerradas: mismo motivo.",
}

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _scanned_paths() -> list[Path]:
    paths = [
        p
        for rel_dir in _SCANNED_DIRS
        for p in sorted((_REPO_ROOT / rel_dir).rglob("*.py"))
        if p.name != "__init__.py"
    ]
    for rel_file in _SCANNED_FILES:
        path = _REPO_ROOT / rel_file
        # Un módulo renombrado dejaría de escanearse en silencio.
        assert path.is_file(), f"_SCANNED_FILES apunta a un fichero inexistente: {rel_file}"
        paths.append(path)
    return paths


@dataclass(frozen=True)
class _Codigo:
    """Lo que un nodo del AST usa como código, sin su prosa.

    ``nombres`` son los identificadores (``Name`` o atributo), comparados enteros;
    ``literales``, sus cadenas, también las partes fijas de un f-string. Un mensaje
    de log que escriba ``licitaciones_duplicados`` contaría como guarda: es el falso
    negativo conocido.
    """

    nombres: frozenset[str]
    literales: tuple[str, ...]

    def consulta_tablas_canonicas(self) -> bool:
        return any(_TABLE_REF.search(literal) for literal in self.literales)

    def excluye_duplicados(self) -> bool:
        """Usa el helper canónico o escribe la subconsulta de dedupe a mano."""
        return _GUARD_CALL in self.nombres or any(
            _GUARD_TABLE in literal for literal in self.literales
        )


def _codigo(nodo: ast.AST) -> _Codigo:
    """Identificadores y literales de ``nodo``. Prosa es toda cadena usada como sentencia."""
    prosa = {id(s.value) for s in ast.walk(nodo) if isinstance(s, ast.Expr)}
    nombres: set[str] = set()
    literales: list[str] = []
    for hijo in ast.walk(nodo):
        if isinstance(hijo, ast.Name):
            nombres.add(hijo.id)
        elif isinstance(hijo, ast.Attribute):
            nombres.add(hijo.attr)
        elif (
            isinstance(hijo, ast.Constant) and isinstance(hijo.value, str) and id(hijo) not in prosa
        ):
            literales.append(hijo.value)
    return _Codigo(frozenset(nombres), tuple(literales))


def _module_guard_names(tree: ast.Module) -> set[str]:
    """Nombres del módulo que, al referenciarse, ya aportan el dedupe.

    Constantes cuyo valor es la cláusula o sale de ``exclude_duplicados_sql(...)``
    (``ml_dataset._NO_DUPLICADOS``), y funciones auxiliares que la llevan sembrada
    (``adjudicaciones._adj_filter_conditions``). Quien llame a un helper así por otro
    motivo también pasa: el fallo que importa es la query nueva escrita a mano.
    """
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and _codigo(node.value).excluye_duplicados():
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif (
            isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and _codigo(node).excluye_duplicados()
        ):
            names.add(node.name)
    return names


@dataclass(frozen=True)
class _Funcion:
    qualname: str
    fichero: str
    codigo: _Codigo
    guard_names: frozenset[str]


def _funciones(source: str, *, module: str, fichero: str) -> list[_Funcion]:
    """Todas las funciones de un módulo, anidadas y métodos incluidos."""
    tree = ast.parse(source, filename=fichero)
    guard_names = frozenset(_module_guard_names(tree))
    return [
        _Funcion(f"{module}.{node.name}", fichero, _codigo(node), guard_names)
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    ]


def _iter_functions() -> list[_Funcion]:
    return [
        funcion
        for path in _scanned_paths()
        for funcion in _funciones(
            path.read_text(encoding="utf-8"), module=path.stem, fichero=str(path)
        )
    ]


def _is_guarded(funcion: _Funcion) -> bool:
    return funcion.codigo.excluye_duplicados() or not funcion.guard_names.isdisjoint(
        funcion.codigo.nombres
    )


def _violaciones(funciones: list[_Funcion]) -> list[str]:
    return [
        f"{funcion.qualname}  ({funcion.fichero})"
        for funcion in funciones
        if funcion.qualname not in _ALLOWLIST
        and funcion.codigo.consulta_tablas_canonicas()
        and not _is_guarded(funcion)
    ]


def test_analytical_queries_exclude_duplicados() -> None:
    funcs = _iter_functions()
    # Si el escáner no encuentra nada, el verde sería falso.
    assert len(funcs) > 10, f"Escáner solo encontró {len(funcs)} funciones; ¿paths mal?"
    assert any(funcion.codigo.consulta_tablas_canonicas() for funcion in funcs), (
        "Ninguna función referencia licitaciones/adjudicaciones; regex o paths rotos."
    )

    violations = _violaciones(funcs)
    assert not violations, (
        "Funciones que consultan licitaciones/adjudicaciones sin "
        f"{_GUARD_CALL}() (riesgo de inflar métricas competitivas/ML):\n  "
        + "\n  ".join(violations)
        + "\n\nAñadí `AND {exclude_duplicados_sql()}` a la query, o declará la "
        "función en _ALLOWLIST con justificación si NO debe deduplicar."
    )


#: ``ranking`` y las ``con_*`` deduplican en código; las ``denominador*`` consultan sin
#: dedupe y solo lo mencionan en prosa; ``explica_sin_consultar`` no consulta.
_MODULO_DE_PRUEBA = '''
"""Deduplica con exclude_duplicados_sql() contra licitaciones_duplicados."""

from db.sql_fragments import exclude_duplicados_sql

_NO_DUPLICADOS = exclude_duplicados_sql("a.licitacion_id")


def _filtro_con_dedupe():
    return f"a.importe_adjudicado > 0 AND {exclude_duplicados_sql()}"


def _filtro_sin_dedupe():
    """Importe positivo; exclude_duplicados_sql() y licitaciones_duplicados, aparte."""
    return "a.importe_adjudicado > 0"


def ranking():
    return f"SELECT 1 FROM adjudicaciones a WHERE {exclude_duplicados_sql()}"


def con_constante():
    return f"SELECT 1 FROM adjudicaciones a WHERE {_NO_DUPLICADOS}"


def con_subconsulta_escrita():
    return (
        "SELECT 1 FROM licitaciones l WHERE l.id_externo NOT IN "
        "(SELECT licitacion_id FROM licitaciones_duplicados)"
    )


def con_helper():
    return f"SELECT 1 FROM adjudicaciones a WHERE {_filtro_con_dedupe()}"


def denominador():
    """Mismo alcance que :func:`ranking`: sin duplicados (exclude_duplicados_sql)."""
    return "SELECT COUNT(*) FROM adjudicaciones a"


def denominador_tabla_en_docstring():
    """Sin las filas de ``licitaciones_duplicados`` confirmadas."""
    return "SELECT COUNT(*) FROM adjudicaciones a"


def denominador_comentado():
    # Sin duplicados, como ranking(): _NO_DUPLICADOS / licitaciones_duplicados.
    return "SELECT COUNT(*) FROM licitaciones l"


def denominador_con_helper_en_prosa():
    return f"SELECT COUNT(*) FROM adjudicaciones a WHERE {_filtro_sin_dedupe()}"


def explica_sin_consultar():
    """Resume lo que ranking() hace FROM adjudicaciones, sin tocar la BD."""
    return None
'''


def test_la_prosa_no_cuenta_como_guarda() -> None:
    """Ni docstrings ni comentarios guardan una query, ni la convierten en query."""
    funciones = _funciones(_MODULO_DE_PRUEBA, module="prueba", fichero="<prueba>")

    guard_names = funciones[0].guard_names
    assert {"_NO_DUPLICADOS", "_filtro_con_dedupe"} <= guard_names
    assert "_filtro_sin_dedupe" not in guard_names
    assert {f.qualname for f in funciones if _is_guarded(f)} >= {
        "prueba.ranking",
        "prueba.con_constante",
        "prueba.con_subconsulta_escrita",
        "prueba.con_helper",
    }
    assert sorted(_violaciones(funciones)) == [
        "prueba.denominador  (<prueba>)",
        "prueba.denominador_comentado  (<prueba>)",
        "prueba.denominador_con_helper_en_prosa  (<prueba>)",
        "prueba.denominador_tabla_en_docstring  (<prueba>)",
    ]


def test_ninguna_excepcion_esta_pendiente_de_auditar() -> None:
    pendientes = [k for k, v in _ALLOWLIST.items() if v.startswith("PENDIENTE DE AUDITAR")]
    assert pendientes == [], "Audita la query en vez de declararla pendiente."


@pytest.mark.parametrize(
    ("modulo", "guardas"),
    # Se repiten a propósito y no se leen de `_SCANNED_FILES`: quitar uno obliga a tocar
    # dos sitios. Si el detector dejara de ver su guarda, sus consultas acabarían en
    # `_ALLOWLIST` por error.
    [
        ("renovaciones", set()),
        ("adjudicaciones", {"_adj_filter_conditions"}),
        ("ml_dataset", {"_NO_DUPLICADOS"}),
        ("mercado", {"alcance_sql", "_exigir_dedupe"}),
    ],
)
def test_guardrail_cubre_el_sql_migrado_a_db(modulo: str, guardas: set[str]) -> None:
    fichero = _REPO_ROOT / f"db/repositories/{modulo}.py"
    assert fichero in _scanned_paths(), "mover SQL a db/ no puede sacarlo del escáner"
    assert guardas <= _module_guard_names(ast.parse(fichero.read_text(encoding="utf-8"))), (
        "La guarda ya no aporta el dedupe: o se le quitó la cláusula, o el detector no la ve."
    )


# Segundo escáner: que nadie reescriba a mano los fragmentos con definición canónica.
# Dos copias del mismo predicado no fallan nunca de forma visible y divergen en silencio.

#: ``tests/`` queda fuera a propósito: un test puede querer el literal.
_PAQUETES_PRODUCCION = (
    "api",
    "db",
    "observability",
    "scheduler",
    "scraper",
    "services",
    "shared",
)

#: Las definiciones canónicas y el SQL que ya corrió contra producción (append-only).
_EXENTOS = (
    "db/sql_fragments.py",
    "db/alembic/versions/",
    "shared/dates.py",
    "shared/numeric.py",
)

#: Categoría -> (patrón, remedio).
_LITERALES_PROHIBIDOS: dict[str, tuple[str, str]] = {
    # Una variante deja de servirse por el índice parcial de ``v84``.
    "universo": (
        r"COALESCE\(\s*(?:\w+\.)?analysis_universe",
        "db.sql_fragments.technology_observed_sql() (estrecho, el que sirve el "
        "índice parcial de v84) o universo_tecnologico_sql() (ancho, el de la "
        "superficie pública)",
    ),
    "duplicados": (
        r"FROM\s+licitaciones_duplicados\s+WHERE\s+status",
        "db.sql_fragments.exclude_duplicados_sql(col)",
    ),
    # El resumen tecnológico tiene un solo escritor, el trigger de ``v136``. La ventana
    # se corta en ``WHERE`` y en 300 caracteres para no casar una mención posterior.
    "tecnologia": (
        r"UPDATE\s+licitaciones(?:\s+(?:AS\s+)?\w+)?\s+SET\b"
        r"(?:(?!\bWHERE\b)[^;]){0,300}?"
        r"\b(?:tecnologia|ml_tecnologias|ml_tech_principal)\s*=",
        "filas en licitacion_tecnologia_score (el trigger de v136 deriva "
        "ml_tecnologias/ml_tech_principal/ml_proba_max); `tecnologia` solo la "
        "escribe el upsert de ingesta",
    ),
    # Cada copia aceptaba formatos distintos: el mismo contrato entraba en una
    # pantalla y desaparecía de otra.
    "fecha": (
        r"\bdate\.fromisoformat\([^\n]*\[:10\]\)",
        "shared.dates.a_fecha(valor), que devuelve None si no se entiende",
    ),
    "cifra": (
        r":,\.(?:\d|\{\w+\})f\}",
        "shared.numeric.formatear_euros(valor) o formatear_numero(valor)",
    ),
}


def _ficheros_de_produccion() -> dict[str, str]:
    """``ruta relativa -> texto`` de los paquetes de producción, menos los exentos."""
    ficheros: dict[str, str] = {}
    for paquete in _PAQUETES_PRODUCCION:
        raiz = _REPO_ROOT / paquete
        assert raiz.is_dir(), f"_PAQUETES_PRODUCCION apunta a un directorio inexistente: {paquete}"
        for path in sorted(raiz.rglob("*.py")):
            relativo = path.relative_to(_REPO_ROOT).as_posix()
            if not relativo.startswith(_EXENTOS):
                ficheros[relativo] = path.read_text(encoding="utf-8")
    return ficheros


def test_los_fragmentos_compartidos_no_se_reescriben_a_mano() -> None:
    ficheros = _ficheros_de_produccion()
    assert len(ficheros) > 100, f"solo {len(ficheros)} ficheros escaneados; ¿paths mal?"
    assert "db/sql_fragments.py" not in ficheros

    hallazgos = [
        f"{relativo}:{texto.count(chr(10), 0, match.start()) + 1}  [{nombre}] usá {remedio}"
        for relativo, texto in ficheros.items()
        for nombre, (patron, remedio) in _LITERALES_PROHIBIDOS.items()
        for match in re.finditer(patron, texto)
    ]
    assert not hallazgos, "Copias literales de un fragmento canónico:\n  " + "\n  ".join(hallazgos)


@pytest.mark.parametrize(
    ("texto", "casa"),
    [
        ('"UPDATE licitaciones SET "\n"ml_tecnologias = %s, "\n"ml_proba_max = %s, "', True),
        ('"UPDATE licitaciones SET ml_tecnologias = %s, ml_proba_max = %s, "', True),
        ("UPDATE licitaciones l SET ml_tech_principal = 'SAP'", True),
        ("UPDATE licitaciones SET tecnologia = %s WHERE id_externo = %s", True),
        # La marca de «puntuada sin filas» y columnas ajenas no son el resumen.
        ("UPDATE licitaciones SET ml_proba_max = %s WHERE id_externo = %s", False),
        ("UPDATE licitaciones SET estado = 'ADJ' WHERE tecnologia = 'SAP'", False),
        ("UPDATE licitaciones SET analysis_universe = %s WHERE ml_tecnologias = %s", False),
    ],
)
def test_la_categoria_tecnologia_caza_los_productores_cortados(texto: str, casa: bool) -> None:
    patron, _remedio = _LITERALES_PROHIBIDOS["tecnologia"]
    assert bool(re.search(patron, texto)) is casa


@pytest.mark.parametrize(
    ("nombre", "fichero"),
    [
        ("universo", "db/sql_fragments.py"),
        ("duplicados", "db/sql_fragments.py"),
        ("tecnologia", "db/alembic/versions/v136_tecnologia_verdad_unica.py"),
        ("fecha", "shared/dates.py"),
        ("cifra", "shared/numeric.py"),
    ],
)
def test_cada_patron_sigue_casando_con_su_definicion_canonica(nombre: str, fichero: str) -> None:
    """Si cambiara la grafía del fragmento, el escáner quedaría muerto sin avisar."""
    canonico = (_REPO_ROOT / fichero).read_text(encoding="utf-8")
    assert re.search(_LITERALES_PROHIBIDOS[nombre][0], canonico)
