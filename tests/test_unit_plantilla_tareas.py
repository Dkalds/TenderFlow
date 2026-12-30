"""Plantilla de tareas por etapa, con dobles.

Quién la lee y la edita, la sustitución y la idempotencia real van contra Postgres en
``tests/test_plantilla_tareas_integracion.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, create_autospec

import pytest
from pydantic import ValidationError

import services.plantilla_tareas as mod
from db.repositories.cartera import PlantillasRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.pursuits import PursuitRepository
from services.pursuits import _instanciar_plantilla_tareas

_METODO = [
    {"titulo": "Revisión legal", "dias_antes_limite": 10},
    {"titulo": "Solvencia", "dias_antes_limite": 7},
    {"titulo": "Precio", "dias_antes_limite": None},
]


@pytest.fixture(autouse=True)
def dobles(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Los tres repositorios y ``sincronizar``; la plantilla guardada es ``_METODO``."""
    d = MagicMock()
    d.plantillas = create_autospec(PlantillasRepository, instance=True)
    d.tareas = create_autospec(PursuitTasksRepository, instance=True)
    d.pursuits = create_autospec(PursuitRepository, instance=True)
    for nombre in ("plantillas", "tareas", "pursuits"):
        monkeypatch.setattr(mod, f"_{nombre}", getattr(d, nombre))
    monkeypatch.setattr("services.pursuit_tasks.sincronizar_next_action", d.sincronizar)
    _guardada(d, _METODO)
    return d


def _guardada(dobles: MagicMock, tareas: list[Any]) -> None:
    dobles.plantillas.list_for_organization.return_value = [{"contenido": {"tareas": tareas}}]


def _instanciar() -> int:
    return mod.instanciar_en_pursuit(
        organization_id=7, pursuit_id=3, actor_user_id=1, fecha_limite="2026-10-20"
    )


@pytest.mark.parametrize(
    "tareas",
    [
        [{"titulo": f"T{i}"} for i in range(mod.MAX_TAREAS + 1)],
        [{"titulo": "   "}],
        [{"titulo": "Precio", "dias_antes_limite": -1}],
    ],
    ids=["mas_de_veinte", "titulo_en_blanco", "plazo_negativo"],
)
def test_una_plantilla_invalida_se_rechaza(tareas: list[dict[str, Any]]) -> None:
    with pytest.raises(ValidationError):
        mod.PlantillaTareas.model_validate({"tareas": tareas})


@pytest.mark.parametrize(
    ("limite", "dias", "vence"),
    [
        ("2026-10-20T13:00:00", 10, "2026-10-10"),
        # Sin fecha límite no se inventa plazo.
        (None, 5, None),
        ("2026-10-20", None, None),
    ],
)
def test_el_plazo_es_relativo_a_la_fecha_limite(
    limite: str | None, dias: int | None, vence: str | None
) -> None:
    assert mod.vence_relativo(limite, dias) == vence


def test_una_entrada_corrupta_no_tumba_la_plantilla(dobles: MagicMock) -> None:
    _guardada(dobles, [{"titulo": "Buena"}, {"titulo": ""}, "basura"])
    assert [t.titulo for t in mod._tareas_guardadas(7)] == ["Buena"]


def test_instanciar_reserva_el_evento_y_crea_las_tareas_con_su_plazo(dobles: MagicMock) -> None:
    assert _instanciar() == 3

    dobles.plantillas.list_for_organization.assert_called_once_with(7, "tareas")
    dobles.pursuits.reservar_evento_unico.assert_called_once_with(
        organization_id=7,
        pursuit_id=3,
        actor_user_id=1,
        event_type="plantilla_tareas_aplicada",
        idempotency_key="plantilla_tareas:preparing",
        payload={"origen": "plantilla", "etapa": "preparing", "tareas": 3},
    )
    assert [c.kwargs for c in dobles.tareas.create.call_args_list] == [
        {"organization_id": 7, "pursuit_id": 3, "titulo": titulo, "vence": vence}
        for titulo, vence in [
            ("Revisión legal", "2026-10-10"),
            ("Solvencia", "2026-10-13"),
            ("Precio", None),
        ]
    ]
    dobles.sincronizar.assert_called_once_with(7, 3)


def test_con_el_evento_ya_reservado_no_crea_nada(dobles: MagicMock) -> None:
    dobles.pursuits.reservar_evento_unico.return_value = False
    assert _instanciar() == 0
    dobles.tareas.create.assert_not_called()


def test_sin_plantilla_no_se_reserva_el_evento(dobles: MagicMock) -> None:
    """Aplicar una lista vacía no es aplicarla."""
    dobles.plantillas.list_for_organization.return_value = []
    assert _instanciar() == 0
    dobles.pursuits.reservar_evento_unico.assert_not_called()


def test_una_tarea_que_falla_no_impide_las_demas(dobles: MagicMock) -> None:
    dobles.tareas.create.side_effect = [{"id": 1}, RuntimeError("BD caída"), {"id": 2}]
    assert _instanciar() == 2


def test_un_fallo_de_la_plantilla_no_tumba_la_transicion(monkeypatch: pytest.MonkeyPatch) -> None:
    """La oportunidad ya avanzó, y eso es lo que el usuario ve."""
    revienta = MagicMock(side_effect=RuntimeError("plantillas_organizacion no responde"))
    monkeypatch.setattr(mod, "instanciar_en_pursuit", revienta)

    _instanciar_plantilla_tareas({"tender_deadline": "2026-10-20"}, 7, 3, 1)

    revienta.assert_called_once_with(
        organization_id=7, pursuit_id=3, actor_user_id=1, fecha_limite="2026-10-20"
    )
