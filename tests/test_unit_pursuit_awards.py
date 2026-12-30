"""Cierre asistido: el texto del aviso (sin base de datos).

A quién va se prueba en ``test_unit_pursuit_awards_notify.py``.
"""

from __future__ import annotations

from services.pursuit_awards import build_notification


def test_el_aviso_nombra_adjudicatario_e_importe() -> None:
    title, body = build_notification(
        {
            "licitacion_id": "LIC-1",
            "titulo": "Migración a S/4HANA del área económica",
            "adjudicatarios": "Consultora Uno, Consultora Dos",
            "importe_total": 1234567.0,
        }
    )
    assert title == "Adjudicación publicada: Migración a S/4HANA del área económica"
    assert "Consultora Uno, Consultora Dos" in body
    assert "por 1.234.567 €" in body
    assert "Cierra la oportunidad" in body


def test_el_aviso_no_inventa_adjudicatario_ni_importe() -> None:
    title, body = build_notification({"licitacion_id": "LIC-2", "titulo": None})
    assert title == "Adjudicación publicada: LIC-2"
    assert "adjudicatario no publicado" in body
    assert "€" not in body
    assert " por " not in body
