"""Snapshot de los agregados globales del overview, sobre ``kpi_snapshots``.

``GET /analytics/overview`` sin filtros ejecutaba media docena de agregaciones
sobre la tabla completa en cada fallo de caché. Medido en producción el
2026-08-12: 22,3 s los KPIs, 30,9 s las CCAA cubiertas, 24,8 s la tasa de
anulación y 42,3 s los indicadores de adjudicaciones — cada una reteniendo una
conexión de las doce del pool mientras tanto.

Ninguno de esos números cambia entre ingestas, y la ingesta corre cada 4 h
(``scrape-daily.yml``), así que se calculan una vez por ciclo en el paso
``kpi_precompute`` del pipeline y el endpoint los lee de una tabla de unas
pocas filas. El desfase máximo es el que ya tenían los datos.

Sobre la tabla que se reutiliza: ``kpi_snapshots`` (v51) ya existía con este
propósito exacto y con reemplazo atómico —``DELETE`` e ``INSERT`` en la misma
transacción, la de ``db.kpi_precompute.compute_and_persist_snapshots``—, así
que esto no añade esquema. Las métricas ``ov_*`` se calculan llamando a
``AggregateRepository``, que es literalmente el mismo código que sirve el
camino en vivo — la paridad no depende de mantener dos SQL parecidos
sincronizados a mano.

Más lecturas, todas sin tocar el esquema:

- **El desglose del overview y las señales del scoring** (2026-12). Los repartos
  sin filtros van en ``ov_desglose``; las medias de ofertas y de baja por CPV-4,
  que son las mismas para cualquiera que abra el Radar, en ``sc_competencia`` y
  ``sc_bajas``. Son prescindibles: si falta la fila, quien la lee calcula en vivo.

- **El plazo por órgano de las oportunidades** (``lt_organos``, 2026-12). Un
  objeto con los percentiles de todos los órganos con muestra suficiente; el
  tablero y sus métricas leen solo los suyos (:func:`read_lead_time_snapshot`).

- **Los indicadores de adjudicaciones valen para cualquier filtro.**
  ``overview_adjudicaciones_indicadores`` ignora los filtros a propósito, así
  que su fila ``global`` sirve también a una petición filtrada
  (:func:`read_adj_indicadores_snapshot`). Antes solo se leía sin filtros, y
  cada búsqueda o filtro del dashboard recalculaba en vivo la pieza más cara
  del overview —42 s medidos— para obtener el mismo número.
- **Variantes por tecnología.** ``dimension`` es texto libre y la tabla no
  tiene unicidad por métrica, así que una fila con
  ``dimension = 'tecnologia:SAP'`` es una variante del mismo agregado sin
  ninguna migración. Se precalculan ``ov_kpis`` y ``ov_tasa_anulacion`` —las
  dos piezas filtradas que el overview sabe tomar del snapshot— para las
  :data:`N_TECNOLOGIAS_VARIANTES` tecnologías más frecuentes, y
  :func:`read_overview_snapshot_for` las sirve cuando el filtro es
  **exactamente** una de ellas. Se calculan dentro del mismo
  ``compute_all_kpis`` y no en un paso aparte: ``persist_snapshots`` borra la
  tabla entera en cada pasada, así que cualquier fila escrita por otro paso
  desaparecería en la siguiente, y además llevaría otro ``computed_at``, que es
  lo que ``get_all_latest`` y el healthcheck (``last_pipeline_run``) toman por
  «el snapshot vigente».
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, TypedDict

from pydantic import TypeAdapter, ValidationError

from db.database import connect_read
from db.repositories.adjudicaciones import (
    LeadTimeOrgano,
    lead_time_de_todos,
    lead_time_desde_iso,
)
from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
from db.repositories.aggregates.overview import (
    CcaaConteoFila,
    EstadoConteoFila,
    KpisOverview,
    MesImporteFila,
    OrganoTopFila,
    PlazosVivos,
    PublicadasPorFecha,
)
from db.repositories.aggregates.scoring import CompetenciaCpv4Fila
from db.repositories.bajas import bajas_medias_del_scoring
from db.repositories.base import csv_values, loose_distinct_strings
from observability.logging import get_logger
from shared.dates import hace_meses, instante_utc

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

log = get_logger(__name__)

#: Fila de ``kpi_snapshots`` sin ``computed_at``: ``metrica`` y ``dimension``
#: son texto, ``valor`` un número y ``valor_text`` un JSON serializado.
FilaOverview = dict[str, float | str | None]

OV_KPIS: Final = "ov_kpis"
OV_ADJ_INDICADORES: Final = "ov_adj_indicadores"
OV_TASA_ANULACION: Final = "ov_tasa_anulacion"
OV_IMPORTE_P75: Final = "ov_importe_p75"
OV_TOTAL_ACTIVAS: Final = "ov_total_activas"
OV_DESGLOSE: Final = "ov_desglose"
OV_VIVOS: Final = "ov_plazos_vivos"
OV_PUBLICADAS: Final = "ov_publicadas_60d"
META_CPV_VALUES: Final = "meta_cpv_values"
SC_COMPETENCIA: Final = "sc_competencia"
SC_BAJAS: Final = "sc_bajas"
LT_ORGANOS: Final = "lt_organos"

#: Meses de adjudicaciones que miran las dos señales del scoring (``sc_*``).
VENTANA_SCORING_MESES: Final = 24

_DIMENSION: Final = "global"

#: Prefijo de ``dimension`` de las variantes por tecnología (``tecnologia:SAP``).
_PREFIJO_TECNOLOGIA: Final = "tecnologia:"

#: Cuántas tecnologías llevan variante precalculada. Cada una cuesta dos
#: agregaciones más por pasada (``overview_kpis`` y ``overview_tasa_anulacion``
#: con su filtro), secuenciales sobre ``licitaciones`` mientras no exista el GIN
#: sobre ``tecnologia_tokens_sql`` (propuesto en
#: ``docs/plans/2026-09-indices-busqueda-propuestos.md``); con él pasan a leer
#: solo las filas de esa tecnología. Cinco es un tope conservador, no una
#: medida: cuánto del tráfico filtrado cubre depende de qué tecnologías filtra
#: la gente, que hoy no se registra. Subirlo alarga un paso que ya es el más
#: lento de la pasada; conviene hacerlo con ``v142`` aplicada.
N_TECNOLOGIAS_VARIANTES: Final = 5

#: Métricas que lleva cada variante. Son las dos piezas **dependientes del
#: filtro** que el overview sabe servir desde el snapshot; el resto (P75,
#: activas) solo tiene sentido sin filtros y los indicadores de adjudicaciones
#: son globales: se leen de la fila ``global``.
_METRICAS_VARIANTE: Final = (OV_KPIS, OV_TASA_ANULACION)

# Tres ciclos de pipeline perdidos. Pasado eso el snapshot se ignora y se
# vuelve al cálculo en vivo: es lento, pero servir cifras de ayer como si
# fueran de hoy es peor que tardar.
_DEFAULT_MAX_AGE_S: Final = 12 * 3600

_OVERVIEW_METRICAS: Final = (
    OV_KPIS,
    OV_ADJ_INDICADORES,
    OV_TASA_ANULACION,
    OV_IMPORTE_P75,
    OV_TOTAL_ACTIVAS,
)

# Claves que cada JSON debe traer para considerarse utilizable. Se validan aquí
# y no en el servicio: un snapshot a medias tiene que degradar a cálculo en
# vivo, no reventar el endpoint con un KeyError.
_KPIS_KEYS: Final = ("total", "importe_total", "importe_medio", "organos")
_ADJ_KEYS: Final = ("hhi", "pct_oferta_unica", "lead_time_medio", "pct_pyme")


class DesgloseOverview(TypedDict):
    """Los repartos del overview sin filtros: lo que devuelve cada agregación, tal cual.

    Quedan fuera los que cuentan contra el reloj de la petición (últimos 30
    días, «para hoy»): precalculados dejarían de ser los de ese momento. De esos
    se guardan los datos por fecha (``ov_publicadas_60d``, ``ov_plazos_vivos``).
    """

    por_estado: list[EstadoConteoFila]
    conteos_embudo: dict[str, int]
    por_mes: list[MesImporteFila]
    por_ccaa: list[CcaaConteoFila]
    top_organos: list[OrganoTopFila]
    concentracion_organos: tuple[float, float]


#: Por CPV-4 y la media global: lo que devuelven, tal cual,
#: ``competencia_ofertas_por_cpv4`` y ``bajas_medias_del_scoring``.
MediasCompetencia = tuple[list[CompetenciaCpv4Fila], float | None]
MediasBaja = tuple[dict[str, float], float | None]

_DESGLOSE: Final = TypeAdapter(DesgloseOverview)
_VIVOS: Final[TypeAdapter[PlazosVivos]] = TypeAdapter(PlazosVivos)
_PUBLICADAS: Final[TypeAdapter[PublicadasPorFecha]] = TypeAdapter(PublicadasPorFecha)
_COMPETENCIA: Final[TypeAdapter[MediasCompetencia]] = TypeAdapter(MediasCompetencia)
_BAJAS: Final[TypeAdapter[MediasBaja]] = TypeAdapter(MediasBaja)
_LEAD_TIME: Final = TypeAdapter(dict[str, LeadTimeOrgano])


@dataclass(frozen=True)
class OverviewSnapshot:
    """Agregados precalculados, ya validados.

    Cada campo puede venir a ``None`` por separado: el consumidor recalcula en
    vivo solo esa pieza en vez de tirar el snapshot entero.

    ``dimension`` dice a qué pregunta responde: ``global`` (la tabla entera) o
    una variante ``tecnologia:<código>``. En una variante ``importe_p75``,
    ``total_activas``, ``desglose``, ``vivos`` y ``publicadas`` van siempre a ``None``
    —solo describen la tabla entera y el camino filtrado calcula los suyos—, y
    ``adj_indicadores`` es el global, porque esa pieza nunca dependió del filtro.
    """

    computed_at: str
    # Misma forma que ``AggregateRepository.overview_kpis``: total (int),
    # importe_total/importe_medio (float), organos (int).
    kpis: KpisOverview | None
    adj_indicadores: dict[str, float | None] | None
    tasa_anulacion: tuple[int, int] | None
    importe_p75: float | None
    total_activas: int | None
    dimension: str = _DIMENSION
    desglose: DesgloseOverview | None = None
    vivos: PlazosVivos | None = None
    publicadas: PublicadasPorFecha | None = None


def dimension_tecnologia(codigo: str) -> str:
    """``dimension`` de la variante de ``codigo`` en ``kpi_snapshots``."""
    return f"{_PREFIJO_TECNOLOGIA}{codigo}"


def tecnologia_de_variante(filters: LicitacionesFilters) -> str | None:
    """El código si ``filters`` es exactamente «una tecnología y nada más».

    Es la única forma de filtro con variante precalculada. Se compara después
    de ``csv_values``, igual que hace ``build_licitaciones_where``: ``" SAP "``
    y ``"SAP,"`` emiten el mismo SQL que ``"SAP"`` y pueden servirse de la
    misma fila. Dos códigos, o cualquier otro filtro al lado, ya no son esa
    pregunta y devuelven ``None``.
    """
    codigos = csv_values(filters.tecnologia)
    if len(codigos) != 1 or not replace(filters, tecnologia=None).is_empty():
        return None
    return codigos[0]


def _fila(
    metrica: str,
    *,
    valor: float | None = None,
    valor_text: str | None = None,
    dimension: str = _DIMENSION,
) -> FilaOverview:
    """Fila de ``kpi_snapshots`` sin ``computed_at``.

    ``db.kpi_precompute.compute_all_kpis`` se lo añade antes de que
    ``db.kpi_precompute.persist_snapshots`` la escriba.
    """
    return {
        "metrica": metrica,
        "dimension": dimension,
        "valor": valor,
        "valor_text": valor_text,
    }


def fila_json(metrica: str, valor: object, *, dimension: str = _DIMENSION) -> FilaOverview:
    """La fila de ``metrica`` con ``valor`` serializado en ``valor_text``."""
    # `default=float`: un AVG de enteros llega como Decimal.
    texto = json.dumps(valor, ensure_ascii=False, default=float)
    return _fila(metrica, valor_text=texto, dimension=dimension)


@contextmanager
def _aislado(conn: _PgConnAdapter, nombre: str) -> Iterator[None]:
    """Punto de guardado: un fallo dentro no aborta la transacción del precálculo.

    Las variantes son un extra del snapshot global y se calculan en la misma
    transacción que él. Sin esto, un ``statement_timeout`` en una sola variante
    dejaría la transacción abortada y el ``persist_snapshots`` posterior
    fallaría entero: la pasada se quedaría sin snapshot global por culpa de
    una optimización. ``nombre`` es siempre una constante de este módulo.
    """
    conn.execute(f"SAVEPOINT {nombre}")
    try:
        yield
    except Exception:
        conn.execute(f"ROLLBACK TO SAVEPOINT {nombre}")
        conn.execute(f"RELEASE SAVEPOINT {nombre}")
        raise
    conn.execute(f"RELEASE SAVEPOINT {nombre}")


def _fila_opcional(
    conn: _PgConnAdapter, metrica: str, calcular: Callable[[], object]
) -> list[FilaOverview]:
    """La fila de una métrica prescindible, o ninguna si su cálculo falla.

    Aislada como las variantes: quien la lee sabe calcularla en vivo, así que su
    fallo no puede dejar la pasada sin las métricas globales.
    """
    try:
        with _aislado(conn, "ov_opcional"):
            valor = calcular()
    except Exception:
        log.warning("kpi_snapshot_opcional_fallida", metrica=metrica, exc_info=True)
        return []
    return [fila_json(metrica, valor)]


def _desglose_overview(conn: _PgConnAdapter, repo: AggregateRepository) -> DesgloseOverview:
    """Los repartos sin filtros, con las mismas llamadas que hace ``get_overview``."""
    sin_filtros = LicitacionesFilters()
    por_estado, conteos_embudo = repo.overview_por_estado_y_embudo(sin_filtros, conn=conn)
    return {
        "por_estado": por_estado,
        "conteos_embudo": conteos_embudo,
        "por_mes": repo.overview_por_mes(sin_filtros, conn=conn),
        "por_ccaa": repo.overview_por_ccaa(sin_filtros, conn=conn),
        "top_organos": repo.overview_top_organos(sin_filtros, conn=conn),
        "concentracion_organos": repo.overview_concentracion_organos(sin_filtros, conn=conn),
    }


def _filas_variantes_tecnologia(
    conn: _PgConnAdapter, repo: AggregateRepository, *, hace_365d_iso: str
) -> list[FilaOverview]:
    """Filas de las variantes por tecnología, o las que se hayan podido calcular.

    Cada variante se calcula con **las mismas llamadas** que el camino en vivo
    hace para ese filtro —``overview_kpis`` y ``overview_tasa_anulacion`` con
    ``LicitacionesFilters(tecnologia=código)``—, por lo mismo que las globales:
    la paridad sale de compartir código, no de copiarlo.

    Best-effort por variante: la que falla se registra y se omite (su filtro se
    seguirá calculando en vivo), y las demás se escriben.
    """
    try:
        with _aislado(conn, "ov_top_tecnologias"):
            codigos = repo.tecnologias_mas_frecuentes(N_TECNOLOGIAS_VARIANTES, conn=conn)
    except Exception:
        log.warning("kpi_snapshot_top_tecnologias_fallido", exc_info=True)
        return []

    filas: list[FilaOverview] = []
    for codigo in codigos:
        filtros = LicitacionesFilters(tecnologia=codigo)
        try:
            with _aislado(conn, "ov_variante"):
                kpis = repo.overview_kpis(filtros, conn=conn)
                anul, total_12m = repo.overview_tasa_anulacion(
                    filtros, hace_365d_iso=hace_365d_iso, conn=conn
                )
        except Exception:
            log.warning("kpi_snapshot_variante_fallida", tecnologia=codigo, exc_info=True)
            continue
        dimension = dimension_tecnologia(codigo)
        filas.append(
            _fila(OV_KPIS, valor_text=json.dumps(kpis, ensure_ascii=False), dimension=dimension)
        )
        filas.append(
            _fila(
                OV_TASA_ANULACION,
                valor_text=json.dumps({"anul": anul, "total": total_12m}),
                dimension=dimension,
            )
        )
    return filas


def compute_overview_snapshot_rows(conn: _PgConnAdapter) -> list[FilaOverview]:
    """Calcula las métricas ``ov_*`` y la lista de CPV, listas para persistir.

    Se llama desde ``db/kpi_precompute.py`` (``compute_all_kpis``), que las
    añade a las suyas y les pone a todas el mismo ``computed_at``. El SQL de
    estas métricas vive en ``AggregateRepository`` y en
    ``db.repositories.base.loose_distinct_strings`` — nunca en ``scheduler/``
    (ADR-022).

    Todo va por la ``conn`` que ya tiene abierta el precálculo: son seis
    consultas de lectura y abrirles conexiones propias mientras se sostiene la
    de escritura solo gasta slots del pool.

    La ventana de la tasa de anulación se ancla al momento del precálculo y no
    al de la petición. Son 365 días: que el borde se mueva unas horas no cambia
    el porcentaje de forma observable.

    El desglose, las señales del scoring, el plazo por órgano y las variantes por
    tecnología van **después** de las globales y aislados en puntos de guardado
    (:func:`_fila_opcional`, :func:`_filas_variantes_tecnologia`): las globales
    siguen fallando como siempre —si una no sale, el snapshot entero no se
    escribe—, y una pieza opcional que falla solo se pierde a sí misma.
    """
    repo = AggregateRepository()
    sin_filtros = LicitacionesFilters()
    hace_365d_iso = (datetime.now(UTC) - timedelta(days=365)).isoformat()
    corte_scoring = hace_meses(VENTANA_SCORING_MESES).isoformat()

    kpis = repo.overview_kpis(sin_filtros, conn=conn)
    adj = repo.overview_adjudicaciones_indicadores(conn=conn)
    anul, total_12m = repo.overview_tasa_anulacion(
        sin_filtros, hace_365d_iso=hace_365d_iso, conn=conn
    )
    p75 = repo.importe_p75(conn=conn)
    activas = repo.count_total_activas(conn=conn)
    cpv = loose_distinct_strings(conn, "licitaciones", "cpv")

    return [
        _fila(OV_KPIS, valor_text=json.dumps(kpis, ensure_ascii=False)),
        _fila(OV_ADJ_INDICADORES, valor_text=json.dumps(adj, ensure_ascii=False)),
        _fila(OV_TASA_ANULACION, valor_text=json.dumps({"anul": anul, "total": total_12m})),
        _fila(OV_IMPORTE_P75, valor=p75),
        _fila(OV_TOTAL_ACTIVAS, valor=float(activas)),
        _fila(META_CPV_VALUES, valor_text=json.dumps(cpv, ensure_ascii=False)),
        *_fila_opcional(conn, OV_DESGLOSE, lambda: _desglose_overview(conn, repo)),
        # Desde el día y no desde ahora: también los usan los percentiles del
        # Radar, que cuentan los plazos de hoy enteros.
        *_fila_opcional(
            conn,
            OV_VIVOS,
            lambda: repo.plazos_vivos(desde_iso=datetime.now(UTC).date().isoformat(), conn=conn),
        ),
        # Desde el día entero: el corte de 60 días de cada petición es posterior.
        *_fila_opcional(
            conn,
            OV_PUBLICADAS,
            lambda: repo.publicadas_por_fecha(
                desde_iso=(datetime.now(UTC) - timedelta(days=60)).date().isoformat(), conn=conn
            ),
        ),
        # Las dos señales del scoring que no dependen de quién pide el Radar:
        # ~5 s cada una en frío, y las pagaba el primero en abrirlo.
        *_fila_opcional(
            conn,
            SC_COMPETENCIA,
            lambda: repo.competencia_ofertas_por_cpv4(cutoff_iso=corte_scoring, conn=conn),
        ),
        *_fila_opcional(conn, SC_BAJAS, lambda: bajas_medias_del_scoring(corte_scoring, conn=conn)),
        *_fila_opcional(
            conn, LT_ORGANOS, lambda: lead_time_de_todos(conn, desde_iso=lead_time_desde_iso())
        ),
        *_filas_variantes_tecnologia(conn, repo, hace_365d_iso=hace_365d_iso),
    ]


def _read_metricas(
    metricas: tuple[str, ...],
    *,
    max_age_seconds: int,
    dimension: str = _DIMENSION,
    opcionales: tuple[str, ...] = (),
) -> tuple[str, dict[str, tuple[float | None, str | None]]] | None:
    """Lee las métricas pedidas y su ``computed_at``, o ``None`` si no sirven.

    Las ``opcionales`` se leen en el mismo viaje y pueden faltar: un snapshot
    escrito por la versión anterior del código no las trae y sigue valiendo.

    ``DISTINCT ON`` porque la tabla no tiene unicidad por métrica: si un
    precálculo dejase filas de dos tandas, gana la más reciente.
    """
    sql = (
        "SELECT DISTINCT ON (metrica) metrica, valor, valor_text, computed_at "
        "FROM kpi_snapshots "
        "WHERE dimension = %s AND metrica = ANY(%s) "
        "ORDER BY metrica, computed_at DESC"
    )
    try:
        with connect_read() as c:
            rows = c.execute(sql, (dimension, [*metricas, *opcionales])).fetchall()
    except Exception:
        log.warning("kpi_snapshot_read_failed", exc_info=True)
        return None

    if not rows and dimension != _DIMENSION:
        # Una tecnología sin variante es el caso normal —solo las más
        # frecuentes la llevan—, no una anomalía del snapshot.
        log.debug("kpi_snapshot_sin_variante", dimension=dimension)
        return None
    encontradas = sum(str(row[0]) in metricas for row in rows)
    if encontradas != len(metricas):
        log.info(
            "kpi_snapshot_incompleto",
            dimension=dimension,
            encontradas=encontradas,
            esperadas=len(metricas),
        )
        return None

    valores: dict[str, tuple[float | None, str | None]] = {}
    computed_at = ""
    for metrica, valor, valor_text, fila_computed_at in rows:
        valores[str(metrica)] = (
            float(valor) if valor is not None else None,
            str(valor_text) if valor_text is not None else None,
        )
        computed_at = max(computed_at, str(fila_computed_at))

    return (computed_at, valores) if _vigente(computed_at, max_age_seconds) else None


def _vigente(computed_at: str, max_age_seconds: int) -> bool:
    """Si un snapshot de ``computed_at`` todavía se puede servir."""
    edad_marca = instante_utc(computed_at)
    if edad_marca is None:
        log.warning("kpi_snapshot_computed_at_ilegible", computed_at=computed_at)
        return False
    edad = (datetime.now(UTC) - edad_marca).total_seconds()
    if edad > max_age_seconds:
        log.info("kpi_snapshot_caducado", edad_s=int(edad), max_age_s=max_age_seconds)
        return False
    return True


def _json_dict(raw: str | None, *, requiere: tuple[str, ...] = ()) -> dict[str, Any] | None:
    """Parsea un ``valor_text`` que debería ser un objeto JSON con ciertas claves."""
    if raw is None:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        log.warning("kpi_snapshot_json_invalido")
        return None
    if not isinstance(parsed, dict):
        return None
    faltan = [k for k in requiere if k not in parsed]
    if faltan:
        log.warning("kpi_snapshot_claves_ausentes", faltan=faltan)
        return None
    return parsed


def _tasa_par(raw: str | None) -> tuple[int, int] | None:
    """``(anuladas, total)`` de la tasa de anulación, o ``None`` si no se lee."""
    tasa = _json_dict(raw, requiere=("anul", "total"))
    return (int(tasa["anul"]), int(tasa["total"])) if tasa is not None else None


def _kpis_tipado(raw: str | None) -> KpisOverview | None:
    """Los KPIs del snapshot con la forma de ``overview_kpis``, o ``None``.

    Un valor que no se lee como número cuenta como snapshot ilegible: la pieza
    se recalcula en vivo, igual que con una clave ausente.
    """
    kpis = _json_dict(raw, requiere=_KPIS_KEYS)
    if kpis is None:
        return None
    try:
        return KpisOverview(
            total=int(kpis["total"]),
            importe_total=float(kpis["importe_total"]),
            importe_medio=float(kpis["importe_medio"]),
            organos=int(kpis["organos"]),
        )
    except (TypeError, ValueError):
        log.warning("kpi_snapshot_kpis_ilegibles")
        return None


def _adj_tipado(raw: str | None) -> dict[str, float | None] | None:
    """Los indicadores de adjudicaciones con sus valores como ``float``.

    Lo comparten el snapshot completo y la lectura suelta de
    :func:`read_adj_indicadores_snapshot`: validar dos veces lo mismo con dos
    códigos distintos acabaría aceptando en una lo que la otra rechaza.
    """
    adj = _json_dict(raw, requiere=_ADJ_KEYS)
    if adj is None:
        return None
    return {k: (float(v) if v is not None else None) for k, v in adj.items()}


def _json_con_forma[T](raw: str | None, forma: TypeAdapter[T], *, metrica: str) -> T | None:
    """``raw`` validado contra ``forma``, o ``None`` si falta o no la cumple."""
    if raw is None:
        return None
    try:
        return forma.validate_json(raw)
    except ValidationError:
        log.warning("kpi_snapshot_forma_ilegible", metrica=metrica)
        return None


def read_overview_snapshot(*, max_age_seconds: int = _DEFAULT_MAX_AGE_S) -> OverviewSnapshot | None:
    """Devuelve el snapshot del overview, o ``None`` si no hay uno utilizable.

    ``None`` significa "calculalo en vivo", nunca un error: falta de datos,
    JSON corrupto o snapshot viejo son todos casos esperables —el pipeline
    todavía no ha corrido, o falló— y ninguno justifica un 500 en un endpoint
    que sabe calcular lo mismo por sí solo.
    """
    leido = _read_metricas(
        _OVERVIEW_METRICAS,
        max_age_seconds=max_age_seconds,
        opcionales=(OV_DESGLOSE, OV_VIVOS, OV_PUBLICADAS),
    )
    if leido is None:
        return None
    computed_at, valores = leido

    activas_raw = valores[OV_TOTAL_ACTIVAS][0]
    return OverviewSnapshot(
        computed_at=computed_at,
        kpis=_kpis_tipado(valores[OV_KPIS][1]),
        adj_indicadores=_adj_tipado(valores[OV_ADJ_INDICADORES][1]),
        tasa_anulacion=_tasa_par(valores[OV_TASA_ANULACION][1]),
        # `valor` NULL es legítimo aquí: corpus sin ningún importe. Se propaga
        # como None para que el llamante no aplique umbral, no como 0.0.
        importe_p75=valores[OV_IMPORTE_P75][0],
        total_activas=int(activas_raw) if activas_raw is not None else None,
        desglose=_json_con_forma(
            valores.get(OV_DESGLOSE, (None, None))[1], _DESGLOSE, metrica=OV_DESGLOSE
        ),
        vivos=_json_con_forma(valores.get(OV_VIVOS, (None, None))[1], _VIVOS, metrica=OV_VIVOS),
        publicadas=_json_con_forma(
            valores.get(OV_PUBLICADAS, (None, None))[1], _PUBLICADAS, metrica=OV_PUBLICADAS
        ),
    )


def read_adj_indicadores_snapshot(
    *, max_age_seconds: int = _DEFAULT_MAX_AGE_S
) -> dict[str, float | None] | None:
    """Los indicadores de adjudicaciones precalculados, **con o sin filtros**.

    Es la pieza que no depende del filtro: ``overview_adjudicaciones_indicadores``
    agrega ``adjudicaciones`` entera a propósito, así que la fila ``global``
    responde igual a una petición filtrada que a una sin filtrar, con la misma
    regla de frescura (``max_age_seconds``) que el resto del snapshot. Se lee
    sola porque con filtros el resto del snapshot global no aplica, y porque
    así sobrevive a un snapshot incompleto en otra métrica.

    ``None`` —fila ausente, caducada, ilegible o cualquier error— significa lo
    de siempre: calcularlo en vivo. Nunca lanza.
    """
    try:
        leido = _read_metricas((OV_ADJ_INDICADORES,), max_age_seconds=max_age_seconds)
        if leido is None:
            return None
        return _adj_tipado(leido[1][OV_ADJ_INDICADORES][1])
    except Exception:
        log.warning("kpi_snapshot_adj_no_disponible", exc_info=True)
        return None


def _read_overview_variante(codigo: str, *, max_age_seconds: int) -> OverviewSnapshot | None:
    """La variante precalculada de una tecnología, o ``None`` si no la hay.

    Las dos métricas filtradas salen de la fila de su ``dimension``; los
    indicadores de adjudicaciones, de la global. ``importe_p75`` y
    ``total_activas`` van a ``None`` a propósito: solo describen la tabla
    entera, y con un filtro ``overview_para_hoy`` calcula su propio P75.
    """
    dimension = dimension_tecnologia(codigo)
    leido = _read_metricas(_METRICAS_VARIANTE, max_age_seconds=max_age_seconds, dimension=dimension)
    if leido is None:
        return None
    computed_at, valores = leido
    return OverviewSnapshot(
        computed_at=computed_at,
        kpis=_kpis_tipado(valores[OV_KPIS][1]),
        adj_indicadores=read_adj_indicadores_snapshot(max_age_seconds=max_age_seconds),
        tasa_anulacion=_tasa_par(valores[OV_TASA_ANULACION][1]),
        importe_p75=None,
        total_activas=None,
        dimension=dimension,
    )


def read_overview_snapshot_for(
    filters: LicitacionesFilters, *, max_age_seconds: int = _DEFAULT_MAX_AGE_S
) -> OverviewSnapshot | None:
    """El snapshot, si hay uno aplicable a ``filters``.

    Dos preguntas tienen snapshot: la tabla entera (``dimension = 'global'``) y
    **exactamente una tecnología** de las que llevan variante precalculada
    (:func:`tecnologia_de_variante`). Cualquier otro filtro devuelve ``None``:
    lo precalculado responde a esas preguntas y no a otras, y aplicarlo a una
    pregunta distinta daría números que no corresponden al filtro.

    Quien distinga entre las dos lo hace por ``dimension``; en una variante
    ``importe_p75`` y ``total_activas`` son ``None``, así que un consumidor que
    solo use esos dos campos (``/analytics/resumen/hoy``) ve lo mismo que
    antes de que existieran las variantes.

    Cualquier fallo devuelve ``None`` — leer el snapshot es una optimización, y
    ninguna optimización debe poder tumbar un endpoint que sabe calcular lo
    mismo por sí solo.
    """
    try:
        if filters.is_empty():
            return read_overview_snapshot(max_age_seconds=max_age_seconds)
        codigo = tecnologia_de_variante(filters)
        if codigo is None:
            return None
        return _read_overview_variante(codigo, max_age_seconds=max_age_seconds)
    except Exception:
        log.warning("kpi_snapshot_overview_no_disponible", exc_info=True)
        return None


def leer_con_fecha[T](
    metrica: str,
    forma: TypeAdapter[T],
    *,
    dimension: str = _DIMENSION,
    max_age_seconds: int = _DEFAULT_MAX_AGE_S,
) -> tuple[str, T] | None:
    """``(computed_at, valor)`` de una métrica JSON, o ``None`` para calcularla en vivo."""
    leido = _read_metricas((metrica,), max_age_seconds=max_age_seconds, dimension=dimension)
    if leido is None:
        return None
    computed_at, valores = leido
    valor = _json_con_forma(valores[metrica][1], forma, metrica=metrica)
    return None if valor is None else (computed_at, valor)


def olvidar(metrica: str) -> None:
    """Borra una métrica del snapshot: hasta la pasada siguiente se calcula en vivo."""
    from db.database import connect

    with connect() as c:
        c.execute("DELETE FROM kpi_snapshots WHERE metrica = %s", (metrica,))


def _leer_con_forma[T](metrica: str, forma: TypeAdapter[T], *, max_age_seconds: int) -> T | None:
    leido: tuple[str, T] | None = leer_con_fecha(metrica, forma, max_age_seconds=max_age_seconds)
    return None if leido is None else leido[1]


def read_plazos_vivos_snapshot(*, max_age_seconds: int = _DEFAULT_MAX_AGE_S) -> PlazosVivos | None:
    """Plazos e importes de lo abierto, precalculados, o ``None`` para leerlos en vivo."""
    return _leer_con_forma(OV_VIVOS, _VIVOS, max_age_seconds=max_age_seconds)


def read_competencia_snapshot(
    *, max_age_seconds: int = _DEFAULT_MAX_AGE_S
) -> MediasCompetencia | None:
    """Media de ofertas por CPV-4 precalculada, o ``None`` para calcularla en vivo."""
    return _leer_con_forma(SC_COMPETENCIA, _COMPETENCIA, max_age_seconds=max_age_seconds)


def read_bajas_snapshot(*, max_age_seconds: int = _DEFAULT_MAX_AGE_S) -> MediasBaja | None:
    """Baja media por CPV-4 precalculada, o ``None`` para calcularla en vivo."""
    return _leer_con_forma(SC_BAJAS, _BAJAS, max_age_seconds=max_age_seconds)


def read_lead_time_snapshot(
    organos: list[str], *, max_age_seconds: int = _DEFAULT_MAX_AGE_S
) -> dict[str, LeadTimeOrgano] | None:
    """Percentiles de plazo precalculados de ``organos``, o ``None`` para calcularlos en vivo.

    Un órgano que no sale en el diccionario no tenía muestra suficiente en la
    última pasada, que cubre todo el corpus: su ausencia ya es la respuesta y no
    un motivo para volver al cálculo en vivo.

    shortcut: una grafía que entra después de esa pasada sale sin estimación
    hasta la siguiente, aunque su órgano tenga histórico; guardar también las
    grafías sin muestra si se llega a ver en pantalla.

    Las claves se eligen en la base, y no con :func:`_leer_con_forma`, porque el
    objeto lleva más de mil órganos y una cartera pide unas decenas.
    """
    sql = (
        "SELECT s.computed_at, "
        "  (SELECT COALESCE(jsonb_object_agg(j.key, j.value), '{}'::jsonb)::text "
        "   FROM jsonb_each(s.valor_text::jsonb) j WHERE j.key = ANY(%s)) "
        "FROM kpi_snapshots s "
        "WHERE s.metrica = %s AND s.dimension = %s AND s.valor_text IS NOT NULL "
        "ORDER BY s.computed_at DESC LIMIT 1"
    )
    try:
        with connect_read() as c:
            fila = c.execute(sql, (organos, LT_ORGANOS, _DIMENSION)).fetchone()
    except Exception:
        log.warning("kpi_snapshot_read_failed", exc_info=True)
        return None
    if fila is None or not _vigente(str(fila[0]), max_age_seconds):
        return None
    return _json_con_forma(fila[1], _LEAD_TIME, metrica=LT_ORGANOS)


def read_meta_cpv(*, max_age_seconds: int = _DEFAULT_MAX_AGE_S) -> list[str] | None:
    """Lista de CPV distintos precalculada, o ``None`` para recalcular en vivo.

    Es la única de las cuatro listas de ``/meta/filters`` que sigue siendo cara
    tras el loose index scan: 18.203 valores distintos son 18.203 descensiones
    por el btree, unos 9,5 s. Las otras tres bajaron a decenas de milisegundos
    y se siguen resolviendo en vivo.
    """
    leido = _read_metricas((META_CPV_VALUES,), max_age_seconds=max_age_seconds)
    if leido is None:
        return None
    raw = leido[1][META_CPV_VALUES][1]
    if raw is None:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        log.warning("kpi_snapshot_cpv_json_invalido")
        return None
    if not isinstance(parsed, list):
        return None
    return [str(v) for v in parsed]
