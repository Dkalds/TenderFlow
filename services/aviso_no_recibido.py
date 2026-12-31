"""«Era para mí y no me avisasteis»: qué hizo cada regla de una persona con un expediente.

Reutiliza la evaluación criterio a criterio de ``services.watchlist_rules`` (la de
«Revisar regla»), que mira el expediente como estaba al publicarse.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal, cast
from urllib.parse import parse_qs, urlsplit

from pydantic import BaseModel

from db.notifications import AvisoDeRegla, aviso_de_regla
from db.radar_dismissals import descartado_el
from db.repositories.dedupe import canonical_for
from db.repositories.identidad import resolver_id_licitacion
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuits import PursuitRepository
from db.repositories.watchlist import WatchlistRepository
from db.repositories.watchlist_rules import FilaReglaRecibida
from services.email_digest import DIAS_CIERRE_PROXIMO, cierra_pronto
from services.watchlist_rules import (
    DIAS_PRIMERA_EVALUACION,
    WatchlistRule,
    exclusiones,
    llegada_tardia,
    reglas_recibidas,
)
from shared.dates import hoy_peninsular, instante_utc
from shared.dto import PursuitStatus
from shared.types import JsonDict

EstadoDeRegla = Literal[
    "avisada",
    "avisada_por_otra",
    "en_pausa",
    "no_casa",
    "duplicado",
    "llego_tarde",
    "regla_posterior",
    "no_urgente",
    "sin_evaluar",
    "sin_constancia",
]


class ReglaFrenteAExpediente(BaseModel):
    """Qué hizo una regla con el expediente, en una frase."""

    regla_id: int
    nombre: str
    #: Compartida por su equipo: le llega porque se suscribió.
    del_equipo: bool
    estado: EstadoDeRegla
    texto: str


class AvisoDeExpediente(BaseModel):
    """Por qué a esa persona se le avisó, o no, de un expediente."""

    id_externo: str
    existe: bool
    titulo: str | None = None
    #: Cuándo entró en Outvey, que no es cuándo se publicó.
    entro: str | None = None
    duplicado_de: str | None = None
    #: Suyo o de su equipo, y vigente. Sin el motivo: es de quien lo escribió.
    descartado_el: datetime | None = None
    #: Estado de las oportunidades que sus organizaciones ya tienen sobre él.
    oportunidades: list[PursuitStatus] = []
    #: Vacía si no hay ninguna regla que le avise.
    reglas: list[ReglaFrenteAExpediente] = []


def id_de_referencia(referencia: str) -> str:
    """El ``id_externo`` de lo que se pega: el propio id o la dirección de su ficha en Outvey."""
    # shortcut: un número de expediente suelto no se resuelve, hasta que haya un índice por él.
    texto = referencia.strip()
    if texto.startswith(("https://", "http://")):
        return next(iter(parse_qs(urlsplit(texto).query).get("lic", [])), texto)
    return texto


def _dia(valor: object) -> str:
    momento = instante_utc(valor)
    return hoy_peninsular(momento).strftime("%d/%m/%Y") if momento else "un día que no consta"


def _nombre(regla: WatchlistRule) -> str:
    return regla.nombre or regla.keyword or f"Regla {regla.id}"


def _del_correo(fila: FilaReglaRecibida, correo: dict[int, bool]) -> str:
    """La coletilla del correo; vacía si no se sabe (la cola se purga) o si es del equipo."""
    if fila["id"] in correo:
        return (
            " El correo consta como tramitado."
            if correo[fila["id"]]
            else " El correo sigue en la cola, sin salir."
        )
    if fila["propia"] and not fila["email"]:
        return " Esta regla no tiene correo: solo avisa en la campana."
    return ""


def _frente_a(
    regla: WatchlistRule,
    fila: FilaReglaRecibida,
    lic: JsonDict,
    aviso: AvisoDeRegla | None,
    correo: dict[int, bool],
    nombres: dict[int, str],
) -> tuple[EstadoDeRegla, str]:
    """Lo primero que explica el resultado: lo que pasó antes que lo que podría haber pasado."""
    if aviso and aviso["rule_id"] == fila["id"]:
        return (
            "avisada",
            f"Se le avisó el {_dia(aviso['cuando'])} en la campana.{_del_correo(fila, correo)}",
        )
    evaluada = exclusiones(regla, [lic["id_externo"]]).get(lic["id_externo"])
    if evaluada is None:
        return "duplicado", "Es un duplicado de otro expediente, y de los duplicados no se avisa."
    criterios, fallan = evaluada
    if not regla.active:
        resto = f"Tampoco casa, por: {'; '.join(fallan)}." if fallan else "Sin la pausa, casaría."
        return "en_pausa", f"Está en pausa y no avisa de nada. {resto}"
    if fallan:
        return "no_casa", f"No casa por: {'; '.join(fallan)}."
    if aviso:
        otra = nombres.get(aviso["rule_id"] or 0)
        return "avisada_por_otra", (
            f"Casa, pero ya se le había avisado el {_dia(aviso['cuando'])} por "
            f"{f'la regla «{otra}»' if otra else 'otra regla'}: "
            "de cada expediente se avisa una sola vez."
        )
    if llegada_tardia(criterios):
        return "llego_tarde", (
            f"Casa, pero llegó a Outvey el {_dia(lic['primera_extraccion'])}, "
            "con el plazo ya cerrado."
        )
    entro = instante_utc(lic["primera_extraccion"])
    if entro is None:
        return "sin_constancia", "Casa, y no consta ni el aviso ni cuándo entró el expediente."
    creada = instante_utc(fila["created_at"])
    if fila["propia"] and creada and entro < creada - timedelta(days=DIAS_PRIMERA_EVALUACION):
        return "regla_posterior", (
            f"Casa, pero la regla se creó el {_dia(creada)} y una regla nueva solo mira "
            f"los {DIAS_PRIMERA_EVALUACION} días anteriores."
        )
    if not fila["propia"] and fila["suscrita_desde"] and entro < fila["suscrita_desde"]:
        return "regla_posterior", (
            f"Casa, pero se suscribió a esta regla del equipo el {_dia(fila['suscrita_desde'])}, "
            "cuando el expediente ya había entrado."
        )
    if fila["solo_urgentes"] and not cierra_pronto(lic, hoy_peninsular(entro)):
        return "no_urgente", (
            "Casa, pero de esta regla del equipo solo pidió lo que cierra en "
            f"{DIAS_CIERRE_PROXIMO} días o menos."
        )
    ultima = instante_utc(fila["last_notified_at"])
    if ultima is None or ultima < entro:
        return "sin_evaluar", (
            "Casa, pero la regla no se ha vuelto a evaluar desde que entró: "
            "saldrá en la próxima evaluación."
        )
    return "sin_constancia", (
        "Hoy casa y no consta ningún aviso. Puede que al entrar no casara: "
        "la tecnología y otros datos se completan después."
    )


def explicar_aviso(user_id: int, referencia: str) -> AvisoDeExpediente:
    """Qué pasó con ese expediente para esa persona, regla a regla."""
    pedido = id_de_referencia(referencia)
    resuelto = resolver_id_licitacion(pedido)
    lic: JsonDict | None = (
        LicitacionRepository().get_anuncio(resuelto.id_externo) if resuelto else None
    )
    if lic is None:
        return AvisoDeExpediente(id_externo=pedido, existe=False)
    id_externo = str(lic["id_externo"])
    organizaciones = [
        o["id"] for o in OrganizationRepository().list_for_user_con_personal(user_id)[0]
    ]
    aviso = aviso_de_regla(user_id, id_externo)
    correo = WatchlistRepository().correo_del_expediente(user_id, id_externo)
    recibidas = reglas_recibidas(user_id)
    nombres = {fila["id"]: _nombre(regla) for regla, fila in recibidas}
    reglas = []
    for regla, fila in recibidas:
        estado, texto = _frente_a(regla, fila, lic, aviso, correo, nombres)
        reglas.append(
            ReglaFrenteAExpediente(
                regla_id=fila["id"],
                nombre=nombres[fila["id"]],
                del_equipo=not fila["propia"],
                estado=estado,
                texto=texto,
            )
        )
    return AvisoDeExpediente(
        id_externo=id_externo,
        existe=True,
        titulo=lic["titulo"],
        entro=lic["primera_extraccion"],
        duplicado_de=canonical_for(id_externo),
        descartado_el=descartado_el(id_externo, user_id=user_id, organization_ids=organizaciones),
        oportunidades=cast(
            "list[PursuitStatus]",
            PursuitRepository().estados_del_expediente(id_externo, organizaciones),
        ),
        reglas=reglas,
    )
