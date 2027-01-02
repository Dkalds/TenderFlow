"""Revisión interna por oportunidad. Nunca envía la oferta ni decide el GO."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from db.connection import lecturas_agrupadas
from db.repositories import pursuit_reviews
from db.repositories.documentos import DocumentosRepository
from db.repositories.organization_documents import OrganizationDocumentsRepository
from db.repositories.pursuit_attachments import PursuitAttachmentsRepository
from db.repositories.pursuit_costs import PursuitCostsRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.pursuits import PursuitRepository, PursuitRow
from services import revision_oferta
from services.coste_oferta import importes_de
from services.dedupe import expediente_del_pliego
from services.go_no_go import GoNoGoChecklist, build_checklist
from services.kit_presentacion import ItemKit, KitPresentacion
from services.organizations import alcance_resuelto
from services.preguntas_organo import reducir_eventos
from services.pursuits_ficha import _kit
from services.pursuits_reglas import (
    PursuitConflictError,
    PursuitNotFoundError,
    PursuitValidationError,
)
from services.simulador_precio import EscenarioComite, SupuestoComite, escenario_comite
from shared.dates import hoy_peninsular, plazo_presentacion
from shared.dto import RevisionDocumento


class GuardarRevision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    revision: int = Field(ge=0)
    huella: str = Field(pattern="^[0-9a-f]{64}$")
    confirmar: bool = False
    doble: bool = False
    segunda: bool = False
    evidencias: dict[str, PositiveInt] = Field(default_factory=dict, max_length=60)
    supuesto: SupuestoComite | None = None
    firma: bool = False
    excepcion: str | None = Field(default=None, min_length=1, max_length=500, pattern=r"^[^\x00]*$")
    oferta_id: int | None = Field(default=None, ge=1)
    justificante_id: int | None = Field(default=None, ge=1)
    horas: Decimal | None = Field(default=None, ge=0, max_digits=9, decimal_places=2)
    coste_eur: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    coste_real_eur: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class AdjuntoRevision(BaseModel):
    id: int
    nombre: str
    vigente_hasta: date | None = None
    caducado: bool = False
    #: Lo que encontró «Revisar documento» en este fichero (CU-64).
    documento: RevisionDocumento | None = None


class RevisionAnterior(BaseModel):
    evidencias: dict[str, int] = Field(default_factory=dict)
    doble: bool = False
    segunda: bool = False
    escenario: EscenarioComite | None = None
    revision: int
    created_at: datetime
    actor_user_id: int | None
    confirmada: bool
    firma: bool
    excepcion: str | None
    oferta_id: int | None
    justificante_id: int | None


class ControlOferta(BaseModel):
    requisitos: list[ItemKit] = Field(default_factory=list)
    pendiente_segunda: bool = False
    coste_ejecucion_eur: Decimal | None = Field(default=None, exclude=True)
    revision: int
    huella: str
    vigente: bool
    revisar: bool
    bloqueos: list[str]
    avisos: list[str]
    adjuntos: list[AdjuntoRevision]
    #: Si se puede pedir que el modelo de lenguaje lea un documento propio.
    ia_documentos: bool = False
    historial: list[RevisionAnterior]
    horas: float | None
    coste_eur: float | None
    coste_real_eur: float | None


def _comprobar(
    fila: PursuitRow, kit: KitPresentacion, contraste: GoNoGoChecklist
) -> tuple[list[str], list[str]]:
    bloqueos: list[str] = []
    avisos: list[str] = []
    if fila["decision"] != "go":
        bloqueos.append("Falta la decisión GO.")
    if fila["responsible_user_id"] is None:
        bloqueos.append("Asigna un responsable de la oferta.")
    if fila["lote_numero"] is not None and fila["lote_id"] is None:
        bloqueos.append("La fuente ya no publica el lote seleccionado.")
    plazo = plazo_presentacion(fila["tender_deadline"], hoy=hoy_peninsular())
    if not fila["submitted_at"]:
        if plazo.vencido:
            bloqueos.append("El plazo de presentación ha vencido.")
        elif not plazo.hora and (plazo.fecha or not fila["admite_empresas"]):
            avisos.append("Confirma el vencimiento exacto en el anuncio.")
    if not fila["offer_price_eur"]:
        bloqueos.append("Falta el precio de la oferta.")
    elif fila["presupuesto_sin_iva"] is None:
        avisos.append("No consta una base sin IVA para contrastar el precio. Comprueba el pliego.")
    elif fila["offer_price_eur"] > Decimal(str(fila["presupuesto_sin_iva"])):
        bloqueos.append("La oferta supera el presupuesto sin IVA. Revisa el límite del pliego.")
    if contraste.no_cumple:
        bloqueos.append(f"Hay {contraste.no_cumple} requisitos que no se cumplen.")
    if contraste.desconocido or contraste.ficha_estado != "extracted":
        avisos.append("Contrasta la solvencia y los requisitos sin verificar con el pliego.")
    if not kit.items:
        avisos.append("No hay documentos extraídos en el kit. Revisa los sobres manualmente.")
    for item in kit.items:
        if not item.listo:
            estado = "revalidar" if item.revisar else "pendiente"
            sobre = item.sobre.replace("_", " ").upper()
            bloqueos.append(
                f"{sobre} · {item.nombre}: {estado} ({item.responsable_name or 'sin asignar'})."
            )
    return bloqueos, avisos


def _control(fila: PursuitRow, contraste: GoNoGoChecklist) -> ControlOferta:
    org, pid, lic = fila["organization_id"], fila["id"], fila["licitacion_id"]
    tareas = PursuitTasksRepository().list_by_pursuit(org, pid)
    kit = _kit(lic, org, pid, tareas={t["id"]: t for t in tareas})
    bloqueos, avisos = _comprobar(fila, kit, contraste)
    docs = DocumentosRepository().versiones_del_pliego(expediente_del_pliego(lic))
    vigentes = [d for d in docs if not d["retirado_at"]]
    if not vigentes or any(d["status"] != "extracted" for d in vigentes):
        avisos.append("No se ha podido leer toda la documentación vigente.")
    if len(vigentes) < len(docs):
        avisos.append("Hay versiones retiradas. Revisa «Qué cambió» en Pliego antes de firmar.")
    abiertas = [t for t in tareas if t["estado"] in ("pendiente", "en_curso")]
    if abiertas:
        avisos.append(f"Tareas abiertas: {len(abiertas)}. Comprueba sus responsables y fechas.")
    preguntas = reducir_eventos(PursuitRepository().pregunta_events(org, pid))
    if any(p.estado in ("borrador", "enviada") for p in preguntas.values()):
        avisos.append("Hay preguntas al órgano aún sin respuesta.")
    costes = PursuitCostsRepository().list_lines(org, pid)
    _, directo, indirectos = importes_de(costes)
    precio = fila["offer_price_eur"]
    if directo <= 0:
        avisos.append("Faltan los costes de ejecución para comprobar el margen.")
    elif precio is not None and precio < directo + indirectos:
        bloqueos.append("El precio no cubre los costes de ejecución.")

    repo_adjuntos = PursuitAttachmentsRepository()
    adjuntos = repo_adjuntos.list_for_pursuit(pid, organization_id=org)
    revisiones = repo_adjuntos.revisiones([a["id"] for a in adjuntos], organization_id=org)
    # Leer los criterios cuesta: solo si hay una revisión hecha con la que compararlos.
    comparado = (
        revision_oferta.base_de(
            fila, vigentes, revision_oferta.criterios_de(lic, fila["lote_numero"])
        )
        if any(r.get("estado") == "hecha" for r in revisiones.values())
        else ""
    )
    vigencias = (
        {
            d["sha256"]: d["vigente_hasta"]
            for d in OrganizationDocumentsRepository().list_for_organization(org, tipo=None)
        }
        if adjuntos
        else {}
    )
    hoy = hoy_peninsular()
    archivos = []
    for a in adjuntos:
        hasta = vigencias.get(a["sha256"])
        archivos.append(
            AdjuntoRevision(
                id=a["id"],
                nombre=a["filename"],
                vigente_hasta=hasta,
                caducado=hasta is not None and hasta < hoy,
                documento=revision_oferta.leer(a["id"], revisiones.get(a["id"]), comparado),
            )
        )
    base = (
        lic,
        fila["lote_numero"],
        # El de la fila cambia solo al pasar la primera fase de un SDA, sin que cambie la oferta.
        PursuitRepository().plazo_publicado(org, pid),
        fila["tender_importe"],
        fila["presupuesto_sin_iva"],
        fila["decision_at"],
        fila["submitted_at"],
        fila["responsible_user_id"],
        precio,
        # Un campo nuevo aquí deja obsoletas todas las revisiones guardadas. Cuando
        # `falta_declarar` importa, el motivo ya cambia.
        contraste.model_dump(
            mode="json",
            exclude={"familias": {"__all__": {"items": {"__all__": {"falta_declarar"}}}}},
        ),
        kit.model_dump(),
        [(d["id"], d["sha256"], d["status"]) for d in vigentes],
        [(t["id"], t["updated_at"]) for t in tareas],
        sorted((k, p.actualizada_en) for k, p in preguntas.items()),
        directo,
        indirectos,
        sorted((archivo.id, archivo.vigente_hasta, archivo.caducado) for archivo in archivos),
        bloqueos,
        avisos,
    )
    huella = hashlib.sha256(json.dumps(base, default=str, sort_keys=True).encode()).hexdigest()
    historial = pursuit_reviews.historial(org, pid)
    ultima = historial[0] if historial else None
    ids = {a["id"] for a in adjuntos}
    revisar = bool(
        ultima
        and (
            ultima["huella"] != huella
            or any(
                i is not None and i not in ids
                for i in (
                    ultima["oferta_id"],
                    ultima["justificante_id"],
                    *ultima["evidencias"].values(),
                )
            )
        )
    )
    pendiente = bool(
        ultima
        and ultima["confirmada"]
        and ultima["doble"]
        and not ultima["segunda"]
        and not revisar
    )
    if ultima:
        for archivo in archivos:
            if archivo.id in ultima["evidencias"].values() and archivo.caducado:
                avisos.append(
                    f"Evidencia caducada: {archivo.nombre}. Sustitúyela antes de confirmar."
                )
    return ControlOferta(
        requisitos=kit.items,
        pendiente_segunda=pendiente,
        coste_ejecucion_eur=directo + indirectos if directo > 0 else None,
        revision=ultima["revision"] if ultima else 0,
        huella=huella,
        vigente=bool(ultima and ultima["confirmada"] and not revisar and not pendiente),
        revisar=revisar,
        bloqueos=bloqueos,
        avisos=avisos,
        adjuntos=archivos,
        ia_documentos=revision_oferta.ia_disponible(),
        historial=[RevisionAnterior.model_validate(r) for r in historial],
        horas=float(ultima["horas"]) if ultima and ultima["horas"] is not None else None,
        coste_eur=float(ultima["coste_eur"])
        if ultima and ultima["coste_eur"] is not None
        else None,
        coste_real_eur=float(ultima["coste_real_eur"])
        if ultima and ultima["coste_real_eur"] is not None
        else None,
    )


def control_de_oferta(
    user_id: int,
    pursuit_id: int,
    *,
    organization_id: int | None,
    datos: GuardarRevision | None = None,
) -> ControlOferta:
    with alcance_resuelto(user_id, organization_id, write=datos is not None) as (org, _):
        fila = PursuitRepository().get(org, pursuit_id)
        if fila is None:
            raise PursuitNotFoundError("Oportunidad no encontrada.")
        contraste = build_checklist(user_id, pursuit_id, organization_id=org)
        with lecturas_agrupadas():
            actual = _control(fila, contraste)
        if datos is None:
            return actual
        if datos.revision != actual.revision or datos.huella != actual.huella:
            raise PursuitConflictError("La oferta ha cambiado. Actualiza y revisa el control.")
        if datos.evidencias.keys() - {item.clave for item in actual.requisitos}:
            raise PursuitValidationError("Algún requisito ya no pertenece al kit.")
        anterior = actual.historial[0] if actual.historial else None
        if anterior and anterior.doble and not datos.doble:
            raise PursuitValidationError("Esta oferta requiere revisión independiente.")
        escenario = (
            escenario_comite(
                fila["licitacion_id"],
                datos.supuesto,
                fila["presupuesto_sin_iva"],
                actual.coste_ejecucion_eur,
                lote_numero=str(fila["lote_numero"]) if fila["lote_numero"] is not None else None,
            )
            if datos.supuesto
            else None
        )
        if datos.segunda:
            if not datos.confirmar or not actual.pendiente_segunda or not anterior:
                raise PursuitConflictError("Falta una primera revisión vigente.")
            if anterior.actor_user_id in (None, user_id):
                raise PursuitValidationError("Otra persona debe realizar la segunda revisión.")
            if (
                datos.evidencias != anterior.evidencias
                or datos.oferta_id != anterior.oferta_id
                or datos.justificante_id != anterior.justificante_id
                or datos.excepcion != anterior.excepcion
                or escenario != anterior.escenario
                or any(
                    (float(nuevo) if nuevo is not None else None) != guardado
                    for nuevo, guardado in (
                        (datos.horas, actual.horas),
                        (datos.coste_eur, actual.coste_eur),
                        (datos.coste_real_eur, actual.coste_real_eur),
                    )
                )
            ):
                raise PursuitConflictError(
                    "Ha cambiado la versión. Registra una nueva primera revisión."
                )
            if datos.firma != anterior.firma:
                raise PursuitValidationError(
                    "Comprueba la firma y marca su casilla: la primera persona la dio por buena."
                    if anterior.firma
                    else "La primera persona no comprobó la firma: desmarca la casilla "
                    "o reinicia la revisión."
                )
        if datos.confirmar and not datos.excepcion:
            if any(a.caducado and a.id in datos.evidencias.values() for a in actual.adjuntos):
                raise PursuitValidationError(
                    "Sustituye las evidencias caducadas o justifica la excepción."
                )
            if datos.doble and len(datos.evidencias) != len(actual.requisitos):
                raise PursuitValidationError(
                    "Vincula una evidencia por requisito o justifica la excepción."
                )
            if actual.bloqueos:
                raise PursuitValidationError(
                    "Justifica los bloqueos antes de confirmar la revisión."
                )
            if not datos.firma or datos.oferta_id is None:
                raise PursuitValidationError(
                    "Verifica la firma y selecciona la versión de la oferta o justifica la excepción."
                )
            if fila["submitted_at"] and datos.justificante_id is None:
                raise PursuitValidationError(
                    "Selecciona el justificante de presentación o justifica la excepción."
                )
        if datos.coste_real_eur is not None and fila["status"] != "won":
            raise PursuitValidationError("El coste real solo se registra en un contrato ganado.")
        if datos.justificante_id is not None and not fila["submitted_at"]:
            raise PursuitValidationError("Registra primero la fecha de presentación.")
        if datos.oferta_id is not None and datos.oferta_id == datos.justificante_id:
            raise PursuitValidationError(
                "Selecciona archivos distintos para oferta y justificante."
            )
        if not pursuit_reviews.guardar(
            org,
            pursuit_id,
            user_id,
            version=fila["version"],
            revision=datos.revision,
            huella=actual.huella,
            confirmar=datos.confirmar,
            firma=datos.firma,
            excepcion=datos.excepcion,
            justificante_id=datos.justificante_id,
            oferta_id=datos.oferta_id,
            horas=datos.horas,
            coste_eur=datos.coste_eur,
            coste_real_eur=datos.coste_real_eur,
            evidencias=datos.evidencias,
            doble=datos.doble,
            segunda=datos.segunda,
            escenario=escenario.model_dump_json() if escenario else None,
        ):
            raise PursuitConflictError(
                "La oferta o sus adjuntos han cambiado. Actualiza el control."
            )
        return control_de_oferta(user_id, pursuit_id, organization_id=org)
