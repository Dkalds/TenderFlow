"""``shared/github_actions.py``: lanzar un workflow por dispatch y leer sus runs."""

from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qsl, urlsplit

import pytest
import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from pydantic import SecretStr

from config import settings
from scheduler.jobs.informe_mensual import _WORKFLOWS_CARGADOS
from scripts.esperar_plano_de_datos import PLANO_DE_DATOS
from services.tareas_automaticas import TAREAS
from shared import github_actions
from shared.ssrf import ResolucionRechazada
from tests.workflows_comun import leer, runs_de_github

_API = "https://api.github.com/repos/Dkalds/Outvey/actions/workflows"
_CAIDO = OSError("DNS caído")
_UNO = {"id": 1, "status": "completed", "created_at": "2026-12-04T01:00:00Z"}


@pytest.fixture
def esperas(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Las pausas entre intentos, sin esperarlas."""
    pausas: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", pausas.append)
    return pausas


class _Respuesta:
    """Doble mínimo de ``PinnedHttpsResponse``."""

    def __init__(self, status_code: int, cuerpo: object = None) -> None:
        self.status_code = status_code
        self._cuerpo = json.dumps(cuerpo).encode()

    def raise_for_status(self) -> None:
        if self.status_code >= 300:
            raise RuntimeError(f"Pinned HTTPS response status {self.status_code}")

    def iter_content(self) -> Iterator[bytes]:
        # Dos trozos: el cuerpo no tiene por qué llegar entero en uno.
        mitad = len(self._cuerpo) // 2
        yield from (self._cuerpo[:mitad], self._cuerpo[mitad:])

    def __enter__(self) -> _Respuesta:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


def _llamar(funcion: str, respuestas: Any, **kwargs: Any) -> tuple[Any, MagicMock]:
    """El resultado de ``github_actions.<funcion>`` y las peticiones que hizo.

    ``respuestas``: una lista en orden, una función o una excepción para todas.
    """
    argumentos = {
        "repo": "Dkalds/Outvey",
        "workflow": "scrape-daily.yml",
        "token": "t0k3n",
        **({"ref": "master"} if funcion == "dispatch_workflow" else {}),
        **kwargs,
    }
    posicionales = argumentos.pop("repo"), argumentos.pop("workflow")
    with patch.object(github_actions, "pinned_https_request", side_effect=respuestas) as request:
        return getattr(github_actions, funcion)(*posicionales, **argumentos), request


def _con_runs(*runs: dict[str, Any], jobs: Any = ()) -> Any:
    """GitHub con esos runs, del más nuevo al más viejo, y los jobs de cada uno en orden."""
    de_cada_run = iter(jobs)

    def contestar(_metodo: str, url: str, **_kwargs: Any) -> _Respuesta:
        if url.endswith("/jobs"):
            return _Respuesta(200, {"jobs": next(de_cada_run)})
        return _Respuesta(200, runs_de_github(url, list(runs)))

    return contestar


def _pedido(request: MagicMock) -> list[dict[str, str]]:
    """Los filtros de cada petición de runs, en orden."""
    return [dict(parse_qsl(urlsplit(c.args[1]).query)) for c in request.call_args_list]


def _lanzar(respuestas: Any, **kwargs: Any) -> tuple[Any, MagicMock]:
    return _llamar("dispatch_workflow", respuestas, **kwargs)


def _cuerpo_enviado(request: MagicMock) -> Any:
    return json.loads(request.call_args.kwargs["body"])


# --- dispatch_workflow ------------------------------------------------------


def test_un_204_es_un_workflow_encolado() -> None:
    aceptado, request = _lanzar([_Respuesta(204)])

    assert aceptado is True
    request.assert_called_once()
    assert request.call_args.args == ("POST", f"{_API}/scrape-daily.yml/dispatches")
    enviado = request.call_args.kwargs
    # Las entradas solo viajan si las hay.
    assert _cuerpo_enviado(request) == {"ref": "master"}
    assert enviado["headers"]["Authorization"] == "Bearer t0k3n"
    # El token solo puede salir hacia la API de GitHub.
    assert enviado["allowed_hosts"] == frozenset({"api.github.com"})


@pytest.mark.parametrize(
    "campos",
    [{"ref": "claude/una-rama"}, {"ref": "master", "inputs": {"modelo": "tecnologias"}}],
    ids=["rama_con_barra", "con_entradas"],
)
def test_dispatch_manda_la_rama_y_las_entradas(campos: dict[str, Any]) -> None:
    aceptado, request = _lanzar([_Respuesta(204)], **campos)

    assert aceptado is True
    assert _cuerpo_enviado(request) == campos


@pytest.mark.parametrize(
    "respuestas", [[_Respuesta(403)], _CAIDO], ids=["token_sin_actions_write", "red"]
)
def test_un_dispatch_fallido_devuelve_false_y_no_lanza(respuestas: Any) -> None:
    assert _lanzar(respuestas)[0] is False


# El rechazo del DNS ocurre antes de enviar nada: repetirlo no duplica un dispatch.
_DNS_RARO = ResolucionRechazada("Host resuelve a una dirección no global")


def test_un_dns_que_se_recupera_no_pierde_la_peticion(esperas: list[float]) -> None:
    aceptado, request = _lanzar([_DNS_RARO, _DNS_RARO, _Respuesta(204)])

    assert aceptado is True
    assert request.call_count == 3
    assert len(esperas) == 2


def test_un_dns_que_no_se_recupera_se_abandona(esperas: list[float]) -> None:
    aceptado, request = _lanzar(_DNS_RARO)

    assert aceptado is False
    assert request.call_count == 3
    assert sum(esperas) <= 60


def test_un_fallo_tras_enviar_no_se_repite(esperas: list[float]) -> None:
    """Sin respuesta no se sabe si GitHub encoló: un segundo POST lanzaría otro run."""
    aceptado, request = _lanzar(requests.RequestException("Pinned HTTPS request failed"))

    assert aceptado is False
    request.assert_called_once()
    assert esperas == []


@pytest.mark.parametrize(
    "argumento",
    [
        {"repo": "no-es-un-repo"},
        {"repo": "Dkalds/Outvey/../otro"},
        {"workflow": "../../releases/latest"},
        {"workflow": "train-model"},
        {"workflow": "a/b.yml"},
        {"ref": "rama con espacios"},
        {"ref": "../master"},
        {"ref": "feature/../master"},
        {"ref": ""},
    ],
)
def test_lo_que_no_encaja_no_sale_a_la_red(argumento: dict[str, str]) -> None:
    """Repo y workflow van en la ruta de la URL: nada que cambie de recurso."""
    aceptado, request = _lanzar([_Respuesta(204)], **argumento)

    assert aceptado is False
    request.assert_not_called()


# --- Lo común a las lecturas ------------------------------------------------


@pytest.mark.parametrize(
    ("funcion", "resultado"),
    [("dispatch_workflow", False), ("ultimo_run", None), ("workflow_activo", None)],
)
def test_sin_token_no_sale_a_la_red(funcion: str, resultado: bool | None) -> None:
    devuelto, request = _llamar(funcion, [_Respuesta(200, {"state": "active"})], token="")

    assert devuelto is resultado
    request.assert_not_called()


@pytest.mark.parametrize(
    ("funcion", "respuestas"),
    [
        ("runs_sin_terminar", [_Respuesta(403)]),
        ("ultimo_run", [_Respuesta(404)]),
        ("ultimo_run", _CAIDO),
        ("ultimo_run", [_Respuesta(200, {"otra": "cosa"})]),
        ("ultimo_run", _con_runs()),
        # Con un evento sin contestar no se sabe si el último es el del otro.
        ("ultimo_run", [_Respuesta(200, {"total_count": 1, "workflow_runs": [_UNO]}), _CAIDO]),
        ("listar_runs", [_Respuesta(200, {"total_count": 1, "workflow_runs": [_UNO]}), _CAIDO]),
        ("workflow_activo", [_Respuesta(404)]),
        ("workflow_activo", _CAIDO),
        ("workflow_activo", [_Respuesta(200, {})]),
        ("workflow_creado", [_Respuesta(404)]),
        ("listar_runs", [_Respuesta(404)]),
        ("listar_runs", _CAIDO),
    ],
)
def test_lo_que_no_se_pudo_leer_es_none_y_no_lanza(funcion: str, respuestas: Any) -> None:
    assert _llamar(funcion, respuestas)[0] is None


def test_un_token_con_salto_de_linea_no_llega_a_la_cabecera() -> None:
    """``http.client`` cita la cabecera entera en su error, y ese error se registra."""
    activo, request = _llamar(
        "workflow_activo", [_Respuesta(200, {"state": "active"})], token="t0k3n\n"
    )
    assert activo
    assert request.call_args.kwargs["headers"]["Authorization"] == "Bearer t0k3n"


# --- Cada lectura -----------------------------------------------------------


@pytest.mark.parametrize(
    ("estados", "esperados"),
    # ``pending`` es esperar el grupo de concurrencia: ni ``in_progress`` ni ``queued``.
    [(["pending", "in_progress", "completed", "completed"], 2), ([], 0)],
)
def test_runs_sin_terminar_cuenta_los_que_no_han_acabado(
    estados: list[str], esperados: int
) -> None:
    runs = [_UNO | {"status": e} for e in estados]
    assert _llamar("runs_sin_terminar", _con_runs(*runs))[0] == esperados


@pytest.mark.parametrize("evento", ["pull_request", "pull_request_review"])
def test_los_runs_que_lanza_un_pr_no_cuentan_por_muchos_que_sean(evento: str) -> None:
    """La última pasada, la lista y el recuento son los del trabajo programado."""
    ajeno = {"event": evento, "status": "in_progress", "created_at": "2026-12-05T01:00:00Z"}
    propio = {"event": "schedule", "status": "pending", "created_at": "2026-12-04T01:00:00Z"}
    github = _con_runs(*[ajeno] * 100, propio)

    assert _llamar("ultimo_run", github)[0] == datetime(2026, 12, 4, 1, tzinfo=UTC)
    assert _llamar("listar_runs", github)[0] == (1, [propio])
    assert _llamar("runs_sin_terminar", github)[0] == 1


def test_un_workflow_que_solo_corrio_un_pr_esta_sin_estrenar() -> None:
    """``rescatar`` cuenta entonces el plazo desde su alta."""
    ajeno = _UNO | {"event": "pull_request"}
    assert _llamar("listar_runs", _con_runs(ajeno), cuantos=1)[0] == (0, [])


def test_se_piden_los_eventos_con_los_que_corre_cada_workflow() -> None:
    """Ni uno de menos ni uno de más: cada evento es una petición a la API."""
    leidos = {
        *PLANO_DE_DATOS,
        *_WORKFLOWS_CARGADOS,
        *(w for t in TAREAS for w in (t.workflow, *t.comparte_cola_con)),
        "entrega.yml",
        "smoke.yml",
    }
    for workflow in leidos:
        assert set(github_actions.eventos_de(workflow)) == set(leer(workflow)[True]), workflow


def test_ultimo_run_es_el_mas_reciente_de_todos_los_eventos() -> None:
    a_mano = {"event": "workflow_dispatch", "created_at": "2026-12-04T01:16:29Z"}
    del_cron = {"event": "schedule", "created_at": "2026-12-03T20:23:00Z"}

    cuando, request = _llamar("ultimo_run", _con_runs(a_mano, del_cron))

    assert cuando == datetime(2026, 12, 4, 1, 16, 29, tzinfo=UTC)
    assert request.call_args.args[1].startswith(f"{_API}/scrape-daily.yml/runs?")
    assert {p["event"] for p in _pedido(request)} == {"schedule", "workflow_dispatch"}
    assert request.call_args.kwargs["allowed_hosts"] == frozenset({"api.github.com"})


def test_listar_runs_ordena_los_de_todos_los_eventos() -> None:
    runs = [
        {"id": i, "event": evento, "created_at": f"2026-12-0{i}T01:00:00Z"}
        for i, evento in ((4, "workflow_run"), (3, "schedule"), (2, "workflow_run"))
    ]
    github = _con_runs(*runs)
    assert _llamar("listar_runs", github, workflow="ml-scoring.yml")[0] == (3, runs)


def _jobs(a: str | None, b: str | None) -> list[dict[str, str | None]]:
    return [{"name": "A", "conclusion": a}, {"name": "B", "conclusion": b}]


@pytest.mark.parametrize(
    ("jobs_por_run", "dia"),
    [
        # El más reciente entrenó otro modelo: vale el anterior, aunque fallara.
        ([_jobs("success", "skipped"), _jobs("skipped", "failure")], 19),
        # En marcha (sin conclusión) y en cola (sin jobs todavía) cuentan.
        ([_jobs("skipped", None), _jobs("skipped", "success")], 20),
        ([[], _jobs("skipped", "success")], 20),
        # Ninguno lo corrió: al menos desde el más viejo.
        ([_jobs("success", "skipped"), _jobs("success", "skipped")], 19),
    ],
)
def test_ultimo_run_por_job_ignora_los_runs_que_lo_saltaron(jobs_por_run: Any, dia: int) -> None:
    """Dos runs, el más nuevo del día 20 y el otro del 19."""
    runs = [{"id": 20 - i, "created_at": f"2026-12-{20 - i}T03:10:00Z"} for i in range(2)]
    cuando, _ = _llamar("ultimo_run", _con_runs(*runs, jobs=jobs_por_run), job="B")
    assert cuando == datetime(2026, 12, dia, 3, 10, tzinfo=UTC)


@pytest.mark.parametrize(
    ("respuesta", "bien"),
    [
        (_Respuesta(200, {"jobs": _jobs("failure", "success")}), True),
        (_Respuesta(200, {"jobs": _jobs("success", "failure")}), False),
        (_Respuesta(200, {"jobs": _jobs("success", "skipped")}), False),
        (_Respuesta(404), False),
    ],
)
def test_job_acabo_bien_mira_el_job_y_no_el_run(respuesta: Any, bien: bool) -> None:
    with patch.object(github_actions, "pinned_https_request", side_effect=[respuesta]):
        assert github_actions.job_acabo_bien("Dkalds/Outvey", 7, "B", token="t0k3n") is bien


@pytest.mark.parametrize(
    ("estado", "esperado"),
    [("active", True), ("disabled_manually", False), ("disabled_inactivity", False)],
)
def test_workflow_activo_lee_el_estado(estado: str, esperado: bool) -> None:
    cuerpo = {"path": ".github/workflows/x.yml", "state": estado}
    activo, request = _llamar("workflow_activo", [_Respuesta(200, cuerpo)])

    assert activo is esperado
    assert request.call_args.args == ("GET", f"{_API}/scrape-daily.yml")


def test_workflow_creado_lee_la_fecha_de_alta() -> None:
    respuesta = _Respuesta(200, {"created_at": "2026-12-28T10:00:00.000Z"})
    creado, _ = _llamar("workflow_creado", [respuesta])
    assert creado == datetime(2026, 12, 28, 10, tzinfo=UTC)


def test_listar_runs_filtra_por_fecha_y_conclusion() -> None:
    bien, mal = _UNO | {"conclusion": "success"}, _UNO | {"conclusion": "failure"}
    leido, request = _llamar(
        "listar_runs",
        _con_runs(mal, *[bien] * 42),
        cuantos=1,
        desde=datetime(2026, 12, 1, tzinfo=UTC),
        conclusion="success",
    )
    assert leido == (42, [bien])
    comunes = {"per_page": "1", "page": "1", "status": "success"}
    comunes["created"] = ">=2026-12-01T00:00:00Z"
    assert _pedido(request) == [comunes | {"event": e} for e in ("schedule", "workflow_dispatch")]


def test_listar_runs_puede_quedarse_con_los_push_a_una_rama() -> None:
    _, request = _llamar("listar_runs", _con_runs(), cuantos=1, push_a="master")
    assert _pedido(request) == [{"per_page": "1", "page": "1", "branch": "master", "event": "push"}]


def test_workflows_activos_los_lee_todos_de_una_vez() -> None:
    cuerpo = {
        "workflows": [
            {"path": ".github/workflows/smoke.yml", "state": "active"},
            {"path": ".github/workflows/pliegos.yml", "state": "disabled_manually"},
        ]
    }
    with patch.object(
        github_actions, "pinned_https_request", side_effect=[_Respuesta(200, cuerpo)]
    ) as request:
        activos = github_actions.workflows_activos("Dkalds/Outvey", token="t0k3n")

    assert activos == {"smoke.yml": True, "pliegos.yml": False}
    assert request.call_args.args == ("GET", f"{_API}?per_page=100")


def test_workflows_activos_no_da_por_activo_lo_que_no_pudo_leer(esperas: list[float]) -> None:
    with patch.object(github_actions, "pinned_https_request", side_effect=_CAIDO):
        assert github_actions.workflows_activos("Dkalds/Outvey", token="t0k3n") is None


@pytest.mark.parametrize(
    ("env", "ajustes", "tipo"),
    [
        ("prod", {"APP_ID": "123", "APP_PRIVATE_KEY": "pem", "GITHUB_TOKEN": "t"}, "app"),
        ("prod", {"APP_ID": "123", "GITHUB_TOKEN": "t"}, "token"),
        ("prod", {}, None),
        # Un `.env` local con ella lanzaría workflows de verdad.
        ("dev", {"GITHUB_TOKEN": "t"}, None),
    ],
)
def test_con_que_credencial_se_entra(
    monkeypatch: pytest.MonkeyPatch, env: str, ajustes: dict[str, str], tipo: str | None
) -> None:
    monkeypatch.setattr(settings, "ENV", env)
    monkeypatch.setattr(settings, "VIGIA_TURNOS_APP_ID", ajustes.get("APP_ID", ""))
    for nombre in ("APP_PRIVATE_KEY", "GITHUB_TOKEN"):
        valor = SecretStr(ajustes.get(nombre, ""))
        monkeypatch.setattr(settings, f"VIGIA_TURNOS_{nombre}", valor)

    credencial = github_actions.credencial_de_actions()

    assert (credencial.tipo if credencial else None) == tipo


def test_listar_runs_distingue_ninguno_de_no_se_sabe() -> None:
    assert _llamar("listar_runs", _con_runs())[0] == (0, [])
    assert _llamar("listar_runs", _con_runs(), repo="no-es-un-repo")[0] is None


# --- token_de_instalacion: entrar como GitHub App ---------------------------


@pytest.fixture(scope="module")
def clave_rsa() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _pem(clave: rsa.RSAPrivateKey) -> str:
    return clave.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode()


def _token_de_app(respuestas: Any, clave_pem: str) -> tuple[str, MagicMock]:
    with patch.object(github_actions, "pinned_https_request", side_effect=respuestas) as request:
        token = github_actions.token_de_instalacion(
            "Dkalds/Outvey", app_id="123", clave_pem=clave_pem
        )
    return token, request


def _de_b64url(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


@pytest.mark.parametrize("en_una_linea", [False, True])
def test_la_app_pide_un_token_solo_de_este_repo_y_solo_de_actions(
    clave_rsa: rsa.RSAPrivateKey, en_una_linea: bool
) -> None:
    pem = _pem(clave_rsa)
    if en_una_linea:  # como lo guarda quien pega el PEM en una variable de una línea
        pem = pem.replace("\n", "\\n")
    token, request = _token_de_app(
        [_Respuesta(200, {"id": 42}), _Respuesta(201, {"token": "ghs_x"})], pem
    )

    assert token == "ghs_x"
    leer, pedir = request.call_args_list
    assert leer.args == ("GET", "https://api.github.com/repos/Dkalds/Outvey/installation")
    assert pedir.args == ("POST", "https://api.github.com/app/installations/42/access_tokens")
    assert json.loads(pedir.kwargs["body"]) == {
        "repositories": ["Outvey"],
        "permissions": {"actions": "write"},
    }
    # El JWT lo firma la clave de la App y no pasa de los diez minutos que admite GitHub.
    cabecera, cuerpo, firma = (
        pedir.kwargs["headers"]["Authorization"].removeprefix("Bearer ").split(".")
    )
    clave_rsa.public_key().verify(
        _de_b64url(firma), f"{cabecera}.{cuerpo}".encode(), padding.PKCS1v15(), hashes.SHA256()
    )
    assert json.loads(_de_b64url(cabecera))["alg"] == "RS256"
    datos = json.loads(_de_b64url(cuerpo))
    assert datos["iss"] == "123"
    assert datos["iat"] < datetime.now(UTC).timestamp() < datos["exp"]
    assert datos["exp"] - datos["iat"] <= 600


@pytest.mark.parametrize(
    "respuestas",
    [
        [_Respuesta(404)],  # la App no está instalada en este repositorio
        [_Respuesta(200, {"id": 42}), _Respuesta(422)],  # sin el permiso de Actions
        _CAIDO,
    ],
)
def test_si_la_app_falla_no_hay_token_ni_excepcion(
    clave_rsa: rsa.RSAPrivateKey, respuestas: Any
) -> None:
    assert _token_de_app(respuestas, _pem(clave_rsa))[0] == ""


def test_una_clave_rota_no_sale_a_la_red_ni_al_log() -> None:
    with patch.object(github_actions, "log") as log:
        token, request = _token_de_app([], "c0nf1d3nc14l")

    assert token == ""
    request.assert_not_called()
    assert "c0nf1d3nc14l" not in str(log.mock_calls)
