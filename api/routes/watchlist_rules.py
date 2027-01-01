"""Rutas /api/v1/watchlist/rules — reglas de watchlist por criterio.

CRUD de reglas (keyword/CPV/importe/CCAA + frecuencia) persistidas server-side y
preview de matches sobre todo lo que sigue a tiempo. Sustituye el ``localStorage`` del
frontend de mi-watchlist (RFC ux-mi-watchlist; ADR-014 §2). El job de alertas por
frecuencia es un componente aparte (scheduler).

Feature A: el email de entrega de la regla se toma del ctx de sesion OAuth al
crear/editar. Contextos API-key sin email quedan con email=NULL (solo in-app).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Self

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from api.concurrency import run_cpu, run_db
from api.cupo_busqueda import cupo_de_busqueda, techo_segun_texto
from api.routes._cabeceras import IdempotencyKeyConRespuesta
from api.routes.dual_auth import require_any_auth
from api.techo_analitica import techo_sentencia_analitica
from api.tenancy import require_organization, resolve_organization_ctx
from db.audit import log_event
from db.email_supresion import levantar
from db.idempotency import cached_response, store_response
from db.idempotency import scope as idem_scope
from db.repositories.watchlist_rules import (
    AccionEquipo,
    list_rules_rows,
    participar_en_regla,
    set_rule_email,
)
from observability.logging import get_logger
from services.organizations import claim_legacy_scope, get_settings
from services.regla_de_frase import regla_de_frase
from services.vencimientos_de_reglas import VencimientosDeReglas, vencimientos_de_reglas
from services.watchlist_rules import (
    UMBRAL_RUIDO_SEMANAL,
    Frequency,
    RevisionOmitidas,
    SemanaSerie,
    WatchlistRule,
    areas_sin_vigilar,
    comprobar_criterios,
    count_matches,
    count_matches_bounded,
    create_rule,
    delete_rule,
    detalle_con_total,
    list_rules,
    revisar_omitidas,
    serie_semanal,
    update_rule,
)
from shared.audit_events import (
    WATCHLIST_RULE_CREATED,
    WATCHLIST_RULE_DELETED,
    WATCHLIST_RULE_PAUSED_ALL,
    WATCHLIST_RULE_UPDATED,
)
from shared.cache import ainvalidate_organization_scoped
from shared.dto import (
    CreatedId,
    RadarBanda,
    StatusOk,
    TotalCount,
    WatchlistRuleMatch,
    WatchlistRuleMatchesResult,
)
from shared.identity import Principal
from shared.tenant_context import organizacion_de_la_credencial

log = get_logger(__name__)

router = APIRouter(prefix="/watchlist/rules", tags=["watchlist"])


async def _invalidar_ranking(organization_id: int) -> None:
    """El Radar «De mis alertas» sale de estas reglas y su respuesta se cachea.

    La organización entera y no solo quien edita: una regla compartida entra en
    la bandeja de todo el equipo.
    """
    await ainvalidate_organization_scoped("analytics", "scoring", organization_id)


def _auditar(
    event_type: str,
    user_id: int,
    rule_id: int,
    organization_id: int | None,
    **detalle: object,
) -> None:
    """Rastro de una regla. Con organización, en el suyo (CU-32): ids, nunca correos."""
    log_event(
        event_type=event_type,
        user_id=user_id,
        resource=f"org:{organization_id}" if organization_id else None,
        detail={"rule_id": rule_id, **detalle},
    )


def _ctx_email(ctx: Principal) -> str | None:
    """Email del usuario de sesion OAuth; None para API-key (sin email recuperable)."""
    email = ctx.get("email")
    return str(email) if email else None


def _fijar_destino(user_id: int, rule_id: int, email: str, *, activa: bool) -> None:
    """Fija el correo de entrega y, con la regla activa, retira una queja anterior.

    Una queja pausa todas las reglas de la persona: que ella misma vuelva a
    activar o crear una es pedir el correo otra vez. Un rebote no se retira
    aquí: querer recibir no arregla un buzón que no existe.
    """
    set_rule_email(user_id, rule_id, email)
    if activa:
        levantar(email, motivo="queja")


def _user_id(ctx: Principal) -> int:
    """Identidad interna del principal: por ella se resuelven las reglas."""
    return int(ctx["user_id"])


class WatchlistRuleBody(BaseModel):
    """Cuerpo de creacion/edicion de una regla (sin id, con limites de tamano).

    Los seis campos de S4.4 (`tecnologia`, `organo`, `procedimiento`,
    `tipo_contrato`, `banda_min` y `plazo_min_dias`) y los cuatro de v204
    (`max_importe`, `provincia`, `cierre_desde` y `cierre_hasta`) son opcionales
    y `None` significa «este criterio no filtra»: por eso una regla creada antes
    de esas revisiones sigue devolviendo exactamente lo mismo.
    """

    nombre: str | None = Field(default=None, max_length=120)
    keyword: str | None = Field(default=None, max_length=200)
    cpv: str | None = Field(default=None, max_length=20)
    min_importe: float | None = Field(default=None, ge=0)
    ccaa: str | None = Field(default=None, max_length=80)
    frequency: Frequency = "daily"
    active: bool = True
    organization_id: int | None = Field(default=None, ge=1)
    visibility: str = Field(default="private", pattern="^(private|organization)$")
    tecnologia: str | None = Field(default=None, max_length=60)
    organo: str | None = Field(default=None, max_length=200)
    procedimiento: str | None = Field(default=None, max_length=80)
    tipo_contrato: str | None = Field(default=None, max_length=80)
    banda_min: RadarBanda | None = Field(
        default=None,
        description="Banda mínima del Radar. Acota además al universo puntuable "
        "(abiertas y en plazo), que es el conjunto sobre el que el Radar puntúa.",
    )
    plazo_min_dias: int | None = Field(default=None, ge=0, le=365)
    max_importe: float | None = Field(default=None, ge=0)
    provincia: str | None = Field(
        default=None,
        max_length=40,
        description="Nombre de la provincia o isla, de los que da `GET /meta/filters`.",
    )
    cierre_desde: date | None = Field(
        default=None, description="Primer día en que puede acabar el plazo de presentación."
    )
    cierre_hasta: date | None = Field(
        default=None, description="Último día en que puede acabar el plazo, incluido."
    )
    # Los topes de `OrganizationSettings`: la alerta por defecto copia esas listas,
    # y con uno menor no se podría pausar ni editar.
    ccaas: list[str] = Field(default_factory=list, max_length=25)
    provincias: list[str] = Field(default_factory=list, max_length=52)
    cpvs: list[str] = Field(default_factory=list, max_length=50)
    tecnologias: list[str] = Field(default_factory=list, max_length=20)
    excluir_organos: list[str] = Field(default_factory=list, max_length=20)
    excluir_cpvs: list[str] = Field(default_factory=list, max_length=20)
    webhook_id: int | None = Field(
        default=None,
        ge=1,
        description="Webhook concreto de la organización (p.ej. canal de Slack/Teams) al que enrutar esta regla compartida.",
    )

    @model_validator(mode="after")
    def _criterios_posibles(self) -> Self:
        regla = self.to_rule()
        # Si el PUT omite `visibility` (p. ej. al pausar una regla compartida),
        # su default "private" no debe rechazar `webhook_id` antes de consultar
        # la visibilidad guardada en BD; `put_rule` valida la efectiva.
        if "visibility" not in self.model_fields_set and regla.webhook_id is not None:
            regla = regla.model_copy(update={"visibility": "organization"})
        comprobar_criterios(regla)
        return self

    def to_rule(self) -> WatchlistRule:
        return WatchlistRule(**self.model_dump())


class EquipoRegla(BaseModel):
    """La suscripción propia es privada; la responsabilidad y la revisión son del equipo."""

    propia: bool
    suscrita: bool
    solo_urgentes: bool
    escalado: bool
    responsable_id: int | None
    responsable_nombre: str | None
    soy_responsable: bool
    ultimo_aviso: int | None
    revisada: bool


class WatchlistRuleOut(WatchlistRule):
    """Regla devuelta al cliente, enriquecida con el conteo real de matches.

    Sin defaults (nota de modelado del backlog de contrato): una regla listada
    siempre trae ``id``, su conteo y el email de entrega (posiblemente null).
    """

    id: int
    # Licitaciones a tiempo que casan con la regla: ni duplicadas, ni cerradas,
    # ni fuera de plazo (``services.watchlist_rules._rule_clauses``).
    # Conteo ACOTADO (ver ``count_matches_bounded``): saturado en
    # ``MATCH_COUNT_CAP``. El listado no puede permitirse un COUNT(*) exacto por
    # regla, así que este número significa «al menos tantas» cuando llega al
    # tope, y la UI lo pinta como «999+». El exacto vive en el detalle
    # (``/{rule_id}/matches``), que se pide de una regla cada vez.
    match_count: int
    email: str | None  # Solo se devuelve al titular.
    equipo: EquipoRegla | None = None


class ReglaSugerida(WatchlistRule):
    """Un área del ámbito de la organización que ninguna regla vigila, lista para crearla."""

    match_count: int  # Acotado, como el de ``WatchlistRuleOut``.


class WatchlistRulesResult(BaseModel):
    """Listado de reglas del usuario (contrato tipado del GET)."""

    items: list[WatchlistRuleOut]
    sugeridas: list[ReglaSugerida] = Field(default_factory=list)


def _rules_with_counts(user_id: int, organization_id: int) -> list[WatchlistRuleOut]:
    """Lista las reglas del usuario con su conteo real de matches y email de entrega."""
    rows_raw = list_rules_rows(user_id, organization_id)

    rules = [
        WatchlistRule(
            id=r.get("id"),
            user_id=user_id,
            nombre=r.get("nombre"),
            keyword=r.get("keyword"),
            cpv=r.get("cpv"),
            min_importe=r.get("min_importe"),
            ccaa=r.get("ccaa"),
            frequency=r.get("frequency") or "daily",
            active=bool(r.get("active", 1)),
            # Sin estas dos, toda regla compartida salía como privada.
            organization_id=r.get("organization_id"),
            visibility=r.get("visibility") or "private",
            tecnologia=r.get("tecnologia"),
            organo=r.get("organo"),
            procedimiento=r.get("procedimiento"),
            tipo_contrato=r.get("tipo_contrato"),
            banda_min=r.get("banda_min"),
            plazo_min_dias=r.get("plazo_min_dias"),
            max_importe=r.get("max_importe"),
            provincia=r.get("provincia"),
            cierre_desde=r.get("cierre_desde"),
            cierre_hasta=r.get("cierre_hasta"),
            ccaas=list(r.get("ccaas") or []),
            provincias=list(r.get("provincias") or []),
            cpvs=list(r.get("cpvs") or []),
            tecnologias=list(r.get("tecnologias") or []),
            excluir_organos=list(r.get("excluir_organos") or []),
            excluir_cpvs=list(r.get("excluir_cpvs") or []),
            webhook_id=r.get("webhook_id"),
        )
        for r in rows_raw
    ]
    # Un único viaje para TODAS las reglas y con techo. Antes esto era un
    # ``count_matches(rule)`` dentro del bucle: N escaneos secuenciales sobre
    # ~1,6M filas y N conexiones del pool en una sola petición, con 30 s de
    # ``statement_timeout`` para todo el conjunto.
    counts = count_matches_bounded(rules)
    return [
        WatchlistRuleOut(
            **rule.model_dump(),
            match_count=count,
            email=r.get("email") if r.get("propia") else None,
            equipo=EquipoRegla(
                propia=bool(r.get("propia")),
                suscrita=bool(r.get("suscrita") and not r.get("propia")),
                solo_urgentes=bool(r.get("solo_urgentes")),
                escalado=bool(r.get("escalado")),
                responsable_id=r.get("responsable_id"),
                responsable_nombre=r.get("responsable_nombre"),
                soy_responsable=r.get("responsable_id") == user_id,
                ultimo_aviso=r.get("ultimo_aviso_equipo"),
                revisada=bool(r.get("revisada")),
            )
            if rule.visibility == "organization"
            else None,
        )
        for rule, count, r in zip(rules, counts, rows_raw, strict=True)
    ]


def _listado(user_id: int, organization_id: int) -> WatchlistRulesResult:
    items = _rules_with_counts(user_id, organization_id)
    areas = areas_sin_vigilar(get_settings(user_id, organization_id), items)
    return WatchlistRulesResult(
        items=items,
        sugeridas=[
            ReglaSugerida(**area.model_dump(), match_count=n)
            for area, n in zip(areas, count_matches_bounded(areas), strict=True)
        ],
    )


@router.get("", summary="Listar reglas del usuario (con conteo real de matches)")
async def get_rules(
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_organization()),
) -> WatchlistRulesResult:
    user_id = _user_id(ctx)
    if organization_id is not None:
        await run_db(claim_legacy_scope, user_id)
    return await run_db(_listado, user_id, ctx["organization_id"])


@router.get(
    "/vencimientos",
    summary="Contratos del mercado de tus reglas que se acaban",
    dependencies=[Depends(techo_sentencia_analitica)],
)
async def get_vencimientos(
    ctx: Principal = Depends(require_organization()),
    limit: int = Query(default=4, ge=1, le=50),
) -> VencimientosDeReglas:
    """Los de los próximos doce meses, sin repetir y lo que antes acaba, primero."""

    def _leer() -> VencimientosDeReglas:
        reglas = list_rules(_user_id(ctx), ctx["organization_id"])
        return vencimientos_de_reglas([r for r in reglas if r.active], limit=limit)

    return await run_db(_leer)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Crear una regla",
    responses={409: {"description": "La persona llegó al máximo de reglas"}},
)
async def post_rule(
    body: WatchlistRuleBody,
    idempotency_key: IdempotencyKeyConRespuesta = None,
    ctx: Principal = Depends(require_any_auth),
) -> CreatedId:
    ctx = await resolve_organization_ctx(ctx, body.organization_id, write=True)
    user_id = _user_id(ctx)
    email = _ctx_email(ctx)
    rule = body.to_rule()
    organization_id = ctx["organization_id"]

    ambito = idem_scope("watchlist_rules", actor=str(user_id), organization_id=organization_id)

    def _validar_webhook(webhook_id: int | None, org_id: int) -> None:
        if webhook_id is None:
            return
        from db.repositories.webhooks import WebhookRepository

        if WebhookRepository().get_by_id(webhook_id, organization_id=org_id) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="El webhook seleccionado no pertenece a esta organización.",
            )

    def _create() -> dict[str, int]:
        """Clave, alta de la regla y guardado, en UN salto al threadpool."""
        cacheada = cached_response(idempotency_key, ambito)
        if cacheada is not None:
            return {"id": int(cacheada["id"])}
        if rule.webhook_id is not None and body.visibility != "organization":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Solo las reglas compartidas con el equipo pueden enviarse a un webhook.",
            )
        _validar_webhook(rule.webhook_id, organization_id)
        rule_id = create_rule(
            user_id,
            rule,
            organization_id=organization_id,
            visibility=body.visibility,
        )
        if email is not None:
            _fijar_destino(user_id, rule_id, email, activa=rule.active)
        _auditar(
            WATCHLIST_RULE_CREATED,
            user_id,
            rule_id,
            organization_id,
            frequency=rule.frequency,
        )
        payload = CreatedId(id=rule_id).model_dump(mode="json")
        store_response(idempotency_key, ambito, payload)
        return payload

    creado = await run_db(_create)
    await _invalidar_ranking(organization_id)
    log.info("watchlist_rule_created", rule_id=creado["id"], has_email=email is not None)
    return CreatedId(**creado)


@router.put(
    "/{rule_id}",
    summary="Actualizar una regla propia",
    responses={409: {"description": "Encenderla pasaría del máximo de reglas de la persona"}},
)
async def put_rule(
    rule_id: int,
    body: WatchlistRuleBody,
    ctx: Principal = Depends(require_any_auth),
) -> StatusOk:
    ctx = await resolve_organization_ctx(ctx, body.organization_id, write=True)
    user_id = _user_id(ctx)
    email = _ctx_email(ctx)
    organization_id = ctx["organization_id"]

    def _update() -> bool:
        rule = body.to_rule()
        # Solo si viene en el cuerpo: su default "private" despublicaría la regla
        # compartida que alguien pausa sin mandarla.
        visibility = body.visibility if "visibility" in body.model_fields_set else None
        if rule.webhook_id is not None:
            from db.repositories.watchlist_rules import fila_de_regla
            from db.repositories.webhooks import WebhookRepository

            vis_efectiva = visibility
            if vis_efectiva is None:
                existente = fila_de_regla(rule_id)
                vis_efectiva = (
                    str(existente.get("visibility") or "private") if existente else "private"
                )
            if vis_efectiva != "organization":
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Solo las reglas compartidas con el equipo pueden enviarse a un webhook.",
                )
            if (
                WebhookRepository().get_by_id(rule.webhook_id, organization_id=organization_id)
                is None
            ):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="El webhook seleccionado no pertenece a esta organización.",
                )
        ok = update_rule(user_id, rule_id, rule, organization_id, visibility=visibility)
        if not ok:
            return False
        if email is not None:
            _fijar_destino(user_id, rule_id, email, activa=rule.active)
        # ``active`` dice si el cambio fue pausarla, que corta el correo igual que borrarla.
        _auditar(
            WATCHLIST_RULE_UPDATED,
            user_id,
            rule_id,
            organization_id,
            active=rule.active,
            frequency=rule.frequency,
        )
        return True

    ok = await run_db(_update)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Regla no encontrada.")
    await _invalidar_ranking(organization_id)
    return StatusOk(status="ok")


class ParticipacionRegla(BaseModel):
    """Acción personal, nunca en nombre de otro miembro. Solo avisos en la campana."""

    model_config = ConfigDict(extra="forbid")
    organization_id: int = Field(ge=1)
    accion: AccionEquipo
    ultimo_aviso: int | None = Field(default=None, ge=1)


@router.put("/{rule_id}/equipo", summary="Suscribirme o revisar los avisos de una regla compartida")
async def put_equipo(
    rule_id: int,
    body: ParticipacionRegla,
    ctx: Principal = Depends(require_any_auth),
) -> StatusOk:
    ctx = await resolve_organization_ctx(ctx, body.organization_id, write=True)
    if organizacion_de_la_credencial() is not None:
        raise HTTPException(status_code=403, detail="Usa una credencial personal.")
    resultado = await run_db(
        participar_en_regla,
        _user_id(ctx),
        ctx["organization_id"],
        rule_id,
        body.accion,
        body.ultimo_aviso,
    )
    if resultado == "ausente":
        raise HTTPException(status_code=404, detail="Regla compartida no encontrada.")
    if resultado == "conflicto":
        raise HTTPException(status_code=409, detail="Actualiza la regla y revisa su responsable.")
    return StatusOk(status="ok")


@router.delete("/{rule_id}", summary="Eliminar una regla propia")
async def delete_rule_route(
    rule_id: int,
    ctx: Principal = Depends(require_organization(write=True)),
) -> StatusOk:
    organization_id = ctx["organization_id"]
    user_id = _user_id(ctx)

    def _delete() -> bool:
        ok = delete_rule(user_id, rule_id, organization_id)
        if ok:
            _auditar(WATCHLIST_RULE_DELETED, user_id, rule_id, organization_id)
        return ok

    ok = await run_db(_delete)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Regla no encontrada.")
    await _invalidar_ranking(organization_id)
    return StatusOk(status="ok")


@router.get(
    "/{rule_id}/matches",
    summary="Licitaciones que coinciden con una regla",
    dependencies=[Depends(techo_sentencia_analitica)],
)
async def get_rule_matches(
    request: Request,
    rule_id: int,
    ctx: Principal = Depends(require_organization()),
    limit: int = Query(default=50, ge=1, le=200),
) -> WatchlistRuleMatchesResult:
    reglas = await run_db(list_rules, _user_id(ctx), ctx["organization_id"])
    by_id = {r.id: r for r in reglas}
    rule = by_id.get(rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Regla no encontrada.")
    ejecutar = run_cpu if rule.banda_min else run_db
    async with cupo_de_busqueda(request, ctx, rule.keyword):
        items, total = await ejecutar(detalle_con_total, rule, limit)
    return WatchlistRuleMatchesResult(
        items=[WatchlistRuleMatch(**item) for item in items], total=total
    )


class SemanaMatches(BaseModel):
    """Coincidencias de una semana. `semana` es el lunes, en ISO."""

    semana: str
    n: int


class PreviewResult(TotalCount):
    """Conteo de la regla más su serie de ruido (F5.5).

    Hereda de `TotalCount` para que `total` siga significando y llamándose lo
    mismo: los tres campos nuevos son **aditivos** y un cliente antiguo sigue
    leyendo la respuesta que leía.
    """

    #: Ocho semanas, antiguas primero, incluidas las de cero coincidencias. Una
    #: serie que sólo trae las semanas con datos se lee como constante.
    serie_semanal: list[SemanaMatches] = Field(default_factory=list)
    #: El umbral que se aplicó, declarado en vez de repetido en la UI.
    umbral_semanal: int = UMBRAL_RUIDO_SEMANAL
    #: La media de la serie, que es la que se compara con el umbral.
    media_semanal: float = 0.0
    #: `True` si la media semanal de la serie supera el umbral. Lo decide el
    #: servidor y no el cliente para que el aviso no dependa de qué pantalla
    #: lo pinte.
    ruido_alto: bool = False
    revision: RevisionOmitidas | None = None
    #: Con ``frase``: la regla que se entendió, para crearla tal cual. ``None`` si
    #: la frase no dice ningún criterio.
    regla: WatchlistRule | None = None
    #: Lo que la frase dice y una regla no sabe guardar, en palabras.
    sin_guardar: list[str] = Field(default_factory=list)
    #: Con ``frase``: las últimas publicadas de las ``total``.
    muestra: list[WatchlistRuleMatch] = Field(default_factory=list)


#: Coincidencias que acompañan a una frase: las que caben dibujadas.
MUESTRA_PREVIEW = 30


class PreviewBody(WatchlistRuleBody):
    """Los criterios de una regla o la frase de la que salen."""

    frase: str | None = Field(
        default=None,
        min_length=1,
        # El de ``keyword``, donde puede acabar entera.
        max_length=200,
        description="«SAP en Cataluña de más de 100K». Con ella los demás criterios se ignoran.",
    )


@router.post(
    "/preview",
    summary="Conteo de matches de unos criterios sin guardar",
    dependencies=[Depends(techo_sentencia_analitica)],
)
async def preview_matches(
    request: Request,
    body: PreviewBody,
    _ctx: Principal = Depends(require_any_auth),
    comparar_regla_id: Annotated[int | None, Query(ge=1)] = None,
) -> PreviewResult:
    """Cuántos expedientes casan hoy y cuántos casaron cada una de las últimas
    ocho semanas.

    `total` son los que siguen a tiempo, los mismos que listará el detalle. No
    responde a la otra pregunta de quien crea una regla —«¿cuánto correo me va
    a llegar?»—: esa es la serie, que cuenta por semana de publicación.
    """
    ctx = await resolve_organization_ctx(_ctx, body.organization_id)
    textos, guardada = [body.frase or body.keyword], None
    if body.frase is None and comparar_regla_id is not None:
        visibles = await run_db(list_rules, _user_id(ctx), ctx["organization_id"])
        guardada = next((r for r in visibles if r.id == comparar_regla_id), None)
        if guardada is None:
            raise HTTPException(status_code=404, detail="Regla no encontrada.")
        textos.append(guardada.keyword)
    async with cupo_de_busqueda(request, ctx, *textos):
        if body.frase is None:
            return await _previa_de_criterios(body, ctx, guardada)
        try:
            return await run_db(_previa_de_frase, body.frase)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc


async def _previa_de_criterios(
    body: PreviewBody, ctx: Principal, guardada: WatchlistRule | None
) -> PreviewResult:
    user_id, org_id = _user_id(ctx), ctx["organization_id"]
    regla = body.to_rule().model_copy(update={"organization_id": org_id, "user_id": user_id})
    if guardada is not None and "visibility" not in body.model_fields_set:
        regla.visibility = guardada.visibility
    # Con `banda_min` el conteo puntúa el universo con el scorer del Radar
    # (pandas): va al carril de CPU, como el ranking y el preview del perfil, y
    # no al pool general que comparten las lecturas baratas.
    contar = run_cpu if regla.banda_min else run_db
    total = await contar(count_matches, regla)
    serie = await contar(serie_semanal, regla)
    media = _media_semanal(serie)
    revision = None
    if guardada is not None:
        ejecutar = run_cpu if guardada.banda_min or regla.banda_min else run_db
        revision = await ejecutar(revisar_omitidas, user_id, org_id, guardada, regla, media)
    return PreviewResult(
        total=total,
        serie_semanal=[SemanaMatches(**s) for s in serie],
        umbral_semanal=UMBRAL_RUIDO_SEMANAL,
        media_semanal=media,
        ruido_alto=media > UMBRAL_RUIDO_SEMANAL,
        revision=revision,
    )


def _media_semanal(serie: list[SemanaSerie]) -> float:
    return (sum(int(s["n"]) for s in serie) / len(serie)) if serie else 0.0


def _previa_de_frase(frase: str) -> PreviewResult:
    """La regla que sale de una frase, cuántas entrarían hoy y las últimas.

    ``ValueError`` si la frase se contradice («hasta 100K y más de 500K»).
    """
    leida = regla_de_frase(frase)
    regla = leida.regla
    if regla is None:
        return PreviewResult(total=0, sin_guardar=leida.sin_guardar)
    comprobar_criterios(regla)
    if regla.keyword:
        techo_segun_texto(regla.keyword)
    muestra, total = detalle_con_total(regla, MUESTRA_PREVIEW)
    serie = serie_semanal(regla)
    media = _media_semanal(serie)
    return PreviewResult(
        total=total,
        serie_semanal=[SemanaMatches(**s) for s in serie],
        media_semanal=media,
        ruido_alto=media > UMBRAL_RUIDO_SEMANAL,
        regla=regla,
        sin_guardar=leida.sin_guardar,
        muestra=[WatchlistRuleMatch(**item) for item in muestra],
    )


# ── Baja desde el correo ────────────────────────────────────────────────────


@router.get(
    "/baja",
    response_model=StatusOk,
    summary="Pausar todas las reglas desde el enlace del pie de un digest",
    responses={
        303: {"description": "Redirige a Mi Watchlist con las reglas ya pausadas"},
        403: {"description": "Firma inválida"},
    },
)
async def baja_alertas(
    k: str = Query(..., min_length=8, max_length=64, description="Clave firmada del destinatario"),
    t: str = Query(..., min_length=8, max_length=200, description="Firma HMAC (kid.sig)"),
) -> RedirectResponse | StatusOk:
    """Pausa las reglas de quien pulsa el enlace de baja del digest.

    Sin sesión a propósito: quien quiere dejar de recibir correo no quiere
    antes hacer login. Lo que autoriza es la firma HMAC de la clave (ver
    ``services/email_digest.py``). No borra nada —las reglas quedan en pausa
    y se reactivan desde Mi Watchlist— y por eso, cuando se conoce el sitio,
    responde con una redirección a esa pantalla en vez de con JSON.
    """
    valida, pausadas, destino = await run_db(_pausar_por_enlace, k, t)
    if not valida:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Enlace no válido.")
    log.info("watchlist_rules_baja", clave=k[:8], pausadas=pausadas)
    if destino:
        return RedirectResponse(destino, status_code=status.HTTP_303_SEE_OTHER)
    return StatusOk(status="ok")


def _pausar_por_enlace(k: str, t: str) -> tuple[bool, int, str | None]:
    """Verificación, pausa y destino en un solo salto al threadpool.

    La verificación de la firma es HMAC (CPU) y la pausa es una escritura:
    las dos fuera de ``run_db`` correrían en el event loop. Devuelve
    ``(firma_valida, reglas_pausadas, destino)`` en vez de lanzar, porque
    ``HTTPException`` pertenece al handler y no al trabajo despachado. La
    comparten el GET (la persona que pulsa el enlace del pie) y el POST (el
    cliente de correo que ejecuta la baja en un clic).
    """
    from services.app_urls import url_absoluta
    from services.email_digest import verificar_token_de_baja
    from services.watchlist_rules import deactivate_all_for_user

    if not verificar_token_de_baja(k, t):
        return False, 0, None
    pausadas = deactivate_all_for_user(k)
    # Sin sesión ni organización: la firma autoriza a la clave, que es el actor.
    log_event(
        event_type=WATCHLIST_RULE_PAUSED_ALL,
        actor=k,
        detail={"pausadas": pausadas, "via": "enlace_de_baja"},
    )
    return True, pausadas, url_absoluta(f"/mi-watchlist?baja={pausadas}")


@router.post(
    "/baja",
    response_model=StatusOk,
    summary="Baja en un clic desde el cliente de correo (RFC 8058)",
    responses={403: {"description": "Firma inválida"}},
)
async def baja_alertas_un_clic(
    k: str = Query(..., min_length=8, max_length=64, description="Clave firmada del destinatario"),
    t: str = Query(..., min_length=8, max_length=200, description="Firma HMAC (kid.sig)"),
) -> StatusOk:
    """La misma baja que el GET, para el POST que hace el cliente de correo.

    Los digests salen con ``List-Unsubscribe: <esta URL>`` y
    ``List-Unsubscribe-Post: List-Unsubscribe=One-Click``
    (``observability/mailer.py``). Gmail, Yahoo y Outlook ejecutan esa baja
    con un ``POST`` a la URL, cuerpo ``List-Unsubscribe=One-Click`` y sin
    cookies ni sesión; RFC 8058 exige responder 2xx y **no** redirigir, porque
    el cliente de correo no sigue la redirección y daría la baja por fallida.
    Autoriza lo mismo que el GET: la firma HMAC de la clave.
    """
    valida, pausadas, _destino = await run_db(_pausar_por_enlace, k, t)
    if not valida:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Enlace no válido.")
    log.info("watchlist_rules_baja_un_clic", clave=k[:8], pausadas=pausadas)
    return StatusOk(status="ok")
