"""Núcleo vectorizado del opportunity scoring: primitivas numéricas y cálculo por dimensiones."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, NamedTuple

import numpy as np
import numpy.typing as npt
import pandas as pd

from config.scoring_weights import dimension_weights
from services.analytics.affinity import PortfolioOrigen
from services.analytics.scoring_explicacion import HechosDeFila, explicar
from services.analytics.scoring_signals import (
    ORIGEN_BASELINE,
    ORIGEN_SIN_PREDICCIONES,
    CompetenciaStats,
    MargenStats,
)
from shared.cpv import cpv4 as _cpv4
from shared.procedimientos import NEGOCIADO_SIN_PUBLICIDAD

# ── F1.4: riesgo de anulación o desierto ────────────────────────────────────
#: Clave del peso de la penalización en `SCORING_WEIGHTS` / perfil, y nombre
#: del flag que emite. Son la misma cadena a propósito: el perfil la pone a
#: cero con el mismo nombre que el usuario ve en la tarjeta.
FLAG_ANULACION = "organo_anula_frecuente"

#: Expedientes resueltos mínimos para publicar una tasa. Por debajo no hay
#: señal (y la fila no lleva el flag): con cinco expedientes, uno anulado es
#: un 20 % que no dice nada del órgano.
ANULACION_MINIMO_EXPEDIENTES = 10

#: Tasa a partir de la cual el órgano «anula a menudo». La media del corpus
#: ronda el 5-10 %; un 25 % es uno de cada cuatro expedientes que no llega a
#: contrato, y ahí preparar la oferta es una apuesta distinta.
ANULACION_UMBRAL = 0.25

_Floats = npt.NDArray[np.float64]
_Bools = npt.NDArray[np.bool_]


def tasa_anulacion(
    organo: Any,
    cpv: Any,
    tasas: dict[tuple[str, str], tuple[int, int]],
) -> tuple[float, int] | None:
    """``(tasa, n)`` que aplica a una fila, o ``None`` si no hay muestra.

    Primero el órgano en ese CPV-4 —anular obras no dice lo mismo que anular
    servicios de TI—, y si ese cruce no llega al mínimo, el órgano entero. Por
    debajo del mínimo en los dos, ``None``: sin señal, nunca una tasa de tres
    expedientes presentada como si fuera un hábito del órgano.
    """
    from db.repositories.tasas_anulacion import TODAS, clave_organo

    clave = clave_organo(organo if pd.notna(organo) else None)
    if clave is None:
        return None
    candidatos = []
    cpv4 = _cpv4(cpv)
    if cpv4 is not None:
        candidatos.append((clave, cpv4))
    candidatos.append((clave, TODAS))
    for par in candidatos:
        conteo = tasas.get(par)
        if conteo is None:
            continue
        n, fallidos = conteo
        if n >= ANULACION_MINIMO_EXPEDIENTES:
            return fallidos / n, n
    return None


@dataclass(frozen=True)
class ScoringProfile:
    """Perfil de usuario para scoring personalizado (Feature B).

    Cuando es None, se usan los settings globales.
    """

    weights: dict[str, int] | None = None
    afinidad_keywords: list[str] | None = None
    cpvs: list[str] | None = None
    importe_min: float | None = None
    importe_max: float | None = None
    # Los dos siguientes no puntúan: deciden si una licitación es para ti
    # (``services.analytics.para_ti``).
    ccaa: list[str] | None = None
    excluidas: list[str] | None = None


@dataclass(frozen=True)
class _ScoringContext:
    """Parámetros globales del request de scoring."""

    imp_p10: float
    imp_p90: float
    # Pesos efectivos (ya redistribuidos si afinidad está vacía)
    weights: dict[str, int]
    keywords: list[str]
    affinity_scores: dict[str, float]
    affinity_method: str
    competencia_stats: CompetenciaStats
    margen_stats: MargenStats
    # De dónde salió el portfolio de este request (S2.4). Se resuelve **una
    # vez** al construir el contexto, no por fila: leer la capacidad de la
    # organización son cinco SELECT y hay hasta 500 filas por request.
    affinity_origen: PortfolioOrigen = "ninguno"
    percentiles_fuente: str = "sin_datos"
    # Fuerza de la señal técnica por id. None = la consulta falló (todas las
    # filas quedan neutras y la salud lo reporta); {} = consultada y sin datos
    # (cada fila sin entrada lleva su propio flag).
    tech_signal: dict[str, float] | None = None
    # Rango de importe del perfil de usuario (None = sin restricción)
    importe_min: float | None = None
    importe_max: float | None = None
    now: pd.Timestamp = field(default_factory=lambda: pd.Timestamp.now("UTC"))
    # F1.4 — puntos que resta `organo_anula_frecuente` (0 = apagada) y las
    # tasas de los órganos del lote, ``{(organo_key, cpv4): (n, fallidos)}``.
    # None = la consulta falló: ninguna fila lleva el flag y la salud lo dice.
    penalizacion_anulacion: int = 0
    tasas_anulacion: dict[tuple[str, str], tuple[int, int]] | None = field(default_factory=dict)


class FilaPuntuada(NamedTuple):
    """Lo que el scoring sabe de una fila.

    Era una tupla anónima de cuatro y F1.3 la dejó en cinco, que es donde una
    tupla posicional deja de leerse: ``_, _, flags, desglose, _`` no dice nada
    en el sitio donde se usa. Sigue siendo desempaquetable, así que los
    llamantes que sólo quieren el score no cambian.
    """

    score: int
    band: str
    flags: list[str]
    desglose: dict[str, float]
    explicacion: list[str]


def _effective_weights(
    weights: dict[str, int],
    keywords: list[str],
) -> dict[str, int]:
    """Pesos efectivos: si no hay keywords, redistribuye el peso de afinidad.

    Función pura (sin efectos secundarios). Conserva la suma original de
    ``weights`` — no un 100 literal: no puede asumir que le llegan validados,
    y un perfil con otra suma debe salir con esa misma suma en vez de con una
    escala inventada.

    El residuo del redondeo cae en la dimensión **mayor**, donde pesa menos en
    términos relativos. El orden de reparto es determinista incluso con empates
    (por peso descendente y, a igualdad, por nombre), para que dos requests con
    el mismo perfil no puedan devolver scores distintos.
    """
    # Las penalizaciones (F1.4) comparten mapa con los pesos pero no son
    # dimensiones: ni suman ni reciben reparto.
    weights = dimension_weights(weights)
    if keywords or "afinidad" not in weights:
        return dict(weights)
    afinidad_peso = weights["afinidad"]
    resto = {k: v for k, v in weights.items() if k != "afinidad"}
    total_resto = sum(resto.values())
    if total_resto == 0:
        return dict(resto)

    objetivo = sum(weights.values())
    # De menor a mayor: el último en repartirse —y por tanto quien absorbe el
    # residuo— es el de más peso.
    items = sorted(resto.items(), key=lambda kv: (kv[1], kv[0]))
    result: dict[str, int] = {}
    acumulado = 0
    for i, (k, v) in enumerate(items):
        if i == len(items) - 1:
            result[k] = objetivo - acumulado
        else:
            extra = round(afinidad_peso * v / total_resto)
            result[k] = v + extra
            acumulado += v + extra
    return result


def _band(score: int) -> str:
    """Banda comercial de un score 0-100."""
    if score >= 75:
        return "Caliente"
    if score >= 50:
        return "Atractiva"
    if score >= 25:
        return "Tibia"
    return "Descarte"


# ---------------------------------------------------------------------------
# Primitivas numéricas (compatibilidad bit a bit con Python)
# ---------------------------------------------------------------------------


def _acotar_01(x: _Floats) -> _Floats:
    """``max(0.0, min(1.0, x))`` elemento a elemento, con la semántica de Python.

    No es ``np.clip``: ``min`` y ``max`` de Python se quedan con el primer
    argumento cuando la comparación es falsa, así que un NaN sale como 1.0 y
    un -0.0 como 0.0, mientras que ``np.clip`` devuelve NaN y -0.0.
    """
    tope = np.where(x < 1.0, x, 1.0)
    return np.where(tope > 0.0, tope, 0.0)


def _redondear_2(x: _Floats) -> _Floats:
    """``round(v, 2)`` de Python sobre una columna, bit a bit.

    ``np.round`` redondea ``x * 100``, que ya lleva el error de la
    multiplicación: a medio céntimo de un empate (``x,xx5``) puede ir hacia el
    otro lado, porque Python redondea el valor exacto del ``float``. Lejos de
    esa frontera los dos dan el mismo double (``rint`` redondea al par y la
    división por 100 es exacta al double más cercano, igual que la cadena
    decimal que reconstruye Python). En la frontera —y con valores no finitos o
    enormes— se recalcula con ``round``.
    """
    with np.errstate(invalid="ignore", over="ignore"):
        escalado = x * 100.0
        redondeado: _Floats = np.rint(escalado) / 100.0
        magnitud = np.abs(escalado)
        frontera = (
            ~np.isfinite(escalado)
            | (magnitud >= 2.0**52)
            | (np.abs(escalado - (np.floor(escalado) + 0.5)) <= 4 * np.spacing(magnitud))
        )
    if frontera.any():
        indices = np.flatnonzero(frontera)
        redondeado[indices] = [round(v, 2) for v in x[indices].tolist()]
    return redondeado


def _sumar_como_python(sumandos: list[_Floats]) -> _Floats:
    """``sum(...)`` de Python fila a fila, con el mismo algoritmo que CPython.

    El score es ``round(suma + riesgo)`` y, en una suma que cae en ``x,5``, un
    ulp decide el entero. ``sum`` de floats es compensada desde 3.12
    (``sum([0.1, 0.2, 0.3])`` da ``0.6``, no ``0.6000000000000001``) y sumar
    las columnas en orden, como haría numpy, no compensa. No es teórico: en
    60 000 filas aleatorias la suma en orden cambiaba el score de 78 (un
    0,13 %), un par por petición en un Radar de 1,6 k candidatas. Se reproduce
    ``builtin_sum_impl``: el arranque en el ``0`` entero, el término de
    compensación de Neumaier y el ajuste final solo si es finito.
    """
    suma = 0.0 + sumandos[0]
    compensacion = np.zeros_like(suma)
    with np.errstate(invalid="ignore", over="ignore"):
        for sumando in sumandos[1:]:
            parcial = suma + sumando
            compensacion = compensacion + np.where(
                np.abs(suma) >= np.abs(sumando),
                (suma - parcial) + sumando,
                (sumando - parcial) + suma,
            )
            suma = parcial
        ajustar = (compensacion != 0.0) & np.isfinite(compensacion)
        return np.where(ajustar, suma + compensacion, suma)


def _score_entero(total: _Floats) -> npt.NDArray[np.int64]:
    """``max(0, min(round(total), 100))`` fila a fila.

    ``np.rint`` redondea al par, igual que ``round`` de Python con un float. Un
    total NaN o infinito no tiene entero: el bucle por filas lanzaba ahí
    (``ValueError``/``OverflowError`` de ``round``) y se conserva ese error en
    vez de devolver un entero basura. Pasa, por ejemplo, con un p50 de baja NaN
    en ``predicciones_baja``.
    """
    if not np.isfinite(total).all():
        return np.array([max(0, min(round(v), 100)) for v in total.tolist()], dtype=np.int64)
    return np.clip(np.rint(total), 0, 100).astype(np.int64)


def _valores(df: pd.DataFrame, columna: str, defecto: object = None) -> list[object]:
    """Los valores crudos de una columna, como los daba ``row.get(columna, defecto)``."""
    if columna in df.columns:
        return df[columna].tolist()
    return [defecto] * len(df)


def _columna_float(df: pd.DataFrame, columna: str) -> tuple[_Floats, _Bools]:
    """``(valores, presentes)`` con la semántica de ``pd.notna(v)`` y ``float(v)``.

    Una columna numérica sale directa. Cualquier otra (objetos, extensiones) se
    convierte valor a valor con ``float``, como hacía el bucle por filas: un
    valor que no es un número lanza igual que antes, en vez de convertirse en
    un NaN que puntuaría como «sin importe».
    """
    n = len(df)
    if columna not in df.columns:
        return np.full(n, np.nan), np.zeros(n, dtype=bool)
    serie = df[columna]
    presentes = serie.notna().to_numpy(dtype=bool)
    if isinstance(serie.dtype, np.dtype) and serie.dtype.kind in "fiub":
        return serie.to_numpy(dtype=np.float64), presentes
    valores = [
        float(valor) if presente else np.nan
        for valor, presente in zip(serie.tolist(), presentes.tolist(), strict=True)
    ]
    return np.array(valores, dtype=np.float64), presentes


def _dias_hasta_limite(df: pd.DataFrame, ahora: pd.Timestamp) -> tuple[_Floats, _Bools]:
    """``((fecha_limite_dt - ahora).days, presentes)`` por fila.

    ``Series.dt.days`` y ``Timedelta.days`` salen de la misma rutina de pandas
    (redondeo hacia abajo: a -1 h quedan -1 días), así que la columna ya
    convertida se resta de una vez. Una columna de objetos —un llamante que no
    la convirtió— se resta valor a valor, con la misma expresión y los mismos
    errores que el bucle por filas.
    """
    n = len(df)
    if "fecha_limite_dt" not in df.columns:
        return np.zeros(n), np.zeros(n, dtype=bool)
    serie = df["fecha_limite_dt"]
    if pd.api.types.is_datetime64_any_dtype(serie.dtype):
        # `.dt.days` es entero sin NaT y float con NaT; se fija float64 (las
        # filas sin fecha quedan NaN y las descarta la máscara).
        dias = np.asarray(
            (serie - ahora).dt.days.to_numpy(dtype=np.float64, na_value=np.nan), dtype=np.float64
        )
        return dias, serie.notna().to_numpy(dtype=bool)
    valores = serie.tolist()
    presentes = [bool(pd.notna(valor)) and valor is not None for valor in valores]
    dias_lista = [
        float((valor - ahora).days) if presente else np.nan
        for valor, presente in zip(valores, presentes, strict=True)
    ]
    return np.array(dias_lista, dtype=np.float64), np.array(presentes, dtype=bool)


def _opcionales(valores: Sequence[float | None]) -> tuple[_Floats, _Bools]:
    """``(valores, presentes)`` de una lista con ``None`` donde no hay dato.

    La máscara sale de ``is None`` y no de ``isnan``: una señal que existe y
    vale NaN no es «sin dato», y el bucle por filas no la trataba como tal.
    """
    presentes = np.array([valor is not None for valor in valores], dtype=bool)
    numeros = np.array([np.nan if valor is None else valor for valor in valores], dtype=np.float64)
    return numeros, presentes


def _media_ofertas(
    cpv4s: list[str | None], procedimientos: list[object], stats: CompetenciaStats
) -> list[float | None]:
    """Media de ofertas del CPV-4 de cada fila, o la global si el CPV no tiene.

    De un negociado sin publicidad, ninguna: el órgano decide a cuántos invita.
    """
    medias: list[float | None] = []
    for cpv4, procedimiento in zip(cpv4s, procedimientos, strict=True):
        if procedimiento == NEGOCIADO_SIN_PUBLICIDAD:
            medias.append(None)
            continue
        media = stats.media_por_cpv4.get(cpv4) if cpv4 is not None else None
        medias.append(stats.media_global if media is None else media)
    return medias


def _baja_esperada(
    ids: list[str], cpv4s: list[str | None], stats: MargenStats
) -> tuple[list[float | None], list[str]]:
    """p50 de la licitación → baja media del CPV-4 → baja media global, y el origen de cada una.

    El origen es el que cita la frase de la fila: ``baseline`` («histórico del
    CPV») solo si la cifra es la media de su CPV-4.
    """
    # Un p50 del baseline es la media suavizada de un segmento, no la del CPV-4.
    origen_p50 = ORIGEN_SIN_PREDICCIONES if stats.origen == ORIGEN_BASELINE else stats.origen
    bajas: list[float | None] = []
    origenes: list[str] = []
    for id_externo, cpv4 in zip(ids, cpv4s, strict=True):
        baja = stats.p50_por_licitacion.get(id_externo)
        origen = origen_p50
        if baja is None and cpv4 is not None:
            baja = stats.baja_media_por_cpv4.get(cpv4)
            origen = ORIGEN_BASELINE
        if baja is None:
            baja = stats.baja_media_global
            origen = ORIGEN_SIN_PREDICCIONES
        bajas.append(baja)
        origenes.append(origen)
    return bajas, origenes


def _organo_anula(
    organos: list[object], cpvs: list[object], tasas: dict[tuple[str, str], tuple[int, int]]
) -> _Bools:
    """Filas cuyo órgano anula por encima del umbral (F1.4).

    Memoizado por ``(órgano, cpv)``: el lote repite mucho órgano y cada consulta
    son varias búsquedas y un ``pd.notna``. El tipo entra en la clave para que
    ``1`` y ``1.0`` —iguales para un dict— no compartan resultado, porque
    ``str`` los distingue.
    """
    memo: dict[tuple[type[object], object, type[object], object], bool] = {}
    marcas: list[bool] = []
    for organo, cpv in zip(organos, cpvs, strict=True):
        clave = (type(organo), organo, type(cpv), cpv)
        marca = memo.get(clave)
        if marca is None:
            medida = tasa_anulacion(organo, cpv, tasas)
            marca = medida is not None and medida[0] >= ANULACION_UMBRAL
            memo[clave] = marca
        marcas.append(marca)
    return np.array(marcas, dtype=bool)


@dataclass(frozen=True)
class _Puntuaciones:
    """El score de un lote, dimensión a dimensión, en columnas.

    Se calcula para todas las filas —ordenar y filtrar necesitan el score de
    todas—, pero lo que solo sirve para presentar una fila (banderas en lista,
    desglose en dict, explicación en frases) se materializa con :meth:`fila`
    únicamente para las que se devuelven.
    """

    ids: list[str]
    score: npt.NDArray[np.int64]
    bandas: list[str]
    #: Puntos por dimensión ya redondeados, en el orden del desglose y con
    #: ``riesgo`` al final.
    desglose: dict[str, _Floats]
    #: Fracción del peso por dimensión y máscara de «hay fracción» (``None``
    #: en ``HechosDeFila`` donde es falsa).
    fraccion: dict[str, tuple[_Floats, _Bools]]
    #: Una máscara por bandera, en el orden en que el scoring las emite.
    flags: dict[str, _Bools]
    media_ofertas: list[float | None]
    baja_esperada: list[float | None]
    #: De dónde salió cada ``baja_esperada``; el del lote entero va en la salud.
    margen_origen: list[str]
    afinidad_metodo: str
    #: Puntos máximos de cada dimensión del desglose (el riesgo no tiene: resta).
    pesos: dict[str, int]

    def fila(self, i: int) -> FilaPuntuada:
        """La fila ``i`` (posición en el lote) como la devolvía el bucle por filas."""
        score = int(self.score[i])
        flags = [nombre for nombre, marca in self.flags.items() if marca[i]]
        desglose = {dimension: float(puntos[i]) for dimension, puntos in self.desglose.items()}
        explicacion = explicar(
            HechosDeFila(
                score=score,
                fraccion={
                    dimension: float(valores[i]) if hay[i] else None
                    for dimension, (valores, hay) in self.fraccion.items()
                },
                media_ofertas=self.media_ofertas[i],
                baja_esperada=self.baja_esperada[i],
                margen_origen=self.margen_origen[i],
                afinidad_metodo=self.afinidad_metodo,
                risk_flags=tuple(flags),
            )
        )
        return FilaPuntuada(score, self.bandas[i], flags, desglose, explicacion)


# ---------------------------------------------------------------------------
# Cálculo vectorizado por dimensión
# ---------------------------------------------------------------------------


def _dim_importe(
    importe: _Floats,
    hay_importe: _Bools,
    ctx: _ScoringContext,
    ninguna: _Bools,
) -> tuple[_Floats, tuple[_Floats, _Bools]]:
    """Dimensión 1: ratio P10-P90 del importe. Sin importe → 50% neutral."""
    n = len(importe)
    peso = ctx.weights.get("importe", 0)
    if ctx.imp_p90 > ctx.imp_p10:
        con_rango = hay_importe
        with np.errstate(invalid="ignore"):
            ratio = _acotar_01((importe - ctx.imp_p10) / (ctx.imp_p90 - ctx.imp_p10))
    else:
        # Hay importe pero no percentiles con los que situarlo: neutral medido,
        # y sin frase porque no se puede decir si es alto.
        con_rango = ninguna
        ratio = np.zeros(n)
    puntos = _redondear_2(np.where(con_rango, ratio * peso, peso * 0.5))
    return puntos, (ratio, con_rango)


def _dim_plazo(
    dias: _Floats,
    hay_fecha: _Bools,
    peso: int,
) -> tuple[_Floats, tuple[_Floats, _Bools]]:
    """Dimensión 2: escalones por días hasta vencimiento. Sin fecha → 50% neutral."""
    escalon = np.select(
        [
            (dias >= 7) & (dias <= 90),
            (dias >= 0) & (dias < 7),
            (dias > 90) & (dias <= 180),
            dias > 180,
        ],
        [1.0, 0.5, 0.7, 0.3],
        default=0.0,  # vencido
    )
    puntos = _redondear_2(np.where(hay_fecha, float(peso) * escalon, peso * 0.5))
    return puntos, (escalon, hay_fecha)


def _dim_competencia(
    medias: list[float | None],
    peso: int,
) -> tuple[_Floats, tuple[_Floats, _Bools], _Bools]:
    """Dimensión 3: media de ofertas por CPV-4 (1 oferta = 100%, ≥10 = 0%)."""
    media, hay_media = _opcionales(medias)
    f_competencia = 1.0 - _acotar_01((media - 1.0) / 9.0)
    puntos = _redondear_2(np.where(hay_media, f_competencia * peso, peso * 0.5))
    return puntos, (f_competencia, hay_media), ~hay_media


def _dim_margen(
    bajas: list[float | None],
    peso: int,
) -> tuple[_Floats, tuple[_Floats, _Bools], _Bools]:
    """Dimensión 4: baja esperada (≥40% = guerra de precios = 0)."""
    baja, hay_baja = _opcionales(bajas)
    cociente = baja / 0.40
    # `min(q, 1.0)` de Python: 1.0 solo si `q > 1.0`, así que un NaN se queda NaN.
    f_margen = 1.0 - np.where(cociente > 1.0, 1.0, cociente)
    puntos = _redondear_2(np.where(hay_baja, f_margen * peso, peso * 0.5))
    return puntos, (f_margen, hay_baja), ~hay_baja


def _dim_riesgo(
    df: pd.DataFrame,
    ctx: _ScoringContext,
    importe: _Floats,
    hay_importe: _Bools,
    hay_fecha: _Bools,
    cpvs: list[object],
    ninguna: _Bools,
    flags: dict[str, _Bools],
) -> _Floats:
    """Dimensión 7: penalizaciones puras fuera de la suma de pesos."""
    n = len(df)
    sin_titulo = np.array(
        [not str(titulo or "").casefold().strip() for titulo in _valores(df, "titulo", "")],
        dtype=bool,
    )
    flags["sin_titulo"] = sin_titulo
    d_riesgo = np.zeros(n)
    d_riesgo -= np.where(hay_importe, 0.0, 5.0)
    d_riesgo -= np.where(sin_titulo, 3.0, 0.0)
    d_riesgo -= np.where(hay_fecha, 0.0, 2.0)

    # Importe fuera del rango del perfil de usuario (Feature B).
    if ctx.importe_min is not None or ctx.importe_max is not None:
        fuera = ninguna
        if ctx.importe_min is not None:
            fuera = fuera | (importe < ctx.importe_min)
        if ctx.importe_max is not None:
            fuera = fuera | (importe > ctx.importe_max)
        fuera = fuera & hay_importe
        d_riesgo -= np.where(fuera, 15.0, 0.0)
        flags["fuera_de_rango"] = fuera

    # F1.4 — órgano que anula o deja desiertos muchos expedientes. Solo con
    # muestra suficiente y solo si la penalización pesa: con peso 0 el flag
    # diría «penaliza» sin penalizar.
    if ctx.penalizacion_anulacion > 0 and ctx.tasas_anulacion:
        anula = _organo_anula(_valores(df, "organo_contratacion"), cpvs, ctx.tasas_anulacion)
        d_riesgo -= np.where(anula, float(ctx.penalizacion_anulacion), 0.0)
        flags[FLAG_ANULACION] = anula

    return d_riesgo


def _puntuar(df: pd.DataFrame, ctx: _ScoringContext) -> _Puntuaciones:
    """Puntúa todas las filas de ``df`` a la vez.

    Lee las columnas ``id_externo``, ``importe``, ``titulo``, ``cpv``,
    ``fecha_limite_dt``, ``organo_contratacion`` y ``procedimiento``; la que
    falte cuenta como vacía en todas las filas, igual que ``row.get`` en el
    bucle por filas.
    """
    n = len(df)
    w = ctx.weights
    ids = [str(valor) for valor in _valores(df, "id_externo", "")]
    cpvs = _valores(df, "cpv")
    cpv4s = [_cpv4(valor) for valor in cpvs]
    ninguna = np.zeros(n, dtype=bool)
    desglose: dict[str, _Floats] = {}
    fraccion: dict[str, tuple[_Floats, _Bools]] = {}
    # Se rellenan en el orden en que el bucle por filas añadía cada bandera.
    flags: dict[str, _Bools] = {}

    # 1. Importe
    importe, hay_importe = _columna_float(df, "importe")
    # Un 0 es «no informado», no un contrato gratis.
    hay_importe = hay_importe & (importe > 0)
    desglose["importe"], fraccion["importe"] = _dim_importe(importe, hay_importe, ctx, ninguna)
    flags["sin_importe"] = ~hay_importe

    # 2. Plazo
    dias, hay_fecha = _dias_hasta_limite(df, ctx.now)
    desglose["plazo"], fraccion["plazo"] = _dim_plazo(dias, hay_fecha, w.get("plazo", 0))
    flags["sin_plazo"] = ~hay_fecha

    # 3. Competencia
    medias = _media_ofertas(cpv4s, _valores(df, "procedimiento"), ctx.competencia_stats)
    desglose["competencia"], fraccion["competencia"], flags["sin_historico_competencia"] = (
        _dim_competencia(medias, w.get("competencia", 0))
    )

    # 4. Margen
    bajas, origenes_margen = _baja_esperada(ids, cpv4s, ctx.margen_stats)
    desglose["margen"], fraccion["margen"], flags["sin_prediccion"] = _dim_margen(
        bajas, w.get("margen", 0)
    )

    # 5. Afinidad — similitud precalculada en lote. Sin portfolio, la key se
    # omite del desglose (peso ya redistribuido).
    if ctx.affinity_scores and "afinidad" in w:
        afinidad = np.array(
            [ctx.affinity_scores.get(id_externo, 0.0) for id_externo in ids], dtype=np.float64
        )
        desglose["afinidad"] = _redondear_2(afinidad * w["afinidad"])
        fraccion["afinidad"] = (afinidad, np.ones(n, dtype=bool))

    # 6. Señal técnica. Peso 0 o ausente (perfiles anteriores a la dimensión):
    # key omitida, igual que afinidad — una barra a cero se lee como "sin señal".
    if w.get("senal_tecnica", 0) > 0:
        peso = w["senal_tecnica"]
        if ctx.tech_signal is None:
            # La consulta falló: neutral y sin flag por fila. No es un hueco de
            # esta licitación, y la salud de la respuesta ya lo reporta.
            d_tecnica = np.full(n, peso * 0.5)
            fraccion["senal_tecnica"] = (np.zeros(n), ninguna)
        else:
            fuerza, hay_fuerza = _opcionales([ctx.tech_signal.get(i) for i in ids])
            f_tecnica = _acotar_01(fuerza)
            d_tecnica = np.where(hay_fuerza, f_tecnica * peso, peso * 0.5)
            fraccion["senal_tecnica"] = (f_tecnica, hay_fuerza)
            flags["sin_senal_tecnica"] = ~hay_fuerza
        desglose["senal_tecnica"] = _redondear_2(d_tecnica)

    # 7. Riesgo
    d_riesgo = _dim_riesgo(df, ctx, importe, hay_importe, hay_fecha, cpvs, ninguna, flags)

    # Total: suma de dimensiones (sin riesgo), ya redondeadas, más el riesgo.
    suma = _sumar_como_python(list(desglose.values()))
    desglose["riesgo"] = _redondear_2(d_riesgo)
    score = _score_entero(suma + d_riesgo)
    bandas_por_score = {valor: _band(valor) for valor in set(score.tolist())}
    return _Puntuaciones(
        ids=ids,
        score=score,
        bandas=[bandas_por_score[valor] for valor in score.tolist()],
        desglose=desglose,
        fraccion=fraccion,
        flags=flags,
        media_ofertas=medias,
        baja_esperada=bajas,
        margen_origen=origenes_margen,
        afinidad_metodo=ctx.affinity_method,
        pesos={dimension: w.get(dimension, 0) for dimension in fraccion},
    )
