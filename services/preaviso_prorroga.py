"""Hasta cuándo pueden avisarte de la prórroga de un contrato ganado.

La prórroga la decide el órgano y la empresa no se puede negar, pero solo si la
avisa con tiempo: al menos dos meses antes del fin del contrato, o lo que fije el
pliego si es más (art. 29.2 LCSP). Pasado ese día sin aviso, no obliga. Aquí se
calcula ese día.

Solo cuando constan las dos cosas de las que sale: la fecha de fin del contrato y
que el pliego o el anuncio prevén una prórroga. Un «podrá prorrogarse si así se
indica en el apartado 7» no es una prórroga prevista, y no se enseña nada.

Fuente: LCSP (Ley 9/2017, BOE-A-2017-12902), texto consolidado consultado el
2027-01-02. Art. 29.2: dos meses, salvo que el pliego fije uno mayor; no alcanza a
los contratos de menos de dos meses; no hay prórroga tácita, ni obliga con más de
seis meses de retraso en el pago (art. 198.6). Art. 29.4: la continuidad de hasta
nueve meses mientras llega el contrato siguiente va aparte y no pide preaviso.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from observability.logging import get_logger
from services.dedupe import expedientes_del_pliego
from services.plazos_pliego import HitoPliego
from services.renovaciones_prorroga import (
    _FRASE_RE,
    _normalizar,
    admite_prorroga,
    meses_de_prorroga_en_texto,
    sumar_meses,
)
from shared.dates import a_fecha
from shared.tender_facts import EvidenceRef, FactItem

log = get_logger(__name__)

_MESES_LEY: Final = 2
#: Por encima es un error de lectura: ningún pliego pide avisar un año antes.
_MAX_MESES: Final = 12
#: Navarra tiene su propia ley de contratos (Ley Foral 2/2018).
_FORAL: Final = "Navarra"

#: «preaviso de al menos 3 meses», «preaviso se produzca al menos con 3 meses».
#: Entre medias, solo relleno: «sin preaviso, hasta 9 meses» no dice el plazo.
#: shortcut: no lee los preavisos dados en días; subirlo si aparece un pliego que
#: pida más de 60 (hasta entonces vale el de la ley, que es más corto).
_PREAVISO_RE: Final = re.compile(
    r"\bpre[ -]?avis\w*"
    r"(?:\W+(?:minim\w+|obligatori\w+|de|con|amb|en|a|al|del?|la|el|los|menos|almenys|como|plazo"
    r"|antelacion|anticipacion|1|una|se|produ[cz]\w+|reali[cz]\w+|haga|hara|efectu\w+|por|parte|organo"
    r"|contratacion|contratista|empres\w+|adjudicatari\w+))*"
    r"\W+(\d{1,2}) mes"
    r"|\b(\d{1,2}) mes(?:es|os)? de pre[ -]?aviso"
)
#: Lo que avisa la empresa para irse no es lo que le tienen que avisar a ella.
_DE_LA_EMPRESA_RE: Final = re.compile(r"denunci|renunci|\bopo(?:n|sic)|desist")
#: Manda a mirar en otro sitio si hay prórroga: no consta que la haya.
_CONDICIONADA_RE: Final = re.compile(
    r"\b(?:si|cuando) asi\b|\bsegun\b|\bconforme\b|\bpueden? prever|\bpodra\w* prever"
    r"|\bapartado\b|\banexo\b|\bcuadro de\b|\bcaratula\b|\ben su caso\b"
)
#: Una prórroga que pide el acuerdo de la empresa no se le impone avisando.
_DE_MUTUO_ACUERDO_RE: Final = re.compile(r"\b(?:previo|mutuo|comun) acuerdo\b")


class PreavisoProrroga(BaseModel):
    """El último día en que el aviso de prórroga obliga a la empresa."""

    model_config = ConfigDict(extra="forbid")

    fecha_limite: date
    meses: int = Field(ge=1)
    #: ``pliego`` si fija una antelación mayor que los dos meses de la ley.
    origen: Literal["ley", "pliego"]
    pasado: bool
    #: Qué significa la fecha, hoy.
    explicacion: str
    #: Cuándo no vale lo anterior.
    salvedades: list[str] = Field(default_factory=list)
    base_legal: str = "art. 29.2 LCSP"
    #: Lo que consta de la prórroga, con su página si sale del pliego.
    prorroga: str
    meses_prorroga: int | None = None
    cita: EvidenceRef | None = None
    #: De qué expediente es el pliego citado.
    expediente_pliego: str


@dataclass(frozen=True)
class ClausulaProrroga:
    """La prórroga prevista de un expediente. No existe si no consta ninguna."""

    texto: str
    expediente_pliego: str
    meses_prorroga: int | None = None
    #: Antelación que fija el pliego, si es mayor que la de la ley.
    meses_preaviso: int | None = None
    cita: EvidenceRef | None = None


def _preaviso_en(texto: str) -> int | None:
    """Meses de preaviso que fija un texto, si son más que los de la ley."""
    leidos = [
        int(m.group(1) or m.group(2))
        for frase in _FRASE_RE.split(_normalizar(texto))
        if not _DE_LA_EMPRESA_RE.search(frase)
        for m in _PREAVISO_RE.finditer(frase)
    ]
    return max((m for m in leidos if _MESES_LEY < m <= _MAX_MESES), default=None)


def _preve(texto: str) -> bool:
    """Si el texto dice que hay prórroga, y no que se mire en otro sitio si la hay."""
    plano = _normalizar(texto)
    if _DE_MUTUO_ACUERDO_RE.search(plano):
        return False
    return meses_de_prorroga_en_texto(texto) is not None or (
        admite_prorroga(texto) is True and _CONDICIONADA_RE.search(plano) is None
    )


def clausula_de_prorroga(
    hechos: Sequence[FactItem],
    descripcion: str | None,
    expediente: str,
    *,
    documentos_retirados: frozenset[int] = frozenset(),
) -> ClausulaProrroga | None:
    """La prórroga que consta en la ficha del pliego o, si no, en el anuncio.

    shortcut: en un expediente con lotes vale la primera cláusula, sea de qué
    lote sea; subirlo si la ficha llega a separar las prórrogas por lote.
    """
    if admite_prorroga(descripcion) is False:
        return None
    previstas: list[tuple[FactItem, EvidenceRef | None, int | None]] = []
    for hecho in hechos:
        vigentes = [r for r in hecho.evidence if r.documento_id not in documentos_retirados]
        if hecho.evidence and not vigentes:
            continue
        textos = [hecho.description, *(r.quote for r in vigentes)]
        if any(_preve(texto) for texto in textos):
            preaviso = max((m for t in textos if (m := _preaviso_en(t))), default=None)
            previstas.append((hecho, vigentes[0] if vigentes else None, preaviso))
    if previstas:
        hecho, cita, preaviso = max(previstas, key=lambda p: p[2] or 0)
        return ClausulaProrroga(
            texto=hecho.description,
            expediente_pliego=expediente,
            meses_prorroga=meses_de_prorroga_en_texto(hecho.description),
            meses_preaviso=preaviso,
            cita=cita,
        )
    if descripcion and _preve(descripcion):
        return ClausulaProrroga(
            texto=descripcion,
            expediente_pliego=expediente,
            meses_prorroga=meses_de_prorroga_en_texto(descripcion),
            meses_preaviso=_preaviso_en(descripcion),
        )
    return None


def clausulas_de_prorroga(
    descripciones: Mapping[str, str | None],
) -> dict[str, ClausulaProrroga]:
    """Las de varios expedientes: ``licitacion_id -> prorroga_descripcion`` del anuncio."""
    if not descripciones:
        return {}
    expedientes = expedientes_del_pliego(sorted(descripciones))
    leidas = TenderFactSheetsRepository().hechos_de_plazo(
        sorted(set(expedientes.values())), lista="extensions"
    )
    clausulas: dict[str, ClausulaProrroga] = {}
    for licitacion_id, descripcion in descripciones.items():
        expediente = expedientes[licitacion_id]
        crudos, retirados = leidas.get(expediente, ([], frozenset()))
        hechos: list[FactItem] = []
        for crudo in crudos:
            try:
                hechos.append(FactItem.model_validate(crudo))
            except ValidationError:
                # Una ficha antigua con otra forma no puede tumbar la cartera entera.
                log.warning("prorroga_invalida", licitacion_id=expediente)
        clausula = clausula_de_prorroga(
            hechos, descripcion, expediente, documentos_retirados=retirados
        )
        if clausula is not None:
            clausulas[licitacion_id] = clausula
    return clausulas


def preaviso_de(
    clausula: ClausulaProrroga | None,
    *,
    fecha_inicio: object,
    fecha_fin: object,
    fecha_fin_origen: str | None,
    prorrogas_aplicadas: int,
    ccaa: str | None,
    hoy: date,
) -> PreavisoProrroga | None:
    """El preaviso de un contrato, o ``None`` si no consta lo que hace falta."""
    inicio, fin = a_fecha(fecha_inicio), a_fecha(fecha_fin)
    if clausula is None or fin is None or fin < hoy or ccaa == _FORAL:
        return None
    # Un contrato de menos de dos meses no lleva preaviso.
    if inicio is not None and _desplazar(fin, -_MESES_LEY) < inicio:
        return None
    meses = clausula.meses_preaviso or _MESES_LEY
    limite = _desplazar(fin, -meses)
    dia = f"{limite:%d/%m/%Y}"
    pasado = limite < hoy
    salvedades = [
        "Tampoco te obliga si el órgano lleva más de seis meses de retraso en pagarte "
        "(art. 198.6 LCSP).",
        "Aparte de esta prórroga, si el contrato siguiente se retrasa por causas imprevistas, el "
        "órgano puede alargar este hasta nueve meses (art. 29.4 LCSP).",
    ]
    if fecha_fin_origen == "duracion":
        salvedades.insert(
            0,
            "El fin del contrato está calculado con su duración: si acaba otro día, esta fecha "
            "también cambia.",
        )
    if prorrogas_aplicadas:
        veces = "una vez" if prorrogas_aplicadas == 1 else f"{prorrogas_aplicadas} veces"
        salvedades.insert(
            0, f"Ya se ha prorrogado {veces}: comprueba en el pliego si queda otra prórroga."
        )
    return PreavisoProrroga(
        fecha_limite=limite,
        meses=meses,
        origen="pliego" if clausula.meses_preaviso else "ley",
        pasado=pasado,
        explicacion=(
            f"El plazo para avisarte acabó el {dia}. Si te avisaron hasta ese día, tienes que "
            "hacer la prórroga; si no, no te obliga."
            if pasado
            else f"Si el órgano te avisa como tarde el {dia}, tienes que hacer la prórroga. Si "
            "para entonces no te han avisado, no te obliga."
        ),
        salvedades=salvedades,
        prorroga=clausula.texto,
        meses_prorroga=clausula.meses_prorroga,
        cita=clausula.cita,
        expediente_pliego=clausula.expediente_pliego,
    )


def _desplazar(fecha: date, meses: int) -> date:
    return a_fecha(sumar_meses(fecha.isoformat(), meses)) or fecha


def hito_de_preaviso(preaviso: PreavisoProrroga, fin: object) -> HitoPliego | None:
    """El preaviso como fila de la agenda, mientras no haya pasado."""
    dia_fin = a_fecha(fin)
    if preaviso.pasado or dia_fin is None:
        return None
    fuente = "que pide el pliego" if preaviso.origen == "pliego" else "que pide la ley"
    return HitoPliego(
        clave="preaviso_prorroga",
        tipo="preaviso_prorroga",
        nombre="Fin del preaviso de prórroga",
        texto=preaviso.explicacion,
        fecha=preaviso.fecha_limite,
        origen_fecha="calculada",
        explicacion=(
            f"{preaviso.meses} meses antes del fin del contrato ({dia_fin:%d/%m/%Y}), {fuente} "
            f"({preaviso.base_legal})."
        ),
        cita=preaviso.cita,
    )
