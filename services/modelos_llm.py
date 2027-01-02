"""Qué modelo de NVIDIA hace cada tarea, y cuándo lo releva otro (ADR-044).

La tabla ``llm_modelos`` guarda lo que midió cada modelo y quién es el titular de
cada tarea; la llena ``scheduler/jobs/modelos_ia.py``. Los trabajos por lotes
preguntan aquí antes de llamar, porque guardan con qué modelo respondieron.

Los ajustes ``LLM_TECH_LABELING_MODEL`` y ``PLIEGO_FACTS_MODEL`` valen mientras la
tarea no tenga ningún modelo apto, y cuando la base no contesta.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection, Iterable
from datetime import UTC, datetime
from typing import Final

from db.repositories import modelos_llm as repo
from db.repositories.modelos_llm import ModeloEvaluado, Tarea
from llm import disponibilidad
from llm.catalogo import familia_de
from observability.logging import get_logger

log = get_logger(__name__)

_TTL_SEGUNDOS: Final = 600.0
#: Dos casos de los cuarenta del etiquetado, o un peso sin leer de los cerca de cuarenta de
#: las fichas (mal leído cuesta dos): hasta ahí, la diferencia es ruido.
_MARGEN: Final = 0.05

#: Desde cuándo se puntúa así cada tarea. Una nota o una referencia de antes no se compara
#: con las de ahora. Cambiar la forma de puntuar es cambiar esta fecha.
PUNTUA_DESDE: Final[dict[Tarea, datetime]] = {
    "etiquetado": datetime(2026, 12, 30, tzinfo=UTC),
    "fichas": datetime(2027, 1, 2, tzinfo=UTC),
}

_cache: tuple[float, list[ModeloEvaluado]] | None = None


def olvidar() -> None:
    """La próxima pregunta lee la tabla."""
    global _cache
    _cache = None


def _leidas(tarea: Tarea) -> list[ModeloEvaluado] | None:
    """Las filas de ``tarea``; ``None`` si la base no contesta."""
    global _cache
    if _cache is None or time.monotonic() - _cache[0] >= _TTL_SEGUNDOS:
        try:
            _cache = (time.monotonic(), repo.listar())
        except Exception as exc:
            # Elegir modelo no puede tumbar la tarea: vale el configurado.
            log.warning("llm_modelos_sin_leer", error=str(exc)[:200])
            return None
    return [f for f in _cache[1] if f.tarea == tarea]


def _filas(tarea: Tarea) -> list[ModeloEvaluado]:
    return _leidas(tarea) or []


def _mejores(filas: Iterable[ModeloEvaluado], *estados: str) -> list[ModeloEvaluado]:
    """Los de ``estados``, de más a menos aciertos y, a igualdad, el más rápido."""
    return sorted(
        (f for f in filas if f.estado in estados),
        key=lambda f: (-(f.medida or 0.0), f.latencia_s or 0.0, f.modelo),
    )


def _claramente_menos(medida: float | None, otra: float | None) -> bool:
    """¿Está ``medida`` por debajo de ``otra`` en más de lo que es ruido?"""
    return round((otra or 0.0) - (medida or 0.0), 4) > _MARGEN


def _nota_de_ahora(f: ModeloEvaluado) -> bool:
    return f.evaluado_at >= PUNTUA_DESDE[f.tarea]


def _referencia_de_ahora(titular: ModeloEvaluado) -> float:
    """La de ``titular``; 0 si no tiene o es de cuando se puntuaba de otra manera."""
    desde = titular.titular_desde
    vale = desde is not None and desde >= PUNTUA_DESDE[titular.tarea]
    return (titular.referencia or 0.0) if vale else 0.0


def elegir(
    filas: Iterable[ModeloEvaluado], *, sirve: Callable[[str], bool]
) -> tuple[str, float] | None:
    """El titular nuevo de una tarea y su referencia, o ``None`` si no hay cambio. Pura.

    Con el titular en pie solo lo quita uno que acierta claramente más, los dos puntuados
    como ahora. Si ya no contesta o ya no aprueba, entra el mejor que quede, aunque acierte
    menos. La referencia es 0 hasta que haya una nota de ahora.
    """
    filas = list(filas)
    titular = next((f for f in filas if f.titular_desde), None)
    en_pie = titular is not None and titular.estado == "apto" and sirve(titular.modelo)
    # Las notas de antes, detrás: no dicen quién acierta más que uno ya repetido.
    for f in sorted(_mejores(filas, "apto"), key=lambda f: not _nota_de_ahora(f)):
        if (
            titular is not None
            and en_pie
            and not (
                _nota_de_ahora(titular)
                and _nota_de_ahora(f)
                and _claramente_menos(titular.medida, f.medida)
            )
        ):
            return None
        if f is titular or not sirve(f.modelo):
            continue
        # La nota de un suspenso puede ser de tres preguntas: no sirve de referencia.
        aprobadas = [g for g in (f, titular) if g and g.estado == "apto" and _nota_de_ahora(g)]
        anterior = _referencia_de_ahora(titular) if titular else 0.0
        return f.modelo, max(anterior, *(g.medida or 0.0 for g in aprobadas), 0.0)
    return None


def relevar(tarea: Tarea, *, sirve: Callable[[str], bool]) -> str | None:
    """Aplica :func:`elegir` y devuelve el titular nuevo, si lo hay."""
    olvidar()
    filas = _filas(tarea)
    eleccion = elegir(filas, sirve=sirve)
    if eleccion is None:
        titular = next((f for f in filas if f.titular_desde and f.estado == "apto"), None)
        if titular and _nota_de_ahora(titular) and not _referencia_de_ahora(titular):
            # Sigue el mismo, ya puntuado como ahora: su referencia vuelve a empezar.
            repo.poner_titular(tarea, titular.modelo, referencia=titular.medida or 0.0)
            olvidar()
        return None
    modelo, referencia = eleccion
    repo.poner_titular(tarea, modelo, referencia=referencia)
    olvidar()
    log.warning("llm_titular_nuevo", tarea=tarea, modelo=modelo, referencia=referencia)
    return modelo


def degradado(titular: ModeloEvaluado) -> bool:
    """¿Acierta claramente menos que el mejor titular que tuvo su tarea?"""
    return _claramente_menos(titular.medida, titular.referencia)


def aprobados(filas: Iterable[ModeloEvaluado]) -> list[ModeloEvaluado]:
    """Los que pueden hacer la tarea de ``filas``: el titular y, detrás, sus reservas."""
    return sorted(_mejores(filas, "apto"), key=lambda f: f.titular_desde is None)


def _titular_y_reservas(tarea: Tarea) -> list[str]:
    return [f.modelo for f in aprobados(_filas(tarea))]


def _apto_servido(tarea: Tarea) -> str | None:
    """El titular de ``tarea`` o, si no contesta, el mejor de los aptos."""
    return disponibilidad.primero_servido(_titular_y_reservas(tarea))


def modelo_para(tarea: Tarea, configurado: str) -> str:
    """El modelo con el que hacer ``tarea`` ahora; sin ninguno apto, el configurado."""
    return _apto_servido(tarea) or disponibilidad.modelo_servido(configurado)


def lectores(salvo: Collection[frozenset[str]] = ()) -> tuple[str, str] | None:
    """Los dos modelos que leen por separado, de familias distintas, o ``None``.

    Dos de la misma familia se equivocan juntos, así que no se usan nunca; tampoco
    uno que no haya aprobado. El segundo puede ser lento: esto no lo espera nadie.
    ``salvo`` son las parejas que ya se sabe que juntas no valen.
    """
    segundos = [f.modelo for f in _mejores(_filas("etiquetado"), "apto", "lento")]
    for a in _titular_y_reservas("etiquetado"):
        if disponibilidad.primero_servido([a]) is None:
            continue
        b = disponibilidad.primero_servido(
            m for m in segundos if familia_de(m) != familia_de(a) and frozenset((a, m)) not in salvo
        )
        if b is not None:
            return a, b
    return None


def segundo_lector(tarea: Tarea, primero: str) -> str | None:
    """El mejor modelo apto de otra familia que ``primero``; ``None`` si no hay ninguno.

    Sin él, lo que ``primero`` dejó en duda se descarta: uno de su misma familia
    se equivoca con él, y uno que no ha aprobado no confirma nada (ADR-046).
    """
    return disponibilidad.primero_servido(
        f.modelo
        for f in _mejores(_filas(tarea), "apto")
        if familia_de(f.modelo) != familia_de(primero)
    )


def sin_examinar(tarea: Tarea) -> bool:
    """¿Falta el primer examen de ``tarea``? Entonces no hay lectores que exigir.

    Si la base no contesta no se sabe, y se exigen.
    """
    return _leidas(tarea) == []


def exige_dos_lectores(tarea: Tarea, modelo: str) -> bool:
    """¿Acierta ``modelo`` claramente menos que el mejor titular que tuvo ``tarea``?

    Mira el modelo que va a leer, no solo el titular: si este no contesta lee otro
    apto, que también puede ser peor. Uno sin medir no cuenta: es el configurado, de
    antes del primer examen.
    """
    filas = _filas(tarea)
    referencia = max((f.referencia or 0.0 for f in filas), default=0.0)
    return any(
        f.modelo == modelo and f.estado == "apto" and _claramente_menos(f.medida, referencia)
        for f in filas
    )


def aptos(tarea: Tarea) -> list[str]:
    """Los modelos rápidos de ``tarea``, del que más acierta al que menos.

    Los del etiquetado son también la reserva del chat y los resúmenes, detrás de
    su cadena.
    """
    return [f.modelo for f in _mejores(_filas(tarea), "apto")]
