"""El XML eForms de un aviso TED: criterios, solvencia, garantía y lotes.

La Search API (``scraper/connectors/ted.py``) no sirve los criterios con su peso
ni la solvencia por lote: solo están en el XML del aviso. La dirección de cada
XML (``/es/notice/<n>/xml``) la contesta el WAF con un reto de JavaScript, así
que se leen del paquete diario que TED publica para descarga masiva: un
``tar.gz`` por número del Diario Oficial, de unos 25 MB. Medido el 2026-12-25:
los 291 avisos vigentes estaban en sus 28 paquetes, a 2-4 s cada uno.

Lo que sale de aquí va a las mismas tablas que CODICE (``db/upsert.py``), con
tres diferencias que impone el formato:

- **Los umbrales no se publican.** De la solvencia el aviso da el tipo y un
  rótulo («Cifra anual de negocio»), sin importe.
- **El importe de un lote es su valor estimado**, no su presupuesto base: no va
  a ``lotes.importe`` (ADR-032).
- **Los motivos de exclusión** comparten elemento con la solvencia; no son
  requisitos de solvencia y no se leen.
"""

from __future__ import annotations

import re
import tarfile
from collections.abc import Iterable, Iterator
from typing import IO

from lxml import etree

from db.upsert import (
    ClaseSolvencia,
    CondicionesCodice,
    CondicionesDeAviso,
    CriterioAdjudicacion,
    GarantiaExigida,
    Lote,
    RequisitoSolvencia,
)

# `_escala_pct` es la regla que decide si un peso es un porcentaje: la misma
# para CODICE y para eForms, y una copia aquí sería la que se queda atrás.
from scraper.codice_parser import _escala_pct, criterio_es_precio, peso_precio_de_criterios
from shared.dates import to_iso_date
from shared.numeric import numero_publicado

#: ``ojs-number`` de la API: ``248/2026``.
_NUMERO_OJS = re.compile(r"(\d{1,3})/(\d{4})")
#: ``20261222_248/00893925_2026.xml`` → ``893925``, ``2026``.
_MIEMBRO = re.compile(r"(?:^|/)0*(\d{1,8})[_-](\d{4})\.xml$")
#: Un aviso real ocupa entre 30 KB y 1 MB.
_MAX_XML_BYTES = 20 * 1024 * 1024

#: ``procurement-procedure-type`` → código CODICE (``shared/procedimientos.py``).
#: ``neg-w-call`` es el 4: lo llevan 8 de los 11 expedientes de PLACSP
#: emparejados con un aviso así (2026-12-25). Los demás «otros» son 999, y un
#: código que no esté aquí se guarda crudo, que la UI enseña sin traducir.
_PROCEDIMIENTOS = {
    "open": "1",
    "restricted": "2",
    "neg-wo-call": "3",
    "neg-w-call": "4",
    "comp-dial": "5",
    "innovation": "10",
    "oth-single": "999",
    "oth-mult": "999",
    "comp-tend": "999",
}

#: Los ``number-weight`` que son un peso exacto. ``ord-imp`` es un orden de
#: importancia y los ``*-mid`` el centro de un rango: ninguno es el peso.
_PESOS_EXACTOS = frozenset({"per-exa", "poi-exa", "dec-exa"})

#: Prefijo de ``selection-criterion`` → clase. ``slc-suit-*`` (inscripción en un
#: registro, ROLECE) es habilitación, no solvencia, y no tiene clase.
_CLASES: tuple[tuple[str, ClaseSolvencia], ...] = (
    ("slc-stand-", "economica"),
    ("slc-abil-", "tecnica"),
    ("slc-sec-", "tecnica"),
)


def url_paquete(numero_ojs: str) -> str | None:
    """El paquete diario de un número del Diario Oficial (``248/2026``)."""
    m = _NUMERO_OJS.fullmatch(numero_ojs.strip())
    if m is None:
        return None
    return f"https://ted.europa.eu/packages/daily/{m[2]}{int(m[1]):05d}"


def avisos_del_paquete(flujo: IO[bytes], numeros: Iterable[str]) -> Iterator[tuple[str, bytes]]:
    """``(publication-number, xml)`` de los avisos pedidos, sin volcar nada a disco.

    Lee el ``tar.gz`` en flujo y para en cuanto los tiene todos.
    """
    faltan = set(numeros)
    with tarfile.open(fileobj=flujo, mode="r|gz") as paquete:
        for miembro in paquete:
            m = _MIEMBRO.search(miembro.name)
            numero = f"{m[1]}-{m[2]}" if m else ""
            if numero not in faltan or not miembro.isfile() or miembro.size > _MAX_XML_BYTES:
                continue
            contenido = paquete.extractfile(miembro)
            if contenido is None:
                continue
            yield numero, contenido.read()
            faltan.discard(numero)
            if not faltan:
                return


def _texto(nodo: etree._Element, nombre: str) -> str | None:
    """El texto de un hijo, en castellano si el aviso lo publica en varios idiomas."""
    hijos = nodo.findall(f"{{*}}{nombre}")
    hijos.sort(key=lambda h: h.get("languageID") != "SPA")
    for hijo in hijos:
        if texto := str(hijo.text or "").strip():
            return texto
    return None


def _peso(criterio: etree._Element) -> float | None:
    """El peso del criterio: la suma de los que publica, si comparten escala.

    Un criterio con partes lleva uno por parte: en el 900640-2026 la calidad son
    30 + 21 y el precio 49. Con el primero solo, el reparto no llega a 100.
    """
    pesos: list[float] = []
    escalas: set[str | None] = set()
    for parametro in criterio.iterfind(".//{*}AwardCriterionParameter"):
        codigo = parametro.find("{*}ParameterCode")
        if codigo is None or codigo.get("listName") != "number-weight":
            continue
        escalas.add(codigo.text)
        peso = numero_publicado(parametro.findtext("{*}ParameterNumeric") or "")
        if peso is None:
            return None
        pesos.append(peso)
    if len(escalas) != 1 or not escalas <= _PESOS_EXACTOS:
        return None
    return sum(pesos)


def _criterios(terms: etree._Element, lote: str | None) -> list[CriterioAdjudicacion]:
    criterios: list[CriterioAdjudicacion] = []
    for nodo in terms.iterfind(
        "{*}AwardingTerms/{*}AwardingCriterion/{*}SubordinateAwardingCriterion"
    ):
        nombre, descripcion = _texto(nodo, "Name"), _texto(nodo, "Description")
        tipo = _texto(nodo, "AwardingCriterionTypeCode")
        peso = _peso(nodo)
        if not (nombre or descripcion) and peso is None:
            continue
        criterios.append(
            CriterioAdjudicacion(
                orden=len(criterios) + 1,
                lote_numero=lote,
                descripcion=nombre or descripcion,
                nota=descripcion if nombre and descripcion != nombre else None,
                peso=peso,
                # Muchos avisos declaran `quality` la oferta económica: decide
                # también el texto, como en CODICE.
                es_precio=criterio_es_precio(tipo, None, f"{nombre or ''} {descripcion or ''}"),
                tipo_codigo=tipo,
            )
        )
    factor = _escala_pct([c.peso for c in criterios if c.peso is not None])
    if factor is not None:
        for criterio in criterios:
            if criterio.peso is not None and criterio.peso >= 0:
                criterio.peso_pct = round(criterio.peso * factor, 4)
    return criterios


def _solvencia(terms: etree._Element, lote: str | None) -> list[RequisitoSolvencia]:
    requisitos: list[RequisitoSolvencia] = []
    for nodo in terms.iterfind(".//{*}SelectionCriteria"):
        codigo = _texto(nodo, "TendererRequirementTypeCode") or ""
        clase = next((c for prefijo, c in _CLASES if codigo.startswith(prefijo)), None)
        if clase is None or _texto(nodo, "CalculationExpressionCode") == "not-used":
            continue
        requisitos.append(
            RequisitoSolvencia(
                orden=len(requisitos) + 1,
                clase=clase,
                lote_numero=lote,
                tipo_codigo=codigo,
                descripcion=_texto(nodo, "Description") or _texto(nodo, "Name"),
            )
        )
    return requisitos


def _garantias(terms: etree._Element, lote: str | None) -> list[GarantiaExigida]:
    exigidas = [
        nodo
        for nodo in terms.iterfind("{*}RequiredFinancialGuarantee")
        if _texto(nodo, "GuaranteeTypeCode") == "true"
    ]
    return [
        GarantiaExigida(orden=orden, lote_numero=lote, descripcion=_texto(nodo, "Description"))
        for orden, nodo in enumerate(exigidas, start=1)
    ]


def _numeros_de_lote(lotes: list[etree._Element]) -> list[str]:
    """El número con el que el órgano llama a cada lote.

    ``LOT-0002`` es solo la posición en el aviso. PLACSP manda además su propio
    número (``ID_LOTE``), y no siempre coinciden: en el 900640-2026 el
    ``LOT-0002`` es el lote 10. Se usa el suyo si lo llevan todos sin repetir.
    """
    propios = [
        (nodo.text or "").strip()
        for lote in lotes
        for nodo in lote.iterfind("{*}ProcurementProject/{*}ID")
        if nodo.get("schemeName") == "ID_LOTE"
    ]
    if len(propios) == len(set(propios)) == len(lotes) and all(propios):
        return propios
    return [(lote.findtext("{*}ID") or "").removeprefix("LOT-").lstrip("0") for lote in lotes]


def _lote(nodo: etree._Element, id_externo: str, numero: str) -> Lote:
    proyecto = nodo.find("{*}ProcurementProject")
    plazo = nodo.findtext("{*}TenderingProcess/{*}TenderSubmissionDeadlinePeriod/{*}EndDate")
    return Lote(
        licitacion_id=id_externo,
        numero=numero,
        titulo=_texto(proyecto, "Name") if proyecto is not None else None,
        cpv=nodo.findtext(
            "{*}ProcurementProject/{*}MainCommodityClassification/{*}ItemClassificationCode"
        ),
        fecha_limite=to_iso_date(plazo),
    )


def leer_aviso(id_externo: str, xml: bytes) -> CondicionesDeAviso:
    """Lo que el XML de una convocatoria dice de cómo presentarse.

    Un aviso eForms siempre tiene al menos un lote. Con uno solo sus condiciones
    son las del expediente y no se escriben lotes, que es como lo publica
    PLACSP; con varios, cada una lleva su número de lote.
    """
    # Sin entidades, sin red y con los límites de tamaño de lxml, como el ATOM.
    raiz = etree.fromstring(
        xml, parser=etree.XMLParser(huge_tree=False, resolve_entities=False, no_network=True)
    )
    # `ProcurementProjectLot` también trae grupos de lotes (`GLO-`) y partes (`PAR-`).
    nodos = [
        nodo
        for nodo in raiz.iterfind("{*}ProcurementProjectLot")
        if (nodo.findtext("{*}ID") or "").startswith("LOT-")
    ]
    numeros = _numeros_de_lote(nodos)
    varios = len(nodos) > 1
    condiciones = CondicionesCodice()
    for nodo, numero in zip(nodos, numeros, strict=True):
        terms = nodo.find("{*}TenderingTerms")
        if terms is None:
            continue
        ambito = numero if varios else None
        condiciones.criterios += _criterios(terms, ambito)
        condiciones.solvencia += _solvencia(terms, ambito)
        condiciones.garantias += _garantias(terms, ambito)

    procedimiento = raiz.findtext("{*}TenderingProcess/{*}ProcedureCode")
    return CondicionesDeAviso(
        id_externo=id_externo,
        condiciones=condiciones,
        lotes=[_lote(nodo, id_externo, n) for nodo, n in zip(nodos, numeros, strict=True)]
        if varios
        else [],
        procedimiento=_PROCEDIMIENTOS.get(procedimiento, procedimiento) if procedimiento else None,
        # Con varios lotes hay un reparto por lote y ninguno es el del expediente.
        peso_precio_pct=None
        if varios
        else peso_precio_de_criterios((c.peso, c.es_precio) for c in condiciones.criterios),
    )
