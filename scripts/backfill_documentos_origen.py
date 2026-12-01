"""Backfill de ``documentos.origen`` (v194), por lotes.

La migración solo crea la columna: rellenarla en la misma transacción que el
``ADD COLUMN`` bloquearía la tabla de los pliegos mientras durase. Hasta que
este script pase, las filas antiguas tienen ``origen`` nulo y ninguna pasada
las da de baja. Idempotente: solo toca filas sin ``origen``.

    python scripts/backfill_documentos_origen.py [--desde ID] [--lote N]
"""

from __future__ import annotations

import argparse

from db.repositories.documentos import DocumentosRepository
from observability.logging import get_logger

log = get_logger(__name__)


def rellenar(*, desde: int = 0, lote: int = 5000) -> int:
    """Rellena lote a lote y devuelve cuántas filas escribió."""
    repo = DocumentosRepository()
    total = 0
    while True:
        escritas, ultimo = repo.rellenar_origen_lote(desde_id=desde, lote=lote)
        if ultimo is None:
            return total
        total += escritas
        desde = ultimo
        log.info("documentos_origen_lote", hasta_id=desde, filas=escritas, total=total)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Backfill de documentos.origen (v194)")
    p.add_argument("--desde", type=int, default=0, help="Empieza tras este id")
    p.add_argument("--lote", type=int, default=5000)
    args = p.parse_args(argv)
    print(f"Filas con origen: {rellenar(desde=args.desde, lote=args.lote)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
