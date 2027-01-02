"""Rutas /api/v1/radar — triaje del Radar y bandeja «Próximas».

El descarte de señales vivía en ``React.useState``: el usuario triaba las 24
señales de la bandeja, recargaba, y volvían las 24 (invariante 2 de
``docs/frontend-data-invariants.md``). ``/radar/dismissals`` es su respaldo
server-side.

``/radar/proximas`` (T5) es la otra bandeja de la misma consola: las compras
que el órgano ya anunció pero que todavía no han salido a licitación. Vive aquí
y no en ``/licitaciones`` porque necesita una columna que el listado no publica
—``fecha_inicio``, la fecha prevista— y porque su universo es un juicio del
Radar, no un filtro más del catálogo.

CRUD simple sobre lecturas ya resueltas en ``db/``: llaman a ``db.*``
directamente sin capa de servicio intermedia, según ADR-024 (una capa que no
transforma nada no se añade).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, model_validator

from api.concurrency import run_cpu, run_db
from api.identidad import id_vigente, resolver_id_externo
from api.pagination import PageParams, pagina
from api.routes._cabeceras import IdempotencyKeyConRespuesta
from api.routes.dual_auth import require_any_auth
from api.tenancy import require_organization, resolve_organization_ctx
from db import radar_dismissals
from db.connection import lecturas_agrupadas
from db.idempotency import cached_response, store_response
from db.idempotency import scope as idem_scope
from db.repositories.licitaciones import LicitacionRepository
from observability.logging import get_logger
from services.classification import ESTADOS_PRE_LICITACION
from services.subcontratas import bandeja as bandeja_subcontratas
from shared.cache import ainvalidate_organization_scoped, ainvalidate_user_scoped
from shared.dto import BandejaSubcontratas, RadarBanda, SafeStr
from shared.identity import Principal

log = get_logger(__name__)

_lic_repo = LicitacionRepository()

router = APIRouter(prefix="/radar", tags=["radar"])


def _user_id(ctx: Principal) -> int:
    """Identidad del principal: ``require_any_auth`` la adjunta a sesión y API key."""
    return int(ctx["user_id"])


_ROLES_EQUIPO = frozenset({"owner", "admin"})
CondicionRadar = Literal[
    "plazo", "presupuesto", "solvencia", "documentos", "tecnologia", "lotes", "capacidad"
]


@lecturas_agrupadas()
def _resultado(ctx: Principal) -> RadarDismissalsResult:
    org = int(ctx["organization_id"])
    filas = radar_dismissals.list_detalle(user_id=_user_id(ctx), organization_id=org)
    detalle = [RadarDismissal(**fila) for fila in filas]
    historial = radar_dismissals.historial(user_id=_user_id(ctx), organization_id=org)
    return RadarDismissalsResult(
        ids=list(dict.fromkeys(d.id_externo for d in detalle)),
        detalle=detalle,
        historial=[DecisionRadar.model_validate(d) for d in historial],
        puede_decidir_equipo=ctx["organization_role"] in _ROLES_EQUIPO,
    )


async def _invalidar_ranking(ctx: Principal, equipo: bool) -> None:
    """Tira la caché del scoring de este usuario tras cambiar sus descartes.

    El Radar pide el ranking con ``exclude_dismissed=true`` y la respuesta se
    cachea 300 s: sin invalidar, descartar una señal la dejaría en pantalla
    hasta que expirase el TTL, y el hueco no lo ocuparía la siguiente. Con
    Redis la invalidación hace E/S por índice ``O(K)``: va a un hilo porque
    quien la llama es un handler ``async``.
    """
    if equipo:
        await ainvalidate_organization_scoped("analytics", "scoring", int(ctx["organization_id"]))
    else:
        await ainvalidate_user_scoped("analytics", "scoring", _user_id(ctx))


class RadarDismissalBody(BaseModel):
    """Cuerpo del descarte de una señal.

    ``score`` y ``banda`` son los que el usuario tenía **en pantalla** al
    descartar, y por eso los manda el cliente en vez de recalcularlos aquí: el
    score se computa en vivo sobre el universo del día y el perfil del usuario,
    así que recalcularlo en el servidor daría un número distinto del que motivó
    la decisión — que es justo el dato que se quiere conservar (revisión `v93`).

    Son opcionales a propósito: descartar es la acción, medir es el efecto
    secundario. Un cliente antiguo o una llamada por API siguen pudiendo
    descartar sin mandarlos, y la fila queda con `NULL`, que significa «no se
    supo» y no se rellena con nada inventado.
    """

    # `SafeStr` y no `str`: `id_externo` acaba en una columna de texto de
    # Postgres, que rechaza el byte NUL con un `DataError`. Sin esto la ruta
    # devolvía 500 ante un byte NUL que puede mandar cualquier cliente, en vez
    # del 422 con la ruta del campo que sí se puede corregir. Lo destapó el
    # fuzzer de contrato; el mismo precedente que `/licitaciones/bulk-get`.
    id_externo: SafeStr = Field(max_length=120)
    score: int | None = Field(default=None, ge=0, le=100)
    #: Vocabulario cerrado: un cliente no puede sembrar la tabla con etiquetas
    #: inventadas y volver inservible el análisis de «qué banda concentra los
    #: descartes», que es para lo que existe la columna. Se importa de
    #: ``shared.dto`` en vez de reescribir el ``Literal`` aquí — declararlo dos
    #: veces es lo que hacía indeterminista el enumerado del contrato; el
    #: porqué está en el comentario de ``RadarBanda``.
    banda: RadarBanda | None = None
    #: Desglose por dimensión de ese mismo score (`v169`), como el
    #: `desglose_al_abrir` de una oportunidad. Opcional por lo mismo que
    #: `score`: sin él se descarta igual y la fila no cuenta en la propuesta de
    #: pesos por triaje. El tope es el de `PursuitCreate.desglose_al_abrir`.
    desglose: dict[str, float] | None = Field(default=None, max_length=20)
    # F5.6 — qué clase de «quitar de la bandeja» pidió el usuario.
    #
    # `descartar` es el de siempre y no caduca. `silenciar` y `posponer`
    # necesitan `dias`; las dos ocultan la señal hasta esa fecha y sólo
    # `posponer` deja un recordatorio ese día. Son tres verbos y no un booleano
    # `permanente` porque la telemetría las separa: silenciar mide desinterés,
    # posponer mide trabajo aplazado.
    accion: Literal["descartar", "silenciar", "posponer"] = "descartar"
    # Tope de un año: por encima, «silenciar» es «descartar» con más pasos, y
    # una fecha a diez años vista sólo sirve para que la fila nunca caduque sin
    # que nadie lo haya decidido así. Mínimo 1: silenciar cero días es no hacer
    # nada, y aceptarlo dejaría una fila que ya nació vencida.
    dias: int | None = Field(default=None, ge=1, le=365)
    organization_id: int | None = Field(default=None, ge=1)
    equipo: bool = False
    motivo: SafeStr | None = Field(default=None, max_length=500)
    revisar_si: CondicionRadar | None = None

    @model_validator(mode="after")
    def _coherencia_accion_dias(self) -> RadarDismissalBody:
        """`dias` es obligatorio para caducar, y prohibido para no caducar.

        Sin esto, `POST {accion: "silenciar"}` sin `dias` escribiría un
        descarte permanente que el usuario cree temporal — el peor de los dos
        fallos posibles, porque no se nota hasta que la señal no vuelve.
        """
        self.motivo = (self.motivo or "").strip() or None
        if self.equipo and not self.motivo:
            raise ValueError("Justifica el descarte para el equipo.")
        if self.accion != "descartar" and (self.equipo or self.revisar_si):
            raise ValueError("Solo un descarte admite alcance de equipo o aviso de revisión.")
        if self.accion == "descartar":
            if self.dias is not None:
                raise ValueError("`dias` no aplica a `descartar`: el descarte no caduca")
        elif self.dias is None:
            raise ValueError(f"`{self.accion}` necesita `dias`")
        return self


class RadarDismissal(BaseModel):
    """Un descarte vigente, con lo que hace falta para pintarlo."""

    id_externo: str
    #: ISO-8601. `None` = descarte permanente (el de v76).
    hasta: str | None = None
    accion: str | None = None
    score: int | None = None
    banda: str | None = None


class DecisionRadar(BaseModel):
    id_externo: str
    #: ``None`` si el expediente ya no está en la base: el descarte le sobrevive.
    titulo: str | None = None
    equipo: bool
    autor_id: int | None
    creado: datetime
    motivo: str | None
    accion: str | None
    hasta: datetime | None
    revisar_si: CondicionRadar | None
    cambio: bool
    restaurado_at: datetime | None
    restaurado_por: int | None
    vigente: bool


class RadarDismissalsResult(BaseModel):
    """``id_externo`` que el usuario tiene descartados, recientes primero.

    ``ids`` sólo trae los **vigentes**: un silenciado que venció ya no está,
    porque a efectos del Radar ha vuelto a la bandeja. ``detalle`` es aditivo y
    lleva la fecha y la acción de cada uno, para que la consola pueda decir
    «silenciada hasta el 6 de octubre» en vez de sólo «descartada».
    """

    ids: list[str]
    detalle: list[RadarDismissal] = Field(default_factory=list)
    historial: list[DecisionRadar] = Field(default_factory=list)
    puede_decidir_equipo: bool = False


@router.get("/dismissals", summary="Listar las señales descartadas por el usuario")
async def get_dismissals(
    ctx: Principal = Depends(require_organization()),
) -> RadarDismissalsResult:
    return await run_db(_resultado, ctx)


@router.post(
    "/dismissals",
    status_code=status.HTTP_201_CREATED,
    summary="Descartar una señal del Radar",
)
async def post_dismissal(
    body: RadarDismissalBody,
    response: Response,
    idempotency_key: IdempotencyKeyConRespuesta = None,
    ctx: Principal = Depends(require_any_auth),
) -> RadarDismissalsResult:
    ctx = await resolve_organization_ctx(
        ctx, body.organization_id, write=True, roles=_ROLES_EQUIPO if body.equipo else None
    )
    organization_id = int(ctx["organization_id"])
    user_id = _user_id(ctx)
    ambito = idem_scope(
        "radar_equipo" if body.equipo else "radar_dismissals",
        actor=str(user_id),
        organization_id=organization_id,
    )
    hasta = (
        (datetime.now(UTC) + timedelta(days=body.dias)).isoformat()
        if body.dias is not None
        else None
    )
    # Un id anterior a una re-key se descarta con el id vigente.
    body = body.model_copy(update={"id_externo": await id_vigente(body.id_externo, response)})

    def _trabajo() -> RadarDismissalsResult:
        """Clave, descarte y lectura del listado, en UN salto al threadpool.

        La respuesta cacheada se devuelve tal cual: reintentar con la misma
        clave no vuelve a escribir el descarte ni a releer el listado, que es
        justo lo que `X-Idempotency-Key` promete (C8.4).
        """
        cacheada = cached_response(idempotency_key, ambito)
        if cacheada is not None:
            return RadarDismissalsResult.model_validate(cacheada)
        guardado = radar_dismissals.add(
            body.id_externo,
            score=body.score,
            banda=body.banda,
            hasta=hasta,
            organization_id=organization_id,
            equipo=body.equipo,
            motivo=body.motivo,
            revisar_si=body.revisar_si,
            desglose=body.desglose,
            # `descartar` no escribe acción: la fila queda como las de v76, y así
            # `accion IS NULL` sigue significando exactamente «permanente».
            accion=None if body.accion == "descartar" else body.accion,
            user_id=user_id,
        )
        if guardado is None:
            raise HTTPException(409, "Restaura primero el descarte vigente.")
        respuesta = _resultado(ctx)
        store_response(idempotency_key, ambito, respuesta.model_dump(mode="json"))
        return respuesta

    resultado = await run_db(_trabajo)
    log.info(
        "radar_dismissal_created",
        id_externo=body.id_externo,
        accion=body.accion,
        dias=body.dias,
    )
    await _invalidar_ranking(ctx, body.equipo)
    return resultado


@router.delete(
    # ``:path`` y no el conversor por defecto: hay ``id_externo`` de PLACSP
    # con barras (p.ej. ``PA-S 2026/000058``). Con ``[^/]+`` este DELETE no
    # casaba y devolvía 404 antes del handler, así que esas señales quedaban
    # descartadas para siempre: el POST recibe el id en el body y sí las
    # acepta, de modo que se podían descartar pero nunca deshacer.
    "/dismissals/{id_externo:path}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Deshacer el descarte de una señal",
)
async def delete_dismissal(
    equipo: bool = False,
    ctx: Principal = Depends(require_organization(write=True)),
    id_externo: str = Depends(resolver_id_externo),
) -> None:
    if equipo and ctx["organization_role"] not in _ROLES_EQUIPO:
        raise HTTPException(403, "Solo la administración puede restaurar descartes del equipo.")
    ok = await run_db(
        radar_dismissals.remove,
        id_externo,
        user_id=_user_id(ctx),
        organization_id=int(ctx["organization_id"]),
        equipo=equipo,
    )
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="La señal no estaba descartada.",
        )
    await _invalidar_ranking(ctx, equipo)


# ── /radar/proximas — la bandeja «Próximas» (T5) ──────────────────────────

#: De dónde sale ``fecha_prevista``. Hoy tiene un solo valor, y ése es el
#: motivo de que exista: deja escrito en el contrato que la fecha **se lee** de
#: ``ProcurementProject/PlannedPeriod/cbc:StartDate`` y no se calcula. El
#: precedente es ``db/sql_fragments.FECHA_FIN_ORIGEN_SQL``, que nació porque el
#: 94 % del horizonte de renovaciones se estimaba y la UI lo presentaba como
#: fecha firme. Si algún día hay una segunda procedencia, el cliente podrá
#: distinguirlas en vez de enterarse por un cambio silencioso de significado.
FechaPrevistaOrigen = Literal["planned_period_start"]


class RadarProxima(BaseModel):
    """Una compra anunciada que todavía no ha salido a licitación.

    No lleva ``score`` ni ``band``: el scoring del Radar ordena expedientes con
    plazo vivo, y aquí no hay plazo al que presentarse. Puntuar estas filas
    exigiría inventar la dimensión que falta, que es justo lo que ADR-014
    prohíbe; la bandeja se ordena por fecha prevista y lo dice.
    """

    id_externo: str
    titulo: str | None = None
    organo_contratacion: str | None = None
    importe: float | None = None
    #: ``PRE`` o ``CPM``, en crudo. La etiqueta la pone el cliente con su propia
    #: tabla (``web/src/lib/estados.ts``), igual que en el resto de la API.
    estado: str | None = None
    fecha_publicacion: str | None = None
    #: Fecha prevista de la compra, o ``None`` cuando la fuente no la publica —
    #: que es el caso mayoritario. ``None`` significa «sin fecha» y no se
    #: sustituye por una estimación: ver :data:`FechaPrevistaOrigen`.
    fecha_prevista: str | None = None
    ccaa: str | None = None
    cpv: str | None = None
    url: str | None = None
    tecnologia: str | None = None


class RadarProximasResult(BaseModel):
    """La bandeja «Próximas» con su universo declarado.

    ``total`` y ``con_fecha_prevista`` son del universo entero, no de la página
    servida: sin ese denominador el cliente no puede decir «3 de 47 traen
    fecha» sin derivarlo de lo que le llegó, que es la fabricación de analítica
    que prohíbe ADR-014.
    """

    items: list[RadarProxima]
    #: Cuántos expedientes cumplen el filtro en total.
    total: int
    #: De esos ``total``, cuántos traen fecha prevista publicada.
    con_fecha_prevista: int
    limit: int
    offset: int
    #: Los códigos que definen la bandeja, tal como los aplicó el servidor. El
    #: cliente no los reescribe: si mañana el universo cambia, la cabecera de la
    #: pantalla cambia con él en vez de seguir prometiendo lo de ayer.
    estados: list[str]
    fecha_prevista_origen: FechaPrevistaOrigen = "planned_period_start"


@router.get(
    "/proximas",
    summary="Bandeja «Próximas»: anuncios previos y consultas preliminares abiertos",
    responses={
        200: {"description": "Compras anunciadas que aún no han salido a licitación"},
        401: {"description": "No autenticado"},
    },
)
async def get_proximas(
    page: PageParams = Depends(pagina(50)),
    _ctx: Principal = Depends(require_any_auth),
) -> RadarProximasResult:
    """Lista **sólo** ``PRE`` y ``CPM`` abiertos, con su fecha prevista si la hay.

    Los dos códigos salen de ``services.classification.ESTADOS_PRE_LICITACION``
    y no se teclean aquí. «Abierto» es el mismo juicio que en el resto del
    Radar (``shared.estados``): por exclusión de los terminales, no por lista
    blanca.

    Casi todo es ``CPM``: las consultas llegan de su propia sindicación de
    PLACSP, y en la general ``PRE`` es residual. Los dos son voluntarios para el
    órgano: una respuesta con cero elementos no es un fallo del endpoint.
    """
    items, total, con_fecha = await run_db(
        _lic_repo.proximas,
        estados=ESTADOS_PRE_LICITACION,
        limit=page.limit,
        offset=page.offset,
    )
    return RadarProximasResult(
        items=[
            RadarProxima(
                id_externo=str(fila["id_externo"]),
                titulo=fila.get("titulo"),
                organo_contratacion=fila.get("organo_contratacion"),
                importe=fila.get("importe"),
                estado=fila.get("estado"),
                fecha_publicacion=fila.get("fecha_publicacion"),
                # El renombrado es el contrato: la columna se llama
                # `fecha_inicio` porque guarda el inicio de ejecución previsto,
                # y en esta bandeja se lee como «para cuándo está prevista la
                # compra». Es el mismo dato con el nombre que tiene aquí.
                fecha_prevista=fila.get("fecha_inicio"),
                ccaa=fila.get("ccaa"),
                cpv=fila.get("cpv"),
                url=fila.get("url"),
                tecnologia=fila.get("tecnologia"),
            )
            for fila in items
        ],
        total=total,
        con_fecha_prevista=con_fecha,
        limit=page.limit,
        offset=page.offset,
        estados=list(ESTADOS_PRE_LICITACION),
    )


# ── /radar/subcontratas — a quién ofrecerte como subcontrata ──────────────


@router.get(
    "/subcontratas",
    summary="Bandeja «Subcontratas»: lo grande de tu perfil que acaba de ganar otra empresa",
    responses={
        200: {"description": "Adjudicaciones recientes, de la más nueva a la más antigua"},
        401: {"description": "No autenticado"},
    },
)
async def get_subcontratas(
    limit: int = Query(default=100, ge=1, le=200, description="Cuántas, de las más recientes"),
    ctx: Principal = Depends(require_organization()),
) -> BandejaSubcontratas:
    """Sin lo que ha ganado tu organización, sola o en UTE, ni los acuerdos marco."""
    return await run_cpu(
        bandeja_subcontratas,
        int(ctx["organization_id"]),
        _user_id(ctx),
        limit=limit,
    )
