"""``scripts/backfill_documentos_pscp``: cuenta sin pedir nada y barre el atraso sin ventana."""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock

import pytest

import scripts.backfill_documentos_pscp as backfill
from scraper.documentos_plataforma import ResumenDocumentos


class _Repo:
    def __init__(self) -> None:
        self.ventanas: list[int | None] = []

    def pscp_para_documentos(
        self, limit: int = 200, *, dias_cambio: int | None = 7
    ) -> list[dict[str, Any]]:
        self.ventanas.append(dias_cambio)
        return [{"id_externo": "pscp:a", "url": None}, {"id_externo": "pscp:b", "url": None}]


@pytest.fixture()
def repo(monkeypatch) -> _Repo:
    falso = _Repo()
    monkeypatch.setattr(backfill, "DocumentosRepository", lambda: falso)
    return falso


def test_sin_aplicar_solo_cuenta(repo, monkeypatch, capsys):
    completar = Mock()
    monkeypatch.setattr(backfill, "completar_documentos_pscp", completar)

    assert backfill.main([]) == 0
    assert "cuya ficha toca leer: 2" in capsys.readouterr().out
    assert repo.ventanas == [None]
    completar.assert_not_called()


def test_aplicar_barre_el_atraso_entero_sin_ventana(repo, monkeypatch):
    completar = Mock(return_value=ResumenDocumentos())
    monkeypatch.setattr(backfill, "completar_documentos_pscp", completar)

    assert backfill.main(["--aplicar", "--presupuesto", "60"]) == 0
    recibido = completar.call_args.kwargs
    assert recibido["dias_cambio"] is None
    assert recibido["presupuesto_s"] == 60
    assert recibido["limite"] > 19_291  # el atraso medido cabe en una lista
