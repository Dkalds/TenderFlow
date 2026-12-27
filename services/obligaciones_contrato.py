"""CU-49 — a qué obliga un contrato ganado, y si se está cumpliendo.

La ficha del pliego lee los niveles de servicio, las penalidades y las garantías
para decidir si presentarse, y al ganar se perdían: la cartera solo guarda
fechas e importe. Aquí se proponen, con su cita, y el equipo decide cuáles
sigue. Nada se acepta solo.

Dónde vive el estado
--------------------
En ``pursuit_events``, como el kit de presentación: aceptar, descartar, revisar
y corregir son eventos, y :func:`reducir` los pliega. Al aceptar se guarda la
obligación **entera** (texto, importe y citas): si la ficha se vuelve a extraer
con otra redacción, lo que el equipo aceptó no cambia debajo de él.

La próxima revisión es una tarea de ``pursuit_tasks``, enlazada desde el ledger:
de ahí salen la fila de la agenda y el aviso del vencimiento, sin otro calendario.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from db.repositories.cartera import CarteraRepository, FilaCartera
from db.repositories.pursuit_tasks import PursuitTasksRepository, TareaRow
from db.repositories.pursuits import ObligacionEventRow, PursuitRepository
from observability.logging import get_logger
from services.cartera import CarteraNoEncontradaError
from services.organizations import alcance_resuelto, require_active_member
from services.pursuit_tasks import create_task, delete_task, update_task
from shared.dates import a_fecha, hoy_peninsular
from shared.dto import (
    EstadoFichaObligaciones,
    ObligacionCambio,
    ObligacionContrato,
    ObligacionesContrato,
    ObligacionNueva,
    ProximaRevisionIn,
    RevisionNueva,
    RevisionObligacion,
    TipoObligacion,
)
from shared.tender_facts import EvidenceRef, FactItem, TenderFactSheet

log = get_logger(__name__)

_cartera = CarteraRepository()
_ledger = PursuitRepository()
_tareas = PursuitTasksRepository()

_ESPACIOS = re.compile(r"\s+")
#: Lo que cabe en un titular; el texto entero va en ``detalle``.
_MAX_TITULO = 160


class ObligacionNoEncontradaError(LookupError):
    """La clave no es de ninguna obligación de ese contrato."""


class ObligacionInvalidaError(ValueError):
    """El cambio no se puede aplicar a esa obligación."""


class _Contenido(BaseModel):
    """Lo que se guarda en el ledger al aceptar o añadir una obligación."""

    model_config = ConfigDict(extra="ignore")

    tipo: TipoObligacion
    titulo: str
    detalle: str | None = None
    importe_eur: float | None = None
    origen: Literal["pliego", "manual"]
    citas: list[EvidenceRef] = Field(default_factory=list)


class _Revision(BaseModel):
    """Una revisión tal como se escribe en el ledger."""

    model_config = ConfigDict(extra="ignore")

    fecha: date
    cumple: bool
    nota: str | None = None
    penalizacion_eur: float | None = None
    corrige: int | None = None


@dataclass
class EstadoObligacion:
    """Lo que dicen los eventos de una obligación, plegados."""

    contenido: _Contenido | None = None
    descartada: bool = False
    tarea_id: int | None = None
    revisiones: list[RevisionObligacion] = field(default_factory=list)


# ── Propuestas del pliego ────────────────────────────────────────────────────


def _clave(tipo: str, texto: str) -> str:
    plegado = _ESPACIOS.sub(" ", texto).strip().casefold()
    return f"{tipo}-{hashlib.sha256(plegado.encode()).hexdigest()[:16]}"


def _propuesta(
    tipo: TipoObligacion,
    hecho: FactItem,
    *,
    nombre: str | None = None,
    detalle: str | None = None,
    importe_eur: float | None = None,
) -> tuple[str, _Contenido]:
    descripcion = _ESPACIOS.sub(" ", hecho.description).strip()
    titulo = nombre or descripcion
    if len(titulo) > _MAX_TITULO:
        titulo = titulo[: _MAX_TITULO - 1].rstrip() + "…"
    partes = [parte for parte in (detalle, descripcion) if parte and parte != titulo]
    return _clave(tipo, f"{nombre or ''} {detalle or ''} {descripcion}"), _Contenido(
        tipo=tipo,
        titulo=titulo,
        detalle=" · ".join(partes) or None,
        importe_eur=importe_eur,
        origen="pliego",
        citas=hecho.evidence,
    )


def propuestas_de_ficha(facts: TenderFactSheet) -> dict[str, _Contenido]:
    """Las obligaciones que lee la ficha, por clave y en el orden del pliego.

    La clave sale del texto y no de la posición: una nueva extracción que
    reordene la lista no cambia de sitio lo que ya se descartó.
    """
    pares = [
        *(
            _propuesta("nivel_servicio", sla, nombre=sla.name, detalle=sla.target)
            for sla in facts.service_levels
        ),
        *(
            _propuesta("penalidad", hecho, importe_eur=hecho.amount_eur)
            for hecho in facts.penalties
        ),
        *(
            _propuesta("garantia", hecho, importe_eur=hecho.amount_eur)
            for hecho in facts.guarantees
        ),
    ]
    salida: dict[str, _Contenido] = {}
    for clave, contenido in pares:
        salida.setdefault(clave, contenido)
    return salida


# ── Reducción del ledger ─────────────────────────────────────────────────────


def reducir(filas: Sequence[ObligacionEventRow]) -> dict[str, EstadoObligacion]:
    """El estado de cada obligación, a partir de sus eventos en orden.

    Una corrección ocupa el sitio de la revisión que corrige, también si esa ya
    era una corrección. Un evento ilegible se salta y se registra: no puede
    dejar sin obligaciones al contrato entero.
    """
    estados: dict[str, EstadoObligacion] = {}
    #: De qué posición de ``revisiones`` responde cada id de evento.
    posicion: dict[int, int] = {}
    for fila in filas:
        try:
            payload = json.loads(fila["payload_json"])
            clave, accion = str(payload["clave"]), payload["accion"]
            estado = estados.setdefault(clave, EstadoObligacion())
            if accion in ("vigente", "descartada"):
                if payload.get("contenido") is not None:
                    estado.contenido = _Contenido.model_validate(payload["contenido"])
                estado.descartada = accion == "descartada"
                if estado.descartada:
                    estado.tarea_id = None
            elif accion == "tarea":
                estado.tarea_id = int(payload["tarea_id"])
            elif accion == "revision":
                _plegar_revision(estado, posicion, fila, _Revision.model_validate(payload))
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            log.warning("obligacion_evento_ilegible", evento_id=fila["id"], error=str(exc)[:200])
    for estado in estados.values():
        estado.revisiones.sort(key=lambda r: (r.fecha, r.id), reverse=True)
    return estados


def _plegar_revision(
    estado: EstadoObligacion,
    posicion: dict[int, int],
    fila: ObligacionEventRow,
    leida: _Revision,
) -> None:
    sitio = posicion.get(leida.corrige) if leida.corrige is not None else None
    revision = RevisionObligacion(
        id=fila["id"],
        fecha=leida.fecha,
        cumple=leida.cumple,
        nota=leida.nota,
        penalizacion_eur=leida.penalizacion_eur,
        registrada_por=fila["actor_name"],
        corregida=sitio is not None,
    )
    if sitio is None:
        posicion[fila["id"]] = len(estado.revisiones)
        estado.revisiones.append(revision)
    else:
        posicion[fila["id"]] = sitio
        estado.revisiones[sitio] = revision


# ── Lectura ──────────────────────────────────────────────────────────────────


def _ficha(licitacion_id: str) -> tuple[EstadoFichaObligaciones, str, dict[str, _Contenido]]:
    """Estado de la ficha, expediente de sus documentos y lo que propone."""
    from services.rag.fact_sheet import get_fact_sheet

    record = get_fact_sheet(licitacion_id)
    if record is None or record.status == "pending":
        return "sin_ficha", licitacion_id, {}
    if record.facts is None:
        return "fallida", record.licitacion_id, {}
    return "extraida", record.licitacion_id, propuestas_de_ficha(record.facts)


def _obligacion(
    clave: str,
    contenido: _Contenido,
    estado: EstadoObligacion | None,
    tareas: Mapping[int, TareaRow],
) -> ObligacionContrato:
    tarea = tareas.get(estado.tarea_id) if estado and estado.tarea_id is not None else None
    abierta = tarea if tarea and tarea["estado"] in ("pendiente", "en_curso") else None
    return ObligacionContrato(
        clave=clave,
        **contenido.model_dump(),
        revisiones=estado.revisiones if estado else [],
        proxima_revision=a_fecha(abierta["vence"]) if abierta else None,
        responsable_user_id=abierta["responsable_user_id"] if abierta else None,
        responsable_name=abierta["responsable_name"] if abierta else None,
    )


def _componer(contrato: FilaCartera) -> ObligacionesContrato:
    organizacion, pursuit_id = contrato["organization_id"], contrato["pursuit_id"]
    estados = reducir(_ledger.obligacion_events(organizacion, pursuit_id))
    estado_ficha, expediente, propuestas = _ficha(contrato["licitacion_id"])
    tareas = {t["id"]: t for t in _tareas.list_by_pursuit(organizacion, pursuit_id)}
    vigentes: list[ObligacionContrato] = []
    descartadas: list[ObligacionContrato] = []
    for clave, estado in estados.items():
        if estado.contenido is not None:
            destino = descartadas if estado.descartada else vigentes
            destino.append(_obligacion(clave, estado.contenido, estado, tareas))
    importes = [
        revision.penalizacion_eur
        for estado in estados.values()
        for revision in estado.revisiones
        if revision.penalizacion_eur is not None
    ]
    # Lo que toca revisar primero va arriba; lo que no tiene fecha, al final.
    vigentes.sort(key=lambda o: (o.proxima_revision is None, o.proxima_revision or date.max))
    return ObligacionesContrato(
        cartera_id=contrato["id"],
        licitacion_id=expediente,
        estado_ficha=estado_ficha,
        propuestas=[
            _obligacion(clave, contenido, None, {})
            for clave, contenido in propuestas.items()
            if clave not in estados
        ],
        vigentes=vigentes,
        descartadas=descartadas,
        penalizaciones_eur=round(sum(importes), 2) if importes else None,
    )


def _contrato(organization_id: int, cartera_id: int) -> FilaCartera:
    contrato = _cartera.get(organization_id, cartera_id)
    if contrato is None:
        raise CarteraNoEncontradaError("Contrato no encontrado en la cartera.")
    return contrato


def obligaciones_de_contrato(
    user_id: int, cartera_id: int, *, organization_id: int | None = None
) -> ObligacionesContrato:
    """Las obligaciones de un contrato de la cartera de la organización."""
    with alcance_resuelto(user_id, organization_id) as (resuelta, _rol):
        return _componer(_contrato(resuelta, cartera_id))


# ── Escritura ────────────────────────────────────────────────────────────────


def _comprobar_proxima(organization_id: int, entrada: ProximaRevisionIn) -> None:
    """Fecha y persona, **antes** de escribir: el ledger no se deshace."""
    if entrada.responsable_user_id is not None:
        require_active_member(organization_id, entrada.responsable_user_id)
    if entrada.proxima_revision is not None and entrada.proxima_revision < hoy_peninsular():
        raise ObligacionInvalidaError("La próxima revisión no puede ser una fecha pasada.")


def _anotar(
    contrato: FilaCartera,
    user_id: int,
    clave: str,
    accion: Literal["vigente", "descartada", "revision", "tarea"],
    datos: Mapping[str, object] | None = None,
    *,
    tarea_id: int | None = None,
) -> None:
    payload: dict[str, object] = {**(datos or {}), "clave": clave, "accion": accion}
    if tarea_id is not None:
        payload["tarea_id"] = tarea_id
    _ledger.append_obligacion_event(
        organization_id=contrato["organization_id"],
        pursuit_id=contrato["pursuit_id"],
        actor_user_id=user_id,
        payload=payload,
        tarea_id=tarea_id,
    )


def _tarea_abierta(contrato: FilaCartera, tarea_id: int | None) -> TareaRow | None:
    if tarea_id is None:
        return None
    tarea = _tareas.get(contrato["organization_id"], tarea_id, pursuit_id=contrato["pursuit_id"])
    return tarea if tarea and tarea["estado"] in ("pendiente", "en_curso") else None


def _fechar_revision(
    contrato: FilaCartera,
    user_id: int,
    clave: str,
    titulo: str,
    tarea_id: int | None,
    entrada: ProximaRevisionIn,
) -> None:
    """Pone la próxima revisión en su tarea: la abierta si la hay, o una nueva."""
    if entrada.proxima_revision is None:
        return
    organizacion, pursuit_id = contrato["organization_id"], contrato["pursuit_id"]
    vence = entrada.proxima_revision.isoformat()
    abierta = _tarea_abierta(contrato, tarea_id)
    if abierta is not None:
        update_task(
            user_id,
            pursuit_id,
            abierta["id"],
            organization_id=organizacion,
            vence=vence,
            responsable_user_id=entrada.responsable_user_id,
            limpiar_responsable=entrada.responsable_user_id is None,
        )
        return
    tarea = create_task(
        user_id,
        pursuit_id,
        titulo=f"Revisar: {titulo}",
        responsable_user_id=entrada.responsable_user_id,
        vence=vence,
        organization_id=organizacion,
    )
    _anotar(contrato, user_id, clave, "tarea", tarea_id=tarea["id"])


def anadir_obligacion(
    user_id: int, cartera_id: int, alta: ObligacionNueva, *, organization_id: int | None = None
) -> ObligacionesContrato:
    """Añade a mano una obligación que la ficha no leyó."""
    with alcance_resuelto(user_id, organization_id, write=True) as (resuelta, _rol):
        contrato = _contrato(resuelta, cartera_id)
        _comprobar_proxima(resuelta, alta)
        clave = f"manual-{uuid.uuid4().hex}"
        contenido = _Contenido(
            tipo=alta.tipo,
            titulo=alta.titulo,
            detalle=alta.detalle or None,
            importe_eur=alta.importe_eur,
            origen="manual",
        )
        guardado = {"contenido": contenido.model_dump(mode="json")}
        _anotar(contrato, user_id, clave, "vigente", guardado)
        _fechar_revision(contrato, user_id, clave, contenido.titulo, None, alta)
        return _componer(contrato)


def cambiar_obligacion(
    user_id: int,
    cartera_id: int,
    clave: str,
    cambio: ObligacionCambio,
    *,
    organization_id: int | None = None,
) -> ObligacionesContrato:
    """Acepta, descarta o recupera una obligación, y fecha su próxima revisión.

    Repetir el estado que ya tiene no escribe otro evento: fechar la revisión de
    una vigente es un cambio de su tarea, no una segunda aceptación.
    """
    with alcance_resuelto(user_id, organization_id, write=True) as (resuelta, _rol):
        contrato = _contrato(resuelta, cartera_id)
        _comprobar_proxima(resuelta, cambio)
        eventos = _ledger.obligacion_events(resuelta, contrato["pursuit_id"])
        estado = reducir(eventos).get(clave) or EstadoObligacion()
        nueva = estado.contenido is None
        contenido = estado.contenido or _ficha(contrato["licitacion_id"])[2].get(clave)
        if contenido is None:
            raise ObligacionNoEncontradaError("Esa obligación no está en este contrato.")
        descartar = cambio.estado == "descartada"
        if nueva or estado.descartada != descartar:
            guardado = {"contenido": contenido.model_dump(mode="json")} if nueva else None
            _anotar(contrato, user_id, clave, cambio.estado, guardado)
        if descartar:
            abierta = _tarea_abierta(contrato, estado.tarea_id)
            if abierta is not None:
                delete_task(
                    user_id, contrato["pursuit_id"], abierta["id"], organization_id=resuelta
                )
        else:
            _fechar_revision(contrato, user_id, clave, contenido.titulo, estado.tarea_id, cambio)
        return _componer(contrato)


def registrar_revision(
    user_id: int,
    cartera_id: int,
    clave: str,
    revision: RevisionNueva,
    *,
    organization_id: int | None = None,
) -> ObligacionesContrato:
    """Registra una revisión, o corrige otra con un evento nuevo.

    Una revisión nueva cierra la tarea que la recordaba; si trae la siguiente
    fecha, abre otra. Una corrección no toca la tarea salvo que traiga fecha:
    enmendar la nota del mes pasado no da por hecha la de este.
    """
    with alcance_resuelto(user_id, organization_id, write=True) as (resuelta, _rol):
        contrato = _contrato(resuelta, cartera_id)
        _comprobar_proxima(resuelta, revision)
        if revision.fecha > hoy_peninsular():
            raise ObligacionInvalidaError("La fecha de la revisión no puede ser futura.")
        eventos = _ledger.obligacion_events(resuelta, contrato["pursuit_id"])
        estado = reducir(eventos).get(clave)
        if estado is None or estado.contenido is None:
            raise ObligacionNoEncontradaError("Acepta la obligación antes de revisarla.")
        if estado.descartada:
            raise ObligacionInvalidaError("La obligación está descartada: recupérala primero.")
        if revision.corrige is not None and revision.corrige not in {
            r.id for r in estado.revisiones
        }:
            raise ObligacionInvalidaError(
                "Esa revisión ya no es la última versión. Vuelve a cargar las obligaciones."
            )
        leida = _Revision.model_validate(revision.model_dump(exclude={"nota"}))
        leida.nota = revision.nota or None
        _anotar(contrato, user_id, clave, "revision", leida.model_dump(mode="json"))
        tarea_id = estado.tarea_id
        abierta = _tarea_abierta(contrato, tarea_id)
        if revision.corrige is None and abierta is not None:
            update_task(
                user_id,
                contrato["pursuit_id"],
                abierta["id"],
                organization_id=resuelta,
                estado="hecha",
            )
            tarea_id = None
        _fechar_revision(contrato, user_id, clave, estado.contenido.titulo, tarea_id, revision)
        return _componer(contrato)
