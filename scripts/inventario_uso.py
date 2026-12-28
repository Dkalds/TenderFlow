#!/usr/bin/env python3
"""Inventario de uso: qué espacios, vistas y operaciones de la API se usan.

Cierra la mitad «con datos» del ítem de backlog *La telemetría de producto:
medir el uso por espacio antes de la siguiente ola*. AGENTS.md §0 pide
comprobar que una superficie nueva hace falta; este script da el dato para
comprobar que una existente sobra.

Dos tablas, cada una con su fuente:

``espacios``
    Aperturas por espacio y por vista a partir del evento ``espacio_abierto``
    de ``web/src/lib/analytics.ts``. Ese evento va a **Vercel Web Analytics**
    (``track`` de ``@vercel/analytics``) y no hay forma de leerlo desde el repo:
    el script lee un CSV exportado del panel (ver ``docs/UX_AUDIT.md``, «Uso
    por espacio y por vista», para los pasos). Columnas, sin importar
    mayúsculas: ``espacio``, ``vista`` (vacía en la fila del total del
    espacio) y una cuenta (``visitantes``/``visitors``, ``sesiones``,
    ``eventos``/``events``/``total``/``count``; si hay varias, gana la primera
    de esa lista). El catálogo de espacios y vistas se lee de
    ``web/src/lib/console-spaces.ts`` y ``web/src/lib/space-views.ts``, así
    que un espacio sin ninguna apertura sale con 0 en vez de desaparecer.

``api``
    Llamadas por operación a partir de ``http_requests_total`` (etiquetas
    ``method`` y ``handler`` de ``prometheus-fastapi-instrumentator``,
    ``api/app.py``). Tres fuentes, de mejor a peor:

    * ``--prometheus URL``: consulta en vivo al Prometheus de Render
      (``tenderflow-prometheus``, ``pserv`` privado, retención 30 días) con
      ``increase(...[30d])``. Solo se alcanza desde la red privada de Render.
    * ``--prom-json FICHERO``: la respuesta de ``/api/v1/query`` guardada (la
      misma consulta, ejecutada desde la shell del servicio o Grafana).
    * ``--metrics FICHERO``: un volcado del texto de ``GET /metrics``. Los
      contadores cuentan **desde el último arranque** del proceso, no 30 días:
      el script lo avisa en la cabecera.

    El catálogo de operaciones es ``api/superficie_congelada.txt`` más las
    ``NUEVAS`` de ``scripts/check_api_surface.py``. Una operación sin ninguna
    serie en la ventana cuenta 0 y sale en la lista de candidatas a encoger.

``consumidores``
    La mitad que no necesita producción: quién **en el repo** llama a cada
    operación del mismo catálogo (``web/src``, ``mcp_server/``,
    ``docs/integraciones/``, ``web/e2e/`` y ``tests/test_escenario_*``; más los
    enlaces que reparte el backend, la infraestructura y los terceros de
    :data:`CONSUMIDORES_FUERA_DEL_REPO`), agrupada por router y separando el
    contrato público. ``--bloque`` da el bloque de candidatas para el final de
    ``api/superficie_congelada.txt``.

Sin fuentes, las tablas de uso salen con el catálogo y «pendiente de
exportar»: no se inventa ninguna cifra.

Solo biblioteca estándar. Uso::

    python scripts/inventario_uso.py                         # ambas, sin datos
    python scripts/inventario_uso.py espacios --csv export.csv
    python scripts/inventario_uso.py api --prom-json respuesta.json
    python scripts/inventario_uso.py api --prometheus http://tenderflow-prometheus:9090
    python scripts/inventario_uso.py consumidores [--bloque]
    make inventario-uso ARGS="espacios --csv export.csv"
"""

from __future__ import annotations

import argparse
import ast
import csv
import datetime
import importlib.util
import json
import re
import sys
import urllib.parse
import urllib.request
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_CONSOLE_SPACES = _ROOT / "web" / "src" / "lib" / "console-spaces.ts"
_SPACE_VIEWS = _ROOT / "web" / "src" / "lib" / "space-views.ts"
_SUPERFICIE = _ROOT / "api" / "superficie_congelada.txt"
_CHECK_API_SURFACE = _ROOT / "scripts" / "check_api_surface.py"

#: Por debajo de este porcentaje, el espacio o la vista necesita una decisión
#: escrita (se queda, se fusiona o se retira): criterio del backlog.
UMBRAL_PCT = 2.0

#: Consulta de 30 días. ``increase`` absorbe los reinicios del proceso; ``sum
#: by`` junta los códigos de estado (``should_group_status_codes=False``).
CONSULTA_PROMQL = (
    'sum by (method, handler) (increase(http_requests_total{job="tenderflow-api"}[30d]))'
)

#: Columnas de cuenta aceptadas en el CSV, por preferencia: los visitantes
#: únicos del evento se parecen más a «sesiones» que el total de eventos.
_COLUMNAS_CUENTA = ("visitantes", "visitors", "sesiones", "eventos", "events", "total", "count")

PENDIENTE = "pendiente de exportar"


# ── Catálogo del frontend ───────────────────────────────────────────────────


def _bloque(texto: str, inicio: str) -> str:
    """El literal que empieza en la línea de ``inicio`` y acaba en ``];``/``};`` de columna 0."""
    pos = texto.find(inicio)
    if pos < 0:
        raise ValueError(f"no se encontró {inicio!r}")
    fin = re.search(r"^[\]}];", texto[pos:], flags=re.MULTILINE)
    if fin is None:
        raise ValueError(f"{inicio!r} no cierra")
    return texto[pos : pos + fin.start()]


def leer_espacios(ruta: Path = _CONSOLE_SPACES) -> list[str]:
    """Claves de ``CONSOLE_SPACES``, en el orden del rail."""
    bloque = _bloque(ruta.read_text(encoding="utf-8"), "export const CONSOLE_SPACES")
    return re.findall(r'^ {4}key: "([^"]+)"', bloque, flags=re.MULTILINE)


def leer_vistas(ruta: Path = _SPACE_VIEWS) -> dict[str, list[str]]:
    """``SPACE_VIEWS``: slug del espacio → claves de sus vistas, en orden."""
    bloque = _bloque(ruta.read_text(encoding="utf-8"), "export const SPACE_VIEWS")
    vistas: dict[str, list[str]] = {}
    actual: str | None = None
    for linea in bloque.splitlines():
        cabecera = re.match(r'^ {2}"?([a-z0-9-]+)"?: \[', linea)
        if cabecera:
            actual = cabecera.group(1)
            vistas[actual] = []
        if actual is not None:
            vistas[actual].extend(re.findall(r'\bkey: "([^"]+)"', linea))
    return vistas


# ── Espacios y vistas ───────────────────────────────────────────────────────


@dataclass
class UsoEspacios:
    """Cuentas leídas del CSV: total por espacio y por (espacio, vista)."""

    metrica: str
    por_espacio: dict[str, int] = field(default_factory=dict)
    por_vista: dict[tuple[str, str], int] = field(default_factory=dict)


def _entero(valor: str) -> int:
    limpio = valor.strip().replace("\xa0", "").replace(" ", "").replace(".", "").replace(",", "")
    return int(limpio) if limpio else 0


def leer_csv_espacios(ruta: Path) -> UsoEspacios:
    """Lee el CSV exportado de Vercel Analytics (ver la docstring del módulo)."""
    with ruta.open(encoding="utf-8-sig", newline="") as fh:
        lector = csv.DictReader(fh)
        cabeceras = {c.strip().lower(): c for c in (lector.fieldnames or [])}
        if "espacio" not in cabeceras:
            raise ValueError(f"{ruta}: falta la columna 'espacio' (hay: {sorted(cabeceras)})")
        metrica = next((c for c in _COLUMNAS_CUENTA if c in cabeceras), None)
        if metrica is None:
            raise ValueError(f"{ruta}: falta una columna de cuenta ({', '.join(_COLUMNAS_CUENTA)})")
        uso = UsoEspacios(metrica=metrica)
        col_esp, col_cta = cabeceras["espacio"], cabeceras[metrica]
        col_vista = cabeceras.get("vista")
        for fila in lector:
            espacio = (fila.get(col_esp) or "").strip()
            if not espacio:
                continue
            vista = (fila.get(col_vista) or "").strip() if col_vista else ""
            cuenta = _entero(fila.get(col_cta) or "")
            if vista:
                clave = (espacio, vista)
                uso.por_vista[clave] = uso.por_vista.get(clave, 0) + cuenta
            else:
                uso.por_espacio[espacio] = uso.por_espacio.get(espacio, 0) + cuenta
    return uso


def _pct(parte: int, total: int) -> float:
    return 100.0 * parte / total if total else 0.0


def tabla_espacios(
    espacios: Sequence[str],
    vistas: dict[str, list[str]],
    uso: UsoEspacios | None,
    umbral: float = UMBRAL_PCT,
) -> str:
    """Tabla Markdown de espacios y vistas, con la marca de decisión bajo el umbral.

    El % de un espacio es sobre el total de aperturas de espacios; el de una
    vista, sobre las aperturas de vistas de su espacio (el conmutador solo
    emite al cambiar de vista, así que no se mezcla con las del rail).
    """
    if uso is None:
        cabecera = "| Espacio | Vista | Aperturas | % | ¿Decisión? |\n|---|---|---:|---:|---|"
        filas: list[str] = []
        for e in espacios:
            filas.append(f"| `{e}` | — | {PENDIENTE} | — | — |")
            filas.extend(f"| `{e}` | `{v}` | {PENDIENTE} | — | — |" for v in vistas.get(e, []))
        return "\n".join([cabecera, *filas])

    total = sum(uso.por_espacio.values())
    cabecera = f"| Espacio | Vista | {uso.metrica} | % | ¿Decisión? |\n|---|---|---:|---:|---|"
    filas = []
    fuera = sorted(set(uso.por_espacio) - set(espacios))
    for e in [*espacios, *fuera]:
        n = uso.por_espacio.get(e, 0)
        pct = _pct(n, total)
        marca = (
            "fuera del catálogo" if e in fuera else ("**sí** (< umbral)" if pct < umbral else "")
        )
        filas.append(f"| `{e}` | — | {n} | {pct:.1f} | {marca} |")
        catalogo_v = vistas.get(e, [])
        medidas_v = sorted(v for (esp, v) in uso.por_vista if esp == e and v not in catalogo_v)
        total_v = sum(c for (esp, _), c in uso.por_vista.items() if esp == e)
        for v in [*catalogo_v, *medidas_v]:
            nv = uso.por_vista.get((e, v), 0)
            pv = _pct(nv, total_v)
            if v in medidas_v:
                mv = "fuera del catálogo"
            elif not total_v:
                mv = "sin aperturas de vista"
            else:
                mv = "**sí** (< umbral)" if pv < umbral else ""
            filas.append(f"| `{e}` | `{v}` | {nv} | {pv:.1f} | {mv} |")
    return "\n".join([cabecera, *filas, "", f"Total de aperturas de espacio: {total}."])


# ── Operaciones de la API ───────────────────────────────────────────────────


def _normalizar_ruta(ruta: str) -> str:
    """Quita los convertidores de Starlette (``{id:path}`` → ``{id}``)."""
    return re.sub(r"\{([^}:]+):[^}]+\}", r"{\1}", ruta)


def _clave(metodo: str, ruta: str) -> str:
    return f"{metodo.upper()} {_normalizar_ruta(ruta)}"


def leer_operaciones(
    superficie: Path = _SUPERFICIE, check_api_surface: Path = _CHECK_API_SURFACE
) -> list[str]:
    """Operaciones de la API: la línea base congelada más las ``NUEVAS`` justificadas.

    ``check_api_surface`` se carga por ruta para no depender de que
    ``scripts/`` esté en ``sys.path``; importarlo no arrastra la app (solo
    ``operaciones()`` lo hace, y aquí no se llama).
    """
    lineas = superficie.read_text(encoding="utf-8").splitlines()
    ops = {s for linea in lineas if (s := linea.strip()) and not s.startswith("#")}
    if check_api_surface.exists():
        spec = importlib.util.spec_from_file_location("_check_api_surface", check_api_surface)
        if spec is not None and spec.loader is not None:
            modulo = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(modulo)
            ops |= set(getattr(modulo, "NUEVAS", {}))
    return sorted(ops)


def contar_prom_json(datos: object) -> dict[str, float]:
    """Cuentas por operación de una respuesta de ``/api/v1/query`` (tipo ``vector``)."""
    if not isinstance(datos, dict) or datos.get("status") != "success":
        raise ValueError("la respuesta de Prometheus no es status=success")
    resultado = datos.get("data", {}).get("result", [])
    cuentas: dict[str, float] = {}
    for serie in resultado:
        metrica = serie.get("metric", {})
        metodo, handler = metrica.get("method"), metrica.get("handler")
        if not metodo or not handler:
            continue
        clave = _clave(metodo, handler)
        cuentas[clave] = cuentas.get(clave, 0.0) + float(serie["value"][1])
    return cuentas


# Voraz hasta la última ``}``: el valor de ``handler`` lleva llaves (``{id}``).
_LINEA_METRICA = re.compile(r"^http_requests_total\{(?P<etiquetas>.*)\}\s+(?P<valor>\S+)")
_ETIQUETA = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')


def contar_metrics_texto(texto: str) -> dict[str, float]:
    """Cuentas por operación del texto de exposición de ``GET /metrics``."""
    cuentas: dict[str, float] = {}
    for linea in texto.splitlines():
        m = _LINEA_METRICA.match(linea)
        if not m:
            continue
        etiquetas = dict(_ETIQUETA.findall(m.group("etiquetas")))
        metodo, handler = etiquetas.get("method"), etiquetas.get("handler")
        if not metodo or not handler:
            continue
        clave = _clave(metodo, handler)
        cuentas[clave] = cuentas.get(clave, 0.0) + float(m.group("valor"))
    return cuentas


def consultar_prometheus(url: str, token_file: Path | None = None) -> dict[str, float]:
    """Lanza ``CONSULTA_PROMQL`` contra ``url`` (``http``/``https``)."""
    partes = urllib.parse.urlsplit(url)
    if partes.scheme not in ("http", "https"):
        raise ValueError(f"URL de Prometheus no http(s): {url!r}")
    consulta = urllib.parse.urlencode({"query": CONSULTA_PROMQL})
    url_consulta = f"{url.rstrip('/')}/api/v1/query?{consulta}"
    peticion = urllib.request.Request(url_consulta)  # noqa: S310 — esquema validado arriba
    if token_file is not None:
        token = token_file.read_text(encoding="utf-8").strip()
        peticion.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(peticion, timeout=60) as respuesta:  # noqa: S310  # nosec B310  # nosemgrep — idem
        return contar_prom_json(json.loads(respuesta.read().decode("utf-8")))


def sin_uso(operaciones: Iterable[str], cuentas: dict[str, float]) -> list[str]:
    """Operaciones del catálogo sin ninguna llamada (cuenta < 1 tras redondear)."""
    return [op for op in operaciones if round(cuentas.get(_clave(*op.split(" ", 1)), 0.0)) < 1]


def tabla_api(operaciones: Sequence[str], cuentas: dict[str, float] | None, fuente: str) -> str:
    """Resumen y lista de operaciones sin llamadas, en Markdown."""
    if cuentas is None:
        return (
            f"Operaciones en el catálogo: {len(operaciones)}. Llamadas por operación: "
            f"{PENDIENTE} (sin fuente de `http_requests_total`)."
        )
    catalogo = {_clave(*op.split(" ", 1)) for op in operaciones}
    vacias = sin_uso(operaciones, cuentas)
    fuera = sorted(k for k in cuentas if k not in catalogo and round(cuentas[k]) >= 1)
    lineas = [
        f"Fuente: {fuente}.",
        f"Operaciones en el catálogo: {len(operaciones)}; con al menos una llamada: "
        f"{len(operaciones) - len(vacias)}; **sin ninguna: {len(vacias)}**.",
        "",
        "Candidatas a encoger (`api/superficie_congelada.txt`):",
        "",
        *(f"- `{op}`" for op in vacias),
    ]
    if fuera:
        lineas += ["", "Handlers con llamadas que no están en el catálogo:", ""]
        lineas += [f"- `{k}` ({round(cuentas[k])})" for k in fuera]
    return "\n".join(lineas)


# ── Consumidores en el repo ─────────────────────────────────────────────────
#
# La mitad del inventario que no necesita producción: quién **en el repo**
# llama a cada operación. Una operación sin consumidor aquí y sin llamadas en
# `http_requests_total` es candidata a retirarse; una sin consumidor aquí pero
# con llamadas tiene un consumidor que el repo no ve (un integrador, un script
# del propietario).

#: Dónde se busca quién llama. En ``web`` no cuentan tests, mocks ni el
#: cliente generado: citar una ruta para simularla no es consumirla.
#: ``enlaces`` son las cadenas (no docstrings) con las que el backend reparte
#: una URL suya: la baja de un correo, el enlace del calendario, una descarga
#: firmada. ``infra`` son los sondeos de Render, compose y CI.
FUENTES_CONSUMO: dict[str, tuple[str, ...]] = {
    "web": ("web/src/**/*.ts", "web/src/**/*.tsx"),
    "mcp": ("mcp_server/**/*.py",),
    "docs": ("docs/integraciones/*.md",),
    "e2e": ("web/e2e/**/*.ts",),
    "escenario": ("tests/test_escenario_*.py",),
    # No `api/*.py`: `scopes.py` o `middleware.py` enumeran rutas para aplicarles
    # política, no las reparten.
    "enlaces": ("api/routes/**/*.py", "services/**/*.py", "scheduler/**/*.py"),
    "infra": ("render.yaml", "docker-compose*.yml", ".github/workflows/*.yml", "web/vercel.json"),
}
#: Las cinco que pide el plan (R1); las otras dos solo explican por qué una
#: operación sin consumidor en ellas no es candidata.
FUENTES_PRODUCTO = ("web", "mcp", "docs", "e2e", "escenario")
_EXCLUIR = re.compile(r"/web/src/(generated|test)/|/__tests__/|\.test\.tsx?$")

#: Operaciones que llama alguien de fuera del repo, con quién. Sin esta lista
#: saldrían como candidatas a retirar y son la puerta de un tercero.
CONSUMIDORES_FUERA_DEL_REPO: dict[str, str] = {
    "GET /api/v1/auth/oauth/google/authorize": (
        "el botón de acceso pide `/auth/oauth/{provider}/authorize`; con google la "
        "sirve esta ruta literal, declarada antes"
    ),
    "GET /api/v1/auth/oauth/google/callback": "Google redirige aquí (`OAUTH_REDIRECT_URI`)",
    "GET /api/v1/auth/oauth/{provider}/callback": (
        "el proveedor OAuth redirige aquí (`_provider_redirect_uri`)"
    ),
    "POST /api/v1/security/leaked-key": "GitHub Secret Scanning",
    "POST /api/v1/notifications/baja": (
        "el cliente de correo, con el «un clic» de `List-Unsubscribe` (RFC 8058)"
    ),
    "POST /api/v1/watchlist/rules/baja": (
        "el cliente de correo, con el «un clic» de `List-Unsubscribe` (RFC 8058)"
    ),
}
_CONTRATO_PUBLICO = _ROOT / "api" / "contrato_publico.py"
_RUTAS_API = _ROOT / "api" / "routes"

_METODOS = ("GET", "POST", "PUT", "PATCH", "DELETE")
# Un segmento es texto de URL o un hueco: `${expr}` de TS o `{expr}` de f-string.
_SEG = r"(?:[\w.~:!-]|\$?\{[^{}]*\})"
_REF = re.compile(rf"/api/v1(?:/{_SEG}*)*")
# El cliente de los escenarios (`abrir_sesion`) antepone `/api/v1` a la ruta.
_REF_RELATIVA = re.compile(
    rf"""\.(?:get|post|put|patch|delete)\(\s*f?["'](/(?!api/){_SEG}*(?:/{_SEG}*)*)"""
)
_COMENTARIO = re.compile(r"^\s*(?://|/\*|\*|#).*$", re.MULTILINE)
# `const url = `/api/v1/x/${id}`` en TS, `ajustes = f"/organizations/{oid}"` en Python.
_ASIGNACION = re.compile(
    r"""(?:\bconst\s+|^[ \t]*)(\w+)\s*=\s*f?(["'`])((?:\$?\{[^{}\n]*\}|(?!\2)[^$\n{])*)\2""",
    re.MULTILINE,
)
_FUNCION = re.compile(r"\bfunction\s+(\w+)\s*(?:<[^>()]*>)?\(")
# Dos literales del mismo tipo pegados con `+`: "`/a/` +\n `${b}/c`" → "`/a/${b}/c`".
_CONCATENACION = re.compile(r"""([`"'])\s*\+\s*\1""")
_SUFIJO = re.compile(r"""[`"'](/[^`"'\s?]*)""")
_M = "|".join(_METODOS)
_ANTES = (
    # El método puede ir unas líneas antes: `apiMutate("POST", conOrganizacion(\n a ? "/x" : "/y"`.
    # Gana el `apiMutate` más cercano: en `a ? apiMutate("DELETE", x) : apiMutate("POST", y)`, POST.
    re.compile(rf"""apiMutate(?:<[^>]*>)?\(\s*["']({_M})["']\s*,(?:(?!apiMutate)[^;])*$"""),
    re.compile(rf"""\.({_M.lower()})\(\s*f?[`"']?$""", re.IGNORECASE),
    re.compile(rf"""\b({_M})\s+[`"']?(?:https?://[^\s/]*)?$"""),
)
_DESPUES = re.compile(rf"""\bmethod(?::\s*|\(\)\s*===\s*)["']({_M})["']""")
#: Método no visible en la referencia (``fetch(ruta, opciones)``, ``url().includes``).
SIN_METODO = "?"


def _metodo(texto: str, inicio: int, fin: int) -> str:
    """El método de la referencia que ocupa ``texto[inicio:fin]``, o :data:`SIN_METODO`.

    Mira la llamada que la rodea: ``apiMutate("POST", ruta)``, ``client.post(ruta)``,
    ``POST /ruta`` en un doc, ``fetch(ruta, {method: "PUT"})``,
    ``request().method() === "DELETE"`` o ``sendBeacon``.
    """
    antes = texto[max(0, inicio - 160) : inicio]
    for patron in _ANTES:
        if m := patron.search(antes):
            return m.group(1).upper()
    if re.search(r"""sendBeacon\(\s*[`"']?$""", antes):
        return "POST"
    despues = texto[fin : fin + 300]
    despues = despues.split("/api/v1", 1)[0].split(";", 1)[0]
    if m := _DESPUES.search(despues):
        return m.group(1)
    return SIN_METODO


def _cierre(texto: str, abre: int) -> int:
    """Posición del paréntesis o llave que cierra el de ``texto[abre]``; -1 si no cierra."""
    pareja = {"(": ")", "{": "}"}[texto[abre]]
    nivel = 0
    for i in range(abre, len(texto)):
        if texto[i] == texto[abre]:
            nivel += 1
        elif texto[i] == pareja:
            nivel -= 1
            if nivel == 0:
                return i
    return -1


def _ruta_de_referencia(bruta: str) -> str:
    """``/api/v1/x/${id}/y?q`` → ``/api/v1/x/{}/y``; ``/api/v1/x${a}${b}`` → ``/api/v1/x``."""
    ruta = re.sub(r"(\$?\{[^{}]*\})+", "{}", bruta).rstrip("/.:")
    return "/".join(re.sub(r"(?<=[^/{}])(\{\})+$", "", s) for s in ruta.split("/"))


def referencias(texto: str, *, relativas: bool = False) -> list[tuple[str, str]]:
    """``(método, ruta)`` de cada ruta de la API citada en ``texto``.

    Una ruta guardada en una variable (``const url = `…```) o devuelta por un
    helper (``function kitUrl(…, sufijo)``, ``pedir("/hubs")`` de
    ``publico-api.ts``) cuenta **donde se usa**, con el método de esa llamada y
    el sufijo literal que reciba, no donde se construye: si no, la definición
    pasaría por un GET que nadie hace. Si la variable o el helper no se usan en
    el fichero (se exportan), cuenta la definición.

    ``relativas``: también ``cliente.post("/x")``, al que el cliente de los
    escenarios antepone ``/api/v1``.

    shortcut: una variable vale hasta que otra asignación reutiliza su nombre,
    sin ámbito de bloque; un ``url`` homónimo en una función posterior que no
    lo reasigne heredaría la ruta. Si da un falso
    consumidor, pasar a un parser de TS.
    """
    texto = _CONCATENACION.sub("", texto)

    def a_ruta(valor: str) -> str | None:
        if valor.startswith("/api/v1"):
            return _ruta_de_referencia(valor)
        if relativas and valor.startswith("/") and not valor.startswith("/api/"):
            return _ruta_de_referencia("/api/v1" + valor)
        return None

    def asignaciones() -> list[tuple[str, str, tuple[int, int]]]:
        return [
            (m.group(1), ruta, m.span())
            for m in _ASIGNACION.finditer(texto)
            if (ruta := a_ruta(m.group(3))) is not None
        ]

    def hasta(nombre: str, desde: int) -> int:
        """Una variable vale hasta que otra asignación reutiliza el nombre (`const ruta` en dos funciones)."""
        otra = re.compile(rf"(?:\b(?:const|let|var)\s+|^[ \t]*){nombre}\s*=[^=]", re.MULTILINE)
        m = otra.search(texto, desde)
        return m.start() if m else len(texto)

    # `${ruta}` dentro de otra plantilla; se recalcula la lista tras cada sustitución
    # porque las posiciones cambian (y una plantilla sustituida puede pasar a ser ruta).
    n = 0
    while n < len(lista := asignaciones()):
        nombre, ruta, (_, fin) = lista[n]
        tope = hasta(nombre, fin)
        texto = texto[:fin] + texto[fin:tope].replace("${" + nombre + "}", ruta) + texto[tope:]
        n += 1

    refs: list[tuple[str, str]] = []
    definiciones: list[tuple[int, int]] = []
    for nombre, ruta, (ini, fin) in asignaciones():
        usos = list(re.finditer(rf"(?<![\w$.]){nombre}\b(?!\s*=[^=])", texto[: hasta(nombre, fin)]))
        usos = [m for m in usos if m.start() >= fin]
        if usos:
            definiciones.append((ini, fin))
            refs += [(_metodo(texto, m.start(), m.end()), ruta) for m in usos]

    for m in _FUNCION.finditer(texto):
        nombre = m.group(1)
        params_fin = _cierre(texto, m.end() - 1)
        cuerpo_ini = texto.find("{", params_fin)
        if params_fin < 0 or cuerpo_ini < 0:
            continue
        cuerpo_fin = _cierre(texto, cuerpo_ini)
        if cuerpo_fin < 0:
            continue
        rutas = {
            _ruta_de_referencia(r.group()) for r in _REF.finditer(texto, cuerpo_ini, cuerpo_fin)
        }
        llamadas = [
            c
            for c in re.finditer(rf"(?<![\w$.]){nombre}(?:<[^>()]*>)?\(", texto)
            if not m.start() <= c.start() <= cuerpo_fin
        ]
        if not rutas or not llamadas:
            continue
        definiciones.append((m.start(), cuerpo_fin))
        for c in llamadas:
            cierre = _cierre(texto, c.end() - 1)
            sufijo = _SUFIJO.search(texto, c.end(), cierre)
            metodo = _metodo(texto, c.start(), cierre + 1)
            refs += [
                (metodo, _ruta_de_referencia(r + (sufijo.group(1) if sufijo else "")))
                for r in sorted(rutas)
            ]

    refs += [
        (_metodo(texto, m.start(), m.end()), _ruta_de_referencia(m.group()))
        for m in _REF.finditer(texto)
        if not any(ini <= m.start() < fin for ini, fin in definiciones)
    ]
    if relativas:
        refs += [
            (_metodo(texto, m.start(1), m.end(1)), _ruta_de_referencia("/api/v1" + m.group(1)))
            for m in _REF_RELATIVA.finditer(texto)
        ]
    return refs


def _literales_py(texto: str) -> str:
    """Las cadenas de un módulo, una por línea, sin docstrings; ``{}`` por cada hueco de f-string."""
    arbol = ast.parse(texto)
    docstrings = {
        id(nodo.body[0].value)
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and nodo.body
        and isinstance(nodo.body[0], ast.Expr)
        and isinstance(nodo.body[0].value, ast.Constant)
    }
    partes = []
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.JoinedStr):
            partes.append(
                "".join(str(v.value) if isinstance(v, ast.Constant) else "{}" for v in nodo.values)
            )
        elif (
            isinstance(nodo, ast.Constant)
            and isinstance(nodo.value, str)
            and id(nodo) not in docstrings
        ):
            partes.append(nodo.value)
    return "\n".join(partes)


def _patron(ruta: str) -> re.Pattern[str]:
    """Regex de una ruta del catálogo: ``{x}`` es un segmento y ``{x:path}`` uno o más."""
    partes = []
    for seg in ruta.split("/"):
        hueco = re.fullmatch(r"\{[^}:]+(:path)?\}", seg)
        partes.append((".+" if hueco.group(1) else "[^/]+") if hueco else re.escape(seg))
    return re.compile("/".join(partes))


def resolver(metodo: str, ruta: str, catalogo: Sequence[str]) -> str | None:
    """La operación del catálogo que sirve ``metodo ruta``, o ``None``.

    Si casan varias, gana la de más texto literal (``/licitaciones/cursor`` antes
    que ``/licitaciones/{id_externo:path}``, que con ``:path`` casaría también
    ``/licitaciones/{}/documentos/{}/paginas/{}``), que es lo que hace el
    enrutador con las rutas fijas declaradas antes. Sin método visible (:data:`SIN_METODO`) vale GET,
    que es el de ``fetch`` por defecto; si la ruta no tiene GET y tiene un solo
    método, es ese. Con varios no se adivina: queda sin resolver.
    """
    casan = []
    for op in catalogo:
        m, r = op.split(" ", 1)
        if metodo in (m, SIN_METODO) and _patron(r).fullmatch(ruta):
            literal = re.sub(r"\{[^}]*\}", "", r)
            casan.append((-len(literal), r.count("{"), m, op))
    if not casan:
        return None
    mejor = min(casan)[:2]
    empatadas = {m: op for (lit, p, m, op) in casan if (lit, p) == mejor}
    if metodo != SIN_METODO:
        return empatadas[metodo]
    if "GET" in empatadas:
        return empatadas["GET"]
    return next(iter(empatadas.values())) if len(empatadas) == 1 else None


def leer_consumidores(
    catalogo: Sequence[str], raiz: Path = _ROOT
) -> tuple[dict[str, set[str]], list[tuple[str, str, str]]]:
    """Operación → fuentes que la consumen, y las referencias que no casan con ninguna.

    Las no resueltas son ``(fuente, fichero, "MÉTODO ruta")``: o el frontend llama
    a una ruta que ya no existe, o el método se dedujo mal. Se listan para que
    el informe diga cuánto no supo atribuir.
    """
    consumo: dict[str, set[str]] = {op: set() for op in catalogo}
    sueltas: list[tuple[str, str, str]] = []
    for fuente, globs in FUENTES_CONSUMO.items():
        ficheros = sorted({f for g in globs for f in raiz.glob(g)})
        for fichero in ficheros:
            relativo = fichero.relative_to(raiz).as_posix()
            if _EXCLUIR.search("/" + relativo):
                continue
            texto = fichero.read_text(encoding="utf-8")
            if fuente == "enlaces":
                texto = _literales_py(texto)
            elif fichero.suffix != ".md":
                texto = _COMENTARIO.sub("", texto)
            for metodo, ruta in referencias(texto, relativas=fuente == "escenario"):
                op = resolver(metodo, ruta, catalogo)
                if op is not None:
                    consumo[op].add(fuente)
                elif fuente in FUENTES_PRODUCTO:
                    sueltas.append((fuente, relativo, f"{metodo} {ruta}"))
    return consumo, sorted(set(sueltas))


def leer_routers(rutas_api: Path = _RUTAS_API) -> dict[str, str]:
    """``MÉTODO /ruta`` (sin convertidores) → módulo de ``api/routes/`` que la declara.

    Lee los decoradores por AST para no arrancar la app: ``prefix`` del
    ``APIRouter`` del módulo, el del ``__init__`` de su paquete (``auth/``), el del
    módulo que lo monta (``analytics`` sobre ``_analytics_resumen``) y el ``/api/v1``
    del ``include_router`` (``metrics`` va sin él: se prueban los dos).
    """

    def prefijos(arbol: ast.Module) -> dict[str, str]:
        salida: dict[str, str] = {}
        for nodo in ast.walk(arbol):
            if not (isinstance(nodo, ast.Assign) and isinstance(nodo.value, ast.Call)):
                continue
            if not (isinstance(nodo.value.func, ast.Name) and nodo.value.func.id == "APIRouter"):
                continue
            pref = next(
                (
                    k.value.value
                    for k in nodo.value.keywords
                    if k.arg == "prefix" and isinstance(k.value, ast.Constant)
                ),
                "",
            )
            salida.update({t.id: str(pref) for t in nodo.targets if isinstance(t, ast.Name)})
        return salida

    def montados(arbol: ast.Module) -> dict[str, str]:
        """Submódulo de ``router.include_router(_submodulo.router)`` → prefijo de ``router``."""
        propios = prefijos(arbol)
        return {
            nodo.args[0].value.id: propios[nodo.func.value.id]
            for nodo in ast.walk(arbol)
            if isinstance(nodo, ast.Call)
            and isinstance(nodo.func, ast.Attribute)
            and nodo.func.attr == "include_router"
            and isinstance(nodo.func.value, ast.Name)
            and nodo.func.value.id in propios
            and nodo.args
            and isinstance(nodo.args[0], ast.Attribute)
            and isinstance(nodo.args[0].value, ast.Name)
        }

    arboles = {f: ast.parse(f.read_text(encoding="utf-8")) for f in sorted(rutas_api.rglob("*.py"))}
    #: Solo los hermanos sueltos (``_analytics_*.py``): un paquete ya lleva el de su ``__init__``.
    montaje = {
        k: v for f, a in arboles.items() if f.parent == rutas_api for k, v in montados(a).items()
    }
    routers: dict[str, str] = {}
    for fichero, arbol in arboles.items():
        propios = prefijos(arbol)
        paquete = montaje.get(fichero.stem, "") if fichero.parent == rutas_api else ""
        if fichero.parent != rutas_api and fichero.name != "__init__.py":
            init = arboles.get(fichero.parent / "__init__.py")
            paquete = prefijos(init).get("router", "") if init else ""
        modulo = fichero.relative_to(rutas_api).with_suffix("").as_posix().removesuffix("/__init__")
        for nodo in ast.walk(arbol):
            if not isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for dec in nodo.decorator_list:
                if not (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and isinstance(dec.func.value, ast.Name)
                    and dec.func.value.id in propios
                    and dec.args
                    and isinstance(dec.args[0], ast.Constant)
                ):
                    continue
                if dec.func.attr.upper() in _METODOS:
                    metodos = [dec.func.attr.upper()]
                elif dec.func.attr == "api_route":
                    kw = next((k.value for k in dec.keywords if k.arg == "methods"), None)
                    metodos = [
                        str(e.value)
                        for e in (kw.elts if isinstance(kw, ast.List) else [])
                        if isinstance(e, ast.Constant)
                    ]
                else:
                    continue
                sufijo = paquete + propios[dec.func.value.id] + str(dec.args[0].value)
                for metodo in metodos:
                    for base in ("/api/v1", ""):
                        routers.setdefault(_clave(metodo, base + sufijo), modulo)
    return routers


def leer_publicas(contrato: Path = _CONTRATO_PUBLICO) -> set[str]:
    """Operaciones de ``CONTRATO_PUBLICO``: retirarlas va por RFC (``docs/api-design.md``).

    Lee las llamadas ``_P("MÉTODO", "/ruta", ...)`` por AST: el módulo declara un
    dataclass y no se deja cargar por ruta sin registrarlo en ``sys.modules``.
    """
    publicas = set()
    for nodo in ast.walk(ast.parse(contrato.read_text(encoding="utf-8"))):
        if (
            isinstance(nodo, ast.Call)
            and isinstance(nodo.func, ast.Name)
            and nodo.func.id in ("_P", "OperacionPublica")
        ):
            literales = [str(a.value) for a in nodo.args[:2] if isinstance(a, ast.Constant)]
            if len(literales) == 2:
                publicas.add(_clave(*literales))
    if not publicas:
        raise ValueError(f"{contrato}: no se encontró ninguna operación pública")
    return publicas


@dataclass
class Candidata:
    """Una operación sin consumidor de producto (``FUENTES_PRODUCTO``) en el repo.

    ``otro_consumidor`` dice quién la llama si no es el producto: un enlace que
    reparte el backend, un sondeo de infraestructura o un tercero declarado en
    :data:`CONSUMIDORES_FUERA_DEL_REPO`. Vacío: nadie, y es candidata a encoger.
    """

    operacion: str
    router: str
    publica: bool
    otro_consumidor: str = ""


def candidatas(
    catalogo: Sequence[str],
    consumo: dict[str, set[str]],
    routers: dict[str, str],
    publicas: set[str],
) -> list[Candidata]:
    """Operaciones de ``/api/v1`` sin consumidor de producto, por router y ruta.

    Las de fuera de ``/api/v1`` (``/``, ``/metrics``, la documentación de
    FastAPI) no son superficie de producto: las llaman Render, Prometheus o una
    persona con el navegador, y no entran.
    """
    salida = []
    for op in catalogo:
        clave = _clave(*op.split(" ", 1))
        fuentes = consumo.get(op, set())
        if fuentes & set(FUENTES_PRODUCTO) or " /api/v1/" not in clave:
            continue
        otro = CONSUMIDORES_FUERA_DEL_REPO.get(clave) or ", ".join(sorted(fuentes))
        salida.append(Candidata(op, routers.get(clave, "?"), clave in publicas, otro))
    return sorted(salida, key=lambda c: (c.router, c.operacion.split(" ", 1)[1], c.operacion))


def tabla_consumidores(
    catalogo: Sequence[str],
    consumo: dict[str, set[str]],
    sueltas: Sequence[tuple[str, str, str]],
    routers: dict[str, str],
    publicas: set[str],
) -> str:
    """Resumen por fuente y operaciones sin consumidor, públicas e internas aparte."""
    lista = candidatas(catalogo, consumo, routers, publicas)
    nadie = [c for c in lista if not c.otro_consumidor]
    por_fuente = {f: sum(f in s for s in consumo.values()) for f in FUENTES_CONSUMO}
    lineas = [
        f"Operaciones en el catálogo: {len(catalogo)}. De `/api/v1` sin consumidor en "
        f"{', '.join(FUENTES_PRODUCTO)}: {len(lista)}; de ellas, **sin ningún consumidor "
        f"en el repo: {len(nadie)}** ({sum(c.publica for c in nadie)} del contrato público, "
        f"{sum(not c.publica for c in nadie)} internas). Las demás las llama un enlace "
        "que reparte el backend, la infraestructura o un tercero (columna «Otro consumidor»).",
        "",
        "Operaciones con consumidor, por fuente: "
        + ", ".join(f"{f} {n}" for f, n in por_fuente.items())
        + ".",
    ]
    for titulo, publica in (
        ("Contrato público (retirarlas pide RFC, `docs/api-design.md`)", True),
        ("Internas", False),
    ):
        filas = [c for c in lista if c.publica is publica]
        lineas += ["", f"### {titulo}: {len(filas)}", ""]
        if not filas:
            lineas.append("Ninguna.")
            continue
        lineas += ["| Router (`api/routes/`) | Operación | Otro consumidor |", "|---|---|---|"]
        lineas += [
            f"| `{c.router}` | `{c.operacion}` | {c.otro_consumidor or '—'} |" for c in filas
        ]
    if sueltas:
        lineas += [
            "",
            f"Referencias que no casan con ninguna operación del catálogo: {len(sueltas)}.",
            "",
            *(f"- {fuente}, `{fichero}`: `{ref}`" for fuente, fichero, ref in sueltas),
        ]
    return "\n".join(lineas)


def bloque_candidatas(lista: Sequence[Candidata], fecha: str) -> str:
    """El bloque de comentario que va al final de ``api/superficie_congelada.txt``."""
    cabecera = [
        f"# ── Candidatas a encoger ({fecha}): {len(lista)} ──",
        "# Sin consumidor en el repo: ni web/src, mcp_server/, docs/integraciones/, E2E",
        "# o tests de escenario, ni un enlace que reparta el backend, un sondeo de",
        "# infraestructura o un tercero declarado. Falta cruzarlas con las llamadas de",
        "# 30 días; la decisión es del propietario. Entre paréntesis, el router de",
        "# api/routes/; [pública] = está en api/contrato_publico.py y retirarla pide RFC.",
        '# Se regenera con: make inventario-uso ARGS="consumidores --bloque"',
    ]
    return "\n".join(
        [
            *cabecera,
            *(f"# {c.operacion}  ({c.router}){'  [pública]' if c.publica else ''}" for c in lista),
        ]
    )


# ── CLI ─────────────────────────────────────────────────────────────────────


def _informe_espacios(csv_path: Path | None, umbral: float) -> str:
    uso = leer_csv_espacios(csv_path) if csv_path else None
    origen = f"CSV `{csv_path.name}`" if csv_path else PENDIENTE
    tabla = tabla_espacios(leer_espacios(), leer_vistas(), uso, umbral)
    return f"## Uso por espacio y por vista (fuente: {origen})\n\n{tabla}\n"


def _informe_api(args: argparse.Namespace) -> str:
    cuentas: dict[str, float] | None = None
    fuente = ""
    if args.prometheus:
        cuentas = consultar_prometheus(args.prometheus, args.token_file)
        fuente = f"Prometheus en vivo, `{CONSULTA_PROMQL}`"
    elif args.prom_json:
        cuentas = contar_prom_json(json.loads(args.prom_json.read_text(encoding="utf-8")))
        fuente = f"respuesta guardada de Prometheus `{args.prom_json.name}` (`{CONSULTA_PROMQL}`)"
    elif args.metrics:
        cuentas = contar_metrics_texto(args.metrics.read_text(encoding="utf-8"))
        fuente = (
            f"volcado de `/metrics` `{args.metrics.name}` — **contadores desde el último "
            "arranque del proceso, no 30 días**"
        )
    tabla = tabla_api(leer_operaciones(), cuentas, fuente)
    return f"## Operaciones de la API sin llamadas en 30 días\n\n{tabla}\n"


def _informe_consumidores(bloque: bool) -> str:
    catalogo = leer_operaciones()
    consumo, sueltas = leer_consumidores(catalogo)
    routers, publicas = leer_routers(), leer_publicas()
    if bloque:
        lista = [
            c for c in candidatas(catalogo, consumo, routers, publicas) if not c.otro_consumidor
        ]
        return bloque_candidatas(lista, datetime.date.today().isoformat()) + "\n"
    tabla = tabla_consumidores(catalogo, consumo, sueltas, routers, publicas)
    return f"## Operaciones de la API sin consumidor en el repo\n\n{tabla}\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inventario de uso de espacios, vistas y operaciones de la API."
    )
    parser.add_argument(
        "tabla", nargs="?", choices=("espacios", "api", "consumidores", "todo"), default="todo"
    )
    parser.add_argument(
        "--bloque",
        action="store_true",
        help="con consumidores: el bloque de candidatas para api/superficie_congelada.txt",
    )
    parser.add_argument("--csv", type=Path, help="CSV exportado de Vercel Analytics")
    parser.add_argument(
        "--umbral", type=float, default=UMBRAL_PCT, help="%% bajo el que hay que decidir"
    )
    parser.add_argument("--prometheus", help="URL base de Prometheus (red privada de Render)")
    parser.add_argument("--token-file", type=Path, help="fichero con el Bearer para --prometheus")
    parser.add_argument("--prom-json", type=Path, help="respuesta guardada de /api/v1/query")
    parser.add_argument("--metrics", type=Path, help="volcado de texto de GET /metrics")
    args = parser.parse_args(argv)

    partes: list[str] = []
    if args.tabla in ("espacios", "todo"):
        partes.append(_informe_espacios(args.csv, args.umbral))
    if args.tabla in ("api", "todo"):
        partes.append(_informe_api(args))
    if args.tabla in ("consumidores", "todo"):
        partes.append(_informe_consumidores(args.bloque))
    sys.stdout.write("\n".join(partes))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
