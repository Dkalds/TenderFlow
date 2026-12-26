"""Leer un feed ATOM entero como lo hace la ingesta de PLACSP.

Junta las piezas de producción (``_iter_atom_entries``, ``parse_entry`` y
``parse_adjudicaciones``) sin la BD ni la red del conector.
"""

from __future__ import annotations

from collections.abc import Iterator

from db.database import Adjudicacion, Licitacion
from scraper.codice_parser import parse_adjudicaciones, parse_entry
from scraper.connectors.placsp import _iter_atom_entries


def parse_feed(content: bytes) -> Iterator[tuple[Licitacion, list[Adjudicacion]]]:
    """Cada licitación del feed que pasa el filtro, con sus adjudicaciones."""
    for entry, _ in _iter_atom_entries(content):
        lic = parse_entry(entry)
        if lic is not None:
            yield lic, parse_adjudicaciones(entry, lic.id_externo)
