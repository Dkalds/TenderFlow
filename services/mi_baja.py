"""«Mi baja frente al mercado»: orquestación (C6.5).

El criterio de agrupación está en `services/pursuit_bajas.py`, el de la
referencia de mercado en `services/competitive/bajas.py` y el SQL de las ofertas
propias en `db/repositories/pursuits.py`. Aquí solo se juntan.
"""

from __future__ import annotations

from typing import Any, Literal

from db.repositories.bajas import ReferenciaBaja
from db.repositories.pursuits import PursuitRepository
from observability.logging import get_logger
from services.organizations import alcance_resuelto
from services.pursuit_bajas import agrupar

log = get_logger(__name__)

_pursuits = PursuitRepository()

#: Los dos cortes de `agrupar`; cada uno es una lectura del mercado.
EJES: tuple[Literal["cpv4", "organo"], ...] = ("cpv4", "organo")

#: Tope de segmentos de la respuesta que se cruzan con el mercado.
#:
#: Vienen ordenados por número de ofertas propias, así que el corte se lleva los
#: que menos población tienen — que son justo los que menos se pueden interpretar.
MAX_SEGMENTOS = 20


def mi_baja(user_id: int, *, organization_id: int | None = None) -> dict[str, Any]:
    """Mi baja media por CPV4 y por órgano, junto a la del mercado.

    `base` viaja en la respuesta y siempre vale `sin_iva`: las ofertas propias
    se cruzan solo con expedientes cuyo `importe_tipo` es `sin_iva` (C1.1), así
    que aquí no hay población mixta que declarar. Hoy eso devuelve poco y crece
    con la re-ingesta; devolver más filas a costa de mezclar bases haría que el
    número mintiera justo donde se usa para fijar un precio.
    """
    from services.competitive.bajas import bajas_de_mercado

    with alcance_resuelto(user_id, organization_id) as (resolved_id, _role):
        ofertas = _pursuits.ofertas_presentadas(resolved_id)

        # Primero se agrupa sin mercado para saber **qué** segmentos existen, y solo
        # después se piden sus referencias: pedirlas antes obligaría a adivinarlas.
        preliminar = agrupar(ofertas, {})[:MAX_SEGMENTOS]
        referencias: dict[tuple[str, str], ReferenciaBaja] = {}
        for eje in EJES:
            claves = [s.clave for s in preliminar if s.segmento == eje]
            if not claves:
                continue
            try:
                del_eje = bajas_de_mercado(eje, claves)
            except Exception:
                # Un segmento sin referencia sale igual, con `baja_mercado_pct` a
                # null: perder mi propia cifra porque la del mercado falló sería
                # esconder el dato que sí tengo.
                log.warning("mi_baja_referencia_failed", segmento=eje, exc_info=True)
                continue
            referencias.update({(eje, c): del_eje[c] for c in claves if c in del_eje})

        segmentos = agrupar(ofertas, referencias)[:MAX_SEGMENTOS]
        return {
            "organization_id": resolved_id,
            "base": "sin_iva",
            "ofertas_consideradas": len(ofertas),
            "segmentos": [s.as_dict() for s in segmentos],
        }
