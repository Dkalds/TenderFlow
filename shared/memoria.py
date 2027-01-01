"""El tope de memoria de un proceso que lee un fichero ajeno."""

from __future__ import annotations

import sys


def acotar_memoria(tope: int) -> None:
    """Lo que pase de *tope* bytes falla en este proceso, no en el contenedor."""
    if sys.platform == "win32":
        return
    import resource

    _, duro = resource.getrlimit(resource.RLIMIT_AS)
    if duro != resource.RLIM_INFINITY:
        tope = min(tope, duro)
    resource.setrlimit(resource.RLIMIT_AS, (tope, tope))
