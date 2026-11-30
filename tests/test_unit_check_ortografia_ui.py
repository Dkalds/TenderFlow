"""Tests unitarios de ``scripts/check_ortografia_ui.py``."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _cargar_modulo() -> Any:
    spec = importlib.util.spec_from_file_location(
        "check_ortografia_ui",
        _REPO_ROOT / "scripts" / "check_ortografia_ui.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_MOD = _cargar_modulo()


def test_jsx_una_linea_detecta_tilde_y_elipsis() -> None:
    tsx = "<p>Ultimos 30 dias...</p>\n"
    hallazgos = _MOD.revisar_texto(tsx, "demo.tsx")
    assert len(hallazgos) == 2
    assert any("demo.tsx:1: «Ultimos» sin tilde" in h for h in hallazgos)
    assert any("demo.tsx:1: `...` donde va `…`" in h for h in hallazgos)


def test_jsx_multilinea_detecta_tilde_y_elipsis_con_linea_exacta() -> None:
    tsx = (
        "export function Demo() {\n"
        "  return (\n"
        "    <p>\n"
        "      Texto correcto sin faltas.\n"
        "      Ultimos 30 dias\n"
        "      Cargando datos...\n"
        "    </p>\n"
        "  );\n"
        "}\n"
    )
    hallazgos = _MOD.revisar_texto(tsx, "demo.tsx")
    assert len(hallazgos) == 2
    assert any("demo.tsx:5: «Ultimos» sin tilde" in h for h in hallazgos)
    assert any("demo.tsx:6: `...` donde va `…`" in h for h in hallazgos)


def test_jsx_multilinea_tras_etiqueta_autocerrada() -> None:
    tsx = "<Button>\n  <Icon />\n  Nueva licitacion\n</Button>\n"
    hallazgos = _MOD.revisar_texto(tsx, "demo.tsx")
    assert len(hallazgos) == 1
    assert "demo.tsx:3: «licitacion» sin tilde" in hallazgos[0]


@pytest.mark.parametrize(
    ("prop", "valor", "fragmento_esperado"),
    [
        ("label", "Ultimos 30 dias", "«Ultimos» sin tilde"),
        ("placeholder", "Buscar licitacion...", "«licitacion» sin tilde"),
        ("aria-label", "Abrir configuracion", "«configuracion» sin tilde"),
        ("description", "Analisis del organo", "«Analisis» sin tilde"),
        ("title", "Cargando...", "`...` donde va `…`"),
    ],
)
def test_props_ui_detectan_faltas(prop: str, valor: str, fragmento_esperado: str) -> None:
    tsx = f'<Input {prop}="{valor}" />\n'
    hallazgos = _MOD.revisar_texto(tsx, "demo.tsx")
    assert any(fragmento_esperado in h for h in hallazgos)


def test_codigo_typescript_sin_falsos_positivos() -> None:
    tsx = """
import type { FC } from "react";

type Mapa = Record<string, Array<number>>;
function filtrar(a: Array<string>, tecnologia: Array<number>) {
  const filtro = { tecnologia: "sap", organo: "estado", licitacion: "1" };
  const ok = a.length > 0 && a.length < 10;
  const ge = a.length >= 1;
  const fn = (dias: number) => dias > 5;
  // Comentario sobre licitacion y tecnologia...
  return ok && ge && fn(3) ? filtro : null;
}

export const Vista: FC<{ adjudicacion: { cierre_pendiente: boolean } }> = ({ adjudicacion }) => (
  <div>
    {adjudicacion ? (
      <span />
    ) : adjudicacion.cierre_pendiente ? (
      <span>Últimos 30 días…</span>
    ) : (
      <span>¿Eliminar tu perfil?</span>
    )}
  </div>
);
"""
    assert _MOD.revisar_texto(tsx, "demo.tsx") == []


def test_jsx_con_punto_y_coma_o_entidades_html_sigue_revisandose() -> None:
    tsx = """
export function Aviso() {
  return (
    <div>
      <p>Ultimos 30 dias; sin licitacion</p>
      <span>&nbsp;Analisis&mdash;rapido</span>
    </div>
  );
}
"""
    hallazgos = _MOD.revisar_texto(tsx, "aviso.tsx")
    assert len(hallazgos) == 2
    assert "Ultimos" in hallazgos[0]
    assert "Analisis" in hallazgos[1]
