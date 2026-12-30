"""``_lanzar_ficha_si_falta``: cuándo abrir una oportunidad encola la extracción."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import api.routes.pursuits as rutas
from config import settings
from services.jobs import TIPO_FICHA_PLIEGO


async def _run_db_directo(fn: Any, *args: Any, **kwargs: Any) -> Any:
    return fn(*args, **kwargs)


def _lanzar(run_db: Any = _run_db_directo, ficha: Any = None) -> MagicMock:
    with (
        patch.object(rutas, "run_db", side_effect=run_db),
        patch("services.rag.fact_sheet.get_fact_sheet", return_value=ficha),
        patch("services.jobs.enqueue", return_value=7) as encolar,
    ):
        asyncio.run(rutas._lanzar_ficha_si_falta("LIC-1", 3, {"user_id": 11, "user_key": "k1"}))
    return encolar


@pytest.mark.parametrize(
    ("activo", "doble"),
    [
        pytest.param(False, {}, id="flag_apagado"),
        pytest.param(True, {"ficha": {"status": "extracted"}}, id="ya_hay_ficha"),
        # Un fallo al encolar tampoco rompe la creación.
        pytest.param(True, {"run_db": RuntimeError("sin base de datos")}, id="sin_base_de_datos"),
    ],
)
def test_no_encola(monkeypatch: pytest.MonkeyPatch, activo: bool, doble: dict[str, Any]) -> None:
    monkeypatch.setattr(settings, "PLIEGO_FACTS_ON_PURSUIT", activo)
    assert _lanzar(**doble).called is False


def test_sin_ficha_encola_la_extraccion_con_el_presupuesto_del_usuario(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """En la organización de la oportunidad: es el job que ``…/ficha-pliego/estado`` ve."""
    monkeypatch.setattr(settings, "PLIEGO_FACTS_ON_PURSUIT", True)
    encolar = _lanzar()
    encolar.assert_called_once()
    args, kwargs = encolar.call_args
    assert args[0] == TIPO_FICHA_PLIEGO
    assert args[1] == {
        "licitacion_id": "LIC-1",
        "model": settings.PLIEGO_FACTS_MODEL,
        # El sujeto es el `user_id` (ADR-030), no la clave derivada del correo.
        "budget_subject": "11",
    }
    assert kwargs["organization_id"] == 3
