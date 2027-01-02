"""Mide de cuántos contratos se sabe de quién depende su organismo.

Uso::

    python scripts/medir_adscripcion.py

Requiere ``DATABASE_URL``. Solo lee. Cierra la entrega si PLACSP y PSCP llegan al
95 % con cadena y los organismos de :data:`EN_DEFENSA` salen en ese ministerio.
"""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from db.repositories import organo_adscripcion as repo  # noqa: E402
from observability.logging import configure_logging  # noqa: E402
from shared.texto import sin_tildes  # noqa: E402

#: Dependen de Defensa sin decirlo en su nombre: lo que se busca a mano no los ve.
EN_DEFENSA = {
    "INTA": "instituto nacional de tecnica aeroespacial",
    "ISDEFE": "ingenieria de sistemas para la defensa",
}


def main() -> int:
    out = sys.stdout.write
    for fila in repo.cobertura():
        partes = (
            f"{nombre} {100 * n / fila.con_clave:.1f} %".replace(".", ",")
            for nombre, n in (
                ("cadena", fila.con_cadena),
                ("ministerio", fila.con_ministerio),
                ("sector", fila.con_sector),
            )
        )
        out(f"{fila.fuente}: {fila.con_clave} contratos; {', '.join(partes)}\n")
    organismos = repo.todas()
    for sigla, buscado in EN_DEFENSA.items():
        hallados = [
            o
            for o in organismos
            if any(buscado in sin_tildes(n).lower() for n in (o.nombre, *o.cadena))
        ]
        for o in hallados:
            out(f"{o.nombre}: {o.ministerio or 'sin ministerio'}\n")
        if not hallados:
            out(f"{sigla}: sin guardar\n")
    return 0


if __name__ == "__main__":
    configure_logging()
    raise SystemExit(main())
