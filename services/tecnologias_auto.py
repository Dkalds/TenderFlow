"""Términos del diccionario de tecnologías que se añaden y se retiran solos.

El etiquetado diario lee ~200 anuncios y nombra tecnologías que ninguna palabra
del diccionario vio. De ahí salen los candidatos: secuencias de una a tres
palabras del título, repetidas en esos anuncios. Cada una se mide contra **todos**
los títulos leídos y solo entra si reproduce la lectura (la de una persona si la
hay; si no, la del LLM). No llama al LLM.

Se cuenta por **órgano**, no por título: un organismo que repite treinta veces
la misma plantilla hacía pasar por término lo que era su forma de escribir. Un
órgano acierta si aciertan todos sus títulos.

Qué no puede hacer
------------------
- Tocar una fila de la semilla o de una persona: lo impide el ``WHERE`` de
  ``guardar_auto``. Retirar a mano un término automático lo deja en ``manual`` y
  no se vuelve a proponer.
- Sustituir a la semilla: se suma a lo que mande (``tecnologias_diccionario``).
- Meter avisos que el CPV contradice ni etiquetar por el texto del pliego: la
  precisión se midió en títulos de anuncios ya admitidos
  (``tecnologias_diccionario.sin_automaticos``).
"""

from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import TypedDict

from config.keywords import (
    KEYWORDS_DE_TRAMITACION,
    TECH_LABELS,
    es_ambigua,
    patron_de_keyword,
    plegar,
)
from db.repositories.tecnologias_keywords import (
    ORIGEN_AUTO,
    TecnologiasKeywordsRepository,
    TituloEtiquetado,
)
from observability.logging import get_logger
from services.direccion import intervalo_wilson
from shared.palabras_clave import FTS5_STOPWORDS

log = get_logger(__name__)

#: Cota inferior del IC95 para entrar. Las palabras puestas a mano aciertan un
#: 84 % de media contra la misma lectura (medido el 2026-12-26): 0,80 asegura con
#: un 97,5 % de confianza que la nueva no baja el nivel de forma apreciable.
COTA_ALTA = 0.80
#: Por debajo se retira. El hueco evita que un término entre y salga cada semana.
COTA_BAJA = 0.70
#: 16 de 16 es el primer pleno cuya cota pasa de 0,80.
MIN_ORGANOS = 16
#: Títulos acertados que hoy nadie ve: con menos, el término no aporta.
MIN_NUEVOS = 5
#: Expedientes sin tecnología que tocaría en 90 días (de ~9.000, el 2026-12-26).
MAX_VOLUMEN = 300
#: Cada cambio cambia el ``filter_version`` de lo que se ingiere: pocos y juntos.
MAX_ALTAS = 5
MAX_DESCARTES = 50
#: Un candidato por debajo no es una propuesta, es una palabra corriente.
_MIN_PRECISION_PROPUESTA = 0.6

_TOKEN = re.compile(r"[a-z0-9](?:[a-z0-9+#./-]*[a-z0-9+#])?")
_CORTE = re.compile(r"[,;:()\[\]«»“”\"]|\.\s|\s[-\u2013]\s")
_VACIAS = frozenset(plegar(p) for p in FTS5_STOPWORDS) | frozenset(
    # Catalán, gallego y euskera: el corpus los trae y la lista es de castellano.
    [
        *("i", "d", "l", "s", "e", "per", "amb", "dels", "les", "els", "pel"),
        *("da", "do", "das", "dos", "na", "no", "nas", "nos", "eta"),
    ]
)


@dataclass(frozen=True)
class Medida:
    """Con qué cifras se decidió un término. Es lo que guarda ``medida``."""

    organos: int
    organos_acierto: int
    titulos: int
    titulos_nuevos: int
    precision: float
    cota: float
    volumen_90d: int | None = None


def _plegado(texto: str) -> str:
    return plegar(texto).casefold()


def _ngramas(plegado: str) -> set[str]:
    """Secuencias de 1 a 3 palabras, sin cruzar puntuación ni empezar en vacía."""
    salida: set[str] = set()
    for tramo in _CORTE.split(plegado):
        tokens = _TOKEN.findall(tramo)
        for i in range(len(tokens)):
            for j in range(i + 1, min(i + 3, len(tokens)) + 1):
                trozo = tokens[i:j]
                if trozo[0] in _VACIAS or trozo[-1] in _VACIAS:
                    continue
                if not all(re.search(r"[a-z]", t) for t in (trozo[0], trozo[-1])):
                    continue  # años, números de expediente
                gram = " ".join(trozo)
                if len(gram) >= 3:
                    salida.add(gram)
    return salida


class _Corpus:
    """Los títulos leídos, con lo que el diccionario vigente ya ve en cada uno."""

    def __init__(self, titulos: Iterable[TituloEtiquetado]) -> None:
        from services.tecnologias_diccionario import matches_technology

        self.filas = [
            (
                t["titulo"],
                _plegado(t["titulo"]),
                t["organo"],
                frozenset(t["familias"]),
                frozenset(matches_technology(t["titulo"])[1]),
            )
            for t in titulos
        ]

    def candidatos(self) -> dict[str, set[str]]:
        """``{tecnologia: ngramas}`` con soporte y una precisión que merezca medirse."""
        organos: dict[str, set[str]] = defaultdict(set)
        por_tec: dict[tuple[str, str], set[str]] = defaultdict(set)
        nuevos: dict[tuple[str, str], int] = defaultdict(int)
        for _titulo, plegado, organo, familias, vistas in self.filas:
            for gram in _ngramas(plegado):
                organos[gram].add(organo)
                for tec in familias:
                    por_tec[tec, gram].add(organo)
                    nuevos[tec, gram] += tec not in vistas
        salida: dict[str, set[str]] = defaultdict(set)
        for (tec, gram), aciertos in por_tec.items():
            if (
                len(organos[gram]) >= MIN_ORGANOS
                and nuevos[tec, gram] >= MIN_NUEVOS
                and len(aciertos) / len(organos[gram]) >= _MIN_PRECISION_PROPUESTA
            ):
                salida[tec].add(gram)
        return salida

    def medir(self, tecnologia: str, keyword: str) -> tuple[Medida, set[int]]:
        """La medida del término, casado como en la ingesta, y sus títulos nuevos."""
        patron = patron_de_keyword(keyword)
        ancla = _plegado(keyword).split()[0]
        organos: dict[str, bool] = {}
        titulos, nuevos = 0, set()
        for i, (titulo, plegado, organo, familias, vistas) in enumerate(self.filas):
            if ancla not in plegado or not patron.search(titulo):
                continue
            titulos += 1
            acierta = tecnologia in familias
            organos[organo] = organos.get(organo, True) and acierta
            if acierta and tecnologia not in vistas:
                nuevos.add(i)
        n, aciertos = len(organos), sum(organos.values())
        medida = Medida(
            organos=n,
            organos_acierto=aciertos,
            titulos=titulos,
            titulos_nuevos=len(nuevos),
            precision=round(aciertos / n, 4) if n else 0.0,
            cota=round(intervalo_wilson(aciertos, n)[0], 4),
        )
        return medida, nuevos


def _registrar(evento: str, tecnologia: str, keyword: str, medida: dict[str, object]) -> None:
    """Un evento por término: son como mucho ``MAX_ALTAS`` a la semana."""
    from services.auditoria_automatica import EventoAutomatico, registrar

    registrar(
        [
            EventoAutomatico(
                event_type=evento,
                regla=str(medida["regla"]).removeprefix("auto:"),
                resource=f"tecnologia:{tecnologia}",
                detail={"keyword": keyword, **medida},
            )
        ]
    )


def _retirar_los_que_bajaron(repo: TecnologiasKeywordsRepository, corpus: _Corpus) -> list[str]:
    from shared.audit_events import TECNOLOGIAS_KEYWORD_REMOVED

    retirados: list[str] = []
    for tecnologia, keywords in repo.terminos_automaticos().items():
        for kw in keywords:
            medida, _ = corpus.medir(tecnologia, kw)
            # Con menos soporte del que hizo falta para entrar no se sabe nada nuevo.
            if medida.organos < MIN_ORGANOS or medida.cota >= COTA_BAJA:
                continue
            detalle = {"decision": "retirado", "regla": "auto:precision_baja", **asdict(medida)}
            if repo.guardar_auto(tecnologia=tecnologia, keyword=kw, activa=False, medida=detalle):
                _registrar(TECNOLOGIAS_KEYWORD_REMOVED, tecnologia, kw, detalle)
                retirados.append(f"{tecnologia}:{kw}")
    return retirados


def _proponer(
    repo: TecnologiasKeywordsRepository, corpus: _Corpus, limite: float
) -> tuple[list[str], int]:
    """Aplica los candidatos que pasan y deja escritos los que no."""
    from services.tecnologias_diccionario import semilla
    from shared.audit_events import TECNOLOGIAS_KEYWORD_ADDED

    decisiones = repo.decisiones()
    cerradas = {
        (d["tecnologia"], _plegado(d["keyword"]))
        for d in decisiones
        if d["origen"] != ORIGEN_AUTO or d["activa"]
    } | {(tec, _plegado(kw)) for tec, kws in semilla().items() for kw in kws}
    # Lo que retiró una persona tampoco vuelve dentro de una frase más larga.
    retiradas = [
        (d["tecnologia"], f" {_plegado(d['keyword'])} ")
        for d in decisiones
        if d["origen"] != ORIGEN_AUTO and not d["activa"]
    ]

    medidos: list[tuple[Medida, set[int], str, str]] = []
    for tecnologia, gramas in corpus.candidatos().items():
        if tecnologia not in TECH_LABELS:
            continue
        for gram in gramas:
            if (
                (tecnologia, gram) in cerradas
                or any(tec == tecnologia and r in f" {gram} " for tec, r in retiradas)
                or es_ambigua(gram)
                or gram in KEYWORDS_DE_TRAMITACION
                or time.monotonic() >= limite
            ):
                continue
            medida, nuevos = corpus.medir(tecnologia, gram)
            medidos.append((medida, nuevos, tecnologia, gram))
    # El que más títulos nuevos trae va primero; a igualdad, el más corto.
    medidos.sort(key=lambda m: (-m[0].titulos_nuevos, len(m[3]), m[2], m[3]))

    altas: list[str] = []
    descartes = 0
    cubiertos: dict[str, set[int]] = defaultdict(set)
    decididos: set[tuple[str, frozenset[int], Medida]] = set()
    for medida, nuevos, tecnologia, kw in medidos:
        if len(nuevos - cubiertos[tecnologia]) < MIN_NUEVOS:
            continue  # «licencias microsoft» después de «microsoft» no añade nada
        # Una frase que casa justo lo mismo que otra más corta ya está decidida.
        clave = (tecnologia, frozenset(nuevos), medida)
        if clave in decididos:
            continue
        decididos.add(clave)
        motivo = None
        if medida.cota < COTA_ALTA or medida.organos < MIN_ORGANOS:
            motivo = "auto:precision_insuficiente"
        else:
            volumen = int(repo.impacto(kw)["expedientes_nuevos"])
            medida = Medida(**{**asdict(medida), "volumen_90d": volumen})
            if volumen > MAX_VOLUMEN:
                motivo = "auto:volumen_excesivo"
            elif len(altas) >= MAX_ALTAS:
                continue  # la semana que viene
        if motivo is not None:
            if descartes < MAX_DESCARTES:
                detalle = {"decision": "descartado", "regla": motivo, **asdict(medida)}
                repo.guardar_auto(tecnologia=tecnologia, keyword=kw, activa=False, medida=detalle)
                descartes += 1
            continue
        detalle = {"decision": "aplicado", "regla": "auto:cota_wilson", **asdict(medida)}
        if repo.guardar_auto(tecnologia=tecnologia, keyword=kw, activa=True, medida=detalle):
            _registrar(TECNOLOGIAS_KEYWORD_ADDED, tecnologia, kw, detalle)
            cubiertos[tecnologia] |= nuevos
            altas.append(f"{tecnologia}:{kw}")
    return altas, descartes


class ResumenPasada(TypedDict):
    """Lo que hizo una pasada; es el ``detail`` del evento ``tecnologias_auto``."""

    titulos: int
    altas: list[str]
    retirados: list[str]
    descartados: int
    cortado_por_tiempo: bool


def ejecutar(*, presupuesto_s: float = 45.0) -> ResumenPasada:
    """Una pasada: retira lo que bajó, añade lo que pasa y anota el resto."""
    from observability.ops_events import record_event
    from services.tecnologias_diccionario import invalidar, vigente

    limite = time.monotonic() + presupuesto_s
    repo = TecnologiasKeywordsRepository()
    vigente(forzar=True)
    titulos = repo.titulos_etiquetados()
    corpus = _Corpus(titulos)
    retirados = _retirar_los_que_bajaron(repo, corpus)
    altas, descartes = _proponer(repo, corpus, limite)
    if altas or retirados:
        invalidar()
    resumen: ResumenPasada = {
        "titulos": len(titulos),
        "altas": altas,
        "retirados": retirados,
        "descartados": descartes,
        "cortado_por_tiempo": time.monotonic() >= limite,
    }
    record_event(
        "tecnologias_auto",
        value=float(len(altas) + len(retirados)),
        detail=json.dumps(resumen, ensure_ascii=False),
    )
    log.info("tecnologias_auto_pasada", **resumen)
    return resumen
