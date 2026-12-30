"""La validación de sesión lee por el pool de lectura y escribe solo cuando toca.

Sin BD: ``connect_read`` y ``connect`` se sustituyen por dobles que registran qué se
ejecuta en cada uno. La semántica se prueba contra Postgres en
``tests/test_sessions_principal.py`` y ``tests/test_sessions_deslizantes.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

import db.sessions as sessions
from config import settings


class _Conexion:
    def __init__(self, fila: tuple[Any, ...] | None, consultas: list[tuple[str, Any]]) -> None:
        self._fila = fila
        self._consultas = consultas

    def execute(self, sql: str, params: Any = None) -> _Conexion:
        self._consultas.append((" ".join(sql.split()), params))
        return self

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._fila


@pytest.fixture()
def bd(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    estado: dict[str, Any] = {"fila": None, "lectura": [], "escritura": []}

    @contextmanager
    def _lectura() -> Iterator[_Conexion]:
        yield _Conexion(estado["fila"], estado["lectura"])

    @contextmanager
    def _escritura() -> Iterator[_Conexion]:
        yield _Conexion(None, estado["escritura"])

    monkeypatch.setattr(sessions, "connect_read", _lectura)
    monkeypatch.setattr(sessions, "connect", _escritura)
    return estado


def _fila(
    *,
    creada_hace: timedelta = timedelta(hours=1),
    caduca_en: timedelta = timedelta(hours=10),
    visto_hace: timedelta | None = timedelta(seconds=5),
    revocada: int = 0,
    usuario: int | None = 7,
    desactivado: str | None = None,
) -> tuple[Any, ...]:
    ahora = datetime.now(UTC)
    return (
        7,  # user_id
        (ahora - creada_hace).isoformat(),
        (ahora + caduca_en).isoformat(),
        revocada,
        "127.0.0.1",
        (ahora - visto_hace).isoformat() if visto_hace is not None else None,
        None,  # mfa_verified_at
        usuario,
        "ana@example.com",
        "Ana",
        0,  # is_admin
        desactivado,
        0,  # totp confirmado
    )


def test_sesion_valida_y_reciente_es_una_sola_lectura(bd: dict[str, Any]) -> None:
    bd["fila"] = _fila()

    principal = sessions.validate_session_principal("token")

    assert principal is not None and principal["id"] == 7
    assert len(bd["lectura"]) == 1
    assert bd["escritura"] == [], "dentro del throttle no se escribe"


@pytest.mark.parametrize("visto_hace", [timedelta(minutes=5), None], ids=["vencido", "sin_ver"])
def test_sesion_con_throttle_vencido_renueva_en_el_pool_de_escritura(
    bd: dict[str, Any], visto_hace: timedelta | None
) -> None:
    bd["fila"] = _fila(visto_hace=visto_hace)

    principal = sessions.validate_session_principal("token")

    assert principal is not None
    ((sql, params),) = bd["escritura"]
    assert sql.startswith("UPDATE sessions SET last_seen_at")
    # No revive una revocada entre la lectura y la escritura.
    assert "AND revoked = 0" in sql
    # La renovación que devuelve es la misma que escribe.
    assert principal["expires_at"] == params[1]


@pytest.mark.parametrize(
    "marcas",
    [{"caduca_en": timedelta(minutes=-1)}, {"creada_hace": timedelta(days=2)}],
    ids=["caducada", "pasado_el_techo"],
)
def test_sesion_vencida_se_revoca_en_escritura_y_no_vale(
    bd: dict[str, Any], monkeypatch: pytest.MonkeyPatch, marcas: dict[str, timedelta]
) -> None:
    monkeypatch.setattr(settings, "SESSION_ABSOLUTE_DAYS", 1)
    bd["fila"] = _fila(**marcas)

    assert sessions.validate_session_principal("token") is None
    ((sql, _),) = bd["escritura"]
    assert sql.startswith("UPDATE sessions SET revoked = 1")


@pytest.mark.parametrize(
    "campos",
    [None, {"revocada": 1}, {"usuario": None}, {"desactivado": "2026-09-01T00:00:00+00:00"}],
    ids=["token-desconocido", "revocada", "usuario-inexistente", "usuario-desactivado"],
)
def test_sesion_invalida_no_escribe_nada(bd: dict[str, Any], campos: dict[str, Any] | None) -> None:
    bd["fila"] = None if campos is None else _fila(**campos)

    assert sessions.validate_session_principal("token") is None
    assert len(bd["lectura"]) == 1
    assert bd["escritura"] == []
