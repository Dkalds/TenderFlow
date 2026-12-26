"""Separa las fichas de empresa que juntaron a varias bajo un NIF enmascarado.

Qué hace y con qué criterio: ``services.empresas_mezcladas``. Al terminar vacía la
cola de empresas dudosas, que esperaba a esto para las que apuntaban a una de esas
fichas (``services.empresas_dudosas.resolver_cola``).

Uso::

    python -m scripts.separar_empresas_mezcladas            # cuenta, no escribe
    python -m scripts.separar_empresas_mezcladas --aplicar  # separa y vacía la cola

Se lanza una vez, desde el workflow «Operaciones manuales de datos». Es
idempotente: una segunda pasada no encuentra fichas que separar.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from config import settings  # noqa: E402
from services.empresas_dudosas import resolver_cola  # noqa: E402
from services.empresas_mezcladas import separar_empresas_mezcladas  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--aplicar", action="store_true", help="Escribe (sin él, solo cuenta)")
    args = parser.parse_args(argv)

    r = separar_empresas_mezcladas(aplicar=args.aplicar)
    print(
        f"Fichas con NIF enmascarado o de relleno: {r.fichas}; "
        f"con más de una empresa dentro: {r.mezcladas}.\n"
        f"{'Separadas' if args.aplicar else 'Se separarían'} {r.empresas_separadas} empresas con "
        f"{r.adjudicaciones_movidas} adjudicaciones; nombres sin contratos "
        f"{'retirados' if args.aplicar else 'que se retirarían'}: {r.nombres_retirados}."
    )
    if not args.aplicar:
        print("Nada se ha escrito. Repetir con --aplicar para separarlas.")
        return 0
    if settings.EMPRESAS_DUDOSAS_AUTO:
        cola = resolver_cola(presupuesto_s=None)
        print(
            f"Cola de empresas dudosas: {cola.pendientes} pendientes; {cola.unidas} unidas, "
            f"{cola.separadas} separadas, {cola.en_espera} siguen esperando."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
