"""Métricas del embudo de oportunidades: pérdidas, pipeline ponderado y Radar.

Las usan ``get_metrics`` y, sobre las mismas filas, el cuadro de Dirección, el
informe semanal y las métricas de producto.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from statistics import median
from typing import Any, NamedTuple, get_args

from db.connection import lecturas_agrupadas
from db.repositories.adjudicaciones import (
    LeadTimeOrgano,
    lead_time_desde_iso,
    lead_time_por_organo,
)
from db.repositories.kpi_snapshots import read_lead_time_snapshot
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuits import PursuitRepository
from observability.logging import get_logger
from services.analytics.lead_time import estimar_adjudicacion
from services.organizations import ajustes_guardados, alcance_resuelto
from services.pursuits_reglas import PursuitValidationError
from shared.dates import a_fecha, hoy_peninsular, instante_utc, plazo_presentacion
from shared.dto import (
    PROBABILIDADES_ETAPA_DEFAULT,
    EstadoDelPipeline,
    OrganizationSettings,
    PerdidaPorMotivo,
    PursuitMetrics,
    PursuitOutcome,
    PursuitStatus,
    RadarBanda,
    RadarBandaCalidad,
    RadarQuality,
)

_repo = PursuitRepository()
log = get_logger(__name__)

# ── Calidad del Radar (S3.2) ────────────────────────────────────────────────
#: Denominador mínimo para publicar un porcentaje por banda. Diez es el suelo
#: por debajo del cual un win rate es anécdota: con cinco cierres, una sola
#: oportunidad mueve el número veinte puntos. El cliente no lo reinventa — la
#: respuesta lo lleva dentro (``RadarQuality.minimo_por_banda``).
RADAR_QUALITY_MINIMO = 10

#: Orden de presentación de las bandas: de más prioritaria a menos, que es
#: como el Radar las pinta.
_ORDEN_BANDAS: tuple[RadarBanda, ...] = ("Caliente", "Atractiva", "Tibia", "Descarte")


def _lead_time_por_organo(organos: list[str]) -> dict[str, LeadTimeOrgano]:
    """Percentiles de lead-time de esos órganos, o ``{}`` si la consulta falla.

    Salen del precálculo de la última ingesta; en vivo solo si no lo hay.

    Un fallo aquí **no** tumba a quien llama: la fecha prevista es información
    añadida, y quedarse sin tablero de pipeline —o sin ficha— porque una
    consulta de percentiles falló sería un mal negocio. Sin ella se enseña «sin
    estimación», que es exactamente lo que enseña también un órgano sin
    histórico suficiente.
    """
    if not organos:
        return {}
    try:
        precalculados = read_lead_time_snapshot(organos)
        if precalculados is not None:
            return precalculados
        return lead_time_por_organo(organos, desde_iso=lead_time_desde_iso())
    except Exception as exc:
        log.warning("pursuit_lead_time_error", error=str(exc)[:200])
        return {}


#: Pérdidas mínimas para publicar el reparto por motivo.
#:
#: Cinco es el mismo umbral que el plan pide para el corte de la UI, y vive
#: aquí —no en la pantalla— porque el juicio es el mismo en el cuadro de mando,
#: en el informe semanal y en el PDF. Un «60 % por precio» sobre tres casos es
#: ruido con aspecto de conclusión.
MINIMO_PERDIDAS_POR_MOTIVO = 5

#: Etiqueta de los cierres anteriores a F3.1. No es un motivo de D37: es la
#: ausencia de uno, y se cuenta aparte para que no se reparta entre los demás
#: y los infle.
SIN_CODIFICAR = "sin_codificar"


def sin_adjudicatario(row: Mapping[str, object]) -> bool:
    """Cerrada en ``lost`` porque el órgano declaró desierto o anuló el contrato.

    No es una derrota: no la ganó nadie. Contarla como pérdida baja la tasa de
    éxito, el ciclo y la precisión del Radar por algo que decidió el órgano.
    """
    return row.get("outcome") == "lost" and row.get("outcome_reason_code") == "desierto_o_anulado"


def es_perdida(row: Mapping[str, object]) -> bool:
    """Perdida frente a otro licitador (sin las desiertas o anuladas)."""
    return row.get("outcome") == "lost" and not sin_adjudicatario(row)


def _perdidas_por_motivo(
    rows: Sequence[Mapping[str, object]], *, outcome: PursuitOutcome = "lost"
) -> list[PerdidaPorMotivo]:
    """Reparto por motivo de las pérdidas (o de las retiradas, ``cancelled``).

    Por debajo de `MINIMO_PERDIDAS_POR_MOTIVO` devuelve **vacío**, no los
    conteos crudos: si los devolviera, cada consumidor tendría que acordarse
    de aplicar el mínimo y el primero que se olvidara publicaría un porcentaje
    sobre dos casos. Las desiertas o anuladas no son pérdidas y no entran.
    """
    perdidas = [
        row
        for row in rows
        if (es_perdida(row) if outcome == "lost" else row.get("outcome") == outcome)
    ]
    if len(perdidas) < MINIMO_PERDIDAS_POR_MOTIVO:
        return []
    conteo: dict[str, int] = {}
    for row in perdidas:
        motivo = str(row.get("outcome_reason_code") or "").strip() or SIN_CODIFICAR
        conteo[motivo] = conteo.get(motivo, 0) + 1
    total = len(perdidas)
    return [
        PerdidaPorMotivo(motivo=motivo, n=n, pct=n / total)
        # Por frecuencia y, a igualdad, por nombre: dos consultas idénticas no
        # pueden devolver el reparto en distinto orden.
        for motivo, n in sorted(conteo.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


#: Estados en los que el plazo de presentación todavía cuenta (CU-28).
_ESTADOS_CON_PLAZO = frozenset({"identified", "qualifying", "go_no_go", "preparing"})


def _por_estado(rows: Sequence[Mapping[str, Any]], hoy: date) -> list[EstadoDelPipeline]:
    """Reparto por estado actual, con su importe y el plazo por delante más cercano.

    Va un elemento por cada valor de ``PursuitStatus``, también con cero: la
    pantalla pinta las fases que existen, no las que hoy tienen algo. Un estado
    que no está en el vocabulario no se cuenta en ninguno. El plazo solo se
    busca antes de presentar: una presentada o cerrada no tiene que cerrar nada.
    """
    conteo: dict[str, int] = {}
    cierre: dict[str, date] = {}
    importe: dict[str, float] = {}
    sin_importe: dict[str, int] = {}
    sin_decidir: dict[str, int] = {}
    for row in rows:
        estado = str(row.get("status") or "")
        conteo[estado] = conteo.get(estado, 0) + 1
        # La fecha se sella con la decisión y se borra al volver a «pendiente».
        if row.get("decision_at") is None:
            sin_decidir[estado] = sin_decidir.get(estado, 0) + 1
        valor = row.get("tender_importe")
        if valor is None:
            sin_importe[estado] = sin_importe.get(estado, 0) + 1
        else:
            importe[estado] = importe.get(estado, 0.0) + float(valor)
        plazo = plazo_presentacion(row.get("tender_deadline"), hoy=hoy)
        if estado not in _ESTADOS_CON_PLAZO or plazo.fecha is None or plazo.vencido:
            continue
        if estado not in cierre or plazo.fecha < cierre[estado]:
            cierre[estado] = plazo.fecha
    return [
        EstadoDelPipeline(
            estado=estado,
            n=conteo.get(estado, 0),
            proximo_cierre=cierre.get(estado),
            importe_eur=round(importe.get(estado, 0.0), 2),
            sin_importe=sin_importe.get(estado, 0),
            sin_decidir=sin_decidir.get(estado, 0),
        )
        for estado in get_args(PursuitStatus)
    ]


def _trimestre(iso: object) -> str | None:
    """``2026-Q4`` a partir de una fecha ISO; ``None`` si no se entiende."""
    fecha = a_fecha(iso)
    return f"{fecha.year}-Q{(fecha.month - 1) // 3 + 1}" if fecha is not None else None


class AbiertaPonderada(NamedTuple):
    """Una oportunidad que cuenta en el valor ponderado, antes de ponderarla."""

    pursuit_id: int
    etapa: str
    importe: float
    #: Trimestre de la adjudicación prevista.
    trimestre: str | None


class PipelinePonderado(NamedTuple):
    """El pipeline abierto en euros, con lo que entró y lo que se quedó fuera."""

    valor: float
    #: Reparto por trimestre de adjudicación prevista.
    prevision: dict[str, float]
    #: Abiertas que cuentan, y de ellas cuántas con el precio ofertado propio.
    con_importe: int
    con_oferta: int
    #: Fuera de la cifra: sin importe publicado ni oferta, y sin presentar con
    #: el plazo ya pasado.
    sin_importe: int
    plazo_vencido: int
    #: Probabilidad aplicada a cada etapa presente.
    probabilidades: dict[str, int]
    margen: float | None = None
    con_margen: int = 0
    abiertas: tuple[AbiertaPonderada, ...] = ()

    @property
    def por_etapa(self) -> dict[str, float]:
        """Lo que suma cada etapa antes de ponderar."""
        total: dict[str, float] = {}
        for abierta in self.abiertas:
            total[abierta.etapa] = round(total.get(abierta.etapa, 0.0) + abierta.importe, 2)
        return total


def _valor_ponderado(
    rows: Sequence[Mapping[str, Any]],
    ajustes: OrganizationSettings,
    hoy: date | None = None,
    costes: Mapping[int, Decimal] | None = None,
) -> PipelinePonderado:
    """El valor ponderado del pipeline abierto y su previsión por trimestre.

    El importe es el **precio ofertado** cuando la oportunidad lo tiene y, si
    no, el de licitación: es lo que se facturaría, y con una oferta un 20 % a
    la baja el presupuesto infla la previsión en ese 20 %.

    Una oportunidad **sin presentar con el plazo ya pasado** no puede ganarse:
    no suma, se cuenta aparte (``plazo_vencido``) para que alguien la retire o
    registre que se presentó.

    Sólo cuenta oportunidades **abiertas**: una ganada ya está contada en
    `awarded_amount_eur` y sumarla aquí la contaría dos veces; una perdida no
    es pipeline. Las probabilidades salen de la configuración de la
    organización, con los defaults de D34 detrás, y viajan con el resultado
    porque son supuestos: sin ellos, la cifra no es reproducible (ADR-014).

    Un expediente sin importe publicado **no** se cuenta como cero, se cuenta
    aparte. Tratarlo como cero baja el pipeline en silencio y hace que la
    cifra dependa de la cobertura del corpus sin que nadie lo vea.

    El trimestre lo fija la **fecha prevista de adjudicación** (F4.4) y sólo
    cae a la fecha límite cuando el órgano no tiene histórico suficiente, que
    es lo que el contrato dice desde el principio. Repartir por la fecha límite
    adelantaba la previsión entera uno o dos trimestres: entre presentar y
    adjudicar hay una mediana de dos o tres meses, así que una oferta que cierra
    el 20 de diciembre se cobraba en Q4 cuando el ingreso llega en Q1.
    """
    corte = hoy or hoy_peninsular()
    valor = 0.0
    margen = Decimal(0)
    con_margen = 0
    prevision: dict[str, float] = {}
    con_importe = con_oferta = sin_importe = plazo_vencido = 0
    usadas: dict[str, int] = {}
    abiertas: list[AbiertaPonderada] = []

    # Una consulta de percentiles para todos los órganos de la página, no una
    # por oportunidad: el lead-time es por órgano y una cartera repite órganos.
    stats = _lead_time_por_organo(
        sorted({str(r["tender_organo"]) for r in rows if r.get("tender_organo")})
    )

    for row in rows:
        etapa = str(row.get("status") or "")
        # Por la etapa y no por un 0 %: una probabilidad de cero es un supuesto
        # válido, y la oportunidad sigue abierta y se cuenta.
        if etapa not in PROBABILIDADES_ETAPA_DEFAULT:
            continue  # etapa terminal o desconocida: fuera del pipeline
        probabilidad = ajustes.probabilidad_de(etapa)
        plazo = plazo_presentacion(row.get("tender_deadline"), hoy=corte)
        if etapa in _ESTADOS_CON_PLAZO and plazo.vencido:
            plazo_vencido += 1
            continue
        usadas[etapa] = probabilidad
        ofertado = row.get("offer_price_eur")
        importe = ofertado if ofertado is not None else row.get("tender_importe")
        if importe is None:
            sin_importe += 1
            continue
        con_importe += 1
        con_oferta += ofertado is not None
        coste = costes.get(row.get("pursuit_id", 0)) if costes else None
        if ofertado is not None and coste is not None:
            margen += (Decimal(str(ofertado)) - coste) * probabilidad / 100
            con_margen += 1
        aporte = float(importe) * probabilidad / 100
        valor += aporte
        prevista = estimar_adjudicacion(
            row.get("tender_deadline"), stats.get(str(row.get("tender_organo") or ""))
        )
        trimestre = _trimestre(prevista.fecha if prevista else plazo.fecha)
        if trimestre is not None:
            prevision[trimestre] = round(prevision.get(trimestre, 0.0) + aporte, 2)
        abiertas.append(
            AbiertaPonderada(row.get("pursuit_id", 0), etapa, float(importe), trimestre)
        )

    return PipelinePonderado(
        valor=round(valor, 2),
        prevision=dict(sorted(prevision.items())),
        con_importe=con_importe,
        con_oferta=con_oferta,
        sin_importe=sin_importe,
        plazo_vencido=plazo_vencido,
        probabilidades=usadas,
        margen=float(round(margen, 2)) if con_margen else None,
        con_margen=con_margen,
        abiertas=tuple(abiertas),
    )


def get_metrics(
    user_id: int,
    *,
    organization_id: int | None = None,
    period_from: datetime | None = None,
    period_to: datetime | None = None,
) -> PursuitMetrics:
    if period_from and period_to and period_to <= period_from:
        raise PursuitValidationError("period_to debe ser posterior a period_from.")
    with alcance_resuelto(user_id, organization_id) as (resolved_id, _), lecturas_agrupadas():
        rows = _repo.metric_rows(
            resolved_id,
            period_from=_as_utc_iso(period_from),
            period_to=_as_utc_iso(period_to),
        )
        won = sum(1 for row in rows if row["outcome"] == "won")
        lost = sum(1 for row in rows if row["outcome"] == "lost")
        desiertas = sum(1 for row in rows if sin_adjudicatario(row))
        resolved = won + lost - desiertas
        hoy = hoy_peninsular()
        decision_hours = [
            hours
            for row in rows
            if (hours := _elapsed_hours(row.get("identified_at"), row.get("decision_at")))
            is not None
        ]
        # Ajustes de la organización para el valor ponderado (F4.1). Una lectura
        # que falle deja los defaults de D34: la cifra sigue siendo correcta y
        # declarada, sólo que sin la personalización.
        try:
            # `ajustes_guardados` y no `model_validate` sobre el blob: la marca
            # `alerta_por_defecto` que se guarda ahí no es un campo del modelo
            # (`extra="forbid"`) y tiraba las probabilidades propias.
            ajustes = ajustes_guardados(
                OrganizationRepository().get_settings(resolved_id), resolved_id
            )
        except Exception as exc:
            log.warning("pursuit_metrics_settings_error", error=str(exc)[:200])
            ajustes = OrganizationSettings()
        pipeline = _valor_ponderado(rows, ajustes, hoy)

        return PursuitMetrics(
            organization_id=resolved_id,
            period_from=period_from,
            period_to=period_to,
            pursuits_identified=len(rows),
            pursuits_submitted=sum(1 for row in rows if row.get("submitted_at") is not None),
            pursuits_won=won,
            pursuits_lost=lost,
            pursuits_desiertas=desiertas,
            win_rate=(won / resolved) if resolved else None,
            awarded_amount_eur=sum(
                float(row["awarded_amount_eur"] or 0) for row in rows if row["outcome"] == "won"
            ),
            median_decision_time_hours=median(decision_hours) if decision_hours else None,
            radar_quality=calcular_radar_quality(
                rows,
                period_from=period_from,
                period_to=period_to,
            ),
            perdidas_por_motivo=_perdidas_por_motivo(rows),
            perdidas_n_minimo=MINIMO_PERDIDAS_POR_MOTIVO,
            retiradas_por_motivo=_perdidas_por_motivo(rows, outcome="cancelled"),
            pipeline_value_eur=pipeline.valor,
            probabilidades_etapa_usadas=pipeline.probabilidades,
            pipeline_por_etapa=pipeline.por_etapa,
            prevision_trimestral=pipeline.prevision,
            pipeline_sin_importe=pipeline.sin_importe,
            pipeline_plazo_vencido=pipeline.plazo_vencido,
            oportunidades_por_estado=_por_estado(rows, hoy),
        )


# ── Calidad del Radar: el bucle que v93 dejó abierto ────────────────────────


def calcular_radar_quality(
    rows: Sequence[Mapping[str, Any]],
    *,
    period_from: datetime | None = None,
    period_to: datetime | None = None,
    minimo: int = RADAR_QUALITY_MINIMO,
) -> RadarQuality | None:
    """Precisión y tasa de cierre por banda de entrada del Radar.

    Función pura sobre las filas que ya trae ``metric_rows``: no abre otra
    consulta a propósito, para que la calidad del Radar y el embudo de la misma
    respuesta no puedan hablar de universos distintos.

    Devuelve ``None`` cuando ninguna fila lleva banda sellada: es el estado
    normal para las oportunidades anteriores a la revisión ``v93``, y publicar
    un objeto con todo a cero diría «el Radar acierta el 0 %» cuando lo cierto
    es que no se midió.
    """
    con_banda = [row for row in rows if row.get("banda_al_abrir") in _ORDEN_BANDAS]
    if not con_banda:
        return None

    bandas: list[RadarBandaCalidad] = []
    for banda in _ORDEN_BANDAS:
        propias = [row for row in con_banda if row.get("banda_al_abrir") == banda]
        if not propias:
            # Una banda sin ninguna oportunidad no se inventa con ceros: no hay
            # nada que decir de ella (ADR-014).
            continue
        ganadas = sum(1 for row in propias if row.get("outcome") == "won")
        perdidas = sum(1 for row in propias if es_perdida(row))
        resueltas = ganadas + perdidas
        # "Cerrada" incluye la retirada: dejó de consumir trabajo del equipo.
        # No entra en la precisión —una retirada no dice quién habría ganado—
        # pero sí en la tasa de cierre, que mide cuánto de lo priorizado acabó.
        cerradas = sum(1 for row in propias if row.get("outcome") in ("won", "lost", "cancelled"))
        abiertas = len(propias)
        bandas.append(
            RadarBandaCalidad(
                banda=banda,
                abiertas=abiertas,
                cerradas=cerradas,
                ganadas=ganadas,
                perdidas=perdidas,
                resueltas=resueltas,
                precision=(ganadas / resueltas) if resueltas >= minimo else None,
                tasa_cierre=(cerradas / abiertas) if abiertas >= minimo else None,
                suficiente=resueltas >= minimo,
            )
        )

    observadas = [
        momento
        for row in con_banda
        if (momento := instante_utc(row.get("identified_at"))) is not None
    ]
    pedido = period_from is not None or period_to is not None
    return RadarQuality(
        minimo_por_banda=minimo,
        ventana_desde=period_from or (min(observadas) if observadas else None),
        ventana_hasta=period_to or (max(observadas) if observadas else None),
        # Con periodo pedido a medias (solo ``from`` o solo ``to``) el otro
        # extremo se completa con lo observado, pero el origen sigue siendo el
        # periodo: es lo que acota la ventana de la que habla la métrica.
        ventana_origen="periodo_solicitado" if pedido else "historico_observado",
        bandas=bandas,
        pursuits_con_banda=len(con_banda),
        pursuits_total=len(rows),
        cobertura_pct=(100.0 * len(con_banda) / len(rows)) if rows else None,
    )


def _as_utc_iso(value: datetime | None) -> str | None:
    instante = instante_utc(value)
    return instante.isoformat() if instante is not None else None


def _elapsed_hours(start: object, end: object) -> float | None:
    if not isinstance(start, str) or not isinstance(end, str):
        return None
    start_dt = instante_utc(start)
    end_dt = instante_utc(end)
    if start_dt is None or end_dt is None:
        return None
    seconds = (end_dt - start_dt).total_seconds()
    return max(0.0, seconds / 3600)
