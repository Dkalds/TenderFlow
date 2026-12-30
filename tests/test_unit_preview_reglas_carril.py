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


@pytest.mark.parametrize(("banda", "carril"), [({}, "db"), ({"banda_min": "Caliente"}, "cpu")])
def test_el_conteo_va_al_carril_de_cpu_solo_con_banda(
    monkeypatch: pytest.MonkeyPatch, banda: dict[str, Any], carril: str
) -> None:
    usados: list[str] = []

    def _falso(nombre: str) -> Any:
        async def _despacha(fn: Any, *args: Any, **kwargs: Any) -> Any:
            usados.append(f"{nombre}:{fn.__name__}")
            return fn(*args, **kwargs)

        return _despacha

    def count_matches(regla: Any) -> int:
        return 7

    def serie_semanal(regla: Any) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(ruta, "run_db", _falso("db"))
    monkeypatch.setattr(ruta, "run_cpu", _falso("cpu"))
    monkeypatch.setattr(ruta, "count_matches", count_matches)
    monkeypatch.setattr(ruta, "serie_semanal", serie_semanal)

    cuerpo = ruta.WatchlistRuleBody(keyword="sap", **banda)
    resultado = asyncio.run(ruta.preview_matches(cuerpo, _ctx={}))

    assert resultado.total == 7
    assert usados == [f"{carril}:count_matches", "db:serie_semanal"]
