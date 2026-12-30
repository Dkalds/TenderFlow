"""Política de retención de datos — script CLI.

La lógica de retención vive en ``scheduler.retention``. Este script es el
entrypoint CLI para ejecución manual o desde cron externo.

Tablas afectadas (NO toca licitaciones ni adjudicaciones): las de
``scheduler.retention.POLITICA_RETENCION``. Los plazos por defecto son los
publicados en ``docs/SECURITY.md``; los flags ``--*-days`` los sobrescriben
para una ejecución puntual.

Uso:
    python scripts/retention_cleanup.py           # dry-run (muestra qué borraría)
    python scripts/retention_cleanup.py --apply   # ejecuta la purga
    python scripts/retention_cleanup.py --apply --runs-days 60
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Asegurar que el root del proyecto está en sys.path para importación standalone
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from scheduler.retention import POLITICA_RETENCION, run_retention  # noqa: E402

#: Flag ``--<nombre>-days`` → tabla cuyo plazo sobrescribe.
_FLAGS = {
    "runs": "extraction_runs",
    "audit": "audit_log",
    "dlq": "failed_extractions",
    "history": "licitaciones_history",
    "access": "access_log",
    "idempotency": "idempotency_keys",
    "webhook-deliveries": "webhook_deliveries",
}


def _corte(dias: int) -> str:
    """``>90d``, o ``sin purga`` con 0: un ``>0d`` se lee como «borra todo»."""
    return "sin purga" if dias == 0 else f">{dias}d"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Purga de datos históricos por política de retención"
    )
    parser.add_argument(
        "--apply", action="store_true", help="Ejecutar la purga (sin este flag es dry-run)"
    )
    politica = {regla.tabla: regla.dias for regla in POLITICA_RETENCION}
    for flag, tabla in _FLAGS.items():
        parser.add_argument(
            f"--{flag}-days",
            dest=tabla,
            type=int,
            default=politica[tabla],
            help=f"Retención {tabla} (días)",
        )
    args = parser.parse_args()
    plazos = {tabla: getattr(args, tabla) for tabla in _FLAGS.values()}

    mode = "APLICANDO" if args.apply else "DRY-RUN"
    print(f"\n[retention] {mode} — política de retención de datos")
    for tabla, dias in plazos.items():
        solo = " (solo resueltos)" if tabla == "failed_extractions" else ""
        print(f"  {tabla + ':':<21} {_corte(dias)}{solo}")
    print("  rate_limits:          expiradas")
    print()

    results = run_retention(apply=args.apply, plazos=plazos)

    total = sum(v for v in results.values() if v >= 0)
    if args.apply:
        print(f"\n[retention] {total:,} registros purgados en total.")
    else:
        print(f"\n[retention] {total:,} registros serían purgados. Usa --apply para ejecutar.")

    fallidas = sorted(t for t, n in results.items() if n == -1)
    if fallidas:
        print(f"[retention] ERROR en: {', '.join(fallidas)} (ver el log)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
