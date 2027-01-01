"""Admin — revisión del dato: duplicados, órganos, reportes y verdad del dominio.

Tres colas que el cierre de cada pasada resuelve solo. Aquí se ve lo que decidió
cada regla y una persona puede cambiarlo; lo que decide una persona no lo vuelve a
tocar ninguna regla.

- **Duplicados** (ADR-026, ``services.dedupe_revision``). El detector marca
  ``pending`` el par que su clave solo propone (mismo órgano y expediente en dos
  fuentes; una republicación TED sin referencia explícita). Un ``pending`` se
  esconde de los listados pero cuenta en las métricas hasta que se decide.
- **Órganos** (ADR-032 §C, ``services.organos_revision``). El resolver encola la
  grafía que se parece a un órgano del maestro pero no lo bastante para
  fusionarla; sus licitaciones se quedan sin ``organo_id`` hasta que se decide.
- **Reportes** (F6.2, ``scraper.reportes_dato``): lo que los usuarios marcaron como
  mal en una ficha, con su comentario y en qué acabó al contrastarlo con la fuente.

Y una lectura:

- ``GET /admin/revision/verdad``: lo que mide cada noche
  ``scripts/audit_domain_truth.py`` contra sus umbrales calibrados, que hasta
  ahora solo llegaba por correo y como artefacto de GitHub Actions.

Sólo administradores de la plataforma, como ``/admin/dlq``: el dato de
licitaciones es común a todas las organizaciones, y no hay «owner» que pueda
decidir por las demás si dos expedientes son el mismo. Cada decisión de una persona
queda en ``audit_log`` (``dedupe.review_resolved``, ``organo.review_resolved``,
``reporte_dato.review_resolved``) con el id del administrador, nunca su correo
(ADR-030 §D); la de una regla, en la propia fila (``auto:<regla>``).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal, SupportsFloat, get_args

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from pydantic import BaseModel, Field

from api.cache_http import cache_response
from api.concurrency import run_db
from api.identidad import id_vigente
from api.pagination import PageParams, pagina
from api.routes.dual_auth import id_del_actor, require_admin
from db.audit import log_event
from db.repositories.base import PREFIJO_AUTO
from db.repositories.dedupe import (
    pendientes_de_revision,
    resolver_pendiente,
    revisables_count,
)
from db.repositories.feedback import FeedbackRepository
from db.repositories.organos import listar_pendientes, revision_pendiente_count
from observability.logging import get_logger
from services.licitaciones import TOTAL_LISTADO
from services.organos import decidir_revision
from services.recalibracion_verdad import vigentes
from services.reportes_dato import COINCIDE, CORREGIDO, PREFIJO_SOURCE, EstadoReporte, cerrar
from services.verdad_dominio import EstadoSeccion, evaluar, medir_bd_precalculado, resumir
from shared.audit_events import (
    DEDUPE_REVIEW_RESOLVED,
    ORGANO_REVIEW_RESOLVED,
    REPORTE_DATO_REVIEW_RESOLVED,
)
from shared.cache import invalidate_function
from shared.dto import Pagina
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter(prefix="/admin/revision", tags=["admin"])

_feedback = FeedbackRepository()

#: El dato cambia con cada ingesta (cada 4 h), que ya deja medido lo caro
#: (``services.verdad_dominio.VERDAD``), y nadie decide nada mirando el minuto
#: a minuto: una hora de caché compartida entre administradores basta.
VERDAD_CACHE_TTL_S = 3600


# ---------------------------------------------------------------------------
# DTOs
# ---------------------------------------------------------------------------


_REGLA = "Qué regla lo decidió; null si está pendiente o lo decidió una persona."

EstadoDuplicado = Literal["pending", "confirmed", "rejected"]
EstadoOrgano = Literal["pending", "accepted", "rejected"]

_ESTADO_DUPLICADO: dict[str, EstadoDuplicado] = {e: e for e in get_args(EstadoDuplicado)}
_ESTADO_ORGANO: dict[str, EstadoOrgano] = {e: e for e in get_args(EstadoOrgano)}
_ESTADO_REPORTE: dict[str, EstadoReporte] = {e: e for e in get_args(EstadoReporte)}


class DuplicadoPendiente(BaseModel):
    """Un par sin decidir, o que decidió una regla: la fila escondida y la canónica."""

    licitacion_id: str = Field(description="La fila marcada como duplicada.")
    canonical_id: str = Field(description="La fila canónica que se queda.")
    clave_match: str | None = None
    confianza: float
    detectado_en: str | None = None
    titulo: str | None = None
    fuente: str | None = None
    organo: str | None = None
    fecha_publicacion: str | None = None
    importe: float | None = None
    titulo_canonica: str | None = None
    fuente_canonica: str | None = None
    organo_canonica: str | None = None
    fecha_publicacion_canonica: str | None = None
    importe_canonica: float | None = None
    estado: EstadoDuplicado = "pending"
    regla: str | None = Field(default=None, description=_REGLA)
    decidido_en: str | None = None


class OrganoPendiente(BaseModel):
    """Una grafía que se parece a un órgano del maestro: sin decidir, o ya por una regla."""

    id: int
    nombre_original: str
    alias_normalizado: str
    dir3: str | None = None
    candidato_organo_id: int | None = None
    candidato_nombre: str | None = None
    score: float = 0.0
    created_at: str | None = None
    estado: EstadoOrgano = "pending"
    regla: str | None = Field(default=None, description=_REGLA)
    decidido_en: str | None = None


class OrganosPendientes(BaseModel):
    items: list[OrganoPendiente] = Field(default_factory=list)
    total: int = Field(description="Grafías pendientes en toda la cola, no solo en esta página.")


class ReporteRecibido(BaseModel):
    """Lo que un usuario dijo que estaba mal en un expediente."""

    id: int
    licitacion_id: str
    tipo: str = Field(description="Uno de `services.reportes_dato.TIPOS_REPORTE`.")
    comentario: str | None = None
    creado_en: str
    titulo: str | None = Field(
        default=None, description="Null si el expediente ya no está en la base."
    )
    fuente: str | None = None
    estado: EstadoReporte | None = Field(
        default=None, description="Null mientras no se ha podido contrastar."
    )
    regla: str | None = Field(default=None, description=_REGLA)
    resuelto_en: str | None = None


class ReportesRecibidos(BaseModel):
    items: list[ReporteRecibido] = Field(default_factory=list)
    total: int = Field(description="Reportes recibidos en total, no solo en esta página.")
    abiertos: int = Field(description="Los que aún no se han podido contrastar.")
    por_decidir: int = Field(
        description="Los que se cerraron sin poder contrastarlos: esperan a una persona."
    )


class ReporteResuelto(BaseModel):
    id: int
    estado: EstadoReporte
    detalle: str


class RevisionDecision(BaseModel):
    aceptar: bool = Field(
        ...,
        description=(
            "Duplicados: true confirma el par (la fila se esconde de listados y "
            "métricas), false lo rechaza (vuelve a contar). Órganos: true fusiona "
            "la grafía con el candidato, false crea un órgano propio. Reportes: true "
            "da la razón a quien reportó (el dato estaba mal y ya está corregido), "
            "false dice que el dato coincide con la fuente."
        ),
    )


class DuplicadoResuelto(BaseModel):
    licitacion_id: str
    estado: Literal["confirmed", "rejected"]
    detalle: str


class OrganoResuelto(BaseModel):
    id: int
    estado: Literal["accepted", "rejected"]
    organo_id: int
    organo_nuevo: bool = Field(description="True si la grafía quedó como órgano propio.")
    filas_asignadas: int = Field(description="Licitaciones que recibieron el órgano.")
    detalle: str


class VerdadMetrica(BaseModel):
    etiqueta: str
    valor: float | None = None
    unidad: str
    limite: float | None = Field(
        default=None, description="Umbral calibrado; null si el número se informa sin evaluar."
    )
    supera: bool = False
    detalle: str | None = None


class VerdadSeccion(BaseModel):
    clave: str
    titulo: str
    estado: EstadoSeccion
    metricas: list[VerdadMetrica] = Field(default_factory=list)
    error: str | None = None


class VerdadDominio(BaseModel):
    """Lo que mide la auditoría nocturna de verdad del dato, contra sus umbrales."""

    medido_en: str
    secciones: list[VerdadSeccion] = Field(default_factory=list)
    violaciones: list[str] = Field(
        default_factory=list, description="Las mismas frases que manda el correo del cron."
    )


# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------


def _txt(valor: object) -> str | None:
    return None if valor is None else str(valor)


def _num(valor: SupportsFloat | None) -> float | None:
    return None if valor is None else float(valor)


def _regla(decidido_por: object) -> str | None:
    """``auto:<regla>`` sin el prefijo. El id de una persona no sale: es solo «no fue una regla»."""
    texto = str(decidido_por or "")
    return texto.removeprefix(PREFIJO_AUTO) if texto.startswith(PREFIJO_AUTO) else None


def _actor(admin: Principal) -> str:
    """Quién decide, como id de usuario (ADR-030 §D). Una API key sin dueño: ``api``."""
    return str(admin.get("user_id") or "api")


#: Nombre del handler de ``GET /analytics/quality`` (``api/routes/analytics.py``):
#: ``cache_response`` usa el nombre de la función como prefijo de la clave.
_FUNCION_CALIDAD = "quality"


def _invalidar_calidad() -> None:
    """Tira la copia cacheada de ``/analytics/quality`` (10 min, compartida).

    Publica el tamaño de las dos colas. Sin esto, quien acaba de vaciar una
    seguiría viendo el número de antes hasta que caducara la caché, y no
    sabría si su decisión se aplicó. Usa el índice secundario O(K) y respeta
    el cortacircuitos si Redis está caído.
    """
    invalidate_function("analytics", _FUNCION_CALIDAD)


def _invalidar_tras_duplicado() -> None:
    """Lo que enseña la fila decidida: las colas, el total del listado y los perfiles.

    El listado ya la esconde o la enseña, y su total no puede decir otra cosa.
    """
    # shortcut: las demás piezas de `kpi_snapshots` cuentan la fila como antes hasta
    # la pasada siguiente (4 h); borrarlas también si alguien vacía la cola a menudo
    # y necesita ver el mercado al momento. Una pasada a medias puede reponer también
    # el total anterior a la decisión: la siguiente lo corrige.
    _invalidar_calidad()
    invalidate_function("analytics", "get_perfil")
    try:
        TOTAL_LISTADO.olvidar()
    except Exception as exc:
        # La decisión ya está guardada: un 500 haría reintentar algo ya resuelto.
        log.warning("total_listado_no_olvidado", error=str(exc))


# ---------------------------------------------------------------------------
# Duplicados
# ---------------------------------------------------------------------------


@router.get(
    "/duplicados",
    response_model=Pagina[DuplicadoPendiente],
    summary="Pares de duplicados sin decidir o decididos por una regla",
)
async def listar_duplicados(
    page: PageParams = Depends(pagina(50)),
    estado: EstadoDuplicado | None = Query(None),
    q: str | None = Query(
        None,
        max_length=200,
        description="Parte del identificador o del título de una de las filas.",
    ),
    _admin: Principal = Depends(require_admin),
) -> Pagina[DuplicadoPendiente]:
    """``total`` son los que cumplen el filtro; los que esperan decisión, en ``/analytics/quality``."""

    def _trabajo() -> Pagina[DuplicadoPendiente]:
        return Pagina[DuplicadoPendiente](
            total=revisables_count(estado=estado, buscar=q),
            limit=page.limit,
            offset=page.offset,
            items=[
                DuplicadoPendiente(
                    licitacion_id=str(f["licitacion_id"]),
                    canonical_id=str(f["canonical_id"]),
                    clave_match=_txt(f.get("clave_match")),
                    confianza=float(f.get("confianza") or 0.0),
                    detectado_en=_txt(f.get("detectado_en")),
                    titulo=_txt(f.get("titulo")),
                    fuente=_txt(f.get("fuente")),
                    organo=_txt(f.get("organo")),
                    fecha_publicacion=_txt(f.get("fecha_publicacion")),
                    importe=_num(f.get("importe")),
                    titulo_canonica=_txt(f.get("titulo_canonica")),
                    fuente_canonica=_txt(f.get("fuente_canonica")),
                    organo_canonica=_txt(f.get("organo_canonica")),
                    fecha_publicacion_canonica=_txt(f.get("fecha_publicacion_canonica")),
                    importe_canonica=_num(f.get("importe_canonica")),
                    estado=_ESTADO_DUPLICADO[str(f.get("status") or "pending")],
                    regla=_regla(f.get("resolved_by")),
                    decidido_en=_txt(f.get("resolved_at")),
                )
                for f in pendientes_de_revision(
                    page.limit, offset=page.offset, estado=estado, buscar=q
                )
            ],
        )

    return await run_db(_trabajo)


_DETALLE_DUPLICADO = {
    "confirmed": (
        "Confirmado: la fila sale de los listados y, con la próxima ingesta, de las métricas; "
        "su ficha sigue respondiendo."
    ),
    "rejected": (
        "Rechazado: no es el mismo contrato. La fila vuelve a los listados y, con la próxima "
        "ingesta, a las métricas."
    ),
}


@router.post(
    "/duplicados/{id_externo:path}/resolver",
    response_model=DuplicadoResuelto,
    summary="Confirmar o rechazar un par de duplicados",
    responses={404: {"description": "El par no existe o ya estaba resuelto"}},
)
async def resolver_duplicado(
    body: RevisionDecision,
    response: Response,
    id_externo: str = Path(
        min_length=1, max_length=512, description="La fila marcada como duplicada."
    ),
    admin: Principal = Depends(require_admin),
) -> DuplicadoResuelto:
    # `{id_externo:path}`, como el resto de rutas que direccionan un expediente
    # (`tests/test_licitaciones_identificador.py`): un id de PLACSP lleva barras.
    # Un id anterior a la re-key (RFC de identidad PLACSP) resuelve a la fila
    # vigente, después de la autenticación.
    licitacion_id = await id_vigente(id_externo, response)
    actor = _actor(admin)
    cambiado = await run_db(
        resolver_pendiente, licitacion_id, accept=body.aceptar, resolved_by=actor
    )
    if not cambiado:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Par inexistente o ya resuelto.",
        )
    estado: Literal["confirmed", "rejected"] = "confirmed" if body.aceptar else "rejected"
    await run_db(
        log_event,
        event_type=DEDUPE_REVIEW_RESOLVED,
        actor=actor,
        user_id=id_del_actor(admin),
        resource=f"licitacion_duplicada:{licitacion_id}",
        detail=f"estado={estado}",
    )
    await run_db(_invalidar_tras_duplicado)
    log.info("dedupe_review_resolved", licitacion_id=licitacion_id, estado=estado)
    return DuplicadoResuelto(
        licitacion_id=licitacion_id, estado=estado, detalle=_DETALLE_DUPLICADO[estado]
    )


# ---------------------------------------------------------------------------
# Órganos
# ---------------------------------------------------------------------------


@router.get(
    "/organos", response_model=OrganosPendientes, summary="Fusiones dudosas de órganos sin decidir"
)
async def listar_organos(
    limit: int = Query(50, ge=1, le=500),
    _admin: Principal = Depends(require_admin),
) -> OrganosPendientes:
    def _trabajo() -> OrganosPendientes:
        return OrganosPendientes(
            items=[
                OrganoPendiente(
                    id=int(f["id"]),
                    nombre_original=str(f.get("nombre_original") or ""),
                    alias_normalizado=str(f.get("alias_normalizado") or ""),
                    dir3=_txt(f.get("dir3")),
                    candidato_organo_id=f["candidato_organo_id"],
                    candidato_nombre=_txt(f.get("candidato_nombre")),
                    score=float(f.get("score") or 0.0),
                    created_at=_txt(f.get("created_at")),
                    estado=_ESTADO_ORGANO[f["status"]],
                    regla=_regla(f["resolved_by"]),
                    decidido_en=f["resolved_at"],
                )
                for f in listar_pendientes(limit=limit)
            ],
            total=revision_pendiente_count(),
        )

    return await run_db(_trabajo)


@router.post(
    "/organos/{revision_id}/resolver",
    response_model=OrganoResuelto,
    summary="Fusionar una grafía con su candidato o separarla como órgano propio",
    responses={404: {"description": "La revisión no existe o ya estaba resuelta"}},
)
async def resolver_organo(
    body: RevisionDecision,
    revision_id: int = Path(ge=1),
    admin: Principal = Depends(require_admin),
) -> OrganoResuelto:
    actor = _actor(admin)
    decision = await run_db(decidir_revision, revision_id, aceptar=body.aceptar, resolved_by=actor)
    if decision is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Revisión inexistente o ya resuelta.",
        )
    estado: Literal["accepted", "rejected"] = "accepted" if body.aceptar else "rejected"
    await run_db(
        log_event,
        event_type=ORGANO_REVIEW_RESOLVED,
        actor=actor,
        user_id=id_del_actor(admin),
        resource=f"organo_review:{revision_id}",
        detail=(f"estado={estado} organo_id={decision.organo_id} filas={decision.filas_asignadas}"),
    )
    await run_db(_invalidar_calidad)
    accion = (
        "Queda como órgano propio" if decision.organo_nuevo else "Fusionada con el órgano candidato"
    )
    return OrganoResuelto(
        id=revision_id,
        estado=estado,
        organo_id=decision.organo_id,
        organo_nuevo=decision.organo_nuevo,
        filas_asignadas=decision.filas_asignadas,
        detalle=f"{accion}; {decision.filas_asignadas} licitaciones asignadas.",
    )


# ---------------------------------------------------------------------------
# Verdad del dato
# ---------------------------------------------------------------------------


def medir_verdad() -> VerdadDominio:
    """Mide, evalúa y resume. Síncrono: corre en el hilo de la caché."""
    medido_en, datos = medir_bd_precalculado()
    umbrales = vigentes()
    return VerdadDominio(
        medido_en=medido_en or datetime.now(UTC).isoformat(timespec="seconds"),
        secciones=[
            VerdadSeccion(
                clave=s.clave,
                titulo=s.titulo,
                estado=s.estado,
                metricas=[
                    VerdadMetrica(
                        etiqueta=m.etiqueta,
                        valor=m.valor,
                        unidad=m.unidad,
                        limite=m.limite,
                        supera=m.supera,
                        detalle=m.detalle,
                    )
                    for m in s.metricas
                ],
                error=s.error,
            )
            for s in resumir(datos, umbrales)
        ],
        violaciones=evaluar(datos, umbrales),
    )


@router.get(
    "/reportes",
    response_model=ReportesRecibidos,
    summary="Lo que los usuarios han reportado como mal en un expediente",
)
async def listar_reportes(
    limit: int = Query(50, ge=1, le=500),
    _admin: Principal = Depends(require_admin),
) -> ReportesRecibidos:
    """Los reportes uno a uno, con su comentario y en qué acabaron. Sin quién lo envió.

    Primero los que aún no se han podido contrastar con la fuente.
    """

    def _trabajo() -> ReportesRecibidos:
        total, abiertos, por_decidir = _feedback.contar_reportes(prefijo=PREFIJO_SOURCE)
        return ReportesRecibidos(
            items=[
                ReporteRecibido(
                    id=f["id"],
                    licitacion_id=f["expediente"],
                    tipo=f["tipo"],
                    comentario=f["nota"] or None,
                    creado_en=str(f["created_at"]),
                    titulo=f["titulo"],
                    fuente=f["fuente"],
                    estado=_ESTADO_REPORTE[f["estado"]] if f["estado"] else None,
                    regla=_regla(f["resuelto_por"]),
                    resuelto_en=f["resuelto_en"],
                )
                for f in _feedback.reportes(prefijo=PREFIJO_SOURCE, limit=limit)
            ],
            total=total,
            abiertos=abiertos,
            por_decidir=por_decidir,
        )

    return await run_db(_trabajo)


@router.post(
    "/reportes/{reporte_id}/resolver",
    response_model=ReporteResuelto,
    summary="Cerrar un reporte de dato o cambiar lo que decidió la regla",
    responses={404: {"description": "El reporte no existe o ya lo cerró una persona"}},
)
async def resolver_reporte(
    body: RevisionDecision,
    reporte_id: int = Path(ge=1),
    admin: Principal = Depends(require_admin),
) -> ReporteResuelto:
    actor = _actor(admin)
    estado: EstadoReporte = CORREGIDO if body.aceptar else COINCIDE
    if not await run_db(cerrar, reporte_id, estado=estado, resuelto_por=actor):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reporte inexistente o ya cerrado por una persona.",
        )
    await run_db(
        log_event,
        event_type=REPORTE_DATO_REVIEW_RESOLVED,
        actor=actor,
        user_id=id_del_actor(admin),
        resource=f"reporte_dato:{reporte_id}",
        detail=f"estado={estado}",
    )
    await run_db(_invalidar_calidad)
    veredicto = "el dato estaba mal" if body.aceptar else "el dato coincide con la fuente"
    return ReporteResuelto(
        id=reporte_id,
        estado=estado,
        detalle=f"Cerrado: {veredicto}. Quien lo envió recibe el aviso.",
    )


@router.get(
    "/verdad",
    response_model=VerdadDominio,
    summary="Auditoría de verdad del dato contra sus umbrales calibrados",
)
@cache_response(ttl=VERDAD_CACHE_TTL_S, namespace="admin", user_scoped=False, hasta_ingesta=True)
def verdad_dominio(_admin: Principal = Depends(require_admin)) -> VerdadDominio:
    """Las secciones de BD de ``scripts/audit_domain_truth.py``, cacheadas una hora.

    La (b), multi-lote, no está: lee ZIP en disco que el servidor de la API no
    tiene. Una sección que no pudo medirse sale con ``estado="error"`` y no
    tumba las demás.
    """
    return medir_verdad()
