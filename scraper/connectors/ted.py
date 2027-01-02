"""Conector TED — Search API v3 (contratos UE sobre umbrales armonizados).

API pública sin autenticación: ``POST https://api.ted.europa.eu/v3/notices/search``
con sintaxis de expert query. Filtra por país de ejecución España y familias
CPV configurables (por defecto el universo de ingesta, ``CPV_PREFIXES_UNIVERSO``:
48 software, 72 servicios TI y 32 telecomunicaciones).

Mapeo eForms → modelo canónico:
- ``id_externo`` = ``ted:{publication-number}`` (namespacing ADR-009).
- ``titulo`` = BT-21 (``title-proc``), el título que publicó el comprador, y
  no el ``notice-title`` que compone TED. Ver ``_titulo``.
- Campos multilingües (title-proc, buyer-name…): preferencia spa → eng →
  primer idioma disponible.
- ``notice-type``: cn-* (convocatoria) → estado PUB; can-* (adjudicación/
  resultado) → RES, con Adjudicacion si trae winner-name; pin-* → PRE.
- ``place-of-performance``: primer código NUTS provincial → ccaa vía
  shared.geo.
- ``url``: enlace de acceso a los pliegos del comprador (BT-15/BT-615) cuando
  lleva a algún sitio concreto; si no, el PDF del anuncio en TED.

Dedupe: casi todo lo que publica TED es un contrato que el comprador ya publicó
en PLACSP o PSCP. El conector no puede saberlo al parsear, pero sí recoge lo que
el aviso dice del expediente original —BT-22 y el ``idEvl`` del deeplink de
PLACSP— y lo expone con ``referencias_cruzadas()``; el runner se lo pasa a
``services.dedupe.detect_duplicados_por_referencia`` tras persistir el lote.
Esas referencias no se guardan: las convocatorias vigentes que siguen sin
pareja pasada su ventana se releen en la API cada pasada
(``TedConnector.reemparejar_vigentes``), para emparejarlas en cuanto llegue su
expediente.

Condiciones: la API no da los criterios con su peso, la solvencia por lote ni
la garantía. Salen del XML del aviso, que se lee del paquete diario con la
pasada cerrada (``TedConnector.leer_condiciones``).

Cursor: ``last_seen_updated`` guarda el máximo ``publication-date`` visto, pero
cada run consulta desde ``watermark - _OVERLAP_DAYS``. Sin ese solapamiento, lo
que TED añada al índice con fecha anterior al watermark no se vuelve a
consultar nunca. Ver ``_OVERLAP_DAYS``.

Uso directo (backfill o cron):
    python -m scraper.connectors.ted                 # incremental desde cursor
    python -m scraper.connectors.ted --desde 20250101 --cpv 48,72,32
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import IO, TYPE_CHECKING, TypedDict, cast
from urllib.parse import urlparse

import requests

from config import CPV_PREFIXES_UNIVERSO
from config.keywords import etiquetas_con_senal_firme
from db.repositories.modificaciones import ModificacionContrato
from db.repositories.resultados import ResultadoSinAdjudicar
from db.upsert import Adjudicacion, ContactoOrgano, Licitacion
from observability import get_logger
from scraper.connectors.base import ParsedTender, RawNotice
from scraper.filters import matches_technology
from scraper.puerta_tecnologica import es_de_otro_sector, tiene_cpv_ti
from scraper.reglas_guardadas import se_queda
from scraper.resilience import pedir_con_reintentos
from services.dedupe import DedupeResult, ReferenciaCruzada, id_evl_de_url
from services.tecnologias_diccionario import sin_automaticos
from shared.dates import to_iso_date
from shared.dto import MotivoSinAdjudicar
from shared.fondos_ue import CON_FONDOS_UE, SIN_FONDOS_UE, en_csv
from shared.geo import nuts_to_ccaa
from shared.numeric import entero_publicado, numero_publicado
from shared.sistema_contratacion import SistemaContratacion
from shared.texto import sin_controles

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    from db.upsert import CondicionesDeAviso
    from scraper.connectors.base import ConnectorRunResult
    from scraper.documentos_plataforma import ResumenDocumentos

log = get_logger(__name__)

SOURCE_ID = "ted"
_API_URL = "https://api.ted.europa.eu/v3/notices/search"
_PAGE_SIZE = 100
_TIMEOUT = 60
_PAGE_PAUSE_S = 0.5  # cortesía con la API pública

# Días que se re-consultan POR DETRÁS del watermark en cada run.
#
# El fallo que corrige: el cursor guarda el MÁXIMO `publication-date` visto y
# la query era `publication-date >= watermark` sin restar nada, así que el
# único día que se volvía a mirar era el propio watermark, y solo mientras no
# avanzase. En cuanto entraba un aviso del día D+1 el watermark saltaba y
# cualquier aviso del día D que TED publicase en el índice más tarde dejaba de
# consultarse PARA SIEMPRE. Con el cron cada 4 h
# (.github/workflows/scrape-daily.yml) ese salto ocurre a las pocas horas.
# Síntoma (2026-08-16): la ventana `>= 2026-06-10` tenía 1.307 filas en BD y un
# backfill manual sobre la misma ventana insertó 362 nuevas (22 %).
#
# Lo que SÍ está medido contra la API (2026-08-16, ventana ESP + CPV 48/72
# desde el 2026-06-10, 1.674 avisos): los `publication-number` se asignan de
# forma estrictamente creciente por fecha de publicación y sin huecos — la
# banda de cada día acaba justo donde empieza la del siguiente (densidad 100 %,
# 25 días comprobados). Es decir, el índice CONVERGE a completo: re-consultar
# un día ya cerrado devuelve todo lo suyo. Eso es lo que hace correcto un
# solapamiento fijo, sea cual sea el retraso exacto de indexación.
#
# Lo que NO se pudo medir en una sola sesión es ese retraso: haría falta
# comparar dos fotos de la API separadas por días, o `created_at` vs
# `fecha_publicacion` en producción. Por eso `fetch` emite `en_solapamiento` en
# `ted_fetch_done`: cuántos avisos vienen por detrás del watermark anterior, o
# sea el conjunto que la estrategia vieja no podía ver. Si en régimen normal es
# >0 de forma sostenida, la fuga queda confirmada con datos de producción.
#
# 14 días es holgado frente a cualquier retraso plausible y sigue siendo
# barato: ~35,6 avisos/día de media en esta ventana ≈ 500 avisos ≈ 5 páginas
# por run, y el upsert es idempotente (AGENTS.md §3, invariante 2), así que
# re-ingerir lo ya visto no duplica nada.
_OVERLAP_DAYS = 14

_FIELDS = [
    "publication-number",
    "notice-title",
    # BT-21: el título del procedimiento. Ver _titulo.
    "title-proc",
    # BT-22: el expediente en la plataforma del comprador. Ver referencias_cruzadas.
    "internal-identifier-proc",
    # BT-22 del lote: hay avisos que solo lo publican ahí. Ver _expediente.
    "internal-identifier-lot",
    # BT-04: en lo que envía la plataforma catalana, el UUID de su ficha. Ver _procedimiento.
    "procedure-identifier",
    "description-proc",
    "buyer-name",
    "classification-cpv",
    "publication-date",
    "deadline-receipt-tender-date-lot",
    # BT-1311: el plazo para pedir participar, el único de un restringido o un SDA.
    "deadline-receipt-request-date-lot",
    "notice-type",
    # BT-105. Ver _sistema_y_marco.
    "procedure-type",
    "links",
    # BT-15 / BT-615: dónde publica el comprador los pliegos. Ver _documents_url.
    "document-url-lot",
    "document-restricted-url-lot",
    "estimated-value-proc",
    # BT-27 del lote: hay avisos que solo lo dan ahí. Ver `parse`.
    "estimated-value-lot",
    "result-value-notice",
    # BT-142, su lote y BT-144: qué lotes se cierran sin ganador y por qué. Ver
    # _sin_adjudicar_de_aviso.
    "winner-selection-status",
    "BT-13713-LotResult",
    "non-award-justification",
    "winner-name",
    # BT-501: el identificador fiscal de cada adjudicatario. Ver _adjudicatarios.
    "winner-identifier",
    # Delatan al comprador que se publica como ganador. Ver _gana_el_comprador.
    "buyer-identifier",
    "buyer-email",
    "winner-email",
    "organisation-tel-buyer",
    "place-of-performance",
    "contract-nature",
    # BT-31 y BT-33: a cuántos lotes puede presentarse una empresa y cuántos llevarse.
    "lots-max-allowed-proc",
    "lots-max-awarded-proc",
    # BT-60, BT-7220 y BT-6140: si hay fondos europeos, de qué programa y qué ayuda.
    "eu-fund-lot",
    "eu-funds-programme-lot",
    "eu-funds-details-lot",
    # BT-765 / BT-766: acuerdo marco y sistema dinámico; BT-768 y OPT-100: el
    # contrato se adjudica dentro de un marco, y cuál. Ver _sistema_y_marco.
    "framework-agreement-lot",
    "dps-usage-lot",
    "contract-framework-agreement",
    "framework-notice-id",
    # BT-36, BT-536 y BT-537: duración, inicio y fin. Ver _vigencia.
    "duration-period-value-lot",
    "duration-period-unit-lot",
    "contract-duration-start-date-lot",
    "contract-duration-end-date-lot",
    # BG-791, la modificación de un ``can-modif``: motivo (BT-200 código y
    # BT-201 texto), qué cambia (BT-202) y el aviso que modifica (BT-1501).
    # Ver `_modificacion`.
    "BT-200-Contract",
    "BT-201-Contract",
    "BT-202-Contract",
    "modification-previous-notice-identifier",
    # BT-720 y el UUID del aviso: el valor que publica y lo que el BT-1501 de
    # la modificación siguiente cita. Ver `_modificacion`.
    "BT-720-Tender",
    "notice-identifier",
]

#: ``notice-type`` del aviso de modificación (art. 207.3 LCSP; eForms 38-40).
_NOTICE_MODIFICACION = "can-modif"

#: Tope por petición y por pasada de ``reemparejar_vigentes``: corre dentro del
#: step de 10 minutos de ``scrape-daily.yml`` y lo que no pida lo pide la siguiente.
_TIMEOUT_REFERENCIAS_S = 20
_PRESUPUESTO_REEMPAREJO_S = 60.0
#: El máximo que admite la API. Un lote de ``_PAGE_SIZE`` procedimientos ronda los 120
#: anuncios, y el que más tiene son cinco (2026-12-30).
_MAX_AVISOS_POR_PETICION = 250

#: Tope de ``leer_condiciones``. La primera pasada baja unos 28 paquetes a 2-4 s
#: cada uno; después, el del día. Se mira entre paquetes, no dentro de uno.
_PRESUPUESTO_CONDICIONES_S = 120.0

#: Lo que ``reemparejar_vigentes`` relee de cada aviso: sus referencias al expediente.
_FIELDS_REFERENCIAS = [
    "publication-number",
    "internal-identifier-proc",
    "internal-identifier-lot",
    "procedure-identifier",
    "document-url-lot",
    "document-restricted-url-lot",
]

#: Lo que ``pliegos_en_origen`` relee de cada aviso: el expediente (BT-22) y los
#: enlaces al portal del comprador (BT-15, BT-615 y su perfil).
_CAMPOS_URL_ORIGEN = ("document-url-lot", "document-restricted-url-lot", "buyer-profile")
_FIELDS_ORIGEN = [
    "publication-number",
    "internal-identifier-proc",
    "internal-identifier-lot",
    *_CAMPOS_URL_ORIGEN,
]

# notice-type eForms → estado canónico (códigos PLACSP)
_ESTADO_MAP = {
    "pin": "PRE",  # prior information notice
    "cn": "PUB",  # contract notice
    "can": "RES",  # contract award notice (incl. can-modif)
}


def _cursor_date(value: object) -> date | None:
    """Interpreta ``last_seen_updated`` como ``date``.

    Tolera todo lo que puede haber quedado guardado en ``ingestion_cursors``:
    ISO (``2026-08-14``), timestamp (``2026-08-14 00:00:00+00:00``),
    ``date``/``datetime`` devueltos por psycopg, o el formato compacto que
    escribe ``--desde`` (``20260814``). Devuelve None si no hay forma de
    leerlo: caer al lookback por defecto es preferible a tumbar el run entero
    por un cursor corrupto.
    """
    if value is None:
        return None
    # datetime antes que date: datetime es subclase de date.
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for candidato, fmt in ((text[:10], "%Y-%m-%d"), (text[:8], "%Y%m%d")):
        try:
            return datetime.strptime(candidato, fmt).date()
        except ValueError:
            continue
    log.warning("ted_cursor_ilegible", valor=text[:32])
    return None


def _first_lang(value: object) -> str | None:
    """Extrae el texto de un campo multilingüe eForms (spa → eng → primero)."""
    if value is None:
        return None
    if isinstance(value, str):
        return sin_controles(value)
    if isinstance(value, list):
        return sin_controles(str(value[0])) if value else None
    if isinstance(value, dict):
        for lang in ("spa", "eng"):
            if lang in value:
                return _first_lang(value[lang])
        for v in value.values():
            return _first_lang(v)
    return None


#: Separador de los tramos del ``notice-title``: «España \u2013 {CPV} \u2013 {BT-21}». Es
#: un guion largo (U+2013) entre espacios; el corto aparece dentro de títulos
#: reales («Servicio de X - Lote 1») y cortar por él mutilaría el título.
_SEPARADOR_NOTICE_TITLE = " \u2013 "


def _titulo(notice: Mapping[str, object], natural_id: str) -> str:
    """Título del procedimiento (BT-21), sin el prefijo que TED le pone delante.

    ``notice-title`` no es un campo del comprador: lo compone TED como
    «España \u2013 {etiqueta del CPV} \u2013 {BT-21}». Medido el 2026-09-24 sobre 300
    avisos (ESP, CPV 48/72): prefijo en el 100 %, y el tercer tramo es BT-21
    byte a byte. Guardarlo entero tenía dos efectos:

    - la fila TED no podía colapsar nunca con la de PLACSP o PSCP del mismo
      contrato —la clave canónica compara el título—, así que la superficie
      pública servía los dos;
    - la etiqueta del CPV entraba en el filtro de tecnología: la de 72000000
      dice «desarrollo de software», y 52 de esos 300 avisos (17 %) salían
      etiquetados ``DESARROLLO`` solo por ella.

    ``title-proc`` venía en todos los avisos medidos; si faltara, se recorta el
    prefijo del ``notice-title``, y solo si tampoco se reconoce se guarda tal
    cual.
    """
    propio = (_first_lang(notice.get("title-proc")) or "").strip()
    if propio:
        return propio
    compuesto = (_first_lang(notice.get("notice-title")) or "").strip()
    tramos = compuesto.split(_SEPARADOR_NOTICE_TITLE, 2)
    if len(tramos) == 3 and tramos[2].strip():
        return tramos[2].strip()
    return compuesto or f"TED {natural_id}"


def _expediente(notice: dict[str, object]) -> str | None:
    """BT-22 limpio, o ``None``. La API lo sirve como cadena o como lista.

    Primero el del procedimiento. Hay avisos que solo lo publican en el lote
    (``ProcurementProjectLot/ProcurementProject/cbc:ID[@schemeName="InternalID"]``:
    el 752237-2026 de Radio Televisión Madrid, 2026-11-05); sin él la TED se
    quedaba sin referencia y no se emparejaba con su expediente. El del lote se
    toma solo si todos los lotes traen el mismo: con varios distintos no hay un
    expediente del procedimiento que elegir.
    """
    for campo in ("internal-identifier-proc", "internal-identifier-lot"):
        valor = notice.get(campo)
        valores = [valor] if isinstance(valor, str) else valor
        if not isinstance(valores, list):
            continue
        limpios = {v.strip() for v in valores if isinstance(v, str) and v.strip()}
        if len(limpios) == 1:
            return limpios.pop()
        if limpios:
            return None
    return None


def _id_evl(notice: dict[str, object]) -> str | None:
    """``idEvl`` del primer deeplink de PLACSP entre los enlaces de pliegos del aviso.

    Se mira en todos los candidatos de BT-15/BT-615 y no solo en el que acaba
    en ``url``: aunque hoy ``_documents_url`` prefiere el deeplink, el
    emparejamiento no debe depender de esa preferencia de presentación.
    """
    for campo in ("document-url-lot", "document-restricted-url-lot"):
        valor = notice.get(campo)
        candidatos = [valor] if isinstance(valor, str) else valor
        if not isinstance(candidatos, list):
            continue
        for candidato in candidatos:
            if isinstance(candidato, str) and (evl := id_evl_de_url(candidato)):
                return evl
    return None


def _procedimiento(notice: Mapping[str, object]) -> str | None:
    """BT-04 en minúsculas, o ``None``. La API lo sirve como cadena (o lista de una).

    Lo genera quien envía el aviso al DOUE. Cuando es la plataforma catalana,
    es el UUID de su ficha (``contractaciopublica.cat/…/detall-publicacio/<uuid>/``):
    los avisos de la Agència de Ciberseguretat 559302-2026 y 621898-2026 no traen
    BT-22 ni deeplink, pero sí ``df345a38-…``, la ficha de su fila PSCP (2026-11-07).
    """
    valor = notice.get("procedure-identifier")
    valores = [valor] if isinstance(valor, str) else valor
    if not isinstance(valores, list):
        return None
    limpios = {v.strip().lower() for v in valores if isinstance(v, str) and v.strip()}
    return limpios.pop() if len(limpios) == 1 else None


def _first_date(value: object) -> str | None:
    """Normaliza fechas eForms ('2026-06-01+02:00' o lista) a YYYY-MM-DD."""
    if isinstance(value, list):
        value = value[0] if value else None
    return to_iso_date(value) if isinstance(value, str) else None


def _to_float(value: object) -> float | None:
    if isinstance(value, list):
        value = value[0] if value else None
    return numero_publicado(value) if isinstance(value, (str, int, float)) else None


def _suma(value: object) -> float | None:
    """Suma de un campo por lote (la API lo sirve como lista), o ``None``.

    Si algún valor no se lee, ``None``: una suma parcial daría por bueno un
    importe menor que el real.
    """
    valores = value if isinstance(value, list) else [value]
    numeros = [_to_float(v) for v in valores if v is not None]
    if not numeros or any(v is None for v in numeros):
        return None
    return numero_publicado(sum(v for v in numeros if v is not None))


def _valores(value: object) -> list[str]:
    """Un campo por lote (cadena, booleano o lista de ellos) como textos en minúscula."""
    lista = value if isinstance(value, list) else [value]
    return [str(v).strip().lower() for v in lista if v is not None and str(v).strip()]


def _unico(value: object) -> str | None:
    """El valor de un campo por lote si todos los lotes dicen lo mismo; si no, ``None``."""
    distintos = set(_valores(value))
    return distintos.pop() if len(distintos) == 1 else None


#: ``framework-notice-id`` (OPT-100) en su forma de número de publicación,
#: ``649072-2024``: la de ``id_externo`` de un aviso. La otra forma, el UUID
#: del aviso con su versión (``9ddd55cd-…-01``), hay que traducirla antes.
_NUMERO_PUBLICACION = re.compile(r"\d{1,8}-\d{4}")


def _sistema_y_marco(
    notice: Mapping[str, object],
    tipo_aviso: str,
    numeros_de_avisos: Mapping[str, str] | None = None,
) -> tuple[SistemaContratacion | None, str | None]:
    """``(sistema de contratación, id_externo del marco)`` de un aviso eForms.

    Nombres de campo y valores comprobados contra la API el 2026-11-10:

    - ``contract-framework-agreement`` (BT-768) o ``framework-notice-id``
      (OPT-100) dicen que el contrato se adjudica dentro de un acuerdo marco;
      el segundo, cuál (257 de las 259 adjudicaciones basadas, 12 meses de
      ESP con CPV 48, 72 y 32). Se mira antes que BT-765, porque el aviso del
      basado repite el ``fa-*`` de su marco.
    - ``framework-agreement-lot`` (BT-765) distinto de ``none``: el aviso
      establece el marco, o es su adjudicación.
    - ``dps-usage-lot`` (BT-766) distinto de ``none`` en una convocatoria:
      establece el sistema dinámico. En una adjudicación no hay campo que
      diga si es la del sistema o la de un contrato específico, y queda sin
      dato (66 avisos). Igual en una convocatoria abierta (``procedure-type``,
      BT-105): de las cuatro miradas el 2027-01-02, dos eran contratos
      específicos y las otras dos sí establecían el sistema.

    Los dos campos presentes y a ``none`` es «ninguno»; sin ellos, sin dato.

    El 23 % de los ``framework-notice-id`` va como UUID del aviso con su
    versión y no como número de publicación. *numeros_de_avisos*
    (``{uuid: publication-number}``, lo que ``TedConnector.fetch`` resolvió
    contra la API) lo traduce; un UUID que no esté ahí deja el marco sin enlace.
    """
    referencias = _valores(notice.get("framework-notice-id"))
    if referencias or "true" in _valores(notice.get("contract-framework-agreement")):
        numero = _unico(referencias)
        if numero is not None and (uuid := _UUID_CON_VERSION.fullmatch(numero)):
            numero = (numeros_de_avisos or {}).get(uuid.group(1))
        if numero is None or not _NUMERO_PUBLICACION.fullmatch(numero):
            return "basado_marco", None
        # El XML de eForms rellena el número con ceros (``00649072-2024``);
        # el ``publication-number`` del que sale ``id_externo`` no los lleva.
        return "basado_marco", f"{SOURCE_ID}:{numero.lstrip('0')}"
    marco = set(_valores(notice.get("framework-agreement-lot")))
    sda = set(_valores(notice.get("dps-usage-lot")))
    if marco - {"none"}:
        return "marco", None
    if sda - {"none"}:
        establece = tipo_aviso.startswith("cn") and notice.get("procedure-type") != "open"
        return ("sda" if establece else None), None
    return ("ninguno" if marco and sda else None), None


_UNIDAD_DURACION = {"year": "ANN", "month": "MON", "day": "DAY"}


class _Vigencia(TypedDict):
    """Las cuatro columnas de ``Licitacion`` que dicen hasta cuándo dura el contrato."""

    duracion_valor: float | None
    duracion_unidad: str | None
    fecha_inicio: str | None
    fecha_fin: str | None


def _vigencia(notice: Mapping[str, object]) -> _Vigencia:
    """Duración, inicio y fin (BT-36, BT-536, BT-537) en las columnas de ``Licitacion``.

    Vienen por lote: solo se guardan si todos los lotes coinciden, porque la
    fila es el aviso entero y una fecha de un lote no es la de los demás.
    """
    valor = _to_float(_unico(notice.get("duration-period-value-lot")))
    unidad = _UNIDAD_DURACION.get(_unico(notice.get("duration-period-unit-lot")) or "")
    return {
        "duracion_valor": valor if unidad else None,
        "duracion_unidad": unidad if valor is not None else None,
        "fecha_inicio": _first_date(_unico(notice.get("contract-duration-start-date-lot"))),
        "fecha_fin": _first_date(_unico(notice.get("contract-duration-end-date-lot"))),
    }


#: ``eu-fund-lot`` (BT-60) → código de ``FundingProgramCode``.
_FONDOS_UE = {"eu-funds": CON_FONDOS_UE, "no-eu-funds": SIN_FONDOS_UE}
#: Los programas de la lista ``eu-programme`` de eForms que CODICE también nombra.
_PROGRAMA_UE = {
    "erdf": "FEDER",
    "erdf_2021": "FEDER",
    "esf": "FSE",
    "esf_plus": "FSE+",
    "eafrd": "FEADER",
    "eafrd2020": "FEADER",
    "eafrd_2021": "FEADER",
    "emff2020": "FEMP",
    "emff_2021": "FEMP",
    "emfaf": "FEMP",
    "rrf": "PRTR",
    "react_eu": "REU",
}


def _fondos(notice: Mapping[str, object]) -> tuple[str | None, str | None]:
    """``(códigos CODICE, texto)`` de los fondos europeos de todos los lotes.

    Un programa que CODICE no nombra (``SPACE``) se queda como texto, con su código.
    """
    programas = _valores(notice.get("eu-funds-programme-lot"))
    codigos = [_FONDOS_UE[v] for v in _valores(notice.get("eu-fund-lot")) if v in _FONDOS_UE]
    codigos += [_PROGRAMA_UE[p] for p in programas if p in _PROGRAMA_UE]
    demas = sorted({p.upper() for p in programas if p not in _PROGRAMA_UE})
    texto = _first_lang(notice.get("eu-funds-details-lot")) or ", ".join(demas)
    return en_csv(codigos), texto or None


def _contacto(notice: Mapping[str, object]) -> ContactoOrgano:
    """El correo y el teléfono del comprador; con varios, los del primero."""
    correos = _valores(notice.get("buyer-email"))
    telefonos = _valores(notice.get("organisation-tel-buyer"))
    return ContactoOrgano(
        email=correos[0] if correos else None,
        # Las dos listas no dicen de quién es cada uno: solo casan si son igual de largas.
        telefono=telefonos[0] if telefonos and len(telefonos) == len(correos) else None,
    )


def _adjudicatarios(notice: Mapping[str, object]) -> list[tuple[str, str | None]]:
    """``(nombre, identificador)`` de cada adjudicatario del aviso, sin repetir.

    ``winner-name`` trae uno por contrato adjudicado: en la adjudicación de un
    acuerdo marco son todos sus admitidos (diecinueve en el 649072-2024).
    ``winner-identifier`` (BT-501) solo se atribuye si viene uno por nombre:
    un NIF cruzado con otra empresa es peor que ninguno.
    """
    crudo = notice.get("winner-name")
    if isinstance(crudo, dict):
        crudo = next((crudo[lang] for lang in ("spa", "eng") if lang in crudo), None) or next(
            iter(crudo.values()), None
        )
    lista = crudo if isinstance(crudo, list) else [crudo]
    nombres = [sin_controles(str(n)).strip() for n in lista if n]
    identificadores = notice.get("winner-identifier")
    nifs: list[object] = (
        identificadores
        if isinstance(identificadores, list) and len(identificadores) == len(nombres)
        else [None] * len(nombres)
    )
    vistos: dict[str, str | None] = {}
    for nombre, nif in zip(nombres, nifs, strict=True):
        if nombre and nombre not in vistos:
            vistos[nombre] = str(nif).strip() or None if nif is not None else None
    return list(vistos.items())


def _gana_el_comprador(notice: Mapping[str, object]) -> bool:
    """¿La organización ganadora que publica el aviso es el propio comprador?

    Naturgy pone de ganador a uno de sus departamentos («Corporación») con su
    identificador y su correo; el proveedor no aparece en el aviso. Hacen falta
    un solo ganador (con varios no se sabe de cuál es cada identificador), las
    dos coincidencias y que el identificador no lleve cifras: EJIE y otros
    compradores vascos copian su NIF a un proveedor real, y hay quien copia
    también el correo. Medido el 2026-12-28 sobre los 12.004 avisos ESP/TI con
    ganador desde 2024: lo cumplen 77, todos de Naturgy.
    """
    ganador = set(_valores(notice.get("winner-identifier")))
    correos = set(_valores(notice.get("winner-email")))
    return (
        len(_adjudicatarios(notice)) == 1
        and bool(ganador and correos)
        and ganador <= set(_valores(notice.get("buyer-identifier")))
        and correos <= set(_valores(notice.get("buyer-email")))
        and not any(c.isdigit() for identificador in ganador for c in identificador)
    )


def _valor_del_resultado(notice: Mapping[str, object]) -> float | None:
    """BT-161, salvo que sea el número de expediente escrito en su casilla.

    El 507259-2026 se titula «WS3083263506» y declara 3.083.263.506 €. Es el
    único de los avisos ESP/TI desde 2024 cuyo valor, de siete cifras o más,
    está entero en su título (2026-12-28).
    """
    valor = _to_float(notice.get("result-value-notice"))
    # shortcut: un importe real escrito en el título también se descarta, subirlo si aparece uno.
    if valor is not None and f"{valor:.0f}" in re.findall(r"\d{7,}", _titulo(notice, "")):
        return None
    return valor


def _nuts_provincial(value: object) -> str | None:
    """Primer código NUTS por debajo de país (p. ej. ES703); ignora 'ESP'."""
    if not isinstance(value, list):
        value = [value] if value else []
    for code in value:
        if isinstance(code, str) and len(code) > 3 and code.upper().startswith("ES"):
            return code.upper()
    return None


def _usable_url(value: str) -> str | None:
    """Normaliza una URL de BT-15/BT-615 y descarta las que no llevan a nada.

    Sobre una muestra de 300 anuncios españoles (CPV 48/72), 8 de las 83 URLs
    distintas eran la raíz de la plataforma (``https://www.contratacion.euskadi.eus``,
    ``https://portalcontratacion.navarra.es/es/``): no acercan al pliego y son
    peores que el PDF del anuncio, que al menos describe el expediente. El
    filtro exige query string o dos segmentos de ruta. Algunos valores llegan
    sin esquema (``www.contractaciopublica.cat``).
    """
    url = value.strip()
    if not url:
        return None
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    parsed = urlparse(url)
    if not parsed.netloc:
        return None
    segments = [segment for segment in parsed.path.split("/") if segment]
    if not parsed.query and len(segments) < 2:
        return None
    return url


def _urls_de(notice: Mapping[str, object], campos: Iterable[str]) -> list[str]:
    """Los enlaces de *campos*, que la API sirve como cadena o como lista de ellas."""
    urls: list[str] = []
    for campo in campos:
        valor = notice.get(campo)
        if isinstance(valor, str):
            urls.append(valor)
        elif isinstance(valor, list):
            urls.extend(v for v in valor if isinstance(v, str))
    return urls


def _documents_url(notice: dict[str, object]) -> str | None:
    """Enlace de acceso a los pliegos publicado por el comprador (BT-15; BT-615
    cuando el acceso es restringido).

    Es una página de la plataforma del comprador, no el adjunto en sí: TED
    nunca publica ficheros de pliego. Solo la traen las convocatorias
    (``cn-*``) — las adjudicaciones no publican pliegos y caen al PDF del
    anuncio. Cuando hay varias (una por lote), gana el deeplink de PLACSP: es
    el único que lleva al expediente concreto en vez de al perfil del
    contratante.
    """
    mejor: str | None = None
    for candidato in _urls_de(notice, ("document-url-lot", "document-restricted-url-lot")):
        url = _usable_url(candidato)
        if url is None:
            continue
        if "idevl=" in url.lower():
            return url
        mejor = mejor or url
    return mejor


def _modificacion(notice: Mapping[str, object], natural_id: str) -> ModificacionContrato:
    """La modificación que publica un aviso ``can-modif``, sin expediente todavía.

    Guarda lo que permite enlazarla después (el aviso que modifica, BT-1501,
    que es su número o su UUID con versión; el suyo propio,
    ``notice-identifier``, por si otra modificación lo cita; el expediente,
    BT-22; el procedimiento, BT-04; el ``idEvl`` de sus enlaces a pliegos, y el
    órgano) y lo que la explica: el motivo (BT-200 código, BT-201 texto) y la
    descripción (BT-202). ``url`` es el aviso, no los pliegos: es lo que la
    ficha enlaza como «Ver el aviso».

    BT-720 va a ``importe_aviso`` con base ``desconocido``: en los avisos de
    España es unas veces el valor tras la modificación y otras una copia del
    valor del original (260 de 262 pares lo repiten, medido el 2026-11-10), y
    la base de IVA varía. No es el importe final ni el de la modificación.
    """
    links = notice.get("links")
    pdf = links.get("pdf") if isinstance(links, dict) else None
    anuncio_url = pdf.get("SPA") if isinstance(pdf, dict) else None
    originales = {
        _sin_ceros(v) for v in _valores(notice.get("modification-previous-notice-identifier"))
    }
    valor = _unico(notice.get("BT-720-Tender"))
    importe_aviso = _to_float(valor) if valor is not None else None
    return ModificacionContrato(
        clave=f"{SOURCE_ID}:{natural_id}",
        fuente=SOURCE_ID,
        fecha_publicacion=_first_date(notice.get("publication-date")),
        motivo_codigo=_unico(notice.get("BT-200-Contract")),
        motivo=_first_lang(notice.get("BT-201-Contract")),
        descripcion=_first_lang(notice.get("BT-202-Contract")),
        importe_aviso=importe_aviso,
        importe_aviso_base="desconocido" if importe_aviso is not None else None,
        identificador_aviso=_unico(notice.get("notice-identifier")),
        # Un aviso puede modificar varios contratos de distintos avisos: con
        # más de un original no hay uno con el que enlazar por esta vía.
        aviso_original=originales.pop() if len(originales) == 1 else None,
        expediente_ref=_expediente(dict(notice)),
        procedimiento_ref=_procedimiento(notice),
        id_evl=_id_evl(dict(notice)),
        organo=_first_lang(notice.get("buyer-name")),
        url=anuncio_url or f"https://ted.europa.eu/es/notice/{natural_id}/pdf",
    )


def _sin_ceros(aviso: str) -> str:
    """``00023108-2025`` → ``23108-2025``: el XML guarda ceros que la API y ``id_externo`` no."""
    if _NUMERO_PUBLICACION.fullmatch(aviso):
        numero, _, anio = aviso.partition("-")
        return f"{numero.lstrip('0') or '0'}-{anio}"
    return aviso


def _url_de_aviso(notice: dict[str, object]) -> str | None:
    """Enlace del comprador a los pliegos o, si falta, PDF/XML del anuncio en TED.

    El enlace del comprador manda sobre el PDF del anuncio: es el que lleva a
    los adjuntos. No se pierde nada al desplazarlo — el PDF se reconstruye desde
    el id (ted:{pub} → ted.europa.eu/es/notice/{pub}/pdf).
    """
    links = notice.get("links")
    anuncio_url: str | None = None
    if isinstance(links, dict):
        pdf = links.get("pdf")
        xml = links.get("xml")
        anuncio_raw = (pdf.get("SPA") if isinstance(pdf, dict) else None) or (
            xml.get("MUL") if isinstance(xml, dict) else None
        )
        anuncio_url = str(anuncio_raw) if anuncio_raw else None
    return _documents_url(notice) or anuncio_url


def _importes_de_aviso(
    notice: Mapping[str, object],
) -> tuple[float | None, float | None, str | None]:
    """``(importe, valor_estimado, importe_tipo)`` de un aviso eForms (ADR-032, D21).

    En eForms el valor estimado (BT-27) se publica **sin IVA** por definición,
    así que es ``sin_iva`` — pero es valor estimado, no presupuesto base: va a
    ``valor_estimado`` y ``importe_base_sin_iva`` queda vacío, para que bajas y
    pricing no lo comparen contra lo adjudicado. Hay avisos que solo lo dan por
    lote (99 de 1.494 avisos ESP/TI desde el 2026-07, medido el 2026-11-07): el
    del procedimiento es la suma de los lotes.

    Sin valor estimado, el importe cae al valor de los contratos adjudicados
    (BT-161), también sin IVA: de 1.117 avisos TED con su duplicado PLACSP
    adjudicado, 1.021 coincidían con el adjudicado sin IVA de PLACSP y 1 con él
    más el 21 %. Va como ``sin_iva`` y tampoco a ``importe_base_sin_iva``: lo
    adjudicado no es un presupuesto.
    """
    valor_estimado = _to_float(notice.get("estimated-value-proc")) or _suma(
        notice.get("estimated-value-lot")
    )
    importe = valor_estimado or _valor_del_resultado(notice)
    importe_tipo = "sin_iva" if importe is not None else None
    return importe, valor_estimado or None, importe_tipo


def _etiquetas_tecnologia(
    titulo: str, descripcion: str | None, cpvs: str
) -> tuple[str | None, str | None]:
    """``(raw_keywords, tecnologia)`` con señal firme sobre título y descripción."""
    _, tech_matches = matches_technology(titulo, descripcion)
    # Los términos añadidos solos se midieron en títulos, no en descripciones.
    tech_matches = sin_automaticos(tech_matches)
    tech_matches = etiquetas_con_senal_firme(tech_matches, cpv_ti=tiene_cpv_ti(cpvs))
    tecnologias = sorted(tech_matches)
    keywords = sorted({kw for kws in tech_matches.values() for kw in kws})
    return ",".join(keywords) or None, ",".join(tecnologias) or None


def _adjudicaciones_de_aviso(
    notice: Mapping[str, object], lic: Licitacion, nuts: str | None
) -> list[Adjudicacion]:
    """Adjudicaciones para avisos de resultado (familia ``can-*`` → estado ``RES``).

    Hasta 2026-11-10 solo se guardaba el primer adjudicatario: la adjudicación
    de un acuerdo marco perdía a todos sus admitidos menos uno. El importe del
    aviso (BT-161) es de todos los contratos, así que solo se atribuye cuando
    hay un único adjudicatario.
    """
    ganadores = _adjudicatarios(notice)
    importe_adjudicado = _valor_del_resultado(notice) if len(ganadores) == 1 else None
    return [
        Adjudicacion(
            licitacion_id=lic.id_externo,
            nombre=nombre,
            nif=nif,
            importe_adjudicado=importe_adjudicado,
            fecha_adjudicacion=lic.fecha_publicacion,
            nuts_code=nuts,
            ccaa=lic.ccaa,
        )
        for nombre, nif in ganadores
    ]


#: ``non-award-justification`` (BT-144) → motivo. Los que no están (recurso, oferta
#: única, contrato sin firmar, «otros») no dicen cuál de los tres es.
_MOTIVO_SIN_ADJUDICAR: dict[str, MotivoSinAdjudicar] = {
    "no-rece": "desierto",
    "all-rej": "desierto",
    "tch-pr-error": "desistimiento",
    "chan-need": "renuncia",
    "ins-fund": "renuncia",
}


def _sin_adjudicar_de_aviso(
    notice: Mapping[str, object], lic: Licitacion
) -> list[ResultadoSinAdjudicar]:
    """Los lotes que el aviso de resultado cierra sin ganador (BT-142 ``clos-nw``).

    ``open-nw`` es un lote todavía sin decidir. El motivo trae un elemento por lote
    cerrado, en su orden; si no cuadran, no se sabe de cuál es cada uno. Cuando se
    cierran todos el resultado es del expediente entero: la fila de TED no guarda lotes.

    Un aviso puede traer solo algunos lotes: si su numeración no va seguida desde el 1, los
    demás se resolvieron en otro. shortcut: el que solo trae el 1 pasa por entero; mirar los
    lotes del anuncio de licitación si aparece alguno.
    """
    estados = _valores(notice.get("winner-selection-status"))
    lotes = [
        lote.removeprefix("lot-").lstrip("0") for lote in _valores(notice.get("BT-13713-LotResult"))
    ]
    cerrados = [i for i, estado in enumerate(estados) if estado == "clos-nw"]
    if not cerrados or len(lotes) != len(estados):
        return []
    codigos = _valores(notice.get("non-award-justification"))
    if len(codigos) != len(cerrados):
        codigos = [""] * len(cerrados)
    resultados = [
        ResultadoSinAdjudicar(
            licitacion_id=lic.id_externo,
            motivo=_MOTIVO_SIN_ADJUDICAR.get(codigo, "sin_adjudicar"),
            lote_numero=lotes[i],
            descripcion=codigo or None,
            fecha=lic.fecha_publicacion,
        )
        for i, codigo in zip(cerrados, codigos, strict=True)
    ]
    todos = set(lotes) in ({""}, {str(n) for n in range(1, len(set(lotes)) + 1)})
    if len(cerrados) < len(estados) or not todos:
        return resultados
    motivos = {r.motivo for r in resultados}
    return [
        replace(
            resultados[0],
            lote_numero="",
            motivo=motivos.pop() if len(motivos) == 1 else "sin_adjudicar",
        )
    ]


def _licitacion_de_aviso(
    notice: dict[str, object],
    natural_id: str,
    *,
    estado: str,
    notice_type: str,
    numeros_marco: Mapping[str, str],
) -> tuple[Licitacion, str | None]:
    """Construye la ``Licitacion`` canónica y su NUTS provincial para un aviso TED."""
    titulo = _titulo(notice, natural_id)
    descripcion = _first_lang(notice.get("description-proc"))
    organo = _first_lang(notice.get("buyer-name"))
    cpvs = notice.get("classification-cpv") or []
    cpv = str(cpvs[0]) if isinstance(cpvs, list) and cpvs else None
    nuts = _nuts_provincial(notice.get("place-of-performance"))
    url = _url_de_aviso(notice)
    importe, valor_estimado, importe_tipo = _importes_de_aviso(notice)
    naturalezas = notice.get("contract-nature") or []
    tipo = str(naturalezas[0]) if isinstance(naturalezas, list) and naturalezas else None

    sistema, marco_ref = _sistema_y_marco(notice, notice_type, numeros_marco)
    # La vigencia se guarda en todos los avisos; el parser no puede saber
    # si el contrato ya llegó por otra fuente, así que de eso se encarga
    # quien lee. Medido el 2026-12-01: de 2.301 avisos TED adjudicados,
    # 1.642 son duplicados `confirmed` (Renovaciones lee la canónica: 1.560
    # de PLACSP y 82 de PSCP), 48 son `pending` frente a otro aviso TED
    # (se esconde el adjudicatario que su canónica repite, 19 de 67 pares:
    # `exclude_ted_pendiente_sql`) y 611 no tienen marca.
    # shortcut: 39 de esos 611 tienen una gemela en PLACSP sin marcar (mismo
    # adjudicatario, importe a ±1 % y título con similitud ≥ 0,5) y unos 15
    # una en TED: vencen dos veces en Renovaciones, en la ficha de la cuenta,
    # en su aviso `cuenta.vencimiento_proximo` y en las etiquetas de
    # retención; subirlo cuando el detector de duplicados los marque,
    # midiéndolo tras reingerir TED.
    vigencia = _vigencia(notice)
    todos_los_cpv = " ".join(str(c) for c in cpvs) if isinstance(cpvs, list) else str(cpvs)
    raw_keywords, tecnologia = _etiquetas_tecnologia(titulo, descripcion, todos_los_cpv)
    fondos_codigos, fondos_programa = _fondos(notice)

    lic = Licitacion(
        id_externo=f"{SOURCE_ID}:{natural_id}",
        titulo=titulo[:500],
        descripcion=descripcion,
        organo_contratacion=organo,
        importe=importe,
        valor_estimado=valor_estimado,
        importe_tipo=importe_tipo,
        cpv=cpv,
        tipo_contrato=tipo,
        estado=estado,
        fecha_publicacion=_first_date(notice.get("publication-date")),
        fecha_limite=_first_date(notice.get("deadline-receipt-tender-date-lot"))
        or _first_date(notice.get("deadline-receipt-request-date-lot")),
        url=url,
        raw_keywords=raw_keywords,
        tecnologia=tecnologia,
        nuts_code=nuts,
        ccaa=nuts_to_ccaa(nuts) if nuts else None,
        inclusion_reason="source_cpv_query",
        analysis_universe="technology_observed",
        sistema_contratacion=sistema,
        marco_ref=marco_ref,
        max_lotes_oferta=entero_publicado(_to_float(notice.get("lots-max-allowed-proc"))) or None,
        max_lotes_adjudicacion=(
            entero_publicado(_to_float(notice.get("lots-max-awarded-proc"))) or None
        ),
        fondos_codigos=fondos_codigos,
        fondos_programa=fondos_programa,
        contacto=_contacto(notice),
        fuente=SOURCE_ID,
        **vigencia,
    )
    return lic, nuts


_UUID_CON_VERSION = re.compile(
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})-\d+"
)


class TedConnector:
    """Implementación del contrato Connector para la Search API v3 de TED."""

    source_id = SOURCE_ID

    def __init__(
        self,
        *,
        cpv_families: tuple[str, ...] = tuple(CPV_PREFIXES_UNIVERSO),
        country: str = "ESP",
        default_lookback_days: int = 30,
        overlap_days: int = _OVERLAP_DAYS,
        ventana: tuple[str, str] | None = None,
        solo_modificaciones: bool = False,
        session: requests.Session | None = None,
    ) -> None:
        #: Primer y último día (YYYYMMDD) de una relectura: no usa el cursor ni lo mueve,
        #: y no mete avisos que no estén en la base (``scraper.connectors.base._es_relectura``).
        self.ventana = ventana
        self.relectura = self.solo_existentes = ventana is not None
        self.solo_modificaciones = solo_modificaciones
        self.cpv_families = cpv_families
        self.country = country
        self.default_lookback_days = default_lookback_days
        self.overlap_days = overlap_days
        self._session = session or requests.Session()
        self._max_pub_date: str | None = None
        self._referencias: dict[str, ReferenciaCruzada] = {}
        self._modificaciones: list[ModificacionContrato] = []
        self._otro_sector = 0
        #: Filas a las que esta pasada escribió pliegos del portal del comprador.
        self._con_pliegos: list[str] = []
        # UUID del aviso de un marco → su número de publicación. Ver _resolver_marcos.
        self._numeros_marco: dict[str, str] = {}

    # ── fetch ────────────────────────────────────────────────────────────

    def _build_query(self, since_yyyymmdd: str) -> str:
        cpv_clause = " OR ".join(f"classification-cpv IN ({fam}*)" for fam in self.cpv_families)
        hasta = f"AND publication-date <= {self.ventana[1]} " if self.ventana else ""
        if self.solo_modificaciones:
            hasta += f"AND notice-type = {_NOTICE_MODIFICACION} "
        return (
            f"place-of-performance IN ({self.country}) "
            f"AND publication-date >= {since_yyyymmdd} {hasta}"
            f"AND ({cpv_clause})"
        )

    def _since(self, cursor: dict[str, object] | None) -> str:
        """Fecha inicial (YYYYMMDD) de la consulta, a partir del cursor.

        Retrocede ``overlap_days`` desde el watermark en vez de arrancar en él:
        el watermark es el máximo `publication-date` visto, y lo que TED aún no
        había indexado de los días anteriores no se volvería a consultar nunca
        (ver ``_OVERLAP_DAYS``). El upsert idempotente absorbe lo re-leído.

        ``main()`` sustituye este método para el flag ``--desde``: mantener la
        firma (cursor → YYYYMMDD) es parte del contrato.
        """
        if self.ventana:
            return self.ventana[0]
        hoy = datetime.now(UTC).date()
        watermark = _cursor_date((cursor or {}).get("last_seen_updated"))
        # Uno posterior a hoy no dice qué se ha leído: cuenta como ausente.
        if watermark is not None and watermark <= hoy:
            return (watermark - timedelta(days=self.overlap_days)).strftime("%Y%m%d")
        start = hoy - timedelta(days=self.default_lookback_days)
        return start.strftime("%Y%m%d")

    def fetch(self, cursor: dict[str, object] | None) -> Iterator[RawNotice]:
        previo = _cursor_date((cursor or {}).get("last_seen_updated"))
        watermark = previo.isoformat() if previo else None
        query = self._build_query(self._since(cursor))
        hoy = datetime.now(UTC).date().isoformat()
        page = 1
        total: int | None = None
        seen = 0
        # Avisos por detrás del watermark anterior: exactamente el conjunto que
        # la estrategia previa (`>= watermark`) no podía volver a consultar. Se
        # emite en `ted_fetch_done` para poder medir en producción cuánto está
        # recuperando el solapamiento en vez de tener que suponerlo.
        tras_watermark = 0
        while True:
            cuerpo = {"query": query, "fields": _FIELDS, "page": page, "limit": _PAGE_SIZE}
            resp = pedir_con_reintentos(
                partial(self._session.post, _API_URL, json=cuerpo, timeout=_TIMEOUT)
            )
            data = resp.json()
            notices = data.get("notices") or []
            if total is None:
                total = int(data.get("totalNoticeCount") or 0)
                log.info("ted_fetch_start", query=query, total=total)
            log.info("ted_fetch_page", page=page, records=len(notices), seen=seen)
            # Antes de ceder la página: `run_connector` parsea cada aviso según sale.
            self._resolver_marcos(notices)
            for notice in notices:
                pub_number = notice.get("publication-number")
                if not pub_number:
                    continue
                pub_date = _first_date(notice.get("publication-date"))
                if pub_date:
                    if pub_date <= hoy:
                        self._max_pub_date = max(pub_date, self._max_pub_date or "")
                    if watermark is not None and pub_date < watermark:
                        tras_watermark += 1
                seen += 1
                yield RawNotice(natural_id=str(pub_number), payload=notice)
            if not notices or seen >= total:
                break
            page += 1
            time.sleep(_PAGE_PAUSE_S)
        log.info(
            "ted_fetch_done",
            seen=seen,
            total=total,
            watermark_previo=watermark,
            en_solapamiento=tras_watermark,
        )

    def _resolver_marcos(self, notices: list[dict[str, object]]) -> None:
        """Traduce los ``framework-notice-id`` en forma de UUID de una página de avisos.

        Una petición a la API como mucho (una página son ``_PAGE_SIZE`` avisos y
        :meth:`_numeros_de_avisos` pide de ``_PAGE_SIZE`` en ``_PAGE_SIZE``), y
        ninguna si la página no trae UUIDs nuevos. Fail-open: un UUID sin
        resolver deja el basado sin ``marco_ref``, y el upsert (COALESCE) no
        borra el que una pasada anterior sí resolvió.

        shortcut: lo que no se resuelva se reintenta solo mientras el
        solapamiento de ``_OVERLAP_DAYS`` vuelva a leer el aviso; si
        ``ted_marcos_resueltos`` muestra huecos sostenidos, guardar el UUID.
        """
        uuids = {
            encontrado.group(1)
            for notice in notices
            if (ref := _unico(notice.get("framework-notice-id")))
            and (encontrado := _UUID_CON_VERSION.fullmatch(ref))
        } - self._numeros_marco.keys()
        if not uuids:
            return
        resueltos = self._numeros_de_avisos(sorted(uuids))
        self._numeros_marco.update(resueltos)
        log.info("ted_marcos_resueltos", pedidos=len(uuids), resueltos=len(resueltos))

    # ── parse ────────────────────────────────────────────────────────────

    def _parse_modificacion(self, notice: dict[str, object], natural_id: str) -> None:
        # No es una licitación: es la modificación de un contrato que ya se
        # adjudicó. Hasta 2026-11-10 entraba como una fila `RES` más (471
        # filas ese día), sin el motivo ni el aviso que modifica.
        self._modificaciones.append(_modificacion(notice, natural_id))

    def _registrar_referencia(self, licitacion_id: str, notice: dict[str, object]) -> None:
        referencia = ReferenciaCruzada(
            expediente=_expediente(notice),
            id_evl=_id_evl(notice),
            procedimiento=_procedimiento(notice),
        )
        if not referencia.vacia:
            self._referencias[licitacion_id] = referencia

    def _alguien_sigue_alguna_version(
        self, id_externo: str, notice: Mapping[str, object], estado: str
    ) -> bool:
        """``se_queda`` del aviso o, si es una convocatoria, de otra versión suya.

        Una rectificación llega con otro número: descartarla dejaría a quien sigue la
        anterior con el plazo viejo. Las versiones se piden a la API, una petición por aviso
        que se iba a descartar; si falla, lanza, como ``se_queda``.
        """
        if se_queda(id_externo):
            return True
        procedimiento = _procedimiento(notice) if estado == "PUB" else None
        if procedimiento is None:
            return False
        versiones = self._convocatorias_de([procedimiento]).get(procedimiento, [])
        return se_queda(*versiones)

    def _parse_licitacion(
        self,
        notice: dict[str, object],
        natural_id: str,
        *,
        estado: str,
        notice_type: str,
    ) -> ParsedTender | None:
        lic, nuts = _licitacion_de_aviso(
            notice,
            natural_id,
            estado=estado,
            notice_type=notice_type,
            numeros_marco=self._numeros_marco,
        )
        # La consulta a TED casa cualquier CPV del aviso: un servicio de autobuses entraba
        # por llevar, además del suyo, el de mantenimiento de software. Así que aquí, al
        # revés que en PLACSP, otro CPV de informática no lo salva.
        if es_de_otro_sector(
            lic.cpv, lic.titulo, lic.descripcion
        ) and not self._alguien_sigue_alguna_version(lic.id_externo, notice, estado):
            self._otro_sector += 1
            return None
        self._registrar_referencia(lic.id_externo, notice)
        if estado == "RES" and _gana_el_comprador(notice):
            return ParsedTender(licitacion=lic, borrar_adjudicaciones=True)
        if estado != "RES":
            return ParsedTender(licitacion=lic)
        return ParsedTender(
            licitacion=lic,
            adjudicaciones=_adjudicaciones_de_aviso(notice, lic, nuts),
            sin_adjudicar=_sin_adjudicar_de_aviso(notice, lic),
        )

    def parse(self, raw: RawNotice) -> ParsedTender | None:
        n = raw.payload
        notice_type = str(n.get("notice-type") or "")
        estado = _ESTADO_MAP.get(notice_type.split("-")[0])
        if estado is None:
            return None  # tipos no relevantes (sanciones, perfiles, etc.)
        if notice_type == _NOTICE_MODIFICACION:
            self._parse_modificacion(n, raw.natural_id)
            return None
        return self._parse_licitacion(n, raw.natural_id, estado=estado, notice_type=notice_type)

    def releer(
        self,
        ids_externos: Sequence[str],
        *,
        presupuesto_s: float,
        reloj: Callable[[], float] = time.monotonic,
    ) -> list[ParsedTender]:
        """Esos avisos tal como los publica hoy TED, sin tocar el cursor (``scraper.reportes_dato``)."""
        from scraper.documentos_plataforma import numero_publicacion_ted

        numeros = [n for i in ids_externos if (n := numero_publicacion_ted(i)) is not None]
        notices = list(
            self._releer_avisos(numeros, _FIELDS, presupuesto_s=presupuesto_s, reloj=reloj)
        )
        self._resolver_marcos(notices)
        parseados = (
            self.parse(RawNotice(natural_id=str(n["publication-number"]), payload=n))
            for n in notices
            if n.get("publication-number")
        )
        return [p for p in parseados if p is not None]

    def contadores_de_descarte(self) -> dict[str, int]:
        return {"ted_cpv_de_otro_sector": self._otro_sector}

    # ── dedupe ───────────────────────────────────────────────────────────

    def referencias_cruzadas(self) -> dict[str, ReferenciaCruzada]:
        """BT-22 e ``idEvl`` de cada aviso parseado en esta pasada, por ``id_externo``.

        No son columnas de ``licitaciones``: solo existen mientras el aviso está
        en memoria, y por eso las recoge el conector y no una consulta. Las
        consume ``scraper.connectors.base._post_ingestion``.
        """
        return dict(self._referencias)

    def modificaciones_pendientes(self) -> list[ModificacionContrato]:
        """Los avisos ``can-modif`` parseados desde la última llamada; vacía el búfer.

        No cuelgan de una licitación de la pasada, así que no viajan en un
        ``ParsedTender``: los escribe y los enlaza con su expediente
        ``scraper.connectors.base._modificaciones_sin_licitacion``.

        Antes, el BT-1501 en forma de UUID se traduce al número de publicación
        del aviso que cita (:meth:`_numeros_de_avisos`): es la forma de
        ``id_externo``, y el 34 % de los avisos lo publica así (medido el
        2026-11-10; 241 de los 245 originales eran adjudicaciones). Lo que la
        API no resuelva se queda como UUID.
        """
        pendientes, self._modificaciones = self._modificaciones, []
        uuids = {
            m.aviso_original: encontrado.group(1)
            for m in pendientes
            if m.aviso_original and (encontrado := _UUID_CON_VERSION.fullmatch(m.aviso_original))
        }
        if uuids:
            numeros = self._numeros_de_avisos(sorted(set(uuids.values())))
            for m in pendientes:
                if m.aviso_original in uuids and (n := numeros.get(uuids[m.aviso_original])):
                    m.aviso_original = n
        return pendientes

    def _numeros_de_avisos(
        self,
        identificadores: list[str],
        *,
        presupuesto_s: float = _PRESUPUESTO_REEMPAREJO_S,
        reloj: Callable[[], float] = time.monotonic,
    ) -> dict[str, str]:
        """``{notice-identifier: publication-number}`` según la API. Fail-open.

        Sin reintentos y con presupuesto, como :meth:`reemparejar_vigentes`: lo
        que no se resuelva aquí se queda en UUID y aún puede enlazar por BT-22,
        BT-04 o ``idEvl``.
        """
        numeros: dict[str, str] = {}
        inicio_s = reloj()
        for inicio in range(0, len(identificadores), _PAGE_SIZE):
            if reloj() - inicio_s >= presupuesto_s:
                break
            lote = identificadores[inicio : inicio + _PAGE_SIZE]
            cuerpo = {
                "query": f"notice-identifier IN ({' '.join(lote)})",
                "fields": ["publication-number", "notice-identifier"],
                "limit": len(lote),
                "scope": "ALL",
            }
            try:
                resp = self._session.post(_API_URL, json=cuerpo, timeout=_TIMEOUT_REFERENCIAS_S)
                resp.raise_for_status()
                avisos = resp.json().get("notices") or []
            except Exception as e:
                log.warning("ted_avisos_originales_no_resueltos", error=str(e), n=len(lote))
                continue
            for aviso in avisos:
                uuid = _unico(aviso.get("notice-identifier"))
                numero = aviso.get("publication-number")
                if uuid and isinstance(numero, str) and _NUMERO_PUBLICACION.fullmatch(numero):
                    numeros[uuid] = numero
        return numeros

    # ── documentos ───────────────────────────────────────────────────────

    def reemparejar_vigentes(
        self,
        *,
        limite: int = 300,
        presupuesto_s: float = _PRESUPUESTO_REEMPAREJO_S,
        reloj: Callable[[], float] = time.monotonic,
    ) -> DedupeResult:
        """Empareja las convocatorias vigentes sin pareja que esta pasada no releyó.

        Su BT-22, su BT-04 y su ``idEvl`` solo viven en el aviso, así que se le
        piden de nuevo a la API (una petición por cada ``_PAGE_SIZE``). Es lo que
        empareja una convocatoria cuyo expediente llega pasada su ventana de 14
        días (las agregadas entraron el 2026-11-04) o que una regla nueva ya
        reconoce. Las que releyó esta pasada ya se evaluaron en el cierre del lote.

        Sin reintentos y con presupuesto, como las fichas de PSCP: corre dentro
        del cierre del lote, antes de los eventos de contrato, y la pasada
        siguiente repite lo que esta no llegó a pedir. *reloj* existe para los tests.
        """
        from db.repositories import dedupe as dedupe_repo
        from scraper.documentos_plataforma import numero_publicacion_ted
        from services.dedupe import detect_duplicados_por_referencia

        numeros = [
            numero
            for id_externo in dedupe_repo.ted_vigentes_sin_pareja(
                limit=limite, excluir=sorted(self._referencias)
            )
            if (numero := numero_publicacion_ted(id_externo)) is not None
        ]
        referencias: dict[str, ReferenciaCruzada] = {}
        for notice in self._releer_avisos(
            numeros, _FIELDS_REFERENCIAS, presupuesto_s=presupuesto_s, reloj=reloj
        ):
            referencia = ReferenciaCruzada(
                expediente=_expediente(notice),
                id_evl=_id_evl(notice),
                procedimiento=_procedimiento(notice),
            )
            if notice.get("publication-number") and not referencia.vacia:
                referencias[f"{SOURCE_ID}:{notice['publication-number']}"] = referencia
        return detect_duplicados_por_referencia(fuente=SOURCE_ID, referencias=referencias)

    def emparejar_rectificaciones(self, procedimientos: Iterable[str]) -> DedupeResult:
        """Deja vigente la última versión de las convocatorias de esos procedimientos (BT-04).

        Un fallo de la API se propaga; la pasada siguiente lo repite.
        """
        from services.dedupe import emparejar_rectificaciones_ted

        return emparejar_rectificaciones_ted(self._convocatorias_de(procedimientos))

    def _convocatorias_de(self, procedimientos: Iterable[str]) -> dict[str, list[str]]:
        """``{BT-04: id_externo de sus convocatorias}``.

        BT-04 no se guarda y las versiones viejas ya salieron de la ventana de la
        pasada, así que se le piden a la API: una petición por ``_PAGE_SIZE``.
        """
        pendientes = sorted(set(procedimientos))
        grupos: dict[str, list[str]] = {}
        for inicio in range(0, len(pendientes), _PAGE_SIZE):
            lote = pendientes[inicio : inicio + _PAGE_SIZE]
            cuerpo = {
                "query": f"procedure-identifier IN ({' '.join(lote)}) AND notice-type IN (cn*)",
                "fields": ["publication-number", "procedure-identifier"],
                "limit": _MAX_AVISOS_POR_PETICION,
            }
            resp = self._session.post(_API_URL, json=cuerpo, timeout=_TIMEOUT_REFERENCIAS_S)
            resp.raise_for_status()
            datos = resp.json()
            avisos = datos.get("notices") or []
            if int(datos.get("totalNoticeCount") or 0) > len(avisos):
                # shortcut: sin paginar, bajar `_PAGE_SIZE` aquí si llega a salir.
                log.warning("ted_rectificaciones_incompletas", total=datos["totalNoticeCount"])
            for notice in avisos:
                procedimiento = _procedimiento(notice)
                if procedimiento and (numero := notice.get("publication-number")):
                    grupos.setdefault(procedimiento, []).append(f"{SOURCE_ID}:{numero}")
            time.sleep(_PAGE_PAUSE_S)
        return grupos

    def emparejar_rectificaciones_de(self, ids_externos: Sequence[str]) -> DedupeResult:
        """Lo mismo para convocatorias ya guardadas, releyendo su BT-04."""
        from scraper.documentos_plataforma import numero_publicacion_ted

        numeros = [n for i in ids_externos if (n := numero_publicacion_ted(i)) is not None]
        avisos = self._releer_avisos(
            numeros, _FIELDS_REFERENCIAS, presupuesto_s=math.inf, reloj=time.monotonic
        )
        return self.emparejar_rectificaciones(
            p for aviso in avisos if (p := _procedimiento(aviso)) is not None
        )

    def _releer_avisos(
        self,
        numeros: list[str],
        campos: list[str],
        *,
        presupuesto_s: float,
        reloj: Callable[[], float],
    ) -> Iterator[dict[str, object]]:
        """Los avisos de *numeros* tal como los da hoy la API, con solo *campos*.

        Una petición por cada ``_PAGE_SIZE``, sin reintentos y con presupuesto:
        lo que no llegue a pedirse lo pide la pasada siguiente.
        """
        inicio_s = reloj()
        for inicio in range(0, len(numeros), _PAGE_SIZE):
            if reloj() - inicio_s >= presupuesto_s:
                log.info("ted_relectura_sin_presupuesto", pedidos=inicio)
                break
            lote = numeros[inicio : inicio + _PAGE_SIZE]
            cuerpo = {
                "query": f"publication-number IN ({' '.join(lote)})",
                "fields": campos,
                "limit": len(lote),
            }
            resp = self._session.post(_API_URL, json=cuerpo, timeout=_TIMEOUT_REFERENCIAS_S)
            resp.raise_for_status()
            yield from resp.json().get("notices") or []
            time.sleep(_PAGE_PAUSE_S)

    def pliegos_en_origen(
        self,
        *,
        limite: int = 100,
        presupuesto_s: float = _PRESUPUESTO_REEMPAREJO_S,
        reloj: Callable[[], float] = time.monotonic,
    ) -> ResumenDocumentos:
        """Va al portal del comprador a por los pliegos de las convocatorias que no los enseñan.

        El aviso casi nunca enlaza el expediente: enlaza la portada del portal o
        el perfil del comprador, y lo que lo identifica allí es su número
        (BT-22). Ni el número ni esos enlaces se guardan, así que se releen de
        la API, como en :meth:`reemparejar_vigentes`. Si la API no contesta se
        sigue con lo que hay en la BD: la ficha de Navarra sale de la ``url``
        del aviso o de su pareja. Lo demás lo hace
        ``scraper.documentos_plataforma.completar_pliegos_ted_en_origen``.
        """
        from db.repositories.documentos import DocumentosRepository
        from scraper.documentos_plataforma import (
            OrigenTed,
            completar_pliegos_ted_en_origen,
            numero_publicacion_ted,
        )

        filas = DocumentosRepository().ted_vigentes_sin_pliegos(limit=limite)
        numeros = [
            numero
            for fila in filas
            if (numero := numero_publicacion_ted(fila["id_externo"])) is not None
        ]
        origenes: dict[str, OrigenTed] = {}
        try:
            for notice in self._releer_avisos(
                numeros, _FIELDS_ORIGEN, presupuesto_s=presupuesto_s, reloj=reloj
            ):
                origenes[f"{SOURCE_ID}:{notice.get('publication-number')}"] = OrigenTed(
                    expediente=_expediente(notice),
                    urls=tuple(dict.fromkeys(_urls_de(notice, _CAMPOS_URL_ORIGEN))),
                )
        except Exception as e:
            log.warning("ted_pliegos_en_origen_sin_api", error=str(e))
        return completar_pliegos_ted_en_origen(filas, origenes)

    def completar_documentos(self) -> None:
        """Tras la ingesta y el dedupe: pliegos para los avisos que no los tienen.

        Cinco pasos, en este orden y cada uno fail-open:

        1. Re-emparejar por ``idEvl`` los avisos antiguos que siguen sin pareja
           (``services.dedupe.reemparejar_ted_por_id_evl``): emparejados, su
           ficha lee los pliegos del expediente de PLACSP.
        2. Re-emparejar las convocatorias vigentes que siguen sin pareja con las
           referencias que se releen de su aviso (:meth:`reemparejar_vigentes`):
           BT-22 y BT-04 casan con las agregadas y la PSCP, que ``idEvl`` no ve.
        3. Dejar vigente la última versión de cada convocatoria que TED rectificó
           (:meth:`emparejar_rectificaciones`). Va tras los otros dos: si una versión
           ya tiene expediente en otra fuente, las demás van detrás de él.
        4. Pedir al portal del comprador los pliegos de las convocatorias
           vigentes que, con pareja o sin ella, siguen sin enseñar ninguno
           (:meth:`pliegos_en_origen`). Va tras los emparejamientos porque los
           escribe en la fila que la ficha lee, que es la canónica si la hay.
        5. Dar el PDF del anuncio como documento a las convocatorias vigentes
           que, aun así, se quedan sin pareja ni documentos
           (``scraper.documentos_plataforma.completar_documentos_ted``).

        Los pliegos que registra el paso 4 no se descargan aquí: esto corre
        dentro del cierre del lote, delante de los eventos de contrato y del
        registro de la pasada, y la descarga es lo más largo. Va cuando la
        pasada ya ha cerrado (:meth:`descargar_pliegos_registrados`).

        Un expediente de PLACSP que la puerta del ATOM descartaría lo ingiere
        entero el propio conector de PLACSP si un aviso TED lo espera
        (``scraper.connectors.placsp.EsperadasPorTed``); el paso 1 lo empareja.
        Su ficha no se lee: ``robots.txt`` de PLACSP lo excluye todo.
        """
        from scraper.documentos_plataforma import completar_documentos_ted
        from services.dedupe import reemparejar_ted_por_id_evl

        try:
            reemparejo = reemparejar_ted_por_id_evl()
            log.info("ted_reemparejo_id_evl", **reemparejo.as_dict())
        except Exception as e:
            log.warning("ted_reemparejo_id_evl_failed", error=str(e))
        try:
            vigentes = self.reemparejar_vigentes()
            log.info("ted_reemparejo_vigentes", **vigentes.as_dict())
        except Exception as e:
            log.warning("ted_reemparejo_vigentes_failed", error=str(e))
        try:
            rectificadas = self.emparejar_rectificaciones(
                r.procedimiento for r in self._referencias.values() if r.procedimiento
            )
            log.info("ted_rectificaciones", **rectificadas.as_dict())
        except Exception as e:
            log.warning("ted_rectificaciones_failed", error=str(e))
        try:
            origen = self.pliegos_en_origen()
            self._con_pliegos = origen.escritas
            log.info("ted_pliegos_en_origen", **origen.as_dict())
        except Exception as e:
            log.warning("ted_pliegos_en_origen_failed", error=str(e))
        try:
            resumen = completar_documentos_ted()
            log.info("ted_documentos_completados", **resumen.as_dict())
        except Exception as e:
            log.warning("ted_documentos_completados_failed", error=str(e))

    def descargar_pliegos_registrados(self) -> None:
        """Descarga y extrae los pliegos que esta pasada pidió al portal del comprador.

        Con la pasada ya cerrada (``ejecutar``, tras ``run_connector``): si el
        step se corta aquí, el cursor, los eventos de contrato y la salud de la
        fuente ya están escritos y lo que no se baje sigue ``pending`` para la
        pasada siguiente o la noche. Fail-open, como los pasos de
        :meth:`completar_documentos`.

        Con ellos van los que una pasada anterior registró y no llegó a bajar
        (``ted_con_pliegos_en_cola``). El orden lo pone ``list_pendientes_de``:
        los pliegos de todas, los más antiguos primero, y después los anexos.
        """
        from db.repositories.documentos import DocumentosRepository
        from scraper.documentos_plataforma import DESCARGAS_EN_ORIGEN, descargar_pliegos

        try:
            en_cola = DocumentosRepository().ted_con_pliegos_en_cola(DESCARGAS_EN_ORIGEN)
            licitaciones = list(dict.fromkeys([*self._con_pliegos, *en_cola]))
            log.info("ted_pliegos_descargados", **descargar_pliegos(licitaciones))
        except Exception as e:
            log.warning("ted_pliegos_descargados_failed", error=str(e))

    # ── condiciones ──────────────────────────────────────────────────────

    def leer_condiciones(
        self,
        *,
        presupuesto_s: float = _PRESUPUESTO_CONDICIONES_S,
        reloj: Callable[[], float] = time.monotonic,
    ) -> dict[str, int]:
        """Criterios, solvencia, garantía, lotes y procedimiento de las vigentes sin leer.

        Están solo en el XML del aviso, y el XML solo se puede bajar en el
        paquete diario (``scraper/ted_xml.py``). La API dice en qué número del
        Diario Oficial salió cada uno, y se baja un paquete por número: en
        régimen, el del día. Lo que no quepa en el presupuesto, o el paquete que
        falle, lo lee la pasada siguiente, porque la cola es lo que sigue sin leer.
        """
        from db.cache_signal import signal_cache_invalidation
        from db.repositories.condiciones_oficiales import ted_sin_condiciones_leidas
        from db.upsert import escribir_aislando, guardar_condiciones_de_avisos
        from scraper.documentos_plataforma import numero_publicacion_ted
        from scraper.ted_xml import avisos_del_paquete, leer_aviso, url_paquete

        inicio_s = reloj()
        numeros = [n for i in ted_sin_condiciones_leidas() if (n := numero_publicacion_ted(i))]
        paquetes: dict[str, list[str]] = {}
        for notice in self._releer_avisos(
            numeros,
            ["publication-number", "ojs-number"],
            presupuesto_s=presupuesto_s,
            reloj=reloj,
        ):
            if url := url_paquete(str(notice.get("ojs-number") or "")):
                paquetes.setdefault(url, []).append(str(notice.get("publication-number")))

        resumen = {"pendientes": len(numeros), "leidos": 0, "paquetes": 0, "fallos": 0}
        for url, pedidos in paquetes.items():
            if reloj() - inicio_s >= presupuesto_s:
                break
            leidos: list[CondicionesDeAviso] = []
            ausentes = set(pedidos)
            try:
                with self._session.get(url, stream=True, timeout=_TIMEOUT) as resp:
                    resp.raise_for_status()
                    # `raw` se lee como un fichero; los stubs de requests no lo declaran así.
                    flujo = cast("IO[bytes]", resp.raw)
                    for numero, xml in avisos_del_paquete(flujo, pedidos):
                        ausentes.discard(numero)
                        try:
                            leidos.append(leer_aviso(f"{SOURCE_ID}:{numero}", xml))
                        except Exception as e:
                            resumen["fallos"] += 1
                            log.warning("ted_xml_ilegible", aviso=numero, error=str(e))
                resumen["paquetes"] += 1
                if ausentes:
                    resumen["fallos"] += len(ausentes)
                    log.warning("ted_avisos_ausentes", url=url, avisos=sorted(ausentes))
            except Exception as e:
                # Lo que dio tiempo a leer del paquete se guarda igual.
                resumen["fallos"] += 1
                log.warning("ted_paquete_fallido", url=url, error=str(e))
            try:
                rechazados = escribir_aislando(leidos, guardar_condiciones_de_avisos)
                resumen["leidos"] += len(leidos) - len(rechazados)
                resumen["fallos"] += len(rechazados)
                for aviso, error in rechazados:
                    log.warning(
                        "ted_condiciones_rechazadas", aviso=aviso.id_externo, error=str(error)
                    )
            except Exception as e:
                # Sin esto, un paquete que no se guarda dejaría sin leer, pasada
                # tras pasada, los que van detrás.
                resumen["fallos"] += 1
                log.warning("ted_condiciones_sin_guardar", url=url, error=str(e))
        if resumen["leidos"]:
            # La pasada ya avisó a las cachés al cerrar; esto se escribe después.
            signal_cache_invalidation()
        return resumen

    # ── cursor ───────────────────────────────────────────────────────────

    def new_cursor(self) -> dict[str, object] | None:
        if self._max_pub_date is None or self.ventana:
            return None
        return {"last_seen_updated": self._max_pub_date}


def ejecutar(
    *, cpv_families: tuple[str, ...] = tuple(CPV_PREFIXES_UNIVERSO), desde: str | None = None
) -> ConnectorRunResult:
    """Una pasada incremental de TED.

    La usan ``main`` y el carril diario del worker
    (``scheduler/jobs/daily_atom.py``). No abre ni cierra la BD: el worker
    comparte el pool con la cola, y ``close_pool()`` se la llevaría por delante.

    Con la pasada cerrada, lee el XML de las convocatorias nuevas
    (:meth:`TedConnector.leer_condiciones`) y descarga los pliegos que acaba de
    pedir al portal del comprador
    (:meth:`TedConnector.descargar_pliegos_registrados`).
    """
    from scraper.connectors.base import run_connector

    connector = TedConnector(cpv_families=cpv_families)
    if desde:
        connector._since = lambda cursor: desde  # type: ignore[method-assign]  # --desde sustituye _since por contrato (ver su docstring)
    result = run_connector(connector)
    try:
        log.info("ted_condiciones_leidas", **connector.leer_condiciones())
    except Exception as e:
        log.warning("ted_condiciones_leidas_failed", error=str(e))
    connector.descargar_pliegos_registrados()
    return result


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Ingesta TED (Search API v3)")
    parser.add_argument("--desde", help="Fecha inicial YYYYMMDD (ignora el cursor)")
    parser.add_argument(
        "--cpv",
        default=",".join(CPV_PREFIXES_UNIVERSO),
        help="Familias CPV separadas por coma (un backfill de una familia nueva: --cpv 32)",
    )
    args = parser.parse_args(argv)

    from scraper.connectors.base import correr_cli

    return correr_cli(lambda: ejecutar(cpv_families=tuple(args.cpv.split(",")), desde=args.desde))


if __name__ == "__main__":
    raise SystemExit(main())
