"""Rechaza el carácter nulo en cualquier cuerpo JSON de la API.

Postgres no admite ``\\x00`` en columnas de texto: una cadena que lo llevara
salía como 500 desde cualquier ruta que la guardara o la comparase. El
2026-12-27 eran al menos ocho operaciones, entre ellas el buscador y el asistente.

Es una dependencia de la aplicación, no un tipo por campo: ``shared.dto.SafeStr``
hace lo mismo, pero protege solo donde alguien se acuerda de ponerlo. La URL la
cubre ``_RejectNulMiddleware``. Las rutas que leen el cuerpo a mano (subidas de
ficheros, webhooks, reportes del navegador) quedan fuera.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from fastapi import Request
from fastapi.exceptions import RequestValidationError


def _hijos(nodo: object) -> Iterator[tuple[str | int, object]]:
    pares: Iterable[tuple[str | int, object]] = ()
    if isinstance(nodo, dict):
        pares = nodo.items()
    elif isinstance(nodo, list):
        pares = enumerate(nodo)
    return iter(pares)


def _campo_con_nul(cuerpo: object) -> tuple[str | int, ...] | None:
    """Ruta del primer texto con NUL, en un valor o en una clave.

    Corre en el event loop y antes de autenticar: una sola ruta que crece y
    mengua, porque copiarla en cada nodo costaba gigabytes con 1 MB muy anidado.
    """
    if isinstance(cuerpo, str):
        return () if "\x00" in cuerpo else None
    ruta: list[str | int] = []
    pila = [_hijos(cuerpo)]
    while pila:
        for clave, valor in pila[-1]:
            if isinstance(clave, str) and "\x00" in clave:
                return tuple(ruta)
            if isinstance(valor, str):
                if "\x00" in valor:
                    return (*ruta, clave)
            elif isinstance(valor, dict | list):
                ruta.append(clave)
                pila.append(_hijos(valor))
                break
        else:
            pila.pop()
            if ruta:
                ruta.pop()
    return None


async def rechazar_nul_en_el_cuerpo(request: Request) -> None:
    """422 con el campo que lleva el carácter, antes de validar el resto."""
    # Sin modelo de cuerpo, FastAPI no lo ha leído: leerlo aquí se saltaría los
    # topes de las rutas que lo consumen a mano.
    if getattr(request.scope.get("route"), "body_field", None) is None:
        return
    # Ya leído por FastAPI: sale de su caché. En UTF-8 un NUL solo cabe escapado;
    # en UTF-16 y UTF-32, que `json` también acepta, siempre hay bytes a cero.
    crudo = await request.body()
    if b"\\u0000" not in crudo and b"\x00" not in crudo:
        return
    try:
        cuerpo = await request.json()
    except ValueError:
        return  # no es JSON: lo resuelve la validación de siempre
    ruta = _campo_con_nul(cuerpo)
    if ruta is not None:
        raise RequestValidationError(
            [
                {
                    "type": "nul_no_admitido",
                    "loc": ("body", *ruta),
                    "msg": "El texto no puede contener el carácter nulo (\\x00).",
                }
            ]
        )
