"""Cómo va el año de una organización, y lo que preveía mes a mes.

El previsto a fin de año se recalcula con lo que hay abierto hoy, así que el de
marzo no se puede reconstruir en diciembre: se guarda una vez al mes y Dirección lo
enseña junto a cómo acabó el año.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from db.repositories import previstos_mensuales
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuits import MetricRow, PursuitRepository
from observability.logging import get_logger
from services.direccion_prevision import ObjetivoAnual, objetivo_anual
from services.organizations import ajustes_guardados
from services.pursuits_metricas import _valor_ponderado
from shared.dates import hoy_peninsular
from shared.tenant_context import tenant_scope

log = get_logger(__name__)


class PrevistoMes(BaseModel):
    """En cuánto acabaría el año, según lo que había ese mes."""

    model_config = ConfigDict(extra="forbid")

    #: Día 1 del mes. El previsto es el de su año.
    mes: date
    fin_previsto_eur: float = Field(ge=0)


def anio_de(organization_id: int, filas: Sequence[MetricRow], hoy: date) -> ObjetivoAnual:
    """El año de ``hoy`` con la misma cuenta que Dirección.

    Sin los valores por defecto si falla la lectura de los ajustes: aquí no hay
    pantalla que los declare, y la foto del mes se quedaría con ellos.
    """
    ajustes = ajustes_guardados(
        OrganizationRepository().get_settings(organization_id), organization_id
    )
    prevision = _valor_ponderado(filas, ajustes, hoy).prevision
    return objetivo_anual(filas, ajustes.objetivo_anual_eur, prevision, hoy)


def guardar_previstos_del_mes(hoy: date | None = None) -> int:
    """Guarda el previsto de cada organización que aún no tiene el de este mes.

    Sin nada ganado ni previsto no se guarda: no es un previsto de cero, es que
    todavía no hay nada que prever, y se vuelve a mirar en la pasada siguiente.

    Raises:
        RuntimeError: si alguna falló. Las demás quedan guardadas.
    """
    dia = hoy or hoy_peninsular()
    mes = dia.replace(day=1)
    guardados = fallidos = 0
    for organization_id in previstos_mensuales.organizaciones_sin_previsto(mes):
        try:
            with tenant_scope(organization_id):
                filas = PursuitRepository().metric_rows(organization_id)
                anio = anio_de(organization_id, filas, dia)
                # shortcut: si falla la lectura de lo que tarda cada órgano, se guarda el
                # previsto sin esa corrección, no guardarlo si deja de ser algo puntual.
                if total := anio.fin_previsto_eur:
                    previstos_mensuales.guardar(organization_id, mes, total)
                    guardados += 1
        except Exception:
            fallidos += 1
            log.warning("previsto_mensual_fallido", organization_id=organization_id, exc_info=True)
    if fallidos:
        raise RuntimeError(f"previsto mensual: {fallidos} organización(es) sin guardar")
    return guardados


def previstos_desde(organization_id: int, mes: date) -> list[PrevistoMes]:
    return [
        PrevistoMes(mes=fila["mes"], fin_previsto_eur=float(fila["fin_previsto_eur"]))
        for fila in previstos_mensuales.desde(organization_id, mes)
    ]
