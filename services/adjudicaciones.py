"""Servicio de adjudicaciones — acceso de lectura para API y jobs.

Centraliza la lógica de carga de adjudicaciones, delegando en
``db/repositories/adjudicaciones.py`` para queries SQL. Las analíticas ya NO
pasan por aquí: agregan en Postgres o consumen proyecciones acotadas del
repositorio (ADR-023) — el loader full-table ``load_raw_adjudicaciones``, su
caché y el loader enriquecido sin consumidores se retiraron al migrar el
último endpoint, junto con el cortacircuitos de Render que los bloqueaba.
"""

from __future__ import annotations

from db.repositories.adjudicaciones import AdjudicacionRepository

load_for_competitors = AdjudicacionRepository().load_for_competitors
