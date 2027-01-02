"""La puerta tecnológica: si un aviso es tecnología y con qué etiquetas.

Nació en el conector de PSCP (C4.1 / D24, endurecida el 2026-09-26) y desde el
2026-09-27 decide también en PLACSP (`scraper.codice_parser.parse_entry`): la
corroboración por CPV de las keywords ambiguas no depende de la fuente, y con la
regla solo en PSCP, «mantenimiento correctivo de ascensores» entraba en PLACSP
como `DESARROLLO`. Es la misma función en el conector de PSCP, en la purga del
censo (`scripts/purgar_pscp_sin_tecnologia.py`) y en PLACSP, a propósito: lo
que queda en la base de datos es lo que cualquiera de las tres admitiría hoy.

`scraper.connectors.pscp` re-exporta estos nombres, que la purga y los tests
importan de allí.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from config import CPV_PREFIXES_TI, CPV_PREFIXES_UNIVERSO
from config.constants import CPV_PREFIXES_OTRO_SECTOR, CPV_PREFIXES_OTRO_SECTOR_SALVO
from config.keywords import KEYWORDS_AMBIGUAS as KEYWORDS_AMBIGUAS
from config.keywords import etiquetas_con_senal_firme
from scraper.filters import matches_technology
from services.tecnologias_diccionario import sin_automaticos

# ── Puerta tecnológica (C4.1 / D24, endurecida 2026-09-26) ──────────────────
#
# El conector solo persiste lo que casa con el diccionario de tecnologías. Con
# eso solo, en producción seguían entrando falsos positivos que un vistazo a la
# fila delata: medido el 2026-09-26, de 3.268 filas de PSCP con `tecnologia`,
# 1.318 no traían ningún CPV 48/72, y la mitad larga eran estas.
#
# Las keywords que casan fuera de TI son `config.keywords.KEYWORDS_AMBIGUAS`
# (re-exportada aquí): una fila cuya ÚNICA señal son keywords de esa lista
# necesita que el CPV lo corrobore (:func:`senal_tecnologica`), porque los
# contratos menores traen CPV absurdos a menudo (licencias de Office 365
# codificadas como obra de puentes, 45221119) y una keyword firme basta.


#: Un CPV de 8 cifras, con o sin dígito de control y con cualquier separador:
#: PSCP publica `codi_cpv` como `72267000-4||72262000-9`.
_CPV_CODIGO = re.compile(r"(?<!\d)\d{8}(?!\d)")

#: Apóstrofos tipográficos que la PSCP usa tanto como el recto. El diccionario
#: escribe `d'aplicacions` con el recto, así que «desenvolupament d'aplicacions»
#: con la comilla curva (U+2019) —la forma más habitual en los títulos de la
#: PSCP— no casaba nunca. Van como escapes porque son justo los
#: caracteres que un editor confunde con el recto.
_APOSTROFOS = str.maketrans({"\u2019": "'", "\u2018": "'", "\u02bc": "'", "\u00b4": "'", "`": "'"})

#: Corroboración de una keyword ambigua: software y servicios TI
#: (`CPV_PREFIXES_TI`, 48/72), equipo informático (302) y su mantenimiento
#: (50312, 5032). Sin los tres últimos, el dry-run de la purga del 2026-09-26
#: descartaba «Ampliació Cabina Backup del CPD» (302) o «Manteniment
#: equipament hardware del CPD» (50312610).
_CPV_CORROBORA_AMBIGUA: tuple[str, ...] = (*CPV_PREFIXES_TI, "302", "50312", "5032")

#: Ambiguas que solo corrobora un CPV 48/72: casan con compras de material
#: informático que no son la tecnología que nombran. Con 302 volverían los
#: cables Lightning (Salesforce) y los ordenadores que el ICS compra con su
#: «CODI SAP». Concur es software como servicio: no lo corrobora un equipo.
_AMBIGUAS_ESTRICTAS: frozenset[str] = frozenset({"sap", "concur", "lightning"})

#: No son keywords porque sueltas casan en cualquier aviso, pero con un CPV de otro sector
#: dicen que se compra informática. En euskera se declina: «softwarearen».
_NOMBRA_INFORMATICA = re.compile(
    r"software|programari|\bsw\b|(?:almacenamiento|emmagatzematge) nas\b", re.IGNORECASE
)

#: «SAP» a secas también es la referencia de almacén: «Cod SAP 17301001».
_TRABAJO_EN_SAP = re.compile(
    r"\b(?:implanta|implementa|migra|actuali|licen|llic|consultor|soporte|suport|mante|manti)\w*"
    r"\s+(?:\w+\s+){0,3}sap\b(?!\W*\d)",
    re.IGNORECASE,
)

#: Keywords que con esos CPV nombran a menudo otra cosa. Las demás deciden: ante la duda,
#: entra. Salen de leer las 835 filas de otro sector guardadas el 2027-01-02, con
#: sus formas en las otras lenguas del diccionario.
_NOMBRAN_OTRA_COSA: tuple[tuple[tuple[str, ...], frozenset[str]], ...] = (
    (
        CPV_PREFIXES_OTRO_SECTOR,
        frozenset(
            {
                # El de un avión o un helicóptero, y los servicios sociales «de desarrollo».
                *("desarrollo evolutivo", "desenvolupament evolutiu"),
                *("desenvolvemento evolutivo", "garapen ebolutiboa"),
                *("servicios de desarrollo", "serveis de desenvolupament"),
                *("servizos de desenvolvemento", "garapen zerbitzuak"),
                # De combustible, de energía o de arena.
                *("sistema de almacenamiento", "sistema d'emmagatzematge"),
                *("sistema de almacenamento", "biltegiratze sistema"),
                # Se climatiza, se limpia o se construye.
                *("centro de datos", "centro de proceso de datos", "data center"),
                "datu zentroa",
                # «Dacia Docker», el Instituto Andaluz de la Mujer, una ayuda LEADER y los
                # contenedores de basura.
                *("docker", "iam", "dlp", "plataforma de contenedores"),
                "plataforma de contenidors",
                # Cómo se tramita el expediente, que algunos órganos ponen en el título.
                *("tramitación electrónica", "tramitació electrònica"),
                *("licitación electrónica", "licitació electrònica", "lizitazio elektronikoa"),
                *("contratación electrónica", "contractació electrònica"),
                *("kontratazio elektronikoa", "izapidetze elektronikoa"),
                *("expediente electrónico", "expedient electrònic", "espediente elektronikoa"),
                # El nombre de un órgano: la Agencia para la Administración Digital.
                *("administración digital", "administració digital"),
                *("administrazio digitala", "administración dixital"),
            }
        ),
    ),
    (
        # En una obra, el edificio o la subestación; en un seguro, lo asegurado.
        ("45", "66"),
        frozenset(
            {
                *("ciberseguridad", "ciberseguretat", "ciberseguridade"),
                *("zibersegurtasuna", "zibersegurtasun"),
                *("centro de operaciones de seguridad", "centre d'operacions de seguretat"),
                "centro de operacións de seguridade",
                *("inteligencia artificial", "intel·ligència artificial"),
                *("intelixencia artificial", "adimen artifiziala", "adimen artifizial"),
                "gis",
            }
        ),
    ),
    (
        # El de un equipo militar, un tren o una carretera.
        ("34", "42", "43", "45", "50"),
        frozenset(
            {
                *("mantenimiento evolutivo", "manteniment evolutiu", "mantemento evolutivo"),
                *("mantenimiento adaptativo", "manteniment adaptatiu", "mantemento adaptativo"),
                *("auditoría de seguridad", "auditoria de seguretat"),
                *("auditoría de seguridade", "segurtasun auditoretza"),
                *("interoperabilidad", "interoperabilitat", "interoperabilidade"),
            }
        ),
    ),
    (
        # Lo que se muda, se reparte o se recicla.
        ("60", "63", "90"),
        frozenset(
            {
                *("equipos informáticos", "equips informàtics", "ekipamendu informatikoa"),
                *("material informático", "material informàtic"),
            }
        ),
    ),
)

#: Motivos del veredicto. Los dos de descarte son también los contadores del
#: resumen del run (ver `PscpConnector.contadores_de_descarte`).
MOTIVO_ADMITIDA = "keyword"
#: Sin keyword, pero con CPV del universo de ingesta (`CPV_PREFIXES_UNIVERSO`:
#: software y servicios TI 48/72 y, desde 2026-10-30, telecomunicaciones 32). Es
#: la regla que PLACSP aplica desde 2026-09 (`cpv_ti_universe`): la LCSP limita
#: nombrar marcas en los pliegos, así que «Llicències Google Workspace» o
#: «Programari Factorial» no casan con el diccionario y son TI. Entran sin
#: `tecnologia`, es decir, fuera del universo que enseñan el Radar y la analítica.
MOTIVO_CPV_TI = "cpv_ti"
#: El CPV principal es de otro sector, pero entre los demás del proyecto hay uno 48/72. Va a
#: ``inclusion_reason`` porque la fila solo guarda el principal: sin el motivo, el reproceso
#: ``otro-sector`` retiraría lo que la ingesta vuelve a traer.
MOTIVO_OTRO_CPV_TI = "otro_cpv_ti"
MOTIVO_SIN_SENAL = "sin_senal_tecnologica"
MOTIVO_AMBIGUA_SIN_CPV_TI = "keyword_ambigua_sin_cpv_ti"


@dataclass(frozen=True, slots=True)
class SenalTecnologica:
    """Veredicto de la puerta sobre un aviso: si entra y con qué etiquetas."""

    motivo: str
    tecnologias: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()

    @property
    def admitida(self) -> bool:
        return self.motivo in (MOTIVO_ADMITIDA, MOTIVO_CPV_TI)


def codigos_cpv(cpv: str | None) -> list[str]:
    """Los códigos CPV de 8 cifras de un campo, sin dígito de control."""
    return _CPV_CODIGO.findall(cpv or "")


def _algun_cpv_con(cpv: str | None, prefijos: tuple[str, ...]) -> bool:
    return any(c.startswith(prefijos) for c in codigos_cpv(cpv))


def tiene_cpv_ti(cpv: str | None) -> bool:
    """¿Algún código del campo es de software o servicios TI (48/72)?"""
    return _algun_cpv_con(cpv, tuple(CPV_PREFIXES_TI))


def es_de_otro_sector(
    cpv_principal: str | None, titulo: str | None, descripcion: str | None = None
) -> bool:
    """El CPV principal es de otro sector y el texto no dice que se pida informática.

    Lo dicen la palabra «software», un trabajo en SAP y cualquier keyword que no sea
    ambigua ni nombre otra cosa con ese CPV.

    Lo preguntan PLACSP y TED antes de admitir un aviso, y el reproceso ``otro-sector``
    sobre lo guardado: por eso mira solo el CPV principal, que es el que se guarda. Quien
    tenga los demás mira antes si alguno es de software o servicios TI, salvo TED: su
    consulta ya los pide, así que lo lleva casi cualquier aviso. No lo preguntan PSCP ni
    los contratos menores, donde el CPV se rellena a menudo con cualquier cosa (317
    menores de alojamiento web llevan el de obra de edificios).
    """
    cpv = (cpv_principal or "").strip()
    if not cpv.startswith(CPV_PREFIXES_OTRO_SECTOR) or cpv.startswith(
        CPV_PREFIXES_OTRO_SECTOR_SALVO
    ):
        return False
    texto = f"{titulo or ''}\n{descripcion or ''}".translate(_APOSTROFOS)
    if _NOMBRA_INFORMATICA.search(texto) or _TRABAJO_EN_SAP.search(texto):
        return False
    no_deciden = KEYWORDS_AMBIGUAS.union(
        *(keywords for en, keywords in _NOMBRAN_OTRA_COSA if cpv.startswith(en))
    )
    _, coincidencias = matches_technology(texto)
    return all(
        kw.casefold() in no_deciden
        for keywords in sin_automaticos(coincidencias).values()
        for kw in keywords
    )


def _cpv_contradice(cpv: str | None, keywords: tuple[str, ...]) -> bool:
    """El CPV existe y ninguno de sus códigos corrobora estas keywords ambiguas.

    Sin CPV no hay contradicción: la fila conserva el beneficio de la duda,
    como antes de esta regla. Qué corrobora depende de la keyword: ver
    :data:`_CPV_CORROBORA_AMBIGUA` y :data:`_AMBIGUAS_ESTRICTAS`.
    """
    if not codigos_cpv(cpv):
        return False
    estricta = any(kw.casefold() in _AMBIGUAS_ESTRICTAS for kw in keywords)
    prefijos = tuple(CPV_PREFIXES_TI) if estricta else _CPV_CORROBORA_AMBIGUA
    return not _algun_cpv_con(cpv, prefijos)


def senal_tecnologica(titulo: str | None, cpv: str | None) -> SenalTecnologica:
    """Decide si un aviso es tecnología. La usan PSCP, PLACSP y la purga.

    Es **la misma función** en los dos sitios a propósito: la purga del censo
    histórico (`scripts/purgar_pscp_sin_tecnologia.py`) deja en la base de datos
    exactamente lo que el conector admitiría hoy, ni una fila más ni una menos.

    Reglas, en orden:

    1. Si el título casa con el diccionario vigente (`matches_technology`, con
       los apóstrofos tipográficos normalizados), entra con sus etiquetas. Los
       términos añadidos solos (`services.tecnologias_auto`) no cuentan si el
       CPV los contradice, y las reglas 2 y 3 no los miran: suman su etiqueta,
       pero ni salvan un aviso ni tiran una etiqueta puesta a mano…
    2. …salvo que todo lo que casó esté en :data:`KEYWORDS_AMBIGUAS` y el CPV
       la contradiga (:func:`_cpv_contradice`).
    3. Si casó alguna keyword firme, las etiquetas sostenidas solo por
       ambiguas se caen (:func:`config.keywords.etiquetas_con_senal_firme`):
       «mantenimiento correctivo de SAP S/4HANA» es `SAP`, no `SAP,DESARROLLO`.
       Con CPV 48/72, `sap` a secas no se cae: «ERP SAP» es `ERP,SAP`.
    4. Si no casa nada, entra **sin etiquetas** cuando algún CPV es del
       universo de ingesta, 48/72/32 (:data:`MOTIVO_CPV_TI`); si tampoco, se
       descarta.
    """
    texto = (titulo or "").translate(_APOSTROFOS)
    _, todas = matches_technology(texto, None)
    puestas = sin_automaticos(todas)
    automaticas: dict[str, set[str]] = {}
    if not _cpv_contradice(cpv, ()):
        resto = {tec: set(kws) - set(puestas.get(tec, ())) for tec, kws in todas.items()}
        automaticas = {tec: kws for tec, kws in resto.items() if kws}
    if not puestas and not automaticas:
        if _algun_cpv_con(cpv, tuple(CPV_PREFIXES_UNIVERSO)):
            return SenalTecnologica(MOTIVO_CPV_TI)
        return SenalTecnologica(MOTIVO_SIN_SENAL)
    # Las puestas a mano se deciden como si las automáticas no estuvieran.
    puestas = etiquetas_con_senal_firme(puestas, cpv_ti=tiene_cpv_ti(cpv))
    keywords = tuple(sorted({kw for kws in puestas.values() for kw in kws}))
    solo_ambiguas = all(kw.casefold() in KEYWORDS_AMBIGUAS for kw in keywords)
    if puestas and solo_ambiguas and _cpv_contradice(cpv, keywords):
        return SenalTecnologica(MOTIVO_AMBIGUA_SIN_CPV_TI, keywords=keywords)
    return SenalTecnologica(
        MOTIVO_ADMITIDA,
        tuple(sorted({*puestas, *automaticas})),
        tuple(sorted({*keywords, *(kw for kws in automaticas.values() for kw in kws)})),
    )
