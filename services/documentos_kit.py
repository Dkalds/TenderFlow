"""Los documentos administrativos del kit, rellenos con lo que ya se sabe (CU-46).

El kit dice qué papeles hay que entregar; aquí se componen tres de ellos —DEUC,
declaración responsable y oferta económica— con los datos de la empresa, su
perfil de capacidad y el precio de la oportunidad. El texto fijo está en
``services/plantillas_kit.py``.

**El modelo del pliego manda.** Si el pliego trae el suyo se dice y se enlaza a
su página. Se busca por el encabezado del anexo, sin modelo de lenguaje: lo que
no tenga forma de encabezado no se propone.

Por el mismo camino sale la solicitud de acceso al expediente, que no es del kit:
se pide después de perder, antes de decidir si se recurre.

El ``.docx`` se compone en cada descarga y no se guarda.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from db.connection import lecturas_agrupadas
from db.repositories.documentos import DocumentosRepository, PaginaConCita
from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
from db.repositories.organization_nifs import OrganizationNifRepository
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuits import PursuitRepository
from services.docx_minimo import componer_docx
from services.kit_presentacion import TipoPlantilla, nombra_plantilla
from services.organizations import ajustes_guardados, alcance_resuelto
from services.plantillas_kit import (
    NOMBRE_DOCUMENTO,
    NOMBRE_PLANTILLA,
    DatosDocumento,
    HuecoDocumento,
    TipoDocumento,
    redactar,
)
from services.pursuits import PursuitNotFoundError, recurso_de
from shared.dates import hoy_peninsular
from shared.dto import DatosLicitador
from shared.tender_facts import EvidenceRef, FactItem

#: Quién ve los NIF con los que concurre la organización; el mismo escalón que
#: ``GET /organizations/{id}/nifs``. A quien no lo tiene le salen marcados.
_VEN_IDENTIDAD_FISCAL: Final = frozenset({"owner", "admin"})
_MAX_MODELOS: Final = 5
_MAX_CITAS: Final = 5


class ModeloPliego(BaseModel):
    """Un anexo del pliego con su propio modelo del documento."""

    model_config = ConfigDict(extra="forbid")

    titulo: str
    evidencia: EvidenceRef


class DocumentoKit(BaseModel):
    """Lo que hay que saber de un documento antes de descargarlo."""

    model_config = ConfigDict(extra="forbid")

    plantilla: TipoDocumento
    nombre: str
    #: Todo lo que sale marcado en el fichero, en su orden.
    faltan: list[HuecoDocumento] = Field(default_factory=list)
    #: Los modelos que trae el pliego. Mandan sobre esta plantilla.
    modelos_pliego: list[ModeloPliego] = Field(default_factory=list)
    #: ``True`` si no se pudo mirar si el pliego trae modelo: callarlo se
    #: leería como que no lo trae.
    modelos_sin_comprobar: bool = False
    #: ``True`` si la razón social y el NIF faltan porque tu rol no los ve.
    identidad_restringida: bool = False


# ── El modelo del pliego ─────────────────────────────────────────────────────

#: Una línea que empieza un anexo: «ANEXO III», «ANEXO Nº 2. MODELO DE…». Lo que
#: sigue al número tiene que ser un separador o mayúscula: «Anexo II del pliego»
#: es prosa.
_LINEA_ANEXO: Final = re.compile(
    r"^[ \t]*(?i:anexo)[ \t]+(?:(?i:n)[ºo°.]{0,2}[ \t]*)?(?:[IVXLC]+|\d+|[A-Z])\b(?:\.\d+)?"
    r"(?=[ \t]*(?:$|[-.:)/\u2013\u2014]|[A-ZÁÉÍÓÚÑ«\"(]))[^\n]*$",
    re.MULTILINE,
)
#: Una entrada de índice: puntos guía o hueco ancho y el número de página. Cada tira
#: de puntos y huecos se recorre una sola vez, desde su principio, para que buscar
#: cueste lo que mide el renglón.
_ENTRADA_DE_INDICE: Final = re.compile(
    r"(?:(?<=…)|(?<=___)|(?<![ \t.])(?=[ \t.]*?(?:\.{3}|[ \t]{3})))[ \t.]*+\d{1,4}[ \t]*$"
)
#: Con tantos anexos en una página, es la lista de anexos y no uno de ellos.
_ANEXOS_DE_UN_INDICE: Final = 3
#: Un título es una línea corta: la prosa llena el renglón, y con puntos o
#: rayas para rellenar ya empezó el formulario.
_MAX_LINEA_TITULO: Final = 70
_LINEA_DE_FORMULARIO: Final = re.compile(r"\.{3,}|…|_{3,}")


def _encabezado(texto: str, inicio: int, fin: int) -> tuple[str, int]:
    """El título del anexo —hasta tres líneas— y dónde acaba en la página."""
    partes = [texto[inicio:fin].strip()]
    cursor = fin
    while len(partes) < 3 and cursor < len(texto):
        salto = texto.find("\n", cursor + 1)
        siguiente = salto if salto != -1 else len(texto)
        linea = texto[cursor:siguiente].strip()
        cursor = siguiente
        if not linea:
            continue
        if (
            len(linea) > _MAX_LINEA_TITULO
            or linea.endswith((".", ",", ";"))
            or _LINEA_DE_FORMULARIO.search(linea)
        ):
            break
        partes.append(linea)
        fin = siguiente
    return " ".join(" ".join(partes).split()), fin


def modelos_del_pliego(
    paginas: Iterable[PaginaConCita], plantilla: TipoPlantilla
) -> list[ModeloPliego]:
    """Los anexos cuyo encabezado nombra *plantilla*, con su página."""
    modelos: list[ModeloPliego] = []
    for pagina in paginas:
        texto = pagina["texto"]
        anexos = [
            m for m in _LINEA_ANEXO.finditer(texto) if not _ENTRADA_DE_INDICE.search(m.group())
        ]
        if len(anexos) >= _ANEXOS_DE_UN_INDICE:
            continue
        for anexo in anexos:
            titulo, fin = _encabezado(texto, anexo.start(), anexo.end())
            if not nombra_plantilla(titulo, plantilla):
                continue
            modelos.append(
                ModeloPliego(
                    titulo=titulo[:200],
                    evidencia=EvidenceRef(
                        documento_id=pagina["documento_id"],
                        page_number=pagina["page_number"],
                        quote=texto[anexo.start() : fin].strip()[:600],
                        start_offset=pagina["start_offset"] + anexo.start(),
                        end_offset=pagina["start_offset"] + fin,
                        ocr=pagina["ocr"],
                    ),
                )
            )
            if len(modelos) == _MAX_MODELOS:
                return modelos
    return modelos


# ── Los datos ────────────────────────────────────────────────────────────────


def _citas(hechos: Sequence[FactItem], nombres: Mapping[int, str]) -> list[str]:
    """El texto literal del pliego, nunca la descripción: esa la redactó un modelo."""
    citas: list[str] = []
    for hecho in hechos:
        for ref in hecho.evidence[:1]:
            fichero = nombres.get(ref.documento_id, f"doc {ref.documento_id}")
            cita = f"«{ref.quote}» [{fichero} p. {ref.page_number}]"
            if cita not in citas:
                citas.append(cita)
    return citas[:_MAX_CITAS]


def _identidad_fiscal(organization_id: int) -> tuple[str | None, str | None]:
    """Razón social y NIF principales; si no hay uno marcado, el único que haya."""
    filas = OrganizationNifRepository().list_for_organization(organization_id)
    principal = next((f for f in filas if f["principal"]), None)
    fila = principal or (filas[0] if len(filas) == 1 else None)
    return (fila["razon_social"], fila["nif"]) if fila else (None, None)


class DocumentoDeEmpresa(BaseModel):
    """Qué datos de la empresa saldrían en blanco en una plantilla, sea cual sea la oferta."""

    model_config = ConfigDict(extra="forbid")

    plantilla: TipoPlantilla
    nombre: str
    faltan: list[str]


def documentos_de_empresa(organization_id: int) -> list[DocumentoDeEmpresa]:
    """Lo que falta por declarar para que cada documento de la oferta se rellene solo."""
    ajustes = ajustes_guardados(
        OrganizationRepository().get_settings(organization_id), organization_id
    )
    razon_social, nif = _identidad_fiscal(organization_id)
    datos = DatosDocumento(
        licitacion_id="",
        titulo="",
        organo=None,
        lote=None,
        precio=None,
        iva_pct=None,
        razon_social=razon_social,
        nif=nif,
        licitador=ajustes.datos_licitador or DatosLicitador(),
        capacidad=OrganizationCapabilitiesRepository().get(organization_id),
        hoy=hoy_peninsular(),
    )
    return [
        DocumentoDeEmpresa(
            plantilla=plantilla,
            nombre=nombre,
            faltan=[
                hueco.campo
                for hueco in redactar(plantilla, datos).huecos
                if hueco.donde in ("organizacion", "identidad_fiscal")
            ],
        )
        for plantilla, nombre in NOMBRE_PLANTILLA.items()
    ]


def _reunir(
    organization_id: int,
    pursuit_id: int,
    *,
    ve_identidad: bool,
    plantilla: TipoDocumento,
    iva_pct: Decimal | None,
) -> DatosDocumento:
    from services.rag.fact_sheet import get_fact_sheet
    from services.rag.guion_oferta import nombres_de_documentos

    row = PursuitRepository().get(organization_id, pursuit_id)
    if row is None:
        raise PursuitNotFoundError("Oportunidad no encontrada.")
    licitacion_id = row["licitacion_id"]
    ajustes = ajustes_guardados(
        OrganizationRepository().get_settings(organization_id), organization_id
    )
    razon_social, nif = _identidad_fiscal(organization_id) if ve_identidad else (None, None)
    lote = None
    if row["lote_numero"] is not None:
        lote = f"Lote {row['lote_numero']}"
        if row["lote_titulo"]:
            lote += f" — {row['lote_titulo']}"

    datos = DatosDocumento(
        licitacion_id=licitacion_id,
        titulo=row["tender_title"],
        organo=row["tender_organo"],
        lote=lote,
        precio=row["offer_price_eur"],
        iva_pct=iva_pct,
        razon_social=razon_social,
        nif=nif,
        licitador=ajustes.datos_licitador or DatosLicitador(),
        capacidad=OrganizationCapabilitiesRepository().get(organization_id),
        hoy=hoy_peninsular(),
        recurso=recurso_de(row, PursuitRepository().list_events(organization_id, pursuit_id), None)
        if plantilla == "acceso_expediente"
        else None,
    )
    ficha = get_fact_sheet(licitacion_id) if plantilla == "deuc" else None
    if ficha is not None and ficha.facts is not None:
        nombres = nombres_de_documentos(licitacion_id)
        datos.solvencia_economica.extend(_citas(ficha.facts.economic_solvency, nombres))
        datos.solvencia_tecnica.extend(_citas(ficha.facts.technical_solvency, nombres))
        datos.certificaciones_exigidas.extend(_citas(ficha.facts.certifications, nombres))
    return datos


def documento_kit(
    user_id: int,
    pursuit_id: int,
    plantilla: TipoDocumento,
    *,
    iva_pct: Decimal | None = None,
    organization_id: int | None = None,
) -> DocumentoKit:
    """Qué va a faltar en el documento y si el pliego trae su propio modelo."""
    from services.dedupe import expediente_del_pliego

    with alcance_resuelto(user_id, organization_id) as (resuelta, rol), lecturas_agrupadas():
        ve_identidad = rol in _VEN_IDENTIDAD_FISCAL
        datos = _reunir(
            resuelta, pursuit_id, ve_identidad=ve_identidad, plantilla=plantilla, iva_pct=iva_pct
        )
        if plantilla == "acceso_expediente":
            # Ningún pliego trae modelo de esto: no hay nada que mirar en él.
            return DocumentoKit(
                plantilla=plantilla,
                nombre=NOMBRE_DOCUMENTO[plantilla],
                faltan=redactar(plantilla, datos).huecos,
                identidad_restringida=not ve_identidad,
            )
        documentos = DocumentosRepository()
        expediente = expediente_del_pliego(datos.licitacion_id)
        paginas = documentos.paginas_con_anexo(expediente)
        leido = bool(paginas) or any(
            doc["status"] == "extracted" for doc in documentos.list_by_licitacion(expediente)
        )
        return DocumentoKit(
            plantilla=plantilla,
            nombre=NOMBRE_PLANTILLA[plantilla],
            faltan=redactar(plantilla, datos).huecos,
            modelos_pliego=modelos_del_pliego(paginas, plantilla),
            modelos_sin_comprobar=not leido,
            identidad_restringida=not ve_identidad,
        )


def documento_docx(
    user_id: int,
    pursuit_id: int,
    plantilla: TipoDocumento,
    *,
    iva_pct: Decimal | None = None,
    organization_id: int | None = None,
) -> bytes:
    """El ``.docx`` con los mismos huecos que enseña :func:`documento_kit`."""
    with alcance_resuelto(user_id, organization_id) as (resuelta, rol), lecturas_agrupadas():
        datos = _reunir(
            resuelta,
            pursuit_id,
            ve_identidad=rol in _VEN_IDENTIDAD_FISCAL,
            plantilla=plantilla,
            iva_pct=iva_pct,
        )
    return componer_docx(
        redactar(plantilla, datos).cuerpo,
        titulo=f"{NOMBRE_DOCUMENTO[plantilla]} — {datos.licitacion_id}",
    )
