"""scripts/reparar_marcas_tras_previo.py: sin ``--aplicar`` no escribe nada."""

from __future__ import annotations

from typing import Any

from scripts.reparar_marcas_tras_previo import RESUELTO_POR, reparar

_MARCA = {"licitacion_id": "ted:445089-2026", "canonical_id": "ted:428851-2026"}
_RECHAZADAS = ["pscp:x", "ted:y"]


class _RepoFalso:
    def __init__(self) -> None:
        self.borrados: list[str] = []

    def marcas_que_tapan_una_licitacion(self) -> list[dict[str, Any]]:
        return [_MARCA]

    def retirar_marcas_que_tapan_una_licitacion(self) -> int:
        self.borrados.append("tapan")
        return 1

    def marcas_rechazadas_por(self, resolved_by: str) -> list[str]:
        return _RECHAZADAS if resolved_by == RESUELTO_POR else []

    def borrar_marcas_rechazadas_por(self, resolved_by: str) -> int:
        self.borrados.append(resolved_by)
        return len(self.marcas_rechazadas_por(resolved_by))


def test_sin_aplicar_solo_lista() -> None:
    repo = _RepoFalso()

    assert reparar(repo, aplicar=False) == {
        "tapan": [_MARCA],
        "rechazadas": _RECHAZADAS,
        "borradas": 0,
    }
    assert repo.borrados == []


def test_con_aplicar_borra_las_que_tapan_y_deshace_solo_sus_propios_rechazos() -> None:
    repo = _RepoFalso()

    assert reparar(repo, aplicar=True)["borradas"] == 3
    assert repo.borrados == ["tapan", RESUELTO_POR]
