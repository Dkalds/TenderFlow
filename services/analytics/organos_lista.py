"""Todos los órganos de contratación: la lista ordenada por páginas y su reparto.

Las cifras son las de Cuentas (``db.sql_fragments.universo_organos_sql``), no las del
ranking de ``services.analytics.organos``, que cuenta la tabla entera.
"""

from __future__ import annotations

import threading
from datetime import UTC, date, datetime

from cachetools import TTLCache
from pydantic import TypeAdapter

from db.cache_signal import get_signal_timestamp
from db.repositories.aggregates import AggregateRepository
from db.repositories.aggregates.organos import OrganoListaFila
from db.sql_fragments import plegar_organo
from services.analytics._comun import to_repo_filters
from services.analytics.organos import OrganosFilters
from services.cuentas import MESES_VENCIMIENTO
from services.precalculo import Precalculo
from shared.dto import OrdenOrganos, OrganoFila, Pagina, RepartoOrganos

_repo = AggregateRepository()


def _calcular(filtros: OrganosFilters) -> list[OrganoListaFila]:
    return _repo.organos_lista(to_repo_filters(filtros), meses_vencimiento=MESES_VENCIMIENTO)


ORGANOS_LISTA = Precalculo(
    "cm_organos_lista", TypeAdapter(list[OrganoListaFila]), lambda: _calcular(OrganosFilters())
)


#: Las listas de los últimos ámbitos pedidos: ordenar, pasar de página o buscar las reutiliza.
_recientes: TTLCache[tuple[str, float, date], list[OrganoListaFila]] = TTLCache(8, ttl=600)
_cerrojo = threading.Lock()


def olvidar_listas() -> None:
    """Tira las listas guardadas en este proceso."""
    with _cerrojo:
        _recientes.clear()


def _del_ambito(filtros: OrganosFilters) -> list[OrganoListaFila]:
    """Los órganos del ámbito; sin él, los de la ingesta. No mira ``organo_q``."""
    ambito = filtros.model_copy(update={"organo_q": None})
    guardados = ORGANOS_LISTA.leer_de_hoy() if ambito == OrganosFilters() else None
    if guardados is not None:
        return guardados
    # El día va en la clave porque los plazos y los vencimientos cuentan desde hoy.
    clave = (ambito.model_dump_json(), get_signal_timestamp(), datetime.now(UTC).date())
    with _cerrojo:
        recientes = _recientes.get(clave)
    if recientes is None:
        recientes = _calcular(ambito)
        with _cerrojo:
            _recientes[clave] = recientes
    return recientes


def _valor(fila: OrganoListaFila, orden: OrdenOrganos) -> str | float | None:
    match orden:
        case "nombre":
            return fila["organo_norm"]
        case "publicacion":
            return fila["ultima_publicacion"]
        case _:
            return fila[orden]


def listar_organos(
    filtros: OrganosFilters, *, orden: OrdenOrganos, desc: bool, limit: int, offset: int
) -> Pagina[OrganoFila]:
    """Una página. Los empates van por nombre y lo que no se sabe, al final."""
    busca = plegar_organo(filtros.organo_q) or ""
    filas = sorted(
        (f for f in _del_ambito(filtros) if busca in f["organo_norm"]),
        key=lambda f: f["organo_norm"],
    )
    con_valor = [(v, f) for f in filas if (v := _valor(f, orden)) is not None]
    ordenadas = [
        *(f for _, f in sorted(con_valor, key=lambda par: par[0], reverse=desc)),
        *(f for f in filas if _valor(f, orden) is None),
    ]
    return Pagina[OrganoFila](
        total=len(ordenadas),
        limit=limit,
        offset=offset,
        items=[OrganoFila.model_validate(f) for f in ordenadas[offset : offset + limit]],
    )


def reparto_organos(filtros: OrganosFilters) -> RepartoOrganos:
    """Cuánto reúnen los diez primeros, por licitaciones y por importe."""
    filas = _del_ambito(filtros)
    licitaciones = [f["licitaciones"] for f in filas]
    importes = [f["importe"] or 0.0 for f in filas]
    return RepartoOrganos(
        organos=len(filas),
        licitaciones=sum(licitaciones),
        importe=round(sum(importes), 2),
        top10_licitaciones=_peso_top10(licitaciones),
        top10_importe=_peso_top10(importes),
    )


def _peso_top10(valores: list[int] | list[float]) -> float | None:
    total = sum(valores)
    return round(sum(sorted(valores, reverse=True)[:10]) / total * 100, 1) if total else None
