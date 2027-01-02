"""Contraste entre la ficha del pliego y la capacidad declarada (S2.3).

La ficha (``shared/tender_facts.py``) sabe qué exige el pliego y con qué cita
lo exige. El perfil de capacidad (S2.2) sabe qué puede acreditar la
organización. Este módulo cruza lo uno con lo otro y responde, por requisito,
``cumple | no_cumple | desconocido``.

Tres reglas que no se negocian, porque son la diferencia entre ayudar a decidir
y decidir por alguien:

1. **Ningún ``cumple`` sin una fuente que se pueda comprobar.** Si el hecho
   del pliego llega sin cita (``EvidenceRef``), el veredicto baja a
   ``desconocido`` aunque el dato de la organización encaje: afirmar que se
   cumple un requisito que nadie puede ir a leer al PDF es exactamente el tipo
   de dato fabricado que este producto no publica. Si el veredicto sale de
   comparar una cifra (importe, años, personas), la cita tiene que traerla:
   sin ella tampoco hay ``no_cumple``. Y al revés: si la cita trae una cifra y
   la ficha no, el dato no se leyó o la cita lo contradecía
   (``services/rag/ficha_vigente.py``); no es que no se pida. La otra fuente admitida es
   la **publicación oficial** (v148): el requisito sale del anuncio de PLACSP
   o de la PSCP, que es público y está enlazado, y el ítem lo declara con
   ``fuente="placsp"`` o ``"pscp"``.
2. **``desconocido`` es una respuesta de primera.** Se contesta cuando la ficha
   no extrajo el hecho *o* cuando la organización no rellenó el campo. No hay
   valor por defecto optimista ni pesimista: no saber se dice.
3. **Esto no cierra nada.** El resultado es una propuesta para la pestaña
   Decisión; quien marca go/no-go es una persona.

**Por familia, la fuente oficial manda** (v148). Cuando la publicación oficial
trae requisitos de solvencia económica o técnica, se contrastan esos y no los
de la ficha LLM de esa familia: mezclar las dos contaría el mismo requisito dos
veces con dos redacciones. La familia sin dato oficial sigue con la ficha, y
cada familia dice de cuál sale (``fuente``). El anuncio de la PSCP solo desplaza
a la ficha en la económica y si cifra el volumen de negocios: muchos órganos
escriben en él «consultar PCAP», y la ficha trae el umbral con su cita. La
técnica del anuncio solo cuenta cuando no hay ficha. La clasificación empresarial no
entra: el perfil de capacidad no la declara.

El golden ``tests/fixtures/golden_go_no_go.jsonl`` fija el veredicto esperado
por familia en diez fichas escritas a mano. Está escrito a mano **a propósito**:
un golden generado desde la salida de este módulo solo probaría que el módulo
hace lo que hace.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import date
from functools import partial
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

from db.connection import lecturas_agrupadas
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.organization_capabilities import (
    OrganizationCapabilitiesRepository,
    seal_checklist_evaluated,
)
from db.repositories.pursuits import PursuitRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from observability.logging import get_logger
from services.condiciones_oficiales import VOLUMEN_NEGOCIOS, condiciones_oficiales
from services.normalization import fold_text
from services.normas import (
    ENS,
    Norma,
    basta_una,
    categoria_en_duda,
    misma_norma,
    normas_de,
    plegar,
    sin_acreditar,
)
from services.organizations import alcance_resuelto
from services.rag.ficha_vigente import ficha_vigente
from services.rag.valor_en_cita import escrito, trae_cifra
from shared.dates import fecha_de_plazo, hoy_peninsular
from shared.dto import (
    CondicionesOficiales,
    OrganizationCapabilities,
    OrganizationCertification,
    OrganizationReferencia,
    OrganizationTeamProfile,
)
from shared.numeric import formatear_euros, importes_en_texto
from shared.tender_facts import (
    CertificationRequirement,
    EvidenceRef,
    TeamRequirement,
    TenderFactSheet,
    TenderFactSheetRecord,
)

log = get_logger(__name__)

_capabilities_repo = OrganizationCapabilitiesRepository()
_pursuit_repo = PursuitRepository()
_fact_sheets_repo = TenderFactSheetsRepository()
_lic_repo = LicitacionRepository()

#: Se sube cuando la misma ficha pasa a dar otro veredicto, para que se vuelva a sellar.
_VERSION_REGLAS = "2"

ChecklistVeredicto = Literal["cumple", "no_cumple", "desconocido"]

#: De dónde sale un requisito: la ficha LLM del pliego (con citas) o la
#: publicación oficial de PLACSP o de la PSCP (v148, `shared.dto.CondicionesOficiales`).
ChecklistFuente = Literal["pliego", "placsp", "pscp"]

#: Las cuatro familias de ``TenderFactSheet`` que el perfil de capacidad puede
#: contrastar. Las demás (lotes, criterios, plazos…) describen el expediente,
#: no un requisito que la organización acredite o deje de acreditar.
ChecklistFamilia = Literal[
    "certifications",
    "economic_solvency",
    "technical_solvency",
    "team_requirements",
]

FAMILIAS: tuple[ChecklistFamilia, ...] = get_args(ChecklistFamilia)

_ETIQUETAS: dict[ChecklistFamilia, str] = {
    "certifications": "Certificaciones",
    "economic_solvency": "Solvencia económica",
    "technical_solvency": "Solvencia técnica",
    "team_requirements": "Equipo requerido",
}

_SIN_EVIDENCIA = (
    "El pliego exige este requisito pero la ficha no trae ninguna cita "
    "verificable, así que no se afirma que se cumpla."
)

_OTRA_SOLVENCIA_RE = re.compile(
    # «Software seguro» y «entidades de crédito» no son otra solvencia.
    r"\b(?:(?<!software )(?<!sector )seguros?|asseguranc(?:a|es)|polizas?|polissa|polisses|rc"
    r"|responsabili(?:dad|tat) civil|patrimonio?|(?:fondos|recursos) propios"
    r"|(?:fons|recursos) propis|capital (?:social|minimo)|aval(?:es|s)?"
    r"|(?<!entidades de )credit(?:os?|s)?|(?:instituciones|entidades) financieras"
    r"|(?:activo|actiu) corri?ente?|ratio(?:s|a|ak)?|aseguru\w*|asegurantza\w*|ondare\w*"
    r"|erantzukizun zibil\w*|berezko funts\w*|funts propio\w*)\b"
)
#: Lo que une una solvencia con la que viene detrás.
_UNION_RE = re.compile(
    r"\b([yeiou]|ou|edo|eta|ademas|alternativamente|en su defecto)\b"
    r"(?:\W|\b(?:bien|alternativamente|ademas|tambien|en su defecto|una?|el|la|con|de|seguro)\b)*$"
)
_VOLUMEN_RE = re.compile(
    r"\b(?:volum(?:en|e)?|ingresos|factur(?:acion?|ad[oa]s?|ar)|cifra (?:\w+ ){0,3}de negocios?"
    r"|xifra (?:\w+ ){0,3}de negocis?|bolumen\w*|fakturazio\w*)\b"
)


class ChecklistItem(BaseModel):
    """Un requisito del pliego contrastado con el perfil de la organización."""

    model_config = ConfigDict(extra="forbid")

    familia: ChecklistFamilia
    #: El requisito tal y como lo describe la ficha, para que quien lee el
    #: veredicto vea contra qué se contrastó sin abrir el pliego.
    requisito: str
    veredicto: ChecklistVeredicto
    #: Por qué ese veredicto, en castellano y citando el dato que lo decide.
    motivo: str
    #: Citas del pliego. Vacía obliga a ``desconocido`` (regla 1 del módulo).
    evidencia: list[EvidenceRef] = Field(default_factory=list)
    #: Qué dato del perfil se usó, o ``None`` si no había ninguno que usar.
    dato_organizacion: str | None = None
    #: Al dato que se usó le falta algo que solo puede completar la organización.
    falta_declarar: bool = False
    #: De dónde sale el requisito. Con ``placsp`` la evidencia es la
    #: publicación oficial (``GoNoGoChecklist.condiciones_actualizadas``), no
    #: una cita del pliego, y ``evidencia`` va vacía.
    fuente: ChecklistFuente = "pliego"


class ChecklistFamiliaResultado(BaseModel):
    """Veredicto agregado de una familia y los requisitos que lo componen."""

    model_config = ConfigDict(extra="forbid")

    familia: ChecklistFamilia
    etiqueta: str
    #: El peor de sus ítems: ``no_cumple`` > ``desconocido`` > ``cumple``. Una
    #: familia con un requisito incumplido no es «casi cumple».
    veredicto: ChecklistVeredicto
    items: list[ChecklistItem] = Field(default_factory=list)
    #: La ficha no extrajo ningún requisito de esta familia. Su único ítem es
    #: entonces el aviso que lo dice, no un requisito del pliego, y la pantalla
    #: lo agrupa en una línea en vez de pintarlo como un requisito sin
    #: contrastar.
    sin_hechos: bool = False
    #: Fuente de los requisitos de esta familia: nunca se mezclan las dos.
    fuente: ChecklistFuente = "pliego"


class GoNoGoChecklist(BaseModel):
    """Contraste completo de una oportunidad contra la capacidad declarada."""

    model_config = ConfigDict(extra="forbid")

    licitacion_id: str
    organization_id: int = Field(ge=1)
    #: Estado de la ficha (``pending``, ``extracted``…) o ``None`` si no hay
    #: ficha todavía. Sin ficha, las cuatro familias son ``desconocido`` y esto
    #: es lo que lo explica.
    ficha_estado: str | None = None
    #: Versión del extractor que produjo la ficha evaluada. Que viaje en la
    #: respuesta es lo que permite saber si un veredicto guardado ayer se
    #: calculó sobre la misma ficha que el de hoy.
    extraction_version: str | None = None
    #: Fecha de la ficha evaluada (``updated_at`` de ``tender_fact_sheets``).
    ficha_actualizada: str | None = None
    familias: list[ChecklistFamiliaResultado] = Field(default_factory=list)
    total_requisitos: int = Field(default=0, ge=0)
    cumple: int = Field(default=0, ge=0)
    no_cumple: int = Field(default=0, ge=0)
    desconocido: int = Field(default=0, ge=0)
    #: Los requisitos que la ficha sacó del pliego. ``total_requisitos`` cuenta
    #: además el aviso de cada familia sin hechos —un ítem ``desconocido`` por
    #: familia—, así que de un pliego del que no se extrajo nada decía «4
    #: requisitos» donde no había ninguno. Son campos aditivos: los cuatro de
    #: arriba conservan su significado.
    requisitos_extraidos: int = Field(default=0, ge=0)
    #: De ``requisitos_extraidos``, los que quedaron en ``desconocido``.
    desconocido_extraidos: int = Field(default=0, ge=0)
    #: Alguna familia se contrastó con la publicación oficial de PLACSP (v148).
    usa_condiciones_oficiales: bool = False
    #: Fecha de las condiciones oficiales evaluadas, si se usaron.
    condiciones_actualizadas: str | None = None


class ChecklistNotFoundError(LookupError):
    """La oportunidad no existe dentro de la organización del solicitante."""


# ── Utilidades de comparación ──────────────────────────────────────────────


def _contiene(texto: str, aguja: str) -> bool:
    """¿Aparece ``aguja`` en ``texto``, ignorando tildes y mayúsculas?

    Coincidencia por contención en las dos direcciones (la hace el llamador):
    el pliego escribe «certificado ISO 27001 vigente» y la organización
    declara «ISO 27001». Exigir igualdad exacta no casaría ninguna de las dos.
    """
    aguja_plegada = plegar(aguja).strip()
    if not aguja_plegada:
        return False
    es_norma = bool(normas_de(aguja))
    if es_norma or len(aguja_plegada) <= 4:
        # Una sigla cuenta entera: «ENS» no está en «ensayos» ni «GIS» en «registro». Si no
        # es una norma, con su versión o en plural: «ITILv4», «Java8», «ERPs».
        delante = r"(?<![a-z])" if aguja_plegada[0].isalnum() else ""  # «ASP.NET» lleva «.NET»
        detras = r"(?!\w)" if es_norma else r"(?:s|v?\d+)?(?![a-z])"
        entera = rf"{delante}{re.escape(aguja_plegada)}{detras}"
        return re.search(entera, plegar(texto)) is not None
    return aguja_plegada in plegar(texto)


def _coincidencias[T](texto: str, declarados: list[T], nombre: Callable[[T], str]) -> list[T]:
    """Lo declarado que nombra lo mismo que ``texto``, en su orden.

    Un requisito puede nombrar dos cosas («ISO 27001 e ISO 27017»): por eso solo
    se juntan la primera coincidencia y las que son otra redacción de ella o del
    requisito entero. Sin eso, la 27017 vigente taparía la 27001 caducada.
    """
    encajan = [d for d in declarados if _contiene(texto, nombre(d)) or _contiene(nombre(d), texto)]
    return [
        d
        for d in encajan
        if _contiene(nombre(d), texto)
        or _contiene(nombre(d), nombre(encajan[0]))
        or _contiene(nombre(encajan[0]), nombre(d))
    ]


def _importe_en_texto(texto: str) -> float | None:
    """El umbral en euros que menciona un requisito, o ``None``.

    Se queda con el **mayor** de los importes citados: cuando un requisito
    menciona varios (por lotes, o por anualidad y total), el que decide si se
    puede concurrir es el más alto. Quedarse con el primero haría depender el
    veredicto del orden en que el extractor los escribió.
    """
    valores = importes_en_texto(texto)
    return max(valores) if valores else None


@dataclass(frozen=True)
class _Requisito:
    """Un requisito de solvencia venga de donde venga, para contrastarlo igual.

    ``umbral`` es el importe que el requisito declara aparte (``amount_eur`` de
    la ficha, ``ThresholdAmount`` de CODICE); si no lo hay, las reglas lo buscan
    en el texto. ``evidencia`` solo la trae la ficha. ``tipo_codigo`` es el
    ``EvaluationCriteriaTypeCode`` de CODICE; la ficha no lo trae.
    """

    texto: str
    umbral: float | None
    evidencia: list[EvidenceRef]
    fuente: ChecklistFuente
    tipo_codigo: str | None = None

    def item(self, familia: ChecklistFamilia) -> partial[ChecklistItem]:
        """El ítem de este requisito, a falta del veredicto y su motivo."""
        return partial(
            ChecklistItem,
            familia=familia,
            requisito=self.texto,
            evidencia=list(self.evidencia),
            fuente=self.fuente,
        )

    def umbral_efectivo(self) -> float | None:
        return self.umbral if self.umbral is not None else _importe_en_texto(self.texto)

    def comprobable(self, umbral: float) -> bool:
        """¿Se puede ir a leer ``umbral`` a la fuente? Del pliego, si está en la cita."""
        return self.fuente != "pliego" or escrito("amount_eur", umbral, self.evidencia)

    def importe_sin_leer(self) -> bool:
        """¿Da la cita un importe que ni la ficha ni el texto del requisito recogen?"""
        return self.umbral_efectivo() is None and trae_cifra("amount_eur", self.evidencia)

    def pide_otra_cosa_que_volumen(self) -> bool:
        """¿Es un seguro o un patrimonio neto, que no se miden con la facturación?

        Lo dice el código, si lo hay; si no, el requisito y, si calla, su cita.
        """
        if self.tipo_codigo is not None:
            return self.tipo_codigo != VOLUMEN_NEGOCIOS
        for texto in (self.texto, *(e.quote for e in self.evidencia)):
            plegado = fold_text(texto)
            if _VOLUMEN_RE.search(plegado) or _OTRA_SOLVENCIA_RE.search(plegado):
                return no_es_volumen(texto)
        return False


def _origen(fuente: ChecklistFuente) -> str:
    """Sujeto de las frases que hablan de lo que exige la fuente."""
    return "El pliego" if fuente == "pliego" else "La publicación oficial"


def _con_evidencia(item: partial[ChecklistItem], motivo: str, dato: str) -> ChecklistItem:
    """``cumple`` solo con fuente comprobable; si no, ``desconocido`` y por qué.

    Una cita del pliego o la publicación oficial (regla 1 del módulo).
    """
    propuesta = item(veredicto="cumple", motivo=motivo, dato_organizacion=dato)
    if propuesta.evidencia or propuesta.fuente != "pliego":
        return propuesta
    return item(veredicto="desconocido", motivo=_SIN_EVIDENCIA, dato_organizacion=dato)


def _cifra_sin_cita(item: partial[ChecklistItem], cifra: str, dato: str) -> ChecklistItem:
    """``desconocido``: la cifra con la que se compararía no está en la cita."""
    propuesta = item(
        veredicto="desconocido",
        motivo=(
            f"La ficha dice {cifra}, pero la cita del pliego no trae esa cifra: "
            "hay que comprobarla en el documento."
        ),
        dato_organizacion=dato,
    )
    if not propuesta.evidencia:
        propuesta.motivo = _SIN_EVIDENCIA
    return propuesta


def _cifra_sin_leer(item: partial[ChecklistItem], que: str, dato: str) -> ChecklistItem:
    """``desconocido``: el pliego pide una cifra y la ficha no la da, por no leída o por falsa."""
    return item(
        veredicto="desconocido",
        motivo=(
            f"La cita del pliego da {que} que la ficha no recoge: "
            "hay que comprobarlo en el documento."
        ),
        dato_organizacion=dato,
    )


# ── Reglas por familia ─────────────────────────────────────────────────────


# ── Clasificación empresarial estructurada (art. 77.1.b LCSP) ──────────────

#: Equivalencia entre categorías heredadas en letra y las numéricas vigentes
#: del RD 773/2015 (art. 38 RGLCAP): A→1, B→2, C→3, D→4, E→5.
_CATEGORIA_LETRA: dict[str, int] = {"A": 1, "B": 2, "C": 3, "D": 4, "E": 5}

#: «Grupo V, Subgrupo 2, Categoría 5» (o con «cat.» / «categoría D»).
_CLASIFICACION_LARGA_RE = re.compile(
    r"\bgrupo\s+([a-z])\b(?:\s*[,;:/-]?\s*subgrupo\s+(\d{1,2})\b)?"
    r"(?:\s*[,;:/-]?\s*cat(?:egoria|\.)?\s*([1-5a-e])\b)?",
    re.IGNORECASE,
)
#: Forma compacta de tres partes habitual en PCAP y CODICE: «V-2-5», «V-2-D».
_CLASIFICACION_CORTA_3_RE = re.compile(
    r"(?<![a-z0-9])([a-z])\s*[-/]\s*(\d{1,2})\s*[-/]\s*([1-5a-e])(?![a-z0-9])",
    re.IGNORECASE,
)
#: Dos partes («V-2») solo cuando el texto nombra clasificación, para no casar
#: códigos de expediente o referencias ajenas («A/12»).
_CLASIFICACION_CORTA_2_RE = re.compile(
    r"(?<![a-z0-9])([a-z])\s*[-/]\s*(\d{1,2})(?![a-z0-9])",
    re.IGNORECASE,
)
#: Código CODICE sin guion cuando viene solo en ``tipo_codigo`` («V2», «V25»).
_CLASIFICACION_CODIGO_RE = re.compile(r"^([a-z])(\d)(?:-?([1-5a-e]))?$", re.IGNORECASE)


@dataclass(frozen=True)
class ClasificacionEmpresarial:
    """Grupo, subgrupo y categoría de una clasificación del contratista."""

    grupo: str
    subgrupo: int | None = None
    categoria: int | None = None

    def etiqueta(self) -> str:
        partes = [f"Grupo {self.grupo}"]
        if self.subgrupo is not None:
            partes.append(f"Subgrupo {self.subgrupo}")
        if self.categoria is not None:
            partes.append(f"Categoría {self.categoria}")
        return ", ".join(partes)


def _categoria_num(crudo: str | None) -> int | None:
    if not crudo:
        return None
    limpio = crudo.strip().upper()
    if limpio.isdigit() and 1 <= int(limpio) <= 5:
        return int(limpio)
    return _CATEGORIA_LETRA.get(limpio)


def parsear_clasificacion(texto: str) -> ClasificacionEmpresarial | None:
    """Extrae ``(grupo, subgrupo, categoria)`` de un texto o código CODICE."""
    plegado = fold_text(texto).strip()
    if not plegado:
        return None
    if m := _CLASIFICACION_LARGA_RE.search(plegado):
        return ClasificacionEmpresarial(
            grupo=m.group(1).upper(),
            subgrupo=int(m.group(2)) if m.group(2) else None,
            categoria=_categoria_num(m.group(3)),
        )
    if m := _CLASIFICACION_CORTA_3_RE.search(plegado):
        return ClasificacionEmpresarial(
            grupo=m.group(1).upper(),
            subgrupo=int(m.group(2)),
            categoria=_categoria_num(m.group(3)),
        )
    if "clasificac" in plegado and (m := _CLASIFICACION_CORTA_2_RE.search(plegado)):
        return ClasificacionEmpresarial(
            grupo=m.group(1).upper(),
            subgrupo=int(m.group(2)),
            categoria=None,
        )
    if m := _CLASIFICACION_CODIGO_RE.fullmatch(plegado):
        return ClasificacionEmpresarial(
            grupo=m.group(1).upper(),
            subgrupo=int(m.group(2)),
            categoria=_categoria_num(m.group(3)),
        )
    return None


def _clasificacion_cubre(
    declarada: ClasificacionEmpresarial, exigida: ClasificacionEmpresarial
) -> bool:
    if declarada.grupo != exigida.grupo:
        return False
    if exigida.subgrupo is not None and declarada.subgrupo != exigida.subgrupo:
        return False
    if exigida.categoria is not None:
        return declarada.categoria is not None and declarada.categoria >= exigida.categoria
    return True


def _clasificacion_vigente(
    cert: OrganizationCertification, hoy: date, fecha_presentacion: date | None
) -> bool:
    if cert.vigente_hasta is None:
        return True
    if cert.vigente_hasta < hoy:
        return False
    return not (fecha_presentacion is not None and cert.vigente_hasta < fecha_presentacion)


def _clasificaciones_declaradas(
    capacidad: OrganizationCapabilities,
) -> list[tuple[OrganizationCertification, ClasificacionEmpresarial]]:
    salida: list[tuple[OrganizationCertification, ClasificacionEmpresarial]] = []
    for cert in capacidad.certificaciones:
        if cert.tipo != "clasificacion_empresarial":
            continue
        parsed = parsear_clasificacion(cert.nombre)
        if parsed is not None:
            salida.append((cert, parsed))
    return salida


def _clasificaciones_oficiales(
    oficiales: CondicionesOficiales | None, lote_numero: str | None
) -> list[ClasificacionEmpresarial]:
    """Clasificaciones admitidas en la publicación oficial para este ámbito."""
    if oficiales is None or oficiales.fuente == "ted":
        return []
    salida: list[ClasificacionEmpresarial] = []
    for ambito in oficiales.ambitos:
        if lote_numero is not None and ambito.lote_numero not in (None, lote_numero):
            continue
        for oficial in ambito.solvencia:
            if oficial.clase != "clasificacion":
                continue
            for candidato in (oficial.descripcion or "", oficial.tipo_codigo or ""):
                if parsed := parsear_clasificacion(candidato):
                    salida.append(parsed)
                    break
    return salida


def _clasificacion_acreditadora(
    exigidas: list[ClasificacionEmpresarial],
    capacidad: OrganizationCapabilities,
    hoy: date,
    fecha_presentacion: date | None,
) -> tuple[OrganizationCertification, ClasificacionEmpresarial] | None:
    """Primera clasificación vigente de la organización que cubre alguna de ``exigidas``."""
    if not exigidas:
        return None
    for cert, declarada in _clasificaciones_declaradas(capacidad):
        if not _clasificacion_vigente(cert, hoy, fecha_presentacion):
            continue
        if any(_clasificacion_cubre(declarada, req) for req in exigidas):
            return cert, declarada
    return None


def _certificacion_que_encaja(
    requisito: CertificationRequirement,
    del_ambito: list[OrganizationCertification],
    acredita: date,
) -> OrganizationCertification | None:
    """La certificación declarada que responde al requisito, si alguna.

    Entre las vigentes el día en que se ``acredita`` la solvencia manda la que acredita ella sola la norma: un «ENS» a secas
    no tapa a «ENS, categoría alta». A igualdad gana la que caduca más tarde: la
    «ISO 27001» de hace tres años no puede tapar la «ISO 27001:2022» que la
    renovó. Sin fecha de caducidad declarada cuenta como la más lejana, porque
    aquí se lee como vigente.
    """
    if req_clas := parsear_clasificacion(requisito.name):
        emparejadas = [
            (cert, parsed)
            for cert in del_ambito
            if cert.tipo == "clasificacion_empresarial"
            and (parsed := parsear_clasificacion(cert.nombre)) is not None
            and parsed.grupo == req_clas.grupo
            and (req_clas.subgrupo is None or parsed.subgrupo == req_clas.subgrupo)
        ]
        if emparejadas:
            # Entre varias del mismo grupo/subgrupo, prioriza la que cubre la
            # categoría exigida y, a igualdad, la categoría mayor y mayor vigencia.
            mejor_cert, _ = max(
                emparejadas,
                key=lambda par: (
                    _clasificacion_cubre(par[1], req_clas),
                    par[1].categoria or 0,
                    par[0].vigente_hasta or date.max,
                ),
            )
            return mejor_cert
    encajan = [
        *_coincidencias(requisito.name, del_ambito, lambda cert: cert.nombre),
        *(
            cert
            for cert in del_ambito
            if misma_norma(cert.nombre, requisito.name)
            or (
                # Solo si está vigente: caducado, taparía al que cubre una parte.
                (cert.vigente_hasta or date.max) >= acredita
                and categoria_en_duda(requisito.name, [cert.nombre])
            )
        ),
    ] or [
        # Pide varias y esta es una de ellas, escrita de otra forma.
        cert
        for cert in del_ambito
        if len(sin_acreditar(requisito.name, [cert.nombre])) < len(normas_de(requisito.name))
    ]
    return max(
        encajan,
        key=lambda cert: (
            (cert.vigente_hasta or date.max) >= acredita,
            misma_norma(cert.nombre, requisito.name),
            cert.vigente_hasta or date.max,
        ),
        default=None,
    )


def _evaluar_certificaciones(
    facts: TenderFactSheet,
    capacidad: OrganizationCapabilities,
    hoy: date,
    fecha_presentacion: date | None = None,
) -> list[ChecklistItem]:
    # Desde v147 el perfil guarda también documentación administrativa (AEAT,
    # Seguridad Social, ROLECE, clasificación). Encaja contra todo lo declarado
    # —un pliego puede pedir la clasificación por su nombre—, pero «no ha
    # declarado ninguna» se decide solo con las técnicas: quien rellenó su
    # papeleo y no sus certificaciones no ha dicho nada de su ISO, y contestar
    # «no cumple» castigaría haber rellenado otra cosa.
    tecnicas = [c for c in capacidad.certificaciones if c.tipo == "certificacion_tecnica"]
    acredita = max(hoy, fecha_presentacion or hoy)

    def evaluar(requisito: CertificationRequirement) -> ChecklistItem:
        item = partial(
            ChecklistItem,
            familia="certifications",
            requisito=requisito.name,
            evidencia=list(requisito.evidence),
        )
        # El ámbito del pliego acota: una certificación de empresa no acredita un
        # título personal exigido al equipo. ``other`` en el pliego significa «no
        # se sabe de quién», así que no descarta nada.
        del_ambito = [
            c for c in capacidad.certificaciones if requisito.scope in ("other", c.ambito)
        ]
        normas = normas_de(requisito.name)
        vigentes = [c for c in del_ambito if (c.vigente_hasta or date.max) >= acredita]
        faltan = sin_acreditar(requisito.name, [c.nombre for c in vigentes])
        # Un ENS que no dice su categoría no acredita la que se pide ni la descarta.
        en_duda = categoria_en_duda(requisito.name, [c.nombre for c in vigentes])
        # Si entre las vigentes está todo, solo falta aclararlo, o está algo y quizá baste,
        # la que caduca antes no las tapa.
        quiza_baste = len(faltan) < len(normas) and basta_una(requisito.name) is None
        bastan = not faltan or en_duda or quiza_baste
        encaje = _certificacion_que_encaja(
            requisito, vigentes if normas and bastan else del_ambito, acredita
        )
        if encaje is None and not tecnicas:
            return item(
                veredicto="desconocido",
                motivo="La organización no ha declarado ninguna certificación.",
            )
        if encaje is None:
            return item(
                veredicto="no_cumple",
                motivo=(
                    f"Ninguna de las certificaciones declaradas corresponde a «{requisito.name}»."
                ),
            )
        if (
            encaje.tipo == "clasificacion_empresarial"
            and (req_clas := parsear_clasificacion(requisito.name)) is not None
            and (decl_clas := parsear_clasificacion(encaje.nombre)) is not None
            and not _clasificacion_cubre(decl_clas, req_clas)
        ):
            return item(
                veredicto="no_cumple",
                motivo=(
                    f"La clasificación declarada ({decl_clas.etiqueta()}) no alcanza "
                    f"la exigida ({req_clas.etiqueta()})."
                ),
                dato_organizacion=encaje.nombre,
            )
        if encaje.vigente_hasta is not None and encaje.vigente_hasta < hoy:
            return item(
                veredicto="no_cumple",
                motivo=(
                    f"«{encaje.nombre}» está declarada pero caducó el "
                    f"{encaje.vigente_hasta.isoformat()}."
                ),
                dato_organizacion=encaje.nombre,
            )
        # La solvencia se acredita a la fecha final de presentación de ofertas,
        # no al día en que se mira (art. 140.4 LCSP). Un certificado vigente hoy
        # que caduca antes de esa fecha no cubre la oferta tal y como está
        # declarado; se dice ahora, mientras aún da tiempo a renovarlo, y no el
        # día después, que es cuando el aviso de caducidad llega por su cuenta.
        if (
            fecha_presentacion is not None
            and encaje.vigente_hasta is not None
            and encaje.vigente_hasta < fecha_presentacion
        ):
            return item(
                veredicto="no_cumple",
                motivo=(
                    f"«{encaje.nombre}» está vigente hoy pero caduca el "
                    f"{encaje.vigente_hasta.isoformat()}, antes de la fecha límite de "
                    f"presentación ({fecha_presentacion.isoformat()}), que es cuando se "
                    "acredita la solvencia. Si la renuevas, actualiza su vigencia en la "
                    "capacidad de la organización."
                ),
                dato_organizacion=encaje.nombre,
            )
        # «ISO 9001 y 14001»: con la mitad no se cumple.
        if faltan and (len(normas) > 1 or en_duda):
            dudoso = en_duda or basta_una(requisito.name) is None
            sin_categoria = en_duda and any(Norma(ENS) in normas_de(c.nombre) for c in vigentes)
            return item(
                veredicto="desconocido" if dudoso else "no_cumple",
                motivo=(
                    f"La organización declara «{encaje.nombre}», y no consta que acredite "
                    f"{' ni '.join(map(str, faltan))}."
                    f"{' Falta la categoría del ENS declarado.' if sin_categoria else ''}"
                ),
                dato_organizacion=encaje.nombre,
                falta_declarar=sin_categoria,
            )
        vigencia = (
            "sin fecha de caducidad declarada"
            if encaje.vigente_hasta is None
            else f"vigente hasta {encaje.vigente_hasta.isoformat()}"
        )
        return _con_evidencia(
            item, f"La organización declara «{encaje.nombre}» ({vigencia}).", encaje.nombre
        )

    return [evaluar(requisito) for requisito in facts.certifications]


def _por_clasificacion(
    item: partial[ChecklistItem], cert: OrganizationCertification, clas: ClasificacionEmpresarial
) -> ChecklistItem:
    motivo = (
        f"Acreditada por la clasificación empresarial vigente "
        f"({clas.etiqueta()}, art. 77.1.b LCSP)."
    )
    return _con_evidencia(item, motivo, cert.nombre)


def no_es_volumen(texto: str) -> bool:
    """¿Habla de un seguro o de un patrimonio neto, y no de facturar?

    La ficha no trae el código del requisito, como la publicación oficial. Si nombra
    las dos cosas, solo se mide si la mayor de las cifras es la del volumen.
    """
    plegado = fold_text(texto)
    volumen = _VOLUMEN_RE.search(plegado)
    if volumen is None or _OTRA_SOLVENCIA_RE.search(plegado) is None:
        return volumen is None and _OTRA_SOLVENCIA_RE.search(plegado) is not None
    detras = _OTRA_SOLVENCIA_RE.search(plegado, volumen.end())
    suya = _importe_en_texto(plegado[volumen.start() : detras.start() if detras else None])
    return suya is None or suya != _importe_en_texto(plegado)


def _con_otra_solvencia(texto: str) -> Literal["ninguna", "suma", "alternativa", "dudosa"]:
    """Si, además del volumen, nombra otra solvencia: «y seguro de RC», «o seguro de RC»."""
    plegado = fold_text(texto)
    otra, volumen = _OTRA_SOLVENCIA_RE.search(plegado), _VOLUMEN_RE.search(plegado)
    if otra is None or volumen is None:
        return "ninguna"
    entre = plegado[min(otra.end(), volumen.end()) : max(otra.start(), volumen.start())]
    union = _UNION_RE.search(entre)
    if union is None:
        return "dudosa"
    elige = (
        union[1] in ("o", "u", "ou", "edo") or "alternativa" in union[0] or "defecto" in union[0]
    )
    return "alternativa" if elige else "suma"


def _evaluar_solvencia_economica(
    requisitos: list[_Requisito],
    capacidad: OrganizationCapabilities,
    *,
    clasificacion_acreditada: tuple[OrganizationCertification, ClasificacionEmpresarial]
    | None = None,
) -> list[ChecklistItem]:
    # La LCSP mide el volumen anual de negocio por el **mejor** de los tres
    # últimos ejercicios, así que el contraste es contra el máximo declarado y
    # no contra la media ni el último año.
    mejor = max(capacidad.facturacion, key=lambda f: f.importe_eur, default=None)

    def evaluar(requisito: _Requisito) -> ChecklistItem:
        item = requisito.item("economic_solvency")
        fuente = requisito.fuente
        # La frase de la publicación oficial dice de dónde sale el umbral: no
        # hay cita del pliego que lo enseñe.
        de_donde = "" if fuente == "pliego" else " que fija la publicación oficial"
        if clasificacion_acreditada is not None:
            return _por_clasificacion(item, *clasificacion_acreditada)
        umbral = requisito.umbral_efectivo()
        if requisito.pide_otra_cosa_que_volumen() and (
            umbral is not None or requisito.tipo_codigo is not None
        ):
            # Un seguro de RC o un patrimonio neto no se mide con la facturación,
            # y el perfil de capacidad no declara otra cosa con que medirlo.
            return item(
                veredicto="desconocido",
                motivo=(
                    f"{_origen(fuente)} pide un requisito económico que no es volumen "
                    "anual de negocios: no se puede contrastar con la facturación declarada."
                ),
            )
        if mejor is None:
            return item(
                veredicto="desconocido",
                motivo="La organización no ha declarado su facturación anual.",
            )
        dato = f"{formatear_euros(mejor.importe_eur)} en {mejor.ejercicio}"
        if requisito.importe_sin_leer():
            return _cifra_sin_leer(item, "un importe", dato)
        if umbral is None:
            return item(
                veredicto="desconocido",
                motivo=(
                    f"{_origen(fuente)} no cifra un umbral que se pueda comparar con la "
                    "facturación declarada."
                ),
                dato_organizacion=dato,
            )
        if not requisito.comprobable(umbral):
            return _cifra_sin_cita(item, f"un umbral de {formatear_euros(umbral)}", dato)
        cifra = f"{formatear_euros(umbral)}{de_donde}."
        llega = mejor.importe_eur >= umbral
        motivo = (
            f"El mejor ejercicio declarado ({dato}) {'alcanza el' if llega else 'no llega al'} "
            f"umbral de {cifra}"
        )
        otra = "ninguna" if requisito.tipo_codigo else _con_otra_solvencia(requisito.texto)
        # Llegar no basta si pide además un seguro; no llegar no descarta si lo da a elegir.
        if otra in ("dudosa", "suma" if llega else "alternativa"):
            return item(
                veredicto="desconocido",
                motivo=f"{motivo} Nombra también otra solvencia, que no se puede contrastar.",
                dato_organizacion=dato,
            )
        if llega:
            return _con_evidencia(item, motivo, dato)
        return item(veredicto="no_cumple", motivo=motivo, dato_organizacion=dato)

    return [evaluar(requisito) for requisito in requisitos]


def _referencia_por_tecnologia(
    texto: str,
    referencias: list[OrganizationReferencia],
) -> OrganizationReferencia | None:
    for referencia in referencias:
        if referencia.tecnologia and _contiene(texto, referencia.tecnologia):
            return referencia
    return None


def _mejor_acumulado_anual(
    referencias: list[OrganizationReferencia], hoy: date
) -> tuple[int, float, list[OrganizationReferencia]] | None:
    """Año de mayor importe acumulado en los últimos tres años (art. 90.1.a LCSP).

    Solo entran referencias con importe informado cuyo ``anio`` esté dentro de la
    ventana ``[hoy.year - 3, hoy.year]``. Si ninguna cae en esa ventana,
    devuelve ``None`` para que el motivo diga expresamente que las referencias
    declaradas quedan fuera de los últimos tres años.
    """
    desde = hoy.year - 3
    por_anio: dict[int, list[OrganizationReferencia]] = defaultdict(list)
    for ref in referencias:
        if ref.importe_eur is not None and desde <= ref.anio <= hoy.year:
            por_anio[ref.anio].append(ref)
    if not por_anio:
        return None
    mejor_anio, grupo = max(
        por_anio.items(),
        key=lambda par: (sum(r.importe_eur or 0.0 for r in par[1]), par[0]),
    )
    return mejor_anio, sum(r.importe_eur or 0.0 for r in grupo), grupo


def _evaluar_solvencia_tecnica(
    requisitos: list[_Requisito],
    capacidad: OrganizationCapabilities,
    hoy: date,
    *,
    clasificacion_acreditada: tuple[OrganizationCertification, ClasificacionEmpresarial]
    | None = None,
) -> list[ChecklistItem]:
    """Contrasta cada requisito técnico contra las referencias declaradas.

    Dos caminos, y solo dos, porque son los que se pueden defender:

    * **Con importe en el requisito** («contratos similares por importe igual o
      superior a X»): se compara con el mayor importe anual acumulado de las
      referencias de los últimos tres años (art. 90.1.a LCSP).
    * **Sin importe**: se busca que alguna referencia sea de la tecnología que
      el requisito nombra. Si el requisito no nombra ninguna que la
      organización tenga, el veredicto es ``desconocido`` y no ``no_cumple``:
      que este código no sepa casar un texto libre no es prueba de que la
      organización no pueda acreditarlo.
    """
    con_importe = [r for r in capacidad.referencias if r.importe_eur is not None]
    acumulado = _mejor_acumulado_anual(con_importe, hoy)

    def evaluar(requisito: _Requisito) -> ChecklistItem:
        item = requisito.item("technical_solvency")
        if clasificacion_acreditada is not None:
            return _por_clasificacion(item, *clasificacion_acreditada)
        if not capacidad.referencias:
            return item(
                veredicto="desconocido",
                motivo="La organización no ha declarado referencias de contratos.",
            )

        umbral = requisito.umbral_efectivo()
        if umbral is not None:
            if not con_importe:
                return item(
                    veredicto="desconocido",
                    motivo=(
                        "El requisito exige un importe mínimo y ninguna referencia "
                        "declarada lleva importe."
                    ),
                )
            if not requisito.comprobable(umbral):
                return _cifra_sin_cita(
                    item,
                    f"un umbral de {formatear_euros(umbral)}",
                    f"{len(con_importe)} referencia(s) con importe",
                )
            if acumulado is None:
                return item(
                    veredicto="no_cumple",
                    motivo=(
                        f"Ninguna referencia con importe corresponde a los últimos tres "
                        f"años ({hoy.year - 3}-{hoy.year}, art. 90.1.a LCSP) para cubrir "
                        f"el umbral de {formatear_euros(umbral)}."
                    ),
                )
            mejor_anio, total_anio, grupo = acumulado
            if len(grupo) == 1:
                unica = grupo[0]
                dato = f"{unica.organo} ({mejor_anio}), {formatear_euros(total_anio)}"
                sujeto = f"La mejor referencia declarada —{dato}—"
            else:
                organos = ", ".join(r.organo for r in grupo[:3])
                if len(grupo) > 3:
                    organos += f" y {len(grupo) - 3} más"
                dato = f"{len(grupo)} contratos en {mejor_anio} ({organos}): {formatear_euros(total_anio)}"
                sujeto = (
                    f"El acumulado anual de {mejor_anio} ({len(grupo)} contratos, "
                    f"{formatear_euros(total_anio)}, art. 90.1.a LCSP)"
                )
            cifra = f"{formatear_euros(umbral)}."
            if total_anio >= umbral:
                return _con_evidencia(item, f"{sujeto} alcanza el umbral de {cifra}", dato)
            return item(
                veredicto="no_cumple",
                motivo=f"{sujeto} no llega al umbral de {cifra}",
                dato_organizacion=dato,
            )

        if requisito.importe_sin_leer():
            return _cifra_sin_leer(
                item, "un importe", f"{len(con_importe)} referencia(s) con importe"
            )
        encaje = _referencia_por_tecnologia(requisito.texto, capacidad.referencias)
        if encaje is None:
            return item(
                veredicto="desconocido",
                motivo=(
                    "El requisito no cifra un importe ni nombra una tecnología de "
                    "las referencias declaradas: hay que contrastarlo a mano."
                ),
            )
        dato = f"{encaje.organo} ({encaje.anio}), {encaje.tecnologia}"
        return _con_evidencia(
            item, f"La organización declara una referencia de {encaje.tecnologia}: {dato}.", dato
        )

    return [evaluar(requisito) for requisito in requisitos]


def _perfil_que_encaja(
    requisito: TeamRequirement,
    perfiles: list[OrganizationTeamProfile],
) -> OrganizationTeamProfile | None:
    """El perfil de plantilla que responde al requisito, si alguno.

    Se busca en ``role`` si el extractor lo aisló y, si no, en la descripción:
    muchos pliegos no separan el rol del párrafo que lo exige.

    Entre varios, el de más años de los que además cubren lo exigido: un sénior
    solo no puede tapar a los tres perfiles que llenan la cantidad pedida.
    """
    return max(
        _coincidencias(
            requisito.role or requisito.description, perfiles, lambda perfil: perfil.rol
        ),
        key=lambda perfil: (
            perfil.anios >= (requisito.minimum_years or 0)
            and perfil.cantidad >= (requisito.quantity or 0),
            perfil.anios,
        ),
        default=None,
    )


def _contar(n: float, uno: str, varios: str) -> str:
    # Un entero desmedido no cabe en un ``float``, que es lo que pide «:g».
    return f"{n if isinstance(n, int) else f'{n:g}'} {uno if n == 1 else varios}"


def _evaluar_equipo(
    facts: TenderFactSheet,
    capacidad: OrganizationCapabilities,
) -> list[ChecklistItem]:
    def evaluar(requisito: TeamRequirement) -> ChecklistItem:
        etiqueta = requisito.role or requisito.description
        item = partial(
            ChecklistItem,
            familia="team_requirements",
            requisito=etiqueta,
            evidencia=list(requisito.evidence),
        )
        if not capacidad.perfiles_equipo:
            return item(
                veredicto="desconocido",
                motivo="La organización no ha declarado perfiles de equipo.",
            )
        encaje = _perfil_que_encaja(requisito, capacidad.perfiles_equipo)
        if encaje is None and requisito.role:
            return item(
                veredicto="no_cumple",
                motivo=f"Ningún perfil declarado corresponde a «{etiqueta}».",
            )
        if encaje is None:
            # Sin `role`, lo único que hay es texto libre: no casarlo dice más
            # de la extracción que de la plantilla.
            return item(
                veredicto="desconocido",
                motivo=(
                    "El pliego no identifica el perfil exigido, así que no se puede "
                    "casar con la plantilla declarada."
                ),
            )
        personas = _contar(encaje.cantidad, "persona", "personas")
        dato = f"{encaje.rol}: {personas}, {_contar(encaje.anios, 'año', 'años')}"
        sin_cita: str | None = None
        sin_leer: str | None = None
        for campo, exigido, declarado, uno, varios, que in (
            ("minimum_years", requisito.minimum_years, encaje.anios, "año", "años", "unos años"),
            (
                *("quantity", requisito.quantity, encaje.cantidad, "persona", "personas"),
                "una cifra, quizá el número de personas,",
            ),
        ):
            if exigido is None:
                # Vacío no es «no se pide»: puede ser que la cita contradijera lo leído.
                if trae_cifra(campo, requisito.evidence):
                    sin_leer = sin_leer or que
            elif not escrito(campo, exigido, requisito.evidence):
                sin_cita = sin_cita or _contar(exigido, uno, varios)
            elif declarado < exigido:
                return item(
                    veredicto="no_cumple",
                    motivo=(
                        f"El pliego exige {_contar(exigido, uno, varios)} y la plantilla "
                        f"declara {declarado:g}."
                    ),
                    dato_organizacion=dato,
                )
        if sin_cita is not None:
            return _cifra_sin_cita(item, sin_cita, dato)
        if sin_leer is not None:
            return _cifra_sin_leer(item, sin_leer, dato)
        return _con_evidencia(item, f"La plantilla declarada cubre el perfil — {dato}.", dato)

    return [evaluar(requisito) for requisito in facts.team_requirements]


# ── Composición ────────────────────────────────────────────────────────────


def _veredicto_familia(items: list[ChecklistItem]) -> ChecklistVeredicto:
    """El peor de los ítems. Una familia sin ítems es ``desconocido``."""
    if not items:
        return "desconocido"
    if any(item.veredicto == "no_cumple" for item in items):
        return "no_cumple"
    if any(item.veredicto == "desconocido" for item in items):
        return "desconocido"
    return "cumple"


#: Cómo se nombra un requisito oficial que no trae descripción: por su clase,
#: sin inventar el texto que el anuncio no publica.
_SIN_DESCRIPCION_OFICIAL: dict[str, str] = {
    "economica": "Solvencia económica (publicación oficial)",
    "tecnica": "Solvencia técnica (publicación oficial)",
}


def _requisitos_oficiales(
    oficiales: CondicionesOficiales | None,
    clase: Literal["economica", "tecnica"],
    lote_numero: str | None,
) -> list[_Requisito]:
    """Requisitos de una clase en el ámbito de la oportunidad.

    Con lote, los del expediente y los de ese lote; sin lote, todos, con el
    número de lote delante para que no se lean como del expediente entero.

    Las de un aviso TED no cuentan: dan el tipo de requisito («Cifra anual de
    negocio») sin umbral, y sustituir con eso la ficha del pliego, que sí lo
    trae y lo cita, dejaría sin contrastar lo que ya se contrastaba.
    """
    if oficiales is None or oficiales.fuente == "ted":
        return []
    requisitos: list[_Requisito] = []
    for ambito in oficiales.ambitos:
        if lote_numero is not None and ambito.lote_numero not in (None, lote_numero):
            continue
        prefijo = (
            f"Lote {ambito.lote_numero} · "
            if ambito.lote_numero is not None and lote_numero is None
            else ""
        )
        for oficial in ambito.solvencia:
            if oficial.clase != clase:
                continue
            texto = oficial.descripcion or _SIN_DESCRIPCION_OFICIAL[clase]
            requisitos.append(
                _Requisito(
                    texto=f"{prefijo}{texto}",
                    umbral=oficial.umbral_importe,
                    evidencia=[],
                    fuente=oficiales.fuente,
                    tipo_codigo=oficial.tipo_codigo,
                )
            )
    return requisitos


def _requisitos_de_la_ficha(items: list[Any], *, con_importe: bool) -> list[_Requisito]:
    """Hechos de la ficha como requisitos; ``con_importe`` lee ``amount_eur``."""
    return [
        _Requisito(
            texto=item.description,
            umbral=getattr(item, "amount_eur", None) if con_importe else None,
            evidencia=list(item.evidence),
            fuente="pliego",
        )
        for item in items
    ]


def _sin_hechos(familia: ChecklistFamilia) -> ChecklistItem:
    return ChecklistItem(
        familia=familia,
        requisito=_ETIQUETAS[familia],
        veredicto="desconocido",
        motivo=(f"La ficha del pliego no extrajo ningún requisito de «{_ETIQUETAS[familia]}»."),
    )


def evaluate(
    *,
    licitacion_id: str,
    organization_id: int,
    record: TenderFactSheetRecord | None,
    capabilities: OrganizationCapabilities,
    hoy: date,
    oficiales: CondicionesOficiales | None = None,
    lote_numero: str | None = None,
    fecha_presentacion: date | None = None,
    solo: Collection[ChecklistFamilia] = FAMILIAS,
) -> GoNoGoChecklist:
    """Contrasta una ficha contra un perfil. Función pura: ni lee ni escribe BD.

    Que sea pura es lo que permite que el golden la ejercite con fichas y
    capacidades sintéticas, sin Postgres de por medio.

    ``oficiales`` son las condiciones de la publicación oficial (v148): cuando
    traen solvencia económica o técnica, esa familia se contrasta con ellas y
    no con la ficha. ``lote_numero`` acota sus requisitos al lote de la
    oportunidad. ``fecha_presentacion`` es la fecha límite de la licitación:
    con ella, una certificación que caduca antes no cuenta como vigente. ``solo``
    deja fuera las familias que no hace falta contrastar.
    """
    facts = record.facts if record is not None else None
    if facts is None:
        facts = TenderFactSheet()

    economica_oficial = _requisitos_oficiales(oficiales, "economica", lote_numero)
    tecnica_oficial = _requisitos_oficiales(oficiales, "tecnica", lote_numero)
    economica_ficha = _requisitos_de_la_ficha(list(facts.economic_solvency), con_importe=True)
    tecnica_ficha = _requisitos_de_la_ficha(list(facts.technical_solvency), con_importe=False)
    if oficiales is not None and oficiales.fuente == "pscp":
        # Un seguro cifrado no suple el volumen que el anuncio deja en «consultar PCAP».
        volumen = [r.umbral for r in economica_oficial if r.tipo_codigo == VOLUMEN_NEGOCIOS]
        if economica_ficha and (not volumen or None in volumen):
            economica_oficial = []
        if tecnica_ficha:
            tecnica_oficial = []
    economica = economica_oficial or economica_ficha
    tecnica = tecnica_oficial or tecnica_ficha
    fuentes: dict[ChecklistFamilia, ChecklistFuente] = {
        "certifications": "pliego",
        "economic_solvency": economica[0].fuente if economica else "pliego",
        "technical_solvency": tecnica[0].fuente if tecnica else "pliego",
        "team_requirements": "pliego",
    }

    clas_oficiales = _clasificaciones_oficiales(oficiales, lote_numero)
    clas_acreditada = _clasificacion_acreditadora(
        clas_oficiales, capabilities, hoy, fecha_presentacion
    )
    contrastes: dict[ChecklistFamilia, Callable[[], list[ChecklistItem]]] = {
        "certifications": lambda: _evaluar_certificaciones(
            facts, capabilities, hoy, fecha_presentacion
        ),
        "economic_solvency": lambda: _evaluar_solvencia_economica(
            economica, capabilities, clasificacion_acreditada=clas_acreditada
        ),
        "technical_solvency": lambda: _evaluar_solvencia_tecnica(
            tecnica, capabilities, hoy, clasificacion_acreditada=clas_acreditada
        ),
        "team_requirements": lambda: _evaluar_equipo(facts, capabilities),
    }
    por_familia = {
        familia: contrastar() for familia, contrastar in contrastes.items() if familia in solo
    }

    familias: list[ChecklistFamiliaResultado] = []
    for familia in por_familia:
        items = por_familia[familia] or [_sin_hechos(familia)]
        familias.append(
            ChecklistFamiliaResultado(
                familia=familia,
                etiqueta=_ETIQUETAS[familia],
                veredicto=_veredicto_familia(por_familia[familia]),
                items=items,
                sin_hechos=not por_familia[familia],
                fuente=fuentes[familia],
            )
        )

    todos = [item for resultado in familias for item in resultado.items]
    extraidos = [item for items in por_familia.values() for item in items]
    return GoNoGoChecklist(
        licitacion_id=licitacion_id,
        organization_id=organization_id,
        ficha_estado=record.status if record is not None else None,
        extraction_version=record.extraction_version if record is not None else None,
        ficha_actualizada=record.updated_at if record is not None else None,
        familias=familias,
        total_requisitos=len(todos),
        cumple=sum(1 for item in todos if item.veredicto == "cumple"),
        no_cumple=sum(1 for item in todos if item.veredicto == "no_cumple"),
        desconocido=sum(1 for item in todos if item.veredicto == "desconocido"),
        requisitos_extraidos=len(extraidos),
        desconocido_extraidos=sum(1 for item in extraidos if item.veredicto == "desconocido"),
        usa_condiciones_oficiales=bool(economica_oficial or tecnica_oficial),
        condiciones_actualizadas=(
            oficiales.actualizado
            if oficiales is not None and (economica_oficial or tecnica_oficial)
            else None
        ),
    )


def _clave_de_sellado(checklist: GoNoGoChecklist) -> str:
    """Una evaluación por versión de ficha, no una por visita a la pestaña.

    La versión sola no basta: reextraer el mismo pliego con el mismo extractor
    produce otra ficha (documentos nuevos, OCR) bajo la misma
    ``extraction_version``, y ese sí es un checklist distinto que merece su
    evento. De ahí que la fecha de la ficha entre en la clave. Y la versión de
    las reglas (:data:`_VERSION_REGLAS`): la misma ficha con otras da otro veredicto.

    Con condiciones oficiales (v148) la clave añade su fecha: una corrección
    del órgano re-ingerida es otro checklist.
    """
    version = checklist.extraction_version or "sin_version"
    fecha = checklist.ficha_actualizada or "sin_fecha"
    clave = f"checklist:{version}:{fecha}:reglas:{_VERSION_REGLAS}"
    if checklist.usa_condiciones_oficiales:
        clave += f":placsp:{checklist.condiciones_actualizadas or 'sin_fecha'}"
    return clave


def _condiciones_oficiales_de(licitacion_id: str) -> CondicionesOficiales | None:
    """Las condiciones oficiales del expediente, sin poder tumbar el checklist.

    Son un añadido sobre la ficha: si no se pueden leer, el checklist se
    calcula como antes de v148, con la ficha sola, y queda en el log.
    """
    try:
        return condiciones_oficiales(licitacion_id)
    except Exception as exc:
        log.warning(
            "checklist_condiciones_oficiales_no_disponibles",
            licitacion_id=licitacion_id,
            error=str(exc)[:200],
        )
        return None


def build_checklist(
    user_id: int,
    pursuit_id: int,
    *,
    organization_id: int | None = None,
    hoy: date | None = None,
) -> GoNoGoChecklist:
    """Checklist de una oportunidad, sellado una vez por versión de ficha."""
    with alcance_resuelto(user_id, organization_id) as (resolved_id, _):
        with lecturas_agrupadas():
            row = _pursuit_repo.get(resolved_id, pursuit_id)
            if row is None:
                raise ChecklistNotFoundError("Oportunidad no encontrada.")
            licitacion_id = str(row["licitacion_id"])
            record = ficha_vigente(_fact_sheets_repo.get(licitacion_id))
            capacidades = _capabilities_repo.get(resolved_id)
            oficiales = _condiciones_oficiales_de(licitacion_id)

        capabilities = OrganizationCapabilities.model_validate(capacidades)
        lote = row.get("lote_numero")
        checklist = evaluate(
            licitacion_id=licitacion_id,
            organization_id=resolved_id,
            record=record,
            capabilities=capabilities,
            hoy=hoy or hoy_peninsular(),
            oficiales=oficiales,
            lote_numero=str(lote) if lote is not None else None,
            fecha_presentacion=fecha_de_plazo(row.get("tender_deadline")),
        )

        # Sin ficha ni condiciones oficiales no hay nada que sellar: el ledger
        # contaría «se evaluó» de algo que no se pudo evaluar.
        if record is not None or checklist.usa_condiciones_oficiales:
            payload: dict[str, Any] = {
                "licitacion_id": licitacion_id,
                "extraction_version": checklist.extraction_version,
                "ficha_actualizada": checklist.ficha_actualizada,
                "cumple": checklist.cumple,
                "no_cumple": checklist.no_cumple,
                "desconocido": checklist.desconocido,
                "requisitos_extraidos": checklist.requisitos_extraidos,
                "desconocido_extraidos": checklist.desconocido_extraidos,
                "familias": {
                    resultado.familia: resultado.veredicto for resultado in checklist.familias
                },
                "usa_condiciones_oficiales": checklist.usa_condiciones_oficiales,
                "condiciones_actualizadas": checklist.condiciones_actualizadas,
            }
            try:
                seal_checklist_evaluated(
                    pursuit_id=pursuit_id,
                    organization_id=resolved_id,
                    actor_user_id=user_id,
                    payload=payload,
                    idempotency_key=_clave_de_sellado(checklist),
                )
            except Exception as exc:  # el ledger no puede tumbar la lectura
                log.warning("checklist_seal_failed", pursuit_id=pursuit_id, error=str(exc)[:200])
        return checklist


def checklist_de_licitacion(
    user_id: int,
    licitacion_id: str,
    *,
    organization_id: int | None = None,
    hoy: date | None = None,
) -> GoNoGoChecklist | None:
    """El mismo contraste que el de una oportunidad, antes de abrirla; ``None`` si no existe.

    La ficha de la licitación lo enseña para decidir si merece la pena
    perseguirla. No se sella: el ledger registra lo que se evaluó sobre una
    oportunidad, y aquí todavía no la hay. Sin lote, así que los requisitos
    propios de un lote llegan con el prefijo «Lote n · » (``_requisitos_oficiales``).
    """
    with alcance_resuelto(user_id, organization_id) as (resolved_id, _), lecturas_agrupadas():
        licitacion = _lic_repo.get_by_id(licitacion_id)
        if licitacion is None:
            return None
        record = ficha_vigente(_fact_sheets_repo.get(licitacion_id))
        capabilities = OrganizationCapabilities.model_validate(_capabilities_repo.get(resolved_id))
        return evaluate(
            licitacion_id=licitacion_id,
            organization_id=resolved_id,
            record=record,
            capabilities=capabilities,
            hoy=hoy or hoy_peninsular(),
            oficiales=_condiciones_oficiales_de(licitacion_id),
            fecha_presentacion=fecha_de_plazo(licitacion.get("fecha_limite")),
        )
