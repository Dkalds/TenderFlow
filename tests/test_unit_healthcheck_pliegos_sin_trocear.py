"""El healthcheck avisa de los pliegos abiertos que el buscador no ve.

La consulta se prueba contra Postgres en ``tests/test_documentos_repository.py``;
aquí, sin BD, qué hace el informe con ella.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


def _incorporar(repo: MagicMock) -> tuple[list[dict[str, object]], list[str], dict[str, object]]:
    from scheduler.healthcheck import _incorporar_pliegos_sin_trocear

    checks: list[dict[str, object]] = []
    warnings: list[str] = []
    info: dict[str, object] = {}
    with patch("db.repositories.documentos.DocumentosRepository", return_value=repo):
        _incorporar_pliegos_sin_trocear(checks, warnings, info)
    return checks, warnings, info


@pytest.mark.parametrize(("total", "avisos"), [(0, []), (1777, ["pliegos_sin_trocear:1777"])])
def test_avisa_solo_si_hay_pliegos_esperando(total: int, avisos: list[str]) -> None:
    repo = MagicMock()
    repo.abiertos_sin_trocear.return_value = total

    checks, warnings, _ = _incorporar(repo)

    assert warnings == avisos
    assert checks == [{"name": "pliegos_abiertos_buscables", "ok": not total}]


def test_no_poder_medirlo_no_tumba_el_informe() -> None:
    repo = MagicMock()
    repo.abiertos_sin_trocear.side_effect = RuntimeError("BD caída")

    _, warnings, info = _incorporar(repo)

    assert warnings == ["pliegos_sin_trocear_no_medido"]
    assert "BD caída" in str(info["pliegos_sin_trocear_error"])
