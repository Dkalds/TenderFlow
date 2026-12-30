"""La purga de retención contra Postgres: por lotes, sin tragarse los errores.

- Cada tabla se purga por su cuenta, con un commit por lote: compartían una
  transacción con un ``DELETE`` masivo cada una.
- Una tabla que falla anota ``-1`` y no impide purgar las demás. El precio es
  que un nombre de columna equivocado no rompe nada visible, así que la política
  se coteja con el schema: hasta 2026-09 la de ``licitaciones_history`` apuntaba
  a ``changed_at``, que no existe, y esa tabla no se purgó nunca.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from db import retention
from db.database import connect
from scheduler.retention import COLUMNA_FECHA, run_retention
from tests.analitica_comun import iso
from tests.empresas_comun import filas


@pytest.fixture()
def claves(tmp_db) -> Callable[..., None]:
    """Inserta ``n`` claves de idempotencia creadas hace ``dias``."""

    def _insertar(n: int, *, dias: int = 3) -> None:
        with connect() as c:
            c.execute(
                "INSERT INTO idempotency_keys (idem_key, endpoint, response_json, created_at) "
                "SELECT 'clave-' || %s::text || '-' || i, 'feedback', '{}', %s "
                "FROM generate_series(1, %s) AS i",
                (dias, iso(-dias), n),
            )

    return _insertar


def _cuantas(tabla: str) -> int:
    return int(filas(f"SELECT COUNT(*) FROM {tabla}")[0][0])  # noqa: S608 -- tabla fijada por el test


def test_borra_por_lotes_con_una_transaccion_por_lote(claves, monkeypatch) -> None:
    claves(5)
    claves(1, dias=0)
    transacciones = 0
    connect_real = retention.connect

    @contextmanager
    def _contando() -> Iterator[Any]:
        nonlocal transacciones
        transacciones += 1
        with connect_real() as conn:
            yield conn

    monkeypatch.setattr(retention, "LOTE_BORRADO", 2)
    monkeypatch.setattr(retention, "connect", _contando)

    resultado = retention._purgar_tabla(
        "idempotency_keys", "created_at", retention._cutoff_iso(1), apply=True
    )

    assert resultado == 5
    assert transacciones == 3  # 2 + 2 + 1: el último lote corto cierra el bucle
    assert _cuantas("idempotency_keys") == 1


def test_dry_run_cuenta_sin_borrar(claves) -> None:
    claves(3)

    resultado = retention.purgar_por_fecha(
        [("idempotency_keys", "created_at", 1)], dlq_days=30, apply=False
    )

    assert resultado["idempotency_keys"] == 3
    assert _cuantas("idempotency_keys") == 3


def test_una_tabla_rota_no_impide_purgar_las_demas(claves) -> None:
    claves(2)

    resultado = retention.purgar_por_fecha(
        [("tabla_que_no_existe", "created_at", 1), ("idempotency_keys", "created_at", 1)],
        dlq_days=30,
        apply=True,
    )

    assert resultado["tabla_que_no_existe"] == -1
    assert resultado["idempotency_keys"] == 2
    assert _cuantas("idempotency_keys") == 0


def test_plazo_cero_no_purga_la_tabla_en_vez_de_vaciarla(claves) -> None:
    """`docs/SECURITY.md` publica 0 como «sin purga»; antes era un corte «ahora».

    `rate_limits` no tiene plazo propio y se purga igual: sus claves son IPs e
    ids de usuario, y solo esta purga borra las de quien no vuelve.
    """
    claves(3)
    with connect() as c:
        c.execute(
            "INSERT INTO failed_extractions (fuente, created_at, resolved_at) "
            "VALUES ('pscp', %(hace_un_mes)s, %(hace_un_mes)s)",
            {"hace_un_mes": iso(-30)},
        )
        c.execute("INSERT INTO rate_limits (key, ts) VALUES ('login:x', 0)")

    resultado = retention.purgar_por_fecha(
        [("idempotency_keys", "created_at", 0)], dlq_days=0, apply=True
    )

    assert resultado == {"idempotency_keys": 0, "failed_extractions": 0, "rate_limits": 1}
    assert _cuantas("idempotency_keys") == 3
    assert _cuantas("failed_extractions") == 1
    assert _cuantas("rate_limits") == 0


def test_purga_los_jobs_terminados_y_respeta_la_cola_viva(tmp_db) -> None:
    """La tabla ``jobs`` solo crecía: ningún paso la purgaba."""
    viejos = [(estado, iso(-120)) for estado in ("done", "failed", "pending", "running")]
    with connect() as c:
        for fila in [*viejos, ("done", iso())]:
            c.execute(
                "INSERT INTO jobs (tipo, payload_json, estado, updated_at) "
                "VALUES ('ficha_pliego', '{}', %s, %s)",
                fila,
            )

    assert run_retention(apply=True)["jobs"] == 2
    quedan = [estado for (estado,) in filas("SELECT estado FROM jobs ORDER BY estado")]
    assert quedan == ["done", "pending", "running"]


def test_toda_columna_de_la_politica_existe_en_el_schema(tmp_db) -> None:
    reales = set(
        filas(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema()"
        )
    )
    faltan = set(COLUMNA_FECHA.items()) - reales
    assert not faltan, f"La política de retención purga por columnas que no existen: {faltan}"
