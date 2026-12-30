"""Tests de ``shared/github_actions.py`` — lanzar un workflow por dispatch.

Lo usa el paso semanal de active learning para pedir ``ml-entrenar.yml`` en
vez de entrenar dentro de un runner que no puede publicar el artefacto.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import pytest
import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from shared import github_actions
from shared.ssrf import ResolucionRechazada

_URL = "https://api.github.com/repos/Dkalds/TenderFlow/actions/workflows/ml-entrenar.yml/dispatches"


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


def _lanzar(respuesta: Any, **kwargs: Any) -> tuple[bool, Any]:
    argumentos = {"ref": "master", "token": "t0k3n", **kwargs}
    with patch.object(github_actions, "pinned_https_request", side_effect=respuesta) as request:
        aceptado = github_actions.dispatch_workflow(
            argumentos.pop("repo", "Dkalds/TenderFlow"),
            argumentos.pop("workflow", "ml-entrenar.yml"),
            **argumentos,
        )
    return aceptado, request


def test_un_204_es_un_workflow_encolado() -> None:
    aceptado, request = _lanzar([_Respuesta(204)])

    assert aceptado is True
    request.assert_called_once()
    metodo, url = request.call_args.args
    assert (metodo, url) == ("POST", _URL)
    enviado = request.call_args.kwargs
    assert json.loads(enviado["body"]) == {"ref": "master"}
    assert enviado["headers"]["Authorization"] == "Bearer t0k3n"
    # El token solo puede salir hacia la API de GitHub.
    assert enviado["allowed_hosts"] == frozenset({"api.github.com"})


def test_sin_permiso_devuelve_false_y_no_lanza() -> None:
    """El caso de un token sin ``actions: write``: 403, y quien llama avisa."""
    aceptado, _request = _lanzar([_Respuesta(403)])

    assert aceptado is False


def test_un_fallo_de_red_devuelve_false() -> None:
    aceptado, _request = _lanzar(OSError("DNS caído"))

    assert aceptado is False


# El rechazo del DNS ocurre antes de enviar nada: repetirlo no duplica un dispatch.
_DNS_RARO = ResolucionRechazada("Host resuelve a una dirección no global")


def test_un_dns_que_se_recupera_no_pierde_la_peticion(esperas: list[float]) -> None:
    """Runs del 2026-12-22 (02:24 y 17:14): el rescate salió en rojo por una respuesta del DNS."""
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


def test_sin_token_no_sale_a_la_red() -> None:
    aceptado, request = _lanzar([_Respuesta(204)], token="")

    assert aceptado is False
    request.assert_not_called()


@pytest.mark.parametrize(
    "argumento",
    [
        {"repo": "no-es-un-repo"},
        {"repo": "Dkalds/TenderFlow/../otro"},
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


def test_una_rama_con_barra_es_un_ref_valido() -> None:
    aceptado, request = _lanzar([_Respuesta(204)], ref="claude/una-rama")

    assert aceptado is True
    assert json.loads(request.call_args.kwargs["body"]) == {"ref": "claude/una-rama"}


# --- runs_sin_terminar: si hay otro run en curso o en cola ------------------


def _sin_terminar(respuesta: Any) -> int | None:
    with patch.object(github_actions, "pinned_https_request", side_effect=respuesta):
        return github_actions.runs_sin_terminar(
            "Dkalds/TenderFlow", "scrape-daily.yml", token="t0k3n"
        )


def test_un_run_que_espera_su_grupo_de_concurrencia_cuenta() -> None:
    """Está en ``pending``: preguntar solo por ``in_progress`` y ``queued`` no lo ve."""
    estados = ["pending", "in_progress", "completed", "completed"]
    cuerpo = {"workflow_runs": [{"status": e} for e in estados]}

    assert _sin_terminar([_Respuesta(200, cuerpo)]) == 2
    assert _sin_terminar([_Respuesta(200, {"workflow_runs": []})]) == 0


def test_sin_poder_leer_los_runs_no_dice_cero() -> None:
    assert _sin_terminar([_Respuesta(403)]) is None


# --- ultimo_run: cuándo corrió un workflow por última vez -------------------

_URL_RUNS = "https://api.github.com/repos/Dkalds/TenderFlow/actions/workflows/scrape-daily.yml/runs?per_page=1"
_TOKEN = "t0k3n"


def _ultimo(respuesta: Any, token: str = _TOKEN) -> tuple[datetime | None, Any]:
    with patch.object(github_actions, "pinned_https_request", side_effect=respuesta) as request:
        cuando = github_actions.ultimo_run("Dkalds/TenderFlow", "scrape-daily.yml", token=token)
    return cuando, request


def test_ultimo_run_lee_la_fecha_de_creacion_del_mas_reciente() -> None:
    cuerpo = {"total_count": 9, "workflow_runs": [{"created_at": "2026-12-04T01:16:29Z"}]}

    cuando, request = _ultimo([_Respuesta(200, cuerpo)])

    assert cuando == datetime(2026, 12, 4, 1, 16, 29, tzinfo=UTC)
    assert request.call_args.args == ("GET", _URL_RUNS)
    assert request.call_args.kwargs["allowed_hosts"] == frozenset({"api.github.com"})


def test_ultimo_run_de_un_workflow_sin_runs_es_none() -> None:
    cuando, _request = _ultimo([_Respuesta(200, {"total_count": 0, "workflow_runs": []})])

    assert cuando is None


@pytest.mark.parametrize(
    "respuesta", [[_Respuesta(404)], OSError("DNS caído"), [_Respuesta(200, {"otra": "cosa"})]]
)
def test_ultimo_run_no_lanza_ante_un_fallo(respuesta: Any) -> None:
    cuando, _request = _ultimo(respuesta)

    assert cuando is None


def _ultimo_por_job(jobs_por_run: dict[int, list[dict[str, str | None]]]) -> datetime | None:
    """Runs del más nuevo al más viejo, creados un día antes cada uno."""
    runs = [
        {"id": run_id, "created_at": f"2026-12-{20 - i:02d}T03:10:00Z"}
        for i, run_id in enumerate(jobs_por_run)
    ]
    respuestas = [
        _Respuesta(200, {"workflow_runs": runs}),
        *(_Respuesta(200, {"jobs": jobs}) for jobs in jobs_por_run.values()),
    ]
    with patch.object(github_actions, "pinned_https_request", side_effect=respuestas):
        return github_actions.ultimo_run(
            "Dkalds/TenderFlow", "ml-entrenar.yml", token=_TOKEN, job="B"
        )


def _jobs(a: str | None, b: str | None) -> list[dict[str, str | None]]:
    return [{"name": "A", "conclusion": a}, {"name": "B", "conclusion": b}]


@pytest.mark.parametrize(
    ("jobs_por_run", "dia"),
    [
        # El más reciente entrenó otro modelo: vale el anterior, aunque fallara.
        ({1: _jobs("success", "skipped"), 2: _jobs("skipped", "failure")}, 19),
        # En marcha (sin conclusión) y en cola (sin jobs todavía) cuentan.
        ({1: _jobs("skipped", None), 2: _jobs("skipped", "success")}, 20),
        ({1: [], 2: _jobs("skipped", "success")}, 20),
        # Ninguno lo corrió: al menos desde el más viejo.
        ({1: _jobs("success", "skipped"), 2: _jobs("success", "skipped")}, 19),
    ],
)
def test_ultimo_run_por_job_ignora_los_runs_que_lo_saltaron(jobs_por_run: Any, dia: int) -> None:
    assert _ultimo_por_job(jobs_por_run) == datetime(2026, 12, dia, 3, 10, tzinfo=UTC)


def test_dispatch_manda_las_entradas_solo_si_las_hay() -> None:
    aceptado, request = _lanzar([_Respuesta(204)], inputs={"modelo": "tecnologias"})

    assert aceptado is True
    assert json.loads(request.call_args.kwargs["body"]) == {
        "ref": "master",
        "inputs": {"modelo": "tecnologias"},
    }


def test_ultimo_run_sin_token_no_sale_a_la_red() -> None:
    cuando, request = _ultimo([_Respuesta(200, {"workflow_runs": []})], token="")

    assert cuando is None
    request.assert_not_called()


# --- workflow_activo: si alguien lo deshabilitó en la pestaña Actions -------

_URL_WORKFLOW = "https://api.github.com/repos/Dkalds/TenderFlow/actions/workflows/scrape-daily.yml"


def _activo(respuesta: Any, token: str = _TOKEN) -> tuple[bool | None, Any]:
    with patch.object(github_actions, "pinned_https_request", side_effect=respuesta) as request:
        activo = github_actions.workflow_activo(
            "Dkalds/TenderFlow", "scrape-daily.yml", token=token
        )
    return activo, request


@pytest.mark.parametrize(
    ("estado", "esperado"),
    [("active", True), ("disabled_manually", False), ("disabled_inactivity", False)],
)
def test_workflow_activo_lee_el_estado(estado: str, esperado: bool) -> None:
    activo, request = _activo(
        [_Respuesta(200, {"path": ".github/workflows/x.yml", "state": estado})]
    )

    assert activo is esperado
    assert request.call_args.args == ("GET", _URL_WORKFLOW)


@pytest.mark.parametrize(
    "respuesta", [[_Respuesta(404)], OSError("DNS caído"), [_Respuesta(200, {})]]
)
def test_workflow_activo_no_lanza_ante_un_fallo(respuesta: Any) -> None:
    activo, _request = _activo(respuesta)

    assert activo is None


@pytest.mark.parametrize(
    ("respuesta", "esperado"),
    [
        (
            [_Respuesta(200, {"created_at": "2026-12-28T10:00:00.000Z"})],
            datetime(2026, 12, 28, 10, tzinfo=UTC),
        ),
        ([_Respuesta(404)], None),
    ],
)
def test_workflow_creado_lee_la_fecha_de_alta(respuesta: Any, esperado: datetime | None) -> None:
    with patch.object(github_actions, "pinned_https_request", side_effect=respuesta):
        creado = github_actions.workflow_creado("Dkalds/TenderFlow", "x.yml", token=_TOKEN)
    assert creado == esperado


def test_listar_runs_filtra_y_distingue_ninguno_de_no_se_sabe() -> None:
    def listar(respuesta: Any, **filtros: Any) -> tuple[object, Any]:
        with patch.object(github_actions, "pinned_https_request", side_effect=respuesta) as request:
            runs = github_actions.listar_runs(
                "Dkalds/TenderFlow", "smoke.yml", token="t0k3n", cuantos=1, **filtros
            )
        return runs, request

    run = {"id": 7, "conclusion": "success"}
    leido, request = listar(
        [_Respuesta(200, {"total_count": 42, "workflow_runs": [run]})],
        desde=datetime(2026, 12, 1, tzinfo=UTC),
        conclusion="success",
    )
    assert leido == (42, [run])
    assert request.call_args.args[1] == (
        "https://api.github.com/repos/Dkalds/TenderFlow/actions/workflows/smoke.yml/runs"
        "?per_page=1&page=1&created=%3E%3D2026-12-01T00%3A00%3A00Z&status=success"
    )

    assert listar([_Respuesta(200, {"total_count": 0, "workflow_runs": []})])[0] == (0, [])
    assert listar([_Respuesta(404)])[0] is None
    assert listar(OSError("DNS caído"))[0] is None
    assert github_actions.listar_runs("no-es-un-repo", "smoke.yml", token="t0k3n") is None


def test_workflow_activo_sin_token_no_sale_a_la_red() -> None:
    activo, request = _activo([_Respuesta(200, {"state": "active"})], token="")

    assert activo is None
    request.assert_not_called()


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


def _de_b64url(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


@pytest.mark.parametrize("en_una_linea", [False, True])
def test_la_app_pide_un_token_solo_de_este_repo_y_solo_de_actions(
    clave_rsa: rsa.RSAPrivateKey, en_una_linea: bool
) -> None:
    pem = _pem(clave_rsa)
    if en_una_linea:  # como lo guarda quien pega el PEM en una variable de una línea
        pem = pem.replace("\n", "\\n")
    respuestas = [_Respuesta(200, {"id": 42}), _Respuesta(201, {"token": "ghs_x"})]
    with patch.object(github_actions, "pinned_https_request", side_effect=respuestas) as peticion:
        token = github_actions.token_de_instalacion(
            "Dkalds/TenderFlow", app_id="123", clave_pem=pem
        )

    assert token == "ghs_x"
    leer, pedir = peticion.call_args_list
    assert leer.args == ("GET", "https://api.github.com/repos/Dkalds/TenderFlow/installation")
    assert pedir.args == ("POST", "https://api.github.com/app/installations/42/access_tokens")
    assert json.loads(pedir.kwargs["body"]) == {
        "repositories": ["TenderFlow"],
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
        OSError("DNS caído"),
    ],
)
def test_si_la_app_falla_no_hay_token_ni_excepcion(
    clave_rsa: rsa.RSAPrivateKey, respuestas: Any
) -> None:
    with patch.object(github_actions, "pinned_https_request", side_effect=respuestas):
        assert (
            github_actions.token_de_instalacion(
                "Dkalds/TenderFlow", app_id="123", clave_pem=_pem(clave_rsa)
            )
            == ""
        )


def test_una_clave_rota_no_sale_a_la_red_ni_al_log() -> None:
    with (
        patch.object(github_actions, "pinned_https_request") as peticion,
        patch.object(github_actions, "log") as log,
    ):
        token = github_actions.token_de_instalacion(
            "Dkalds/TenderFlow", app_id="123", clave_pem="c0nf1d3nc14l"
        )

    assert token == ""
    peticion.assert_not_called()
    assert "c0nf1d3nc14l" not in str(log.mock_calls)


def test_un_token_con_salto_de_linea_no_llega_a_la_cabecera() -> None:
    """``http.client`` cita la cabecera entera en su error, y ese error se registra."""
    with patch.object(
        github_actions, "pinned_https_request", side_effect=[_Respuesta(200, {"state": "active"})]
    ) as peticion:
        assert github_actions.workflow_activo("Dkalds/TenderFlow", "ci.yml", token="t0k3n\n")
    assert peticion.call_args.kwargs["headers"]["Authorization"] == "Bearer t0k3n"
