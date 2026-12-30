"""Backfill por lotes de las sombras ``<columna>_ts`` de ``v159``.

Rellena cada sombra a partir de su columna de texto, recorriendo la tabla por
su clave primaria en lotes de una transacción cada uno. Idempotente y
reanudable: solo reescribe las filas cuya sombra **diverge** del texto, y
``--desde`` retoma desde la última clave impresa.

Se corre en la ventana de ``docs/runbooks/fechas-ts-ventana.md``: **después**
de ``v159`` y del despliegue con la escritura dual de ``licitaciones`` (los
triggers de las demás tablas nacen con la migración), y **antes** de ``v160``
(el índice).

Uso::

    python -m scripts.backfill_fechas_ts --verificar                 # todas, solo cuenta
    python -m scripts.backfill_fechas_ts                             # rellena todas
    python -m scripts.backfill_fechas_ts --tabla licitaciones --lote 2000 --pausa 0.2
    python -m scripts.backfill_fechas_ts --tabla documentos --desde 41234

Salida 0 si terminó (y, con ``--verificar``, sin divergencias); 1 si la
verificación encontró divergencias; 2 si un lote agotó los reintentos.

El SQL vive en ``db/fechas_ts.py`` (ADR-022): este script solo orquesta.
"""

from __future__ import annotations

import argparse
import sys
import time

from db.fechas_ts import (
    TABLAS,
    Lote,
    TablaFechas,
    cursor_de_texto,
    detalle_verificacion,
    rellenar_lote,
    tabla,
    verificar_lote,
)
from scripts._lotes import LoteBloqueadoError, anadir_argumentos, recorrer


def _recorrer(t: TablaFechas, args: argparse.Namespace) -> int:
    """Recorre una tabla. Devuelve el código de salida parcial (0 o 1)."""
    verificar: bool = args.verificar
    lotes = filas = afectadas = 0
    claves = detalle_verificacion(t)
    detalle = dict.fromkeys(claves, 0)
    inicio = time.monotonic()
    verbo = "divergentes" if verificar else "reescritas"
    print(f"== {t.nombre}")

    def paso(cursor: str | int) -> Lote:
        if verificar:
            return verificar_lote(t.nombre, cursor, args.lote)
        return rellenar_lote(t.nombre, cursor, args.lote)

    for lote in recorrer(
        paso,
        args,
        lambda lote: f"{lote.filas} filas · {lote.afectadas} {verbo}",
        nombre="fechas_ts",
        desde=cursor_de_texto(t, args.desde),
        reanudar=f"--tabla {t.nombre} ",
    ):
        lotes += 1
        filas += lote.filas
        afectadas += lote.afectadas
        for clave, valor in lote.detalle.items():
            detalle[clave] += valor

    duracion = time.monotonic() - inicio
    print(f"{t.nombre}: {lotes} lotes · {filas} filas · {afectadas} {verbo} · {duracion:.0f} s")
    if verificar:
        for clave in claves:
            print(f"  {clave}: {detalle[clave]}")
        return 1 if afectadas else 0
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "--tabla",
        choices=[t.nombre for t in TABLAS],
        help="una sola tabla (default: todas las que admiten backfill)",
    )
    anadir_argumentos(parser, lote=5000, clave="valor de la clave")
    parser.add_argument(
        "--verificar", action="store_true", help="no escribe: cuenta divergencias por sombra"
    )
    args = parser.parse_args(argv)
    if args.lote <= 0:
        parser.error("--lote tiene que ser positivo")
    if args.desde and not args.tabla:
        parser.error("--desde exige --tabla: cada tabla tiene su propia clave")

    if args.tabla:
        elegidas = [tabla(args.tabla)]
        if not elegidas[0].backfill and not args.verificar:
            parser.error(f"{args.tabla} no admite backfill (la rellena v159); usá --verificar")
    else:
        elegidas = [t for t in TABLAS if t.backfill or args.verificar]

    try:
        return max(0, *[_recorrer(t, args) for t in elegidas])
    except LoteBloqueadoError:
        return 2


if __name__ == "__main__":
    sys.exit(main())
