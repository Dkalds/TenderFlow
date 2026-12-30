"""Verifica íntegramente la cadena de auditoría de la base de datos activa.

La comprobación delega en db.audit.verify_hash_chain: valida continuidad,
HMAC de cada registro moderno y la cabecera firmada (hash final y número de
filas). Esta última es la que hace detectables borrados al final de la cadena.
Tras una purga de retención la cadena arranca en el ancla firmada que la propia
purga deja en ``audit_chain_state``, no en ``genesis``.

Verifica la BD a la que apunta ``DATABASE_URL``. Desde ADR-021 Postgres es el
único motor, así que ya no hay ``--db-path``: apuntá ``DATABASE_URL`` a la
instancia que quieras verificar.

Uso:
    DATABASE_URL=postgresql://... python scripts/verify_audit_chain.py

No admite verificaciones parciales: omitir filas invalidaría la comprobación
de continuidad y de la cabecera firmada.

Hay dos cadenas independientes: la general (``audit_log``) y la del MCP
(``mcp_audit_log``), que se pide con ``--cadena mcp``.

Dar una rotura por investigada (docs/runbooks/incident-playbooks.md §8), desde la
shell de la API en Render, que tiene ``AUDIT_HMAC_KEY``:
    python scripts/verify_audit_chain.py --reconocer-hasta ID --motivo "qué se concluyó"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def verify_chain(cadena: str = "general") -> int:
    """Verifica la BD activa sin modificarla y devuelve un código de salida."""
    from db.database import close_pool

    try:
        from db.audit import CADENA_GENERAL, CADENA_MCP, verify_hash_chain

        result = verify_hash_chain(CADENA_MCP if cadena == "mcp" else CADENA_GENERAL)
    except Exception as exc:  # BD inaccesible, tabla ausente, credenciales…
        print(f"[ERROR] No se pudo verificar la cadena: {exc}")
        return 2
    finally:
        close_pool()

    valid = result.get("valid")
    checked = int(result.get("checked") or 0)
    error = result.get("error")

    print()
    print(f"─── Verificación de cadena de auditoría ({cadena}) ─────────────")
    print(f"  Filas con hash verificadas: {checked}")

    if valid is True:
        print("  Estado: ÍNTEGRA")
        if "reconocida_hasta" in result:
            print(f"  Desde la rotura reconocida en la fila id={result['reconocida_hasta']}")
        return 0
    if valid is False:
        print("  Estado: MANIPULACIÓN O INCONSISTENCIA DETECTADA")
        if error:
            print(f"  Detalle: {error}")
        return 1

    print("  Estado: NO VERIFICABLE")
    if error:
        print(f"  Detalle: {error}")
    return 2


def reconocer(hasta: int, motivo: str, cadena: str = "general") -> int:
    """Reconoce la rotura, pide otra verificación a la API y enseña cómo queda."""
    from config.settings import settings
    from db.audit import CADENA_GENERAL, CADENA_MCP, reconocer_rotura
    from services.jobs import TIPO_CUSTODIA, enqueue

    # Con ENV=dev la cadena se firma con una clave de desarrollo: sobre una base
    # real, eso la dejaría rota de verdad.
    if not settings.AUDIT_HMAC_KEY.get_secret_value():
        print("[ERROR] Falta AUDIT_HMAC_KEY: lanzalo donde esté la clave que firma la cadena.")
        return 2
    try:
        reconocer_rotura(hasta, motivo, CADENA_MCP if cadena == "mcp" else CADENA_GENERAL)
    except (RuntimeError, ValueError) as exc:
        print(f"[ERROR] No se reconoció nada: {exc}")
        return 2
    # El healthcheck lee la última verificación de la API: sin esto seguiría en
    # crítico hasta la de mañana.
    enqueue(TIPO_CUSTODIA, {"ambito": "diario"})
    return verify_chain(cadena)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--cadena", choices=("general", "mcp"), default="general")
    parser.add_argument("--reconocer-hasta", type=int, metavar="ID")
    parser.add_argument("--motivo", default="", help="Obligatorio con --reconocer-hasta.")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Obsoleto: una verificación parcial no es segura.",
    )
    args = parser.parse_args()
    if args.limit is not None:
        print("[ERROR] --limit no es compatible con una verificación de integridad completa.")
        sys.exit(2)
    if args.reconocer_hasta is not None:
        sys.exit(reconocer(args.reconocer_hasta, args.motivo, args.cadena))
    sys.exit(verify_chain(args.cadena))


if __name__ == "__main__":
    main()
