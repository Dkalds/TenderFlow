"""Lanzar un workflow de GitHub Actions por ``workflow_dispatch``.

Una petición a la API de GitHub que encola un workflow. También lee cuándo corrió
uno por última vez (:func:`ultimo_run`) y si está habilitado
(:func:`workflow_activo`), con lo que ``scheduler.rescate_turnos`` relanza los
turnos programados que GitHub descarta.

Requiere un token con ``actions: write``. El de ``github.token`` vale: los
eventos que provoca ese token no encadenan workflows, con dos excepciones
documentadas, y ``workflow_dispatch`` es una de ellas. Fuera de Actions lo da
:func:`token_de_instalacion`, a nombre de una GitHub App.

El transporte es el de ``shared.outbound_http`` —HTTPS con DNS pinning y
allowlist de host—, el mismo que usa ``shared.release_assets``.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Literal, TypedDict
from urllib.parse import urlencode

from observability.logging import get_logger
from shared.outbound_http import PinnedHttpsResponse, pinned_https_request, reintentar_dns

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
        # Un token pegado con un salto de línea sale entero en el error de la cabecera.
        "Authorization": f"Bearer {token.strip()}",
        "User-Agent": "outvey",
    }


@reintentar_dns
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


def _b64url(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode()


def _jwt_de_app(app_id: str, clave_pem: str) -> str:
    """El JWT RS256 con el que una GitHub App se identifica: vale nueve minutos."""
    # Import perezoso: solo la API con la App instalada firma aquí.
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    clave = serialization.load_pem_private_key(clave_pem.encode(), password=None)
    if not isinstance(clave, rsa.RSAPrivateKey):
        raise ValueError("la clave de la App no es RSA")
    ahora = int(datetime.now(UTC).timestamp())
    # Un minuto atrás por si el reloj va adelantado, como recomienda GitHub.
    cuerpo = {"iat": ahora - 60, "exp": ahora + 480, "iss": app_id}
    firmado = ".".join(
        _b64url(json.dumps(parte).encode()) for parte in ({"alg": "RS256", "typ": "JWT"}, cuerpo)
    )
    firma = clave.sign(firmado.encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{firmado}.{_b64url(firma)}"


def token_de_instalacion(repo: str, *, app_id: str, clave_pem: str) -> str:
    """Token de una hora de la GitHub App instalada en ``repo``.

    Se pide solo para ese repositorio y solo con ``actions: write``, aunque la
    instalación tuviera más. **Nunca lanza**: devuelve ``""`` y deja el motivo en
    el log, sin la clave.
    """
    if not _REPO_RE.fullmatch(repo) or not app_id or not clave_pem:
        log.warning("github_app_token_sin_datos")
        return ""
    paso = "firma"
    try:
        # Una variable de entorno de una sola línea trae el PEM con `\n` literales.
        jwt = _jwt_de_app(app_id.strip(), clave_pem.replace("\\n", "\n").strip())
        paso = "instalacion"
        instalacion = int(json.loads(_leer(f"repos/{repo}/installation", jwt))["id"])
        paso = "token"
        cuerpo = {"repositories": [repo.split("/")[1]], "permissions": {"actions": "write"}}
        with _pedir(
            "POST",
            f"app/installations/{instalacion}/access_tokens",
            headers={**_headers(jwt), "Content-Type": "application/json"},
            body=json.dumps(cuerpo).encode(),
        ) as response:
            response.raise_for_status()
            return str(json.loads(b"".join(response.iter_content()))["token"])
    except Exception as exc:
        # Solo la clase: el mensaje de un parser puede citar lo que leía.
        log.warning("github_app_token_fallido", paso=paso, error=type(exc).__name__)
        return ""


@dataclass(frozen=True)
class CredencialDeActions:
    """Con qué entra este proceso en la API de Actions y sobre qué repositorio."""

    repo: str
    tipo: Literal["app", "token"]
    #: Con la App hace dos peticiones y devuelve ``""`` si fallan.
    pedir_token: Callable[[], str]


def credencial_de_actions() -> CredencialDeActions | None:
    """La GitHub App si está completa y, si no, el token personal; ``None`` sin ninguno.

    Solo en producción: un ``.env`` local con ella lanzaría workflows reales.
    """
    from config import settings

    if settings.ENV != "prod":
        return None
    repo = settings.VIGIA_TURNOS_REPO
    app_id = settings.VIGIA_TURNOS_APP_ID.strip()
    clave = settings.VIGIA_TURNOS_APP_PRIVATE_KEY.get_secret_value().strip()
    if app_id and clave:
        pedir = partial(token_de_instalacion, repo, app_id=app_id, clave_pem=clave)
        return CredencialDeActions(repo, "app", pedir)
    # Pegado con un salto de línea, `http.client` lo imprimiría entero en su error.
    token = settings.VIGIA_TURNOS_GITHUB_TOKEN.get_secret_value().strip()
    return CredencialDeActions(repo, "token", lambda: token) if token else None


#: Runs que mira :func:`ultimo_run`. Al buscar por job cada uno cuesta una
#: petición, y se para en el primero que lo corrió.
_RUNS = 20


def _corrio_job(repo: str, run_id: int, job: str, token: str) -> bool:
    """Si ``job`` no se saltó en ese run. Un run en cola, aún sin jobs, cuenta."""
    jobs = json.loads(_leer(f"repos/{repo}/actions/runs/{int(run_id)}/jobs", token))["jobs"]
    return not jobs or any(j["name"] == job and j["conclusion"] != "skipped" for j in jobs)


def job_acabo_bien(repo: str, run_id: int, job: str, *, token: str) -> bool:
    """Si ``job`` terminó en verde en ese run, acabara como acabara el run.

    ``False`` también si no se puede leer. Nunca lanza.
    """
    try:
        jobs = json.loads(_leer(f"repos/{repo}/actions/runs/{int(run_id)}/jobs", token))["jobs"]
        return any(j["name"] == job and j["conclusion"] == "success" for j in jobs)
    except Exception as exc:
        log.warning("github_actions.job_acabo_bien_failed", run_id=run_id, error=str(exc))
        return False


#: Los eventos con los que corre un workflow que no es de cron y a mano.
_EVENTOS = {
    "entrega.yml": ("workflow_run",),
    "etiquetas-tecnologia.yml": ("workflow_dispatch",),
    "ml-scoring.yml": ("schedule", "workflow_dispatch", "workflow_run"),
    "mudar-region.yml": ("workflow_dispatch",),
    "operaciones-datos.yml": ("workflow_dispatch",),
    "scrape-bulk.yml": ("workflow_dispatch",),
}


def eventos_de(workflow: str) -> tuple[str, ...]:
    """Los eventos por los que se piden los runs de ``workflow``.

    Son los del trabajo programado; los de un PR no cuentan. Se filtra en la
    petición, así que tampoco ocupan la página ni entran en el total.
    """
    return _EVENTOS.get(workflow, ("schedule", "workflow_dispatch"))


class RunDeWorkflow(TypedDict):
    """Los campos que se leen de un run en la API de GitHub."""

    id: int
    status: str
    conclusion: str | None
    created_at: str
    run_started_at: str | None
    updated_at: str
    head_sha: str
    html_url: str


def _runs_por_evento(
    repo: str,
    workflow: str,
    token: str,
    filtros: Mapping[str, str | int],
    eventos: tuple[str, ...] | None = None,
) -> tuple[int, list[RunDeWorkflow]]:
    """``(total, runs)`` con una petición por evento, del más reciente al más viejo.

    Trae una página de cada uno. Lanza si alguna falla: con una a medias, el último
    run podría ser el que falta.
    """
    total = 0
    runs: list[RunDeWorkflow] = []
    for evento in eventos or eventos_de(workflow):
        consulta = urlencode({**filtros, "event": evento})
        ruta = f"repos/{repo}/actions/workflows/{workflow}/runs?{consulta}"
        cuerpo = json.loads(_leer(ruta, token))
        total += int(cuerpo["total_count"])
        runs += cuerpo["workflow_runs"]
    # ISO 8601 en UTC y sin decimales: el orden del texto es el del tiempo.
    return total, sorted(runs, key=lambda r: r["created_at"], reverse=True)


def ultimo_run(repo: str, workflow: str, *, token: str, job: str | None = None) -> datetime | None:
    """Cuándo se creó el run más reciente de ``workflow``, en cualquier estado.

    Los de un PR no cuentan (:func:`eventos_de`).

    ``job`` (su ``name:``) busca el más reciente en el que ese job no se saltó,
    para un workflow que elige uno por entrada: la API no dice con qué entradas
    se lanzó un run. Si ninguno de los últimos ``_RUNS`` lo corrió,
    devuelve la fecha del más viejo de ellos: desde entonces, al menos, no corre.

    ``None`` si no se puede saber (sin token, argumentos que no encajan, fallo
    de red o un workflow sin ningún run). Nunca lanza, como :func:`dispatch_workflow`.
    """
    if not token or not _REPO_RE.fullmatch(repo) or not _WORKFLOW_RE.fullmatch(workflow):
        log.warning("github_actions.ultimo_run_argumentos", repository=repo, workflow=workflow)
        return None
    try:
        # Más atrás de los ``_RUNS`` primeros puede haber huecos de un evento sin leer.
        runs = _runs_por_evento(repo, workflow, token, {"per_page": _RUNS})[1][:_RUNS]
        if not runs:
            return None
        elegido = runs[0]
        if job:
            elegido = next((r for r in runs if _corrio_job(repo, r["id"], job, token)), runs[-1])
        return datetime.fromisoformat(elegido["created_at"])
    except Exception as exc:
        log.warning("github_actions.ultimo_run_failed", workflow=workflow, error=str(exc))
        return None


def listar_runs(
    repo: str,
    workflow: str,
    *,
    token: str,
    cuantos: int = 20,
    pagina: int = 1,
    desde: datetime | None = None,
    conclusion: str | None = None,
    push_a: str | None = None,
) -> tuple[int, list[RunDeWorkflow]] | None:
    """``(total que casan, los de esta página)``, del más reciente al más viejo.

    La página trae hasta ``cuantos`` de cada evento (:func:`eventos_de`); los de un PR no
    salen ni en ella ni en el total. ``push_a`` deja solo los que lanzó un push a esa
    rama. ``None`` si no se puede saber; con ``(0, [])`` GitHub contestó que no hay
    ninguno, que es lo que :func:`ultimo_run` no distingue. Nunca lanza.
    """
    if not token or not _REPO_RE.fullmatch(repo) or not _WORKFLOW_RE.fullmatch(workflow):
        log.warning("github_actions.listar_runs_argumentos", repository=repo, workflow=workflow)
        return None
    filtros: dict[str, str | int] = {"per_page": cuantos, "page": pagina}
    if desde is not None:
        filtros["created"] = f">={desde.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}"
    if conclusion is not None:
        filtros["status"] = conclusion
    if push_a is not None:
        filtros["branch"] = push_a
    try:
        return _runs_por_evento(repo, workflow, token, filtros, ("push",) if push_a else None)
    except Exception as exc:
        log.warning("github_actions.listar_runs_failed", workflow=workflow, error=str(exc))
        return None


def _campo_de_workflow(repo: str, workflow: str, campo: str, token: str) -> str | None:
    """Un campo de la ficha de ``workflow``; ``None`` si no se puede leer. Nunca lanza."""
    if not token or not _REPO_RE.fullmatch(repo) or not _WORKFLOW_RE.fullmatch(workflow):
        log.warning("github_actions.workflow_argumentos", repository=repo, workflow=workflow)
        return None
    try:
        return str(json.loads(_leer(f"repos/{repo}/actions/workflows/{workflow}", token))[campo])
    except Exception as exc:
        log.warning("github_actions.workflow_failed", workflow=workflow, error=str(exc))
        return None


def workflow_activo(repo: str, workflow: str, *, token: str) -> bool | None:
    """``False`` si alguien deshabilitó ``workflow`` en la pestaña Actions.

    Así se apaga un plano de orquestación sin tocar el repo (el cutover al
    worker lo hace con ``scrape-daily.yml``), y quien relanza workflows tiene
    que respetarlo. ``None`` si no se puede saber. Nunca lanza.
    """
    estado = _campo_de_workflow(repo, workflow, "state", token)
    return None if estado is None else estado == "active"


def workflows_activos(repo: str, *, token: str) -> dict[str, bool] | None:
    """Cada workflow de ``repo`` por el nombre de su fichero y si está habilitado.

    Lo mismo que :func:`workflow_activo` para todos, con una sola petición.
    ``None`` si no se puede saber. Nunca lanza.
    """
    if not token or not _REPO_RE.fullmatch(repo):
        log.warning("github_actions.workflows_argumentos", repository=repo)
        return None
    try:
        cuerpo = json.loads(_leer(f"repos/{repo}/actions/workflows?per_page=100", token))
        return {
            str(w["path"]).rsplit("/", 1)[-1]: w["state"] == "active" for w in cuerpo["workflows"]
        }
    except Exception as exc:
        log.warning("github_actions.workflows_failed", error=str(exc))
        return None


def workflow_creado(repo: str, workflow: str, *, token: str) -> datetime | None:
    """Cuándo dio de alta GitHub ``workflow``; ``None`` si no se puede saber."""
    creado = _campo_de_workflow(repo, workflow, "created_at", token)
    return None if creado is None else datetime.fromisoformat(creado)


def runs_sin_terminar(repo: str, workflow: str, *, token: str) -> int | None:
    """Cuántos de los últimos 20 runs de cada evento de ``workflow`` siguen en curso o en cola.

    Cuenta todo lo que no es ``completed``: un run que espera su grupo de
    ``concurrency`` está en ``pending``, no en ``queued``. Los de un PR no
    cuentan. ``None`` si no se puede saber. Nunca lanza.
    """
    if not token or not _REPO_RE.fullmatch(repo) or not _WORKFLOW_RE.fullmatch(workflow):
        log.warning("github_actions.runs_argumentos", repository=repo, workflow=workflow)
        return None
    try:
        _, runs = _runs_por_evento(repo, workflow, token, {"per_page": 20})
        return len([r for r in runs if r["status"] != "completed"])
    except Exception as exc:
        log.warning("github_actions.runs_failed", workflow=workflow, error=str(exc))
        return None


def dispatch_workflow(
    repo: str, workflow: str, *, ref: str, token: str, inputs: Mapping[str, str] | None = None
) -> bool:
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
        inputs: Entradas del ``workflow_dispatch``; sin ellas valen sus defaults.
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
            body=json.dumps({"ref": ref} | ({"inputs": dict(inputs)} if inputs else {})).encode(),
        ) as response:
            response.raise_for_status()
    except Exception as exc:
        log.warning("github_actions.dispatch_failed", workflow=workflow, ref=ref, error=str(exc))
        return False
    log.info("github_actions.dispatched", workflow=workflow, ref=ref, repo=repo)
    return True
