"""Lo que no está en plazo, entero, para la pantalla Licitaciones.

La web reparte, filtra y ordena las cerradas con el mismo código que las abiertas, así que
necesita todas (ADR-014). Son unas 46.000: fila a fila, 50 MB de JSON que repiten el nombre
de cada columna y de cada órgano. Por columnas, con cada texto repetido una sola vez, y
comprimido, unos 5.

Armarlo son decenas de segundos, así que lo deja hecho la ingesta, ya comprimido, y la API
sirve esos bytes sin abrirlos.
"""

from __future__ import annotations

import base64
import gzip
from collections.abc import Iterable, Iterator, Mapping
from datetime import timedelta
from itertools import batched
from typing import Final

from pydantic import BaseModel, Field, TypeAdapter

from db.repositories.adjudicaciones import AdjudicacionRepository
from db.repositories.bajas import bajas_de_expedientes
from db.repositories.licitaciones import LicitacionRepository
from services._data_cache import SignalAwareCache
from services.licitaciones_lista import (
    columnas_de_lista,
    dia_publicado,
    leer_certificaciones,
    nombres_de_grupos_cpv,
)
from services.precalculo import Precalculo
from shared.dates import hoy_peninsular
from shared.etag import etag_debil
from shared.identidad_placsp import expediente_natural

_licitaciones = LicitacionRepository()
_adjudicaciones = AdjudicacionRepository()

#: Expedientes por consulta: todas las filas a la vez no caben en la memoria de la API
#: cuando le toca calcularlo en vivo.
_TRAMO: Final = 5_000


class ColumnaDeTextos(BaseModel):
    """Cada texto distinto una vez y, por licitación, su posición en ``valores``."""

    valores: list[str]
    filas: list[int | None]


class ColumnaDeListas(BaseModel):
    """Como :class:`ColumnaDeTextos`, con varios textos por licitación. ``null``: no se sabe."""

    valores: list[str]
    filas: list[list[int] | None]


class FueraDePlazo(BaseModel):
    """Una lista por columna, todas en el orden de ``id_externo``.

    Las de nombre igual a las de ``GET /licitaciones/en-plazo`` valen lo mismo; las fechas,
    sin hora.
    """

    id_externo: list[str]
    expediente: list[str | None] = Field(description="``null`` si es el mismo ``id_externo``.")
    titulo: list[str]
    organo_contratacion: ColumnaDeTextos
    estado: ColumnaDeTextos
    fecha_publicacion: ColumnaDeTextos
    fecha_limite: ColumnaDeTextos
    fecha_inicio: ColumnaDeTextos
    fecha_fin: ColumnaDeTextos
    fecha_actualizacion_fuente: ColumnaDeTextos
    primera_extraccion: ColumnaDeTextos
    ccaa: ColumnaDeTextos
    provincia: ColumnaDeTextos
    tecnologia: ColumnaDeTextos
    ml_tech_principal: ColumnaDeTextos
    procedimiento: ColumnaDeTextos
    tramitacion: ColumnaDeTextos
    tipo_contrato: ColumnaDeTextos
    grupo_cpv: ColumnaDeTextos
    sistema_contratacion: ColumnaDeTextos
    ministerio: ColumnaDeTextos
    sector: ColumnaDeTextos
    origen: ColumnaDeTextos
    pliegos: ColumnaDeTextos
    certificaciones: ColumnaDeListas
    importe: list[float | None]
    importe_con_iva: list[float | None]
    valor_estimado: list[float | None]
    peso_precio_pct: list[float | None]
    garantia_definitiva_pct: list[float | None]
    duracion_meses: list[float | None]
    n_lotes: list[int | None]
    admite_prorroga: list[bool | None]
    fondos_ue: list[bool | None]
    adjudicatarios: ColumnaDeListas
    fecha_adjudicacion: ColumnaDeTextos = Field(
        description="La última, si los lotes se adjudicaron en días distintos."
    )
    importe_adjudicado: list[float | None]
    baja_real_pct: list[float | None] = Field(
        description="Lo adjudicado contra el presupuesto de esos lotes; ``null`` si no se puede medir."
    )
    n_ofertas: list[int | None] = Field(description="Las del lote que más recibió.")
    pyme: list[bool | None] = Field(description="Si el anuncio dice que ganó una pyme.")
    grupos_cpv: dict[str, str] = Field(description="El nombre de cada ``grupo_cpv`` que sale.")


_CON_VALORES: Final = frozenset(
    nombre
    for nombre, campo in FueraDePlazo.model_fields.items()
    if campo.annotation in (ColumnaDeTextos, ColumnaDeListas)
)
_COLUMNAS: Final = tuple(n for n in FueraDePlazo.model_fields if n != "grupos_cpv")
_FECHAS: Final = (
    "fecha_publicacion",
    "fecha_limite",
    "fecha_actualizacion_fuente",
    "primera_extraccion",
)


def _filas() -> Iterator[Mapping[str, object]]:
    # Con lo que cierra hasta mañana, aunque siga abierto: lo calculado hoy se sirve también
    # pasada la medianoche, y lo que cerrase hoy no estaría ni aquí ni entre las abiertas.
    ids = _licitaciones.ids_fuera_de_plazo(hoy_peninsular() + timedelta(days=2))
    for tramo in batched(ids, _TRAMO, strict=False):
        certificaciones = leer_certificaciones(tramo)
        adjudicadas = _adjudicaciones.de_expedientes(tramo)
        bajas = bajas_de_expedientes(list(adjudicadas))
        for fila in _licitaciones.list_de_ids(tramo):
            id_externo = fila["id_externo"]
            expediente = expediente_natural(id_externo)
            adjudicada = adjudicadas.get(id_externo)
            baja = bajas.get(id_externo)
            yield {
                **fila,
                **columnas_de_lista(fila, certificaciones),
                **{nombre: dia_publicado(fila[nombre]) for nombre in _FECHAS},
                "expediente": None if expediente == id_externo else expediente,
                "adjudicatarios": adjudicada and adjudicada["adjudicatarios"],
                "fecha_adjudicacion": adjudicada
                and dia_publicado(adjudicada["fecha_adjudicacion"]),
                "importe_adjudicado": adjudicada and adjudicada["importe_adjudicado"],
                "n_ofertas": adjudicada and adjudicada["n_ofertas"],
                "pyme": adjudicada and adjudicada["pyme"],
                "baja_real_pct": baja and round(baja["baja_pct"], 1),
            }


def _en_columnas(filas: Iterable[Mapping[str, object]]) -> FueraDePlazo:
    posicion: dict[str, dict[str, int]] = {nombre: {} for nombre in _CON_VALORES}
    columnas: dict[str, list[object]] = {nombre: [] for nombre in _COLUMNAS}
    for fila in filas:
        for nombre, columna in columnas.items():
            valor = fila[nombre]
            if nombre in posicion:
                vistos = posicion[nombre]
                if isinstance(valor, list):
                    valor = [vistos.setdefault(texto, len(vistos)) for texto in valor]
                else:
                    # Un texto vacío es que la fuente no lo dio.
                    valor = vistos.setdefault(str(valor), len(vistos)) if valor else None
            columna.append(valor)
    return FueraDePlazo.model_validate(
        {
            nombre: {"valores": list(posicion[nombre]), "filas": columna}
            if nombre in posicion
            else columna
            for nombre, columna in columnas.items()
        }
        | {"grupos_cpv": nombres_de_grupos_cpv(posicion["grupo_cpv"])}
    )


def _comprimido() -> str:
    cuerpo = TypeAdapter(FueraDePlazo).dump_json(_en_columnas(_filas()))
    return base64.b64encode(gzip.compress(cuerpo, mtime=0)).decode("ascii")


#: shortcut: todo en una respuesta, partir por año de publicación si pasa de 10 MB
#: comprimida (crece unas 13.600 licitaciones al año).
#: Se guarda como texto opaco: si cambian las columnas, el nombre de la métrica también.
FUERA_DE_PLAZO = Precalculo("ls_fuera_de_plazo_v2", TypeAdapter(str), _comprimido)

#: Cada lectura baja varios MB de la base; lo que la renueva es la señal de la ingesta.
_EN_MEMORIA: SignalAwareCache[tuple[bytes, str]] = SignalAwareCache(ttl=3600)


def _leer() -> tuple[bytes, str]:
    comprimido = base64.b64decode(FUERA_DE_PLAZO.obtener())
    return comprimido, etag_debil(comprimido)


def fuera_de_plazo_comprimido() -> tuple[bytes, str]:
    """El JSON de :class:`FueraDePlazo`, en gzip, y su ETag."""
    return _EN_MEMORIA.get(_leer)


def olvidar_fuera_de_plazo() -> None:
    _EN_MEMORIA.clear()
