"""``POST /watchlist/rules/preview``: techo de sentencia y carril de CPU.

El preview cuenta sobre el corpus entero y lo puede pedir cualquier rol: cuelga del techo
``API_ANALYTICS_STATEMENT_TIMEOUT_MS``, y con ``banda_min``, que puntúa con pandas, va al
carril de CPU.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from api.routes import watchlist_rules as ruta
from api.techo_analitica import techo_sentencia_analitica


def test_el_preview_cuelga_del_techo_de_sentencia_analitica() -> None:
    preview: Any = next(
        r for r in ruta.router.routes if getattr(r, "path", "") == "/watchlist/rules/preview"
    )
    assert techo_sentencia_analitica in [d.dependency for d in preview.dependencies]


@pytest.fixture
def usados(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Qué función fue por cada carril, con la organización 7 y el usuario 2 ya resueltos."""
    usados: list[str] = []

    def _falso(nombre: str) -> Any:
        async def _despacha(fn: Any, *args: Any, **kwargs: Any) -> Any:
            usados.append(f"{nombre}:{fn.__name__}")
            return fn(*args, **kwargs)

        return _despacha

    async def resolver(ctx: Any, org: int | None) -> dict[str, int]:
        return {"user_id": 2, "organization_id": 7}

    def count_matches(regla: Any) -> int:
        assert regla.organization_id == 7
        assert regla.usuario_radar == (None if regla.visibility == "organization" else 2)
        return 7

    def serie_semanal(regla: Any) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(ruta, "run_db", _falso("db"))
    monkeypatch.setattr(ruta, "run_cpu", _falso("cpu"))
    monkeypatch.setattr(ruta, "resolve_organization_ctx", resolver)
    monkeypatch.setattr(ruta, "count_matches", count_matches)
    monkeypatch.setattr(ruta, "serie_semanal", serie_semanal)
    return usados


@pytest.mark.parametrize(("banda", "carril"), [({}, "db"), ({"banda_min": "Caliente"}, "cpu")])
def test_el_conteo_y_la_serie_van_al_carril_de_cpu_solo_con_banda(
    usados: list[str], banda: dict[str, Any], carril: str
) -> None:
    cuerpo = ruta.WatchlistRuleBody(keyword="sap", **banda)
    resultado = asyncio.run(ruta.preview_matches(cuerpo, _ctx={}))

    assert resultado.total == 7
    assert usados == [f"{carril}:count_matches", f"{carril}:serie_semanal"]


def test_la_simulacion_hereda_el_criterio_corporativo_de_la_regla(
    usados: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    compartida = ruta.WatchlistRule(id=14, organization_id=7, visibility="organization")
    monkeypatch.setattr(ruta, "list_rules", lambda *_: [compartida])

    def revisar(usuario: int, org: int, actual: Any, propuesta: Any, media: float) -> None:
        assert (usuario, org) == (2, 7)
        assert propuesta.visibility == actual.visibility == "organization"
        assert propuesta.usuario_radar is None

    monkeypatch.setattr(ruta, "revisar_omitidas", revisar)
    cuerpo = ruta.WatchlistRuleBody(banda_min="Tibia")
    asyncio.run(ruta.preview_matches(cuerpo, _ctx={}, comparar_regla_id=14))
    assert usados[-1] == "cpu:revisar"
