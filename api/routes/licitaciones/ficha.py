"""Familia **ficha**: el expediente como objeto.

El detalle, sus parecidos y la comparación entre varios. El detalle no cuelga
de ``router`` sino de ``router_detalle``, declarado unas líneas más abajo con
el motivo al lado: su ruta es glotona y tiene que registrarse la última de
todas.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)
from pydantic import BaseModel, Field, field_validator

from api.cache_http import cache_response
from api.concurrency import run_db
from api.identidad import id_vigente, resolver_id_externo
from api.routes.dual_auth import require_any_auth
from api.routes.licitaciones._base import (
    _adj_repo,
    _lic_repo,
)
from api.routes.licitaciones.modelos import (
    AdjudicatarioOut,
    FondosPublicados,
    LicitacionDetail,
    LoteOut,
)
from api.scopes import lee_el_tablero
from api.tenancy import require_organization
from db.repositories import dedupe as _dedupe_repo
from db.repositories.adjudicaciones import AdjudicacionFichaRow
from db.repositories.licitaciones import FilaContacto, FilaLoteFicha, contacto_de, lotes_de
from db.repositories.resultados import sin_adjudicar_de
from observability.logging import get_logger
from services.comparador_fichas import (
    MAX_EXPEDIENTES as MAX_EXPEDIENTES_COMPARAR,
)
from services.comparador_fichas import (
    ComparacionFichas,
    comparar,
)
from services.competitive.competencia_esperada import (
    CompetenciaEsperada,
    competencia_esperada,
)
from services.competitive.historial_propio import HistorialPropio, historial_propio
from services.dossier_licitacion import dossier_pdf
from services.go_no_go import GoNoGoChecklist, checklist_de_licitacion
from services.marcos import marco_de_licitacion
from services.modificaciones import modificaciones_de_licitacion
from services.novedades import NovedadesDeFicha, visita_a_ficha
from services.pago_administraciones import pago_de_licitacion
from services.relanzamientos import convocatoria_anterior
from shared.dto import (
    ConvocatoriaAnterior,
    LoteSinAdjudicar,
    MarcoDeLicitacion,
    ModificacionesDeLicitacion,
    PagoAdministracion,
    SafeStr,
)
from shared.fondos_ue import hay_fondos_ue, nombres_de_programas
from shared.identity import Principal
from shared.tender_facts import TenderFactSheet

log = get_logger(__name__)

router = APIRouter(tags=["licitaciones"])


#: Router aparte **sólo** para `GET /licitaciones/{id_externo:path}`.
#:
#: Un `id_externo` de PLACSP lleva barras y espacios ("PA-S 2026/000058"), así
#: que el detalle necesita el conversor `:path`. Pero `:path` es glotón:
#: `/licitaciones/{id:path}` también casa con `/licitaciones/X/eventos` y con
#: todos los demás hijos, y el que se declara antes gana. Por eso esta ruta se
#: registra en un router propio que `api/app.py` incluye **el último de todos**,
#: después de `eventos`, `predicciones` y `ask`, que también cuelgan de
#: `/licitaciones/{...}` y viven en otros módulos.
#:
#: Antes esto era un `app.add_api_route(..., include_in_schema=False)` al final
#: de `api/app.py`: funcionaba, pero (a) dejaba el detalle **fuera del esquema**
#: con la forma correcta —el spec publicaba la variante de segmento simple, que
#: es la que se rompe con esos ids—, (b) metía conocimiento de una ruta
#: concreta en el ensamblado de la aplicación y (c) su corrección dependía de
#: un orden que nadie comprobaba. Ahora el orden lo fija
#: `tests/test_licitaciones_identificador.py`.
router_detalle = APIRouter(tags=["licitaciones"])


# ── /licitaciones/{id_externo} ────────────────────────────────────────────
# Va en `router_detalle` y no en `router`: ver el comentario de ese router.


@router_detalle.get(
    "/licitaciones/{id_externo:path}",
    response_model=LicitacionDetail,
    summary="Detalle de una licitación",
    responses={
        200: {"description": "Detalle completo"},
        304: {"description": "Not Modified (ETag coincide)"},
        401: {"description": "API key inválida"},
        404: {"description": "No encontrado"},
    },
)
async def get_licitacion(
    _ctx: Principal = Depends(require_any_auth),
    id_externo: str = Depends(resolver_id_externo),
) -> Any:
    """Devuelve todos los campos de una licitación por su ID externo.

    Soporta caching via ETag / If-None-Match. Un id anterior a una re-key se
    resuelve por `licitaciones_id_anterior` (ver `resolver_id_externo`).
    """
    data = await run_db(_lic_repo.get_by_id, id_externo)
    if data is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrado.")

    # Sin ETag ni `Cache-Control` propios: los pone `ETagMiddleware`
    # (`api/middleware.py`), que ya hashea el cuerpo de todo JSON y contesta el
    # 304 por su cuenta.
    #
    # Este handler tenía los suyos y no servían de nada. Medido: la respuesta
    # 200 salía con **dos** valores en la cabecera `ETag` —el del handler y el
    # del middleware—, y el 304 lo contestaba siempre el middleware, porque
    # `_check_etag` comparaba con `==` exacto contra su propio hash mientras el
    # cliente devolvía los dos. O sea que la rama 304 de aquí no se ejecutaba
    # nunca, y el `Cache-Control: private, max-age=60` que ponía lo sobrescribía
    # el middleware en cada respuesta. Dos implementaciones de lo mismo en una
    # ruta, y la que se leía en el código era la que no corría.

    def _relacionados() -> tuple[
        str | None,
        list[FilaLoteFicha],
        list[AdjudicacionFichaRow],
        ModificacionesDeLicitacion,
        FilaContacto | None,
        PagoAdministracion | None,
        list[LoteSinAdjudicar],
        ConvocatoriaAnterior | None,
    ]:
        # Las lecturas que cuelgan del expediente, en un solo salto al
        # threadpool: son independientes y cada `run_db` es una espera más.
        return (
            _dedupe_repo.canonical_for(id_externo),
            lotes_de(id_externo),
            _adj_repo.list_for_licitacion(id_externo),
            modificaciones_de_licitacion(id_externo),
            # El correo puede ser de una persona: se enseña a quien prepara la oferta,
            # no se reparte a una integración.
            contacto_de(id_externo) if _ctx.get("auth_method") == "session" else None,
            pago_de_licitacion(id_externo),
            sin_adjudicar_de(id_externo),
            convocatoria_anterior(id_externo),
        )

    (
        canonica,
        lotes,
        adjudicaciones,
        modificaciones,
        contacto,
        pago,
        sin_adjudicar,
        anterior,
    ) = await run_db(_relacionados)
    campos = {k: data.get(k) for k in LicitacionDetail.model_fields}
    campos["contacto"] = contacto
    if data["fondos_codigos"] or data["fondos_programa"]:
        campos["fondos"] = FondosPublicados(
            europeos=hay_fondos_ue(data["fondos_codigos"]),
            programas=nombres_de_programas(data["fondos_codigos"]),
            descripcion=data["fondos_programa"],
        )
    campos["republicacion_de"] = canonica
    campos["lotes"] = [LoteOut(**lote) for lote in lotes]
    campos["adjudicatarios"] = [
        AdjudicatarioOut(
            nombre=str(fila.get("nombre") or "Adjudicatario sin nombre publicado"),
            nif=fila.get("nif"),
            importe_adjudicado=fila.get("importe_adjudicado"),
            n_ofertas_recibidas=fila.get("n_ofertas_recibidas"),
            # La fuente guarda a veces la hora; la ficha habla de días.
            fecha_adjudicacion=(
                str(fila["fecha_adjudicacion"])[:10] if fila.get("fecha_adjudicacion") else None
            ),
            lote_numero=fila.get("lote_numero"),
            lote_titulo=fila.get("lote_titulo"),
        )
        for fila in adjudicaciones
    ]
    campos["modificaciones"] = modificaciones
    campos["pago"] = pago
    campos["sin_adjudicar"] = sin_adjudicar
    campos["parece_relanzar_a"] = anterior
    # `model_validate` y no `**campos`: cada valor sale de `dict.get` como
    # opcional, y es pydantic quien decide si un `None` cabe en el campo.
    return LicitacionDetail.model_validate(campos)


# ── /licitaciones/{id_externo}/similares ─────────────────────────────────


class SimilarOut(BaseModel):
    """Un expediente propuesto como predecesor o similar (C1.3)."""

    id_externo: str
    titulo: str
    organo_contratacion: str | None = None
    cpv: str | None = None
    importe: float | None = None
    estado: str | None = None
    fecha_publicacion: str | None = None
    #: Parecido con el expediente consultado, en la escala del `metodo`.
    score: float
    # Solo el predecesor los trae: son la información accionable —quién es el
    # incumbente y a qué precio ganó— y por eso no se rellenan en los similares,
    # donde no hay una adjudicación que los respalde.
    adjudicatario: str | None = None
    importe_adjudicado: float | None = None
    fecha_adjudicacion: str | None = None
    #: Baja del predecesor, calculada sobre base sin IVA cuando la fila la trae
    #: (C1.1). `None` si no se puede calcular sin mezclar bases.
    baja_pct: float | None = None


class SimilaresResult(BaseModel):
    """Predecesor y expedientes parecidos."""

    licitacion_id: str
    # `None` = no hay ninguno que cumpla mismo órgano + mismo CPV4 +
    # anterioridad. **No se rellena con «el más parecido»**: proponer un
    # incumbente equivocado hace que alguien prepare su oferta contra un
    # competidor que no existe.
    predecesor: SimilarOut | None = None
    similares: list[SimilarOut] = Field(default_factory=list)
    #: `embedding` | `fts`. Sin embeddings instalados el orden es peor, y una
    #: lista ordenada por un criterio que el consumidor no conoce no se puede
    #: interpretar.
    metodo: str = "fts"
    #: Candidatos evaluados. Sin él, `similares: []` no distingue «no hay nada
    #: parecido» de «no había contra qué comparar».
    n: int = 0


@router.get(
    "/licitaciones/{id_externo:path}/similares",
    response_model=SimilaresResult,
    summary="Predecesor y expedientes similares",
)
@cache_response(ttl=3600, user_scoped=False, hasta_ingesta=True)
async def get_similares(
    _ctx: Principal = Depends(require_any_auth),
    id_externo: str = Depends(resolver_id_externo),
    limit: int = Query(10, ge=1, le=50, description="Máximo de similares"),
) -> SimilaresResult:
    """¿Este contrato ya se licitó antes? ¿Quién lo tiene hoy?

    `services/embeddings.py` sabía buscar textos parecidos desde siempre y
    ninguna ruta lo exponía (hecho 3 del plan complementario). Esta lo hace, con
    dos preguntas separadas porque tienen listones de evidencia distintos: ver
    `services/similares.py`.
    """
    from services.similares import buscar

    resultado = await run_db(buscar, id_externo, max_similares=limit)
    if resultado is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrado.")

    # `asdict` y no `vars`: `Candidato` es un dataclass con `slots`, sin
    # `__dict__`, y `vars()` respondía 500 en cuanto había un predecesor o un
    # similar. Los campos internos del candidato (la identidad del
    # adjudicatario, NIF incluido) no están en `SimilarOut` y no salen.
    return SimilaresResult(
        licitacion_id=resultado.licitacion_id,
        predecesor=(SimilarOut(**asdict(resultado.predecesor)) if resultado.predecesor else None),
        similares=[SimilarOut(**asdict(c)) for c in resultado.similares],
        metodo=resultado.metodo,
        n=resultado.n,
    )


# ── /licitaciones/{id_externo}/competencia-esperada ──────────────────────


@router.get(
    "/licitaciones/{id_externo:path}/competencia-esperada",
    response_model=CompetenciaEsperada,
    summary="Competencia esperada: cuántos se presentarán, quién lo tiene y contra quién",
    responses={
        403: {"description": "No perteneces a esa organización"},
        404: {"description": "No encontrado"},
    },
)
# Por usuario y organización (`user_scoped` por defecto): la respuesta saca de
# los rivales a la organización que mira y declara su cuota aparte.
@cache_response(ttl=300)
async def get_competencia_esperada(
    _ctx: Principal = Depends(require_organization()),
    id_externo: str = Depends(resolver_id_externo),
) -> CompetenciaEsperada:
    """Lo que se viene a preguntar al abrir el expediente, sobre su propio segmento.

    Ofertas esperadas (la media del CPV-4 es la de la dimensión `competencia`
    del score; con muestra, afinada al órgano), el incumbente (el predecesor de
    `/similares`) y quién gana en el segmento con su cuota sobre lo adjudicado
    en él, más las bajas de referencia. Cada sección declara su universo, su
    ventana y su `n`; ver `services/competitive/competencia_esperada.py`.
    """
    resultado = await run_db(
        competencia_esperada,
        id_externo,
        organization_id=int(_ctx["organization_id"]),
    )
    if resultado is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrado.")
    return resultado


# ── /licitaciones/{id_externo}/checklist ─────────────────────────────────


@router.get(
    "/licitaciones/{id_externo:path}/checklist",
    response_model=GoNoGoChecklist,
    summary="¿Cumplo? Los requisitos del expediente contra la capacidad de la organización",
    responses={
        403: {"description": "No perteneces a esa organización"},
        404: {"description": "No encontrado"},
    },
)
async def get_checklist_licitacion(
    _ctx: Principal = Depends(require_organization()),
    id_externo: str = Depends(resolver_id_externo),
) -> GoNoGoChecklist:
    """El checklist de `/pursuits/{id}/checklist` sin tener que abrir la oportunidad.

    Sin caché: quien declara una certificación en su capacidad vuelve a la
    ficha esperando ver el cambio.
    """
    checklist = await run_db(
        checklist_de_licitacion,
        int(_ctx["user_id"]),
        id_externo,
        organization_id=int(_ctx["organization_id"]),
    )
    if checklist is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrado.")
    return checklist


# ── /licitaciones/{id_externo}/historial-propio ──────────────────────────


@router.get(
    "/licitaciones/{id_externo:path}/historial-propio",
    response_model=HistorialPropio,
    summary="Lo que tu organización ha ganado con este órgano y en este CPV",
    responses={
        403: {"description": "No perteneces a esa organización"},
        404: {"description": "No encontrado"},
    },
)
# Sin caché: quien acaba de declarar su NIF vuelve a la ficha esperando verlo.
async def get_historial_propio(
    _ctx: Principal = Depends(require_organization()),
    id_externo: str = Depends(resolver_id_externo),
) -> HistorialPropio:
    """Adjudicaciones propias con el órgano y el CPV-4, y cómo acabaron las oportunidades.

    Ver `services/competitive/historial_propio.py`.
    """
    resultado = await run_db(
        historial_propio, id_externo, organization_id=int(_ctx["organization_id"])
    )
    if resultado is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrado.")
    return resultado


# ── /licitaciones/{id_externo}/marco ─────────────────────────────────────


@router.get(
    "/licitaciones/{id_externo:path}/marco",
    response_model=MarcoDeLicitacion,
    summary="Acuerdo marco o SDA del expediente: admitidos, vigencia, basados y si tu organización está",
    responses={
        403: {"description": "No perteneces a esa organización"},
        404: {"description": "No encontrado"},
    },
)
# Sin caché: quien acaba de declarar su NIF vuelve a la ficha esperando verlo.
async def get_marco(
    _ctx: Principal = Depends(require_organization()),
    id_externo: str = Depends(resolver_id_externo),
) -> MarcoDeLicitacion:
    """Los admitidos de un marco o un SDA, su vigencia y si tu organización está entre ellos.

    En un contrato basado son los de su marco, cuando la fuente publica cuál es
    y está en el producto; si no, van sin dato. A una clave de API sin
    `pursuits:read` no se le dice cuál es tu organización. Ver `services/marcos.py`.
    """
    resultado = await run_db(
        marco_de_licitacion,
        id_externo,
        organization_id=int(_ctx["organization_id"]) if lee_el_tablero(_ctx) else None,
    )
    if resultado is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrado.")
    return resultado


# ── /licitaciones/{id_externo}/dossier.pdf ───────────────────────────────


@router.get(
    "/licitaciones/{id_externo:path}/dossier.pdf",
    # `response_class`: la respuesta es el fichero, como en
    # `/pursuits/{id}/ficha.pdf`.
    response_class=Response,
    summary="Dossier de decisión en PDF: expediente, ¿cumplo?, competencia e historial",
    responses={
        200: {"content": {"application/pdf": {}}, "description": "El PDF"},
        403: {"description": "No perteneces a esa organización"},
        404: {"description": "No encontrado"},
    },
)
async def get_dossier_pdf(
    _ctx: Principal = Depends(require_organization()),
    id_externo: str = Depends(resolver_id_externo),
) -> Response:
    """El papel para el comité que decide si la organización se presenta.

    Ver `services/dossier_licitacion.py`.
    """
    pdf = await run_db(
        dossier_pdf,
        int(_ctx["user_id"]),
        id_externo,
        organization_id=int(_ctx["organization_id"]),
    )
    if pdf is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrado.")
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="dossier-licitacion.pdf"'},
    )


# ── /licitaciones/{id_externo}/visita ────────────────────────────────────


@router.post(
    "/licitaciones/{id_externo:path}/visita",
    response_model=NovedadesDeFicha,
    summary="Registra la visita a la ficha y dice qué cambió desde la anterior",
    responses={404: {"description": "No encontrado"}},
)
async def post_visita_ficha(
    ctx: Principal = Depends(require_any_auth),
    id_externo: str = Depends(resolver_id_externo),
) -> NovedadesDeFicha:
    """La franja «cambió desde tu última visita» de la ficha.

    Es un POST porque mueve la marca: leer y marcar en una sola llamada evita
    que una segunda pestaña compare contra una marca que ya movió la primera.
    La marca es personal, del principal, y no depende de la organización.
    """
    if not await run_db(_lic_repo.exists, id_externo):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrado.")
    return await run_db(visita_a_ficha, int(ctx["user_id"]), id_externo)


class CompararBody(BaseModel):
    """Hasta tres expedientes a comparar familia a familia."""

    ids: list[SafeStr] = Field(min_length=2, max_length=MAX_EXPEDIENTES_COMPARAR)

    @field_validator("ids")
    @classmethod
    def _sin_repetidos(cls, valor: list[SafeStr]) -> list[SafeStr]:
        """Dos ids iguales no son dos columnas.

        El handler indexa las fichas por id, así que ``["A", "A", "B"]``
        pasaba el ``min_length=2`` como tres expedientes y devolvía una tabla
        de dos columnas, habiendo pedido la ficha de A dos veces. Se rechaza
        en el contrato en vez de colapsar en silencio: el cliente pidió algo
        que la respuesta no iba a cumplir.
        """
        vistos = {str(v).strip() for v in valor}
        if len(vistos) != len(valor):
            raise ValueError("No se puede comparar un expediente consigo mismo.")
        return valor


@router.post(
    "/licitaciones/comparar",
    summary="Comparar las fichas de hasta tres expedientes, familia a familia",
    responses={401: {"description": "Autenticación inválida"}},
)
async def post_comparar_fichas(
    body: CompararBody,
    response: Response,
    _ctx: Principal = Depends(require_any_auth),
) -> ComparacionFichas:
    """F2.8 — determinista y sin LLM.

    Una familia vacía **se muestra vacía**, no se omite: que uno de los dos
    pliegos no diga nada de solvencia técnica es exactamente lo que hay que
    ver. Los expedientes sin ficha extraída se declaran en `sin_ficha`, para
    que una columna en blanco no se confunda con un pliego que no exige nada.
    """

    # Un id anterior a la re-key de PLACSP se lee por el vigente, pero la
    # respuesta conserva el que pidió el cliente: es su clave para pintar columnas.
    vigentes = {str(i): await id_vigente(str(i), response) for i in body.ids}

    def _trabajo() -> ComparacionFichas:
        from services.rag.fact_sheet import get_fact_sheet

        fichas: dict[str, TenderFactSheet | None] = {}
        for pedido, vigente in vigentes.items():
            record = get_fact_sheet(vigente)
            fichas[pedido] = record.facts if record else None
        return comparar(fichas)

    return await run_db(_trabajo)
