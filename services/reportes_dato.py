"""F6.2 — «este dato está mal»: la entrada que el usuario no tenía.

El producto vende confianza en el dato y sólo aceptaba una corrección: la
tecnología, desde el panel de active learning. Un usuario que ve la CCAA
cambiada, un expediente duplicado o un adjudicatario que no es, no tiene dónde
decirlo — y quien no puede corregir, deja de confiar y de mirar.

Dónde aterrizan los reportes
----------------------------
En ``ml_feedback``, con ``source = 'reporte:<tipo>'``. No es un atajo: es la
cola de revisión que ya existe, con su expediente, su nota, su autor y su
fecha, y **todos** sus consumidores de ML filtran por ``source='revision_ti'``
(``services/ml/classifier_training.py``, ``scheduler/concept_drift.py``) o por ``source``
en ``FUENTES_HUMANAS`` -- ``revision_ti`` desde el plan de clasificación en
tres niveles, ``human`` histórico -- (``db/model_registry.py``,
``db/repositories/licitaciones.py``). Un reporte por tanto no puede
convertirse en una etiqueta de entrenamiento por accidente, que es el único
riesgo real de reutilizar esta tabla.

Los tipos que tienen cola propia aguas abajo —``duplicado`` va a la revisión
de dedupe, ``adjudicatario`` a ``empresa_review_queue``— se distinguen por su
``source`` y se recogen desde ahí. La alternativa era una tabla nueva por
tipo, que es tres colas más que mantener para el mismo trabajo.

Qué pasa después
----------------
Los resuelve solos el paso ``reportes_dato`` del cierre (``scraper.reportes_dato``):
relee la fuente, la escribe por el upsert de siempre y compara (:func:`contrastar`).
El estado, la regla y la fecha quedan en la fila (v210), quien lo envió recibe un
aviso en la campana y un administrador puede cambiar lo que decidió la regla desde
``/ops``. Medido el 2026-12-26: dos reportes en total, los dos sobre avisos de TED.

``relevante`` se guarda a 0 porque la columna es NOT NULL y porque es lo que
un reporte significa: una señal negativa sobre esta fila. Ningún consumidor la
lee para estos registros.
"""

from __future__ import annotations

import hashlib
import json
from typing import Final, Literal, NamedTuple, get_args

from db.events import append_domain_event
from db.repositories.feedback import DatosReportables, FeedbackRepository, ReporteAbierto
from db.repositories.licitaciones import PREFIJO_REPORTE
from db.repositories.organizations import OrganizationRepository
from observability.logging import get_logger

log = get_logger(__name__)

_repo = FeedbackRepository()

#: Lista cerrada. Abierta no se podría agregar —el mismo argumento que D37 usa
#: para los motivos de pérdida— y la vista de Calidad quedaría sin cortes.
TipoReporte = Literal[
    "tecnologia",
    "ccaa",
    "duplicado",
    "importe",
    "adjudicatario",
    "otro",
]

TIPOS_REPORTE: Final[tuple[str, ...]] = get_args(TipoReporte)

#: Prefijo de ``ml_feedback.source`` para estas filas. Se comparte con la
#: consulta de la vista de Calidad, que agrupa por él.
#: Se importa de `db/`, que es quien la usa en el anti-join de la cola de
#: active learning: dos copias del prefijo y esa cola se vacía sola.
PREFIJO_SOURCE: Final = PREFIJO_REPORTE

#: A qué cola de revisión pertenece cada tipo. Es documentación ejecutable: el
#: test comprueba que todo tipo tiene destino, para que añadir uno nuevo
#: obligue a decidir quién lo revisa en vez de dejarlo cayendo en el limbo.
COLA_POR_TIPO: Final[dict[str, str]] = {
    "tecnologia": "ml_feedback",
    "ccaa": "ml_feedback",
    "importe": "ml_feedback",
    "otro": "ml_feedback",
    "duplicado": "dedupe",
    "adjudicatario": "empresas",
}


#: En qué acaba un reporte (``ml_feedback.reporte_estado``, v210). NULL = abierto.
EstadoReporte = Literal["corregido", "coincide_con_la_fuente", "no_contrastable"]
CORREGIDO: Final = "corregido"
COINCIDE: Final = "coincide_con_la_fuente"
NO_CONTRASTABLE: Final = "no_contrastable"

EVENTO_RESUELTO: Final = "licitacion.reporte_resuelto"

#: Lo que lee en la campana quien envió el reporte.
_DETALLE_POR_ESTADO: Final[dict[EstadoReporte, str]] = {
    "corregido": "Tenías razón: el dato ya está corregido.",
    "coincide_con_la_fuente": (
        "Lo hemos contrastado con la fuente oficial y publica lo mismo que mostramos."
    ),
    "no_contrastable": (
        "No hemos podido contrastarlo con la fuente oficial. Hemos avisado a quien "
        "administra los datos."
    ),
}


class Resolucion(NamedTuple):
    estado: EstadoReporte
    regla: str


def registrar_reporte(
    *,
    id_externo: str,
    tipo: TipoReporte,
    comentario: str | None,
    user_id: int | None,
) -> str:
    """Guarda el reporte y devuelve su marca de tiempo, o la del que ya estaba abierto.

    Lanza ``TopeDeReportesAlcanzado`` si la persona tiene abiertos los que caben.

    El comentario es opcional y va tal cual a ``nota``: es texto del usuario
    sobre un expediente concreto, así que **no** viaja a la telemetría (sólo
    el ``tipo``, que es categórico) y no se usa para nada automático.
    """
    datos = _repo.datos_reportables([id_externo]).get(id_externo)
    creado = _repo.insertar_reporte(
        expediente=id_externo,
        prefijo=PREFIJO_SOURCE,
        tipo=tipo,
        nota=(comentario or "").strip()[:2000],
        user_id=user_id,
        huella=huella(tipo, datos),
    )
    log.info("dato_reportado", tipo=tipo, cola=COLA_POR_TIPO[tipo])
    return creado


# ---------------------------------------------------------------------------
# Resolución (paso `reportes_dato` del cierre, `scraper.reportes_dato`)
# ---------------------------------------------------------------------------


def _sha(valor: object) -> str:
    return hashlib.sha256(json.dumps(valor).encode()).hexdigest()


def huella(tipo: str, datos: DatosReportables | None) -> str | None:
    """SHA-256 de lo que se reporta, o ``None`` si no hay nada con que contrastarlo.

    La huella y no el valor: basta para saber si cambió, y no copia el NIF de un
    adjudicatario que puede ser una persona física.

    De los adjudicatarios y de las marcas de duplicado va una por elemento,
    separadas por espacios: hay que saber cuál se fue y cuál es nueva, no solo que
    la lista es otra. Un adjudicatario lleva las de su NIF y su nombre unidas con
    ``+``: la fuente que añade el NIF que faltaba no ha cambiado de empresa.
    """
    if datos is None:
        return None
    if tipo == "adjudicatario":
        empresas = {"+".join(_sha(x) for x in par if x) for par in datos["adjudicatarios"]}
        return " ".join(sorted(empresas - {""}))
    if tipo == "duplicado":
        return " ".join(sorted({_sha(marca) for marca in datos["marcas_duplicado"]}))
    if tipo == "importe":
        importes = (
            datos["importe"],
            datos["importe_base_sin_iva"],
            datos["importe_con_iva"],
            datos["valor_estimado"],
        )
        # Seis cifras: una fila antigua guarda el `real` de antes de v156 y
        # releerla movería los decimales sin que el importe haya cambiado.
        valor: list[str | None] = [None if i is None else f"{i:.6g}" for i in importes]
    elif tipo == "ccaa":
        valor = [datos["ccaa"], datos["provincia"]]
    else:
        return None
    return _sha(valor)


def _se_ha_ido_alguno(antes: str, ahora: str) -> bool:
    """Algún adjudicatario de *antes* ya no está, ni por su NIF ni por su nombre.

    Si no había ninguno, basta con que ahora lo haya: era lo que faltaba.
    """
    siguen = set(ahora.replace("+", " ").split())
    return (not antes and bool(ahora)) or any(
        siguen.isdisjoint(empresa.split("+")) for empresa in antes.split()
    )


def _contrastar_duplicado(antes: str, marcas: list[str]) -> Resolucion | None:
    """Lo decide ``services.dedupe_revision`` (o una persona), no la fuente.

    Solo cuentan las marcas que no estaban al reportar: la canónica de un par
    confirmado hace meses no está bien por eso.
    """
    conocidas = set(antes.split())
    nuevas = {marca.split(" ", 1)[0] for marca in marcas if _sha(marca) not in conocidas}
    if "confirmed" in nuevas:
        return Resolucion(CORREGIDO, "duplicado_confirmado")
    if "rejected" in nuevas and not any(marca.startswith("pending ") for marca in marcas):
        return Resolucion(COINCIDE, "duplicado_descartado")
    return None


def contrastar(
    tipo: str,
    *,
    creado_en: str,
    huella_reportada: str | None,
    datos: DatosReportables | None,
) -> Resolucion | None:
    """El veredicto sobre un reporte, o ``None`` si todavía no se puede dar. Pura.

    La fuente ha hablado si la fila se volvió a leer de ella **después** del
    reporte: por la relectura dirigida del paso (TED y PSCP) o porque la ingesta
    normal la trajo otra vez (el resto). Entonces basta mirar si el dato es otro;
    antes, un cambio es nuestro (un relleno interno) y no dice nada de la fuente.
    """
    if datos is None:
        return Resolucion(NO_CONTRASTABLE, "expediente_retirado")
    actual = huella(tipo, datos)
    if actual is None:
        # `tecnologia` la pone nuestra clasificación y `otro` no dice qué dato es.
        return Resolucion(NO_CONTRASTABLE, "la_fuente_no_lo_publica")
    antes = actual if huella_reportada is None else huella_reportada
    if tipo == "duplicado":
        return _contrastar_duplicado(antes, datos["marcas_duplicado"])
    if (datos["fecha_extraccion"] or "") <= creado_en:
        return None
    if actual == antes:
        return Resolucion(COINCIDE, "la_fuente_dice_lo_mismo")
    if tipo == "adjudicatario" and not _se_ha_ido_alguno(antes, actual):
        # Los reportados siguen y hay más, o uno trae otro NIF: no se sabe si era eso.
        return None
    return Resolucion(CORREGIDO, "la_fuente_dice_otra_cosa")


def cerrar(
    reporte_id: int, *, estado: EstadoReporte, resuelto_por: str, creado_en: str | None = None
) -> bool:
    """Cierra un reporte y avisa en la campana a quien lo envió.

    ``resuelto_por`` es ``auto:<regla>`` o el id de quien decide en la consola, y
    ``creado_en``, el del reporte que contrastó la regla (ver
    ``FeedbackRepository.cerrar_reporte``). ``False`` si ya no se podía.
    """
    reporte = _repo.cerrar_reporte(
        reporte_id,
        prefijo=PREFIJO_SOURCE,
        estado=estado,
        resuelto_por=resuelto_por,
        creado_en=creado_en,
    )
    if reporte is None:
        return False
    log.info(
        "reporte_dato_resuelto", tipo=reporte["tipo"], estado=estado, resuelto_por=resuelto_por
    )
    try:
        _avisar_a_quien_reporto(reporte, estado)
    except Exception:
        # El reporte ya está cerrado: sin aviso, pero no se vuelve a abrir por eso.
        log.warning("reporte_dato_aviso_fallido", reporte_id=reporte_id, exc_info=True)
    return True


def _avisar_a_quien_reporto(reporte: ReporteAbierto, estado: EstadoReporte) -> None:
    user_id = reporte["user_id"]
    if user_id is None:  # lo envió una API key
        return
    # El reporte no guarda desde qué organización se envió. Van las personales
    # primero: la última es la del equipo, si la hay, que es donde trabaja.
    # shortcut: con varios equipos avisa en uno solo, guardar la organización del
    # reporte si alguien echa en falta el aviso en otro.
    organizaciones, _ = OrganizationRepository().list_for_user_con_personal(user_id)
    if not organizaciones:
        return
    organization_id = int(organizaciones[-1]["id"])
    append_domain_event(
        EVENTO_RESUELTO,
        reporte["expediente"],
        "licitacion",
        {
            "id_externo": reporte["expediente"],
            "licitacion_id": reporte["expediente"],
            "titulo": reporte["titulo"],
            "reporte_id": reporte["id"],
            "tipo": reporte["tipo"],
            "estado": estado,
            "aviso_detalle": _DETALLE_POR_ESTADO[estado],
            "seguidores": [{"organization_id": organization_id, "user_id": user_id}],
        },
        organization_id=organization_id,
    )
