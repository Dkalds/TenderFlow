"""Rotación de ``SMOKE_API_KEY`` sin manos (``secretos.yml``, cada lunes).

Es la única credencial que TenderFlow emite y a la vez consume. Apagada hasta que
exista ``ROTACION_GITHUB_TOKEN`` (escritura de secrets de este repositorio): sin
él no hace nada y lo dice.

Orden, pensado para que morir en cualquier punto deje el smoke funcionando:

1. **Reconciliar** la rotación anterior mirando qué clave está de verdad en el
   secret: si la nueva llegó, se acorta la vieja; si no llegó, se revoca la nueva,
   que nadie tiene.
2. Pedir la sustituta a la API por la cola (solo ella tiene ``API_HMAC_SECRET``).
   Vuelve cifrada con una clave de un solo uso.
3. Probar la nueva contra la API.
4. Escribirla en el secret con ``gh``, por la entrada estándar.
5. Acortar la vieja a :data:`GRACIA_DIAS`. Hasta aquí seguía intacta.

Nada de esto imprime un valor ni un prefijo.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess  # nosec B404 — solo `gh`, con argumentos fijos
import sys
import time
from datetime import UTC, datetime, timedelta

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from db.repositories.api_keys import ApiKeyRepository
from db.repositories.jobs import JobsRepository
from observability.acciones_github import anotar
from observability.logging import configure_logging, get_logger
from services.jobs import TIPO_EMITIR_CLAVE_SMOKE, enqueue
from shared.dates import instante_utc
from shared.outbound_http import pinned_https_request

log = get_logger(__name__)

#: Se rota a los 60 días, no a los 90: la clave caduca a los 90 y el cron es
#: semanal, así que quedan cuatro intentos antes de que el smoke se quede sin ella.
ROTAR_A_LOS_DIAS = 60
#: Y, tenga la edad que tenga, si le queda menos que esto.
ROTAR_SI_CADUCA_EN_DIAS = 21
#: Lo que sigue viva la vieja: el smoke corre cada 15 minutos.
GRACIA_DIAS = 2
#: Espera a que la API consuma la petición. Sondea cada 5 s; el resto es la cola.
ESPERA_SEGUNDOS = 300

_RUTA_PRUEBA = "/api/v1/analytics/overview"
_TITULO = "Rotación de SMOKE_API_KEY"


class RotacionFallida(RuntimeError):
    """La rotación no se completó. La clave que usa el smoke sigue siendo válida."""


def reconciliar(actual: int) -> None:
    """Remata las rotaciones que quedaron a medias, según la clave del secret.

    Idempotente. Solo toca claves que emitió esta rotación, o la que una de ellas
    sustituyó: una clave que alguien haya creado a mano no aparece aquí.
    """
    repo = ApiKeyRepository()
    gracia = (datetime.now(UTC) + timedelta(days=GRACIA_DIAS)).isoformat()
    for job in JobsRepository().ultimos(TIPO_EMITIR_CLAVE_SMOKE):
        if job["estado"] != "done":
            continue
        nueva = int(json.loads(job["resultado_json"] or "{}")["clave_id"])
        if nueva == actual:
            sustituida = int(json.loads(job["payload_json"])["clave_id"])
            if repo.acortar_caducidad(sustituida, gracia):
                log.info("rotacion_smoke_vieja_acortada", clave_id=sustituida)
        elif nueva > actual:
            repo.deactivate_by_id(nueva)
            log.info("rotacion_smoke_huerfana_revocada", clave_id=nueva)


def toca(clave_id: int, ahora: datetime | None = None) -> bool:
    """¿Ha cumplido la edad de rotar o está a punto de caducar?"""
    clave = ApiKeyRepository().get_rotatable(clave_id)
    if clave is None:
        raise RotacionFallida("la clave dejó de estar viva")
    ahora = ahora or datetime.now(UTC)
    creada, caduca = instante_utc(clave["created_at"]), instante_utc(clave["expires_at"])
    vieja = creada is None or ahora - creada >= timedelta(days=ROTAR_A_LOS_DIAS)
    return vieja or (
        caduca is not None and caduca - ahora < timedelta(days=ROTAR_SI_CADUCA_EN_DIAS)
    )


def _emitir(clave_id: int) -> str:
    """Pide la sustituta a la API y devuelve el token descifrado."""
    privada = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    publica = privada.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    job_id = enqueue(TIPO_EMITIR_CLAVE_SMOKE, {"clave_id": clave_id, "publica": publica.decode()})
    limite = time.monotonic() + ESPERA_SEGUNDOS
    while time.monotonic() < limite:
        job = JobsRepository().obtener(job_id)
        if job is not None and job["estado"] == "failed":
            raise RotacionFallida(f"la API no emitió la clave: {job['error_detail']}")
        if job is not None and job["estado"] == "done":
            cifrado = base64.b64decode(json.loads(job["resultado_json"] or "{}")["token"])
            return privada.decrypt(
                cifrado,
                padding.OAEP(
                    mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None
                ),
            ).decode()
        time.sleep(5)
    raise RotacionFallida(f"la API no respondió en {ESPERA_SEGUNDOS} s")


def _probar(base_url: str, token: str) -> None:
    """La clave nueva abre la misma ruta que mira el smoke."""
    with pinned_https_request(
        "GET",
        base_url.rstrip("/") + _RUTA_PRUEBA,
        headers={"X-API-Key": token, "User-Agent": "tenderflow"},
        timeout_seconds=60,
    ) as respuesta:
        respuesta.raise_for_status()


def _escribir_secret(repo: str, token: str, admin: str) -> None:
    """Guarda el valor con ``gh``, que lo cifra; por stdin, nunca como argumento."""
    hecho = subprocess.run(  # nosec B603 B607 — argumentos fijos, sin shell
        ["gh", "secret", "set", "SMOKE_API_KEY", "--repo", repo],  # noqa: S607
        input=token,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
        env={"PATH": os.environ.get("PATH", ""), "HOME": "/tmp", "GH_TOKEN": admin},  # noqa: S108  # nosec B108
    )
    if hecho.returncode:
        raise RotacionFallida(
            f"gh salió con {hecho.returncode}: ¿ROTACION_GITHUB_TOKEN caducado o sin permiso "
            "«Secrets: write»?"
        )


def rotar(entorno: dict[str, str]) -> str:
    """Una pasada completa. Devuelve lo que pasó, para la anotación del run."""
    admin = entorno.get("ROTACION_GITHUB_TOKEN", "").strip()
    if not admin:
        return (
            "Apagada: falta el secret ROTACION_GITHUB_TOKEN. "
            "Cómo encenderla: docs/SECURITY.md, «Clave del smoke»."
        )
    clave = entorno.get("SMOKE_API_KEY", "").strip()
    base_url = entorno.get("SMOKE_BASE_URL", "").strip()
    repo = entorno.get("GITHUB_REPOSITORY", "").strip()
    if not (clave and base_url and repo):
        raise RotacionFallida("faltan SMOKE_API_KEY, SMOKE_BASE_URL o GITHUB_REPOSITORY")

    vivas = ApiKeyRepository().vivas_por_prefijo(clave[:8])
    if len(vivas) != 1:
        raise RotacionFallida(
            "la clave del secret SMOKE_API_KEY no está viva en la base: hay que crear una a mano"
        )
    actual = vivas[0]
    reconciliar(actual)
    if not toca(actual):
        return "No toca todavía."

    nueva = _emitir(actual)
    _probar(base_url, nueva)
    _escribir_secret(repo, nueva, admin)
    ApiKeyRepository().acortar_caducidad(
        actual, (datetime.now(UTC) + timedelta(days=GRACIA_DIAS)).isoformat()
    )
    return f"Rotada. La anterior caduca en {GRACIA_DIAS} días."


def main() -> int:
    configure_logging()
    try:
        anotar("notice", _TITULO, rotar(dict(os.environ)))
    except Exception as exc:
        # El mensaje de los fallos propios no lleva valores; de los ajenos, solo la clase.
        motivo = str(exc) if isinstance(exc, RotacionFallida) else type(exc).__name__
        anotar("error", _TITULO, f"No se completó: {motivo}. El smoke sigue con la clave de antes.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
