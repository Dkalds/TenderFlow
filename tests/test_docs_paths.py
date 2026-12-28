"""Lo que la documentación cita —ficheros, enlaces y rutas HTTP— tiene que existir (C9.2).

`scripts/check_agent_docs.py::check_paths` hace lo mismo con los ficheros de
*instrucciones*; aquí, con la documentación que un humano lee para orientarse.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote

import pytest
import yaml

from scripts.check_agent_docs import docs_markdown, looks_like_path

ROOT = Path(__file__).resolve().parent.parent

DOCS_VERIFICADOS = (
    "README.md",
    "docs/README.md",
    "docs/adr/README.md",
    "docs/api-design.md",
    "docs/AGENT_PLAYBOOK.md",
    "docs/c4-architecture.md",
    "docs/runbooks/obsidian.md",
)

# Artefactos que el código *produce* en ejecución: el doc describe una salida, no
# afirma que el fichero esté commiteado.
PREFIJOS_ARTEFACTO = ("data/", "coverage/", "htmlcov/", "dist/", "build/")

# Lo mismo, fichero a fichero. Los specs de OpenAPI no van como prefijo `api/`:
# silenciaría también `api/routes/...`, que sí tiene que existir.
PATH_ALLOWLIST = frozenset(
    {
        "graphify-out/graph.json",
        "graphify-out/GRAPH_REPORT.md",
        "graphify-out/wiki/",
        "graphify-out/wiki/index.md",
        "graphify-out/.graph_stale",
        "api/openapi.json",
        "api/openapi-public.json",
    }
)

# Prefijos de rutas HTTP externas al contrato propio.
_HTTP_IGNORAR = ("/docs", "/redoc", "/openapi.json", "/metrics")

_FENCE = re.compile(r"^(`{3,}|~{3,})[^\n]*\n.*?^\1[^\n]*$", re.S | re.M)
_CODE_SPAN = re.compile(r"`[^`\n]*`")
# Destino de un enlace Markdown. Admite paréntesis balanceados (las rutas de
# Next.js son `web/src/app/(dashboard)/...`) y `<destino>`.
_ENLACE = re.compile(r"\]\(<?((?:[^()\s<>]|\([^()\s]*\))+)>?\)")
_FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.S)


def _entre_backticks(doc: Path) -> list[str]:
    citas = re.findall(r"`([^`\n]+)`", doc.read_text(encoding="utf-8"))
    return sorted({cita.strip().rstrip(",.;:") for cita in citas})


def _enlaces(doc: Path) -> list[str]:
    """Destinos relativos, sin ancla. Los ejemplos en bloques de código no cuentan."""
    texto = _CODE_SPAN.sub("", _FENCE.sub("", doc.read_text(encoding="utf-8")))
    destinos = {unquote(d.split("#")[0]) for d in _ENLACE.findall(texto)}
    return sorted(d for d in destinos if d and not d.startswith(("http", "mailto:")))


@pytest.mark.parametrize("rel", DOCS_VERIFICADOS)
def test_rutas_de_fichero_citadas_existen(rel: str) -> None:
    faltantes = [
        cita
        for cita in _entre_backticks(ROOT / rel)
        if looks_like_path(cita)
        and cita not in PATH_ALLOWLIST
        and not cita.startswith(PREFIJOS_ARTEFACTO)
        and not (ROOT / cita).exists()
    ]
    assert not faltantes, f"{rel} cita rutas de fichero que no existen: {faltantes}"


def test_los_enlaces_del_readme_y_de_todo_docs_resuelven() -> None:
    rotos = [
        f"{doc.relative_to(ROOT).as_posix()} → {destino}"
        for doc in (ROOT / "README.md", *docs_markdown())
        for destino in _enlaces(doc)
        if "*" not in destino and not (doc.parent / destino).exists()
    ]
    assert not rotos, "enlaces Markdown rotos:\n" + "\n".join(rotos)


def test_la_nota_de_inicio_enlaza_cada_documento_de_primer_nivel() -> None:
    """`docs/README.md` es la entrada a `docs/` y la nota de inicio del vault de Obsidian:
    enlaza cada `.md` de primer nivel y el `README.md` de cada carpeta que lo tenga."""
    docs = ROOT / "docs"
    indice = docs / "README.md"
    enlazados = {(docs / destino).resolve() for destino in _enlaces(indice)}
    faltan = [
        p.relative_to(docs).as_posix()
        for p in docs_markdown()
        if p != indice
        and (p.parent == docs or (p.name == "README.md" and p.parent.parent == docs))
        and p.resolve() not in enlazados
    ]
    assert not faltan, f"docs/README.md no enlaza: {faltan}"


def test_el_frontmatter_de_docs_es_yaml_valido() -> None:
    """Los índices de ADR y RFC lo leen con regex y lo toleran roto; Obsidian no."""
    invalidos: list[str] = []
    for path in docs_markdown():
        m = _FRONTMATTER.match(path.read_text(encoding="utf-8"))
        if not m:
            continue
        rel = path.relative_to(ROOT).as_posix()
        try:
            if not isinstance(yaml.safe_load(m.group(1)), dict):
                invalidos.append(f"{rel}: no es un mapa clave: valor")
        except yaml.YAMLError as exc:
            invalidos.append(f"{rel}: {str(exc).splitlines()[0]}")

    assert not invalidos, (
        "frontmatter que no es YAML válido (entrecomillá el valor):\n" + "\n".join(invalidos)
    )


def test_api_design_no_cita_rutas_http_inexistentes() -> None:
    from api.app import app
    from api.rutas import rutas_planas

    def normalizada(ruta: str) -> str:
        """El doc puede escribir `{id}` donde el código escribe `{webhook_id}`."""
        return re.sub(r"\{[^}]+\}", "{}", ruta).rstrip("/")

    reales = {
        normalizada(ruta.plantilla.removeprefix("/api/v1"))
        for ruta in rutas_planas(app.routes)
        if ruta.plantilla.startswith("/api/v1")
    }
    inexistentes = [
        cita
        for cita in _entre_backticks(ROOT / "docs" / "api-design.md")
        if cita.startswith("/")
        and not cita.startswith(_HTTP_IGNORAR)
        # `/ruta.py`, no una ruta HTTP
        and ("." not in cita.split("/")[-1] or cita.endswith((".ics", ".xml")))
        and normalizada(cita) not in reales
        # Prefijo de familia (`/analytics`) citado sin operación concreta.
        and not any(r.startswith(normalizada(cita) + "/") for r in reales)
    ]
    assert not inexistentes, (
        f"docs/api-design.md cita rutas HTTP que la API no expone: {inexistentes}"
    )
