"""Piezas comunes de los tests de los evals (``scripts/eval_*.py`` y ``tests/eval/``)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from services.rag.ficha_golden import CasoGolden, escribir_golden, escribir_paginas

# Sin credenciales: basta una URL no vacía que no resuelva a ningún host.
URL_PRODUCCION = "postgresql://prod.invalid:5432/tenderflow?sslmode=verify-full"


def fijar_database_url(monkeypatch: pytest.MonkeyPatch, url: str = URL_PRODUCCION) -> None:
    """La URL en el entorno y en ``settings``, y lo que ``main()`` toca, restaurado al salir."""
    from config import settings

    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(settings, "DATABASE_URL", SecretStr(url))
    # `main()` añade la raíz del repo a `sys.path`; que no se quede puesta.
    monkeypatch.setattr(sys, "path", [*sys.path])


def prohibir_conexiones(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Hace fallar toda conexión a la BD y devuelve la lista de los intentos."""
    import psycopg

    import db.connection as conexion

    intentos: list[str] = []

    def _prohibida(*_args: object, **_kwargs: object) -> Any:
        intentos.append("conexión")
        raise AssertionError("el eval intentó abrir una conexión a la BD")

    # `_get_conn` es el embudo de `connect()` y `connect_read()`; `psycopg.connect`,
    # el de una conexión cruda.
    monkeypatch.setattr(conexion, "_get_conn", _prohibida)
    monkeypatch.setattr(psycopg, "connect", _prohibida)
    return intentos


def criterio(peso: float, nombre: str, cita: str, *, pagina: int = 1) -> dict[str, Any]:
    return {
        "name": nombre,
        "description": "Criterio de adjudicación",
        "weight_pct": peso,
        "criterion_type": "other",
        "confidence": 0.9,
        "evidence": [{"documento_id": 7, "page_number": pagina, "quote": cita}],
    }


PRECIO = criterio(
    60, "Precio", "El criterio precio tendrá una ponderación del 60 por ciento del total"
)
CALIDAD = criterio(
    40, "Calidad", "La calidad técnica de la oferta se valorará con hasta cuarenta puntos"
)
MEJORAS = criterio(
    5, "Mejoras", "Se valorarán las mejoras ofertadas sin coste para la Administración"
)


def crear_caso(
    raiz: Path,
    nombre: str,
    *,
    completo: bool = True,
    hechos: list[dict[str, Any]] | None = None,
    veredicto: str | None = "correcto",
    paginas: list[dict[str, Any]] | None = None,
) -> Path:
    """Un caso golden en disco: por defecto, precio y calidad citados en su única página."""
    golden = CasoGolden.model_validate(
        {
            "licitacion_id": nombre,
            "completo": completo,
            "capturado_el": "2026-10-11",
            "extraction_version": "tender-facts-v6",
            "model": "modelo-x",
            "status_origen": "extracted",
            "hechos": {
                "award_criteria": [
                    {"veredicto": veredicto, "hecho": h} for h in hechos or [PRECIO, CALIDAD]
                ]
            },
        }
    )
    texto = " ".join(f"{h['evidence'][0]['quote']}." for h in (PRECIO, CALIDAD, MEJORAS))
    pagina = {"documento_id": 7, "page_number": 1, "tipo": "legal", "texto": texto}
    escribir_golden(raiz / nombre, golden)
    escribir_paginas(raiz / nombre, paginas or [pagina])
    return raiz / nombre
