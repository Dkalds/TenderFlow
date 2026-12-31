"""Admin de la DLQ: reencolar y descartar, en la ruta (sin BD) y en ``db.dlq`` (con BD)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import HTTPException

import api.routes.admin_dlq as ruta_mod
from db import dlq

# ── Ruta (sin BD) ───────────────────────────────────────────────────────────


@pytest.fixture()
def auditoria(monkeypatch) -> list[dict[str, Any]]:
    eventos: list[dict[str, Any]] = []
    monkeypatch.setattr(ruta_mod, "log_event", lambda **kw: eventos.append(kw))
    return eventos


@pytest.fixture(params=["reencolar", "descartar"])
def accion(request, monkeypatch) -> tuple[Callable[[str], Any], str, str]:
    """``(ejecutar, campo de la respuesta, evento)``; ``ejecutar`` recibe el estado de la fila."""
    operacion, ruta, campo, evento = {
        "reencolar": ("requeue", ruta_mod.reintentar_dlq, "reencolada", "dlq.requeued"),
        "descartar": ("discard", ruta_mod.descartar_dlq, "descartada", "dlq.discarded"),
    }[request.param]

    def _ejecutar(estado: str) -> Any:
        monkeypatch.setattr(ruta_mod, operacion, lambda _id: estado)
        return asyncio.run(ruta(failure_id=7, admin={"user_id": 3}))

    return _ejecutar, campo, evento


@pytest.mark.parametrize("estado", ["abierta", "agotada"])
def test_la_accion_se_audita_con_actor_y_recurso(accion, auditoria, estado):
    ejecutar, campo, evento = accion

    res = ejecutar(estado)

    assert getattr(res, campo) is True
    assert res.estado_previo == estado
    assert auditoria == [
        {
            "event_type": evento,
            "actor": "3",
            "user_id": 3,
            "resource": "failed_extraction:7",
            "detail": f"estado_previo={estado}",
        }
    ]


@pytest.mark.parametrize(
    ("accion", "estado"),
    [("reencolar", "resuelta"), ("reencolar", "duplicada"), ("descartar", "resuelta")],
    indirect=["accion"],
)
def test_lo_que_no_cambia_nada_no_se_audita(accion, auditoria, estado):
    ejecutar, campo, _ = accion

    res = ejecutar(estado)

    assert getattr(res, campo) is False
    assert res.detalle
    assert auditoria == []


def test_entrada_inexistente_es_404(accion, auditoria):
    with pytest.raises(HTTPException) as exc:
        accion[0]("inexistente")
    assert exc.value.status_code == 404
    assert auditoria == []


def test_listado_mapea_filas_y_resumen(monkeypatch):
    fila = {
        "id": 1,
        "fuente": "placsp",
        "scope": None,
        "error_type": "TimeoutError",
        "error_message": "timeout",
        "retry_count": 2,
        "created_at": "2026-09-18T10:00:00+00:00",
        "last_attempt_at": None,
    }
    por_fuente = {"fuente": "placsp", "scope": "", "n": 1, "retries": 2}
    por_error = {"error_type": "UndefinedColumn", "n": 36, "abiertas": 2, "agotadas": 34}
    monkeypatch.setattr(ruta_mod, "list_unresolved", lambda limit: [fila])
    monkeypatch.setattr(ruta_mod, "list_exhausted", lambda limit: [])
    monkeypatch.setattr(ruta_mod, "unresolved_summary", lambda: [por_fuente])
    monkeypatch.setattr(ruta_mod, "unresolved_error_summary", lambda: [por_error])

    res = asyncio.run(ruta_mod.listar_dlq(estado="abiertas", limit=50, _admin={}))

    assert res.items[0].fuente == "placsp" and res.items[0].retry_count == 2
    assert res.resumen[0].n == 1
    assert res.resumen_errores[0].model_dump() == por_error

    vacio = asyncio.run(ruta_mod.listar_dlq(estado="agotadas", limit=50, _admin={}))
    assert vacio.items == [] and vacio.estado == "agotadas"


def test_las_rutas_exigen_admin():
    from api.routes.dual_auth import require_admin

    rutas: list[Any] = list(ruta_mod.router.routes)
    assert len(rutas) == 3
    for route in rutas:
        assert require_admin in {d.call for d in route.dependant.dependencies}, route.path


def test_el_evento_de_descarte_esta_en_el_registro_de_auditoria():
    from shared.audit_events import DLQ_DISCARDED, EVENTOS, FAMILIAS

    assert DLQ_DISCARDED == "dlq.discarded"
    assert DLQ_DISCARDED in EVENTOS
    assert DLQ_DISCARDED in FAMILIAS["operacion"]


# ── db.dlq (con BD) ─────────────────────────────────────────────────────────


def _registrar(fuente: str, error: Exception | None = None, **kwargs: Any) -> int:
    from db.connection import connect

    dlq.record_failure("run-1", fuente, error or RuntimeError("x"), **kwargs)
    with connect() as c:
        row = c.execute(
            "SELECT id FROM failed_extractions WHERE fuente = %s ORDER BY id DESC LIMIT 1",
            (fuente,),
        ).fetchone()
    return int(row[0])


def _fila(failure_id: int) -> dict[str, Any]:
    fila = dlq.get_failure(failure_id)
    assert fila is not None
    return fila


def test_requeue_deja_la_entrada_vencida(tmp_db):
    from scheduler.dlq_retry import _is_due

    fid = _registrar("placsp")
    dlq.increment_retry(fid)
    dlq.increment_retry(fid)

    assert dlq.requeue(fid) == "abierta"
    fila = _fila(fid)
    assert fila["retry_count"] == 0 and fila["last_attempt_at"] is None
    # Backoff desde created_at con el tramo base: vencido para una fila vieja.
    fila["created_at"] = "2020-01-01T00:00:00+00:00"
    assert _is_due(fila)


def test_requeue_reabre_agotadas_y_respeta_la_unicidad(tmp_db):
    vieja = _registrar("pscp", scope="s")
    dlq.mark_exhausted(vieja)

    assert dlq.requeue(vieja) == "agotada"
    assert _fila(vieja)["exhausted_at"] is None

    # Se agota otra vez y aparece una gemela abierta: reabrir violaría el índice.
    dlq.mark_exhausted(vieja)
    _registrar("pscp", scope="s")
    assert dlq.requeue(vieja) == "duplicada"
    assert _fila(vieja)["exhausted_at"] is not None


@pytest.mark.parametrize("operacion", [dlq.requeue, dlq.discard])
def test_no_se_tocan_resueltas_ni_inexistentes(tmp_db, operacion):
    fid = _registrar("ted")
    dlq.mark_resolved(fid)
    antes = _fila(fid)

    assert operacion(fid) == "resuelta"
    assert operacion(999_999) == "inexistente"
    assert _fila(fid)["resolved_at"] == antes["resolved_at"]


def test_discard_cierra_abiertas_y_agotadas_y_salen_del_recuento(tmp_db):
    abierta = _registrar("placsp")
    agotada = _registrar("pscp", scope="s")
    dlq.mark_exhausted(agotada)

    assert dlq.discard(abierta) == "abierta"
    assert dlq.discard(agotada) == "agotada"

    assert dlq.count_unresolved() == 0
    assert dlq.list_exhausted() == []
    assert _fila(agotada)["resolved_at"] is not None


def test_el_resumen_por_error_cuenta_abiertas_y_agotadas(tmp_db):
    _registrar("placsp", KeyError("a"))
    dlq.mark_exhausted(_registrar("pscp", KeyError("b")))
    _registrar("ted", TimeoutError("c"))
    dlq.mark_resolved(_registrar("galicia_rss", ValueError("d")))

    # El más frecuente primero: es por donde se empieza a mirar.
    resumen = [
        (r["error_type"], r["n"], r["abiertas"], r["agotadas"])
        for r in dlq.unresolved_error_summary()
    ]
    assert resumen == [("KeyError", 2, 1, 1), ("TimeoutError", 1, 1, 0)]
