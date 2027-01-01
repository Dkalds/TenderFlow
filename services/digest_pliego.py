"""La ficha del pliego y el checklist de cada licitación del resumen diario (B3).

El correo diario (``services/email_digest.py``) enseña, por licitación, hasta
tres requisitos de solvencia y el veredicto del checklist frente a la
capacidad de la organización. Este módulo los calcula y se los entrega ya
hechos en la clave ``pliego`` de cada licitación; las funciones de formato
siguen siendo puras.

No hay una segunda implementación del contraste: el veredicto sale de
:func:`services.go_no_go.evaluate`, la misma función pura que responde en la
pestaña Decisión de la oportunidad, con las mismas reglas —ningún ``cumple``
sin evidencia, la publicación oficial de PLACSP manda sobre la ficha LLM en su
familia—. Lo único que cambia es cómo se cargan los datos: en lote, con una
consulta por tabla para todas las licitaciones del correo
(``TenderFactSheetsRepository.get_many``,
``CondicionesOficialesRepository.solvencia_de``), y solo para las que el
correo va a enseñar (:func:`services.email_digest.visibles_por_bloque`).

Dos diferencias con la pestaña, deliberadas:

- **Sin lote.** Una regla avisa del expediente, no de un lote: los requisitos
  de cada lote salen con su número delante, como en el checklist sin lote.
- **Sin seguir republicaciones.** La ficha y las condiciones se leen por el
  ``id_externo`` de la licitación avisada; si es una republicación de TED sin
  ficha propia, el correo no enseña requisitos y la pestaña sí lo hará.

La ficha tiene que existir **antes** de que salga el correo. El lote de
``pliegos.yml`` corre por la tarde, y las coincidencias son de la madrugada: del
2026-12-29, ninguna la tenía por la mañana. Por eso el cierre de la pasada la
pide a la cola (:func:`pedir_fichas_que_faltan`) en cuanto una licitación entra
en el resumen, y antes de enviarlo espera un rato a las que sigan en marcha
(:func:`esperar_fichas`).
"""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

from config import settings
from db.repositories.condiciones_oficiales import CondicionesOficialesRepository
from db.repositories.documentos import DocumentosRepository
from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from observability.logging import get_logger
from services.condiciones_oficiales import construir_condiciones
from services.dedupe import expedientes_del_pliego
from services.email_digest import (
    MAX_REQUISITOS,
    BloqueDigest,
    ChecklistDigest,
    PliegoDigest,
    RequisitoDigest,
    primero_lo_que_cierra,
    visibles_por_bloque,
)
from services.go_no_go import ChecklistVeredicto, GoNoGoChecklist, evaluate
from services.jobs import TIPO_FICHA_PLIEGO, enqueue, job_activo, obtener
from services.rag.ficha_vigente import fichas_vigentes
from services.watchlist import load_pending_digests
from shared.dates import fecha_de_plazo
from shared.dto import CondicionesOficiales, OrganizationCapabilities
from shared.turnos import por_turnos

log = get_logger(__name__)

#: Fichas que una pasada pide: primero las del resumen y, en los huecos que queden,
#: las del Radar (``services/fichas_del_radar.py``). Casan como mucho 7 licitaciones
#: al día; una regla nueva casó 141 de golpe (2026-12-25), y el resto lo hace el
#: lote nocturno, que ya las pone por delante.
MAX_FICHAS_POR_PASADA = 10
#: Segundos entre una y la siguiente: lo que tarda una de media. La cola la
#: atiende un solo consumidor, en orden, y todas a la vez harían esperar un
#: cuarto de hora a quien pulse «Extraer ficha»; así espera más o menos una.
_SEPARACION_SEGUNDOS = 90
#: La de las relecturas, que van por decenas: holgada sobre los 77 s de media, para que
#: la mayor parte del tiempo quien pulse «Extraer ficha» no encuentre ninguna en marcha.
_SEPARACION_RELECTURA_SEGUNDOS = 300
#: Lo que el resumen espera como mucho: caben unas seis pedidas en la misma
#: pasada que envía. El cierre más largo de noviembre y diciembre gastó 26 de sus
#: 45 min (``scrape-daily.yml``).
ESPERA_MAXIMA_SEGUNDOS = 600
_SONDEO_SEGUNDOS = 10

_FAMILIAS_SOLVENCIA = ("economic_solvency", "technical_solvency")


def capacidad_declarada(capacidad: OrganizationCapabilities) -> bool:
    """¿Declaró la organización algo contra lo que contrastar?

    Sin nada, todo requisito sale ``desconocido`` y enseñar el veredicto sería
    decir lo mismo con más palabras: se enseñan los requisitos y se calla.
    """
    return bool(
        capacidad.certificaciones
        or capacidad.facturacion
        or capacidad.referencias
        or capacidad.perfiles_equipo
    )


def _peor(veredictos: list[ChecklistVeredicto]) -> ChecklistVeredicto:
    """``no_cumple`` > ``desconocido`` > ``cumple``, como cada familia."""
    if "no_cumple" in veredictos:
        return "no_cumple"
    if "desconocido" in veredictos:
        return "desconocido"
    return "cumple"


def resumen_de_checklist(
    checklist: GoNoGoChecklist, *, con_capacidad: bool, max_requisitos: int = MAX_REQUISITOS
) -> PliegoDigest | None:
    """Lo que el correo cuenta de un checklist. Pura.

    - **Requisitos:** los de solvencia económica y técnica que el pliego (o la
      publicación oficial) trae de verdad, hasta ``max_requisitos``. Los avisos
      de «la ficha no extrajo nada» de una familia no son requisitos y no
      salen. Con capacidad declarada, cada uno lleva su veredicto.
    - **Checklist:** el peor veredicto de todos los requisitos extraídos —las
      cuatro familias, no solo la solvencia— y su recuento. Solo si se puede
      calcular: hay requisitos y hay capacidad contra la que contrastarlos.

    ``None`` si no hay nada que contar.
    """
    requisitos: list[RequisitoDigest] = [
        RequisitoDigest(
            familia=familia.etiqueta,
            texto=item.requisito,
            veredicto=item.veredicto if con_capacidad else None,
        )
        for familia in checklist.familias
        if familia.familia in _FAMILIAS_SOLVENCIA and not familia.sin_hechos
        for item in familia.items
    ][:max_requisitos]

    extraidos = [
        item.veredicto
        for familia in checklist.familias
        if not familia.sin_hechos
        for item in familia.items
    ]
    resumen: ChecklistDigest | None = None
    if con_capacidad and extraidos:
        resumen = ChecklistDigest(
            veredicto=_peor(extraidos),
            cumple=extraidos.count("cumple"),
            no_cumple=extraidos.count("no_cumple"),
            desconocido=extraidos.count("desconocido"),
        )
    if not requisitos and resumen is None:
        return None
    return PliegoDigest(requisitos=requisitos, checklist=resumen)


def solvencia_publicada(
    licitacion_id: str, filas: list[dict[str, object]]
) -> CondicionesOficiales | None:
    """Las filas de ``solvencia_de`` como condiciones, para ``evaluate``."""
    if not filas:
        return None
    fechas = [str(f["fecha_extraccion"]) for f in filas if f.get("fecha_extraccion")]
    return construir_condiciones(
        licitacion_id,
        {"solvencia": filas, "actualizado": max(fechas) if fechas else None},
    )


def sin_ficha(ids: list[str]) -> list[str]:
    """Las de ``ids``, en su orden, a las que se les puede pedir la ficha ahora.

    Una ficha ``failed`` no se repite aquí; cuándo merece otro intento lo decide el
    lote nocturno (``TenderFactSheetsRepository.list_pending_licitaciones``).
    """
    if not ids:
        return []
    fichas = TenderFactSheetsRepository().get_many(ids)
    con_pliego = DocumentosRepository().con_pliego_a_mano(ids)
    # La ficha de una republicación se guarda en su canónica: aquí seguiría
    # saliendo como pendiente, y se volvería a pagar en cada pasada.
    origen = expedientes_del_pliego(ids)
    return [lic for lic in ids if lic in con_pliego and lic not in fichas and origen[lic] == lic]


def encolar_fichas(
    ids: list[str], *, desde: int = 0, anticipada: bool = False, relectura: bool = False
) -> list[int]:
    """Encola esas fichas, espaciadas a partir del puesto ``desde``.

    Devuelve los jobs, también los que ya estaban en marcha, de otra pasada o de
    quien acaba de abrir la oportunidad. Con ``anticipada`` nadie las espera, y quien
    las atiende puede dejarlas (``scheduler.worker.ejecutar_ficha_pliego``). Con
    ``relectura``, además, se leen aunque ya tengan ficha.

    Sin organización, como las actas: la ficha es dato compartido y la misma
    licitación puede interesar a varias.
    """
    ahora = datetime.now(UTC)
    anticipada = anticipada or relectura
    separacion = _SEPARACION_RELECTURA_SEGUNDOS if relectura else _SEPARACION_SEGUNDOS
    trabajos: list[int] = []
    for puesto, lic in enumerate(ids, start=desde):
        # `enqueue` deduplica por organización: el job de un usuario no lo vería. Y el
        # correo no adopta una anticipada en espera, que puede acabar omitida.
        en_marcha = job_activo(
            TIPO_FICHA_PLIEGO, campo="licitacion_id", valor=lic, anticipadas=anticipada
        )
        trabajos.append(
            en_marcha.id
            if en_marcha
            else enqueue(
                TIPO_FICHA_PLIEGO,
                {
                    "licitacion_id": lic,
                    "model": settings.PLIEGO_FACTS_MODEL,
                    "anticipada": anticipada,
                    "relectura": relectura,
                },
                run_after=ahora + timedelta(seconds=puesto * separacion),
                deduplicar=False,
            )
        )
    return trabajos


def pedir_fichas_que_faltan() -> list[int]:
    """Encola la ficha de lo que saldrá en el resumen diario y aún no la tiene.

    El cupo va por turnos de organización; en cada una, primero lo que cierra antes.
    """
    casadas = [
        fila
        for fila in load_pending_digests("daily")
        # Las de `entry_id` negativo son avisos sobre algo que ya se sigue.
        if int(fila["entry_id"]) > 0
    ]
    hacen_falta = set(sin_ficha(list({str(fila["licitacion_id"]): None for fila in casadas})))
    # Una fila por organización y licitación: dos personas de una no le dan dos turnos.
    por_cerrar = primero_lo_que_cierra(
        list(
            {
                (fila["rule_organization_id"], fila["licitacion_id"]): fila
                for fila in casadas
                if str(fila["licitacion_id"]) in hacen_falta
            }.values()
        )
    )
    repartidas = por_turnos(por_cerrar, lambda fila: fila["rule_organization_id"])
    faltan = list(dict.fromkeys(str(fila["licitacion_id"]) for fila in repartidas))
    trabajos = encolar_fichas(faltan[:MAX_FICHAS_POR_PASADA])
    if trabajos:
        log.info("digest_fichas_pedidas", pedidas=len(trabajos), faltan=len(faltan))
    return trabajos


def esperar_fichas(trabajos: list[int]) -> int:
    """Espera a que terminen, bien o mal, y devuelve cuántas siguen en marcha.

    Pasado :data:`ESPERA_MAXIMA_SEGUNDOS` el resumen sale sin ellas: un correo
    sin requisitos es peor; uno que no llega, mucho peor.
    """
    limite = time.monotonic() + ESPERA_MAXIMA_SEGUNDOS
    while True:
        trabajos = [
            job_id
            for job_id in trabajos
            if (job := obtener(job_id)) is not None and job.estado in ("pending", "running")
        ]
        if not trabajos or time.monotonic() >= limite:
            break
        time.sleep(_SONDEO_SEGUNDOS)
    if trabajos:
        log.warning("digest_sale_sin_fichas", en_marcha=len(trabajos))
    return len(trabajos)


def con_pliegos(bloques: list[BloqueDigest], *, hoy: date | None = None) -> list[BloqueDigest]:
    """Los mismos bloques, con ``pliego`` en cada licitación visible que lo tenga.

    Los avisos (``es_aviso``) se quedan como estaban: hablan de un cambio en
    algo que la persona ya sigue, no de una licitación nueva por decidir. Las
    licitaciones que el correo no va a enseñar tampoco se cargan.
    """
    cupo = visibles_por_bloque(bloques)
    visibles: list[tuple[str, int | None]] = [
        (str(lic.get("id_externo") or ""), bloque.organization_id)
        for bloque, n in zip(bloques, cupo, strict=True)
        if not bloque.es_aviso
        for lic in bloque.licitaciones[:n]
    ]
    ids = sorted({lic_id for lic_id, _ in visibles if lic_id})
    if not ids:
        return bloques

    # Una ficha que no valida no puede tumbar el correo: esa licitación sale sin requisitos.
    fichas = fichas_vigentes(TenderFactSheetsRepository().get_many(ids))
    solvencia = CondicionesOficialesRepository().solvencia_de(ids)
    repo_capacidad = OrganizationCapabilitiesRepository()
    capacidades: dict[int | None, OrganizationCapabilities] = {None: OrganizationCapabilities()}
    for _, org in visibles:
        if org is not None and org not in capacidades:
            capacidades[org] = OrganizationCapabilities.model_validate(repo_capacidad.get(org))

    dia = hoy or date.today()
    resultado: list[BloqueDigest] = []
    for bloque, n in zip(bloques, cupo, strict=True):
        if bloque.es_aviso or n == 0:
            resultado.append(bloque)
            continue
        capacidad = capacidades[bloque.organization_id]
        con_capacidad = capacidad_declarada(capacidad)
        licitaciones = list(bloque.licitaciones)
        for i, lic in enumerate(licitaciones[:n]):
            lic_id = str(lic.get("id_externo") or "")
            record = fichas.get(lic_id)
            oficiales = solvencia_publicada(lic_id, solvencia.get(lic_id, []))
            if record is None and oficiales is None:
                continue
            checklist = evaluate(
                licitacion_id=lic_id,
                # El checklist exige un id ≥ 1. Sin organización (entrada
                # legada) la capacidad es la vacía y el id no se lee: el
                # resumen no lo usa.
                organization_id=bloque.organization_id or 1,
                record=record,
                capabilities=capacidad,
                hoy=dia,
                oficiales=oficiales,
                fecha_presentacion=fecha_de_plazo(lic.get("fecha_limite")),
            )
            pliego = resumen_de_checklist(checklist, con_capacidad=con_capacidad)
            if pliego:
                licitaciones[i] = {**lic, "pliego": pliego}
        resultado.append(replace(bloque, licitaciones=licitaciones))
    return resultado
