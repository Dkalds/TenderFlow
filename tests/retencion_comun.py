"""Históricos sintéticos del etiquetado y el scoring de retención, sin Postgres."""

from __future__ import annotations

from datetime import datetime
from random import Random
from typing import Any
from unittest.mock import patch

import pytest

import services.ml.retencion_labels as rl


def cerrar_ventanas(monkeypatch: pytest.MonkeyPatch) -> None:
    """Toda ventana de sucesión cuenta como cerrada.

    Para los tests que no miran la censura, que tiene los suyos en
    ``tests/test_ml_retencion_censura.py``.
    """
    monkeypatch.setattr(rl, "_corte_de_datos", lambda _adj: datetime(2100, 1, 1))


def adjudicacion(
    lic_id: str, empresa_id: int | None, fecha: str, fin: str | None = None, **campos: Any
) -> dict[str, Any]:
    """Fila tal y como la devuelve ``AdjudicacionRepository.load_para_retencion``."""
    return {
        "licitacion_id": lic_id,
        "empresa_id": empresa_id,
        "nombre": f"Empresa {empresa_id}",
        "fecha_adjudicacion": fecha,
        "importe_adjudicado": 90_000.0,
        "organo": "Ayuntamiento de Madrid",
        "cpv": "72000000",
        "ccaa": "Madrid",
        "importe": 100_000.0,
        "titulo": "Servicio de soporte",
        "fecha_fin_efectiva": fin,
        **campos,
    }


def por_fecha(filas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """El orden de ``load_para_retencion``: cronológico por adjudicación."""
    return sorted(filas, key=lambda f: str(f["fecha_adjudicacion"]))


def construir(adjudicaciones: list[dict[str, Any]], **kwargs: Any) -> list[rl.ParRetencion]:
    """``construir_pares`` con el histórico inyectado."""
    with (
        patch.object(rl, "_cargar_adjudicaciones", return_value=adjudicaciones),
        patch.object(rl, "_eventos_por_licitacion", return_value={}),
    ):
        return rl.construir_pares(**kwargs)


# Dos grafías del mismo órgano, uno None y uno vacío.
_ORGANOS = ("Ayuntamiento de Madrid", "AYUNTAMIENTO DE MADRID", "Diputación de Toledo", None, "")
# Segmentos densos, y CPV sin 4 dígitos («4500» sí vale), alfanumérico, con espacios y None.
_CPVS = ("72000000", "72200000", "48000000", "4500", "7", "ABCD1234", " 7220 ", None)


def fila_aleatoria(rnd: Random, lic_id: str, fecha: str, fin: str | None, titulo: str) -> Any:
    """Una adjudicación con los casos raros de los datos reales.

    ``empresa_id`` 0 es falsy: el HHI lo agrupa por nombre y la cuota por id. Los
    importes llevan decimales arbitrarios porque la suma de floats depende del orden,
    que es lo que la paridad exacta tiene que respetar.
    """
    return adjudicacion(
        lic_id,
        rnd.choice((None, 0, 1, 2, 3)),
        fecha,
        fin,
        nombre=rnd.choice(("Empresa A", "Empresa B", "UTE X", None)),
        importe_adjudicado=rnd.choice(
            (None, 0, 0.0, round(rnd.uniform(1_000, 2_000_000), 2), rnd.uniform(1, 1e6))
        ),
        organo=rnd.choice(_ORGANOS),
        cpv=rnd.choice(_CPVS),
        importe=rnd.choice((None, 0, rnd.uniform(1_000, 3_000_000))),
        titulo=titulo,
    )


def con_hora(rnd: Random, fecha: str) -> str:
    return f"{fecha} {rnd.randrange(24):02d}:{rnd.randrange(60):02d}"


#: Las features que dependen del histórico, para comprobar que una paridad no es la
#: de dos diccionarios vacíos.
_DEL_HISTORICO = (
    "antiguedad_relacion_meses",
    "contratos_previos_organo",
    "cuota_segmento",
    "hhi_segmento",
)


def columnas_vacias(features: list[dict[str, float | None]]) -> list[str]:
    """Las columnas del histórico que no valen nada en ninguna fila."""
    return [c for c in _DEL_HISTORICO if not any(f[c] for f in features)]


def eventos_de(adjudicaciones: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Modificaciones y prórrogas para uno de cada cuatro expedientes."""
    ids = sorted({str(a["licitacion_id"]) for a in adjudicaciones})
    return {lic: {"modificacion": i % 3, "prorroga": i % 2} for i, lic in enumerate(ids[::4])}


class RepoRetencion:
    """``PrediccionesRepository`` de mentira que registra lo que se guarda."""

    def __init__(self, purgadas: int = 0) -> None:
        self.llamadas: list[tuple[list[tuple[Any, ...]], str]] = []
        self.purgadas = purgadas
        self.historico: list[tuple[Any, ...]] = []

    def guardar_retencion(self, filas, *, computed_at):
        self.llamadas.append((list(filas), computed_at))
        return {"escritas": len(filas), "purgadas": self.purgadas}

    def registrar_retencion(self, filas):
        self.historico += filas

    def historico_retencion(self, licitacion_ids):
        return []
