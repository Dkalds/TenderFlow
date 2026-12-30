"""Ratchet TID251: la whitelist de ``pyproject.toml`` solo puede ENCOGER.

Por qué existe este test
-----------------------
ADR-022 y AGENTS.md §3.10 dicen que todo el SQL vive en ``db/``, y ruff lo
impone con ``TID251`` (``banned-api`` sobre ``connect``/``connect_read``). La
deuda legacy se aparca en una whitelist de ``per-file-ignores`` que, por
contrato, **solo se puede recortar**.

Hasta 2026-09-03 esa dirección era prosa: un comentario en ``pyproject.toml``.
Nada la ejecutaba. ``scripts/gen_status.py`` *publica* el tamaño en
``docs/STATUS.md`` y CI verifica que el documento está sincronizado, pero
sincronizado no es lo mismo que decreciente: quien añadiese una entrada nueva y
regenerase ``STATUS.md`` en el mismo commit pasaba el tablero en verde. El único
guardián era la revisión humana, y una whitelist con 28 líneas es exactamente el
sitio donde una línea nueva no se ve.

Lo que se congela aquí es el número MEDIDO el 2026-09-03 —28 entradas, tras
liberar las cuatro rutas de ``api/routes/``— con la regla de que solo puede
bajar. Bajar el tope es parte de cerrar cada ola; subirlo requiere cambiar este
test, que es justo la conversación que la revisión necesita tener.

El escaneo de SQL de la segunda mitad cubre lo que ruff NO ve: ``TID251``
prohíbe *abrir la conexión*, no *escribir la query*. Una ruta que construyese el
literal y se lo pasara a un helper de ``db/`` pasaría ruff sin problema y sería
la misma regresión de capas.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_PYPROJECT = _REPO_ROOT / "pyproject.toml"

#: Tamaño MEDIDO de la whitelist. **Solo puede bajar.** Venía de 32; bajó a 28
#: el 2026-09-03 al sacar `api/routes/` (empresas, eventos, exports,
#: watchlist_rules) y a 26 el 2026-09-16 al sacar
#: `scheduler/kpi_precompute.py` y `services/competitive/mercado.py`, y a 25 el
#: 2026-09-24 al sacar `services/ml/scoring.py`, y a 22 el 2026-09-28 al
#: borrar tres scripts de un solo uso (`dedupe_licitaciones`,
#: `fix_dates_adjudicaciones`, `retrain`), y a 19 el 2026-10-23 al sacar
#: `services/notifications.py` y `services/watchlist_rules.py` (su SQL bajó a
#: `db/`) y el fósil `services/ml/tech_classifier.py`, que solo nombraba
#: `connect()` en un docstring, y a 18 el 2026-10-25 al borrar `medir_solape`,
#: lo último que abría conexión en `services/dedupe.py`, y a 12 el mismo
#: 2026-10-25 al bajar a `db/` el SQL de `services/resoluciones.py`,
#: `services/deadline_reminders.py`, `services/competitive/renovaciones.py`,
#: `scheduler/competitor_alerts.py`, `scheduler/retention.py` y
#: `scripts/rotate_api_keys.py`, y a 9 el 2026-11-04 al bajar a `db/` el de
#: `services/competitive/bajas.py`, `scheduler/watchlist_rules_alerts.py` y
#: `scheduler/aggregates_precompute.py`, y a 8 el 2026-11-05 con los agregados de
#: baja de `services/analytics/scoring_signals.py` (→ `db/repositories/bajas.py`),
#: y a 7 el 2026-11-14 al sacar `services/entity_resolution.py`, que abre la
#: transacción de su lote con `db.empresas.en_transaccion`, y a 6 el 2026-11-16
#: al sacar `services/contract_events.py` (su SQL, a `db/contrato_eventos.py`),
#: y a 2 el 2026-11-18 al sacar los cuatro de `scheduler/` (`anomaly_alerts`,
#: `concept_drift`, `drift_report` → `db/monitorizacion.py` y
#: `FeedbackRepository.revision_ti_desde`; `healthcheck` → `db/healthcheck.py`),
#: y a 0 el 2026-11-19 al sacar los dos sembradores (`scraper/seed_negatives.py`
#: y `scripts/seed_dev.py` → `db/semillas.py`): ya no queda SQL fuera de `db/`.
MAX_ENTRADAS_WHITELIST = 0

#: Las cuatro rutas liberadas en esta ola. Su SQL vive ahora en
#: ``db/repositories/{empresas,licitaciones,watchlist,watchlist_rules}.py``.
#: Se listan por nombre —y no se escanea ``api/routes/`` entero— porque el
#: propósito es fijar ESTA liberación: si mañana otra ruta nace con SQL, quien
#: la denuncia es ruff, no este test.
_RUTAS_LIBERADAS = (
    "api/routes/empresas.py",
    "api/routes/eventos.py",
    "api/routes/exports.py",
    "api/routes/_exports_calendario.py",
    "api/routes/_exports_comun.py",
    "api/routes/_exports_tablero.py",
    "api/routes/watchlist_rules.py",
)

# SQL de verdad, no menciones a verbos HTTP. `exports.py` documenta en su
# docstring el retirado ``DELETE /exports/{id}``: un patrón que buscase la
# palabra `DELETE` suelta lo denunciaría y el test moriría de falsos positivos.
_SQL = re.compile(
    r"\bSELECT\b[\s\S]*?\bFROM\b"
    r"|\bINSERT\s+INTO\b"
    r"|\bUPDATE\s+\w+\s+SET\b"
    r"|\bDELETE\s+FROM\b",
    re.IGNORECASE,
)

# Aperturas de conexión prohibidas fuera de `db/` (las mismas cuatro rutas que
# `[tool.ruff.lint.flake8-tidy-imports.banned-api]`).
_CONNECT = {"connect", "connect_read"}


def _bloque_ratchet() -> str:
    texto = _PYPROJECT.read_text(encoding="utf-8")
    bloque = re.search(r"# ── RATCHET TID251.*?# ── fin RATCHET TID251 ──", texto, re.DOTALL)
    assert bloque is not None, "Desapareció el bloque RATCHET TID251 de pyproject.toml"
    return bloque.group(0)


def _whitelist() -> list[str]:
    """Mismo parseo y mismo recorte que ``scripts/gen_status.py``.

    Deliberadamente duplicado en vez de importado: ``scripts/`` está fuera de
    mypy strict y del paquete instalable, y un test que dependiese de él
    dejaría de fallar el día que alguien tocase el script. Aquí la fuente de
    verdad es el fichero de configuración, no el generador del informe.

    ``db/**`` y ``tests/*`` quedan fuera —igual que en el informe— porque no
    son deuda: son la infraestructura donde el SQL *debe* vivir y la suite que
    lo ejercita. Contarlos rompería la comparación con el número que publica
    ``docs/STATUS.md`` y con el objetivo del plan (≤ 24).
    """
    entradas = re.findall(r'^"([^"]+)"\s*=\s*\[[^\]]*"TID251"', _bloque_ratchet(), re.MULTILINE)
    return sorted(e for e in entradas if not e.startswith(("db/", "tests/")))


def test_el_tope_declarado_no_va_por_delante_de_la_realidad() -> None:
    """La whitelist tiene justo el tamaño declarado: ni crece ni deja holgura.

    El tope llegó a cero, así que cualquier entrada nueva cae aquí.
    """
    entradas = _whitelist()
    assert len(entradas) == MAX_ENTRADAS_WHITELIST, (
        f"La whitelist TID251 está en {MAX_ENTRADAS_WHITELIST} y no admite entradas, "
        f"pero tiene {entradas}. Añadirlas está prohibido (ADR-022, AGENTS.md §3.10): "
        "mové el SQL a db/ en vez de ampliar la excepción."
    )


def _literales(arbol: ast.AST) -> list[str]:
    """Todas las cadenas del módulo, incluidos los trozos de f-string."""
    return [
        n.value for n in ast.walk(arbol) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]


def test_las_rutas_liberadas_no_llevan_sql_crudo() -> None:
    """El hueco que ruff no cubre: TID251 veta la conexión, no la query.

    Antes del 2026-09-03 estas cuatro rutas construían el SQL en el propio
    handler (``_list_empresas``, ``_get_empresa``, ``_licitacion_existe``,
    ``_rules_with_counts``, ``_calendario_rows``…). Que hoy no importen
    ``connect`` no basta para dar la capa por cerrada: el literal podría volver
    y viajar a un helper de ``db/`` sin que ruff dijera nada.
    """
    con_sql = []
    for rel in _RUTAS_LIBERADAS:
        arbol = ast.parse((_REPO_ROOT / rel).read_text(encoding="utf-8"))
        if any(_SQL.search(lit) for lit in _literales(arbol)):
            con_sql.append(rel)
    assert not con_sql, (
        f"SQL crudo de vuelta en el handler: {con_sql}. Movelo a db/ (ADR-022); "
        "los valores de usuario van por parámetro (%s), nunca interpolados."
    )


def test_las_rutas_liberadas_no_abren_conexiones() -> None:
    """La mitad que ruff sí cubre, fijada también aquí.

    No es redundancia gratuita: ruff deja de mirar en cuanto alguien vuelve a
    añadir la entrada a ``per-file-ignores``, y ese es precisamente el
    movimiento que este archivo existe para hacer visible.
    """
    culpables: list[str] = []
    for rel in _RUTAS_LIBERADAS:
        arbol = ast.parse((_REPO_ROOT / rel).read_text(encoding="utf-8"))
        for nodo in ast.walk(arbol):
            if (
                isinstance(nodo, ast.ImportFrom)
                and (nodo.module or "").startswith(("db.connection", "db.database"))
                and any(a.name in _CONNECT for a in nodo.names)
            ):
                culpables.append(f"{rel}::import {nodo.module}")
    assert not culpables, f"Apertura de conexión de vuelta en la ruta: {culpables}"
