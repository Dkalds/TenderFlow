"""El calendario de ``scripts/seed_dev.py`` no caduca: el E2E del Radar cuenta con él.

El Radar exige plazo vivo, así que una fecha escrita a mano en el seed acaba dejándolo
vacío. ``web/e2e/fixtures.ts`` describe la misma forma del corpus.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from scripts.seed_dev import (
    _SAMPLE_ADJUDICACIONES,
    _SAMPLE_LICITACIONES,
    _build_adjudicacion,
    _build_licitacion,
    _dia,
)

# Estados terminales: el Radar los descarta antes de mirar el plazo.
_TERMINALES = {"ADJ", "RES", "ANUL"}
_FILAS = {f.id_externo: f for f in map(_build_licitacion, _SAMPLE_LICITACIONES)}


def test_el_corpus_tiene_doce_vivas_y_tres_adjudicadas_ya_vencidas() -> None:
    terminales = {i for i, f in _FILAS.items() if f.estado in _TERMINALES}
    vivas = {i for i, f in _FILAS.items() if f.fecha_limite >= _dia(0)}

    assert (len(_FILAS), len(terminales)) == (15, 3)
    assert vivas == set(_FILAS) - terminales
    assert "SEED-2026-008" in vivas, "es la que busca e2e/navigation.spec.ts en el Radar"
    assert [i for i, f in _FILAS.items() if f.fecha_publicacion >= f.fecha_limite] == []


@pytest.mark.parametrize("muestra", _SAMPLE_ADJUDICACIONES, ids=lambda d: d["licitacion_id"])
def test_cada_adjudicacion_cae_entre_el_plazo_de_su_licitacion_y_hoy(muestra) -> None:
    plazo = _FILAS[muestra["licitacion_id"]].fecha_limite
    assert plazo < _build_adjudicacion(muestra).fecha_adjudicacion < _dia(0)


def test_dia_deriva_del_reloj(monkeypatch) -> None:
    futuro = datetime.now(UTC) + timedelta(days=400)

    class _RelojCongelado(datetime):
        @classmethod
        def now(cls, tz=None):
            return futuro

    monkeypatch.setattr("scripts.seed_dev.datetime", _RelojCongelado)

    assert _dia(0) == futuro.date().isoformat()
    assert _dia(36) == (futuro.date() + timedelta(days=36)).isoformat()
    assert _dia(-5) == (futuro.date() - timedelta(days=5)).isoformat()
