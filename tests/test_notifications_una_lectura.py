"""``GET /notifications``: un salto al threadpool, una conexión y un ámbito, sin BD.

Las lecturas del handler se sustituyen por dobles que leen por ``connect_read``, así que
pasan por la agrupación real de ``lecturas_agrupadas``; ``_get_conn``, por uno que cuenta
checkouts y registra lo que se ejecuta.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from psycopg.pq import TransactionStatus

import db.connection as conn_mod
from api.routes import notifications as ruta
from shared.tenant_context import tenant_scope


class _Raw:
    """Conexión psycopg de mentira: registra sentencias y lleva el estado de la transacción."""

    closed = False

    def __init__(self, registro: list[str]) -> None:
        self._registro = registro
        self.info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)

    def execute(self, sql: str, params: Any = None) -> Any:
        self._registro.append(sql)
        if sql.startswith("BEGIN"):
            self.info.transaction_status = TransactionStatus.INTRANS
        return self

    def cursor(self) -> Any:
        return SimpleNamespace(
            execute=lambda sql, params=None: self._registro.append(sql), description=None
        )

    def rollback(self) -> None:
        self._registro.append("ROLLBACK")
        self.info.transaction_status = TransactionStatus.IDLE

    def commit(self) -> None:
        self._registro.append("COMMIT")


@pytest.fixture()
def pool(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    estado: dict[str, Any] = {"checkouts": 0, "devoluciones": 0, "registro": []}

    def _get_conn(*, read_only: bool = False) -> conn_mod._PgConnAdapter:
        assert read_only, "este handler solo lee"
        estado["checkouts"] += 1
        return conn_mod._PgConnAdapter(_Raw(estado["registro"]), pool=None)

    def _return_conn(_conn: Any) -> None:
        estado["devoluciones"] += 1

    monkeypatch.setattr(conn_mod, "_get_conn", _get_conn)
    monkeypatch.setattr(conn_mod, "_return_conn", _return_conn)
    return estado


@pytest.fixture()
def lecturas(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    llamadas: list[str] = []
    contadores = {"calientes": 1, "vencen_48h": 2, "nuevas_24h": 3, "total_activas": 4}
    alerta = {"id": 9, "type": "regla", "title": "t", "read_at": None, "pursuit_id": 3}
    dobles = {
        "get_resumen_hoy": SimpleNamespace(model_dump=lambda: contadores),
        "get_user_alerts": [alerta],
        "get_alerts_unread_count": 1,
    }

    def _lectura(nombre: str, resultado: Any) -> Any:
        def _leer(*_args: Any, **_kwargs: Any) -> Any:
            assert conn_mod._lectura_agrupada.get() is not None, f"{nombre} corrió fuera del grupo"
            llamadas.append(nombre)
            with conn_mod.connect_read() as c:
                c.execute(f"SELECT {nombre}")
            return resultado

        return _leer

    for nombre, resultado in dobles.items():
        monkeypatch.setattr(ruta, nombre, _lectura(nombre, resultado))
    return llamadas


def test_tres_lecturas_un_run_db_una_conexion_un_ambito(
    pool: dict[str, Any], lecturas: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    saltos: list[Any] = []
    run_db_real = ruta.run_db

    async def _run_db_contado(fn: Any, *args: Any, **kwargs: Any) -> Any:
        saltos.append(fn)
        return await run_db_real(fn, *args, **kwargs)

    monkeypatch.setattr(ruta, "run_db", _run_db_contado)
    ctx = {"user_id": 5, "user_key": "uk-5", "organization_id": 7}

    with tenant_scope(7):
        resultado = asyncio.run(ruta.get_notifications(ctx=ctx))

    assert lecturas == ["get_resumen_hoy", "get_user_alerts", "get_alerts_unread_count"]
    assert len(saltos) == 1
    assert (pool["checkouts"], pool["devoluciones"]) == (1, 1)
    # El ámbito se abre y se cierra una sola vez, con una consulta por lectura en medio.
    assert pool["registro"] == [
        "BEGIN; SET LOCAL app.organization_id = '7'",
        *(f"SELECT {nombre}" for nombre in lecturas),
        "ROLLBACK",
    ]

    assert resultado.alerts[0].pursuit_id == 3
    assert resultado.alerts_unread_count == 1
    assert resultado.hoy.total_activas == 4
    # Campo deprecado: sigue en el contrato, vacío, y no cuesta ninguna lectura.
    assert resultado.items == []
    assert resultado.unread_count == 0
