"""Cuota de mercado, concentración (HHI) y presión competitiva.

Todas las métricas se calculan sobre empresas canónicas del maestro (v35),
no sobre strings de nombre — sin eso las cuotas estarían fragmentadas entre
variantes del mismo adjudicatario.

El SQL vive en ``db/repositories/mercado.py`` (ADR-022). Aquí queda el dominio
(ADR-024): qué filtros lleva cada alcance del dossier, la ventana de
comparación, los desgloses, las medianas y los movimientos.

Este módulo no escribe SQL, pero sí lo transporta. Cuota, HHI y denominador
reciben valores de filtro. El dossier y el listado reciben alcances: los
construye ``mercado_repo.alcance_sql`` a partir de valores de filtro (el
universo, por nombre) y el servicio los entrega al repositorio como
``mercado_repo.Alcance``, cuyo ``where`` es SQL ya armado.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from statistics import median
from typing import NotRequired, TypedDict

from pydantic import TypeAdapter

from db.repositories import mercado as mercado_repo
from db.sql_fragments import TOLERANCIA_SOBRECOSTE
from services.competitive.batallas import (
    MIN_POR_CELDA,
    corte_por_procedimiento,
    corte_por_tramo,
)
from services.precalculo import Precalculo, PrecalculoPorDimension
from services.puntuaciones_acta import perfil_por_criterio
from shared.dates import ANIO_MINIMO_PLAUSIBLE, a_fecha, hoy_peninsular
from shared.metric_scope import MetricScope
from shared.numeric import formatear_numero

AnalysisUniverse = mercado_repo.UniversoAnalisis


#: Los cortes del HHI y la masa mínima con que los pide la pantalla.
SEGMENTACIONES_HHI = ("cpv", "ccaa", "organo", "tecnologia")
MIN_CONTRATOS_HHI = 5

HHI = PrecalculoPorDimension(
    "cm_hhi_v2",
    TypeAdapter(list[mercado_repo.FilaHhi]),
    lambda: {
        corte: mercado_repo.concentracion_hhi(segment_by=corte, min_contratos=MIN_CONTRATOS_HHI)
        for corte in SEGMENTACIONES_HHI
    },
)


def hhi_por_segmento(
    *, segment_by: str, min_contratos: int
) -> tuple[list[mercado_repo.FilaHhi], MetricScope]:
    """:func:`concentracion_hhi` con el alcance sobre el que se midió.

    Las dos cosas salen de la última ingesta, o las dos se calculan ahora:
    mezclarlas daría un denominador que no es el de esas cuotas.
    """
    if min_contratos == MIN_CONTRATOS_HHI:
        guardado = HHI.leer(segment_by)
        alcance = SCOPE_GLOBAL.leer()
        if guardado is not None and alcance is not None:
            hoy = date.today().isoformat()
            return guardado, alcance[1].model_copy(update={"window_to": hoy})
    items = mercado_repo.concentracion_hhi(segment_by=segment_by, min_contratos=min_contratos)
    return items, metric_scope()


def metric_scope(
    *,
    cpv_prefix: str | None = None,
    ccaa: str | None = None,
    desde: str | None = None,
) -> MetricScope:
    """Alcance exacto del agregado de cuota/HHI sobre el corpus observado."""
    filters: dict[str, str] = {}
    if cpv_prefix:
        filters["cpv_prefix"] = cpv_prefix
    if ccaa:
        filters["ccaa"] = ccaa
    if desde:
        filters["desde"] = desde
    denominador = mercado_repo.denominador_cuota(cpv_prefix=cpv_prefix, ccaa=ccaa, desde=desde)
    lineage = denominador.linaje
    sources = sorted({str(item["fuente"]) for item in lineage if item.get("fuente")})
    filter_versions = sorted(
        {str(item["filter_version"]) for item in lineage if item.get("filter_version")}
    )
    model_versions = sorted(
        {
            str(item["classifier_model_version"])
            for item in lineage
            if item.get("classifier_model_version")
        }
    )
    return MetricScope(
        label="Cuota dentro del segmento tecnológico observado",
        universe=(
            "technology_observed (más filas históricas previas al linaje); excluye "
            "watched_company_awards_observed y no representa todo el mercado español"
        ),
        denominator_records=denominador.registros,
        denominator_amount_eur=denominador.importe_eur,
        filters=filters,
        sources=sources,
        filter_versions=filter_versions,
        model_versions=model_versions,
        window_from=desde,
        window_to=date.today().isoformat(),
        computed_at=datetime.now(UTC).isoformat(),
        caveat=(
            "Solo cuenta las adjudicaciones de las fuentes que seguimos, "
            "no todo el mercado español."
        ),
    )


#: El alcance sin filtros, que acompaña a los HHI guardados.
SCOPE_GLOBAL = Precalculo("cm_scope_v2", TypeAdapter(MetricScope), metric_scope)


def _fecha_adjudicacion_plausible(row: mercado_repo.Fila) -> date | None:
    """La fecha de adjudicación, o ``None`` si falta o es imposible («0025», «2033»)."""
    fecha = a_fecha(row.get("fecha_adjudicacion"))
    if fecha is None or fecha.year < ANIO_MINIMO_PLAUSIBLE or fecha > hoy_peninsular():
        return None
    return fecha


def _pct(value: float, total: float) -> float:
    return round(value * 100.0 / total, 1) if total else 0.0


def _variation(current: float, previous: float) -> float | None:
    if previous == 0:
        return 0.0 if current == 0 else None
    return round((current - previous) * 100.0 / previous, 1)


class _Desglose(TypedDict):
    """Una fila de ``por_cpv``, ``por_ccaa`` u ``organos_principales``.

    ``ccaa`` y ``organo`` repiten ``label``, y ``cpv2`` repite ``codigo`` (las
    dos cifras, sin el prefijo «CPV»): son los nombres que leía la web antes de
    que existiera ``label``, y cada desglose lleva solo el suyo.
    """

    codigo: str | None
    label: str
    contratos: int
    importe: float
    cuota_empresa_pct: float
    cpv2: NotRequired[str]
    ccaa: NotRequired[str]
    organo: NotRequired[str]


class _Comparacion(TypedDict):
    """El periodo pedido frente al inmediatamente anterior de la misma duración."""

    desde: str
    hasta: str
    anterior_desde: str
    anterior_hasta: str
    contratos: int
    contratos_anterior: int
    variacion_contratos_pct: float | None
    importe: float
    importe_anterior: float
    variacion_importe_pct: float | None


class _Concentracion(TypedDict):
    """Peso del principal organismo y de los tres primeros sobre el alcance."""

    organo_principal: str | None
    top1_contratos_pct: float
    top1_importe_pct: float
    top3_importe_pct: float


def _breakdown(
    rows: list[mercado_repo.Fila],
    *,
    key: str,
    code_prefix: bool = False,
    limit: int,
    total: float | None = None,
) -> list[_Desglose]:
    """``total``: sobre qué se mide el peso, si no es la suma de ``rows``."""
    grouped: dict[str, dict[str, float | int]] = defaultdict(
        lambda: {"contratos": 0, "importe": 0.0}
    )
    for row in rows:
        raw = row.get(key)
        if raw is None or str(raw).strip() == "":
            continue
        label = str(raw).strip()
        if code_prefix:
            label = label[:2]
        grouped[label]["contratos"] = int(grouped[label]["contratos"]) + 1
        grouped[label]["importe"] = float(grouped[label]["importe"]) + float(
            row.get("importe_adjudicado") or 0
        )
    if total is None:
        total = sum(float(values["importe"]) for values in grouped.values())
    ordered = sorted(
        grouped.items(),
        key=lambda item: (float(item[1]["importe"]), int(item[1]["contratos"])),
        reverse=True,
    )
    result: list[_Desglose] = []
    for label, values in ordered[:limit]:
        entry: _Desglose = {
            "codigo": label if code_prefix else None,
            "label": f"CPV {label}" if code_prefix else label,
            "contratos": int(values["contratos"]),
            "importe": float(values["importe"]),
            "cuota_empresa_pct": _pct(float(values["importe"]), total),
        }
        if key == "cpv":
            entry["cpv2"] = label
        elif key == "ccaa":
            entry["ccaa"] = label
        elif key == "organo_contratacion":
            entry["organo"] = label
        result.append(entry)
    return result


def _comparison_window(
    rows: list[mercado_repo.Fila],
    *,
    fecha_desde: date | None,
    fecha_hasta: date | None,
) -> _Comparacion:
    current_end = fecha_hasta or date.today()
    current_start = fecha_desde or (current_end - timedelta(days=364))
    if current_start > current_end:
        current_start, current_end = current_end, current_start
    span = (current_end - current_start).days + 1
    previous_end = current_start - timedelta(days=1)
    previous_start = previous_end - timedelta(days=span - 1)

    def aggregate(start: date, end: date) -> tuple[int, float]:
        scoped = [
            row
            for row in rows
            if (row_date := a_fecha(row.get("fecha_adjudicacion"))) is not None
            and start <= row_date <= end
        ]
        # `filas.base` llega agregada por `(fecha_adjudicacion, ccaa)` con
        # `contratos` cuando hay ventana de fechas; sin ella reutiliza
        # `filas.actividad` (1 contrato por fila).
        return (
            sum(int(row.get("contratos", 1)) for row in scoped),
            sum(float(row.get("importe_adjudicado") or 0) for row in scoped),
        )

    current_count, current_amount = aggregate(current_start, current_end)
    previous_count, previous_amount = aggregate(previous_start, previous_end)
    return {
        "desde": current_start.isoformat(),
        "hasta": current_end.isoformat(),
        "anterior_desde": previous_start.isoformat(),
        "anterior_hasta": previous_end.isoformat(),
        "contratos": current_count,
        "contratos_anterior": previous_count,
        "variacion_contratos_pct": _variation(float(current_count), float(previous_count)),
        "importe": current_amount,
        "importe_anterior": previous_amount,
        "variacion_importe_pct": _variation(current_amount, previous_amount),
    }


def _company_movements(
    *,
    comparison: _Comparacion,
    concentration: _Concentracion,
    pct_single: float | None,
    offer_coverage_count: int,
    baseline_rows: list[mercado_repo.Fila],
) -> list[dict[str, str]]:
    movements: list[dict[str, str]] = []
    amount_delta = comparison.get("variacion_importe_pct")
    if isinstance(amount_delta, (int, float)) and abs(float(amount_delta)) >= 10:
        growing = float(amount_delta) > 0
        movements.append(
            {
                "kind": "growth",
                "tone": "positive" if growing else "negative",
                "title": "Aceleración de actividad" if growing else "Retroceso de actividad",
                "detail": (
                    f"El importe adjudicado {'crece' if growing else 'cae'} un "
                    f"{formatear_numero(abs(float(amount_delta)), decimales=1)}% "
                    "frente al periodo comparable anterior."
                ),
            }
        )

    current_start = a_fecha(comparison.get("desde"))
    current_end = a_fecha(comparison.get("hasta"))
    previous_start = a_fecha(comparison.get("anterior_desde"))
    previous_end = a_fecha(comparison.get("anterior_hasta"))
    if current_start and current_end and previous_start and previous_end:
        current_regions, previous_regions = (
            {
                str(row["ccaa"])
                for row in baseline_rows
                if row.get("ccaa")
                and (row_date := a_fecha(row.get("fecha_adjudicacion"))) is not None
                and start <= row_date <= end
            }
            for start, end in ((current_start, current_end), (previous_start, previous_end))
        )
        new_regions = sorted(current_regions - previous_regions)
        if new_regions:
            movements.append(
                {
                    "kind": "territory",
                    "tone": "positive",
                    "title": "Expansión territorial",
                    "detail": "Nueva actividad en " + ", ".join(new_regions[:3]) + ".",
                }
            )

    if float(concentration.get("top1_importe_pct") or 0) >= 50:
        movements.append(
            {
                "kind": "concentration",
                "tone": "warning",
                "title": "Dependencia elevada de un cliente",
                "detail": (
                    f"El principal organismo concentra "
                    f"{formatear_numero(float(concentration['top1_importe_pct']), decimales=1)}% "
                    "del importe."
                ),
            }
        )

    if pct_single is not None and offer_coverage_count >= 3 and pct_single >= 50:
        movements.append(
            {
                "kind": "competition",
                "tone": "warning",
                "title": "Alta exposición a concursos con oferta única",
                "detail": (
                    f"El {formatear_numero(pct_single, decimales=1)}% de las adjudicaciones "
                    "con dato de ofertas se resolvió con un solo ofertante."
                ),
            }
        )

    if not movements:
        movements.append(
            {
                "kind": "stable",
                "tone": "neutral",
                "title": "Sin movimientos extraordinarios",
                "detail": "La actividad observada no supera los umbrales de cambio del periodo.",
            }
        )
    return movements[:4]


@dataclass(frozen=True)
class _AlcancesPerfil:
    """Los cuatro alcances del dossier: actividad, base comparable, mercado e historia."""

    actividad: mercado_repo.Alcance
    base: mercado_repo.Alcance | None
    mercado: mercado_repo.Alcance
    historia: mercado_repo.Alcance


@dataclass(frozen=True)
class _MetricasPerfil:
    """Agregaciones derivadas de la actividad filtrada del competidor."""

    totales: dict[str, object]
    concentracion: _Concentracion
    por_cpv: list[_Desglose]
    por_ccaa: list[_Desglose]
    por_tecnologia: list[_Desglose]
    organos_principales: list[_Desglose]
    por_anio: list[dict[str, int | float]]
    pct_oferta_unica: float | None
    cobertura_ofertas_count: int


#: Cuántos compradores lleva el dossier: los que caben en el mapa de la web.
ORGANOS_DEL_PERFIL = 60

#: Lo adjudicado a cada empresa en el mercado entero: con ello, la posición de
#: cualquier competidor sale sin volver a recorrerlo.
IMPORTE_POR_EMPRESA = Precalculo(
    "cm_importe_empresas_v2",
    TypeAdapter(dict[int, float]),
    lambda: mercado_repo.importe_por_empresa(
        mercado_repo.alcance_sql(universo="technology_observed")
    ),
)


def _posicion(
    group_ids: list[int], importes: Mapping[int, float]
) -> list[mercado_repo.Fila] | None:
    """La fila ``posicion`` del dossier, a partir de los importes ya sumados.

    Como en la consulta en vivo: las identidades del grupo cuentan como un solo
    competidor y un empate comparte puesto. ``None`` si alguna no está: puede no
    tener adjudicaciones o ser posterior a la última ingesta, y solo la consulta
    lo sabe. Lo enlazado desde entonces a una que sí está tarda un ciclo en verse.
    """
    propias = [importes[i] for i in group_ids if i in importes]
    if len(propias) < len(group_ids):
        return None
    propio = sum(propias)
    del_grupo = set(group_ids)
    resto = [importe for i, importe in importes.items() if i not in del_grupo]
    total = propio + sum(resto)
    return [
        {
            "rank": 1 + sum(importe > propio for importe in resto),
            "empresas": 1 + len(resto),
            "importe_segmento": total,
            "cuota_pct": propio * 100.0 / total if total else None,
        }
    ]


def _resolver_alcances_perfil(
    *,
    empresa_id: int,
    group_ids: list[int],
    is_group: bool,
    fecha_desde: date | None,
    fecha_hasta: date | None,
    cpv_prefix: str | None,
    ccaas: list[str] | None,
    tecnologias: list[str] | None,
    importe_min: float | None,
    analysis_universe: AnalysisUniverse,
) -> _AlcancesPerfil:
    """Construye los cuatro alcances coherentes del dossier del competidor."""
    ids_grupo = group_ids if is_group else None
    actividad = mercado_repo.alcance_sql(
        empresa_id=empresa_id,
        empresa_ids=ids_grupo,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        cpv_prefix=cpv_prefix,
        ccaas=ccaas,
        tecnologias=tecnologias,
        importe_min=importe_min,
        universo=analysis_universe,
    )
    # Sin ventana de fechas la base es la misma actividad: el repositorio
    # reutiliza esas filas en vez de repetir la consulta.
    base = (
        None
        if fecha_desde is None and fecha_hasta is None
        else mercado_repo.alcance_sql(
            empresa_id=empresa_id,
            empresa_ids=ids_grupo,
            cpv_prefix=cpv_prefix,
            ccaas=ccaas,
            tecnologias=tecnologias,
            importe_min=importe_min,
            universo=analysis_universe,
        )
    )
    mercado = mercado_repo.alcance_sql(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        cpv_prefix=cpv_prefix,
        ccaas=ccaas,
        tecnologias=tecnologias,
        importe_min=importe_min,
        universo=analysis_universe,
    )
    historia = mercado_repo.alcance_sql(
        empresa_id=empresa_id, empresa_ids=ids_grupo, universo=analysis_universe
    )
    return _AlcancesPerfil(actividad=actividad, base=base, mercado=mercado, historia=historia)


def _resolver_identidad_empresa(
    empresa_id: int,
    identity_rows: list[mercado_repo.Fila],
    *,
    is_group: bool,
) -> dict[str, object]:
    """Resuelve los datos de cabecera de una empresa o grupo analítico."""
    primary_identity = next(
        (row for row in identity_rows if row.get("empresa_id") == empresa_id),
        None,
    )
    identity: dict[str, object] = (
        dict(primary_identity)
        if primary_identity is not None
        else (
            dict(identity_rows[0])
            if identity_rows
            else {
                "empresa_id": empresa_id,
                "nombre_canonico": f"Empresa {empresa_id}",
                "nif_canonico": None,
                "es_ute": 0,
                "grupo": None,
            }
        )
    )
    if is_group and identity_rows:
        # Agregado: NIF solo se muestra si todas las identidades comparten el
        # mismo; es_ute/grupo se toman de cualquiera de las identidades que lo tenga.
        distinct_nifs = {row["nif_canonico"] for row in identity_rows if row.get("nif_canonico")}
        identity = {
            **identity,
            "nif_canonico": next(iter(distinct_nifs)) if len(distinct_nifs) == 1 else None,
            "es_ute": any(bool(row.get("es_ute")) for row in identity_rows),
            "grupo": next((row.get("grupo") for row in identity_rows if row.get("grupo")), None),
        }
    return {
        "empresa_id": empresa_id,
        "nombre": identity.get("nombre_canonico") or f"Empresa {empresa_id}",
        "nif": identity.get("nif_canonico"),
        "es_ute": bool(identity.get("es_ute")),
        "grupo": identity.get("grupo"),
    }


def _agregar_por_anio(scope_rows: list[mercado_repo.Fila]) -> list[dict[str, int | float]]:
    """Agrupa contratos e importe adjudicado por año natural.

    Las filas de ``FilasPerfil.base`` ya vienen sumadas por día y comunidad, con su
    recuento en ``contratos``; las de la actividad son un contrato cada una.
    """
    years: dict[int, dict[str, float | int]] = defaultdict(lambda: {"contratos": 0, "importe": 0.0})
    for row in scope_rows:
        row_date = _fecha_adjudicacion_plausible(row)
        if row_date is None:
            continue
        years[row_date.year]["contratos"] = int(years[row_date.year]["contratos"]) + int(
            row.get("contratos") or 1
        )
        years[row_date.year]["importe"] = float(years[row_date.year]["importe"]) + float(
            row.get("importe_adjudicado") or 0
        )
    return [
        {
            "anio": year,
            "contratos": int(values["contratos"]),
            "importe": float(values["importe"]),
        }
        for year, values in sorted(years.items())
    ]


def _calcular_concentracion(
    organ_rows: list[_Desglose],
    *,
    total_contracts: int,
    total_amount: float,
) -> _Concentracion:
    """Peso del principal organismo y de los tres primeros sobre el alcance."""
    top_org = organ_rows[0] if organ_rows else None
    top3_amount = sum(float(row["importe"]) for row in organ_rows[:3])
    return {
        "organo_principal": top_org["label"] if top_org else None,
        "top1_contratos_pct": (
            _pct(float(top_org["contratos"]), float(total_contracts)) if top_org else 0.0
        ),
        "top1_importe_pct": _pct(float(top_org["importe"]), total_amount) if top_org else 0.0,
        "top3_importe_pct": _pct(top3_amount, total_amount),
    }


def _por_tecnologia(
    rows: list[mercado_repo.Fila], permitidas: list[str]
) -> list[mercado_repo.Fila]:
    """Una fila por contrato y tecnología: uno con dos cuenta en las dos.

    Con tecnologías en el alcance, solo esas: un contrato de SAP que además lleva
    Microsoft no convierte a la empresa en proveedora de Microsoft ahí.
    """
    return [
        {**row, "tecnologia": tecnologia}
        for row in rows
        for tecnologia in (parte.strip() for parte in str(row.get("tecnologia") or "").split(","))
        if tecnologia and (not permitidas or tecnologia in permitidas)
    ]


def _agregar_metricas_perfil(
    scope_rows: list[mercado_repo.Fila], tecnologias: list[str] | None
) -> _MetricasPerfil:
    """Calcula totales, concentración y desgloses sobre la actividad filtrada."""
    amounts = [
        float(row["importe_adjudicado"])
        for row in scope_rows
        if row.get("importe_adjudicado") is not None and float(row["importe_adjudicado"]) >= 0
    ]
    offers = [
        int(row["n_ofertas_recibidas"])
        for row in scope_rows
        if row.get("n_ofertas_recibidas") is not None
    ]
    discounts = [baja for row in scope_rows if (baja := _baja_pct(row)) is not None]
    valid_dates = [
        parsed for row in scope_rows if (parsed := _fecha_adjudicacion_plausible(row)) is not None
    ]

    cpv_rows = _breakdown(scope_rows, key="cpv", code_prefix=True, limit=10)
    ccaa_rows = _breakdown(scope_rows, key="ccaa", limit=20)
    organ_rows = _breakdown(scope_rows, key="organo_contratacion", limit=ORGANOS_DEL_PERFIL)
    total_amount = sum(amounts)
    total_contracts = len(scope_rows)
    pct_single = (
        _pct(float(sum(value <= 1 for value in offers)), float(len(offers))) if offers else None
    )
    concentration = _calcular_concentracion(
        organ_rows, total_contracts=total_contracts, total_amount=total_amount
    )

    mayores = sorted(amounts, reverse=True)
    totales: dict[str, object] = {
        "contratos": total_contracts,
        "importe_total": total_amount,
        "importe_mediano": float(median(amounts)) if amounts else None,
        "pct_mayor_contrato": _pct(sum(mayores[:1]), total_amount),
        "pct_dos_mayores_contratos": _pct(sum(mayores[:2]), total_amount),
        "ofertas_medias": round(sum(offers) / len(offers), 1) if offers else None,
        "baja_media_pct": round(sum(discounts) / len(discounts), 1) if discounts else None,
        "comparables": len(discounts),
        "pct_oferta_unica": pct_single,
        "cobertura_ofertas_pct": _pct(float(len(offers)), float(total_contracts)),
        "primera_adjudicacion": min(valid_dates).isoformat() if valid_dates else None,
        "ultima_adjudicacion": max(valid_dates).isoformat() if valid_dates else None,
        "organos": len(
            {row["organo_contratacion"] for row in scope_rows if row.get("organo_contratacion")}
        ),
        "territorios": len({row["ccaa"] for row in scope_rows if row.get("ccaa")}),
        "familias_cpv": len({str(row["cpv"])[:2] for row in scope_rows if row.get("cpv")}),
    }
    return _MetricasPerfil(
        totales=totales,
        concentracion=concentration,
        por_cpv=cpv_rows,
        por_ccaa=ccaa_rows,
        por_tecnologia=_breakdown(
            _por_tecnologia(scope_rows, tecnologias or []),
            key="tecnologia",
            limit=10,
            total=total_amount,
        ),
        organos_principales=organ_rows,
        por_anio=_agregar_por_anio(scope_rows),
        pct_oferta_unica=pct_single,
        cobertura_ofertas_count=len(offers),
    )


def _construir_participaciones_ute(
    ute_identity_rows: list[mercado_repo.Fila],
    ute_activity_rows: list[mercado_repo.Fila],
    ute_miembros_rows: list[mercado_repo.Fila],
) -> list[dict[str, object]]:
    """Cruza UTEs, sus miembros y su actividad adjudicada dentro del alcance."""
    activity_by_ute = {int(row["ute_empresa_id"]): row for row in ute_activity_rows}
    miembros_by_ute: dict[int, list[str]] = defaultdict(list)
    for row in ute_miembros_rows:
        miembros_by_ute[int(row["ute_empresa_id"])].append(str(row["nombre_canonico"]))
    return [
        {
            "ute_empresa_id": int(row["ute_empresa_id"]),
            "ute_nombre": row["ute_nombre"],
            "otros_miembros": miembros_by_ute.get(int(row["ute_empresa_id"]), []),
            "contratos": int(
                activity_by_ute.get(int(row["ute_empresa_id"]), {}).get("contratos", 0)
            ),
            "importe_total": float(
                activity_by_ute.get(int(row["ute_empresa_id"]), {}).get("importe_total", 0)
            ),
        }
        for row in ute_identity_rows
    ]


def _contratos_recientes(scope_rows: list[mercado_repo.Fila]) -> list[dict[str, object]]:
    """Las 12 adjudicaciones más recientes del alcance, con su baja comparable.

    Una fecha imposible cuenta como sin fecha, y va la última.
    """
    recientes = sorted(
        ((_fecha_adjudicacion_plausible(row), row) for row in scope_rows),
        key=lambda par: par[0] or date.min,
        reverse=True,
    )
    return [
        {
            "licitacion_id": row["licitacion_id"],
            "titulo": row.get("titulo"),
            "organo_contratacion": row.get("organo_contratacion"),
            "fecha_adjudicacion": fecha.isoformat() if fecha else None,
            "importe_adjudicado": row.get("importe_adjudicado"),
            "baja_pct": _baja_pct(row),
        }
        for fecha, row in recientes[:12]
    ]


def _construir_dossier_empresa(
    *,
    empresa_id: int,
    group_ids: list[int],
    is_group: bool,
    filas: mercado_repo.FilasPerfil,
    metricas: _MetricasPerfil,
    fecha_desde: date | None,
    fecha_hasta: date | None,
    cpv_prefix: str | None,
    ccaas: list[str] | None,
    tecnologias: list[str] | None,
    importe_min: float | None,
    analysis_universe: AnalysisUniverse,
) -> dict[str, object]:
    """Ensambla el diccionario del dossier competitivo a partir de filas y métricas."""
    history = filas.historia[0]
    position = filas.posicion[0] if filas.posicion else {}
    comparison = _comparison_window(
        filas.base,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
    )
    movements = _company_movements(
        comparison=comparison,
        concentration=metricas.concentracion,
        pct_single=metricas.pct_oferta_unica,
        offer_coverage_count=metricas.cobertura_ofertas_count,
        baseline_rows=filas.base,
    )
    acta = perfil_por_criterio(group_ids) if filas.identidades else None
    return {
        "_exists": bool(filas.identidades),
        "puntuaciones_acta": acta.model_dump() if acta else None,
        "empresa": _resolver_identidad_empresa(empresa_id, filas.identidades, is_group=is_group),
        "scope": {
            "fecha_desde": fecha_desde.isoformat() if fecha_desde else None,
            "fecha_hasta": fecha_hasta.isoformat() if fecha_hasta else None,
            "cpv": cpv_prefix,
            "ccaas": ccaas or [],
            "tecnologias": tecnologias or [],
            "importe_min": importe_min,
            "analysis_universe": analysis_universe,
        },
        "actividad_historica": {
            "contratos": int(history.get("contratos") or 0),
            "importe_total": float(history.get("importe_total") or 0),
            "primera_adjudicacion": history.get("primera_adjudicacion"),
            "ultima_adjudicacion": history.get("ultima_adjudicacion"),
        },
        "totales": metricas.totales,
        "posicion_mercado": {
            "rank": int(position["rank"]) if position.get("rank") is not None else None,
            "empresas": int(position.get("empresas") or 0),
            "cuota_pct": (
                round(float(position["cuota_pct"]), 2)
                if position.get("cuota_pct") is not None
                else None
            ),
            "importe_segmento": float(position.get("importe_segmento") or 0),
        },
        "comparacion": comparison,
        "concentracion_clientes": metricas.concentracion,
        "por_cpv": metricas.por_cpv,
        "por_ccaa": metricas.por_ccaa,
        "por_tecnologia": metricas.por_tecnologia,
        "organos_principales": metricas.organos_principales,
        "por_anio": metricas.por_anio,
        "evolucion_anual": _agregar_por_anio(filas.base),
        "movimientos": movements,
        "contratos_recientes": _contratos_recientes(filas.actividad),
        "participaciones_ute": _construir_participaciones_ute(
            filas.utes, filas.actividad_utes, filas.miembros_utes
        ),
        **_cortes_f35(filas.actividad),
    }


def perfil_empresa(
    empresa_id: int,
    *,
    empresa_ids: list[int] | None = None,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    cpv_prefix: str | None = None,
    ccaas: list[str] | None = None,
    tecnologias: list[str] | None = None,
    importe_min: float | None = None,
    analysis_universe: AnalysisUniverse = "technology_observed",
) -> dict[str, object]:
    """Return an explainable, filter-coherent competitive company dossier.

    ``empresa_ids`` permite agregar el dossier de un competidor analítico
    que el maestro todavía tiene repartido en varias identidades legales
    (mismo nombre/NIF conectado pero sin fusionar) — el usuario nunca elige
    cuál abrir, el dossier suma la actividad de todas.

    Todas las queries sobre licitaciones/adjudicaciones usan `alcance_sql()`,
    que aplica `exclude_duplicados_sql()` para excluir duplicados cross-fuente.
    """
    group_ids: list[int] = sorted({empresa_id, *(empresa_ids or [])})
    is_group = len(group_ids) > 1
    alcances = _resolver_alcances_perfil(
        empresa_id=empresa_id,
        group_ids=group_ids,
        is_group=is_group,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        cpv_prefix=cpv_prefix,
        ccaas=ccaas,
        tecnologias=tecnologias,
        importe_min=importe_min,
        analysis_universe=analysis_universe,
    )
    mercado_entero = alcances.mercado == mercado_repo.alcance_sql(universo="technology_observed")
    importes = IMPORTE_POR_EMPRESA.leer() if mercado_entero else None
    filas = mercado_repo.filas_perfil_empresa(
        group_ids,
        posicion=None if importes is None else _posicion(group_ids, importes[1]),
        alcance=alcances.actividad,
        alcance_base=alcances.base,
        alcance_mercado=alcances.mercado,
        alcance_historia=alcances.historia,
    )
    metricas = _agregar_metricas_perfil(filas.actividad, tecnologias)
    return _construir_dossier_empresa(
        empresa_id=empresa_id,
        group_ids=group_ids,
        is_group=is_group,
        filas=filas,
        metricas=metricas,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        cpv_prefix=cpv_prefix,
        ccaas=ccaas,
        tecnologias=tecnologias,
        importe_min=importe_min,
        analysis_universe=analysis_universe,
    )


def _baja_pct(row: Mapping[str, float | None]) -> float | None:
    """Baja de una fila contra el presupuesto del lote, o ``None`` si el par es imposible.

    Mismo criterio que `VALID_PAIR_LOTE`: adjudicado positivo y no mayor que la
    tolerancia sobre el presupuesto. Contra el expediente, 87.095 € sobre un lote
    de 100 € pasaba por una baja del 29,5 %; contra el lote, por una de -86.995 %.
    """
    adjudicado = row.get("importe_adjudicado")
    presupuesto = row.get("presupuesto_comparable")
    if adjudicado is None or presupuesto is None:
        return None
    if not 0 < float(adjudicado) <= float(presupuesto) * TOLERANCIA_SOBRECOSTE:
        return None
    return (1.0 - float(adjudicado) / float(presupuesto)) * 100


def _cortes_f35(scope_rows: list[mercado_repo.Fila]) -> dict[str, object]:
    """F3.5 — los cortes por procedimiento y por tramo sobre la actividad filtrada.

    `corte_por_tramo` agrupa por ``importe``, el de licitación (el tramo LCSP
    es del expediente). En las filas del dossier ese número se llama
    ``presupuesto_licitacion``, así que se renombra aquí en vez de tocar la
    consulta que comparten todas las secciones del perfil. La baja de las
    celdas se mide contra ``presupuesto_comparable``, el del lote.
    """
    filas = [{**row, "importe": row.get("presupuesto_licitacion")} for row in scope_rows]
    return {
        "por_procedimiento": [c.model_dump() for c in corte_por_procedimiento(filas)],
        "por_tramo_importe": [c.model_dump() for c in corte_por_tramo(filas)],
        "corte_min_n": MIN_POR_CELDA,
    }


def listar_adjudicaciones_empresa(
    empresa_id: int,
    *,
    empresa_ids: list[int] | None = None,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    cpv_prefix: str | None = None,
    ccaas: list[str] | None = None,
    tecnologias: list[str] | None = None,
    importe_min: float | None = None,
    q: str | None = None,
    organo: str | None = None,
    sort: str = "fecha_desc",
    limit: int = 25,
    offset: int = 0,
    analysis_universe: AnalysisUniverse = "technology_observed",
) -> dict[str, object]:
    """Return the company's real awards with server-side filtering and pagination.

    ``empresa_ids`` agrega las adjudicaciones de varias identidades del
    maestro que representan al mismo competidor analítico (ver `perfil_empresa`).

    Usa `alcance_sql()`, que aplica `exclude_duplicados_sql()` para excluir
    duplicados cross-fuente de las tablas licitaciones/adjudicaciones.

    ``limit`` y ``offset`` los acota el repositorio junto a la consulta; la
    respuesta devuelve los efectivos, no los pedidos.
    """
    group_ids = sorted({empresa_id, *(empresa_ids or [])})
    scope_alcance = mercado_repo.alcance_sql(
        empresa_id=empresa_id,
        empresa_ids=group_ids if len(group_ids) > 1 else None,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        cpv_prefix=cpv_prefix,
        ccaas=ccaas,
        tecnologias=tecnologias,
        importe_min=importe_min,
        universo=analysis_universe,
    )
    pagina = mercado_repo.adjudicaciones_empresa(
        scope_alcance,
        q=q,
        organo=organo,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return {
        "items": pagina.items,
        "total": pagina.total,
        "limit": pagina.limit,
        "offset": pagina.offset,
    }
