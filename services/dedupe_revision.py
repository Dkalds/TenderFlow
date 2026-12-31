"""Resuelve sola la cola de duplicados dudosos (ADR-026).

Los detectores de ``services/dedupe.py`` dejan ``pending`` el par que su clave no
basta para confirmar, y hasta el 2026-12-26 lo decidía una persona: 1.365 en cola
y cuatro decididos en total. Aquí se decide con lo que las dos filas publican.

**La asimetría.** Confirmar de más esconde una licitación de listados y métricas;
separar de más la enseña dos veces. Por eso hacen falta dos señales
independientes y ninguna contradicción para confirmar, y sin evidencia se separa.

**La clave no cuenta como señal**, porque ya la comparten todos los pares de la
cola. Hay dos: la del expediente (órgano + expediente) y la de la republicación
(órgano + CPV4 + mes + título). El órgano de las dos es su **nombre**, que se repite
(«Alcaldía», «Junta de Gobierno»), y el número del expediente lo pone cada órgano.
Por eso, con la clave del expediente, una de las señales tiene que ser del contrato:
el título, el importe, la fecha límite o el adjudicatario. En la segunda, dentro de
una misma fuente ni el CPV completo ni el día de publicación dicen nada: 568 de los
909 pares PSCP↔PSCP se publicaron el mismo día con importes distintos. Entre fuentes
distintas sí: son dos plataformas que publican lo mismo a la vez.

**Corre dos veces por pasada**: tras el dedupe de cada conector, para que un contrato
que acaba de llegar por dos fuentes no se cuente doble hasta el cierre, y en el paso
``duplicados_revision`` del cierre, que recoge lo que dejan los demás detectores.

**No se esconde la única adjudicación.** Si solo la duplicada está adjudicada, el
par se queda ``pending``, anotado como ``auto:adjudicada_solo_la_duplicada``: fuera
de los listados y dentro de las métricas. Se vuelve a mirar cuando la fuente trae
otra vez alguna de las dos filas.

**Medido el 2026-12-26 sobre producción**, con la gemela SQL de esta regla:

- Los 1.365 pendientes: unos 290 pasan de dos señales (de ellos, una veintena espera
  a que la canónica traiga la adjudicación) y unos 1.070 se separan. De los 909
  PSCP↔PSCP, 908 llevan ``codi_expedient`` distintos en las dos filas (contratos
  menores, facturas mensuales, expedientes ``-1``/``-2``) y uno el mismo, con tres
  señales. De los 271 PSCP↔agregadas, 269 tienen de dos a seis señales. Los 15
  agregadas↔agregadas son lotes de un expediente con el mismo precio. De los 143
  TED↔TED, 60 no tienen ninguna señal, 30 una sola y 42 una contradicción. De los
  19 PLACSP↔PLACSP, 17 llevan expedientes distintos (lotes, encargos de un sistema
  dinámico) y dos el mismo, con el mismo importe. De los 8 TED↔PLACSP o agregadas,
  6 se confirman, uno tiene otro importe y otro solo comparte el CPV.
- 41 de los pendientes tienen adjudicada solo la fila que se escondería. De los 23
  que son PSCP↔agregadas, 21 comparten expediente: esos se quedan ``pending``.
- 2.500 de los 5.798 confirmados: 600 PSCP↔agregadas, sin ninguna contradicción y
  con dos señales o más en los 600 (tres o más en 595). En el 7 % el importe
  difiere porque la fila de PSCP trae solo un lote: por eso un importe distinto
  **no** contradice a un par que comparte expediente.

Cada decisión queda como ``resolved_by = 'auto:<regla>'`` y se revisa cuando
alguna de las dos filas se vuelve a leer. Una persona puede cambiarla desde la
consola, y desde entonces manda ella. Se apaga con ``DEDUPE_REVISION_BUDGET_S=0``.
"""

from __future__ import annotations

import re
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from db.repositories import dedupe_revision as repo
from db.repositories.base import PREFIJO_AUTO
from observability.logging import get_logger
from observability.runtime_metrics import dedupe_marked_total
from shared.estados import ESTADOS_CERRADOS, ESTADOS_PRE_LICITACION
from shared.identidad_placsp import (
    PREFIJOS_ACOTADOS_POR_ORGANO,
    descomponer_clave_placsp,
    es_fuente_placsp,
    expediente_comparable,
    expediente_natural,
    expediente_sin_codigo_entidad,
)
from shared.normalization import (
    clasificar_nif,
    nif_de_relleno,
    normalize_company,
    normalize_nif,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from db.repositories.dedupe_revision import AdjudicatarioDelPar, LadoDelPar

log = get_logger(__name__)

#: Dos importes son el mismo si difieren en un euro o en el 0,1 %: los redondeos
#: de cada plataforma.
_TOLERANCIA_ABSOLUTA = 1.0
_TOLERANCIA_RELATIVA = 0.001

#: Y son distintos a partir del 5 %. Entre medias no dicen nada en ningún sentido.
_DIFERENCIA_CLARA = 0.05

#: Señales independientes que hacen falta para confirmar.
SENALES_MINIMAS = 2

#: Las que hablan del contrato y no del comprador. Con la clave del expediente hace
#: falta una: dos órganos con el mismo nombre numeran igual y compran lo mismo.
SENALES_DEL_CONTRATO = frozenset({"titulo", "importe", "fecha_limite", "adjudicatario"})

#: Pares por lote. Cada uno son dos filas por clave primaria y sus adjudicaciones.
_LOTE = 500

#: ``organo|cpv4|YYYY-MM|titulo`` frente a ``organo|expediente|cpv4``: las dos claves de
#: ``services.dedupe`` (``republicacion_key`` y ``match_key``).
_CLAVE_DE_REPUBLICACION = re.compile(r"^[^|]*\|[^|]*\|(\d{4}-\d{2})?\|")

#: ``pscp:{uuid}`` sin ``codi_expedient``: el id es la ficha, no el expediente.
_SOLO_FICHA = re.compile(r"^[0-9a-f-]{36}$")

#: ``pending`` es «es el mismo, pero esconderlo aún borraría una adjudicación».
Estado = Literal["confirmed", "rejected", "pending"]


@dataclass(frozen=True, slots=True)
class Decision:
    """Lo que la regla dice de un par y por qué."""

    estado: Estado
    #: La contradicción, ``sin_evidencia`` o las señales que lo confirman.
    regla: str
    senales: tuple[str, ...] = ()


@dataclass(slots=True)
class ResumenRevision:
    """Qué hizo una pasada de :func:`resolver_cola`."""

    evaluados: int = 0
    aplicados: int = 0
    por_regla: Counter[str] = field(default_factory=Counter)
    agotado_por_tiempo: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "evaluados": self.evaluados,
            "aplicados": self.aplicados,
            "por_regla": dict(self.por_regla),
            "agotado_por_tiempo": self.agotado_por_tiempo,
        }


def _igual(a: float, b: float) -> bool:
    return abs(a - b) <= max(_TOLERANCIA_ABSOLUTA, _TOLERANCIA_RELATIVA * max(a, b))


def _muy_distinto(a: float, b: float) -> bool:
    return abs(a - b) > _DIFERENCIA_CLARA * max(a, b)


def _positivo(valor: float | None) -> float | None:
    return valor if valor is not None and valor > 0 else None


def _expediente(fila: LadoDelPar) -> str | None:
    """El expediente de la fila, comparable entre fuentes; ``None`` si su id no lo dice.

    TED acuña un número por anuncio y los RSS regionales una carpeta del portal:
    comparar eso daría dos expedientes distintos para el mismo contrato.
    """
    fuente = fila["fuente"]
    if not (es_fuente_placsp(fuente) or fuente in PREFIJOS_ACOTADOS_POR_ORGANO or fuente == "pscp"):
        return None
    natural = expediente_natural(fila["id_externo"])
    if not natural or _SOLO_FICHA.match(natural):
        return None
    return expediente_comparable(natural)


def _es_el_mismo_expediente(a: str, b: str) -> bool:
    """Iguales, o uno es el otro con el ``NNNN_`` de entidad que antepone la agregada.

    Solo se quita de un lado a la vez: ``25_07_L1`` y ``26_07_L1`` son dos
    expedientes, y sin prefijo los dos serían ``07_L1``.
    """
    return a == b or expediente_sin_codigo_entidad(a) == b or expediente_sin_codigo_entidad(b) == a


def _comparar_importes(a: LadoDelPar, b: LadoDelPar) -> tuple[bool, bool]:
    """``(alguno igual, alguno muy distinto)`` entre los importes de la misma base (ADR-032).

    Con la base sin declarar en alguna de las dos, un importe igual vale —con y
    sin IVA no coinciden— pero uno distinto no contradice.
    """
    igual = distinto = False
    importes = _positivo(a["importe"]), _positivo(b["importe"])
    if importes[0] is not None and importes[1] is not None:
        tipos = {t for t in (a["importe_tipo"], b["importe_tipo"]) if t and t != "desconocido"}
        declaradas = all(t and t != "desconocido" for t in (a["importe_tipo"], b["importe_tipo"]))
        if len(tipos) <= 1:
            igual = _igual(importes[0], importes[1])
            distinto = declaradas and _muy_distinto(importes[0], importes[1])
    estimados = _positivo(a["valor_estimado"]), _positivo(b["valor_estimado"])
    if estimados[0] is not None and estimados[1] is not None:
        igual = igual or _igual(estimados[0], estimados[1])
        distinto = distinto or _muy_distinto(estimados[0], estimados[1])
    return igual, distinto and not igual


def _nif(adj: AdjudicatarioDelPar) -> str | None:
    """El NIF si identifica a alguien: ni enmascarado, ni de relleno, ni mal tecleado."""
    if nif_de_relleno(adj["nif"]) or clasificar_nif(adj["nif"]) == "invalido":
        return None
    return normalize_nif(adj["nif"])


def _claves(adj: AdjudicatarioDelPar) -> set[str]:
    claves = {f"nif:{nif}"} if (nif := _nif(adj)) else set()
    if adj["empresa_id"] is not None:
        claves.add(f"empresa:{adj['empresa_id']}")
    if nombre := normalize_company(adj["nombre"]):
        claves.add(f"nombre:{nombre}")
    return claves


def _mismos_adjudicatarios(
    a: Sequence[AdjudicatarioDelPar], b: Sequence[AdjudicatarioDelPar], *, basta_uno: bool
) -> bool:
    """Comparten adjudicatario; sin *basta_uno*, tienen que ser exactamente los mismos.

    Fuera de un mismo expediente uno en común no dice nada: los lotes de un
    acuerdo marco repiten empresas.
    """
    lados = [_claves(x) for x in a], [_claves(x) for x in b]
    if not lados[0] or not lados[1]:
        return False
    casan = [
        any(uno & otro for otro in lados[1 - i]) for i, lado in enumerate(lados) for uno in lado
    ]
    return any(casan) if basta_uno else all(casan)


def _adjudicatarios_distintos(
    a: Sequence[AdjudicatarioDelPar], b: Sequence[AdjudicatarioDelPar]
) -> bool:
    """Las dos adjudicadas, con NIF en todas las adjudicaciones y ninguno en común."""
    nifs = [_nif(x) for x in a], [_nif(x) for x in b]
    if not nifs[0] or not nifs[1] or None in nifs[0] or None in nifs[1]:
        return False
    return not set(nifs[0]) & set(nifs[1])


def _importes_adjudicados_distintos(
    a: Sequence[AdjudicatarioDelPar], b: Sequence[AdjudicatarioDelPar]
) -> bool:
    totales = [sum(_positivo(x["importe"]) or 0.0 for x in lado) for lado in (a, b)]
    return min(totales) > 0 and _muy_distinto(totales[0], totales[1])


def _dia(valor: str | None) -> str | None:
    return (valor or "")[:10] or None


def _misma_fuente(a: LadoDelPar, b: LadoDelPar) -> bool:
    """PLACSP cuenta como una sola, con sus dos etiquetas (``placsp`` y ``bulk_YYYYMM``)."""
    return a["fuente"] == b["fuente"] or (
        es_fuente_placsp(a["fuente"]) and es_fuente_placsp(b["fuente"])
    )


def _organos_placsp_distintos(a: LadoDelPar, b: LadoDelPar) -> bool:
    """Las dos son de PLACSP y su clave lleva identificadores de órgano distintos (ADR-038).

    Las agregadas no entran: identifican al órgano con otro código (``ID_OC_PLAT``).
    """
    if not (es_fuente_placsp(a["fuente"]) and es_fuente_placsp(b["fuente"])):
        return False
    claves = descomponer_clave_placsp(a["id_externo"]), descomponer_clave_placsp(b["id_externo"])
    return claves[0] is not None and claves[1] is not None and claves[0].organo != claves[1].organo


def _relanza(a: LadoDelPar, b: LadoDelPar) -> bool:
    """*b* sigue abierta y se publicó después que *a*, ya cerrada, en la misma fuente.

    Entre fuentes no vale: la copia trae su propia fecha y un estado que no
    siempre se refresca. Ver ``services.dedupe._relanza_una_cerrada``.
    """
    dias = _dia(a["fecha_publicacion"]), _dia(b["fecha_publicacion"])
    return (
        _misma_fuente(a, b)
        and a["estado"] in ESTADOS_CERRADOS
        and b["estado"] is not None
        and b["estado"] not in (*ESTADOS_CERRADOS, *ESTADOS_PRE_LICITACION)
        and dias[0] is not None
        and dias[1] is not None
        and dias[1] > dias[0]
    )


def _cpvs(fila: LadoDelPar) -> set[str]:
    """Los CPV de ocho cifras de la fila; los genéricos cortos no identifican nada."""
    return set(re.findall(r"\d{8}", fila["cpv"] or ""))


def _titulo(fila: LadoDelPar) -> str:
    return " ".join((fila["titulo"] or "").lower().split())


def _es_de_republicacion(clave_match: str, *par: LadoDelPar) -> bool:
    """La clave es la de la republicación y no la del expediente de una de las dos filas.

    El expediente va tal como lo escribe la fuente, con sus ``|`` si los trae: se compara
    entero, sin el órgano de delante ni el CPV4 de detrás.
    """
    expediente = clave_match.partition("|")[2].rpartition("|")[0]
    if expediente in {expediente_natural(fila["id_externo"]) for fila in par}:
        return False
    return _CLAVE_DE_REPUBLICACION.match(clave_match) is not None


def decidir(
    duplicada: LadoDelPar,
    canonica: LadoDelPar,
    *,
    clave_match: str,
    adj_duplicada: Sequence[AdjudicatarioDelPar] = (),
    adj_canonica: Sequence[AdjudicatarioDelPar] = (),
    canonica_sin_sustancia: bool = False,
) -> Decision:
    """La decisión de un par. Pura: solo mira lo que se le pasa.

    Primero las contradicciones, que descartan por muchas señales que haya; luego
    las señales; y si no llegan a :data:`SENALES_MINIMAS`, o con la clave del
    expediente ninguna es de :data:`SENALES_DEL_CONTRATO`, ``sin_evidencia``.
    """
    por_republicacion = _es_de_republicacion(clave_match, duplicada, canonica)
    exp_dup, exp_can = _expediente(duplicada), _expediente(canonica)
    mismo_expediente = False
    if exp_dup is not None and exp_can is not None:
        mismo_expediente = _es_el_mismo_expediente(exp_dup, exp_can)
        # El número lo pone cada órgano: el mismo en dos órganos son dos expedientes.
        if not mismo_expediente or _organos_placsp_distintos(duplicada, canonica):
            return Decision("rejected", "expediente_distinto")
    importe_igual, importe_distinto = _comparar_importes(duplicada, canonica)
    if _adjudicatarios_distintos(adj_duplicada, adj_canonica):
        return Decision("rejected", "adjudicatario_distinto")
    if not mismo_expediente:
        # Con el mismo expediente un importe distinto es que una de las dos
        # fuentes solo trae un lote, y un estado distinto, que va por detrás.
        if importe_distinto:
            return Decision("rejected", "importe_distinto")
        if _importes_adjudicados_distintos(adj_duplicada, adj_canonica):
            return Decision("rejected", "importe_adjudicado_distinto")
        if _relanza(duplicada, canonica) or _relanza(canonica, duplicada):
            return Decision("rejected", "relanzamiento")
    if canonica_sin_sustancia:
        return Decision("rejected", "canonica_no_publicable")

    limite = _dia(duplicada["fecha_limite"])
    comprobadas = {
        "expediente": por_republicacion and mismo_expediente,
        "importe": importe_igual,
        "adjudicatario": _mismos_adjudicatarios(
            adj_duplicada, adj_canonica, basta_uno=mismo_expediente
        ),
        "fecha_limite": limite is not None and limite == _dia(canonica["fecha_limite"]),
    }
    if not por_republicacion or not _misma_fuente(duplicada, canonica):
        publicada = _dia(duplicada["fecha_publicacion"])
        comprobadas |= {
            "titulo": not por_republicacion
            and bool(_titulo(duplicada))
            and _titulo(duplicada) == _titulo(canonica),
            "cpv": bool(_cpvs(duplicada) & _cpvs(canonica)),
            "fecha_publicacion": publicada is not None
            and publicada == _dia(canonica["fecha_publicacion"]),
        }
    senales = tuple(nombre for nombre, se_cumple in comprobadas.items() if se_cumple)
    identificado = por_republicacion or not SENALES_DEL_CONTRATO.isdisjoint(senales)
    if len(senales) >= SENALES_MINIMAS and identificado:
        if adj_duplicada and not adj_canonica:
            # `confirmed` sacaría la adjudicación de las métricas y nada la
            # traslada a la canónica, cuya fuente todavía no la publica.
            return Decision("pending", "adjudicada_solo_la_duplicada", senales)
        return Decision("confirmed", "+".join(senales), senales)
    return Decision("rejected", "sin_evidencia", senales)


def resolver_cola(
    *, presupuesto_s: float, reloj: Callable[[], float] = time.monotonic
) -> ResumenRevision:
    """Decide los pares pendientes y los que cambiaron, por lotes y con tope de reloj.

    Idempotente: lo que esta pasada no alcanza lo recoge la siguiente.

    shortcut: la marca es una por fila, así que una republicación rechazada contra
    la canónica de su grupo no se compara con el resto del grupo; subirlo a comparar
    el grupo entero si se ven repetidos en el listado con ``auto:sin_evidencia``. Con
    la clave del expediente elige antes ``services.dedupe._mejores_pares``.
    """
    inicio = reloj()
    resumen = ResumenRevision()
    while True:
        if reloj() - inicio > presupuesto_s:
            resumen.agotado_por_tiempo = True
            break
        pares = repo.pares_por_decidir(_LOTE)
        if not pares:
            break
        adjudicatarios = repo.adjudicatarios_de(
            [lado["id_externo"] for par in pares for lado in (par["duplicada"], par["canonica"])]
        )
        decisiones: list[tuple[str, str, str, str]] = []
        for par in pares:
            dup, can = par["duplicada"], par["canonica"]
            decision = decidir(
                dup,
                can,
                clave_match=par["clave_match"],
                adj_duplicada=adjudicatarios.get(dup["id_externo"], ()),
                adj_canonica=adjudicatarios.get(can["id_externo"], ()),
                canonica_sin_sustancia=par["canonica_sin_sustancia"],
            )
            resumen.por_regla[f"{decision.estado}:{decision.regla}"] += 1
            if par["sin_decidir"] and decision.estado == "confirmed":
                # La alerta de ráfaga cuenta confirmados nuevos, no los que se releen.
                source_pair = "|".join(sorted((str(dup["fuente"]), str(can["fuente"]))))
                dedupe_marked_total.labels(source_pair=source_pair, status="confirmed").inc()
            decisiones.append(
                (
                    dup["id_externo"],
                    can["id_externo"],
                    decision.estado,
                    f"{PREFIJO_AUTO}{decision.regla}",
                )
            )
        aplicadas = repo.aplicar_decisiones(decisiones)
        resumen.evaluados += len(pares)
        resumen.aplicados += aplicadas
        if len(pares) < _LOTE or not aplicadas:
            break
    if resumen.evaluados:
        log.info("dedupe_revision_automatica", **resumen.as_dict())
    return resumen
