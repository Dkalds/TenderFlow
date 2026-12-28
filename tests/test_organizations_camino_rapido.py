"""La organización personal se resuelve con una lectura; se escribe solo si falta.

Sin BD: los dobles de ``connect_read`` y ``connect`` registran el pool de cada
sentencia. La creación contra Postgres, en ``test_organization_scope.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Any

import pytest

import db.repositories.organizations as repo_mod
from services import organizations as svc

_COLUMNAS = ("id", "name", "is_personal", "role", "created_at")
_PERSONAL = (11, "Ana", True, "owner", "2026-09-01T00:00:00+00:00")
_EQUIPO = (12, "Equipo", False, "member", "2026-09-02T00:00:00+00:00")


class _Bd:
    """Responde a cada SELECT con las filas que el test tenga preparadas."""

    def __init__(self) -> None:
        self.personal: list[tuple[Any, ...]] = []
        self.listado: list[tuple[Any, ...]] = []
        self.pools: list[str] = []
        self.sentencias: list[str] = []

    def abrir(self, pool: str) -> AbstractContextManager[_Bd]:
        @contextmanager
        def _conexion() -> Iterator[_Bd]:
            self.pools.append(pool)
            yield self

        return _conexion()

    def execute(self, sql: str, _params: Any = None) -> _Bd:
        plano = " ".join(sql.split())
        self.sentencias.append(plano)
        self._filas: list[tuple[Any, ...]] = []
        self.description = [(c,) for c in _COLUMNAS]
        if "es_la_personal" in plano:
            self.description.append(("es_la_personal",))
            self._filas = self.listado
        elif plano.startswith("SELECT") and "personal_owner_user_id = %s AND m.user_id" in plano:
            self._filas = self.personal
        return self

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._filas

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._filas[0] if self._filas else None


@pytest.fixture()
def bd(monkeypatch: pytest.MonkeyPatch) -> _Bd:
    doble = _Bd()
    monkeypatch.setattr(repo_mod, "connect_read", lambda: doble.abrir("lectura"))
    monkeypatch.setattr(repo_mod, "connect", lambda: doble.abrir("escritura"))
    return doble


def test_con_la_personal_lista_es_una_lectura_y_ninguna_escritura(bd: _Bd) -> None:
    bd.personal = [_PERSONAL]
    fila = repo_mod.OrganizationRepository().ensure_personal_organization(7)
    assert fila == dict(zip(_COLUMNAS, _PERSONAL, strict=True))
    assert bd.pools == ["lectura"]


def test_resolve_organization_sin_id_usa_el_camino_rapido(bd: _Bd) -> None:
    bd.personal = [_PERSONAL]
    assert svc.resolve_organization(7, None) == (11, "owner")
    assert (bd.pools, len(bd.sentencias)) == (["lectura"], 1)


def test_si_falta_la_personal_va_a_la_escritura_de_siempre(bd: _Bd) -> None:
    """El doble no la crea, así que termina en el error de siempre."""
    with pytest.raises((ValueError, RuntimeError)):
        repo_mod.OrganizationRepository().ensure_personal_organization(7)
    assert bd.pools == ["lectura", "escritura"]


def test_list_organizations_es_una_sola_lectura_si_la_personal_esta(bd: _Bd) -> None:
    bd.listado = [(*_PERSONAL, True), (*_EQUIPO, False)]
    assert [o.id for o in svc.list_organizations(7)] == [11, 12]
    assert (bd.pools, len(bd.sentencias)) == (["lectura"], 1)


def test_list_organizations_no_confunde_la_personal_de_otro(bd: _Bd) -> None:
    """Ser miembro de la personal de otro no hace que la propia exista."""
    bd.listado = [(13, "Personal de Luis", True, "viewer", "2026-09-03T00:00:00+00:00", False)]
    bd.personal = [_PERSONAL]

    svc.list_organizations(7)

    # Listado → ensure (su lectura rápida) → listado otra vez.
    assert bd.pools == ["lectura"] * 3
    assert "personal_owner_user_id = %s AND m.user_id" in bd.sentencias[1]
