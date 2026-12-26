"""Edad de los secretos en el plano de Actions, y el aviso de todos los planos.

``python -m scheduler.jobs.secretos_edad`` (``secretos.yml``, a diario). Mide los
secretos que el workflow le pasa por entorno y avisa de los que han cruzado los
80 o los 90 días, incluidos los que midió la API (``scheduler/custodia.py``): un
solo emisor para que un secreto que vive en los dos sitios no avise dos veces.

El detalle va solo en el correo: el repositorio es público y sus runs también, y
qué credencial lleva meses sin rotar no es algo que publicar.
"""

from __future__ import annotations

import sys

from config.settings import settings
from db import job_locks  # noqa: F401 — registra las ventanas de cooldown del aviso
from db.schema_revision import diagnosticar
from observability.acciones_github import anotar
from observability.logging import configure_logging
from services.secretos_edad import AVISO_DIAS, avisar, medir

_TITULO = "Edad de los secretos"


def main() -> int:
    configure_logging()
    if not settings.SECRETOS_EDAD_ENABLED:
        anotar("notice", _TITULO, "Apagada con SECRETOS_EDAD_ENABLED.")
        return 0
    schema = diagnosticar()
    if schema.resultado == "behind":
        # Del schema por detrás ya avisa el healthcheck: aquí no es un fallo.
        anotar("notice", _TITULO, f"Sin medir: falta una migración, schema {schema.estado}.")
        return 0

    recuento = medir("actions")
    viejos = len(avisar())
    anotar(
        "warning" if viejos else "notice",
        _TITULO,
        f"{recuento['comprobados']} comprobados, {recuento['cambiados']} con valor nuevo; "
        f"{viejos} pasan de {AVISO_DIAS} días (el detalle, en el correo de alertas).",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
