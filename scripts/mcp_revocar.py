"""Revoca o lista los tokens OAuth del MCP interno de una cuenta.

Palanca manual del operador: corta el acceso sin esperar a que caduque el
access token (1 h) ni el refresh (30 días). Útil si se pierde un portátil, se
va alguien o se quiere cerrar una sesión concreta de prueba (``--familia``) sin
desconectar el resto de conectores.

Uso::

    python -m scripts.mcp_revocar --email alguien@empresa.es
    python -m scripts.mcp_revocar --email alguien@empresa.es --listar
    python -m scripts.mcp_revocar --email alguien@empresa.es --familia <family_id>

(Desde la raíz del repo; ``python scripts/mcp_revocar.py`` no encuentra los paquetes.
Contra producción: ``ENV=prod APP_PROFILE=mcp`` con ``DATABASE_URL`` y
``AUDIT_HMAC_KEY`` de producción. Nunca ``ENV=dev`` contra esa base: la auditoría
se firmaría con la clave de desarrollo y rompería la cadena.)

Salida: una línea ``Revocados N tokens de <email>`` por cuenta (o el listado de
familias activas con ``--listar``) y código 0. Un correo desconocido sale con 1.
Cada revocación deja ``mcp.revocacion_manual`` en ``mcp_audit_log``.
"""

from __future__ import annotations

import argparse
import sys

from config import settings
from config.settings import LONGITUD_MINIMA_CLAVE
from db.mcp_oauth import (
    listar_sesiones_usuario,
    revocar_de_usuario,
    revocar_familia_de_usuario,
)
from db.users import get_users_by_email_ci
from mcp_server.auth.proveedor import auditar_oauth


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--email", required=True, help="Correo de la cuenta")
    modo = parser.add_mutually_exclusive_group()
    modo.add_argument(
        "--listar",
        action="store_true",
        help="Lista las sesiones MCP activas (cliente y family_id) sin revocar nada",
    )
    modo.add_argument(
        "--familia",
        default=None,
        help="Revoca únicamente la familia (conector) indicada sin desconectar las demás",
    )
    args = parser.parse_args(argv)

    # No hay revocación sin rastro: sin la clave de la cadena `auditar_oauth` no
    # escribiría la fila y el operador no se enteraría. Solo listar es lectura.
    if (
        not args.listar
        and settings.ENV == "prod"
        and (len(settings.AUDIT_HMAC_KEY.get_secret_value().strip()) < LONGITUD_MINIMA_CLAVE)
    ):
        print(
            "ERROR: falta AUDIT_HMAC_KEY (la de producción) en el entorno; "
            "no se revoca nada sin auditoría.",
            file=sys.stderr,
        )
        return 2

    # Sin distinguir mayúsculas (como el login del MCP) y con las dadas de baja:
    # una cuenta desactivada puede conservar tokens vivos.
    usuarios = get_users_by_email_ci(args.email.strip(), include_deactivated=True)
    if not usuarios:
        print(f"ERROR: no existe ninguna cuenta con el correo {args.email}", file=sys.stderr)
        return 1

    if args.listar:
        for usuario in usuarios:
            sesiones = listar_sesiones_usuario(int(usuario["id"]))
            if not sesiones:
                print(f"Sin sesiones MCP activas para {usuario['email']}")
                continue
            print(f"Sesiones MCP activas de {usuario['email']}:")
            for s in sesiones:
                cliente = s.get("client_name") or s.get("client_id")
                familia = s.get("family_id") or "(sin familia)"
                # Sin organización es una conexión de administración.
                alcance = s.get("organization_id") or "admin"
                print(
                    f"  family_id={familia} cliente={cliente} organizacion={alcance} "
                    f"tokens={s['n_tokens']} caduca={s['expires_at']}"
                )
        return 0

    for usuario in usuarios:
        uid = int(usuario["id"])
        if args.familia:
            revocados = revocar_familia_de_usuario(uid, args.familia)
            auditar_oauth(
                "mcp.revocacion_manual",
                uid,
                {"revocados": revocados, "family_id": args.familia},
            )
            print(f"Revocados {revocados} tokens de {usuario['email']} (familia {args.familia})")
        else:
            revocados = revocar_de_usuario(uid)
            # Única vía de auditoría del MCP (ruling R12); el detalle no lleva tokens ni correo.
            auditar_oauth("mcp.revocacion_manual", uid, {"revocados": revocados})
            print(f"Revocados {revocados} tokens de {usuario['email']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
