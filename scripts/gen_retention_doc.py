"""Publica la política de retención en ``docs/SECURITY.md`` (C9.3).

Hasta 2026-09 los plazos vivían como literales en ``scheduler/retention.py`` y
en los ``--*-days`` del CLI, y no aparecían en ningún documento: ni en
``docs/SECURITY.md`` ni en los runbooks. Un plazo que solo existe en el código
no es una política de retención, es un detalle de implementación — y el RGPD
pide poder decir cuánto se conserva cada cosa y por qué.

La fuente es ``scheduler.retention.POLITICA_RETENCION``, que a su vez lee
``RETENTION_*`` de ``config/settings.py``. Este script no conoce ningún plazo.

Uso::

    python scripts/gen_retention_doc.py           # reescribe el bloque
    python scripts/gen_retention_doc.py --check   # falla si está desfasado
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# `ENV=dev` por defecto, y antes de que nada importe `config.settings`.
#
# `POLITICA_RETENCION` cuelga de `Settings`, que en `ENV=prod` exige
# `SIGNING_KEY` para firmar tokens CSRF y OAuth. Eso es correcto para el
# servicio y absurdo para esto: generar una tabla de plazos en un documento no
# firma nada. Sin este defecto, `make check-agent-docs` reventaba en CI con un
# `ValidationError` de un secreto que el runner no tiene ni debe tener —y el
# mensaje hablaba de tokens CSRF, que no tiene nada que ver con lo que falla—.
#
# `setdefault` y no asignación: quien exporte `ENV` a propósito manda.
# Es el mismo criterio que `scripts/check_agent_docs.py` aplica al invocar
# `gen_scopes_doc.py`.
os.environ.setdefault("ENV", "dev")

_DOC = _REPO_ROOT / "docs" / "SECURITY.md"

_BEGIN = "<!-- BEGIN retencion (generado por scripts/gen_retention_doc.py — no editar a mano) -->"
_END = "<!-- END retencion -->"

# Comando que purga cada tabla. `rate_limits` no va por plazo sino por su propia
# columna de expiración, y por eso se nombra aparte en la tabla.
_COMANDO_GENERAL = "`python scripts/retention_cleanup.py --apply`"


def _humaniza(dias: int) -> str:
    if dias == 0:
        return "sin purga"
    if dias == 1:
        return "1 día"
    if dias % 365 == 0:
        anios = dias // 365
        return f"{dias} días ({anios} año{'s' if anios > 1 else ''})"
    if dias % 30 == 0:
        meses = dias // 30
        return f"{dias} días ({meses} mes{'es' if meses > 1 else ''})"
    return f"{dias} días"


def render_block() -> str:
    from scheduler.retention import POLITICA_RETENCION

    filas = [
        "| Tabla | Plazo | Motivo | Comando |",
        "|---|---|---|---|",
    ]
    for regla in POLITICA_RETENCION:
        plazo = _humaniza(regla.dias)
        if regla.tabla == "rate_limits":
            # Corte fijo en `db.rate_limits.cleanup_expired`: el ajuste que la
            # regla nombra no lo mueve, y un 0 en él no la desactiva.
            plazo = "24 h (fijo)"
            comando = "`python scripts/retention_cleanup.py --apply` (por `ts`, las de más de 24 h)"
        elif regla.tabla == "documentos":
            # El CLI solo hace los `DELETE`; el almacén de objetos lo purga el job.
            comando = "job programado `retention_cleanup` (el CLI no toca el almacén)"
        else:
            comando = _COMANDO_GENERAL
        filas.append(f"| `{regla.tabla}` | {plazo} | {regla.motivo} | {comando} |")

    cabecera = (
        "Los plazos son configuración (`RETENTION_*` en `config/settings.py`, documentados en\n"
        "`.env.example`) y la política vive en `scheduler/retention.py::POLITICA_RETENCION`.\n"
        "Esta tabla se genera con `python scripts/gen_retention_doc.py`; CI la verifica con\n"
        "`--check`, así que no puede quedarse atrás respecto del código que purga.\n\n"
        "El job programado `retention_cleanup` la aplica a diario. Las tablas\n"
        "`licitaciones` y `adjudicaciones` **no** se purgan: son el dato público que el\n"
        "producto existe para conservar."
    )
    return f"{_BEGIN}\n\n{cabecera}\n\n" + "\n".join(filas) + f"\n\n{_END}"


if __name__ == "__main__":
    from scripts._repo import publica_bloque

    sys.exit(publica_bloque(_DOC, (_BEGIN, _END), render_block(), "gen_retention_doc.py"))
