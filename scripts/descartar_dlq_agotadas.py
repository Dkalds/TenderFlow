"""Descarta de una vez las entradas agotadas de la DLQ, tras haberlas mirado.

Una entrada agotada ya avisó al agotarse (``scheduler.dlq_retry``) y desde el
2026-12-01 no cuenta para el umbral del healthcheck, pero sigue en la vista de
agotadas de Administración hasta que alguien la reencola o la descarta, y la
consola solo descarta de una en una (``POST /admin/dlq/{id}/descartar``). Este
script es esa misma operación por lotes, con su ``dlq.discarded`` en
``audit_log`` por entrada.

Medido en producción el 2026-12-01 (MCP de solo lectura): 58 agotadas, 47 de
antes de octubre; casi todas ``UndefinedColumn`` de los desfases de schema de
julio a septiembre, ya cerrados, y 16 ``ConnectTimeout`` del TACRC.

**Lo ejecuta el propietario contra producción** (dato de producción, AGENTS.md
§6). Por defecto solo cuenta, agrupado por fuente y tipo de error::

    python scripts/descartar_dlq_agotadas.py                        # cuenta
    python scripts/descartar_dlq_agotadas.py --antes-de 2026-10-01  # cuenta las viejas
    python scripts/descartar_dlq_agotadas.py --aplicar              # descarta

Requiere ``DATABASE_URL``. Solo selecciona agotadas; las abiertas no se listan.
Es idempotente: una segunda pasada no encuentra nada que descartar.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from db.audit import log_event  # noqa: E402
from db.dlq import discard, list_exhausted  # noqa: E402
from shared.audit_events import DLQ_DISCARDED  # noqa: E402
from shared.dates import instante_utc  # noqa: E402

#: Más que cualquier DLQ real (58 el 2026-12-01): ``list_exhausted`` pide un límite.
_TOPE = 100_000


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "--antes-de",
        metavar="AAAA-MM-DD",
        help="Solo las creadas antes de este día (UTC). Por defecto, todas las agotadas.",
    )
    parser.add_argument(
        "--aplicar",
        action="store_true",
        help="Descarta de verdad. Sin esta opción solo se cuenta lo que se descartaría.",
    )
    args = parser.parse_args(argv)

    corte = instante_utc(args.antes_de) if args.antes_de else None
    if args.antes_de and corte is None:
        parser.error(f"--antes-de no es una fecha: {args.antes_de!r}")

    entradas = []
    for fila in list_exhausted(_TOPE):
        creada = instante_utc(fila.get("created_at"))
        if corte is None or (creada is not None and creada < corte):
            entradas.append(fila)

    grupos = Counter((str(f["fuente"]), str(f.get("error_type") or "")) for f in entradas)
    print(f"Agotadas que se descartarían: {len(entradas)}.")
    for (fuente, error_type), n in grupos.most_common():
        print(f"  {n:>5}  {fuente:<32} {error_type}")

    if not args.aplicar:
        if entradas:
            print("Sin escribir nada. Repetí con --aplicar.")
        return 0

    descartadas = 0
    for fila in entradas:
        previo = discard(int(fila["id"]))
        # Como la consola: se audita todo lo que se cierra. Una que alguien
        # reencoló mientras tanto llega «abierta» y se cierra igual, con rastro.
        if previo in ("abierta", "agotada"):
            descartadas += 1
            log_event(
                event_type=DLQ_DISCARDED,
                actor="script:descartar_dlq_agotadas",
                resource=f"failed_extraction:{fila['id']}",
                detail=f"estado_previo={previo}",
            )
    print(f"Descartadas: {descartadas}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
