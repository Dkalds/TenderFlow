"""Revisión automática de ``baja_model`` y ``retencion_model``: activar y volver atrás.

Corre al empezar cada scoring (``ml_predicciones.run_scoring``), así que lo que
se cambie se puntúa en esa misma pasada, y al final del entrenamiento mensual,
con el artefacto ya publicado (``ml_predicciones revisar``). Las reglas están en
``services.ml.vigilancia``; aquí se aplican. Como mucho hay **un** cambio por
modelo y pasada:

1. La versión activa se retira si no se puede servir, si aprendió otro objetivo
   o si acierta claramente menos que una alternativa sobre los mismos
   expedientes. Se vuelve a la versión anterior publicada o al baseline, pero
   nunca a algo que la comparación dé por peor. Lo retirado no se reactiva
   solo, salvo que dejara de poder servirse y vuelva a poder, o que el
   entrenamiento siguiente desmienta el cambio de objetivo. Lo que activó una
   persona no se retira: se avisa.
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
    pendiente: Revision | None = None
    if activa is not None and (problema := _problema(nombre, activa, versiones)):
        pendiente = _volver_atras(nombre, activa, versiones, *problema)
        # «avisada» es que sigue activa: una versión más nueva aún puede mejorarla.
        if pendiente["accion"] != "avisada":
            return pendiente

    nueva = vigilancia.candidata(versiones)
    if nueva is None:
        return pendiente or Revision(accion="sin_cambios", detalle="ningún candidato pasó su gate")
    if motivo := vigilancia.motivo_para_no_activar(nueva, activa, ultima):
        return pendiente or Revision(accion="sin_cambios", detalle=f"v{nueva['version']}: {motivo}")
    return _activar(nombre, nueva, activa)


def _problema(
    nombre: str, activa: VersionModelo, versiones: list[VersionModelo]
) -> tuple[str, list[tuple[int, str]]] | None:
    """``(por, destinos)`` si hay que retirar la activa.

    ``por`` es la firma (``auto:<regla>``). ``destinos`` son las versiones (0, el
    baseline) que mejoran lo que hay, por orden de preferencia y con su motivo.
    Si se compararon con la activa, solo las que ganaron: caer a un baseline que
    falla más que ella no es volver atrás.
    """
    from services.ml import vigilancia

    sin_comparar: tuple[str, str] | None = None
    if motivo := _no_se_puede_servir(nombre, activa):
        sin_comparar = (vigilancia.NO_SERVIBLE, motivo)
    elif motivo := vigilancia.objetivo_distinto(activa, versiones[0]):
        sin_comparar = (vigilancia.OBJETIVO_CAMBIADO, motivo)
    posibles = vigilancia.destinos(versiones)
    if sin_comparar is not None:
        por, motivo = sin_comparar
        return por, [(v, motivo) for v in sorted(posibles, reverse=True)]
    mejores = vigilancia.mejores_alternativas(vigilancia.medida_vigente(activa), posibles)
    if not mejores:
        return None
    return "auto:empeora", [
        (
            m["alternativa"],
            f"en {m['n']} desenlaces reales falla {m['perdida_activa']:.4f} frente a "
            f"{m['perdida_alternativa']:.4f} de {_etiqueta(m['alternativa'])} "
            f"(error estándar de la diferencia {m['error_estandar']:.4f})",
        )
        for m in mejores
    ]


def _estado_publicado(version: VersionModelo) -> str | None:
    """Qué dice la Release de los modelos del artefacto; ``None`` si no se pudo leer."""
    from services.ml.model_artifacts import check_published_artifact, fetch_model_releases
    from shared.release_assets import ML_MODELS_RELEASE_TAG

    releases = fetch_model_releases()
    if not any(r.get("tag_name") == ML_MODELS_RELEASE_TAG for r in releases):
        return None
    return check_published_artifact(version, releases).estado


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

    try:
        cargar_version(nombre, activa["version"])
    except ArtefactoNoResuelto as exc:
        estado = _estado_publicado(activa)
        if estado in ("sin_publicar", "divergente"):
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
    destinos: list[tuple[int, str]],
) -> Revision:
    """Pasa a servir el primero de ``destinos`` que se pueda. Si no, avisa y espera.

    Retirar puede ser definitivo, así que un fallo de red no decide: si no se
    puede comprobar un destino, se reintenta entero en la pasada siguiente.
    """
    from db.model_registry import deactivate
    from scheduler.jobs.ml_predicciones import (
        ActivaCambiada,
        ActivacionRechazada,
        ArtefactoNoResuelto,
        activar_predictivo,
    )
    from services.ml import vigilancia

    version = activa["version"]
    cambiada = Revision(
        accion="sin_cambios", detalle=f"la activa dejó de ser la v{version} durante la revisión"
    )
    if vigilancia.fijada_a_mano(activa):
        return _sigue_activa(nombre, version, "activada a mano, no se retira", destinos[0][1])

    for destino, motivo in destinos:
        if destino == vigilancia.BASELINE:
            if not deactivate(nombre, por=por, motivo=motivo, esperada=version):
                return cambiada
            return _revertida(nombre, version, destino, motivo)
        try:
            activar_predictivo(
                nombre, destino, aplicar=True, por=por, motivo=motivo, esperada=version
            )
        except ActivaCambiada:
            return cambiada
        except ActivacionRechazada as exc:
            log.warning("ml_vigilancia_anterior_no_sirve", modelo=nombre, error=str(exc))
            fila = next(v for v in versiones if v["version"] == destino)
            if isinstance(exc, ArtefactoNoResuelto) and _estado_publicado(fila) in (None, "ok"):
                pendiente = f"no se pudo comprobar la v{destino}, se reintenta en la próxima pasada"
                return _sigue_activa(nombre, version, pendiente, motivo)
        else:
            return _revertida(nombre, version, destino, motivo)
    return _sigue_activa(nombre, version, "la que la mejora no se puede servir", destinos[0][1])


def _sigue_activa(nombre: str, version: int, porque: str, motivo: str) -> Revision:
    detalle = f"v{version} {porque}: {motivo}"
    _avisar(f"{nombre} v{version} debería retirarse", detalle, clave=f"{nombre}:sigue")
    return Revision(accion="avisada", detalle=detalle)


def _revertida(nombre: str, desde: int, hasta: int, motivo: str) -> Revision:
    detalle = f"v{desde} retirada, se sirve {_etiqueta(hasta)}: {motivo}"
    _avisar(f"{nombre}: retirada la v{desde}", detalle)
    return Revision(accion="revertida", detalle=detalle)


def _activar(nombre: str, nueva: VersionModelo, activa: VersionModelo | None) -> Revision:
    from scheduler.jobs.ml_predicciones import (
        ActivaCambiada,
        ActivacionRechazada,
        activar_predictivo,
    )

    version = nueva["version"]
    try:
        r = activar_predictivo(
            nombre,
            version,
            aplicar=True,
            por="auto:gate_superado",
            esperada=activa["version"] if activa else 0,
        )
    except ActivaCambiada as exc:
        return Revision(accion="sin_cambios", detalle=str(exc))
    except ActivacionRechazada as exc:
        detalle = f"v{version} pasó su gate y no se pudo activar: {exc}"
        _avisar(f"{nombre} v{version} no se pudo activar", detalle, clave=f"{nombre}:{version}")
        return Revision(accion="avisada", detalle=detalle)
    detalle = f"v{version} (antes: {r['version_anterior']}): {r['promotion_reason']}"
    _avisar(f"{nombre}: activada la v{version}", detalle)
    return Revision(accion="activada", detalle=detalle)


def _avisar(titulo: str, cuerpo: str, *, clave: str | None = None) -> None:
    """Avisa. ``clave`` calla las repeticiones de lo que persiste de un día a otro.

    Siempre ``warn``: con ``info`` el filtro de ``ALERT_MIN_LEVEL`` no lo envía.
    """
    from observability.alerts import COOLDOWN_MONITOR_DIARIO_S, notify

    notify(
        "warn",
        titulo,
        f"{cuerpo}\n\nQué hacer: docs/runbooks/model-rollback.md, «Activar un modelo predictivo».",
        dedup_key=f"ml_vigilancia:{clave}" if clave else None,
        cooldown_s=COOLDOWN_MONITOR_DIARIO_S if clave else None,
    )
