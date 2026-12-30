"""Arranque y apagado de la API (``lifespan``)."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import anyio
import pytest
from fastapi.testclient import TestClient

from api.app import app, lifespan
from config.settings import settings


def test_lifespan_raises_on_init_db_failure() -> None:
    with (
        patch("api.app.init_db", side_effect=RuntimeError("DB unavailable")),
        pytest.raises(RuntimeError, match="DB unavailable"),
        TestClient(app),
    ):
        pass


def test_full_table_loaders_stay_retired() -> None:
    """ADR-023: nada materializa datasets no acotados."""
    import services.adjudicaciones as adj_svc
    import services.licitaciones as lic_svc

    for retired in ("load_stats_base_df", "load_stats_dataframe", "load_dataframe", "load_raw"):
        assert not hasattr(lic_svc, retired), retired
    for retired in ("load_raw_adjudicaciones", "load_adjudicaciones"):
        assert not hasattr(adj_svc, retired), retired


def test_lifespan_sizes_the_threadpool_and_restores_it_on_shutdown() -> None:
    """El limiter de anyio es estado de proceso, no de la app: sin devolverlo a su
    valor, un test que entre en el ciclo de vida lo dejaría encogido para el resto."""

    # El limiter es un RunVar del event loop: antes, durante y después se miran en el mismo.
    async def start_and_stop() -> tuple[float, float, float]:
        limiter = anyio.to_thread.current_default_thread_limiter()
        antes = float(limiter.total_tokens)
        async with lifespan(app):
            durante = float(limiter.total_tokens)
            assert isinstance(app.state.pending_background_tasks, set)
        return antes, durante, float(limiter.total_tokens)

    with patch("api.app.init_db"):
        antes, durante, despues = asyncio.run(start_and_stop())

    assert durante == float(settings.API_THREADPOOL_TOKENS)
    assert despues == antes, "el apagado no restauró el limiter global"


def test_la_api_arranca_el_vigia_de_turnos_y_lo_para_al_cerrar() -> None:
    """El vigía vive y muere con la API; el perfil worker no lo lleva."""
    from config import settings as ajustes

    vigia = MagicMock()

    async def ciclo() -> None:
        async with lifespan(app):
            vigia.detener.assert_not_called()

    with (
        patch("api.app.init_db"),
        patch.object(ajustes, "APP_PROFILE", "api"),
        patch("scheduler.vigia_turnos.arrancar_en_hilo", return_value=vigia) as arrancar,
    ):
        asyncio.run(ciclo())
    vigia.detener.assert_called_once()
    arrancar.assert_called_once_with()


def test_la_api_relee_los_cambios_de_lectura_mientras_vive() -> None:
    """Al arrancar, antes de la primera petición, y luego cada poco hasta cerrar."""
    from api.app import app, lifespan

    llamadas: list[int] = []

    async def ciclo() -> tuple[int, int]:
        async with lifespan(app):
            al_arrancar = len(llamadas)
            await asyncio.sleep(0.1)
        al_cerrar = len(llamadas)
        await asyncio.sleep(0.1)
        assert len(llamadas) == al_cerrar
        return al_arrancar, al_cerrar

    with (
        patch("api.app.init_db"),
        patch("db.lecturas.REFRESCO_S", 0.01),
        patch("db.lecturas.refrescar", side_effect=lambda: llamadas.append(1)),
    ):
        al_arrancar, al_cerrar = asyncio.run(ciclo())
    assert al_arrancar == 1
    assert al_cerrar > 1


def test_threadpool_is_sized_for_io_not_for_pandas() -> None:
    """Lo que se acota es el carril CPU-bound: con el general en 4, ese era el techo
    de peticiones concurrentes de toda la API."""
    assert settings.API_THREADPOOL_TOKENS >= 8
    assert settings.API_CPU_BOUND_TOKENS <= 4
