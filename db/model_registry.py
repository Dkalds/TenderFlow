"""Model registry for ML lifecycle (C2).

Persiste metadata de versiones de modelos entrenados en la tabla
``model_versions``. Permite:

* Registrar nuevas versiones (al re-entrenar)
* Marcar la versión activa (la que usan los predictores)
* Listar histórico para A/B testing y auditoría
* Revertir a versiones previas si una nueva degrada métricas

Ejemplo::

    from db.model_registry import register_version, get_active

    register_version(
        name="sap_classifier",
        path="data/models/sap_classifier_v3.pkl",
        sha256="abc...",
        metrics={"accuracy": 0.92, "f1": 0.88},
        n_samples=1500,
        n_feedbacks=120,
        activate=True,
    )

    active = get_active("sap_classifier")  # → dict con path, version, etc.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, TypedDict, cast

from db.database import connect, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.feedback import FUENTES_HUMANAS
from observability.logging import get_logger

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

log = get_logger(__name__)


class VersionModelo(TypedDict):
    """Una fila de ``model_versions`` con ``metrics_json`` ya parseado."""

    id: int
    name: str
    version: int
    path: str
    sha256: str
    #: El JSON de métricas tal cual lo escribió el entrenamiento; cada modelo
    #: guarda las suyas.
    metrics: dict[str, Any]
    trained_at: str
    trained_on_n_samples: int | None
    trained_on_n_feedbacks: int | None
    is_active: int
    notes: str | None


class VersionActiva(TypedDict):
    """La versión activa de un modelo, sin métricas (:func:`list_active`)."""

    name: str
    version: int
    path: str
    sha256: str
    trained_at: str
    notes: str | None


def _version(fila: dict[str, Any]) -> VersionModelo:
    """La fila de ``model_versions`` con ``metrics_json`` parseado."""
    return VersionModelo(
        id=fila["id"],
        name=fila["name"],
        version=fila["version"],
        path=fila["path"],
        sha256=fila["sha256"],
        metrics=json.loads(fila.get("metrics_json") or "{}"),
        trained_at=fila["trained_at"],
        trained_on_n_samples=fila["trained_on_n_samples"],
        trained_on_n_feedbacks=fila["trained_on_n_feedbacks"],
        is_active=fila["is_active"],
        notes=fila["notes"],
    )


# Una sola definición de "la versión que toca": ``next_version`` la prevé y
# ``register_version`` la asigna, y las dos tienen que contar igual.
_SQL_NEXT_VERSION = "SELECT COALESCE(MAX(version), 0) + 1 FROM model_versions WHERE name = %s"


def next_version(name: str) -> int:
    """Versión que ``register_version`` asignaría ahora mismo al modelo ``name``.

    Es el máximo de TODAS las filas más uno, no la versión activa más uno: con
    versiones registradas y ninguna activa, o con la activa por detrás del
    máximo tras un ``activate_version``, las dos cuentas divergen. Quien
    necesita el número antes de registrar (para nombrar el artefacto
    versionado) lo pide aquí.

    Es una previsión, no una reserva: si otro proceso registra entre medias,
    manda lo que devuelva ``register_version``.
    """
    with connect() as c:
        row = c.execute(_SQL_NEXT_VERSION, (name,)).fetchone()
    return int(row[0])


def register_version(
    *,
    name: str,
    path: str,
    sha256: str,
    metrics: dict[str, Any] | None = None,
    n_samples: int | None = None,
    n_feedbacks: int | None = None,
    notes: str | None = None,
    activate: bool = False,
) -> int:
    """Registra una nueva versión del modelo.

    Si ``activate=True``, desactiva las anteriores y deja esta como is_active=1.
    Devuelve el ``version`` asignado (auto-incremento por ``name``).
    """
    with connect() as c:
        row = c.execute(_SQL_NEXT_VERSION, (name,)).fetchone()
        version = int(row[0])

        c.execute(
            "INSERT INTO model_versions "
            "(name, version, path, sha256, metrics_json, trained_at, "
            " trained_on_n_samples, trained_on_n_feedbacks, is_active, notes) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                name,
                version,
                path,
                sha256,
                json.dumps(metrics or {}, ensure_ascii=False),
                now_utc_iso(),
                n_samples,
                n_feedbacks,
                1 if activate else 0,
                notes,
            ),
        )

        if activate:
            c.execute(
                "UPDATE model_versions SET is_active = 0 WHERE name = %s AND version != %s",
                (name, version),
            )

    log.info(
        "model_registered",
        name=name,
        version=version,
        active=activate,
        n_samples=n_samples,
        n_feedbacks=n_feedbacks,
    )
    return version


def get_active(name: str) -> VersionModelo | None:
    """Devuelve la versión activa del modelo ``name`` o None si no hay."""
    with connect() as c:
        cur = c.execute(
            "SELECT id, name, version, path, sha256, metrics_json, trained_at, "
            "trained_on_n_samples, trained_on_n_feedbacks, is_active, notes "
            "FROM model_versions WHERE name = %s AND is_active = 1 "
            "ORDER BY version DESC LIMIT 1",
            (name,),
        )
        filas = rows_to_dicts(cur)
    return _version(filas[0]) if filas else None


def list_active() -> list[VersionActiva]:
    """Versión activa de **cada** modelo registrado (una fila por ``name``).

    Es lo que recorre ``scheduler/jobs/model_artifacts_canary.py`` para cotejar
    lo registrado con lo publicado. Si un modelo tuviera dos filas activas se
    devuelve la de mayor versión, que es la que resuelve :func:`get_active`.
    """
    with connect() as c:
        cur = c.execute(
            "SELECT DISTINCT ON (name) name, version, path, sha256, trained_at, notes "
            "FROM model_versions WHERE is_active = 1 "
            "ORDER BY name, version DESC"
        )
        return typed_rows(VersionActiva, rows_to_dicts(cur))


def list_versions(name: str, *, limit: int = 50) -> list[VersionModelo]:
    """Lista las últimas ``limit`` versiones del modelo ``name``."""
    with connect() as c:
        cur = c.execute(
            "SELECT id, name, version, path, sha256, metrics_json, trained_at, "
            "trained_on_n_samples, trained_on_n_feedbacks, is_active, notes "
            "FROM model_versions WHERE name = %s "
            "ORDER BY version DESC LIMIT %s",
            (name, limit),
        )
        filas = rows_to_dicts(cur)
    return [_version(fila) for fila in filas]


class CambioDeEstado(TypedDict):
    """Un apunte de ``metrics["activaciones"]``: quién cambió la versión y por qué."""

    en: str
    #: ``activada``, ``sustituida`` (por una más nueva) o ``retirada`` (se volvió
    #: a una anterior, o al baseline).
    accion: str
    #: ``manual`` o ``auto:<regla>``. Sin el id de la persona: las métricas las lee
    #: cualquier usuario por la API. Quién fue está en ``audit_log``.
    por: str
    motivo: str


def historial(version: VersionModelo) -> list[CambioDeEstado]:
    """Cambios de estado anotados en la versión, del más antiguo al más reciente.

    Solo hay desde 2026-12-26, y solo de lo hecho por :func:`activate_version` y
    :func:`deactivate`: un ``UPDATE`` a mano no deja rastro.
    """
    return list(version["metrics"].get("activaciones") or [])


def _leer_para_anotar(
    c: _PgConnAdapter, name: str, *, version: int | None = None
) -> list[tuple[int, int, dict[str, object]]]:
    """``(version, is_active, métricas)`` de la activa y de ``version``, bloqueadas."""
    cur = c.execute(
        "SELECT version, is_active, metrics_json FROM model_versions "
        "WHERE name = %s AND (is_active = 1 OR version = %s) ORDER BY version FOR UPDATE",
        (name, version),
    )
    return [(int(v), int(a), json.loads(m or "{}")) for v, a, m in cur.fetchall()]


def _guardar_metricas(
    c: _PgConnAdapter, name: str, version: int, metricas: dict[str, object]
) -> None:
    c.execute(
        "UPDATE model_versions SET metrics_json = %s WHERE name = %s AND version = %s",
        (json.dumps(metricas, ensure_ascii=False), name, version),
    )


def _anotar_cambio(
    c: _PgConnAdapter,
    name: str,
    version: int,
    metricas: dict[str, object],
    *,
    accion: str,
    por: str,
    motivo: str,
) -> None:
    previos = cast("list[CambioDeEstado]", metricas.get("activaciones") or [])
    apunte = CambioDeEstado(en=now_utc_iso(), accion=accion, por=por, motivo=motivo)
    _guardar_metricas(c, name, version, {**metricas, "activaciones": [*previos, apunte]})


def _cambio_entretanto(
    filas: list[tuple[int, int, dict[str, object]]], esperada: int | None
) -> bool:
    """¿La versión activa ya no es ``esperada``? (0, ninguna; ``None``, da igual)."""
    return esperada is not None and [v for v, a, _ in filas if a] != (
        [esperada] if esperada else []
    )


def activate_version(
    name: str,
    version: int,
    *,
    por: str = "manual",
    motivo: str = "",
    esperada: int | None = None,
) -> bool:
    """Activa la versión ``version`` del modelo ``name`` (rollback / A/B switch).

    Anota ``por`` y ``motivo`` en la versión que entra y en la que sale
    (:func:`historial`). La que sale queda ``retirada`` si se vuelve a una
    anterior: lo que decide aquí una persona tampoco lo deshace la revisión
    automática (``scheduler.jobs.ml_vigilancia``).

    Con ``esperada`` solo cambia algo si esa sigue siendo la versión activa
    (0, ninguna): quien decidió mirando la activa no pisa un cambio posterior.

    Devuelve True si la versión existía y se activó.
    """
    with connect() as c:
        filas = _leer_para_anotar(c, name, version=version)
        if version not in {v for v, _, _ in filas} or _cambio_entretanto(filas, esperada):
            return False
        c.execute(
            "UPDATE model_versions SET is_active = "
            "CASE WHEN version = %s THEN 1 ELSE 0 END WHERE name = %s",
            (version, name),
        )
        for v, activa, metricas in filas:
            if v == version and activa:
                continue
            accion = "activada" if v == version else "retirada" if v > version else "sustituida"
            _anotar_cambio(c, name, v, metricas, accion=accion, por=por, motivo=motivo)
    log.info("model_activated", name=name, version=version, por=por, motivo=motivo)
    return True


def anotar_vigilancia(name: str, version: int, medida: Mapping[str, object]) -> None:
    """Guarda en ``metrics["vigilancia"]`` la última medición de la versión en producción."""
    with connect() as c:
        for v, _, metricas in _leer_para_anotar(c, name, version=version):
            if v == version:
                _guardar_metricas(c, name, v, {**metricas, "vigilancia": medida})


def deactivate(
    name: str, *, por: str = "manual", motivo: str = "", esperada: int | None = None
) -> int:
    """Deja el modelo ``name`` **sin** versión activa. Devuelve las filas tocadas.

    Sin versión activa cada consumidor cae a su alternativa documentada (el
    baseline histórico en los predictivos; el artefacto de nombre fijo de la
    Release en los clasificadores). Es la salida cuando la versión activa no
    tiene un artefacto que nadie pueda bajar y tampoco hay otra versión
    publicada a la que volver con :func:`activate_version`; ver
    ``docs/runbooks/model-rollback.md``. Las filas se conservan, y la que
    estaba activa queda ``retirada`` (:func:`historial`). ``esperada``, como en
    :func:`activate_version`.
    """
    with connect() as c:
        filas = _leer_para_anotar(c, name)
        if _cambio_entretanto(filas, esperada):
            return 0
        for v, _, metricas in filas:
            _anotar_cambio(c, name, v, metricas, accion="retirada", por=por, motivo=motivo)
        cur = c.execute(
            "UPDATE model_versions SET is_active = 0 WHERE name = %s AND is_active = 1",
            (name,),
        )
        desactivadas = int(cur.rowcount or 0)
    log.info("model_deactivated", name=name, versions=desactivadas, por=por, motivo=motivo)
    return desactivadas


def active_model_summary(name: str = "sap_classifier") -> dict[str, Any]:
    """Resumen del modelo activo para el panel de active learning.

    Compone la versión activa, las etiquetas acumuladas desde su entrenamiento y
    el histórico reciente de métricas (para ver la tendencia). Todo desde la BD;
    **no carga el modelo ML**, así que es barato y seguro de exponer. Cierra el
    bucle: el etiquetado deja de sentirse gratis porque se ve su impacto.
    """
    active = get_active(name)
    history = [
        {"version": h["version"], "trained_at": h["trained_at"], "metrics": h["metrics"]}
        for h in list_versions(name, limit=10)
    ]
    return {
        "name": name,
        "active": active,
        "feedbacks_since_train": feedbacks_since_last_train(name),
        "history": history,
    }


def feedbacks_since_last_train(
    name: str = "sap_classifier", *, desde_ultimo_registro: bool = False
) -> int:
    """Cuenta filas de feedback **humano** desde el ``trained_at`` de la versión
    activa.

    Si no hay versión activa, devuelve el total. Usado por C1 (active learning)
    para decidir si toca reentrenar.

    Con ``desde_ultimo_registro`` la referencia es la última versión
    **registrada**, esté activa o no. Es la pregunta que decide un
    reentrenamiento: «¿hay etiquetas que el último entrenamiento no vio?». Un
    candidato que el gate rechazó ya gastó esas etiquetas; contando desde la
    activa, el umbral seguiría superado y se relanzaría cada semana el mismo
    entrenamiento para recibir el mismo rechazo. El panel de active learning
    sigue leyendo la cuenta desde la activa, que es la que explica el modelo
    que se sirve.

    Solo ``source`` en :data:`db.repositories.feedback.FUENTES_HUMANAS`
    (``human``, histórico, y ``revision_ti`` desde el plan de clasificación en
    tres niveles): el entrenamiento ignora el feedback automático (ver
    ``db.repositories.ml_dataset.feedback_humano_es_ti``), así que
    contarlo aquí dispararía reentrenamientos con dataset idéntico -- un lote
    de etiquetado por LLM supera el umbral de 50 sin aportar una sola etiqueta
    nueva al modelo.
    """
    referencia: VersionModelo | None
    if desde_ultimo_registro:
        ultimas = list_versions(name, limit=1)
        referencia = ultimas[0] if ultimas else None
    else:
        referencia = get_active(name)
    fuentes = list(FUENTES_HUMANAS)
    with connect() as c:
        if referencia is None:
            cur = c.execute("SELECT COUNT(*) FROM ml_feedback WHERE source = ANY(%s)", (fuentes,))
        else:
            cur = c.execute(
                "SELECT COUNT(*) FROM ml_feedback WHERE source = ANY(%s) AND created_at > %s",
                (fuentes, referencia["trained_at"]),
            )
        row = cur.fetchone()
    return int(row[0]) if row else 0
