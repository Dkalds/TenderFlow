"""Backfill por lotes de las columnas sombra del núcleo tipado (T2, ``v133``).

Rellena ``fecha_publicacion_ts``, ``fecha_limite_ts``, ``importe_num`` y
``duracion_valor_num`` a partir de sus columnas viejas, recorriendo
``licitaciones`` por ``id_externo`` en lotes de una transacción cada uno. Es
idempotente y reanudable: sólo reescribe las filas cuya sombra **diverge** de
su columna vieja, y ``--desde`` retoma desde la última clave impresa.

Se corre en la ventana que describe ``docs/runbooks/nucleo-tipado-ventana.md``,
**después** de desplegar el código con la escritura dual (si no, las filas que
la ingesta toque durante el backfill quedan con la sombra desfasada; la
verificación las encontraría y un segundo pase las arreglaría, pero es trabajo
tirado) y **antes** de ``v134`` (los índices).

Uso::

    python -m scripts.backfill_nucleo_tipado --verificar          # sólo cuenta
    python -m scripts.backfill_nucleo_tipado                      # rellena
    python -m scripts.backfill_nucleo_tipado --lote 2000 --pausa 0.2
    python -m scripts.backfill_nucleo_tipado --desde 'placsp:12345' --max-lotes 50

Salida 0 si terminó (y, con ``--verificar``, si no hay divergencias); 1 si la
verificación encontró divergencias; 2 si un lote agotó los reintentos.

El SQL vive en ``db/nucleo_tipado.py`` (ADR-022): este script sólo orquesta.
"""

from __future__ import annotations

import argparse
import sys
import time

from db.nucleo_tipado import DETALLE_VERIFICACION, Lote, rellenar_lote, verificar_lote
from scripts._lotes import LoteBloqueadoError, anadir_argumentos, recorrer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    anadir_argumentos(parser, lote=5000, clave="id_externo")
    parser.add_argument(
        "--verificar", action="store_true", help="no escribe: cuenta divergencias por sombra"
    )
    args = parser.parse_args(argv)
    if args.lote <= 0:
        parser.error("--lote tiene que ser positivo")

    lotes = filas = afectadas = 0
    detalle = dict.fromkeys(DETALLE_VERIFICACION, 0)
    inicio = time.monotonic()
    verbo = "divergentes" if args.verificar else "reescritas"

    def paso(cursor: str) -> Lote:
        if args.verificar:
            return verificar_lote(cursor, args.lote)
        return rellenar_lote(cursor, args.lote)

    def describir(lote: Lote) -> str:
        return f"{lote.filas} filas · {lote.afectadas} {verbo}"

    try:
        for lote in recorrer(paso, args, describir, nombre="nucleo_tipado", desde=args.desde):
            lotes += 1
            filas += lote.filas
            afectadas += lote.afectadas
            for clave, valor in lote.detalle.items():
                detalle[clave] += valor
    except LoteBloqueadoError:
        return 2

    duracion = time.monotonic() - inicio
    print()
    print(f"{lotes} lotes · {filas} filas · {afectadas} {verbo} · {duracion:.0f} s")
    if args.verificar:
        for clave in DETALLE_VERIFICACION:
            print(f"  {clave}: {detalle[clave]}")
        return 1 if afectadas else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
