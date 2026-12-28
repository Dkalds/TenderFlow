"""Presupuesto de First Load JS por ruta (`scripts/check_bundle_budget.py`).

El techo es un ratchet (falla al engordar, `--update` solo baja) y los
``objetivos`` son un destino válido que se informa sin hacer fallar la build.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import check_bundle_budget as presupuesto

_REAL = Path(__file__).resolve().parent.parent / "web" / "bundle-budget.json"

#: Las rutas que se comprometieron a bajar un 25 %, con su techo de partida.
_TECHOS_2026_10_17 = {
    "/resumen": 1_630_448,
    "/oportunidades/[id]": 1_371_738,
    "/equipo": 1_267_098,
    "/detalle": 1_265_491,
}


@pytest.fixture
def entorno(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Apunta el script a una build y un presupuesto de prueba."""
    stats = tmp_path / "route-bundle-stats.json"
    fichero = tmp_path / "bundle-budget.json"
    monkeypatch.setattr(presupuesto, "_STATS", stats)
    monkeypatch.setattr(presupuesto, "_PRESUPUESTO", fichero)

    def preparar(medido: dict[str, int], datos: dict[str, object]) -> Path:
        rutas = [{"route": r, "firstLoadUncompressedJsBytes": b} for r, b in medido.items()]
        stats.write_text(json.dumps(rutas), encoding="utf-8")
        fichero.write_text(json.dumps(datos), encoding="utf-8")
        return fichero

    return preparar


@pytest.mark.parametrize(
    ("objetivos", "motivo"),
    [
        *(({"/a": valor}, "entero positivo") for valor in (0, -5, 12.5, "800000", True, None)),
        ({"/ya-no-existe": 10}, "no techo"),
        ({"/a": 1001}, "por encima del techo"),
    ],
)
def test_objetivo_invalido(objetivos: dict[str, object], motivo: str) -> None:
    (error,) = presupuesto.validar_objetivos(objetivos, {"/a": 1000})
    assert motivo in error


@pytest.mark.parametrize(
    ("medido", "rutas", "objetivos", "salida"),
    [
        pytest.param(3072, 4096, {"/a": 2048}, "faltan 1 KB para el objetivo de 2 KB", id="falta"),
        pytest.param(1024, 4096, {"/a": 2048}, "alcanzado", id="alcanzado"),
        pytest.param(1000, 1100, None, "", id="sin-objetivos"),
    ],
)
def test_bajo_el_techo_pasa_y_dice_como_va_el_objetivo(
    entorno, capsys, medido: int, rutas: int, objetivos: dict[str, int] | None, salida: str
) -> None:
    datos: dict[str, object] = {"rutas": {"/a": rutas}}
    entorno({"/a": medido}, datos if objetivos is None else {**datos, "objetivos": objetivos})
    assert presupuesto.main([]) == 0
    assert salida in capsys.readouterr().out


@pytest.mark.parametrize(
    ("medido", "techo", "objetivo", "motivo"),
    [
        pytest.param(1024, 4096, 9999, "por encima del techo", id="objetivo-mal-formado"),
        pytest.param(1200, 1100, 900, "> techo", id="engorda"),
    ],
)
def test_falla(entorno, capsys, medido: int, techo: int, objetivo: int, motivo: str) -> None:
    entorno({"/a": medido}, {"rutas": {"/a": techo}, "objetivos": {"/a": objetivo}})
    assert presupuesto.main([]) == 1
    assert motivo in capsys.readouterr().err


def test_update_baja_los_techos_y_conserva_los_objetivos(entorno) -> None:
    fichero = entorno(
        {"/a": 1000, "/b": 5000},
        {
            "rutas": {"/a": 2000, "/b": 5000, "/retirada": 700},
            "_comentario_objetivos": "por qué",
            "objetivos": {"/a": 800, "/retirada": 600},
        },
    )
    assert presupuesto.main(["--update"]) == 0
    datos = json.loads(fichero.read_text(encoding="utf-8"))
    # `/a` baja a lo medido más el margen; `/b` no sube; `/retirada` sale, con su objetivo.
    assert datos["rutas"] == {"/a": int(1000 * (1 + presupuesto.MARGEN)), "/b": 5000}
    assert datos["objetivos"] == {"/a": 800}
    assert datos["_comentario_objetivos"] == "por qué"


def test_el_fichero_real_tiene_objetivos_validos_y_cumple_la_bajada() -> None:
    datos = json.loads(_REAL.read_text(encoding="utf-8"))
    techos = {r: int(v) for r, v in datos["rutas"].items()}
    objetivos = datos.get("objetivos", {})

    assert presupuesto.validar_objetivos(objetivos, techos) == []
    assert datos.get("_comentario_objetivos"), "cada objetivo lleva escrito de dónde sale"
    for ruta, techo_anterior in _TECHOS_2026_10_17.items():
        assert ruta in objetivos, f"{ruta} no tiene objetivo"
        assert techos[ruta] <= techo_anterior * 0.75, f"{ruta} no bajó un 25 % desde el 2026-10-17"
