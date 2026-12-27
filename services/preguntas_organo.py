"""Las preguntas al órgano de una oportunidad (CU-48).

El equipo anota dudas, adopta o descarta las que propone
:mod:`services.dudas_pliego`, y registra cuándo se enviaron y qué contestaron.
**El envío lo hace la persona** en la plataforma del órgano: aquí no se manda
nada, y «enviada» es lo que alguien dice que hizo, con su fecha.

Dónde vive
----------
En ``pursuit_events``, con tipo ``pregunta_organo``, como el kit de presentación.
Cada evento lleva la ``clave`` de la pregunta y lo que cambia: el texto, o el
estado con todas sus fechas y su respuesta. Lo vigente es la suma de todos, en
orden. Así corregir una fecha o una respuesta no borra lo que había: queda quién
dijo qué y cuándo.

Una propuesta adoptada o descartada guarda en su primer evento el texto y las
citas de ese momento: si el órgano rectifica el pliego, la contradicción deja de
detectarse, pero la pregunta que se le hizo sigue diciendo a qué se refería.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from db.connection import lecturas_agrupadas
from db.repositories.documentos import DocumentosRepository
from db.repositories.pursuits import PreguntaEventRow, PursuitRepository
from observability.logging import get_logger
from services.dudas_pliego import (
    CitaDuda,
    CodigoDuda,
    DudaPliego,
    MaterialDudas,
    PlazoPreguntas,
    detectar_dudas,
    leer_material,
    plazo_para_preguntar,
)
from services.kit_presentacion import EstadoFicha
from services.organizations import alcance_resuelto
from services.pursuits import PursuitNotFoundError, PursuitValidationError
from shared.dates import hoy_peninsular
from shared.tender_facts import TenderFactSheet

log = get_logger(__name__)

_repo = PursuitRepository()
_docs = DocumentosRepository()

__all__ = [
    "CambiosPregunta",
    "EstadoPregunta",
    "LecturaPreguntas",
    "PreguntaOrgano",
    "PreguntaOrganoCrear",
    "PreguntasOrgano",
    "cambiar_pregunta",
    "crear_pregunta",
    "leer_preguntas",
    "reducir_eventos",
    "revisar_preguntas",
]

EstadoPregunta = Literal["borrador", "enviada", "respondida", "descartada"]

_MAX_TEXTO = 4_000
#: Postgres no admite el NUL. Patrón y no ``SafeStr`` por lo mismo que en
#: ``shared/dto/obligaciones.py``: con él un texto en blanco pasaría ``min_length``.
_SIN_NUL = r"^[^\x00]*$"


class CambiosPregunta(BaseModel):
    """Lo que se puede cambiar de una pregunta. Lo que no viaja no se toca."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    texto: str | None = Field(default=None, min_length=1, max_length=_MAX_TEXTO, pattern=_SIN_NUL)
    estado: EstadoPregunta | None = None
    #: Qué día se envió, según quien la envió.
    enviada_el: date | None = None
    #: La contestación del órgano. Vacía, la borra.
    respuesta: str | None = Field(default=None, max_length=_MAX_TEXTO, pattern=_SIN_NUL)
    respondida_el: date | None = None
    #: Documento del expediente donde el órgano contestó; lo elige la persona.
    documento_id: int | None = Field(default=None, ge=1)


class PreguntaOrganoCrear(BaseModel):
    """Una duda propia (``texto``) o una propuesta que se adopta o se descarta."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    texto: str | None = Field(default=None, min_length=1, max_length=_MAX_TEXTO, pattern=_SIN_NUL)
    propuesta: str | None = Field(default=None, max_length=80, pattern=_SIN_NUL)
    descartar: bool = False


class _Evento(CambiosPregunta):
    """El ``payload`` de un evento del ledger."""

    model_config = ConfigDict(extra="ignore")

    clave: str = Field(min_length=1, max_length=80)
    codigo: CodigoDuda | None = None
    citas: list[CitaDuda] | None = None


class PreguntaOrgano(BaseModel):
    """Una pregunta con su estado vigente."""

    model_config = ConfigDict(extra="forbid")

    clave: str
    estado: EstadoPregunta = "borrador"
    texto: str
    #: Qué contradicción la propuso; ``None`` si la anotó el equipo.
    codigo: CodigoDuda | None = None
    citas: list[CitaDuda] = Field(default_factory=list)
    enviada_el: date | None = None
    respuesta: str | None = None
    respondida_el: date | None = None
    documento_id: int | None = None
    creada_por: int | None = None
    creada_en: str
    actualizada_por: int | None = None
    actualizada_en: str


class PreguntasOrgano(BaseModel):
    """Todo lo que hay que saber para preguntar al órgano."""

    model_config = ConfigDict(extra="forbid")

    pursuit_id: int
    licitacion_id: str
    preguntas: list[PreguntaOrgano] = Field(default_factory=list)
    #: Contradicciones detectadas que nadie ha adoptado ni descartado.
    propuestas: list[DudaPliego] = Field(default_factory=list)
    #: La revisión falló: «sin propuestas» no significa «sin contradicciones».
    revision_fallida: bool = False
    #: Hasta cuándo se puede preguntar; ``None`` si el pliego no lo dice o no se leyó.
    plazo: PlazoPreguntas | None = None
    plazo_vencido: bool = False
    #: Sin ficha del pliego hay menos que contrastar y no se sabe el plazo.
    estado_ficha: EstadoFicha = "sin_ficha"
    #: El expediente en la plataforma del órgano, que es donde se envían.
    enlace_oficial: str | None = None


# ── Ledger ──────────────────────────────────────────────────────────────────


def reducir_eventos(filas: Sequence[PreguntaEventRow]) -> dict[str, PreguntaOrgano]:
    """Las preguntas por clave, sumando los eventos en orden.

    Un evento ilegible, o de una clave que nunca se creó con texto, se salta: el
    ledger es append-only y una fila mala no puede dejar sin lista a nadie.
    """
    preguntas: dict[str, PreguntaOrgano] = {}
    for fila in filas:
        try:
            evento = _Evento.model_validate(json.loads(fila["payload_json"]))
        except (ValidationError, ValueError):
            log.warning("pregunta_evento_ilegible")
            continue
        cambios: dict[str, object] = {
            campo: getattr(evento, campo) for campo in evento.model_fields_set if campo != "clave"
        }
        sello = {
            "actualizada_por": fila["actor_user_id"],
            "actualizada_en": str(fila["created_at"]),
        }
        actual = preguntas.get(evento.clave)
        if actual is not None:
            preguntas[evento.clave] = actual.model_copy(update={**cambios, **sello})
        elif evento.texto:
            preguntas[evento.clave] = PreguntaOrgano.model_validate(
                {
                    **{k: v for k, v in cambios.items() if v is not None},
                    "clave": evento.clave,
                    "creada_por": fila["actor_user_id"],
                    "creada_en": str(fila["created_at"]),
                    **sello,
                }
            )
    return preguntas


# ── Lectura ─────────────────────────────────────────────────────────────────


def _ficha(licitacion_id: str) -> tuple[EstadoFicha, TenderFactSheet | None]:
    from services.rag.fact_sheet import get_fact_sheet

    registro = get_fact_sheet(licitacion_id)
    if registro is None or registro.status == "pending":
        return "sin_ficha", None
    return ("fallida", None) if registro.facts is None else ("extraida", registro.facts)


@dataclass(frozen=True)
class LecturaPreguntas:
    """Lo leído de la base, para contrastar el pliego ya sin conexión."""

    pursuit_id: int
    licitacion_id: str
    preguntas: dict[str, PreguntaOrgano]
    estado_ficha: EstadoFicha
    #: ``None`` si el pliego no se pudo leer.
    material: MaterialDudas | None


def _licitacion_de(organization_id: int, pursuit_id: int) -> str:
    fila = _repo.get(organization_id, pursuit_id)
    if fila is None:
        raise PursuitNotFoundError("Oportunidad no encontrada.")
    return fila["licitacion_id"]


def leer_preguntas(
    user_id: int, pursuit_id: int, *, organization_id: int | None = None
) -> LecturaPreguntas:
    """Lo anotado y el pliego con que contrastarlo. Solo lecturas: va en ``run_db``."""
    with alcance_resuelto(user_id, organization_id) as (org, _), lecturas_agrupadas():
        licitacion_id = _licitacion_de(org, pursuit_id)
        preguntas = reducir_eventos(_repo.pregunta_events(org, pursuit_id))
        estado: EstadoFicha = "sin_ficha"
        material: MaterialDudas | None = None
        try:
            estado, ficha = _ficha(licitacion_id)
            material = leer_material(licitacion_id, ficha)
        except Exception:
            # Lo que el equipo ya anotó no puede depender de que se lea el pliego.
            log.warning("dudas_pliego_error", licitacion_id=licitacion_id, exc_info=True)
        return LecturaPreguntas(pursuit_id, licitacion_id, preguntas, estado, material)


def revisar_preguntas(lectura: LecturaPreguntas) -> PreguntasOrgano:
    """Las preguntas, las propuestas y el plazo. Sin base de datos: va en ``run_cpu``."""
    material = lectura.material or MaterialDudas()
    dudas: list[DudaPliego] | None = None
    if lectura.material is not None:
        try:
            dudas = detectar_dudas(material)
        except Exception:
            log.warning("dudas_pliego_error", licitacion_id=lectura.licitacion_id, exc_info=True)
    plazo = plazo_para_preguntar(material)
    return PreguntasOrgano(
        pursuit_id=lectura.pursuit_id,
        licitacion_id=lectura.licitacion_id,
        preguntas=list(lectura.preguntas.values()),
        propuestas=[d for d in dudas or [] if d.clave not in lectura.preguntas],
        revision_fallida=dudas is None,
        plazo=plazo,
        plazo_vencido=bool(plazo and plazo.fecha and plazo.fecha < hoy_peninsular()),
        estado_ficha=lectura.estado_ficha,
        enlace_oficial=material.enlace,
    )


# ── Escritura ───────────────────────────────────────────────────────────────


def _anotar(
    organization_id: int,
    pursuit_id: int,
    user_id: int,
    payload: Mapping[str, object],
    idempotency_key: str | None = None,
) -> PreguntaOrgano:
    """Escribe el evento y devuelve la pregunta como queda."""
    _repo.append_pregunta_event(
        organization_id=organization_id,
        pursuit_id=pursuit_id,
        actor_user_id=user_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    return reducir_eventos(_repo.pregunta_events(organization_id, pursuit_id))[
        str(payload["clave"])
    ]


def crear_pregunta(
    user_id: int,
    pursuit_id: int,
    body: PreguntaOrganoCrear,
    revision: PreguntasOrgano | None = None,
    *,
    organization_id: int | None = None,
) -> PreguntaOrgano:
    """Anota una duda propia, o adopta o descarta una propuesta.

    De una propuesta solo viaja su clave: el texto y las citas salen de
    ``revision``, la que acaba de hacer el servidor (:func:`revisar_preguntas`),
    que es quien puede afirmar de dónde salen.
    """
    if (body.texto is None) == (body.propuesta is None):
        raise PursuitValidationError("Escribe la pregunta o elige una de las propuestas.")
    if body.descartar and body.propuesta is None:
        raise PursuitValidationError("Solo se descarta una propuesta.")
    with alcance_resuelto(user_id, organization_id, write=True) as (org, _):
        _licitacion_de(org, pursuit_id)
        if body.propuesta is None:
            propia = {"clave": f"m:{uuid4().hex}", "texto": body.texto, "estado": "borrador"}
            return _anotar(org, pursuit_id, user_id, propia)
        existentes = reducir_eventos(_repo.pregunta_events(org, pursuit_id))
        if body.propuesta in existentes:
            # Otra persona se adelantó: se enseña lo que hay, no se pisa.
            return existentes[body.propuesta]
        propuestas = revision.propuestas if revision else []
        duda = next((d for d in propuestas if d.clave == body.propuesta), None)
        if duda is None:
            raise PursuitValidationError(
                "No se ha podido revisar el pliego. Inténtalo de nuevo."
                if revision is None or revision.revision_fallida
                else "Esa propuesta ya no está: el pliego o el anuncio han cambiado."
            )
        payload = {
            "clave": duda.clave,
            "codigo": duda.codigo,
            "texto": duda.texto,
            "estado": "descartada" if body.descartar else "borrador",
            "citas": [c.model_dump(mode="json") for c in duda.citas],
        }
        return _anotar(org, pursuit_id, user_id, payload, f"pregunta:{duda.clave}")


def _validar(
    resultado: PreguntaOrgano, cambios: CambiosPregunta, licitacion_id: str, hoy: date
) -> None:
    """Que el estado que queda se sostenga: una fecha que exista y una respuesta que leer."""
    if resultado.estado == "enviada" and resultado.enviada_el is None:
        raise PursuitValidationError("Di qué día se envió la pregunta.")
    if resultado.estado == "respondida":
        if not resultado.respuesta and resultado.documento_id is None:
            raise PursuitValidationError(
                "Escribe la respuesta o enlaza el documento en el que contesta el órgano."
            )
        if resultado.respondida_el is None:
            raise PursuitValidationError("Di qué día respondió el órgano.")
    for fecha in (cambios.enviada_el, cambios.respondida_el):
        if fecha is not None and fecha > hoy:
            raise PursuitValidationError("La fecha no puede ser posterior a hoy.")
    if (
        resultado.enviada_el
        and resultado.respondida_el
        and resultado.respondida_el < resultado.enviada_el
    ):
        raise PursuitValidationError("La respuesta no puede ser anterior al envío.")
    if cambios.documento_id is not None:
        from services.dedupe import expediente_del_pliego

        documentos = _docs.versiones_del_pliego(expediente_del_pliego(licitacion_id))
        if cambios.documento_id not in {d["id"] for d in documentos}:
            raise PursuitValidationError("Ese documento no es de este expediente.")


#: Lo que deja de ser cierto al volver a cada estado.
_SIN_RESPUESTA: dict[str, object] = {
    "respuesta": None,
    "respondida_el": None,
    "documento_id": None,
}
_AL_VOLVER: dict[EstadoPregunta, dict[str, object]] = {
    "borrador": {"enviada_el": None, **_SIN_RESPUESTA},
    "enviada": _SIN_RESPUESTA,
}
#: Los campos que solo tienen sentido con un estado.
_DEL_ESTADO = ("enviada_el", *_SIN_RESPUESTA)


def cambiar_pregunta(
    user_id: int,
    pursuit_id: int,
    clave: str,
    cambios: CambiosPregunta,
    *,
    organization_id: int | None = None,
) -> PreguntaOrgano:
    """Corrige el texto o mueve el estado. Siempre como un evento más.

    Un cambio de estado se escribe **entero**, con sus fechas y su respuesta
    aunque no difieran de lo leído: si otra persona ha cambiado la pregunta
    entretanto, queda uno de los dos estados y no una mezcla de ambos.
    """
    pedidos: dict[str, object] = cambios.model_dump(exclude_unset=True)
    if "respuesta" in pedidos:
        pedidos["respuesta"] = pedidos["respuesta"] or None
    if not pedidos:
        raise PursuitValidationError("No hay nada que cambiar.")
    if any(pedidos.get(campo, "") is None for campo in ("texto", "estado")):
        raise PursuitValidationError("La pregunta no puede quedarse sin texto ni sin estado.")
    if cambios.estado is None and any(campo in pedidos for campo in _DEL_ESTADO):
        raise PursuitValidationError("Di también en qué estado queda la pregunta.")
    with alcance_resuelto(user_id, organization_id, write=True) as (org, _):
        licitacion_id = _licitacion_de(org, pursuit_id)
        actual = reducir_eventos(_repo.pregunta_events(org, pursuit_id)).get(clave)
        if actual is None:
            raise PursuitNotFoundError("Esa pregunta no está en esta oportunidad.")
        if cambios.estado is not None:
            pedidos |= _AL_VOLVER.get(cambios.estado, {})
        resultado = actual.model_copy(update=pedidos)
        if resultado == actual:
            return actual
        _validar(resultado, cambios, licitacion_id, hoy_peninsular())
        if cambios.estado is not None:
            pedidos |= {campo: getattr(resultado, campo) for campo in _DEL_ESTADO}
            if cambios.estado == actual.estado:
                # El historial distingue corregir una respuesta de registrarla.
                pedidos["correccion"] = True
        payload = {c: v.isoformat() if isinstance(v, date) else v for c, v in pedidos.items()}
        return _anotar(org, pursuit_id, user_id, {"clave": clave, **payload})
