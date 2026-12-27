"""Consenso de dos lecturas LLM para completar el holdout de evaluación.

Sin al menos 60 ejemplos en el holdout, ningún clasificador se promociona, y las
etiquetas humanas no llegan solas. Aquí dos lecturas independientes —preguntas
distintas y, si hay más de uno servido, modelos distintos— contestan si un
anuncio «es TI» y si «es SAP». Donde coinciden queda una etiqueta de origen
``llm_consenso`` (``etiquetas_consenso``, v211), nunca una humana; donde no, la
fila no cuenta y el expediente entra en la cola de revisión, que nadie está
obligado a vaciar.

Cuándo cuenta
-------------
Una pregunta solo puede **completar** su holdout si el consenso reproduce las
etiquetas humanas de esa misma pregunta (:func:`calibrar`): la cota inferior del
IC95 de Wilson de la precisión y de la exhaustividad tiene que llegar a
:data:`COTA_MINIMA`, con al menos :data:`MIN_POR_CLASE` ejemplos de cada clase.
Se mira la cota y no el punto porque 9 de 9 aciertos «son» un 100 % y no
descartan un 70 %. El mínimo no es otro número suelto: 16 de 16 es el primer
pleno cuya cota pasa de 0,80, que es el F1 que ``acuerdo_llm`` ya exigía por
familia. Se recalcula en cada lectura del gate, así que si las etiquetas humanas
nuevas lo desmienten deja de contar sin que nadie toque nada.

Sin circularidad
----------------
Las dos lecturas reciben :func:`services.llm_tech_labeling.build_docs`: el
anuncio, sin ``ml_proba``, ``tecnologia`` ni las keywords que casaron. Tampoco
el identificador: los del golden llevan escrita la etiqueta humana. La muestra
es la estratificada de ``db.repositories.muestra_etiquetado`` y sus filas no
entrenan (``services.ml.classifier_training``).
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from typing import NotRequired, Protocol, TypedDict

from pydantic import BaseModel, ValidationError

from db.repositories import etiquetas_consenso as repo
from db.repositories.etiquetas_consenso import EjemploConsenso, Lectura, ParCalibracion, Pregunta
from llm.client import stream_llm_response
from llm.json_utils import extract_json_object
from observability.logging import get_logger
from services.direccion import intervalo_wilson
from services.llm_tech_labeling import PROMPT_VERSION as PROMPT_VERSION_A
from services.llm_tech_labeling import RespuestaVaciaError, build_docs, classify_licitacion
from services.ml.golden_ti import EjemploGoldenTi
from services.ml_eval import GoldenExample

log = get_logger(__name__)

#: Cambiar la segunda pregunta vuelve a leer toda la tabla.
PROMPT_VERSION_B = "b1"
VERSION = f"{PROMPT_VERSION_A}+{PROMPT_VERSION_B}"

COTA_MINIMA = 0.80
MIN_POR_CLASE = 16

#: La misma muestra que ``scripts/muestra_etiquetado_ti.py``: si alguien la
#: etiqueta a mano, esas etiquetas calibran este consenso.
MUESTRA_TOTAL = 400
MUESTRA_SEMILLA = "etiquetado-ti-2026-10-23"
MUESTRA_ANIO_DESDE = 2023
REFUERZO_SAP = 60

#: Un anuncio que falla tres veces no se vuelve a intentar con este prompt.
MAX_INTENTOS = 3
#: Las mismas respuestas vacías seguidas con las que ``llm.disponibilidad`` releva un modelo.
VACIAS_SEGUIDAS = 3
#: Lo que se manda como identificador. Los del golden dicen la respuesta («g-no-ti-04»).
ID_NEUTRO = "anuncio"
_MAX_TOKENS_B = 300

PREGUNTA_B = """
Aquí no hay lista de etiquetas: contesta solo dos preguntas de sí o no sobre este anuncio. Eres la segunda persona que lo revisa y no sabes qué dijo la primera. Trabaja en este orden:
1. En una frase, qué entrega o qué trabajo hace el adjudicatario. Lo que cuenta es eso, no el órgano que compra ni el código CPV.
2. es_ti: true si lo que se paga es tecnología de la información: programas y sus licencias, desarrollo o soporte de aplicaciones, consultoría o personal informático, nube, servidores, redes de datos, copias de seguridad, seguridad informática, análisis de datos, sede y tramitación electrónica, historia clínica digital, cartografía digital u ordenadores y periféricos. false si es enseñar a usar herramientas, suscribirse a contenidos, telefonía de voz, publicidad, eventos, obra o climatización, o si la informática solo aparece de pasada.
3. sap: true solo si se compra, mantiene, migra o se da servicio sobre un producto del fabricante SAP (ERP, S/4HANA, HANA, SuccessFactors, Ariba, BusinessObjects...), se le llame por su nombre o por sus módulos. Unas siglas SAP que signifiquen otra cosa son false.
Si el anuncio no permite decidir una de las dos, pon null en esa.
Responde solo con este JSON, sin Markdown:
{"objeto": "<una frase>", "es_ti": true, "sap": false}
""".strip()


class _RespuestaB(BaseModel):
    es_ti: bool | None
    sap: bool | None


def lectura_a(lic: Mapping[str, object], *, model: str) -> Lectura:
    """La lectura con la pregunta del etiquetado diario (vocabulario y citas)."""
    from config import settings

    c = classify_licitacion(lic, model=model)
    if c.es_ti is False:
        return Lectura(es_ti=False, sap=False)
    # Afirmó familias y ninguna sostuvo su cita: esa respuesta no vale (misma
    # regla que ``respuestas_llm_vigentes``).
    if c.es_ti is None or (c.sin_evidencia and not c.scores):
        return Lectura(es_ti=None, sap=None)
    sap = c.scores.get("SAP")
    if sap is not None:
        return Lectura(True, True if sap.score >= settings.PLIEGO_TECH_MIN_SCORE else None)
    return Lectura(True, None if "SAP" in c.sin_evidencia else False)


def lectura_b(lic: Mapping[str, object], *, model: str) -> Lectura:
    """La segunda lectura: otra pregunta, sin vocabulario ni ejemplos de la primera."""
    raw = "".join(
        stream_llm_response(
            question=PREGUNTA_B,
            docs=build_docs(lic),
            model=model,
            keywords=[],
            mode="clasificacion",
            max_tokens=_MAX_TOKENS_B,
            # Se guarda qué modelo respondió: no puede contestar otro por él.
            fallback=False,
        )
    )
    if not raw.strip():
        raise RespuestaVaciaError
    try:
        r = _RespuestaB.model_validate(extract_json_object(raw))
    except ValidationError as exc:
        raise ValueError(f"Segunda lectura inválida: {exc}") from exc
    # «SAP pero no es TI» se contradice: no se elige cuál de las dos creer.
    if r.sap and r.es_ti is False:
        return Lectura(es_ti=None, sap=None)
    return Lectura(es_ti=r.es_ti, sap=r.sap)


def elegir_modelos() -> tuple[str, str] | None:
    """``(modelo A, modelo B)``, o ``None`` si no hay ninguna credencial.

    B es el primer modelo servido distinto de A, antes el de otro proveedor. Si
    solo hay uno, las dos lecturas lo comparten y la independencia es la de la
    pregunta: queda dicho en ``modelo_a``/``modelo_b`` de cada fila.
    """
    from config import settings
    from llm.client import AVAILABLE_MODELS, provider_for, provider_key_available
    from llm.disponibilidad import modelo_servido

    a = modelo_servido(settings.LLM_TECH_LABELING_MODEL)
    if not provider_key_available(provider_for(a)):
        return None
    otros = [m for m in AVAILABLE_MODELS if m != a and provider_key_available(provider_for(m))]
    for candidato in sorted(otros, key=lambda m: provider_for(m) == provider_for(a)):
        servido = modelo_servido(candidato)
        if servido != a:
            return a, servido
    return a, a


# ── Calibración ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Calibracion:
    """Cómo reproduce el consenso las etiquetas humanas de una pregunta."""

    pregunta: Pregunta
    #: Etiquetas humanas ya leídas; ``comparables`` son las que tienen consenso.
    humanas: int
    comparables: int
    #: Todos los «sí» humanos leídos: uno sin consenso es uno no recuperado.
    positivos: int
    #: Los «no» humanos con consenso: los demás no dicen nada de la precisión.
    negativos: int
    precision: float | None
    exhaustividad: float | None
    cota_precision: float
    cota_exhaustividad: float
    motivos: tuple[str, ...]

    @property
    def apta(self) -> bool:
        return not self.motivos

    def as_dict(self) -> dict[str, object]:
        return {
            **{k: round(v, 4) if isinstance(v, float) else v for k, v in asdict(self).items()},
            "motivos": list(self.motivos),
            "apta": self.apta,
        }


def calibrar(pregunta: Pregunta, pares: Iterable[ParCalibracion]) -> Calibracion:
    """Mide el consenso contra las etiquetas humanas de ``pregunta``. Pura.

    La exhaustividad cuenta también los «sí» humanos en los que las lecturas
    discrepan. Sin ellos, un consenso que solo acierta los casos fáciles saldría
    perfecto, y el holdout se completaría con esos.
    """
    propios = [p for p in pares if p["pregunta"] == pregunta]
    tp = sum(1 for p in propios if p["humana"] and p["consenso"])
    fp = sum(1 for p in propios if not p["humana"] and p["consenso"])
    positivos = sum(1 for p in propios if p["humana"])
    negativos = sum(1 for p in propios if not p["humana"] and p["consenso"] is not None)
    cota_p, _ = intervalo_wilson(tp, tp + fp)
    cota_e, _ = intervalo_wilson(tp, positivos)
    motivos: list[str] = []
    if positivos < MIN_POR_CLASE or negativos < MIN_POR_CLASE:
        motivos.append(
            f"faltan etiquetas humanas: {positivos} positivas y {negativos} negativas "
            f"con consenso (mínimo {MIN_POR_CLASE} de cada)"
        )
    if cota_p < COTA_MINIMA:
        motivos.append(f"precisión: cota IC95 {cota_p:.2f} < {COTA_MINIMA:.2f}")
    if cota_e < COTA_MINIMA:
        motivos.append(f"exhaustividad: cota IC95 {cota_e:.2f} < {COTA_MINIMA:.2f}")
    return Calibracion(
        pregunta=pregunta,
        humanas=len(propios),
        comparables=sum(1 for p in propios if p["consenso"] is not None),
        positivos=positivos,
        negativos=negativos,
        precision=tp / (tp + fp) if tp + fp else None,
        exhaustividad=tp / positivos if positivos else None,
        cota_precision=cota_p,
        cota_exhaustividad=cota_e,
        motivos=tuple(motivos),
    )


def calibracion_vigente(pregunta: Pregunta) -> Calibracion:
    """La calibración con las etiquetas que hay ahora mismo en la base de datos."""
    return calibrar(pregunta, repo.pares_calibracion())


# ── Lo que consume el gate ──────────────────────────────────────────────────


def ejemplo_sap(fila: EjemploConsenso) -> GoldenExample:
    """Una fila de consenso con la forma del golden de SAP, y su origen a la vista."""
    from services.tecnologias_diccionario import matches_technology

    titulo, descripcion = fila["titulo"] or "", fila["descripcion"] or ""
    return GoldenExample(
        id=fila["id_externo"],
        titulo=titulo,
        descripcion=descripcion,
        label=int(fila["etiqueta"]),
        cpv=fila["cpv"],
        importe=float(fila["importe"]) if fila["importe"] is not None else None,
        keyword_match="SAP" in matches_technology(titulo, descripcion)[1],
        source="llm_consenso",
        fecha=fila["computed_at"][:10],
        split="holdout",
    )


def holdout_sap() -> tuple[list[GoldenExample], Calibracion]:
    """Ejemplos que pueden completar el holdout de SAP; vacío si no está calibrado."""
    calibracion = calibracion_vigente("sap")
    if not calibracion.apta:
        return [], calibracion
    return [ejemplo_sap(f) for f in repo.ejemplos("sap")], calibracion


def holdout_es_ti() -> tuple[list[EjemploGoldenTi], Calibracion]:
    """Lo mismo para «es TI», con la forma del golden de nivel 1."""
    calibracion = calibracion_vigente("es_ti")
    if not calibracion.apta:
        return [], calibracion
    return [
        EjemploGoldenTi(
            id_externo=f["id_externo"],
            fuente=f["fuente"],
            fecha=f["fecha_publicacion"] or "",
            titulo=f["titulo"] or "",
            descripcion=f["descripcion"] or "",
            cpv=f["cpv"],
            es_ti=f["etiqueta"],
            familias=(),
            fabricantes=(),
            etiquetado_por="llm_consenso",
            etiquetado_at=f["computed_at"],
            split="holdout",
        )
        for f in repo.ejemplos("es_ti")
    ], calibracion


# ── El paso diario ──────────────────────────────────────────────────────────


class _LecturaLlm(Protocol):
    def __call__(self, lic: Mapping[str, object], *, model: str) -> Lectura: ...


class ResumenPasada(TypedDict):
    """Lo que hizo una pasada; es el ``detail`` del evento ``consenso_llm``."""

    leidos: int
    desacuerdos: int
    errores: int
    #: Por qué paró antes de acabar el lote.
    corte: NotRequired[str]
    modelos: NotRequired[list[str]]
    calibracion: NotRequired[list[dict[str, object]]]


def _preparar_cola() -> None:
    """Encola lo humano nuevo y, la primera vez, la muestra."""
    from db.repositories import muestra_etiquetado
    from services.ml.muestra_estratificada import repartir_cuotas
    from services.ml_eval import load_golden_set

    repo.encolar_humanas()
    repo.encolar_golden({e.id: e.label == 1 for e in load_golden_set()})
    if repo.hay_muestra():
        return
    tamanos = muestra_etiquetado.tamanos_estratos(anio_desde=MUESTRA_ANIO_DESDE)
    filas = muestra_etiquetado.seleccionar(
        cuotas=repartir_cuotas(tamanos, MUESTRA_TOTAL),
        semilla=MUESTRA_SEMILLA,
        anio_desde=MUESTRA_ANIO_DESDE,
    )
    refuerzo = repo.encolar_refuerzo_sap(limite=REFUERZO_SAP, semilla=MUESTRA_SEMILLA)
    muestra = repo.encolar_muestra([str(f["id_externo"]) for f in filas])
    log.info("consenso_llm_muestra_elegida", muestra=muestra, refuerzo_sap=refuerzo)


def _anuncios(filas: list[repo.EjemploPendiente]) -> list[tuple[str, dict[str, object]]]:
    """``(ejemplo_id, anuncio)``; el texto de los del golden sale de su fichero."""
    from services.ml_eval import load_golden_set

    golden = {}
    if any(f["procedencia"] == "golden" for f in filas):
        golden = {repo.PREFIJO_GOLDEN + e.id: e for e in load_golden_set()}
    anuncios: list[tuple[str, dict[str, object]]] = []
    for f in filas:
        anuncio: dict[str, object] = {**f, "id_externo": ID_NEUTRO}
        if f["procedencia"] == "golden":
            ejemplo = golden.get(f["ejemplo_id"])
            if ejemplo is None:
                continue  # se quitó del fichero después de encolarlo
            anuncio |= {
                "titulo": ejemplo.titulo,
                "descripcion": ejemplo.descripcion,
                "cpv": ejemplo.cpv,
                "importe": ejemplo.importe,
            }
        anuncios.append((f["ejemplo_id"], anuncio))
    return anuncios


def _leer(lectura: _LecturaLlm, anuncio: Mapping[str, object], model: str) -> Lectura:
    """Una lectura, anotando si ``model`` responde para que se le pueda relevar."""
    from llm.disponibilidad import anotar_respuesta

    try:
        leida = lectura(anuncio, model=model)
    except RespuestaVaciaError:
        anotar_respuesta(model, vacia=True)
        raise
    anotar_respuesta(model, vacia=False)
    return leida


def _anotar_vacias(vacias: list[str], modelos: tuple[str, ...]) -> bool:
    """Gasta un intento de los anuncios de ``vacias`` si ``modelos`` contestan.

    Si no contestan, el vacío es del proveedor y no se anota nada: una caída de
    un día dejaría fuera para siempre las pocas etiquetas humanas, que se leen
    primero. Sin ``modelos`` que sondear es que acaban de contestar.
    """
    from llm.disponibilidad import sondear

    if any(sondear(m) != "ok" for m in sorted(set(modelos))):
        return False
    for ejemplo_id in vacias:
        repo.anotar_fallo(ejemplo_id, version=VERSION)
    vacias.clear()
    return True


def _leer_lote(counts: ResumenPasada, modelos: tuple[str, str], presupuesto_s: float) -> None:
    """Lee pendientes hasta agotar el lote, el reloj o el presupuesto de gasto.

    Con varias respuestas vacías seguidas se cambia de modelo; si no hay otro y
    el proveedor no contesta, se deja la pasada.
    """
    from config import settings
    from llm.budget import LLMBudgetExceeded, get_budget_guard
    from llm.providers import LLMAuthError, LLMModelUnavailableError

    counts["modelos"] = list(modelos)
    vacias: list[str] = []
    guard = get_budget_guard()
    inicio = time.monotonic()
    filas = repo.pendientes(
        version=VERSION, limite=settings.LLM_CONSENSO_LOTE, max_intentos=MAX_INTENTOS
    )
    for ejemplo_id, anuncio in _anuncios(filas):
        if time.monotonic() - inicio >= presupuesto_s:
            counts["corte"] = "tiempo"
            return
        try:
            guard.check()
            a = _leer(lectura_a, anuncio, modelos[0])
            b = _leer(lectura_b, anuncio, modelos[1])
        except LLMBudgetExceeded as exc:
            counts["corte"] = f"presupuesto {exc.window}"
            return
        except (LLMAuthError, LLMModelUnavailableError) as exc:
            # Fallará igual en todo lo que queda, y no es culpa del anuncio.
            counts["errores"] += 1
            counts["corte"] = str(exc)
            return
        except RespuestaVaciaError:
            counts["errores"] += 1
            vacias.append(ejemplo_id)
            if len(vacias) < VACIAS_SEGUIDAS:
                continue
            relevo = elegir_modelos()
            if relevo is not None and relevo != modelos:
                modelos = relevo
                counts["modelos"] = list(modelos)
                vacias.clear()
            elif not _anotar_vacias(vacias, modelos):
                counts["corte"] = f"{len(vacias)} respuestas vacías seguidas"
                return
            continue
        except Exception as exc:
            counts["errores"] += 1
            repo.anotar_fallo(ejemplo_id, version=VERSION)
            log.warning("consenso_llm_fallo", ejemplo_id=ejemplo_id, error=str(exc))
            continue
        repo.guardar(ejemplo_id, a, b, modelo_a=modelos[0], modelo_b=modelos[1], version=VERSION)
        counts["leidos"] += 1
        counts["desacuerdos"] += int(None not in (a.es_ti, b.es_ti) and a.es_ti != b.es_ti)
        _anotar_vacias(vacias, ())
    if vacias:
        _anotar_vacias(vacias, modelos)


def ejecutar(*, presupuesto_s: float) -> ResumenPasada:
    """Una pasada: encola, lee lo que quepa y deja medida la calibración.

    La calibración se guarda en ``ops_events`` (``consenso_llm``) aunque no se
    haya leído nada: es la serie que dice desde cuándo cuenta o dejó de contar.
    """
    from observability.ops_events import record_event

    counts: ResumenPasada = {"leidos": 0, "desacuerdos": 0, "errores": 0}
    _preparar_cola()
    modelos = elegir_modelos()
    if modelos is None:
        counts["corte"] = "sin credencial de ningún proveedor LLM"
        log.warning("consenso_llm_sin_credencial")
    else:
        _leer_lote(counts, modelos, presupuesto_s)

    pares = repo.pares_calibracion()
    calibraciones = [calibrar("sap", pares), calibrar("es_ti", pares)]
    counts["calibracion"] = [c.as_dict() for c in calibraciones]
    record_event(
        "consenso_llm",
        value=float(sum(c.apta for c in calibraciones)),
        detail=json.dumps(counts, ensure_ascii=False),
    )
    log.info("consenso_llm_pasada", **counts)
    return counts


__all__ = [
    "COTA_MINIMA",
    "MIN_POR_CLASE",
    "Calibracion",
    "calibracion_vigente",
    "calibrar",
    "ejecutar",
    "ejemplo_sap",
    "elegir_modelos",
    "holdout_es_ti",
    "holdout_sap",
    "lectura_a",
    "lectura_b",
]
