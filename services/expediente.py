"""El expediente completo de una licitación, compuesto para consumo externo (MCP interno).

Reúne en un solo dict lo que la ficha del producto enseña repartido: el anuncio,
su canónica (si es una republicación), los lotes, las adjudicaciones, las
condiciones oficiales de CODICE (criterios, solvencia, garantías) y la ficha
extraída del pliego. No sustituye a ``GET /licitaciones/{id}``: esa ruta sigue
devolviendo su propio contrato tipado.
"""

from __future__ import annotations

from typing import Any

from db.connection import lecturas_agrupadas
from db.repositories import dedupe
from db.repositories.adjudicaciones import AdjudicacionRepository
from db.repositories.condiciones_oficiales import CondicionesOficialesRepository
from db.repositories.identidad import resolver_id_licitacion
from db.repositories.licitaciones import LicitacionRepository, lotes_de
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from services.rag.ficha_vigente import fichas_vigentes

__all__ = ["expediente_completo"]

#: Lo que sale de la ficha del pliego. El modelo de LLM, la versión del extractor
#: y el texto del último error son del pipeline: se quedan dentro.
_CAMPOS_FICHA_PLIEGO = {"status", "extracted_at", "updated_at", "facts"}


def _ficha_del_pliego(id_externo: str) -> dict[str, object] | None:
    fila = TenderFactSheetsRepository().get(id_externo)
    ficha = fichas_vigentes({id_externo: fila}).get(id_externo) if fila else None
    return ficha.model_dump(mode="json", include=_CAMPOS_FICHA_PLIEGO) if ficha else None


def expediente_completo(id_externo: str) -> dict[str, Any] | None:
    """Expediente ``id_externo`` con todo lo que cuelga de él, o ``None`` si no existe.

    Todo sale de listas cerradas de campos: lo lee también el perfil de cliente
    del MCP, y una columna nueva no debe llegarle sin que alguien lo decida.

    Claves: ``licitacion`` (la fila del anuncio),
    ``canonica`` (``id_externo`` del
    anuncio original si este es una republicación, si no ``None``), ``lotes``,
    ``adjudicaciones``, ``criterios``, ``solvencia``, ``garantias`` (condiciones
    oficiales; listas vacías si el anuncio no las publicó), ``condiciones_de``
    (el anuncio del que salen: este, o su aviso TED si no publicó ninguna y su
    aviso sí, y entonces los lotes son los de ese aviso) y ``ficha_pliego`` (la ficha extraída de los pliegos, o ``None`` si aún no hay).
    """
    # Un id anterior a una re-key (`licitaciones_id_anterior`, v163) resuelve
    # a su fila vigente: el dict devuelto lleva el `id_externo` de hoy.
    # Todas las lecturas comparten una conexión y el `statement_timeout` del
    # contexto (MCP: 15 s) en vez de abrir ~8 transacciones sobre el pool de 2.
    with lecturas_agrupadas():
        resuelto = resolver_id_licitacion(id_externo)
        if resuelto is None:
            return None
        id_externo = resuelto.id_externo
        anuncio = LicitacionRepository().get_anuncio(id_externo)
        if anuncio is None:
            return None
        condiciones = CondicionesOficialesRepository().get(id_externo)
        return {
            "licitacion": anuncio,
            "canonica": dedupe.canonical_for(id_externo),
            "lotes": lotes_de(id_externo),
            "adjudicaciones": AdjudicacionRepository().list_for_licitacion(id_externo),
            "criterios": condiciones["criterios"],
            "solvencia": condiciones["solvencia"],
            "garantias": condiciones["garantias"],
            "condiciones_de": condiciones["aviso_ted"] or id_externo,
            "ficha_pliego": _ficha_del_pliego(id_externo),
        }
