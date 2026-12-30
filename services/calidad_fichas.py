"""La calidad de las fichas de pliego, medida cada semana contra el anuncio (ADR-046).

El dato oficial no salió de ninguna IA. Se mide cuántos pesos de los criterios
publicados trae cada ficha, en total y por pregunta y modelo, y se apunta qué hechos
contradicen al anuncio. Queda en ``registros_mantenimiento`` y sale en el informe mensual.

Solo mide: no toca ninguna ficha. Lo que contradice al anuncio lo quita
``services/rag/ficha_vigente.py`` al leerla.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Final

from pydantic import ValidationError

from db import registros_mantenimiento as registros
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from observability.logging import get_logger
from services.bateria_modelos import pesos_encontrados
from services.rag.ficha_vigente import contradicciones
from shared.tender_facts import FactItem, TenderFactSheet, WeightedCriterion

log = get_logger(__name__)

_CADA: Final = timedelta(days=7)
_LOTE: Final = 200
#: Puntos que puede bajar de una semana a otra sin que el informe lo marque.
_MARGEN: Final = 5.0
#: Contradicciones que se apuntan una a una; las demás solo se cuentan.
_APUNTADAS: Final = 50


def _pct(aciertos: int, posibles: int) -> float | None:
    return round(aciertos / posibles * 100, 1) if posibles else None


def _como_se_leyo(hecho: FactItem) -> str:
    if isinstance(hecho, WeightedCriterion):
        return f"{hecho.name[:150]}: {hecho.weight_pct or 0:g} %"
    return hecho.description[:200]


def revisar(ahora: datetime | None = None) -> dict[str, object] | None:
    """La pasada semanal; ``None`` si aún no toca."""
    ahora = ahora or datetime.now(UTC)
    anterior = registros.ultimo(registros.CALIDAD_FICHAS)
    if anterior is not None and ahora - anterior.registrado_at < _CADA:
        return None
    repo = TenderFactSheetsRepository()
    aciertos: Counter[str] = Counter()
    posibles: Counter[str] = Counter()
    comparadas = 0
    contradichos: list[dict[str, str]] = []
    desde = ""
    while filas := repo.contrastables(desde=desde, limit=_LOTE):
        desde = str(filas[-1]["licitacion_id"])
        fichas: dict[str, TenderFactSheet] = {}
        for fila in filas:
            lic = str(fila["licitacion_id"])
            try:
                facts = fichas[lic] = TenderFactSheet.model_validate(fila["facts"])
            except ValidationError:
                # Una fila rota no deja sin medir a las demás; tampoco se puede enseñar.
                log.warning("calidad_fichas_ficha_ilegible", licitacion_id=lic)
                continue
            if pesos := fila["pesos"]:
                comparadas += 1
                encontrados = pesos_encontrados(pesos, facts.award_criteria)
                for grupo in ("total", f"{fila['extraction_version']} · {fila['model']}"):
                    aciertos[grupo] += encontrados
                    posibles[grupo] += len(pesos)
        contradichos += [
            {"expediente": lic, "familia": familia, "leido": _como_se_leyo(hecho)}
            for lic, (_, quitados) in contradicciones(fichas).items()
            for familia, hecho in quitados
        ]
    medida = _pct(aciertos["total"], posibles["total"])
    antes = anterior.datos.get("medida") if anterior is not None else None
    datos: dict[str, object] = {
        "medida": medida,
        "comparadas": comparadas,
        "por_lector": {g: _pct(aciertos[g], n) for g, n in posibles.items() if g != "total"},
        "contradichos": len(contradichos),
        "contradicciones": contradichos[:_APUNTADAS],
    }
    baja = medida is not None and antes is not None and medida < float(antes) - _MARGEN
    registros.registrar(registros.CALIDAD_FICHAS, f"{ahora:%G-W%V}", ok=not baja, datos=datos)
    log.info("calidad_fichas", baja=baja, medida=medida, contradichos=len(contradichos))
    return datos
