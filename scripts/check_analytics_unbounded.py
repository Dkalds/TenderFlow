"""Ningún método analítico devuelve el resultado entero sin cota (C3.2).

`rows_to_dicts(cursor)` materializa **todas** las filas del cursor en memoria.
En una consulta con `LIMIT` eso es una página; sin él, es la tabla. El OOM del
2026-08-02 salió de ahí, y ADR-023 fijó la regla —agregar en SQL, no escanear en
proceso— sin dejar nada que la comprobara para los caminos que quedaban.

Este escáner recorre el grafo de llamadas desde `api/routes/analytics.py` hasta
`db/repositories/*` y marca cada método alcanzable que llame a `rows_to_dicts`
sobre una consulta sin cota.

**Qué cuenta como cota**, en orden de preferencia:

1. Un `LIMIT` literal o parametrizado en el SQL del método.
2. Un `WHERE` sobre clave primaria o un `= %s` sobre una columna de identidad
   (leer una fila por id no necesita `LIMIT`).
3. Una agregación (`GROUP BY`, `COUNT(`, `SUM(`) cuya cardinalidad la acota el
   propio agrupamiento — un `GROUP BY ccaa` devuelve 19 filas, no 400.000.

Es un ratchet con allowlist decreciente, como TID251: las violaciones vivas
están enumeradas abajo y la lista **solo puede encoger**.

Uso::

    python scripts/check_analytics_unbounded.py
    python scripts/check_analytics_unbounded.py --verbose
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_ROUTER = _REPO_ROOT / "api" / "routes" / "analytics.py"
_SERVICIOS = _REPO_ROOT / "services" / "analytics"
_REPOSITORIOS = _REPO_ROOT / "db" / "repositories"

#: Violaciones vivas el 2026-09-06 (ocho; siete desde el 2026-09-18; seis desde el 2026-09-19;
#: tres desde el 2026-12-01). **Solo puede encoger.**
#:
#: Formato `fichero::metodo`, con el fichero relativo a `db/repositories/`
#: (`aggregates/scoring.py::…` desde que `aggregates` es un paquete). Añadir una entrada es declarar que se introduce un
#: escaneo sin cota alcanzable desde la analítica: una decisión explícita, no un
#: descuido.
#:
#: Ninguna de estas tres se arregla con un `LIMIT` puesto encima: todas acotan
#: hoy por filtro (patrón UTE, serie del forecast, estado abierto) y ponerles un
#: tope constante **truncaría el resultado en silencio** — un Radar con 300 de
#: 400 candidatas, un forecast sobre media serie. Lo que piden es o bien agregar
#: en SQL (ADR-023) o bien una cota con `truncado: true` declarado en la
#: respuesta, y las dos cosas cambian comportamiento que solo la suite de
#: integración contra Postgres puede validar.
#:
#: `tecnologia_detalle_items` salió de esta lista el 2026-09-06: tenía un
#: `limit` que se aplicaba en Python después de materializarlo todo, así que
#: bajarlo al SQL fue equivalencia exacta y no una decisión de producto.
#:
#: `load_por_organo` salió el 2026-09-19: el drill-down de órgano traía todas
#: sus adjudicaciones a pandas para quedarse con veinte filas, una mediana y
#: treinta lookups. Son ahora tres consultas agregadas o acotadas por identidad
#: (`top_adjudicatarios_por_organo`, `lead_time_mediano_por_organo`,
#: `mejor_adjudicacion_por_licitacion`), con test de paridad contra el cálculo
#: en pandas (`tests/test_organo_detail_sql_paridad.py`).
#:
#: `baja_p50_con_origen` salió el 2026-12-01: la señal de margen cacheaba
#: `predicciones_baja` entera para usar, por request, el p50 de las licitaciones
#: puntuadas y dos conteos por origen. Son ahora un `COUNT(*) FILTER` cacheado
#: (`baja_conteo_por_origen`) y una lectura por `= ANY(%s)` de los ids del lote
#: (`baja_p50_por_ids`), con test de paridad del score
#: (`tests/test_margen_p50_por_ids_paridad.py`).
#:
#: `pipeline_window` salió el mismo día por el otro camino, el de la cota
#: declarada (ADR-026, camino 2): lee como mucho `TOPE_VENTANA` filas, las de
#: plazo más próximo, y `PipelineResult` declara `truncado` y `cubre_hasta`
#: cuando corta. Medido entonces: 760 filas en la ventana de 365 días.
#:
#: `licitaciones_por_organo` salió también ese día, partida en dos: los KPIs
#: (`organo_kpis`) y la estacionalidad (`organo_publicaciones_por_mes`) se agregan en SQL
#: sobre el órgano entero, y la lectura de filas solo alimenta el ranking, con
#: `TOPE_RANKING` y `ranking_truncado`/`ranking_corte` en la respuesta.
ALLOWLIST: frozenset[str] = frozenset(
    {
        # Filas de adjudicación de UN patrón de UTE. Acotadas por el filtro; el
        # techo real es cuántas UTE matchean. Camino 2 de ADR-026 (SQL acotado +
        # pandas), que exige LIMIT y alcance declarado: pendiente de ese
        # contrato de respuesta.
        "adjudicaciones.py::load_ute_rows",
        # Serie histórica completa para el forecast. Un LIMIT aquí recorta la
        # serie por un extremo y sesga la predicción. Sus adjudicaciones
        # (`adjudicaciones_para_forecast`) salieron el 2026-09-18: leen por
        # `= ANY(%s)` los ids de esta proyección, así que su cota es esta.
        "aggregates/calidad_forecast.py::retendering_universe",
        # El universo puntuable del Radar. Truncarlo es truncar el Radar, así
        # que su cota tiene que venir con `truncado` en la respuesta.
        "aggregates/scoring.py::scoring_candidates",
    }
)

_COTA_EN_SQL = re.compile(
    r"\bLIMIT\b|\bGROUP\s+BY\b|\bCOUNT\s*\(|\bSUM\s*\(|\bAVG\s*\(|"
    r"\bMAX\s*\(|\bMIN\s*\(|\bfetchone\b",
    re.I,
)
#: Lectura acotada por identidad. Cubre cuatro formas, y las cuatro las acota el
#: argumento de quien llama, no el tamaño de la tabla:
#:
#: - `WHERE licitacion_id = %s` — una fila.
#: - `WHERE id_externo IN (%s, %s, …)` — tantas como ids se pasen.
#: - `WHERE licitacion_id = ANY(%s)` — la misma lista, pasada como array: la
#:   forma de psycopg para no generar un marcador por id. Hasta el 2026-09-18 el
#:   detector no la reconocía y `adjudicaciones_para_forecast` figuraba en la
#:   allowlist por la grafía, no por falta de cota; su cota es la lista que le
#:   pasa `retendering_universe`, que sigue declarada abajo.
#: - `WHERE a.id = %s` — con alias de tabla.
_POR_IDENTIDAD = re.compile(
    r"WHERE\s+[\w.\"]*\w*id\w*\s*(?:=\s*%s|=\s*ANY\s*\(\s*%s\s*\)|IN\s*\()",
    re.I,
)


def _literales_de_cadena(nodo: ast.AST) -> str:
    """Concatena todas las cadenas literales del subárbol.

    El SQL se construye por concatenación implícita y por f-string, así que
    reconstruirlo entero no es posible; lo que se busca es si en alguna parte
    de esa construcción aparece una cota, que sí sobrevive a la concatenación.
    """
    trozos: list[str] = []
    for hijo in ast.walk(nodo):
        if isinstance(hijo, ast.Constant) and isinstance(hijo.value, str):
            trozos.append(hijo.value)
        elif isinstance(hijo, ast.JoinedStr):
            for parte in hijo.values:
                if isinstance(parte, ast.Constant) and isinstance(parte.value, str):
                    trozos.append(parte.value)
    return " ".join(trozos)


def _usa_rows_to_dicts(nodo: ast.AST) -> bool:
    for hijo in ast.walk(nodo):
        if isinstance(hijo, ast.Call):
            fn = hijo.func
            nombre = getattr(fn, "id", None) or getattr(fn, "attr", None)
            if nombre == "rows_to_dicts":
                return True
    return False


def _metodos_de(fichero: Path) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    arbol = ast.parse(fichero.read_text(encoding="utf-8"))
    salida: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef):
            salida[nodo.name] = nodo
    return salida


def _nombres_llamados(fichero: Path) -> set[str]:
    """Nombres de función/método invocados en *fichero*, sin resolver el receptor.

    Resolver el tipo del receptor exigiría inferencia; para lo que hace falta
    aquí —saber si `api/routes/analytics.py` puede acabar en `X.metodo`— basta
    el nombre, y errar por exceso es lo correcto en un control de este tipo.
    """
    arbol = ast.parse(fichero.read_text(encoding="utf-8"))
    nombres: set[str] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Call):
            fn = nodo.func
            nombre = getattr(fn, "id", None) or getattr(fn, "attr", None)
            if nombre:
                nombres.add(nombre)
    return nombres


def alcanzables_desde_la_analitica() -> set[str]:
    """Nombres invocados por el router de analítica y sus servicios."""
    nombres = _nombres_llamados(_ROUTER)
    for servicio in sorted(_SERVICIOS.glob("*.py")):
        nombres |= _nombres_llamados(servicio)
    return nombres


def sin_cota() -> list[tuple[str, str]]:
    """Devuelve `(fichero, metodo)` de cada escaneo sin cota alcanzable."""
    alcanzables = alcanzables_desde_la_analitica()
    hallazgos: list[tuple[str, str]] = []

    # `rglob`: un repositorio partido en paquete (`licitaciones/`, `aggregates/`)
    # sigue escaneado. La clave lleva la ruta relativa: dos paquetes pueden tener
    # un `filtros.py`.
    for repo in sorted(_REPOSITORIOS.rglob("*.py")):
        if repo.name == "base.py":
            continue
        fichero = repo.relative_to(_REPOSITORIOS).as_posix()
        for nombre, nodo in _metodos_de(repo).items():
            if nombre.startswith("_") or nombre not in alcanzables:
                continue
            if not _usa_rows_to_dicts(nodo):
                continue
            sql = _literales_de_cadena(nodo)
            if _COTA_EN_SQL.search(sql) or _POR_IDENTIDAD.search(sql):
                continue
            hallazgos.append((fichero, nombre))
    return hallazgos


def main() -> int:
    verbose = "--verbose" in sys.argv
    hallazgos = sin_cota()
    claves = {f"{fichero}::{metodo}" for fichero, metodo in hallazgos}

    nuevos = sorted(claves - ALLOWLIST)
    resueltos = sorted(ALLOWLIST - claves)

    if resueltos:
        print(f"Entradas de la allowlist que ya no hacen falta (quitalas del script): {resueltos}")

    if nuevos:
        print(
            f"\n{len(nuevos)} método/s alcanzable/s desde la analítica que "
            "materializan un resultado sin cota:\n",
            file=sys.stderr,
        )
        for clave in nuevos:
            print(f"  - {clave}", file=sys.stderr)
        print(
            "\nAgregá en SQL (ADR-023) o acotá con LIMIT. Si el escaneo es "
            "deliberado y está justificado, la decisión va en la allowlist de "
            "este script con su motivo.",
            file=sys.stderr,
        )
        return 1

    if verbose:
        print(f"Nombres alcanzables desde la analítica: {len(alcanzables_desde_la_analitica())}")
    print(
        f"OK: ningún método analítico materializa sin cota "
        f"({len(ALLOWLIST)} excepción/es declarada/s)."
    )
    return 0 if not resueltos else 1


if __name__ == "__main__":
    sys.exit(main())
