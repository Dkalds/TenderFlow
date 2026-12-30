"""Los fixtures del frontend cuadran con el contrato de la API (C8.3).

Los tests de ``web/src/hooks`` construyen el JSON del ``fetch`` doblado a mano:
sin este control, un campo de más o de menos pasa en verde y revienta en
producción.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from api.app import app
from scripts import check_contract_fixtures as control

FIXTURES = Path(__file__).resolve().parent.parent / "web" / "src" / "test" / "fixtures"


@pytest.fixture(scope="module")
def openapi() -> dict[str, Any]:
    return dict(app.openapi())


def test_los_fixtures_del_repo_cuadran_y_cubren_el_80_por_ciento(
    openapi: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """El mismo control que corre CI; la cobertura mínima **solo sube**."""
    consumidas = control.operaciones_consumidas_por_hooks()
    assert consumidas & control.operaciones_del_openapi(openapi), "web/src/hooks no consume nada"

    exportado = tmp_path / "openapi.json"
    exportado.write_text(json.dumps(openapi), encoding="utf-8")
    argumentos = ["control", "--openapi", str(exportado), "--min-coverage", "80"]
    monkeypatch.setattr("sys.argv", argumentos)

    assert control.main() == 0, capsys.readouterr()


def test_el_validador_rechaza_un_campo_inventado_y_uno_ausente(openapi: dict[str, Any]) -> None:
    """Un validador que devolviera siempre ``[]`` pasaría el test de arriba."""
    esquema = control._esquema_de(openapi, "get", "/api/v1/organizations", "response", "200")
    assert esquema is not None
    fila = json.loads((FIXTURES / "organizations.json").read_text(encoding="utf-8"))[0]
    assert control.validar([fila], esquema, openapi) == []

    inventado = control.validar([{**fila, "no_declarado": "x"}], esquema, openapi)
    assert any("no_declarado" in f for f in inventado), inventado

    sin_id = {campo: valor for campo, valor in fila.items() if campo != "id"}
    ausente = control.validar([sin_id], esquema, openapi)
    assert any("id" in f and "requerido" in f for f in ausente), ausente
