"""Rutas ``/api/v1/publico`` — superficie anónima e indexable.

Es el único router de la API sin dependencia de autenticación, y por eso todo
en él es deliberado:

**El prefijo propio no es estético.** ``api/app.py`` registra al final, y a
propósito, un catch-all ``/api/v1/licitaciones/{id_externo:path}`` que exige
``require_any_auth`` (existe para que los expedientes con barras en el id
lleguen al handler). Cualquier ruta pública que colgara de
``/api/v1/licitaciones/`` quedaría ensombrecida por él y devolvería 401 al
tráfico anónimo, sin un solo error visible en el arranque. Colgar de
``/publico`` elimina la clase entera de problema.

**Ni un campo derivado del pipeline propio.** La proyección vive en
``db/repositories/publico.py`` como allowlist explícita y los DTO son nuevos
—``LicitacionPublica``, no ``LicitacionSummary``— porque los privados arrastran
``tecnologia``, ``ml_tecnologias``, ``ml_proba_max`` y ``ml_tech_principal``.
``scripts/check_public_surface.py`` escanea este módulo —y la proyección del
repositorio— contra las denylists de analítica propia y de datos personales;
CI lo corre con ``--strict`` en el job de análisis estático, junto al resto de
guards.

**Nada de ``adjudicaciones``.** El adjudicatario puede ser un autónomo y no hay
lógica en el repositorio que distinga persona física de jurídica, así que la
tabla se queda entera detrás del login. Decisión del dueño del producto.

**Entrada de internet, salida sin 5xx.** ``scripts/fuzz_api_contract.py``
mantiene ``KNOWN_5XX`` a cero: una referencia inventada tiene que acabar en un
404 limpio. Por eso ``decodificar_ref`` devuelve ``None`` en vez de lanzar.

**Lecturas con cupo propio.** Todo lo que toca la base va por ``run_publico``, no
por ``run_db``: lo anónimo usa como mucho una parte de las conexiones de lectura.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Literal, NamedTuple

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from api.concurrency import run_publico
from db.repositories.identidad import resolver_id_licitacion
from db.repositories.publico import FilaLicitacionPublica, FilaLotePublico, PublicoRepository
from observability.logging import get_logger
from services._data_cache import SignalAwareCache
from services.classification import CPV_NAMES
from shared.dto import LicitacionPublica, LotePublico, Pagina, PgDateTime
from shared.fuentes import FUERA_DE_ALCANCE, REGISTERED_SOURCES, VIA_DE_ENTRADA_FUERA_DE_ALCANCE
from shared.identidad_placsp import expediente_natural
from shared.public_ref import codificar_ref, decodificar_ref

log = get_logger(__name__)

router = APIRouter(tags=["publico"])

_repo = PublicoRepository()

# Cacheabilidad de la superficie pública.
#
# El dato cambia como mucho cada cuatro horas (la cadencia del cron de ingesta),
# así que revalidar en cada visita es puro desperdicio. `s-maxage` alto deja el
# trabajo en el CDN, y `stale-while-revalidate` evita que una oleada de
# rastreadores golpee Postgres a la vez cuando expira la entrada.
#
# El `ETagMiddleware` respeta este valor para peticiones sin cookie y lo
# sustituye por `private, no-cache` si la petición trae una; además emite
# `Vary: Cookie, X-API-Key`, que es lo que impide que un CDN mezcle ambas.
_CACHE_PUBLICA = "public, max-age=300, s-maxage=3600, stale-while-revalidate=86400"

# Tope de página. Más bajo que el de la API privada a propósito: aquí el
# consumidor son rastreadores y el coste de una página grande lo paga Postgres.
_MAX_LIMITE_PUBLICO = 100

# Hasta dónde se puede paginar (docs/rfc/2026-11-06-rfc-offset-publico.md).
# `Paginacion`, en la web, corta en este mismo número.
_MAX_OFFSET_PUBLICO = 10_000

# Tope de un tramo de sitemap: 50.000, el máximo del protocolo. El único consumidor
# (`SITEMAP_POR_FICHERO` en `web/src/lib/publico-api.ts`) pide menos, pero bajar
# el `maximum` de `limit` estrecha el contrato público y
# `scripts/check_api_breaking.py` lo trata como cambio incompatible.
_MAX_ENTRADAS_SITEMAP = 50_000

# Respuesta para un slug que el corpus no tiene. Más corta que la normal: un hub
# que acaba de alcanzar el umbral no debe quedar como «vacío» una hora en el CDN.
_CACHE_SIN_RESULTADOS = "public, max-age=60, s-maxage=300"


class EntradaSitemap(BaseModel):
    """Lo mínimo para construir una URL de sitemap y su ``lastmod``."""

    ref: str
    ccaa: str | None = None
    titulo: str
    actualizado: str | None = None


_ENTRADAS_SITEMAP: TypeAdapter[list[EntradaSitemap]] = TypeAdapter(list[EntradaSitemap])


#: Validador de las fechas de la proyección, que en Postgres son ``TEXT``.
#:
#: Es el ``PgDateTime | None`` de los campos del DTO, no un parser de aquí: la
#: cadena pasa por el mismo validador del offset corto y el mismo modo laxo que
#: le aplicaba el constructor cuando la recibía sin convertir, así que el JSON
#: publicado no cambia. Lo que cambia es que la conversión queda escrita, y con
#: ella mypy puede comprobar el resto del mapeo de ``_a_dto``.
_FECHA_PG: TypeAdapter[datetime | None] = TypeAdapter(PgDateTime | None)


def _fecha(
    valor: str | None, campo: str, modelo: type[BaseModel] = LicitacionPublica
) -> datetime | None:
    """Convierte una fecha ``TEXT`` de la proyección al tipo que declara el DTO.

    ``campo`` y ``modelo`` solo sirven para el error. Cuando la cadena llegaba
    sin convertir, era el constructor del DTO quien fallaba, y su
    ``ValidationError`` nombraba el modelo y el campo roto. Un ``TypeAdapter``
    suelto no sabe ninguna de las dos cosas ("1 validation error for
    nullable[function-before[...]]"), y en una página del listado —hasta 100
    filas con cinco fechas cada una— ese mensaje no dice qué columna falló, que
    es justo lo que hay que saber cuando la fuente cambia de formato. Así que se
    relanza con los dos y se conservan el tipo, la entrada y el contexto de cada
    error: para una fecha rota el mensaje es el que daría el constructor con esa
    misma cadena, palabra por palabra. ``tests/test_routes_publico.py`` lo
    comprueba en cada campo de fecha, del DTO y del lote, contra ese
    constructor y no contra un texto copiado, con una cadena que llega tal cual
    al parser y con otra cuyo offset corto completa antes ``PgDateTime``.

    Lo que no se recupera es la acumulación. El constructor juntaba todos los
    errores de la fila; aquí sale solo la primera fecha que falla, en el orden
    del mapeo, y lo que hubiera roto además en esa fila no llega a validarse.
    Para diagnosticar basta: sigue siendo un ``ValidationError`` —el mismo 500—
    y apunta a un campo concreto.
    """
    try:
        return _FECHA_PG.validate_python(valor)
    except ValidationError as exc:
        raise ValidationError.from_exception_data(
            modelo.__name__,
            [
                {
                    "type": error["type"],
                    "loc": (campo, *error["loc"]),
                    "input": error["input"],
                    "ctx": error.get("ctx", {}),
                }
                for error in exc.errors()
            ],
        ) from None


def _a_dto(
    fila: FilaLicitacionPublica, lotes: list[FilaLotePublico] | None = None
) -> LicitacionPublica:
    """Construye el DTO público desde una fila del repositorio.

    El mapeo es explícito campo a campo, no ``LicitacionPublica(**fila)``. Con
    el desempaquetado, una columna nueva en la proyección llegaría al DTO sin
    que nadie lo decidiera; así hay que escribirla aquí, que es donde toca
    pensárselo.

    Las filas llegan tipadas (``FilaLicitacionPublica``) y se indexan con
    ``[]``, no con ``.get``. Todas sus claves son obligatorias, así que ``[]``
    da el tipo exacto de la columna —``titulo`` es ``str``, no ``str | None``—
    y mypy contrasta cada una con el campo del DTO. Y si la proyección dejara
    de traer una columna, la respuesta fallaría en vez de publicar un ``null``
    que nadie decidió.

    Por lo mismo ya no hay ``str()`` alrededor de ``id_externo``, ``titulo`` ni
    del ``numero`` del lote, y no es un descuido: las tres columnas son ``TEXT
    NOT NULL`` (``_BASE_WHERE`` exige además ``titulo IS NOT NULL``), así que
    la coerción no convertía nada. Si algún día llegara otra cosa, ahora falla
    —``codificar_ref`` o la validación del DTO— en vez de publicar ``"None"``
    como número de expediente.
    """
    id_externo = fila["id_externo"]
    return LicitacionPublica(
        ref=codificar_ref(id_externo),
        expediente=expediente_natural(id_externo),
        titulo=fila["titulo"],
        descripcion=fila["descripcion"],
        organo_contratacion=fila["organo_contratacion"],
        organo_slug=fila["organo_slug"],
        importe=fila["importe"],
        moneda=fila["moneda"],
        cpv=fila["cpv"],
        cpv_nombre=CPV_NAMES.get((fila["cpv"] or "")[:8]),
        tipo_contrato=fila["tipo_contrato"],
        estado=fila["estado"],
        procedimiento=fila["procedimiento"],
        tramitacion=fila["tramitacion"],
        fecha_publicacion=_fecha(fila["fecha_publicacion"], "fecha_publicacion"),
        fecha_limite=_fecha(fila["fecha_limite"], "fecha_limite"),
        fecha_inicio=_fecha(fila["fecha_inicio"], "fecha_inicio"),
        fecha_fin=_fecha(fila["fecha_fin"], "fecha_fin"),
        duracion_valor=fila["duracion_valor"],
        duracion_unidad=fila["duracion_unidad"],
        provincia=fila["provincia"],
        ccaa=fila["ccaa"],
        nuts_code=fila["nuts_code"],
        url=fila["url"],
        fuente=fila["fuente"] or "placsp",
        actualizado=_fecha(fila["fecha_extraccion"], "actualizado"),
        en_plazo=fila["en_plazo"],
        lotes=[
            LotePublico(
                numero=lote["numero"],
                titulo=lote["titulo"],
                cpv=lote["cpv"],
                importe=lote["importe"],
                fecha_limite=_fecha(lote["fecha_limite"], "fecha_limite", LotePublico),
            )
            for lote in (lotes or [])
        ],
    )


@router.get(
    "/publico/licitaciones",
    response_model=Pagina[LicitacionPublica],
    summary="Listado público de licitaciones",
    responses={
        200: {"description": "Página de anuncios publicables"},
        422: {"description": "Parámetros inválidos"},
    },
)
async def listar_publicas(
    response: Response,
    ccaa: str | None = Query(
        None,
        max_length=100,
        pattern=r"^[a-z0-9-]+$",
        description="Slug de comunidad autónoma, p.ej. `comunidad-valenciana`",
    ),
    cpv: str | None = Query(
        None, max_length=10, pattern=r"^\d{2,8}$", description="Prefijo de código CPV"
    ),
    organo: str | None = Query(
        None,
        max_length=200,
        # Mismo patrón que `ccaa`: el hub recibe un slug, no el nombre. Un
        # nombre crudo con tildes devolvería vacío sin que fallara nada.
        pattern=r"^[a-z0-9-]+$",
        description="Slug del órgano de contratación (F6.5)",
    ),
    limit: int = Query(50, ge=1, le=_MAX_LIMITE_PUBLICO),
    offset: int = Query(0, ge=0, le=_MAX_OFFSET_PUBLICO),
) -> Pagina[LicitacionPublica]:
    """Anuncios publicables, del más reciente al más antiguo.

    Con ``ccaa``, ``cpv`` u ``organo`` van primero los que admiten ofertas
    (``en_plazo``) y después los cerrados, también entre páginas; dentro de
    cada grupo, del más reciente al más antiguo.

    ``total`` es el recuento real con los filtros aplicados, no el tamaño de la
    página. Lo necesita la paginación del hub: sin él no se puede saber si hay
    página siguiente ni enlazar a la última, y un hub sin paginación deja
    huérfanas todas las fichas a partir de la primera cincuentena — solo
    alcanzables por sitemap, que las hace rastreables pero no les transmite
    ninguna autoridad.

    Un slug de ``ccaa`` u ``organo`` que no está en la lista cerrada de
    :func:`_hubs_vigentes` devuelve la página vacía **sin consultar**: pedir
    un slug inventado no tiene por qué costar ``listar`` y ``contar``. Las dos
    listas van sin umbral de volumen: la página de un órgano con un solo
    anuncio existe aunque no entre en el índice de ``/publico/hubs``.
    """
    if await run_publico(_slug_desconocido, ccaa, organo):
        response.headers["Cache-Control"] = _CACHE_SIN_RESULTADOS
        return Pagina[LicitacionPublica](total=0, limit=limit, offset=offset, items=[])
    filas = await run_publico(
        _repo.listar,
        ccaa_slug=ccaa,
        cpv_prefijo=cpv,
        organo_slug=organo,
        limite=limit,
        desplazamiento=offset,
    )
    total = await run_publico(_repo.contar, ccaa_slug=ccaa, cpv_prefijo=cpv, organo_slug=organo)
    response.headers["Cache-Control"] = _CACHE_PUBLICA
    return Pagina[LicitacionPublica](
        total=total, limit=limit, offset=offset, items=[_a_dto(f) for f in filas]
    )


@router.get(
    "/publico/licitaciones/{ref}",
    response_model=LicitacionPublica,
    summary="Anuncio público de una licitación",
    responses={
        200: {"description": "Anuncio con sus lotes"},
        404: {"description": "No existe, es duplicado, o no supera el umbral de sustancia"},
    },
)
async def ficha_publica(ref: str, response: Response) -> LicitacionPublica:
    """Anuncio oficial de un expediente, por su referencia pública.

    Los tres motivos de 404 —no existe, es un duplicado no canónico, o es
    demasiado pobre para ser una página— se devuelven indistinguibles a
    propósito: para el visitante son el mismo caso, y distinguirlos filtraría
    qué expedientes existen en la base pero se ocultan.
    """
    id_pedido = decodificar_ref(ref)
    if id_pedido is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrada.")

    # Una `ref` anterior a una re-key (un enlace indexado o copiado en un
    # correo) sigue resolviendo: la ficha sale con su `ref` vigente y la página
    # compara y redirige con 308. La redirección es indefinida: la tabla de
    # alias es pequeña y un enlace en Google no caduca.
    resuelto = await run_publico(resolver_id_licitacion, id_pedido)
    id_externo = resuelto.id_externo if resuelto is not None else id_pedido

    fila = await run_publico(_repo.ficha, id_externo)
    if fila is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrada.")

    lotes = await run_publico(_repo.lotes_de, id_externo)
    response.headers["Cache-Control"] = _CACHE_PUBLICA
    return _a_dto(fila, lotes)


class HubCcaa(BaseModel):
    """Una comunidad autónoma con página de índice propia."""

    slug: str
    nombre: str
    total: int = Field(ge=0)
    #: De ``total``, los que admiten ofertas ahora. Campo ADITIVO.
    en_plazo: int | None = Field(default=None, ge=0)


class HubCpv(BaseModel):
    """Un código CPV con página de índice propia."""

    codigo: str
    total: int = Field(ge=0)
    #: ``None`` si el código no es del vocabulario CPV: no se le pone el de su familia.
    #: Campo ADITIVO.
    nombre: str | None = None
    #: De ``total``, los que admiten ofertas ahora. Campo ADITIVO.
    en_plazo: int | None = Field(default=None, ge=0)


class HubOrgano(BaseModel):
    """Un órgano de contratación con página de índice propia (F6.5)."""

    slug: str
    nombre: str
    total: int = Field(ge=0)
    #: De ``total``, los que admiten ofertas ahora. Campo ADITIVO.
    en_plazo: int | None = Field(default=None, ge=0)


class Hubs(BaseModel):
    """Índice de la superficie pública."""

    ccaa: list[HubCcaa]
    cpv: list[HubCpv]
    #: Campo ADITIVO (F6.5). Mismo umbral de volumen que los otros dos. No
    #: expone nada nuevo: el nombre del órgano ya viaja en cada ficha pública,
    #: así que agruparlo no amplía la superficie — y `check_public_surface`
    #: sigue en verde.
    organo: list[HubOrgano] = Field(default_factory=list)
    #: Campo ADITIVO: el slug de todo órgano con página, también los que no
    #: llegan al umbral del índice, del de más anuncios al de menos. Lo anuncia
    #: el sitemap. Solo slugs, que ya viajan en cada anuncio (``organo_slug``).
    organo_slugs: list[str] = Field(default_factory=list)
    #: Campo ADITIVO: expedientes publicables que admiten ofertas ahora, también
    #: los que no tienen comunidad o la tienen bajo el umbral. Por eso no es la
    #: suma de ``ccaa``, y por eso lo da la API.
    en_plazo: int | None = Field(default=None, ge=0)


class _InstantaneaHubs(NamedTuple):
    """Los hubs y las listas cerradas de slugs que salen de la misma lectura."""

    hubs: Hubs
    #: Todas las comunidades del corpus, también las que no llegan al umbral:
    #: su página existe aunque no esté en el índice.
    ccaa: frozenset[str]
    #: Todos los órganos con algún anuncio publicable, también los que no llegan
    #: al umbral del índice. Sale de la misma lectura que ``hubs.organo``.
    organo: frozenset[str]
    #: La lectura falló: las listas vacías **no** son un dato. Se retiene poco
    #: rato (``degraded`` de ``SignalAwareCache.get``) para que, con la base en
    #: apuros, ni cada petición repita la consulta lenta ni se encolen todas
    #: detrás del mismo candado.
    degradada: bool = False


# Los tres hubs son agregados sobre la vista entera (el de órganos, además, con
# un slug por fila) y su resultado no depende de la petición. Se leen
# una vez por proceso y ventana —o hasta la siguiente señal de ingesta— en vez de
# en cada visita que se salta el CDN. La misma lectura da la lista cerrada de
# slugs de `listar_publicas`.
_TTL_HUBS_S = 900.0
_TTL_HUBS_FALLO_S = 30.0
_HUBS: SignalAwareCache[_InstantaneaHubs] = SignalAwareCache(ttl=_TTL_HUBS_S)


def _cargar_hubs() -> _InstantaneaHubs:
    try:
        ccaa = _repo.hubs_ccaa()
        cpv = _repo.hubs_cpv()
        organo = _repo.organos_publicos()
        en_plazo = _repo.en_plazo()
        vivos_ccaa = Counter(v["ccaa_slug"] for v in en_plazo)
        vivos_cpv = Counter(v["cpv"] for v in en_plazo)
        vivos_organo = Counter(v["organo_slug"] for v in en_plazo)
        return _InstantaneaHubs(
            hubs=Hubs(
                ccaa=[
                    HubCcaa(
                        slug=str(h["slug"]),
                        nombre=str(h["nombre"]),
                        total=int(h["total"]),
                        en_plazo=vivos_ccaa[str(h["slug"])],
                    )
                    for h in ccaa
                ],
                cpv=[
                    HubCpv(
                        codigo=str(h["codigo"]),
                        total=int(h["total"]),
                        nombre=CPV_NAMES.get(str(h["codigo"])),
                        en_plazo=vivos_cpv[str(h["codigo"])],
                    )
                    for h in cpv
                ],
                en_plazo=len(en_plazo),
                organo=[
                    HubOrgano(
                        slug=str(h["slug"]),
                        nombre=str(h["nombre"]),
                        total=int(h["total"]),
                        en_plazo=vivos_organo[str(h["slug"])],
                    )
                    for h in organo
                    if h["con_hub"]
                ],
                # Un nombre hecho solo de símbolos da slug vacío: no hay URL.
                organo_slugs=[str(h["slug"]) for h in organo if h["slug"]],
            ),
            ccaa=frozenset(_repo.slugs_ccaa()),
            organo=frozenset(str(h["slug"]) for h in organo),
        )
    except Exception:
        log.warning("publico_hubs_no_disponibles", exc_info=True)
        return _InstantaneaHubs(
            hubs=Hubs(ccaa=[], cpv=[]), ccaa=frozenset(), organo=frozenset(), degradada=True
        )


def _hubs_vigentes() -> _InstantaneaHubs:
    return _HUBS.get(_cargar_hubs, degraded=lambda i: i.degradada, degraded_ttl=_TTL_HUBS_FALLO_S)


def limpiar_cache_hubs() -> None:
    """Descarta la lectura de los hubs (tests, que cambian el corpus entre casos)."""
    _HUBS.clear()


def _slug_desconocido(ccaa: str | None, organo: str | None) -> bool:
    """``True`` si alguno de los slugs pedidos no existe en el corpus.

    Si la lista cerrada no se puede leer devuelve ``False``: el listado se
    consulta como antes. Con la base en apuros, rechazar páginas válidas sería
    peor que dejar pasar un slug inventado.
    """
    if ccaa is None and organo is None:
        return False
    conocidos = _hubs_vigentes()
    if conocidos.degradada:
        return False
    return (ccaa is not None and ccaa not in conocidos.ccaa) or (
        organo is not None and organo not in conocidos.organo
    )


@router.get(
    "/publico/hubs",
    response_model=Hubs,
    summary="Comunidades y códigos CPV con página de índice",
)
async def hubs(response: Response) -> Hubs:
    """Alimenta las páginas `/licitaciones` y `/cpv`.

    Alimenta también `/licitaciones/organo/[slug]` desde F6.5.

    Las tres listas van filtradas por volumen mínimo (la de órganos, por el
    ``con_hub`` que calcula el repositorio): un índice que enlaza a páginas de
    dos licitaciones es contenido delgado. Que un órgano no esté aquí no le
    quita su página, solo la entrada en el índice.

    Va en un solo endpoint y no en tres porque sus consumidores —los índices y
    los enlaces de la portada— quieren todas a la vez, y así una página de
    índice hace una llamada en vez de tres.
    """
    instantanea = await run_publico(_hubs_vigentes)
    if instantanea.degradada:
        # Unas listas vacías no son «no hay hubs»: el sitemap y los índices las
        # publicarían como un corpus que se encogió. Un 5xx deja el HTML anterior.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Los índices no están disponibles en este momento.",
        )
    response.headers["Cache-Control"] = _CACHE_PUBLICA
    return instantanea.hubs


class ResumenSitemap(BaseModel):
    """Tamaño y frescura del corpus publicable.

    ``total`` dimensiona la partición del sitemap; ``actualizado`` es la fecha
    de incorporación del expediente publicable más reciente, y lo consume la
    franja de cifras de la landing.

    ``actualizado`` es opcional porque un corpus vacío no tiene fecha que dar.
    El consumidor tiene que tratar ese caso como "todavía no lo sé" y no
    pintarlo: inventar una fecha ahí sería fabricar la prueba de frescura que
    el dato existe para respaldar.
    """

    total: int = Field(ge=0)
    actualizado: str | None = None


@router.get(
    "/publico/sitemap/resumen",
    response_model=ResumenSitemap,
    summary="Tamaño y frescura del corpus publicable",
)
async def resumen_sitemap(response: Response) -> ResumenSitemap:
    """Lo consumen ``generateSitemaps`` de Next y la franja de cifras de la landing.

    Las dos consultas van en el mismo endpoint —y no en uno nuevo— porque son
    el mismo hecho sobre el mismo corpus y comparten cacheabilidad: separarlas
    duplicaría el ``WHERE`` de publicabilidad en dos rutas que tendrían que
    moverse a la vez.
    """
    total = await run_publico(_repo.contar)
    actualizado = await run_publico(_repo.ultima_incorporacion)
    response.headers["Cache-Control"] = _CACHE_PUBLICA
    return ResumenSitemap(total=total, actualizado=actualizado)


@router.get(
    "/publico/sitemap/entradas",
    response_model=list[EntradaSitemap],
    summary="Tramo de URLs para un fichero de sitemap",
)
async def entradas_sitemap(
    offset: int = Query(0, ge=0, le=10_000_000),
    limit: int = Query(1000, ge=1, le=_MAX_ENTRADAS_SITEMAP),
) -> Response:
    """Un tramo estable de expedientes publicables.

    El orden lo fija el repositorio por ``id_externo`` y no por fecha: con orden
    temporal, un expediente republicado saltaría de fichero y el mismo tramo
    devolvería URLs distintas en cada regeneración.

    La respuesta se arma y se serializa en el hilo, no en el event loop.
    """

    def _tramo() -> bytes:
        return _ENTRADAS_SITEMAP.dump_json(
            [
                EntradaSitemap(
                    ref=codificar_ref(str(f["id_externo"])),
                    ccaa=f.get("ccaa"),
                    titulo=str(f["titulo"]),
                    actualizado=str(f["fecha_extraccion"]) if f.get("fecha_extraccion") else None,
                )
                for f in _repo.pagina_de_sitemap(desplazamiento=offset, tamano=limit)
            ]
        )

    return Response(
        await run_publico(_tramo),
        media_type="application/json",
        headers={"Cache-Control": _CACHE_PUBLICA},
    )


# ---------------------------------------------------------------------------
# Cobertura declarada (T7 / D16)
# ---------------------------------------------------------------------------

#: Vocabulario de estados del contrato público.
#:
#: Copia de ``shared.fuentes.EstadoCobertura`` con nombre propio en el esquema
#: OpenAPI. No puede derivar en silencio: ``tests/test_t7_cobertura.py`` compara
#: los dos vocabularios, y además Pydantic rechazaría en el acto un estado que
#: el inventario declarara y este ``Literal`` no.
EstadoCoberturaApi = Literal["activa", "opcional", "fuera_de_alcance"]


class FuenteCobertura(BaseModel):
    """Una fuente de ingesta tal como se declara hacia fuera.

    Ni ``modulo`` ni ``motivo`` viajan aquí: el primero es una ruta de import y
    el segundo es el razonamiento operativo de por qué el umbral es ese y no
    otro. Lo que sí viaja es ``alcance``, que es la frase que impide leer un
    feed de descubrimiento como si fuera un censo de mercado.
    """

    source_id: str
    nombre: str
    estado: EstadoCoberturaApi
    alcance: str
    #: Horas sin una ingesta correcta a partir de las cuales la fuente se
    #: considera atrasada. Es el compromiso de frescura, no la cadencia: el
    #: carril principal corre cada cuatro horas y su umbral son treinta y seis.
    max_lag_hours: int = Field(ge=0)


class AmbitoFueraDeAlcance(BaseModel):
    """Un ámbito declarado fuera del producto, con su fecha y su decisión."""

    ambito: str
    motivo: str
    decision: str
    desde: str


class Cobertura(BaseModel):
    """Lo que entra, con qué alcance, y lo que queda fuera desde cuándo.

    Las dos listas van juntas a propósito: separadas, una página podría pintar
    la primera y olvidar la segunda, que es la mitad que un lector necesita para
    saber si el producto le sirve.

    No hay ni un recuento aquí, y es una decisión, no un olvido: sumar estas
    fuentes daría un número que se leería como cuota de mercado, y los feeds
    regionales son cobertura de descubrimiento (ver
    ``docs/regional-source-coverage.md``).
    """

    fuentes: list[FuenteCobertura]
    fuera_de_alcance: list[AmbitoFueraDeAlcance]
    #: Cómo entra algo que hoy está fuera. Va en la respuesta y no en el copy de
    #: la página porque es parte de la declaración, no de su maquetación.
    via_de_entrada: str


@router.get(
    "/publico/cobertura",
    response_model=Cobertura,
    summary="Fuentes declaradas, su alcance y lo que queda fuera",
)
async def cobertura(response: Response) -> Cobertura:
    """Alimenta la página `/cobertura`.

    Único endpoint de este router que no toca la base: la cobertura declarada
    es una constante del despliegue (``shared.fuentes``), no un agregado del
    corpus. Por eso también es el único que no puede quedarse sin respuesta
    porque Postgres esté lento.
    """
    response.headers["Cache-Control"] = _CACHE_PUBLICA
    return Cobertura(
        fuentes=[
            FuenteCobertura(
                source_id=f.source_id,
                nombre=f.nombre,
                estado=f.estado,
                alcance=f.alcance,
                max_lag_hours=f.max_lag_hours,
            )
            for f in REGISTERED_SOURCES
        ],
        fuera_de_alcance=[
            AmbitoFueraDeAlcance(
                ambito=a.ambito, motivo=a.motivo, decision=a.decision, desde=a.desde
            )
            for a in FUERA_DE_ALCANCE
        ],
        via_de_entrada=VIA_DE_ENTRADA_FUERA_DE_ALCANCE,
    )
