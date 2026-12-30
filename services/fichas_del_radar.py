"""Pide por adelantado la ficha del pliego de lo primero que cada persona ve en su Radar.

El contraste de requisitos y el veredicto salen de la ficha: sin ella, decidir
espera a que alguien la pida y el modelo la lea. El lote de ``pliegos.yml`` va por
interés del equipo y tecnología, sin mirar la puntuación, y corre una vez al día.

Usa los huecos que deja el resumen diario en el cupo de la pasada
(``services/digest_pliego.py``), con el mismo ranking que enseña la pantalla.
"""

from __future__ import annotations

import time
from itertools import islice, zip_longest

from db.connection import lecturas_agrupadas
from db.repositories.organizations import OrganizationRepository
from observability.logging import get_logger
from services.analytics.scoring import ScoringFilters, get_scoring
from services.digest_pliego import MAX_FICHAS_POR_PASADA, encolar_fichas, sin_ficha
from services.jobs import TIPO_FICHA_PLIEGO, job_activo

log = get_logger(__name__)

PRIMERAS_POR_PERSONA = 10
#: shortcut: puntuar todos los Radares cabe en un minuto, guardar el ranking cuando no
#: quepa. El orden al azar evita que se queden fuera siempre los mismos.
_TIEMPO_MAXIMO_SEGUNDOS = 60.0


def pedir_fichas_del_radar(*, ya_pedidas: int) -> int:
    """Encola las que quepan en el cupo, tras las ``ya_pedidas``, y dice cuántas.

    Se reparte por rondas: la primera de cada persona, luego la segunda de cada una.
    """
    cupo = MAX_FICHAS_POR_PASADA - ya_pedidas
    if cupo <= 0:
        return 0
    limite = time.monotonic() + _TIEMPO_MAXIMO_SEGUNDOS
    filtros = ScoringFilters(
        limit=PRIMERAS_POR_PERSONA, exclude_dismissed=True, exclude_con_oportunidad=True
    )
    cuentas = OrganizationRepository().membresias_con_cuenta_activa()
    radares: list[list[str]] = []
    for organization_id, user_id in cuentas:
        if time.monotonic() >= limite:
            log.warning("radar_fichas_sin_tiempo", vistos=len(radares), cuentas=len(cuentas))
            break
        try:
            with lecturas_agrupadas():
                ranking = get_scoring(filtros, organization_id=organization_id, user_id=user_id)
        except Exception as e:
            # Un perfil que no se puede puntuar no deja a los demás sin sus fichas.
            log.warning("radar_fichas_cuenta_fallida", user_id=user_id, error=str(e), exc_info=True)
            continue
        radares.append([o.id_externo for o in ranking.opportunities])

    por_rondas = dict.fromkeys(lic for ronda in zip_longest(*radares) for lic in ronda if lic)
    faltan = sin_ficha(list(por_rondas))
    # Las que ya están en cola, del correo o de una persona, no gastan un hueco.
    libres = (
        lic
        for lic in faltan
        if job_activo(TIPO_FICHA_PLIEGO, campo="licitacion_id", valor=lic) is None
    )
    trabajos = encolar_fichas(list(islice(libres, cupo)), desde=ya_pedidas, anticipada=True)
    log.info("radar_fichas_pedidas", pedidas=len(trabajos), faltan=len(faltan))
    return len(trabajos)
