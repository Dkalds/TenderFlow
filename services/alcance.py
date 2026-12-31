"""A cuántos concursos abiertos llega la empresa, y qué le abriría más.

Junta tres piezas que ya existían y las cuenta juntas: el universo del Radar (lo
abierto, en plazo y dentro del ámbito de la organización), la ficha de cada
pliego y el contraste del go/no-go (:func:`services.go_no_go.evaluate`). No juzga
por su cuenta: un concurso «frena» solo si ese contraste dice «no cumple», o si
no puede contestar porque la organización no ha declarado el dato que lo decide.

«¿Y si tuvieras…?» sale de lo mismo: las acreditaciones que se proponen son las
que piden los pliegos que hoy frenan, y cuántos abriría cada una se sabe
volviendo a contrastar esos pliegos con ella puesta.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from functools import cache
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from db.connection import lecturas_agrupadas
from db.repositories.condiciones_oficiales import CondicionesOficialesRepository
from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
from db.repositories.organization_nifs import OrganizationNifRepository
from db.repositories.pursuits import AgendaPursuitRow, PursuitRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from services.analytics.scoring import ambito_del_radar, universo_de_la_organizacion
from services.condiciones_oficiales import VOLUMEN_NEGOCIOS
from services.digest_pliego import capacidad_declarada, solvencia_publicada
from services.documentos_kit import DocumentoDeEmpresa, documentos_de_empresa
from services.go_no_go import (
    ChecklistFamilia,
    ChecklistItem,
    evaluate,
    no_es_volumen,
    parsear_clasificacion,
)
from services.normas import ENS, NIVELES_ENS, basta_una, norma_de, normas_de
from services.rag.ficha_vigente import fichas_vigentes
from shared.dates import fecha_de_plazo, hoy_peninsular
from shared.dto import (
    CondicionesOficiales,
    OrganizationCapabilities,
    OrganizationCertification,
    OrganizationDocumentType,
    OrganizationFacturacion,
    OrganizationReferencia,
    OrganizationTeamProfile,
)
from shared.normalization import fold_text
from shared.numeric import formatear_euros, importes_en_texto
from shared.tender_facts import TenderFactSheetRecord

#: Los que antes cierran. Por encima, ``truncado`` lo dice.
MAX_LICITACIONES = 400
#: Cuántas propuestas de «¿y si tuvieras…?» se enseñan.
MAX_OPCIONES = 6
#: Una cifra mayor es un error de lectura, no una solvencia.
_TOPE_IMPORTE = 1e12

_FAMILIAS: tuple[ChecklistFamilia, ...] = get_args(ChecklistFamilia)

#: Las que pide solo el pliego que las nombra; el resto del papeleo lo piden todos.
_SEGUN_EL_PLIEGO = frozenset({"certificacion_tecnica", "clasificacion_empresarial"})

_ANTES_DE_PRESENTAR = frozenset({"identified", "qualifying", "go_no_go", "preparing"})


class FaltaAlcance(BaseModel):
    """Un requisito que hoy frena, y qué lo cubriría."""

    model_config = ConfigDict(extra="forbid")

    requisito: str
    motivo: str
    #: ``OpcionAlcance.id`` que lo cubren. Basta una. Vacío: ninguna de las que
    #: se proponen.
    con: list[str] = Field(default_factory=list)


class LicitacionAlcance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id_externo: str
    titulo: str
    organo: str | None = None
    importe: float | None = None
    fecha_limite: date | None = None
    #: ``sin_leer``: no hay ficha del pliego, o no trae ningún requisito.
    #: ``por_comprobar``: nada frena, pero tampoco se ha podido comprobar nada.
    estado: Literal["cumple", "por_comprobar", "falta", "sin_leer"]
    faltan: list[FaltaAlcance] = Field(default_factory=list)
    #: Requisitos que hay que mirar a mano: ni se cumplen ni frenan.
    por_comprobar: int = Field(default=0, ge=0)


class TecnologiaAlcance(BaseModel):
    """Las licitaciones de una tecnología de la organización, de menor a mayor importe."""

    model_config = ConfigDict(extra="forbid")

    tecnologia: str
    cumple: int = Field(ge=0)
    licitaciones: list[LicitacionAlcance]


class OpcionAlcance(BaseModel):
    """Algo que la organización no acredita y los pliegos abiertos piden."""

    model_config = ConfigDict(extra="forbid")

    id: str
    nombre: str
    #: Concursos que se abrirían solo con esto.
    abre: int = Field(ge=0)
    #: Concursos en los que hoy falta, aunque falte algo más.
    piden: int = Field(ge=1)
    #: Solo en la de facturación: la cifra que hay que alcanzar.
    importe: float | None = None


class PapelQueNoLlega(BaseModel):
    """Un documento que caduca antes de que cierre una oferta que ya se prepara."""

    model_config = ConfigDict(extra="forbid")

    nombre: str
    pursuit_id: int
    titulo: str
    organo: str | None = None
    fecha_limite: date


class AlcanceEmpresa(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: int = Field(ge=1)
    #: ``False``: sin nada declarado no hay contra qué contrastar.
    declarada: bool
    total: int = Field(ge=0)
    cumple: int = Field(ge=0)
    por_comprobar: int = Field(ge=0)
    sin_leer: int = Field(ge=0)
    tecnologias: list[TecnologiaAlcance] = Field(default_factory=list)
    #: De la que más abre a la que menos.
    opciones: list[OpcionAlcance] = Field(default_factory=list)
    papeles: list[PapelQueNoLlega] = Field(default_factory=list)
    #: Los que el kit de una oferta rellena, y qué dato de la empresa les falta.
    documentos: list[DocumentoDeEmpresa] = Field(default_factory=list)
    truncado: bool = False


@dataclass(frozen=True)
class _Pliego:
    """Lo que hace falta para contrastar un expediente con un perfil."""

    licitacion_id: str
    record: TenderFactSheetRecord | None
    oficiales: CondicionesOficiales | None
    cierra: date | None

    def items(
        self,
        capacidad: OrganizationCapabilities,
        hoy: date,
        solo: Collection[ChecklistFamilia] = _FAMILIAS,
    ) -> list[ChecklistItem]:
        """Los requisitos contrastados. El orden depende del pliego, no del perfil."""
        checklist = evaluate(
            licitacion_id=self.licitacion_id,
            organization_id=1,  # solo viaja en la respuesta, que aquí no se devuelve
            record=self.record,
            capabilities=capacidad,
            hoy=hoy,
            oficiales=self.oficiales,
            fecha_presentacion=self.cierra,
            solo=solo,
        )
        return [
            i for familia in checklist.familias if not familia.sin_hechos for i in familia.items
        ]


@dataclass(frozen=True)
class _Propuesta:
    id: str
    nombre: str
    acreditacion: (
        OrganizationCertification
        | OrganizationFacturacion
        | OrganizationReferencia
        | OrganizationTeamProfile
    )
    importe: float | None = None

    def con(self, capacidad: OrganizationCapabilities) -> OrganizationCapabilities:
        """El perfil con esto puesto. ``model_copy`` no valida: no se va a guardar."""
        nueva = self.acreditacion
        campo = {
            OrganizationCertification: "certificaciones",
            OrganizationFacturacion: "facturacion",
            OrganizationReferencia: "referencias",
            OrganizationTeamProfile: "perfiles_equipo",
        }[type(nueva)]
        return capacidad.model_copy(update={campo: [*getattr(capacidad, campo), nueva]})

    def puede_cambiar(self) -> Collection[ChecklistFamilia]:
        """Las familias que hay que volver a contrastar con esto puesto."""
        match self.acreditacion:
            case OrganizationCertification(tipo="clasificacion_empresarial"):
                # Suple también las solvencias, económica y técnica.
                return {"certifications", "economic_solvency", "technical_solvency"}
            case OrganizationCertification():
                return {"certifications"}
            case OrganizationFacturacion():
                return {"economic_solvency"}
            case OrganizationReferencia():
                return {"technical_solvency"}
            case OrganizationTeamProfile():
                return {"team_requirements"}


def _sin_declarar(capacidad: OrganizationCapabilities) -> set[ChecklistFamilia]:
    """Familias en las que «desconocido» quiere decir «no lo has declarado»."""
    declaradas: dict[ChecklistFamilia, bool] = {
        "certifications": any(c.tipo == "certificacion_tecnica" for c in capacidad.certificaciones),
        "economic_solvency": bool(capacidad.facturacion),
        "technical_solvency": bool(capacidad.referencias),
        "team_requirements": bool(capacidad.perfiles_equipo),
    }
    return {familia for familia, hay in declaradas.items() if not hay}


def _redondo(importe: float) -> float:
    """Hacia arriba, a dos cifras: 1.234.567 € se propone como 1.300.000 €."""
    escala = float(10 ** max(int(math.log10(importe)) - 1, 0))
    return math.ceil(importe / escala) * escala


#: Expediente → su pliego y las familias que hoy lo frenan.
_Frenados = Mapping[str, tuple[_Pliego, set[ChecklistFamilia]]]


def _cifras(
    frenados: _Frenados, familia: Literal["economic_solvency", "technical_solvency"]
) -> dict[str, float]:
    """La mayor cifra que cada pliego, o su anuncio, pone a una solvencia que frena."""
    clase = "economica" if familia == "economic_solvency" else "tecnica"
    salida: dict[str, float] = {}
    for lic, (pliego, familias) in frenados.items():
        if familia not in familias:
            continue
        cifras: list[float] = []
        if pliego.record and pliego.record.facts:
            for hecho in getattr(pliego.record.facts, familia):
                # La cifra de un seguro no se alcanza facturando más.
                if clase == "economica" and no_es_volumen(hecho.description):
                    continue
                cifra = getattr(hecho, "amount_eur", None)
                cifras += [cifra] if cifra else importes_en_texto(hecho.description)
        for ambito in pliego.oficiales.ambitos if pliego.oficiales else []:
            cifras += [
                s.umbral_importe or 0
                for s in ambito.solvencia
                if s.clase == clase
                and (clase == "tecnica" or s.tipo_codigo in (None, VOLUMEN_NEGOCIOS))
            ]
        if (mayor := max((c for c in cifras if c < _TOPE_IMPORTE), default=0)) > 0:
            salida[lic] = mayor
    return salida


def _propuestas(frenados: _Frenados, hoy: date) -> dict[str, list[_Propuesta]]:
    """Por expediente, qué acreditaciones podrían quitar lo que lo frena."""
    por_lic: dict[str, list[_Propuesta]] = defaultdict(list)

    # Certificaciones: una propuesta por norma, y en el ENS una por categoría.
    exigidas = {
        lic: [
            (requisito, norma_de(requisito.name))
            for requisito in (pliego.record.facts.certifications)
        ]
        for lic, (pliego, familias) in frenados.items()
        if "certifications" in familias and pliego.record and pliego.record.facts
    }
    niveles = {
        norma.nivel
        for pares in exigidas.values()
        for _, norma in pares
        if norma and norma.clave == ENS and norma.nivel
    }
    for lic, pares in exigidas.items():
        for requisito, norma in pares:
            if norma and norma.clave == ENS and niveles:
                nombres = [
                    f"ENS, categoría {NIVELES_ENS[nivel]}"
                    for nivel in sorted(niveles)
                    if nivel >= (norma.nivel or 0)
                ]
            else:
                nombre = norma.clave if norma else requisito.name[:120]
                varias = normas_de(requisito.name)
                if len(varias) > 1 and basta_una(requisito.name) is False:
                    nombre = " y ".join(map(str, varias)).replace(" y ISO", " e ISO")
                nombres = [nombre]
            tipo: OrganizationDocumentType = (
                "clasificacion_empresarial"
                if parsear_clasificacion(nombres[0])
                else "certificacion_tecnica"
            )
            # La clasificación es de la empresa aunque el pliego la pida al equipo.
            del_equipo = requisito.scope == "team" and tipo == "certificacion_tecnica"
            try:
                por_lic[lic] += [
                    _Propuesta(
                        f"cert:{fold_text(nombre)}",
                        nombre,
                        OrganizationCertification(
                            nombre=nombre, ambito="team" if del_equipo else "company", tipo=tipo
                        ),
                    )
                    for nombre in nombres
                ]
            except ValidationError:  # un nombre en blanco: no hay nada que declarar
                continue

    # Solvencias: una sola cifra para todos, la que ya abre la mitad de los que frena.
    anio = hoy.year - 1
    if cifras := _cifras(frenados, "economic_solvency"):
        importe = _redondo(sorted(cifras.values())[len(cifras) // 2])
        facturacion = _Propuesta(
            "facturacion",
            f"{formatear_euros(importe)} de facturación en un año",
            OrganizationFacturacion(ejercicio=anio, importe_eur=importe),
            importe,
        )
        for lic in cifras:
            por_lic[lic].append(facturacion)
    if cifras := _cifras(frenados, "technical_solvency"):
        importe = _redondo(sorted(cifras.values())[len(cifras) // 2])
        referencia = _Propuesta(
            "referencia",
            f"Un contrato de {formatear_euros(importe)} como referencia",
            OrganizationReferencia(organo="Referencia", importe_eur=importe, anio=anio),
        )
        for lic in cifras:
            por_lic[lic].append(referencia)

    # Equipo: por rol, con los años y las personas del pliego que más pide.
    roles: dict[str, tuple[str, float, int]] = {}
    con_rol: dict[str, set[str]] = defaultdict(set)
    for lic, (pliego, familias) in frenados.items():
        if "team_requirements" not in familias or not pliego.record or not pliego.record.facts:
            continue
        for perfil in pliego.record.facts.team_requirements:
            if not perfil.role:
                continue
            clave = fold_text(perfil.role)
            rol, anios, cantidad = roles.get(clave, (perfil.role[:200], 0.0, 1))
            roles[clave] = (
                rol,
                max(anios, min(perfil.minimum_years or 0.0, 60.0)),
                max(cantidad, min(perfil.quantity or 1, 9999)),
            )
            con_rol[lic].add(clave)
    for lic, claves in con_rol.items():
        for clave in sorted(claves):
            rol, anios, cantidad = roles[clave]
            try:
                perfil_propuesto = OrganizationTeamProfile(rol=rol, anios=anios, cantidad=cantidad)
            except ValidationError:  # un rol en blanco: no hay nada que declarar
                continue
            experiencia = f" con {anios:g} años de experiencia" if anios else ""
            por_lic[lic].append(
                _Propuesta(
                    f"equipo:{clave}",
                    f"{rol}{experiencia}" + (f", {cantidad} personas" if cantidad > 1 else ""),
                    perfil_propuesto,
                )
            )
    return por_lic


def construir_alcance(
    organization_id: int,
    *,
    tecnologias: Sequence[str],
    filas: Sequence[Mapping[str, object]],
    pliegos: Mapping[str, _Pliego],
    capacidad: OrganizationCapabilities,
    fuera_de_marco: Mapping[str, str],
    ofertas: Sequence[AgendaPursuitRow],
    hoy: date,
    documentos: Sequence[DocumentoDeEmpresa] = (),
    truncado: bool = False,
) -> AlcanceEmpresa:
    """El alcance ya leído todo de la BD. Pura."""
    sin_declarar = _sin_declarar(capacidad)
    ids = [str(fila["id_externo"]) for fila in filas]
    items = {lic: pliegos[lic].items(capacidad, hoy) for lic in ids if lic in pliegos}

    def puede_frenar(item: ChecklistItem) -> bool:
        return item.veredicto == "no_cumple" or (
            item.veredicto == "desconocido" and item.familia in sin_declarar
        )

    # Con cada propuesta puesta, qué requisitos de los que frenan dejan de hacerlo.
    propuestas = _propuestas(
        {
            lic: (pliegos[lic], frenan)
            for lic, suyos in items.items()
            if (frenan := {item.familia for item in suyos if puede_frenar(item)})
        },
        hoy,
    )
    cubren: dict[str, dict[int, list[str]]] = {}
    catalogo: dict[str, _Propuesta] = {}
    for lic, posibles in propuestas.items():
        cubren[lic] = defaultdict(list)
        for propuesta in {p.id: p for p in posibles}.values():
            catalogo[propuesta.id] = propuesta
            solo = propuesta.puede_cambiar()
            puestos = pliegos[lic].items(propuesta.con(capacidad), hoy, solo)
            previos = [(i, item) for i, item in enumerate(items[lic]) if item.familia in solo]
            for (i, antes), ahora in zip(previos, puestos, strict=True):
                if not puede_frenar(antes):
                    continue
                # Sin cita del pliego nunca sale como cumplido: se mira a mano.
                con_fuente = antes.evidencia or antes.fuente != "pliego"
                if ahora.veredicto == "cumple":
                    cubren[lic][i].append(propuesta.id)
                elif ahora.veredicto == "no_cumple" and con_fuente:
                    # Pide más de lo que se propone: frena igual, y nada de aquí lo abre.
                    cubren[lic].setdefault(i, [])

    faltan: dict[str, list[FaltaAlcance]] = {}
    por_comprobar: Counter[str] = Counter()
    abre: Counter[str] = Counter()
    piden: Counter[str] = Counter()
    for lic, suyos in items.items():
        faltan[lic] = []
        for i, item in enumerate(suyos):
            con = cubren.get(lic, {}).get(i)
            # Un «desconocido» que ninguna declaración resolvería se mira a mano.
            if item.veredicto == "no_cumple" or con is not None:
                faltan[lic].append(
                    FaltaAlcance(requisito=item.requisito, motivo=item.motivo, con=con or [])
                )
            elif item.veredicto == "desconocido":
                por_comprobar[lic] += 1
        if lic in fuera_de_marco:
            faltan[lic].append(
                FaltaAlcance(requisito="Estar en el acuerdo marco", motivo=fuera_de_marco[lic])
            )
        piden.update({id_ for falta in faltan[lic] for id_ in falta.con})
        if faltan[lic]:
            abre.update(set.intersection(*(set(falta.con) for falta in faltan[lic])))

    opciones = sorted(
        (
            OpcionAlcance(
                id=id_,
                nombre=catalogo[id_].nombre,
                abre=abre[id_],
                piden=n,
                importe=catalogo[id_].importe,
            )
            for id_, n in piden.items()
        ),
        key=lambda opcion: (-opcion.abre, -opcion.piden, opcion.nombre),
    )[:MAX_OPCIONES]
    a_la_vista = {opcion.id for opcion in opciones}

    def licitacion(fila: Mapping[str, object]) -> LicitacionAlcance:
        lic = str(fila["id_externo"])
        suyas = [
            falta.model_copy(update={"con": [c for c in falta.con if c in a_la_vista]})
            for falta in faltan.get(lic, [])
        ]
        if suyas:
            estado = "falta"
        elif not (suyos := items.get(lic)):
            estado = "sin_leer"
        elif any(item.veredicto == "cumple" for item in suyos):
            estado = "cumple"
        else:
            estado = "por_comprobar"
        return LicitacionAlcance.model_validate(
            {
                "id_externo": lic,
                "titulo": fila["titulo"] or "",
                "organo": fila.get("organo_contratacion"),
                "importe": fila.get("importe"),
                "fecha_limite": fecha_de_plazo(fila.get("fecha_limite")),
                "estado": estado,
                "faltan": suyas,
                "por_comprobar": por_comprobar[lic],
            }
        )

    edificios: dict[str, list[LicitacionAlcance]] = {tech: [] for tech in tecnologias}
    for fila in filas:
        de_la_fila = {t.strip().upper() for t in str(fila.get("tecnologia") or "").split(",")}
        # Una ventana por concurso: con dos tecnologías, en la primera de la lista.
        tech = next((t for t in tecnologias if t in de_la_fila), None)
        if tech is not None:
            edificios[tech].append(licitacion(fila))
    todas = [lic for suyas in edificios.values() for lic in suyas]
    return AlcanceEmpresa(
        organization_id=organization_id,
        declarada=capacidad_declarada(capacidad),
        total=len(todas),
        cumple=sum(lic.estado == "cumple" for lic in todas),
        por_comprobar=sum(lic.estado == "por_comprobar" for lic in todas),
        sin_leer=sum(lic.estado == "sin_leer" for lic in todas),
        tecnologias=[
            TecnologiaAlcance(
                tecnologia=tech,
                cumple=sum(lic.estado == "cumple" for lic in suyas),
                licitaciones=sorted(suyas, key=lambda lic: lic.importe or 0),
            )
            for tech, suyas in edificios.items()
        ],
        opciones=opciones,
        papeles=_papeles(capacidad, ofertas, pliegos, hoy),
        documentos=list(documentos),
        truncado=truncado,
    )


def _papeles(
    capacidad: OrganizationCapabilities,
    ofertas: Sequence[AgendaPursuitRow],
    pliegos: Mapping[str, _Pliego],
    hoy: date,
) -> list[PapelQueNoLlega]:
    """Lo que vale hoy y habrá caducado cuando cierre la primera oferta que lo pide.

    El papeleo lo piden todas. Una certificación o la clasificación, solo aquellas
    cuyo pliego la nombra.
    """
    en_plazo = sorted(
        (
            (cierra, oferta)
            for oferta in ofertas
            if oferta["status"] in _ANTES_DE_PRESENTAR
            and (cierra := fecha_de_plazo(oferta["tender_deadline"])) is not None
            and cierra >= hoy
        ),
        key=lambda par: (par[0], par[1]["pursuit_id"]),
    )

    @cache
    def no_llegan(lic: str) -> set[str | None]:
        """Lo declarado que ese pliego nombra y no le vale."""
        if (pliego := pliegos.get(lic)) is None:
            return set()
        return {
            item.dato_organizacion
            for item in pliego.items(capacidad, hoy, {"certifications"})
            if item.veredicto == "no_cumple"
        }

    def la_pide(oferta: AgendaPursuitRow, papel: OrganizationCertification) -> bool:
        return papel.tipo not in _SEGUN_EL_PLIEGO or papel.nombre in no_llegan(
            oferta["licitacion_id"]
        )

    # Del mismo papel administrativo solo cuenta el que más dura: el anterior ya está renovado.
    ultimos: dict[str, date] = {}
    for papel in capacidad.certificaciones:
        dura = papel.vigente_hasta or date.max
        ultimos[papel.tipo] = max(dura, ultimos.get(papel.tipo, dura))

    salida: list[PapelQueNoLlega] = []
    for papel in capacidad.certificaciones:
        hasta = papel.vigente_hasta
        if hasta is None or hasta < hoy:
            continue
        if papel.tipo not in _SEGUN_EL_PLIEGO and hasta < ultimos[papel.tipo]:
            continue
        for cierra, oferta in en_plazo:
            if cierra > hasta and la_pide(oferta, papel):
                salida.append(
                    PapelQueNoLlega(
                        nombre=papel.nombre,
                        pursuit_id=oferta["pursuit_id"],
                        titulo=oferta["titulo"],
                        organo=oferta["organo"],
                        fecha_limite=cierra,
                    )
                )
                break
    return salida


def alcance_de(organization_id: int) -> AlcanceEmpresa:
    """El alcance de una organización ya resuelta y autorizada.

    Sin tecnologías en su ámbito no hay edificios que levantar: el universo sería
    el mercado nacional entero, y eso no dice nada de la empresa.
    """
    hoy = hoy_peninsular()
    with lecturas_agrupadas():
        capacidad = OrganizationCapabilities.model_validate(
            OrganizationCapabilitiesRepository().get(organization_id)
        )
        tecnologias = [
            t.strip().upper() for t in ambito_del_radar(organization_id).tecnologias if t.strip()
        ]
        filas, fuera_de_marco = (
            universo_de_la_organizacion(
                organization_id,
                hoy_iso=hoy.isoformat(),
                nifs=set(OrganizationNifRepository().nifs(organization_id)),
            )
            if tecnologias
            else ([], {})
        )
        filas = sorted(filas, key=lambda fila: str(fila["fecha_limite"]))
        truncado = len(filas) > MAX_LICITACIONES
        filas = filas[:MAX_LICITACIONES]
        ofertas, _ = PursuitRepository().agenda_rows(organization_id)

        cierres: dict[str, object] = {o["licitacion_id"]: o["tender_deadline"] for o in ofertas}
        cierres |= {str(fila["id_externo"]): fila["fecha_limite"] for fila in filas}
        ids = sorted(cierres)
        fichas = fichas_vigentes(TenderFactSheetsRepository().get_many(ids))
        solvencia = CondicionesOficialesRepository().solvencia_de(ids)
        documentos = documentos_de_empresa(organization_id)
    return construir_alcance(
        organization_id,
        tecnologias=tecnologias,
        filas=filas,
        pliegos={
            lic: _Pliego(
                licitacion_id=lic,
                record=fichas.get(lic),
                oficiales=solvencia_publicada(lic, solvencia.get(lic, [])),
                cierra=fecha_de_plazo(cierra),
            )
            for lic, cierra in cierres.items()
        },
        capacidad=capacidad,
        fuera_de_marco=fuera_de_marco,
        ofertas=ofertas,
        hoy=hoy,
        documentos=documentos,
        truncado=truncado,
    )
