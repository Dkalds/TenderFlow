"""Extracción de features para los modelos predictivos (Fase 6, RFC 20260611-2).

Tres garantías que este módulo sostiene, y que antes no sostenía:

**1. Ancla temporal única.** Cada observación se mira desde la fecha de
publicación de su licitación, en entrenamiento y en scoring. Antes las features
estacionales se anclaban a ``fecha_adjudicacion`` al entrenar y a
``datetime.now()`` al servir --dos eventos distintos-- y los agregados
históricos se calculaban as-of-adjudicación, meses de información que en
scoring todavía no existen. El precio de la simetría es descartar el histórico
posterior a la publicación de una licitación abierta antigua; la alternativa
era una distribución de entrada distinta en cada camino.

**2. Ausencia de fuga temporal.** Las filas se recorren en orden de fecha
ancla y los eventos de adjudicación se incorporan a los acumuladores solo
cuando su fecha es **estrictamente anterior** al ancla de la fila que se está
calculando (merge de dos flujos ordenados, :func:`_procesar`). Como el ancla
está acotada a no superar la fecha de adjudicación (``LEAST`` en
``db.repositories.ml_dataset``), una fila nunca puede ver su propio resultado
ni ninguno posterior a su publicación.

**3. Features que existen al predecir.** Ninguna columna se lee de
``adjudicaciones``. ``n_ofertas_recibidas`` era la señal más fuerte del
dataset y solo existe *después* de adjudicar: en scoring era NaN en el 100% de
las filas, así que el MAE de validación describía un modelo que no era el que
se servía. Se sustituye por la competencia **histórica** del segmento
(``n_ofertas_media_*``), que sí se conoce antes de adjudicar.

Los agregados históricos van suavizados (empirical Bayes hacia el prior del
segmento padre) y acompañados de su ``n_obs``: un órgano con una sola
observación entregaba antes ese valor a cara descubierta. El HHI del segmento
usa ventana expansiva (todo el histórico estricto anterior al ancla) en lugar
de 24 meses móviles -- misma garantía anti-fuga, coste O(1) por fila.

``baja_edicion_anterior`` no es una media: es la baja del contrato ya adjudicado
del mismo órgano y división CPV cuyo título más se parece (:class:`_EdicionAnterior`).

Sin dependencias nuevas: dict/deque de stdlib, más el normalizador de fechas
canónico (``shared.dates.to_iso_date``); numpy solo aparece en los módulos de
modelo.
"""

from __future__ import annotations

import math
from collections import defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from db.repositories.ml_dataset import MlDatasetRepository
from services.ml.titulos import Titulos
from shared.cpv import cpv4 as _cpv4
from shared.dates import to_iso_date
from shared.estados import ESTADOS_CERRADOS

# Bandas de importe con cortes en los umbrales SARA habituales (€, sin IVA).
_BANDAS_IMPORTE = (15_000.0, 60_000.0, 143_000.0, 221_000.0, 750_000.0, 5_538_000.0)

# Ventanas de los agregados históricos de baja: la larga da nivel estable, la
# corta permite seguir un desplazamiento reciente. Un GBM no extrapola
# tendencia, así que el nivel reciente hay que dárselo explícito.
_VENTANA_MESES = 24
_VENTANA_CORTA_MESES = 6

# Peso del prior en el suavizado empirical-Bayes de las medias por segmento:
# con n observaciones, la media publicada es (n*media + k*prior) / (n + k).
# k = 10 significa "hasta ~10 observaciones confío más en el segmento padre".
_SHRINKAGE_K_DEFECTO = 10.0

# Parecido mínimo del título para contar como edición anterior. Más laxo que el de
# retención (0,85): allí un falso par es una etiqueta mala, aquí una feature más
# ruidosa. Medido el 2027-01-02 en 514 contratos servidos: con 0,5 la tienen 111 y
# mezclarla al 25 % con p50 baja su error de 13,6 a 12,4 puntos; entre 0,35 y 0,85
# mejora siempre.
_UMBRAL_EDICION = 0.5

# Plazo de presentación admisible (días). Fuera de rango son errores de fuente
# (fecha límite anterior a la publicación, o plazos de años).
_PLAZO_MAX_DIAS = 400

# Cuánto sigue contando como «abierta» una licitación sin adjudicar, medido
# desde su fecha de referencia (fin del plazo de ofertas o, si falta, la
# publicación: ``db.sql_fragments.fecha_referencia_abierta_sql``). Pasado ese
# margen es un expediente que nadie va a adjudicar ya en nuestros datos: el
# 2026-09-24 al menos el 5% de las 4.414 «abiertas» que se puntuaban era de
# 2019 o antes. Doce meses cubren con holgura la demora habitual entre el fin
# del plazo y la adjudicación. :func:`corte_abiertas_vivas` convierte el margen
# en fecha para la población del scoring y para la purga de sus filas.
MESES_MAX_SIN_ADJUDICAR = 12

# Unidades de duración de CODICE a meses (mismo mapeo que FECHA_FIN_SQL).
_UNIDAD_A_MESES = {"ANN": 12.0, "MON": 1.0, "DAY": 1.0 / 30.0}

# Clave única del acumulador global (prior del suavizado). Reutiliza _MediaMovil
# para que el prior comparta ventana temporal con las medias por segmento.
_CLAVE_GLOBAL = "__global__"

# Orden canónico de columnas del dataset (el modelo depende de él y
# ``BajaModel.predict`` lo verifica contra el que se serializó). Una columna nueva
# se añade sin retirar la versión activa, que sigue leyendo las suyas; quitar o
# reordenar una sí la invalida.
FEATURE_COLUMNS: tuple[str, ...] = (
    # categóricas
    "cpv2",
    "cpv4",
    "tipo_contrato",
    "ccaa",
    "provincia",
    "organo",
    "fuente",
    "banda_importe",
    "procedimiento",
    "tramitacion",
    # numéricas (NaN permitido — HistGradientBoosting lo maneja nativo)
    "log_importe",
    "plazo_dias",
    "duracion_meses",
    "log_importe_mensual",
    "n_lotes",
    "peso_precio_pct",
    "mes",
    "trimestre",
    "baja_media_organo",
    "baja_media_cpv4",
    "baja_media_organo_cpv4",
    "baja_media_cpv4_6m",
    "baja_media_organo_cpv4_6m",
    "baja_std_cpv4",
    "n_obs_organo",
    "n_obs_cpv4",
    "n_obs_organo_cpv4",
    "n_ofertas_media_cpv4",
    "n_ofertas_media_organo_cpv4",
    "hhi_segmento",
    "baja_edicion_anterior",
)
CATEGORICAL_COLUMNS: tuple[str, ...] = FEATURE_COLUMNS[:10]


@dataclass
class FilaDataset:
    """Una observación: features + target (None en filas de scoring)."""

    licitacion_id: str
    fecha: str
    features: dict[str, Any]
    baja: float | None = None
    #: ``lotes.numero`` en el dataset por lote (``por_lote=True``); ``None`` en
    #: el agregado y en las filas por lote de un expediente de lote único.
    lote_numero: str | None = None


@dataclass
class _Evento:
    """Adjudicación resuelta que alimenta los acumuladores históricos."""

    fecha: datetime
    organo: str | None
    cpv4: str | None
    baja: float
    n_ofertas: float | None
    licitacion_id: str
    titulo: str | None


@dataclass
class _Cuota:
    """Importe que una empresa se llevó de un expediente (alimenta el HHI)."""

    fecha: datetime
    cpv4: str | None
    ccaa: str | None
    empresa: Any
    importe: float


def _banda_importe(importe: float | None) -> str:
    if not importe or importe <= 0:
        return "b_na"
    for i, corte in enumerate(_BANDAS_IMPORTE):
        if importe < corte:
            return f"b{i}"
    return f"b{len(_BANDAS_IMPORTE)}"


# Año por debajo del cual una fecha del corpus es basura de la fuente, no un
# dato. Ver ``_fecha_opt``: es también el umbral exacto a partir del cual
# ``strftime('%Y')`` deja de poder releerse con ``strptime('%Y')`` en glibc.
_ANIO_MINIMO = 1000


def _fecha_dt(fecha: str) -> datetime:
    """``datetime`` de una fecha del dataset. Lanza ``ValueError`` si no parsea.

    Normaliza primero con :func:`shared.dates.to_iso_date`, el normalizador
    canónico del proyecto: las columnas de fecha son TEXT y la fuente publica
    también ``DD/MM/YYYY`` y ``DD-MM-YYYY``, que antes llegaban aquí crudas y
    reventaban el parseo. Es **estricto**: donde ``to_iso_date`` da ``None``
    (otro formato, un 31 de febrero), lanza en vez de inventar una fecha. Quien no pueda permitirse la excepción usa
    :func:`_fecha_opt` o :func:`fecha_valida` y descarta la fila.
    """
    iso = to_iso_date(fecha)
    if not iso:
        raise ValueError(f"fecha vacía o ilegible: {fecha!r}")
    # Ya es `AAAA-MM-DD`; `fromisoformat` va unas 40 veces más rápido que `strptime`,
    # y el baseline de baja pasa por aquí por fila en cada fold.
    return datetime.fromisoformat(iso)


def _fecha_opt(fecha: Any) -> datetime | None:
    """Parseo tolerante: las columnas de fecha son TEXT y admiten basura.

    Un año de menos de cuatro cifras se descarta como basura. No es purismo:
    ``%Y`` **no es simétrico** entre ``strptime`` y ``strftime``. ``strptime``
    exige exactamente cuatro dígitos, pero ``strftime`` de glibc no rellena
    con ceros los años < 1000 (el de Windows sí). Así que un
    ``fecha_adjudicacion`` de ``'0019-12-10'`` —lo tiene el expediente
    ``19/002/5-2`` en producción, y ``'0202-02-27'`` otro de PSCP— parseaba
    aquí sin problema, ganaba el ``LEAST`` que calcula ``fecha_anchor``, se
    reserializaba como ``'19-12-10'`` al construir ``FilaDataset.fecha`` y
    reventaba el siguiente parseo. El reentrenamiento mensual de
    ``ml-entrenar.yml`` (modelo ``predictivos``) murió así, y solo en Linux -- por eso la suite
    local nunca lo vio. Descartarlo en el único parser tolerante lo mantiene
    fuera de todos los consumidores a la vez, y el ``or`` de ``_ancla`` cae a
    ``fecha_publicacion``, que para esas filas sí es una fecha real.
    """
    if not fecha:
        return None
    try:
        parseada = _fecha_dt(str(fecha))
    except ValueError:
        return None
    return parseada if parseada.year >= _ANIO_MINIMO else None


def corte_abiertas_vivas(ahora: str | None = None) -> str:
    """Fecha ``YYYY-MM-DD`` por debajo de la cual una abierta se da por muerta.

    Es :data:`MESES_MAX_SIN_ADJUDICAR` hacia atrás desde ``ahora`` (hoy si no
    se pasa), en meses de 30 días como el resto del módulo. Una sola función
    para los dos usos —la población del batch y la purga de sus filas en
    ``scheduler.jobs.ml_predicciones``— porque con dos cortes distintos habría
    expedientes que ni se puntúan ni se purgan.

    ``ahora`` admite el mismo texto que :func:`features_licitaciones_abiertas`.
    """
    base = _fecha_opt(ahora) or datetime.now()
    return (base - timedelta(days=MESES_MAX_SIN_ADJUDICAR * 30)).date().isoformat()


def fecha_valida(fecha: Any) -> bool:
    """¿Es ``fecha`` parseable por :func:`_fecha_dt`?

    Existe para que los llamadores que recorren el dataset (los cortes
    temporales de ``services.ml.baja_model``) puedan **descartar** la fila
    inválida en vez de abortar el entrenamiento entero, sin duplicar el
    criterio de parseo ni capturar ``ValueError`` dentro de un bucle.
    """
    return _fecha_opt(fecha) is not None


def _plazo_dias(publicacion: Any, limite: Any) -> float | None:
    """Días entre publicación y fecha límite de presentación.

    Proxy de tramitación urgente: un plazo corto reduce el número de
    licitadores y con él la baja. ``None`` fuera de rango plausible.
    """
    pub, lim = _fecha_opt(publicacion), _fecha_opt(limite)
    if pub is None or lim is None:
        return None
    dias = (lim - pub).days
    return float(dias) if 0 <= dias <= _PLAZO_MAX_DIAS else None


def _duracion_meses(valor: Any, unidad: Any) -> float | None:
    if valor is None:
        return None
    factor = _UNIDAD_A_MESES.get(str(unidad or "").strip().upper())
    if factor is None:
        return None
    meses = float(valor) * factor
    return meses if meses > 0 else None


def _shrink(n: int, media: float | None, prior: float | None) -> float | None:
    """Media suavizada hacia ``prior`` con peso ``_SHRINKAGE_K_DEFECTO`` (empirical Bayes)."""
    if media is None or n <= 0:
        return prior
    if prior is None:
        return media
    return (n * media + _SHRINKAGE_K_DEFECTO * prior) / (n + _SHRINKAGE_K_DEFECTO)


class _MediaMovil:
    """Media móvil por clave con ventana temporal, con conteo y dispersión.

    Las consultas llegan en orden de fecha no decreciente (las filas se
    procesan ordenadas por su ancla) y el recorte de la cola es destructivo:
    consultar hacia atrás daría un resultado incorrecto.
    """

    def __init__(self, meses: int = _VENTANA_MESES) -> None:
        self._delta = timedelta(days=meses * 30)
        self._colas: dict[str, deque[tuple[datetime, float]]] = defaultdict(deque)
        self._sumas: dict[str, float] = defaultdict(float)
        self._sumas_sq: dict[str, float] = defaultdict(float)

    def _recortar(self, clave: str, fecha: datetime) -> deque[tuple[datetime, float]]:
        cola = self._colas[clave]
        limite = fecha - self._delta
        while cola and cola[0][0] < limite:
            _, valor = cola.popleft()
            self._sumas[clave] -= valor
            self._sumas_sq[clave] -= valor * valor
        return cola

    def stats(self, clave: str | None, fecha: datetime) -> tuple[int, float | None, float | None]:
        """``(n, media, desviación típica)`` de la ventana. std None si n < 2."""
        if clave is None:
            return 0, None, None
        cola = self._recortar(clave, fecha)
        n = len(cola)
        if n == 0:
            return 0, None, None
        media = self._sumas[clave] / n
        if n < 2:
            return n, media, None
        varianza = max(self._sumas_sq[clave] / n - media * media, 0.0)
        return n, media, math.sqrt(varianza)

    def media(self, clave: str | None, fecha: datetime) -> float | None:
        return self.stats(clave, fecha)[1]

    def agregar(self, clave: str | None, fecha: datetime, valor: float) -> None:
        if clave is None:
            return
        self._colas[clave].append((fecha, valor))
        self._sumas[clave] += valor
        self._sumas_sq[clave] += valor * valor


class _HhiExpansivo:
    """HHI por segmento sobre todo el histórico estricto anterior."""

    def __init__(self) -> None:
        self._importes: dict[str, dict[Any, float]] = defaultdict(lambda: defaultdict(float))
        self._totales: dict[str, float] = defaultdict(float)

    def hhi(self, segmento: str | None) -> float | None:
        if segmento is None:
            return None
        total = self._totales.get(segmento) or 0.0
        if total <= 0:
            return None
        return sum((importe * 100.0 / total) ** 2 for importe in self._importes[segmento].values())

    def agregar(self, segmento: str | None, empresa: Any, importe: float | None) -> None:
        if segmento is None or not importe or importe <= 0:
            return
        self._importes[segmento][empresa] += importe
        self._totales[segmento] += importe


class _EdicionAnterior:
    """La baja del contrato anterior con el título más parecido, por órgano y división CPV.

    Otro lote del mismo expediente no es una edición anterior. Un contrato gemelo
    adjudicado semanas antes sí cuenta: con título idéntico y menos de 90 días son el
    0,3 % de las filas (2027-01-02), y los hay también entre los que se puntúan.

    El peso de cada palabra sale de todos los títulos, también los posteriores. No
    filtra ninguna baja, pero el parecido de una fila vieja puede moverse al reentrenar.
    """

    def __init__(self, titulos: Titulos) -> None:
        self._titulos = titulos
        self._previos: dict[tuple[str, str], list[_Evento]] = defaultdict(list)

    def baja(
        self, licitacion_id: str, organo: str | None, cpv4: str | None, titulo: str | None
    ) -> float | None:
        if not organo or not cpv4:
            return None
        mejor, baja = _UMBRAL_EDICION, None
        # Los eventos llegan por fecha: con ``>=``, a igual parecido gana el más reciente.
        for previo in self._previos.get((organo, cpv4[:2]), ()):
            if previo.licitacion_id == licitacion_id:
                continue
            parecido = self._titulos.parecido(titulo, previo.titulo)
            if parecido >= mejor:
                mejor, baja = parecido, previo.baja
        return baja

    def agregar(self, evento: _Evento) -> None:
        if evento.organo and evento.cpv4:
            self._previos[evento.organo, evento.cpv4[:2]].append(evento)


@dataclass
class _Acumuladores:
    """Estado histórico compartido entre dataset de entrenamiento y scoring."""

    edicion_anterior: _EdicionAnterior
    por_organo: _MediaMovil = field(default_factory=_MediaMovil)
    por_cpv4: _MediaMovil = field(default_factory=_MediaMovil)
    por_organo_cpv4: _MediaMovil = field(default_factory=_MediaMovil)
    por_cpv4_corta: _MediaMovil = field(default_factory=lambda: _MediaMovil(_VENTANA_CORTA_MESES))
    por_organo_cpv4_corta: _MediaMovil = field(
        default_factory=lambda: _MediaMovil(_VENTANA_CORTA_MESES)
    )
    ofertas_cpv4: _MediaMovil = field(default_factory=_MediaMovil)
    ofertas_organo_cpv4: _MediaMovil = field(default_factory=_MediaMovil)
    hhi: _HhiExpansivo = field(default_factory=_HhiExpansivo)
    # Prior global del suavizado. Comparte ventana con las medias por segmento a
    # propósito: con un prior expansivo, una baja de hace tres años seguiría
    # tirando de la media reciente de un CPV que solo tiene una observación.
    global_: _MediaMovil = field(default_factory=_MediaMovil)

    def features_historicas(
        self,
        *,
        licitacion_id: str,
        organo: str | None,
        cpv4: str | None,
        ccaa: str | None,
        titulo: str | None,
        fecha: datetime,
    ) -> dict[str, float | None]:
        """Agregados del segmento vistos desde ``fecha``, suavizados.

        Cada media se encoge hacia su prior padre (órgano-CPV → CPV-4 → global)
        y se publica junto a su ``n_obs``, para que el modelo pueda aprender
        cuánta confianza darle en vez de tratar una observación como cien.
        """
        clave_oc = f"{organo}|{cpv4}" if organo and cpv4 else None
        segmento = f"{cpv4}|{ccaa}" if cpv4 and ccaa else None
        global_ = self.global_.media(_CLAVE_GLOBAL, fecha)

        n_org, media_org, _ = self.por_organo.stats(organo, fecha)
        n_cpv, media_cpv, std_cpv = self.por_cpv4.stats(cpv4, fecha)
        n_oc, media_oc, _ = self.por_organo_cpv4.stats(clave_oc, fecha)

        prior_cpv = _shrink(n_cpv, media_cpv, global_)
        n_cpv_c, media_cpv_c, _ = self.por_cpv4_corta.stats(cpv4, fecha)
        n_oc_c, media_oc_c, _ = self.por_organo_cpv4_corta.stats(clave_oc, fecha)

        return {
            "baja_media_organo": _shrink(n_org, media_org, global_),
            "baja_media_cpv4": prior_cpv,
            "baja_media_organo_cpv4": _shrink(n_oc, media_oc, prior_cpv),
            "baja_media_cpv4_6m": _shrink(n_cpv_c, media_cpv_c, prior_cpv),
            "baja_media_organo_cpv4_6m": _shrink(n_oc_c, media_oc_c, prior_cpv),
            "baja_std_cpv4": std_cpv,
            "n_obs_organo": float(n_org),
            "n_obs_cpv4": float(n_cpv),
            "n_obs_organo_cpv4": float(n_oc),
            "n_ofertas_media_cpv4": self.ofertas_cpv4.media(cpv4, fecha),
            "n_ofertas_media_organo_cpv4": self.ofertas_organo_cpv4.media(clave_oc, fecha),
            "hhi_segmento": self.hhi.hhi(segmento),
            "baja_edicion_anterior": self.edicion_anterior.baja(
                licitacion_id, organo, cpv4, titulo
            ),
        }

    def incorporar(self, evento: _Evento) -> None:
        """Añade una adjudicación resuelta al histórico."""
        clave_oc = f"{evento.organo}|{evento.cpv4}" if evento.organo and evento.cpv4 else None
        self.por_organo.agregar(evento.organo, evento.fecha, evento.baja)
        self.por_cpv4.agregar(evento.cpv4, evento.fecha, evento.baja)
        self.por_cpv4_corta.agregar(evento.cpv4, evento.fecha, evento.baja)
        if clave_oc:
            self.por_organo_cpv4.agregar(clave_oc, evento.fecha, evento.baja)
            self.por_organo_cpv4_corta.agregar(clave_oc, evento.fecha, evento.baja)
        if evento.n_ofertas is not None:
            self.ofertas_cpv4.agregar(evento.cpv4, evento.fecha, evento.n_ofertas)
            if clave_oc:
                self.ofertas_organo_cpv4.agregar(clave_oc, evento.fecha, evento.n_ofertas)
        self.global_.agregar(_CLAVE_GLOBAL, evento.fecha, evento.baja)
        self.edicion_anterior.agregar(evento)

    def incorporar_cuota(self, cuota: _Cuota) -> None:
        """Añade la cuota de una empresa al HHI de su segmento."""
        if cuota.cpv4 and cuota.ccaa:
            self.hhi.agregar(f"{cuota.cpv4}|{cuota.ccaa}", cuota.empresa, cuota.importe)


def _features_estaticas(row: dict[str, Any], ancla: datetime) -> dict[str, Any]:
    """Features conocidas en el momento de publicar. Nada de ``adjudicaciones``.

    El tamaño se toma siempre de ``licitaciones.importe`` (el presupuesto del
    expediente) en ambos caminos, aunque el denominador del target sea el de
    los lotes efectivamente adjudicados: es la única lectura disponible cuando
    la licitación está abierta, así que usarla también al entrenar mantiene la
    feature idéntica en los dos lados.
    """
    importe = row.get("importe")
    cpv = row.get("cpv")
    duracion = _duracion_meses(row.get("duracion_valor"), row.get("duracion_unidad"))
    importe_f = float(importe) if importe and float(importe) > 0 else None
    n_lotes = row.get("n_lotes")
    return {
        "cpv2": (cpv or "")[:2] or "na",
        "cpv4": _cpv4(cpv) or "na",
        "tipo_contrato": row.get("tipo_contrato") or "na",
        "ccaa": row.get("ccaa") or "na",
        "provincia": row.get("provincia") or "na",
        "organo": row.get("organo") or "na",
        "fuente": row.get("fuente") or "placsp",
        "banda_importe": _banda_importe(importe_f),
        **features_procedimiento(row),
        "log_importe": math.log1p(importe_f) if importe_f else None,
        "plazo_dias": _plazo_dias(row.get("fecha_publicacion"), row.get("fecha_limite")),
        "duracion_meses": duracion,
        "log_importe_mensual": (
            math.log1p(importe_f / duracion) if importe_f and duracion else None
        ),
        "n_lotes": float(n_lotes) if n_lotes is not None else None,
        "mes": float(ancla.month),
        "trimestre": float((ancla.month - 1) // 3 + 1),
    }


def features_procedimiento(row: dict[str, Any]) -> dict[str, Any]:
    """Las tres columnas de v85 en forma de feature, cableadas en :func:`_features_estaticas`.

    Las dos categóricas usan ``"na"`` como resto, igual que el resto del bloque
    categórico, para no inventar una categoría por cada forma de ausencia.
    ``peso_precio_pct`` es numérica y deja pasar el ``None``: el
    HistGradientBoosting maneja NaN de forma nativa, y ese NULL es informativo
    (el expediente no publica pesos deducibles).
    """
    peso = row.get("peso_precio_pct")
    return {
        "procedimiento": row.get("procedimiento") or "na",
        "tramitacion": row.get("tramitacion") or "na",
        "peso_precio_pct": float(peso) if peso is not None else None,
    }


def _ancla(row: dict[str, Any], defecto: datetime) -> datetime:
    return (
        _fecha_opt(row.get("fecha_anchor")) or _fecha_opt(row.get("fecha_publicacion")) or defecto
    )


def _eventos_de_pares(pares: list[dict[str, Any]]) -> list[_Evento]:
    """Eventos de adjudicación ordenados por fecha de adjudicación.

    Las filas llegan ordenadas por fecha ancla (publicación); los acumuladores
    se alimentan por fecha de adjudicación, que es cuando el resultado pasa a
    ser conocido. Son dos ordenaciones distintas del mismo conjunto.
    """
    eventos: list[_Evento] = []
    for row in pares:
        fecha = _fecha_opt(row.get("fecha_adjudicacion"))
        if fecha is None:
            continue
        eventos.append(
            _Evento(
                fecha=fecha,
                organo=row.get("organo"),
                cpv4=_cpv4(row.get("cpv")),
                baja=_baja_agregada(row),
                n_ofertas=(
                    float(row["n_ofertas_media"])
                    if row.get("n_ofertas_media") is not None
                    else None
                ),
                licitacion_id=str(row["id_externo"]),
                titulo=row.get("titulo"),
            )
        )
    eventos.sort(key=lambda e: e.fecha)
    return eventos


def _cuotas_de_rows(rows: list[dict[str, Any]]) -> list[_Cuota]:
    """Cuotas por (expediente, empresa) ordenadas por fecha de adjudicación."""
    cuotas: list[_Cuota] = []
    for row in rows:
        fecha = _fecha_opt(row.get("fecha"))
        importe = row.get("importe")
        if fecha is None or importe is None:
            continue
        cuotas.append(
            _Cuota(
                fecha=fecha,
                cpv4=_cpv4(row.get("cpv")),
                ccaa=row.get("ccaa"),
                empresa=row.get("empresa"),
                importe=float(importe),
            )
        )
    cuotas.sort(key=lambda c: c.fecha)
    return cuotas


def _baja_agregada(row: dict[str, Any]) -> float:
    """Target: baja del expediente contra el presupuesto de lo adjudicado.

    ``presupuesto_efectivo`` lo resuelve ``db.repositories.ml_dataset`` (suma
    de los lotes adjudicados cuando todos están resueltos, ``l.importe`` si
    no). Es la misma magnitud que mide ``calibration.py`` y que sirve
    ``predicciones_baja``, una fila por licitación.
    """
    presupuesto = float(row["presupuesto_efectivo"])
    return (presupuesto - float(row["total_adjudicado"])) / presupuesto


def _procesar(
    *,
    # Sequence y no list: las dos llamadas construyen listas de target float y
    # de target None respectivamente, y list es invariante.
    filas: Sequence[tuple[dict[str, Any], datetime, float | None]],
    eventos: list[_Evento],
    cuotas: list[_Cuota],
) -> list[FilaDataset]:
    """Merge de filas (por ancla) y eventos (por adjudicación), anti-fuga.

    ``filas`` llega ordenada por ancla ascendente. Para cada una se incorporan
    primero todos los eventos **estrictamente anteriores** a su ancla y solo
    después se leen las features: ninguna fila ve su propio resultado ni
    ninguno posterior a su publicación. Los tres punteros solo avanzan, así que
    el coste es lineal, salvo la edición anterior: compara cada título con los
    ya vistos de su órgano y división (unos 5 s con 33.855 filas).
    """
    titulos = Titulos([*(row.get("titulo") for row, *_ in filas), *(e.titulo for e in eventos)])
    acum = _Acumuladores(_EdicionAnterior(titulos))
    i_ev = 0
    i_cu = 0
    out: list[FilaDataset] = []
    for row, ancla, target in filas:
        while i_ev < len(eventos) and eventos[i_ev].fecha < ancla:
            acum.incorporar(eventos[i_ev])
            i_ev += 1
        while i_cu < len(cuotas) and cuotas[i_cu].fecha < ancla:
            acum.incorporar_cuota(cuotas[i_cu])
            i_cu += 1

        features = _features_estaticas(row, ancla)
        features.update(
            acum.features_historicas(
                licitacion_id=str(row["id_externo"]),
                organo=row.get("organo"),
                cpv4=_cpv4(row.get("cpv")),
                ccaa=row.get("ccaa"),
                titulo=row.get("titulo"),
                fecha=ancla,
            )
        )
        numero = row.get("lote_numero")
        out.append(
            FilaDataset(
                licitacion_id=str(row["id_externo"]),
                lote_numero=None if numero is None else str(numero),
                # ``isoformat`` y no ``strftime('%Y-%m-%d')``: el segundo no
                # rellena el año a cuatro cifras en glibc, y esta cadena se
                # relee después con ``_fecha_dt``, que exige cuatro. Hoy
                # ``_fecha_opt`` ya filtra esos años, pero ``_ancla`` también
                # puede devolver el ``defecto``: el inverso exacto de
                # ``_fecha_dt`` cierra la puerta por las dos vías.
                fecha=ancla.date().isoformat(),
                features=features,
                baja=target,
            )
        )
    return out


def _como_lote(row: dict[str, Any]) -> dict[str, Any]:
    """La fila vista como unidad de puja: el tamaño es el del lote.

    ``importe`` alimenta ``log_importe``, ``banda_importe`` y
    ``log_importe_mensual``. En el dataset por lote el tamaño que importa es el
    de la unidad que se puja, y ``lotes.importe`` se conoce al publicar, así
    que entra igual en entrenamiento y en scoring (garantía 3 de la cabecera).
    Sin lote propio (expediente de lote único) se queda el del expediente, que
    es el mismo número.
    """
    importe_lote = row.get("importe_lote")
    if importe_lote is None or float(importe_lote) <= 0:
        return row
    return {**row, "importe": importe_lote}


def _orden(t: tuple[dict[str, Any], datetime, float | None]) -> tuple[datetime, str, str]:
    """Ancla, expediente y lote: el lote desempata para que el orden sea reproducible."""
    return (t[1], str(t[0]["id_externo"]), str(t[0].get("lote_numero") or ""))


def construir_dataset_baja(
    hasta: str | None = None, *, por_lote: bool = False
) -> list[FilaDataset]:
    """Dataset de entrenamiento del modelo de baja, en orden de fecha ancla.

    Por defecto una fila por expediente adjudicado: es la granularidad que se
    sirve y la que alerta en ``calibration.py``.

    ``por_lote=True`` construye el dataset del modelo por lote (backlog P2):
    una fila por lote adjudicado con el denominador de ese lote
    (``MlDatasetRepository.pares_baja_por_lote``). Los acumuladores históricos
    se alimentan entonces de bajas **por lote**, porque las medias por
    segmento tienen que describir la misma magnitud que el target.
    """
    repo = MlDatasetRepository()
    pares = (
        [_como_lote(r) for r in repo.pares_baja_por_lote(hasta)]
        if por_lote
        else repo.pares_baja_agregada(hasta)
    )
    if not pares:
        return []
    cuotas = _cuotas_de_rows(repo.adjudicaciones_por_empresa(hasta))
    eventos = _eventos_de_pares(pares)
    defecto = _fecha_opt(hasta) or datetime.now()
    filas = [(row, _ancla(row, defecto), _baja_agregada(row)) for row in pares]
    filas.sort(key=_orden)
    return _procesar(filas=filas, eventos=eventos, cuotas=cuotas)


def features_licitaciones_abiertas(
    *, ahora: str | None = None, limit: int = 5000, por_lote: bool = False
) -> list[FilaDataset]:
    """Features de scoring para licitaciones sin adjudicación (batch nocturno).

    Construcción idéntica a la de entrenamiento, incluida el ancla: cada
    licitación abierta se mira desde su propia fecha de publicación, no desde
    hoy. Anclar en hoy daría a las filas de scoring una ventana histórica más
    larga que la que vio cualquier fila de entrenamiento, que es exactamente el
    tipo de asimetría que este módulo existe para evitar.

    ``por_lote=True`` devuelve una fila por lote publicado (con presupuesto)
    de cada licitación abierta, con los acumuladores alimentados por el
    histórico **por lote**: la misma construcción que
    ``construir_dataset_baja(por_lote=True)``.

    **Solo las abiertas vivas.** Sin adjudicación y sin estado terminal no
    significa abierta: el 2026-09-24 al menos el 5% de las 4.414 «abiertas»
    era de 2019 o antes, expedientes zombi que nadie cierra y que ninguna
    fuente va a adjudicar ya. Se puntuaban cada noche y anclaban en 2019-11-15
    la ventana de referencia del monitor de drift. Quedan fuera las que tienen
    la fecha de referencia (fin del plazo de ofertas o, si falta, publicación)
    anterior a :func:`corte_abiertas_vivas` de ``ahora``, el mismo corte con
    el que el job purga sus predicciones; las que no traen ninguna de las dos
    fechas se quedan, porque sin fecha no se puede afirmar que estén muertas.
    """
    repo = MlDatasetRepository()
    desde = corte_abiertas_vivas(ahora)
    if por_lote:
        pares = [_como_lote(r) for r in repo.pares_baja_por_lote(ahora)]
        abiertas = [
            _como_lote(r)
            for r in repo.licitaciones_abiertas_por_lote(
                estados_cerrados=ESTADOS_CERRADOS, limit=limit, desde=desde
            )
        ]
    else:
        pares = repo.pares_baja_agregada(ahora)
        abiertas = repo.licitaciones_abiertas(
            estados_cerrados=ESTADOS_CERRADOS, limit=limit, desde=desde
        )
    cuotas = _cuotas_de_rows(repo.adjudicaciones_por_empresa(ahora))
    eventos = _eventos_de_pares(pares)
    defecto = _fecha_opt(ahora) or datetime.now()
    filas = [(row, _ancla(row, defecto), None) for row in abiertas]
    filas.sort(key=_orden)
    return _procesar(filas=filas, eventos=eventos, cuotas=cuotas)
