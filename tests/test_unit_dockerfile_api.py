"""Unit tests for Dockerfile.api signal propagation fix (issue #61).

Validates that:
- docker-entrypoint-api.sh exists and is executable
- docker-entrypoint-api.sh uses exec to replace shell as PID 1
- Dockerfile.api uses ENTRYPOINT exec form (not shell form CMD)
"""

from __future__ import annotations

import stat
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_entrypoint_script_is_executable() -> None:
    entrypoint = ROOT / "docker" / "docker-entrypoint-api.sh"
    import platform
    import subprocess

    if platform.system() == "Windows":
        # On Windows, check git's executable bit tracking instead of filesystem permissions
        result = subprocess.run(
            ["git", "ls-files", "--stage", "docker/docker-entrypoint-api.sh"],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )
        assert result.returncode == 0 and result.stdout.strip(), (
            "docker-entrypoint-api.sh must be tracked by git"
        )
        # Git executable bit: mode 100755 vs 100644
        git_mode = result.stdout.split()[0]
        assert git_mode == "100755", (
            f"docker-entrypoint-api.sh must be executable in git (got {git_mode})"
        )
    else:
        mode = entrypoint.stat().st_mode
        assert mode & stat.S_IXUSR, "docker-entrypoint-api.sh must be executable"


def test_entrypoint_uses_exec() -> None:
    """exec ensures uvicorn replaces sh as PID 1 for signal propagation."""
    entrypoint = ROOT / "docker" / "docker-entrypoint-api.sh"
    content = entrypoint.read_text()
    assert "exec " in content, "entrypoint must use 'exec' to replace shell as PID 1"
    assert "uvicorn" in content, "entrypoint must invoke uvicorn"


def test_entrypoint_has_shebang() -> None:
    entrypoint = ROOT / "docker" / "docker-entrypoint-api.sh"
    content = entrypoint.read_text()
    assert content.startswith("#!/bin/sh"), "entrypoint must have #!/bin/sh shebang"


def test_dockerfile_api_uses_entrypoint_exec_form() -> None:
    """Dockerfile.api must use ENTRYPOINT exec form, not shell form CMD."""
    dockerfile = ROOT / "docker" / "Dockerfile.api"
    content = dockerfile.read_text()
    # Must NOT have the old sh -c pattern
    assert 'CMD ["sh", "-c"' not in content, (
        "Dockerfile.api must not use sh -c wrapper (prevents signal propagation)"
    )
    # Must have ENTRYPOINT in exec form
    assert 'ENTRYPOINT ["' in content and "docker-entrypoint-api.sh" in content, (
        "Dockerfile.api must use ENTRYPOINT exec form with docker-entrypoint-api.sh"
    )


def test_entrypoint_expands_forwarded_allow_ips() -> None:
    """Entrypoint must reference FORWARDED_ALLOW_IPS for env var expansion."""
    entrypoint = ROOT / "docker" / "docker-entrypoint-api.sh"
    content = entrypoint.read_text()
    assert "FORWARDED_ALLOW_IPS" in content, "entrypoint must reference FORWARDED_ALLOW_IPS env var"


def test_la_parada_cabe_en_el_plazo_de_render() -> None:
    """Peticiones, vigía y cola van en fila; a los 30 s del SIGTERM llega el SIGKILL."""
    import re

    from api.app import _ESPERA_A_LA_COLA_S
    from scheduler.vigia_turnos import _ESPERA_AL_PARAR_S

    content = (ROOT / "docker" / "docker-entrypoint-api.sh").read_text()
    peticiones = re.search(r"^ +--timeout-graceful-shutdown (\d+)", content, re.MULTILINE)
    assert peticiones, "sin límite, una petición abierta impide que corra el resto de la parada"
    assert int(peticiones[1]) + _ESPERA_AL_PARAR_S + _ESPERA_A_LA_COLA_S <= 25


# ── C3.1: la imagen de la API no carga el plano de ingesta/ML ────────────────
# Que `api.app` arranque sin esos paquetes lo prueba test_unit_api_imagen_slim.py.


def test_el_dockerfile_usa_el_lockfile_de_la_api_cuando_existe() -> None:
    """El corte C3.1 no puede quedarse a medias en silencio.

    Mientras `requirements-api.txt` no exista (lo genera `make lock`, que
    necesita `uv`), la imagen sigue instalando `requirements.txt` y eso está
    declarado en el propio Dockerfile. En cuanto el lockfile aparezca, seguir
    instalando el conjunto entero sería un corte hecho y no aplicado.
    """
    lockfile_api = ROOT / "requirements-api.txt"
    dockerfile = (ROOT / "docker" / "Dockerfile.api").read_text(encoding="utf-8")
    if not lockfile_api.exists():
        assert "requirements-api.txt" in dockerfile, (
            "el Dockerfile debe explicar por qué todavía no usa requirements-api.txt"
        )
        return
    # Desde 2026-09-18 el lockfile se elige con un build arg (la variante del
    # pipeline la usa el worker), pero el valor por defecto —el que construye
    # la API— tiene que ser el reducido.
    assert "ARG REQUIREMENTS_FILE=requirements-api.txt" in dockerfile, (
        "requirements-api.txt existe: docker/Dockerfile.api tiene que instalarlo "
        "por defecto en vez de requirements.txt (C3.1)"
    )
    instrucciones = "\n".join(
        linea for linea in dockerfile.splitlines() if not linea.lstrip().startswith("#")
    )
    assert '-r "${REQUIREMENTS_FILE}"' in instrucciones
    assert "-r requirements.txt" not in instrucciones


def test_el_corte_de_requirements_esta_declarado() -> None:
    """Los dos `.in` del corte existen y el pipeline hereda de la API."""
    api_in = ROOT / "requirements-api.in"
    pipeline_in = ROOT / "requirements-pipeline.in"
    assert api_in.exists(), "falta requirements-api.in (C3.1)"
    assert pipeline_in.exists(), "falta requirements-pipeline.in (C3.1)"
    assert "-r requirements-api.in" in pipeline_in.read_text(encoding="utf-8"), (
        "el pipeline comparte persistencia y observabilidad con la API: "
        "requirements-pipeline.in debe heredar de requirements-api.in"
    )


def test_entrypoint_ejecuta_un_comando_completo_y_conserva_las_opciones(tmp_path: Path) -> None:
    """``python -m mcp_server`` (``dockerCommand`` de ``tenderflow-mcp``) no se pasa a uvicorn.

    Con un ``python`` de mentira en el PATH se ve qué ejecuta el entrypoint: un
    comando se ejecuta tal cual, y las opciones (el ``CMD`` por defecto,
    ``--workers 1``) siguen yendo a uvicorn.
    """
    import os
    import shutil
    import subprocess

    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("sin shell POSIX (Windows) no hay nada que ejecutar")
    falso = tmp_path / "python"
    falso.write_text('#!/bin/sh\necho "$@"\n')
    falso.chmod(0o755)
    entorno = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    entrypoint = str(ROOT / "docker" / "docker-entrypoint-api.sh")

    def lanzar(*args: str) -> str:
        return subprocess.run(
            [sh, entrypoint, *args], capture_output=True, text=True, env=entorno, check=True
        ).stdout.strip()

    assert lanzar("python", "-m", "mcp_server") == "-m mcp_server"
    por_defecto = lanzar("--workers", "1")
    assert por_defecto.startswith("-m uvicorn api.app:app")
    assert por_defecto.endswith("--workers 1")


def _compose_servicio(nombre: str) -> dict[str, object]:
    import yaml

    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    servicio: dict[str, object] = compose["services"][nombre]
    return servicio


def _instrucciones(dockerfile: str) -> list[str]:
    return [
        linea.strip()
        for linea in dockerfile.splitlines()
        if linea.strip() and not linea.lstrip().startswith("#")
    ]


def test_el_scheduler_de_compose_construye_con_las_dependencias_de_ingesta() -> None:
    """``scheduler.loop`` corre el scraper (lxml, sklearn): la imagen de la API no los trae."""
    scheduler = _compose_servicio("scheduler")
    build = scheduler["build"]
    assert isinstance(build, dict)
    assert build.get("args", {}).get("REQUIREMENTS_FILE") == "requirements-pipeline.txt"
    # Con la misma etiqueta que la API, un build pisaría la imagen del otro.
    assert scheduler["image"] != _compose_servicio("api")["image"]


def test_el_scheduler_de_compose_puede_escribir_en_data_dir() -> None:
    """Con ``read_only`` el scraper no puede bajar ficheros ni escribir informes en ``/data``."""
    scheduler = _compose_servicio("scheduler")
    assert scheduler.get("read_only") is True
    volumenes = scheduler.get("volumes", [])
    assert isinstance(volumenes, list)
    assert any(str(v).split(":")[1] == "/data" for v in volumenes), volumenes


def test_la_web_de_compose_ve_lo_que_copia_su_dockerfile() -> None:
    """El ``.dockerignore`` del contexto no puede excluir lo que ``Dockerfile.web`` copia.

    El de la raíz excluye ``web/`` (no va en la imagen de la API), así que la web
    se construye con ``web/`` como contexto y su propio ``.dockerignore``.
    """
    build = _compose_servicio("web")["build"]
    assert isinstance(build, dict)
    contexto = (ROOT / str(build["context"])).resolve()
    dockerfile = (contexto / str(build["dockerfile"])).read_text(encoding="utf-8")
    ignore = contexto / ".dockerignore"
    excluidos = (
        {
            linea.strip().rstrip("/")
            for linea in ignore.read_text(encoding="utf-8").splitlines()
            if linea.strip() and not linea.startswith("#")
        }
        if ignore.exists()
        else set()
    )
    for instruccion in _instrucciones(dockerfile):
        partes = instruccion.split()
        if partes[0] != "COPY" or any(p.startswith("--from") for p in partes):
            continue
        for origen in partes[1:-1]:
            assert (contexto / origen).exists(), f"{origen} no está en el contexto {contexto}"
            primero = Path(origen).parts[0] if origen != "." else "."
            assert primero not in excluidos, f"{origen} lo excluye {ignore}"


def test_la_descarga_del_modelo_no_depende_de_pyproject_ni_de_los_lockfiles() -> None:
    """Tocar ``pyproject.toml`` o un lockfile no debe volver a bajar ~470 MB de modelo.

    En la etapa builder la descarga va antes de copiar los lockfiles, y la
    instalación de dependencias no copia ``pyproject.toml`` (no lo lee).
    """
    dockerfile = (ROOT / "docker" / "Dockerfile.api").read_text(encoding="utf-8")
    builder = _instrucciones(dockerfile.split("AS runtime")[0])
    descarga = next(i for i, linea in enumerate(builder) if "descargar_modelo_embeddings" in linea)
    copias = [i for i, linea in enumerate(builder) if linea.startswith("COPY requirements-")]
    assert copias and all(descarga < i for i in copias)
    assert not any("pyproject.toml" in linea for linea in builder if linea.startswith("COPY"))


def test_dockerfile_copia_el_lockfile_mcp_y_el_healthcheck_es_configurable() -> None:
    content = (ROOT / "docker" / "Dockerfile.api").read_text()
    copias = [linea for linea in content.splitlines() if linea.startswith("COPY requirements-")]
    assert any("requirements-mcp.txt" in linea for linea in copias)
    assert "${HEALTHCHECK_PATH:-/api/v1/health}" in content
