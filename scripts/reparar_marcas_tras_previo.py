"""Devuelve al Radar las licitaciones marcadas como duplicadas de su anuncio previo.

Hasta el 2026-12-01 el dedupe elegía canónica a la fila más antigua, así que un
anuncio previo (``PRE``) o una consulta (``CPM``) podía quedarse con la marca de
canónica y la licitación que anunciaba salía del Radar y de las métricas como
su duplicada. Desde ese día los detectores no escriben esas marcas y el cierre
de cada conector borra las que queden
(``services.dedupe.retirar_marcas_que_tapan``); este script hace lo mismo a
mano, sin esperar a una pasada.

También deshace lo que hizo su primera versión, que pasaba esas marcas a
``rejected`` en vez de borrarlas: ``rejected`` impide para siempre que el
detector vuelva a emparejar el par, también cuando el anuncio pasa a licitación
y entonces sí es el mismo contrato. Solo toca las que rechazó este script.

**Lo ejecuta el propietario contra producción** (dato de producción, AGENTS.md
§6). Por defecto solo lista::

    python scripts/reparar_marcas_tras_previo.py            # lista, no escribe
    python scripts/reparar_marcas_tras_previo.py --aplicar  # borra las marcas

Requiere ``DATABASE_URL``. Es idempotente: una segunda pasada no encuentra nada.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Protocol

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

#: Firma de las marcas que rechazó la primera versión de este script.
RESUELTO_POR = "scripts/reparar_marcas_tras_previo.py"


class _Repo(Protocol):
    # `Any`: es la forma de fila que devuelve el repositorio real.
    def marcas_que_tapan_una_licitacion(self) -> list[dict[str, Any]]: ...
    def retirar_marcas_que_tapan_una_licitacion(self) -> int: ...
    def marcas_rechazadas_por(self, resolved_by: str) -> list[str]: ...
    def borrar_marcas_rechazadas_por(self, resolved_by: str) -> int: ...


def reparar(repo: _Repo, *, aplicar: bool) -> dict[str, Any]:
    """Lo que hay que reparar y, con ``aplicar``, cuántas marcas se borraron."""
    resumen: dict[str, Any] = {
        "tapan": repo.marcas_que_tapan_una_licitacion(),
        "rechazadas": repo.marcas_rechazadas_por(RESUELTO_POR),
        "borradas": 0,
    }
    if aplicar:
        resumen["borradas"] = repo.retirar_marcas_que_tapan_una_licitacion()
        resumen["borradas"] += repo.borrar_marcas_rechazadas_por(RESUELTO_POR)
    return resumen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--aplicar", action="store_true", help="borra las marcas listadas")
    args = parser.parse_args(argv)

    from db.repositories import dedupe

    resumen = reparar(dedupe, aplicar=args.aplicar)
    for m in resumen["tapan"]:
        print(
            f"tapa: {m['licitacion_id']} ({m['fuente_duplicada']}, {m['estado_duplicada']}) "
            f"tras {m['canonical_id']} ({m['estado_canonica']}) [{m['status']}]"
        )
    for licitacion_id in resumen["rechazadas"]:
        print(f"rechazada por este script: {licitacion_id}")
    total = len(resumen["tapan"]) + len(resumen["rechazadas"])
    accion = (
        f"borradas: {resumen['borradas']}" if args.aplicar else "sin --aplicar no se escribe nada"
    )
    print(f"marcas: {total}; {accion}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
