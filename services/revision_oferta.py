"""Revisa un documento de la oferta antes de presentarlo (CU-64).

La persona lo pide para **un** adjunto; lo lee el worker de la cola, con el mismo
extractor aislado que los pliegos, y el resultado se guarda en la fila del adjunto. El
texto del documento no se guarda: solo las frases que cada hallazgo cita.

Las reglas están en ``services/revision_oferta_reglas.py``. Ninguna da la oferta por
buena: lo que no se pudo mirar sale en ``sin_mirar``.

El modelo de lenguaje solo busca los criterios que las reglas no encontraron, solo si
la persona lo pide y solo con ``LLM_DOCUMENTOS_PROPIOS`` encendido (ADR-040 §C). Lo
que responde vale si su cita está, literal, en la página que dice.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Final, Protocol, cast

from db.connection import lecturas_agrupadas
from db.repositories.documentos import DocumentosRepository, VersionPliego
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_attachments import Adjunto, PursuitAttachmentsRepository
from db.repositories.pursuits import PursuitRepository, PursuitRow
from observability.logging import get_logger
from services import revision_oferta_reglas as reglas
from services.dedupe import expediente_del_pliego
from services.memoria_organizacion import TextoNoExtraible
from services.organizations import alcance_resuelto
from services.revision_oferta_reglas import Criterio, Material
from shared.dates import hoy_peninsular
from shared.dto import (
    CitaDocumento,
    CriterioDocumento,
    HallazgoDocumento,
    RevisarDocumentoIn,
    RevisionDocumento,
)
from shared.identidad_placsp import expediente_natural
from shared.tenant_context import tenant_scope
from shared.tender_facts import TenderFactSheet
from shared.texto import sin_controles

log = get_logger(__name__)

#: Una página con menos no dice nada: está en blanco, o es una imagen.
_MIN_CHARS_PAGINA: Final = 30
#: Lo que cabe en la llamada al modelo, por debajo de donde ``build_context_block`` corta
#: sin avisar a quien llama: los criterios, las páginas y la cabecera que lleva cada una.
_MAX_CHARS_IA: Final = 58_000
_CABECERA_DE_PAGINA_IA: Final = 100
#: Entre guardar «pendiente» y encolar pasa un instante. Más tarde, sin trabajo en la
#: cola, nadie la va a hacer.
_MARGEN_DE_ENCOLADO: Final = timedelta(minutes=2)
_ERROR_AGOTADO: Final = "No se pudo revisar el documento. Inténtalo otra vez."


class PaginaLeida(Protocol):
    """Una página del extractor; ``services/`` no puede importar su tipo."""

    @property
    def texto(self) -> str: ...
    @property
    def ocr(self) -> bool: ...


#: Deja en la lista lo que no ha podido leer de un fichero que se lee en parte.
Extractor = Callable[[bytes, str, list[str]], Sequence[PaginaLeida]]
#: Los de juicio de valor y los de fórmula.
Criterios = tuple[Sequence[Criterio], Sequence[Criterio]]


class RevisionNoDisponible(RuntimeError):
    """No se pudo poner la revisión en la cola."""


def ia_disponible() -> bool:
    """Si este entorno deja mandar al modelo el texto de un documento propio."""
    from config.settings import settings

    return settings.LLM_DOCUMENTOS_PROPIOS


def base_de(fila: PursuitRow, vigentes: Sequence[VersionPliego], criterios: Criterios) -> str:
    """Huella de aquello con lo que se compara: si cambia, hay que revisar de nuevo.

    Los criterios cuentan: la ficha del pliego puede llegar después que la revisión.
    """
    base = (
        fila["licitacion_id"],
        fila["lote_numero"],
        fila["offer_price_eur"],
        sorted((d["id"], d["sha256"], d["status"]) for d in vigentes),
        [[(c.nombre, c.texto) for c in de_un_tipo] for de_un_tipo in criterios],
    )
    return hashlib.sha256(json.dumps(base, default=str).encode()).hexdigest()


def leer(
    attachment_id: int, cruda: dict[str, object] | None, base: str
) -> RevisionDocumento | None:
    """La revisión guardada, marcada si lo que comparó ha cambiado.

    Una pendiente sin trabajo vivo sale como fallida, sea cual sea el motivo: un proceso
    que muere antes de encolarla, o un fallo que nadie llegó a anotar. Así se puede volver
    a pedir.
    """
    from services.jobs import TIPO_REVISION_DOCUMENTO, job_activo

    if cruda is None:
        return None
    revision = RevisionDocumento.model_validate(cruda)
    if revision.estado == "pendiente":
        if datetime.now(UTC) - revision.creada_at < _MARGEN_DE_ENCOLADO or job_activo(
            TIPO_REVISION_DOCUMENTO, campo="attachment_id", valor=str(attachment_id)
        ):
            return revision
        return _fallida(revision)
    if revision.estado != "hecha" or revision.base == base:
        return revision
    return revision.model_copy(update={"revisar": True})


def _fallida(pedida: RevisionDocumento) -> RevisionDocumento:
    return pedida.model_copy(update={"estado": "error", "error": _ERROR_AGOTADO})


# ── Pedirla ──────────────────────────────────────────────────────────────────


def pedir(
    user_id: int,
    attachment_id: int,
    datos: RevisarDocumentoIn,
    *,
    organization_id: int | None = None,
    budget_subject: str | None = None,
) -> RevisionDocumento | None:
    """Encola la revisión de un adjunto. ``None`` si no es de la organización.

    Con otra en marcha devuelve esa: un doble clic no encola dos. ``viewer`` no puede.
    """
    from services.jobs import (
        TIPO_REVISION_DOCUMENTO,
        CuotaDeJobsExcedida,
        enqueue,
        job_activo,
    )

    with alcance_resuelto(user_id, organization_id, write=True) as (org, _):
        repo = PursuitAttachmentsRepository()
        adjunto = repo.get(attachment_id, organization_id=org)
        if adjunto is None:
            return None
        previa = repo.revisiones([attachment_id], organization_id=org).get(attachment_id)
        if (
            previa is not None
            and previa.get("estado") == "pendiente"
            and job_activo(TIPO_REVISION_DOCUMENTO, campo="attachment_id", valor=str(attachment_id))
        ):
            return RevisionDocumento.model_validate(previa)
        pendiente = RevisionDocumento(
            estado="pendiente",
            sobre=datos.sobre,
            con_ia=datos.con_ia and ia_disponible(),
            creada_at=datetime.now(UTC),
            sha256=adjunto["sha256"],
        )
        repo.guardar_revision(
            attachment_id, organization_id=org, revision=pendiente.model_dump(mode="json")
        )
        try:
            enqueue(
                TIPO_REVISION_DOCUMENTO,
                {"attachment_id": attachment_id, "budget_subject": budget_subject},
                organization_id=org,
            )
        except Exception as exc:
            # Sin job diría «pendiente» para siempre: vuelve lo que hubiera.
            repo.guardar_revision(attachment_id, organization_id=org, revision=previa)
            if isinstance(exc, CuotaDeJobsExcedida):
                raise
            log.warning("revision_documento_no_encolada", error=str(exc)[:200])
            raise RevisionNoDisponible(
                "No se pudo poner el documento en la cola de revisión. Inténtalo en unos minutos."
            ) from exc
        return pendiente


# ── Hacerla ──────────────────────────────────────────────────────────────────


def revisar(
    attachment_id: int,
    organization_id: int,
    *,
    extraer: Extractor,
    budget_subject: str | None = None,
    ultimo_intento: bool = False,
) -> dict[str, object]:
    """Lee el adjunto, lo compara con el pliego y guarda lo encontrado.

    Solo escribe sobre una revisión pendiente: si el adjunto se retira mientras tanto,
    no queda nada suyo detrás.
    """
    with tenant_scope(organization_id):
        repo = PursuitAttachmentsRepository()
        adjunto = repo.get(attachment_id, organization_id=organization_id)
        cruda = repo.revisiones([attachment_id], organization_id=organization_id).get(attachment_id)
        if adjunto is None or cruda is None or cruda.get("estado") != "pendiente":
            return {"attachment_id": attachment_id, "estado": "sin_pedir"}
        pedida = RevisionDocumento.model_validate(cruda)
        try:
            hecha = _revisar(adjunto, pedida, extraer=extraer, budget_subject=budget_subject)
        except TextoNoExtraible as exc:
            hecha = _sin_texto(pedida, exc)
        except Exception:
            if ultimo_intento:
                _cerrar_con_error(repo, attachment_id, organization_id, pedida)
            raise
        repo.guardar_revision(
            attachment_id,
            organization_id=organization_id,
            revision=hecha.model_dump(mode="json"),
            solo_si_pendiente=True,
        )
    log.info(
        "revision_documento_hecha",
        attachment_id=attachment_id,
        estado=hecha.estado,
        hallazgos=len(hecha.hallazgos),
    )
    return {
        "attachment_id": attachment_id,
        "estado": hecha.estado,
        "hallazgos": len(hecha.hallazgos),
    }


def _cerrar_con_error(
    repo: PursuitAttachmentsRepository,
    attachment_id: int,
    organization_id: int,
    pedida: RevisionDocumento,
) -> None:
    repo.guardar_revision(
        attachment_id,
        organization_id=organization_id,
        revision=_fallida(pedida).model_dump(mode="json"),
        solo_si_pendiente=True,
    )


def marcar_agotada(attachment_id: int, organization_id: int) -> None:
    """Cierra con error la revisión cuyo job murió sin cerrarla (un fichero que agota la memoria)."""
    from services.jobs import TIPO_REVISION_DOCUMENTO, job_activo

    if job_activo(TIPO_REVISION_DOCUMENTO, campo="attachment_id", valor=str(attachment_id)):
        return
    with tenant_scope(organization_id):
        repo = PursuitAttachmentsRepository()
        cruda = repo.revisiones([attachment_id], organization_id=organization_id).get(attachment_id)
        if cruda is not None:
            _cerrar_con_error(
                repo, attachment_id, organization_id, RevisionDocumento.model_validate(cruda)
            )


def _sin_texto(pedida: RevisionDocumento, exc: TextoNoExtraible) -> RevisionDocumento:
    if exc.estado != "sin_texto":
        return pedida.model_copy(update={"estado": "error", "error": str(exc)})
    return pedida.model_copy(
        update={
            "estado": "hecha",
            "hallazgos": [
                HallazgoDocumento(
                    comprobacion="lectura",
                    gravedad="puntos",
                    titulo="El documento no tiene texto: parece escaneado",
                    detalle=(
                        "Quien lo valore no podrá buscar en él, y algunos pliegos piden un PDF con "
                        "texto. Expórtalo desde el original y vuelve a revisarlo."
                    ),
                )
            ],
            "sin_mirar": ["Sin texto no se ha podido comprobar nada más."],
        }
    )


def _revisar(
    adjunto: Adjunto,
    pedida: RevisionDocumento,
    *,
    extraer: Extractor,
    budget_subject: str | None,
) -> RevisionDocumento:
    from shared.object_store import get_object_store

    contenido = get_object_store().get(adjunto["blob_key"])
    if contenido is None:
        raise TextoNoExtraible("error", "El fichero ya no está en el almacén de documentos.")
    sin_leer: list[str] = []
    leidas = extraer(contenido, adjunto["content_type"], sin_leer)
    # Sin controles: un NUL de un PDF mal codificado haría fallar el guardado de su cita.
    paginas = [unicodedata.normalize("NFC", sin_controles(p.texto)) for p in leidas]

    org = adjunto["organization_id"]
    # Una lectura por tabla y el pliego entero, que puede pesar: nada de esto cambia
    # mientras se aplican las reglas.
    with lecturas_agrupadas():
        fila = PursuitRepository().get(org, adjunto["pursuit_id"])
        if fila is None:
            raise TextoNoExtraible("error", "La oportunidad de este documento ya no existe.")
        expediente = expediente_del_pliego(fila["licitacion_id"])
        documentos = DocumentosRepository()
        vigentes = [d for d in documentos.versiones_del_pliego(expediente) if not d["retirado_at"]]
        pliego = documentos.list_pages_by_licitacion(expediente)
        organizacion = OrganizationRepository().get_by_id(org)
        de_valor, de_formula = criterios_de(fila["licitacion_id"], fila["lote_numero"])

    material = Material(
        paginas=paginas,
        paginado=contenido.startswith(b"%PDF"),
        pliego=pliego,
        criterios_valor=de_valor,
        criterios_formula=de_formula,
        precio=fila["offer_price_eur"],
        importes_oficiales=[
            float(v) for v in (fila["tender_importe"], fila["presupuesto_sin_iva"]) if v
        ],
        organo=fila["tender_organo"],
        expediente=expediente_natural(fila["licitacion_id"]),
        organizacion=organizacion["name"] if organizacion else None,
        hoy=hoy_peninsular(),
        sobre=pedida.sobre,
    )
    hallazgos, sin_mirar = _lectura(material, leidas, vigentes)
    sin_mirar += _sin_leer(contenido, adjunto["content_type"], sin_leer, len(leidas))
    for regla in (reglas.sobre_de_formulas, reglas.extension, reglas.formato, reglas.restos):
        # Sin pliego no hay con qué comparar, y `_lectura` ya lo ha dicho.
        if not pliego and regla in (reglas.extension, reglas.formato):
            continue
        nuevos, avisos = regla(material)
        hallazgos += nuevos
        sin_mirar += avisos
    criterios, avisos = reglas.criterios(material)
    sin_mirar += avisos
    if pedida.con_ia:
        criterios, avisos = _con_modelo(
            attachment_id=adjunto["id"],
            organization_id=org,
            material=material,
            criterios=criterios,
            budget_subject=budget_subject,
        )
        sin_mirar += avisos
    hallazgos += reglas.sin_responder(criterios)
    hallazgos.sort(key=lambda h: reglas.ORDEN_GRAVEDAD.index(h.gravedad))
    return pedida.model_copy(
        update={
            "estado": "hecha",
            "base": base_de(fila, vigentes, (de_valor, de_formula)),
            "paginas": len(paginas) if material.paginado else None,
            "hallazgos": hallazgos,
            "criterios": criterios,
            "sin_mirar": sin_mirar,
        }
    )


def _sin_leer(
    contenido: bytes, content_type: str, sin_leer: Sequence[str], bloques: int
) -> list[str]:
    """Lo que el extractor se deja en los formatos que no son PDF: el precio puede estar ahí."""
    from config.settings import settings

    if not contenido.startswith(b"PK"):
        # De un PDF, las páginas sin texto ya se dicen por su número.
        return []
    avisos = [f"No hemos podido leer {ruta[:200]}." for ruta in sin_leer[:10]]
    if len(sin_leer) > 10:
        avisos.append(f"Tampoco hemos podido leer otros {len(sin_leer) - 10} ficheros del ZIP.")
    if content_type == "application/zip":
        avisos.append(
            "De un ZIP solo leemos los PDF, Word, Excel y OpenDocument que lleva dentro. Sube y "
            "revisa cada documento suelto."
        )
    else:
        avisos.append(
            "De este formato no leemos las cabeceras, los pies, las notas, las hojas ocultas ni "
            "las imágenes. Expórtalo a PDF y revisa ese fichero."
        )
        if bloques >= settings.MAX_DOCUMENT_PAGES:
            avisos.append("El documento es muy largo y no lo hemos leído hasta el final.")
    return avisos


def _numeros(paginas: Sequence[int]) -> str:
    dichas = ", ".join(str(p) for p in paginas[:10])
    return f"{dichas} y {len(paginas) - 10} más" if len(paginas) > 10 else dichas


def _lectura(
    m: Material, leidas: Sequence[PaginaLeida], vigentes: Sequence[VersionPliego]
) -> tuple[list[HallazgoDocumento], list[str]]:
    """Lo que no se pudo leer bien, del documento y del pliego."""
    hallazgos: list[HallazgoDocumento] = []
    sin_mirar: list[str] = []
    vacias = [
        i for i, p in enumerate(m.paginas, start=1) if len("".join(p.split())) < _MIN_CHARS_PAGINA
    ]
    escaneadas = [i for i, p in enumerate(leidas, start=1) if p.ocr]
    if escaneadas:
        hallazgos.append(
            HallazgoDocumento(
                comprobacion="lectura",
                gravedad="revisar",
                titulo="El documento tiene páginas escaneadas"
                if len(escaneadas) < len(m.paginas)
                else "El documento está escaneado",
                detalle=(
                    f"Páginas {_numeros(escaneadas)}. Las hemos leído con reconocimiento de texto: "
                    "alguna cifra puede estar mal leída. Mejor un PDF exportado del original."
                ),
            )
        )
    if vacias and m.paginado:
        sin_mirar.append(
            f"Páginas sin texto que leer: {_numeros(vacias)}. Si llevan una imagen o una captura, "
            "míralas tú."
        )
    if not m.pliego:
        sin_mirar.append(
            "No tenemos el texto del pliego: no comprobamos la extensión, el formato ni qué "
            "importes salen de él."
        )
    elif any(d["status"] != "extracted" for d in vigentes):
        sin_mirar.append("Hay documentos del pliego que no se han podido leer.")
    return hallazgos, sin_mirar


def criterios_de(
    licitacion_id: str, lote_numero: str | None
) -> tuple[list[Criterio], list[Criterio]]:
    """Los criterios de juicio de valor y los de fórmula, de la fuente que más detalle dé."""
    from services.condiciones_oficiales import condiciones_oficiales
    from services.rag.fact_sheet import get_fact_sheet

    oficiales_valor: list[Criterio] = []
    oficiales_formula: list[Criterio] = []
    condiciones = condiciones_oficiales(licitacion_id)
    for ambito in condiciones.ambitos if condiciones else []:
        if ambito.lote_numero not in (None, lote_numero):
            continue
        con_hijos = {c.padre_orden for c in ambito.criterios}
        for c in ambito.criterios:
            if not c.descripcion or c.orden in con_hijos:
                continue
            criterio = Criterio(nombre=" ".join(c.descripcion.split())[:300], texto=c.nota or "")
            if c.tipo_codigo == "SUBJ":
                oficiales_valor.append(criterio)
            elif c.tipo_codigo == "OBJ" or c.es_precio:
                oficiales_formula.append(criterio)

    registro = get_fact_sheet(licitacion_id)
    ficha: TenderFactSheet | None = registro.facts if registro else None
    ficha_valor: list[Criterio] = []
    ficha_formula: list[Criterio] = []
    for hecho in ficha.award_criteria if ficha else []:
        criterio = Criterio(
            nombre=hecho.name,
            texto=hecho.description,
            cita=hecho.evidence[0] if hecho.evidence else None,
        )
        if hecho.criterion_type in ("judgement", "quality"):
            ficha_valor.append(criterio)
        elif hecho.criterion_type in ("automatic", "price"):
            ficha_formula.append(criterio)
    # A igualdad, la ficha: trae la página del pliego.
    return (
        max(ficha_valor, oficiales_valor, key=len),
        max(ficha_formula, oficiales_formula, key=len),
    )


# ── El modelo ────────────────────────────────────────────────────────────────

_PREGUNTA: Final = (
    "Los fragmentos son páginas de una memoria técnica. Para cada criterio de la lista "
    "numerada «criterios por buscar», di si la memoria lo trata y dónde. Devuelve SOLO un "
    "objeto JSON con esta forma: {criterios: [{numero, pagina, cita}]}.\n\n"
    "REGLAS ESTRICTAS:\n"
    "1. `cita` es una frase COPIADA literalmente de esa página, de entre 30 y 250 caracteres, "
    "en la que se ve que se trata el criterio. No la resumas ni la corrijas.\n"
    "2. `pagina` es la del fragmento del que la copias.\n"
    "3. Si no encuentras un criterio, no lo incluyas. No valores si está bien tratado."
)


def _paginas_para_el_modelo(m: Material, usados: int) -> tuple[list[int], bool]:
    """Las páginas con texto que caben, en orden, y si se quedó alguna fuera."""
    elegidas: list[int] = []
    for i, texto in enumerate(m.paginas):
        if len(texto.strip()) < _MIN_CHARS_PAGINA:
            continue
        usados += len(texto) + _CABECERA_DE_PAGINA_IA
        if usados > _MAX_CHARS_IA:
            return elegidas, True
        elegidas.append(i)
    return elegidas, False


def _con_modelo(
    *,
    attachment_id: int,
    organization_id: int,
    material: Material,
    criterios: list[CriterioDocumento],
    budget_subject: str | None,
) -> tuple[list[CriterioDocumento], list[str]]:
    """Busca con una llamada al modelo los criterios que las reglas no encontraron.

    Solo puede mejorar un criterio, y solo con una cita que está en la página que dice.
    Si no hay presupuesto o falla, los criterios quedan como estaban y se cuenta.
    """
    from llm.budget import LLMBudgetExceeded, bind_budget_org, bind_budget_subject
    from llm.client import DEFAULT_MODEL, stream_llm_response
    from llm.json_utils import extract_json_object
    from services.modelos_llm import modelo_para
    from services.rag._fact_sheet_parsing import _normalize_quote, cita_literal_en_texto
    from services.rag.guion_oferta import _consumir_stream

    por_buscar = [i for i, c in enumerate(criterios) if c.estado != "tratado"]
    if not por_buscar:
        return criterios, []
    if not ia_disponible():
        return criterios, ["No se ha usado IA: está desactivada para tus documentos."]
    lista = "\n".join(f"{n}. {criterios[i].nombre}" for n, i in enumerate(por_buscar, start=1))
    elegidas, cortado = _paginas_para_el_modelo(material, len(lista))
    if not elegidas:
        return criterios, ["La IA no ha podido leer el documento: no cabe en una consulta."]
    chunks: list[dict[str, object]] = [
        {"tipo": "criterios por buscar", "texto": lista},
        *(
            {
                "tipo": "memoria técnica",
                "documento_id": attachment_id,
                "page_number": i + 1,
                "texto": material.paginas[i],
            }
            for i in elegidas
        ),
    ]
    bind_budget_subject(budget_subject)
    bind_budget_org(str(organization_id))
    try:
        respuesta = stream_llm_response(
            question=_PREGUNTA,
            docs=[
                {
                    "id_externo": f"adjunto-{attachment_id}",
                    "titulo": "Memoria técnica",
                    "descripcion": "",
                    "chunks": chunks,
                }
            ],
            model=modelo_para("fichas", DEFAULT_MODEL),
            keywords=[],
            mode="extraction",
            max_tokens=2000,
            # Sin otro proveedor de reserva: el texto va a uno y solo a uno.
            fallback=False,
        )
        datos = extract_json_object(_consumir_stream(respuesta))
    except LLMBudgetExceeded as exc:
        return criterios, [f"No se ha usado IA. {exc.para_personas}"]
    except Exception as exc:
        log.warning("revision_documento_ia_fallida", error=type(exc).__name__)
        return criterios, ["La búsqueda con IA ha fallado: los criterios son los de las reglas."]
    finally:
        bind_budget_subject(None)
        bind_budget_org(None)

    revisados = list(criterios)
    devueltos = datos.get("criterios")
    for bruto in cast("list[object]", devueltos) if isinstance(devueltos, list) else []:
        if not isinstance(bruto, dict):
            continue
        numero, pagina, cita = bruto.get("numero"), bruto.get("pagina"), bruto.get("cita")
        if (
            not isinstance(numero, int)
            or not isinstance(pagina, int)
            or not isinstance(cita, str)
            or not 1 <= numero <= len(por_buscar)
            or pagina - 1 not in elegidas
            or not cita_literal_en_texto(cita, _normalize_quote(material.paginas[pagina - 1]))
        ):
            continue
        indice = por_buscar[numero - 1]
        revisados[indice] = revisados[indice].model_copy(
            update={
                "estado": "tratado",
                "con_ia": True,
                "cita": CitaDocumento(
                    pagina=pagina if material.paginado else None,
                    cita=" ".join(sin_controles(cita).split())[:260],
                ),
            }
        )
    if not cortado:
        return revisados, []
    hasta = f"hasta la página {elegidas[-1] + 1}" if material.paginado else "el principio"
    return revisados, [f"La IA solo ha leído {hasta}: el documento no cabía entero."]
