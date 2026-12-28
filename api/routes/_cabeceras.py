"""Cabeceras que declaran igual varias rutas."""

from __future__ import annotations

from typing import Annotated

from fastapi import Header

IdempotencyKey = Annotated[str | None, Header(alias="X-Idempotency-Key", max_length=200)]

#: La misma en las escrituras que guardan la respuesta (``db/idempotency.py``).
IdempotencyKeyConRespuesta = Annotated[
    str | None,
    Header(
        alias="X-Idempotency-Key",
        max_length=200,
        description=(
            "Reintentar con la misma clave devuelve la misma respuesta sin repetir el "
            "efecto. Caduca según `IDEMPOTENCY_TTL_SECONDS`."
        ),
    ),
]
