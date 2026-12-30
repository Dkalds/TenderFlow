"""``docker/Dockerfile.api``, su entrypoint y ``docker-compose.yml``.

Que la API arranque sin las dependencias del pipeline, en ``test_unit_api_imagen_slim.py``.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from api.app import _ESPERA_A_LA_COLA_S
from scheduler.vigia_turnos import _ESPERA_AL_PARAR_S

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = (ROOT / "docker" / "Dockerfile.api").read_text(encoding="utf-8")
ENTRYPOINT = ROOT / "docker" / "docker-entrypoint-api.sh"


def _instrucciones(texto: str) -> list[str]:
    """Las líneas que no son ni comentario ni blanco."""
    return [
        linea.strip()
        for linea in texto.splitlines()
        if linea.strip() and not linea.lstrip().startswith("#")
    ]


def _compose_servicio(nombre: str) -> dict[str, Any]:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    servicio: dict[str, Any] = compose["services"][nombre]
    return servicio


def test_el_entrypoint_es_un_script_ejecutable() -> None:
    assert ENTRYPOINT.read_text(encoding="utf-8").startswith("#!/bin/sh")
    # El modo de git y no el del disco: en Windows el sistema de ficheros no lo guarda.
    modo = subprocess.run(
        ["git", "ls-files", "--stage", "docker/docker-entrypoint-api.sh"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=True,
    ).stdout.split()[0]
    assert modo == "100755", f"docker-entrypoint-api.sh must be executable in git (got {modo})"


def test_uvicorn_es_el_pid_1_y_recibe_las_senales() -> None:
    lanzamientos = [
        linea
        for linea in _instrucciones(ENTRYPOINT.read_text(encoding="utf-8"))
        if "uvicorn api.app:app" in linea or linea.split()[-1] == '"$@"'
    ]
    assert lanzamientos[0] == 'exec "$@"'
    assert lanzamientos[1].startswith("exec python -m uvicorn")
    assert 'CMD ["sh", "-c"' not in DOCKERFILE
    assert 'ENTRYPOINT ["' in DOCKERFILE and "docker-entrypoint-api.sh" in DOCKERFILE


def test_entrypoint_ejecuta_un_comando_completo_y_conserva_las_opciones(tmp_path: Path) -> None:
    """``python -m mcp_server`` (``dockerCommand`` de ``tenderflow-mcp``) no se pasa a uvicorn.

    Con un ``python`` de mentira en el PATH se ve qué ejecuta el entrypoint.
    """
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("sin shell POSIX (Windows) no hay nada que ejecutar")
    falso = tmp_path / "python"
    falso.write_text('#!/bin/sh\necho "$@"\n')
    falso.chmod(0o755)
    entorno = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "FORWARDED_ALLOW_IPS": "10.1.2.3",
    }

    def lanzar(*args: str) -> str:
        return subprocess.run(
            [sh, str(ENTRYPOINT), *args], capture_output=True, text=True, env=entorno, check=True
        ).stdout.strip()

    assert lanzar("python", "-m", "mcp_server") == "-m mcp_server"
    por_defecto = lanzar("--workers", "1")
    assert por_defecto.startswith("-m uvicorn api.app:app")
    assert "--forwarded-allow-ips 10.1.2.3" in por_defecto
    assert por_defecto.endswith("--workers 1")


def test_la_parada_cabe_en_el_plazo_de_render() -> None:
    """Peticiones, vigía y cola van en fila; a los 30 s del SIGTERM llega el SIGKILL."""
    peticiones = re.search(
        r"^ +--timeout-graceful-shutdown (\d+)", ENTRYPOINT.read_text(encoding="utf-8"), re.M
    )
    assert peticiones, "sin límite, una petición abierta impide que corra el resto de la parada"
    assert int(peticiones[1]) + _ESPERA_AL_PARAR_S + _ESPERA_A_LA_COLA_S <= 25


def test_la_imagen_instala_por_defecto_el_lockfile_reducido_de_la_api() -> None:
    """La variante del pipeline (el worker) se elige con el build arg (C3.1)."""
    assert (ROOT / "requirements-api.txt").exists()
    assert "ARG REQUIREMENTS_FILE=requirements-api.txt" in DOCKERFILE
    instrucciones = "\n".join(_instrucciones(DOCKERFILE))
    assert '-r "${REQUIREMENTS_FILE}"' in instrucciones
    assert "-r requirements.txt" not in instrucciones


def test_el_pipeline_hereda_los_requisitos_de_la_api() -> None:
    """Comparten persistencia y observabilidad."""
    assert (ROOT / "requirements-api.in").exists()
    pipeline = (ROOT / "requirements-pipeline.in").read_text(encoding="utf-8")
    assert "-r requirements-api.in" in pipeline


def test_el_scheduler_de_compose_puede_ingerir() -> None:
    """``scheduler.loop`` corre el scraper: necesita sus paquetes y escribir en ``/data``."""
    scheduler = _compose_servicio("scheduler")
    assert scheduler["build"]["args"]["REQUIREMENTS_FILE"] == "requirements-pipeline.txt"
    # Con la misma etiqueta que la API, un build pisaría la imagen del otro.
    assert scheduler["image"] != _compose_servicio("api")["image"]
    assert scheduler["read_only"] is True
    assert "/data" in [str(v).split(":")[1] for v in scheduler["volumes"]]


def test_la_web_de_compose_ve_lo_que_copia_su_dockerfile() -> None:
    """El ``.dockerignore`` del contexto no puede excluir lo que ``Dockerfile.web`` copia.

    El de la raíz excluye ``web/`` (no va en la imagen de la API), así que la web
    se construye con ``web/`` como contexto y su propio ``.dockerignore``.
    """
    build = _compose_servicio("web")["build"]
    contexto = (ROOT / build["context"]).resolve()
    dockerfile = (contexto / build["dockerfile"]).read_text(encoding="utf-8")
    ignore = contexto / ".dockerignore"
    excluidos = {linea.rstrip("/") for linea in _instrucciones(ignore.read_text(encoding="utf-8"))}
    for instruccion in _instrucciones(dockerfile):
        partes = instruccion.split()
        if partes[0] != "COPY" or any(p.startswith("--from") for p in partes):
            continue
        for origen in partes[1:-1]:
            assert (contexto / origen).exists(), f"{origen} no está en el contexto {contexto}"
            primero = Path(origen).parts[0] if origen != "." else "."
            assert primero not in excluidos, f"{origen} lo excluye {ignore}"


def test_la_descarga_del_modelo_no_depende_de_pyproject_ni_de_los_lockfiles() -> None:
    """Tocar ``pyproject.toml`` o un lockfile no debe volver a bajar ~470 MB de modelo."""
    builder = _instrucciones(DOCKERFILE.split("AS runtime")[0])
    descarga = next(i for i, linea in enumerate(builder) if "descargar_modelo_embeddings" in linea)
    copias = [i for i, linea in enumerate(builder) if linea.startswith("COPY requirements-")]
    assert copias and all(descarga < i for i in copias)
    assert not any("pyproject.toml" in linea for linea in builder if linea.startswith("COPY"))


def test_dockerfile_copia_el_lockfile_mcp_y_el_healthcheck_es_configurable() -> None:
    copias = [linea for linea in DOCKERFILE.splitlines() if linea.startswith("COPY requirements-")]
    assert any("requirements-mcp.txt" in linea for linea in copias)
    assert "${HEALTHCHECK_PATH:-/api/v1/health}" in DOCKERFILE
