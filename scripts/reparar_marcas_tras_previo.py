"""Devuelve al Radar las licitaciones marcadas como duplicadas de su anuncio previo.

Hasta el 2026-12-01 el dedupe elegía canónica a la fila más antigua, así que un
anuncio previo (``PRE``) o una consulta (``CPM``) podía quedarse con la marca de
canónica y la licitación que anunciaba salía del Radar y de las métricas como
su duplicada. Desde ese día no se marcan esos pares
(``services.dedupe._tapa_a_una_licitacion``); este script repara las marcas que
ya estaban escritas: las pasa a ``rejected``, como haría un humano desde la cola
de revisión. Solo toca marcas automáticas (sin ``resolved_at``).

**Lo ejecuta el propietario contra producción** (dato de producción, AGENTS.md
§6). Por defecto solo lista::

    python scripts/reparar_marcas_tras_previo.py            # lista, no escribe
    python scripts/reparar_marcas_tras_previo.py --aplicar  # rechaza las marcas

Requiere ``DATABASE_URL``. Es idempotente: una marca rechazada ya no se lista.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

RESUELTO_POR = "scripts/reparar_marcas_tras_previo.py"


class _Repo(Protocol):
    # `Any`: es la forma de fila que devuelve el repositorio real.
    def marcas_tras_un_anuncio_previo(
        self, estados_previos: Sequence[str]
    ) -> list[dict[str, Any]]: ...
    def rechazar_marcas(self, licitacion_ids: Sequence[str], *, resolved_by: str) -> int: ...


def reparar(repo: _Repo, *, aplicar: bool) -> tuple[list[dict[str, Any]], int]:
    """Las marcas encontradas y cuántas se rechazaron (0 sin ``aplicar``)."""
    from services.classification import ESTADOS_PRE_LICITACION

    marcas = repo.marcas_tras_un_anuncio_previo(ESTADOS_PRE_LICITACION)
    if not aplicar or not marcas:
        return marcas, 0
    ids = [str(m["licitacion_id"]) for m in marcas]
    return marcas, repo.rechazar_marcas(ids, resolved_by=RESUELTO_POR)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--aplicar", action="store_true", help="rechaza las marcas listadas")
    args = parser.parse_args(argv)

    from db.repositories import dedupe

    marcas, rechazadas = reparar(dedupe, aplicar=args.aplicar)
    for m in marcas:
        print(
            f"{m['licitacion_id']} ({m['fuente_duplicada']}, {m['estado_duplicada']}) "
            f"tras {m['canonical_id']} ({m['estado_canonica']}) [{m['status']}]"
        )
    accion = f"rechazadas: {rechazadas}" if args.aplicar else "sin --aplicar no se escribe nada"
    print(f"marcas: {len(marcas)}; {accion}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
