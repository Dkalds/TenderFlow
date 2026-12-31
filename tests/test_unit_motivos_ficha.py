"""El motivo en claro de una ficha fallida sigue a las listas que deciden los reintentos."""

from __future__ import annotations

import json

import pytest

from db.repositories.tender_fact_sheets import FALLOS_DE_DOCUMENTOS, FALLOS_DEL_PROVEEDOR
from services import motivos_ficha
from services.motivos_ficha import motivo_de_ficha


def test_las_dos_listas_estan_enteras_y_cada_una_en_su_origen() -> None:
    assert set(FALLOS_DE_DOCUMENTOS) <= set(motivos_ficha._DEL_DOCUMENTO)
    assert set(FALLOS_DEL_PROVEEDOR) == set(motivos_ficha._DEL_PROVEEDOR)
    for subcadena in FALLOS_DE_DOCUMENTOS:
        assert motivo_de_ficha(f"Antes {subcadena} después").origen == "documento"
    for subcadena in FALLOS_DEL_PROVEEDOR:
        assert motivo_de_ficha(f"Antes {subcadena} después").origen == "proveedor"


def test_el_bloqueo_del_cortafuegos_es_del_documento(monkeypatch) -> None:
    from services.rag import fact_sheet

    class _Rechazado:
        def list_by_licitacion(self, _id: str) -> list[dict[str, object]]:
            return [{"tipo": "legal", "status": "error", "rechazado": True}]

    monkeypatch.setattr(fact_sheet, "DocumentosRepository", _Rechazado)
    detalle = fact_sheet._missing_pages_detail("EXP-1", {"error": 1})
    assert motivo_de_ficha(detalle).origen == "documento"


def _json_roto() -> str:
    with pytest.raises(json.JSONDecodeError) as exc:
        json.loads('{"a": 1 "b": 2}')
    return str(exc.value)


@pytest.mark.parametrize(
    ("detalle", "texto"),
    [
        (_json_roto(), "El modelo contestó algo que no se pudo leer"),
        ("El extractor no devolvió un objeto JSON", "El modelo contestó algo que no se pudo leer"),
        ("Algo que nadie previó", "Otro fallo al sacar la ficha"),
        (None, "Otro fallo al sacar la ficha"),
    ],
)
def test_lo_que_no_es_de_nadie_no_se_le_achaca_a_nadie(detalle: str | None, texto: str) -> None:
    motivo = motivo_de_ficha(detalle)
    assert (motivo.origen, motivo.texto) == ("otro", texto)
