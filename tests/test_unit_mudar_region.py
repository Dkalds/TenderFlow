"""La mudanza de región en GitHub: el log es público y la credencial, la del dueño.

El script corre de verdad contra programas de Postgres falsos: lo que se prueba es qué
pide, qué enseña y cuándo se para. La copia entera se comprueba sola al compararse.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.workflows_comun import leer, pasos

_RAIZ = Path(__file__).parents[1]
# pragma: allowlist nextline secret -- inventada
_ORIGEN = "postgresql://postgres.viejo:cl%40ve-vieja@origen.test:5432/postgres"
# pragma: allowlist nextline secret -- inventada
_DESTINO = "postgresql://postgres.nuevo:clave-nueva@destino.test:5432/postgres"

# `psql` contesta según la consulta y apunta con qué contraseña lo llamaron.
_PSQL = """#!/usr/bin/env bash
echo "$PGPASSWORD" >> "$CLAVES"
case "$*" in
  --version) echo "psql (PostgreSQL) 17.5" ;;
  *alembic_version*) echo "$REVISION" ;;
  *"FROM pg_roles"*) echo 3 ;;
  *pg_database_size*) echo 1 ;;
  *pg_class*) echo 0 ;;
esac
"""
_PG_DUMP = """#!/usr/bin/env bash
if [[ "$*" == --version ]]; then echo "pg_dump (PostgreSQL) 17.5"; exit; fi
echo 'pg_dump: error: query failed: ERROR:  duplicate key (email)=(ana@cliente.es)' >&2
echo 'CONTEXT:  COPY users, line 1: "7 ana@cliente.es"' >&2
exit 1
"""


def _cabeza() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(_RAIZ / "db" / "alembic"))
    cabeza = ScriptDirectory.from_config(config).get_current_head()
    assert cabeza
    return cabeza


def _mudar(tmp_path: Path, **entorno: str) -> tuple[subprocess.CompletedProcess[str], str]:
    for nombre, cuerpo in {
        "psql": _PSQL,
        "pg_dump": _PG_DUMP,
        "pg_restore": "#!/bin/sh\necho 'pg_restore (PostgreSQL) 17.5'\n",
    }.items():
        programa = tmp_path / nombre
        programa.write_text(cuerpo, encoding="utf-8")
        programa.chmod(0o755)
    claves = tmp_path / "claves"
    r = subprocess.run(
        ["bash", str(_RAIZ / "scripts" / "mudar_region.sh")],
        env={
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "CLAVES": str(claves),
            "REVISION": _cabeza(),
            "MUDANZA_MODO": "ensayo",
            "MUDANZA_ORIGEN": _ORIGEN,
            "MUDANZA_DESTINO": _DESTINO,
            **entorno,
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return r, claves.read_text(encoding="utf-8") if claves.exists() else ""


def test_un_fallo_de_la_copia_no_deja_filas_ni_credenciales_en_el_log(tmp_path: Path) -> None:
    r, claves = _mudar(tmp_path)
    log = r.stdout + r.stderr
    assert r.returncode != 0
    assert "pg_dump: error: query failed" in log
    for privado in ("ana@cliente.es", "cl%40ve-vieja", "cl@ve-vieja", "clave-nueva", "postgres."):
        assert privado not in log
    # La contraseña de una URL va codificada; a Postgres le llega la de verdad.
    assert {"cl@ve-vieja", "clave-nueva"} <= set(claves.split())
    assert not list(tmp_path.glob("mudanza-outvey*")), "la copia se queda en el disco"


@pytest.mark.parametrize(
    ("entorno", "motivo"),
    [
        ({"MUDANZA_DESTINO": ""}, "NUEVO (destino): falta la conexión"),
        ({"MUDANZA_DESTINO": _DESTINO.replace("5432", "6543")}, "puerto 6543"),
        ({"MUDANZA_DESTINO": _DESTINO.replace("destino.test", "db.x.supabase.co")}, "IPv6"),
        ({"MUDANZA_DESTINO": _ORIGEN}, "las dos conexiones son la misma"),
        ({"MUDANZA_MODO": "real"}, "se pidió «real» y toca «ensayo»"),
        ({"REVISION": "v000_otra"}, "no conoce la migración"),
    ],
)
def test_se_para_antes_de_copiar(tmp_path: Path, entorno: dict[str, str], motivo: str) -> None:
    r, _ = _mudar(tmp_path, **entorno)
    assert r.returncode != 0
    assert motivo in r.stderr
    assert "Copiando el origen" not in r.stdout


def test_github_tapa_los_trozos_del_secreto_antes_de_conectar(tmp_path: Path) -> None:
    """Si ``psql`` no conecta, cita el host y el usuario, que GitHub no reconoce solos."""
    r, _ = _mudar(tmp_path, GITHUB_ACTIONS="true")
    tapados = r.stdout.split("Comprobando las dos bases")[0]
    for trozo in ("cl@ve-vieja", "postgres.viejo", "viejo", "origen.test", "destino.test"):
        assert f"::add-mask::{trozo}\n" in tapados


def test_solo_se_lanza_a_mano_y_desde_master() -> None:
    doc = leer("mudar-region.yml")
    assert set(doc[True]) == {"workflow_dispatch"}
    assert doc["permissions"] == {"contents": "read"}
    assert doc["jobs"]["mudar"]["if"] == "github.ref == 'refs/heads/master'"
    (paso,) = [p for p in pasos(doc) if "secrets." in str(p)]
    assert paso["run"] == "bash scripts/mudar_region.sh"
