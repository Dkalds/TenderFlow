"""El frontmatter de DESIGN.md no se separa de los tokens de globals.css.

DESIGN.md lleva una copia de los tokens que Impeccable y su panel live leen como
norma. La fuente de verdad es `web/src/app/globals.css`: este test obliga a
cambiar los dos sitios a la vez.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent

# Rol tipográfico del frontmatter → paso de la escala `--text-tf-*`.
PASO_POR_ROL = {
    "display": "hero",
    "page-title": "display",
    "headline": "title",
    "kpi": "title",
    "title": "lede",
    "body": "body",
    "meta": "meta",
    "label": "micro",
    "label-column": "micro",
}


@pytest.fixture(scope="module")
def norma() -> dict[str, Any]:
    texto = (ROOT / "DESIGN.md").read_text(encoding="utf-8")
    match = re.match(r"---\n(.*?)\n---\n", texto, re.DOTALL)
    assert match, "DESIGN.md no abre con un frontmatter YAML"
    datos = yaml.safe_load(match.group(1))
    assert isinstance(datos, dict)
    return datos


@pytest.fixture(scope="module")
def css() -> str:
    """globals.css sin comentarios."""
    texto = (ROOT / "web/src/app/globals.css").read_text(encoding="utf-8")
    return re.sub(r"/\*.*?\*/", "", texto, flags=re.DOTALL)


def _declaraciones(css: str) -> list[tuple[str, str]]:
    """Las variables `--nombre: valor;`, en orden."""
    encontradas = re.findall(r"^\s*--([a-z0-9-]+)\s*:\s*([^;]+);", css, re.MULTILINE)
    return [(nombre, valor.strip()) for nombre, valor in encontradas]


def _bloque(css: str, selector: str) -> dict[str, str]:
    """Las variables del primer bloque `selector { ... }`, sin sus bloques anidados."""
    fin = css.index(f"{selector} {{") + len(selector) + 2
    profundidad, plano = 1, []
    while profundidad:
        letra = css[fin]
        if letra == "{":
            profundidad += 1
        elif letra == "}":
            profundidad -= 1
        elif profundidad == 1:
            plano.append(letra)
        fin += 1
    return dict(_declaraciones("".join(plano)))


def test_los_colores_del_frontmatter_son_los_de_globals_css(
    norma: dict[str, Any], css: str
) -> None:
    tokens = _bloque(css, ":root") | {
        f"{nombre}-dark": valor for nombre, valor in _bloque(css, ".dark").items()
    }
    assert norma["colors"] == {clave: f"hsl({tokens.get(clave)})" for clave in norma["colors"]}


def test_la_tipografia_del_frontmatter_sigue_la_escala_tf(norma: dict[str, Any], css: str) -> None:
    # La primera declaración de cada paso es la de escritorio, que es la que
    # describe el frontmatter; las siguientes la pisan solo por debajo de `md`.
    escala = dict(reversed(_declaraciones(css)))
    distintos = []
    for rol, estilo in norma["typography"].items():
        paso = PASO_POR_ROL.get(rol)
        if paso is None:
            continue
        base = f"text-tf-{paso}"
        if estilo["fontSize"] != escala[base]:
            distintos.append(f"{rol}.fontSize: {estilo['fontSize']} != {escala[base]}")
        if str(estilo["lineHeight"]) != escala[f"{base}--line-height"]:
            distintos.append(f"{rol}.lineHeight: {estilo['lineHeight']}")
        # El peso y el tracking solo los fija la escala en los pasos de titular;
        # en el resto los pone el rótulo que los usa (ROTULO_DATO, CABECERA_COLUMNA).
        for prop, sufijo in (("fontWeight", "font-weight"), ("letterSpacing", "letter-spacing")):
            fijado = escala.get(f"{base}--{sufijo}")
            if fijado is not None and str(estilo.get(prop)) != fijado and rol != "kpi":
                distintos.append(f"{rol}.{prop}: {estilo.get(prop)} != {fijado}")
    assert distintos == []


def test_los_radios_del_frontmatter_salen_de_radius(norma: dict[str, Any], css: str) -> None:
    base_px = float(_bloque(css, ":root")["radius"].removesuffix("rem")) * 16
    esperado = {"sm": base_px - 4, "md": base_px - 2, "lg": base_px, "xl": base_px + 4}
    assert {k: float(norma["rounded"][k].removesuffix("px")) for k in esperado} == esperado
