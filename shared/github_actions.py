"""Lanzar un workflow de GitHub Actions por ``workflow_dispatch``.

Hay trabajo que un job programado puede **decidir** pero no debe **hacer**: el
paso semanal de active learning sabe cuándo toca reentrenar el clasificador,
pero corre en un runner con ``contents: read`` y sin dónde publicar el
artefacto. Quien entrena y publica es ``ml-entrenar.yml`` (modelo ``sap``). Este módulo es el
puente: una petición a la API de GitHub que encola ese workflow. También lee
cuándo corrió un workflow por última vez (:func:`ultimo_run`) y si está
habilitado (:func:`workflow_activo`), con lo que ``scheduler.rescate_turnos``
relanza los turnos programados que GitHub descarta.

Requiere un token con ``actions: write``. El de ``github.token`` vale: los
eventos que provoca ese token no encadenan workflows, con dos excepciones
documentadas, y ``workflow_dispatch`` es una de ellas.

El transporte es el de ``shared.outbound_http`` —HTTPS con DNS pinning y
allowlist de host—, el mismo que usa ``shared.release_assets``.
"""

from __future__ import annotations

import json
import re
from datetime import datetime

from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_fixed

from observability.logging import get_logger
from shared.outbound_http import PinnedHttpsResponse, pinned_https_request

log = get_logger(__name__)

_REPO_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
# El nombre del fichero viaja en la RUTA de la URL: sin ``/`` ni nada que
# pueda cambiar de recurso. Mismo criterio que ``release_assets._TAG_RE``.
_WORKFLOW_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.ya?ml")
# Rama o tag sobre el que se lanza. Va en el cuerpo JSON, no en la URL, pero
# se acota igual: un ref con espacios o comodines no es un ref.
_REF_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]*")

_API_HOSTS = frozenset({"api.github.com"})
_TIMEOUT_SEGUNDOS = 15.0


def _headers(token: str) -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "tenderflow",
    }


# Solo ``ValueError``: es el DNS rechazado por ``shared.ssrf``, antes de enviar
# nada, así que repetir no duplica un dispatch. El 2026-12-22 tumbó dos rescates
# de turnos, y la segunda consulta, 10 ms después, dio lo mismo: hay que esperar.
@retry(
    retry=retry_if_exception_type(ValueError),
    stop=stop_after_attempt(3),
    wait=wait_fixed(20),
    reraise=True,
)
def _pedir(
    metodo: str, ruta: str, *, headers: dict[str, str], body: bytes | None = None
) -> PinnedHttpsResponse:
    """Petición a ``https://api.github.com/<ruta>``."""
    return pinned_https_request(
        metodo,
        f"https://api.github.com/{ruta}",
        headers=headers,
        body=body,
        timeout_seconds=_TIMEOUT_SEGUNDOS,
        allowed_hosts=_API_HOSTS,
    )


def _leer(ruta: str, token: str) -> bytes:
    """Cuerpo de ``GET https://api.github.com/<ruta>``; lanza si no es 2xx."""
    with _pedir("GET", ruta, headers=_headers(token)) as response:
        response.raise_for_status()
        return b"".join(response.iter_content())


def ultimo_run(repo: str, workflow: str, *, token: str) -> datetime | None:
    """Cuándo se creó el run más reciente de ``workflow``, de cualquier evento y estado.

    ``None`` si no se puede saber (sin token, argumentos que no encajan, fallo
    de red o un workflow sin ningún run). Nunca lanza, como :func:`dispatch_workflow`.
    """
    if not token or not _REPO_RE.fullmatch(repo) or not _WORKFLOW_RE.fullmatch(workflow):
        log.warning("github_actions.ultimo_run_argumentos", repository=repo, workflow=workflow)
        return None
    try:
        cuerpo = json.loads(
            _leer(f"repos/{repo}/actions/workflows/{workflow}/runs?per_page=1", token)
        )
        runs = cuerpo["workflow_runs"]
        return datetime.fromisoformat(runs[0]["created_at"]) if runs else None
    except Exception as exc:
        log.warning("github_actions.ultimo_run_failed", workflow=workflow, error=str(exc))
        return None


def workflow_activo(repo: str, workflow: str, *, token: str) -> bool | None:
    """``False`` si alguien deshabilitó ``workflow`` en la pestaña Actions.

    Así se apaga un plano de orquestación sin tocar el repo (el cutover al
    worker lo hace con ``scrape-daily.yml``), y quien relanza workflows tiene
    que respetarlo. ``None`` si no se puede saber. Nunca lanza.
    """
    if not token or not _REPO_RE.fullmatch(repo) or not _WORKFLOW_RE.fullmatch(workflow):
        log.warning("github_actions.workflow_activo_argumentos", repository=repo, workflow=workflow)
        return None
    try:
        estado = json.loads(_leer(f"repos/{repo}/actions/workflows/{workflow}", token))["state"]
    except Exception as exc:
        log.warning("github_actions.workflow_activo_failed", workflow=workflow, error=str(exc))
        return None
    return str(estado) == "active"


def dispatch_workflow(repo: str, workflow: str, *, ref: str, token: str) -> bool:
    """Encola ``workflow`` sobre ``ref``. ``True`` si GitHub aceptó la petición.

    Aceptar no es terminar: la API responde ``204`` en cuanto encola el run, y
    lo que pase dentro se ve en el propio workflow. Nunca lanza: sin token,
    con argumentos que no encajan o con cualquier fallo de red devuelve
    ``False``, para que quien llama pueda caer a su alternativa (avisar a una
    persona) en vez de romper el paso que lo invocó.

    Args:
        repo: ``owner/nombre``.
        workflow: Nombre del fichero dentro de ``.github/workflows/``.
        ref: Rama o tag cuyo YAML se ejecuta.
        token: Token con ``actions: write`` sobre ``repo``.
    """
    if not token:
        log.info("github_actions.dispatch_sin_token", workflow=workflow)
        return False
    if not _REPO_RE.fullmatch(repo):
        log.warning("github_actions.invalid_repository", repository=repo)
        return False
    if not _WORKFLOW_RE.fullmatch(workflow):
        log.warning("github_actions.invalid_workflow", workflow=workflow)
        return False
    if not _REF_RE.fullmatch(ref) or ".." in ref:
        log.warning("github_actions.invalid_ref", ref=ref)
        return False

    try:
        with _pedir(
            "POST",
            f"repos/{repo}/actions/workflows/{workflow}/dispatches",
            headers={**_headers(token), "Content-Type": "application/json"},
            body=json.dumps({"ref": ref}).encode(),
        ) as response:
            response.raise_for_status()
    except Exception as exc:
        log.warning("github_actions.dispatch_failed", workflow=workflow, ref=ref, error=str(exc))
        return False
    log.info("github_actions.dispatched", workflow=workflow, ref=ref, repo=repo)
    return True
