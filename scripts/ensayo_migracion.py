#!/usr/bin/env python3
"""Ensaya las migraciones pendientes antes de aplicarlas en producción (ADR-047).

Lo corre ``migrate.yml`` en un Postgres efímero del runner, en dos pasos para que el
que ejecuta las migraciones no tenga la credencial de producción:

``copiar`` (lee producción, no escribe en ella)
    Lanza las ``COMPROBACION_PREVIA`` de las migraciones pendientes: si alguna no da
    cero, la restricción espera a su reparación. Después copia el esquema y, solo si
    alguna pendiente no es aditiva, los datos de :data:`_CON_DATOS`.

``ensayar`` (sin secretos)
    Siembra un usuario y llena las demás tablas con filas inventadas, aplica cada
    migración cronometrada con los topes de ``migrate.yml``, comprueba que ninguna
    tabla pierde filas y le pasa a lo migrado el smoke **con el código que sirve hoy**.

El repositorio es público y sus logs también: de los errores solo sale la clase, y de
la comprobación previa, el número.

    python scripts/ensayo_migracion.py copiar --hasta head >> "$GITHUB_OUTPUT"
    python scripts/ensayo_migracion.py ensayar --servido $SERVIDO $PENDIENTES
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path

from psycopg.conninfo import make_conninfo

_RAIZ = Path(__file__).resolve().parents[1]
if str(_RAIZ) not in sys.path:
    sys.path.insert(0, str(_RAIZ))

from db import schema_revision  # noqa: E402
from db import simulacro as sql  # noqa: E402
from observability.acciones_github import anotar  # noqa: E402
from observability.logging import configure_logging  # noqa: E402
from scheduler.generacion_compatible import (  # noqa: E402
    grafo_del_repo,
    revisiones_pendientes,
)
from scripts import clasificar_migracion as cm  # noqa: E402
from scripts import contraer_migracion as contraer  # noqa: E402
from scripts import simulacro_restauracion as simulacro  # noqa: E402
from scripts.entregas import commit_servido  # noqa: E402
from scripts.simulacro_restauracion import FalloDeFase  # noqa: E402

#: Los topes de «Apply — alembic upgrade»; tests/test_unit_workflows_entrega.py los compara.
PGOPTIONS = "-c statement_timeout=0 -c lock_timeout=30s"
_MINUTOS_POR_MIGRACION = 40

#: Lo único que se copia con filas: publicado por las fuentes y sin NIF ni nombre de
#: nadie. Una lista de lo que entra y no de lo que sale: una tabla nueva se queda fuera.
#: No están los adjudicatarios y licitadores (un autónomo es una persona), ni lo que
#: guarda texto o capturas donde pueden aparecer: documentos, fichas, historial,
#: modificaciones y recursos.
_CON_DATOS = frozenset(
    {
        "alembic_version",
        "licitacion_criterios_adjudicacion",
        "licitacion_garantias",
        "licitacion_solvencia",
        "licitaciones",
        "licitaciones_id_anterior",
        "lotes",
        "ofertas_esperadas",
        "organo_adscripcion",
        "organo_aliases",
        "organos",
        "predicciones_baja",
        "predicciones_baja_sombra",
        "tasas_anulacion_organo",
    }
)

#: Con menos, no se copiaron datos: solo están las de la semilla.
_POCAS_LICITACIONES = 100

#: La API puede estar dormida: se le da un par de minutos.
_INTENTOS_DE_LEER_LA_API = 5
_PAUSA_S = 30.0


def a_ensayar(
    aplicadas: Collection[str], grafo: Mapping[str, tuple[str, ...]], hasta: str
) -> list[str]:
    """Las que faltan hasta ``hasta``, en el orden en que se aplican."""
    pendientes = revisiones_pendientes(aplicadas, grafo)
    if not aplicadas or pendientes is None:
        raise FalloDeFase("la BD tiene una revisión que este commit no conoce, o ninguna")
    de_la_base_a_la_cabeza = list(reversed(list(grafo)))
    if hasta != "head":
        casan = [r for r in grafo if r == hasta or r.startswith(f"{hasta}_")]
        if len(casan) != 1:
            raise FalloDeFase(f"`target` nombra {len(casan)} revisiones: poné un id completo")
        pendientes &= {casan[0], *cm.antecesoras(casan[0], grafo)}
    return [r for r in de_la_base_a_la_cabeza if r in pendientes]


def comprobar_previas(rutas: Mapping[str, Path], contar: Callable[[str], int]) -> list[str]:
    """Qué restricciones nuevas incumple hoy producción."""
    fallos = []
    for revision, ruta in rutas.items():
        try:
            for nombre, consulta in contraer.comprobaciones(ruta).items():
                if incumplen := contar(consulta):
                    fallos.append(
                        f"{revision}: {incumplen} filas incumplen «{nombre}». "
                        "Espera a que las arregle una reparación (ADR-043)"
                    )
        except Exception as exc:  # el mensaje de psycopg puede citar valores
            fallos.append(f"{revision}: su comprobación previa falló ({type(exc).__name__})")
    return fallos


def tablas_con_datos(estructura: sql.Estructura, *, aditivas: bool) -> frozenset[str]:
    """De qué tablas se copian las filas. Con todo aditivo, de ninguna: basta el esquema."""
    if aditivas:
        return frozenset({"alembic_version"})
    return simulacro.tablas_con_datos(estructura) & _CON_DATOS


def esperar_commit_servido(base: str, dormir: Callable[[float], None] = time.sleep) -> str:
    """El commit que sirve la API. Sin saberlo no hay ensayo: probaría otro código."""
    for intento in range(_INTENTOS_DE_LEER_LA_API if base else 0):
        if intento:
            dormir(_PAUSA_S)
        if commit := commit_servido(base):
            return commit
    raise FalloDeFase(
        "no se sabe qué commit sirve la API"
        + ("" if base else ": falta la variable de repo SMOKE_BASE_URL")
    )


def copiar(hasta: str) -> tuple[list[str], str]:
    """``(migraciones pendientes, commit que sirve la API)``; la copia queda en el destino."""
    from config import settings

    origen, destino = settings.DATABASE_URL.get_secret_value(), _destino()
    simulacro.comprobar_destino(origen, destino)
    if settings.DATABASE_SSL_ROOT_CERT:
        origen = make_conninfo(origen, sslrootcert=settings.DATABASE_SSL_ROOT_CERT)

    grafo, relativas = grafo_del_repo()
    pendientes = a_ensayar(schema_revision.revisiones_aplicadas(), grafo, hasta)
    if not pendientes:
        return [], ""
    servido = esperar_commit_servido(os.environ.get("SMOKE_BASE_URL", ""))
    fallos = comprobar_previas(
        {r: _RAIZ / relativas[r] for r in pendientes},
        lambda consulta: sql.en_origen(lambda c: sql.contar(c, consulta)),
    )
    if fallos:
        raise FalloDeFase("; ".join(fallos))

    aditivas = all(v.aditiva for v in cm.clasificar_revisiones(pendientes, grafo, relativas, _RAIZ))
    estructura = sql.en_origen(sql.leer_estructura)
    con_datos = tablas_con_datos(estructura, aditivas=aditivas)
    anotar("notice", "Copia para el ensayo", f"esquema y filas de {len(con_datos) - 1} tablas")
    with tempfile.TemporaryDirectory(prefix="ensayo-") as carpeta:
        fichero = Path(carpeta) / "mercado.dump"
        simulacro.copiar(origen, estructura, con_datos, fichero)
        with sql.conectar_destino(destino) as c:
            sql.preparar_destino(c, estructura)
        simulacro.restaurar(destino, fichero)
    return pendientes, servido


def _destino() -> str:
    destino = os.environ.get("SIMULACRO_DATABASE_URL", "")
    if not destino:
        raise SystemExit("Hace falta SIMULACRO_DATABASE_URL (el Postgres efímero).")
    return destino


def preparar_codigo(commit: str, carpeta: Path) -> tuple[Path, str]:
    """El código de ``commit`` y un Python con sus dependencias."""
    raiz, entorno = carpeta / "servido", carpeta / "venv"
    python = str(entorno / "bin" / "python")
    base = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp")}  # noqa: S108
    for orden in (
        ["git", "-C", str(_RAIZ), "worktree", "add", "--detach", str(raiz), commit],
        ["uv", "venv", "--python", sys.executable, str(entorno)],
        [
            "uv", "pip", "install", "--python", python,
            "--require-hashes", "-r", str(raiz / "requirements-api.txt"),
        ],
    ):  # fmt: skip
        simulacro._correr(orden, base, minutos=10)
    return raiz, python


def sembrar(destino: str, raiz: Path, python: str) -> str:
    """La semilla de desarrollo de ese código. Devuelve la clave con la que pasar el smoke."""
    dicho = simulacro._correr(
        [python, str(raiz / "scripts" / "seed_dev.py")],
        simulacro.entorno_local(destino, raiz),
        minutos=10,
    )
    clave = re.search(r"API key demo: (\S+)", dicho)
    if clave is None:
        raise FalloDeFase("la siembra no dejó una clave con la que pasar el smoke")
    return clave[1]


def rellenar(destino: str, pendientes: Collection[str]) -> None:
    """Filas inventadas en las tablas que no se copiaron, y dice cuáles quedan vacías."""
    _, relativas = grafo_del_repo()
    # Una fila inventada puede incumplir una restricción nueva; en producción ya se contó.
    restringidas = {
        t for r in pendientes for t in contraer.tablas_restringidas(_RAIZ / relativas[r])
    }
    with sql.conectar_destino(destino) as c:
        tablas = set(sql.leer_estructura(c).tablas) - {"alembic_version"}
        # La semilla trae una licitación por CPV y las páginas públicas piden tres, que
        # no sean el mismo contrato: por eso cambia también el título.
        if sql.contar(c, "SELECT COUNT(*) FROM licitaciones") < _POCAS_LICITACIONES:
            sql.triplicar(c, "licitaciones", ("id_externo", "titulo"))
        rellenas, sin_llenar = sql.rellenar_con_sinteticos(c, sorted(tablas - restringidas))
        sql.refrescar_vistas(c)
    print(f"{len(rellenas)} tablas con filas inventadas", flush=True)
    if vacias := sorted({*sin_llenar, *(restringidas & tablas)}):
        anotar("notice", "Tablas sin filas inventadas en el ensayo", ", ".join(vacias))


def migrar(destino: str, revision: str) -> float:
    """Aplica una migración y devuelve los segundos."""
    inicio = time.monotonic()
    try:
        r = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", revision],
            cwd=_RAIZ,
            env=simulacro.entorno_local(destino) | {"PGOPTIONS": PGOPTIONS},
            capture_output=True,
            text=True,
            timeout=_MINUTOS_POR_MIGRACION * 60,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise FalloDeFase(f"{revision} pasó de {_MINUTOS_POR_MIGRACION} min") from None
    if r.returncode != 0:
        clases = re.findall(r"\(?((?:psycopg\.errors|sqlalchemy\.exc)\.\w+)", r.stderr)
        raise FalloDeFase(f"{revision} no se aplica: {clases[-1] if clases else 'ver en local'}")
    return round(time.monotonic() - inicio, 1)


def _filas(destino: str, tablas: Collection[str] | None = None) -> Mapping[str, int]:
    with sql.conectar_destino(destino) as c:
        hay = set(sql.leer_estructura(c).tablas) - {"alembic_version"}
        return sql.fotografiar(c, sorted(hay if tablas is None else hay & set(tablas))).filas


def ensayar(destino: str, pendientes: Sequence[str], servido: str) -> dict[str, float]:
    """Segundos de cada migración. Lanza ``FalloDeFase`` si alguna no se puede aplicar."""
    with tempfile.TemporaryDirectory(prefix="ensayo-") as carpeta:
        raiz, python = preparar_codigo(servido, Path(carpeta))
        clave = sembrar(destino, raiz, python)

        def probar(si_falla: str) -> None:
            smoke = {"SMOKE_API_KEY": clave, "SMOKE_ESQUEMA_ADELANTADO": "true"}
            try:
                simulacro.servir_y_probar(destino, raiz, python, smoke)
            except FalloDeFase as exc:
                raise FalloDeFase(f"{si_falla}: {exc}") from None

        rellenar(destino, pendientes)
        probar("antes de migrar ya falla, así que no es la migración")
        antes = _filas(destino)
        tiempos = {}
        for revision in pendientes:
            tiempos[revision] = migrar(destino, revision)
            print(f"{revision}: {tiempos[revision]} s", flush=True)
        despues = _filas(destino, antes)
        if perdidas := [t for t, n in despues.items() if n < antes[t]]:
            raise FalloDeFase(f"pierden filas al migrar: {', '.join(perdidas)}")
        probar("el código que sirve hoy no funciona con el esquema nuevo")
        return tiempos


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="orden", required=True)
    sub.add_parser("copiar").add_argument("--hasta", default="head")
    para_ensayar = sub.add_parser("ensayar")
    para_ensayar.add_argument("--servido", required=True, help="el commit que sirve la API")
    para_ensayar.add_argument("pendientes", nargs="+")
    args = parser.parse_args(argv)
    configure_logging()  # el log va por stderr: stdout es para $GITHUB_OUTPUT
    try:
        if args.orden == "copiar":
            pendientes, servido = copiar(args.hasta)
            print(f"pendientes={' '.join(pendientes)}\nservido={servido}")
            return 0
        destino = _destino()
        simulacro.comprobar_destino("", destino)
        tiempos = ensayar(destino, args.pendientes, args.servido)
    except FalloDeFase as exc:
        anotar("error", "La migración no pasó el ensayo", f"{exc}. En producción no cambió nada.")
        return 1
    except Exception as exc:  # el mensaje puede citar valores de una fila
        anotar("error", "El ensayo no terminó", f"{type(exc).__name__}. No se migró nada.")
        return 1
    if resumen := os.environ.get("GITHUB_STEP_SUMMARY"):
        filas = "\n".join(f"| `{r}` | {s} |" for r, s in tiempos.items())
        titulo = f"Ensayo superado (smoke con {args.servido[:12]})"
        with Path(resumen).open("a", encoding="utf-8") as f:
            f.write(f"### {titulo}\n\n| Migración | Segundos |\n|---|---|\n{filas}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
