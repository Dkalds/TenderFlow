"""La ficha de cualquier órgano de contratación, se siga o no.

Un órgano que es de un cliente de la organización trae el **cliente entero**: el
Ayuntamiento de Madrid contrata a través de seis, y quien abre uno quiere ver qué
pasa con todos. Las cifras van por órgano y no se suman (ADR-014).

El universo es el de la lista de órganos (``universo_organos_sql``), así que un
órgano dice lo mismo en Todos, en Seguidos y aquí.
"""

from __future__ import annotations

from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
from db.repositories.cuentas import CuentasRepository
from db.sql_fragments import plegar_organo
from services.cuentas import MESES_VENCIMIENTO, bloque_oportunidades, bloque_vencimientos
from services.organizations import alcance_resuelto
from services.pago_administraciones import pagos_de_organos
from shared.dto import CuentaObjetivo, FichaOrgano, OrganoCifras, PlazoOrgano

_agregados = AggregateRepository()
_cuentas = CuentasRepository()

#: Filas de vencimientos y de oportunidades, como mucho. El órgano con más tiene 662
#: contratos que vencen en el año (2026-12-31); el total va aparte.
MAX_FILAS = 1000


def ficha_organo(
    user_id: int,
    *,
    organo: str | None = None,
    cuenta_id: int | None = None,
    organization_id: int | None = None,
) -> FichaOrgano | None:
    """Por nombre del órgano o por cuenta. ``None`` si no existe o la cuenta no es suya."""
    with alcance_resuelto(user_id, organization_id) as (resuelta, _):
        if cuenta_id is not None:
            cuenta = _cuentas.get(resuelta, cuenta_id)
        else:
            cuenta = _cuentas.get_by_organo(resuelta, organo or "")
        seguidos = {o["organo_norm"]: o for o in cuenta["organos"]} if cuenta else {}
        norma = plegar_organo(organo)
        norms = list(seguidos) or ([norma] if norma else [])

        cifras = {
            fila["organo_norm"]: fila
            for fila in _agregados.organos_lista(
                LicitacionesFilters(), meses_vencimiento=MESES_VENCIMIENTO, organo_norms=norms
            )
        }
        # Uno sin licitaciones que cuenten está aquí porque alguien lo sigue o porque solo
        # publica listas de contratos ya celebrados: 286 en producción (2026-12-31).
        sin_cifras = {norm: o["organo_nombre"] for norm, o in seguidos.items()}
        if cuenta is None and not cifras:
            nombre = _agregados.nombre_de_organo(norma) if norma else None
            if nombre is None:
                return None
            sin_cifras = {norms[0]: nombre}
        contratacion = {f["organo_norm"]: f for f in _agregados.organos_contratacion(norms)}
        organos = []
        for norm in norms:
            suyas, contrata, seguido = cifras.get(norm), contratacion.get(norm), seguidos.get(norm)
            organos.append(
                OrganoCifras(
                    organo=suyas["organo"] if suyas else sin_cifras[norm],
                    organo_norm=norm,
                    cuenta_organo_id=seguido["id"] if seguido else None,
                    ccaa=suyas["ccaa"] if suyas else None,
                    abiertas=suyas["abiertas"] if suyas else 0,
                    vencen=suyas["vencen"] if suyas else 0,
                    licitaciones=suyas["licitaciones"] if suyas else 0,
                    importe=suyas["importe"] if suyas else None,
                    adjudicadas_pct=contrata["adjudicadas_pct"] if contrata else None,
                    dias_adjudicar=contrata["dias_adjudicar"] if contrata else None,
                )
            )
        return FichaOrgano(
            nombre=cuenta["nombre"] if cuenta else organos[0].organo,
            cuenta=CuentaObjetivo.model_validate(cuenta) if cuenta else None,
            organos=organos,
            pagos=pagos_de_organos(norms),
            plazos=[
                PlazoOrgano.model_validate(p)
                for p in _agregados.organos_plazos(norms, meses=MESES_VENCIMIENTO)
            ],
            vencimientos=bloque_vencimientos(norms, limite=MAX_FILAS),
            oportunidades=bloque_oportunidades(resuelta, norms, limite=MAX_FILAS),
        )
