"""El historial del upsert y lo que se deriva de él. El resto está en ``test_db_upsert.py``."""

from __future__ import annotations

from types import ModuleType
from typing import Any

import pytest

from db.database import Licitacion
from db.repositories.licitaciones import LicitacionRepository
from services.contract_events import derive_new_events


@pytest.mark.parametrize(
    "cambios",
    [{"importe": 80000.0}, {"estado": "ADJUDICADA"}, {"importe": 80000.0, "estado": "ADJUDICADA"}],
    ids=["importe", "estado", "los-dos"],
)
def test_el_historial_dice_que_campos_cambiaron_y_de_que_fuente(
    db: ModuleType, cambios: dict[str, Any]
) -> None:
    antes = {"importe": 50000.0, "estado": "EN PLAZO"}
    for campos in (antes, antes | cambios):
        lic = Licitacion(id_externo="CHG-001", titulo="Test SAP", **campos)
        resultado = db.upsert_licitaciones_with_history([lic], source="daily")

    assert (resultado.inserted, resultado.modified, resultado.unchanged) == ([], ["CHG-001"], [])
    (entrada,) = LicitacionRepository().get_history("CHG-001")
    assert set(entrada["changed_fields"].split(",")) == set(cambios)
    assert entrada["source"] == "daily"


def test_una_cadena_de_estados_partida_en_dos_lotes_no_pierde_el_intermedio(
    db: ModuleType,
) -> None:
    """El «después» del último cambio de un lote sale del historial siguiente, no de la fila actual."""
    for estado in ("PUB", "ADJ", "RES"):
        lic = Licitacion(id_externo="EXP-CADENA", titulo="Servicio SAP", estado=estado)
        db.upsert_licitaciones_with_history([lic], source="daily")

    # Sin presupuesto, cada llamada procesa un solo lote.
    assert [derive_new_events(batch_size=1, presupuesto_s=0) for _ in range(3)] == [1, 1, 0]

    with db.connect() as c:
        eventos = c.execute(
            "SELECT tipo, valor_antes, valor_despues FROM contrato_eventos ORDER BY id"
        ).fetchall()
    assert [tuple(e) for e in eventos] == [
        ("adjudicacion", "PUB", "ADJ"),
        ("formalizacion", "ADJ", "RES"),
    ]
