"""Resolución verificada de artefactos de modelo (revisión arquitectura 2026-08).

Cierra dos huecos del subsistema ML:

1. **El registry guardaba el sha256 pero nadie lo verificaba al cargar**
   (ítem P2 del backlog «db/model_registry.py no verifica el sha256»): un
   artefacto sustituido o desactualizado en disco se servía igual.
2. **`data/models/` es efímero en los runners de Actions**: una fila de
   ``model_versions`` puede apuntar a un path que no existe en el runner
   siguiente. Si la fila tiene sha256, el artefacto se **materializa** en la
   caché escribible y se verifica contra el hash registrado antes de servirlo.

Orden de resolución del artefacto ausente (S8.4)
------------------------------------------------
Primero el **almacén de objetos** (``shared/object_store.py``, el mismo bucket
que guarda los binarios de los pliegos, bajo el prefijo ``modelos/``) y sólo
después la **Release de GitHub**. El motivo es concreto: la Release exige un
``GITHUB_TOKEN`` para no chocar con el rate limit anónimo de la API de GitHub
(60 peticiones/hora por IP), y el contenedor de la API en Render no tiene
ninguno — así que el camino de la Release es justo el que falla donde más
falta hace. El bucket no necesita token de GitHub y ya está configurado para
los pliegos.

El **sha256 se verifica igual por los dos caminos**: la verificación vive
después de la materialización y no dentro de ella, precisamente para que no
pueda relajarse en uno solo. Si ninguno de los dos resuelve, se devuelve
``None`` y el llamante cae a su baseline.

En la Release, el asset se busca por el basename del ``path`` registrado en
la de tag fijo ``ml-models``, después en *latest* y después en las más
recientes (``shared.release_assets.locate_release_asset``).

Nombres por contenido (2026-09; ``sap_classifier`` desde 2026-10)
------------------------------------------------------------------
``baja_model``, ``retencion_model`` y ``sap_classifier`` registran
``<stem>-<sha256[:12]>.pkl`` (:func:`content_addressed_path`), no una ruta
fija: el asset de una versión ya no puede sobrescribirse con el de otra, y
subir el de una versión nueva no toca el de la activa. Las filas anteriores,
con nombre fijo, se siguen resolviendo igual, porque la búsqueda es por
``path.name``.

Uso::

    from services.ml.model_artifacts import resolve_active_artifact

    path = resolve_active_artifact("baja_model")   # Path verificado, o None
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Literal, NamedTuple, Protocol

from observability.logging import get_logger

log = get_logger(__name__)

# Repo cuyas Releases publican los artefactos: la de tag fijo
# (``ml-entrenar.yml`` (modelo ``predictivos``), ``ml-entrenar.yml`` (modelo ``sap``)) y *latest* (``ml-entrenar.yml`` (modelo ``tecnologias``)
# y los assets de nombre fijo anteriores, como el ``sap_classifier.pkl`` de mayo
# en ``v1.0.0-models``).
_RELEASE_REPO = "Dkalds/TenderFlow"
_CHUNK = 1 << 20
# Subcarpeta propia dentro del temp: los artefactos se nombran por el basename
# del path registrado (``sap_classifier.pkl``, ``baja_model-3fa9c1d2e4b5.pkl``),
# demasiado genérico para soltarlo en la raíz de un directorio compartido.
_CACHE_SUBDIR = "tenderflow-models"
# Caracteres del sha256 que lleva el nombre de un artefacto
# (``baja_model-3fa9c1d2e4b5.pkl``): 48 bits. Con unas decenas de versiones
# por modelo la probabilidad de colisión es despreciable, y el nombre sigue
# siendo legible en ``gh release view``. Es un nombre, no una verificación:
# el hash completo se coteja contra ``model_versions`` al resolver.
_PREFIJO_SHA256 = 12


def artifact_cache_dir() -> Path:
    """Directorio **escribible** donde materializar artefactos descargados.

    El ``path`` de ``model_versions`` es la ruta del sistema de ficheros de la
    máquina que ENTRENÓ el modelo (un runner de Actions efímero). Descargar ahí
    funciona en otro runner —comparten layout— pero no en el contenedor de la
    API en Render, que no tiene disco propio, no lleva ``data/`` en la imagen y
    puede no poder crear el directorio del path registrado. El resultado era
    que la API no podía obtener **ningún** artefacto y ``/explain`` degradaba a
    503 de forma permanente.

    Se prefiere ``settings.DATA_DIR/models`` —la variable que el proyecto ya usa
    para todo lo que escribe (``DOWNLOADS_DIR``, backups, parquet) y que en
    despliegues gestionados ya apunta sola a un temp escribible— y se cae a
    ``tempfile.gettempdir()`` si ese directorio no se puede crear. No se inventa
    una variable de entorno nueva: la que hace este trabajo ya existe.
    """
    candidatos: list[Path] = []
    try:
        from config import settings

        data_dir = getattr(settings, "DATA_DIR", None)
        if data_dir:
            candidatos.append(Path(str(data_dir)) / "models")
    except Exception:  # pragma: no cover — settings siempre carga en runtime
        log.debug("model_artifact_settings_unavailable", exc_info=True)
    candidatos.append(Path(tempfile.gettempdir()) / _CACHE_SUBDIR)

    for candidato in candidatos:
        try:
            candidato.mkdir(parents=True, exist_ok=True)
        except OSError:
            log.info("model_artifact_cache_dir_no_escribible", dir=str(candidato))
            continue
        return candidato
    # El temp es el último recurso y ya se intentó crear; devolverlo deja que
    # el fallo salga en la escritura, con su ruta en el mensaje.
    return candidatos[-1]


class ModelArtifactError(RuntimeError):
    """Error de resolución de un artefacto de modelo."""


class ModelArtifactMismatch(ModelArtifactError):
    """El sha256 del artefacto en disco no coincide con el registrado."""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _download_release_asset(asset_name: str, dest: Path) -> bool:
    """Descarga ``asset_name`` de la primera Release que lo publique. True si lo logró.

    Se busca por nombre exacto en la Release de tag fijo ``ml-models``, luego
    en *latest* y luego en las más recientes
    (``shared.release_assets.locate_release_asset``). Hasta 2026-09 solo se
    miraba *latest*, y ``release.yml`` crea una *latest* nueva, sin assets de
    modelo, con cada tag ``v*``: publicar una versión de software dejaba al
    scoring sin artefactos hasta el siguiente reentrenamiento.

    El transporte es el de ``shared.release_assets`` —HTTPS con DNS pinning,
    allowlist por salto y sin reenviar el ``Authorization`` al CDN—, el mismo
    que usan los clasificadores de ``scraper/``. Hasta 2026-09-18 aquí convivía
    un ``requests.get(browser_download_url)`` a pelo que seguía redirects sin
    validar el destino: dos implementaciones del mismo salto con controles
    distintos es como se cuelan las regresiones asimétricas.

    La verificación del sha256 contra ``model_versions`` NO vive aquí: la hace
    :func:`resolve_active_artifact` después de materializar, sea cual sea el
    camino —y la Release— que haya funcionado. Nunca lanza:
    ``shared.release_assets`` ya convierte cualquier fallo de red en
    ``None``/``False`` y borra el parcial.
    """
    from shared.release_assets import (
        ML_MODELS_RELEASE_TAG,
        download_asset,
        locate_release_asset,
    )

    token = os.environ.get("GITHUB_TOKEN", "")
    localizado = locate_release_asset(
        _RELEASE_REPO, asset_name, token=token, tag_fijo=ML_MODELS_RELEASE_TAG
    )
    if localizado is None:
        log.warning("model_artifact_asset_not_in_release", asset=asset_name)
        return False
    if not download_asset(_RELEASE_REPO, localizado.asset_id, dest, token=token):
        log.warning("model_artifact_download_failed", asset=asset_name)
        return False
    log.info(
        "model_artifact_downloaded",
        asset=asset_name,
        dest=str(dest),
        release=localizado.release.get("tag_name"),
    )
    return True


def _download_bucket_asset(asset_name: str, dest: Path) -> bool:
    """Materializa ``asset_name`` desde el almacén de objetos. True si lo logró.

    Es el primer camino que se intenta (S8.4): no necesita ``GITHUB_TOKEN`` y
    por eso funciona en el contenedor de la API, que es donde el camino de la
    Release se queda sin cuota. Devuelve ``False`` —nunca lanza— cuando no hay
    almacén, no está el objeto o falla la lectura: el llamante sigue a la
    Release.
    """
    try:
        from shared.object_store import get_object_store, model_artifact_key

        clave = model_artifact_key(asset_name)
        if clave is None:
            return False
        almacen = get_object_store()
        if not almacen.enabled:
            return False
        datos = almacen.get(clave)
    except Exception as exc:
        log.warning("model_artifact_bucket_failed", asset=asset_name, error=str(exc))
        return False
    if datos is None:
        log.info("model_artifact_no_en_bucket", asset=asset_name)
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(datos)
    log.info("model_artifact_downloaded_from_bucket", asset=asset_name, dest=str(dest))
    return True


def _materializar_artefacto(asset_name: str, dest: Path) -> bool:
    """Bucket primero, Release de GitHub después. ``True`` si ``dest`` existe ya.

    El sha256 NO se comprueba aquí a propósito: lo hace el llamante, una sola
    vez, sea cual sea el camino que haya funcionado. Con la verificación
    duplicada dentro de cada camino, añadir un tercero mañana significaría
    poder olvidarla.
    """
    return _download_bucket_asset(asset_name, dest) or _download_release_asset(asset_name, dest)


def content_addressed_path(path: Path, sha256: str) -> Path:
    """``<stem>-<sha256[:12]><suffix>`` en el directorio de ``path``.

    Es el nombre con el que se registra y se publica una versión. Idempotente:
    un ``path`` que ya lleva su prefijo se devuelve tal cual, así que aplicarlo
    dos veces no encadena sufijos.
    """
    sufijo = f"-{sha256[:_PREFIJO_SHA256]}"
    if path.stem.endswith(sufijo):
        return path
    return path.with_name(f"{path.stem}{sufijo}{path.suffix}")


def rename_to_content_address(path: Path) -> tuple[Path, str]:
    """Renombra un artefacto recién guardado a ``<stem>-<sha256[:12]><suffix>``.

    Devuelve ``(ruta_nueva, sha256)``. La ruta es la que se registra en
    ``model_versions`` y la que ``ml-entrenar.yml`` (modelo ``predictivos``) sube a la Release.

    Con la ruta fija (``data/models/baja_model.pkl``) todas las versiones
    compartían nombre de asset, y ``gh release upload --clobber`` hacía que el
    reentrenamiento mensual —que registra vN+1 SIN activarla— pisara el asset
    de la vN activa. El runner siguiente de ``ml-scoring`` bajaba vN+1 para
    una fila vN, el sha256 no cuadraba y :class:`ModelArtifactMismatch` tumbaba
    el scoring cada día hasta que alguien activara la nueva. Con el hash en el
    nombre, un asset ya no cambia de contenido: ``--clobber`` solo puede
    reescribir los mismos bytes.

    El ``.sha256`` que dejó ``save()`` junto al nombre viejo se borra
    —describiría un fichero que ya no está ahí— y se escribe el del nombre
    nuevo con el hash recién calculado. Idempotente: un ``path`` que ya lleva
    su prefijo no se vuelve a sufijar.
    """
    from shared.model_integrity import write_checksum

    sha256 = _sha256(path)
    destino = content_addressed_path(path, sha256)
    if destino != path:
        path.replace(destino)
        path.with_suffix(".sha256").unlink(missing_ok=True)
    write_checksum(destino, sha256)
    log.info("model_artifact_content_addressed", path=str(destino), sha256=sha256)
    return destino, sha256


def resolve_active_artifact(name: str) -> Path | None:
    """Path del artefacto de la versión activa de ``name``, verificado por sha256.

    - Fichero presente + sha256 registrado → se verifica; discrepancia lanza
      :class:`ModelArtifactMismatch` (un artefacto equivocado sirviendo
      predicciones es peor que no servirlas).
    - Fichero ausente + sha256 registrado → se busca en la caché local
      (:func:`artifact_cache_dir`) y, si no está o no cuadra, se materializa
      **en esa caché** desde el almacén de objetos y, si ahí no está, desde las
      Releases de GitHub (tag fijo, *latest*, recientes). Se verifica igual
      venga de donde venga.
    - Sin versión activa, o irresoluble sin hash → ``None`` (el caller decide
      su fallback — p. ej. el baseline histórico).

    Es el **único** resolvedor de ``model_versions`` del proyecto: hasta 2026-09
    coexistía con el de ``api/model_cache.py``, que llamaba a
    ``SAPClassifier.load()`` sobre una ruta local inexistente en Render y hacía
    que ``POST /models/{name}/activate/{version}`` invalidase una caché que
    recargaba el mismo fichero ausente — el runbook de rollback no cambiaba lo
    que servía la API.
    """
    from db.model_registry import get_active

    activa = get_active(name)
    if not activa:
        return None
    return _resolver_fila(name, activa)


def resolve_version_artifact(name: str, version: int) -> Path | None:
    """Lo mismo que :func:`resolve_active_artifact` para una versión concreta.

    La usa el modo sombra (``services.ml.scoring``), que puntúa un candidato
    registrado sin activar. Mismas garantías: sha256 verificado venga de donde
    venga el fichero, ``None`` si no se puede resolver.
    """
    from db.model_registry import list_versions

    fila = next((v for v in list_versions(name) if int(v["version"]) == version), None)
    return _resolver_fila(name, fila) if fila else None


def _resolver_fila(name: str, activa: Mapping[str, object]) -> Path | None:
    """Resuelve y verifica el artefacto de una fila de ``model_versions``."""
    path = Path(str(activa["path"]))
    expected = str(activa.get("sha256") or "")

    if path.exists():
        if not expected:
            log.warning("model_artifact_sin_sha256_registrado", model=name, path=str(path))
            return path
        actual = _sha256(path)
        if actual != expected:
            log.error(
                "model_artifact_sha256_mismatch",
                model=name,
                path=str(path),
                expected=expected,
                actual=actual,
            )
            raise ModelArtifactMismatch(
                f"El artefacto de '{name}' en {path} no coincide con el sha256 registrado"
            )
        _ensure_sidecar_checksum(path, actual)
        return path

    # El fichero no está donde dice el registro. Antes de bajarlo otra vez, la
    # caché local escribible: es el mismo asset y su sha256 lo dice.
    local = artifact_cache_dir() / path.name
    if local.exists():
        actual = _sha256(local)
        if expected and actual == expected:
            _ensure_sidecar_checksum(local, actual)
            return local
        # Quedó de una versión anterior: se borra en vez de servirla. Un
        # artefacto viejo sirviendo predicciones bajo el número de versión
        # nuevo es exactamente lo que este módulo existe para impedir.
        log.info("model_artifact_cache_obsoleta", model=name, path=str(local))
        local.unlink(missing_ok=True)
        # Y con él su checksum co-ubicado, que describía el fichero que se
        # acaba de borrar. Una entrada de caché se reutiliza entre versiones
        # cuando comparten basename: `tech_classifier.pkl` (nombre fijo
        # publicado) y las filas de `sap_classifier`/`baja_model`/
        # `retencion_model` anteriores a los nombres por contenido
        # (`content_addressed_path`), registradas con la ruta fija de
        # `_MODEL_PATH`. Dejar el `.sha256`
        # viejo junto al `.pkl` nuevo hacía que `verify_model_integrity`
        # abortase la carga con «integridad comprometida» en ENV=prod — es
        # decir, activar una versión rompía el servicio en vez de cambiarlo,
        # justo lo que S3.2 vino a arreglar.
        local.with_suffix(".sha256").unlink(missing_ok=True)

    if not expected:
        log.warning("model_artifact_missing_sin_sha256", model=name, path=str(path))
        return None

    if not _materializar_artefacto(path.name, local):
        log.warning("model_artifact_unresolvable", model=name, path=str(path))
        return None
    actual = _sha256(local)
    if actual != expected:
        log.error(
            "model_artifact_sha256_mismatch_post_download",
            model=name,
            expected=expected,
            actual=actual,
        )
        raise ModelArtifactMismatch(
            f"El asset descargado para '{name}' no coincide con el sha256 registrado"
        )
    # `sobrescribir`: el fichero lo acaba de escribir esta función, y su hash
    # se acaba de cotejar contra `model_versions`. Cualquier `.sha256` que
    # hubiera en la caché describe a un artefacto que ya no está ahí (en un
    # checkout `artifact_cache_dir()` ES `data/models/`, donde
    # `services/ml/promotion.py::_escribir_checksum` deja el suyo al publicar).
    _ensure_sidecar_checksum(local, actual, sobrescribir=True)
    return local


def _ensure_sidecar_checksum(
    path: Path, verified_sha256: str, *, sobrescribir: bool = False
) -> None:
    """Escribe ``<path>.sha256`` si falta, con el hash ya verificado.

    ``shared.model_integrity.verify_model_integrity`` —el paso previo a
    ``joblib.load``— **rechaza la carga en ``ENV=prod``** cuando no hay ni pin
    out-of-band ni checksum co-ubicado. El asset de la Release se descarga
    solo (``_download_release_asset`` pide ``path.name``), así que sin esto
    resolver un artefacto en un runner efímero cambiaría el fallback silencioso
    a baseline por un ``RuntimeError`` a mitad del batch.

    El hash que se persiste es el que acaba de cotejarse contra
    ``model_versions``, no uno leído del propio release: es la misma fuente
    out-of-band que el pin ``ML_*_SHA256``, no una verificación circular.

    Args:
        path: artefacto ya verificado junto al que va el checksum.
        verified_sha256: hash cotejado contra ``model_versions``.
        sobrescribir: pisa un sidecar existente. Solo lo activa el camino que
            **acaba de materializar** ``path`` en la caché escribible, donde el
            sidecar previo describe a un artefacto que ya no existe. Por
            defecto es ``False``: sobre un fichero que puso otro (el ``path``
            del registro, publicado por ``promotion``), una discrepancia entre
            sidecar y artefacto es un hallazgo que le toca destapar a
            ``verify_model_integrity``, no algo que taparle aquí.
    """
    sidecar = path.with_suffix(".sha256")
    if sidecar.exists() and not sobrescribir:
        return
    from shared.model_integrity import write_checksum

    write_checksum(path, verified_sha256)
    log.info("model_artifact_sidecar_written", path=str(sidecar))


#: Qué dice la Release sobre el artefacto de una versión registrada.
#:
#: ``ok``            el asset publicado tiene el sha256 registrado.
#: ``divergente``    hay un asset con ese nombre y **otro** contenido: quien
#:                   resuelva la versión lo bajará y morirá en
#:                   :class:`ModelArtifactMismatch`.
#: ``sin_publicar``  ninguna Release publica un asset con ese nombre.
#: ``sin_digest``    el asset está, pero la Release no trae su hash.
#: ``sin_sha256``    la fila no registró hash: no hay nada que comparar.
EstadoPublicacion = Literal["ok", "divergente", "sin_publicar", "sin_digest", "sin_sha256"]


class ArtefactoPublicado(NamedTuple):
    """Resultado de cotejar una fila de ``model_versions`` con las Releases."""

    estado: EstadoPublicacion
    asset: str
    registrado: str
    publicado: str | None
    release: str | None


def fetch_model_releases() -> list[dict[str, Any]]:
    """Las Releases donde :func:`resolve_active_artifact` buscaría un artefacto.

    Mismo repositorio, mismo tag fijo y mismo orden que
    :func:`_download_release_asset`, pero leídas una sola vez: sirven para
    cotejar varias versiones sin repetir las peticiones. Lista vacía si la API
    de GitHub no respondió — no significa que no haya Releases.
    """
    from shared.release_assets import ML_MODELS_RELEASE_TAG, iter_candidate_releases

    token = os.environ.get("GITHUB_TOKEN", "")
    return list(iter_candidate_releases(_RELEASE_REPO, token=token, tag_fijo=ML_MODELS_RELEASE_TAG))


def check_published_artifact(
    version: Mapping[str, Any], releases: Iterable[dict[str, Any]]
) -> ArtefactoPublicado:
    """Coteja una fila de ``model_versions`` con lo que publican ``releases``.

    Responde, sin descargar nada, a la pregunta que
    :func:`resolve_active_artifact` contesta bajando el fichero: ¿el asset que
    otro proceso encontraría por ``Path(path).name`` tiene el sha256
    registrado? El hash publicado sale de la metadata de la Release
    (``shared.release_assets.published_sha256``).

    Solo mira las Releases. El almacén de objetos, que el resolvedor consulta
    antes, queda fuera: hoy nadie publica modelos ahí (el escritor,
    ``publish_artifact_to_bucket``, se retiró sin llamadores). El día que
    alguien los suba, una versión publicada solo en el bucket saldría aquí
    como ``sin_publicar`` y esta función tendrá que mirarlo también.
    """
    from shared.release_assets import find_asset_in_releases, published_sha256

    asset = Path(str(version.get("path") or "")).name
    registrado = str(version.get("sha256") or "").strip().lower()
    if not registrado:
        return ArtefactoPublicado("sin_sha256", asset, registrado, None, None)
    localizado = find_asset_in_releases(releases, asset)
    if localizado is None:
        return ArtefactoPublicado("sin_publicar", asset, registrado, None, None)
    tag = localizado.release.get("tag_name")
    release = str(tag) if tag else None
    publicado = published_sha256(localizado.release, localizado.asset_id)
    if publicado is None:
        return ArtefactoPublicado("sin_digest", asset, registrado, None, release)
    estado: EstadoPublicacion = "ok" if publicado == registrado else "divergente"
    return ArtefactoPublicado(estado, asset, registrado, publicado, release)


def resolve_servable_artifact(name: str, fallback: Path) -> Path | None:
    """Artefacto servible de ``name``, o ``None`` si no hay ninguno.

    Prefiere el de la versión activa del registro -- descargándolo de la
    Release si este runner no lo tiene, y verificando su sha256 -- y cae al
    artefacto local de ``fallback`` cuando no hay versión activa registrada.

    Existe porque los clasificadores de ``scraper/`` decidían si había modelo
    con un ``Path.exists()`` sobre ``data/models/*.pkl``, que está en
    ``.gitignore`` y no viene en el checkout: en un runner efímero eso es
    **siempre** False, así que ``precompute_ml_proba`` y
    ``precompute_ml_tecnologias`` salían en ``no_model`` por construcción,
    pasada tras pasada, con el artefacto publicado en la Release y nadie
    bajándolo. El canal ya existía (``resolve_active_artifact``) pero solo
    estaba cableado en ``services/ml/scoring.py``.

    Un ``ModelArtifactMismatch`` se propaga, igual que en el camino de
    scoring: servir el artefacto equivocado es peor que no servir ninguno. Un
    fallo **leyendo** el registro (BD caída, proceso sin ``DATABASE_URL``) no
    es lo mismo y no debe dejar sin modelo a quien tiene uno local: se avisa y
    se cae al fallback, que es el criterio que ya aplica
    ``services/ml/sap_classifier.py::load`` con su ``registry_lookup_failed``.
    """
    try:
        artefacto = resolve_active_artifact(name)
    except ModelArtifactMismatch:
        raise
    except Exception as exc:
        log.warning("model_artifact_registry_lookup_failed", model=name, error=str(exc))
        artefacto = None
    if artefacto is not None:
        return artefacto
    if fallback.exists():
        log.info("model_artifact_fallback_local", model=name, path=str(fallback))
        return fallback
    log.warning("model_artifact_sin_artefacto_servible", model=name, fallback=str(fallback))
    return None


class _LoggerDescarga(Protocol):
    """Superficie mínima de structlog usada al registrar la descarga de un asset."""

    def info(self, event: str, **kw: object) -> object: ...
    def warning(self, event: str, **kw: object) -> object: ...
    def error(self, event: str, **kw: object) -> object: ...


def ensure_release_asset_downloaded(
    target: Path,
    *,
    repo: str,
    asset_name: str,
    pinned_sha256: str,
    pin_setting_name: str,
    log_prefix: str,
    logger: _LoggerDescarga | None = None,
) -> bool:
    """Descarga un asset de nombre fijo de la Release con verificación de pin y sidecar.

    Mecánica compartida por ``SAPClassifier.ensure_downloaded`` y
    ``TechnologyClassifier.ensure_downloaded``:

    1. Si ``target`` ya existe en disco, devuelve ``True`` sin tocar la red.
    2. Localiza ``asset_name`` (tag fijo ``ml-models``, *latest* y recientes) y
       lo descarga a ``target`` vía ``shared.release_assets``.
    3. Si ``pinned_sha256`` está fijado, comprueba el sha256 y borra el fichero
       en caso de discrepancia.
    4. Baja el sidecar ``.sha256`` co-ubicado y avisa si falta el pin fuera de
       banda o ambos controles.

    Cada clasificador conserva su propia política de registro (``resolve_artifact``
    / ``load``), su prefijo de log y su pin de configuración.
    """
    from shared.release_assets import (
        ML_MODELS_RELEASE_TAG,
        download_asset,
        download_checksum_sidecar,
        locate_release_asset,
    )

    evento: _LoggerDescarga = log if logger is None else logger
    if target.exists():
        evento.info(f"{log_prefix}.model_already_local", path=str(target))
        return True

    github_token = os.environ.get("GITHUB_TOKEN", "")
    localizado = locate_release_asset(
        repo, asset_name, token=github_token, tag_fijo=ML_MODELS_RELEASE_TAG
    )
    if localizado is None:
        return False
    release, asset_id = localizado.release, localizado.asset_id

    evento.info(
        f"{log_prefix}.downloading_model",
        asset_id=asset_id,
        release=release.get("tag_name"),
        dest=str(target),
    )
    if not download_asset(repo, asset_id, target, token=github_token):
        return False

    pinned = pinned_sha256.strip().lower()
    if pinned:
        actual = _sha256(target).lower()
        if actual != pinned:
            evento.error(
                f"{log_prefix}.download_hash_mismatch",
                expected=pinned[:16],
                got=actual[:16],
            )
            target.unlink(missing_ok=True)
            return False

    con_sidecar = download_checksum_sidecar(repo, release, target, token=github_token)
    if not pinned and not con_sidecar:
        evento.warning(
            f"{log_prefix}.sin_verificacion_de_integridad",
            path=str(target),
            hint=(
                f"la Release no trae el .sha256 del artefacto y {pin_setting_name} "
                "está vacío; con ENV=prod load() rechazará este fichero"
            ),
        )
    elif not pinned:
        evento.warning(
            f"{log_prefix}.verificacion_circular",
            path=str(target),
            hint=(
                f"{pin_setting_name} está vacío: el .pkl y su .sha256 salen de la misma "
                "Release, así que quien la controle sustituye los dos. Fija el pin fuera de ella"
            ),
        )
    evento.info(f"{log_prefix}.model_downloaded", path=str(target))
    return True
