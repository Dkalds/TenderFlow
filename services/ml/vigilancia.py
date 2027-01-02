"""Cuándo se activa un modelo predictivo y cuándo se vuelve atrás: solo las reglas.

``scheduler.jobs.ml_vigilancia`` las aplica al empezar cada scoring. Aquí no se
activa nada: cada función contesta con el motivo, para que quede escrito.

La realidad llega por dos caminos y a dos ritmos:

- **Baja**: la adjudicación, en semanas. Error absoluto de la mediana.
- **Retención**: quién se queda el contrato al renovarse, en **meses** (y hacen
  falta :data:`MIN_PARES`). Brier. Hasta entonces solo hay señales tempranas: la
  versión no se puede servir, o aprendió otra cosa (:func:`objetivo_distinto`).

El modelo de nivel 1 no espera a la realidad: lo mide el examen de cada noche
(``services.ml.nivel1_ciclo.comparar``) y aquí se le aplican las mismas reglas.

Para comparar sobre los mismos expedientes, el batch puntúa en sombra lo que
habrían dicho el baseline y la versión anterior (:func:`version_anterior`).

El drift de features (PSI) **no** revierte: dice que la entrada ha cambiado, no
que otra versión lo haría mejor, y todas leen la misma entrada. Sigue avisando.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Sequence
from datetime import date, timedelta
from typing import TYPE_CHECKING

from db.model_registry import (
    VersionModelo,
    anotar_vigilancia,
    get_active,
    historial,
    list_versions,
)
from db.repositories.ml_dataset import ComparacionServida, MlDatasetRepository
from db.repositories.predicciones import PrediccionesRepository
from observability.logging import get_logger
from services._data_cache import SignalAwareCache

if TYPE_CHECKING:
    from services.ml.retencion_labels import Desenlace

log = get_logger(__name__)

#: Versión con la que se guardan las predicciones del baseline.
BASELINE = 0
#: Desenlaces emparejados que hacen falta para juzgar a la versión activa.
MIN_PARES = 100
#: Errores estándar que tiene que superar el empeoramiento. Tres y no dos porque
#: se mira cada noche: con dos, algún día saltaría por azar.
ERRORES_ESTANDAR = 3.0
#: Y además tiene que notarse: con miles de pares, una diferencia sin importancia
#: también pasa de tres errores estándar.
EMPEORAMIENTO_MINIMO = 0.05
#: Diferencia de prevalencia a partir de la cual dos entrenamientos no aprendieron
#: lo mismo. Entre v1 y v9 de retención osciló entre 0,11 y 0,19; al corregir la
#: etiqueta pasó a 0,64.
DISTANCIA_OBJETIVO = 0.20
#: Una medición más vieja que esto no cuenta: el scoring lleva días sin medir.
DIAS_VIGENCIA_MEDIDA = 7


def _numero(valor: object) -> float | None:
    return float(valor) if isinstance(valor, int | float) and not isinstance(valor, bool) else None


# ── Señal temprana: aprendió otra cosa ───────────────────────────────────────


def objetivo_distinto(version: VersionModelo, ultima: VersionModelo) -> str | None:
    """Motivo si ``version`` aprendió un evento distinto del que se etiqueta hoy.

    Se ve en la prevalencia: la última versión registrada, la activaran o no,
    dice con qué frecuencia pasa hoy lo que se predice. Si la de ``version`` está
    muy lejos, sus probabilidades son de otra cosa y ninguna métrica suya se
    compara con las nuevas. Solo la registra ``retencion_model``.

    La última puede ser un entrenamiento anómalo: por eso no juzga con menos de
    :data:`MIN_PARES`, y lo que retira esta regla vuelve si el entrenamiento
    siguiente coincide con ello (:data:`REVERSIBLES`).
    """
    m, u = version["metrics"], ultima["metrics"]
    p, n = _numero(m.get("prevalencia")), _numero(m.get("n_valid"))
    q, n_ultima = _numero(u.get("prevalencia")), _numero(u.get("n_valid"))
    if p is None or q is None or not n or not n_ultima or n_ultima < MIN_PARES:
        return None
    error = math.sqrt(p * (1 - p) / n + q * (1 - q) / n_ultima)
    if abs(p - q) <= max(DISTANCIA_OBJETIVO, ERRORES_ESTANDAR * error):
        return None
    return (
        f"aprendió otro objetivo: prevalencia {p:.2f} en su validación y {q:.2f} en la de la "
        f"v{ultima['version']}"
    )


# ── Activar ──────────────────────────────────────────────────────────────────

#: Regla con la que se retira una versión que esta instalación no puede servir.
NO_SERVIBLE = "auto:no_servible"
#: Regla con la que se retira una versión que aprendió otra etiqueta.
OBJETIVO_CAMBIADO = "auto:objetivo_cambiado"
#: Retiradas que se deshacen solas cuando deja de cumplirse su motivo, porque
#: ninguna dice que el modelo acierte menos. No poder servirse depende del
#: código: con una migración pendiente, el scoring corre un commit anterior
#: (ADR-041) que puede no conocer las features de la activa. El objetivo lo
#: juzga un solo entrenamiento, que pudo ser el anómalo.
REVERSIBLES = (NO_SERVIBLE, OBJETIVO_CAMBIADO)


def _retirada_por(version: VersionModelo) -> str | None:
    apuntes = historial(version)
    return apuntes[-1]["por"] if apuntes and apuntes[-1]["accion"] == "retirada" else None


def retirada(version: VersionModelo) -> bool:
    """¿Se volvió atrás desde esta versión para siempre? No se reactiva sola."""
    por = _retirada_por(version)
    return por is not None and por not in REVERSIBLES


def candidata(versiones: Sequence[VersionModelo]) -> VersionModelo | None:
    """La más nueva de las que pasaron su gate y llegaron después de todo lo servido.

    Solo cuentan las posteriores a la activa y a cualquier retirada. Así la
    secuencia no puede oscilar: de una versión retirada solo se sale hacia una
    entrenada más tarde.
    """
    suelo = max((v["version"] for v in versiones if v["is_active"] or retirada(v)), default=0)
    aptas = [
        v for v in versiones if v["version"] > suelo and v["metrics"].get("promocionable") is True
    ]
    return max(aptas, key=lambda v: v["version"], default=None)


def motivo_para_no_activar(
    version: VersionModelo, activa: VersionModelo | None, ultima: VersionModelo
) -> str | None:
    """``None`` si ``version`` puede sustituir a ``activa``; si no, por qué no.

    El gate ya la comparó con el baseline. Falta que no sea peor que lo que se
    sirve, y sin esa comparación **no** se activa: la v11 de baja se registró sin
    ella porque no se pudo bajar el artefacto de la activa. La que ya se servía y
    se retiró por un motivo reversible no se vuelve a comparar.
    """
    if motivo := objetivo_distinto(version, ultima):
        return motivo
    if _retirada_por(version) in REVERSIBLES:
        return None
    metricas = version["metrics"]
    mejora = _numero(metricas.get("mejora_sobre_activa"))
    if mejora is not None and mejora < 0:
        return f"es peor que la v{metricas.get('version_activa')} (mejora {mejora})"
    if activa is None:
        return None
    if mejora is not None:
        if metricas.get("version_activa") == activa["version"]:
            return None
        return (
            f"se comparó con la v{metricas.get('version_activa')} y la activa es la "
            f"v{activa['version']}: se decide en el próximo entrenamiento"
        )
    return _peor_en_el_registro(version, activa, sin_comparar=metricas.get("comparacion_activa"))


def _peor_en_el_registro(
    version: VersionModelo, activa: VersionModelo, *, sin_comparar: object
) -> str | None:
    """Para versiones que no se compararon al entrenar: sus métricas registradas.

    Solo valen si las dos se midieron en la misma ventana. Las muestras no son
    idénticas, así que la ventaja tiene que superar la dispersión de la métrica.
    """
    m, a = version["metrics"], activa["metrics"]
    pr_auc, pr_auc_activa = _numero(m.get("pr_auc")), _numero(a.get("pr_auc"))
    ventana, ventana_activa = ((x.get("valid_desde"), x.get("valid_hasta")) for x in (m, a))
    if pr_auc is None or pr_auc_activa is None or ventana != ventana_activa or None in ventana:
        return f"sin comparar con la activa v{activa['version']}: {sin_comparar or 'no se midió'}"
    dispersion = max(_numero(x.get("pr_auc_std_folds")) or 1.0 for x in (m, a))
    if pr_auc - pr_auc_activa > dispersion:
        return None
    return (
        f"PR-AUC {pr_auc} frente a {pr_auc_activa} de la activa v{activa['version']}: la "
        f"ventaja no supera la dispersión ({dispersion})"
    )


# ── Volver atrás ─────────────────────────────────────────────────────────────


def version_anterior(versiones: Sequence[VersionModelo]) -> VersionModelo | None:
    """A cuál se volvería desde la activa: la más nueva de las anteriores que valga.

    Tiene que haber servido, no estar retirada y predecir lo mismo que se etiqueta hoy.
    Pasar el gate no basta: una candidata puede suspender después, en sombra, y no hay
    otra comprobación entre esto y servirla. ``None``: se vuelve al baseline.
    """
    activa = next((v for v in versiones if v["is_active"]), None)
    if activa is None:
        return None
    ultima = max(versiones, key=lambda v: v["version"])
    aptas = [
        v
        for v in versiones
        if v["version"] < activa["version"]
        and v["metrics"].get("promocionable") is True
        # Solo se anota a la que entra en servicio o sale de él.
        and historial(v)
        and not retirada(v)
        and objetivo_distinto(v, ultima) is None
    ]
    return max(aptas, key=lambda v: v["version"], default=None)


def fijada_a_mano(version: VersionModelo) -> bool:
    """¿La activó una persona? Esa decisión manda: se avisa, no se retira."""
    apuntes = historial(version)
    return bool(apuntes) and not apuntes[-1]["por"].startswith("auto:")


def destinos(versiones: Sequence[VersionModelo]) -> set[int]:
    """Lo único que se puede servir si se retira la activa: su anterior y el baseline."""
    anterior = version_anterior(versiones)
    return {BASELINE} if anterior is None else {BASELINE, anterior["version"]}


def mejores_alternativas(
    comparaciones: Collection[ComparacionServida], posibles: Collection[int]
) -> list[ComparacionServida]:
    """Las de ``posibles`` que habrían acertado claramente más que la activa.

    La mejor, primero. Se filtra por ``posibles`` porque el histórico guarda
    también versiones retiradas o de otro objetivo: que ganen no dice nada de
    aquellas a las que sí se puede volver.
    """
    claras = [
        c
        for c in comparaciones
        if c["alternativa"] in posibles
        and c["n"] >= MIN_PARES
        and (peor := c["perdida_activa"] - c["perdida_alternativa"])
        > ERRORES_ESTANDAR * c["error_estandar"]
        and peor > EMPEORAMIENTO_MINIMO * c["perdida_alternativa"]
    ]
    return sorted(claras, key=lambda c: c["perdida_alternativa"])


def medida_vigente(version: VersionModelo, *, hoy: date | None = None) -> list[ComparacionServida]:
    """Las comparaciones que dejó el último scoring, si es reciente."""
    medida = version["metrics"].get("vigilancia") or {}
    desde = (hoy or date.today()) - timedelta(days=DIAS_VIGENCIA_MEDIDA)
    if str(medida.get("en") or "") < desde.isoformat():
        return []
    return list(medida.get("comparaciones") or [])


# ── Enseñar una cifra ────────────────────────────────────────────────────────


#: Cuánto menos que la mediana del segmento tiene que fallar el modelo para que su mediana
#: vaya como cifra. Activarlo no lo pide (``baja_model``): con que gane algo ya conviene
#: servir su intervalo, pero una cifra suelta se lee como si acertara.
MEJORA_PARA_CIFRA = 0.10


def version_con_cifra(versiones: Sequence[VersionModelo], *, hoy: date | None = None) -> int | None:
    """La versión activa de baja si su mediana merece enseñarse sola; si no, ``None``.

    Pasar el gate no basta, y la mejora que midió al entrenarse tampoco: la de la v8 fue
    un 18 % sobre contratos que no son los que puntúa, y con los que sí lo son es un 5 %.
    Hace falta una medida posterior —el último entrenamiento que se comparó con ella o
    sus predicciones ya resueltas— y que ninguna baje de :data:`MEJORA_PARA_CIFRA`. Las
    dos enfrentan a la versión y al segmento sobre los mismos contratos.
    """
    activa = next((v for v in versiones if v["is_active"]), None)
    if activa is None or activa["metrics"].get("promocionable") is not True:
        return None
    posteriores = [
        (c["perdida_activa"], c["perdida_alternativa"])
        for c in medida_vigente(activa, hoy=hoy)
        if c["alternativa"] == BASELINE and c["n"] >= MIN_PARES
    ]
    comparadas = [
        v
        for v in versiones
        if v["version"] > activa["version"]
        and v["metrics"].get("version_activa") == activa["version"]
        and _numero(v["metrics"].get("mae_p50_activa")) is not None
    ]
    if comparadas:
        ultima = max(comparadas, key=lambda v: v["version"])["metrics"]
        # Sin el error del segmento sobre esos contratos no hay con qué compararlo.
        posteriores.append(
            (ultima["mae_p50_activa"], _numero(ultima.get("mae_baseline_activa")) or 0.0)
        )
    if not posteriores:
        return None
    propia = _numero(activa["metrics"].get("mejora_relativa")) or 0.0
    mejoras = [
        propia,
        *(1 - error / segmento if segmento else 0.0 for error, segmento in posteriores),
    ]
    return activa["version"] if min(mejoras) >= MEJORA_PARA_CIFRA else None


_con_cifra: SignalAwareCache[dict[str, int | None]] = SignalAwareCache()


def merece_cifra(nombre: str, version: int) -> bool:
    """¿La mediana de esta versión de ``nombre`` se enseña como cifra, o solo su intervalo?"""
    from services.ml.baja_model import MODEL_NAME, MODEL_NAME_LOTE

    versiones = _con_cifra.get(
        lambda: {n: version_con_cifra(list_versions(n)) for n in (MODEL_NAME, MODEL_NAME_LOTE)}
    )
    return versiones[nombre] == version


def olvidar_cifras() -> None:
    """Olvida qué versiones merecen cifra (para tests)."""
    _con_cifra.clear()


# ── Medir (lo hace el scoring) ───────────────────────────────────────────────


def guardar_medida(
    nombre: str, version: int, comparaciones: list[ComparacionServida]
) -> dict[str, object]:
    anotar_vigilancia(
        nombre, version, {"en": date.today().isoformat(), "comparaciones": comparaciones}
    )
    log.info("ml_vigilancia_medida", modelo=nombre, version=version, comparaciones=comparaciones)
    posibles = destinos(list_versions(nombre, limit=200))
    n = max((c["n"] for c in comparaciones if c["alternativa"] in posibles), default=0)
    peor = mejores_alternativas(comparaciones, posibles)
    return {
        "status": "sin_datos" if n < MIN_PARES else "warn" if peor else "ok",
        "version": version,
        "n": n,
    }


def medir_baja() -> dict[str, object]:
    """Compara la versión de baja activa con sus alternativas sobre lo ya adjudicado.

    Fail-open, como el resto de monitores: medir no puede tumbar el scoring.
    """
    from services.ml.baja_model import MODEL_NAME

    try:
        activa = get_active(MODEL_NAME)
        if activa is None:
            return {"status": "sin_modelo_activo"}
        version = activa["version"]
        return guardar_medida(
            MODEL_NAME, version, MlDatasetRepository().comparacion_baja_servida(version)
        )
    except Exception as exc:
        log.warning("ml_vigilancia_baja_failed", error=str(exc))
        return {"status": "error", "error": str(exc)}


def comparar_retencion(version: int, desenlaces: Collection[Desenlace]) -> list[ComparacionServida]:
    """La versión de retención activa frente a sus alternativas, por Brier.

    De cada contrato cuenta lo que se predijo **antes** de adjudicarse su
    sucesora, y solo los que predijeron las dos partes. Varios contratos pueden
    compartir sucesora, así que el error estándar sale algo corto: parte del
    margen de :data:`ERRORES_ESTANDAR` es para eso.
    """
    reales = {(d.licitacion_id, d.empresa_id): d for d in desenlaces}
    predicho: dict[int, dict[tuple[str, int], float]] = {}
    for fila in PrediccionesRepository().historico_retencion(sorted({lic for lic, _ in reales})):
        clave = (fila["licitacion_id"], fila["empresa_id"])
        d = reales.get(clave)
        if d is not None and fila["computed_at"][:10] < d.fecha_sucesor:
            predicho.setdefault(fila["model_version"], {})[clave] = fila["prob_retencion"]
    servida = predicho.get(version, {})
    salida: list[ComparacionServida] = []
    for alternativa in sorted(v for v in predicho if v < version):
        otra = predicho[alternativa]
        pares = [
            ((servida[c] - reales[c].label) ** 2, (otra[c] - reales[c].label) ** 2)
            for c in servida.keys() & otra.keys()
        ]
        n = len(pares)
        if n < 2:
            continue
        diferencias = [a - b for a, b in pares]
        media = sum(diferencias) / n
        varianza = sum((x - media) ** 2 for x in diferencias) / (n - 1)
        salida.append(
            ComparacionServida(
                alternativa=alternativa,
                n=n,
                perdida_activa=sum(a for a, _ in pares) / n,
                perdida_alternativa=sum(b for _, b in pares) / n,
                error_estandar=math.sqrt(varianza / n),
            )
        )
    return salida


def medir_retencion(version: int, desenlaces: Collection[Desenlace]) -> dict[str, object]:
    """Lo mismo que :func:`medir_baja`, con los desenlaces que el batch ya emparejó."""
    from services.ml.retencion_model import MODEL_NAME

    try:
        return guardar_medida(MODEL_NAME, version, comparar_retencion(version, desenlaces))
    except Exception as exc:
        log.warning("ml_vigilancia_retencion_failed", error=str(exc))
        return {"status": "error", "error": str(exc)}
