"""Lo que solo puede hacer el proceso que tiene los secretos de Render.

Cuatro handlers de la cola (ADR-028) que consume la API, en su hilo de fondo y nunca
en el event loop:

- :func:`ejecutar_custodia`, a diario: mide la edad de los secretos de la API
  (``services/secretos_edad.py``), verifica las dos cadenas de auditoría
  (``audit_log`` y ``mcp_audit_log``) y, a la que esté íntegra, le aplica su retención. Actions lleva el reloj (paso ``custodia`` del
  cierre) pero no tiene ni esos secretos ni ``AUDIT_HMAC_KEY``, y así se queda:
  quien tiene la clave puede reescribir la cadena.
- :func:`ejecutar_emitir_clave_smoke` y :func:`ejecutar_cerrar_rotacion_smoke`: la
  mitad de la rotación de ``SMOKE_API_KEY`` que necesita ``API_HMAC_SECRET``, y
  ``AUDIT_HMAC_KEY`` para dejar rastro (``scheduler/jobs/rotar_clave_smoke.py`` es
  la otra).
- :func:`ejecutar_auditar_automaticas`: firma lo que decidió solo el cierre, que
  corre en Actions sin la clave (``services/auditoria_automatica.py``).

El resultado de la custodia se queda en ``jobs.resultado_json``: de ahí lo lee el
healthcheck.
"""

from __future__ import annotations

import base64
import json
import secrets
from datetime import UTC, datetime, timedelta

from config.settings import settings
from db import job_locks  # noqa: F401 — registra las ventanas de cooldown del aviso
from db.audit import CADENA_GENERAL, CADENA_MCP, Cadena
from observability.alerts import COOLDOWN_MONITOR_DIARIO_S, AlertLevel, notify
from observability.logging import get_logger, redact_dsn
from services.jobs import TIPO_EMITIR_CLAVE_SMOKE, Job, JobSinReintento

log = get_logger(__name__)


def ejecutar_custodia(job: Job) -> dict[str, object]:
    """Edad de los secretos de este proceso y las dos cadenas de auditoría.

    Los secretos van primero y su fallo no impide la verificación. Una cadena que
    no se pudo leer lanza, para que la cola lo reintente; una rota no: repetir no
    la arregla.
    """
    return {
        "secretos": _medir_secretos(),
        "auditoria": verificar_auditoria(),
        "auditoria_mcp": verificar_auditoria(CADENA_MCP),
    }


def ejecutar_auditar_automaticas(job: Job) -> dict[str, object]:
    """Escribe en la cadena los eventos del payload."""
    from db.audit import puede_firmar
    from services.auditoria_automatica import firmar

    if not puede_firmar():
        raise RuntimeError("este proceso no tiene AUDIT_HMAC_KEY")
    return {"escritos": firmar(job.payload["eventos"])}


def _medir_secretos() -> dict[str, object]:
    from services.secretos_edad import medir

    if not settings.SECRETOS_EDAD_ENABLED:
        return {"apagada": True}
    try:
        return dict(medir("api"))
    except Exception as exc:
        # Solo la clase: el mensaje podría arrastrar parte de una conexión.
        log.warning("secretos_edad_api_fallo", error=type(exc).__name__)
        return {"error": type(exc).__name__}


def verificar_auditoria(cadena: Cadena = CADENA_GENERAL) -> dict[str, object]:
    """Verifica ``cadena`` entera y, si está íntegra, purga lo que cumplió plazo.

    El verificador es el mismo de ``GET /security/audit/verify`` y de
    ``scripts/verify_audit_chain.py``. Arranca en el ancla que firma la purga, así
    que la retención no se confunde con una rotura.

    shortcut: verificación completa a diario, no incremental: 5.645 filas y 4,3 MB
    el 2026-12-26, y la retención de 180 días acota la tabla. Pasar a incremental
    desde el último id verificado si llega a medio millón de filas.
    """
    from db.audit import purgar_extremo_antiguo, verify_hash_chain

    if not settings.AUDITORIA_VERIFICACION_ENABLED:
        return {"apagada": True}

    tabla = cadena.tabla
    resultado = verify_hash_chain(cadena)
    if resultado["valid"] is None:
        raise RuntimeError(
            f"cadena de {tabla} no verificable: {redact_dsn(str(resultado['error']))[:200]}"
        )
    if resultado["valid"] is False:
        fila = resultado["first_tampered_id"]
        donde = f"en la fila id={fila}" if fila is not None else "en su cabecera firmada"
        log.error("auditoria_cadena_rota", cadena=tabla, first_tampered_id=fila)
        notify(
            AlertLevel.CRITICAL,
            f"Cadena de auditoría de {tabla} rota {donde}",
            body=(
                f"{resultado['error']}. Verificadas antes de la rotura: {resultado['checked']}.\n\n"
                f"Alguien ha cambiado o borrado filas de {tabla} por fuera de la aplicación, "
                "o la clave que firma no es la de siempre. No se purga nada mientras siga así.\n\n"
                "Qué hacer, y cómo darla por investigada para que deje de avisar: "
                "docs/runbooks/incident-playbooks.md, «Cadena de auditoría rota»."
            ),
            # La misma rotura saldría cada día; a diario ya la recuerda el healthcheck.
            dedup_key=f"{tabla}_rota:{fila if fila is not None else 'cabecera'}",
            cooldown_s=COOLDOWN_MONITOR_DIARIO_S,
        )
        return resultado

    dias = settings.RETENTION_AUDIT_LOG_DAYS
    if dias:
        corte = (datetime.now(UTC) - timedelta(days=dias)).isoformat()
        try:
            resultado["purgadas"] = purgar_extremo_antiguo(corte, apply=True, cadena=cadena)
        except Exception as exc:
            log.warning("auditoria_purga_fallida", cadena=tabla, exc_info=True)
            resultado["purga_error"] = redact_dsn(str(exc))[:200]
    log.info(
        "auditoria_cadena_integra",
        cadena=tabla,
        checked=resultado["checked"],
        purgadas=resultado.get("purgadas", 0),
    )
    return resultado


#: Lo único que puede llevar una clave emitida por esta vía. Quien llegue a
#: escribir en la cola no obtiene más que lectura de datos de mercado.
SCOPES_SMOKE = frozenset({"analytics:read", "licitaciones:read"})

#: Lo que sigue viva la clave sustituida: el smoke corre cada 15 minutos.
GRACIA_SMOKE_DIAS = 2

_REGLA_SMOKE = "auto:rotacion_smoke"


def _revocar_a_medias(clave_id: int, job_id: int) -> None:
    """Revoca las sustitutas de ``clave_id`` que se emitieron y nadie llegó a guardar.

    Si ``clave_id`` sigue en el secret, ninguna sustituta llegó. Se buscan por la
    hora de la primera petición y no por el resultado del job: el proceso pudo
    morir entre emitir y anotarlo. Una petición que ya tiene otra detrás no sigue:
    nadie espera su respuesta, y la clave que revocaría puede ser la que se guardó.
    """
    from db.audit import log_event
    from db.repositories.api_keys import ApiKeyRepository
    from db.repositories.jobs import JobsRepository
    from shared.audit_events import API_KEY_REVOKED

    peticiones = {
        j["id"]: j["created_at"]
        for j in JobsRepository().ultimos(TIPO_EMITIR_CLAVE_SMOKE)
        if int(json.loads(j["payload_json"])["clave_id"]) == clave_id
    }
    if max(peticiones) != job_id:
        raise JobSinReintento("hay una petición de rotación posterior")
    # Un minuto de margen: la hora del job es la de la BD y la de la clave, la de la API.
    desde = (min(peticiones.values()).astimezone(UTC) - timedelta(minutes=1)).isoformat()
    for revocada in ApiKeyRepository().revocar_sustitutas(clave_id, desde):
        log_event(
            event_type=API_KEY_REVOKED,
            actor="system",
            resource=f"api_key:{revocada}",
            detail={"sustituia_a": clave_id, "motivo": f"{_REGLA_SMOKE}:sin_terminar"},
        )


def ejecutar_cerrar_rotacion_smoke(job: Job) -> dict[str, object]:
    """La clave del payload ya está en el secret: acorta la que sustituyó.

    Idempotente, y solo toca una clave que sustituyera una emitida por aquí.
    """
    from db.audit import log_event
    from db.repositories.api_keys import ApiKeyRepository
    from db.repositories.jobs import JobsRepository
    from shared.audit_events import API_KEY_ROTATED

    en_uso = int(job.payload["clave_id"])
    hasta = (datetime.now(UTC) + timedelta(days=GRACIA_SMOKE_DIAS)).isoformat()
    acortadas = []
    for peticion in JobsRepository().ultimos(TIPO_EMITIR_CLAVE_SMOKE):
        resultado = json.loads(peticion["resultado_json"] or "{}")
        if peticion["estado"] != "done" or int(resultado["clave_id"]) != en_uso:
            continue
        vieja = int(json.loads(peticion["payload_json"])["clave_id"])
        if ApiKeyRepository().acortar_caducidad(vieja, hasta):
            acortadas.append(vieja)
            log_event(
                event_type=API_KEY_ROTATED,
                actor="system",
                resource=f"api_key:{vieja}",
                detail={"sustituta": en_uso, "caduca": hasta, "motivo": _REGLA_SMOKE},
            )
    return {"acortadas": acortadas}


def ejecutar_emitir_clave_smoke(job: Job) -> dict[str, object]:
    """Emite la sustituta de la clave del smoke, cifrada para quien la pidió.

    El token no pasa en claro por la BD: se cifra con la clave pública de un solo
    uso que trae el payload, cuya privada solo existe en el runner que espera.

    Repetible: cada intento revoca antes lo que dejara a medias el anterior.
    """
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives.serialization import load_pem_public_key

    from db.audit import log_event
    from db.repositories.api_keys import ApiKeyRepository
    from services.auth import hash_api_key, insert_api_key
    from shared.audit_events import API_KEY_ROTATED

    repo = ApiKeyRepository()
    clave_id = int(job.payload["clave_id"])
    actual = repo.get_rotatable(clave_id)
    if actual is None or actual["user_id"] is None:
        raise JobSinReintento("la clave a sustituir no está viva o no tiene dueño")
    if not {s.strip() for s in actual["scopes"].split(",")} <= SCOPES_SMOKE:
        raise JobSinReintento("la clave tiene más permisos que los del smoke: se rota a mano")
    publica = load_pem_public_key(str(job.payload["publica"]).encode())
    if not isinstance(publica, rsa.RSAPublicKey):
        raise JobSinReintento("la clave pública de la petición no es RSA")
    _revocar_a_medias(clave_id, job.id)

    token = secrets.token_urlsafe(32)
    cifrado = publica.encrypt(
        token.encode(),
        padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
    )
    key_hash = hash_api_key(token)
    insert_api_key(
        key_hash=key_hash,
        name=actual["name"],
        scopes=actual["scopes"],
        prefix=token[:8],
        user_id=actual["user_id"],
        expires_at=(
            datetime.now(UTC) + timedelta(days=settings.API_KEY_DEFAULT_TTL_DAYS)
        ).isoformat(),
        tier=actual["tier"],
        organization_id=actual["organization_id"],
    )
    nueva = repo.get_by_hash(key_hash)
    if nueva is None:
        raise RuntimeError("la clave recién emitida no aparece en la base")
    log_event(
        event_type=API_KEY_ROTATED,
        actor="system",
        resource=f"api_key:{clave_id}",
        detail={"sustituta": int(nueva["id"]), "motivo": _REGLA_SMOKE},
    )
    return {"clave_id": int(nueva["id"]), "token": base64.b64encode(cifrado).decode()}
