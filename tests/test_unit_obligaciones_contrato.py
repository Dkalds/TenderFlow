"""Obligaciones de un contrato: lo que propone la ficha y cómo se pliega el ledger."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from db.repositories.pursuits import ObligacionEventRow
from services.obligaciones_contrato import propuestas_de_ficha, reducir
from shared.dto import ObligacionCambio, ObligacionNueva, RevisionNueva
from shared.tender_facts import TenderFactSheet

_CITA = {"documento_id": 7, "page_number": 31, "quote": "Disponibilidad mensual del 99,5 %"}
_CONTENIDO = {"tipo": "nivel_servicio", "titulo": "Disponibilidad", "origen": "pliego"}


def _hecho(texto: str, **campos: Any) -> dict[str, Any]:
    return {"description": texto, "confidence": 0.9, "evidence": [_CITA], **campos}


def _evento(id_: int, accion: str, **payload: Any) -> ObligacionEventRow:
    return {
        "id": id_,
        "actor_name": "Una persona",
        "payload_json": json.dumps({"clave": "k", "accion": accion, **payload}),
        "created_at": "2026-12-01T10:00:00+00:00",
    }


def _revision(id_: int, fecha: str, cumple: bool, **payload: Any) -> ObligacionEventRow:
    return _evento(id_, "revision", fecha=fecha, cumple=cumple, **payload)


class TestPropuestas:
    def test_salen_las_tres_familias_con_su_cita(self) -> None:
        ficha = TenderFactSheet.model_validate(
            {
                "service_levels": [_hecho("Texto largo", name="Disponibilidad", target="99,5 %")],
                "penalties": [_hecho("Penalidad por demora", amount_eur=300)],
                "guarantees": [_hecho("Garantía definitiva del 5 %", amount_eur=12_500)],
            }
        )
        sla, penalidad, garantia = propuestas_de_ficha(ficha).values()
        assert (sla.tipo, sla.titulo, sla.detalle) == (
            "nivel_servicio",
            "Disponibilidad",
            "99,5 % · Texto largo",
        )
        assert sla.citas[0].page_number == 31
        assert (penalidad.tipo, penalidad.importe_eur, penalidad.detalle) == (
            "penalidad",
            300,
            None,
        )
        assert (garantia.tipo, garantia.importe_eur) == ("garantia", 12_500)

    def test_la_clave_no_depende_de_la_posicion_ni_se_repite(self) -> None:
        a, b = _hecho("Demora diaria"), _hecho("Baja  del  jefe de proyecto")
        directa = propuestas_de_ficha(TenderFactSheet.model_validate({"penalties": [a, b, a]}))
        inversa = propuestas_de_ficha(TenderFactSheet.model_validate({"penalties": [b, a]}))
        assert len(directa) == 2
        assert set(directa) == set(inversa)

    def test_un_texto_largo_se_corta_en_el_titular_y_queda_entero_en_el_detalle(self) -> None:
        texto = "Penalidad " + "muy larga " * 40
        [propuesta] = propuestas_de_ficha(
            TenderFactSheet.model_validate({"penalties": [_hecho(texto)]})
        ).values()
        assert len(propuesta.titulo) <= 160
        assert propuesta.titulo.endswith("…")
        assert propuesta.detalle == texto.strip()


class TestReducir:
    def test_aceptar_descartar_y_recuperar_conserva_contenido_y_revisiones(self) -> None:
        filas = [
            _evento(1, "vigente", contenido=_CONTENIDO),
            _evento(2, "tarea", tarea_id=9),
            _revision(3, "2026-11-30", True),
            _evento(4, "descartada"),
        ]
        estado = reducir(filas)["k"]
        assert (estado.descartada, estado.tarea_id, len(estado.revisiones)) == (True, None, 1)
        recuperada = reducir([*filas, _evento(5, "vigente")])["k"]
        assert recuperada.descartada is False
        assert recuperada.contenido is not None
        assert recuperada.contenido.titulo == "Disponibilidad"

    def test_corregir_ocupa_el_sitio_aunque_se_corrija_dos_veces_la_misma(self) -> None:
        estado = reducir(
            [
                _evento(1, "vigente", contenido=_CONTENIDO),
                _revision(2, "2026-10-31", False, penalizacion_eur=100),
                _revision(3, "2026-11-30", True),
                _revision(4, "2026-10-31", False, penalizacion_eur=250, corrige=2),
                # Dos personas corrigen a la vez la versión que veían: gana la última.
                _revision(5, "2026-10-31", False, penalizacion_eur=300, corrige=2),
            ]
        )["k"]
        assert [(r.id, r.penalizacion_eur, r.corregida) for r in estado.revisiones] == [
            (3, None, False),
            (5, 300, True),
        ]

    def test_un_evento_ilegible_no_tumba_a_los_demas(self) -> None:
        roto = _evento(2, "revision")
        sin_json: ObligacionEventRow = {**_evento(3, "vigente"), "payload_json": "{"}
        estado = reducir([_evento(1, "vigente", contenido=_CONTENIDO), roto, sin_json])["k"]
        assert estado.contenido is not None
        assert estado.revisiones == []


@pytest.mark.parametrize(
    ("modelo", "datos"),
    [
        (RevisionNueva, {"fecha": "2026-12-01", "cumple": True, "penalizacion_eur": 50}),
        (RevisionNueva, {"fecha": "2026-12-01", "cumple": False, "penalizacion_eur": -1}),
        (RevisionNueva, {"fecha": "2026-12-01", "cumple": False, "penalizacion_eur": "inf"}),
        (ObligacionNueva, {"titulo": "   "}),
        (ObligacionNueva, {"titulo": "con nul \x00"}),
        (ObligacionNueva, {"titulo": "Informe", "responsable_user_id": 3}),
        (ObligacionCambio, {"estado": "descartada", "proxima_revision": "2027-01-10"}),
    ],
)
def test_el_contrato_rechaza_lo_que_no_tiene_sentido(modelo: Any, datos: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        modelo.model_validate(datos)
