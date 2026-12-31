"""La ficha guardada tal como se enseña: sin lo que contradice al anuncio ni a su cita (ADR-046).

Es el único sitio que convierte una fila de ``tender_fact_sheets`` en ficha. En la tabla
queda todo lo que se leyó, así que si el órgano rectifica, el hecho vuelve solo.
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import ValidationError

from db.repositories.condiciones_oficiales import con_lotes
from observability.logging import get_logger
from services.condiciones_oficiales import condiciones_oficiales_de
from services.rag._fact_sheet_parsing import _counts
from services.rag.contraste_oficial import HechoQuitado, contrastable, contrastar
from services.rag.valor_en_cita import sin_lo_contradicho
from shared.tender_facts import TenderFactSheet, TenderFactSheetRecord

log = get_logger(__name__)


def contradicciones(
    fichas: Mapping[str, TenderFactSheet],
) -> dict[str, tuple[TenderFactSheet, list[HechoQuitado]]]:
    """Por expediente, la ficha limpia y lo quitado; solo los que tienen algo que quitar.

    El anuncio se lee solo si alguna ficha trae algo que pueda contradecir, y por lote:
    seis lecturas para todas. Si no se puede leer, no se quita nada.
    """
    ids = [lic for lic, facts in fichas.items() if contrastable(facts)]
    if not ids:
        return {}
    try:
        oficiales = condiciones_oficiales_de(ids)
        # Las condiciones pueden ser del original o de su aviso TED, con sus propios lotes.
        divididos = con_lotes([*ids, *(o.licitacion_id for o in oficiales.values())])
    except Exception as exc:
        log.warning("ficha_sin_contrastar", fichas=len(ids), error=str(exc)[:200])
        return {}
    resultado = {}
    for lic in ids:
        if (oficial := oficiales.get(lic)) is None:
            continue
        limpia, quitados = contrastar(
            fichas[lic], oficial, con_lotes=bool({lic, oficial.licitacion_id} & divididos)
        )
        if quitados:
            resultado[lic] = (limpia, quitados)
    return resultado


def _limpias(fichas: Mapping[str, TenderFactSheetRecord]) -> dict[str, TenderFactSheetRecord]:
    limpias = dict(fichas)
    con_hechos = {lic: f.facts for lic, f in fichas.items() if f.facts is not None}
    for lic, (facts, _) in contradicciones(con_hechos).items():
        hechos, citas = _counts(facts)
        limpias[lic] = fichas[lic].model_copy(
            update={"facts": facts, "field_count": hechos, "evidence_count": citas}
        )
    # Después del anuncio, que necesita el dato leído para saber si lo contradice.
    return {
        lic: f.model_copy(update={"facts": sin_lo_contradicho(f.facts)}) if f.facts else f
        for lic, f in limpias.items()
    }


def ficha_vigente(fila: Mapping[str, object] | None) -> TenderFactSheetRecord | None:
    """La ficha de una fila de ``TenderFactSheetsRepository.get``."""
    if not fila:
        return None
    ficha = TenderFactSheetRecord.model_validate(fila)
    return _limpias({ficha.licitacion_id: ficha})[ficha.licitacion_id]


def fichas_vigentes(
    filas: Mapping[str, Mapping[str, object]],
) -> dict[str, TenderFactSheetRecord]:
    """Las de ``get_many``. Una que no valida no deja sin ficha a las demás: no sale."""
    fichas: dict[str, TenderFactSheetRecord] = {}
    for lic, fila in filas.items():
        try:
            fichas[lic] = TenderFactSheetRecord.model_validate(fila)
        except ValidationError:
            log.warning("ficha_ilegible", licitacion_id=lic)
    return _limpias(fichas)
