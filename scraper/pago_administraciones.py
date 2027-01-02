"""Periodo medio de pago a proveedores: los ficheros mensuales de Hacienda.

La Secretaría de Estado de Hacienda publica un Excel por mes con todas las
administraciones, unos dos meses después. Los de marzo, junio, septiembre y diciembre
traen todos los ayuntamientos; los demás, solo los grandes. Los corrige más tarde, y a
veces el último sale con comunidades y ayuntamientos en blanco: por eso se releen los
:data:`MESES_A_LEER` últimos y gana el más nuevo que traiga cifra.

Aviso legal de la sede (leído el 2027-01-02): se puede reutilizar citando la fuente y la
fecha, sin desnaturalizar el dato ni dar a entender que el Ministerio lo respalda.

Lo corre de noche ``scheduler.reprocesos`` (``pago-administraciones``).
"""

from __future__ import annotations

import io
import re
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import closing
from dataclasses import replace
from typing import TYPE_CHECKING

import requests

from config import USER_AGENT, settings
from db.repositories import pago_administraciones as repo
from db.repositories.pago_administraciones import EntidadPago
from observability import get_logger
from scraper.resilience import leer_cuerpo_acotado, pedir_con_reintentos, status_de
from services.pago_administraciones import ESTADO, URL_MES, buscable, comunidad

if TYPE_CHECKING:
    from openpyxl.worksheet._read_only import ReadOnlyWorksheet

log = get_logger(__name__)

MESES_A_LEER = 5
#: El trimestral ocupa 2,3 MB.
_MAX_BYTES = 30_000_000

_MUNICIPIO = "Ayuntamiento"
_CIUDAD = "Ciudad Autónoma"
#: Los tipos de corporación que se guardan. Las entidades menores que un municipio, no:
#: 3.679, con nombres repetidos, y ninguna licita tecnología.
_TIPOS_LOCALES = frozenset(
    {
        _MUNICIPIO,
        _CIUDAD,
        "Diputación/Consejo/Cabildo",
        "Comarca",
        "Mancomunidad",
        "Área Metropolitana",
        "Agrupación Municipios",
    }
)
_ARTICULO_RE = re.compile(r"^(.+?)\s*\((el|la|los|las|l'|els|les|o|a|os|as|es|sa|ses)\)$", re.I)

_NEXO_RE = re.compile(r"(?<=\s)(?:A|DE|DEL|E|EL|EN|LA|LAS|LOS|PARA|POR|Y)(?=\s)")
#: Una palabra entera, salvo un número romano o lo que va entre paréntesis, que son siglas.
_PALABRA_RE = re.compile(r"\b(?!I+\b)[^\W\d_]{2,}\b(?![^()]*\))")


def _texto(valor: object) -> str:
    return " ".join(str(valor or "").split())


def _sin_gritar(nombre: str) -> str:
    """«INSTITUTO NACIONAL DE ESTADÍSTICA, O.A.» → «Instituto Nacional de Estadística, O.A.»."""
    if not nombre.isupper():
        return nombre
    con_nexos = _NEXO_RE.sub(lambda m: m[0].lower(), nombre)
    return _PALABRA_RE.sub(lambda m: m[0] if m[0].islower() else m[0].capitalize(), con_nexos)


def _dias(valor: object) -> float | None:
    """Los días, o ``None`` si no consta: «Sin datos», en blanco o 0.

    Un 0 sale con las dos ratios a 0: no hubo facturas, que no es pagar en el día.
    """
    try:
        dias = round(float(str(valor).replace(",", ".")), 2)
    except ValueError:
        return None
    return dias if dias > 0 else None


def _tabla(hoja: ReadOnlyWorksheet, columnas: Sequence[str]) -> Iterator[tuple[object, ...]]:
    """Las filas de una hoja, solo con ``columnas``, buscadas por su rótulo.

    Un rótulo que falta es un cambio de formato: mejor fallar que guardar otra columna.
    """
    indices: list[int] | None = None
    for fila in hoja.iter_rows(values_only=True):
        if indices is None:
            rotulos = [_texto(c).lower() for c in fila]
            if "periodo medio de pago" in rotulos:
                indices = [
                    next(i for i, r in enumerate(rotulos) if r.startswith(c)) for c in columnas
                ]
            continue
        yield tuple(fila[i] if i < len(fila) else None for i in indices)
    if indices is None:
        raise ValueError(f"{hoja.title}: no está la columna del periodo medio de pago")


def _de_una(conjunto: EntidadPago, entidad: str, *, propia: bool) -> EntidadPago:
    """La fila de ``entidad`` dentro de ``conjunto``: sin nombre, él; ``propia``, ella sola."""
    if not entidad:
        return conjunto
    if propia:
        return replace(
            conjunto, clave=f"{conjunto.clave}|propia", padre=conjunto.clave, alcance="propia"
        )
    return replace(
        conjunto,
        clave=f"{conjunto.clave}|{buscable(entidad)}",
        padre=conjunto.clave,
        alcance="entidad",
        nombres=(buscable(entidad),),
        nombre=entidad,
    )


def _estado(hoja: ReadOnlyWorksheet, periodo: str) -> Iterator[EntidadPago]:
    for codigo, nombre, dias in _tabla(hoja, ("código", "entidades", "periodo medio de pago")):
        entidad = _texto(nombre)
        if not entidad or codigo in ("AC", "FSS"):
            continue  # La suma del subsector.
        conjunto = EntidadPago(
            clave=ESTADO,
            padre=None,
            alcance="conjunto",
            comunidad="",
            nombres=(ESTADO,),
            nombre="Administración General del Estado",
            periodo=periodo,
            dias=_dias(dias),
        )
        yield _de_una(conjunto, "" if codigo == "AG 0" else _sin_gritar(entidad), propia=False)


def _comunidades(hoja: ReadOnlyWorksheet, periodo: str) -> Iterator[EntidadPago]:
    vistas: set[str] = set()
    for donde, dependiente, dias in _tabla(
        hoja, ("comunidad autónoma", "entidad dependiente", "periodo medio de pago")
    ):
        if not (de := comunidad(_texto(donde))):
            continue
        entidad = _texto(dependiente)
        # La primera fila de cada una es el conjunto, sin nombre; la segunda, ella sola.
        propia = bool(entidad) and de not in vistas
        if entidad:
            vistas.add(de)
        conjunto = EntidadPago(
            clave=f"comunidad|{de}",
            padre=None,
            alcance="conjunto",
            comunidad=de,
            nombres=(f"comunidad {de}",),
            # «Comunidad Autónoma de Andalucía» es como se llama ella sola.
            nombre=entidad if propia else _texto(donde),
            periodo=periodo,
            dias=_dias(dias),
        )
        yield _de_una(conjunto, entidad, propia=propia)


def _nombre_local(tipo: str, nombre: str) -> str:
    if articulo := _ARTICULO_RE.match(nombre):
        nexo = "" if articulo[2].endswith("'") else " "
        nombre = f"{articulo[2].capitalize()}{nexo}{articulo[1]}"
    if tipo == _MUNICIPIO:
        return f"Ayuntamiento de {nombre}"
    if tipo == _CIUDAD:
        return f"Ciudad Autónoma de {nombre}"
    return nombre.replace("Diputación Prov.", "Diputación Provincial").replace("Cm. ", "Comarca ")


def _locales(hoja: ReadOnlyWorksheet, periodo: str) -> Iterator[EntidadPago]:
    for donde, provincia, uno, otro, tipo_dependiente, dependiente, dias in _tabla(
        hoja,
        (
            "comunidad autónoma",
            "provincia",
            "tipo de entidad principal",
            "entidad principal",
            "tipo de entidad dependiente",
            "entidad dependiente",
            "periodo medio de pago",
        ),
    ):
        tipo, principal = _texto(uno), _texto(otro)
        if principal in _TIPOS_LOCALES:
            # Octubre de 2026 salió con las dos columnas cambiadas de sitio.
            tipo, principal = principal, tipo
        de = comunidad(_texto(donde)) or ""
        # Ceuta y Melilla no están en ninguna comunidad.
        if tipo not in _TIPOS_LOCALES or not (de or tipo == _CIUDAD):
            continue
        entidad = _texto(dependiente)
        # «Pamplona/Iruña» son dos nombres del mismo sitio. En las demás la barra es texto.
        formas = principal.split("/") if tipo in (_MUNICIPIO, _CIUDAD) else [principal]
        nombres = tuple(
            dict.fromkeys(buscable(_nombre_local(tipo, _texto(f))) for f in formas if _texto(f))
        )
        conjunto = EntidadPago(
            # Hay municipios que se llaman igual en dos provincias de la misma comunidad.
            clave=f"local|{de}|{_texto(provincia).lower()}|{nombres[0]}",
            padre=None,
            alcance="conjunto",
            comunidad=de,
            nombres=nombres,
            nombre=_nombre_local(tipo, principal),
            periodo=periodo,
            dias=_dias(dias),
        )
        yield _de_una(
            conjunto,
            entidad,
            propia=entidad == principal and _texto(tipo_dependiente) == tipo,
        )


def leer_libro(contenido: bytes, periodo: str) -> list[EntidadPago]:
    """Todas las entidades del Excel de ``periodo`` (``AAAA-MM``), sin las repetidas."""
    import openpyxl

    libro = openpyxl.load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
    with closing(libro):
        filas = [
            *_estado(libro["Tabla 2"], periodo),
            *_estado(libro["Tabla 3"], periodo),
            *_comunidades(libro["Tabla 4.2"], periodo),
            *_locales(libro["Tabla 5.2"], periodo),
        ]
    # Dos entidades con la misma clave no se distinguen: no vale ninguna.
    veces = Counter(f.clave for f in filas)
    return [f for f in filas if veces[f.clave] == 1]


def descargar(mes: str) -> bytes | None:
    """El Excel de un mes, o ``None`` si Hacienda aún no lo ha publicado."""
    try:
        respuesta = pedir_con_reintentos(
            lambda: requests.get(
                URL_MES.format(mes=mes),
                headers={"User-Agent": USER_AGENT},
                timeout=settings.REQUEST_TIMEOUT,
                stream=True,
            )
        )
    except requests.HTTPError as exc:
        if status_de(exc) == 404:
            return None
        raise
    return leer_cuerpo_acotado(respuesta, max_bytes=_MAX_BYTES, descripcion=f"PMP de {mes}")


def cargar(meses: Sequence[str]) -> int:
    """Guarda las cifras de estos meses y dice cuántas filas cambiaron.

    Los que aún no están publicados se saltan. Que no esté ninguno es que Hacienda cambió
    la dirección: falla, para que avise.
    """
    escritas = leidos = 0
    for mes in meses:
        contenido = descargar(mes)
        if contenido is None:
            continue
        leidos += 1
        filas = leer_libro(contenido, mes)
        escritas += repo.guardar(filas)
        con_dato = sum(f.dias is not None for f in filas)
        log.info("pago_administraciones_mes", mes=mes, entidades=len(filas), con_dato=con_dato)
    if not leidos:
        raise RuntimeError(f"Hacienda no tiene el periodo medio de pago de {', '.join(meses)}")
    return escritas
