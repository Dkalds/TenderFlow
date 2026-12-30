"""El gate de ``deploy.yml`` verifica la instancia que acaba de desplegar.

Render despliega sin corte, así que el primer 200 de ``/health/ready`` puede ser
de la instancia anterior. Por eso ``/health/ready`` publica el commit que sirve,
``scripts/esperar_deploy.py`` no acepta un 200 de otra versión y ``deploy.yml``
lee el schema del payload ya verificado, después de un preflight
(``db.schema_revision``) previo al deploy hook.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from api.routes import health
from config.settings_entorno import VARIABLES_DE_COMMIT
from scripts import esperar_deploy

# SHAs de commits reales del repo (#471 y #465), no credenciales.
_SHA = "e8889a0c6eed6f6cbf721aa964a0aa3ef7fb18e5"  # pragma: allowlist secret
_SHA_ANTERIOR = "9ed4d69acdf7af388f948e35737980ec46ba3855"  # pragma: allowlist secret
_BASE = "https://api.example.com"
_DEPLOY_YML = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "deploy.yml"


@pytest.mark.parametrize(
    ("entorno", "commit"),
    [
        ({"RENDER_GIT_COMMIT": f" {_SHA}\n"}, _SHA),
        # RENDER_GIT_COMMIT lo pone Render en cada deploy; GIT_SHA puede quedar viejo.
        ({"GIT_SHA": _SHA_ANTERIOR, "RENDER_GIT_COMMIT": _SHA}, _SHA),
        ({}, "unknown"),
    ],
    ids=["render", "render-manda-sobre-git-sha", "sin-variables"],
)
def test_readiness_publica_el_commit(
    monkeypatch: pytest.MonkeyPatch, entorno: dict[str, str], commit: str
) -> None:
    for nombre in VARIABLES_DE_COMMIT:
        monkeypatch.delenv(nombre, raising=False)
    for nombre, valor in entorno.items():
        monkeypatch.setenv(nombre, valor)
    for check in ("db", "redis", "disk", "schema"):
        monkeypatch.setattr(health, f"_check_{check}", lambda: "ok")

    respuesta = asyncio.run(health.readiness())

    assert respuesta.status_code == 200
    assert json.loads(respuesta.body)["commit"] == commit


@pytest.mark.parametrize(
    ("servido", "esperado", "igual"),
    [
        (_SHA, _SHA, True),
        (_SHA.upper(), _SHA, True),
        (_SHA, _SHA[:12], True),
        (_SHA[:7], _SHA, True),
        (_SHA[:6], _SHA, False),
        (_SHA_ANTERIOR, _SHA, False),
        ("unknown", _SHA, False),
        ("", _SHA, False),
    ],
)
def test_mismo_commit(servido: str, esperado: str, igual: bool) -> None:
    assert esperar_deploy.mismo_commit(servido, esperado) is igual


@pytest.mark.parametrize(
    ("estado", "payload", "fragmento"),
    [
        (503, {"commit": _SHA}, "HTTP 503"),
        (200, {"status": "ok"}, "anterior a este gate"),
        (200, None, "anterior a este gate"),
        (200, {"commit": "unknown"}, "RENDER_GIT_COMMIT"),
        (200, {"commit": _SHA_ANTERIOR}, f"sirve {_SHA_ANTERIOR[:12]}"),
    ],
)
def test_evaluar_explica_por_que_no_es_la_version_nueva(
    estado: int, payload: Any, fragmento: str
) -> None:
    motivo = esperar_deploy.evaluar(estado, payload, _SHA)
    assert motivo is not None
    assert fragmento in motivo


_NUEVA = (200, {"commit": _SHA, "schema_revision": "ok (v149)"})
_VIEJA = (200, {"commit": _SHA_ANTERIOR})


@pytest.mark.parametrize(
    ("respuestas", "payload", "motivo", "pausas"),
    [
        # La vieja da 200 (la primera, de antes de este gate, sin el campo) y la nueva llega después.
        pytest.param([(200, {"status": "ok"}), _VIEJA, _NUEVA], _NUEVA[1], None, 2, id="llega"),
        pytest.param([TimeoutError("timed out"), _NUEVA], _NUEVA[1], None, 1, id="fallo-de-red"),
        # No se duerme después del último intento.
        pytest.param(
            [_VIEJA] * 3, None, f"sirve {_SHA_ANTERIOR[:12]}, no {_SHA[:12]}", 2, id="vence"
        ),
        # Sin RENDER_GIT_COMMIT no hay nada que esperar: reintentar no lo arregla.
        pytest.param(
            [(200, {"commit": "unknown"})], None, esperar_deploy.MOTIVO_SIN_COMMIT, 0, id="unknown"
        ),
    ],
)
def test_esperar(respuestas: list[Any], payload: Any, motivo: str | None, pausas: int) -> None:
    pendientes = iter(respuestas)

    def _leer(_base: str) -> tuple[int, Any]:
        respuesta = next(pendientes)
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    dormidas: list[float] = []

    assert esperar_deploy.esperar(
        _BASE, _SHA, intentos=3, pausa=15, leer_fn=_leer, dormir=dormidas.append
    ) == (payload, motivo)
    assert dormidas == [15] * pausas


@pytest.mark.parametrize(
    ("respuesta", "error"),
    [
        (_NUEVA, None),
        ((200, {"commit": "unknown"}), "El servicio no dice qué commit sirve"),
        (_VIEJA, "La versión nueva no llegó a responder"),
    ],
    ids=["nueva", "unknown", "vieja"],
)
def test_main_deja_el_payload_verificado_o_explica_por_que_no(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    respuesta: tuple[int, Any],
    error: str | None,
) -> None:
    monkeypatch.setenv("SMOKE_BASE_URL", _BASE)
    monkeypatch.setattr(esperar_deploy, "leer", lambda _base, _ruta: respuesta)
    salida = tmp_path / "ready.json"

    codigo = esperar_deploy.main(
        ["--commit", _SHA, "--salida", str(salida), "--intentos", "2", "--pausa", "0"]
    )

    if error is None:
        assert codigo == 0
        assert json.loads(salida.read_text(encoding="utf-8")) == respuesta[1]
    else:
        assert codigo == 1
        assert not salida.exists()
        assert f"::error title={error}::" in capsys.readouterr().out


def test_main_sondea_la_ruta_que_le_piden(monkeypatch: pytest.MonkeyPatch) -> None:
    """El MCP publica su commit en ``/healthz``."""
    pedidas: list[str] = []

    def _urlopen(req: Any, timeout: float) -> Any:
        pedidas.append(req.full_url)
        return contextlib.nullcontext(
            SimpleNamespace(status=200, read=lambda: json.dumps({"commit": _SHA}).encode())
        )

    monkeypatch.setenv("SMOKE_BASE_URL", "https://mcp.example.com")
    monkeypatch.setattr("urllib.request.urlopen", _urlopen)

    assert esperar_deploy.main(["--commit", _SHA, "--ruta", "/healthz"]) == 0
    assert pedidas == ["https://mcp.example.com/healthz"]


@pytest.mark.parametrize(
    ("base", "commit"),
    [
        ("", _SHA),
        ("http://api.example.com", _SHA),  # http contra un host remoto
        (_BASE, "e888"),  # SHA demasiado corto
    ],
)
def test_main_rechaza_la_configuracion_invalida_sin_sondear(
    monkeypatch: pytest.MonkeyPatch, base: str, commit: str
) -> None:
    monkeypatch.setenv("SMOKE_BASE_URL", base)
    monkeypatch.setattr(
        esperar_deploy, "leer", lambda _base, _ruta: pytest.fail("no tenía que llegar a sondear")
    )

    assert esperar_deploy.main(["--commit", commit, "--pausa", "0"]) == 2


def test_deploy_yml_espera_al_commit_pedido_y_el_schema_lee_lo_verificado() -> None:
    texto = _DEPLOY_YML.read_text(encoding="utf-8")

    # Un solo sitio lo decide: ningún paso espera a otro commit que el desplegado.
    assert re.findall(r"^ *COMMIT_SHA: .*$", texto, re.M) == [
        "  COMMIT_SHA: ${{ inputs.commit || github.sha }}"
    ]
    assert (
        'python scripts/esperar_deploy.py --commit "$COMMIT_SHA" '
        '--salida "$RUNNER_TEMP/health-ready.json"'
    ) in texto
    # El gate de schema no vuelve a preguntar: podría contestarle otra instancia.
    assert 'cat "$RUNNER_TEMP/health-ready.json"' in texto
    assert 'curl -sS --max-time 30 "$SMOKE_BASE_URL/api/v1/health/ready"' not in texto


def test_deploy_yml_comprueba_el_schema_antes_de_disparar_el_deploy() -> None:
    pasos = yaml.safe_load(_DEPLOY_YML.read_text(encoding="utf-8"))["jobs"]["deploy"]["steps"]
    nombres = [p.get("name") for p in pasos]
    posicion = nombres.index("Preflight de schema (antes de desplegar)")
    preflight = pasos[posicion]

    assert nombres.index("Preparar Python") < posicion < nombres.index("Disparar deploy en Render")
    assert preflight["run"] == "python -m db.schema_revision"
    assert preflight["env"]["DATABASE_URL"] == "${{ secrets.DATABASE_URL }}"
    # Un rollback consciente (código más viejo que la BD) pasa con vuelta_atras, que
    # verifica todo lo demás, o con skip_smoke. Retirada = no se despliega nada.
    assert preflight["if"] == (
        "${{ !inputs.skip_smoke && !inputs.vuelta_atras"
        " && steps.vigente.outputs.retirada != 'true' }}"
    )
