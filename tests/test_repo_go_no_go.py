"""SQL de la plantilla go/no-go (``db/repositories/go_no_go.py``) contra Postgres.

Lo que solo el SQL garantiza: el upsert de pesos y que una puntuación no se
escribe sobre un pursuit de otra organización.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.go_no_go import MAX_MOTIVO, GoNoGoRepository
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar
from tests.usuarios import crear_usuario_con_organizacion

_AHORA = "2026-10-01T00:00:00+00:00"
_repo = GoNoGoRepository()


@pytest.fixture()
def ana(db: Any) -> tuple[int, int, int]:
    """``(user_id, organization_id, pursuit_id)``."""
    user, org = crear_usuario_con_organizacion("ana@empresa.example")
    sembrar_licitacion("L1", "Soporte TI")
    pursuit = insertar(
        "pursuits",
        licitacion_id="L1",
        organization_id=org,
        responsible_user_id=user,
        identified_at=_AHORA,
        created_at=_AHORA,
        updated_at=_AHORA,
    )
    return user, org, pursuit


def test_los_pesos_se_sanean_se_actualizan_y_son_de_cada_organizacion(db) -> None:
    _, org = crear_usuario_con_organizacion("ana@empresa.example")
    _, otra = crear_usuario_con_organizacion("bea@otra.example")

    # Lo desconocido se ignora y lo negativo se recorta a 0.
    guardados = _repo.guardar_pesos(org, {"encaje": 2.5, "riesgo": -1.0, "otro": 9.0})
    assert guardados == {"encaje": 2.5, "riesgo": 0.0}
    assert _repo.guardar_pesos(org, {"encaje": 4.0}) == {"encaje": 4.0, "riesgo": 0.0}
    assert _repo.pesos(otra) == {}


@pytest.mark.parametrize(
    ("criterio", "puntuacion"),
    [("inventado", 3), ("encaje", 0), ("encaje", 6)],
)
def test_puntuar_valida_criterio_y_rango_antes_de_escribir(criterio: str, puntuacion: int) -> None:
    with pytest.raises(ValueError):
        _repo.puntuar(organization_id=1, pursuit_id=1, criterio=criterio, puntuacion=puntuacion)


def test_puntuar_un_pursuit_ajeno_no_escribe(ana: tuple[int, int, int]) -> None:
    _, org, pursuit = ana
    _, ajena = crear_usuario_con_organizacion("bea@otra.example")

    escrito = _repo.puntuar(
        organization_id=ajena, pursuit_id=pursuit, criterio="encaje", puntuacion=4
    )

    assert escrito is False
    assert _repo.puntuaciones(org, pursuit) == []


def test_repuntuar_reemplaza_la_puntuacion_y_el_motivo(ana: tuple[int, int, int]) -> None:
    user, org, pursuit = ana
    base = {"organization_id": org, "pursuit_id": pursuit, "criterio": "capacidad"}
    _repo.puntuar(**base, puntuacion=2, motivo="sin BW")

    assert _repo.puntuar(**base, puntuacion=4, motivo="contratamos BW", author_user_id=user) is True

    (fila,) = _repo.puntuaciones(org, pursuit)
    assert (fila["puntuacion"], fila["motivo"], fila["author_name"]) == (4, "contratamos BW", "ana")


def test_el_motivo_se_trunca_y_el_vacio_se_guarda_como_nulo(ana: tuple[int, int, int]) -> None:
    _, org, pursuit = ana
    base = {"organization_id": org, "pursuit_id": pursuit, "puntuacion": 3}
    _repo.puntuar(**base, criterio="encaje", motivo="x" * 2000)
    _repo.puntuar(**base, criterio="riesgo", motivo="")

    motivos = {f["criterio"]: f["motivo"] for f in _repo.puntuaciones(org, pursuit)}
    assert len(motivos["encaje"]) == MAX_MOTIVO
    assert motivos["riesgo"] is None
