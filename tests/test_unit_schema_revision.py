"""Preflight de schema de los workflows de datos (``python -m db.schema_revision``).

Descubre antes de escribir que el código va por delante (o por detrás) de la BD. Se fija
el contrato que lee el YAML —código de salida, evento estructurado y línea de stderr— y
la receta de conexión que no deja hilos de pool detrás. Todo corre sin base de datos.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import SecretStr

from db import schema_revision

ROOT = Path(__file__).resolve().parent.parent

_CABEZA = "v141_tasas_anulacion_organo"
_ANTERIOR = "v140_predicciones_baja_por_lote"
_CONOCIDAS = (_ANTERIOR, _CABEZA)
_DSN = "postgresql://app@db.example:5432/tenderflow"


@pytest.fixture
def eventos(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El logger del CLI, sustituido por un doble que registra cada llamada.

    ``configure_logging`` ataría el handler de stderr al ``capsys`` de un test, y
    ``capture_logs`` deja de ver un logger ya cacheado según el orden de la suite. El
    camino real del logging lo cubren los tests de subproceso.
    """
    registro = MagicMock()
    monkeypatch.setattr(schema_revision, "configure_logging", lambda **_: None)
    monkeypatch.setattr(schema_revision, "get_logger", lambda *_: registro)
    return registro


def _fuentes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    url: str = _DSN,
    cabezas: tuple[str, ...] = (_CABEZA,),
    aplicadas: tuple[str, ...] = (_CABEZA,),
) -> list[str]:
    """Sustituye las tres fuentes del sondeo; devuelve qué se llegó a consultar."""
    consultadas: list[str] = []

    def _repo() -> tuple[tuple[str, ...], tuple[str, ...]]:
        consultadas.append("repo")
        return cabezas, _CONOCIDAS

    def _aplicadas() -> tuple[str, ...]:
        consultadas.append("aplicadas")
        return aplicadas

    monkeypatch.setattr(schema_revision, "database_url", lambda: url)
    monkeypatch.setattr(schema_revision, "revisiones_repo", _repo)
    monkeypatch.setattr(schema_revision, "revisiones_aplicadas", _aplicadas)
    return consultadas


@pytest.mark.parametrize(
    ("fuentes", "codigo", "resultado", "pistas"),
    [
        pytest.param({}, 0, "ok", (f"schema_revision = ok ({_CABEZA})",), id="ok"),
        pytest.param(
            {"aplicadas": (_ANTERIOR,)},
            1,
            "behind",
            (f"behind ({_ANTERIOR} < {_CABEZA})", "migrate.yml", "mode=apply"),
            id="behind",
        ),
        pytest.param(
            {"aplicadas": ("v142_futura",)},
            1,
            "ahead",
            (f"ahead (v142_futura > {_CABEZA})", "checkout", "rollback"),
            id="ahead",
        ),
        pytest.param(
            {"cabezas": ()},
            1,
            "unknown",
            ("schema_revision = unknown.", "No se pudo determinar"),
            id="unknown-sin-cabezas",
        ),
        pytest.param(
            {"url": ""},
            1,
            "unconfigured",
            ("schema_revision = unconfigured.", "DATABASE_URL está vacía"),
            id="unconfigured",
        ),
    ],
)
def test_cada_estado_tiene_su_codigo_de_salida_evento_y_linea(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    eventos: MagicMock,
    fuentes: dict[str, Any],
    codigo: int,
    resultado: str,
    pistas: tuple[str, ...],
) -> None:
    """Solo ``ok`` deja pasar. ``behind`` y ``ahead`` se arreglan al revés (migrar frente a
    revisar el checkout): el mensaje nombra la salida correcta."""
    _fuentes(monkeypatch, **fuentes)

    assert schema_revision.main() == codigo

    salida = capsys.readouterr()
    assert salida.out == "", "el contrato es exit code + stderr; stdout queda libre"
    (linea,) = salida.err.splitlines()
    for pista in pistas:
        assert pista in linea

    (llamada,) = eventos.method_calls
    nivel, argumentos, campos = llamada
    assert campos["resultado"] == resultado
    if codigo == 0:
        assert (nivel, argumentos) == ("info", ("schema_preflight_ok",))
        assert not linea.startswith("::"), "un ok no es una anotación de error"
    else:
        assert (nivel, argumentos) == ("error", ("schema_preflight_failed",))
        assert linea.startswith("::error title=")
        assert campos["accion"] in linea
        assert campos["estado"] in linea


def test_sin_dsn_no_se_lee_el_repo_ni_se_intenta_conectar(
    monkeypatch: pytest.MonkeyPatch, eventos: MagicMock
) -> None:
    """``unconfigured`` sale antes de recorrer ~130 migraciones o abrir un socket."""
    consultadas = _fuentes(monkeypatch, url="")

    assert schema_revision.main() == 1
    assert consultadas == []


def test_un_fallo_del_sondeo_bloquea_con_el_motivo_en_una_linea_y_sin_credenciales(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    eventos: MagicMock,
) -> None:
    """Las dos formas del DSN se redactan, y en una sola línea: una anotación de Actions
    solo muestra la primera."""
    _fuentes(monkeypatch)
    # DSN falsos a propósito: el test comprueba que la contraseña se redacta.
    fallo = RuntimeError(
        "connection failed: postgresql+psycopg://app:secreta@db.example:5432/tf\n"  # pragma: allowlist secret
        "retry: postgresql://app:secreta@db.example:5432/tf"  # pragma: allowlist secret
    )
    monkeypatch.setattr(schema_revision, "revisiones_aplicadas", MagicMock(side_effect=fallo))

    assert schema_revision.main() == 1

    (linea,) = capsys.readouterr().err.splitlines()
    assert linea.startswith("::error title=Schema sin verificar::schema_revision = unknown.")
    assert "Detalle: RuntimeError: connection failed" in linea
    assert "secreta" not in linea

    (llamada,) = eventos.method_calls
    _, _, campos = llamada
    assert campos["resultado"] == "unknown"
    assert "app:***@db.example" in campos["error"]
    assert "secreta" not in campos["error"]


@pytest.mark.parametrize("falla_la_conexion", [False, True])
def test_revisiones_aplicadas_abre_una_conexion_nullpool_y_la_cierra_siempre(
    monkeypatch: pytest.MonkeyPatch, falla_la_conexion: bool
) -> None:
    """Sin pool no hay hilos que esperar al salir, y el motor se libera aunque falle."""
    import sqlalchemy
    from alembic import migration
    from sqlalchemy import pool

    from config import settings
    from db import connection

    motor = MagicMock()
    motor.connect.return_value.__enter__.return_value = "conexion"
    if falla_la_conexion:
        motor.connect.side_effect = ConnectionRefusedError("connection refused")
    crear_motor = MagicMock(return_value=motor)
    contexto = MagicMock()
    contexto.configure.return_value.get_current_heads.return_value = (_CABEZA,)

    monkeypatch.setattr(sqlalchemy, "create_engine", crear_motor)
    monkeypatch.setattr(migration, "MigrationContext", contexto)
    monkeypatch.setattr(
        settings,
        "DATABASE_URL",
        SecretStr(
            "postgresql://app:secreta@db.example:5432/tf?sslmode=verify-full"  # pragma: allowlist secret
        ),
    )
    monkeypatch.setattr(settings, "DATABASE_SSL_ROOT_CERT", " /etc/ssl/supabase-ca.crt ")
    monkeypatch.setattr(settings, "DB_CONNECT_TIMEOUT", 7)
    pools_antes = (connection._pg_pool, connection._pg_read_pool)

    if falla_la_conexion:
        with pytest.raises(ConnectionRefusedError):
            schema_revision.revisiones_aplicadas()
    else:
        assert schema_revision.revisiones_aplicadas() == (_CABEZA,)
        contexto.configure.assert_called_once_with("conexion")

    crear_motor.assert_called_once()
    # Dialecto psycopg v3 explícito: "postgresql://" resolvería a psycopg2,
    # que el proyecto no instala.
    assert (
        crear_motor.call_args.args
        == (
            "postgresql+psycopg://app:secreta@db.example:5432/tf?sslmode=verify-full",  # pragma: allowlist secret
        )
    )
    opciones = crear_motor.call_args.kwargs
    assert opciones["poolclass"] is pool.NullPool
    assert opciones["connect_args"] == {
        "sslrootcert": "/etc/ssl/supabase-ca.crt",
        "connect_timeout": 7,
    }
    motor.dispose.assert_called_once()
    assert (connection._pg_pool, connection._pg_read_pool) == pools_antes


def test_revisiones_aplicadas_sin_dsn_no_crea_motor(monkeypatch: pytest.MonkeyPatch) -> None:
    crear_motor = MagicMock()
    monkeypatch.setattr("sqlalchemy.create_engine", crear_motor)

    with pytest.raises(RuntimeError, match="DATABASE_URL vacía"):
        schema_revision.revisiones_aplicadas()
    crear_motor.assert_not_called()


def _cli(**entorno: str) -> subprocess.CompletedProcess[str]:
    """``python -m db.schema_revision`` en un proceso aparte, con logging JSON como en CI."""
    env = {
        **os.environ,
        "ENV": "dev",
        "LOG_FORMAT": "json",
        "PYTHONIOENCODING": "utf-8",
        **entorno,
    }
    return subprocess.run(
        [sys.executable, "-m", "db.schema_revision"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,  # un proceso que no termina es justo el fallo que se vigila
    )


def _evento(stderr: str, nombre: str) -> dict[str, Any]:
    for linea in stderr.splitlines():
        if not linea.startswith("{"):
            continue
        datos: dict[str, Any] = json.loads(linea)
        if datos.get("event") == nombre:
            return datos
    pytest.fail(f"no hay evento JSON {nombre!r} en stderr:\n{stderr}")


def test_el_cli_real_sin_dsn_sale_con_1_evento_json_y_anotacion() -> None:
    """``DATABASE_URL`` vacía en el entorno gana al ``.env``: nunca toca una BD real."""
    proc = _cli(DATABASE_URL="")

    assert proc.returncode == 1, proc.stderr
    assert proc.stdout == ""
    evento = _evento(proc.stderr, "schema_preflight_failed")
    assert evento["resultado"] == "unconfigured"
    assert evento["level"] == "error"
    assert evento["logger"] == "db.schema_revision"
    ultima = proc.stderr.splitlines()[-1]
    assert ultima.startswith("::error title=Schema sin verificar::schema_revision = unconfigured.")


@pytest.mark.slow
def test_el_cli_real_contra_un_puerto_cerrado_termina_en_unknown_sin_filtrar_la_contrasena() -> (
    None
):
    """Recorre las migraciones del repo y conecta de verdad, a un puerto sin nadie: que el
    proceso termine es la prueba de que no quedan hilos vivos."""
    with socket.socket() as sonda:
        sonda.bind(("127.0.0.1", 0))
        puerto = sonda.getsockname()[1]

    proc = _cli(
        DATABASE_URL=f"postgresql://app:secreta@127.0.0.1:{puerto}/tf",  # pragma: allowlist secret
        DB_CONNECT_TIMEOUT="3",
    )

    assert proc.returncode == 1, proc.stderr
    assert "secreta" not in proc.stderr
    evento = _evento(proc.stderr, "schema_preflight_failed")
    assert evento["resultado"] == "unknown"
    assert evento["error"], "el motivo del fallo no llegó al evento"
    ultima = proc.stderr.splitlines()[-1]
    assert ultima.startswith("::error title=Schema sin verificar::schema_revision = unknown.")
    assert "Detalle: " in ultima
