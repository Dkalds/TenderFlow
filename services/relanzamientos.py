"""«Parece la segunda convocatoria de…»: reconocer la licitación que sale después de una fallida.

Ninguna fuente publica ese enlace, así que se deduce y se dice como deducción. La regla
es conservadora: mismo órgano, mismo sector, presupuesto parecido y publicada como mucho
180 días después de acabar el plazo de la anterior (``db.repositories.relanzamientos``),
y además el título, aquí abajo.

Ensayado en producción el 2027-01-02: 330 pares con la anterior en ``ANUL`` y 681 con la
anterior resuelta sin adjudicación guardada. De 161 leídos uno a uno (114 y 47), uno no
era la misma compra; tenía el presupuesto a cero, y por eso se exige que lo haya.
"""

from __future__ import annotations

import re
from itertools import groupby
from operator import itemgetter
from typing import TYPE_CHECKING

from db.repositories import relanzamientos as repo
from observability.logging import get_logger
from shared.dates import a_fecha
from shared.dto import ConvocatoriaAnterior
from shared.texto import sin_tildes

if TYPE_CHECKING:
    from collections.abc import Iterable

    from db.repositories.relanzamientos import FilaCandidata, FilaConvocatoria

log = get_logger(__name__)

#: Palabras que no distinguen una compra de otra, en castellano y en catalán.
_VACIAS = frozenset(
    re.findall(
        r"\w+",
        "de la el los las del en para per els les al un una dels amb con por su sus que es lo "
        "als seva objeto objecte contrato contracte contratacion contractacio licitacion "
        "licitacio servicio servicios servei serveis suministro subministrament ayuntamiento "
        "ajuntament",
    )
)
#: Lo que añade al título quien vuelve a sacarlo: «(segunda convocatoria por haberse
#: declarado desierta la anterior)», «(licitación tras desierto)». Ya plegado.
_REPETICION = re.compile(
    r"\b(?:segunda|segona|2\.?a|tercera|3\.?a|nueva|nova)\s+(?:convocatoria|licitacion?)\b"
    r"(?:\W+(?:por|per|tras)\b[^)]*?\bdesi?ert\w*(?:\s+la\s+(?:anterior|primera)\b)?"
    r"(?:\s+convocatoria)?)?"
    r"|\btras\s+(?:declaracion\s+de\s+)?desierto\b"
)
#: La letra que nombra una parte («edificio B», «fase I», «lot C»). Ya plegado. En singular
#: y sin las que son conjunción: «edificios y colegios» no nombra ninguna.
_PARTE = re.compile(
    r"\b(lote?|fase|edificio?|zona|grupo?|bloque|bloc|sector|parcela|tramo?|unidad|unitat|modulo?"
    r"|planta|area|anexo|annex|categoria|tipo|tipus)\W{1,3}([a-df-np-tvwxz])\b"
)
#: «Segunda fase», «parte III».
_ORDINAL = re.compile(r"(?:(?:primer|segund|segon|tercer|cuart|quart|quint)[oa]?|[ivx]{2,4})$")
#: Un título con menos («Limpieza viaria») lo repiten contratos distintos del mismo órgano.
_PALABRAS_MINIMAS = 3
_PARECIDO_MINIMO = 0.8


def _palabras(plegado: str) -> frozenset[str]:
    # Con una cifra delante, la letra de una parte cuenta como el número que es.
    return frozenset(
        p
        for p in re.split(r"[^a-z0-9]+", _PARTE.sub(r"\1 0\2", plegado))
        if (len(p) > 1 or p.isdigit()) and p not in _VACIAS
    )


def _es_numero(palabra: str) -> bool:
    return any(c.isdigit() for c in palabra) or _ORDINAL.match(palabra) is not None


def misma_compra(titulo: str, presupuesto: float, otro: str, otro_presupuesto: float) -> bool:
    """¿Piden lo mismo ``titulo``, la nueva, y ``otro``, la anterior?

    Con las mismas palabras, o casi las mismas y el mismo presupuesto. «Casi» no admite
    que cada uno traiga un número que el otro no («lote 2» y «lote 3», «fase I» y «fase
    II», «año 2025» y «año 2026»): ahí el número es lo que los distingue. Decir que es la
    segunda no cuenta como diferencia, salvo que la anterior también lo diga («2ª
    licitación» y «3ª licitación»).
    """
    nuevo, anterior = sin_tildes(titulo.lower()), sin_tildes(otro.lower())
    if not _REPETICION.search(anterior):
        nuevo = _REPETICION.sub(" ", nuevo)
    a, b = _palabras(nuevo), _palabras(anterior)
    if min(len(a), len(b)) < _PALABRAS_MINIMAS:
        return False
    if a == b:
        return True
    numeros_propios = [any(map(_es_numero, lado)) for lado in (a - b, b - a)]
    return (
        len(a & b) / len(a | b) >= _PARECIDO_MINIMO
        and abs(presupuesto - otro_presupuesto) <= 0.01 * otro_presupuesto
        and not all(numeros_propios)
    )


def emparejar(candidatas: Iterable[FilaCandidata]) -> dict[str, str]:
    """``{licitación: la que parece volver a sacar}``, de filas ordenadas de reciente a antigua.

    Vale la convocatoria **inmediata**: si la última de la misma compra se adjudicó o
    sigue abierta, esta no relanza a la fallida de antes.
    """
    pares: dict[str, str] = {}
    for licitacion_id, filas in groupby(candidatas, key=itemgetter("licitacion_id")):
        inmediata = next(
            (
                f
                for f in filas
                if misma_compra(
                    f["titulo"], f["presupuesto"], f["anterior_titulo"], f["anterior_presupuesto"]
                )
            ),
            None,
        )
        if inmediata is not None and inmediata["anterior_fallida"]:
            pares[licitacion_id] = inmediata["anterior_id"]
    return pares


def recalcular_relanzamientos() -> int:
    """Empareja el corpus entero y devuelve cuántas licitaciones relanzan a otra.

    shortcut: solo expedientes enteros; el lote que quedó desierto y vuelve a salir solo
    no se empareja. Subirlo cuando ``resultados_sin_adjudicar`` tenga el histórico y se
    pueda medir cuántos hay y con qué título salen.
    """
    filas = repo.candidatas()
    if len(filas) >= repo.MAX_CANDIDATAS:
        raise RuntimeError(f"{len(filas)} candidatas: el tope dejaría parejas fuera")
    pares = emparejar(filas)
    nuevos = repo.sustituir(pares)
    log.info("relanzamientos.recalculados", total=len(pares), nuevos=nuevos)
    return len(pares)


def _importe_comparable(fila: FilaConvocatoria) -> tuple[float | None, str]:
    """El presupuesto y su base: sin IVA si se sabe; si no, el publicado con lo que diga."""
    if fila["importe_base_sin_iva"] is not None:
        return fila["importe_base_sin_iva"], "sin_iva"
    return fila["importe"], fila["importe_tipo"] or "desconocido"


def _dias_de_plazo(fila: FilaConvocatoria) -> int | None:
    publicada, limite = a_fecha(fila["fecha_publicacion"]), a_fecha(fila["fecha_limite"])
    dias = (limite - publicada).days if publicada and limite else None
    return dias if dias is not None and dias >= 0 else None


def convocatoria_anterior(licitacion_id: str) -> ConvocatoriaAnterior | None:
    """La convocatoria fallida que esta parece repetir, con lo que cambia entre las dos."""
    par = repo.par_de(licitacion_id)
    # Sin motivo, la anterior se ha adjudicado desde la última pasada.
    if par is None or par[0]["motivo"] is None:
        return None
    anterior, actual = par
    importe, base = _importe_comparable(anterior)
    importe_actual, base_actual = _importe_comparable(actual)
    return ConvocatoriaAnterior.model_validate(
        {
            "id_externo": anterior["id_externo"],
            "titulo": anterior["titulo"],
            "motivo": anterior["motivo"],
            "fecha_publicacion": anterior["fecha_publicacion"],
            "importe": importe,
            "importe_tipo": base,
            # Con bases distintas, o sin saber cuáles son, la diferencia puede ser solo el IVA.
            "importe_actual": importe_actual
            if base == base_actual and base != "desconocido"
            else None,
            "dias_de_plazo": _dias_de_plazo(anterior),
            "dias_de_plazo_actual": _dias_de_plazo(actual),
        }
    )
