"""Tareas de una oportunidad (C6.1): quién puede y qué se rechaza.

Los repositorios se sustituyen por dobles con su firma y se llama al servicio de verdad.
La derivación de ``next_action`` va contra Postgres en ``tests/test_c6_captura.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock, create_autospec

import pytest

import services.pursuit_tasks as mod
from db.repositories.pursuit_tasks import ESTADOS, PursuitTasksRepository
from db.repositories.pursuits import PursuitRepository
from services.pursuits import PursuitNotFoundError
from tests.dobles_tenencia import alcance_doble


@pytest.fixture
def alcance(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """La resolución de la organización: siempre la 7."""
    resolver = Mock(return_value=(7, "member"))
    monkeypatch.setattr(mod, "alcance_resuelto", alcance_doble(resolver))
    return resolver


@pytest.fixture
def miembro(monkeypatch: pytest.MonkeyPatch) -> Mock:
    exigir = Mock()
    monkeypatch.setattr(mod, "require_active_member", exigir)
    return exigir


@pytest.fixture
def pursuits(monkeypatch: pytest.MonkeyPatch) -> Mock:
    doble = create_autospec(PursuitRepository, instance=True)
    doble.get.return_value = {"id": 3}
    monkeypatch.setattr(mod, "_pursuits", doble)
    return doble


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch, alcance: Mock, miembro: Mock, pursuits: Mock) -> Mock:
    doble = create_autospec(PursuitTasksRepository, instance=True)
    monkeypatch.setattr(mod, "_repo", doble)
    return doble


def test_listar_devuelve_lo_del_repositorio_y_no_es_escritura(repo: Mock, alcance: Mock) -> None:
    """Un `viewer` tiene que poder leer las tareas."""
    assert mod.list_tasks(1, 3) is repo.list_by_pursuit.return_value
    repo.list_by_pursuit.assert_called_once_with(7, 3)
    alcance.assert_called_once_with(1, None, write=False)


def test_la_agenda_pasa_el_limite(repo: Mock) -> None:
    assert mod.agenda(1, limit=5) is repo.agenda.return_value
    repo.agenda.assert_called_once_with(7, limit=5)


def test_una_oportunidad_de_otra_organizacion_no_existe(repo: Mock, pursuits: Mock) -> None:
    """El repositorio filtra por organización: si no vuelve, no hay nada."""
    pursuits.get.return_value = None

    with pytest.raises(PursuitNotFoundError):
        mod.list_tasks(1, 3)


def test_si_el_insert_no_devuelve_fila_la_oportunidad_no_era_suya(repo: Mock) -> None:
    repo.create.return_value = None

    with pytest.raises(PursuitNotFoundError):
        mod.create_task(1, 3, titulo="Revisar")


@pytest.mark.parametrize("escribir", [mod.create_task, mod.update_task])
def test_el_responsable_tiene_que_ser_miembro_activo(
    repo: Mock, alcance: Mock, miembro: Mock, escribir: Any
) -> None:
    """Asignar a quien ya se fue deja una tarea que nadie va a ver."""
    ids = (1, 3) if escribir is mod.create_task else (1, 3, 5)

    escribir(*ids, titulo="Revisar")
    miembro.assert_not_called()
    alcance.assert_called_once_with(1, None, write=True)

    escribir(*ids, titulo="Revisar", responsable_user_id=42)
    miembro.assert_called_once_with(7, 42)


def test_un_estado_fuera_del_vocabulario_se_rechaza(repo: Mock) -> None:
    with pytest.raises(ValueError, match="estado inválido"):
        mod.update_task(1, 3, 5, estado="terminada")


@pytest.mark.parametrize("estado", sorted(ESTADOS))
def test_los_estados_validos_pasan(repo: Mock, estado: str) -> None:
    assert mod.update_task(1, 3, 5, estado=estado) is repo.update.return_value
    repo.update.assert_called_once_with(7, 5, pursuit_id=3, estado=estado)


def test_una_tarea_que_no_vuelve_no_existe(repo: Mock) -> None:
    repo.update.return_value = None
    repo.delete.return_value = False

    with pytest.raises(mod.PursuitTaskNotFoundError):
        mod.update_task(1, 3, 5, titulo="Otro")
    with pytest.raises(mod.PursuitTaskNotFoundError):
        mod.delete_task(1, 3, 5)
