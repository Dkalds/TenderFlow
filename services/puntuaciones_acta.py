"""Lee del acta de la mesa quién se presentó, con sus puntos y su precio, y lo guarda (v170).

Las entradas. Las de escritura, sin contexto de tenant (el acta es dato de mercado):

* :func:`encolar_pendientes` la llama el cierre de la pasada
  (``scheduler/pipeline_runs.py``) tras el aviso de adjudicaciones. Recorre los
  expedientes de PLACSP que alguien sigue, ya adjudicados, cuya lectura del acta
  falta, es de otra versión o falló: si PLACSP no publicó ningún documento
  ``acta`` deja escrito ``sin_acta`` (así no se vuelve a mirar hasta que llegue
  uno) y, si lo hay, encola un job ``puntuaciones_acta`` por expediente. El resto
  del mercado, lo siga alguien o no, lo leen ``scraper/actas_plataforma.py`` de la
  ficha del portal del comprador y, de noche, la fase de actas de
  ``scheduler/jobs/documentos_embeddings.py`` con el modelo. Un aviso TED no tiene
  acta: la tiene su gemelo de otra fuente.
* :func:`extraer_puntuaciones` es el cuerpo de ese job
  (``scheduler/worker.py::ejecutar_puntuaciones_acta``) y de esa fase: descarga las actas,
  elige las páginas que parecen traer la tabla, hace **una** llamada al modelo y
  guarda solo las filas cuya cita está literalmente en el acta (ADR-014; las
  reglas viven en ``services/puntuaciones_acta_reglas``). Si la ficha del portal ya
  dio los nombres, el modelo solo los sustituye cuando añade puntos o precios.
* :func:`puntuaciones_de_licitacion` es la lectura de la ficha del expediente.
* :func:`puntuaciones_de_pursuit` y :func:`validar_fila_acta` son la lectura de la
  ficha de la oportunidad (``services/pursuits.py``): arman la tabla por lote con
  su fila ganadora, la propia y la diferencia, y comprueban la fila que una
  persona confirma como suya.

Qué queda escrito
-----------------
Siempre una fila de ``acta_extracciones`` con el resultado, que es lo que le
dice a la ficha si un expediente está sin leer, leído y vacío, o roto:

* ``ok``: hay filas con cita verificable.
* ``sin_tabla``: el acta se leyó y no trae puntuaciones por licitador (o está
  escaneada, o ninguna fila del modelo sobrevivió a la validación). No se
  reintenta, salvo que al expediente le queden actas publicables sin descargar
  (se leen ``_MAX_ACTAS`` por pasada): con ellas la tabla puede estar en otra.
  Si no, repetir la lectura daría lo mismo.
* ``error``: la descarga o el modelo fallaron. El job **relanza** la excepción
  después de dejar la fila: la cola solo reintenta (con su backoff) lo que lanza,
  y la próxima pasada vuelve a encolar los ``error`` hasta el tope de
  ``expedientes_pendientes`` (``attempts``, v193); después, solo si cambia un acta.
  Si es la plataforma la que no sirve el acta, el intento no cuenta para ese tope.
  Si el acta ya estaba leída, la fila sigue en ``ok`` y solo anota el fallo.

El modelo es siempre el que se pasa (``settings.PLIEGO_FACTS_MODEL`` al encolar)
y sin fallback de proveedor: la fila guarda ``model`` y un cambio silencioso la
haría mentir sobre quién leyó el acta.

Los imports de RAG y de LLM son diferidos a propósito: ``services/pursuits.py``
importa este módulo y no debe arrastrar el cliente del modelo al arrancar la API.
"""

from __future__ import annotations

import json
import re
import threading
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass, field
from statistics import fmean
from typing import TYPE_CHECKING, Final

from config.settings import settings
from db.repositories.condiciones_oficiales import CondicionesOficialesRepository
from db.repositories.documentos import TIPO_ACTA, DocumentosRepository, PaginaConCita
from db.repositories.puntuaciones_acta import (
    PORTALES,
    ActaStatus,
    LoteDelExpediente,
    PresentacionRow,
    PuntuacionDeLicitador,
    PuntuacionesActaRepository,
    PuntuacionNueva,
    PuntuacionRow,
)
from db.repositories.pursuits import FilaActaEventRow, PursuitRepository
from observability.logging import get_logger
from services.jobs import TIPO_PUNTUACIONES_ACTA, JobSinReintento, enqueue
from services.normalization import fold_text, normalize_company
from shared.dto import (
    CompetitiveCompanyActaCriterioDTO,
    CompetitiveCompanyActaScoresDTO,
    CompetitiveCompanyPerdidaDTO,
    CriterioPuntuado,
    DiferenciaCriterio,
    FilaActaRef,
    FilaPuntuacion,
    PuntuacionesActa,
    PuntuacionesLote,
)
from shared.dto.pursuits import PuntuacionesEstado

if TYPE_CHECKING:
    from services.puntuaciones_acta_reglas import CriterioCalculo, DiferenciaCalculo

log = get_logger(__name__)

#: Se sube al cambiar la pregunta o las reglas de validación: los expedientes
#: leídos con otra versión se releen (por la cola los que alguien sigue, y los demás de
#: noche con tope, ``actas_de_mercado``) y, hasta entonces, sus filas no se sirven.
EXTRACTION_VERSION: Final = "acta-puntuaciones-v3"
#: Actas que se descargan por lectura (la mesa suele levantar una o dos). Las
#: demás de un expediente con más siguen ``pending``: si esta lectura no
#: encontró la tabla (``sin_tabla``) el expediente vuelve a la cola mientras
#: quede alguna (``PuntuacionesActaRepository.expedientes_pendientes``). Entran
#: por ``prioridad_de_acta``: las que puntúan antes que las resoluciones.
_MAX_ACTAS: Final = 3
#: Tope propio de la llamada al modelo. Un job que lo supera falla por tiempo en
#: vez de dejar el lock del worker caducar con la llamada colgada.
_TOPE_LLM_SEGUNDOS: Final = 300
#: Una mesa con veinte licitadores y cinco criterios no cabe en 4.000.
_MAX_TOKENS: Final = 8000

_SIN_TEXTO: Final = "El acta no tiene texto extraíble (escaneada); falta OCR"
_NO_SOPORTADO: Final = "El acta está en un formato no soportado; no se puede leer"
#: ``documentos.status`` que no cambia solo: volver a descargar no lo arregla. Los
#: demás (``pending``, ``downloaded``, ``error``) sí se reintentan.
_ESTADOS_SIN_TEXTO: Final = frozenset({"sin_texto", "unsupported"})
_SIN_SENALES: Final = (
    "Ninguna página del acta tiene las señales de una lista de licitadores o una tabla de "
    "puntuaciones (dos empresas, «puntuación», «total», «sobre N puntos»)"
)

#: En un objeto JSON, tras «"clave": 64,» solo puede venir otra clave entre comillas.
_COMA_DECIMAL_RE: Final = re.compile(r'("\s*:\s*-?\d+),(\d+)(?=\s*[,}])')

#: Viaja como ``question`` en modo ``extraction`` (tope ``MAX_INTERNAL_QUESTION_LEN``).
#: El JSON que pide es el de ``RespuestaActa``; lo que el modelo no puede
#: sostener con una cita se tira después, no se corrige.
_PREGUNTA_ACTA: Final = """
Las páginas son de actas de la mesa de contratación, informes de valoración o resoluciones de
adjudicación de un contrato público. Di qué empresas presentaron oferta, con cuántos puntos y a
qué precio. Devuelve un único objeto JSON con esta forma exacta:
{"lotes": [{"lote": "LOTE 1", "filas": [{"licitador": "...", "criterios": [{"nombre": "...",
"puntos": 0, "maximo": 0}], "total": 0, "oferta": 0, "excluida": false, "cita": "...",
"pagina": 0, "documento_id": 0}]}]}
lotes: un elemento por lote, con lote tal como aparece ("LOTE 1"); si no se distinguen lotes,
uno solo con lote null. Si una empresa se presenta a varios lotes, sale en cada uno.
filas: una sola por licitador y lote, aunque salga en varias páginas, de todos los que
presentaron oferta: la adjudicataria, las que no ganaron y las excluidas, que llevan
excluida: true. También los que el texto nombra sin puntos ni precio (total y oferta null,
criterios []). No son licitadores las empresas invitadas que no ofertaron, las subcontratistas
ni las que el texto cita por otro motivo.
licitador: el nombre de la empresa escrito igual que en la cita, sin su NIF.
criterios: uno por criterio de la tabla, con nombre tal como lo titula el documento, los puntos
que obtiene ese licitador y maximo, el máximo del criterio ("sobre 30 puntos" es maximo 30).
total: la puntuación total del licitador.
oferta: el importe total que ofertó, SIN IVA. null si el texto solo da el importe con IVA, un
porcentaje de baja o precios unitarios. No es el presupuesto de licitación ni los puntos.
Copia las cifras tal como se leen, sin calcularlas, sumarlas ni corregirlas; null si no se leen.
En las claves numéricas del JSON, punto decimal y sin separador de miles: 64,175 es 64.175 y
1.234,50 € es 1234.50. En la cita, como estén en la página.
cita: copiada literalmente de la página, de hasta 400 caracteres, con el nombre del licitador y
las cifras que das de él, y si está excluido, donde lo dice: su fila de la tabla, no el párrafo
entero. Si el nombre y las cifras no van seguidos, copia cada trozo y sepáralos con " ... ",
todos de la misma página: si sus datos están en varias, la que dé los puntos. En una tabla con
una columna por licitador, el nombre y la fila del total entera, con las cifras de todos. No la
reescribas ni la resumas.
pagina y documento_id: los números M y N de la cabecera [doc:N p.M] de la página de la que
sale la cita.
Si no se dice qué empresas presentaron oferta, devuelve {"lotes": []}.
""".strip()


def encolar_pendientes(*, limit: int = 200) -> int:
    """Deja en marcha la lectura de las actas que tocan. Devuelve cuántos expedientes trató.

    Por cada expediente de :meth:`PuntuacionesActaRepository.expedientes_pendientes`:
    sin documento ``acta`` escribe ``sin_acta`` (sin job ni modelo), con él encola
    el job. Cuenta los dos casos, también el job que la cola deduplicó por estar
    ya en curso. Idempotente: un expediente tratado no vuelve a salir hasta que
    algo cambie (otra versión, un ``error``, un acta que llega tras un ``sin_acta``,
    un ``sin_tabla`` con actas todavía por descargar), y los ``error`` y
    ``sin_tabla`` solo hasta su tope de pasadas (``attempts``, v193).

    Sin contexto de tenant: lee los ``pursuits`` de todas las organizaciones, así
    que el job se encola con ``organization_id=None``.
    """
    repo = PuntuacionesActaRepository()
    pendientes = repo.expedientes_pendientes(extraction_version=EXTRACTION_VERSION, limit=limit)
    for pendiente in pendientes:
        licitacion_id = pendiente["licitacion_id"]
        if pendiente["tiene_acta"]:
            enqueue(
                TIPO_PUNTUACIONES_ACTA,
                {"licitacion_id": licitacion_id, "model": settings.PLIEGO_FACTS_MODEL},
                organization_id=None,
            )
        else:
            repo.guardar(
                licitacion_id,
                status="sin_acta",
                extraction_version=EXTRACTION_VERSION,
                model=None,
                documentos_leidos=0,
                error_detail=None,
                filas=[],
            )
    if pendientes:
        log.info("puntuaciones_acta_encoladas", expedientes=len(pendientes))
    return len(pendientes)


@dataclass
class _Lectura:
    """Lo que dejó la lectura del acta, antes de escribirlo."""

    status: ActaStatus
    documentos_leidos: int
    #: ``None`` si no se llegó a llamar a ningún modelo.
    model: str | None = None
    error_detail: str | None = None
    filas: list[PuntuacionNueva] = field(default_factory=list)


def extraer_puntuaciones(
    licitacion_id: str, *, model: str, ultimo_intento: bool = True
) -> ActaStatus:
    """Lee las actas del expediente, valida las filas contra su cita y las guarda.

    Devuelve ``ok`` o ``sin_tabla``. Ante cualquier fallo (descarga, modelo,
    tope de tiempo, JSON ilegible, escritura) deja ``error`` con el motivo, sin
    filas, y **relanza** para que la cola reintente. El resultado reemplaza al
    anterior del expediente, salvo un ``error`` sobre un acta ya leída, que la deja
    como estaba (``PuntuacionesActaRepository.guardar``).
    El ``error`` solo suma al tope de reencolado si ``ultimo_intento``: los
    reintentos de la cola dentro de una pasada no lo agotan. Tampoco suma que la
    plataforma no sirva ningún acta (:class:`JobSinReintento`: un intento por pasada):
    nadie más las descarga, y con el tope agotado no se leerían cuando vuelva.
    Sin presupuesto o con la IA apagada (``LLMBudgetExceeded``) relanza sin guardar
    nada: el acta no se ha leído ni ha fallado.
    """
    from llm.budget import LLMBudgetExceeded
    from services.modelos_llm import modelo_para

    model = modelo_para("fichas", model)
    repo = PuntuacionesActaRepository()
    try:
        previa = repo.get_extraccion(licitacion_id)
        # Lo que ya dio la ficha del portal del comprador (``scraper.actas_plataforma``).
        del_portal = (
            repo.list_puntuaciones(licitacion_id)
            if previa and previa["status"] == "ok" and previa["model"] in PORTALES
            else []
        )
        lectura = _leer_acta(licitacion_id, model, {f["documento_id"] for f in del_portal})
        lectura.filas = _con_lo_adjudicado(
            lectura.filas, del_portal, repo.lotes_del_expediente(licitacion_id)
        )
        if previa and del_portal:
            lectura = _sobre_lo_publicado(lectura, del_portal, previa["model"])
        repo.guardar(
            licitacion_id,
            status=lectura.status,
            extraction_version=EXTRACTION_VERSION,
            model=lectura.model,
            documentos_leidos=lectura.documentos_leidos,
            error_detail=lectura.error_detail,
            filas=lectura.filas,
        )
    except LLMBudgetExceeded:
        raise
    except Exception as exc:
        log.warning("puntuaciones_acta_fallida", licitacion_id=licitacion_id, error=str(exc)[:200])
        repo.guardar(
            licitacion_id,
            status="error",
            extraction_version=EXTRACTION_VERSION,
            model=model,
            documentos_leidos=0,
            error_detail=str(exc)[:500],
            filas=[],
            cuenta_intento=ultimo_intento and not isinstance(exc, JobSinReintento),
        )
        raise
    log.info(
        "puntuaciones_acta_leidas",
        licitacion_id=licitacion_id,
        status=lectura.status,
        filas=len(lectura.filas),
    )
    return lectura.status


def _con_lo_adjudicado(
    filas: Sequence[PuntuacionNueva],
    del_portal: Sequence[PuntuacionRow],
    lotes: Sequence[LoteDelExpediente],
) -> list[PuntuacionNueva]:
    """Las filas del modelo con el número de lote de la base y solo las ofertas sin IVA.

    La etiqueta de lote del portal abre cada una de sus citas («LOTE 1 · Nombre»), y es la
    que usa el acta: con ella se vuelve al número con que la base guarda el lote.
    """
    from services.puntuaciones_acta_reglas import normalizar_lote, ofertas_sin_iva

    numeros = {normalizar_lote(f["cita"].split(" · ")[0]): f["lote_numero"] for f in del_portal}
    por_lote: dict[str | None, list[PuntuacionNueva]] = {}
    for fila in filas:
        numero = numeros.get(fila["lote_numero"], fila["lote_numero"])
        por_lote.setdefault(numero, []).append({**fila, "lote_numero": numero})
    for numero, del_lote in por_lote.items():
        if not ofertas_sin_iva((f["oferta"] for f in del_lote), numero, lotes):
            for fila in del_lote:
                fila["oferta"] = None
    return [fila for del_lote in por_lote.values() for fila in del_lote]


def _sobre_lo_publicado(
    lectura: _Lectura, del_portal: Sequence[PuntuacionRow], portal: str | None
) -> _Lectura:
    """La lectura del modelo, si añade puntos o precios sin perder a nadie; si no, lo del portal.

    Los nombres que el portal publica como dato valen más que los que salen de un PDF.
    """
    leidos, publicados = (
        {(f["lote_numero"], f["licitador_normalizado"]) for f in filas}
        for filas in (lectura.filas, del_portal)
    )
    con_cifras = any(f["puntos"] is not None or f["oferta"] is not None for f in lectura.filas)
    documentos = lectura.documentos_leidos + 1
    if publicados <= leidos and con_cifras:
        return _Lectura("ok", documentos, lectura.model, filas=lectura.filas)
    return _Lectura("ok", documentos, portal, filas=list(del_portal))


def _leer_acta(licitacion_id: str, model: str, excluidos: Set[int] = frozenset()) -> _Lectura:
    """Del expediente a las filas validadas; lanza si no se pudo leer el acta.

    *excluidos* son documentos que ya están leídos y no van al modelo.
    """
    # Diferidos (ver la nota del módulo): las reglas importan ``fact_sheet`` y este
    # el cliente del modelo. Los tests parchean ``services.rag.fact_sheet.<nombre>``.
    from llm.json_utils import extract_json_object
    from services.puntuaciones_acta_reglas import (
        RespuestaActa,
        filas_validadas,
        prioridad_de_acta,
        seleccionar_paginas,
    )
    from services.rag.fact_sheet import ensure_documents_ready

    solo_actas = frozenset({TIPO_ACTA})
    descarga = ensure_documents_ready(
        licitacion_id, tipos=solo_actas, max_documentos=_MAX_ACTAS, orden=prioridad_de_acta
    )
    paginas = [
        pagina
        for pagina in DocumentosRepository().list_pages_by_licitacion(
            licitacion_id, tipos=solo_actas
        )
        if pagina["documento_id"] not in excluidos
    ]
    if not paginas:
        actas = [
            fila
            for fila in DocumentosRepository().list_by_licitacion(licitacion_id)
            if fila.get("tipo") == TIPO_ACTA
            and not fila.get("sin_publicar")
            and fila.get("id") not in excluidos
        ]
        motivo = _motivo_sin_texto(actas)
        if motivo:
            return _Lectura("sin_tabla", 0, error_detail=motivo)
        # shortcut: con otra acta ya leída no se llega aquí y el ``sin_tabla`` sí
        # suma al tope; mirarlo también allí cuando PLACSP sirva algún acta.
        if descarga.get("skipped") or any(fila.get("rechazado") for fila in actas):
            raise JobSinReintento(f"La plataforma no deja descargar el acta ({descarga})")
        raise RuntimeError(f"No se pudo descargar ni leer el acta del expediente ({descarga})")

    documentos = len({pagina["documento_id"] for pagina in paginas})
    criterios = CondicionesOficialesRepository().get(licitacion_id)["criterios"]
    seleccionadas = seleccionar_paginas(
        paginas, [str(c["descripcion"]) for c in criterios if c.get("descripcion")]
    )
    if not seleccionadas:
        return _Lectura("sin_tabla", documentos, error_detail=_SIN_SENALES)

    # Un sin_tabla se reencola mientras queden actas por descargar
    # (``expedientes_pendientes``), pero si esta pasada no leyó ningún acta que la
    # anterior no tuviera, la pregunta al modelo sería la misma sobre las mismas
    # páginas. Se compara ``documentos_leidos`` (lo guardado) y no lo descargado en
    # esta pasada: un worker que murió tras extraer y antes de guardar no pierde la lectura.
    previa = PuntuacionesActaRepository().get_extraccion(licitacion_id)
    if (
        previa is not None
        and previa["status"] == "sin_tabla"
        and previa["model"] is not None  # esa lectura sí llegó al modelo
        and previa["extraction_version"] == EXTRACTION_VERSION
        and documentos <= previa["documentos_leidos"]
    ):
        return _Lectura("sin_tabla", documentos, previa["model"], previa["error_detail"])

    raw = _preguntar_al_modelo(licitacion_id, seleccionadas, model)
    # «"puntos": 64,175»: el modelo copia a veces la coma decimal del acta fuera de comillas.
    raw = _COMA_DECIMAL_RE.sub(r"\1.\2", raw)
    respuesta = RespuestaActa.model_validate(extract_json_object(raw))
    # Contra todas las páginas del acta y no solo las enviadas: una cita que el modelo
    # atribuye a la página contigua se corrige si el texto está allí (como en la ficha).
    filas = filas_validadas(respuesta, paginas, criterios)
    propuestas = sum(len(lote.filas) for lote in respuesta.lotes)
    guardadas = sum(1 for fila in filas if fila["criterio"] is None)
    if propuestas > guardadas:
        # Muchas seguidas dicen que las actas escriben la fila de otra forma.
        log.info(
            "puntuaciones_acta_filas_descartadas",
            licitacion_id=licitacion_id,
            propuestas=propuestas,
            descartadas=propuestas - guardadas,
        )
    if filas:
        return _Lectura("ok", documentos, model, filas=filas)
    if propuestas:
        detalle = (
            f"El modelo devolvió {propuestas} fila(s) y ninguna pasó la validación contra "
            "el acta (cita literal con su nombre, lote)"
        )
    else:
        detalle = "El modelo no encontró quién se presentó en el acta"
    return _Lectura("sin_tabla", documentos, model, detalle)


def _motivo_sin_texto(actas: Sequence[Mapping[str, object]]) -> str | None:
    """Por qué las actas publicadas no tienen nada que leer, si ningún reintento lo cambia.

    Se lee el estado guardado de los documentos y no el recuento de la descarga:
    un acta ya marcada ``sin_texto`` no se vuelve a intentar y su recuento sale a
    cero (también tras subir ``EXTRACTION_VERSION`` o si el worker murió entre
    marcarla y guardar), y ``unsupported`` ni siquiera cuenta como ``sin_texto``.
    Solo si hay alguna y todas están en un estado terminal; con una pendiente o en
    error, ``None``: eso sí es un fallo que reintentar.
    """
    estados = [fila.get("status") for fila in actas]
    if not estados or any(estado not in _ESTADOS_SIN_TEXTO for estado in estados):
        return None
    return _SIN_TEXTO if "sin_texto" in estados else _NO_SOPORTADO


def _preguntar_al_modelo(licitacion_id: str, paginas: list[PaginaConCita], model: str) -> str:
    """Una llamada al modelo con tope de tiempo; ``TimeoutError`` si lo vence."""
    from services.rag.fact_sheet import _llamar_modelo

    tope = f"La lectura del acta superó el tope de {_TOPE_LLM_SEGUNDOS} s"
    stop = threading.Event()
    temporizador = threading.Timer(_TOPE_LLM_SEGUNDOS, stop.set)
    temporizador.daemon = True
    temporizador.start()
    try:
        raw = _llamar_modelo(
            _PREGUNTA_ACTA,
            paginas,
            licitacion_id=licitacion_id,
            model=model,
            keywords=("puntuación", "total"),
            max_tokens=_MAX_TOKENS,
            stop=stop,
        )
    except Exception as exc:
        # Con ``stop`` activo el cliente termina sin tokens y ``_llamar_modelo`` lo
        # cuenta como «respuesta vacía»: lo que falló fue el tiempo, no el proveedor.
        if stop.is_set():
            raise TimeoutError(tope) from exc
        raise
    finally:
        temporizador.cancel()
    if stop.is_set():
        raise TimeoutError(tope)
    return raw


# --- Lectura para la ficha -----------------------------------------------------


@dataclass
class _Licitador:
    """Un licitador de un lote tal como sale de las filas de ``acta_puntuaciones``."""

    nombre: str
    normalizado: str
    excluida: bool = False
    total: float | None = None
    oferta: float | None = None
    #: ``(documento_id, pagina)`` de la fila del total.
    cita_total: tuple[int, int] | None = None
    criterios: list[CriterioCalculo] = field(default_factory=list)


def puntuaciones_de_pursuit(
    *,
    licitacion_id: str,
    organization_id: int,
    pursuit_id: int,
    lote_pursuit: str | None,
) -> PuntuacionesActa | None:
    """Las puntuaciones del acta de la oportunidad tal como las enseña la ficha.

    ``None`` si el expediente no tiene ningún documento ``acta`` ni lectura: no
    hay nada que decir. Con acta pero sin lectura, ``pendiente``. Con lectura, su
    estado; solo ``ok`` trae lotes (spec §6.1). Leída con otra versión, tampoco:
    ``pendiente``, o ``error`` si releerla falló.

    Si ``lote_pursuit`` es un lote que el acta trae, solo ese lote; si no (la
    oportunidad es del expediente entero, o el acta no lo nombra), todos: ocultar
    la tabla porque los números de lote no casan sería peor que enseñar de más.

    La fila propia es la que una persona confirmó (el último evento
    ``fila_acta_confirmada`` del lote, si la fila sigue en el acta) y, si no, la
    que propone el nombre de la organización. Una confirmación cuya fila ya no
    está (el acta se volvió a leer) no deja el lote sin fila propia: vuelve a la
    propuesta.

    Lee la organización y la oportunidad: se llama con el ámbito ya resuelto.
    """

    def propia() -> tuple[set[str], dict[str | None, str]]:
        nombres = PuntuacionesActaRepository().nombres_de_organizacion(organization_id)
        return (
            {nombre for crudo in nombres if (nombre := normalize_company(crudo))},
            _confirmaciones(PursuitRepository().fila_acta_events(organization_id, pursuit_id)),
        )

    return _tablas(licitacion_id, lote_pursuit=lote_pursuit, propia=propia)


def puntuaciones_de_licitacion(licitacion_id: str) -> PuntuacionesActa | None:
    """Quién se presentó al expediente, lo siga alguien o no: es dato de mercado.

    Como :func:`puntuaciones_de_pursuit`, con todos los lotes y sin fila propia. Un acta
    que PLACSP no deja descargar y nadie sigue no está «pendiente»: no se va a leer. Sí lo
    está el expediente cuya ficha en el portal del comprador no se ha mirado todavía: no
    consta que no tenga acta.
    """
    tablas = _tablas(licitacion_id, lote_pursuit=None, propia=lambda: (set(), {}))
    if (
        tablas is None or tablas.estado == "sin_acta"
    ) and PuntuacionesActaRepository().falta_leer_su_ficha(licitacion_id):
        return PuntuacionesActa(estado="pendiente", lotes=[])
    if (
        tablas is not None
        and tablas.estado == "pendiente"
        and not PuntuacionesActaRepository().tiene_actas(licitacion_id, descargables=True)
    ):
        return PuntuacionesActa(estado="error", lotes=[])
    return tablas


def _tablas(
    licitacion_id: str,
    *,
    lote_pursuit: str | None,
    propia: Callable[[], tuple[set[str], dict[str | None, str]]],
) -> PuntuacionesActa | None:
    """El estado de la lectura y sus lotes; ``propia`` solo se pide si hay tabla que armar."""
    repo = PuntuacionesActaRepository()
    extraccion = repo.get_extraccion(licitacion_id)
    if extraccion is None:
        if repo.tiene_actas(licitacion_id):
            return PuntuacionesActa(estado="pendiente", lotes=[])
        return None
    if extraccion["status"] != "ok":
        return PuntuacionesActa(estado=extraccion["status"], lotes=[])
    if extraccion["extraction_version"] != EXTRACTION_VERSION:
        # Por releer; si la relectura ya falló, se dice en vez de seguir «leyendo».
        estado: PuntuacionesEstado = "error" if extraccion["error_detail"] else "pendiente"
        return PuntuacionesActa(estado=estado, lotes=[])

    # Diferido: las reglas importan ``fact_sheet`` (ver la nota del módulo).
    from services.puntuaciones_acta_reglas import normalizar_lote

    grupos = _agrupar(repo.list_puntuaciones(licitacion_id))
    lote_oportunidad = normalizar_lote(lote_pursuit)
    if lote_oportunidad is not None and lote_oportunidad in grupos:
        grupos = {lote_oportunidad: grupos[lote_oportunidad]}

    adjudicatarios = [
        (normalizar_lote(a["lote_numero"]), nombre)
        for a in repo.adjudicatarios_por_lote(licitacion_id)
        if (nombre := normalize_company(a["nombre"]))
    ]
    nombres_organizacion, confirmadas = propia()
    return PuntuacionesActa(
        estado="ok",
        lotes=[
            _lote(
                lote, list(licitadores.values()), adjudicatarios, nombres_organizacion, confirmadas
            )
            for lote, licitadores in grupos.items()
        ],
    )


def validar_fila_acta(licitacion_id: str, ref: FilaActaRef) -> bool:
    """Si ``ref`` es una fila de las puntuaciones leídas del acta del expediente.

    El lote se compara tal como lo guarda la extracción (``normalizar_lote``
    aplicado al escribir): la interfaz devuelve el que recibió. Leída con otra
    versión no vale: la ficha no la enseña.
    """
    repo = PuntuacionesActaRepository()
    extraccion = repo.get_extraccion(licitacion_id)
    if extraccion is None or extraccion["extraction_version"] != EXTRACTION_VERSION:
        return False
    return any(
        fila["lote_numero"] == ref.lote_numero
        and fila["licitador_normalizado"] == ref.licitador_normalizado
        for fila in repo.list_puntuaciones(licitacion_id)
    )


def _agrupar(filas: Sequence[PuntuacionRow]) -> dict[str | None, dict[str, _Licitador]]:
    """Las filas de BD por lote y licitador, en el orden del acta.

    Por licitador hay una fila por criterio y una con ``criterio`` ``None`` que es
    el total.
    """
    from services.puntuaciones_acta_reglas import CriterioCalculo

    grupos: dict[str | None, dict[str, _Licitador]] = {}
    for fila in filas:
        licitadores = grupos.setdefault(fila["lote_numero"], {})
        clave = fila["licitador_normalizado"]
        if clave not in licitadores:
            licitadores[clave] = _Licitador(nombre=fila["licitador_nombre"], normalizado=clave)
        licitador = licitadores[clave]
        licitador.excluida = licitador.excluida or fila["excluida"]
        if fila["criterio"] is None:
            licitador.total = fila["puntos"]
            licitador.oferta = fila["oferta"]
            licitador.cita_total = (fila["documento_id"], fila["pagina"])
        else:
            licitador.criterios.append(
                CriterioCalculo(
                    nombre=fila["criterio"],
                    puntos=fila["puntos"],
                    maximo=fila["puntos_max"],
                    es_precio=fila["es_precio"],
                    documento_id=fila["documento_id"],
                    pagina=fila["pagina"],
                    cita=fila["cita"],
                )
            )
    return grupos


def _confirmaciones(eventos: Sequence[FilaActaEventRow]) -> dict[str | None, str]:
    """Por lote, el ``licitador_normalizado`` del último evento ``fila_acta_confirmada``.

    Los eventos llegan en orden de escritura, así que el último de cada lote pisa
    a los anteriores. Un payload ilegible se ignora: lo escribe este servicio, pero
    el ledger es append-only y una fila rota no puede tumbar la ficha.
    """
    confirmadas: dict[str | None, str] = {}
    for evento in eventos:
        try:
            payload: object = json.loads(evento["payload_json"])
        except ValueError:
            continue
        if not isinstance(payload, dict):
            continue
        lote, licitador = payload.get("lote_numero"), payload.get("licitador_normalizado")
        if isinstance(licitador, str) and licitador and (lote is None or isinstance(lote, str)):
            confirmadas[lote] = licitador
    return confirmadas


def _ordenadas(licitadores: list[_Licitador]) -> list[_Licitador]:
    """Las no excluidas por total descendente (sin total detrás) y las excluidas al final.

    ``sorted`` es estable: a igualdad de total manda el orden del acta.
    """
    activas = sorted(
        (lic for lic in licitadores if not lic.excluida),
        key=lambda lic: (lic.total is None, -(lic.total or 0.0)),
    )
    return [*activas, *(lic for lic in licitadores if lic.excluida)]


def _vale_para_el_lote(adjudicado: str | None, lote: str | None) -> bool:
    """Un adjudicatario sin lote vale para todos; un acta sin lotes, también para cualquiera."""
    return adjudicado is None or lote is None or adjudicado == lote


def _lote(
    lote: str | None,
    licitadores: list[_Licitador],
    adjudicatarios: Sequence[tuple[str | None, str]],
    nombres_organizacion: set[str],
    confirmadas: dict[str | None, str],
) -> PuntuacionesLote:
    """La tabla de un lote con su ganadora, su fila propia, la diferencia y el motivo."""
    from services.puntuaciones_acta_reglas import (
        FilaCalculo,
        diferencia,
        fila_ganadora,
        fila_propia,
        motivo_sugerido,
    )

    filas = _ordenadas(licitadores)
    calculos = [
        FilaCalculo(
            licitador=lic.nombre,
            licitador_normalizado=lic.normalizado,
            total=lic.total,
            excluida=lic.excluida,
            criterios=tuple(lic.criterios),
        )
        for lic in filas
    ]
    de_este_lote = {
        nombre
        for lote_adjudicado, nombre in adjudicatarios
        if _vale_para_el_lote(lote_adjudicado, lote)
    }
    ganadora, es_mayor_puntuacion = fila_ganadora(calculos, de_este_lote)

    propia = fila_propia(calculos, nombres_organizacion)
    confirmada = confirmadas.get(lote)
    indice_confirmada = next(
        (i for i, lic in enumerate(filas) if confirmada and lic.normalizado == confirmada), None
    )
    if indice_confirmada is not None:
        propia = indice_confirmada

    diferencias: list[DiferenciaCriterio] = []
    motivo = None
    if propia is not None and ganadora is not None and propia != ganadora:
        motivo = motivo_sugerido(calculos[propia], calculos[ganadora], propia_es_ganadora=False)
        diferencias = [
            _diferencia_dto(d, filas[ganadora])
            for d in diferencia(calculos[propia], calculos[ganadora])
        ]

    return PuntuacionesLote(
        lote_numero=lote,
        filas=[_fila_dto(lic) for lic in filas],
        fila_ganadora=ganadora,
        ganadora_es_mayor_puntuacion=es_mayor_puntuacion,
        fila_propia=propia,
        fila_propia_confirmada=indice_confirmada is not None,
        diferencia=diferencias,
        motivo_sugerido=motivo,
    )


def _fila_dto(licitador: _Licitador) -> FilaPuntuacion:
    documento_id, pagina = licitador.cita_total or (None, None)
    return FilaPuntuacion(
        licitador=licitador.nombre,
        licitador_normalizado=licitador.normalizado,
        total=licitador.total,
        oferta=licitador.oferta,
        excluida=licitador.excluida,
        documento_id=documento_id,
        pagina=pagina,
        criterios=[
            CriterioPuntuado(
                nombre=c.nombre,
                puntos=c.puntos,
                maximo=c.maximo,
                es_precio=c.es_precio,
                documento_id=c.documento_id,
                pagina=c.pagina,
                cita=c.cita,
            )
            for c in licitador.criterios
        ],
    )


def _diferencia_dto(calculo: DiferenciaCalculo, ganadora: _Licitador) -> DiferenciaCriterio:
    """La diferencia con la página del acta donde la ganadora tiene esa cifra."""
    cita: tuple[int, int] | None
    if calculo.criterio is None:
        cita = ganadora.cita_total
    else:
        buscado = fold_text(calculo.criterio)
        cita = next(
            (
                (c.documento_id, c.pagina)
                for c in ganadora.criterios
                if fold_text(c.nombre) == buscado
            ),
            None,
        )
    return DiferenciaCriterio(
        criterio=calculo.criterio,
        diferencia=calculo.diferencia,
        maximo=calculo.maximo,
        es_precio=calculo.es_precio,
        documento_id=cita[0] if cita else None,
        pagina=cita[1] if cita else None,
    )


# --- Perfil de un competidor por criterio (Competencia) ------------------------

#: Actas mínimas para publicar la media de una familia de criterios: con una o
#: dos, la cifra describe un concurso, no a la empresa (ADR-014).
MIN_ACTAS_PERFIL: Final = 3

#: Las perdidas que enseña el dossier, y las presentaciones entre las que se buscan.
_MAX_PERDIDAS: Final = 10
_PRESENTACIONES_A_MIRAR: Final = 200


def perfil_por_criterio(empresa_ids: Sequence[int]) -> CompetitiveCompanyActaScoresDTO | None:
    """Dónde puntúa una empresa del maestro en las actas leídas; ``None`` si no figura."""
    repo = PuntuacionesActaRepository()
    normalizados = sorted(
        {n for nombre in repo.nombres_de_empresas(empresa_ids) if (n := normalize_company(nombre))}
    )
    resumen = resumir_por_criterio(
        repo.puntuaciones_de_licitadores(normalizados, extraction_version=EXTRACTION_VERSION)
    )
    if resumen is not None:
        resumen.ultimas_perdidas = perdidas(
            repo.presentaciones_de_licitadores(
                normalizados,
                extraction_version=EXTRACTION_VERSION,
                limit=_PRESENTACIONES_A_MIRAR,
            ),
            set(normalizados),
        )[:_MAX_PERDIDAS]
    return resumen


def perdidas(
    presentaciones: Sequence[PresentacionRow], propios: Set[str]
) -> list[CompetitiveCompanyPerdidaDTO]:
    """Las presentaciones que ganó otra de las del acta. Pura.

    Si alguna adjudicataria no figura en el acta con ese nombre no se da por perdida: puede
    ser la misma empresa escrita de otra forma, o una UTE en la que va.
    """
    from services.puntuaciones_acta_reglas import normalizar_lote

    resultado = []
    vistas = set()
    for fila in presentaciones:
        clave = (fila["licitacion_id"], fila["lote_numero"])
        del_lote = [
            a
            for a in fila["adjudicaciones"]
            if a["nombre"]
            and _vale_para_el_lote(normalizar_lote(a["lote_numero"]), fila["lote_numero"])
        ]
        normalizadas = {normalize_company(a["nombre"]) for a in del_lote}
        de_otras = normalizadas and normalizadas <= {*fila["presentados"]} - propios
        if clave in vistas or not de_otras:
            continue
        vistas.add(clave)
        resultado.append(
            CompetitiveCompanyPerdidaDTO(
                licitacion_id=fila["licitacion_id"],
                titulo=fila["titulo"],
                organo=fila["organo"],
                lote_numero=fila["lote_numero"],
                fecha_adjudicacion=max((a["fecha"] for a in del_lote if a["fecha"]), default=None),
                ganadoras=list(dict.fromkeys(a["nombre"] for a in del_lote if a["nombre"])),
                oferta=fila["oferta"],
                importe_adjudicado=del_lote[0]["importe"] if len(del_lote) == 1 else None,
                excluida=fila["excluida"],
            )
        )
    return resultado


def resumir_por_criterio(
    filas: Sequence[PuntuacionDeLicitador],
) -> CompetitiveCompanyActaScoresDTO | None:
    """De las filas de un licitador a su media de puntos de precio y técnicos. Pura.

    Cada acta (expediente y lote) pesa lo mismo: la media es de porcentajes
    por acta, no de puntos sumados, para que un concurso con 1.000 puntos no
    tape a diez de 100. Una acta en que quedó excluida no entra en las medias:
    sus puntos no son una valoración. Un criterio sin máximo o sin clasificar
    como precio o no tampoco.
    """
    actas: dict[tuple[str, str | None], list[PuntuacionDeLicitador]] = defaultdict(list)
    for fila in filas:
        actas[(fila["licitacion_id"], fila["lote_numero"])].append(fila)
    if not actas:
        return None
    excluida = 0
    porcentajes: dict[bool, list[float]] = {True: [], False: []}
    for filas_acta in actas.values():
        if any(f["excluida"] for f in filas_acta):
            excluida += 1
            continue
        for es_precio, valores in porcentajes.items():
            validas = [
                (f["puntos"], f["puntos_max"])
                for f in filas_acta
                if f["es_precio"] is es_precio and f["puntos"] is not None and f["puntos_max"]
            ]
            maximo = sum(m for _, m in validas)
            if maximo > 0:
                valores.append(min(100.0, 100.0 * sum(p for p, _ in validas) / maximo))

    def familia(valores: list[float]) -> CompetitiveCompanyActaCriterioDTO:
        media = round(fmean(valores), 1) if len(valores) >= MIN_ACTAS_PERFIL else None
        return CompetitiveCompanyActaCriterioDTO(actas=len(valores), pct_medio=media)

    return CompetitiveCompanyActaScoresDTO(
        actas=len(actas),
        excluida=excluida,
        precio=familia(porcentajes[True]),
        tecnica=familia(porcentajes[False]),
        min_actas=MIN_ACTAS_PERFIL,
    )
