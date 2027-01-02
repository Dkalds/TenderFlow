"""Cuándo se espera el concurso siguiente de un contrato (``services/relicitacion.py``)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel

#: Cuánto puede alargarse aún el contrato, en veces su duración. ``sin_dato``: la fuente no
#: publica la base o el valor estimado, como toda la PSCP catalana.
GrupoProrroga = Literal["ninguna", "parcial", "una", "varias", "sin_dato"]


class EstimacionRelicitacion(BaseModel):
    """Lo que se sabe del concurso siguiente, común a Cartera, Agenda y Renovaciones.

    Tres casos: ya ha salido (``relicitacion_licitacion_id``), se espera en un margen
    (``relicitacion_desde`` a ``relicitacion_hasta``) o no hay con qué estimarlo, y
    entonces todo es NULL. Es una estimación y se enseña con su muestra.
    """

    #: La mitad de los contratos parecidos volvió a salir dentro de este margen.
    relicitacion_desde: date | None = None
    relicitacion_hasta: date | None = None
    #: La fecha que deja la mitad de los casos a cada lado.
    relicitacion_central: date | None = None
    #: Desde cuándo toca prepararse, antes de que empiece el margen.
    relicitacion_preparar: date | None = None
    #: Cuántos contratos parecidos hay detrás.
    relicitacion_n: int | None = None
    #: El porqué: qué prórroga le queda al contrato.
    relicitacion_grupo: GrupoProrroga | None = None
    #: El concurso siguiente, si ya se ha publicado, y su último día de presentación.
    relicitacion_licitacion_id: str | None = None
    relicitacion_limite: date | None = None
