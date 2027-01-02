"""Parser para los ficheros ATOM/CODICE del PLACSP.

Namespaces reales (draft) usados por la Plataforma:
  cbc          urn:dgpe:names:draft:codice:schema:xsd:CommonBasicComponents-2
  cac          urn:dgpe:names:draft:codice:schema:xsd:CommonAggregateComponents-2
  cac-place-ext urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonAggregateComponents-2
  cbc-place-ext urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonBasicComponents-2

Nota: los prefijos con guión ('cac-place-ext') no son válidos como nombres
XPath, por eso los remapeamos a 'cacext' y 'cbcext'.
"""

from __future__ import annotations

import re
import threading
from collections import Counter
from collections.abc import Iterable
from dataclasses import replace
from typing import NamedTuple, TypedDict
from urllib.parse import urlsplit

from lxml import etree

from db.database import (
    Adjudicacion,
    ClaseSolvencia,
    CondicionesCodice,
    ContactoOrgano,
    CriterioAdjudicacion,
    DocumentoReferencia,
    GarantiaExigida,
    Licitacion,
    Lote,
    RequisitoSolvencia,
)
from db.repositories.documentos import PREFIJO_HASH_ADJUDICACION
from db.repositories.modificaciones import ModificacionContrato
from db.repositories.organo_adscripcion import FilaAdscripcion
from db.repositories.resultados import ResultadoSinAdjudicar
from observability.logging import get_logger
from scraper.puerta_tecnologica import MOTIVO_ADMITIDA, senal_tecnologica
from services.normalization import fold_text
from services.organos_adscripcion import ministerio_de, sector_de
from shared.dates import es_fecha_plausible, to_iso_date, to_iso_datetime
from shared.dto import MotivoSinAdjudicar
from shared.fondos_ue import en_csv
from shared.geo import es_nuts_de_pais, es_nuts_supraprovincial, nuts_to_ccaa
from shared.identidad_placsp import clave_placsp
from shared.numeric import entero_publicado, numero_publicado
from shared.sistema_contratacion import SistemaContratacion, desde_codice
from shared.texto import sin_tildes

log = get_logger(__name__)

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "cbc": "urn:dgpe:names:draft:codice:schema:xsd:CommonBasicComponents-2",
    "cac": "urn:dgpe:names:draft:codice:schema:xsd:CommonAggregateComponents-2",
    "cacext": "urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonAggregateComponents-2",
    "cbcext": "urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonBasicComponents-2",
}

# Regex para extraer campos del <summary> como fallback.
# Formato: "Id licitación: X; Órgano de Contratación: Y; Importe: Z EUR; Estado: W"
_SUMMARY_RE = re.compile(
    r"Id licitaci[oó]n:\s*(?P<id>[^;]+);"
    r"\s*[ÓO]rgano de Contrataci[oó]n:\s*(?P<organo>[^;]+);"
    r"\s*Importe:\s*(?P<importe>[\d.,]+)\s*(?P<moneda>\w+)?;"
    r"\s*Estado:\s*(?P<estado>[^;]+)",
    flags=re.IGNORECASE,
)


_xpath_por_hilo = threading.local()


def _xpath(expr: str) -> etree.XPath:
    """``expr`` compilada una vez por hilo.

    ``elem.xpath(expr)`` la compila en cada llamada: ~18 µs frente a ~4 µs con
    la compilada, y ``_text`` corre unas treinta veces por entrada del ATOM. La
    caché es por hilo porque lxml no garantiza que un ``XPath`` compilado se
    pueda evaluar desde varios a la vez; las expresiones son las constantes de
    este módulo, así que el diccionario no crece.
    """
    cache: dict[str, etree.XPath] | None = getattr(_xpath_por_hilo, "cache", None)
    if cache is None:
        cache = _xpath_por_hilo.cache = {}
    compilada = cache.get(expr)
    if compilada is None:
        compilada = cache[expr] = etree.XPath(expr, namespaces=NS)
    return compilada


def _text(elem: etree._Element | None, xpath: str) -> str | None:
    if elem is None:
        return None
    found = _xpath(xpath)(elem)
    if not found:
        return None
    val = found[0]
    if hasattr(val, "text"):
        return (val.text or "").strip() or None
    return str(val).strip() or None


def _float(elem: etree._Element | None, xpath: str) -> float | None:
    raw = _text(elem, xpath)
    return numero_publicado(raw.replace(",", ".")) if raw else None


def _importe_informado(elem: etree._Element | None, xpath: str) -> float | None:
    """Como :func:`_float`, pero un ``0`` es «no informado» y queda ``None``.

    Solo para los campos en los que el cero no es un valor posible: el importe
    adjudicado y el pagable, la oferta más baja y la más alta, y el porcentaje
    y el importe de una garantía. PLACSP los rellena con ``0`` cuando el órgano
    no publica la cifra (caso golden 15: adjudicación con importe, pagable y
    horquilla de ofertas a 0 y una sola oferta), y guardarlo como cero pintaba
    una baja del 100 % y sumaba un contrato gratis a la cuota del adjudicatario.
    Es el mismo criterio que el umbral de solvencia (:func:`_umbral_de_solvencia`).

    No se aplica al presupuesto ni al valor estimado del expediente o del lote.
    """
    valor = _float(elem, xpath)
    if valor is None or valor == 0:
        return None
    return valor


class _ResumenAtom(TypedDict, total=False):
    id_externo: str
    organo_contratacion: str
    estado: str
    moneda: str
    importe: float


def parse_summary(summary: str | None) -> _ResumenAtom:
    """Extrae id/órgano/importe/estado del texto del summary."""
    if not summary:
        return {}
    m = _SUMMARY_RE.search(summary)
    if not m:
        return {}
    out: _ResumenAtom = {
        "id_externo": m.group("id").strip(),
        "organo_contratacion": m.group("organo").strip(),
        "estado": m.group("estado").strip(),
        "moneda": (m.group("moneda") or "EUR").strip(),
    }
    importe = numero_publicado(m.group("importe").replace(",", "."))
    if importe is not None:
        out["importe"] = importe
    return out


def _int(elem: etree._Element | None, xpath: str) -> int | None:
    return entero_publicado(_float(elem, xpath))


# Dónde dice un `cac:TenderResult` a qué lote corresponde, en orden de
# preferencia. CODICE de PLACSP lo publica dentro del proyecto adjudicado
# (`AwardedTenderedProject/cbc:ProcurementProjectLotID`). La primera versión del
# parser solo leía la tercera forma —un wrapper "X + Reference" al estilo de las
# *DocumentReference— porque se escribió contra un fixture sintético, y en
# producción ninguna de las 1.619 adjudicaciones de expedientes multilote
# (medido el 2026-10-17) resolvió su lote. Se conservan las otras dos formas:
# leerlas no cuesta nada y un expediente que las use no debe perder el dato.
# No hace falta una cuarta: en los ZIP reales de 2026-06 a 2026-10, los 776
# `TenderResult` de las 295 entries multilote de los expedientes que seguían con
# adjudicaciones sin lote (medido el 2026-10-24) traen todos la primera forma
# (caso golden 19, real).
_XPATHS_LOTE_RESULTADO = (
    "./cac:AwardedTenderedProject/cbc:ProcurementProjectLotID",
    "./cac:AwardedTenderedProject/cac:ProcurementProjectLot/cbc:ID",
    "./cac:ProcurementProjectLotReference/cbc:ID",
)


def _lote_del_resultado(tr: etree._Element) -> str | None:
    """Número del lote al que corresponde un ``cac:TenderResult``, o ``None``."""
    for xpath in _XPATHS_LOTE_RESULTADO:
        numero = _text(tr, xpath)
        if numero and numero.strip():
            return numero.strip()
    return None


def _fecha_del_resultado(tr: etree._Element, licitacion_id: str) -> str | None:
    """``AwardDate`` de un ``cac:TenderResult``, o ``None`` si no es plausible.

    Hay órganos que publican el año con dos cifras («0025-07-18»): se guarda como
    no informada, sin adivinar el siglo.
    """
    fecha = to_iso_date(_text(tr, "./cbc:AwardDate"))
    if fecha and not es_fecha_plausible(fecha):
        log.warning(
            "codice_fecha_adjudicacion_implausible", licitacion_id=licitacion_id, fecha=fecha
        )
        return None
    return fecha


#: ``TenderResultCode`` de CODICE que no acaban en contrato. ``6`` y ``7`` son el
#: desierto provisional y el definitivo.
_MOTIVO_POR_CODIGO: dict[str, MotivoSinAdjudicar] = {
    "3": "desierto",
    "4": "desistimiento",
    "5": "renuncia",
    "6": "desierto",
    "7": "desierto",
}


def parse_resultados_sin_adjudicar(
    entry: etree._Element, licitacion_id: str
) -> list[ResultadoSinAdjudicar]:
    """Los ``cac:TenderResult`` sin ganador de una entry, que :func:`parse_adjudicaciones` no ve."""
    return [
        ResultadoSinAdjudicar(
            licitacion_id=licitacion_id,
            motivo=motivo,
            lote_numero=_lote_del_resultado(tr) or "",
            descripcion=_text(tr, "./cbc:Description"),
            fecha=_fecha_del_resultado(tr, licitacion_id),
            num_ofertas=_int(tr, "./cbc:ReceivedTenderQuantity"),
        )
        for tr in entry.xpath("./cacext:ContractFolderStatus/cac:TenderResult", namespaces=NS)
        if (motivo := _MOTIVO_POR_CODIGO.get(_text(tr, "./cbc:ResultCode") or ""))
    ]


def parse_adjudicaciones(entry: etree._Element, licitacion_id: str) -> list[Adjudicacion]:
    """Extrae todas las adjudicaciones (TenderResult+WinningParty) de una entry."""
    cfs = "./cacext:ContractFolderStatus"
    results = entry.xpath(f"{cfs}/cac:TenderResult", namespaces=NS)
    out: list[Adjudicacion] = []
    for tr in results:
        result_code = _text(tr, "./cbc:ResultCode")
        result_desc = _text(tr, "./cbc:Description")
        # Ausente en expedientes de lote único -- lote_numero_raw queda None,
        # resuelto a lote_id=None (lote único implícito) en el punto de
        # persistencia. Ver `_lote_del_resultado` para las formas que se leen.
        lote_numero = _lote_del_resultado(tr)
        award_date = _fecha_del_resultado(tr, licitacion_id)
        n_ofertas = _int(tr, "./cbc:ReceivedTenderQuantity")
        # Un 0 en cualquiera de los cuatro importes es «no publicado»: ver
        # `_importe_informado`.
        oferta_min = _importe_informado(tr, "./cbc:LowerTenderAmount")
        oferta_max = _importe_informado(tr, "./cbc:HigherTenderAmount")
        sme_raw = _text(tr, "./cbc:SMEAwardedIndicator")
        es_pyme = None
        if sme_raw:
            es_pyme = 1 if sme_raw.strip().lower() == "true" else 0

        importe_adj = _importe_informado(
            tr, "./cac:AwardedTenderedProject/cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount"
        )
        importe_pag = _importe_informado(
            tr, "./cac:AwardedTenderedProject/cac:LegalMonetaryTotal/cbc:PayableAmount"
        )

        # Puede haber varias WinningParty (UTE)
        winners = tr.xpath("./cac:WinningParty", namespaces=NS)
        for wp in winners:
            nombre = _text(wp, "./cac:PartyName/cbc:Name")
            if not nombre:
                continue
            nif = _text(wp, "./cac:PartyIdentification/cbc:ID")
            nuts = _text(wp, "./cac:PhysicalLocation/cbc:CountrySubentityCode")
            provincia = _text(wp, "./cac:PhysicalLocation/cac:Address/cbc:CityName")
            out.append(
                Adjudicacion(
                    licitacion_id=licitacion_id,
                    nombre=nombre.strip(),
                    nif=nif.strip() if nif else None,
                    provincia=provincia,
                    nuts_code=nuts,
                    ccaa=nuts_to_ccaa(nuts),
                    importe_adjudicado=importe_adj,
                    importe_pagable=importe_pag,
                    fecha_adjudicacion=award_date,
                    es_pyme=es_pyme,
                    n_ofertas_recibidas=n_ofertas,
                    oferta_minima=oferta_min,
                    oferta_maxima=oferta_max,
                    result_code=result_code,
                    result_description=result_desc,
                    lote_numero_raw=lote_numero,
                )
            )
    return out


#: Código de ``ValidNoticeInfo`` del anuncio de modificación (art. 207.3 LCSP).
_NOTICE_MODIFICACION = "DOC_MOD"


_MEDIO_PERFIL = "Perfil del contratante"


def _fechas_de_anuncios_de_modificacion(entry: etree._Element, cfs: str) -> list[str]:
    """Los ``IssueDate`` del anuncio ``DOC_MOD`` en el perfil del contratante, ordenados.

    Uno por publicación, repetidos incluidos: dos modificaciones publicadas el
    mismo día son dos fechas. Solo el perfil: el ``DOC_MOD`` del DOUE, cuando
    existe, repite las mismas modificaciones con otros días.
    """
    fechas = entry.xpath(
        f"{cfs}/cacext:ValidNoticeInfo[normalize-space(cbcext:NoticeTypeCode)="
        f"'{_NOTICE_MODIFICACION}']/cacext:AdditionalPublicationStatus"
        f"[normalize-space(cbcext:PublicationMediaName)='{_MEDIO_PERFIL}']"
        "/cacext:AdditionalPublicationDocumentReference/cbc:IssueDate/text()",
        namespaces=NS,
    )
    return sorted(d for d in (to_iso_date(str(f)) for f in fechas) if d)


def _numero_de_orden(numero: str | None) -> tuple[int, str]:
    """Orden de las modificaciones por su ``cbc:ID``: numérico si lo es («10» tras «9»)."""
    texto = numero or ""
    return (int(texto), "") if texto.isdecimal() and len(texto) < 10 else (2**31, texto)


def _plazo(bloque: etree._Element, nombre: str) -> tuple[float | None, str | None]:
    """``(valor, unitCode)`` de un ``*DurationMeasure`` del bloque."""
    nodos = bloque.xpath(f"./cbc:{nombre}", namespaces=NS)
    if not nodos:
        return None, None
    valor = _float(bloque, f"./cbc:{nombre}")
    unidad = str(nodos[0].get("unitCode") or "").strip() or None
    return valor, unidad


def parse_modificaciones(entry: etree._Element, licitacion_id: str) -> list[ModificacionContrato]:
    """Las modificaciones de contrato publicadas en la entry (``cac:ContractModification``).

    Una por bloque: el órgano publica en él el importe sin IVA de la
    modificación (``ContractModificationLegalMonetaryTotal``), el importe del
    contrato tras ella (``FinalLegalMonetaryTotal``), el plazo que añade y el
    final, el contrato al que se aplica (``ContractID``, el ``cac:Contract/cbc:ID``
    de una adjudicación, que da el lote) y, a veces, el motivo (``cbc:Note``).

    El bloque no trae fecha. El anuncio ``DOC_MOD`` del perfil trae un
    ``IssueDate`` por publicación; cuando hay tantos como modificaciones (el
    92,6 % de las entries con bloques del ZIP 2026-10, medido el 2026-11-10) se
    asignan por posición en la entry, que la fuente reescribe entera y en orden
    de publicación: la más antigua al primer bloque. Solo si el orden por
    posición es el mismo que por número: si no lo es (contratos que se
    modifican a ritmos distintos, o un bloque fuera de su orden), la posición
    no es una cronología fiable. Si no, ``None``: repartir fechas que no casan
    sería inventarlas.

    El lote sale del ``ContractID``: es el ``cac:Contract/cbc:ID`` de una
    adjudicación. Si dos lotes comparten ``ContractID`` (lo hacen: S-06722-2023)
    el lote no se sabe y queda ``None``. Un mismo ``(ContractID, ID)`` puede
    repetirse en la entry (3,1 % de las entries del ZIP); la repetición se
    distingue en la clave por su orden.

    Los importes son ``TaxExclusiveAmount``: base sin IVA (ADR-032). Un cero en
    la modificación es un valor (una de solo plazo es de 0 €); en el importe
    final es «no publicado», como en las adjudicaciones
    (:func:`_importe_informado`): una resolución lo publica a 0.
    """
    cfs = "./cacext:ContractFolderStatus"
    bloques = entry.xpath(f"{cfs}/cac:ContractModification", namespaces=NS)
    if not bloques:
        return []
    lotes_de_contrato: dict[str, set[str | None]] = {}
    for tr in entry.xpath(f"{cfs}/cac:TenderResult", namespaces=NS):
        contrato = _text(tr, "./cac:Contract/cbc:ID")
        if contrato:
            lotes_de_contrato.setdefault(contrato, set()).add(_lote_del_resultado(tr))

    ordenados = sorted(
        enumerate(bloques), key=lambda par: (_numero_de_orden(_text(par[1], "./cbc:ID")), par[0])
    )
    fechas = _fechas_de_anuncios_de_modificacion(entry, cfs)
    # El orden por número es el de la entry: la posición es el de publicación.
    por_posicion = [posicion for posicion, _ in ordenados] == list(range(len(bloques)))
    fechas_por_orden: list[str | None] = (
        list(fechas) if por_posicion and len(fechas) == len(bloques) else [None] * len(bloques)
    )

    out: list[ModificacionContrato] = []
    vistas: Counter[str] = Counter()
    for (posicion, bloque), fecha in zip(ordenados, fechas_por_orden, strict=True):
        # Sin `cbc:ID`, la posición en la entry: la fuente republica el
        # expediente entero, en el mismo orden, en cada actualización.
        numero = _text(bloque, "./cbc:ID") or f"#{posicion + 1}"
        contrato = _text(bloque, "./cbc:ContractID")
        delta, unidad_delta = _plazo(bloque, "ContractModificationDurationMeasure")
        final, unidad_final = _plazo(bloque, "FinalDurationMeasure")
        # Con unidades distintas no hay una unidad que poner a los dos valores.
        unidades = {u for u in (unidad_delta, unidad_final) if u}
        if len(unidades) > 1:
            delta = final = None
        modif_xp = "./cac:ContractModificationLegalMonetaryTotal/cbc:TaxExclusiveAmount"
        final_xp = "./cac:FinalLegalMonetaryTotal/cbc:TaxExclusiveAmount"
        importe_modif = _float(bloque, modif_xp)
        importe_final = _importe_informado(bloque, final_xp)
        monedas = bloque.xpath(f"{modif_xp}/@currencyID | {final_xp}/@currencyID", namespaces=NS)
        clave = f"{licitacion_id}#{contrato or ''}#{numero}"
        vistas[clave] += 1
        if vistas[clave] > 1:
            clave = f"{clave}#{vistas[clave]}"
        lotes = lotes_de_contrato.get(contrato or "", set())
        out.append(
            ModificacionContrato(
                clave=clave,
                fuente="placsp",
                licitacion_id=licitacion_id,
                enlace="fuente",
                numero=numero,
                contrato_ref=contrato,
                lote_numero=next(iter(lotes)) if len(lotes) == 1 else None,
                fecha_publicacion=fecha,
                motivo=_text(bloque, "./cbc:Note"),
                importe_modificacion=importe_modif,
                importe_modificacion_base=TIPO_SIN_IVA if importe_modif is not None else None,
                importe_final=importe_final,
                importe_final_base=TIPO_SIN_IVA if importe_final is not None else None,
                moneda=(str(monedas[0]).strip() or None) if monedas else None,
                plazo_modificacion=delta,
                plazo_final=final,
                plazo_unidad=unidades.pop() if len(unidades) == 1 else None,
            )
        )
    return out


# {tag CODICE, tipo lógico} — los tres siguen el mismo shape UBL DocumentReference
# (0..N ocurrencias cada uno; Additional en particular suele repetirse).
_DOC_REF_TAGS = (
    ("cac:LegalDocumentReference", "legal"),
    ("cac:TechnicalDocumentReference", "technical"),
    ("cac:AdditionalDocumentReference", "additional"),
)

# `cacext:GeneralDocument` lista los documentos que el órgano cuelga del
# expediente tras la licitación. `cbc:DocumentTypeCode` sale de la lista
# GeneralContractDocuments-2.08: 12 es el acta del órgano de asistencia (la mesa)
# y ZZZ es «otros», donde los órganos que no usan el 12 publican igualmente el
# informe de valoración o la propuesta de adjudicación; ahí solo el nombre
# distingue. Un 9, 11 o 14 (memoria, aprobación, ofertas anormales) no trae las
# puntuaciones por licitador, y el nombre de un ZZZ que no casa tampoco.
_CODIGO_ACTA = "12"
_CODIGO_OTROS = "ZZZ"
# La resolución de adjudicación cuelga del anuncio, no de ``GeneralDocument``. Suele
# decir quién se presentó; la de formalización (``ACTA_FORM``) solo nombra al ganador.
_CODIGO_ADJUDICACION = "ACTA_ADJ"
_NOMBRE_ACTA_RE = re.compile(r"valoraci|criterios autom|adjudicaci|propuesta")


def _nombre_fichero(node: object) -> str | None:
    """Nombre del adjunto de un ``*DocumentReference``: ``cbc:FileName`` y, sin él, ``cbc:ID``.

    Un solo sitio para la precedencia: la guardan ``_referencia`` (como ``filename``) y
    la lee ``_es_acta`` para decidir si un ``GeneralDocument`` entra.
    """
    return _text(node, "./cac:Attachment/cac:ExternalReference/cbc:FileName") or _text(
        node, "./cbc:ID"
    )


def _referencia(node: object, tipo: str) -> DocumentoReferencia | None:
    """``DocumentoReferencia`` de un ``*DocumentReference`` UBL, o ``None`` sin URI."""
    uri = _text(node, "./cac:Attachment/cac:ExternalReference/cbc:URI")
    if not uri:
        return None
    if not _es_uri_http(uri):
        # `cbc:URI` lo escribe quien publica y la consola la pinta como
        # enlace: `javascript:`, `data:` o una ruta relativa no son un
        # adjunto descargable (el fetcher solo habla https) y no se
        # guardan.
        log.warning("codice_documento_uri_descartada", esquema=uri.split(":", 1)[0][:20])
        return None
    filename = _nombre_fichero(node)
    source_hash = _text(node, "./cac:Attachment/cac:ExternalReference/cbc:DocumentHash")
    if source_hash:
        # El base64 puede venir partido en varias líneas dentro del XML;
        # normalizamos para que el mismo hash no genere dos identidades.
        source_hash = "".join(source_hash.split())
    return DocumentoReferencia(
        tipo=tipo,
        uri=uri,
        filename=filename,
        source_hash=source_hash or None,
    )


def _es_acta(codigo: str | None, nombre: str | None) -> bool:
    """¿Un ``GeneralDocument`` es el acta (o informe) donde la mesa puntúa las ofertas?"""
    if codigo == _CODIGO_ACTA:
        return True
    return (
        codigo == _CODIGO_OTROS
        and nombre is not None
        and _NOMBRE_ACTA_RE.search(fold_text(nombre)) is not None
    )


def _es_uri_http(uri: str) -> bool:
    """¿Es una URL absoluta ``http(s)`` con host y sin blancos ni control?"""
    if any(c.isspace() or ord(c) < 0x20 for c in uri):
        return False
    try:
        partes = urlsplit(uri)
    except ValueError:  # p. ej. un `[` de IPv6 sin cerrar
        return False
    return partes.scheme.lower() in ("http", "https") and bool(partes.hostname)


def parse_document_references(entry: etree._Element) -> list[DocumentoReferencia]:
    """Extrae los adjuntos (pliegos) referenciados en el CODICE de una entry.

    Recorre ``{Legal,Technical,Additional}DocumentReference`` bajo
    ``ContractFolderStatus``, cada uno con estructura UBL estándar:
    ``.../cac:Attachment/cac:ExternalReference/cbc:URI`` (+ opcional
    ``cbc:FileName``). Fase A2 del plan Pliegos+RAG — el fetcher (F7) resuelve
    la URI más tarde; este parser es puro y no descarga nada.

    Además de la URI se extraen dos campos que PLACSP sí publica siempre y que
    esta función ignoró hasta v88 (medido sobre el feed vivo: 390 entries,
    1.323 referencias, **100% de cobertura en ambos**):

    - ``cbc:DocumentHash`` → ``source_hash``. Es un hash del contenido, así que
      **no cambia cuando PLACSP re-emite el token** de la URI. Es la identidad
      con la que ``upsert_meta`` refresca la fila en vez de duplicarla.
    - ``cbc:ID`` → ``filename`` cuando no hay ``cbc:FileName``. En los adjuntos
      de PLACSP ``cbc:FileName`` no aparece nunca —por eso ``filename`` estaba
      a NULL en las 37.953 filas de producción— pero ``cbc:ID`` trae el nombre
      del fichero ("PCAP.pdf"). Se respeta la precedencia de ``cbc:FileName``
      porque es el campo que UBL define para esto y otras fuentes sí lo mandan.

    Una referencia sin URI (adjunto reservado/no publicado, frecuente en
    CODICE) se descarta silenciosamente — no es un error de parseo.

    ``cacext:GeneralDocument/GeneralDocumentDocumentReference`` es otro cajón:
    los documentos del expediente tras la licitación. De ahí solo entran, con
    ``tipo="acta"``, el acta de la mesa (código 12) y los «otros» (ZZZ) cuyo
    nombre habla de valoración, criterios automáticos, adjudicación o propuesta
    (:func:`_es_acta`). El resto de ``GeneralDocument`` no se guarda: no trae las
    puntuaciones por licitador y cada documento de más cuesta una descarga.

    Y ``ValidNoticeInfo/…/AdditionalPublicationDocumentReference`` con código
    ``ACTA_ADJ``, la resolución de adjudicación, también como ``acta``. PLACSP la
    publica sin ``DocumentHash`` y su URI lleva un token que rota: la identidad es el
    nombre y su repetición (:data:`PREFIJO_HASH_ADJUDICACION`).
    """
    cfs = "./cacext:ContractFolderStatus"
    refs: list[DocumentoReferencia] = []
    for tag, tipo in _DOC_REF_TAGS:
        for node in entry.xpath(f"{cfs}/{tag}", namespaces=NS):
            ref = _referencia(node, tipo)
            if ref is not None:
                refs.append(ref)
    general_documents = f"{cfs}/cacext:GeneralDocument/cacext:GeneralDocumentDocumentReference"
    for node in entry.xpath(general_documents, namespaces=NS):
        # Antes de armar la referencia: la URI de un documento que no es acta no es asunto
        # de esta función y no debe salir en el log como descartada.
        if not _es_acta(_text(node, "./cbc:DocumentTypeCode"), _nombre_fichero(node)):
            continue
        ref = _referencia(node, "acta")
        if ref is not None:
            refs.append(ref)
    repetidas: Counter[str] = Counter()
    adjudicaciones = (
        f"{cfs}/cacext:ValidNoticeInfo/cacext:AdditionalPublicationStatus"
        f"/cacext:AdditionalPublicationDocumentReference"
        f"[cbc:DocumentTypeCode='{_CODIGO_ADJUDICACION}']"
    )
    for node in entry.xpath(adjudicaciones, namespaces=NS):
        ref = _referencia(node, "acta")
        if ref is None:
            continue
        nombre = (ref.filename or "")[:200]
        repetidas[nombre] += 1
        identidad = f"{PREFIJO_HASH_ADJUDICACION}{nombre}#{repetidas[nombre]}"
        refs.append(replace(ref, source_hash=ref.source_hash or identidad))
    return refs


def _issue_date(entry: etree._Element, cfs: str) -> str | None:
    """Extrae la primera fecha de publicación (IssueDate) de ValidNoticeInfo.

    Normaliza cada candidato a ISO antes de min() para que la comparación
    lexicográfica sea cronológica.
    """
    dates = entry.xpath(
        f"{cfs}/cacext:ValidNoticeInfo"
        "/cacext:AdditionalPublicationStatus"
        "/cacext:AdditionalPublicationDocumentReference"
        "/cbc:IssueDate/text()",
        namespaces=NS,
    )
    normalized = [d for d in (to_iso_date(raw) for raw in dates) if d]
    return min(normalized) if normalized else None


def _fecha_publicacion(entry: etree._Element, cfs: str, fecha_upd: str | None) -> str | None:
    """``fecha_publicacion``: el primer ``IssueDate`` o, sin él, el día del ``updated``.

    El respaldo se normaliza igual que ``IssueDate``: solo el día (``YYYY-MM-DD``),
    el local que trae el propio ``updated`` (``2026-10-23T17:06:21.032+02:00`` →
    ``2026-10-23``). Antes se guardaba el timestamp entero (caso golden 24), y la
    columna mezclaba dos formatos. El ``updated`` completo sigue en
    ``fecha_actualizacion_fuente``.
    """
    return _issue_date(entry, cfs) or to_iso_date(fecha_upd)


def _provincia_y_nuts(entry: etree._Element, project_xp: str) -> tuple[str | None, str | None]:
    """``(provincia, nuts_code)`` del lugar de ejecución del proyecto.

    La provincia es el ``CountrySubentity`` que publica el órgano. Con un NUTS de
    nivel país (``ES``) ese texto es «España», que no es una provincia: queda
    ``None``, como la CCAA (``nuts_to_ccaa("ES")`` ya da ``None``). Lo mismo con
    un NUTS1 o un NUTS2 que abarca varias provincias (``ES70`` → «Canarias»):
    el texto es la región o la CCAA, y la CCAA ya sale del NUTS. Un NUTS2
    uniprovincial (``ES30`` → «Madrid») conserva la provincia. El NUTS se
    conserva siempre tal cual: dice el ámbito del contrato.
    """
    ubicacion = f"{project_xp}/cac:RealizedLocation"
    provincia = _text(entry, f"{ubicacion}/cbc:CountrySubentity")
    nuts_code = _text(entry, f"{ubicacion}/cbc:CountrySubentityCode")
    if es_nuts_de_pais(nuts_code) or es_nuts_supraprovincial(nuts_code):
        provincia = None
    return provincia, nuts_code


def _tipos_anuncio(entry: etree._Element, cfs: str) -> str | None:
    """``NoticeTypeCode`` de cada ``ValidNoticeInfo``: CSV de códigos crudos.

    Cada ``ValidNoticeInfo`` es un anuncio publicado (``DOC_CN`` licitación,
    ``DOC_CD`` pliegos, ``DOC_PIN_RTL`` información previa…). El parser ya leía
    su ``IssueDate`` (:func:`_issue_date`) y tiraba el código, así que no se
    podía saber si un expediente tuvo anuncio previo (spike T5). Se guardan los
    códigos **crudos**, distintos y ordenados: la lista oficial está versionada
    (``TenderingNoticeTypeCode-2.11.gc``) y traducirla aquí congelaría una
    copia. ``None`` si el expediente no publica ninguno.
    """
    codigos = entry.xpath(
        f"{cfs}/cacext:ValidNoticeInfo/cbcext:NoticeTypeCode/text()",
        namespaces=NS,
    )
    distintos = sorted({str(c).strip() for c in codigos if str(c).strip()})
    return ",".join(distintos) if distintos else None


#: Vocabulario de `licitaciones.importe_tipo` (ADR-032, D21).
TIPO_SIN_IVA = "sin_iva"
TIPO_CON_IVA = "con_iva"


class ImportesProyecto(NamedTuple):
    """Los tres importes de un proyecto CODICE, con la base declarada.

    Hasta 2026-09 el parser devolvía **un** número: `TaxExclusiveAmount` o, si
    faltaba, `TotalAmount`. El primero es la base sin IVA y el segundo lo
    incluye, y la fila no guardaba cuál de los dos había sido. `bajas` calculaba
    `(importe - adjudicado) / importe` sobre una mezcla de los dos, así que una
    baja del 21 % podía ser exactamente el IVA.

    `importe` se conserva como alias de la base sin IVA para no romper a los
    consumidores (frontend, exports, scoring, vistas materializadas); lo que
    cambia es que ahora viene acompañado de `tipo`.
    """

    importe: float | None
    base_sin_iva: float | None
    con_iva: float | None
    valor_estimado: float | None
    tipo: str | None


def _importes_del_proyecto(entry: etree._Element, project_xp: str) -> ImportesProyecto:
    """Extrae los tres importes por separado y declara de cuál sale `importe`.

    El fallback a `TotalAmount` se conserva —una fila con importe con IVA es más
    útil que una sin importe— pero deja de ser invisible: `tipo` lo dice, y los
    cálculos comparativos filtran por él.
    """
    presupuesto = f"{project_xp}/cac:BudgetAmount"
    base_sin_iva = _float(entry, f"{presupuesto}/cbc:TaxExclusiveAmount")
    con_iva = _float(entry, f"{presupuesto}/cbc:TotalAmount")
    # El valor estimado incluye prórrogas y modificaciones: es el número con el
    # que la Ley 9/2017 determina el procedimiento, y no se extraía en absoluto.
    valor_estimado = _float(entry, f"{presupuesto}/cbc:EstimatedOverallContractAmount")

    if base_sin_iva is not None:
        return ImportesProyecto(base_sin_iva, base_sin_iva, con_iva, valor_estimado, TIPO_SIN_IVA)
    if con_iva is not None:
        return ImportesProyecto(con_iva, None, con_iva, valor_estimado, TIPO_CON_IVA)
    return ImportesProyecto(None, None, None, valor_estimado, None)


#: Un código DIR3 es una o dos letras seguidas de 7-8 dígitos: `E00003801`,
#: `L01280796`, `EA0003888`. El regex es la red para cuando CODICE publica el
#: identificador sin `schemeName`, que pasa.
_DIR3_RE = re.compile(r"^[A-Z]{1,2}[0-9]{7,8}$")


def _dir3_del_organo(entry: etree._Element, cfs: str) -> str | None:
    """Código DIR3 del órgano de contratación, si CODICE lo publica (C1.2).

    DIR3 es el identificador oficial del Inventario de Unidades Orgánicas. Con
    él, dos grafías del mismo órgano son el mismo órgano sin discusión; sin él
    hay que resolver por nombre normalizado y aceptar que algunas fusiones las
    decide un humano.

    Se prefiere el identificador que declara su esquema (`schemeName` con
    "DIR3"); si no lo hay, se acepta cualquiera cuya **forma** sea la de un
    DIR3. Lo que no se hace es tomar el primer `PartyIdentification` que
    aparezca: en `LocatedContractingParty` puede venir un NIF, y confundir un
    NIF con un DIR3 crearía órganos fantasma con clave única.
    """
    base = f"{cfs}/cacext:LocatedContractingParty/cac:Party/cac:PartyIdentification"
    nodos = entry.xpath(f"{base}/cbc:ID", namespaces=NS)
    con_esquema: str | None = None
    por_forma: str | None = None
    for nodo in nodos:
        valor = (nodo.text or "").strip().upper()
        if not valor:
            continue
        esquema = (nodo.get("schemeName") or "").upper()
        if "DIR3" in esquema:
            con_esquema = con_esquema or valor
        elif _DIR3_RE.match(valor):
            por_forma = por_forma or valor
    return con_esquema or por_forma


#: Orden de preferencia del identificador del órgano que acota el expediente
#: en la clave (``shared/identidad_placsp.py``): el de la Plataforma, el NIF y
#: el DIR3. Medido el 2026-10-24 sobre el feed vivo: ``ID_PLATAFORMA`` viene en
#: el 100 % de las entradas y es 1:1 con el órgano; DIR3 falta en el 25 % y el
#: NIF lo comparten 123 órganos de la muestra. Los respaldos existen por
#: robustez, no por uso: un órgano que unas veces trae ``ID_PLATAFORMA`` y otras
#: no partiría su expediente en dos filas, así que se cuenta por esquema usado.
ESQUEMAS_ORGANO_PLACSP: tuple[str, ...] = ("ID_PLATAFORMA", "NIF", "DIR3")


#: Esquemas del órgano en la sindicación 1044 (plataformas agregadas): el
#: órgano viene en ``ID_OC_PLAT`` (100 % de las entradas medidas el
#: 2026-10-24), no en ``ID_PLATAFORMA`` (0 %); DIR3 solo en el 37 %.
ESQUEMAS_ORGANO_AGREGADAS: tuple[str, ...] = ("ID_OC_PLAT", "DIR3")


class OrganoDeEntry(NamedTuple):
    """El identificador del órgano de una entrada y el esquema del que salió."""

    valor: str
    esquema: str


def organo_de_entry(
    entry: etree._Element,
    cfs: str = "./cacext:ContractFolderStatus",
    *,
    esquemas: tuple[str, ...] = ESQUEMAS_ORGANO_PLACSP,
) -> OrganoDeEntry | None:
    """Identificador del órgano de contratación que acota el expediente, con su esquema.

    Lee ``LocatedContractingParty/cac:Party/cac:PartyIdentification/cbc:ID`` con
    su ``schemeName`` y devuelve el primer esquema de ``esquemas`` presente. Los
    tres carriles de PLACSP (feed vivo, ZIP mensual, menores) leen el mismo nodo
    CODICE, así que la extracción es una sola; agregadas pasa sus propios
    esquemas (:data:`ESQUEMAS_ORGANO_AGREGADAS`).

    El esquema se devuelve para contar los respaldos: un órgano que unas veces
    trae ``ID_PLATAFORMA`` y otras no partiría su expediente en dos filas.
    """
    base = f"{cfs}/cacext:LocatedContractingParty/cac:Party/cac:PartyIdentification"
    por_esquema: dict[str, str] = {}
    for nodo in entry.xpath(f"{base}/cbc:ID", namespaces=NS):
        valor = (nodo.text or "").strip()
        esquema = (nodo.get("schemeName") or "").strip().upper()
        if valor and esquema not in por_esquema:
            por_esquema[esquema] = valor
    for esquema in esquemas:
        if esquema in por_esquema:
            return OrganoDeEntry(por_esquema[esquema], esquema)
    return None


def identificador_organo(
    entry: etree._Element,
    cfs: str = "./cacext:ContractFolderStatus",
    *,
    esquemas: tuple[str, ...] = ESQUEMAS_ORGANO_PLACSP,
) -> str | None:
    """El valor de :func:`organo_de_entry`, o ``None``.

    Es el valor que va a ``licitaciones.organo_ref_fuente`` (v163) y el que
    acota el expediente en la clave (``placsp:<órgano>:<expediente>``).
    """
    organo = organo_de_entry(entry, cfs, esquemas=esquemas)
    return organo.valor if organo is not None else None


def adscripcion_de_entry(
    entry: etree._Element,
    clave: str,
    *,
    esquemas: tuple[str, ...] = ESQUEMAS_ORGANO_PLACSP,
) -> FilaAdscripcion | None:
    """De quién depende el órgano de la entry, o ``None`` si no lo publica.

    ``ParentLocatedParty`` viene anidado: en PLACSP, de abajo arriba; en las
    plataformas agregadas, al revés. Siempre se devuelve de abajo arriba.
    """
    base = "./cacext:ContractFolderStatus/cacext:LocatedContractingParty"

    def textos(ruta: str) -> tuple[str, ...]:
        valores = (" ".join((n.text or "").split()) for n in entry.xpath(ruta, namespaces=NS))
        return tuple(v for v in valores if v)

    nombre = textos(f"{base}/cac:Party/cac:PartyName/cbc:Name")
    cadena = textos(f"{base}//cacext:ParentLocatedParty/cac:PartyName/cbc:Name")
    if esquemas == ESQUEMAS_ORGANO_AGREGADAS:
        cadena = cadena[::-1]
    # Cuatro cifras como mucho: el código real tiene dos y la columna es `smallint`.
    codigos = textos(f"{base}/cbc:ActivityCode")
    actividades = tuple(dict.fromkeys(int(a) for a in codigos if a.isdecimal() and len(a) <= 4))
    visto_en = textos("./atom:updated")
    if not nombre or not visto_en or not (cadena or actividades):
        return None
    return FilaAdscripcion(
        clave=clave,
        nombre=nombre[0],
        cadena=cadena,
        actividades=actividades,
        ministerio=ministerio_de(cadena),
        sector=sector_de(nombre[0], cadena, actividades),
        visto_en=visto_en[0],
    )


def acotar_por_organo(
    lic: Licitacion,
    entry: etree._Element,
    *,
    prefijo: str = "placsp",
    esquemas: tuple[str, ...] = ESQUEMAS_ORGANO_PLACSP,
) -> OrganoDeEntry | None:
    """Da a ``lic`` la clave acotada por órgano (fase B del RFC de identidad PLACSP).

    ``lic.id_externo`` llega del parser con el ``ContractFolderID`` (o su
    respaldo: el id del ``summary`` y, si no, el ``<id>`` Atom) y sale como
    ``<prefijo>:<órgano>:<expediente>`` (``shared.identidad_placsp.clave_placsp``).
    ``lic.organo_ref_fuente`` queda con el órgano que entra en la clave, que con
    los esquemas de agregadas no es el que el parser leyó por defecto.

    Devuelve el órgano usado, o ``None`` si la entrada no trae ninguno de
    ``esquemas``: **sin órgano no se escribe** (una clave sin órgano es justo la
    que pisa), y el llamador descarta la entrada y la cuenta. Llamarla antes de
    ``parse_adjudicaciones``/``parse_lotes``, que copian el id a las hijas.

    Es la única puerta de todos los escritores de la familia: el conector
    PLACSP (feed vivo y ZIP), agregadas, empresas vigiladas,
    ``seed_negatives`` y ``reproceso_lotes`` (este último
    con :func:`clave_de_entry`, sin ``Licitacion``).
    """
    organo = organo_de_entry(entry, esquemas=esquemas)
    if organo is None or not lic.id_externo:
        return None
    lic.id_externo = clave_placsp(prefijo, organo.valor, lic.id_externo)
    lic.organo_ref_fuente = organo.valor
    return organo


def clave_de_entry(
    entry: etree._Element,
    *,
    prefijo: str = "placsp",
    esquemas: tuple[str, ...] = ESQUEMAS_ORGANO_PLACSP,
) -> str | None:
    """La clave acotada de una entrada sin parsearla entera, o ``None``.

    Para quien solo necesita reconocer el expediente (``reproceso_lotes``
    recorre ZIPs enteros buscando unos cientos). Usa el ``ContractFolderID``;
    una entrada sin él no se reconoce aquí (el parser completo cae a otros
    respaldos que no merecen el coste en este camino).
    """
    expediente = _text(entry, "./cacext:ContractFolderStatus/cbc:ContractFolderID")
    organo = organo_de_entry(entry, esquemas=esquemas)
    if not expediente or organo is None:
        return None
    return clave_placsp(prefijo, organo.valor, expediente)


def _tender_deadline(root: etree._Element, tendering_process_prefix: str) -> str | None:
    """Extrae el fin del plazo de presentación de ofertas.

    No confundir con ``ProcurementProject/PlannedPeriod/EndDate`` (fin de
    ejecución del contrato, ya extraído como ``fecha_fin``): este es el nodo
    que de verdad responde "¿hasta cuándo puedo presentarme?". Prioriza
    ``TenderSubmissionDeadlinePeriod`` (procedimiento abierto estándar); cae a
    ``ParticipationRequestReceptionPeriod`` para procedimientos con fase de
    solicitud de participación previa a la oferta (restringido, negociado).

    ``tendering_process_prefix`` es la ruta absoluta hasta el
    ``cac:TenderingProcess`` a leer -- a nivel de expediente
    (``{cfs}/cac:TenderingProcess``) o, si un lote publica su propio plazo
    (UBL lo permite anidando el mismo nodo dentro de
    ``cac:ProcurementProjectLot``), a nivel de lote (``./cac:TenderingProcess``
    relativo al elemento del lote). Mismo XPath, distinta raíz.
    """
    for period in ("TenderSubmissionDeadlinePeriod", "ParticipationRequestReceptionPeriod"):
        end_date = _text(root, f"{tendering_process_prefix}/cac:{period}/cbc:EndDate")
        if not end_date:
            continue
        end_time = _text(root, f"{tendering_process_prefix}/cac:{period}/cbc:EndTime")
        return to_iso_datetime(end_date, end_time)
    return None


def _tendering_process_codes(
    root: etree._Element, tendering_process_prefix: str
) -> tuple[str | None, str | None]:
    """``(procedimiento, tramitación)`` del mismo bloque que ``_tender_deadline``.

    ``cbc:ProcedureCode`` (abierto / restringido / negociado / menor…) y
    ``cbc:UrgencyCode`` (ordinaria / urgente / emergencia) son hermanos de
    ``cac:TenderSubmissionDeadlinePeriod`` dentro de ``cac:TenderingProcess``,
    así que comparten prefijo con el plazo y aceptan la misma raíz relativa.

    Se guarda el **código crudo**, no su etiqueta: CODICE los publica como
    valores de sendas listas controladas (el atributo ``listURI`` apunta al
    ``.gc`` de la Plataforma) y traducirlos aquí obligaría a embeber una copia
    de esas listas en el repo, que envejece en silencio en cuanto la Plataforma
    publica una versión nueva — un código desconocido se vería como una
    etiqueta plausible pero equivocada. Para el modelo de baja el código ya es
    una categoría estable, que es todo lo que un GBM necesita; la etiqueta
    legible es trabajo de la capa de presentación, con la codelist delante.
    """
    return (
        _text(root, f"{tendering_process_prefix}/cbc:ProcedureCode"),
        _text(root, f"{tendering_process_prefix}/cbc:UrgencyCode"),
    )


def _sistema_contratacion(
    root: object, tendering_process_prefix: str
) -> SistemaContratacion | None:
    """Marco, SDA, basado en uno de ellos o ninguno (``cbc:ContractingSystemCode``).

    Hermano de ``cbc:ProcedureCode`` en ``cac:TenderingProcess``. Al revés que
    el procedimiento, se guarda normalizado: ver ``shared/sistema_contratacion.py``.

    El ATOM no publica **de qué** marco cuelga un basado: en los fixtures
    reales (``20``, ``22``, ``23`` y ``24``) el marco solo aparece nombrado en
    el título («Am02 Lote 4», «SDA-TIC 3-23 CC»), y de ahí no se deduce.
    """
    return desde_codice(_text(root, f"{tendering_process_prefix}/cbc:ContractingSystemCode"))


#: ``PartPresentationCode`` de «a un solo lote» (``TenderPresentationCode-1.04.gc``).
_A_UN_SOLO_LOTE = "1"


def _limite_de_lotes(
    entry: etree._Element, tendering_process_prefix: str
) -> tuple[int | None, int | None]:
    """A cuántos lotes se puede presentar una empresa y cuántos puede llevarse.

    El anuncio que solo deja presentarse a uno lo dice con el código, sin dar la cifra.
    """
    oferta, adjudicacion = (
        entero_publicado(_float(entry, f"{tendering_process_prefix}/cbc:{campo}")) or None
        for campo in ("MaximumLotPresentationQuantity", "MaximumTendererAwardedLotsQuantity")
    )
    modo = _text(entry, f"{tendering_process_prefix}/cbc:PartPresentationCode")
    return oferta or (1 if modo == _A_UN_SOLO_LOTE else None), adjudicacion


def _contacto(entry: etree._Element, cfs: str) -> ContactoOrgano:
    """El correo y el teléfono del órgano. Su nombre se deja fuera: puede ser el de una persona."""
    contacto = f"{cfs}/cacext:LocatedContractingParty/cac:Party/cac:Contact"
    return ContactoOrgano(
        email=_text(entry, f"{contacto}/cbc:ElectronicMail"),
        telefono=_text(entry, f"{contacto}/cbc:Telephone"),
    )


def _subcontratacion(entry: etree._Element, cfs: str) -> str | None:
    """Lo que el anuncio dice sobre subcontratar: «30 %. Según el apartado 12 del PCAP»."""
    terminos = f"{cfs}/cac:TenderingTerms/cac:AllowedSubcontractTerms"
    porcentaje = _float(entry, f"{terminos}/cbc:Rate")
    partes = (
        f"{porcentaje:g} %".replace(".", ",") if porcentaje else None,
        " ".join((_text(entry, f"{terminos}/cbc:Description") or "").split()),
    )
    return ". ".join(parte for parte in partes if parte) or None


# Un criterio de adjudicación se reconoce por su tipo cuando la fuente lo
# codifica en texto (UBL 2.1 / eForms usan `PRICE` y `COST`).
_TIPOS_CRITERIO_PRECIO = frozenset({"price", "cost"})

# CODICE de PLACSP lo codifica con una pareja tipo/subtipo. El tipo dice cómo se
# valora: `SUBJ` juicio de valor, `OBJ` fórmulas. El subtipo de `OBJ` dice qué:
# `1` precio, `2` otros criterios de fórmula «distintos del precio», `3`
# medioambientales, `4` sociales (los de `SUBJ` son `01`/`02`/`99`). La lista
# oficial no se ha podido leer (el host de la Plataforma está bloqueado desde el
# entorno de desarrollo); la lectura sale de cruzar los códigos con las
# descripciones de ~11 000 criterios en producción (2026-10-17).
#
# El código no siempre es fiable: hay órganos que codifican todas las partidas
# de fórmula como `OBJ`/`2`, el precio incluido; que ponen el `1` en una sola de
# varias «OFERTA ECONÓMICA» por producto, o en un criterio que no es el precio; o
# que publican la oferta económica como `SUBJ`. Por eso el código solo decide
# cuando la descripción no nombra el precio (ver `criterio_es_precio`).
_TIPO_CRITERIO_JUICIO = "SUBJ"
_TIPO_CRITERIO_FORMULA = "OBJ"
_SUBTIPO_CRITERIO_PRECIO = "1"

# Tokens (ya sin acentos y en minúscula) que identifican un criterio económico,
# para cuando el código no decide. Deliberadamente cortos y pocos: "economic"
# cubre económico/económica/economicos, y el conjunto se queda en lo que no
# admite otra lectura. Añadir "importe" o "baja" subiría el recall a costa de
# capturar criterios que no son el precio ("importe de la garantía", "baja
# temeraria" como umbral), y un peso del precio inflado es peor para el modelo
# que un NULL honesto.
_TOKENS_CRITERIO_PRECIO = ("precio", "economic", "coste")

# Menciones que nombran el precio para excluirlo. Es la etiqueta genérica de la
# categoría `OBJ`/`2` que muchos órganos copian como descripción («…mera
# aplicación de fórmulas, diferentes al precio»), y la de las mejoras que se
# ofrecen gratis («bolsa de horas sin coste»). Se borran del texto antes de
# buscar los tokens: «Oferta económica y criterios distintos del precio» sigue
# siendo el precio por "económica".
_MENCION_NEGADA_PRECIO = re.compile(
    r"\b(?:diferentes?|distinto|distinta|distintos|distintas)\s+"
    r"(?:(?:a|de)\s+)?(?:(?:al|del|el|la|los|las)\s+)?"
    r"(?:precio|coste|(?:propuesta|oferta|valoracion)\s+economica)"
    r"|\bno\s+relacionad[oa]s?\s+con\s+(?:el\s+)?(?:precio|coste)"
    r"|\bsin\s+(?:sobre)?costes?\b"
    r"|\bcoste\s+(?:cero|0)\b"
)

# Lo que hace falta para tomar un criterio de juicio de valor por el precio. En
# `SUBJ` "económica" o "coste" no bastan: «Gestión económica y contabilidad» o
# «Herramienta de gestión de costes» son módulos del software que se valora.
_PRECIO_EXPLICITO = re.compile(r"\b(?:oferta|propuesta|proposicion)\s+economica|\bprecios?\b")

# «Si existen criterios … están definidos en el documento de licitación, junto a
# su peso»: la Junta de Contratación Centralizada publica así dos criterios con
# peso 50 (o 0) que no son los del contrato. Se corta antes de la tilde porque
# parte del feed la trae mal codificada.
_REMITE_AL_PLIEGO = "definidos en el documento de licitaci"

# Bandas en las que la suma de TODOS los pesos publicados declara su escala:
# ~100 son porcentajes, ~1 son fracciones. Fuera de ambas no se puede afirmar
# la escala (típico: el expediente publica solo algunos criterios, o los
# publica sin peso), y entonces el campo se queda NULL. Ver `parse_peso_precio`.
_PESO_TOTAL_PORCENTAJE = (95.0, 105.0)
_PESO_TOTAL_FRACCION = (0.95, 1.05)

# Criterios (CODICE los llama `AwardingCriteria`, UBL 2.1 `AwardingCriterion`)
# bajo `cac:AwardingTerms`. Se buscan por `local-name()` porque las dos grafías
# conviven en el feed según la versión del esquema con la que se publicó el
# expediente, y porque los subcriterios cuelgan de tags distintos
# (`SubordinateAwardingCriteria`/`...Criterion`) que aquí no hace falta nombrar.
_CRITERIO_ADJ_XPATH = "//*[local-name()='AwardingCriteria' or local-name()='AwardingCriterion']"
_CRITERIO_PESO_XPATH = "./*[local-name()='WeightNumeric' or local-name()='Weight']"
_CRITERIO_TIPO_XPATH = (
    "./*[local-name()='AwardingCriteriaTypeCode' or local-name()='AwardingCriterionTypeCode']"
)
_CRITERIO_SUBTIPO_XPATH = (
    "./*[local-name()='AwardingCriteriaSubTypeCode' or local-name()='AwardingCriterionSubTypeCode']"
)
_CRITERIO_TEXTO_XPATH = "./*[local-name()='Description' or local-name()='Name']//text()"

# Subcadena común a todas las grafías de un criterio, la del contenedor
# (`AwardingCriteria`/`AwardingCriterion`) y la de los anidados
# (`SubordinateAwardingCriteria`/`...Criterion`). Sirve para reconocer un
# ancestro-criterio sin enumerar las cuatro.
_CRITERIO_LOCALNAME = "AwardingCriteri"


def _sin_acentos(texto: str) -> str:
    """Minúsculas sin diacríticos, para comparar descripciones del feed."""
    return sin_tildes(texto).lower()


def _criterios_raiz(entry: etree._Element, cfs: str) -> list[etree._Element]:
    """Criterios de adjudicación de primer nivel (sin sus subcriterios).

    Los subcriterios reparten el peso *de su padre*, no el del expediente:
    sumarlos junto al padre contaría el mismo peso dos veces y sacaría el total
    fuera de la banda que declara la escala, convirtiendo un expediente
    perfectamente legible en un NULL. Se descarta todo nodo que tenga otro
    criterio por ancestro, subiendo hasta ``AwardingTerms``.

    El filtro compara **nombres locales**, no identidades de nodo: lxml crea los
    proxies de Python bajo demanda y apoyarse en que ``getparent()`` devuelva el
    mismo objeto sería depender de su caché.
    """
    nodos: list[etree._Element] = list(
        entry.xpath(
            f"{cfs}/cac:TenderingTerms/cac:AwardingTerms{_CRITERIO_ADJ_XPATH}", namespaces=NS
        )
    )
    raiz: list[etree._Element] = []
    for nodo in nodos:
        padre = nodo.getparent()
        anidado = False
        while padre is not None:
            local = etree.QName(padre).localname
            if local == "AwardingTerms":
                break
            if _CRITERIO_LOCALNAME in local:
                anidado = True
                break
            padre = padre.getparent()
        if not anidado:
            raiz.append(nodo)
    return raiz


def _codigos_normalizados(tipo: str | None, subtipo: str | None) -> tuple[str, str]:
    """Tipo en mayúsculas y subtipo, sin espacios y como cadena vacía si faltan."""
    return (tipo or "").strip().upper(), (subtipo or "").strip()


def criterio_es_precio(tipo: str | None, subtipo: str | None, texto: str | None) -> bool:
    """¿Es este criterio el precio?

    Por orden:

    1. El tipo textual de UBL 2.1 (``PRICE``/``COST``) lo es.
    2. Un juicio de valor (``SUBJ``) solo si la descripción lo dice expresamente
       (:data:`_PRECIO_EXPLICITO`): el precio se valora por fórmula (art. 146
       LCSP), pero hay órganos que publican así la oferta económica.
    3. Si la descripción, sin las menciones que niegan el precio, lo nombra, lo
       es, diga lo que diga el subtipo.
    4. Si la descripción calla («…mera aplicación de fórmulas.»), decide el
       código: ``OBJ``/``1``.

    Trabaja sobre valores y no sobre el XML porque es la misma regla que aplica
    ``scripts/backfill_criterio_precio.py`` a las filas ya guardadas.
    """
    tipo, subtipo = _codigos_normalizados(tipo, subtipo)
    if tipo.lower() in _TIPOS_CRITERIO_PRECIO:
        return True
    plano = _MENCION_NEGADA_PRECIO.sub(" ", _sin_acentos(texto or ""))
    if tipo == _TIPO_CRITERIO_JUICIO:
        return _PRECIO_EXPLICITO.search(plano) is not None
    if any(token in plano for token in _TOKENS_CRITERIO_PRECIO):
        return True
    return tipo == _TIPO_CRITERIO_FORMULA and subtipo == _SUBTIPO_CRITERIO_PRECIO


def peso_publicado(peso: float | None, texto: str | None) -> float | None:
    """El peso del criterio, o ``None`` si el texto dice que el real está en el pliego."""
    return None if _REMITE_AL_PLIEGO in _sin_acentos(texto or "") else peso


def peso_precio_de_criterios(criterios: Iterable[tuple[float | None, bool]]) -> float | None:
    """Peso del precio en % sobre 100 a partir de los criterios raíz.

    ``criterios`` son parejas (peso publicado, es el precio). La regla de la
    escala está en :func:`parse_peso_precio`; vive aquí, sobre valores, para
    que el backfill la aplique igual a las filas guardadas.
    """
    total = 0.0
    precio = 0.0
    for peso, es_precio in criterios:
        if peso is None or peso < 0:
            continue
        total += peso
        if es_precio:
            precio += peso
    if _PESO_TOTAL_PORCENTAJE[0] <= total <= _PESO_TOTAL_PORCENTAJE[1]:
        return round(precio, 4)
    if _PESO_TOTAL_FRACCION[0] <= total <= _PESO_TOTAL_FRACCION[1]:
        return round(precio * 100.0, 4)
    return None


def _codigos_criterio(nodo: etree._Element) -> tuple[str | None, str | None]:
    return _text(nodo, _CRITERIO_TIPO_XPATH), _text(nodo, _CRITERIO_SUBTIPO_XPATH)


def _texto_criterio(nodo: etree._Element) -> str:
    return " ".join(str(t) for t in nodo.xpath(_CRITERIO_TEXTO_XPATH, namespaces=NS))


def _es_criterio_precio(nodo: etree._Element) -> bool:
    return criterio_es_precio(*_codigos_criterio(nodo), _texto_criterio(nodo))


def parse_peso_precio(entry: etree._Element) -> float | None:
    """Peso del precio en los criterios de adjudicación, en % sobre 100.

    El dato que mueve la baja no es "hay criterios de precio" sino *cuánto*
    pesa el precio frente a los criterios de juicio de valor: un 100% de precio
    y un 40% describen dos mercados distintos. CODICE publica cada criterio con
    su ``WeightNumeric``, pero **no publica la escala**: unos expedientes usan
    porcentajes (60, 40) y otros fracciones (0.6, 0.4).

    La escala se deduce de la suma de todos los pesos publicados: ~100 →
    porcentajes, ~1 → fracciones (por 100). Si la suma cae fuera de ambas bandas
    la escala es indeterminable — típicamente porque el expediente publica solo
    parte de los criterios, o los publica sin peso — y se devuelve ``None``.
    Devolver el número igualmente daría un porcentaje inventado sobre un
    denominador desconocido, y el modelo no tiene forma de distinguirlo de uno
    medido.

    Un expediente cuyos criterios suman bien y no incluyen ninguno económico
    devuelve ``0.0``, que es información real (adjudicación solo por calidad),
    no ausencia de dato. Un criterio que remite al pliego no cuenta como peso
    publicado (:func:`peso_publicado`).
    """
    cfs = "./cacext:ContractFolderStatus"
    return peso_precio_de_criterios(
        (
            peso_publicado(_float(nodo, _CRITERIO_PESO_XPATH), _texto_criterio(nodo)),
            _es_criterio_precio(nodo),
        )
        for nodo in _criterios_raiz(entry, cfs)
    )


# ── Condiciones oficiales: criterios, garantías y solvencia (v148) ───────────
#
# Los nombres de elemento se buscan por `local-name()`, como los criterios de
# arriba: el feed mezcla expedientes publicados con el esquema CODICE
# (`...Criteria`) y con la grafía de UBL 2.1 (`...Criterion`), y el prefijo de
# namespace de cada uno no aporta nada a la lectura.

#: Contenedores de un criterio de adjudicación: el de primer nivel y el
#: anidado, en las dos grafías. Un nodo con uno de estos nombres es un
#: criterio; cualquier otro hijo de ``AwardingTerms`` (o de un criterio) es un
#: campo o un envoltorio, y se recorre buscando criterios dentro.
_CRITERIO_CONTENEDORES = frozenset(
    {
        "AwardingCriteria",
        "AwardingCriterion",
        "SubordinateAwardingCriteria",
        "SubordinateAwardingCriterion",
    }
)

_SOLVENCIA_POR_ELEMENTO: dict[str, ClaseSolvencia] = {
    "TechnicalEvaluationCriteria": "tecnica",
    "TechnicalEvaluationCriterion": "tecnica",
    "FinancialEvaluationCriteria": "economica",
    "FinancialEvaluationCriterion": "economica",
}


def _hijo(*nombres: str) -> str:
    """XPath de un hijo directo por nombre local, en cualquier namespace."""
    condicion = " or ".join(f"local-name()='{nombre}'" for nombre in nombres)
    return f"./*[{condicion}]"


def _moneda(nodo: etree._Element, nombre: str) -> str | None:
    valores = nodo.xpath(f"{_hijo(nombre)}/@currencyID")
    if not valores:
        return None
    return str(valores[0]).strip() or None


def _es_elemento(nodo: etree._Element) -> bool:
    """Descarta comentarios e instrucciones de proceso, que lxml también itera."""
    return isinstance(nodo.tag, str)


def _escala_pct(pesos_raiz: list[float]) -> float | None:
    """Factor que lleva un peso de este ámbito a % sobre 100, o ``None``.

    La misma regla que ``parse_peso_precio``: la suma de los criterios raíz
    declara la escala (≈100 porcentajes, ≈1 fracciones); fuera de ambas bandas
    no se puede afirmar y ningún criterio del ámbito lleva porcentaje.
    """
    total = sum(p for p in pesos_raiz if p >= 0)
    if _PESO_TOTAL_PORCENTAJE[0] <= total <= _PESO_TOTAL_PORCENTAJE[1]:
        return 1.0
    if _PESO_TOTAL_FRACCION[0] <= total <= _PESO_TOTAL_FRACCION[1]:
        return 100.0
    return None


def _criterios_del_ambito(
    bloques: list[etree._Element], lote_numero: str | None
) -> list[CriterioAdjudicacion]:
    """Criterios de un ámbito, en orden de documento, con su padre.

    ``bloques`` son los ``TenderingTerms`` del ámbito (normalmente uno). Se
    numeran seguidos: si el anuncio repite el bloque, o dos lotes comparten
    número, ``orden`` no vuelve a empezar y la unicidad
    ``(licitacion_id, lote_numero, orden)`` de v148 se sostiene.

    Se recorre el árbol en vez de pedir los nodos con ``//`` porque lo que
    importa de un subcriterio es **de quién** es: el padre es el criterio más
    cercano por encima. Un criterio vacío (sin descripción, peso, tipo ni nota)
    no se guarda; si tenía hijos, estos suben a su abuelo.
    """
    crudos: list[tuple[etree._Element, int | None]] = []

    def recorrer(nodo: etree._Element, padre: int | None) -> None:
        for hijo in nodo:
            if not _es_elemento(hijo):
                continue
            if etree.QName(hijo).localname in _CRITERIO_CONTENEDORES:
                crudos.append((hijo, padre))
                recorrer(hijo, len(crudos) - 1)
            else:
                recorrer(hijo, padre)

    for terms in bloques:
        for awarding_terms in terms.xpath(_hijo("AwardingTerms")):
            recorrer(awarding_terms, None)

    leidos: list[CriterioAdjudicacion] = []
    #: Índice crudo → orden asignado, solo para los criterios que se guardan.
    orden_por_indice: dict[int, int] = {}
    #: Índice crudo de un descartado → su antepasado guardado más cercano.
    heredado: dict[int, int | None] = {}
    for indice, (nodo, padre) in enumerate(crudos):
        # Si el padre se descartó, el ancestro es el que heredó el descartado.
        ancestro = padre if padre is None or padre in orden_por_indice else heredado.get(padre)
        criterio = CriterioAdjudicacion(
            orden=0,
            lote_numero=lote_numero,
            descripcion=_text(nodo, _hijo("Description", "Name")),
            peso=_float(nodo, _CRITERIO_PESO_XPATH),
            tipo_codigo=_text(nodo, _CRITERIO_TIPO_XPATH),
            subtipo_codigo=_text(
                nodo, _hijo("AwardingCriteriaSubTypeCode", "AwardingCriterionSubTypeCode")
            ),
            nota=_text(nodo, _hijo("Note")),
        )
        vacio = not any(
            (
                criterio.descripcion,
                criterio.peso is not None,
                criterio.tipo_codigo,
                criterio.subtipo_codigo,
                criterio.nota,
            )
        )
        if vacio:
            heredado[indice] = ancestro
            continue
        criterio.orden = len(leidos) + 1
        criterio.padre_orden = orden_por_indice[ancestro] if ancestro is not None else None
        criterio.es_precio = _es_criterio_precio(nodo)
        orden_por_indice[indice] = criterio.orden
        leidos.append(criterio)

    raiz = [c for c in leidos if c.padre_orden is None]
    factor = _escala_pct([c.peso for c in raiz if c.peso is not None])
    if factor is not None:
        for criterio in raiz:
            if criterio.peso is not None and criterio.peso >= 0:
                criterio.peso_pct = round(criterio.peso * factor, 4)
    return leidos


def _garantias_del_ambito(
    bloques: list[etree._Element], lote_numero: str | None
) -> list[GarantiaExigida]:
    garantias: list[GarantiaExigida] = []
    nodos = [n for terms in bloques for n in terms.xpath(_hijo("RequiredFinancialGuarantee"))]
    for nodo in nodos:
        # Un porcentaje o un importe 0 es «no publicado», no una garantía de
        # cero (ver `_importe_informado`); sin importe, la moneda no describe nada.
        importe = _importe_informado(nodo, _hijo("LiabilityAmount"))
        garantia = GarantiaExigida(
            orden=len(garantias) + 1,
            lote_numero=lote_numero,
            tipo_codigo=_text(nodo, _hijo("GuaranteeTypeCode")),
            porcentaje=_importe_informado(nodo, _hijo("AmountRate")),
            importe=importe,
            moneda=_moneda(nodo, "LiabilityAmount") if importe is not None else None,
            descripcion=_text(nodo, _hijo("Description")),
        )
        if (
            garantia.tipo_codigo is None
            and garantia.porcentaje is None
            and garantia.importe is None
            and garantia.descripcion is None
        ):
            continue
        garantias.append(garantia)
    return garantias


def _umbral_de_solvencia(
    nodo: etree._Element, clase: ClaseSolvencia
) -> tuple[float | None, str | None]:
    """Umbral en importe de un requisito de solvencia, con su moneda.

    El esquema UBL lo llama ``ThresholdAmount`` (con ``currencyID``), pero
    PLACSP no lo publica nunca: medido sobre 3.903 entradas del ATOM vivo
    (2026-10-24), el umbral viaja en ``cbc:ThresholdQuantity``, sin moneda.

    En la solvencia **económica** esa cantidad es dinero en todos los códigos
    observados (volumen de negocios, seguro de responsabilidad, patrimonio
    neto), así que se guarda como importe. En la **técnica** no: el mismo
    código ``OSR-COMPTASK`` trae unas veces el importe de los trabajos
    similares (179.384,97) y otras el número de trabajos («al menos dos
    obras» → 2); leerla como euros pintaría «Umbral 2 €». Se queda fuera
    hasta que haya columna para una cantidad que no es importe.

    Un ``0`` es «no se exige cifra» (lo publican con descripciones como
    «Exento.»), no un umbral de cero euros: se trata como ausente.
    """
    importe = _float(nodo, _hijo("ThresholdAmount"))
    if importe is not None:
        return importe, _moneda(nodo, "ThresholdAmount")
    if clase != "economica":
        return None, None
    cantidad = _float(nodo, _hijo("ThresholdQuantity"))
    if cantidad is None or cantidad <= 0:
        return None, None
    return cantidad, None


def _solvencia_del_ambito(
    bloques: list[etree._Element], lote_numero: str | None
) -> list[RequisitoSolvencia]:
    requisitos: list[RequisitoSolvencia] = []

    def anadir(
        clase: ClaseSolvencia,
        *,
        tipo_codigo: str | None,
        descripcion: str | None,
        umbral_importe: float | None = None,
        moneda: str | None = None,
    ) -> None:
        requisitos.append(
            RequisitoSolvencia(
                orden=len(requisitos) + 1,
                clase=clase,
                lote_numero=lote_numero,
                tipo_codigo=tipo_codigo,
                descripcion=descripcion,
                umbral_importe=umbral_importe,
                moneda=moneda,
            )
        )

    peticiones = [
        p for terms in bloques for p in terms.xpath(_hijo("TendererQualificationRequest"))
    ]
    for peticion in peticiones:
        for hijo in peticion:
            if not _es_elemento(hijo):
                continue
            local = etree.QName(hijo).localname
            clase = _SOLVENCIA_POR_ELEMENTO.get(local)
            if clase is not None:
                tipo = _text(
                    hijo, _hijo("EvaluationCriteriaTypeCode", "EvaluationCriterionTypeCode")
                )
                descripcion = _text(hijo, _hijo("Description"))
                umbral, moneda = _umbral_de_solvencia(hijo, clase)
                if tipo is None and descripcion is None and umbral is None:
                    continue
                anadir(
                    clase,
                    tipo_codigo=tipo,
                    descripcion=descripcion,
                    umbral_importe=umbral,
                    moneda=moneda,
                )
            elif local == "RequiredBusinessClassificationScheme":
                for categoria in hijo.xpath(".//*[local-name()='ClassificationCategory']"):
                    codigo = _text(categoria, _hijo("CodeValue"))
                    nombre = _text(categoria, _hijo("Name", "Description"))
                    if codigo is None and nombre is None:
                        continue
                    anadir("clasificacion", tipo_codigo=codigo, descripcion=nombre)
    return requisitos


def parse_condiciones(entry: etree._Element) -> CondicionesCodice:
    """Criterios, garantías y solvencia de ``cac:TenderingTerms`` (v148).

    Lee el bloque del expediente (``ContractFolderStatus/cac:TenderingTerms``)
    y el de cada lote con número (``cac:ProcurementProjectLot/cac:TenderingTerms``),
    y devuelve las tres familias aplanadas con ``lote_numero`` para distinguir
    el ámbito (``None`` = expediente). Un lote sin ``cbc:ID`` se ignora por lo
    mismo que en :func:`parse_lotes`: no hay a qué lote atribuirlo.

    **Qué se guarda crudo y por qué.** Los códigos (`AwardingCriteriaTypeCode`,
    `GuaranteeTypeCode`, `EvaluationCriteriaTypeCode`, la categoría de
    clasificación) van tal cual: sus listas controladas no se han podido
    verificar contra el servidor de la Plataforma, y traducirlas de memoria
    convertiría un código en una etiqueta plausible pero falsa (el criterio de
    ``shared/procedimientos.py``). La UI enseña descripción, peso e importe,
    que no necesitan lista. La única lectura de código que se hace es la del
    criterio del precio (``OBJ``/``1``, ver ``_es_criterio_precio``), que se
    contrastó con las descripciones publicadas, y se guarda aparte en
    ``es_precio``: los códigos siguen viajando crudos.

    **Nombres verificados contra el feed** (``scripts/medir_terminos_codice.py``
    sobre 3.903 entradas del ATOM vivo, 2026-10-24): los criterios van en
    ``cac:AwardingTerms/cac:AwardingCriteria`` (``AwardingCriteriaTypeCode``,
    ``AwardingCriteriaSubTypeCode``, ``Description``, ``WeightNumeric``,
    ``Note``), sin subcriterios anidados; la garantía en
    ``cac:RequiredFinancialGuarantee`` (``GuaranteeTypeCode``, ``AmountRate``
    en porcentaje —5 = 5 %—, ``LiabilityAmount``), solo a nivel de
    expediente; la solvencia en ``cac:TendererQualificationRequest`` con
    ``Technical``/``FinancialEvaluationCriteria`` y
    ``RequiredBusinessClassificationScheme`` (solo ``CodeValue``, sin
    nombre). El umbral no es ``ThresholdAmount`` sino ``ThresholdQuantity``:
    ver :func:`_umbral_de_solvencia`. ``SpecificTendererRequirement`` (las
    declaraciones responsables: capacidad de obrar, no prohibición…) no se
    lee: no es solvencia. La grafía UBL 2.1 (``...Criterion``) no apareció en
    la muestra y se sigue aceptando. ``parser_field_null_total`` cuenta en
    producción las tres familias con los campos ``criterios_adjudicacion``,
    ``garantias`` y ``solvencia``.
    """
    cfs = "./cacext:ContractFolderStatus"
    condiciones = CondicionesCodice()
    # Bloques agrupados por ámbito, expediente primero y lotes en orden de
    # aparición. Agrupar (y no tratar cada bloque por separado) es lo que
    # mantiene `orden` único dentro de cada ámbito.
    ambitos: dict[str | None, list[etree._Element]] = {
        None: list(entry.xpath(f"{cfs}/cac:TenderingTerms", namespaces=NS))
    }
    for lot_elem in entry.xpath(f"{cfs}/cac:ProcurementProjectLot", namespaces=NS):
        numero = _text(lot_elem, "./cbc:ID")
        if not numero:
            continue
        ambitos.setdefault(numero, []).extend(lot_elem.xpath("./cac:TenderingTerms", namespaces=NS))
    for lote_numero, bloques in ambitos.items():
        condiciones.criterios.extend(_criterios_del_ambito(bloques, lote_numero))
        condiciones.garantias.extend(_garantias_del_ambito(bloques, lote_numero))
        condiciones.solvencia.extend(_solvencia_del_ambito(bloques, lote_numero))
    return condiciones


def _condiciones_o_none(entry: etree._Element) -> CondicionesCodice | None:
    """:func:`parse_condiciones` sin poder tumbar el parseo de la entry.

    Es un añadido: una entry que se parseaba antes de v148 tiene que seguir
    parseándose aunque su ``TenderingTerms`` traiga algo que este código no
    espera. ``None`` le dice al upsert que no toque lo que ya hubiera.
    """
    try:
        return parse_condiciones(entry)
    except Exception as exc:
        log.warning("codice_condiciones_parse_error", error=str(exc))
        return None


def parse_lotes(
    entry: etree._Element, licitacion_id: str, *, fallback_fecha_limite: str | None = None
) -> list[Lote]:
    """Extrae los lotes (``cac:ProcurementProjectLot``) de una entry CODICE.

    Cada lote anida su propio ``cac:ProcurementProject`` con la misma forma
    que el del expediente (título, CPV, presupuesto) -- patrón estándar UBL
    2.1 reutilizado por CODICE. Un lote sin ``cbc:ID`` se descarta: sin
    número no es direccionable (no hay a qué ``ProcurementProjectLotReference``
    de una adjudicación podría apuntar), así que persistirlo no aportaría nada
    verificable.

    Si el lote no publica su propio plazo de presentación, hereda
    ``fallback_fecha_limite`` (el del expediente, ya calculado por el
    llamador) -- la mayoría de expedientes con lotes comparten un único plazo
    para todos ellos.
    """
    cfs = "./cacext:ContractFolderStatus"
    lotes: list[Lote] = []
    for lot_elem in entry.xpath(f"{cfs}/cac:ProcurementProjectLot", namespaces=NS):
        numero = _text(lot_elem, "./cbc:ID")
        if not numero:
            continue
        pp = "./cac:ProcurementProject"
        titulo = _text(lot_elem, f"{pp}/cbc:Name")
        cpv = _text(
            lot_elem,
            f"{pp}/cac:RequiredCommodityClassification/cbc:ItemClassificationCode",
        )
        importes = _importes_del_proyecto(lot_elem, pp)
        fecha_limite = _tender_deadline(lot_elem, "./cac:TenderingProcess") or fallback_fecha_limite
        lotes.append(
            Lote(
                licitacion_id=licitacion_id,
                numero=numero,
                titulo=titulo,
                cpv=cpv,
                importe=importes.importe,
                importe_tipo=importes.tipo,
                fecha_limite=fecha_limite,
            )
        )
    return lotes


def cpvs_del_proyecto(
    entry: etree._Element, project_xp: str = "./cacext:ContractFolderStatus/cac:ProcurementProject"
) -> list[str]:
    """Todos los CPV del proyecto, no solo el primero que guarda `cpv`."""
    codigos = entry.xpath(
        f"{project_xp}/cac:RequiredCommodityClassification/cbc:ItemClassificationCode/text()",
        namespaces=NS,
    )
    return [str(c).strip() for c in codigos if str(c).strip()]


def _registrar_metricas_parser(lic: Licitacion) -> None:
    """Registra la cobertura de campos clave del parser (best-effort)."""
    try:
        from observability.runtime_metrics import parser_entries_total, parser_field_null_total

        parser_entries_total.inc()
        _critical = {
            "organo_contratacion": lic.organo_contratacion,
            "importe": lic.importe,
            "cpv": lic.cpv,
            "estado": lic.estado,
            "fecha_publicacion": lic.fecha_publicacion,
            "fecha_limite": lic.fecha_limite,
            # No son campos críticos del anuncio, pero sí features del modelo
            # de baja (`FEATURE_COLUMNS`): instrumentarlos aquí vigila
            # regresiones de cobertura sobre el feed real.
            "procedimiento": lic.procedimiento,
            "tramitacion": lic.tramitacion,
            "peso_precio_pct": lic.peso_precio_pct,
            # v148: cobertura de cada familia de `cac:TenderingTerms`. Una
            # lista vacía cuenta como NULL: es «este anuncio no lo trae».
            "criterios_adjudicacion": (lic.condiciones.criterios or None)
            if lic.condiciones
            else None,
            "garantias": (lic.condiciones.garantias or None) if lic.condiciones else None,
            "solvencia": (lic.condiciones.solvencia or None) if lic.condiciones else None,
        }
        for field, value in _critical.items():
            if value is None:
                parser_field_null_total.labels(field=field).inc()
    except Exception:
        log.debug("codice_parser_metrics_failed", exc_info=True)


def _parse_entry_base(entry: etree._Element, *, aplicar_filtro: bool) -> Licitacion | None:
    """Núcleo compartido por :func:`parse_entry` y :func:`parse_entry_unfiltered`."""
    titulo = _text(entry, "./atom:title") or ""
    summary = _text(entry, "./atom:summary")

    cfs = "./cacext:ContractFolderStatus"
    id_codice = _text(entry, f"{cfs}/cbc:ContractFolderID")
    project_xp = f"{cfs}/cac:ProcurementProject"
    nombre_proyecto = _text(entry, f"{project_xp}/cbc:Name")

    # Fallback vía summary (útil cuando falta algún nodo CODICE)
    s = parse_summary(summary)
    id_externo = id_codice or s.get("id_externo") or _text(entry, "./atom:id")
    if not id_externo:
        return None

    if nombre_proyecto:
        titulo = nombre_proyecto

    raw_keywords: str | None = None
    tecnologia: str | None = None
    if aplicar_filtro:
        # Decide el título, con la misma puerta que PSCP (2026-09-27). El `summary`
        # ya no entra: en PLACSP es «Id; Órgano; Importe; Estado», y el nombre del
        # órgano hacía de keyword (una limpieza del Instituto Nacional de
        # Ciberseguridad salía CIBERSEGURIDAD). Las keywords ambiguas necesitan que
        # algún CPV del proyecto las corrobore, y se miran todos, no solo el primero.
        # Lo que no entra por keyword sigue su camino por el CPV
        # (`scraper.pipeline`), como antes.
        senal = senal_tecnologica(titulo, " ".join(cpvs_del_proyecto(entry, project_xp)))
        if senal.motivo != MOTIVO_ADMITIDA:
            return None
        raw_keywords = ",".join(senal.keywords)
        tecnologia = ",".join(senal.tecnologias)

    fecha_upd = _text(entry, "./atom:updated")
    link = entry.xpath("./atom:link/@href", namespaces=NS)
    url = link[0] if link else None

    estado_codice = _text(entry, f"{cfs}/cbcext:ContractFolderStatusCode")
    organo_codice = _text(
        entry,
        f"{cfs}/cacext:LocatedContractingParty/cac:Party/cac:PartyName/cbc:Name",
    )
    organo_dir3 = _dir3_del_organo(entry, cfs)
    organo_ref_fuente = identificador_organo(entry, cfs)

    tipo = _text(entry, f"{project_xp}/cbc:TypeCode")
    cpv = _text(
        entry,
        f"{project_xp}/cac:RequiredCommodityClassification/cbc:ItemClassificationCode",
    )
    # C1.1 / ADR-032: los tres importes por separado, con la base declarada.
    importes = _importes_del_proyecto(entry, project_xp)
    importe = importes.importe
    moneda_attr = entry.xpath(
        f"{project_xp}/cac:BudgetAmount/cbc:TaxExclusiveAmount/@currencyID",
        namespaces=NS,
    )
    moneda = moneda_attr[0] if moneda_attr else None

    # Localización: provincia + código NUTS
    provincia, nuts_code = _provincia_y_nuts(entry, project_xp)

    # Duración del contrato
    pp = f"{project_xp}/cac:PlannedPeriod"
    duracion_valor = _float(entry, f"{pp}/cbc:DurationMeasure")
    unit_attr = entry.xpath(f"{pp}/cbc:DurationMeasure/@unitCode", namespaces=NS)
    duracion_unidad = unit_attr[0] if unit_attr else None
    fecha_inicio = to_iso_date(_text(entry, f"{pp}/cbc:StartDate"))
    fecha_fin = to_iso_date(_text(entry, f"{pp}/cbc:EndDate"))
    fecha_limite = _tender_deadline(entry, f"{cfs}/cac:TenderingProcess")
    procedimiento, tramitacion = _tendering_process_codes(entry, f"{cfs}/cac:TenderingProcess")
    sistema_contratacion = _sistema_contratacion(entry, f"{cfs}/cac:TenderingProcess")
    max_lotes_oferta, max_lotes_adjudicacion = _limite_de_lotes(
        entry, f"{cfs}/cac:TenderingProcess"
    )
    peso_precio_pct = parse_peso_precio(entry)
    prorroga = _text(
        entry,
        f"{project_xp}/cac:ContractExtension/cac:OptionValidityPeriod/cbc:Description",
    )

    fecha_pub = _fecha_publicacion(entry, cfs, fecha_upd)

    return Licitacion(
        id_externo=id_externo,
        titulo=titulo or "(sin título)",
        descripcion=summary,
        organo_contratacion=organo_codice or s.get("organo_contratacion"),
        organo_dir3=organo_dir3,
        organo_ref_fuente=organo_ref_fuente,
        importe=importe if importe is not None else s.get("importe"),
        importe_base_sin_iva=importes.base_sin_iva,
        importe_con_iva=importes.con_iva,
        valor_estimado=importes.valor_estimado,
        importe_tipo=importes.tipo,
        moneda=moneda or s.get("moneda") or "EUR",
        cpv=cpv,
        tipo_contrato=tipo,
        estado=estado_codice or s.get("estado"),
        fecha_publicacion=fecha_pub,
        fecha_limite=fecha_limite,
        fecha_actualizacion_fuente=fecha_upd,
        url=url,
        raw_keywords=raw_keywords,
        provincia=provincia,
        nuts_code=nuts_code,
        ccaa=nuts_to_ccaa(nuts_code),
        duracion_valor=duracion_valor,
        duracion_unidad=duracion_unidad,
        fecha_inicio=fecha_inicio,
        fecha_fin=fecha_fin,
        prorroga_descripcion=prorroga,
        tecnologia=tecnologia,
        procedimiento=procedimiento,
        tramitacion=tramitacion,
        peso_precio_pct=peso_precio_pct,
        tipos_anuncio=_tipos_anuncio(entry, cfs),
        sistema_contratacion=sistema_contratacion,
        max_lotes_oferta=max_lotes_oferta,
        max_lotes_adjudicacion=max_lotes_adjudicacion,
        fondos_codigos=en_csv(
            entry.xpath(f"{cfs}/cac:TenderingTerms/cbc:FundingProgramCode/text()", namespaces=NS)
        ),
        fondos_programa=_text(entry, f"{cfs}/cac:TenderingTerms/cbc:FundingProgram"),
        subcontratacion=_subcontratacion(entry, cfs),
        condiciones=_condiciones_o_none(entry),
        contacto=_contacto(entry, cfs),
    )


def parse_entry(entry: etree._Element) -> Licitacion | None:
    """Convierte una <entry> ATOM en una Licitacion (si es de tecnología enterprise)."""
    lic = _parse_entry_base(entry, aplicar_filtro=True)
    if lic is not None:
        _registrar_metricas_parser(lic)
    return lic


def parse_entry_unfiltered(entry: etree._Element) -> Licitacion | None:
    """Como parse_entry pero sin aplicar el filtro de tecnología.

    Útil para extraer licitaciones negativas (no-TI) para entrenamiento ML.
    Devuelve None solo si no hay id_externo válido.
    raw_keywords se deja vacío (NULL semántico) para que el clasificador las
    trate como ejemplos negativos.
    """
    return _parse_entry_base(entry, aplicar_filtro=False)
