"""Toda columna que identifica a una persona dice cómo desaparece al borrar la cuenta.

``pending_digests`` guardó durante meses el correo del destinatario sin que el
borrado la nombrara, y nada lo señalaba: la tabla se creó, el borrado no se
tocó y todo siguió en verde. Aquí una columna nueva con un identificador directo
(correo, destinatarios, IP, navegador, teléfono) pone el test en rojo hasta que
alguien escribe qué la limpia.

No mira ``user_id``/``user_key``: tras anonimizar ``users`` son un número y una
clave sin correo al que volver. Tampoco ``name``/``nombre``, que casi siempre
nombran una cosa (un filtro, un modelo, un órgano): si una tabla nueva guarda ahí
el nombre de una persona, este test no lo ve.
"""

from __future__ import annotations

import re
from pathlib import Path

_ESQUEMA = Path(__file__).resolve().parents[1] / "docs" / "database-schema.md"

_IDENTIFICADOR = re.compile(
    r"(^|_)(e?mails?|correos?|destinatarios?|recipients?|ip|ip_address|user_agent"
    r"|telefono|phone|display_name|apellidos?|oauth_sub)(_json)?$"
)

#: Los ajustes y la identidad fiscal de una organización son dato personal cuando es la
#: personal de alguien; la concesión de acceso guarda un correo sin decirlo en el nombre.
_IDENTIFICADOR_POR_TABLA = re.compile(
    r"^(organizations?(_\w+)?\.(nif|razon_social|settings_json)|access_grants\.value)$"
)

#: ``tabla.columna`` → qué la limpia. Un motivo vago no vale: nombrá la función
#: o la regla de retención.
CLASIFICADAS: dict[str, str] = {
    "users.email": "db.users.anonymize_user",
    "users.display_name": "db.users.anonymize_user",
    "users.oauth_sub": "db.users.anonymize_user",
    "access_log.email": "db.users.anonymize_user; retención de access_log",
    "sessions.ip": "db.sessions.revoke_all_for_user y purga de sesiones caducadas",
    "sessions.user_agent": "db.sessions.revoke_all_for_user y purga de sesiones caducadas",
    "pending_digests.recipient_email": "WatchlistRepository.borrar_digests; retención",
    "watchlist_cpv.email": "WatchlistRepository.anonymize_cpv",
    "watchlist_empresas.email": "db.watchlist_empresas.borrar_de_usuario",
    "watchlist_rules.email": "services.watchlist_rules.delete_all_for_user",
    "organization_invitations.email": "remove_memberships_for_user; retención",
    "organization_report_schedules.destinatarios_json": "report_schedules.quitar_destinatario; "
    "la de la organización personal, remove_memberships_for_user",
    "organizations.settings_json": "la de la personal, remove_memberships_for_user",
    "organization_nifs.nif": "los de la personal, remove_memberships_for_user",
    "organization_nifs.razon_social": "los de la personal, remove_memberships_for_user",
    "access_grants.value": "db.access_grants.olvidar_correo, desde db.users.anonymize_user",
    "feature_flags.user_emails": "ninguna ruta la rellena: la escribe a mano quien opera",
    "solicitudes_acceso.email": "retención de solicitudes_acceso (plazo publicado)",
    # No es de una cuenta: es el contacto que el órgano publica en su anuncio.
    "licitacion_contacto.email": "se va con su expediente (ON DELETE CASCADE)",
    "licitacion_contacto.telefono": "se va con su expediente (ON DELETE CASCADE)",
}


def _columnas_del_esquema() -> set[str]:
    texto = _ESQUEMA.read_text(encoding="utf-8")
    return {
        f"{bloque[1]}.{columna}"
        for bloque in re.finditer(r"^### `(\w+)`\n(.*?)(?=^### |\Z)", texto, re.M | re.S)
        for columna in re.findall(r"^\| `(\w+)` \|", bloque[2], re.M)
        if _IDENTIFICADOR.search(columna)
        or _IDENTIFICADOR_POR_TABLA.match(f"{bloque[1]}.{columna}")
    }


def test_cada_identificador_directo_dice_quien_lo_borra() -> None:
    columnas = _columnas_del_esquema()
    assert len(columnas) > 5, "el esquema cambió de formato y este test ya no lee nada"
    sin_clasificar = sorted(columnas - CLASIFICADAS.keys())
    assert not sin_clasificar, (
        f"columnas con datos personales sin borrado declarado: {sin_clasificar}. Añadí su "
        "limpieza a `services/gdpr.py` (y al export) y declarala en CLASIFICADAS."
    )
    assert not sorted(CLASIFICADAS.keys() - columnas), "entradas que ya no están en el esquema"
