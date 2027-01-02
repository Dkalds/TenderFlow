"""Las columnas de la pantalla Licitaciones, escritas igual vengan de donde vengan.

Por ellas se filtra, se ordena y se agrupa en la web: dos maneras de escribir lo mismo
serían dos opciones del mismo filtro, y un 0 que es «no se publicó», un importe.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Final, Literal, TypedDict

from pydantic import ValidationError

from db.repositories.licitaciones import LicitacionEnPlazoRow
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from db.sql_fragments import normaliza_codigo
from observability.logging import get_logger
from services._data_cache import SignalAwareCache
from services.classification import cpv_nombre
from services.ml.baja_model import MODEL_NAME
from services.ml.vigilancia import merece_cifra
from services.normas import ENS, normas_de
from services.rag.valor_en_cita import sin_lo_contradicho
from services.renovaciones_prorroga import admite_prorroga
from shared.dates import es_fecha_plausible, fecha_de_plazo
from shared.duracion import meses_de
from shared.fondos_ue import hay_fondos_ue
from shared.geo import provincia_de
from shared.identidad_placsp import es_fuente_placsp
from shared.procedimientos import codigo_tipo_contrato
from shared.tender_facts import TenderFactSheet

log = get_logger(__name__)

Pliegos = Literal["leidos", "publicados", "sin_publicar"]

#: Los portales que dan los lotes y los pliegos. En los demás (TED, los RSS autonómicos), que no
#: estén aquí no dice que no los haya.
_CON_DETALLE: Final = ("placsp", "pscp")

OTRAS_CERTIFICACIONES: Final = "Otras"
#: Las fuentes rellenan «sin fecha de fin» con 2999-12-31 y parecidos.
_ULTIMO_ANIO: Final = 2099

#: De las abiertas, y las mismas para todos: releer y contrastar las fichas en cada visita no cabe.
_CERTIFICACIONES: SignalAwareCache[dict[str, list[str]]] = SignalAwareCache()


class ColumnasDeLista(TypedDict):
    """Lo que cambia, o se deduce, respecto a la fila de ``licitaciones``."""

    importe: float | None
    valor_estimado: float | None
    importe_con_iva: float | None
    procedimiento: str | None
    tramitacion: str | None
    provincia: str | None
    tipo_contrato: str | None
    grupo_cpv: str | None
    origen: str
    admite_prorroga: bool | None
    fondos_ue: bool | None
    pliegos: Pliegos | None
    certificaciones: list[str] | None
    n_lotes: int | None
    duracion_meses: float | None
    baja_esperada_pct: float | None
    baja_desde_pct: int | None
    baja_hasta_pct: int | None
    fecha_inicio: str | None
    fecha_fin: str | None


def _codigo(valor: str | None) -> str | None:
    return normaliza_codigo(valor) if valor else None


def _en_enteros(fraccion: float | None) -> int | None:
    return None if fraccion is None else round(fraccion * 100)


def dia_publicado(valor: str | None) -> str | None:
    """El día en Madrid, o ``None`` si la fuente no lo dio o escribió uno imposible."""
    dia = fecha_de_plazo(valor)
    if dia is None or dia.year >= _ULTIMO_ANIO or not es_fecha_plausible(dia.isoformat()):
        return None
    return dia.isoformat()


def _origen(fuente: str) -> str:
    """El portal. Los conectores de PLACSP escriben el suyo (``placsp_…_bulk_202601``)."""
    return "placsp" if es_fuente_placsp(fuente) or fuente.startswith("placsp") else fuente


def _pliegos(leidos: bool, con_pliegos: bool, origen: str) -> Pliegos | None:
    if leidos:
        return "leidos"
    if con_pliegos:
        return "publicados"
    return "sin_publicar" if origen in _CON_DETALLE else None


def columnas_de_lista(
    fila: LicitacionEnPlazoRow, certificaciones: Mapping[str, list[str]] | None
) -> ColumnasDeLista:
    """``certificaciones``: las de :func:`certificaciones_pedidas`; ``None`` si fallaron."""
    origen = _origen(fila["fuente"])
    # Sin un pliego propio, lo leído es el anuncio, que no dice qué certificados se piden.
    leidas = (certificaciones or {}).get(fila["id_externo"]) if fila["con_pliegos"] else None
    meses = meses_de(fila["duracion_valor"], fila["duracion_unidad"])
    cpv = (fila["cpv"] or "").strip()
    baja, version = fila["baja_p50"], fila["baja_model_version"]
    # Como en la ficha: si la mediana no vale como cifra, lo que se lee es el intervalo.
    suelta = version is not None and merece_cifra(MODEL_NAME, version)
    return {
        # Un 0 es que no se publicó, como en el ranking y en los filtros.
        "importe": fila["importe"] or None,
        "valor_estimado": fila["valor_estimado"] or None,
        "importe_con_iva": fila["importe_con_iva"] or None,
        "procedimiento": _codigo(fila["procedimiento"]),
        "tramitacion": _codigo(fila["tramitacion"]),
        "provincia": provincia_de(fila["nuts_code"], fila["provincia"]),
        "tipo_contrato": codigo_tipo_contrato(fila["tipo_contrato"]),
        "grupo_cpv": cpv[:3] if cpv[:3].isdigit() else None,
        "origen": origen,
        "admite_prorroga": admite_prorroga(fila["prorroga_descripcion"]),
        "fondos_ue": hay_fondos_ue(fila["fondos_codigos"]),
        # Sin las fichas no se sabe cuáles están leídos, y «sin leer» sería inventárselo.
        "pliegos": None
        if certificaciones is None
        else _pliegos(leidas is not None, fila["con_pliegos"], origen),
        "certificaciones": leidas,
        "n_lotes": fila["n_lotes"] or (0 if origen in _CON_DETALLE else None),
        # Con un decimal, 365 días son 12 meses; con dos serían 11,99 y «12 o más» los dejaría fuera.
        "duracion_meses": max(round(meses, 1), 0.1) if meses else None,
        "baja_esperada_pct": None if baja is None else round(baja * 100, 1),
        "baja_desde_pct": None if suelta else _en_enteros(fila["baja_p10"]),
        "baja_hasta_pct": None if suelta else _en_enteros(fila["baja_p90"]),
        "fecha_inicio": dia_publicado(fila["fecha_inicio"]),
        "fecha_fin": dia_publicado(fila["fecha_fin"]),
    }


def nombres_de_grupos_cpv(grupos: Collection[str | None]) -> dict[str, str]:
    """El nombre de cada grupo (las tres primeras cifras), por su número."""
    nombres = {g: cpv_nombre(f"{g}00000") for g in sorted({g for g in grupos if g})}
    return {grupo: nombre for grupo, nombre in nombres.items() if nombre}


def leer_certificaciones(ids: Sequence[str]) -> dict[str, list[str]]:
    """Las que pide a la empresa cada pliego leído. Sin leer, no sale."""
    pedidas: dict[str, list[str]] = {}
    for lic, requisitos in TenderFactSheetsRepository().certificaciones(ids).items():
        try:
            leidas = TenderFactSheet.model_validate({"certifications": requisitos})
        except ValidationError:
            log.warning("certificaciones_ilegibles", licitacion_id=lic)
            continue
        claves: set[str] = set()
        for requisito in sin_lo_contradicho(leidas).certifications:
            # Un título del equipo no es un certificado de la empresa.
            if requisito.scope != "team":
                normas = [norma.clave for norma in normas_de(requisito.name)]
                claves.update(normas or [OTRAS_CERTIFICACIONES])
        pedidas[lic] = sorted(claves, key=lambda c: (c != ENS, c == OTRAS_CERTIFICACIONES, c))
    return pedidas


def certificaciones_pedidas(ids: Sequence[str]) -> Mapping[str, list[str]]:
    """:func:`leer_certificaciones` de las abiertas, guardadas hasta la ingesta siguiente."""
    return _CERTIFICACIONES.get(lambda: leer_certificaciones(ids))


def olvidar_certificaciones() -> None:
    _CERTIFICACIONES.clear()
