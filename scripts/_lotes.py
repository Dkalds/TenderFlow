"""Recorrido por lotes de los backfills: reintentos, pausa y punto de reanudación."""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable, Iterator
from typing import Any

from observability.logging import get_logger

log = get_logger(__name__)

_REINTENTOS = 5


class LoteBloqueadoError(RuntimeError):
    """Un lote agotó los reintentos; ya se imprimió desde dónde reanudar."""


def anadir_argumentos(parser: argparse.ArgumentParser, *, lote: int, clave: str) -> None:
    parser.add_argument("--lote", type=int, default=lote, help="filas por lote (%(default)s)")
    parser.add_argument("--pausa", type=float, default=0.1, help="segundos entre lotes")
    parser.add_argument("--desde", default="", help=f"{clave} exclusivo desde el que empezar")
    parser.add_argument("--max-lotes", type=int, default=0, help="0 = hasta el final")


def _con_reintentos[L](paso: Callable[[Any], L], desde: Any, nombre: str) -> L | None:
    """Ejecuta un lote reintentando si choca con locks o con el timeout.

    Un ``lock_timeout`` es lo esperado cuando el lote coincide con una ingesta
    que tiene esas filas bloqueadas: se espera y se reintenta, no se aborta la
    ventana. Cualquier otro error se propaga.
    """
    import psycopg

    for intento in range(1, _REINTENTOS + 1):
        try:
            return paso(desde)
        except (psycopg.errors.LockNotAvailable, psycopg.errors.QueryCanceled) as exc:
            espera = min(30.0, 2.0**intento)
            log.warning(
                f"{nombre}_lote_reintento",
                desde=str(desde),
                intento=intento,
                espera_s=espera,
                error=type(exc).__name__,
            )
            time.sleep(espera)
    return None


def recorrer[L](
    paso: Callable[[Any], L],
    args: argparse.Namespace,
    describir: Callable[[L], str],
    *,
    nombre: str,
    desde: str | int = "",
    reanudar: str = "",
) -> Iterator[L]:
    """Los lotes de ``paso`` desde ``desde`` hasta el que sale vacío (``hasta`` nulo).

    La última clave va siempre a la salida: es lo que permite reanudar con
    ``--desde`` si la ventana se corta.
    """
    lotes = 0
    while True:
        lote: Any = _con_reintentos(paso, desde, nombre)
        if lote is None:
            print(f"ABORTADO: el lote tras {desde!r} agotó {_REINTENTOS} reintentos.")
            print(f"Reanudar con: {reanudar}--desde {desde!r}")
            raise LoteBloqueadoError(str(desde))
        if lote.hasta is None:
            return
        lotes += 1
        desde = lote.hasta
        yield lote
        print(f"lote {lotes}: hasta {desde!r} · {describir(lote)}", flush=True)
        if args.max_lotes and lotes >= args.max_lotes:
            print(f"Parado por --max-lotes. Reanudar con: {reanudar}--desde {desde!r}")
            return
        if args.pausa > 0:
            time.sleep(args.pausa)
