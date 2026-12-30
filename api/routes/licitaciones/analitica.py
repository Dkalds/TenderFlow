"""Familia **analítica**: lo que el sistema *deduce* sobre un expediente.

``/tecnologias`` (qué tecnologías se le ven y con qué confianza) y
``/simulador`` (qué precios salen de adjudicaciones comparables). Ninguna
devuelve datos del expediente: devuelven inferencias sobre él, y por eso
todas declaran de dónde sale el número.
"""

from __future__ import annotations

import json

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)
from pydantic import BaseModel

from api.concurrency import run_db
from api.identidad import resolver_id_externo
from api.routes.dual_auth import require_any_auth
from api.routes.licitaciones._base import _lic_repo
from db.repositories.licitaciones import TechScoreRow
from services.simulador_precio import SimulacionPrecio, simular_precio_de
from shared.identity import Principal
from shared.tender_facts import EvidenceRef

router = APIRouter(tags=["licitaciones"])


@router.get(
    "/licitaciones/{id_externo:path}/simulador",
    summary="Puntos de precio que da cada baja, según la fórmula del pliego",
    responses={401: {"description": "Autenticación inválida"}},
)
async def get_simulador_precio(
    baja: list[float] = Query(
        default=[],
        description=(
            "Bajas a simular, en tanto por uno (0.12 = 12 %). Repetible. Sin "
            "ninguna se usan los escenarios de referencia 5/10/15/20/25 %."
        ),
    ),
    baja_referencia: float | None = Query(
        default=None,
        ge=0,
        le=1,
        description="Baja del rival contra el que medirse (p. ej. el p90 de la predicción)",
    ),
    baja_media: float | None = Query(
        default=None,
        ge=0,
        le=1,
        description=(
            "Baja media esperada de las ofertas. Solo cuenta si el pliego mide la "
            "temeridad sobre la media (art. 85 RGLCAP); sin ella ese umbral no se marca."
        ),
    ),
    lote_numero: str | None = Query(
        default=None,
        max_length=50,
        description="Lote concreto en expedientes multi-lote con fórmula propia.",
    ),
    _ctx: Principal = Depends(require_any_auth),
    id_externo: str = Depends(resolver_id_externo),
) -> SimulacionPrecio:
    """F2.2 — el simulador de puntuación de la oferta.

    Devuelve 200 también cuando **no** puede calcular: `sin_calculo` dice por
    qué (sin fórmula extraída, fórmula no calculable, sin puntos de precio) y
    `escenarios` va vacío. Un 404 aquí obligaría al cliente a distinguir «no
    existe el expediente» de «el pliego no publica la fórmula», que son dos
    cosas muy distintas para quien está fijando un precio.
    """
    return await run_db(
        simular_precio_de,
        id_externo,
        bajas=list(baja),
        baja_referencia=baja_referencia,
        baja_media=baja_media,
        lote_numero=lote_numero,
    )


# ── /licitaciones/{id_externo}/tecnologias ────────────────────────────────


class TecnologiaDetalle(BaseModel):
    """Consolida, por tecnología, las señales que la detectaron.

    ``en_titulo`` es el keyword-match histórico sobre título/descripción
    (``licitaciones.tecnologia`` -- semántica intacta, sin cambios). Las
    demás son aditivas: el clasificador ML sobre título/descripción, y la
    señal detectada en el texto de los pliegos (keywords y/o LLM, plan
    "categorización alimentada por los pliegos"). Cualquier combinación de
    campos puede estar poblada -- una tecnología puede venir solo del pliego
    sin que el título la mencione, que es justamente el caso que este plan
    resuelve (ej. "mantenimiento del sistema de RRHH" sin decir si es SAP
    HCM o Meta4).
    """

    tecnologia: str
    en_titulo: bool
    ml_probabilidad: float | None = None
    ml_threshold_aplicado: float | None = None
    pliego_keywords_score: float | None = None
    pliego_keywords_terms: list[str] | None = None
    pliego_llm_score: float | None = None
    pliego_llm_evidence: list[EvidenceRef] | None = None


class TecnologiasSenalResult(BaseModel):
    id_externo: str
    items: list[TecnologiaDetalle]


@router.get(
    "/licitaciones/{id_externo:path}/tecnologias",
    response_model=TecnologiasSenalResult,
    summary="Tecnologías detectadas: título, ML y señal de pliego (keywords/LLM), con evidencia",
    responses={
        401: {"description": "Autenticación inválida"},
        404: {"description": "No encontrado"},
    },
)
async def get_tecnologias(
    _ctx: Principal = Depends(require_any_auth),
    id_externo: str = Depends(resolver_id_externo),
) -> TecnologiasSenalResult:
    """Une por nombre de tecnología las tres fuentes de la categorización:
    título/descripción (keywords), el clasificador ML, y la señal detectada
    en el texto de los pliegos con su evidencia (términos o citas).

    Solo entra lo que cada fuente **predice**, no todo lo que puntúa: el
    clasificador guarda una fila por etiqueta con probabilidad > 0 (casi todas,
    con una regresión logística), y la tabla de pliegos guarda señales por
    debajo del corte de fusión. Listarlas todas era la mayor parte de las
    etiquetas de más que se veían en el detalle.
    """
    from config import settings
    from db.repositories.tecnologia_pliego import TecnologiaPliegoRepository

    def _leer() -> tuple[str, list[TechScoreRow]] | None:
        # La ficha y las probabilidades en un salto al threadpool; de la ficha
        # solo hace falta su `tecnologia`.
        fila = _lic_repo.get_by_id(id_externo)
        if fila is None:
            return None
        return str(fila.get("tecnologia") or ""), _lic_repo.tech_scores_for(id_externo)

    leido = await run_db(_leer)
    if leido is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrado.")
    tecnologia, ml_scores = leido
    pliego_rows = await run_db(TecnologiaPliegoRepository().list_for_licitacion, id_externo)

    en_titulo = {t.strip() for t in tecnologia.split(",") if t.strip()}

    items: dict[str, TecnologiaDetalle] = {}

    def _entry(tech: str) -> TecnologiaDetalle:
        if tech not in items:
            items[tech] = TecnologiaDetalle(tecnologia=tech, en_titulo=tech in en_titulo)
        return items[tech]

    for tech in en_titulo:
        _entry(tech)

    for score in ml_scores:
        probabilidad = score.get("probabilidad")
        umbral = score.get("threshold_aplicado")
        if probabilidad is None or (umbral is not None and probabilidad < umbral):
            continue
        entry = _entry(str(score["tecnologia"]))
        entry.ml_probabilidad = probabilidad
        entry.ml_threshold_aplicado = umbral

    min_pliego = settings.PLIEGO_TECH_MIN_SCORE
    for row in pliego_rows:
        # `llm_metadata` (etiquetado LLM sobre los metadatos) no tiene campo
        # propio: lo que pasa el corte ya llega fusionado como fila de ML.
        if row["method"] not in ("keywords", "llm") or row["score"] < min_pliego:
            continue
        entry = _entry(str(row["tecnologia"]))
        if row["method"] == "keywords":
            entry.pliego_keywords_score = row["score"]
            terms = row.get("matched_terms")
            entry.pliego_keywords_terms = json.loads(terms) if terms else None
        elif row["method"] == "llm":
            entry.pliego_llm_score = row["score"]
            evidence = row.get("evidence_json")
            entry.pliego_llm_evidence = (
                [EvidenceRef.model_validate(e) for e in json.loads(evidence)] if evidence else None
            )

    def _sort_key(item: TecnologiaDetalle) -> tuple[float, str]:
        best = max(
            item.ml_probabilidad or 0.0,
            item.pliego_keywords_score or 0.0,
            item.pliego_llm_score or 0.0,
        )
        return (-best, item.tecnologia)

    return TecnologiasSenalResult(
        id_externo=id_externo, items=sorted(items.values(), key=_sort_key)
    )
