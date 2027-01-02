"""Cupo por cuenta y techo de sentencia de las búsquedas por texto de licitaciones.

El texto se compara con ``LIKE '%q%'`` sobre una o varias columnas, y todas las
cuentas leen por el mismo pool. Con el cupo, una sola cuenta calcula como mucho
``MAX_POR_CUENTA`` a la vez, busque lo que busque. Cada una ocupa una conexión;
solo ``/analytics/overview`` suma ayudantes, dos en todo el proceso
(``services/analytics/overview.py``).

Lo llevan el listado, la paleta, el Investigador, la exportación, la vista previa y el
detalle de una regla, el buscador de órganos de las cuentas y las rutas de ``/analytics``,
``/organos`` y ``/competitive`` que admiten ``q``. Las que responden desde la caché no
gastan hueco. Tampoco las que recorren de una vez todas las reglas de la persona (su lista,
sus vencimientos, el feed y la agenda) ni el asistente, que tiene su propio límite, salvo
si responde de los contratos de una pregunta: hace entonces las consultas de su lista.

Las peticiones de más esperan como corrutinas, sin retener hilo ni conexión de la
base. Reciben un 429 si la espera se agota, o al instante si la cuenta ya tiene
``MAX_EN_ESPERA`` esperando.

Quien teclea deprisa no llega a ese 429: la espera cubre lo que duran las búsquedas
que quedaron a medias, y las canceladas que aún hacían cola se descartan sin consultar.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from weakref import WeakValueDictionary

from fastapi import Depends, HTTPException, Request, status

from api.cache_http import reservar_antes_de_calcular
from api.routes.dual_auth import require_any_auth
from db.connection import fijar_techo_de_sentencia
from shared.dto import Ficha
from shared.identity import Principal

#: Búsquedas a la vez de una cuenta: la cuarta parte del pool de lectura de
#: producción (12, `render.yaml`).
MAX_POR_CUENTA = 3

#: Las que esperan hueco, además de esas tres. La pantalla que más pide a la vez es
#: el Resumen: cuatro, o cinco si su prefetch se cortó. Caben cuatro cambios de
#: texto seguidos, y es una décima parte de `--limit-concurrency` (200).
MAX_EN_ESPERA = 20

#: Techo de cada sentencia cuando el texto no trae tres letras o cifras seguidas, lo
#: que piden los índices de trigramas. No más corto porque «IA» o «TI» son búsquedas
#: de verdad.
TECHO_SIN_TRIGRAMAS_MS = 10_000

#: La página y su total son dos sentencias: lo que dura, como mucho, una búsqueda
#: del listado sin índice, y por tanto lo que tarda en quedar un hueco.
ESPERA_S = 2 * TECHO_SIN_TRIGRAMAS_MS / 1000

_TRIGRAMA_RE = re.compile(r"[^\W_]{3}")


class _Cupo(asyncio.Semaphore):
    """El semáforo de una cuenta y cuántas búsquedas suyas lo usan o lo esperan."""

    def __init__(self) -> None:
        super().__init__(MAX_POR_CUENTA)
        self.vivas = 0


#: Un cupo por cuenta con búsquedas vivas; al terminar la última, se va solo.
_cupos: WeakValueDictionary[str, _Cupo] = WeakValueDictionary()


def _demasiadas() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Tienes varias búsquedas en marcha. Espera unos segundos e inténtalo de nuevo.",
        headers={"Retry-After": "5"},
    )


def techo_segun_texto(q: str) -> None:
    """Baja el techo del contexto si el texto no puede usar los índices de trigramas."""
    if not _TRIGRAMA_RE.search(q):
        fijar_techo_de_sentencia(TECHO_SIN_TRIGRAMAS_MS)


@asynccontextmanager
async def cupo_de_busqueda(
    request: Request, ctx: Principal, *textos: str | None
) -> AsyncIterator[None]:
    """Reserva un hueco de búsqueda de la cuenta mientras dura el bloque.

    Sin texto no hay cupo ni techo. Con varios, son alternativas: basta uno sin
    trigramas para el techo. Queda fijado para el resto de la petición
    (``fijar_techo_de_sentencia``).
    """
    escritos = [t for t in textos if t and t.strip()]
    if not escritos:
        yield
        return
    cuenta = str(ctx.get("user_id"))
    cupo = _cupos.get(cuenta)
    if cupo is None:
        cupo = _cupos[cuenta] = _Cupo()
    if cupo.vivas >= MAX_POR_CUENTA + MAX_EN_ESPERA:
        raise _demasiadas()
    cupo.vivas += 1
    try:
        try:
            async with asyncio.timeout(ESPERA_S):
                await cupo.acquire()
        except TimeoutError:
            raise _demasiadas() from None
        try:
            if await request.is_disconnected():
                raise _demasiadas()  # Nadie la lee: solo evita la consulta.
            for texto in escritos:
                techo_segun_texto(texto)
            yield
        finally:
            cupo.release()
    finally:
        cupo.vivas -= 1


def textos_de_ficha(ficha: Ficha | None) -> tuple[str, ...]:
    """Lo que una ficha del Investigador busca por texto."""
    return (*ficha.texto, *ficha.organos, *ficha.empresas) if ficha else ()


async def con_cupo_de_busqueda(
    request: Request, ctx: Principal = Depends(require_any_auth)
) -> AsyncIterator[None]:
    """:func:`cupo_de_busqueda` como dependencia de una ruta con ``?q=``."""
    async with cupo_de_busqueda(request, ctx, request.query_params.get("q")):
        yield


async def con_cupo_tras_la_cache(
    request: Request, ctx: Principal = Depends(require_any_auth)
) -> None:
    """El cupo de un router de rutas con ``cache_response``: solo para lo que se calcula.

    ``async`` por lo mismo que ``techo_sentencia_analitica``: comparte contexto con la ruta.
    Sin texto no reserva nada, y así la caché puede recalcular en segundo plano.
    """
    texto = request.query_params.get("q")
    if texto and texto.strip():
        reservar_antes_de_calcular(partial(cupo_de_busqueda, request, ctx, texto))
