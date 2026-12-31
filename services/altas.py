"""Altas por fuente y día: si ha entrado el dato de hoy y si es lo normal.

La frescura (``services/source_health.py``) dice si la pasada fue bien. No dice
cuánto entró: PLACSP pasó del 15 al 22 de diciembre de 2026 sin una sola
licitación nueva con todas sus pasadas en verde.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from statistics import median
from typing import Literal

from pydantic import BaseModel, Field

from db.repositories.source_health import SourceHealthRepository
from services._data_cache import SignalAwareCache
from shared.dates import hoy_peninsular
from shared.fuentes import ESTADO_FUENTE_APAGADA, REGISTERED_SOURCES

DIAS_VISIBLES = 8
_SEMANAS_DE_REFERENCIA = 4
#: Días anteriores a los visibles que también se evalúan: un parón que empezó
#: antes de la ventana tiene que llegar marcado a su primer día.
_DIAS_DE_ARRASTRE = 7
#: Un día con menos de esta parte de su normal sale «por debajo».
_UMBRAL = 0.5

#: Las fuentes en las que un día flojo dice algo: en las cinco semanas hasta el
#: 2026-12-30 dieron entre 764 (TED) y 1.853 altas (PSCP). Las demás, 72 como
#: mucho, y un día a cero es lo corriente.
FUENTES_CON_VOLUMEN = frozenset({"placsp", "ted", "pscp", "placsp_agregadas"})

_altas: SignalAwareCache[list[tuple[str, date, int]]] = SignalAwareCache(ttl=900)


class AltasDia(BaseModel):
    dia: date
    altas: int = Field(ge=0)
    #: Mediana del mismo día de la semana en las cuatro semanas anteriores.
    normal: float = Field(ge=0)
    #: El día de hoy, que aún no ha terminado: su cifra es «de momento».
    en_curso: bool = False
    por_debajo: bool = False


class AltasFuente(BaseModel):
    fuente: str
    nombre: str
    #: ``sin_registro``: ninguna pasada ha dejado rastro y no hay altas que contar.
    estado: Literal["activa", "apagada", "sin_registro"]
    #: ``False`` si entra tan poco que un día a cero no dice nada: no se marca nunca.
    con_volumen: bool
    #: Vacía si la fuente está apagada o sin registro: no son días a cero.
    dias: list[AltasDia]


class AltasResumen(BaseModel):
    dias: list[date]
    fuentes: list[AltasFuente]
    generado_at: str


def evaluar_altas(altas: Mapping[date, int], *, hoy: date, con_volumen: bool) -> list[AltasDia]:
    """Los últimos ``DIAS_VISIBLES`` días, hoy incluido, contra lo normal de cada uno.

    Un día terminado está por debajo si no llega a la mitad de su mediana, o si
    sigue a cero detrás de otro que ya lo estaba. Sin lo segundo, un parón largo
    se borra solo: el jueves 17 y el viernes 18 de diciembre PLACSP estuvo a cero
    como los tres jueves y viernes de antes, y su mediana también era cero.
    """
    salida: list[AltasDia] = []
    parada = False
    for atras in reversed(range(DIAS_VISIBLES + _DIAS_DE_ARRASTRE)):
        dia = hoy - timedelta(days=atras)
        n = altas.get(dia, 0)
        normal = median(
            altas.get(dia - timedelta(weeks=s), 0) for s in range(1, _SEMANAS_DE_REFERENCIA + 1)
        )
        por_debajo = con_volumen and dia < hoy and (n < normal * _UMBRAL or (n == 0 and parada))
        parada = por_debajo and n == 0
        salida.append(
            AltasDia(dia=dia, altas=n, normal=normal, en_curso=dia == hoy, por_debajo=por_debajo)
        )
    return salida[-DIAS_VISIBLES:]


def altas_por_fuente(ahora: datetime | None = None) -> AltasResumen:
    """Las fuentes declaradas con sus altas de los últimos días."""
    momento = ahora or datetime.now(UTC)
    hoy = hoy_peninsular(momento)
    # Uno de más: la medianoche de Madrid cae en el día UTC anterior.
    atras = DIAS_VISIBLES + _DIAS_DE_ARRASTRE + _SEMANAS_DE_REFERENCIA * 7
    desde = datetime.combine(hoy - timedelta(days=atras), time.min, UTC)

    por_fuente: dict[str, dict[date, int]] = defaultdict(dict)
    repo = SourceHealthRepository()
    for fuente, dia, n in _altas.get(lambda: repo.altas_por_dia(desde)):
        por_fuente[fuente][dia] = n
    estados = {str(fila["source"]): str(fila["status"]) for fila in repo.list_health()}

    fuentes: list[AltasFuente] = []
    for registro in REGISTERED_SOURCES:
        if registro.estado == "fuera_de_alcance":
            continue
        altas = por_fuente.get(registro.source_id, {})
        status = estados.get(registro.source_id)
        estado: Literal["activa", "apagada", "sin_registro"] = "activa"
        if status == ESTADO_FUENTE_APAGADA:
            estado = "apagada"
        elif status is None and not altas:
            estado = "sin_registro"
        con_volumen = registro.source_id in FUENTES_CON_VOLUMEN
        fuentes.append(
            AltasFuente(
                fuente=registro.source_id,
                nombre=registro.nombre,
                estado=estado,
                con_volumen=con_volumen,
                dias=evaluar_altas(altas, hoy=hoy, con_volumen=con_volumen)
                if estado == "activa"
                else [],
            )
        )
    return AltasResumen(
        dias=[hoy - timedelta(days=n) for n in reversed(range(DIAS_VISIBLES))],
        fuentes=fuentes,
        generado_at=momento.isoformat(),
    )
