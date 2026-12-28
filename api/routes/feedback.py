"""Ruta /api/v1/feedback — recoge feedback de relevancia de licitaciones."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator

from api.concurrency import run_db, run_ml
from api.identidad import id_vigente
from api.routes.dual_auth import require_admin, require_any_auth
from config.keywords import TECH_CATEGORIAS, TECH_LABEL_TIPO, TECH_LABELS, TipoLabel
from db.audit import log_event
from db.repositories.feedback import FUENTE_REVISION_TI, FeedbackRepository
from db.repositories.licitaciones import LicitacionRepository
from observability.logging import get_logger
from services.ml.senal_clasificador import EstadoSenal, estado_senal_sap
from shared.audit_events import FEEDBACK_SUBMITTED
from shared.dto import SenalClasificadorDTO
from shared.identity import Principal, actor_del_principal

if TYPE_CHECKING:
    from services.ml.tech_classifier import TechnologyClassifier

log = get_logger(__name__)

router = APIRouter(prefix="/feedback", tags=["feedback"])

_repo = FeedbackRepository()
_lic_repo = LicitacionRepository()


def _safe_float(val: object) -> float:
    if not isinstance(val, int | float | str | Decimal):
        return 0.0
    try:
        return float(val)
    except ValueError:
        return 0.0


class FeedbackStats(BaseModel):
    """Conteos agregados de ml_feedback (SUM sobre tabla vacía → None)."""

    total: int
    positivos: int | None
    negativos: int | None
    last_feedback_at: str | None


class ModelHistoryEntry(BaseModel):
    version: str
    trained_at: str | None
    metrics: dict[str, Any] | None


class ModelActiveVersion(BaseModel):
    """La fila activa de ``model_versions`` (``db.model_registry.get_active``)."""

    id: int
    name: str
    version: int
    path: str
    sha256: str
    trained_at: str
    trained_on_n_samples: int | None = None
    trained_on_n_feedbacks: int | None = None
    is_active: int
    notes: str | None = None
    # Las métricas son un JSON libre que escribe cada entrenamiento (pr_auc, f1,
    # umbrales por clase…): el registro no fija sus claves ni sus tipos.
    metrics: dict[str, Any] = Field(default_factory=dict)


class ModelInfoResult(BaseModel):
    """Resumen del modelo activo (registry) para el panel de active learning."""

    name: str
    #: ``None`` si aún no hay versión activa.
    active: ModelActiveVersion | None
    feedbacks_since_train: int
    history: list[ModelHistoryEntry]


class QueueModelBlock(BaseModel):
    """Scores del TechnologyClassifier para un candidato de la cola."""

    tech_scores: dict[str, float]
    tech_predicted: list[str]
    tech_principal: str | None
    tech_max_proba: float
    tech_thresholds: dict[str, float]


class QueueLlmBlock(BaseModel):
    """Propuesta del LLM para un candidato de la cola por desacuerdo."""

    es_ti: bool | None
    confianza_es_ti: float | None
    familias: list[str]
    # True cuando la respuesta vigente del LLM trae `__sin_evidencia__`: afirmó
    # familias sin una cita que se sostenga en el anuncio, y esa respuesta no
    # entrena. La tarjeta no ofrece aceptarla de un clic.
    sin_evidencia: bool = False


class EtiquetaTaxonomia(BaseModel):
    """Una etiqueta de tecnología: su código, su nombre legible y su nivel."""

    codigo: str
    etiqueta: str
    tipo: TipoLabel


class TaxonomiaResult(BaseModel):
    """La taxonomía entera, en el orden de ``config/keywords.py``."""

    etiquetas: list[EtiquetaTaxonomia]


class FeedbackQueueItem(BaseModel):
    """Candidato de etiquetado con contexto y confianza del modelo."""

    id_externo: str
    titulo: str
    descripcion: str
    cpv: str | None
    importe: float | None
    organo: str | None
    ccaa: str | None
    fecha_publicacion: str | None
    url_origen: str | None
    confidence: float
    uncertainty: float
    tecnologia: str | None
    model: QueueModelBlock | None
    # Solo los rellena la estrategia `desacuerdo` (`db/repositories/revision_ti.py`):
    # por qué está el candidato en la cola y qué propone el LLM.
    motivo: str | None = None
    llm: QueueLlmBlock | None = None
    # True cuando el modelo no puntuó la licitación: `confidence`/`uncertainty`
    # llevan entonces un relleno (0.5/0.0) y no un dato. Campo aparte porque
    # volver `confidence` opcional cambiaría su tipo, y eso rompe el contrato.
    sin_confianza: bool = False


class FeedbackQueueResult(BaseModel):
    items: list[FeedbackQueueItem]
    strategy: str
    model_version: str | None
    # D55: si la confianza del `sap_classifier` que llevan las estrategias
    # `desacuerdo` e `uncertainty` es una señal. Mientras no lo sea, esos ítems
    # salen con `sin_confianza` y el relleno 0,5/0,0, y la cola sigue
    # sirviendo para etiquetar.
    senal_clasificador: SenalClasificadorDTO | None = None


def _senal_clasificador() -> EstadoSenal:
    """Estado de la señal del ``sap_classifier`` (D55). Punto de inyección en tests."""
    return estado_senal_sap()


def _senal_dto(estado: EstadoSenal) -> SenalClasificadorDTO:
    return SenalClasificadorDTO(
        validada=estado.validada, motivo=estado.motivo, version=estado.version
    )


def _sin_confianza(item: dict[str, object]) -> None:
    """Sustituye la confianza del ``sap_classifier`` por el relleno declarado."""
    item["confidence"], item["uncertainty"], item["sin_confianza"] = 0.5, 0.0, True


def _build_queue_items(
    candidates: Sequence[Mapping[str, Any]],
    *,
    include_model: bool = True,
    tech_classifier: TechnologyClassifier | None = None,
) -> list[dict[str, Any]]:
    """Construye el payload de la cola con campos contextuales y, opcionalmente,
    el bloque ``model`` con los scores del TechnologyClassifier.

    ``candidates`` viene de ``get_unlabelled_candidates`` o
    ``get_unlabelled_random`` y ya tiene los campos extra (descripcion, cpv,
    importe, organo_contratacion, ccaa, fecha_publicacion, url, tecnologia,
    ml_tecnologias, ml_proba_max, ml_tech_principal).
    """

    if not candidates:
        return []

    tech_batch_results: list[dict[str, Any]] | None = None
    if include_model and tech_classifier is not None:
        try:
            items_for_batch = [
                {
                    "text": f"{c.get('titulo', '')} {c.get('descripcion') or ''}",
                    "cpv": c.get("cpv"),
                    "importe": _safe_float(c.get("importe")),
                }
                for c in candidates
            ]
            tech_batch_results = tech_classifier.predict_batch(items_for_batch)
        except Exception:
            log.warning("tech_classifier_batch_failed", exc_info=True)
            tech_batch_results = None

    results: list[dict[str, Any]] = []
    for i, c in enumerate(candidates):
        model_block: dict[str, Any] | None = None
        if include_model and tech_batch_results and i < len(tech_batch_results):
            t = tech_batch_results[i]
            model_block = {
                "tech_scores": {k: round(v, 3) for k, v in t.get("scores", {}).items()},
                "tech_predicted": t.get("predicted", []),
                "tech_principal": t.get("principal"),
                "tech_max_proba": round(t.get("max_proba", 0.0), 3),
                "tech_thresholds": {k: round(v, 3) for k, v in t.get("thresholds", {}).items()},
            }

        results.append(
            {
                "id_externo": c["id_externo"],
                "titulo": c.get("titulo", ""),
                "descripcion": (c.get("descripcion") or "")[:500],
                "cpv": c.get("cpv"),
                "importe": _safe_float(c.get("importe")) if c.get("importe") is not None else None,
                "organo": c.get("organo_contratacion"),
                "ccaa": c.get("ccaa"),
                "fecha_publicacion": c.get("fecha_publicacion"),
                "url_origen": c.get("url"),
                "confidence": round(
                    _safe_float(
                        c.get("confidence")
                        if c.get("confidence") is not None
                        else c.get("ml_proba_max")
                    ),
                    3,
                ),
                "uncertainty": round(
                    _safe_float(
                        c.get("uncertainty")
                        if c.get("uncertainty") is not None
                        else abs(_safe_float(c.get("ml_proba_max")) - 0.5)
                    ),
                    3,
                ),
                "tecnologia": c.get("tecnologia"),
                "model": model_block,
            }
        )
    return results


def _cargar_tech_classifier() -> TechnologyClassifier | None:
    """Carga el ``TechnologyClassifier`` si hay artefacto; ``None`` si no lo hay o
    no carga, y entonces el bloque ``model`` de la cola sale ``null``.

    Síncrona y de módulo: la ruta la corre en el pool de ML (``run_ml``), y los
    tests la sustituyen para no cargar el artefacto de 11 MB.
    """
    try:
        from services.ml.tech_classifier import TechnologyClassifier

        if TechnologyClassifier.is_available():
            return TechnologyClassifier.load()
        return None
    except Exception as exc:
        log.warning("tech_classifier_unavailable", error=str(exc))
        return None


class FeedbackRequest(BaseModel):
    expediente: str = Field(
        ...,
        min_length=1,
        max_length=100,
        examples=["PRO/2024/12345"],
        description="Identificador externo de la licitación.",
    )
    relevante: bool = Field(
        ...,
        examples=[True],
        description=(
            "True si la licitación es TI. Solo eso: no dice si encaja con un fabricante "
            "ni con un perfil; eso lo dicen tecnologia y tecnologias_secundarias."
        ),
    )
    nota: str = Field(
        default="",
        max_length=500,
        examples=["Encaja con perfil SAP S/4HANA Cloud"],
        description="Nota libre opcional (máx. 500 chars).",
    )
    tecnologia: str | None = Field(
        default=None,
        examples=["SAP"],
        description="Tecnología principal seleccionada por el etiquetador.",
    )
    tecnologias_secundarias: list[str] = Field(
        default_factory=list,
        examples=[["MICROSOFT", "INFOR"]],
        description="Tecnologías secundarias (multi-label).",
    )

    @field_validator("expediente")
    @classmethod
    def sanitize_expediente(cls, v: str) -> str:
        return "".join(ch for ch in v if ch.isprintable()).strip()

    @field_validator("tecnologia")
    @classmethod
    def validate_tecnologia(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v_upper = v.upper().strip()
        if v_upper not in TECH_LABELS:
            raise ValueError(f"tecnologia debe ser una de {TECH_LABELS}, got '{v}'")
        return v_upper

    @field_validator("tecnologias_secundarias")
    @classmethod
    def validate_secundarias(cls, v: list[str]) -> list[str]:
        invalid = [t for t in v if t.upper().strip() not in TECH_LABELS]
        if invalid:
            raise ValueError(
                f"tecnologias_secundarias contiene labels inválidas: {invalid}. "
                f"Permitidas: {TECH_LABELS}"
            )
        return [t.upper().strip() for t in v]


class FeedbackResponse(BaseModel):
    status: str
    expediente: str
    stored_at: str


@router.post(
    "",
    response_model=FeedbackResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        201: {"description": "Feedback almacenado"},
        401: {"description": "API key inválida"},
        422: {"description": "Body inválido"},
    },
)
async def submit_feedback(
    body: FeedbackRequest,
    response: Response,
    ctx: Principal = Depends(require_any_auth),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
) -> FeedbackResponse:
    """Registra el feedback de relevancia de una licitación.

    Si se incluye el header ``Idempotency-Key``, requests repetidas con la
    misma clave devuelven la respuesta original sin insertar duplicados.
    El cache tiene TTL de 24h.
    """
    # Una fila de aquí manda sobre las keywords al entrenar los clasificadores
    # (prioridad humano > LLM > keywords), y esos modelos los comparten todas las
    # organizaciones: solo la escribe un administrador, y la única pantalla que
    # la usa, el etiquetado de `/ops`, ya lo es. Con API key no basta el scope
    # `feedback:write` —cualquier usuario puede acuñarlo con `POST /me/keys`—: el
    # dueño de la clave tiene que ser administrador *ahora* (`owner_is_admin`,
    # sin exigir el scope `admin`, que dejaría fuera a `muestra_etiquetado_ti.py`).
    # (Va en comentario y no en el docstring: el docstring es parte del contrato
    # OpenAPI y moverlo obliga a regenerar `api.d.ts`.)
    if not (ctx.get("is_admin") or ctx.get("owner_is_admin")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo un administrador puede etiquetar licitaciones.",
        )

    # -- Idempotency check --
    if idempotency_key:
        cached = await run_db(_repo.exists_idempotency, idempotency_key)
        if cached is not None:
            log.info("feedback_idempotent_hit", key=idempotency_key[:16])
            return FeedbackResponse(**cached)

    # Un id anterior a una re-key se etiqueta con el id vigente.
    body = body.model_copy(update={"expediente": await id_vigente(body.expediente, response)})
    try:
        stored_at = await run_db(
            _repo.insert,
            expediente=body.expediente,
            relevante=body.relevante,
            nota=body.nota,
            tecnologia=body.tecnologia,
            tecnologias_secundarias=body.tecnologias_secundarias or None,
            user_id=int(ctx["user_id"]),
            # Desde el plan de clasificación en tres niveles (2026-09-27):
            # `relevante` pasa a significar «es TI», no «es SAP». Las filas
            # `source='human'` anteriores se conservan como histórico con su
            # significado viejo; esta ruta ya no las escribe.
            source=FUENTE_REVISION_TI,
        )
    except Exception as exc:
        log.error("feedback_store_error", expediente=body.expediente, error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error al almacenar el feedback.",
        ) from exc

    response_data = FeedbackResponse(
        status="ok",
        expediente=body.expediente,
        stored_at=stored_at,
    )

    # -- Persist idempotency key --
    if idempotency_key:
        await run_db(_repo.store_idempotency, idempotency_key, response_data.model_dump())

    await run_db(
        log_event,
        event_type=FEEDBACK_SUBMITTED,
        actor=actor_del_principal(ctx),
        resource=f"licitacion:{body.expediente}",
        detail={
            "relevante": body.relevante,
            "tecnologia": body.tecnologia,
            "tecnologias_secundarias": body.tecnologias_secundarias,
        },
    )
    log.info(
        "feedback_stored",
        expediente=body.expediente,
        relevante=body.relevante,
        tecnologia=body.tecnologia,
    )
    return response_data


@router.get(
    "/stats",
    summary="Estadísticas de feedback",
    responses={401: {"description": "API key inválida"}},
)
async def feedback_stats(
    _ctx: Principal = Depends(require_any_auth),
) -> FeedbackStats:
    """Devuelve estadísticas agregadas del feedback recogido."""
    return FeedbackStats.model_validate(await run_db(_repo.stats))


@router.get(
    "/model-info",
    summary="Estado del modelo activo (cierre del bucle de active learning)",
    responses={401: {"description": "API key inválida"}},
)
async def feedback_model_info(
    _ctx: Principal = Depends(require_any_auth),
) -> ModelInfoResult:
    """Versión del modelo activo, etiquetas desde el último reentreno y tendencia
    de métricas — para que el etiquetado muestre su impacto, no se sienta gratis.

    Todo proviene del model registry (BD); no carga el modelo ML.
    """
    from db.model_registry import active_model_summary

    resumen = await run_db(active_model_summary)
    # El registry guarda la versión como entero y el contrato la publica como texto:
    # sin convertirla, cualquier versión registrada hacía fallar la validación (400).
    resumen["history"] = [{**h, "version": str(h["version"])} for h in resumen["history"]]
    return ModelInfoResult(**resumen)


@router.get(
    "/taxonomia",
    summary="Taxonomía de tecnologías para el formulario de revisión",
    responses={401: {"description": "API key inválida"}},
)
async def feedback_taxonomia(
    _ctx: Principal = Depends(require_any_auth),
) -> TaxonomiaResult:
    """Todas las etiquetas que acepta ``POST /feedback`` en ``tecnologia`` y
    ``tecnologias_secundarias``, con su nombre legible y su nivel: ``categoria``
    (familia, nivel 2) o ``fabricante`` (nivel 3).

    Es lo que el formulario de revisión de ``/ops`` ofrece para elegir familias
    y fabricantes: la web no lleva una copia de la taxonomía. Sale de
    ``config/keywords.py``, sin consultar la base de datos.
    """
    return TaxonomiaResult(
        etiquetas=[
            EtiquetaTaxonomia(
                codigo=codigo, etiqueta=TECH_CATEGORIAS[codigo], tipo=TECH_LABEL_TIPO[codigo]
            )
            for codigo in TECH_LABELS
        ]
    )


@router.get(
    "/queue",
    summary="Cola de etiquetado: desacuerdo, incertidumbre o aleatoria",
    responses={401: {"description": "API key inválida"}},
)
async def feedback_queue(
    strategy: str = Query("uncertainty", description="desacuerdo | uncertainty | random"),
    limit: int = Query(20, ge=1, le=200),
    _ctx: Principal = Depends(require_any_auth),
) -> FeedbackQueueResult:
    """Devuelve licitaciones priorizadas para etiquetado.

    - ``desacuerdo``: primero las que reglas, LLM y modelo no ven igual; después
      las etiquetas heredadas (motivo ``legado``: su ``relevante`` decía «es
      SAP» y hay que volver a revisarlas), y al final las que el modelo duda.
      Cada una con su ``motivo`` y la propuesta del LLM (``llm``); nunca las ya
      revisadas.
    - ``uncertainty``: prioriza las que el modelo clasifica con menor confianza.
    - ``random``: muestra aleatoria (baseline).

    La inferencia ML se ejecuta en threadpool para no bloquear el event loop.
    Incluye el bloque ``model`` con scores del TechnologyClassifier si está
    disponible; si no, ``model`` es ``null`` (degradación elegante).
    """
    limit = max(1, min(limit, 200))

    # D55: la probabilidad del `sap_classifier` solo se enseña si tiene una
    # versión activa que ha pasado el gate. Las estrategias que la usan siguen
    # eligiendo candidatos con ella (es muestreo para etiquetar, no una señal
    # para nadie), pero la tarjeta no la pinta.
    estado = await run_db(_senal_clasificador)
    senal = _senal_dto(estado)

    # TechnologyClassifier perezoso, en el pool de ML (``None`` si no carga).
    tech_clf = await run_ml(_cargar_tech_classifier)

    if strategy == "desacuerdo":
        from db.repositories.revision_ti import candidatos_desacuerdo

        candidatos = await run_db(candidatos_desacuerdo, limit)
        # La confianza que pinta la tarjeta es la del modelo guardada en la
        # fila (`ml_proba`); `_build_queue_items` la toma de estas dos claves.
        # Sin `ml_proba` el 0.5 es relleno, y `sin_confianza` lo dice.
        for c in candidatos:
            p = float(c["ml_proba"]) if c.get("ml_proba") is not None else 0.5
            c["confidence"], c["uncertainty"] = p, abs(p - 0.5)
        items = _build_queue_items(candidatos, include_model=True, tech_classifier=tech_clf)
        for item, c in zip(items, candidatos, strict=True):
            item["motivo"] = c["motivo"]
            item["llm"] = {
                "es_ti": c["llm_es_ti"],
                "confianza_es_ti": c["llm_confianza_es_ti"],
                "familias": c["llm_familias"],
                "sin_evidencia": c["llm_sin_evidencia"],
            }
            item["sin_confianza"] = c.get("ml_proba") is None
            if not senal.validada:
                _sin_confianza(item)
        return FeedbackQueueResult(
            items=[FeedbackQueueItem(**item) for item in items],
            strategy=strategy,
            model_version=None,
            senal_clasificador=senal,
        )

    if strategy == "uncertainty":
        try:
            candidates = await run_db(_lic_repo.get_unlabelled_candidates, 500)
            if not candidates:
                return FeedbackQueueResult(items=[], strategy=strategy, model_version=None)

            texts = [f"{c['titulo']} {c.get('descripcion') or ''}" for c in candidates]

            def _predict() -> list[dict[str, Any]]:
                # La caché de proceso de la API y no `SAPClassifier.load()`: la
                # caché resuelve la versión activa por
                # `services.ml.model_artifacts.resolve_active_artifact` (cotejada
                # por sha256, bajada a un directorio escribible) y no hace un
                # `joblib.load` por petición. `load()` sin ruta buscaba un
                # `data/models/sap_classifier.pkl` que en Render no existe.
                from api.model_cache import get_classifier

                clf = get_classifier()
                # cpvs/importes son obligatorios aquí: el modelo se entrenó
                # con los tokens estructurales de ``_augment_text`` y sin
                # ellos la cola se ordena con una probabilidad que no es la
                # del modelo (ver SAPClassifier.predict_proba).
                probs = clf.predict_proba(
                    texts,
                    cpvs=[
                        (str(c["cpv"]) if c.get("cpv") is not None else None) for c in candidates
                    ],
                    importes=[
                        (float(importe) if (importe := c.get("importe")) is not None else None)
                        for c in candidates
                    ],
                )
                scores: list[dict[str, Any]] = []
                for i, row in enumerate(candidates):
                    p = float(probs[i][1]) if hasattr(probs[i], "__len__") else 0.5
                    uncertainty = abs(p - 0.5)
                    scores.append({"uncertainty": uncertainty, "confidence": p, **row})
                scores.sort(key=lambda x: x["uncertainty"])
                return scores[:limit]

            sorted_candidates = await run_ml(_predict)
            items = _build_queue_items(
                sorted_candidates, include_model=True, tech_classifier=tech_clf
            )
            if not senal.validada:
                for item in items:
                    _sin_confianza(item)
            return FeedbackQueueResult(
                items=[FeedbackQueueItem(**item) for item in items],
                strategy=strategy,
                model_version=None,
                senal_clasificador=senal,
            )

        except Exception as exc:
            log.warning("uncertainty_sampling_failed", error=str(exc))

    # Random / fallback
    candidates = await run_db(_lic_repo.get_unlabelled_random, limit)
    items = _build_queue_items(candidates, include_model=True, tech_classifier=tech_clf)
    # `confidence` es aquí `ml_proba_max` (clasificador multi-etiqueta), no la
    # probabilidad del `sap_classifier`: no la toca D55.
    return FeedbackQueueResult(
        items=[FeedbackQueueItem(**item) for item in items],
        strategy="random",
        model_version=None,
        senal_clasificador=senal,
    )


# ── Voto sobre las respuestas del asistente (C5.4) ───────────────────────────
#
# Vive en este router y no en uno propio porque es el mismo bucle: el feedback
# de relevancia alimenta al clasificador y este alimenta al RAG. Separarlos
# obligaría a mirar en dos sitios para responder «¿qué está saliendo mal?».


class AsistenteFeedbackRequest(BaseModel):
    """Voto sobre un turno del asistente.

    ``pregunta`` viaja para poder **hashearla en el servidor**; solo se persiste
    en claro con ``guardar_texto``. Hashearla en el cliente dejaría la sal en el
    navegador, que es lo mismo que no tenerla.
    """

    pregunta: str = Field(..., min_length=1, max_length=4000)
    modo: str = Field(..., description="pregunta | resumen | ficha")
    voto: str = Field(..., description="si | no")
    modelo: str | None = Field(None, max_length=120)
    licitacion_id: str | None = Field(None, max_length=120)
    motivo: str | None = Field(None, max_length=40)
    guardar_texto: bool = Field(
        False,
        description=(
            "Opt-in explícito para conservar el texto de la pregunta. "
            "Por defecto solo se guarda su hash."
        ),
    )

    @field_validator("modo")
    @classmethod
    def validar_modo(cls, v: str) -> str:
        from db.repositories.asistente_feedback import MODOS

        if v not in MODOS:
            raise ValueError(f"modo debe ser uno de {sorted(MODOS)}")
        return v

    @field_validator("voto")
    @classmethod
    def validar_voto(cls, v: str) -> str:
        from db.repositories.asistente_feedback import VOTOS

        if v not in VOTOS:
            raise ValueError(f"voto debe ser uno de {sorted(VOTOS)}")
        return v


class AsistenteFeedbackResponse(BaseModel):
    registrado: bool = Field(..., description="False si la fila no pudo escribirse")


class AsistenteModoStats(BaseModel):
    modo: str
    utiles: int
    no_utiles: int
    total: int


class AsistenteFeedbackResumen(BaseModel):
    dias: int
    modos: list[AsistenteModoStats]


class AsistentePeorPregunta(BaseModel):
    pregunta_hash: str
    modo: str
    negativos: int
    total: int
    licitacion_id: str | None = Field(
        None, description="Expediente de la ficha o el resumen; vacío en las preguntas"
    )
    ejemplo: str | None = Field(None, description="Solo de las filas con opt-in de texto")
    ultima_vez: str | None = None


@router.post(
    "/asistente",
    summary="Votar la calidad de una respuesta del asistente",
    status_code=status.HTTP_201_CREATED,
    responses={
        201: {"description": "Voto registrado"},
        401: {"description": "API key inválida"},
        422: {"description": "Body inválido"},
    },
)
async def submit_asistente_feedback(
    body: AsistenteFeedbackRequest,
    response: Response,
    ctx: Principal = Depends(require_any_auth),
) -> AsistenteFeedbackResponse:
    """Persiste el voto del chat, que hasta C5.4 moría como evento de telemetría.

    Responde 201 incluso si la fila no pudo escribirse (``registrado: false``):
    quien vota nos está haciendo un favor, y devolverle un 500 por un fallo de
    nuestra tabla convierte su cortesía en un error en su pantalla.
    """
    from db.repositories.asistente_feedback import registrar

    if body.licitacion_id:
        body = body.model_copy(
            update={"licitacion_id": await id_vigente(body.licitacion_id, response)}
        )
    fila_id = await run_db(
        registrar,
        pregunta=body.pregunta,
        modo=body.modo,
        voto=body.voto,
        modelo=body.modelo,
        licitacion_id=body.licitacion_id,
        motivo=body.motivo,
        texto_opt_in=body.guardar_texto,
        user_id=ctx.get("user_id"),
    )
    return AsistenteFeedbackResponse(registrado=fila_id is not None)


@router.get(
    "/asistente/resumen",
    summary="Ratio de respuestas útiles por modo",
    responses={401: {"description": "API key inválida"}, 403: {"description": "Requiere admin"}},
)
async def asistente_feedback_resumen(
    dias: int = Query(30, ge=1, le=365),
    _ctx: Principal = Depends(require_admin),
) -> AsistenteFeedbackResumen:
    """Panel de `/ops` → Active learning. Publica ratio **y** población."""
    from db.repositories.asistente_feedback import resumen

    return AsistenteFeedbackResumen(**await run_db(resumen, dias))


@router.get(
    "/asistente/peores",
    summary="Preguntas con más votos negativos",
    responses={401: {"description": "API key inválida"}, 403: {"description": "Requiere admin"}},
)
async def asistente_feedback_peores(
    limit: int = Query(20, ge=1, le=200),
    dias: int = Query(30, ge=1, le=365),
    _ctx: Principal = Depends(require_admin),
) -> list[AsistentePeorPregunta]:
    """Agrupadas por hash: una respuesta mala y la misma doscientas veces no
    pueden leerse igual. Las fichas y los resúmenes, por expediente."""
    from db.repositories.asistente_feedback import peores_preguntas

    filas = await run_db(peores_preguntas, limit, dias)
    return [
        AsistentePeorPregunta(
            pregunta_hash=str(f["pregunta_hash"]),
            modo=str(f["modo"]),
            negativos=int(f["negativos"]),
            total=int(f["total"]),
            licitacion_id=(str(f["licitacion_id"]) if f.get("licitacion_id") else None),
            ejemplo=(str(f["ejemplo"]) if f.get("ejemplo") else None),
            ultima_vez=(str(f["ultima_vez"]) if f.get("ultima_vez") else None),
        )
        for f in filas
    ]
