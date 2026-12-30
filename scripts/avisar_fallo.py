"""Correo cuando falla un workflow programado: ``python -m scripts.avisar_fallo warn "Título" "Cuerpo"``.

Lo llaman los jobs de aviso de ``security.yml``, ``secretos.yml`` y
``mutation-sample.yml``. El enlace al run llega en ``RUN_URL``. Sin las variables
``ALERT_*``, :func:`observability.alerts.notify` solo escribe al log.
"""

from __future__ import annotations

import os
import sys

from observability.alerts import notify


def main(argv: list[str]) -> int:
    nivel, titulo, cuerpo = argv
    url = os.environ.get("RUN_URL", "")
    notify(nivel, titulo, body=f"{cuerpo}\n\nRun: {url}", run_url=url)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
