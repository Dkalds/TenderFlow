"""Saca del radar los negativos que sembró el entrenamiento del clasificador SAP.

``db.semillas.insertar_negativos`` los guardaba sin ``analysis_universe``, y una
fila sin universo cuenta como tecnología: hidrantes y vehículos entraban en la
predicción de baja, en los agregados y en la superficie pública. Desde el
2026-12-26 los inserta con el suyo; este pase lo pone a los que ya están y borra
sus predicciones de baja. Medido ese día en producción: 2.615 licitaciones
(siembras del 2026-05-11, 2026-09-04 y 2026-11-22), ninguna con adjudicaciones,
documentos ni CPV del universo de ingesta (48/72/32). Cuatro tienen etiqueta del
clasificador de tecnologías y siguen en los listados que la admiten.

Por defecto solo cuenta. Es una transacción e idempotente.

**Orden de despliegue.** Correrlo *después* de desplegar: el código anterior no
conoce ese universo y dejaría los negativos fuera del entrenamiento SAP.

Uso::

    python -m scripts.backfill_universo_negativos              # cuenta, no escribe
    python -m scripts.backfill_universo_negativos --aplicar

El SQL vive en ``db/semillas.py`` (ADR-022): este script solo orquesta.
"""

from __future__ import annotations

import argparse

from db.semillas import declarar_universo_negativos


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--aplicar", action="store_true", help="escribe (por defecto solo cuenta)")
    args = parser.parse_args(argv)

    licitaciones, predicciones = declarar_universo_negativos(escribir=args.aplicar)
    print(f"Negativos sin universo: {licitaciones} · sus predicciones de baja: {predicciones}")
    print("Corregidos." if args.aplicar else "Sin --aplicar: no se ha escrito nada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
