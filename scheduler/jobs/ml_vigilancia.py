"""Revisión automática de ``baja_model`` y ``retencion_model``: activar y volver atrás.

Corre al empezar cada scoring (``ml_predicciones.run_scoring``), así que lo que
se cambie se puntúa en esa misma pasada, y al final del entrenamiento mensual,
con el artefacto ya publicado (``ml_predicciones revisar``). Las reglas están en
``services.ml.vigilancia``; aquí se aplican. Como mucho hay **un** cambio por
modelo y pasada:

1. La versión activa se retira si no se puede servir, si aprendió otro objetivo
   o si acierta claramente menos que una alternativa sobre los mismos
   expedientes. Se vuelve a la versión anterior publicada o, si no la hay, al
   baseline. Lo retirado no se reactiva solo, salvo que se retirara por no
   poder servirse y vuelva a poder.
2. Si no hubo retirada, se activa la versión más nueva que pasó su gate, no es
   peor que la activa y tiene su artefacto publicado con el sha256 registrado.

Cada cambio queda en ``model_versions`` (``metrics["activaciones"]``) firmado
``auto:<regla>``, y avisa. ``ML_PRED_AUTO_ACTIVATE=false`` lo apaga todo.

El clasificador SAP no pasa por aquí: ``ml-entrenar.yml`` ya lo activa al
publicarlo, con la comparación con la activa dentro de su gate, y activarlo
recalcula ``ml_proba`` entero (``ml_training_run.activar_publicada``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from observability.logging import get_logger

if TYPE_CHECKING:
    from db.model_registry import VersionModelo

log = get_logger(__name__)

# Sin `baja_model_lote`: nadie lo entrena de forma periódica (`run_retrain`).
_MODELOS = ("baja_model", "retencion_model")


class Revision(TypedDict):
    """Qué se hizo con un modelo y por qué."""

    #: ``activada``, ``revertida``, ``avisada``, ``sin_cambios`` o ``error``.
    accion: str
    detalle: str


def revisar_modelos() -> dict[str, object]:
    """Revisa los dos modelos. Nunca lanza: sin revisión se sirve lo que hubiera."""
    from config import settings

    if not settings.ML_PRED_AUTO_ACTIVATE:
        return {"status": "desactivado"}
    revisiones: dict[str, Revision] = {}
    for nombre in _MODELOS:
        try:
            revisiones[nombre] = _revisar(nombre)
        except Exception as exc:
            log.warning("ml_vigilancia_failed", modelo=nombre, error=str(exc), exc_info=True)
            revisiones[nombre] = Revision(accion="error", detalle=str(exc))
    log.info("ml_vigilancia", **revisiones)
    acciones = {r["accion"] for r in revisiones.values()}
    return {
        "status": "error" if "error" in acciones else "ok",
        **{n: f"{r['accion']}: {r['detalle']}" for n, r in revisiones.items()},
    }


def _revisar(nombre: str) -> Revision:
    from db.model_registry import list_versions
    from services.ml import vigilancia

    versiones = list_versions(nombre, limit=200)
    if not versiones:
        return Revision(accion="sin_cambios", detalle="sin versiones registradas")
    ultima = versiones[0]
    activa = next((v for v in versiones if v["is_active"]), None)
    if activa is not None:
        problema = _problema(nombre, activa, ultima)
        if problema is not None:
            return _volver_atras(nombre, activa, versiones, *problema)

    nueva = vigilancia.candidata(versiones)
    if nueva is None:
        return Revision(accion="sin_cambios", detalle="ningún candidato pasó su gate")
    if motivo := vigilancia.motivo_para_no_activar(nueva, activa, ultima):
        return Revision(accion="sin_cambios", detalle=f"v{nueva['version']}: {motivo}")
    return _activar(nombre, nueva)


def _problema(
    nombre: str, activa: VersionModelo, ultima: VersionModelo
) -> tuple[str, str, int | None] | None:
    """``(por, motivo, destino)`` si hay que retirar la activa.

    ``por`` es la firma (``auto:<regla>``). ``destino`` es la versión que ganó la
    comparación (0, el baseline); ``None`` si no hubo comparación y toca elegir la
    anterior que valga.
    """
    from services.ml import vigilancia

    if motivo := _no_se_puede_servir(nombre, activa):
        return vigilancia.NO_SERVIBLE, motivo, None
    if motivo := vigilancia.objetivo_distinto(activa, ultima):
        return "auto:objetivo_cambiado", motivo, None
    mejor = vigilancia.mejor_alternativa(vigilancia.medida_vigente(activa))
    if mejor is None:
        return None
    motivo = (
        f"en {mejor['n']} desenlaces reales falla {mejor['perdida_activa']:.4f} frente a "
        f"{mejor['perdida_alternativa']:.4f} de {_etiqueta(mejor['alternativa'])} "
        f"(error estándar de la diferencia {mejor['error_estandar']:.4f})"
    )
    return "auto:empeora", motivo, mejor["alternativa"]


def _no_se_puede_servir(nombre: str, activa: VersionModelo) -> str | None:
    """Por qué el scoring degradaría esta versión a baseline, si es seguro que lo hará.

    No encontrar el artefacto solo es seguro si se pudo leer la Release de los
    modelos y no lo publica: con GitHub caído no se retira nada.
    """
    from scheduler.jobs.ml_predicciones import (
        ActivacionRechazada,
        ArtefactoNoResuelto,
        cargar_version,
    )
    from services.ml.model_artifacts import check_published_artifact, fetch_model_releases
    from shared.release_assets import ML_MODELS_RELEASE_TAG

    try:
        cargar_version(nombre, activa["version"])
    except ArtefactoNoResuelto as exc:
        releases = fetch_model_releases()
        leida = any(r.get("tag_name") == ML_MODELS_RELEASE_TAG for r in releases)
        estado = check_published_artifact(activa, releases).estado
        if leida and estado in ("sin_publicar", "divergente"):
            return f"{exc} ({estado} en la Release)"
        log.warning("ml_vigilancia_artefacto_ilegible", modelo=nombre, error=str(exc))
        return None
    except ActivacionRechazada as exc:
        return str(exc)
    return None


def _etiqueta(version: int) -> str:
    return f"la v{version}" if version else "el baseline"


def _volver_atras(
    nombre: str,
    activa: VersionModelo,
    versiones: list[VersionModelo],
    por: str,
    motivo: str,
    destino: int | None,
) -> Revision:
    from db.model_registry import deactivate
    from scheduler.jobs.ml_predicciones import ActivacionRechazada, activar_predictivo
    from services.ml import vigilancia

    version = activa["version"]
    if vigilancia.fijada_a_mano(activa):
        detalle = f"v{version} reactivada a mano, no se retira: {motivo}"
        _avisar(f"{nombre} v{version} debería retirarse", detalle, clave=f"{nombre}:fijada")
        return Revision(accion="avisada", detalle=detalle)

    anterior = vigilancia.version_anterior(versiones)
    # Con la comparación en contra, solo se vuelve a la que ganó.
    if anterior is not None and destino in (None, anterior["version"]):
        try:
            activar_predictivo(nombre, anterior["version"], aplicar=True, por=por, motivo=motivo)
        except ActivacionRechazada as exc:
            log.warning("ml_vigilancia_anterior_no_sirve", modelo=nombre, error=str(exc))
        else:
            return _revertida(nombre, version, anterior["version"], motivo)
    deactivate(nombre, por=por, motivo=motivo)
    return _revertida(nombre, version, vigilancia.BASELINE, motivo)


def _revertida(nombre: str, desde: int, hasta: int, motivo: str) -> Revision:
    detalle = f"v{desde} retirada, se sirve {_etiqueta(hasta)}: {motivo}"
    _avisar(f"{nombre}: retirada la v{desde}", detalle)
    return Revision(accion="revertida", detalle=detalle)


def _activar(nombre: str, nueva: VersionModelo) -> Revision:
    from scheduler.jobs.ml_predicciones import ActivacionRechazada, activar_predictivo

    version = nueva["version"]
    try:
        r = activar_predictivo(nombre, version, aplicar=True, por="auto:gate_superado")
    except ActivacionRechazada as exc:
        detalle = f"v{version} pasó su gate y no se pudo activar: {exc}"
        _avisar(f"{nombre} v{version} no se pudo activar", detalle, clave=f"{nombre}:{version}")
        return Revision(accion="avisada", detalle=detalle)
    detalle = f"v{version} (antes: {r['version_anterior']}): {r['promotion_reason']}"
    _avisar(f"{nombre}: activada la v{version}", detalle, nivel="info")
    return Revision(accion="activada", detalle=detalle)


def _avisar(titulo: str, cuerpo: str, *, nivel: str = "warn", clave: str | None = None) -> None:
    """Avisa. ``clave`` calla las repeticiones de lo que persiste de un día a otro."""
    from observability.alerts import COOLDOWN_MONITOR_DIARIO_S, notify

    notify(
        nivel,
        titulo,
        f"{cuerpo}\n\nQué hacer: docs/runbooks/model-rollback.md, «Activar un modelo predictivo».",
        dedup_key=f"ml_vigilancia:{clave}" if clave else None,
        cooldown_s=COOLDOWN_MONITOR_DIARIO_S if clave else None,
    )
