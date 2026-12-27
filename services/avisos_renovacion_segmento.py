"""Avisa de los contratos del segmento de cada regla que se acercan a su fin.

Una regla de seguimiento avisaba solo de licitaciones nuevas. Aquí avisa además
de los contratos **ya adjudicados** de ese mismo mercado que vencen y de quién
los tiene, con meses para preparar la relicitación. Es un productor más del
outbox (``services/avisos_outbox.emitir_avisos``): escribe un
``renovacion.en_segmento`` y el despachador lo reparte según Ajustes.

**Qué es «vence».** Lo que dice la pantalla de Renovaciones:
``db.repositories.renovaciones`` pone la ventana y la fecha de fin, y
``services.segmento_renovaciones`` el segmento. Aquí no hay otra definición.

**Sin avalancha.** Un aviso por regla y pasada, con el recuento y los primeros
contratos, también la primera vez: a diferencia de los demás productores, este sí
mira atrás, porque lo que ya está dentro de la ventana es justo lo que se quiere
saber. Se evalúa una vez al día y cada regla avisa como mucho una vez cada
:data:`DIAS_ENTRE_AVISOS`; lo que cruza entretanto sale en el siguiente.

**Sin repetir.** El evento guarda en ``avisados`` cada contrato con la ventana y
la fecha con que se avisó, y :func:`_ya_avisado` lo compara. El evento se
conserva un año desde que se reparte (``RETENTION_DOMAIN_EVENTS_DAYS``), que es
lo que abarca la ventana más larga.

**Lo que avisan otras vías.** Seguir un contrato o su órgano no lo saca de aquí:
el favorito avisa a 30, 7 y 1 días del fin y la oportunidad abierta no lo mira.
Solo se calla lo que ya se contó (:func:`_contados_por_cuentas`) y la cartera
propia cuando su aviso le llega a alguien (``cartera_con_aviso``).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta

from pydantic import ValidationError

from db.database import get_cursor, set_cursor
from db.events import (
    EventoDominio,
    append_domain_event,
    eventos_de_agregados,
    vencimientos_contados_por_cuentas,
)
from db.job_locks import acquire, release
from db.repositories import notification_preferences
from db.repositories.organizations import OrganizationRepository
from db.repositories.renovaciones import (
    VencimientoVentana,
    cartera_con_aviso,
    casan_con_segmentos,
    vencimientos_de_la_ventana,
)
from db.repositories.watchlist_rules import filas_de_reglas_a_evaluar
from observability.logging import get_logger
from services.avisos import (
    ContratoQueVence,
    detalle_de_vencimientos,
    titular_de_vencimientos,
)
from services.cartera import ventana_cruzada
from services.renovaciones_prorroga import sumar_meses
from services.segmento_renovaciones import Segmento
from services.watchlist_rules import WatchlistRule

log = get_logger(__name__)

EVENTO = "renovacion.en_segmento"
AGREGADO = "watchlist_rule"
CURSOR = "outbox_renovaciones_segmento"

#: Lo que retiene el cerrojo una pasada que muere sin soltarlo. La evaluación
#: son segundos; pasado el plazo, la siguiente la repite.
TTL_CERROJO_S = 600

#: La ventana de ``cuenta.vencimiento_proximo`` (``avisos_outbox.DIAS_VENCIMIENTO``).
VENTANA_CUENTA_MESES = 6

#: Meses antes del fin en que se avisa de un contrato. A diferencia de la cartera
#: propia (6, 3 y 1): el contrato es de otro, y a un año se está a tiempo de
#: conocer al órgano antes de que escriba el pliego. A un mes la relicitación ya
#: está publicada, y de esa avisa la regla como licitación nueva.
VENTANAS_MESES: tuple[int, ...] = (12, 6, 3)

#: Días que descansa una regla entre dos avisos. Con una cartera viva, cada día
#: cruza algún contrato: sin descanso, el aviso agrupado sería uno diario.
DIAS_ENTRE_AVISOS = 7

#: Contratos con sus datos que lleva el evento; de los demás, el recuento.
MAX_CONTRATOS_EN_AVISO = 10

#: Segmentos por consulta: acota la sentencia, no el trabajo.
SEGMENTOS_POR_CONSULTA = 20


class _Regla:
    """Una regla que puede avisar, con a quién y de qué."""

    def __init__(self, regla: WatchlistRule, user_id: int, organization_id: int) -> None:
        self.id = str(regla.id)
        self.user_id = user_id
        self.organization_id = organization_id
        self.segmento = Segmento.de_regla(regla)
        self.nombre = regla.nombre or self.segmento.describir()


def _reglas_que_vigilan() -> list[_Regla]:
    """Las reglas activas con segmento, de quien sigue en su organización.

    La regla avisa a su **dueño** aunque esté compartida con la organización,
    igual que con las licitaciones nuevas. Sin organización no hay campana donde
    escribir, y quien dejó el equipo conserva la fila de la regla pero no puede
    seguir recibiendo lo que mira ese equipo.
    """
    reglas: list[_Regla] = []
    for fila in filas_de_reglas_a_evaluar():
        user_id, organization_id = fila.get("user_id"), fila.get("organization_id")
        if user_id is None or organization_id is None:
            continue
        try:
            regla = _Regla(
                WatchlistRule.model_validate({**fila, "active": True}),
                int(user_id),
                int(organization_id),
            )
        except ValidationError:
            log.warning("renovaciones_segmento_regla_ilegible", rule_id=fila.get("id"))
            continue
        if not regla.segmento.vacio:
            reglas.append(regla)
    activas = OrganizationRepository().membresias_activas({r.organization_id for r in reglas})
    return [r for r in reglas if (r.organization_id, r.user_id) in activas]


def _descansan(previos: Mapping[str, Sequence[EventoDominio]], hoy: date) -> set[str]:
    """Reglas que avisaron hace menos de :data:`DIAS_ENTRE_AVISOS`."""
    desde = (hoy - timedelta(days=DIAS_ENTRE_AVISOS)).isoformat()
    return {
        rule_id for rule_id, eventos in previos.items() if eventos[-1]["created_at"][:10] > desde
    }


def _casan(segmentos: Iterable[Segmento], ids: Sequence[str]) -> dict[Segmento, set[str]]:
    """Qué contratos casan con cada segmento, sin mirar el importe."""
    distintos = list(segmentos)
    casan: dict[Segmento, set[str]] = {}
    for i in range(0, len(distintos), SEGMENTOS_POR_CONSULTA):
        lote = distintos[i : i + SEGMENTOS_POR_CONSULTA]
        casan.update(
            zip(lote, casan_con_segmentos([s.clausulas() for s in lote], ids), strict=True)
        )
    return casan


def _en_importe(segmento: Segmento, importe: float | None) -> bool:
    """El filtro de importe de la pantalla: sin importe publicado no se cumple ninguno.

    Un 0 es «no informado» y no cumple un máximo (``db.sql_fragments.importe_hasta_sql``).
    """
    if segmento.min_importe is None and segmento.max_importe is None:
        return True
    if importe is None:
        return False
    return (segmento.min_importe is None or importe >= segmento.min_importe) and (
        segmento.max_importe is None or 0 < importe <= segmento.max_importe
    )


def _contratos(filas: Iterable[VencimientoVentana], hoy: date) -> list[ContratoQueVence]:
    """Una entrada por contrato, aunque lo tengan varias empresas (UTE o lotes).

    ``filas`` llega por fecha de fin, así que la que se dice es la más próxima.
    """
    por_id: dict[str, ContratoQueVence] = {}
    for fila in filas:
        contrato = por_id.get(fila["licitacion_id"])
        if contrato is None:
            ventana = ventana_cruzada(fila["fecha_fin"], hoy, VENTANAS_MESES)
            if ventana is None:
                continue
            contrato = por_id[fila["licitacion_id"]] = {
                "licitacion_id": fila["licitacion_id"],
                "titulo": fila["titulo"],
                "organo": fila["organo"],
                "adjudicatarias": [],
                "fecha_fin": fila["fecha_fin"],
                "fecha_fin_origen": fila["fecha_fin_origen"],
                "ventana_meses": ventana,
            }
        contrato["adjudicatarias"].append(
            {"empresa": fila["empresa"], "importe_adjudicado": fila["importe_adjudicado"]}
        )
    return list(por_id.values())


def _avisos_previos(eventos: Sequence[EventoDominio]) -> dict[str, list[tuple[int, str]]]:
    """``contrato → [(ventana, fecha de fin)]`` de lo que ya contó una regla."""
    previos: dict[str, list[tuple[int, str]]] = {}
    for evento in eventos:
        for licitacion_id, ventana, fecha_fin in evento["payload"].get("avisados") or []:
            previos.setdefault(str(licitacion_id), []).append((int(ventana), str(fecha_fin)))
    return previos


def _ya_avisado(contrato: ContratoQueVence, previos: Sequence[tuple[int, str]]) -> bool:
    """¿Volver a contarlo no diría nada nuevo?

    Ya se avisó en esta ventana o en una más urgente, y la fecha de fin no se ha
    ido desde entonces más allá de la ventana entera. Una prórroga de un mes que
    lo saca y lo vuelve a meter no es noticia; una de un año, sí: es otro final.
    """
    ventana = contrato["ventana_meses"]
    return any(
        previa <= ventana and contrato["fecha_fin"] < (sumar_meses(fecha, ventana) or "")
        for previa, fecha in previos
    )


def emitir_vencimientos_de_segmentos(hoy: date | None = None) -> int:
    """Un ``renovacion.en_segmento`` por regla con contratos por contar.

    Una evaluación al día: la pasada del despachador corre varias, y ni las
    ventanas ni las fechas cambian entre una y otra. Con cerrojo, porque el
    cierre y el cron pueden coincidir: entre leer lo ya avisado y escribir, la
    otra pasada emitiría lo mismo.
    """
    dia = hoy or datetime.now(UTC).date()
    if _evaluado(dia):
        return 0
    holder = uuid.uuid4().hex
    if not acquire(CURSOR, ttl_seconds=TTL_CERROJO_S, holder=holder):
        return 0
    try:
        # Otra vez, ya con el cerrojo: la pasada que lo tenía pudo terminar.
        return 0 if _evaluado(dia) else _evaluar(dia)
    finally:
        release(CURSOR, holder=holder)


def _evaluado(dia: date) -> bool:
    cursor = get_cursor(CURSOR) or {}
    return str(cursor.get("last_seen_updated") or "")[:10] >= dia.isoformat()


def _evaluar(dia: date) -> int:
    reglas = _reglas_que_vigilan()
    previos = eventos_de_agregados(EVENTO, AGREGADO, [r.id for r in reglas])
    descansan = _descansan(previos, dia)
    reglas = [r for r in reglas if r.id not in descansan]
    emitidos = _avisar(reglas, previos, dia) if reglas else 0
    set_cursor(CURSOR, last_seen_updated=dia.isoformat())
    return emitidos


def _contados_por_cuentas(
    organization_ids: Iterable[int], licitacion_ids: Collection[str]
) -> set[tuple[int, int, str, str]]:
    """``(persona, organización, contrato, fecha de fin)`` que ya contó el aviso de una cuenta.

    Solo si le llegó: ese aviso va a la campana, y quien lo apagó en Ajustes no
    se ha enterado.
    """
    contados = vencimientos_contados_por_cuentas(set(organization_ids), licitacion_ids)
    apagado = {
        (user_id, organization_id)
        for user_id, organization_id in {(c[0], c[1]) for c in contados}
        if notification_preferences.resolver(
            user_id,
            tipo="cuenta.vencimiento_proximo",
            canal="in_app",
            organization_id=organization_id,
        )
        == "off"
    }
    return {c for c in contados if (c[0], c[1]) not in apagado}


def _avisar(
    reglas: Sequence[_Regla], previos: Mapping[str, Sequence[EventoDominio]], hoy: date
) -> int:
    filas = vencimientos_de_la_ventana(months_ahead=max(VENTANAS_MESES))
    ids = list(dict.fromkeys(f["licitacion_id"] for f in filas))
    casan = _casan(dict.fromkeys(r.segmento for r in reglas), ids)

    candidatos = set().union(*casan.values())
    organizaciones = {r.organization_id for r in reglas}
    propios = cartera_con_aviso(organizaciones, candidatos)
    por_cuentas = _contados_por_cuentas(organizaciones, candidatos)

    emitidos = 0
    for regla in reglas:
        contados = _avisos_previos(previos.get(regla.id, ()))
        contratos = [
            contrato
            for contrato in _contratos(
                (
                    f
                    for f in filas
                    if f["licitacion_id"] in casan[regla.segmento]
                    and _en_importe(regla.segmento, f["importe_adjudicado"])
                ),
                hoy,
            )
            if (regla.organization_id, contrato["licitacion_id"]) not in propios
            # Lo que contó la cuenta a seis meses no calla el aviso de los tres.
            and not (
                contrato["ventana_meses"] >= VENTANA_CUENTA_MESES
                and (
                    regla.user_id,
                    regla.organization_id,
                    contrato["licitacion_id"],
                    contrato["fecha_fin"],
                )
                in por_cuentas
            )
            and not _ya_avisado(contrato, contados.get(contrato["licitacion_id"], ()))
        ]
        if contratos:
            _emitir(regla, contratos)
            emitidos += 1
    return emitidos


def _emitir(regla: _Regla, contratos: list[ContratoQueVence]) -> None:
    meses = max(c["ventana_meses"] for c in contratos)
    append_domain_event(
        EVENTO,
        regla.id,
        AGREGADO,
        {
            "rule_id": int(regla.id),
            "titulo": regla.nombre,
            "total": len(contratos),
            "contratos": contratos[:MAX_CONTRATOS_EN_AVISO],
            #: La base de todos los `importe_adjudicado` (ADR-032).
            "importe_base": "sin_iva",
            "enlace": regla.segmento.ruta(meses=meses),
            "aviso_titulo": titular_de_vencimientos(len(contratos)),
            "aviso_detalle": detalle_de_vencimientos(contratos, len(contratos)),
            "avisados": [
                [c["licitacion_id"], c["ventana_meses"], c["fecha_fin"]] for c in contratos
            ],
            "organization_id": regla.organization_id,
            "seguidores": [{"user_id": regla.user_id, "organization_id": regla.organization_id}],
        },
        organization_id=regla.organization_id,
    )
