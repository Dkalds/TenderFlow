"""Montaje de la agenda del pipeline: lecturas, señales de reglas y respuesta.

Las piezas puras (filas, bandas, orden y contadores) viven en
:mod:`services.pursuits_agenda`. Van aparte porque :mod:`services.plazos_pursuits`
las usa y este módulo lo llama a él: juntos serían un import circular.
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import nullcontext
from datetime import date

from db.connection import lecturas_agrupadas
from db.repositories.agenda import signal_rows
from db.repositories.base import csv_values
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.pursuits import PursuitRepository
from observability.logging import get_logger
from services.cartera import listar_cartera
from services.organizations import alcance_resuelto
from services.plazos_pursuits import agenda_hitos, hitos_pendientes
from services.pursuits_agenda import (
    AGENDA_PURSUITS_MAX,
    AGENDA_REGLAS_MAX,
    AGENDA_RENOVACIONES_MESES,
    AGENDA_SENALES_MAX,
    AGENDA_SENALES_POR_REGLA,
    AGENDA_TAREAS_MAX,
    _agenda_contadores,
    _agenda_contratos,
    _agenda_kpis,
    _agenda_orden,
    _agenda_renovaciones,
    _agenda_tareas,
    _marcar,
    _ordenar_agenda,
    _pursuit_item,
    _urgencia,
)
from services.relicitacion import tabla_vigente
from services.watchlist_rules import (
    WatchlistRule,
    clave_predicado_regla,
    list_rules,
    predicado_de_regla,
)
from shared.dates import hoy_peninsular, plazo_presentacion
from shared.dto import PipelineAgendaItem, PipelineAgendaResponse

_repo = PursuitRepository()
_tareas_repo = PursuitTasksRepository()
log = get_logger(__name__)


def get_agenda(
    user_id: int,
    *,
    organization_id: int | None = None,
    solo_mios: bool = False,
    tecnologia: str | None = None,
    ccaa: str | None = None,
    incluir_mercado: bool = False,
    reglas_privadas: bool = True,
) -> PipelineAgendaResponse:
    """Agenda de compromisos de la organización: pursuits, tareas, contratos y señales.

    Cada ``kind`` es un compromiso con **su** fecha, y ``due_kind`` dice cuál:

    - ``pursuit``: el plazo externo de presentación (``tender_deadline``) y
      nada más. Antes ``due_date`` era el mínimo entre ese plazo y
      ``next_action_due``, y quien miraba la fila no sabía si lo que vencía
      era la licitación o su propia acción; ahora la acción tiene su fila. Si
      se abrió con el contrato ya adjudicado, su fecha es cuándo prepararse
      para el concurso siguiente de ese contrato (``relicitacion``).
    - ``hito``: cada plazo que el pliego fija además del de presentación
      (``hito_pliego``): fin de consultas, visita, garantía definitiva… Su
      fecha es la escrita o la calculada, y ``hito.origen_fecha`` dice cuál;
      sin ninguna, la fila va junto a su oportunidad con el texto del pliego.
      También los que da la ley (``plazo_legal``): recurrir la adjudicación de
      una oportunidad perdida y el preaviso de la prórroga de un contrato ganado.
    - ``tarea``: cada tarea abierta de un pursuit abierto, con su vencimiento
      (``accion``). Un pursuit con ``next_action`` manual y sin tareas emite
      también una, con ``tarea_id`` NULL: es la próxima acción que se edita
      con ``PATCH /pursuits/{id}``.
    - ``contrato``: cada contrato vivo de la cartera propia. Mientras no haya
      renovación preparada, su fecha es cuándo prepararse para el concurso que
      se espera (``relicitacion``) o el plazo de ese concurso si ya ha salido
      (``plazo``); si la hay, o no hay estimación, el fin efectivo
      (``fin_contrato``).
    - ``senal``: matches sin triar de las reglas activas del usuario, con el
      plazo de la licitación. Reutilizan el triaje del Radar: seguir = crear
      pursuit, descartar = ``radar_dismissals``.
    - ``renovacion``: contratos **del mercado** que vencen en el horizonte.
      No son un compromiso de la organización —son oportunidad ajena, y los
      propios ya entran como ``contrato``— y por eso dejaron de fusionarse
      por defecto: solo con ``incluir_mercado``.

    La fusión, el orden y las bandas se calculan aquí; el frontend solo agrupa
    por la banda que ya viene puesta (ADR-014). Cada fila lleva además los
    contadores de la franja en los que cuenta (``cuenta_en``), para que filtrar
    por uno enseñe exactamente las filas que suma. ``tecnologia`` y
    ``ccaa`` admiten varios valores separados por comas (OR dentro de cada
    dimensión). ``solo_mios`` acota pursuits y tareas por el responsable del
    pursuit; los contratos son de la organización y no se filtran por persona.
    Sin ``reglas_privadas``, las señales salen solo de las reglas del equipo.
    """
    tecnologias = csv_values(tecnologia)
    ccaas = csv_values(ccaa)
    responsable = user_id if solo_mios else None
    with alcance_resuelto(user_id, organization_id) as (resolved_id, _):
        # Peninsular y no UTC: «faltan N días» se lee contra el calendario de
        # quien mira, y hasta las 02:00 de verano el día UTC es todavía ayer.
        hoy = hoy_peninsular()

        # Las señales no entran en este grupo: abren el suyo si hay varias reglas,
        # y con una sola que lleve banda no se retiene la conexión al puntuar.
        with lecturas_agrupadas():
            pursuit_rows, pursuits_truncados = _repo.agenda_rows(
                resolved_id,
                responsible_user_id=responsable,
                tecnologias=tecnologias,
                ccaas=ccaas,
                limit=AGENDA_PURSUITS_MAX,
            )
            tarea_rows, tareas_truncadas = _tareas_repo.agenda_rows(
                resolved_id,
                responsible_user_id=responsable,
                tecnologias=tecnologias,
                ccaas=ccaas,
                limit=AGENDA_TAREAS_MAX,
            )
            hitos = list(
                hitos_pendientes(
                    hoy,
                    organization_id=resolved_id,
                    responsible_user_id=responsable,
                    tecnologias=tecnologias,
                    ccaas=ccaas,
                )
            )
            cartera = listar_cartera(resolved_id)
            reglas = [
                regla
                for regla in list_rules(user_id, resolved_id)
                if regla.active and (reglas_privadas or regla.visibility == "organization")
            ]

            # La de los contratos ya viene puesta de la cartera.
            tabla = tabla_vigente() if any(row.get("anticipada") for row in pursuit_rows) else None

        items = [_pursuit_item(row, hoy, tabla) for row in pursuit_rows]
        items.extend(agenda_hitos(hitos, hoy))
        items.extend(_agenda_tareas(pursuit_rows, tarea_rows, hoy))
        items.extend(_agenda_contratos(cartera, hoy, tecnologias=tecnologias, ccaas=ccaas))
        senal_items, senales_truncadas = _agenda_senales(
            reglas,
            user_id,
            resolved_id,
            hoy,
            tecnologias=tecnologias,
            ccaas=ccaas,
        )
        items.extend(senal_items)
        if incluir_mercado:
            items.extend(
                _agenda_renovaciones(
                    _repo.licitacion_ids(resolved_id),
                    hoy,
                    tecnologias=tecnologias,
                    ccaas=ccaas,
                )
            )

        items = _ordenar_agenda(_marcar(items))
        return PipelineAgendaResponse(
            organization_id=resolved_id,
            solo_mios=solo_mios,
            items=items,
            kpis=_agenda_kpis(items),
            pursuits_total=len(pursuit_rows),
            pursuits_truncados=pursuits_truncados,
            senales_truncadas=senales_truncadas,
            renovaciones_horizonte_meses=AGENDA_RENOVACIONES_MESES,
            tareas_truncadas=tareas_truncadas,
            contadores=_agenda_contadores(items),
            reglas_activas=len(reglas),
        )


def _agenda_senales(
    reglas: Sequence[WatchlistRule],
    user_id: int,
    organization_id: int,
    hoy: date,
    *,
    tecnologias: Sequence[str],
    ccaas: Sequence[str],
) -> tuple[list[PipelineAgendaItem], bool]:
    """Matches vivos y sin triar de las reglas activas del usuario, deduplicados.

    ``reglas`` son las activas, ya filtradas por quien llama: ``get_agenda``
    necesita además cuántas son, para decir «no tienes reglas» en vez de
    enseñar una bandeja vacía que parece triada.

    Deduplica reglas con predicado idéntico y agrupa las lecturas en una única
    conexión (`lecturas_agrupadas`) para evitar el N+1 por regla.
    """
    elegibles = [regla for regla in reglas[:AGENDA_REGLAS_MAX] if regla.id is not None]
    if not elegibles:
        return [], False

    n_unicas = len({clave_predicado_regla(regla) for regla in elegibles})
    contexto = lecturas_agrupadas() if n_unicas > 1 else nullcontext()

    recogidas: dict[str, PipelineAgendaItem] = {}
    claves_evaluadas: set[tuple[object, ...]] = set()
    with contexto:
        for regla in elegibles:
            clave = clave_predicado_regla(regla)
            if clave in claves_evaluadas:
                continue
            try:
                # El mismo predicado de la vista previa y de las alertas: los diez
                # criterios, keyword sin caja y la banda del Radar.
                criterios = predicado_de_regla(regla, hoy_iso=hoy.isoformat())
            except Exception as exc:
                # Fail-open por regla, como ``ids_abiertas_que_casan``: un scorer
                # caído (``banda_min``) no puede tumbar la agenda entera.
                log.warning("agenda_regla_no_evaluable", rule_id=regla.id, error=str(exc))
                continue
            claves_evaluadas.add(clave)
            if criterios is None:
                continue
            etiqueta = regla.nombre or regla.keyword or regla.cpv or f"Regla {regla.id}"
            for row in signal_rows(
                criterios,
                user_id=user_id,
                organization_id=organization_id,
                tecnologias=tecnologias,
                ccaas=ccaas,
                limit=AGENDA_SENALES_POR_REGLA,
            ):
                licitacion_id = str(row["id_externo"])
                if licitacion_id in recogidas:
                    continue
                plazo = plazo_presentacion(row.get("fecha_limite"), hoy=hoy)
                if plazo.vencido:
                    continue
                deadline = plazo.fecha
                dias = (deadline - hoy).days if deadline is not None else None
                recogidas[licitacion_id] = PipelineAgendaItem.model_validate(
                    {
                        "kind": "senal",
                        "urgencia": _urgencia(dias),
                        "banda": _urgencia(dias),
                        "due_date": deadline,
                        "due_hora": plazo.hora,
                        "due_kind": "plazo",
                        "dias_restantes": dias,
                        "licitacion_id": licitacion_id,
                        "titulo": row.get("titulo"),
                        "organo": row.get("organo"),
                        "importe_eur": row.get("importe_eur"),
                        "ccaa": row.get("ccaa"),
                        "tecnologia": row.get("tecnologia"),
                        "url": row.get("url"),
                        "pursuit_id": None,
                        "status": None,
                        "decision": None,
                        "responsible_user_id": None,
                        "responsible_name": None,
                        "next_action": None,
                        "next_action_due": None,
                        "version": None,
                        "rule_id": regla.id,
                        "rule_nombre": etiqueta,
                        "adjudicatario": None,
                        "riesgo_cambio": None,
                    }
                )
    senales = list(recogidas.values())
    senales.sort(key=_agenda_orden)
    return senales[:AGENDA_SENALES_MAX], len(senales) > AGENDA_SENALES_MAX
