"""Los dos papeles de una oportunidad: el one-pager en PDF (F2.7) y el kit (F2.3)."""

from __future__ import annotations

from db.connection import lecturas_agrupadas
from db.repositories.pursuit_tasks import TareaRow
from db.repositories.pursuits import PursuitRepository
from observability.logging import get_logger
from services.ficha_pdf import BloqueFicha, FichaOportunidad, construir_pdf
from services.kit_presentacion import EstadoFicha, KitPresentacion, construir_kit, marcar_item
from services.novedades import NOMBRE_FASE
from services.organizations import alcance_resuelto
from services.pursuits import get_pursuit
from services.pursuits_reglas import (
    PursuitConflictError,
    PursuitNotFoundError,
    PursuitValidationError,
)
from shared.dates import hoy_peninsular, plazo_presentacion
from shared.numeric import formatear_euros
from shared.tender_facts import RequiredDocumentFact

_repo = PursuitRepository()
log = get_logger(__name__)


def _bloque_competencia(licitacion_id: str, organization_id: int) -> BloqueFicha:
    """El bloque «Competencia esperada» del one-pager (F2.7).

    Es lectura de mercado —adjudicaciones públicas— más la identidad fiscal de
    la organización **ya resuelta** por :func:`get_pursuit`, que es lo único
    que se usa de ella: para no contarla entre sus rivales. Un fallo aquí no
    tumba el documento: el bloque lo dice con su nota y el resto del papel
    sigue sirviendo para el comité.
    """
    from services.competitive.competencia_esperada import bloque_ficha, competencia_esperada

    try:
        competencia = competencia_esperada(licitacion_id, organization_id=organization_id)
    except Exception:
        log.warning("ficha_pdf_competencia_error", licitacion_id=licitacion_id, exc_info=True)
        return BloqueFicha(
            titulo="Competencia esperada",
            nota_vacio="No se pudo calcular la competencia esperada al generar el documento.",
        )
    if competencia is None:
        return BloqueFicha(
            titulo="Competencia esperada",
            nota_vacio="El expediente ya no está disponible: no hay segmento que medir.",
        )
    return bloque_ficha(competencia)


#: `decisionCopy` de `web/src/components/pursuits/pursuit-presenters.tsx`.
_NOMBRE_DECISION: dict[str, str] = {"pending": "Pendiente", "go": "GO", "no_go": "NO-GO"}


def ficha_pdf(user_id: int, pursuit_id: int, *, organization_id: int | None = None) -> bytes:
    """F2.7 — el one-pager de una oportunidad, en PDF.

    Reutiliza :func:`get_pursuit`, que ya resuelve la organización y comprueba
    la pertenencia: el PDF **no** puede tener su propia ruta de lectura, porque
    entonces habría dos sitios donde olvidarse del ámbito y sólo uno con test
    de aislamiento.

    Los bloques sin dato no se rellenan: se omiten con la nota de por qué. Un
    one-pager con guiones en la mitad de las filas se lee como que el producto
    no sabe nada; la nota se lee como trazabilidad, que es lo que sí sabe.
    """
    detalle = get_pursuit(user_id, pursuit_id, organization_id=organization_id)
    plazo = plazo_presentacion(detalle.tender_deadline, hoy=hoy_peninsular())
    cierre = plazo.fecha.isoformat() if plazo.fecha else "sin publicar"
    if not plazo.fecha and detalle.admite_empresas:
        cierre = "mientras dure el sistema dinámico"
    if plazo.hora:
        cierre += f" a las {plazo.hora} (hora peninsular)"

    bloques: list[BloqueFicha] = [
        BloqueFicha(
            titulo="Expediente",
            filas=[
                ("Órgano", detalle.tender_organo or "—"),
                ("Identificador", detalle.licitacion_id),
                *([("Lote", detalle.lote_numero)] if detalle.lote_numero else []),
                ("Fecha límite", cierre),
            ],
        ),
        # Entre el expediente y la decisión: es el contexto con el que el
        # comité lee el go/no-go (contra cuántos y contra quién).
        _bloque_competencia(detalle.licitacion_id, detalle.organization_id),
        BloqueFicha(
            titulo="Decisión",
            filas=[
                ("Etapa", NOMBRE_FASE.get(detalle.status, detalle.status)),
                ("Decisión", _NOMBRE_DECISION.get(detalle.decision, detalle.decision)),
                *([("Motivo", detalle.decision_reason)] if detalle.decision_reason else []),
                ("Responsable", detalle.responsible_name or "sin asignar"),
                ("Próxima acción", detalle.next_action or "sin definir"),
                *(
                    [("Vence", detalle.next_action_due.isoformat())]
                    if detalle.next_action_due
                    else []
                ),
            ],
        ),
    ]

    if detalle.offer_price_eur is not None:
        bloques.append(
            BloqueFicha(
                titulo="Oferta",
                filas=[("Precio ofertado", formatear_euros(detalle.offer_price_eur, decimales=2))],
                procedencia="Precio registrado por el equipo, no publicado por la fuente.",
            )
        )
    else:
        bloques.append(
            BloqueFicha(
                titulo="Oferta",
                nota_vacio="Todavía no se ha registrado precio ofertado.",
            )
        )

    if detalle.expected_award is not None:
        prevista = detalle.expected_award
        bloques.append(
            BloqueFicha(
                titulo="Fecha prevista de adjudicación",
                filas=[
                    ("Estimación", prevista.fecha.isoformat()),
                    ("Rango p25-p75", f"{prevista.p25.isoformat()} — {prevista.p75.isoformat()}"),
                ],
                procedencia=(
                    f"Estimada sumando el lead-time mediano del órgano a la fecha límite, "
                    f"sobre {prevista.n} adjudicaciones de los últimos 24 meses."
                ),
            )
        )
    else:
        bloques.append(
            BloqueFicha(
                titulo="Fecha prevista de adjudicación",
                nota_vacio=(
                    "Sin estimación: el órgano no tiene adjudicaciones suficientes en los "
                    "últimos 24 meses para calcular un lead-time fiable."
                ),
            )
        )

    if detalle.adjudicacion is not None:
        adj = detalle.adjudicacion
        bloques.append(
            BloqueFicha(
                titulo="Adjudicación observada",
                filas=[
                    ("Adjudicatario", adj.adjudicatarios[0].nombre if adj.adjudicatarios else "—"),
                    (
                        "Fecha",
                        (adj.adjudicatarios[0].fecha_adjudicacion or "—")
                        if adj.adjudicatarios
                        else "—",
                    ),
                    ("Importe adjudicado", formatear_euros(adj.importe_total, decimales=2)),
                    ("Ofertas recibidas", str(adj.n_ofertas) if adj.n_ofertas is not None else "—"),
                ],
                procedencia="Publicado por la fuente; no es el resultado que registró el equipo.",
            )
        )

    return construir_pdf(
        FichaOportunidad(
            titulo=detalle.tender_title or detalle.licitacion_id,
            subtitulo=f"Oportunidad #{detalle.id} · organización {detalle.organization_id}",
            bloques=bloques,
        )
    )


def _documentos_del_pliego(licitacion_id: str) -> tuple[EstadoFicha, list[RequiredDocumentFact]]:
    """Los documentos exigidos de la ficha, y en qué estado está esa ficha."""
    from services.rag.fact_sheet import get_fact_sheet

    record = get_fact_sheet(licitacion_id)
    if record is None or record.status == "pending":
        return "sin_ficha", []
    if record.facts is None:
        return "fallida", []
    return "extraida", list(record.facts.required_documents)


def kit_de_pursuit(
    user_id: int, pursuit_id: int, *, organization_id: int | None = None
) -> KitPresentacion:
    """F2.3 — el kit de una oportunidad, con su estado.

    El ámbito y la pertenencia, como en :func:`get_pursuit`; no la llama porque
    armaría la ficha entera —historial, adjudicación, plazos— para usar solo el
    expediente.
    """
    with alcance_resuelto(user_id, organization_id) as (resolved_id, _), lecturas_agrupadas():
        row = _repo.get(resolved_id, pursuit_id)
        if row is None:
            raise PursuitNotFoundError("Oportunidad no encontrada.")
        return _kit(str(row["licitacion_id"]), resolved_id, pursuit_id)


def _tareas_vivas(organization_id: int, pursuit_id: int) -> dict[int, TareaRow]:
    """Tareas de la oportunidad por id, para poner responsable al kit.

    Fail-open: sin tareas el kit sigue diciendo qué hay que entregar, que es
    lo que no puede dejar de hacer; sólo pierde la columna del responsable.
    """
    from db.repositories.pursuit_tasks import PursuitTasksRepository

    try:
        filas = PursuitTasksRepository().list_by_pursuit(organization_id, pursuit_id)
    except Exception as exc:
        log.warning("kit_tareas_error", error=str(exc)[:200])
        return {}
    return {int(fila["id"]): fila for fila in filas}


def _kit(
    licitacion_id: str,
    organization_id: int,
    pursuit_id: int,
    *,
    tareas: dict[int, TareaRow] | None = None,
) -> KitPresentacion:
    estado_ficha, documentos = _documentos_del_pliego(licitacion_id)
    return construir_kit(
        licitacion_id,
        documentos,
        organization_id=organization_id,
        pursuit_id=pursuit_id,
        tareas=tareas if tareas is not None else _tareas_vivas(organization_id, pursuit_id),
        estado_ficha=estado_ficha,
    )


def asignar_kit_de_pursuit(
    user_id: int,
    pursuit_id: int,
    *,
    clave: str,
    responsable_user_id: int,
    vence: str | None = None,
    organization_id: int | None = None,
) -> KitPresentacion:
    """Da responsable a un documento del kit, a través de una tarea (C6.1).

    Si el documento ya tiene tarea viva, se **reasigna** esa tarea en vez de
    crear otra: dos tareas para el mismo papel son dos personas creyendo que
    lo lleva la otra. Si no la tiene —nunca se asignó, o se borró—, se crea
    una con el nombre del documento y se anota el vínculo en el ledger.

    Pasa por el servicio de tareas y no por su repositorio: la comprobación de
    que el responsable es miembro activo vive allí, y duplicarla aquí sería el
    segundo sitio donde olvidarla.
    """
    from services.kit_presentacion import anotar_tarea
    from services.pursuit_tasks import create_task, update_task

    with alcance_resuelto(user_id, organization_id, write=True) as (resolved_id, _):
        detalle = get_pursuit(user_id, pursuit_id, organization_id=resolved_id)
        kit = _kit(detalle.licitacion_id, resolved_id, pursuit_id)
        item = next((i for i in kit.items if i.clave == clave), None)
        if item is None:
            raise PursuitValidationError("Ese documento no está en el kit de esta oportunidad.")

        if item.tarea_id is not None:
            update_task(
                user_id,
                pursuit_id,
                item.tarea_id,
                organization_id=resolved_id,
                responsable_user_id=responsable_user_id,
                vence=vence,
            )
        else:
            tarea = create_task(
                user_id,
                pursuit_id,
                titulo=f"Kit: {item.nombre}",
                responsable_user_id=responsable_user_id,
                vence=vence,
                organization_id=resolved_id,
            )
            anotar_tarea(
                organization_id=resolved_id,
                pursuit_id=pursuit_id,
                actor_user_id=user_id,
                clave=clave,
                tarea_id=int(tarea["id"]),
            )
        return _kit(detalle.licitacion_id, resolved_id, pursuit_id)


def marcar_kit_de_pursuit(
    user_id: int,
    pursuit_id: int,
    *,
    clave: str,
    listo: bool,
    huella: str | None = None,
    organization_id: int | None = None,
) -> KitPresentacion:
    """Marca un ítem y devuelve el kit actualizado.

    Se resuelve la organización **con permiso de escritura**: marcar es una
    modificación del trabajo del equipo, y un `viewer` no debe poder decir que
    la garantía está lista.
    """
    with alcance_resuelto(user_id, organization_id, write=True) as (resolved_id, _):
        detalle = get_pursuit(user_id, pursuit_id, organization_id=resolved_id)
        kit = _kit(detalle.licitacion_id, resolved_id, pursuit_id)
        item = next((i for i in kit.items if i.clave == clave), None)
        if item is None or (huella is not None and huella != item.huella):
            raise PursuitConflictError(
                "El pliego ha cambiado. Revisa el documento antes de marcarlo."
            )
        marcar_item(
            organization_id=resolved_id,
            pursuit_id=pursuit_id,
            actor_user_id=user_id,
            clave=clave,
            listo=listo,
            huella=item.huella,
        )
        return _kit(detalle.licitacion_id, resolved_id, pursuit_id)
