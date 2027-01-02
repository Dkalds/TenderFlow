"""Los plazos del pliego de cada oportunidad, leídos en lote.

Une las oportunidades vivas con su ficha del pliego y aplica
:mod:`services.plazos_pliego`. Lo comparten la agenda, los recordatorios y el
calendario suscrito, para que los tres enseñen los mismos plazos.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from pydantic import ValidationError

from db.repositories.pursuits import HitosPursuitRow, PlazoLegalPursuitRow, PursuitRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from observability.errores import ContadorDeErrores
from observability.logging import get_logger
from observability.runtime_metrics import pipeline_runs_errores_total
from services.condiciones_oficiales import fecha_del_anuncio
from services.dedupe import expedientes_del_pliego
from services.plazos_pliego import (
    PLAZOS_LEGALES,
    Anclas,
    HitoPliego,
    hitos_del_pliego,
    pendientes,
)
from services.preaviso_prorroga import (
    ClausulaProrroga,
    clausulas_de_prorroga,
    hito_de_preaviso,
    preaviso_de,
)
from services.pursuit_awards import identidad_fiscal_o_vacia, sugerir_resultado
from services.pursuits_agenda import (
    _banda_de_pursuit,
    _campos_pursuit,
    _plazo_del_expediente,
    _urgencia,
)
from services.recurso_adjudicacion import (
    estado_guardado,
    hito_de_recurso,
    perdida_ante_otra,
    recurso_contra_adjudicacion,
)
from shared.dates import a_fecha
from shared.dto import AgendaBanda, AgendaHito, PipelineAgendaItem, PursuitAdjudicatario
from shared.tender_facts import DeadlineFact

log = get_logger(__name__)
_contar_error = ContadorDeErrores("pipeline_runs", pipeline_runs_errores_total)

#: Cuánto tiempo tras ganar se siguen enseñando los plazos del adjudicatario:
#: cubre los 15 días hábiles de la formalización y algo de retraso.
_DIAS_TRAS_GANAR = 45
#: Cuánto tras perder puede quedar plazo para recurrir: un mes desde una
#: notificación que llega semanas después de adjudicar.
_DIAS_TRAS_PERDER = 90


@dataclass(frozen=True)
class HitoDePursuit:
    """Un hito pendiente con su oportunidad y el expediente del que es el pliego."""

    fila: HitosPursuitRow
    hito: HitoPliego
    expediente_pliego: str
    #: Tramo de la oportunidad en la agenda; el de un hito que no tiene fecha.
    banda: AgendaBanda


def _hechos_validos(licitacion_id: str, crudos: Sequence[object]) -> list[DeadlineFact]:
    hechos: list[DeadlineFact] = []
    for crudo in crudos:
        try:
            hechos.append(DeadlineFact.model_validate(crudo))
        except ValidationError:
            # Una ficha antigua con otra forma no puede tumbar la agenda entera.
            log.warning("hito_pliego_invalido", licitacion_id=licitacion_id)
    return hechos


def hitos_pendientes(
    hoy: date,
    *,
    organization_id: int | None = None,
    miembro_user_id: int | None = None,
    responsible_user_id: int | None = None,
    tecnologias: Sequence[str] | None = None,
    ccaas: Sequence[str] | None = None,
) -> Iterator[HitoDePursuit]:
    """Lo que el pliego, y después la ley, dan de plazo a cada oportunidad del ámbito.

    Por páginas de oportunidades, sin tenerlas todas en memoria: los
    recordatorios recorren las de todas las organizaciones. Cada página son tres
    lecturas: las filas, de qué expediente es el pliego de cada una y sus plazos.
    """
    ultimo, quedan = 0, True
    while quedan:
        filas, quedan = PursuitRepository().hito_rows(
            ganadas_desde=(hoy - timedelta(days=_DIAS_TRAS_GANAR)).isoformat(),
            organization_id=organization_id,
            miembro_user_id=miembro_user_id,
            responsible_user_id=responsible_user_id,
            tecnologias=tecnologias,
            ccaas=ccaas,
            despues_de=ultimo,
        )
        if filas:
            ultimo = filas[-1]["pursuit_id"]
            yield from _hitos_de(filas, hoy)

    ultimo, quedan = 0, True
    while quedan:
        legales, quedan = PursuitRepository().plazo_legal_rows(
            hoy=hoy.isoformat(),
            perdidas_desde=(hoy - timedelta(days=_DIAS_TRAS_PERDER)).isoformat(),
            organization_id=organization_id,
            miembro_user_id=miembro_user_id,
            responsible_user_id=responsible_user_id,
            tecnologias=tecnologias,
            ccaas=ccaas,
            despues_de=ultimo,
        )
        if legales:
            ultimo = legales[-1]["pursuit_id"]
            yield from _plazos_legales_de(legales, hoy)


def _plazos_legales_de(filas: Sequence[PlazoLegalPursuitRow], hoy: date) -> Iterator[HitoDePursuit]:
    """Lo que da la ley: recurrir la adjudicación y el preaviso de la prórroga."""
    clausulas = clausulas_de_prorroga(
        {f["licitacion_id"]: f["prorroga_descripcion"] for f in filas if f["status"] == "won"}
    )
    for fila in filas:
        try:
            clausula = clausulas.get(fila["licitacion_id"])
            hito = (
                _hito_del_preaviso(fila, clausula, hoy)
                if fila["status"] == "won"
                else _hito_del_recurso(fila, hoy)
            )
        except Exception:
            # Como en los del pliego: una fila no deja sin aviso a las demás.
            _contar_error("plazos_legales")
            log.warning("plazo_legal_fila_fallida", pursuit_id=fila["pursuit_id"], exc_info=True)
            continue
        if hito is not None:
            expediente = clausula.expediente_pliego if clausula else fila["licitacion_id"]
            yield HitoDePursuit(fila, hito, expediente, "sin_fecha")


def _hito_del_preaviso(
    fila: PlazoLegalPursuitRow, clausula: ClausulaProrroga | None, hoy: date
) -> HitoPliego | None:
    preaviso = preaviso_de(
        clausula,
        fecha_inicio=fila["cartera_inicio"],
        fecha_fin=fila["cartera_fin"],
        fecha_fin_origen=fila["cartera_fin_origen"],
        prorrogas_aplicadas=fila["prorrogas_aplicadas"] or 0,
        ccaa=fila["ccaa"],
        hoy=hoy,
    )
    return hito_de_preaviso(preaviso, fila["cartera_fin"]) if preaviso else None


def _hito_del_recurso(fila: PlazoLegalPursuitRow, hoy: date) -> HitoPliego | None:
    # En un SDA vivo, la adjudicación es de las empresas que ya entraron.
    if fila["admite_empresas"]:
        return None
    hito = hito_de_recurso(
        recurso_contra_adjudicacion(
            tipo_contrato=fila["tipo_contrato"],
            valor_estimado=fila["valor_estimado"],
            nuts_code=fila["nuts_code"],
            tramitacion=fila["tramitacion"],
            sistema_contratacion=fila["sistema_contratacion"],
            fondos_codigos=fila["fondos_codigos"],
            fuente=fila["fuente"],
            adjudicada_el=a_fecha(fila["adjudicada_el"]),
            estado=estado_guardado(fila["recurso_json"]),
            hoy=hoy,
        )
    )
    if hito is None:
        return None
    # La identidad fiscal es otra lectura: solo con un plazo vivo y sin cerrar.
    resultado = None
    if fila["status"] == "submitted":
        resultado = sugerir_resultado(
            [PursuitAdjudicatario(nombre="", nif=nif) for nif in fila["adjudicatarios_nif"]],
            identidad_fiscal_o_vacia(fila["organization_id"], evento="plazo_recurso_error"),
        )
    return (
        hito if perdida_ante_otra(fila["status"], fila["outcome_reason_code"], resultado) else None
    )


def _hitos_de(filas: Sequence[HitosPursuitRow], hoy: date) -> Iterator[HitoDePursuit]:
    expedientes = expedientes_del_pliego(sorted({fila["licitacion_id"] for fila in filas}))
    leidos = TenderFactSheetsRepository().hechos_de_plazo(sorted(set(expedientes.values())))

    for fila in filas:
        expediente = expedientes[fila["licitacion_id"]]
        if expediente not in leidos:
            continue
        crudos, retirados = leidos[expediente]
        try:
            hitos = _hitos_de_fila(fila, expediente, crudos, retirados, hoy)
        except Exception:
            # Los recordatorios recorren las oportunidades de todas las
            # organizaciones. El ``yield`` queda fuera: lo que falle en quien
            # consume no es de esta fila.
            _contar_error("hitos_pliego")
            log.warning("hitos_pliego_fila_fallida", pursuit_id=fila["pursuit_id"], exc_info=True)
            continue
        yield from hitos


def _hitos_de_fila(
    fila: HitosPursuitRow,
    expediente: str,
    crudos: Sequence[object],
    retirados: frozenset[int],
    hoy: date,
) -> list[HitoDePursuit]:
    plazo, cerrado = _plazo_del_expediente(fila, hoy)
    limite = plazo.fecha
    dias = (limite - hoy).days if limite is not None else None
    estado = fila["status"]
    banda: AgendaBanda = (
        "sin_fecha"
        if estado == "won"
        else _banda_de_pursuit(estado, dias, cerrado=cerrado or plazo.vencido)
    )
    hitos = hitos_del_pliego(
        _hechos_validos(expediente, crudos),
        Anclas(
            presentacion=a_fecha(fila["plazo_publicado"]),
            publicacion=fecha_del_anuncio(fila["fecha_publicacion"], fila["tipos_anuncio"]),
            # En un SDA vivo es la de las empresas que ya entraron, no la de esta.
            adjudicacion=None if fila["admite_empresas"] else a_fecha(fila["fecha_adjudicacion"]),
        ),
        documentos_retirados=retirados,
    )
    return [
        HitoDePursuit(fila, hito, expediente, banda)
        for hito in pendientes(hitos, hoy=hoy, estado=estado, presentable=banda != "plazo_pasado")
    ]


def agenda_hitos(hitos: Iterable[HitoDePursuit], hoy: date) -> list[PipelineAgendaItem]:
    """Las filas ``hito`` de la agenda.

    Con fecha, el hito va en el tramo de su fecha; sin ella, junto a su
    oportunidad: en «sin fecha» parecería trabajo sin planificar, y lo que falta
    no es una decisión del equipo sino un dato que el pliego no da.
    """
    items: list[PipelineAgendaItem] = []
    for pendiente in hitos:
        hito = pendiente.hito
        dias = (hito.fecha - hoy).days if hito.fecha is not None else None
        items.append(
            PipelineAgendaItem.model_validate(
                {
                    "kind": "hito",
                    "urgencia": _urgencia(dias),
                    "banda": _urgencia(dias) if dias is not None else pendiente.banda,
                    "due_date": hito.fecha,
                    "due_kind": "plazo_legal" if hito.tipo in PLAZOS_LEGALES else "hito_pliego",
                    "dias_restantes": dias,
                    **_campos_pursuit(pendiente.fila),
                    "hito": AgendaHito(
                        clave=hito.clave,
                        tipo=hito.tipo,
                        nombre=hito.nombre,
                        texto=hito.texto,
                        origen_fecha=hito.origen_fecha,
                        explicacion=hito.explicacion,
                        cita=hito.cita,
                        expediente_pliego=pendiente.expediente_pliego,
                    ),
                }
            )
        )
    return items
