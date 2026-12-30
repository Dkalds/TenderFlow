"""Etiquetado de retención de renovaciones (Fase 6.2 v1, RFC 20260611-2).

El único evento con positivo Y negativo observables en nuestros datos es la
renovación: el incumbente de un contrato que vence vuelve a ganar el
siguiente análogo (positivo) o lo gana otro (negativo). No inventamos
negativos sintéticos — el modelo genérico empresa-licitación queda para v2.

Construcción de pares: contrato vencido (con empresa del maestro y fecha de
fin efectiva) → siguiente adjudicación del **mismo órgano normalizado** con
**mismo CPV-4** cuya fecha de adjudicación cae en la ventana
``[fin - VENTANA_ANTICIPACION_MESES, fin + VENTANA_MESES]`` y cuyo **título se
parece** al del contrato (:data:`UMBRAL_TITULO`). Si hay varias candidatas gana
la más cercana al vencimiento. ``label = 1`` si la empresa sucesora (vía
maestro) es la misma. Un vencimiento sin sucesora clara no es una pérdida: queda
fuera. Lo que se aprende es, por tanto, quién se queda el contrato **si se
vuelve a licitar con un objeto reconocible**.

Features anti-fuga: todas se calculan con adjudicaciones estrictamente
anteriores al **ancla** del par (antigüedad de la relación órgano-empresa, nº
de contratos previos, cuota en el segmento CPV-4, HHI del segmento, contratos de otras
empresas en el mismo órgano y CPV-4, el propio CPV-4, baja con
la que se ganó el original, y nº de modificaciones / prórrogas del original en
``contrato_eventos`` como proxy de satisfacción).

**El ancla no es el vencimiento**, es ``min(fin, fecha de adjudicación de la
sucesora)`` (:func:`_emparejar`). Cuando el órgano re-licita ANTES de que
venza el contrato —lo habitual en el sector público— la sucesora cumple
``fecha_adjudicacion < fin`` y, como comparte órgano normalizado y CPV-4 por
construcción, entraba en el histórico de sus propias features: ``contratos_
previos_organo`` valía +1 exactamente cuando ``label == 1``,
``antiguedad_relacion_meses`` se movía solo en los positivos y
``cuota_segmento`` sumaba el importe de la sucesora solo si la ganaba el
incumbente. Tres features que codificaban el target, y con ellas cualquier
métrica de validación medía la fuga en vez del modelo.

**Serving** (:func:`vencimientos_proximos`, :func:`vencimientos_con_features`).
La población que se puntúa —contratos con empresa que vencen dentro del
horizonte— y sus features son dos pasos. El baseline solo necesita la población
y su clave de segmento. Hasta 2026-09 las features se calculaban igual y se
tiraban, y eran el grueso del batch (~10 min 40 s de un step de 1.049 s el
2026-09-24): 3.003 contratos, y cada uno recorría las ~698K adjudicaciones dos
veces. Ahora solo se calculan con modelo activo, desde un índice que se construye una
vez (:class:`_IndiceServing`).

Si se cambia el emparejamiento, auditar otra muestra a mano con
``python scripts/audit_retencion.py`` (acceptance: precisión ≥90% sobre 50 pares;
la medida vigente está en ``docs/runbooks/model-rollback.md``). Con ``--resueltos``
audita los vencimientos que el scoring da por resueltos (:func:`muestra_resueltos`).
"""

from __future__ import annotations

import calendar
import re
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import fsum, log1p, sqrt
from typing import Any

from db.contrato_eventos import contar_por_licitacion_y_tipo
from db.repositories.adjudicaciones import AdjudicacionRepository, AdjudicacionRetencionRow
from db.repositories.renovaciones import HORIZONTE_RENOVACIONES_MAX_MESES
from observability.logging import get_logger
from services.dedupe import normalize_organo
from services.ml.features import _fecha_dt, _fecha_opt
from shared.cpv import cpv4 as _cpv4
from shared.normalization import fold_text

log = get_logger(__name__)

_adj_repo = AdjudicacionRepository()

# Ventana de emparejamiento vencimiento→sucesora. Es **asimétrica** a
# propósito, y hasta 2026-08 no lo era (±18 meses):
#
# - hacia adelante (18 meses) el margen absorbe la demora habitual entre el fin
#   de un contrato y la formalización del siguiente;
# - hacia atrás bastan 6. El sector público re-licita con antelación, pero una
#   adjudicación 18 meses ANTES del vencimiento no es la sucesora de ese
#   contrato: es otro contrato del mismo segmento vivo en paralelo. Admitirla
#   fabricaba pares que nunca existieron y, además, recortaba el ancla de las
#   features 18 meses (ver módulo), dejando al modelo sin histórico reciente
#   justo en los pares peor emparejados.
VENTANA_MESES = 18
VENTANA_ANTICIPACION_MESES = 6

# Parecido mínimo del título (coseno TF-IDF por palabras, :class:`_Titulos`) para
# que una candidata sea la sucesora. Sin mirar el título, solo lo eran 14 de 48
# pares revisados (quién y cómo, en docs/runbooks/model-rollback.md). Con el umbral
# y los tres descartes de abajo lo son 47 de 48 en una muestra que no se usó para elegirlos (otros 4 pares, dudosos;
# 2026-12-26). El coseno pesa la palabra rara: «soporte SAP ECC» y «soporte SAP
# Gateway» casi empatan por trigramas y no son el mismo contrato.
UMBRAL_TITULO = 0.85

# Con más expedientes candidatos que estos el órgano es una central de compras y
# no se puede decir cuál sucede a cuál.
MAX_CANDIDATAS = 50

# Días a cada lado de la adjudicación en los que otro expediente del segmento con
# el mismo título es un contrato **paralelo**: un lote por provincia, una compra
# repetida. La sucesora de uno valdría igual para el otro, así que no se empareja.
# Se lleva por delante los contratos que se renuevan cada tres meses o menos.
VENTANA_PARALELOS_DIAS = 90

# Los basados de un acuerdo marco o un SDA se titulan igual entre sí y ninguno
# sucede a otro. shortcut: se reconocen por el título porque
# ``sistema_contratacion`` está vacío en el histórico, y eso descarta también la
# renovación del propio acuerdo marco; usar la columna cuando tenga dato.
_BASADO = re.compile(
    r"\bsda\b|sistema dinamico|acuerdo marco|\bcontratos? (?:basado|derivado)|\bcbam\b"
)

# Margen, en días, que la ventana de scoring suma por encima del horizonte
# (:func:`ventana_vencimientos`). La vista de Renovaciones recalcula su ventana
# en cada petición (``CURRENT_DATE``), pero el batch la fija una vez al día y el
# cron de Actions arranca con horas de retraso variable (entre las 08:05 y las
# 19:29 UTC con el mismo ``30 7 * * *``, 2026-08/09): sin margen, lo que entra
# por arriba en la vista entre una corrida y la siguiente se ve sin riesgo —NULL,
# score 0— hasta la noche siguiente. Siete días cubren además una semana de
# corridas fallidas; puntuar unos días de más no cuesta nada.
MARGEN_VENTANA_DIAS = 7

FEATURE_COLUMNS_RETENCION: tuple[str, ...] = (
    "antiguedad_relacion_meses",
    "contratos_previos_organo",
    "cuota_segmento",
    "hhi_segmento",
    "baja_original",
    "n_modificaciones",
    "n_prorrogas",
    "importe_original",
    # Medidas el 2026-12-25 sobre 870 pares emparejados sin mirar el título
    # (validación cruzada por órgano, 16 repeticiones): las dos juntas suben el
    # PR-AUC de 0,334 a 0,390. La similitud del título con los contratos previos
    # no suma nada encima y con pares cerrados lo empeora, así que no está.
    "cpv4",
    "contratos_ajenos_segmento",
)


@dataclass
class ParRetencion:
    """Un par vencimiento→sucesor con label y features."""

    licitacion_id: str
    sucesor_id: str
    empresa_id: int
    organo: str
    fecha_fin: str
    fecha_sucesor: str
    label: int  # 1 = el incumbente retuvo el contrato
    features: dict[str, float | None]
    # CPV-4 del contrato. Es la mitad de la clave de segmento con la que se
    # agregan las tasas históricas (la otra es ``normalize_organo(organo)``);
    # sin él, el serving del baseline no podía mirar la tasa de su segmento.
    cpv4: str | None = None
    # Contexto para auditoría manual
    titulo_original: str | None = None
    titulo_sucesor: str | None = None
    empresa_original: str | None = None
    empresa_sucesora: str | None = None


@dataclass(frozen=True)
class _Emparejamiento:
    """Un vencimiento con su sucesora ya elegida, antes de calcular features.

    Es el resultado intermedio que comparten :func:`construir_pares` (que le
    añade las features) y :func:`etiquetas_por_segmento` (que solo necesita
    las etiquetas): el emparejamiento se implementa una vez.
    """

    adj: AdjudicacionRetencionRow
    sucesora: AdjudicacionRetencionRow
    licitacion_id: str
    sucesor_id: str
    empresa_id: int
    organo_n: str
    cpv4: str
    fin: str
    ancla: str
    ancla_dt: datetime
    label: int
    #: La ventana de sucesión ``[fin - anticipación, fin + ventana]`` ya terminó
    #: en el último dato cargado. Con la ventana abierta la sucesora elegida es
    #: la más cercana *de las que ya existen*, y la verdadera puede no haber
    #: llegado: ver :func:`_emparejar`.
    ventana_cerrada: bool = True


def _cargar_adjudicaciones() -> list[AdjudicacionRetencionRow]:
    """Histórico ordenado por fecha de adjudicación (ver ``load_para_retencion``).

    Descarta las filas con ``fecha_adjudicacion`` imposible. El resto del módulo
    la reparsea con ``_fecha_dt`` —el parser **estricto**— en cuatro sitios:
    antigüedad de la relación, los dos extremos de la ventana de sucesión y el
    ancla anti-fuga. Una sola fila basura tumba el entrenamiento entero, que es
    exactamente como murió el carril de baja el 2026-09-01.

    El #262 cerró aquel caso concreto filtrando los años de menos de cuatro
    cifras en ``_fecha_opt``, pero este módulo no pasaba por ese parser: llamaba
    a ``_fecha_dt`` sobre el TEXT crudo. Filtrando en la carga, los cuatro call
    sites quedan cubiertos a la vez.
    """
    filas = _adj_repo.load_para_retencion()
    validas = [f for f in filas if _fecha_opt(f.get("fecha_adjudicacion")) is not None]
    if len(validas) != len(filas):
        log.warning(
            "retencion_labels_adjudicaciones_con_fecha_imposible",
            descartadas=len(filas) - len(validas),
            total=len(filas),
        )
    return validas


def _eventos_por_licitacion() -> dict[str, dict[str, int]]:
    """Modificaciones y prórrogas por licitación, proxy de satisfacción."""
    return contar_por_licitacion_y_tipo()


def _agregar_historico(
    previos: Sequence[AdjudicacionRetencionRow],
    segmento_previo: Sequence[AdjudicacionRetencionRow],
    organo_segmento_previo: Sequence[AdjudicacionRetencionRow],
    *,
    adj: AdjudicacionRetencionRow,
    eventos: dict[str, dict[str, int]],
    ancla_dt: datetime,
    empresa_id: int,
) -> dict[str, float | None]:
    """Las features a partir del histórico ya filtrado, en el orden de la carga.

    El orden importa: ``sum()`` de floats es compensada desde Python 3.12 y
    depende de la secuencia, así que otro orden daría otro último bit.
    """
    total_seg = sum(float(c["importe_adjudicado"] or 0.0) for c in segmento_previo)
    importe_empresa = sum(
        float(c["importe_adjudicado"] or 0.0)
        for c in segmento_previo
        if c.get("empresa_id") == empresa_id
    )
    por_empresa: dict[int | str, float] = defaultdict(float)
    for c in segmento_previo:
        por_empresa[c.get("empresa_id") or c.get("nombre")] += float(c["importe_adjudicado"] or 0.0)
    hhi = sum((v * 100.0 / total_seg) ** 2 for v in por_empresa.values()) if total_seg > 0 else None

    antiguedad = (
        (ancla_dt - _fecha_dt(str(previos[0]["fecha_adjudicacion"]))).days / 30.0
        if previos
        else None
    )
    return {
        "antiguedad_relacion_meses": antiguedad,
        "contratos_previos_organo": float(len(previos)),
        "cuota_segmento": importe_empresa / total_seg if total_seg > 0 else None,
        "hhi_segmento": hhi,
        "contratos_ajenos_segmento": float(
            sum(1 for c in organo_segmento_previo if c.get("empresa_id") != empresa_id)
        ),
        **_features_del_contrato(adj, eventos),
    }


def _features_del_contrato(
    adj: AdjudicacionRetencionRow, eventos: dict[str, dict[str, int]]
) -> dict[str, float | None]:
    """Las features del propio contrato: CPV, baja, importe, modificaciones y prórrogas.

    El CPV-4 va como número: el código es jerárquico, así que un corte del
    árbol separa familias contiguas.

    No miran el histórico, así que no dependen del ancla: las comparten el
    índice de entrenamiento y el de serving, que así no pueden divergir en ellas.
    """
    importe = adj.get("importe")
    adjudicado = adj.get("importe_adjudicado")
    baja_original = (
        (float(importe) - float(adjudicado)) / float(importe)
        if importe and adjudicado and float(importe) > 0
        else None
    )
    ev = eventos.get(str(adj["licitacion_id"]), {})
    cpv4 = _cpv4(adj.get("cpv"))
    return {
        "cpv4": float(cpv4) if cpv4 else None,
        "baja_original": baja_original,
        "n_modificaciones": float(ev.get("modificacion", 0)),
        "n_prorrogas": float(ev.get("prorroga", 0)),
        "importe_original": float(importe) if importe else None,
    }


class _IndiceHistorico:
    """El histórico indexado una vez para las features de **entrenamiento**.

    :func:`construir_pares` recorría el histórico entero por par (~5,5K pares
    por ~698K adjudicaciones, dos pasadas). Al entrenar, a diferencia
    del serving, cada par tiene su propia ancla y su sucesora excluida, así que
    no basta con agregar una vez: aquí se indexan las filas por ``(empresa,
    órgano normalizado)`` y por CPV-4, cada clave con sus fechas ordenadas para
    cortar por ``bisect_left`` lo anterior al ancla.

    Del prefijo se vuelve al orden de la carga antes de agregar
    (:func:`_agregar_historico`): las filas que entran, su orden y las sumas son
    los de recorrer el histórico entero, bit a bit (lo fija
    ``tests/test_ml_retencion_indices.py``). No hay sumas prefijas a
    propósito: cambiarían el último bit.
    """

    def __init__(self, adjudicaciones: list[AdjudicacionRetencionRow]) -> None:
        self._adjudicaciones = adjudicaciones
        fechas = [str(c["fecha_adjudicacion"]) for c in adjudicaciones]
        relaciones: defaultdict[tuple[object, str | None], list[int]] = defaultdict(list)
        segmentos: defaultdict[str, list[int]] = defaultdict(list)
        organo_segmentos: defaultdict[tuple[str | None, str], list[int]] = defaultdict(list)
        # ``normalize_organo`` son varias pasadas de regex: una por texto crudo.
        organos: dict[object, str | None] = {}
        for i, c in enumerate(adjudicaciones):
            organo = c.get("organo")
            if organo not in organos:
                organos[organo] = normalize_organo(organo)
            # La clave lleva el ``empresa_id`` crudo de la fila: el lookup con el
            # entero del par iguala con ``==``.
            relaciones[(c.get("empresa_id"), organos[organo])].append(i)
            cpv4 = _cpv4(c.get("cpv"))
            if cpv4 is None:
                continue
            organo_segmentos[(organos[organo], cpv4)].append(i)
            if (c.get("importe_adjudicado") or 0) > 0:
                segmentos[cpv4].append(i)
        self._relaciones = {k: self._por_fecha(v, fechas) for k, v in relaciones.items()}
        self._segmentos = {k: self._por_fecha(v, fechas) for k, v in segmentos.items()}
        self._organo_segmentos = {
            k: self._por_fecha(v, fechas) for k, v in organo_segmentos.items()
        }

    @staticmethod
    def _por_fecha(indices: list[int], fechas: list[str]) -> tuple[list[str], list[int]]:
        """``(fechas ordenadas, posiciones en la carga)``; los empates, en orden de carga."""
        orden = sorted(indices, key=fechas.__getitem__)
        return [fechas[i] for i in orden], orden

    def _anteriores(
        self,
        entrada: tuple[list[str], list[int]] | None,
        ancla: str,
        excluir: frozenset[str],
    ) -> list[AdjudicacionRetencionRow]:
        """Las filas con ``fecha_adjudicacion < ancla`` (texto), en el orden de la carga."""
        if entrada is None:
            return []
        fechas, orden = entrada
        # ``sorted`` sobre un prefijo ya ordenado es lineal (timsort): es el
        # caso normal, porque la carga llega ordenada por fecha.
        filas = (self._adjudicaciones[i] for i in sorted(orden[: bisect_left(fechas, ancla)]))
        return [c for c in filas if str(c["licitacion_id"]) not in excluir]

    def features(
        self,
        eventos: dict[str, dict[str, int]],
        *,
        adj: AdjudicacionRetencionRow,
        ancla: str,
        ancla_dt: datetime,
        organo_n: str,
        cpv4: str,
        empresa_id: int,
        excluir_licitaciones: frozenset[str] = frozenset(),
    ) -> dict[str, float | None]:
        """Features con histórico estrictamente anterior al ancla (anti-fuga).

        ``ancla`` es ``min(fin, adjudicación de la sucesora)`` en formato
        ``YYYY-MM-DD``. Se compara como texto contra ``fecha_adjudicacion``, que
        es TEXT y puede traer hora: un contrato adjudicado **el mismo día** queda
        fuera (``"2025-06-01 09:00" < "2025-06-01"`` es falso). Es deliberado: el
        orden dentro del día no es observable, así que contarlo sería adivinar a
        favor del modelo.

        ``excluir_licitaciones`` saca del histórico expedientes concretos por id.
        Es la defensa en profundidad contra la fuga que motiva el ancla: la
        sucesora se excluye siempre, porque un expediente multi-lote tiene varias
        filas en ``adjudicaciones`` y a alguna podría corresponderle una fecha
        anterior al ancla.
        """
        return _agregar_historico(
            self._anteriores(
                self._relaciones.get((empresa_id, organo_n)), ancla, excluir_licitaciones
            ),
            self._anteriores(self._segmentos.get(cpv4), ancla, excluir_licitaciones),
            self._anteriores(
                self._organo_segmentos.get((organo_n, cpv4)), ancla, excluir_licitaciones
            ),
            adj=adj,
            eventos=eventos,
            ancla_dt=ancla_dt,
            empresa_id=empresa_id,
        )


def _corte_de_datos(adjudicaciones: Sequence[Mapping[str, object]]) -> datetime:
    """Último instante observado: la ``fecha_adjudicacion`` más reciente cargada, hasta hoy.

    Es el corte contra el que se decide si la ventana de sucesión de un
    vencimiento ya terminó. El dato, no el reloj: una carga atrasada no puede
    dar por cerrada una ventana que los datos aún no cubren.

    Las fechas futuras no cuentan. La PSCP publica alguna con el año mal: una
    sola fechada en 2033 daba por cerradas todas las ventanas, y las versiones
    v5-v7 se entrenaron con dos de cada tres etiquetas provisionales.
    """
    hoy = _hoy_iso()
    # Texto ISO: el máximo como cadena es el máximo como fecha.
    fechas = (str(a["fecha_adjudicacion"])[:10] for a in adjudicaciones)
    return _fecha_dt(max((f for f in fechas if f <= hoy), default="1990-01-01"))


class _Titulos:
    """Parecido entre títulos: coseno TF-IDF por palabras, sin tildes ni mayúsculas.

    El peso de cada palabra sale del propio histórico: cuanto menos se repite,
    más distingue un contrato de otro. Un título vacío no se parece a nada.
    """

    def __init__(self, adjudicaciones: Sequence[AdjudicacionRetencionRow]) -> None:
        # Sin sklearn: se comparan unos pocos títulos cada vez, y para eso sus
        # matrices dispersas salen más lentas que intersecar conjuntos.
        self._palabras = {
            titulo: frozenset(re.findall(r"\w+", fold_text(titulo)))
            for titulo in {a.get("titulo") or "" for a in adjudicaciones}
        }
        n = len(self._palabras)
        apariciones = Counter(p for palabras in self._palabras.values() for p in palabras)
        # El cuadrado del IDF suavizado: el coseno solo usa productos de pesos.
        self._peso = {p: (log1p(n) - log1p(veces) + 1) ** 2 for p, veces in apariciones.items()}
        self._norma = {t: self._suma(palabras) for t, palabras in self._palabras.items()}

    def _suma(self, palabras: frozenset[str]) -> float:
        return fsum(self._peso[p] for p in palabras)

    def parecido(self, uno: str | None, otro: str | None) -> float:
        """Coseno entre dos títulos del histórico, de 0 a 1."""
        a, b = uno or "", otro or ""
        comunes = self._palabras[a] & self._palabras[b]
        return self._suma(comunes) / sqrt(self._norma[a] * self._norma[b]) if comunes else 0.0


def _emparejar(
    adjudicaciones: list[AdjudicacionRetencionRow],
    *,
    ventana_meses: int = VENTANA_MESES,
    anticipacion_meses: int = VENTANA_ANTICIPACION_MESES,
) -> list[_Emparejamiento]:
    """Empareja cada vencimiento con su sucesora y calcula el ancla y el label.

    La sucesora es, de las candidatas de su ventana con un título parecido
    (:data:`UMBRAL_TITULO`), la más cercana al fin. No la de título más parecido:
    cuando un contrato se renueva cada año, esa puede ser la de dentro de dos.
    A igual distancia, la de título más parecido, y después la que ganó el
    incumbente. De una renovación por lotes conserva el contrato quien repite en
    alguno, aunque se adjudicaran en días distintos.

    No se empareja, y por tanto no cuenta como pérdida, un vencimiento sin
    candidata parecida, con más de :data:`MAX_CANDIDATAS`, basado en un acuerdo
    marco o un SDA (:data:`_BASADO`), adjudicado a la vez que otro expediente
    con el mismo título (:data:`VENTANA_PARALELOS_DIAS`), o cuya sucesora tiene
    un ganador sin identificar: suele ser una grafía pendiente de revisar, y
    puede ser el propio incumbente.

    Marca ``ventana_cerrada`` contra el último ``fecha_adjudicacion`` cargado
    (el corte de los datos, no hoy). Un par con la ventana abierta tiene una
    etiqueta provisional: la sucesora es la más cercana de las adjudicadas
    hasta ahora, y la verdadera puede no haber llegado. Medido en las versiones
    v2-v4 del modelo: el último bloque de validación siempre era el peor
    (PR-AUC 0,113, 0,094 y 0,080). Entrenar y calcular tasas solo usa pares
    cerrados; detectar resueltos sí usa los abiertos (una sucesora que ya
    existe es un hecho, aunque falte ver si llega otra más cercana).

    No toca las features: quien solo necesita etiquetas (el baseline de
    ``services.ml.scoring``) no paga su coste.

    Las candidatas de un vencimiento se buscan solo dentro de su ventana, por
    ``bisect`` sobre las fechas del segmento ya parseadas y ordenadas: antes se
    recorría el segmento entero por vencimiento, O(Σ n²) por segmento. La
    elegida es la misma que recorriéndolo, y el último desempate es el orden de
    la carga (lo fija ``tests/test_ml_retencion_indices.py``). Se parsean todas
    las fechas de un segmento con vencimientos y no solo las que pasaban los otros
    filtros: una fecha imposible lanza aunque no fuese candidata. La carga (:func:`_cargar_adjudicaciones`) ya las descarta.
    """
    delta_post = timedelta(days=ventana_meses * 30)
    delta_pre = timedelta(days=anticipacion_meses * 30)
    delta_paralelos = timedelta(days=VENTANA_PARALELOS_DIAS)
    corte = _corte_de_datos(adjudicaciones)
    titulos = _Titulos(adjudicaciones)

    # Índice de candidatas a sucesora por (órgano normalizado, CPV-4).
    por_segmento: dict[tuple[str, str], list[AdjudicacionRetencionRow]] = defaultdict(list)
    for adj in adjudicaciones:
        organo_n = normalize_organo(adj.get("organo"))
        cpv4 = _cpv4(adj.get("cpv"))
        if organo_n and cpv4:
            por_segmento[(organo_n, cpv4)].append(adj)
    # Por segmento, y solo en los que tienen algún vencimiento: las fechas
    # parseadas en orden y la posición de cada una en ``por_segmento``.
    por_fecha: dict[tuple[str, str], tuple[list[datetime], list[int]]] = {}

    def _ordenado(clave: tuple[str, str]) -> tuple[list[datetime], list[int]]:
        if clave not in por_fecha:
            fechas = [_fecha_dt(str(c["fecha_adjudicacion"])) for c in por_segmento[clave]]
            orden = sorted(range(len(fechas)), key=fechas.__getitem__)
            por_fecha[clave] = ([fechas[j] for j in orden], orden)
        return por_fecha[clave]

    emparejados: list[_Emparejamiento] = []
    vistos: set[str] = set()
    for adj in adjudicaciones:
        fin = adj.get("fecha_fin_efectiva")
        # `_fecha_opt` y no `_fecha_dt`: `fecha_fin_efectiva` es TEXT y admite
        # la misma basura que `fecha_adjudicacion`. Antes se comprobaba solo
        # que no fuese vacía y se parseaba a pelo más abajo, así que una fecha
        # imposible no se saltaba la fila: reventaba el batch.
        fin_dt = _fecha_opt(fin)
        empresa_id = adj.get("empresa_id")
        organo_n = normalize_organo(adj.get("organo"))
        cpv4 = _cpv4(adj.get("cpv"))
        if fin_dt is None or empresa_id is None or not organo_n or not cpv4:
            continue
        lic_id = str(adj["licitacion_id"])
        if lic_id in vistos:
            continue  # contratos multi-lote: un par por contrato
        titulo = adj.get("titulo")

        segmento = por_segmento[(organo_n, cpv4)]
        fechas, orden = _ordenado((organo_n, cpv4))
        fecha_adj = str(adj["fecha_adjudicacion"])
        # Un fin centinela (``9999-12-31``) desbordaría ``fin_dt + delta_post``.
        hasta = fin_dt + delta_post if fin_dt <= datetime.max - delta_post else datetime.max
        candidatas = [
            (abs(fechas[k] - fin_dt), orden[k])
            for k in range(bisect_left(fechas, fin_dt - delta_pre), bisect_right(fechas, hasta))
            if segmento[orden[k]]["licitacion_id"] != adj["licitacion_id"]
            and str(segmento[orden[k]]["fecha_adjudicacion"]) > fecha_adj
        ]
        if not 1 <= len({segmento[i]["licitacion_id"] for _, i in candidatas}) <= MAX_CANDIDATAS:
            continue
        claras = [
            (distancia, -parecido, segmento[i].get("empresa_id") != empresa_id, i)
            for distancia, i in candidatas
            if (parecido := titulos.parecido(titulo, segmento[i].get("titulo"))) >= UMBRAL_TITULO
        ]
        if not claras or _BASADO.search(fold_text(titulo or "")):
            continue
        adj_dt = _fecha_dt(fecha_adj)
        a_la_vez = orden[
            bisect_left(fechas, adj_dt - delta_paralelos) : bisect_right(
                fechas, adj_dt + delta_paralelos
            )
        ]
        if any(
            segmento[i]["licitacion_id"] != adj["licitacion_id"]
            and titulos.parecido(titulo, segmento[i].get("titulo")) >= UMBRAL_TITULO
            for i in a_la_vez
        ):
            continue
        sucesora = segmento[min(claras)[-1]]
        ganadoras = {
            segmento[i].get("empresa_id")
            for *_, i in claras
            if segmento[i]["licitacion_id"] == sucesora["licitacion_id"]
        }
        # Antes del descarte: si no, otro lote del contrato lo reintentaría y solo
        # entraría cuando saliera retención.
        vistos.add(lic_id)
        if empresa_id not in ganadoras and None in ganadoras:
            continue

        # Ancla anti-fuga: en cuanto la sucesora existe, el pasado se corta ahí.
        ancla_dt = min(fin_dt, _fecha_dt(str(sucesora["fecha_adjudicacion"])))
        emparejados.append(
            _Emparejamiento(
                adj=adj,
                sucesora=sucesora,
                licitacion_id=lic_id,
                sucesor_id=str(sucesora["licitacion_id"]),
                empresa_id=int(empresa_id),
                organo_n=organo_n,
                cpv4=cpv4,
                fin=str(fin),
                ancla=ancla_dt.strftime("%Y-%m-%d"),
                ancla_dt=ancla_dt,
                label=int(empresa_id in ganadoras),
                ventana_cerrada=fin_dt + delta_post <= corte,
            )
        )
    return emparejados


def construir_pares(
    *,
    ventana_meses: int = VENTANA_MESES,
    anticipacion_meses: int = VENTANA_ANTICIPACION_MESES,
) -> list[ParRetencion]:
    """Pares etiquetados, en orden cronológico de vencimiento."""
    adjudicaciones = _cargar_adjudicaciones()
    eventos = _eventos_por_licitacion()
    indice = _IndiceHistorico(adjudicaciones)

    pares: list[ParRetencion] = [
        ParRetencion(
            licitacion_id=e.licitacion_id,
            sucesor_id=e.sucesor_id,
            empresa_id=e.empresa_id,
            organo=str(e.adj.get("organo")),
            fecha_fin=e.fin[:10],
            fecha_sucesor=str(e.sucesora["fecha_adjudicacion"])[:10],
            label=e.label,
            features=indice.features(
                eventos,
                adj=e.adj,
                ancla=e.ancla,
                ancla_dt=e.ancla_dt,
                organo_n=e.organo_n,
                cpv4=e.cpv4,
                empresa_id=e.empresa_id,
                # El original NO se excluye: es un contrato previo real de la
                # relación órgano-empresa, conocido en el ancla, y su aporte es
                # el mismo en los pares con label 0 y con label 1 (lo fija
                # ``tests/test_ml_retencion.py::test_features_anti_fuga_y_
                # auditoria``). La sucesora sí, que es la que trae el target.
                excluir_licitaciones=frozenset({e.sucesor_id}),
            ),
            cpv4=e.cpv4,
            titulo_original=e.adj.get("titulo"),
            titulo_sucesor=e.sucesora.get("titulo"),
            empresa_original=e.adj.get("nombre"),
            empresa_sucesora=e.sucesora.get("nombre"),
        )
        for e in _emparejar(
            adjudicaciones,
            ventana_meses=ventana_meses,
            anticipacion_meses=anticipacion_meses,
        )
        if e.ventana_cerrada
    ]

    # Por vencimiento y no por sucesora: con las ventanas cerradas, las
    # sucesoras más recientes son las que más tardaron, y el último 20 % que
    # valida el modelo no se parecía al resto (2026-12-25: demora mediana de 309
    # días frente a 18).
    pares.sort(key=lambda p: p.fecha_fin)
    log.info(
        "retencion_labels_built",
        pares=len(pares),
        positivos=sum(p.label for p in pares),
    )
    return pares


@dataclass(frozen=True)
class Desenlace:
    """Quién se quedó un vencimiento, con lo justo para juzgar lo que se predijo."""

    licitacion_id: str
    empresa_id: int
    fecha_sucesor: str
    label: int  # 1 = el incumbente retuvo el contrato


def _decidido(e: _Emparejamiento, corte: datetime) -> bool:
    """¿Es definitiva la sucesora, aunque la ventana siga abierta?

    La elegida es la más cercana al fin. En cuanto ha pasado del fin tanto
    tiempo como la separa de él, ninguna adjudicación futura puede quedar más
    cerca, salvo que se cargue con retraso. Sí puede desaparecer el par, si el
    segmento pasa de :data:`MAX_CANDIDATAS` antes de que la ventana se cierre. El
    desenlace se recalcula cada noche y se corrige solo. Con la ventana cerrada
    (18 meses) el primer resultado de una predicción tardaría hasta 2028.
    """
    fin = _fecha_dt(e.fin)
    return fin + abs(_fecha_dt(str(e.sucesora["fecha_adjudicacion"])) - fin) <= corte


@dataclass(frozen=True)
class EtiquetasPorSegmento:
    """Lo que el serving necesita del emparejamiento, sacado de una sola pasada.

    ``conteos`` es ``(retenidos, pares)`` por ``(órgano normalizado, CPV-4)``
    sobre los MISMOS pares vencimiento→sucesora que entrena el modelo: la
    materia prima del baseline, que es quien decide cómo convertirla en tasa
    (``services.ml.scoring._baseline_retencion``).

    ``con_sucesora`` son los expedientes cuyo vencimiento ya tiene sucesora
    adjudicada según la misma heurística (:func:`_emparejar`). No se limita al
    pasado: un contrato que vence dentro de tres meses y que ya se re-licitó hace
    uno, con un título parecido, aparece aquí, y es justo el caso que el scoring
    tiene que reconocer entre sus vencimientos.

    ``desenlaces`` son los pares ya decididos (:func:`_decidido`): contra ellos
    se mide lo que se predijo (``services.ml.calibration.calibracion_retencion``).
    """

    conteos: dict[tuple[str, str], tuple[int, int]]
    con_sucesora: frozenset[str]
    desenlaces: tuple[Desenlace, ...] = ()


def etiquetas_por_segmento(
    adjudicaciones: list[AdjudicacionRetencionRow] | None = None,
    *,
    ventana_meses: int = VENTANA_MESES,
    anticipacion_meses: int = VENTANA_ANTICIPACION_MESES,
) -> EtiquetasPorSegmento:
    """Etiquetas agregadas por segmento y expedientes con sucesora, en una pasada.

    ``adjudicaciones`` permite pasar el histórico ya cargado: el scoring lo
    comparte con la población y las features. El 2026-09-24 la carga de las
    tasas repetía la de la población —las mismas 697.876 filas, ~1 min más—.
    Sin él se carga aquí.

    No calcula features a propósito: el baseline solo necesita etiquetas.
    """
    if adjudicaciones is None:
        adjudicaciones = _cargar_adjudicaciones()
    retenidos: Counter[tuple[str, str]] = Counter()
    pares: Counter[tuple[str, str]] = Counter()
    con_sucesora: set[str] = set()
    desenlaces: list[Desenlace] = []
    corte = _corte_de_datos(adjudicaciones)
    for e in _emparejar(
        adjudicaciones,
        ventana_meses=ventana_meses,
        anticipacion_meses=anticipacion_meses,
    ):
        con_sucesora.add(e.licitacion_id)
        if _decidido(e, corte):
            desenlaces.append(
                Desenlace(
                    licitacion_id=e.licitacion_id,
                    empresa_id=e.empresa_id,
                    fecha_sucesor=str(e.sucesora["fecha_adjudicacion"])[:10],
                    label=e.label,
                )
            )
        if not e.ventana_cerrada:
            continue
        clave = (e.organo_n, e.cpv4)
        retenidos[clave] += e.label
        pares[clave] += 1
    return EtiquetasPorSegmento(
        conteos={clave: (retenidos[clave], n) for clave, n in pares.items()},
        con_sucesora=frozenset(con_sucesora),
        desenlaces=tuple(desenlaces),
    )


# ── Serving: población y features de los vencimientos próximos ──────────────


def _hoy_iso(hoy: str | None = None) -> str:
    """``hoy`` normalizado a ``YYYY-MM-DD``; la fecha local de hoy si no se pasa.

    Es a la vez el borde inferior de la ventana y el ancla de las features de
    serving, que se compara **como texto** contra ``fecha_adjudicacion``: por
    eso se normaliza, porque ``"2026-09-24 00:00"`` y ``"2026-09-24"`` no
    cortan igual.
    """
    return _fecha_dt(hoy).strftime("%Y-%m-%d") if hoy else datetime.now().strftime("%Y-%m-%d")


def _sumar_meses(base: date, meses: int) -> date:
    """``base + meses`` con la aritmética de ``date + N * INTERVAL '1 month'``.

    Meses de calendario y, si el día no existe en el mes de destino, el último
    del mes (31-ene + 1 mes = 28 o 29-feb), que es lo que hace Postgres.
    """
    indice = base.month - 1 + meses
    anio, mes = base.year + indice // 12, indice % 12 + 1
    return date(anio, mes, min(base.day, calendar.monthrange(anio, mes)[1]))


def ventana_vencimientos(months_ahead: int, *, hoy: str | None = None) -> tuple[str, str]:
    """``(desde, hasta)`` de los vencimientos que puntúa el batch, en ``YYYY-MM-DD``.

    Espejo de ``db.repositories.renovaciones.rango_vencimiento_sql()``, que es
    lo que filtra la vista: hoy, y hoy más ``months_ahead`` meses **de
    calendario**, más :data:`MARGEN_VENTANA_DIAS`. Hasta 2026-09 aquí se
    sumaban meses de 30 días: 12 meses eran 360 días, y los contratos que
    vencían en los últimos cinco o seis días del año que enseña la vista salían
    sin riesgo. Con el margen, todo contrato visible en la vista con ``months <=
    months_ahead`` cae dentro, con la misma comparación de texto sobre la misma
    fecha de fin (``fecha_fin_sql``).

    Supone que ``CURRENT_DATE`` en la BD y la fecha local del batch coinciden
    (UTC los dos por defecto: Postgres gestionado y runners de Actions). Un
    desfase de un día hacia delante lo absorbe el margen; uno hacia atrás
    dejaría sin puntuar, ese día, los contratos que vencen ese mismo día.
    """
    base = _fecha_dt(_hoy_iso(hoy)).date()
    hasta = _sumar_meses(base, months_ahead) + timedelta(days=MARGEN_VENTANA_DIAS)
    return base.isoformat(), hasta.isoformat()


@dataclass(frozen=True)
class _Vencimiento:
    """Un contrato de la población de scoring, con la fila de la que sale.

    La fila hace falta para las features del propio contrato (baja, importe,
    eventos) y la clave normalizada para buscar su histórico en el índice;
    ninguna de las dos viaja en :class:`ParRetencion`.
    """

    adj: AdjudicacionRetencionRow
    licitacion_id: str
    empresa_id: int
    organo_n: str
    cpv4: str
    fin: str

    def par(self, features: dict[str, float | None]) -> ParRetencion:
        """Fila de inferencia: ``label = -1`` y ``sucesor_id`` vacío la marcan."""
        return ParRetencion(
            licitacion_id=self.licitacion_id,
            sucesor_id="",
            empresa_id=self.empresa_id,
            organo=str(self.adj.get("organo")),
            fecha_fin=self.fin,
            fecha_sucesor="",
            label=-1,
            features=features,
            cpv4=self.cpv4,
            titulo_original=self.adj.get("titulo"),
            empresa_original=self.adj.get("nombre"),
        )


def _vencimientos(
    adjudicaciones: list[AdjudicacionRetencionRow], *, desde: str, hasta: str
) -> list[_Vencimiento]:
    """Contratos con empresa cuyo fin cae en ``[desde, hasta]``, uno por expediente y empresa.

    Fin efectivo (como texto) dentro de la ventana, ``empresa_id``, órgano
    normalizado y CPV-4 válido; de cada ``(expediente, empresa)`` la **primera
    fila que pasa** en el orden cronológico de la carga. Hasta 2026-11 era uno
    por expediente: Renovaciones pinta una fila por adjudicatario y las
    features dependen de la empresa (antigüedad, cuota, contratos previos), así
    que en un expediente con varios adjudicatarios todos veían el riesgo del
    primero. Las condiciones baratas van primero para no normalizar el
    órgano de las ~698K filas cuando solo unas miles caen en la ventana; el
    orden de las comprobaciones no cambia qué filas pasan.
    """
    vencimientos: list[_Vencimiento] = []
    vistos: set[tuple[str, int]] = set()
    for adj in adjudicaciones:
        fin = adj.get("fecha_fin_efectiva")
        empresa_id = adj.get("empresa_id")
        if not fin or empresa_id is None or not (desde <= str(fin)[:10] <= hasta):
            continue
        lic_id = str(adj["licitacion_id"])
        clave = (lic_id, int(empresa_id))
        if clave in vistos:
            continue
        organo_n = normalize_organo(adj.get("organo"))
        cpv4 = _cpv4(adj.get("cpv"))
        if not organo_n or not cpv4:
            continue
        vistos.add(clave)
        vencimientos.append(
            _Vencimiento(
                adj=adj,
                licitacion_id=lic_id,
                empresa_id=int(empresa_id),
                organo_n=organo_n,
                cpv4=cpv4,
                fin=str(fin)[:10],
            )
        )
    return vencimientos


def _acumulado_vacio() -> defaultdict[object, float]:
    """Acumulador de importe por empresa de un segmento (base del HHI)."""
    return defaultdict(float)


class _IndiceServing:
    """El histórico anterior al ancla, indexado una vez para toda la población.

    Al servir, todas las filas comparten el ancla (hoy) y no excluyen nada, así
    que «lo anterior al ancla» es lo mismo para todas.
    Aquí se recorre una vez y se guarda solo lo que la población va a pedir:
    por ``(empresa, órgano normalizado)``, el primer contrato previo y cuántos
    hay; por CPV-4, los importes previos (el total, y los de cada empresa para
    la cuota) y el acumulado por empresa con el que se calcula el HHI.

    Tiene que dar EXACTAMENTE los valores de recorrer el histórico contrato a
    contrato, y lo fija ``tests/test_ml_retencion_serving.py``: la misma comparación de texto
    contra el ancla, las filas en el mismo orden y la misma ``sum()`` sobre la
    misma secuencia de importes. Lo último no es pedantería: desde Python 3.12
    ``sum()`` de floats es compensada, así que acumular a mano con ``+=`` daría
    otro último bit, y el modelo recibiría features distintas de las que se
    validaron. El acumulado del HHI sí es un ``+=`` porque así lo hace
    :func:`_agregar_historico`.
    """

    def __init__(
        self,
        adjudicaciones: list[AdjudicacionRetencionRow],
        vencimientos: list[_Vencimiento],
        *,
        ancla: str,
    ) -> None:
        self._ancla_dt = _fecha_dt(ancla)
        empresas = {v.empresa_id for v in vencimientos}
        relaciones = {(v.empresa_id, v.organo_n) for v in vencimientos}
        segmentos = {v.cpv4 for v in vencimientos}
        cuotas = {(v.cpv4, v.empresa_id) for v in vencimientos}
        organo_segmentos = {(v.organo_n, v.cpv4) for v in vencimientos}

        # Las claves llevan el ``empresa_id`` crudo de la fila —``object``: la
        # fila llega de la BD sin tipar— y así el lookup con el entero de la
        # población iguala con ``==``.
        self._primer_contrato: dict[tuple[object, str | None], str] = {}
        self._contratos_previos: Counter[tuple[object, str | None]] = Counter()
        self._contratos_segmento: Counter[tuple[str | None, str]] = Counter()
        self._contratos_segmento_empresa: Counter[tuple[str | None, str, object]] = Counter()
        self._importes: defaultdict[str, list[float]] = defaultdict(list)
        self._importes_empresa: defaultdict[tuple[str, object], list[float]] = defaultdict(list)
        self._acumulado_hhi: defaultdict[str, defaultdict[object, float]] = defaultdict(
            _acumulado_vacio
        )
        self._por_segmento: dict[str, tuple[float, float | None]] = {}
        # ``normalize_organo`` son varias pasadas de regex y el mismo órgano se
        # repite en miles de filas: se normaliza una vez por texto crudo.
        organos: dict[object, str | None] = {}

        for c in adjudicaciones:
            if str(c["fecha_adjudicacion"]) >= ancla:
                continue
            empresa = c.get("empresa_id")
            cpv4 = _cpv4(c.get("cpv"))
            if empresa in empresas or cpv4 in segmentos:
                organo = c.get("organo")
                if organo not in organos:
                    organos[organo] = normalize_organo(organo)
                organo_n = organos[organo]
                relacion = (empresa, organo_n)
                if relacion in relaciones:
                    self._primer_contrato.setdefault(relacion, str(c["fecha_adjudicacion"]))
                    self._contratos_previos[relacion] += 1
                if cpv4 is not None and (organo_n, cpv4) in organo_segmentos:
                    self._contratos_segmento[(organo_n, cpv4)] += 1
                    self._contratos_segmento_empresa[(organo_n, cpv4, empresa)] += 1
            if cpv4 is not None and cpv4 in segmentos and (c.get("importe_adjudicado") or 0) > 0:
                importe = float(c["importe_adjudicado"] or 0.0)
                self._importes[cpv4].append(importe)
                if (cpv4, empresa) in cuotas:
                    self._importes_empresa[(cpv4, empresa)].append(importe)
                self._acumulado_hhi[cpv4][empresa or c.get("nombre")] += importe

    def features(
        self, v: _Vencimiento, eventos: dict[str, dict[str, int]]
    ) -> dict[str, float | None]:
        """Lo que daría :meth:`_IndiceHistorico.features` con ``ancla = hoy`` y sin exclusiones."""
        relacion = (v.empresa_id, v.organo_n)
        primero = self._primer_contrato.get(relacion)
        total_seg, hhi = self._segmento(v.cpv4)
        importe_empresa = sum(self._importes_empresa.get((v.cpv4, v.empresa_id), []))
        return {
            "antiguedad_relacion_meses": (
                (self._ancla_dt - _fecha_dt(primero)).days / 30.0 if primero is not None else None
            ),
            "contratos_previos_organo": float(self._contratos_previos[relacion]),
            "cuota_segmento": importe_empresa / total_seg if total_seg > 0 else None,
            "hhi_segmento": hhi,
            "contratos_ajenos_segmento": float(
                self._contratos_segmento[(v.organo_n, v.cpv4)]
                - self._contratos_segmento_empresa[(v.organo_n, v.cpv4, v.empresa_id)]
            ),
            **_features_del_contrato(v.adj, eventos),
        }

    def _segmento(self, cpv4: str) -> tuple[float, float | None]:
        """``(total, HHI)`` de lo adjudicado antes del ancla en el CPV-4, una vez."""
        if cpv4 not in self._por_segmento:
            total = sum(self._importes.get(cpv4, []))
            hhi = (
                sum((x * 100.0 / total) ** 2 for x in self._acumulado_hhi[cpv4].values())
                if total > 0
                else None
            )
            self._por_segmento[cpv4] = (total, hhi)
        return self._por_segmento[cpv4]


def vencimientos_proximos(
    adjudicaciones: list[AdjudicacionRetencionRow], *, months_ahead: int, hoy: str | None = None
) -> list[ParRetencion]:
    """Población de scoring **sin features**: lo único que necesita el baseline.

    Contratos con empresa que vencen dentro de :func:`ventana_vencimientos`,
    uno por expediente y empresa, con ``features={}``. El baseline solo mira ``organo``
    y ``cpv4``, su clave de segmento: calcular aquí las features para tirarlas
    era el grueso del batch (ver el docstring del módulo).
    """
    desde, hasta = ventana_vencimientos(months_ahead, hoy=hoy)
    return [v.par({}) for v in _vencimientos(adjudicaciones, desde=desde, hasta=hasta)]


def vencimientos_con_features(
    adjudicaciones: list[AdjudicacionRetencionRow],
    *,
    months_ahead: int,
    hoy: str | None = None,
    eventos: dict[str, dict[str, int]] | None = None,
) -> list[ParRetencion]:
    """La población de :func:`vencimientos_proximos` con las features del modelo.

    Mismas features que el entrenamiento, con el histórico anterior a hoy (al
    servir no hay fuga: la sucesora aún no existe), desde un índice que recorre
    el histórico una sola vez (:class:`_IndiceServing`). ``eventos``
    se carga aquí si no se pasa, y solo si hay algún vencimiento que puntuar.
    """
    ancla = _hoy_iso(hoy)
    desde, hasta = ventana_vencimientos(months_ahead, hoy=ancla)
    vencimientos = _vencimientos(adjudicaciones, desde=desde, hasta=hasta)
    if not vencimientos:
        return []
    if eventos is None:
        eventos = _eventos_por_licitacion()
    indice = _IndiceServing(adjudicaciones, vencimientos, ancla=ancla)
    return [v.par(indice.features(v, eventos)) for v in vencimientos]


def muestra_auditoria(n: int = 50) -> list[dict[str, Any]]:
    """Muestra determinista para la auditoría manual previa al entrenamiento."""
    pares = construir_pares()
    paso = max(1, len(pares) // n)
    return [
        {
            "original": p.licitacion_id,
            "titulo_original": p.titulo_original,
            "empresa_original": p.empresa_original,
            "sucesor": p.sucesor_id,
            "titulo_sucesor": p.titulo_sucesor,
            "empresa_sucesora": p.empresa_sucesora,
            "fecha_fin": p.fecha_fin,
            "fecha_sucesor": p.fecha_sucesor,
            "label": p.label,
        }
        for p in pares[::paso][:n]
    ]


def muestra_resueltos(
    n: int = 50,
    *,
    months_ahead: int = HORIZONTE_RENOVACIONES_MAX_MESES,
    hoy: str | None = None,
) -> list[dict[str, Any]]:
    """Muestra determinista de los vencimientos que el scoring da por **resueltos**.

    Son los de ``resueltos_detectados``: contratos de la población de scoring
    (:func:`vencimientos_proximos`, el mismo horizonte que el batch) con
    sucesora según :func:`_emparejar`, sin filtrar la ventana cerrada, que es
    lo que hace ``con_sucesora`` en ``services.ml.scoring._separar_resueltos``.
    Auditarlos a mano es lo que falta para decidir
    ``ML_RETENCION_EXCLUIR_RESUELTOS``: la heurística aún puede dar por sucesora
    un contrato paralelo del mismo órgano con el título casi igual.
    """
    adjudicaciones = _cargar_adjudicaciones()
    poblacion = {
        p.licitacion_id
        for p in vencimientos_proximos(adjudicaciones, months_ahead=months_ahead, hoy=hoy)
    }
    resueltos = sorted(
        (e for e in _emparejar(adjudicaciones) if e.licitacion_id in poblacion),
        key=lambda e: (e.fin, e.licitacion_id),
    )
    paso = max(1, len(resueltos) // n)
    return [
        {
            "original": e.licitacion_id,
            "titulo_original": e.adj.get("titulo"),
            "empresa_original": e.adj.get("nombre"),
            "sucesor": e.sucesor_id,
            "titulo_sucesor": e.sucesora.get("titulo"),
            "empresa_sucesora": e.sucesora.get("nombre"),
            "fecha_fin": e.fin[:10],
            "fecha_sucesor": str(e.sucesora["fecha_adjudicacion"])[:10],
            "label": e.label,
            "ventana_cerrada": e.ventana_cerrada,
        }
        for e in resueltos[::paso][:n]
    ]
