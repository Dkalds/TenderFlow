"""Tildes y elipsis en los textos visibles (``scripts/check_ortografia_ui.py``)."""

from __future__ import annotations

import pytest

from scripts.check_ortografia_ui import revisar_texto


@pytest.mark.parametrize(
    ("tsx", "esperados"),
    [
        pytest.param(
            "<p>Ultimos 30 dias...</p>\n",
            ["demo.tsx:1: «Ultimos» sin tilde", "demo.tsx:1: `...` donde va `…`"],
            id="una-linea",
        ),
        pytest.param(
            "export function Demo() {\n"
            "  return (\n"
            "    <p>\n"
            "      Texto correcto sin faltas.\n"
            "      Ultimos 30 dias\n"
            "      Cargando datos...\n"
            "    </p>\n"
            "  );\n"
            "}\n",
            ["demo.tsx:5: «Ultimos» sin tilde", "demo.tsx:6: `...` donde va `…`"],
            id="multilinea",
        ),
        pytest.param(
            "<Button>\n  <Icon />\n  Nueva licitacion\n</Button>\n",
            ["demo.tsx:3: «licitacion» sin tilde"],
            id="tras-etiqueta-autocerrada",
        ),
        pytest.param(
            "<div>\n"
            "  <p>Ultimos 30 dias; sin licitacion</p>\n"
            "  <span>&nbsp;Analisis&mdash;rapido</span>\n"
            "</div>\n",
            ["«Ultimos» sin tilde", "«Analisis» sin tilde"],
            id="punto-y-coma-y-entidades-html",
        ),
    ],
)
def test_texto_jsx(tsx: str, esperados: list[str]) -> None:
    hallazgos = revisar_texto(tsx, "demo.tsx")
    assert len(hallazgos) == len(esperados)
    for esperado in esperados:
        assert any(esperado in h for h in hallazgos), esperado


@pytest.mark.parametrize(
    ("prop", "valor", "esperado"),
    [
        ("label", "Ultimos 30 dias", "«Ultimos» sin tilde"),
        ("placeholder", "Buscar licitacion...", "«licitacion» sin tilde"),
        ("aria-label", "Abrir configuracion", "«configuracion» sin tilde"),
        ("description", "Analisis del organo", "«Analisis» sin tilde"),
        ("title", "Cargando...", "`...` donde va `…`"),
    ],
)
def test_props_ui_detectan_faltas(prop: str, valor: str, esperado: str) -> None:
    hallazgos = revisar_texto(f'<Input {prop}="{valor}" />\n', "demo.tsx")
    assert any(esperado in h for h in hallazgos)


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
    assert revisar_texto(tsx, "demo.tsx") == []
