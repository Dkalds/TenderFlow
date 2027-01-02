"""Edad de los secretos: se mide sola y avisa a los 80 y a los 90 días.

Cada plano mira los secretos que tiene en su entorno y los compara con la huella
de la última vez (``secretos_huellas``, v214). Si no casa, el valor es nuevo y la
cuenta vuelve a empezar: nadie tiene que apuntar cuándo rotó nada.

- **Actions**: ``scheduler/jobs/secretos_edad.py``, en ``secretos.yml``.
- **API**: ``scheduler/custodia.py``, en el consumidor de la cola. Los secretos de
  Render no están en Actions, así que solo ese proceso los puede medir.

La huella es el KDF de contraseñas (``shared.auth_core.hash_password``). Nunca se
guarda ni se registra el valor, su longitud ni un prefijo.

Lo que se vigila y lo que no se declara aquí y en la tabla de
``docs/SECURITY.md``; ``tests/test_secretos_edad.py`` exige que coincidan y que
no quede sin clasificar ningún secreto de los workflows, de ``render.yaml`` ni de
``config/``.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

from db.repositories import secretos_huellas
from db.repositories.secretos_huellas import EdadSecreto
from observability.alerts import COOLDOWN_MONITOR_DIARIO_S, AlertLevel, notify
from observability.logging import get_logger
from shared.auth_core import hash_password, verify_password

log = get_logger(__name__)

Plano = Literal["actions", "api"]
Tramo = Literal["pronto", "vencido"]

AVISO_DIAS = 80
VENCIDO_DIAS = 90

#: Una fila que nadie comprueba desde hace tanto es de un secreto retirado de ese
#: entorno (o de un plano parado, del que avisa el healthcheck): no se reclama.
SIN_COMPROBAR_DIAS = 30

_DOC = "https://github.com/Dkalds/Outvey/blob/master/docs/"
_SECURITY = "SECURITY.md#"

#: Secretos que rotan a 90 días → dónde está escrito cómo se rota cada uno.
VIGILADOS: Mapping[str, str] = {
    "DATABASE_URL": f"{_SECURITY}postgres--supabase-database_url",
    "ALERT_SMTP_PASSWORD": f"{_SECURITY}correo-alert_smtp_password-y-email_api_key",
    "EMAIL_API_KEY": f"{_SECURITY}correo-alert_smtp_password-y-email_api_key",
    "GOOGLE_CLIENT_SECRET": f"{_SECURITY}google-oauth-google_client_secret",
    "OAUTH_MICROSOFT_CLIENT_SECRET": f"{_SECURITY}microsoft-entra-id-oauth_microsoft_client_secret",
    # pragma: allowlist nextline secret -- enlace al procedimiento
    "API_ORIGIN_SECRET": "runbooks/ip-del-cliente.md#rotar-el-secreto",
    "REDIS_PASSWORD": f"{_SECURITY}redis-redis_password-y-redis_url",
    "REDIS_URL": f"{_SECURITY}redis-redis_password-y-redis_url",
    "NVIDIA_API_KEY": f"{_SECURITY}proveedores-de-llm",
    "OPENAI_API_KEY": f"{_SECURITY}proveedores-de-llm",
    "ANTHROPIC_API_KEY": f"{_SECURITY}proveedores-de-llm",
    "DOCUMENT_BLOB_SECRET_ACCESS_KEY": f"{_SECURITY}almacén-de-objetos-document_blob_",
    "DOCUMENT_BLOB_SUPABASE_KEY": f"{_SECURITY}almacén-de-objetos-document_blob_",
    "SMOKE_API_KEY": f"{_SECURITY}clave-del-smoke-smoke_api_key",
    # pragma: allowlist nextline secret -- enlace al procedimiento
    "VIGIA_TURNOS_APP_PRIVATE_KEY": "runbooks/observability-alerts.md#32-el-vigía-de-turnos",
}

#: Rotan a 90 días, pero ningún proceso de los que miden los ve.
NO_MEDIBLES: Mapping[str, str] = {
    "DATABASE_ADMIN_URL": "tiene DDL y salta la RLS: no se lleva a otro workflow para medirla",
    "ROTACION_GITHUB_TOKEN": "solo la ve el trabajo que rota; caduca sola y GitHub avisa",
    "MCP_DATABASE_URL": "solo la tiene el servidor MCP, cuyo rol de BD es de solo lectura",
    # pragma: allowlist nextline secret -- motivo
    "GF_SECURITY_ADMIN_PASSWORD": "solo la tiene Grafana",
}

#: Secretos que **no** se rotan por calendario, con el porqué.
NO_ROTAN: Mapping[str, str] = {
    "AUDIT_HMAC_KEY": "hay una sola: cambiarla deja sin verificar toda la cadena de auditoría",
    # pragma: allowlist nextline secret -- motivo
    "API_HMAC_SECRET": "cambiarla invalida de golpe todas las claves de API emitidas",
    "TOTP_ENCRYPTION_KEY": "cambiarla inutiliza el segundo factor de todas las cuentas",
    "SIGNING_KEY": "firma enlaces sin caducidad (calendario, baja de correos): cambiarla los rompe",
    "SIGNING_KEYS_JSON": "firma los mismos enlaces: retirar la clave vieja también los rompe",
    "WEBHOOK_SIGNING_KEY": "de ella se deriva el secreto de cada webhook de cliente",
    # pragma: allowlist nextline secret -- motivo
    "API_ORIGIN_SECRET_PREVIOUS": "es el valor anterior de API_ORIGIN_SECRET durante su rotación",
    "HEALTHCHECK_HEARTBEAT_URL": "URL del latido: quien la conoce solo puede fingirlo",
    "RENDER_DEPLOY_HOOK_URL": "quien la conoce solo puede redesplegar master",
    "RENDER_MCP_DEPLOY_HOOK_URL": "quien la conoce solo puede redesplegar master",
    "VERCEL_DEPLOY_HOOK_URL": "quien la conoce solo puede construir la web de master",
    # pragma: allowlist nextline secret -- motivo
    "EMAIL_WEBHOOK_SECRET": "autentica los avisos del ESP: solo sirve para fingir un rebote",
    # pragma: allowlist nextline secret -- motivo
    "VAPID_PRIVATE_KEY": "cambiarla corta los avisos de cada dispositivo hasta que abra la web",
    "VIGIA_TURNOS_APP_ID": "identificador; lo que rota es su APP_PRIVATE_KEY",
    "VIGIA_TURNOS_GITHUB_TOKEN": "caduca solo, en un año como mucho, y GitHub avisa",
    "SUPABASE_ACCESS_TOKEN": "opcional y de lectura de las copias; caduca solo",
    "VERCEL_TOKEN": "opcional y de lectura de la factura; caduca solo",
    "VERCEL_TEAM_ID": "identificador del equipo",
    "ALERTMANAGER_WEBHOOK_URL": "URL de destino de los avisos, no da acceso a datos",
    "SENTRY_DSN": "solo permite enviar errores, no leerlos",
    "PSCP_APP_TOKEN": "identifica la cuota en un portal de datos abiertos, no da acceso",
    "DOCUMENT_BLOB_ACCESS_KEY_ID": "es el identificador; rota con su SECRET_ACCESS_KEY",
    "GOOGLE_CLIENT_ID": "identificador público",
    "DATABASE_SSL_ROOT_CERT": "certificado público; cambia cuando Supabase rota su CA",
    "ALERT_EMAIL_TO": "dirección de correo",
    "ALERT_SMTP_USER": "dirección de correo",
}


@dataclass(frozen=True)
class SecretoViejo:
    """Un secreto que ha cruzado un umbral en un plano."""

    nombre: str
    plano: str
    dias: int
    desde: datetime
    #: La edad se cuenta desde que se empezó a mirar: la real es mayor.
    al_menos: bool

    @property
    def tramo(self) -> Tramo:
        return "vencido" if self.dias >= VENCIDO_DIAS else "pronto"

    @property
    def clave_aviso(self) -> str:
        """Su ventana de aviso: otra al cambiar de tramo o de valor.

        Resumida porque el nombre del lock sale en los logs, que son públicos; la
        fecha exacta impide adivinar el secreto probando la lista de nombres.
        """
        dato = f"{self.plano}:{self.nombre}:{self.tramo}:{self.desde.isoformat()}"
        return f"secretos_edad:{hashlib.sha256(dato.encode()).hexdigest()[:16]}"


def _material(valor: str) -> str | None:
    """La parte del valor que rota: en una URL, su contraseña.

    Cambiar el puerto o el ``sslmode`` de un DSN no es rotarlo. ``None`` si la URL
    no lleva contraseña: no hay nada que envejezca.
    """
    if "://" not in valor:
        return valor
    try:
        return urlsplit(valor).password or None
    except ValueError:  # contraseña con corchetes: se mira el DSN entero
        return valor


def medir(plano: Plano, entorno: Mapping[str, str] | None = None) -> dict[str, int]:
    """Compara los secretos de este proceso con su huella y anota los cambios.

    Cada comprobación es un KDF (decenas de milisegundos y 64 MiB), en serie:
    se llama desde un hilo de fondo o un job, nunca desde el event loop.
    """
    entorno = os.environ if entorno is None else entorno
    previas = secretos_huellas.huellas(plano)
    recuento = {"comprobados": 0, "nuevos": 0, "cambiados": 0}
    for nombre in VIGILADOS:
        material = _material(entorno.get(nombre, "").strip())
        if not material:
            continue
        recuento["comprobados"] += 1
        previa = previas.get(nombre)
        if previa is not None and verify_password(material, previa):
            secretos_huellas.marcar_comprobada(plano, nombre)
            continue
        secretos_huellas.guardar_nueva(plano, nombre, hash_password(material))
        recuento["nuevos" if previa is None else "cambiados"] += 1
    # Solo recuentos: los logs de Actions son públicos y el detalle está en la tabla.
    log.info("secretos_medidos", plano=plano, **recuento)
    return recuento


def viejos(edades: Iterable[EdadSecreto], ahora: datetime | None = None) -> list[SecretoViejo]:
    """Los que han cruzado los 80 días, el más viejo primero."""
    ahora = ahora or datetime.now(UTC)
    vigentes = ahora - timedelta(days=SIN_COMPROBAR_DIAS)
    lista = [
        SecretoViejo(
            nombre=e["nombre"],
            plano=e["plano"],
            dias=(ahora - e["vista_desde"]).days,
            desde=e["vista_desde"],
            al_menos=e["estrenada"],
        )
        for e in edades
        if e["nombre"] in VIGILADOS and e["comprobada_en"] >= vigentes
    ]
    return sorted((s for s in lista if s.dias >= AVISO_DIAS), key=lambda s: -s.dias)


def avisar(ahora: datetime | None = None) -> list[SecretoViejo]:
    """Un correo con todos los que tocan; se repite a la semana si siguen igual.

    Una ventana por secreto y tramo: el que pasa de 80 a 90 días, o uno nuevo en la
    lista, sale al momento; que la lista encoja porque alguien está rotando, no.
    """
    lista = viejos(secretos_huellas.edades(), ahora)
    if not lista:
        return lista
    vencidos = any(s.tramo == "vencido" for s in lista)
    lineas = []
    for s in lista:
        edad = f"al menos {s.dias} días" if s.al_menos else f"{s.dias} días"
        limite = "pasó los 90" if s.tramo == "vencido" else f"cumple 90 en {VENCIDO_DIAS - s.dias}"
        lineas.append(f"- {s.nombre} ({s.plano}): {edad}, {limite}. {_DOC}{VIGILADOS[s.nombre]}")
    if any(s.al_menos for s in lista):
        lineas.append(
            "\n«Al menos»: se cuenta desde que Outvey empezó a mirarlo; antes de esa "
            "fecha la edad no se conoce, así que la real es mayor."
        )
    lineas.append("\nAl cambiar el valor la cuenta se reinicia sola: no hay que apuntar nada.")
    lineas.append(
        "\nTambién rotan cada 90 días, pero su edad no se puede medir; revísalos a la vez: "
        f"{', '.join(NO_MEDIBLES)}. {_DOC}{_SECURITY}rotan-cada-90-días"
    )
    notify(
        AlertLevel.ERROR if vencidos else AlertLevel.WARN,
        f"Secretos por rotar: {len(lista)}",
        body="\n".join(lineas),
        dedup_key=[s.clave_aviso for s in lista],
        cooldown_s=COOLDOWN_MONITOR_DIARIO_S,
        cuerpo_en_log=False,
    )
    return lista
