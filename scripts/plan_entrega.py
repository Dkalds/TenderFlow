#!/usr/bin/env python3
"""Qué tiene que hacer la entrega automática con un commit de master (ADR-042).

Lo llama el job ``plan`` de ``.github/workflows/entrega.yml`` sobre el checkout
del commit que acaba de pasar CI. Solo lee: la punta de master, el commit que
sirve la API (``/health/ready``), el último que se desplegó (runs de Actions) y las
migraciones aplicadas en la BD.

    python scripts/plan_entrega.py --commit <sha>

stdout, para ``$GITHUB_OUTPUT``:

- ``accion``: ``entregar``, ``nada`` (superado, ya desplegado, nada que llegue a
  la imagen, o falta configuración) o ``parar`` (hace falta una persona);
- ``modo_bd``: ``apply`` con migraciones pendientes, ``grants-mcp`` si solo
  cambiaron los permisos de un rol (``PERMISOS``) o no se sabe qué cambió, o vacío;
- ``anterior``: el commit al que volver si la verificación falla. Vacío si no se
  sabe cuál es, o si entre los dos hay una migración que no es aditiva: el código
  viejo no funcionaría con ese esquema;
- ``servido`` y ``hora``: con qué contaba el plan y desde cuándo. ``entregas.py`` los
  compara justo antes de desplegar;
- ``web``: ``true`` si no hay nada que desplegar y la web de este commit ya puede
  publicarse. Si hay deploy, lo dice ``deploy.yml`` al verificarlo;
- ``pedir_web``: ``true`` si ``web/`` cambió desde la web publicada, para pedir a
  Vercel que la construya mientras se despliega la API;
- ``motivo``: una línea, para el aviso.

Exit 1 solo con ``parar``: el run queda en rojo y ``avisar`` manda el correo.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from observability.acciones_github import anotar  # noqa: E402
from observability.logging import configure_logging  # noqa: E402
from scripts.clasificar_migracion import Veredicto, clasificar_revisiones  # noqa: E402
from scripts.entregas import (  # noqa: E402
    Intento,
    commit_servido,
    punta_de_master,
    ultimo_intento,
    web_publicada,
)
from scripts.esperar_deploy import mismo_commit  # noqa: E402

#: Lo que no entra en la imagen de la API: un cambio solo aquí no se despliega.
#: ``.dockerignore`` excluye todo esto (lo comprueba tests/test_unit_plan_entrega.py).
#: ``web/`` lo publica Vercel.
FUERA_DE_LA_IMAGEN = ("docs/", "tests/", "web/", ".github/", ".claude/", ".devcontainer/")

#: Los aplica ``migrate.yml``, también sin migraciones, con ``mode=grants-mcp``.
PERMISOS = ("scripts/setup_pg_roles.sql", "scripts/setup_pg_role_mcp.sql")

COMANDOS = (
    "gh workflow run migrate.yml -f mode=apply -f target=head   # solo con migraciones pendientes\n"
    "gh workflow run deploy.yml   # cuando la migración termine en verde"
)


@dataclass(frozen=True, slots=True)
class Plan:
    accion: str
    motivo: str
    modo_bd: str = ""
    anterior: str = ""
    servido: str = ""
    web: bool = False


def no_llega_a_la_imagen(ruta: str) -> bool:
    # `*.md` de .dockerignore solo casa en la raíz: un .md dentro de un paquete sí entra.
    return ruta.startswith(FUERA_DE_LA_IMAGEN) or ("/" not in ruta and ruta.endswith(".md"))


def decidir(
    *,
    commit: str,
    servido: str | None,
    cambiados: Collection[str] | None,
    pendientes: Collection[str] | None,
    veredictos: Sequence[Veredicto],
    retirado: Intento | None = None,
    desde_retirado: Collection[str] | None = None,
) -> Plan:
    """El plan, sin tocar nada.

    ``cambiados`` son las rutas entre lo servido y ``commit`` (``None`` si no se
    pudo saber); ``pendientes``, las revisiones que faltan en la BD (``None`` si la
    BD tiene alguna que ``commit`` no conoce); ``veredictos`` cubre las pendientes
    y las que trae el cambio aunque ya estén aplicadas.

    ``retirado`` es el último commit desplegado cuando es más nuevo que lo servido:
    se volvió atrás desde él, así que ``commit`` arrastra lo que hubo que quitar.
    ``desde_retirado`` son las rutas que cambian entre él y ``commit``.
    """
    if servido is not None and mismo_commit(servido, commit):
        return Plan("nada", "la API ya sirve este commit", web=True)
    if pendientes is None:
        return Plan("parar", "la BD tiene migraciones que este commit no conoce")
    if cambiados is not None and not pendientes and all(map(no_llega_a_la_imagen, cambiados)):
        return Plan("nada", "ningún cambio llega a la imagen de la API", web=True)
    if retirado is not None:
        nada_nuevo = desde_retirado is not None and all(map(no_llega_a_la_imagen, desde_retirado))
        if nada_nuevo and not pendientes:
            return Plan(
                "nada",
                f"{retirado.commit[:12]} ya se desplegó y se quitó, y desde entonces no cambia "
                "nada que llegue a la imagen",
            )
        if not retirado.fallido:
            # La verificación no lo echó: lo quitó alguien por algo que el smoke no ve,
            # y nada dice que este commit lo arregle.
            return Plan(
                "parar",
                f"alguien volvió atrás a mano desde {retirado.commit[:12]}. La entrega sigue "
                "parada hasta que una persona despliegue el arreglo con deploy.yml",
            )
    a_mano = [v for v in veredictos if v.revision in pendientes and not v.aditiva]
    if a_mano:
        detalle = "; ".join(f"{v.revision} ({v.motivos[0]})" for v in a_mano)
        return Plan("parar", f"migración que no puede aplicarse sola: {detalle}")
    # Sin saber qué cambió, los permisos se reaplican: es idempotente, y nadie vuelve a mirarlo.
    solo_permisos = "grants-mcp" if cambiados is None or set(PERMISOS) & set(cambiados) else ""
    modo_bd = "apply" if pendientes else solo_permisos
    # Sin saber qué cambió tampoco se sabe si el código viejo aguanta el esquema.
    puede_volver = cambiados is not None and all(v.aditiva for v in veredictos)
    sin_migrar = "permisos de los roles y deploy" if solo_permisos else "solo deploy"
    return Plan(
        "entregar",
        f"{len(pendientes)} migración(es) aditiva(s) y deploy" if pendientes else sin_migrar,
        modo_bd,
        servido if servido is not None and puede_volver else "",
        servido or "",
    )


def rutas_cambiadas(desde: str, hasta: str, raiz: Path = _REPO_ROOT) -> list[str] | None:
    """Rutas que difieren entre los dos commits, o ``None`` si falta alguno."""
    try:
        return subprocess.run(
            # `--no-renames`: sin detección de renombres basta con los árboles, que es
            # lo que trae el checkout `blob:none`. `quotepath`: sin él, una ruta con
            # acentos sale entre comillas y no empieza por su carpeta.
            [
                *("git", "-C", str(raiz), "-c", "core.quotepath=off"),
                *("diff", "--name-only", "--no-renames", desde, hasta, "--"),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout.splitlines()
    except subprocess.SubprocessError:
        return None


def es_anterior(viejo: str, nuevo: str, raiz: Path = _REPO_ROOT) -> bool:
    """Si ``viejo`` es un antepasado de ``nuevo``, y no el mismo commit."""
    orden = ["git", "-C", str(raiz), "merge-base", "--is-ancestor", viejo, nuevo]
    return not mismo_commit(viejo, nuevo) and (
        subprocess.run(orden, capture_output=True, check=False, timeout=60).returncode == 0
    )


def commit_del_checkout(raiz: Path = _REPO_ROOT) -> str:
    return subprocess.run(
        ["git", "-C", str(raiz), "rev-parse", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()


def planificar(commit: str, base: str) -> tuple[Plan, list[Veredicto]]:
    # El checkout es la punta al dispararse el run: las migraciones que se juzgan
    # aquí son las de `commit` solo si los dos coinciden.
    if commit_del_checkout() != commit or punta_de_master() != commit:
        return Plan("nada", "ya no es la punta de master: entrega el commit más nuevo"), []

    from db import schema_revision
    from scheduler.generacion_compatible import grafo_del_repo, revisiones_pendientes

    servido = commit_servido(base)
    cambiados = rutas_cambiadas(servido, commit) if servido else None
    try:
        intento = ultimo_intento(os.environ["GITHUB_REPOSITORY"]) if servido else None
    except (subprocess.SubprocessError, ValueError, KeyError) as exc:
        # Sin saberlo se podría volver a desplegar lo que alguien acaba de quitar.
        motivo = f"no se pudo leer en GitHub qué se desplegó antes ({type(exc).__name__})"
        return Plan("parar", motivo), []
    retirado = intento if servido and intento and es_anterior(servido, intento.commit) else None
    try:
        aplicadas = schema_revision.revisiones_aplicadas()
    except Exception as exc:
        return Plan("parar", f"no se pudo leer la revisión de la BD ({type(exc).__name__})"), []
    if not aplicadas:
        return Plan("parar", "la BD no tiene ninguna migración aplicada: ¿es la de producción?"), []

    grafo, rutas = grafo_del_repo()
    pendientes = revisiones_pendientes(aplicadas, grafo)
    del_cambio = {rev for rev, ruta in rutas.items() if ruta in set(cambiados or ())}
    # `grafo` va de la cabeza a la base; se leen y se aplican al revés.
    a_juzgar = [r for r in reversed(list(grafo)) if r in del_cambio | (pendientes or frozenset())]
    veredictos = clasificar_revisiones(a_juzgar, grafo, rutas)
    plan = decidir(
        commit=commit,
        servido=servido,
        cambiados=cambiados,
        pendientes=pendientes,
        veredictos=veredictos,
        retirado=retirado,
        desde_retirado=rutas_cambiadas(retirado.commit, commit) if retirado else None,
    )
    return plan, [v for v in veredictos if v.revision in (pendientes or ())]


def web_sin_publicar(commit: str) -> bool:
    """Si ``web/`` cambió desde la que está en producción. Sin saberlo, sí.

    Se compara con lo publicado y no con el push: una web que Vercel rechazó o que
    esperaba a una API que no llegó la pide la entrega siguiente.
    """
    try:
        publicada = web_publicada(os.environ["GITHUB_REPOSITORY"])
    except (subprocess.SubprocessError, ValueError, KeyError) as exc:
        anotar("warning", "No se sabe qué web está publicada", type(exc).__name__)
        return True
    cambiados = rutas_cambiadas(publicada, commit) if publicada else None
    return cambiados is None or any(ruta.startswith("web/") for ruta in cambiados)


def sin_configurar(entorno: Mapping[str, str]) -> list[str]:
    """Lo que falta para poder entregar. ``TIENE_*`` llega como booleano, no el secreto."""
    faltan = [n for n in ("DATABASE_URL", "SMOKE_BASE_URL") if not entorno.get(n)]
    if entorno.get("TIENE_DEPLOY_HOOK") != "true":
        faltan.append("RENDER_DEPLOY_HOOK_URL")
    return faltan


def resumen(plan: Plan, veredictos: Sequence[Veredicto]) -> str:
    lineas = [f"### Entrega: {plan.accion}", "", plan.motivo, ""]
    if veredictos:
        lineas += ["| Migración pendiente | ¿Se aplica sola? |", "|---|---|"]
        lineas += [
            f"| `{v.revision}` | {'sí' if v.aditiva else '**no**: ' + '<br>'.join(v.motivos)} |"
            for v in veredictos
        ]
    if plan.accion == "parar":
        lineas += ["", "Tras revisarlo, a mano:", "", "```", COMANDOS, "```"]
    return "\n".join(lineas) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--commit", required=True)
    args = parser.parse_args(argv)
    configure_logging()  # el log va por stderr: stdout es para $GITHUB_OUTPUT

    # Antes de leer nada: lo que alguien despliegue a partir de aquí retira la entrega.
    print(f"hora={datetime.now(UTC).isoformat(timespec='seconds')}")
    veredictos: list[Veredicto] = []
    if faltan := sin_configurar(os.environ):
        plan = Plan("nada", f"entrega automática sin configurar: falta {', '.join(faltan)}")
        anotar("warning", "Entrega sin configurar", plan.motivo)
    else:
        plan, veredictos = planificar(args.commit, os.environ["SMOKE_BASE_URL"])

    if destino := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(destino).open("a", encoding="utf-8") as f:
            f.write(resumen(plan, veredictos))
    print(f"web={str(plan.web).lower()}")
    # Si este commit no va a publicar su web, construirla gastaría cupo para nada.
    pedir_web = (plan.accion == "entregar" or plan.web) and web_sin_publicar(args.commit)
    print(f"pedir_web={str(pedir_web).lower()}")
    for campo in ("accion", "modo_bd", "anterior", "servido", "motivo"):
        print(f"{campo}={' '.join(getattr(plan, campo).split())}")
    if plan.accion == "parar":
        anotar("error", "Entrega parada", f"{plan.motivo}. A mano:\n{COMANDOS}")
        return 1
    anotar("notice", f"Entrega: {plan.accion}", plan.motivo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
