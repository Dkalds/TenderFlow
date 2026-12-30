"""Términos del diccionario de tecnologías que se añaden, se apagan y vuelven solos.

Las palabras de serie se juzgan con la muestra que leen dos modelos cada semana
(``services/muestra_tecnologias.py``, :func:`_apagar_y_encender`); lo demás de este
módulo es cómo entran y salen las nuevas.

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
- Tocar lo que puso o retiró una persona: lo impiden los ``WHERE`` de ``guardar_auto``,
  ``apagar`` y ``encender``. Lo que alguien retira o vuelve a poner queda en ``manual``.
- Borrar una palabra de serie: se apaga, se sigue midiendo y puede volver.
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
    Apagado,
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
#: Cada una obliga a volver a puntuar los pliegos donde sale.
MAX_APAGADAS = 5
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


def _corregida(
    cuenta: list[int], acierto_lectores: tuple[float, float]
) -> tuple[float, float, dict[str, object]]:
    """Las dos cotas de la precisión de una palabra, sin el error de los lectores, y su medida.

    Los lectores dejan de ver parte de lo que sí se contrata (el control «nombrada» dice
    cuánta) y eso baja la cuenta de una palabra buena. Cada cota se divide por el extremo de
    esa parte que menos cambia: el bajo para apagar, el alto para encender.
    """
    aciertos, organos = cuenta
    baja, alta = intervalo_wilson(aciertos, organos)
    minimo, maximo = acierto_lectores
    baja, alta = baja / maximo, min(1.0, alta / minimo)
    return (
        baja,
        alta,
        {
            "organos": organos,
            "organos_acierto": aciertos,
            "cota": round(baja, 4),
            "cota_alta": round(alta, 4),
            "acierto_lectores": [round(minimo, 4), round(maximo, 4)],
        },
    )


def _heredar_senal(antes: tuple[dict[str, list[str]], str]) -> None:
    """Tras quitar palabras de los pliegos, vuelve a puntuar solo donde salen.

    Con alguna añadida no hay atajo: puede salir en cualquiera.
    """
    from db.repositories.tecnologia_pliego import TecnologiaPliegoRepository
    from services.tecnologias_diccionario import vigente_sin_automaticos

    ahora = vigente_sin_automaticos()
    ya, quedan = (
        {(t, k.lower()) for t, kws in d.items() for k in kws} for d in (antes[0], ahora[0])
    )
    if antes[1] != ahora[1] and quedan < ya:
        TecnologiaPliegoRepository().heredar_version(
            vieja=antes[1], nueva=ahora[1], quitadas=ya - quedan
        )


def _apagar_y_encender(repo: TecnologiasKeywordsRepository) -> tuple[list[str], list[str]]:
    """Apaga las palabras de serie que fallan y enciende las apagadas que ya no.

    Cada palabra se juzga donde se midió: la que falla en los títulos se apaga en todas
    partes, y la que solo falla en el texto de los pliegos, solo allí. Entre los dos cortes
    no se toca: apagar pide que hasta la cota alta quede por debajo de ``COTA_BAJA``, y
    volver, que la baja llegue. La que se recupera en los títulos y sigue fallando en los
    pliegos vuelve solo a los títulos.
    """
    from services.muestra_tecnologias import ventana
    from services.tecnologias_diccionario import con_apagados
    from shared.audit_events import TECNOLOGIAS_KEYWORD_ADDED, TECNOLOGIAS_KEYWORD_REMOVED

    leido = ventana()
    if not leido.aptos:
        return [], []
    puestas = {(tec, kw.lower()) for tec, kws in con_apagados().items() for kw in kws}
    fuera = repo.apagados()
    ambitos: tuple[tuple[Apagado, dict[str, list[int]]], ...] = (
        ("todo", leido.total.titulo),
        ("pliego", leido.total.pliego),
    )
    malas: list[tuple[float, str, str, Apagado, dict[str, object]]] = []
    encendidas: list[str] = []
    for donde, votos in ambitos:
        for clave, cuenta in votos.items():
            tecnologia, kw = clave.split("|", 1)
            if cuenta[1] < MIN_ORGANOS or (tecnologia, kw) not in puestas:
                continue
            baja, alta, medida = _corregida(cuenta, leido.acierto_lectores)
            estado = fuera.get((tecnologia, kw))
            if estado == donde and baja >= COTA_BAJA:
                medida["regla"] = "auto:precision_recuperada"
                en_pliego = leido.total.pliego.get(clave, [0, 0])
                _, alta_pliego, medida_pliego = _corregida(en_pliego, leido.acierto_lectores)
                if donde == "todo" and en_pliego[1] >= MIN_ORGANOS and alta_pliego < COTA_BAJA:
                    medida["donde"], nota = "pliego", " (solo títulos)"
                    medida_pliego["regla"] = "auto:precision_baja"
                    hecho = repo.apagar(
                        tecnologia=tecnologia, keyword=kw, donde="pliego", medida=medida_pliego
                    )
                else:
                    nota = ""
                    hecho = repo.encender(tecnologia=tecnologia, keyword=kw, medida=medida)
                if hecho:
                    _registrar(TECNOLOGIAS_KEYWORD_ADDED, tecnologia, kw, medida)
                    encendidas.append(f"{tecnologia}:{kw}{nota}")
            elif estado not in (donde, "todo") and alta < COTA_BAJA:
                medida["regla"] = "auto:precision_baja"
                malas.append((alta, tecnologia, kw, donde, medida))
    apagadas: list[str] = []
    hechas: set[tuple[str, str]] = set()
    # Las que más fallan primero; a igualdad, la que lo hace en los títulos.
    for _, tecnologia, kw, donde, medida in sorted(malas, key=lambda m: (m[0], m[3] == "pliego")):
        if len(apagadas) >= MAX_APAGADAS:
            break  # las demás, la semana que viene
        if (tecnologia, kw) in hechas:
            continue
        if repo.apagar(tecnologia=tecnologia, keyword=kw, donde=donde, medida=medida):
            _registrar(TECNOLOGIAS_KEYWORD_REMOVED, tecnologia, kw, {**medida, "donde": donde})
            hechas.add((tecnologia, kw))
            apagadas.append(f"{tecnologia}:{kw} ({donde})")
    return apagadas, encendidas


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
    #: Palabras de serie, con dónde: ``MICROSOFT:word (pliego)``. Una encendida que en los
    #: pliegos sigue fallando lleva ``(solo títulos)``.
    apagadas: list[str]
    encendidas: list[str]
    descartados: int
    cortado_por_tiempo: bool


def ejecutar(*, presupuesto_s: float = 45.0) -> ResumenPasada:
    """Una pasada: retira o apaga lo que falla, devuelve lo que mejoró y añade lo que pasa."""
    from observability.ops_events import record_event
    from services.tecnologias_diccionario import invalidar, vigente, vigente_sin_automaticos

    limite = time.monotonic() + presupuesto_s
    repo = TecnologiasKeywordsRepository()
    vigente(forzar=True)
    en_pliegos = vigente_sin_automaticos()
    titulos = repo.titulos_etiquetados()
    corpus = _Corpus(titulos)
    retirados = _retirar_los_que_bajaron(repo, corpus)
    apagadas, encendidas = _apagar_y_encender(repo)
    altas, descartes = _proponer(repo, corpus, limite)
    cambios = len(altas) + len(retirados) + len(apagadas) + len(encendidas)
    if cambios:
        invalidar()
        _heredar_senal(en_pliegos)
    resumen: ResumenPasada = {
        "titulos": len(titulos),
        "altas": altas,
        "retirados": retirados,
        "apagadas": apagadas,
        "encendidas": encendidas,
        "descartados": descartes,
        "cortado_por_tiempo": time.monotonic() >= limite,
    }
    record_event(
        "tecnologias_auto",
        value=float(cambios),
        detail=json.dumps(resumen, ensure_ascii=False),
    )
    log.info("tecnologias_auto_pasada", **resumen)
    return resumen
