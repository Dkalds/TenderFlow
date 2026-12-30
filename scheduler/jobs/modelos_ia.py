"""Prueba los modelos de NVIDIA y releva a los que caen, sin que nadie mire (ADR-044).

Una vez al día (``.github/workflows/modelos-ia.yml``):

1. Pregunta al titular de cada tarea si sigue ahí. Si lo han retirado, entra el
   mejor de los que ya estaban medidos, sin esperar a nada más.
2. Prueba los modelos del catálogo que tocan: los nuevos, los que llevan
   :data:`_VALIDEZ` sin medirse y, si una tarea no tiene ninguno apto, todos.
3. Vuelve a elegir con lo medido.

Sale con error, y deja una issue, solo si no hay clave o si una tarea se queda sin
ningún modelo apto con todo probado. Lo demás sigue al día siguiente::

    python -m scheduler.jobs.modelos_ia [--max-minutos 80]
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Final, TypedDict

from config import settings
from db.repositories import modelos_llm as repo
from db.repositories.modelos_llm import ModeloEvaluado, Tarea
from llm.budget import LLMBudgetExceeded
from llm.catalogo import candidatos, es_candidato
from llm.client import provider_key_available
from llm.disponibilidad import sondear
from llm.providers import LLMAuthError
from observability.logging import configure_logging, get_logger
from observability.ops_events import flush_events, record_event
from scheduler.jobs.llm_models_canary import leer_catalogo
from services import modelos_llm
from services.bateria_modelos import ModeloMudoError, casos_de, evaluar

log = get_logger(__name__)

EVENTO: Final = "modelos_ia"

_VALIDEZ: Final = timedelta(days=7)
#: Con una tarea sin nadie apto se repite cada día: pudo ser una mala noche de NVIDIA.
_VALIDEZ_SIN_APTOS: Final = timedelta(hours=20)
#: Modelos seguidos sin contestar con los que se da por caída a NVIDIA.
_MUDOS_SEGUIDOS: Final = 3

#: Cada tarea y el ajuste con el modelo que usaba antes de tener titular.
_TAREAS: Final[tuple[tuple[Tarea, str], ...]] = (
    ("etiquetado", "LLM_TECH_LABELING_MODEL"),
    ("fichas", "PLIEGO_FACTS_MODEL"),
)


class Resumen(TypedDict):
    #: ``modelo · tarea`` de lo probado hoy, con lo que salió.
    probados: dict[str, str]
    #: Tarea y modelo de cada titular nuevo.
    relevos: dict[str, str]
    #: Tareas cuyo titular acierta claramente menos que el que tuvieron.
    degradadas: list[str]
    #: Tareas sin titular apto.
    sin_titular: list[str]
    #: Por qué se paró antes de acabar.
    corte: str | None


class _Corte(Exception):
    """No tiene sentido seguir probando hoy."""


def _sirve(modelo: str) -> bool:
    """Solo un «ya no existe» quita a un modelo: una caída pasajera, no."""
    return sondear(modelo) != "unserved"


def _relevar(resumen: Resumen) -> None:
    for tarea, _ in _TAREAS:
        if nuevo := modelos_llm.relevar(tarea, sirve=_sirve):
            resumen["relevos"][tarea] = nuevo


def _tocan(
    tarea: Tarea, configurado: str, catalogo: set[str], filas: list[ModeloEvaluado]
) -> list[str]:
    """A quién probar hoy: primero el que se usa si no tiene nota, luego lo más viejo."""
    propias = {f.modelo: f for f in filas if f.tarea == tarea}
    aptos = {m for m, f in propias.items() if f.estado == "apto"}
    # Uno apto que desaparece del catálogo se prueba también: así consta que cayó.
    modelos = {*candidatos(catalogo), *filter(es_candidato, aptos)}
    if tarea == "fichas":
        legibles = {f.modelo for f in filas if f.tarea == "etiquetado" and f.estado != "descartado"}
        modelos &= legibles | aptos
    limite = datetime.now(UTC) - (_VALIDEZ if aptos else _VALIDEZ_SIN_APTOS)
    nunca = datetime.min.replace(tzinfo=UTC)
    vistos = {m: propias[m].evaluado_at if m in propias else nunca for m in modelos}
    return sorted(
        (m for m, visto in vistos.items() if visto <= limite),
        key=lambda m: (vistos[m], m != configurado, m),
    )


def _probar(resumen: Resumen, catalogo: set[str], seguir: Callable[[], bool]) -> None:
    mudos = 0
    for tarea, ajuste in _TAREAS:
        modelos = _tocan(tarea, getattr(settings, ajuste), catalogo, repo.listar())
        casos = casos_de(tarea) if modelos else []
        if modelos and not casos:
            raise _Corte(f"no hay casos de prueba para «{tarea}»")
        for modelo in modelos:
            try:
                evaluacion = evaluar(modelo, tarea, casos, seguir=seguir)
            except ModeloMudoError as exc:
                log.warning("modelo_mudo", modelo=modelo, tarea=tarea, error=str(exc))
                resumen["probados"][f"{modelo} · {tarea}"] = "no contesta"
                mudos += 1
                if mudos >= _MUDOS_SEGUIDOS:
                    raise _Corte(f"NVIDIA no contesta: {mudos} modelos seguidos") from exc
                continue
            if evaluacion is None:
                raise _Corte("sin tiempo; sigue en la próxima pasada")
            mudos = 0
            repo.guardar(evaluacion)
            medida = "—" if evaluacion.medida is None else f"{evaluacion.medida:.2f}"
            resumen["probados"][f"{modelo} · {tarea}"] = f"{evaluacion.estado} ({medida})"
            log.info(
                "modelo_evaluado",
                modelo=modelo,
                tarea=tarea,
                estado=evaluacion.estado,
                medida=evaluacion.medida,
                latencia_s=evaluacion.latencia_s,
                motivo=evaluacion.motivo,
            )


def run(*, max_segundos: float = 4800.0) -> Resumen:
    """Una pasada. Nunca lanza por lo que responda NVIDIA: queda en ``corte``."""
    resumen: Resumen = {
        "probados": {},
        "relevos": {},
        "degradadas": [],
        "sin_titular": [],
        "corte": None,
    }
    fin = time.monotonic() + max_segundos
    if not provider_key_available("nvidia"):
        resumen["corte"] = "falta NVIDIA_API_KEY"
    else:
        _relevar(resumen)
        try:
            _probar(resumen, leer_catalogo(), lambda: time.monotonic() < fin)
        except _Corte as exc:
            resumen["corte"] = str(exc)
        except LLMBudgetExceeded as exc:
            resumen["corte"] = f"presupuesto {exc.window} agotado"
        except LLMAuthError as exc:
            resumen["corte"] = f"clave rechazada: {exc}"
        _relevar(resumen)

    titulares = {f.tarea: f for f in repo.listar() if f.titular_desde}
    for tarea, _ in _TAREAS:
        titular = titulares.get(tarea)
        if titular is None or titular.estado != "apto":
            resumen["sin_titular"].append(tarea)
        elif modelos_llm.degradado(titular):
            resumen["degradadas"].append(tarea)
    record_event(
        EVENTO,
        value=float(len(resumen["sin_titular"])),
        detail=json.dumps(resumen, ensure_ascii=False),
    )
    flush_events()
    log.info("modelos_ia_pasada", **resumen)
    return resumen


def _hay_que_avisar(r: Resumen) -> bool:
    corte = r["corte"] or ""
    if "NVIDIA_API_KEY" in corte or "clave rechazada" in corte:
        return True
    return corte.startswith("no hay casos") or (not corte and bool(r["sin_titular"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--max-minutos", type=float, default=80.0)
    args = parser.parse_args(argv)
    configure_logging()
    return int(_hay_que_avisar(run(max_segundos=args.max_minutos * 60)))


if __name__ == "__main__":
    raise SystemExit(main())
