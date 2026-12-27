"""Del ledger al estado de cada pregunta (CU-48)."""

from __future__ import annotations

import json
from datetime import date

from db.repositories.pursuits import PreguntaEventRow
from services.preguntas_organo import reducir_eventos


def _fila(actor: int, cuando: str, **payload: object) -> PreguntaEventRow:
    return PreguntaEventRow(
        actor_user_id=actor, payload_json=json.dumps(payload), created_at=cuando
    )


def test_cada_evento_solo_cambia_sus_campos() -> None:
    preguntas = reducir_eventos(
        [
            _fila(1, "t1", clave="m:a", texto="¿Hay visita?", estado="borrador"),
            _fila(2, "t2", clave="m:a", estado="enviada", enviada_el="2027-01-10"),
            _fila(1, "t3", clave="m:a", texto="¿Se puede visitar la sede?"),
        ]
    )
    pregunta = preguntas["m:a"]
    assert pregunta.texto == "¿Se puede visitar la sede?"
    assert pregunta.estado == "enviada"
    assert pregunta.enviada_el == date(2027, 1, 10)
    assert (pregunta.creada_por, pregunta.creada_en) == (1, "t1")
    assert (pregunta.actualizada_por, pregunta.actualizada_en) == (1, "t3")


def test_un_nulo_explicito_borra_el_campo() -> None:
    preguntas = reducir_eventos(
        [
            _fila(1, "t1", clave="m:a", texto="x", estado="enviada", enviada_el="2027-01-10"),
            _fila(1, "t2", clave="m:a", estado="borrador", enviada_el=None),
        ]
    )
    assert preguntas["m:a"].enviada_el is None


def test_un_evento_malo_no_deja_sin_lista() -> None:
    malo = PreguntaEventRow(actor_user_id=1, payload_json="{", created_at="t0")
    preguntas = reducir_eventos(
        [
            malo,
            _fila(1, "t1", clave="m:a", texto="x", estado="inventado"),
            _fila(1, "t2", clave="m:huerfana", estado="enviada"),
            _fila(1, "t3", clave="m:b", texto="Buena"),
        ]
    )
    assert list(preguntas) == ["m:b"]
    assert preguntas["m:b"].estado == "borrador"
