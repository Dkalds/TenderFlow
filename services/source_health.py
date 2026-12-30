"""SLA visible de cobertura y frescura por fuente."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from pydantic import BaseModel, Field, TypeAdapter

from db.repositories.source_health import SourceHealthRepository
from services.precalculo import Precalculo
from shared.dates import instante_utc as _parse_datetime

#: Referencia original para detectar si un test parchea ``latency_samples``
#: en lugar de ``latency_summary``.
_DEFAULT_LATENCY_SAMPLES = SourceHealthRepository.latency_samples

#: Cuánto tarda en detectarse lo de cada fuente: ordena la tabla entera (2,0 s
#: en producción, 2026-12-25) y solo cambia con la ingesta. El estado de cada
#: fuente no va aquí: se escribe durante la pasada y se lee en vivo.
LATENCIA = Precalculo(
    "sh_latencia",
    TypeAdapter(dict[str, tuple[int, int]]),
    lambda: SourceHealthRepository().latency_summary(),
)

#: Lotes de carga histórica: ``bulk_YYYYMM`` (PLACSP) y ``<conector>_bulk_YYYYMM``.
#: Son efímeros por diseño —uno por mes reprocesado— y no tienen frescura que
#: vigilar (ver ``REGISTERED_SOURCES``), así que no entran en el recuento de
#: fuentes al día: contarlos dejaba el aviso de degradación encendido para
#: siempre por un mes que se cargó una vez. Igual las relecturas del histórico
#: (``relectura_<fuente>``, de ``scraper.connectors.base``).
LOTE_HISTORICO_RE = re.compile(r"(?:^|_)bulk_\d{6}$|^relectura_")


class SourceFreshness(BaseModel):
    source: str
    status: str
    last_success_at: str | None = None
    last_seen_updated: str | None = None
    cursor_updated_at: str | None = None
    lag_hours: float | None = None
    detected_within_24h_pct: float | None = Field(default=None, ge=0, le=100)
    sample_size: int = Field(default=0, ge=0)
    fetched: int = Field(default=0, ge=0)
    parsed: int = Field(default=0, ge=0)
    discarded: int = Field(default=0, ge=0)
    errors: int = Field(default=0, ge=0)
    is_degraded: bool = False
    #: Lote de carga histórica (``bulk_YYYYMM``), no una fuente viva: viaja con
    #: su ``status`` pero nunca cuenta como degradado ni entra en los totales.
    is_backfill: bool = False
    warning: str | None = None


class SourceFreshnessResult(BaseModel):
    sources: list[SourceFreshness]
    healthy_sources: int = Field(ge=0)
    total_sources: int = Field(ge=0)
    healthy_sources_pct: float = Field(ge=0, le=100)
    generated_at: str


class FuenteParada(BaseModel):
    """Una fuente sin datos nuevos, dicha para quien mira los datos.

    No dice de quién es la culpa: el cursor se queda igual si la fuente no
    publica, si nuestra ingesta falla o si una pasada no llegó al final.
    """

    nombre: str
    #: Instante ISO hasta el que llegan los datos de la fuente.
    ultimo_dato: str


def _dato_parado(row: Mapping[str, object], *, now: datetime) -> datetime | None:
    """Fecha del último dato si la fuente superó su ``max_antiguedad_dato_hours``.

    ``None`` si está al día o si su registro no mide la antigüedad del dato. Es
    la pregunta que ``last_success_at`` no contesta: con el feed de PLACSP
    congelado, cada pasada termina en ``success`` con cero avisos.
    """
    from shared.fuentes import REGISTERED_SOURCES_BY_ID

    registro = REGISTERED_SOURCES_BY_ID.get(str(row["source"]))
    if registro is None or registro.max_antiguedad_dato_hours is None:
        return None
    ultimo = _parse_datetime(row.get("last_seen_updated") or row.get("cursor_value"))
    if ultimo is None:
        return None
    horas = (now - ultimo).total_seconds() / 3600
    return ultimo if horas > registro.max_antiguedad_dato_hours else None


def fuentes_paradas() -> list[FuenteParada]:
    """Fuentes del corpus sin datos nuevos, para avisar al usuario.

    Solo las ``activa``: que se pare un carril opcional no deja huecos en lo que
    se ve en pantalla.
    """
    from shared.fuentes import REGISTERED_SOURCES_BY_ID

    now = datetime.now(UTC)
    paradas: list[FuenteParada] = []
    for row in SourceHealthRepository().list_health():
        ultimo = _dato_parado(row, now=now)
        if ultimo is None:
            continue
        registro = REGISTERED_SOURCES_BY_ID[str(row["source"])]
        if not registro.opcional:
            paradas.append(
                FuenteParada(nombre=registro.nombre.split(" — ")[0], ultimo_dato=ultimo.isoformat())
            )
    return paradas


def _agregar_muestras_latencia(
    samples: Sequence[Mapping[str, object]],
) -> dict[str, tuple[int, int]]:
    """Agrega ``(en_24h, total)`` por fuente a partir de muestras crudas."""
    en_24h: dict[str, int] = {}
    totales: dict[str, int] = {}
    for sample in samples:
        source_ts = _parse_datetime(sample.get("fecha_actualizacion_fuente"))
        ingested_ts = _parse_datetime(sample.get("fecha_extraccion"))
        if source_ts is None or ingested_ts is None:
            continue
        latency_hours = (ingested_ts - source_ts).total_seconds() / 3600
        if latency_hours < 0:
            continue
        fuente = str(sample.get("fuente") or "unknown")
        totales[fuente] = totales.get(fuente, 0) + 1
        if latency_hours <= 24:
            en_24h[fuente] = en_24h.get(fuente, 0) + 1
    return {fuente: (en_24h.get(fuente, 0), total) for fuente, total in totales.items()}


def _resumen_latencia(repo: SourceHealthRepository) -> dict[str, tuple[int, int]]:
    """Usa el agregado en SQL salvo si un test parcheó ``latency_samples``."""
    if type(repo).latency_samples is not _DEFAULT_LATENCY_SAMPLES:
        return _agregar_muestras_latencia(repo.latency_samples())
    return LATENCIA.obtener()


def _evaluar_estado_y_aviso(
    *,
    status: str,
    parsed: int,
    errors: int,
    lag_hours: float | None,
    umbral: float,
    detected_pct: float | None,
    is_backfill: bool,
    has_started_at: bool,
) -> tuple[bool, str | None]:
    """Política de degradación y mensaje de aviso para una fuente."""
    # Mismo criterio que `SourceHealthRepository.mark_completed`: un parcial
    # que ingirió está al día; sus errores se avisan abajo, no lo degradan.
    parcial_con_ingesta = status == "partial" and parsed > 0
    is_degraded = not is_backfill and (
        (status != "success" and not parcial_con_ingesta) or lag_hours is None or lag_hours > umbral
    )
    if status == "running" and has_started_at:
        return (
            is_degraded,
            "La fuente sigue marcada como ejecutándose; el proceso pudo quedar interrumpido.",
        )
    if is_backfill:
        # Un lote terminado no «se atrasa»: su antigüedad no es un aviso.
        return is_degraded, None
    if lag_hours is None:
        return is_degraded, "Todavía no hay una ingesta exitosa registrada."
    if lag_hours > umbral:
        return is_degraded, f"La última ingesta exitosa fue hace {lag_hours:.1f} horas."
    if detected_pct is not None and detected_pct < 90:
        return True, "Menos del 90% de la muestra se detectó en menos de 24 horas."
    if parcial_con_ingesta:
        plural = "s" if errors != 1 else ""
        return is_degraded, f"La última pasada terminó con {errors} aviso{plural} sin leer."
    return is_degraded, None


def _texto_opcional(valor: object) -> str | None:
    return None if valor is None else str(valor)


def _entero_o_cero(valor: object) -> int:
    if isinstance(valor, bool):
        return int(valor)
    if isinstance(valor, int | float | str):
        return int(valor)
    return 0


def _construir_freshness(
    row: Mapping[str, object],
    *,
    now: datetime,
    latencia: tuple[int, int] | None,
    degraded_after_hours: float,
    max_lag_por_fuente: Mapping[str, float],
) -> SourceFreshness:
    """Construye el DTO de frescura de una fuente aplicando su SLA."""
    source = str(row["source"])
    last_success = _parse_datetime(row.get("last_success_at"))
    lag_hours = (
        round((now - last_success).total_seconds() / 3600, 2) if last_success is not None else None
    )
    en_24h, sample_size = latencia if latencia is not None else (0, 0)
    detected_pct = round(en_24h / sample_size * 100, 2) if sample_size else None
    status = str(row.get("status") or "unknown")
    is_backfill = LOTE_HISTORICO_RE.search(source) is not None
    umbral = max_lag_por_fuente.get(source, degraded_after_hours)
    parsed = _entero_o_cero(row.get("parsed"))
    errors = _entero_o_cero(row.get("errors"))
    is_degraded, warning = _evaluar_estado_y_aviso(
        status=status,
        parsed=parsed,
        errors=errors,
        lag_hours=lag_hours,
        umbral=umbral,
        detected_pct=detected_pct,
        is_backfill=is_backfill,
        has_started_at=bool(row.get("last_started_at")),
    )
    ultimo_dato = _dato_parado(row, now=now)
    if ultimo_dato is not None:
        # El aviso que hubiera va delante: si habla de la pasada, es la causa.
        fecha = f"{ultimo_dato:%d/%m/%Y}"
        if warning is not None:
            warning = f"{warning} Los datos llegan hasta el {fecha}."
        elif status == "success":
            warning = f"Las pasadas van bien, pero los datos llegan hasta el {fecha}."
        else:
            warning = f"Los datos llegan hasta el {fecha}."
        is_degraded = True
    return SourceFreshness(
        source=source,
        status=status,
        last_success_at=_texto_opcional(row.get("last_success_at")),
        last_seen_updated=_texto_opcional(row.get("last_seen_updated")),
        cursor_updated_at=_texto_opcional(row.get("cursor_updated_at")),
        lag_hours=lag_hours,
        detected_within_24h_pct=detected_pct,
        sample_size=sample_size,
        fetched=_entero_o_cero(row.get("fetched")),
        parsed=parsed,
        discarded=_entero_o_cero(row.get("discarded")),
        errors=errors,
        is_degraded=is_degraded,
        is_backfill=is_backfill,
        warning=warning,
    )


def get_source_freshness(*, degraded_after_hours: float = 36.0) -> SourceFreshnessResult:
    """Combina salud de runs, cursor y latencia observada fuente→ingesta.

    Cada fuente registrada se mide contra su propio ``max_lag_hours``, el mismo
    que usa ``scheduler/healthcheck.py`` para avisar: con un umbral único el
    panel marcaba degradada una RSS semanal que el healthcheck daba por buena.
    ``degraded_after_hours`` queda para las fuentes sin registro.
    """
    from shared.fuentes import REGISTERED_SOURCES_BY_ID

    repo = SourceHealthRepository()
    rows = repo.list_health()
    resumen_latencia = _resumen_latencia(repo)
    max_lag_por_fuente = {
        fuente_id: float(reg.max_lag_hours) for fuente_id, reg in REGISTERED_SOURCES_BY_ID.items()
    }
    now = datetime.now(UTC)
    sources = [
        _construir_freshness(
            row,
            now=now,
            latencia=resumen_latencia.get(str(row["source"])),
            degraded_after_hours=degraded_after_hours,
            max_lag_por_fuente=max_lag_por_fuente,
        )
        for row in rows
    ]
    vivas = [source for source in sources if not source.is_backfill]
    healthy = sum(not source.is_degraded for source in vivas)
    total = len(vivas)
    return SourceFreshnessResult(
        sources=sources,
        healthy_sources=healthy,
        total_sources=total,
        healthy_sources_pct=round(healthy / total * 100, 2) if total else 0.0,
        generated_at=now.isoformat(),
    )
