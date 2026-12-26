"""Lo que solo puede hacer el proceso que tiene los secretos de Render.

Dos handlers de la cola (ADR-028) que consume la API, en su hilo de fondo y nunca
en el event loop:

- :func:`ejecutar_custodia`, a diario: mide la edad de los secretos de la API
  (``services/secretos_edad.py``), verifica la cadena de auditoría y, solo si está
  íntegra, aplica su retención. Actions lleva el reloj (paso ``custodia`` del
  cierre) pero no tiene ni esos secretos ni ``AUDIT_HMAC_KEY``, y así se queda:
  quien tiene la clave puede reescribir la cadena.
- :func:`ejecutar_emitir_clave_smoke`: la mitad de la rotación de
  ``SMOKE_API_KEY`` que necesita ``API_HMAC_SECRET``
  (``scheduler/jobs/rotar_clave_smoke.py`` es la otra).

El resultado de la custodia se queda en ``jobs.resultado_json``: de ahí lo lee el
healthcheck.
"""

from __future__ import annotations

import base64
import secrets
from datetime import UTC, datetime, timedelta

from config.settings import settings
from observability.alerts import AlertLevel, notify
from observability.logging import get_logger, redact_dsn
from services.jobs import Job, JobSinReintento

log = get_logger(__name__)


def ejecutar_custodia(job: Job) -> dict[str, object]:
    """Edad de los secretos de este proceso y cadena de auditoría.

    Los secretos van primero y su fallo no impide la verificación. Una cadena que
    no se pudo leer lanza, para que la cola lo reintente; una rota no: repetir no
    la arregla.
    """
    return {"secretos": _medir_secretos(), "auditoria": verificar_auditoria()}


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


def verificar_auditoria() -> dict[str, object]:
    """Verifica la cadena entera y, si está íntegra, purga lo que cumplió plazo.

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

    resultado = verify_hash_chain()
    if resultado["valid"] is None:
        raise RuntimeError(
            f"cadena de auditoría no verificable: {redact_dsn(str(resultado['error']))[:200]}"
        )
    if resultado["valid"] is False:
        fila = resultado["first_tampered_id"]
        donde = f"en la fila id={fila}" if fila is not None else "en su cabecera firmada"
        log.error("auditoria_cadena_rota", first_tampered_id=fila)
        notify(
            AlertLevel.CRITICAL,
            f"Cadena de auditoría rota {donde}",
            body=(
                f"{resultado['error']}. Verificadas antes de la rotura: {resultado['checked']}.\n\n"
                "Alguien ha cambiado o borrado filas de audit_log por fuera de la aplicación, "
                "o la clave que firma no es la de siempre. No se purga nada mientras siga así.\n\n"
                "Qué hacer: docs/runbooks/incident-playbooks.md, «Cadena de auditoría rota»."
            ),
        )
        return resultado

    dias = settings.RETENTION_AUDIT_LOG_DAYS
    if dias:
        corte = (datetime.now(UTC) - timedelta(days=dias)).isoformat()
        try:
            resultado["purgadas"] = purgar_extremo_antiguo(corte, apply=True)
        except Exception as exc:
            log.warning("auditoria_purga_fallida", exc_info=True)
            resultado["purga_error"] = redact_dsn(str(exc))[:200]
    log.info(
        "auditoria_cadena_integra",
        checked=resultado["checked"],
        purgadas=resultado.get("purgadas", 0),
    )
    return resultado


#: Lo único que puede llevar una clave emitida por esta vía. Quien llegue a
#: escribir en la cola no obtiene más que lectura de datos de mercado.
SCOPES_SMOKE = frozenset({"analytics:read", "licitaciones:read"})


def ejecutar_emitir_clave_smoke(job: Job) -> dict[str, object]:
    """Emite la sustituta de la clave del smoke, cifrada para quien la pidió.

    El token no pasa en claro por la BD: se cifra con la clave pública de un solo
    uso que trae el payload, cuya privada solo existe en el runner que espera.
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
        detail={"sustituta": int(nueva["id"]), "motivo": "rotacion_smoke"},
    )
    return {"clave_id": int(nueva["id"]), "token": base64.b64encode(cifrado).decode()}
