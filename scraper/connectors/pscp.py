"""Conector PSCP Catalunya — API Socrata del portal de transparencia (Fase 5).

La Plataforma de Serveis de Contractació Pública publica su histórico como
open data en ``analisi.transparenciacatalunya.cat``. Este conector consume el
dataset vía SoQL, página a página y por cursor ``(:updated_at, :id)`` —sin
``$offset`` ni solape de días: el porqué está en ``fetch``—, y pide cada página
con los reintentos compartidos de ``scraper.resilience``.

Regla operativa del RFC 20260611-1: el id de dataset y los nombres de campo
NO van hardcodeados como verdad absoluta. El dataset se configura por entorno
(``PSCP_DATASET_ID``) tras validarlo con ``scripts/probe_pscp.py``, y el mapeo
usa listas de candidatos por concepto (``_FIELD_CANDIDATES``) tolerantes a
variaciones de nombre entre versiones del dataset.

Los títulos/órganos en catalán se ingieren tal cual (el clasificador char_wb
tolera catalán).

Uso directo (backfill o cron):
    python -m scraper.connectors.pscp                     # incremental
    python -m scraper.connectors.pscp --desde 2024-01-01  # backfill
    python -m scraper.connectors.pscp --desde 2000-01-01 --solo-cpv 32  # una familia
"""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING, NotRequired, TypedDict

import requests

from config import settings
from db.database import now_utc_iso
from db.repositories.organo_adscripcion import FilaAdscripcion
from db.repositories.resultados import ResultadoSinAdjudicar
from db.upsert import Adjudicacion, Licitacion, Lote
from observability import get_logger
from scraper.connectors.base import ParsedTender, RawNotice
from scraper.pscp_anuncio import codigo_procedimiento

# La puerta tecnológica vive en `scraper.puerta_tecnologica` desde que PLACSP la
# usa también (2026-09-27). Se re-exporta aquí porque la purga del censo y los
# tests la importan del conector.
from scraper.puerta_tecnologica import KEYWORDS_AMBIGUAS as KEYWORDS_AMBIGUAS
from scraper.puerta_tecnologica import MOTIVO_ADMITIDA as MOTIVO_ADMITIDA
from scraper.puerta_tecnologica import MOTIVO_AMBIGUA_SIN_CPV_TI as MOTIVO_AMBIGUA_SIN_CPV_TI
from scraper.puerta_tecnologica import MOTIVO_CPV_TI as MOTIVO_CPV_TI
from scraper.puerta_tecnologica import MOTIVO_SIN_SENAL as MOTIVO_SIN_SENAL
from scraper.puerta_tecnologica import senal_tecnologica as senal_tecnologica
from scraper.resilience import http_retry
from services.classification import normalizar_estado
from services.organos_adscripcion import ministerio_de, sector_de
from shared.dates import ANIO_MINIMO_PLAUSIBLE, es_fecha_plausible, to_iso_date
from shared.dto import MotivoSinAdjudicar
from shared.fondos_ue import CON_FONDOS_UE, en_csv
from shared.geo import nuts_to_ccaa
from shared.numeric import entero_publicado, numero_publicado
from shared.sistema_contratacion import SistemaContratacion
from shared.texto import sin_controles

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    from scraper.connectors.base import ConnectorRunResult

log = get_logger(__name__)

SOURCE_ID = "pscp"
_PAGE_SIZE = 1000
_TIMEOUT = 60
_PAGE_PAUSE_S = 0.5  # cortesía con la API pública
#: Segundos que el paso de documentos puede quitarle al step de 10 minutos de
#: ``scrape-daily.yml``. Corre antes que la resolución de empresas y los dedupes
#: (ver ``completar_documentos_primero``), así que esto es lo que les resta:
#: con 120 s quedan unos ocho minutos para el resto si el fetch fue corto, que
#: es lo habitual (el dataset se actualiza una vez al día). No cabe todo: el
#: 2026-12-26 leyó 74 de 138 vigentes (1,6 s cada una), así que manda el orden de
#: ``DocumentosRepository.pscp_para_documentos``. El tope de cada petición lo pone
#: `completar_documentos_pscp`. Los expedientes cerrados que cambiaron de fase van
#: detrás y se llevan lo que sobre.
PRESUPUESTO_DOCUMENTOS_S = 120.0
# Toda la PSCP es contratación catalana: NUTS2 Cataluña (fallback si la
# fila no trae codi_nuts).
_NUTS_CATALUNYA = "ES51"
# Campo de sistema Socrata para el fetch incremental.
_CURSOR_FIELD = ":updated_at"
# Prefijo ISO-8601 que exige el CHECK ``ck_licitaciones_fecha_actualizacion_fuente_iso``
# (migración v59). Socrata devuelve ``:updated_at`` como timestamp flotante
# ('2026-06-11T10:23:45.000'), pero es un campo de sistema de un tercero: si
# algún día llegara como epoch o con otro formato, escribirlo tal cual haría
# fallar el INSERT del lote entero en `_flush`, no sólo el de esa fila.
_ISO_DATE_PREFIX = re.compile(r"\d{4}-\d{2}-\d{2}")

# Candidatos de nombre de campo por concepto, en orden de preferencia.
# Validados contra el dataset vivo ybgg-dgi6 el 2026-06-11 (salida real de
# scripts/probe_pscp.py); el parser usa el primero presente en cada registro.
_FIELD_CANDIDATES: dict[str, tuple[str, ...]] = {
    "expediente": ("codi_expedient", "numero_expedient", "expedient", "id"),
    "titulo": ("objecte_contracte", "denominacio", "descripcio", "titol"),
    "organo": ("nom_organ", "nom_unitat", "nom_departament_ens", "nom_ambit"),
    "fecha_publicacion": (
        "data_publicacio_anunci",
        "data_publicacio_adjudicacio",
        "data_publicacio_formalitzacio",
        "data_publicacio_contracte",
        "data_publicacio_avaluacio",
        # Sin las del anuncio previo, la consulta y la alerta futura: el upsert conserva la
        # más antigua, y la licitación saldría meses después como publicada entonces.
    ),
    "fecha_limite": ("termini_presentacio_ofertes", "data_limit_presentacio"),
    # Validado contra API viva ybgg-dgi6 (2026-06-11): los campos reales son
    # pressupost_licitacio_sense (sin IVA, convención del modelo canónico) y
    # pressupost_licitacio_amb (con IVA). Se mantienen candidatos históricos
    # como fallback por si el dataset cambia de nombre en futuras versiones.
    "importe": (
        "pressupost_licitacio_sense",
        "pressupost_licitacio_amb",
        "valor_estimat_contracte",
        "pressupost_licitacio",
        "import_licitacio",
    ),
    # import_adjudicacio_sense (sin IVA) es el campo real; import_adjudicacio_amb_iva
    # también existe pero incluye IVA (menos comparable con PLACSP).
    "importe_adjudicacion": (
        "import_adjudicacio_sense",
        "import_adjudicacio_amb_iva",
        "import_adjudicacio",
        "import_adjudicacio_sense_iva",
    ),
    "cpv": ("codi_cpv", "cpv"),
    "tipo_contrato": ("tipus_contracte", "tipus_de_contracte"),
    "fase": ("fase_publicacio", "fase", "tipus_publicacio"),
    "adjudicatario": ("denominacio_adjudicatari", "adjudicatari", "nom_adjudicatari"),
    "nif_adjudicatario": ("identificacio_adjudicatari", "nif_adjudicatari"),
    "fecha_adjudicacion": ("data_adjudicacio_contracte", "data_adjudicacio"),
    "url": ("enllac_publicacio", "url_publicacio", "enllac"),
    "nuts": ("codi_nuts",),
    "n_ofertas": ("ofertes_rebudes",),
    # «Sistema de racionalització de la contractació». Ver _SISTEMA_CONTRATACION.
    "sistema": ("racionalitzacio_contractacio",),
    "denominacion": ("denominacio",),
    "procedimiento": ("procediment",),
    "tramitacion": ("tipus_tramitacio",),
    "duracion": ("durada_contracte",),
    "lote": ("numero_lot",),
    "fondos": ("tipus_financament",),
    "resultado": ("resultat",),
    # La anulación trae su fecha; un lote desierto, la de la adjudicación de los demás.
    "fecha_sin_adjudicar": ("data_publicacio_anul", "data_adjudicacio_contracte"),
}

#: ``tipus_financament``, varios separados por ``||``, → ``FundingProgramCode``. Son los
#: nueve valores del dataset (2027-01-02), por su sigla: lo que va entre paréntesis sobra.
#: Vacío no es «sin fondos»: eso lo dice el JSON del anuncio (``scraper.pscp_anuncio``).
_FONDOS_UE: dict[str, tuple[str, ...]] = {
    "mrr": ("PRTR",),
    "feder": ("FEDER",),
    "feder-react": ("FEDER", "REU"),
    "fse": ("FSE",),
    "fse+": ("FSE+",),
    "fse-react": ("FSE", "REU"),
    "feader": ("FEADER",),
    "femp": ("FEMP",),
    "altres fons europeus": ("OFE",),
}

#: ``resultat`` de una fila que nadie ganó. Los otros dos valores del dataset son
#: «Adjudicació» y «Formalització».
_MOTIVO_SIN_ADJUDICAR: dict[str, MotivoSinAdjudicar] = {
    "desert": "desierto",
    "desistiment": "desistimiento",
    "renúncia": "renuncia",
}

#: ``tipus_tramitacio`` → código CODICE (``shared.procedimientos.TRAMITACIONES``).
_TRAMITACION = {"ordinària": "1", "urgència": "2", "emergència": "3"}

#: ``durada_contracte`` es una duración («2 anys», «4 anys 9 mesos») o un
#: periodo («01/01/2027 a 31/12/2027»).
_DURADA = re.compile(r"(?:(\d{1,3}) anys?)? ?(?:(\d{1,3}) mes(?:os)?)? ?(?:(\d{1,4}) di(?:a|es))?")
_PERIODE = re.compile(r"(\d{2}/\d{2}/\d{4}) a (\d{2}/\d{2}/\d{4})")

# Los cuatro valores de ``racionalitzacio_contractacio`` en el dataset vivo
# (2026-11-10: 474.829 filas con valor, 1.585.998 sin él), en minúscula. Sin
# valor es «la fuente no lo dice», no «ninguno»: la columna
# vacía es el caso de tres de cada cuatro filas y no afirma nada.
#
# De qué marco cuelga un basado no está en el dataset: va en el JSON de cada
# fase, que lee ``scraper.pscp_anuncio.marco_referenciado``.
_SISTEMA_CONTRATACION: dict[str, SistemaContratacion] = {
    "acord marc": "marco",
    "sistema dinàmic d'adquisició": "sda",
    "contracte basat en acord marc": "basado_marco",
    "específic de sistema dinàmic d'adquisició": "basado_sda",
}


#: `inclusion_reason` de lo que entra por CPV: el mismo valor que PLACSP.
INCLUSION_CPV_TI = "cpv_ti_universe"

# `codi_expedient` es texto libre que teclea cada órgano, así que como clave no
# basta solo. No es único entre órganos: en prod (2026-10-17) 1.556 ids PSCP
# guardaban en `licitaciones_history` un contrato de **otro** órgano y con otro
# título —«2026/18» de la Universitat de Barcelona pisado por el del Ajuntament
# de Viladecans—, porque el upsert va por `id_externo`. Y a veces ni siquiera es
# un expediente: «Obert» (el procedimiento), «Factura», «N.A.».
#
# Lo que sí identifica el expediente es el UUID de su ficha en la plataforma,
# ``/detall-publicacio/{uuid}/{id de la publicación}``: es de un solo órgano
# (ninguno compartido entre órganos en las 60.501 filas de prod) y, según la
# propia API (``detall-publicacio-expedient/{uuid}/{publicación}``), el mismo en
# todas las fases, a diferencia del número final. Solo no basta: los contratos
# menores agregados (`AGR`) salen varios en la misma ficha, y lo que los separa
# es el `codi_expedient`. De ahí la clave ``{uuid}:{codi_expedient}``.
_UUID_FICHA = re.compile(r"/detall-publicacio/([0-9a-fA-F-]{36})/\d")


def _natural_id(record: dict[str, object]) -> str | None:
    """``{uuid de la ficha}:{codi_expedient}``, o ``None`` si no hay ficha PSCP.

    Sin la ficha no hay nada estable que distinga el expediente de los de otro
    órgano con el mismo código, y escribirlo con el código solo es justo lo que
    pisaba filas. Es raro (ninguna de las filas de prod carecía de ella) y se
    cuenta en ``pscp_sin_identificador``.
    """
    ficha = _UUID_FICHA.search(_text(record, "url") or "")
    if ficha is None:
        return None
    uuid = ficha.group(1).lower()
    expediente = _text(record, "expediente")
    return f"{uuid}:{expediente}" if expediente else uuid


def _field(record: dict[str, object], concept: str) -> object:
    """Primer candidato de campo presente y no vacío para un concepto."""
    for name in _FIELD_CANDIDATES[concept]:
        value = record.get(name)
        if value not in (None, ""):
            return value
    return None


def _filtro_cpv(prefijos: tuple[str, ...]) -> str:
    """Condición SoQL: algún código de `codi_cpv` empieza por uno de ``prefijos``."""
    return " OR ".join(f"codi_cpv like '{p}%' OR codi_cpv like '%||{p}%'" for p in prefijos)


def _soql_escape(value: str) -> str:
    """Escapa comillas simples para interpolar en un literal SoQL."""
    return value.replace("'", "''")


def _text(record: dict[str, object], concept: str) -> str | None:
    value = _field(record, concept)
    if value is None:
        return None
    # Los campos URL de Socrata pueden llegar como {"url": "..."}.
    if isinstance(value, dict):
        value = value.get("url") or value.get("value")
    return sin_controles(str(value)).strip() or None


def _date(record: dict[str, object], concept: str) -> str | None:
    """Normaliza timestamps Socrata ('2026-06-01T00:00:00.000') a YYYY-MM-DD."""
    return to_iso_date(_text(record, concept))


def _number(record: dict[str, object], concept: str) -> float | None:
    return _a_numero(_text(record, concept))


def _fondos(record: dict[str, object]) -> str | None:
    """Los fondos europeos de la fila, en códigos CODICE; ``None`` si no dice ninguno."""
    siglas = [
        valor.partition("(")[0].strip().casefold()
        for valor in (_text(record, "fondos") or "").split("||")
    ]
    programas = [codigo for sigla in siglas for codigo in _FONDOS_UE.get(sigla, ())]
    return en_csv([CON_FONDOS_UE, *programas]) if programas else None


def _a_numero(value: str | None) -> float | None:
    return numero_publicado(value.replace(",", ".")) if value else None


#: Separador con el que PSCP publica varios adjudicatarios en una sola fila.
SEPARADOR_ADJUDICATARIOS = "||"


def adjudicatarios_de_la_fila(
    nombres: str | None, nifs: str | None, importes: str | None
) -> list[tuple[str, str | None, float | None]]:
    """``(nombre, nif, importe)`` de cada adjudicatario de una fila de PSCP.

    Un acuerdo marco o un lote con varias empresas llega en UNA fila con los
    tres campos unidos por ``||`` y alineados por posición
    (``"A SL||B SA"``, ``"B1||A2"``, ``"100.0||200.0"``). Tomarlo como un solo
    adjudicatario creaba en el maestro una empresa ficticia con el nombre y el
    NIF compuestos (1.821 medidas el 2026-11-06) y dejaba el importe sin leer.

    Se reparte por posición, como hace PLACSP (una fila por lote y
    adjudicatario; si el importe se repite en todos, es el del acuerdo marco y
    así se publica). Si NIFs o importes no tienen tantas posiciones como
    nombres, no se pueden atribuir y quedan a ``None``: un NIF cruzado con la
    empresa equivocada es peor que ninguno, y un importe único repartido entre
    N empresas se contaría N veces.
    """
    lista_nombres = (nombres or "").split(SEPARADOR_ADJUDICATARIOS)
    n = len(lista_nombres)

    def _alineado(valor: str | None) -> list[str]:
        partes = (valor or "").split(SEPARADOR_ADJUDICATARIOS)
        return partes if len(partes) == n else [""] * n

    return [
        (nombre.strip(), nif.strip() or None, _a_numero(importe.strip()))
        for nombre, nif, importe in zip(
            lista_nombres, _alineado(nifs), _alineado(importes), strict=True
        )
        if nombre.strip()
    ]


def _numero_de_campo(record: dict[str, object], name: str) -> float | None:
    """El valor numérico de UN campo concreto, o ``None`` si falta o no es número."""
    value = record.get(name)
    return _a_numero(str(value)) if value is not None else None


class _ImportesPSCP(TypedDict):
    importe: float | None
    importe_tipo: str | None
    importe_base_sin_iva: NotRequired[float | None]
    importe_con_iva: NotRequired[float | None]
    valor_estimado: NotRequired[float | None]


def _importes(record: dict[str, object]) -> _ImportesPSCP:
    """Los importes de la fila con la base declarada (ADR-032, D21).

    ``importe`` salía del primer candidato presente del concepto, y la fila no
    guardaba cuál había sido: el mismo número podía ser el presupuesto sin IVA,
    el mismo presupuesto con IVA, el valor estimado o —si no había ninguno— el
    importe **adjudicado**. Aquí se decide por el nombre del campo que casó,
    que es lo único que dice de qué base es:

    - ``pressupost_licitacio_sense`` → ``sin_iva``, y es la base de comparación
      (``importe_base_sin_iva``). Si la fila trae además el ``_amb``, se
      conserva en ``importe_con_iva``.
    - ``pressupost_licitacio_amb`` → ``con_iva``.
    - ``valor_estimat_contracte`` → ``sin_iva`` (la LCSP define el valor
      estimado sin IVA) pero **no** es presupuesto: va a ``valor_estimado`` y
      ``importe_base_sin_iva`` queda vacío, para que bajas y pricing no lo
      comparen contra lo adjudicado.
    - Sin presupuesto ni valor estimado, el importe adjudicado:
      ``import_adjudicacio_sense`` → ``sin_iva`` e ``import_adjudicacio_amb_iva``
      → ``con_iva``, sin tocar ``importe_base_sin_iva`` (lo adjudicado no es un
      presupuesto contra el que medir una baja). Es el caso de las
      publicaciones agregadas de contratos menores (``AGR``), que no traen otro
      importe: el 2026-11-07 eran 26.265 de las 27.041 filas PSCP en
      ``desconocido``, y en el dataset solo 4 de ~2 millones de filas traen el
      ``_amb`` sin el ``_sense``.
    - Los candidatos históricos sin sufijo (``pressupost_licitacio``,
      ``import_licitacio``, ``import_adjudicacio``) → ``desconocido``: su base
      no se puede afirmar. El dataset vivo ya no los tiene.
    """
    sense = _numero_de_campo(record, "pressupost_licitacio_sense")
    amb = _numero_de_campo(record, "pressupost_licitacio_amb")
    if sense is not None:
        return {
            "importe": sense,
            "importe_base_sin_iva": sense,
            "importe_con_iva": amb,
            "importe_tipo": "sin_iva",
        }
    if amb is not None:
        return {"importe": amb, "importe_con_iva": amb, "importe_tipo": "con_iva"}
    estimado = _numero_de_campo(record, "valor_estimat_contracte")
    if estimado is not None:
        return {"importe": estimado, "valor_estimado": estimado, "importe_tipo": "sin_iva"}
    adjudicado_sense = _numero_de_campo(record, "import_adjudicacio_sense")
    if adjudicado_sense is not None:
        return {"importe": adjudicado_sense, "importe_tipo": "sin_iva"}
    adjudicado_amb = _numero_de_campo(record, "import_adjudicacio_amb_iva")
    if adjudicado_amb is not None:
        return {"importe": adjudicado_amb, "importe_tipo": "con_iva"}
    importe = _number(record, "importe") or _number(record, "importe_adjudicacion")
    if importe is None:
        return {"importe": None, "importe_tipo": None}
    return {"importe": importe, "importe_tipo": "desconocido"}


class _Vigencia(TypedDict, total=False):
    duracion_valor: float
    duracion_unidad: str
    fecha_inicio: str
    fecha_fin: str


def _vigencia(record: dict[str, object]) -> _Vigencia:
    """Duración o periodo del contrato, en las columnas de ``Licitacion``.

    El dataset trae una fila por lote y la licitación guarda una sola duración:
    si los lotes no dicen lo mismo, ``_LoteDeIngesta`` la deja vacía.

    shortcut: «8 mesos 7 dies» no cabe en una sola unidad sin redondear y se
    queda sin duración; guardar las dos partes si alguien la echa en falta.
    """
    texto = _text(record, "duracion")
    if texto is None:
        return {}
    if periodo := _PERIODE.fullmatch(texto):
        inicio, fin = (to_iso_date(dia) for dia in periodo.groups())
        if inicio and fin and es_fecha_plausible(inicio) and inicio <= fin:
            return {"fecha_inicio": inicio, "fecha_fin": fin}
        return {}
    durada = _DURADA.fullmatch(texto)
    anys, mesos, dies = (int(n or 0) for n in durada.groups()) if durada else (0, 0, 0)
    if dies and not (anys or mesos):
        return {"duracion_valor": float(dies), "duracion_unidad": "DAY"}
    if dies or not (anys or mesos):
        return {}
    if mesos:
        return {"duracion_valor": float(anys * 12 + mesos), "duracion_unidad": "MON"}
    return {"duracion_valor": float(anys), "duracion_unidad": "ANN"}


def _denominacion(record: dict[str, object], titulo: str) -> str | None:
    """El nombre del expediente, si dice algo distinto del objeto, que es el título."""
    nombre = _text(record, "denominacion")
    return nombre if nombre and nombre.casefold() != titulo.casefold() else None


def _marca_actualizacion(record: dict[str, object]) -> str | None:
    """Recencia de la fila: el ``:updated_at`` de Socrata, o ``None`` si no es ISO.

    Es el mismo valor que ``fetch`` usa como cursor, y viaja en el payload
    porque el ``$select`` lo pide explícitamente. Poblarlo importa fuera del
    cursor: ``run_connector`` colapsa las apariciones del mismo ``id_externo``
    dentro de un run comparando ``fecha_actualizacion_fuente``, y PSCP publica
    **una fila por fase** del expediente. Sin este campo todas las fases valían
    lo mismo para ese desempate y, en un feed ordenado ``:updated_at ASC``,
    sobrevivía la fase más antigua —el estado del expediente retrocedía—.

    Ningún otro campo del dataset sirve: cada fase trae SU fecha
    (anunci/adjudicació/formalització…) y ``:updated_at`` es el único común a
    todas y nunca nulo, que es la misma razón por la que es el campo del cursor.
    """
    marca = str(record.get(_CURSOR_FIELD) or "").strip()
    return marca if _ISO_DATE_PREFIX.match(marca) else None


#: Organismo, departamento y ámbito: la jerarquía que publica PSCP, de abajo arriba.
_CAMPOS_ORGANISMO = ("nom_organ", "nom_departament_ens", "nom_ambit")


def adscripcion_de_registro(record: dict[str, object], visto_en: str) -> FilaAdscripcion | None:
    """De quién depende el organismo de la fila, o ``None`` si no lo dice.

    La clave es el nombre que queda en ``organo_contratacion``; si salió de otro
    campo que ``nom_organ``, la fila no identifica a un organismo.
    """
    nombre, *superiores = (
        sin_controles(str(record.get(c) or "")).strip() for c in _CAMPOS_ORGANISMO
    )
    cadena = tuple(s for s in superiores if s)
    if not nombre or not cadena:
        return None
    return FilaAdscripcion(
        clave=f"{SOURCE_ID}:{nombre}",
        nombre=nombre,
        cadena=cadena,
        actividades=(),
        ministerio=ministerio_de(cadena),
        sector=sector_de(nombre, cadena, ()),
        visto_en=visto_en,
    )


def _fase_to_estado(fase: str | None) -> str | None:
    """Fase PSCP → código canónico, vía el normalizador compartido.

    La tabla de mapeo vivía aquí y truncaba a 20 caracteres lo que no
    reconocía, que es como ``'PUBLICACIÓ AGREGADA '`` acabó siendo un estado.
    Ahora la comparte con el conector de RSS regionales, que tenía el mismo
    problema con su campo ``Estado:``; ver
    :func:`services.classification.normalizar_estado`.
    """
    return normalizar_estado(fase)


@http_retry
def _pedir_pagina(
    session: requests.Session,
    url: str,
    *,
    params: dict[str, str],
    headers: dict[str, str],
) -> requests.Response:
    """Una página del dataset, con los reintentos compartidos del scraper.

    La petición no tenía ninguno, y ``fetch`` recorre el dataset página a
    página: el 2026-09-27 la reingesta completa murió a los 55 minutos y 812.591
    avisos por **un** «Read timed out» de Socrata (issue #408), y en los dos
    días siguientes la pasada diaria cayó tres veces más por lo mismo, tapada
    por el ``continue-on-error`` de su step.

    ``http_retry`` es el de ``fetch_atom_page`` y el de la descarga de
    documentos: cuatro intentos, con 2, 4 y 8 s de espera entre ellos (más hasta
    2 s de jitter, tope de 30 s), y solo ante timeouts, errores de conexión,
    5xx, 408 y 429. Repetir la página es seguro porque la paginación es por
    cursor: la petición es la misma hasta que la página se ha servido entera.
    Agotados los intentos sale el error original y ``run_connector`` lo trata
    como siempre: pasada fallida, con el cursor en el último lote escrito.

    Sin circuito, a propósito: la pasada termina en la primera página que agota
    sus intentos, así que nunca llegaría a abrirse; y ``pscp_breaker`` es el de
    los documentos de ``contractaciopublica.cat``, que es otro host.
    """
    try:
        resp = session.get(url, params=params, headers=headers, timeout=_TIMEOUT)
    except requests.exceptions.ChunkedEncodingError as exc:
        # La conexión se cortó con el cuerpo a medias. ``requests`` no lo da
        # como ``ConnectionError``, que es lo que ``http_retry`` sabe reintentar;
        # se traduce aquí, como hace ``document_fetcher`` con los cortes de red
        # de su transporte.
        raise requests.ConnectionError(str(exc)) from exc
    resp.raise_for_status()
    return resp


class PscpConnector:
    """Implementación del contrato Connector para la API Socrata de la PSCP."""

    source_id = SOURCE_ID
    # PSCP pagina por ``(:updated_at, :id)`` ASCENDENTE, así que ``new_cursor()``
    # refleja el progreso parcial ya persistido: el avance por lote es seguro y
    # necesario (el dataset con republicación completa ~1.86M filas no cabe en el
    # timeout de un solo run). Los feeds newest-first (ATOM/TED) no lo declaran.
    # Una relectura (``desde``) lo apaga: ver ``__init__``.
    cursor_advances_incrementally: bool = True
    # El paso de documentos corre antes del cierre del lote (resolución de
    # empresas + dedupes), no detrás: ver `run_connector`. Lee de la BD las
    # convocatorias vigentes, así que no necesita nada de lo que el cierre
    # escribe, y detrás de él no llegaba a correr nunca.
    completar_documentos_primero = True
    #: 112 expedientes tienen varias filas sin lote y con la misma marca (2026-12-30).
    repite_filas_sin_lote = True

    def __init__(
        self,
        *,
        dataset_id: str | None = None,
        domain: str | None = None,
        app_token: str | None = None,
        default_lookback_days: int = 30,
        session: requests.Session | None = None,
        solo_cpv: tuple[str, ...] = (),
        desde: str | None = None,
        solo_existentes: bool = False,
    ) -> None:
        #: Primer día de una relectura: ni usa el cursor ni lo mueve. El dataset repite
        #: cada expediente (una fila por lote y por fase), así que se escribe al final.
        self.desde = desde
        self.relectura = desde is not None
        self.solo_existentes = solo_existentes
        self.cursor_advances_incrementally = not self.relectura
        if not all(p.isdigit() for p in solo_cpv):
            # Van dentro del `$where`: solo dígitos, nada que escapar.
            raise ValueError(f"solo_cpv admite prefijos numéricos, no {solo_cpv!r}")
        self.dataset_id = dataset_id or settings.PSCP_DATASET_ID
        #: Prefijos CPV a los que se limita la consulta: el backfill de una
        #: familia recién añadida al universo (la 32, el 2026-10-30) lee las
        #: ~20 mil filas que la llevan en vez de los ~2 millones del dataset.
        #: Una pasada así no mueve el cursor (ver :meth:`new_cursor`).
        self.solo_cpv = solo_cpv
        self.domain = domain or settings.PSCP_DOMAIN
        self.app_token = (
            app_token if app_token is not None else settings.PSCP_APP_TOKEN.get_secret_value()
        )
        self.default_lookback_days = default_lookback_days
        self._session = session or requests.Session()
        self._max_pub_date: str | None = None
        self._max_pub_id: str | None = None
        #: Fechas de adjudicación descartadas por implausibles en este run
        #: (C4.4). Lo lee el resumen del run; se reinicia en cada `fetch`.
        self._fechas_implausibles = 0
        #: Avisos descartados por no traer señal tecnológica (C4.1 / D24).
        #: El framework ya cuenta `descartadas` en total; este contador dice
        #: **por qué**, que es lo que hace accionable la cifra.
        self._sin_senal_tecnologica = 0
        #: Avisos cuya única señal era una keyword ambigua y el CPV la
        #: contradecía (:data:`KEYWORDS_AMBIGUAS`).
        self._ambigua_sin_cpv_ti = 0
        #: Expedientes con alguna fila de lote descartada por esa puerta, que mira el objeto
        #: y el CPV, y cada lote trae los suyos; con ``solo_cpv``, todos los que tienen lotes.
        #: Lo lee ``scraper.connectors.base``.
        self.con_lotes_descartados: set[str] = set()
        #: Registros sin ficha PSCP de la que sacar una clave estable
        #: (:func:`_natural_id`): no se pueden upsertar sin pisar otros.
        self._sin_identificador = 0

    # ── fetch ────────────────────────────────────────────────────────────

    @property
    def _resource_url(self) -> str:
        return f"https://{self.domain}/resource/{self.dataset_id}.json"

    def _since(self, cursor: dict[str, object] | None) -> str:
        """Punto de partida del fetch.

        Con cursor persistido, devuelve el valor de ``last_seen_updated`` tal
        cual (sin solape de días): la continuidad exacta la da
        ``last_entry_id`` como desempate en ``fetch()``, así que reconsultar
        un día entero de más es puro trabajo redundante. Sin cursor (primer
        run), usa ``default_lookback_days`` como fecha de arranque.

        Nota histórica (bug corregido 2026-07-12): la versión anterior
        truncaba ``last_seen_updated`` a solo fecha (``[:10]``) antes de
        restar el día de solape. Contra un dataset con una republicación
        masiva (~1.86M filas comparten el mismo ``:updated_at`` de un solo
        día), esa truncación hacía que el cursor persistido NUNCA superara
        esa fecha -- cada run reconsultaba exactamente el mismo punto de
        partida sin avanzar nunca, agotando el timeout del step sin progreso
        neto. Ver ``_max_pub_date``/``_max_pub_id`` en ``fetch()``.
        """
        from datetime import UTC, datetime, timedelta

        if self.desde is not None:
            return self.desde
        last = (cursor or {}).get("last_seen_updated")
        if last:
            return str(last)
        start = datetime.now(UTC) - timedelta(days=self.default_lookback_days)
        return start.strftime("%Y-%m-%d")

    def fetch(self, cursor: dict[str, object] | None) -> Iterator[RawNotice]:
        if not self.dataset_id:
            raise RuntimeError(
                "PSCP_DATASET_ID no configurado. Validá el dataset contra la API "
                "viva con `python scripts/probe_pscp.py` y fijalo por entorno "
                "(regla operativa del RFC 20260611-1)."
            )
        since = self._since(cursor)
        headers = {"X-App-Token": self.app_token} if self.app_token else {}
        page_num = 0
        total_seen = 0
        # Paginación por cursor (:updated_at, :id), NO por $offset: medido en
        # vivo contra el dataset real (2026-07-10), la página 1 (offset=0)
        # tarda ~2s pero la página 2 (offset=1000) tarda ~5 MINUTOS -- $offset
        # en Socrata degrada ~O(offset), porque el backend recorre y descarta
        # todas las filas anteriores en vez de saltar directo. Con cursor por
        # clave (arbitro estable :id, que Socrata expone para toda fila y
        # nunca cambia) cada página cuesta ~1-2s sin importar cuán avanzado
        # esté el recorrido -- imprescindible para un dataset de ~1.86M filas
        # (republicación completa detectada el mismo día).
        last_updated = since
        # Retoma el desempate exacto de la corrida anterior si el cursor
        # tiene last_seen_updated (persistido por new_cursor() tras el fix
        # del 2026-07-12). Sin él (cursor viejo pre-fix, o primer run con
        # lookback_days), arranca con '>=' simple -- correcto pero puede
        # reprocesar la última "marca" ya vista una vez (idempotente, el
        # upsert lo absorbe).
        last_id = (
            str((cursor or {}).get("last_entry_id") or "")
            if (cursor or {}).get("last_seen_updated") and not self.relectura
            else ""
        )
        log.info("pscp_fetch_start", dataset=self.dataset_id, since=since)
        while True:
            page_num += 1
            if last_id:
                where = (
                    f"{_CURSOR_FIELD} > '{last_updated}' OR "
                    f"({_CURSOR_FIELD} = '{last_updated}' AND :id > '{_soql_escape(last_id)}')"
                )
            else:
                where = f"{_CURSOR_FIELD} >= '{last_updated}'"
            if self.solo_cpv:
                # `codi_cpv` lista los códigos separados por `||`.
                where = f"({where}) AND ({_filtro_cpv(self.solo_cpv)})"
            resp = _pedir_pagina(
                self._session,
                self._resource_url,
                params={
                    # Incremental sobre el campo de sistema Socrata: cada fila
                    # del dataset es una publicación de fase con SU campo de
                    # fecha (anunci/adjudicació/formalització…); :updated_at
                    # es el único común a todas y nunca nulo. :id es el
                    # desempate estable para la paginación por cursor.
                    # El wildcard debe ir primero: SoQL rechaza con 400 la
                    # combinación "<campo_sistema>, *" (orden invertido) —
                    # sintaxis documentada: https://dev.socrata.com/docs/queries/select.html
                    "$select": f"*, {_CURSOR_FIELD}, :id",
                    "$where": where,
                    "$order": f"{_CURSOR_FIELD} ASC, :id ASC",
                    "$limit": str(_PAGE_SIZE),
                },
                headers=headers,
            )
            records = resp.json()
            log.info(
                "pscp_fetch_page",
                page=page_num,
                records=len(records) if isinstance(records, list) else 0,
                total_seen=total_seen,
            )
            if not isinstance(records, list) or not records:
                break
            total_seen += len(records)
            for record in records:
                if not isinstance(record, dict):
                    continue
                natural_id = _natural_id(record)
                if not natural_id:
                    self._sin_identificador += 1
                    continue
                # Timestamp completo (NO truncar a fecha): el $order
                # ":updated_at ASC, :id ASC" garantiza que el stream es
                # monótono no-decreciente, así que basta con quedarse con la
                # última marca/id vistos. Truncar a fecha fue el bug que
                # dejaba el cursor pegado a un día con millones de filas.
                marca = str(record.get(_CURSOR_FIELD) or "") or _date(record, "fecha_publicacion")
                record_id = str(record.get(":id") or "")
                if marca and (self._max_pub_date is None or marca >= self._max_pub_date):
                    self._max_pub_date = marca
                    self._max_pub_id = record_id
                yield RawNotice(natural_id=natural_id, payload=record)
            last_record = records[-1]
            last_updated = str(last_record.get(_CURSOR_FIELD) or last_updated)
            last_id = str(last_record.get(":id") or "")
            if len(records) < _PAGE_SIZE:
                break
            time.sleep(_PAGE_PAUSE_S)

    def releer(
        self,
        ids_externos: Sequence[str],
        *,
        presupuesto_s: float,
        reloj: Callable[[], float] = time.monotonic,
    ) -> list[ParsedTender]:
        """Todas las filas publicadas de esos expedientes, sin tocar el cursor.

        Una por lote y por fase: ``escribir_relectura`` se queda con la última fase y
        junta sus lotes.

        Una petición por expediente, por su ``codi_expedient``: la ficha, que es lo
        que lo identifica, va dentro de una URL por la que el dataset no filtra. El
        código se repite entre órganos, así que se comprueba la clave entera. Lo
        que no quepa en el presupuesto lo pide la pasada siguiente
        (``scraper.reportes_dato``).
        """
        inicio = reloj()
        encontrados: list[ParsedTender] = []
        for id_externo in ids_externos:
            natural_id = id_externo.removeprefix(f"{SOURCE_ID}:")
            _, _, expediente = natural_id.partition(":")
            if not expediente:
                continue
            if reloj() - inicio >= presupuesto_s:
                log.info("pscp_relectura_sin_presupuesto", leidos=len(encontrados))
                break
            resp = _pedir_pagina(
                self._session,
                self._resource_url,
                params={
                    "$select": f"*, {_CURSOR_FIELD}, :id",
                    "$where": f"codi_expedient = '{_soql_escape(expediente)}'",
                    "$order": f"{_CURSOR_FIELD} DESC, :id DESC",
                    "$limit": str(_PAGE_SIZE),
                },
                headers={"X-App-Token": self.app_token} if self.app_token else {},
            )
            for record in resp.json():
                if _natural_id(record) == natural_id:
                    parsed = self.parse(RawNotice(natural_id=natural_id, payload=record))
                    if parsed is not None:
                        encontrados.append(parsed)
        return encontrados

    def leer_organismos(self) -> list[FilaAdscripcion]:
        """Todos los organismos del dataset, agrupados por el servidor en una petición."""
        campos = ",".join(_CAMPOS_ORGANISMO)
        resp = _pedir_pagina(
            self._session,
            self._resource_url,
            params={"$select": campos, "$group": campos, "$limit": "50000"},
            headers={"X-App-Token": self.app_token} if self.app_token else {},
        )
        ahora = now_utc_iso()
        filas = [f for r in resp.json() if (f := adscripcion_de_registro(r, ahora)) is not None]
        # Tres de 1.965 salen en dos ámbitos (2026-12-30); si uno trae departamento, ese vale.
        return list({f.clave: f for f in sorted(filas, key=lambda f: len(f.cadena))}.values())

    # ── parse ────────────────────────────────────────────────────────────

    def parse(self, raw: RawNotice) -> ParsedTender | None:
        record = raw.payload
        titulo = _text(record, "titulo")
        if not titulo:
            return None  # sin objeto de contrato no hay nada que indexar

        cpv_crudo = _text(record, "cpv")

        # C4.1 / D24 — el conector acota al universo tecnológico.
        #
        # Hasta 2026-09 este parser persistía el aviso **aunque no encontrara
        # ninguna keyword**: 683.000 filas con un 0,46 % de positivos. Ese corpus
        # no es dato de más, es el que ahoga al clasificador SAP — un modelo
        # entrenado sobre él aprende a decir «no» y acierta el 99,5 % de las
        # veces sin discriminar nada.
        #
        # El descarte lo cuenta el framework (`ConnectorResult.descartadas`) y
        # acaba en `source_ingestion_health.discarded`, así que la decisión es
        # medible en el siguiente run en vez de invisible.
        #
        # Se pasa solo el objeto del contrato, no `denominacio`, que se guarda
        # como descripción: medido el 2026-12-25 sobre 48.000 filas, sumarla
        # admitiría 34 más, y la purga del censo
        # (`scripts/purgar_pscp_sin_tecnologia.py`) decide con el título.
        #
        # La puerta recibe el CPV **crudo**, con todos sus códigos: la
        # corroboración de las keywords ambiguas mira si alguno es de TI, y
        # quedarse con el primero la haría depender del orden de la lista.
        #
        # Desde el 2026-09-26 entra también lo que no casa con el diccionario
        # pero trae CPV 48/72 (`MOTIVO_CPV_TI`), sin `tecnologia`: TI sin
        # familia, como el `cpv_ti_universe` de PLACSP.
        senal = senal_tecnologica(titulo, cpv_crudo)
        if not senal.admitida:
            if senal.motivo == MOTIVO_AMBIGUA_SIN_CPV_TI:
                self._ambigua_sin_cpv_ti += 1
            else:
                self._sin_senal_tecnologica += 1
            log.debug("pscp_descartado", motivo=senal.motivo, expediente=raw.natural_id)
            # Los menores agregados son un millón de filas «con lote», y ninguna desierta.
            if _text(record, "lote") and _fase_to_estado(_text(record, "fase")) != "AGR":
                self.con_lotes_descartados.add(f"{SOURCE_ID}:{raw.natural_id}")
            return None
        tecnologias = senal.tecnologias
        keywords = senal.keywords

        # Lo demás se extrae después de la puerta: descarta ~99 % de las filas
        # del dataset, y plegar el estado o leer los importes de una fila que
        # no se va a guardar era trabajo tirado.
        organo = _text(record, "organo")
        estado = _fase_to_estado(_text(record, "fase"))
        cpv = cpv_crudo
        if cpv:
            cpv = cpv.split(",")[0].split(";")[0].strip() or None
        importes = _importes(record)

        nuts = (_text(record, "nuts") or _NUTS_CATALUNYA).upper()
        ccaa = nuts_to_ccaa(nuts) or nuts_to_ccaa(_NUTS_CATALUNYA)

        lic = Licitacion(
            id_externo=f"{SOURCE_ID}:{raw.natural_id}",
            titulo=titulo[:500],
            descripcion=_denominacion(record, titulo),
            organo_contratacion=organo,
            importe=importes["importe"],
            importe_base_sin_iva=importes.get("importe_base_sin_iva"),
            importe_con_iva=importes.get("importe_con_iva"),
            valor_estimado=importes.get("valor_estimado"),
            importe_tipo=importes["importe_tipo"],
            cpv=cpv,
            tipo_contrato=_text(record, "tipo_contrato"),
            estado=estado,
            fecha_publicacion=_date(record, "fecha_publicacion"),
            fecha_limite=_date(record, "fecha_limite"),
            fecha_actualizacion_fuente=_marca_actualizacion(record),
            url=_text(record, "url"),
            raw_keywords=",".join(keywords) or None,
            tecnologia=",".join(tecnologias) or None,
            nuts_code=nuts,
            ccaa=ccaa,
            inclusion_reason=(
                INCLUSION_CPV_TI if senal.motivo == MOTIVO_CPV_TI else "regional_source_record"
            ),
            analysis_universe="pscp_observed",
            sistema_contratacion=_SISTEMA_CONTRATACION.get(
                (_text(record, "sistema") or "").casefold()
            ),
            procedimiento=codigo_procedimiento(_text(record, "procedimiento")),
            tramitacion=_TRAMITACION.get((_text(record, "tramitacion") or "").casefold()),
            fondos_codigos=_fondos(record),
            **_vigencia(record),
            fuente=SOURCE_ID,
        )

        lote_crudo = _text(record, "lote")
        lote_numero = (
            re.sub(r"^(?:lote|lot)\s*", "", lote_crudo, flags=re.IGNORECASE).strip() or None
            if lote_crudo
            else None
        )
        lotes: list[Lote] = []
        if lote_numero is not None:
            lotes.append(
                Lote(
                    licitacion_id=lic.id_externo,
                    numero=lote_numero,
                    titulo=_text(record, "denominacion"),
                    importe=importes["importe"],
                    cpv=cpv,
                )
            )
            if self.solo_cpv:
                # La consulta no trae los lotes con otro CPV: pueden existir y no se sabe.
                self.con_lotes_descartados.add(lic.id_externo)

        adjudicaciones: list[Adjudicacion] = []
        repartidos = adjudicatarios_de_la_fila(
            _text(record, "adjudicatario"),
            _text(record, "nif_adjudicatario"),
            _text(record, "importe_adjudicacion"),
        )
        if repartidos:
            n_ofertas = entero_publicado(_number(record, "n_ofertas"))
            fecha_adjudicacion = self._fecha_adjudicacion_plausible(
                _date(record, "fecha_adjudicacion"),
                respaldo=lic.fecha_publicacion,
                expediente=raw.natural_id,
            )
            adjudicaciones = [
                Adjudicacion(
                    licitacion_id=lic.id_externo,
                    nombre=nombre,
                    nif=nif,
                    importe_adjudicado=importe,
                    fecha_adjudicacion=fecha_adjudicacion,
                    n_ofertas_recibidas=n_ofertas,
                    nuts_code=nuts,
                    ccaa=ccaa,
                    lote_numero_raw=lote_numero,
                )
                for nombre, nif, importe in repartidos
            ]
        sin_adjudicar: list[ResultadoSinAdjudicar] = []
        resultado = _text(record, "resultado") or ""
        if motivo := _MOTIVO_SIN_ADJUDICAR.get(resultado.casefold()):
            fecha = _date(record, "fecha_sin_adjudicar")
            sin_adjudicar.append(
                ResultadoSinAdjudicar(
                    licitacion_id=lic.id_externo,
                    motivo=motivo,
                    lote_numero=lote_numero or "",
                    descripcion=resultado,
                    fecha=fecha if es_fecha_plausible(fecha) else None,
                    num_ofertas=entero_publicado(_number(record, "n_ofertas")),
                )
            )
        return ParsedTender(
            licitacion=lic,
            adjudicaciones=adjudicaciones,
            sin_adjudicar=sin_adjudicar,
            lotes=lotes,
            acumular_lotes=lote_numero is not None,
            adscripcion=(
                adscripcion_de_registro(record, lic.fecha_actualizacion_fuente)
                if lic.fecha_actualizacion_fuente
                else None
            ),
        )

    def _fecha_adjudicacion_plausible(
        self, fecha: str | None, *, respaldo: str | None, expediente: str
    ) -> str | None:
        """Descarta la fecha de adjudicación si no es plausible (C4.4).

        Este conector es el origen conocido de las 47 filas con
        `fecha_adjudicacion` imposible medidas contra producción el 2026-09-03:
        la mayoría son `1899-12-30`, el cero de la epoch de Excel — así es como
        PSCP exporta una celda vacía. Pasan cualquier validación de formato
        porque tienen cuatro cifras y parsean bien.

        Se corta **aquí** y no en el SQL del dataset porque aquí se sabe de dónde
        viene el valor: en `db/repositories/ml_dataset.py` ya es una fecha sin
        procedencia y el filtro tendría que adivinar. Cortar en el origen deja
        además el contador en el resumen del run, donde alguien lo mira.

        Cuando la fecha no es plausible se cae al respaldo (la publicación), que
        es lo que este parser ya hacía cuando el campo venía vacío. No se
        inventa nada: se trata un `1899-12-30` como lo que es, un vacío.
        """
        if fecha is not None and not es_fecha_plausible(fecha):
            self._fechas_implausibles += 1
            log.warning(
                "pscp_fecha_adjudicacion_implausible",
                expediente=expediente,
                fecha=fecha,
                anio_minimo=ANIO_MINIMO_PLAUSIBLE,
            )
            return respaldo
        return fecha or respaldo

    def contadores_de_descarte(self) -> dict[str, int]:
        """Descartes de este run, por motivo (C4.1, C4.4).

        Los lee `run_connector` y acaban en el resumen del run. `descartadas` a
        secas no distingue el acotado al universo tecnológico —que es la
        decisión D24 funcionando— de un parser roto que devuelve `None` para
        todo, y las dos cifras se parecen mucho desde fuera.
        """
        return {
            "pscp_sin_senal_tecnologica": self._sin_senal_tecnologica,
            "pscp_keyword_ambigua_sin_cpv_ti": self._ambigua_sin_cpv_ti,
            "pscp_fechas_implausibles": self._fechas_implausibles,
            "pscp_sin_identificador": self._sin_identificador,
        }

    # ── documentos ───────────────────────────────────────────────────────

    def completar_documentos(self) -> None:
        """Tras la ingesta: pliegos y condiciones de los expedientes, y su anuncio TED.

        Las convocatorias vigentes primero y, detrás, los expedientes cerrados
        que cambiaron de fase. El dataset de Socrata no trae adjuntos, criterios,
        solvencia, garantía ni lotes; la ficha
        pública del anuncio de cada expediente sí
        (``scraper.documentos_plataforma.completar_documentos_pscp``).
        No depende del lote del run sino de la BD: así cubre también lo que se
        ingirió antes de que existiera este paso. Al final, quién se presentó a
        los ya adjudicados (``scraper.actas_plataforma``).
        """
        from scraper.actas_plataforma import completar_actas
        from scraper.documentos_plataforma import completar_documentos_pscp

        resumen = completar_documentos_pscp(presupuesto_s=PRESUPUESTO_DOCUMENTOS_S)
        log.info("pscp_documentos_completados", **resumen.as_dict())
        completar_actas("pscp")

    # ── cursor ───────────────────────────────────────────────────────────

    def new_cursor(self) -> dict[str, object] | None:
        # Filtrada por CPV, la marca más alta vista no dice nada de las filas de
        # otras familias que quedan detrás: moverla las saltaría para siempre. La de
        # una relectura puede ser anterior a la guardada, y la haría retroceder.
        if self._max_pub_date is None or self.solo_cpv or self.relectura:
            return None
        return {"last_seen_updated": self._max_pub_date, "last_entry_id": self._max_pub_id}


def ejecutar(
    *,
    dataset_id: str | None = None,
    desde: str | None = None,
    solo_cpv: tuple[str, ...] = (),
    solo_existentes: bool = False,
) -> ConnectorRunResult | None:
    """Una pasada incremental de PSCP; ``None`` si la fuente está apagada.

    Con ``desde`` es una relectura: escribe solo si llega al final y no mueve el cursor.
    ``solo_existentes`` deja fuera los expedientes que no están en la base.

    Sin dataset configurado la fuente está APAGADA, no rota (S2.5): se declara
    ``disabled`` en ``ops_events``, que es lo que lee el chequeo de frescura
    del healthcheck para distinguir «apagada» de «muerta».
    La usan ``main`` y el carril diario del worker
    (``scheduler/jobs/daily_atom.py``). No abre ni cierra la BD: el worker
    comparte el pool con la cola, y ``close_pool()`` se la llevaría por delante.
    """
    from scraper.connectors.base import record_source_disabled, run_connector

    dataset = dataset_id or settings.PSCP_DATASET_ID
    if not dataset:
        record_source_disabled(
            SOURCE_ID,
            motivo=(
                "PSCP_DATASET_ID no configurado; validá el dataset con "
                "`python scripts/probe_pscp.py` y fijalo por entorno"
            ),
        )
        return None
    return run_connector(
        PscpConnector(
            dataset_id=dataset, solo_cpv=solo_cpv, desde=desde, solo_existentes=solo_existentes
        )
    )


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Ingesta PSCP Catalunya (Socrata)")
    parser.add_argument("--desde", help="Fecha inicial YYYY-MM-DD (ni usa ni mueve el cursor)")
    parser.add_argument("--dataset", help="Override de PSCP_DATASET_ID")
    parser.add_argument(
        "--solo-cpv",
        default="",
        help="Prefijos CPV separados por coma: solo las filas con alguno (no mueve el cursor)",
    )
    args = parser.parse_args(argv)
    solo_cpv = tuple(c.strip() for c in args.solo_cpv.split(",") if c.strip())

    from scraper.connectors.base import correr_cli

    return correr_cli(
        lambda: ejecutar(dataset_id=args.dataset, desde=args.desde, solo_cpv=solo_cpv)
    )


if __name__ == "__main__":
    raise SystemExit(main())
