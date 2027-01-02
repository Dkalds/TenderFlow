"""La prueba que decide para qué sirve un modelo de NVIDIA (ADR-044).

Una batería por tarea, contra datos que no salieron de ninguna IA:

- ``etiquetado``: leer del pliego técnico si el contrato es de informática, con el
  CPV borrado y una cita literal. La respuesta buena la da el CPV.
- ``fichas``: encontrar en el pliego los pesos de los criterios de adjudicación.
  La respuesta buena es la del anuncio oficial, y un peso inventado resta.

Cambiar cómo se puntúa obliga a mover ``services.modelos_llm.PUNTUA_DESDE``.
Todos los modelos contestan los mismos casos.
"""

from __future__ import annotations

import re
import statistics
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Final, Protocol

from db import registros_mantenimiento as registros
from db.repositories import modelos_llm as repo
from db.repositories.documentos import DocumentosRepository, PaginaConCita
from db.repositories.modelos_llm import Estado, Evaluacion, Tarea
from llm.budget import LLMBudgetExceeded
from llm.providers import LLMAuthError, LLMModelUnavailableError
from observability.logging import get_logger
from services import lectura_pliego
from services.rag import fact_sheet
from services.rag.contraste_oficial import TOLERANCIA_PESO
from services.rag.valor_en_cita import escrito
from shared.tender_facts import WeightedCriterion

log = get_logger(__name__)

#: Preguntas seguidas sin respuesta con las que se deja de preguntar.
_MUDAS_SEGUIDAS: Final = 3
#: Parte del examen que puede quedar sin respuesta sin repetirlo.
_PARTE_MUDA: Final = 0.25
#: Con cuántas respuestas se da por buena la velocidad de un modelo.
_CASOS_PARA_LATENCIA: Final = 3


class ModeloMudoError(RuntimeError):
    """El modelo no contesta. Puede ser él o NVIDIA entera, así que no se evalúa."""


@dataclass(frozen=True)
class Caso:
    #: La clase del caso: el mínimo de aciertos se exige en cada una.
    grupo: str
    #: Cuántos aciertos vale; ``probar`` devuelve cuántos consiguió el modelo.
    posibles: int
    probar: Callable[[str], int]


@dataclass(frozen=True)
class Bateria:
    #: Proporción de aciertos que hay que alcanzar en cada grupo.
    minimo: float
    #: Mediana por respuesta a partir de la cual solo vale para lotes.
    lento_s: float
    #: Mediana por respuesta a partir de la cual no vale.
    descarte_s: float
    casos: Callable[[], list[Caso]]


def evaluar(
    modelo: str, tarea: Tarea, casos: Sequence[Caso], *, seguir: Callable[[], bool]
) -> Evaluacion | None:
    """Prueba ``modelo`` y lo clasifica; ``None`` si ``seguir`` dice que no hay tiempo.

    Para en cuanto el resultado no puede cambiar. Un presupuesto agotado o una
    clave rechazada salen como excepción: no dicen nada del modelo.
    """
    bateria = BATERIAS[tarea]
    posibles = {g: sum(c.posibles for c in casos if c.grupo == g) for g in {c.grupo for c in casos}}
    fallos = dict.fromkeys(posibles, 0)
    segundos: list[float] = []
    hechos = probados = seguidas = mudas = 0

    def _resultado(estado: Estado, motivo: str | None) -> Evaluacion:
        return Evaluacion(
            modelo=modelo,
            tarea=tarea,
            estado=estado,
            medida=round(1 - sum(fallos.values()) / probados, 4),
            casos=hechos,
            latencia_s=round(statistics.median(segundos), 1),
            motivo=motivo,
        )

    def _suspenso() -> Evaluacion | None:
        for grupo, cuantos in fallos.items():
            if 1 - cuantos / posibles[grupo] < bateria.minimo:
                return _resultado(
                    "descartado", f"no llega al {bateria.minimo:.0%} de aciertos en «{grupo}»"
                )
        return None

    for hechos, caso in enumerate(casos, start=1):
        if not seguir():
            return None
        aciertos = 0
        empieza = time.monotonic()
        try:
            aciertos = caso.probar(modelo)
        except LLMModelUnavailableError as exc:
            return Evaluacion(modelo, tarea, "descartado", None, hechos, None, str(exc)[:300])
        except (LLMBudgetExceeded, LLMAuthError):
            raise
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:200]
            # El vacío de las fichas también es un ``ValueError``.
            vacia = isinstance(exc, fact_sheet.RespuestaVaciaError)
            if not isinstance(exc, ValueError) or vacia:
                # Vacía, cortada por el tope o rota a mitad: no dice si es él o es
                # NVIDIA, así que la pregunta no cuenta. Demasiadas, y no hay examen.
                log.info("bateria_sin_respuesta", modelo=modelo, tarea=tarea, error=error)
                posibles[caso.grupo] -= caso.posibles
                seguidas += 1
                mudas += 1
                if seguidas >= _MUDAS_SEGUIDAS or mudas > len(casos) * _PARTE_MUDA:
                    raise ModeloMudoError(
                        f"no contesta: {mudas} de {hechos} preguntas ({error})"
                    ) from exc
                continue
            log.info("bateria_respuesta_ilegible", modelo=modelo, tarea=tarea, error=error)
        seguidas = 0
        segundos.append(time.monotonic() - empieza)
        probados += caso.posibles
        fallos[caso.grupo] += caso.posibles - aciertos
        if (
            len(segundos) >= _CASOS_PARA_LATENCIA
            and statistics.median(segundos) > bateria.descarte_s
        ):
            return _resultado("descartado", f"más de {bateria.descarte_s:.0f} s por respuesta")
        if suspenso := _suspenso():
            return suspenso
    if suspenso := _suspenso():
        return suspenso
    lento = statistics.median(segundos) > bateria.lento_s
    return _resultado("lento" if lento else "apto", None)


# ── etiquetado ──────────────────────────────────────────────────────────────

#: ``services/examen_nivel1.py`` se los salta al poner el control a los lectores.
CASOS_POR_CLASE: Final = 20
_MINIMO_POR_CLASE: Final = 12
_TECNICO: Final = frozenset({"technical"})


def _probar_lectura(texto: str, es_ti: bool, modelo: str) -> int:
    return int(lectura_pliego.leer(texto, model=modelo) is es_ti)


def _casos_etiquetado() -> list[Caso]:
    """Las dos clases alternadas, para que un modelo parcial caiga pronto."""
    documentos = DocumentosRepository()
    clases: list[list[Caso]] = []
    for es_ti in (True, False):
        textos = [
            lectura_pliego.texto_del_pliego(
                documentos.list_pages_by_licitacion(id_externo, tipos=_TECNICO)
            )
            for id_externo in repo.casos_lectura(es_ti=es_ti, limite=CASOS_POR_CLASE)
        ]
        clases.append(
            [
                Caso("informática" if es_ti else "ajeno", 1, partial(_probar_lectura, t, es_ti))
                for t in textos
                if t
            ]
        )
    n = min(map(len, clases))
    if n < _MINIMO_POR_CLASE:
        log.error("bateria_sin_casos", tarea="etiquetado", casos=n, minimo=_MINIMO_POR_CLASE)
        return []
    return [caso for par in zip(*clases, strict=False) for caso in par]


# ── fichas ──────────────────────────────────────────────────────────────────

_EXPEDIENTES: Final = 12
_MINIMO_EXPEDIENTES: Final = 6
#: Cuántos se miran para reunirlos: en muchos el pliego no escribe el peso.
_EXPEDIENTES_MIRADOS: Final = 60


class _Criterio(Protocol):
    @property
    def weight_pct(self) -> float | None: ...


def escribe_los_pesos(paginas: Iterable[PaginaConCita], pesos: Iterable[float]) -> bool:
    """¿Aparece cada peso como número en el pliego? Si no, ningún modelo lo encontraría."""
    texto = "\n".join(p["texto"] for p in paginas)
    for peso in pesos:
        entero, _, decimales = f"{peso:.2f}".rstrip("0").partition(".")
        cola = rf"[.,]{decimales}0*" if decimales else r"(?:[.,]0+)?"
        if not re.search(rf"(?<![\d.,]){entero}{cola}(?![\d]|[.,]\d)", texto):
            return False
    return True


def _cruzar[C: _Criterio](
    oficiales: Iterable[float], criterios: Iterable[C]
) -> tuple[list[float], list[tuple[float, C]]]:
    """Los pesos leídos que son del anuncio y los que sobran; cada uno vale una vez."""
    sobran = [(c.weight_pct, c) for c in criterios if c.weight_pct is not None]
    encontrados: list[float] = []
    for peso in oficiales:
        cercano = min(sobran, key=lambda s: abs(s[0] - peso), default=None)
        if cercano is not None and abs(cercano[0] - peso) <= TOLERANCIA_PESO:
            sobran.remove(cercano)
            encontrados.append(cercano[0])
    return encontrados, sobran


def pesos_encontrados(oficiales: Iterable[float], criterios: Iterable[_Criterio]) -> int:
    """Cuántos pesos oficiales están entre los leídos."""
    return len(_cruzar(oficiales, criterios)[0])


def _esta_escrito(peso: float, criterio: WeightedCriterion, paginas: list[PaginaConCita]) -> bool:
    citadas = {(e.documento_id, e.page_number) for e in criterio.evidence}
    suyas = [p for p in paginas if (p["documento_id"], p["page_number"]) in citadas]
    # En letra o con apóstrofo solo se reconoce en la cita.
    return escribe_los_pesos(suyas, [peso]) or escrito("weight_pct", peso, criterio.evidence)


def _pesos_inventados(
    oficiales: list[float], criterios: list[WeightedCriterion], paginas: list[PaginaConCita]
) -> int:
    """Cuántos de los pesos leídos no son de ningún criterio del pliego.

    Faltar en el anuncio no basta: la pregunta pide cada criterio, y el 40 del anuncio
    puede estar en el pliego como 25 y 15. Lo es el que no está en las páginas que cita y,
    de los demás, los que haya que quitar para no repartir más de 100 puntos.
    """
    _, sobran = _cruzar(oficiales, criterios)
    falsos = {id(c) for peso, c in sobran if not _esta_escrito(peso, c, paginas)}
    inventados = len(falsos)
    # Leer un bloque y además todas sus partes tampoco es inventar.
    # shortcut: si falta alguna, las leídas restan; afinarlo si baja la nota de un buen lector.
    encontrados, sobran = _cruzar(
        oficiales, fact_sheet.sin_totales([c for c in criterios if id(c) not in falsos])
    )
    escritos = [peso for peso, _ in sobran]
    puntos = sum(encontrados) + sum(escritos)
    for peso in sorted(escritos, reverse=True):
        if puntos <= 100 + TOLERANCIA_PESO:
            break
        puntos -= peso
        inventados += 1
    return inventados


def _probar_ficha(
    id_externo: str,
    paginas: list[PaginaConCita],
    pesos: list[float],
    pregunta: str | None,
    modelo: str,
) -> int:
    criterios = fact_sheet.extraer_criterios(
        paginas, licitacion_id=id_externo, model=modelo, pregunta=pregunta
    )
    inventados = _pesos_inventados(pesos, criterios, paginas)
    return max(0, pesos_encontrados(pesos, criterios) - inventados)


#: Un expediente del examen: su id, sus páginas y los pesos del anuncio.
_Expediente = tuple[str, list[PaginaConCita], list[float]]


def _expedientes_fichas() -> list[_Expediente]:
    documentos = DocumentosRepository()
    elegidos: list[_Expediente] = []
    for id_externo, pesos in repo.casos_fichas(limite=_EXPEDIENTES_MIRADOS):
        paginas = documentos.list_pages_by_licitacion(id_externo)
        if escribe_los_pesos(paginas, pesos):
            elegidos.append((id_externo, paginas, pesos))
        if len(elegidos) == _EXPEDIENTES:
            return elegidos
    if len(elegidos) < _MINIMO_EXPEDIENTES:
        log.error(
            "bateria_sin_casos", tarea="fichas", casos=len(elegidos), minimo=_MINIMO_EXPEDIENTES
        )
        return []
    return elegidos


def _casos_fichas() -> list[Caso]:
    return [
        Caso("pesos", len(pesos), partial(_probar_ficha, id_externo, paginas, pesos, None))
        for id_externo, paginas, pesos in _expedientes_fichas()
    ]


BATERIAS: Final[dict[Tarea, Bateria]] = {
    "etiquetado": Bateria(minimo=0.85, lento_s=10, descarte_s=80, casos=_casos_etiquetado),
    # Leer un pliego entero lleva minutos: el modelo de hoy tardaba 4,5 en las dos
    # llamadas de una ficha, y aquí se hace una.
    "fichas": Bateria(minimo=0.5, lento_s=240, descarte_s=350, casos=_casos_fichas),
}


def casos_de(tarea: Tarea) -> list[Caso]:
    """Los casos de ``tarea``, o ninguno si no hay bastantes para decidir."""
    return BATERIAS[tarea].casos()


def _examinar_con(
    texto: str | None, expedientes: list[_Expediente], modelo: str, *, seguir: Callable[[], bool]
) -> tuple[Evaluacion | None, dict[str, int]]:
    """El examen de ``modelo`` con esa pregunta y cuántos pesos acertó en cada pliego."""
    aciertos: dict[str, int] = {}

    def _probar(expediente: _Expediente, modelo: str) -> int:
        id_externo, paginas, pesos = expediente
        try:
            aciertos[id_externo] = _probar_ficha(id_externo, paginas, pesos, texto, modelo)
        except fact_sheet.RespuestaVaciaError:
            raise
        except ValueError:
            aciertos[id_externo] = 0  # contestó, y no se entiende
        return aciertos[id_externo]

    casos = [Caso("pesos", len(x[2]), partial(_probar, x)) for x in expedientes]
    return evaluar(modelo, "fichas", casos, seguir=seguir), aciertos


def examinar_pregunta(
    pregunta: fact_sheet.Pregunta, modelo: str, *, seguir: Callable[[], bool]
) -> bool | None:
    """¿Entra ``pregunta``? Tiene que acertar al menos lo mismo que la vigente.

    Las dos las contesta hoy ``modelo``, el titular, sobre los mismos pliegos, y solo
    cuentan los que contestó con ambas: su nota guardada es de otro día y de otros.
    ``None`` si hoy no se pudo saber: sin tiempo o sin casos.
    """
    expedientes = _expedientes_fichas()
    if not expedientes:
        return None
    e, nueva = _examinar_con(pregunta.texto, expedientes, modelo, seguir=seguir)
    if e is None:
        return None
    entra, medida, vigente = False, e.medida, None
    if e.estado != "descartado":
        de_hoy, actual = _examinar_con(None, expedientes, modelo, seguir=seguir)
        comunes = nueva.keys() & actual.keys()
        if de_hoy is None or len(comunes) < _MINIMO_EXPEDIENTES:
            return None
        posibles = sum(len(pesos) for id_externo, _, pesos in expedientes if id_externo in comunes)
        medida, vigente = (round(sum(a[i] for i in comunes) / posibles, 4) for a in (nueva, actual))
        entra = medida >= vigente
    registros.registrar(
        registros.PREGUNTA_FICHAS,
        pregunta.version,
        ok=entra,
        datos={"modelo": modelo, "medida": medida, "vigente": vigente},
    )
    log.warning(
        "pregunta_fichas_examinada",
        version=pregunta.version,
        entra=entra,
        medida=medida,
        vigente=vigente,
        motivo=e.motivo,
    )
    return entra
