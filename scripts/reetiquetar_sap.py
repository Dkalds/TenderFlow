"""Añade ``SAP`` a las licitaciones guardadas que la perdieron con la regla vieja.

Hasta el 2026-12-24 «Licencias del ERP SAP» se guardaba solo como ``ERP``. La
ingesta ya lo corrige (``config.keywords.etiquetas_con_senal_firme``), pero
``tecnologia`` no cambia en las filas guardadas hasta que su fuente las vuelve
a publicar. Este script les aplica la misma regla: solo con CPV 48/72, y solo
añade ``SAP``, sin quitar ni cambiar ninguna otra etiqueta.

Uso::

    python -m scripts.reetiquetar_sap            # lista, no escribe
    python -m scripts.reetiquetar_sap --aplicar  # escribe

Escribe por ``upsert_licitaciones``, con la fila tal como la leyó: no lo lances
a la vez que la ingesta, que podría actualizar una de estas filas entre la
lectura y la escritura. El upsert recalcula ``importe_num`` y recorta a día
``fecha_publicacion``; el 2026-12-25 eso no cambiaba nada en ninguna de las 84
filas a reetiquetar. La lista lleva las etiquetas anteriores, que es lo que
haría falta para deshacerlo. Una segunda pasada no encuentra nada.

De TED solo se guarda el primer CPV del aviso: si el 48/72 era otro, la fila se
queda sin la etiqueta hasta que TED la republique.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from db.etiquetas_sap import candidatas_sap  # noqa: E402
from db.upsert import Licitacion, upsert_licitaciones  # noqa: E402
from scraper.reglas_guardadas import reetiquetada  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--aplicar", action="store_true", help="Escribe (sin él, solo lista)")
    args = parser.parse_args(argv)

    candidatas = candidatas_sap()
    cambios: list[Licitacion] = []
    for lic in candidatas:
        nueva = reetiquetada(lic)
        if nueva is None:
            continue
        cambios.append(nueva)
        titulo = " ".join(lic.titulo.split())[:100]
        print(f"{lic.id_externo} | {lic.tecnologia} -> {nueva.tecnologia} | {titulo}")

    print(f"Con «sap» y sin la etiqueta: {len(candidatas)}; a reetiquetar: {len(cambios)}.")
    if not args.aplicar:
        print("Nada se ha escrito. Repetí con --aplicar para aplicarlo.")
        return 0
    _, reescritas = upsert_licitaciones(cambios)
    print(f"Reetiquetadas: {reescritas}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
