"""SessionStart: provisiona el Postgres de tests en sesiones remotas.

Las sesiones remotas (Claude Code web / CI de agentes) arrancan sin Postgres
y sin ``TEST_DATABASE_URL``, así que ``tests/conftest.py`` aborta la suite
entera con ``pytest.UsageError`` y el agente que escribe el código no puede
ejecutar la red de seguridad que ese código necesita.

Este hook cierra ese hueco: arranca el cluster local si existe, crea rol y
base de tests, habilita ``pg_trgm``/``vector`` (las dos que exigen las
migraciones v50 y v56) y escribe ``TEST_DATABASE_URL`` en ``.env``, de donde
``tests/conftest.py`` la lee como fallback.

Es **best-effort y no bloqueante**: si no hay cluster, ni permisos, ni red
para instalar pgvector, el hook informa y se aparta. Nunca rompe el arranque
de la sesión — una sesión sin BD sigue siendo una sesión de trabajo válida,
solo que con los tests declarados como no ejecutados (AGENTS.md §4).

La mayor es la de producción y CI (``PG_MAJOR``). Las imágenes de sesión remota
traen la 16, así que instala la otra desde PGDG con su pgvector (sin la
extensión ``vector`` la migración v56 revienta) y le da el puerto 5432: ahí
apuntan ``TEST_DATABASE_URL`` y el ``pg_dump`` que lanza la suite, que se niega
a volcar un servidor más nuevo que él. Un cluster que ya está en marcha no se
toca: puede haber una suite usándolo.
"""

import json
import os
import pathlib
import shutil
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]

# La de producción (Supabase), CI y docker-compose.yml.
PG_MAJOR = "17"
PGDG = "/usr/share/postgresql-common/pgdg/apt.postgresql.org.sh"

# Debe coincidir con el ejemplo del error de tests/conftest.py.
DB_USER = "tenderflow"
# Credencial de un cluster local efímero que solo escucha en loopback y se
# recrea en cada sesión: no es un secreto, es el mismo par que ya aparece en
# docker-compose.yml y en el mensaje de ayuda de tests/conftest.py.
DB_PASSWORD = "tenderflow"  # noqa: S105  # pragma: allowlist secret
DB_NAME = "tenderflow"
TEST_URL = f"postgresql://{DB_USER}:{DB_PASSWORD}@localhost:5432/{DB_NAME}"

# Las que exigen db/alembic/versions/v50_pg_search_infra.py y v56_pg_documentos_pgvector.py.
REQUIRED_EXTENSIONS = ("pg_trgm", "vector")


def run(cmd: list[str], timeout: float = 300, **kwargs: object) -> subprocess.CompletedProcess[str]:
    """Ejecuta *cmd* capturando salida, sin lanzar en caso de error."""
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, check=False, **kwargs
    )


# Claude Code cancela un hook `command` sin `timeout` a los 600 s y descarta su
# salida. Las tres llamadas a la red (lo normal son dos, unos 12 s) caben con este
# plazo, y el hook llega a escribir `TEST_DATABASE_URL` aunque un mirror no
# conteste.
PLAZO_APT_S = 140


def psql_as_superuser(sql: str) -> subprocess.CompletedProcess[str]:
    """Ejecuta *sql* como el rol dueño del cluster.

    Todo el SQL que llega aquí son literales de este módulo con constantes del
    propio módulo: no hay entrada externa que pudiera inyectar.
    """
    return run(["su", "postgres", "-c", f"psql -tAc {sql!r}"])


def cluster_is_up() -> bool:
    return shutil.which("pg_isready") is not None and run(["pg_isready", "-q"]).returncode == 0


def installed_majors() -> list[str]:
    """Las mayores con cluster ``main``, de ``pg_lsclusters``."""
    filas = [ln.split() for ln in run(["pg_lsclusters", "-h"]).stdout.splitlines()]
    return [f[0] for f in filas if len(f) > 1 and f[1] == "main"]


def install_server(notes: list[str]) -> None:
    """Instala ``PG_MAJOR`` y su pgvector desde PGDG, que Ubuntu no publica."""
    paquetes = [f"postgresql-{PG_MAJOR}", f"postgresql-{PG_MAJOR}-pgvector"]
    try:
        # El script viaja en `postgresql-common`, da de alta el repositorio y
        # hace el `apt-get update`.
        listo = (
            run([PGDG, "-y"], PLAZO_APT_S).returncode == 0
            and run(["apt-get", "install", "-y", *paquetes], PLAZO_APT_S).returncode == 0
        )
    except (OSError, subprocess.SubprocessError):
        listo = False
    if not listo:
        notes.append(f"no se pudo instalar {' ni '.join(paquetes)} (¿sin red?)")


def start_cluster(notes: list[str]) -> bool:
    """Arranca el cluster local. True si quedó operativo."""
    if cluster_is_up():
        return True
    if shutil.which("pg_ctlcluster") is None:
        notes.append("no hay pg_ctlcluster: sin Postgres local que arrancar")
        return False
    if PG_MAJOR not in installed_majors():
        install_server(notes)
    majors = installed_majors()
    major = PG_MAJOR if PG_MAJOR in majors else max(majors, default=PG_MAJOR)
    # El instalador da a cada cluster nuevo el primer puerto libre: 5433.
    for otra in majors:
        run(["pg_conftool", otra, "main", "set", "port", "5432" if otra == major else "5433"])
    result = run(["pg_ctlcluster", major, "main", "start"])
    if not cluster_is_up():
        notes.append(f"el cluster {major}/main no arrancó: {result.stderr.strip()[:200]}")
        return False
    return True


def ensure_role_and_db(notes: list[str]) -> bool:
    """Crea rol y base de tests si no existen (idempotente)."""
    role = psql_as_superuser(f"SELECT 1 FROM pg_roles WHERE rolname = '{DB_USER}'")  # noqa: S608
    if role.returncode != 0:
        notes.append(f"no se pudo consultar pg_roles: {role.stderr.strip()[:200]}")
        return False
    if "1" not in role.stdout:
        psql_as_superuser(f"CREATE ROLE {DB_USER} LOGIN PASSWORD '{DB_PASSWORD}' SUPERUSER")
    exists = psql_as_superuser(f"SELECT 1 FROM pg_database WHERE datname = '{DB_NAME}'")  # noqa: S608
    if "1" not in exists.stdout:
        psql_as_superuser(f"CREATE DATABASE {DB_NAME} OWNER {DB_USER}")
    return True


def ensure_extensions(major: str, notes: list[str]) -> None:
    """Habilita pg_trgm y vector; instala el pgvector de ``major`` si falta.

    Falta cuando el servidor no lo instaló este hook: venía en la imagen o ya
    estaba en marcha. ``_materialize_schema_ddl`` filtra los ``CREATE EXTENSION``
    del dump a propósito, así que las extensiones tienen que existir en la base.
    """
    if not pathlib.Path(f"/usr/share/postgresql/{major}/extension/vector.control").exists():
        paquete = f"postgresql-{major}-pgvector"
        try:
            instalado = run(["apt-get", "install", "-y", paquete], PLAZO_APT_S).returncode == 0
        except (OSError, subprocess.SubprocessError):
            instalado = False
        if not instalado:
            notes.append(f"no se pudo instalar {paquete} (¿sin red?)")
    env = {**os.environ, "PGPASSWORD": DB_PASSWORD}
    for ext in REQUIRED_EXTENSIONS:
        created = run(
            [
                "psql",
                "-h",
                "127.0.0.1",
                "-U",
                DB_USER,
                "-d",
                DB_NAME,
                "-c",
                f"CREATE EXTENSION IF NOT EXISTS {ext}",
            ],
            env=env,
        )
        if created.returncode != 0:
            notes.append(
                f"no se pudo crear la extensión {ext}, y sin ella fallan las migraciones "
                f"y con ellas la suite: {created.stderr.strip()[:160]}"
            )


def persist_test_url() -> None:
    """Escribe TEST_DATABASE_URL en .env (gitignored) si no está ya."""
    env_file = ROOT / ".env"
    existing = env_file.read_text(encoding="utf-8") if env_file.is_file() else ""
    if "TEST_DATABASE_URL=" in existing:
        return
    prefix = "" if existing.endswith("\n") or not existing else "\n"
    env_file.write_text(f"{existing}{prefix}TEST_DATABASE_URL={TEST_URL}\n", encoding="utf-8")


def emit(message: str) -> None:
    """Devuelve contexto al agente por el protocolo de hooks."""
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": message,
                }
            }
        )
    )


def main() -> None:
    notes: list[str] = []
    if not start_cluster(notes) or not ensure_role_and_db(notes):
        emit(
            "Postgres de tests NO disponible en esta sesión: "
            + "; ".join(notes)
            + ". Los tests con fixture de BD (`tmp_db`/`api_db`) no se pueden ejecutar: "
            "reportalos como no ejecutados (AGENTS.md §4) en vez de darlos por verdes. "
            "`make test-unit` no abre Postgres y sí corre."
        )
        return
    version = psql_as_superuser("SHOW server_version").stdout.strip()
    major = version.split(".")[0]
    ensure_extensions(major, notes)
    if major != PG_MAJOR:
        notes.append(f"el servidor es Postgres {version}, no el {PG_MAJOR} de CI y producción")
    persist_test_url()
    message = (
        f"Postgres de tests listo ({TEST_URL}); TEST_DATABASE_URL escrita en .env. "
        "`make test-unit` y `make check` se pueden ejecutar en esta sesión."
    )
    if notes:
        message += " Avisos: " + "; ".join(notes)
    emit(message)


try:
    main()
except Exception as exc:  # un hook nunca debe romper el arranque de la sesión
    emit(f"El hook de Postgres falló ({exc}); la suite puede no ser ejecutable.")
