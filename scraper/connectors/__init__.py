"""Framework de conectores multi-fuente (ADR-009).

Cada fuente implementa el contrato ``Connector`` (fetch + parse); el runner
genérico aporta cursores incrementales, upsert idempotente con historial,
DLQ, resolución de empresas e invalidación de caché.

El inventario de fuentes (``REGISTERED_SOURCES``, su frescura y la cobertura
declarada, ``FUERA_DE_ALCANCE``) vive en :mod:`shared.fuentes` y se reexporta
aquí: son datos puros que leen también la API y ``services/``, que no importan
del paquete de ingesta.

Los conectores se importan de su módulo, no de aquí: arrastrarían ``lxml`` a
quien solo quiere el inventario.
"""

from __future__ import annotations

from shared.fuentes import (
    FUERA_DE_ALCANCE,
    REGISTERED_SOURCES,
    REGISTERED_SOURCES_BY_ID,
    VIA_DE_ENTRADA_FUERA_DE_ALCANCE,
    AmbitoExcluido,
    EstadoCobertura,
    RegisteredSource,
)

__all__ = [
    "FUERA_DE_ALCANCE",
    "REGISTERED_SOURCES",
    "REGISTERED_SOURCES_BY_ID",
    "VIA_DE_ENTRADA_FUERA_DE_ALCANCE",
    "AmbitoExcluido",
    "EstadoCobertura",
    "RegisteredSource",
]
