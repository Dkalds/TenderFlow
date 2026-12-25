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
from dataclasses import replace
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from config.keywords import etiquetas_con_senal_firme  # noqa: E402
from db.etiquetas_sap import candidatas_sap  # noqa: E402
from db.upsert import Licitacion, upsert_licitaciones  # noqa: E402
from scraper.filters import matches_technology  # noqa: E402
from scraper.puerta_tecnologica import tiene_cpv_ti  # noqa: E402


def _con(csv: str | None, nuevos: list[str]) -> str:
    """El CSV con ``nuevos`` añadidos, ordenado como lo escribe la ingesta."""
    return ",".join(sorted({v.strip() for v in (csv or "").split(",") if v.strip()} | set(nuevos)))


def reetiquetada(lic: Licitacion) -> Licitacion | None:
    """La fila con ``SAP``, o ``None`` si la regla de la ingesta no se la da."""
    if not tiene_cpv_ti(lic.cpv):
        return None
    descripcion = lic.descripcion if lic.fuente == "ted" else None
    _, coincidencias = matches_technology(lic.titulo, descripcion)
    keywords = etiquetas_con_senal_firme(coincidencias, cpv_ti=True).get("SAP")
    if not keywords:
        return None
    # Las columnas ML van a `None`, como en un conector: el upsert conserva las de
    # la base, que `ml-scoring.yml` puede estar escribiendo a la vez.
    return replace(
        lic,
        tecnologia=_con(lic.tecnologia, ["SAP"]),
        raw_keywords=_con(lic.raw_keywords, list(keywords)),
        ml_proba=None,
        ml_tecnologias=None,
        ml_proba_max=None,
        ml_tech_principal=None,
    )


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
