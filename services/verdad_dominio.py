"""Verdad del dato: umbrales calibrados, medición sobre la BD y evaluación.

Es la parte de ``scripts/audit_domain_truth.py`` que no depende de ficheros en
disco, bajada a ``services/`` para que la consola la pueda servir
(``GET /admin/revision/verdad``) sin que ``api/`` importe un script ni
``scraper/`` (AGENTS.md §2: si dos capas necesitan la misma pieza, la pieza
baja). El script sigue siendo el que corre el cron y manda el correo; mide lo
mismo que aquí y añade la sección (b), multi-lote, que lee los ZIP cacheados
con el parser de ``scraper/`` y por eso no puede vivir en esta capa.

El SQL está en ``db/domain_truth_audit.py`` (ADR-022). Aquí queda lo que es
criterio: contra qué se compara cada número y cuándo es una regresión.

Los resultados de ``db/`` llegan como ``dict[str, Any]``: son filas agregadas
de forma distinta por sección, y tiparlas una a una duplicaría el contrato de
``db/domain_truth_audit.py`` sin añadir verificación. Lo que sale hacia la API
sí va tipado (:class:`SeccionVerdad`).

Qué pasa cuando uno se supera
-----------------------------
Cada umbral declara una :class:`Consecuencia` (ADR-049): lo **repara** un reproceso, las
filas se **excluyen** de la cifra que se enseña, o se **vigila**, con el motivo escrito.
Los que vigilan se recalibran solos cuando cambia el corpus, y cada cambio avisa una vez:
``services/recalibracion_verdad.py``. El valor vigente es el más reciente entre el escrito
aquí y el que guardó ese proceso.

Umbrales
--------
**Calibrados contra producción el 2026-09-06** (C4.5). Cada uno lleva su valor
medido, su fecha y su margen, y el límite se *deriva* de los tres: nadie escribe
un número a mano. ``scripts/audit_domain_truth.py --explain`` imprime la tabla.

Lo que la calibración encontró, y explica por qué el ítem existía: el umbral
anterior de ``fecha_limite`` era 60 % y **todas** las fuentes con volumen lo
superaban —PSCP 96,6 %, PLACSP 93,1 %, TED 65,6 %, los backfills mensuales
100 %—. Un gate que no puede estar verde no mide nada: o el cron llevaba meses
en rojo o no corría. Un umbral que la realidad nunca ha cumplido no es un
objetivo de calidad, es una alarma rota.

La calibración cambia lo que el control **afirma**: ya no dice "así de bueno
tiene que ser el dato" (una afirmación que nadie había validado), sino "así de
bueno es hoy, y no puede empeorar más de un 10 %". Subir la calidad es otro
trabajo, con su propio ítem; lo que este control protege es que no baje.

**Recalibración del 2026-09-18** sobre los ``domain-truth.json`` archivados de
siete ejecuciones programadas (12→18/09, artefacto
``domain-truth-measurements``). Histórico, por día:

=====  ======  =====  =====  =====  =====  ===========  ========
día    placsp  ted    pscp   UTE %  Δbaja  fechas<1990  sin_tipo
=====  ======  =====  =====  =====  =====  ===========  ========
09-12  89,8    65,4   96,6   0,02   1,10   50           131
09-13  89,8    65,4   96,6   0,02   1,10   50           131
09-14  89,8    65,2   96,6   0,02   1,10   50           152
09-15  85,0    65,5   96,6   0,02   1,11   50           190
09-16  84,0    65,5   96,6   0,02   1,11   50           238
09-17  82,9    65,3   96,6   0,02   1,12   50           279
09-18  81,9    65,9   96,6   0,02   1,12   50           316
=====  ======  =====  =====  =====  =====  ===========  ========

Cambian ``placsp`` (93,1 → 81,9: el límite estaba topado en 100 y no podía
saltar), ``ted`` (65,6 → 65,9, el máximo de la semana), la UTE (8 → 0,02) y
el delta de baja (5 → 1,12). Los dos últimos eran holgura de primer mes, no
calidad medida. ``pscp`` y las fechas imposibles no se mueven.

``sin_tipo`` es el umbral de ``importe_tipo`` (cero, sin margen). La serie crecía cada
día (131 → 316, y 701 el 2026-12-29) porque contaba los negativos sembrados para
entrenar, que no pasan por ningún parser: desde el 2026-12-30 no se cuentan.

**2026-12-30.** La serie de arriba se midió con el censo catalán dentro (~695.000
adjudicaciones; tras la purga, 132.495). La UTE deja de contar los acuerdos marco y se
calibra en lo que queda. El delta de la baja deja paso a la proporción de adjudicaciones
que la baja deja fuera, que es lo que puede empeorar.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from pydantic import TypeAdapter

from db import domain_truth_audit as auditoria
from db.domain_truth_audit import FollowsPorTipo
from db.repositories.ml_dataset import distribucion_ml_proba
from observability.logging import get_logger
from services.precalculo import Precalculo

log = get_logger(__name__)

# ── Umbrales calibrados (ver "Umbrales" en el docstring) ─────────────────────

#: Margen por defecto sobre el valor medido, en porcentaje relativo.
#:
#: Diez puntos porcentuales relativos: si hoy el 96,6 % de PSCP no tiene plazo,
#: salta a partir del 106,3 %... que es imposible, y por eso los porcentajes se
#: recortan a 100. Para una métrica ya cerca del techo el margen protege poco;
#: para las que están lejos, como la UTE, es donde el 10 % hace su trabajo.
MARGEN_RELATIVO_PCT = 10.0


@dataclass(frozen=True, slots=True)
class Consecuencia:
    """Qué hace el sistema con lo que un umbral encuentra."""

    tipo: Literal["reparar", "excluir", "vigilar"]
    #: El nombre en ``shared.reparaciones.REPARACIONES``, la regla de
    #: ``db.sql_fragments`` que deja fuera esas filas, o por qué solo se vigila.
    detalle: str

    @property
    def frase(self) -> str:
        if self.tipo == "reparar":
            return f"Lo repara solo «{self.detalle}»."
        if self.tipo == "excluir":
            return f"Esas filas las deja fuera de la cifra la regla {self.detalle}."
        return f"Se vigila: {self.detalle}"


@dataclass(frozen=True, slots=True)
class Umbral:
    """Un umbral con procedencia: qué se midió, cuándo, y cuánto se tolera.

    Un número suelto en una constante no dice si es un objetivo de calidad o una
    foto de la realidad, y esas dos cosas se rompen de forma distinta. Aquí el
    límite se deriva del valor medido, así que recalibrar es cambiar `medido` y
    `fecha` — no inventar otro número.

    Con ``margen_pct=0`` es un objetivo y no una foto: no se recalibra solo.
    """

    nombre: str
    #: Valor observado en producción el día de `fecha`.
    medido: float
    fecha: str
    unidad: str
    motivo: str
    consecuencia: Consecuencia
    margen_pct: float = MARGEN_RELATIVO_PCT
    #: Techo natural de la métrica. Un porcentaje no puede pasar de 100.
    tope: float | None = None

    @property
    def limite(self) -> float:
        """Valor a partir del cual se considera regresión."""
        bruto = self.medido * (1.0 + self.margen_pct / 100.0)
        if self.tope is not None:
            bruto = min(bruto, self.tope)
        return round(bruto, 2)

    def supera(self, valor: float) -> bool:
        return valor > self.limite


#: Porcentaje de licitaciones sin `fecha_limite`, calibrado **por fuente**.
#:
#: Por fuente y no global porque las fuentes no son comparables: los backfills
#: mensuales (`bulk_YYYYMM`) están al 100 % y es correcto —son expedientes
#: históricos ya cerrados, donde el plazo no aplica—, mientras que PLACSP al
#: 93,1 % sí es un defecto del parser. Un umbral único obliga a elegir entre no
#: detectar nada o alertar siempre.
UMBRALES_FECHA_LIMITE: dict[str, Umbral] = {
    "pscp": Umbral(
        "fecha_limite/pscp",
        96.6,
        "2026-09-06",
        "%",
        "Censo de la Generalitat: la mayoría son publicaciones de fase sin plazo propio.",
        Consecuencia(
            "vigilar",
            "la fuente no publica un plazo en las fases que no admiten ofertas, y no hay "
            "de dónde sacarlo.",
        ),
        tope=100.0,
    ),
    # 2026-09-18: bajando cada día (89,8 → 81,9 en la semana) a medida que el
    # feed reingiere expedientes con el parser arreglado. Se recalibra al
    # último valor, no al máximo: con 93,1 el límite estaba topado en 100 y no
    # podía saltar nunca.
    "placsp": Umbral(
        "fecha_limite/placsp",
        81.9,
        "2026-09-18",
        "%",
        "El fix de Ola 1 extrae el campo, pero el histórico ingerido antes sigue sin él.",
        Consecuencia("reparar", "relectura-placsp"),
        tope=100.0,
    ),
    # 2026-09-18: entre 65,2 y 65,9 en la semana; se toma el máximo.
    "ted": Umbral(
        "fecha_limite/ted",
        65.9,
        "2026-09-18",
        "%",
        "TED publica plazo solo en una parte de los formularios.",
        Consecuencia(
            "vigilar", "los avisos de adjudicación y de información previa no llevan plazo."
        ),
        tope=100.0,
    ),
}

#: Fuente no calibrada (un `bulk_YYYYMM` nuevo, un conector recién añadido).
#:
#: Al 100 % no detecta nada, y es deliberado: alertar sobre una fuente que nadie
#: ha medido produce ruido el día que se añade, justo cuando hay menos contexto
#: para interpretarlo. Lo que sí hace `--explain` es listarla como pendiente.
UMBRAL_FECHA_LIMITE_POR_DEFECTO = Umbral(
    "fecha_limite/(sin calibrar)",
    100.0,
    "2026-09-06",
    "%",
    "Fuente sin calibrar: se informa, no se alerta. Calibrala midiendo y añadiéndola arriba.",
    Consecuencia("vigilar", "nadie la ha medido todavía, así que no puede empeorar."),
    margen_pct=0.0,
    tope=100.0,
)

# Fuentes con poco volumen dan porcentajes ruidosos (3 de 4 licitaciones sin
# plazo es 75% y no significa nada). Por debajo de esto solo se informa.
MIN_LICITACIONES_PARA_EVALUAR = 50

#: 2026-12-30: 380 filas de 132.495 una vez fuera las 1.173 en grupos de cuatro o más
#: empresas, que son acuerdos marco. Es una cota por arriba: también salen los marcos
#: más pequeños que la fuente declara, y lo que sobre se ajusta solo a la semana.
UMBRAL_UTE = Umbral(
    "ute/pct_filas_afectadas",
    0.29,
    "2026-12-30",
    "%",
    "Defecto de modelado conocido y acumulado: detecta que crezca de golpe, no que exista.",
    Consecuencia(
        "vigilar",
        "la fuente publica un ganador por miembro sin decir si van en UTE, así que no se "
        "sabe cómo repartir el importe.",
    ),
    tope=100.0,
)

#: 2026-12-30: 1.333 de 28.861 (589 de TED, 338 parciales, 316 precios unitarios, 89 con un
#: importe que no es la base y 1 sin decir el lote). La media no se vigila: cambia con el
#: mercado.
UMBRAL_BAJAS_EXCLUIDAS = Umbral(
    "baja/pct_excluidas",
    4.62,
    "2026-12-30",
    "%",
    "Adjudicaciones con presupuesto que no son una puja por el total. Si crecen, una fuente "
    "ha dejado de decir el lote, la base o el importe.",
    Consecuencia("excluir", "VALID_PAIR_LOTE"),
    tope=100.0,
)

#: Adjudicaciones con fecha anterior a 1990 (C4.4).
#:
#: 50 medidas el 2026-09-06 —el backlog contaba 47 el 2026-09-03, o sea que
#: crecían—. La mayoría son `1899-12-30`, el cero de la epoch de Excel: como
#: PSCP exporta una celda vacía. Desde C4.4 el conector las corta en el origen,
#: así que este umbral vigila que el histórico **no crezca**; bajarlo a 0 exige
#: limpiar las que ya están, que es otro trabajo.
UMBRAL_FECHAS_IMPOSIBLES = Umbral(
    "fechas/adjudicaciones_antes_de_1990",
    50,
    "2026-09-06",
    "filas",
    "Cero de la epoch de Excel exportado por PSCP. Cortado en el conector desde C4.4.",
    Consecuencia("reparar", "relectura-pscp"),
    margen_pct=0.0,
)

#: Fecha desde la que una fila cuenta como "nueva" para la semántica del
#: importe: el día en que se aplicó `v113`. Las anteriores están en
#: `desconocido` por construcción.
IMPORTE_TIPO_DESDE = "2026-09-06"

#: Filas nuevas con importe y sin base declarada. Umbral 0 y margen 0: a partir
#: de `v113` todo camino de escritura pasa por un parser que sabe de dónde viene
#: el número. Una sola fila sin tipo significa que hay un camino que no lo
#: puebla, y eso no admite tolerancia.
UMBRAL_IMPORTE_SIN_TIPO = Umbral(
    "importe/filas_nuevas_sin_tipo",
    0,
    "2026-09-06",
    "filas",
    "Desde v113 el parser declara la base del importe; una fila nueva sin tipo es un "
    "camino de escritura que no la puebla.",
    # De las cifras que declaran base sin IVA; las demás se enseñan como «mixta».
    Consecuencia("excluir", "BASE_DECLARADA_SQL"),
    margen_pct=0.0,
)

#: Seguimientos (`follows`) cuyo objetivo ya no existe (ADR-031 §Riesgo).
#:
#: Medido con el MCP de solo lectura el 2026-12-01: 9 seguimientos (5 de
#: empresa, 4 de licitación) y ninguno huérfano. Cero y sin margen: la purga
#: borra los descartes y no toca lo seguido, y la re-key de una licitación
#: reescribe `target_id`. Un huérfano tiene dos orígenes posibles, y `follows`
#: no tiene clave foránea que pare ninguno: un borrado que no pasó por
#: `follows`, o un alta con un objetivo que nunca existió (`POST /follows` no
#: comprueba que la licitación o la empresa existan).
UMBRAL_FOLLOWS_HUERFANOS = Umbral(
    "follows/huerfanos",
    0,
    "2026-12-01",
    "filas",
    "target_id polimórfico sin clave foránea: un borrado que no pasó por follows, "
    "o un alta con un objetivo inexistente (POST /follows no lo valida).",
    Consecuencia(
        "vigilar", "borrar lo que una persona guardó pierde su nota, y no se sabe a qué apuntaba."
    ),
    margen_pct=0.0,
)

#: Desde aquí, el clasificador SAP da una fila por «SAP segura».
UMBRAL_ML_PROBA_ALTA = 0.7

#: El 2026-09-04 el modelo de mayo daba 90,64 % del corpus por encima de su umbral
#: servido. El criterio de S6.1 es que baje de la mitad, así que el límite ES la mitad:
#: no vigila un empeoramiento, comprueba una corrección.
UMBRAL_ML_PROBA = Umbral(
    "ml_proba/pct_puntuadas_por_encima",
    50.0,
    "2026-09-04",
    "%",
    "Un binario que llama SAP a más de la mitad de lo que puntúa es una constante.",
    Consecuencia(
        "vigilar",
        "la probabilidad no se enseña como señal, y el modelo se reentrena y se activa "
        "por su propio control de calidad.",
    ),
    margen_pct=0.0,
)
UMBRAL_ML_FUERA = Umbral(
    "ml_proba/fuera_de_poblacion",
    0,
    "2026-09-04",
    "filas",
    "Filas que el clasificador ya no puntúa y conservan un score anterior.",
    Consecuencia("vigilar", "la siguiente puntuación nocturna las limpia."),
    margen_pct=0.0,
)

#: Cero: las seis columnas con CHECK (``v59``) ya no admiten una nueva, así que lo que
#: haya es anterior y solo puede encoger. Mientras no sea cero, T2 no puede convertir
#: estas columnas a `timestamptz` sin perder filas.
UMBRAL_FECHAS_NO_ISO = Umbral(
    "fechas_iso/no_iso",
    0,
    "2026-09-18",
    "filas",
    "Fechas de texto que no empiezan por ISO-8601.",
    Consecuencia(
        "vigilar", "sin saber el formato en que se escribió, adivinar la fecha es inventarla."
    ),
    margen_pct=0.0,
)
MAX_PCT_ML_PROBA_ALTA = UMBRAL_ML_PROBA.limite
MAX_FECHAS_NO_ISO = int(UMBRAL_FECHAS_NO_ISO.limite)

TODOS_LOS_UMBRALES: tuple[Umbral, ...] = (
    *UMBRALES_FECHA_LIMITE.values(),
    UMBRAL_FECHA_LIMITE_POR_DEFECTO,
    UMBRAL_UTE,
    UMBRAL_BAJAS_EXCLUIDAS,
    UMBRAL_FECHAS_IMPOSIBLES,
    UMBRAL_IMPORTE_SIN_TIPO,
    UMBRAL_FOLLOWS_HUERFANOS,
    UMBRAL_ML_PROBA,
    UMBRAL_ML_FUERA,
    UMBRAL_FECHAS_NO_ISO,
)

#: Los umbrales que valen hoy en lugar del escrito aquí, por nombre
#: (``services.recalibracion_verdad.vigentes``).
Vigentes = Mapping[str, Umbral]
_LOS_DE_AQUI: Vigentes = {}


def _vigente(umbral: Umbral, vigentes: Vigentes) -> Umbral:
    return vigentes.get(umbral.nombre, umbral)


# ── Medición ─────────────────────────────────────────────────────────────────


def _medir_fecha_limite() -> dict[str, Any]:
    return {"por_fuente": auditoria.fecha_limite_gap_by_source()}


def _medir_ute() -> dict[str, Any]:
    return auditoria.ute_candidate_stats()


def _medir_baja() -> dict[str, Any]:
    stats = auditoria.baja_ensenada()
    pares = stats["n_pares"]
    # Ninguna con presupuesto es el peor caso, no un caso sin dato.
    sin_pares = 100.0 if stats["n_adjudicaciones"] else None
    stats["pct_excluidas"] = round(100 * stats["n_excluidas"] / pares, 2) if pares else sin_pares
    return stats


def _medir_ml_proba() -> dict[str, Any]:
    return distribucion_ml_proba(UMBRAL_ML_PROBA_ALTA)


def _medir_importe_sin_tipo() -> dict[str, Any]:
    """Filas nuevas cuyo importe no declara su base (C1.1)."""
    return auditoria.importe_sin_base_declarada(desde=IMPORTE_TIPO_DESDE)


def _medir_fechas_imposibles() -> dict[str, Any]:
    """Adjudicaciones con fecha anterior al año plausible (C4.4)."""
    return auditoria.adjudicaciones_con_fecha_imposible()


def _medir_fechas_iso() -> dict[str, Any]:
    return auditoria.fechas_no_iso()


#: Una sección tal como la mide ``db/``, o ``{"error": ...}`` si no se pudo.
#: ``Any``: cada auditoría devuelve sus propias claves, y las interpreta ``evaluar``.
Seccion = dict[str, Any]
#: Clave de cada sección y la función que la mide.
_Secciones = tuple[tuple[str, Callable[[], Seccion]], ...]

#: Secciones que solo cambian cuando entran datos: van en :data:`VERDAD`.
_SECCIONES_DE_INGESTA: _Secciones = (
    ("fecha_limite", _medir_fecha_limite),
    ("ute", _medir_ute),
    ("baja", _medir_baja),
    ("ml_proba", _medir_ml_proba),
    ("fechas_imposibles", _medir_fechas_imposibles),
    ("importe_tipo", _medir_importe_sin_tipo),
    ("fechas_iso", _medir_fechas_iso),
)

#: Secciones que se miden contra la BD, en el orden del informe. La (b),
#: multi-lote, no está: lee ZIP en disco con el parser de ``scraper/`` y la
#: añade ``scripts/audit_domain_truth.py``.
SECCIONES_BD: _Secciones = (
    *_SECCIONES_DE_INGESTA,
    # Los seguimientos los crean y borran los usuarios: no esperan a la ingesta.
    ("follows_huerfanos", auditoria.follows_huerfanos),
)


def _medir_lo_ingerido() -> dict[str, Seccion]:
    """Las secciones de ingesta que se dejaron medir.

    La que falla no se guarda: al leer falta, se mide en vivo y el error —si
    sigue— sale entonces, en vez de quedarse fijado hasta la ingesta siguiente.
    """
    medidas = medir_bd(secciones_bd=_SECCIONES_DE_INGESTA)
    return {clave: seccion for clave, seccion in medidas.items() if "error" not in seccion}


#: 8,1 s en vivo (producción, 2026-12-25): recorren ``licitaciones`` varias veces.
VERDAD = Precalculo("vd_secciones_v2", TypeAdapter(dict[str, Seccion]), _medir_lo_ingerido)


def medir_bd_precalculado() -> tuple[str | None, dict[str, Seccion]]:
    """Como :func:`medir_bd`, con las secciones de ingesta ya medidas si las hay.

    Devuelve además cuándo se midieron, o ``None`` si todo se midió ahora. Es
    para la consola; el script de auditoría mide siempre en vivo.
    """
    leido = VERDAD.leer()
    if leido is None:
        return None, medir_bd()
    medido_en, guardadas = leido
    pendientes = tuple((clave, fn) for clave, fn in SECCIONES_BD if clave not in guardadas)
    medidas = {**guardadas, **medir_bd(secciones_bd=pendientes)}
    return medido_en, {clave: medidas[clave] for clave, _ in SECCIONES_BD}


def medir_bd(secciones_bd: _Secciones = SECCIONES_BD) -> dict[str, Seccion]:
    """Mide las secciones de BD aislando el fallo de cada una.

    Una sección que revienta deja ``{"error": ...}`` en su hueco y no impide
    medir el resto: la auditoría es más útil parcial que ausente.
    """
    secciones: dict[str, Seccion] = {}
    for clave, fn in secciones_bd:
        try:
            secciones[clave] = fn()
        except Exception as exc:
            log.warning("verdad_dominio_seccion_fallida", seccion=clave, exc_info=True)
            secciones[clave] = {"error": str(exc)}
    return secciones


# ── Umbrales ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Medida:
    """Lo que dio un umbral en una medición, se supere o no."""

    #: El vigente.
    umbral: Umbral
    valor: float
    #: Qué se ve y contra qué se compara, para el correo y la consola.
    texto: str
    #: Las filas malas y las que se miraron, si el valor es una proporción.
    afectadas: int | None = None
    total: int | None = None

    @property
    def supera(self) -> bool:
        return self.umbral.supera(self.valor)

    @property
    def frase(self) -> str:
        return f"{self.texto.rstrip('.')}. {self.umbral.consecuencia.frase}"


def medidas(datos: dict[str, Any], vigentes: Vigentes = _LOS_DE_AQUI) -> list[Medida]:
    """Cada umbral que se pudo medir, con su valor. Sin los de fuentes sin calibrar."""
    lista: list[Medida] = []

    fecha_limite = datos.get("fecha_limite", {})
    for fila in fecha_limite.get("por_fuente", []):
        total = int(fila["total"])
        pct = float(fila["pct_sin_fecha_limite"] or 0.0)
        calibrado = UMBRALES_FECHA_LIMITE.get(str(fila["fuente"]))
        if total < MIN_LICITACIONES_PARA_EVALUAR or calibrado is None:
            continue
        umbral = _vigente(calibrado, vigentes)
        lista.append(
            Medida(
                umbral,
                pct,
                f"fecha_limite: fuente '{fila['fuente']}' tiene {pct}% sin plazo "
                f"({fila['sin_fecha_limite']}/{total}); calibrado en "
                f"{umbral.medido}% el {umbral.fecha}, límite {umbral.limite}%",
                int(fila["sin_fecha_limite"]),
                total,
            )
        )

    ute = datos.get("ute", {})
    pct_ute = ute.get("pct_filas_afectadas")
    if pct_ute is not None:
        umbral = _vigente(UMBRAL_UTE, vigentes)
        lista.append(
            Medida(
                umbral,
                float(pct_ute),
                f"UTE: {pct_ute}% de las adjudicaciones parecen una UTE expandida "
                f"({ute.get('filas_afectadas')}/{ute.get('total_filas')}, sin contar "
                f"{ute.get('filas_de_marco', 0)} de acuerdos marco); calibrado en "
                f"{umbral.medido}% el {umbral.fecha}, límite {umbral.limite}%",
                ute.get("filas_afectadas"),
                ute.get("total_filas"),
            )
        )

    baja = datos.get("baja", {})
    pct_excluidas = baja.get("pct_excluidas")
    if pct_excluidas is not None:
        umbral = _vigente(UMBRAL_BAJAS_EXCLUIDAS, vigentes)
        lista.append(
            Medida(
                umbral,
                float(pct_excluidas),
                f"baja: {pct_excluidas}% de las adjudicaciones con presupuesto no se puede "
                f"comparar ({baja.get('n_excluidas')}/{baja.get('n_pares')}); calibrado en "
                f"{umbral.medido}% el {umbral.fecha}, límite {umbral.limite}%",
                baja.get("n_excluidas"),
                baja.get("n_pares"),
            )
        )

    # C1.1 — importe sin base declarada en filas nuevas.
    importe = datos.get("importe_tipo", {})
    sin_tipo = importe.get("sin_tipo")
    if sin_tipo is not None:
        lista.append(
            Medida(
                UMBRAL_IMPORTE_SIN_TIPO,
                float(sin_tipo),
                f"importe: {sin_tipo} licitaciones ingeridas desde "
                f"{importe.get('desde')} tienen importe y no declaran su base "
                f"(`importe_tipo IS NULL`); umbral {UMBRAL_IMPORTE_SIN_TIPO.limite:.0f}. "
                f"Hay un camino de escritura que no pasa por el parser de v113.",
            )
        )

    # C4.4 — fechas de adjudicación imposibles.
    fechas = datos.get("fechas_imposibles", {})
    antes_de_1990 = fechas.get("antes_de_1990")
    if antes_de_1990 is not None:
        lista.append(
            Medida(
                UMBRAL_FECHAS_IMPOSIBLES,
                float(antes_de_1990),
                f"fechas: {antes_de_1990} adjudicaciones con fecha anterior a 1990; "
                f"calibrado en {UMBRAL_FECHAS_IMPOSIBLES.medido:.0f} el "
                f"{UMBRAL_FECHAS_IMPOSIBLES.fecha}. El conector las corta en el origen "
                f"desde C4.4, así que un aumento significa que entran por otro camino.",
            )
        )

    ml = datos.get("ml_proba", {})
    # Se evalúa sobre las filas PUNTUADAS y no sobre el corpus entero: es lo
    # que describe al clasificador. Con la mitad del corpus sin score (lo
    # normal desde que la población está acotada), el porcentaje sobre el total
    # bajaría solo por dejar de puntuar, que no es la mejora que se busca.
    pct_alta = ml.get("pct_puntuadas_por_encima")
    if pct_alta is not None:
        lista.append(
            Medida(
                UMBRAL_ML_PROBA,
                float(pct_alta),
                f"ml_proba: {pct_alta}% de las filas puntuadas supera "
                f"{ml.get('umbral')} ({ml.get('por_encima')}/{ml.get('puntuadas')}), "
                f"umbral {MAX_PCT_ML_PROBA_ALTA}% — el clasificador no discrimina",
            )
        )
    puntuadas_fuera = (ml.get("fuera_poblacion") or {}).get("puntuadas")
    if puntuadas_fuera is not None:
        lista.append(
            Medida(
                UMBRAL_ML_FUERA,
                float(puntuadas_fuera),
                f"ml_proba: {puntuadas_fuera} filas fuera de la población del "
                "clasificador conservan un score; deberían haberse limpiado en "
                "precompute_ml_proba",
            )
        )

    fechas = datos.get("fechas_iso", {})
    total_no_iso = fechas.get("total_no_iso")
    if total_no_iso is not None:
        peores = ", ".join(
            f"{f['tabla']}.{f['columna']}={f['no_iso']}"
            for f in sorted(
                (f for f in fechas.get("por_columna", []) if f["no_iso"]),
                key=lambda f: int(f["no_iso"]),
                reverse=True,
            )[:3]
        )
        lista.append(
            Medida(
                UMBRAL_FECHAS_NO_ISO,
                float(total_no_iso),
                f"fechas_iso: {total_no_iso} fechas de texto no empiezan por ISO-8601 "
                f"({peores}), umbral {MAX_FECHAS_NO_ISO} — bloquean el VALIDATE "
                "CONSTRAINT de v59 y la conversión a timestamptz de T2",
            )
        )

    follows = datos.get("follows_huerfanos", {})
    huerfanos = follows.get("total_huerfanos")
    if huerfanos is not None:
        lista.append(
            Medida(
                UMBRAL_FOLLOWS_HUERFANOS,
                float(huerfanos),
                f"follows: {huerfanos} seguimientos apuntan a algo que no existe "
                f"({_desglose_follows(follows.get('por_tipo', []))}); umbral "
                f"{UMBRAL_FOLLOWS_HUERFANOS.limite:.0f}. O un borrado no arrastra sus "
                "seguimientos, o se siguió un objetivo que nunca existió.",
            )
        )
    return lista


def sin_medir(datos: dict[str, Any]) -> list[str]:
    """Las secciones que reventaron: callarlo dejaría el control en verde sin medir."""
    return [
        f"sección '{clave}' no pudo medirse: {seccion['error']}"
        for clave, seccion in datos.items()
        if isinstance(seccion, dict) and "error" in seccion
    ]


def evaluar(datos: dict[str, Any], vigentes: Vigentes = _LOS_DE_AQUI) -> list[str]:
    """Devuelve la lista de violaciones de umbral, vacía si todo está en rango.

    La sección (b) no se evalúa: depende de que haya ZIP en disco, y en un
    runner efímero no los hay. Se mide igual y se informa, pero no puede
    disparar una alerta que dependería del entorno y no del dato.
    """
    return [m.frase for m in medidas(datos, vigentes) if m.supera] + sin_medir(datos)


def _desglose_follows(por_tipo: Iterable[FollowsPorTipo]) -> str:
    """``licitacion 0 de 4 · empresa 1 de 5 · cpv sin comprobar (2)``."""
    return " · ".join(
        f"{f['target_type']} {f['huerfanos']} de {f['total']}"
        if f["huerfanos"] is not None
        else f"{f['target_type']} sin comprobar ({f['total']})"
        for f in por_tipo
    )


# ── Resumen tipado para la consola ───────────────────────────────────────────

EstadoSeccion = Literal["ok", "violacion", "error", "sin_datos"]


@dataclass(frozen=True, slots=True)
class MetricaVerdad:
    """Un número de una sección, con el límite contra el que se compara."""

    etiqueta: str
    valor: float | None
    unidad: str
    #: ``None`` cuando el número se informa pero no se evalúa (una fuente con
    #: menos de :data:`MIN_LICITACIONES_PARA_EVALUAR` licitaciones).
    limite: float | None = None
    supera: bool = False
    detalle: str | None = None


@dataclass(frozen=True, slots=True)
class SeccionVerdad:
    """Una sección de la auditoría, lista para pintar."""

    clave: str
    titulo: str
    metricas: tuple[MetricaVerdad, ...] = ()
    error: str | None = None

    @property
    def estado(self) -> EstadoSeccion:
        if self.error is not None:
            return "error"
        if any(m.supera for m in self.metricas):
            return "violacion"
        if not self.metricas:
            return "sin_datos"
        return "ok"


TITULOS: dict[str, str] = {
    "fecha_limite": "Licitaciones sin plazo de presentación, por fuente",
    "ute": "Adjudicaciones con pinta de UTE contada varias veces",
    "baja": "Adjudicaciones que la baja media deja fuera",
    "ml_proba": "Discriminación del clasificador SAP",
    "fechas_imposibles": "Adjudicaciones con fecha anterior a 1990",
    "importe_tipo": "Importes nuevos sin base declarada",
    "fechas_iso": "Fechas de texto que no son ISO-8601",
    "follows_huerfanos": "Seguimientos que apuntan a algo que ya no existe",
}


def _num(valor: object) -> float | None:
    """``float`` o ``None``: los agregados de ``db/`` llegan como Decimal, int o NULL."""
    if not isinstance(valor, int | float | str | Decimal):
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def _pct_texto(valor: object) -> str:
    """``4,71 %``: el detalle se lee en la consola, no lo consume otra máquina."""
    numero = _num(valor)
    return "sin dato" if numero is None else f"{numero:.2f} %".replace(".", ",")


def _metricas_fecha_limite(seccion: Seccion, vigentes: Vigentes) -> list[MetricaVerdad]:
    metricas: list[MetricaVerdad] = []
    for fila in seccion.get("por_fuente", []):
        fuente = str(fila.get("fuente") or "")
        total = int(fila.get("total") or 0)
        pct = float(fila.get("pct_sin_fecha_limite") or 0.0)
        detalle = f"{int(fila.get('sin_fecha_limite') or 0)} de {total}"
        if total < MIN_LICITACIONES_PARA_EVALUAR:
            # Mismo criterio que `evaluar`: con poco volumen se informa sin límite.
            metricas.append(MetricaVerdad(fuente, pct, "%", detalle=detalle))
            continue
        umbral = _vigente(
            UMBRALES_FECHA_LIMITE.get(fuente, UMBRAL_FECHA_LIMITE_POR_DEFECTO), vigentes
        )
        metricas.append(MetricaVerdad(fuente, pct, "%", umbral.limite, umbral.supera(pct), detalle))
    return metricas


def _metricas_ute(seccion: Seccion, vigentes: Vigentes) -> list[MetricaVerdad]:
    pct = float(seccion.get("pct_filas_afectadas") or 0.0)
    detalle = f"{seccion.get('filas_afectadas', 0)} de {seccion.get('total_filas', 0)} filas"
    if seccion.get("filas_de_marco"):
        detalle += f" · aparte, {seccion['filas_de_marco']} de acuerdos marco"
    umbral = _vigente(UMBRAL_UTE, vigentes)
    return [MetricaVerdad("Filas afectadas", pct, "%", umbral.limite, umbral.supera(pct), detalle)]


def _metricas_baja(seccion: Seccion, vigentes: Vigentes) -> list[MetricaVerdad]:
    umbral = _vigente(UMBRAL_BAJAS_EXCLUIDAS, vigentes)
    pct = _num(seccion.get("pct_excluidas"))
    detalle = (
        f"{seccion.get('n_excluidas', 0)} de {seccion.get('n_pares', 0)} con presupuesto · "
        f"baja media de las demás: {_pct_texto(seccion.get('baja_media_pct'))}"
    )
    supera = pct is not None and umbral.supera(pct)
    return [MetricaVerdad("Fuera de la baja", pct, "%", umbral.limite, supera, detalle)]


def _metricas_ml_proba(seccion: dict[str, Any]) -> list[MetricaVerdad]:
    pct = _num(seccion.get("pct_puntuadas_por_encima"))
    fuera = int((seccion.get("fuera_poblacion") or {}).get("puntuadas") or 0)
    return [
        MetricaVerdad(
            f"Puntuadas por encima de {seccion.get('umbral', UMBRAL_ML_PROBA_ALTA)}",
            pct,
            "%",
            MAX_PCT_ML_PROBA_ALTA,
            pct is not None and pct > MAX_PCT_ML_PROBA_ALTA,
            f"{seccion.get('por_encima', 0)} de {seccion.get('puntuadas', 0)} puntuadas",
        ),
        MetricaVerdad("Fuera de población con score", float(fuera), "filas", 0.0, fuera > 0),
    ]


def _conteo(
    numero: float | None, etiqueta: str, umbral_limite: float, detalle: str | None = None
) -> list[MetricaVerdad]:
    """Una métrica de filas que salta en cuanto pasa de su límite. Sin dato, ninguna."""
    if numero is None:
        return []
    return [
        MetricaVerdad(etiqueta, numero, "filas", umbral_limite, numero > umbral_limite, detalle)
    ]


def _metricas(clave: str, seccion: Seccion, vigentes: Vigentes) -> list[MetricaVerdad]:
    """Traduce una sección cruda a métricas con el mismo criterio que :func:`evaluar`."""
    if clave == "fecha_limite":
        return _metricas_fecha_limite(seccion, vigentes)
    if clave == "ute":
        return _metricas_ute(seccion, vigentes)
    if clave == "baja":
        return _metricas_baja(seccion, vigentes)
    if clave == "ml_proba":
        return _metricas_ml_proba(seccion)
    if clave == "fechas_imposibles":
        return _conteo(
            _num(seccion.get("antes_de_1990")),
            "Anteriores a 1990",
            UMBRAL_FECHAS_IMPOSIBLES.limite,
        )
    if clave == "importe_tipo":
        return _conteo(
            _num(seccion.get("sin_tipo")),
            "Sin base declarada",
            UMBRAL_IMPORTE_SIN_TIPO.limite,
            f"ingeridas desde {seccion.get('desde', IMPORTE_TIPO_DESDE)}",
        )
    if clave == "fechas_iso":
        return _conteo(
            float(int(seccion.get("total_no_iso") or 0)),
            "Fechas no ISO",
            float(MAX_FECHAS_NO_ISO),
        )
    if clave == "follows_huerfanos":
        return _conteo(
            _num(seccion.get("total_huerfanos")),
            "Huérfanos",
            UMBRAL_FOLLOWS_HUERFANOS.limite,
            _desglose_follows(seccion.get("por_tipo", [])) or None,
        )
    return []


def resumir(datos: dict[str, Any], vigentes: Vigentes = _LOS_DE_AQUI) -> list[SeccionVerdad]:
    """Las secciones medidas, como métricas con su límite y su estado.

    Es la vista para personas de lo que :func:`evaluar` decide para el correo:
    los dos aplican los mismos umbrales, y una sección está en ``violacion``
    exactamente cuando alguna de sus métricas supera el suyo. Las secciones que
    no tienen título aquí (la (b) del script) no se resumen.
    """
    secciones: list[SeccionVerdad] = []
    for clave, seccion in datos.items():
        if clave not in TITULOS or not isinstance(seccion, dict):
            continue
        titulo = TITULOS[clave]
        if "error" in seccion:
            secciones.append(SeccionVerdad(clave, titulo, error=str(seccion["error"])))
            continue
        secciones.append(SeccionVerdad(clave, titulo, tuple(_metricas(clave, seccion, vigentes))))
    return secciones
