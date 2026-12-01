"""Tests de scripts/reparar_marcas_tras_previo.py: sin ``--aplicar`` no escribe nada."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from scripts.reparar_marcas_tras_previo import RESUELTO_POR, reparar


class _RepoFalso:
    def __init__(self, marcas: list[dict[str, Any]]) -> None:
        self.marcas = marcas
        self.estados: list[str] = []
        self.rechazadas: list[tuple[list[str], str]] = []

    def marcas_tras_un_anuncio_previo(self, estados_previos: Sequence[str]) -> list[dict[str, Any]]:
        self.estados = list(estados_previos)
        return self.marcas

    def rechazar_marcas(self, licitacion_ids: Sequence[str], *, resolved_by: str) -> int:
        self.rechazadas.append((list(licitacion_ids), resolved_by))
        return len(licitacion_ids)


_MARCA = {"licitacion_id": "ted:445089-2026", "canonical_id": "ted:428851-2026"}


def test_sin_aplicar_solo_lista() -> None:
    repo = _RepoFalso([_MARCA])

    assert reparar(repo, aplicar=False) == ([_MARCA], 0)
    assert repo.rechazadas == []


def test_con_aplicar_rechaza_las_listadas_y_firma_el_script() -> None:
    repo = _RepoFalso([_MARCA])

    assert reparar(repo, aplicar=True) == ([_MARCA], 1)
    assert repo.rechazadas == [(["ted:445089-2026"], RESUELTO_POR)]


def test_busca_los_dos_estados_de_anuncio_previo() -> None:
    repo = _RepoFalso([])

    reparar(repo, aplicar=True)

    assert repo.estados == ["PRE", "CPM"]
    assert repo.rechazadas == []
