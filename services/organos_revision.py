"""Resuelve sola la cola de grafías de órgano dudosas (ADR-032 §C).

``services.organos.resolver`` encola la grafía que se parece a un órgano del
maestro sin ser la misma, y sus licitaciones se quedan sin ``organo_id`` hasta
que alguien decida. La regla es la del ADR: **fusionar exige evidencia, separar
no**. Juntar dos organismos mezcla dos historiales de contratación y no se ve
mirando la ficha; tener un órgano repetido se ve enseguida y se arregla.

Une, en este orden, lo que comparte identificador oficial —DIR3 o el
``ID_PLATAFORMA`` de PLACSP, que es el del perfil del contratante— o lo que es el
mismo nombre escrito de otra forma (:func:`nombre_plegado`). Un identificador
distinto separa aunque el nombre sea igual, y sin evidencia también se separa.

**El NIF no une.** Lo comparte la administración entera: el 2026-12-26 un solo
NIF cubría cuatro órganos distintos del maestro.

Medido ese día sobre las 10 grafías en cola: cuatro se unen (dos por
``ID_PLATAFORMA``, una con el nombre repetido y una con las siglas detrás) y seis
se separan. Cada decisión queda como ``resolved_by = 'auto:<regla>'`` y una
persona puede cambiarla desde la consola. Se apaga con
``ORGANOS_REVISION_BUDGET_S=0``.
"""

from __future__ import annotations

import re
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from db.repositories import organos as repo
from db.repositories.base import PREFIJO_AUTO
from observability.logging import get_logger
from services.organos import decidir_revision, normalizar

if TYPE_CHECKING:
    from collections.abc import Callable, Set

log = get_logger(__name__)

#: Grafías por pasada. En cola había diez el 2026-12-26 y entran unas pocas al mes.
_MAX_POR_PASADA = 200

#: Unas siglas entre paréntesis al final: «Instituto de Prueba (IP)».
_SIGLAS_FINALES = re.compile(r"\s*\(([^()]{2,15})\)\s*$")


@dataclass(slots=True)
class ResumenRevisionOrganos:
    """Qué hizo una pasada de :func:`resolver_cola`."""

    evaluados: int = 0
    filas_asignadas: int = 0
    por_regla: Counter[str] = field(default_factory=Counter)
    agotado_por_tiempo: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "evaluados": self.evaluados,
            "filas_asignadas": self.filas_asignadas,
            "por_regla": dict(self.por_regla),
            "agotado_por_tiempo": self.agotado_por_tiempo,
        }


def _son_siglas_de(siglas: str, nombre: str) -> bool:
    """Las letras de *siglas* salen, en orden, de las iniciales de *nombre*."""
    iniciales = iter(palabra[0] for palabra in nombre.split())
    letras = [letra for letra in siglas if letra.isalnum()]
    return len(letras) >= 2 and all(letra in iniciales for letra in letras)


def nombre_plegado(nombre: str | None) -> str | None:
    """El nombre normalizado sin las dos formas de escribir de más el mismo órgano.

    - Unas siglas detrás, si lo son del propio nombre. Un topónimo entre
      paréntesis («(Teruel)») distingue a un órgano de otro y se queda.
    - El nombre entero dos veces: «Consejo de Prueba - Consejo de Prueba».
    """
    texto = nombre or ""
    if encontrado := _SIGLAS_FINALES.search(texto):
        sin_siglas = texto[: encontrado.start()]
        base, siglas = normalizar(sin_siglas), normalizar(encontrado.group(1))
        if base and siglas and _son_siglas_de(siglas.replace(" ", ""), base):
            texto = sin_siglas
    normalizado = normalizar(texto)
    if normalizado is None:
        return None
    palabras = normalizado.split()
    mitad = len(palabras) // 2
    if mitad and palabras[:mitad] == palabras[mitad:]:
        return " ".join(palabras[:mitad])
    return normalizado


def decidir(
    nombre: str,
    candidato_nombre: str | None,
    *,
    dir3: str | None = None,
    candidato_dir3: str | None = None,
    ids_plataforma: Set[str] = frozenset(),
    candidato_ids_plataforma: Set[str] = frozenset(),
) -> tuple[bool, str]:
    """``(unir, regla)`` para una grafía y su candidato. Pura."""
    if dir3 and candidato_dir3:
        return (True, "dir3") if dir3 == candidato_dir3 else (False, "dir3_distinto")
    if ids_plataforma and candidato_ids_plataforma:
        if ids_plataforma & candidato_ids_plataforma:
            return True, "id_plataforma"
        return False, "id_plataforma_distinto"
    plegado = nombre_plegado(nombre)
    if plegado is not None and plegado == nombre_plegado(candidato_nombre):
        return True, "mismo_nombre"
    return False, "sin_evidencia"


def resolver_cola(
    *, presupuesto_s: float, reloj: Callable[[], float] = time.monotonic
) -> ResumenRevisionOrganos:
    """Decide las grafías pendientes, con tope de reloj entre una y otra.

    Los efectos son los de la decisión humana (``services.organos.decidir_revision``).

    shortcut: cada decisión recorre ``licitaciones`` para asignar las variantes de
    caja y espacios; con el ritmo de entrada de hoy cabe de sobra, subirlo a
    ``asignar_grafia_exacta`` si la cola pasa de unas decenas por pasada.
    """
    inicio = reloj()
    resumen = ResumenRevisionOrganos()
    for item in repo.listar_pendientes(limit=_MAX_POR_PASADA):
        if item["status"] != "pending":
            break  # vienen detrás: ya las decidió la regla.
        if reloj() - inicio > presupuesto_s:
            resumen.agotado_por_tiempo = True
            break
        candidato = item["candidato_organo_id"]
        unir, regla = decidir(
            item["nombre_original"],
            item["candidato_nombre"],
            dir3=item["dir3"],
            candidato_dir3=item["candidato_dir3"],
            ids_plataforma=repo.ids_plataforma_de_grafia(item["nombre_original"]),
            candidato_ids_plataforma=(
                repo.ids_plataforma_de_organo(candidato) if candidato is not None else set()
            ),
        )
        resultado = decidir_revision(item["id"], aceptar=unir, resolved_by=f"{PREFIJO_AUTO}{regla}")
        if resultado is None:
            continue
        resumen.evaluados += 1
        resumen.filas_asignadas += resultado.filas_asignadas
        resumen.por_regla[f"{'unir' if unir else 'separar'}:{regla}"] += 1
    if resumen.evaluados:
        log.info("organos_revision_automatica", **resumen.as_dict())
    return resumen
