"""F1.2 — la paleta ⌘K busca lo que el usuario tiene en la cabeza.

Hoy la paleta navega entre espacios, salta a un expediente por id y manda
texto libre a Detalle. Eso convierte «Indra» en una búsqueda de expedientes
cuyo título contiene «Indra», que casi nunca es lo que alguien quiere al
escribir el nombre de una empresa: quiere el perfil de esa empresa.

Cuatro tipos, un único endpoint
-------------------------------
Expedientes, empresas, órganos y oportunidades de la organización. Uno solo
porque la paleta abre con una tecla y no puede encadenar cuatro peticiones ni
decidir el tipo por adelantado: el usuario escribe y la respuesta dice qué
encontró de cada clase.

El NIF es un caso aparte
------------------------
Un NIF exacto **no es una búsqueda**, es una identificación: quien lo teclea
sabe exactamente a quién busca. La respuesta lo marca (``exacto``) para que la
paleta abra el perfil directamente en vez de enseñar una lista de un elemento
que hay que pulsar.

Ámbito
------
Expedientes, empresas y órganos son públicos dentro del producto. Las
oportunidades son de la organización, y por eso el servicio exige
``organization_id`` para buscarlas: sin él no las busca, no las busca «todas».
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

from observability.logging import get_logger

if TYPE_CHECKING:
    # Solo para la anotación: el repositorio se importa dentro de `buscar_global`.
    from db.repositories.busqueda import ResultadoPaleta

log = get_logger(__name__)

TipoResultado = Literal["expediente", "empresa", "organo", "oportunidad"]

#: NIF/CIF español: letra o dígito, siete dígitos, letra o dígito de control.
#: Se usa para **detectar la intención**, no para validar: un NIF con letra de
#: control equivocada sigue siendo alguien tecleando un NIF, y devolverle una
#: búsqueda por texto sería peor que buscarlo y no encontrarlo.
_NIF_RE = re.compile(r"^[A-Za-z0-9]\d{7}[A-Za-z0-9]$")

#: Mínimo para buscar. Con menos de tres caracteres cualquier término casa con
#: media tabla y la paleta se convierte en una lista aleatoria.
MIN_LONGITUD = 3


class ResultadoBusqueda(BaseModel):
    """Un resultado, con lo justo para pintar una fila de la paleta."""

    model_config = ConfigDict(extra="forbid")

    tipo: TipoResultado
    #: Identificador con el que navegar. Su forma depende del tipo: el
    #: `id_externo` del expediente, el id numérico de la empresa como texto,
    #: el nombre normalizado del órgano (hasta que exista el maestro, C1.2).
    id: str
    titulo: str
    #: Segunda línea: el órgano de un expediente, el NIF de una empresa. Puede
    #: faltar, y entonces la fila va a una línea en vez de con un hueco.
    subtitulo: str | None = None
    #: `True` sólo para la identificación por NIF exacto: la paleta abre el
    #: perfil sin pasar por la lista.
    exacto: bool = False
    #: Solo en `expediente`, y null si no constan: el código de estado (`PUB`,
    #: `ADJ`…), el cierre del plazo en ISO y el importe de licitación en euros.
    estado: str | None = None
    fecha_limite: str | None = None
    importe: float | None = None


class BusquedaGlobal(BaseModel):
    """La respuesta de la paleta."""

    model_config = ConfigDict(extra="forbid")

    q: str
    resultados: list[ResultadoBusqueda] = Field(default_factory=list)
    #: Conteo por tipo, para que la paleta pueda agrupar sin recontar y para
    #: que «no hay empresas que se llamen así» sea distinguible de «no busqué
    #: empresas».
    por_tipo: dict[str, int] = Field(default_factory=dict)
    #: Qué se buscó. Sin organización no se buscan oportunidades, y decirlo
    #: evita que el usuario crea que su equipo no tiene ninguna.
    tipos_buscados: list[str] = Field(default_factory=list)
    #: Motivo de no haber buscado, si no se buscó.
    sin_busqueda: str | None = None


def es_nif(termino: str) -> bool:
    """``True`` si el término tiene forma de NIF/CIF."""
    return bool(_NIF_RE.match(termino.strip()))


def _fila(
    tipo: TipoResultado,
    id_: str | int,
    titulo: str | None,
    subtitulo: str | None = None,
    *,
    exacto: bool = False,
    estado: str | None = None,
    fecha_limite: str | None = None,
    importe: float | None = None,
) -> ResultadoBusqueda:
    return ResultadoBusqueda(
        tipo=tipo,
        id=str(id_),
        titulo=str(titulo or id_),
        subtitulo=str(subtitulo) if subtitulo else None,
        exacto=exacto,
        estado=estado,
        fecha_limite=fecha_limite,
        # Un 0 es «no informado», como en el Radar.
        importe=importe or None,
    )


def buscar_global(
    q: str,
    *,
    organization_id: int | None = None,
    limite_por_tipo: int = 5,
) -> BusquedaGlobal:
    """Busca en los cuatro tipos y devuelve lo que encuentre de cada uno.

    Cada tipo se busca en su propio ``try``: una tabla caída no puede dejar la
    paleta sin resultados de las otras tres. Es la misma decisión que toma el
    Radar con sus señales, y por el mismo motivo — la alternativa es que un
    fallo parcial se vea como «no hay nada».
    """
    termino = q.strip()
    if len(termino) < MIN_LONGITUD:
        return BusquedaGlobal(
            q=termino,
            sin_busqueda=f"Escribe al menos {MIN_LONGITUD} caracteres.",
        )

    from db.repositories.busqueda import BusquedaRepository

    repo = BusquedaRepository()
    resultados: list[ResultadoBusqueda] = []
    buscados: list[str] = []

    # 1. NIF exacto: identificación, no búsqueda. Va primero y, si acierta, la
    #    empresa encontrada encabeza la lista.
    if es_nif(termino):
        try:
            empresa = repo.empresa_por_nif(termino.upper())
            if empresa is not None:
                resultados.append(
                    _fila(
                        "empresa",
                        empresa["id"],
                        empresa.get("nombre_canonico"),
                        empresa.get("nif"),
                        exacto=True,
                    )
                )
        except Exception:
            log.warning("busqueda_global_nif_error", exc_info=True)

    fuentes: list[tuple[TipoResultado, Callable[[], list[ResultadoPaleta]]]] = [
        ("expediente", lambda: repo.expedientes(termino, limite_por_tipo)),
        ("empresa", lambda: repo.empresas(termino, limite_por_tipo)),
        ("organo", lambda: repo.organos(termino, limite_por_tipo)),
    ]
    # Oportunidades: sólo con organización. Sin ella **no se buscan**, que no es
    # lo mismo que buscarlas y no encontrar ninguna — la respuesta lo declara en
    # `tipos_buscados`.
    if organization_id is not None:
        fuentes.append(
            ("oportunidad", lambda: repo.oportunidades(termino, organization_id, limite_por_tipo))
        )
    for tipo, cargar in fuentes:
        buscados.append(tipo)
        try:
            for fila in cargar():
                resultados.append(
                    _fila(
                        tipo,
                        fila["id"],
                        fila.get("titulo"),
                        fila.get("subtitulo"),
                        estado=fila.get("estado"),
                        fecha_limite=fila.get("fecha_limite"),
                        importe=fila.get("importe"),
                    )
                )
        except Exception:
            log.warning("busqueda_global_error", tipo=tipo, exc_info=True)

    return BusquedaGlobal(
        q=termino,
        resultados=resultados,
        por_tipo=Counter(r.tipo for r in resultados),
        tipos_buscados=buscados,
    )
