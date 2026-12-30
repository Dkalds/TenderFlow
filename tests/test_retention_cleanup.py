"""El job ``scheduler/jobs/retention_cleanup.py``, sin BD: qué junta y cuándo falla.

Una tabla que fallaba anotaba ``-1`` y el paso se daba por bueno, con el lock
diario puesto y sin que nadie reintentara. Ahora lanza ``RetencionIncompleta``,
pero después de haberlo intentado todo.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from scheduler.jobs import retention_cleanup as job
from scheduler.pipeline_pasos_impl import _run_retention_cleanup
from scheduler.retention import RetencionIncompleta, exigir_completa


@pytest.fixture()
def tablas(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    doble = MagicMock(return_value={"deleted": 10})
    monkeypatch.setattr("scheduler.retention.run_retention", doble)
    return doble


@pytest.fixture()
def sesiones(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    doble = MagicMock(return_value=7)
    monkeypatch.setattr("db.sessions.purge_expired_sessions", doble)
    return doble


def test_el_job_junta_tablas_binarios_y_sesiones(tablas, sesiones) -> None:
    """Sin almacén de objetos los contadores de binarios existen y valen cero:
    un job que no dice cuánto purgó no se puede vigilar."""
    assert job.run() == {
        "deleted": 10,
        "documento_blobs": {"candidatos": 0, "borrados": 0, "claves_olvidadas": 0},
        "sessions": 7,
    }
    tablas.assert_called_once()
    sesiones.assert_called_once_with()


def test_un_fallo_del_almacen_se_anota_y_no_se_traga() -> None:
    """Antes el ``except`` solo registraba: el paso salía verde con el bucket intacto."""
    roto = MagicMock(side_effect=RuntimeError("almacén caído"))
    with patch("shared.object_store.get_object_store", roto):
        assert job._purgar_binarios_expedientes_cerrados(apply=True)["error"] == -1


def test_una_tabla_fallida_falla_el_paso_tras_intentar_todas(tablas, sesiones) -> None:
    tablas.return_value = {"audit_log": 4, "access_log": -1}
    with (
        patch.object(job, "_purgar_binarios_expedientes_cerrados") as binarios,
        pytest.raises(RetencionIncompleta, match="access_log"),
    ):
        job.run()
    binarios.assert_called_once()
    sesiones.assert_called_once()


def test_las_sesiones_fallidas_tambien_cuentan(tablas, sesiones) -> None:
    sesiones.side_effect = RuntimeError("bd caída")
    with pytest.raises(RetencionIncompleta, match="sessions"):
        job.run()


@pytest.mark.parametrize(
    ("resultado", "fallidas"),
    [
        ({"users": -1, "audit_log": 3, "access_log": -1}, "access_log, users"),
        ({"audit_log": 0, "documento_blobs": {"candidatos": 3, "error": -1}}, "documento_blobs"),
    ],
    ids=["tablas", "desglose_anidado"],
)
def test_exigir_completa_falla_con_cualquier_menos_uno(resultado, fallidas) -> None:
    with pytest.raises(RetencionIncompleta, match=fallidas):
        exigir_completa(resultado)


def test_exigir_completa_acepta_los_ceros() -> None:
    exigir_completa({"audit_log": 0, "documento_blobs": {"borrados": 0}})


def test_el_cierre_suelta_el_lock_diario_si_la_retencion_falla() -> None:
    """``_run_periodic`` libera el lock al propagar: la pasada siguiente reintenta."""
    with (
        patch("db.job_locks.acquire", return_value=True),
        patch("db.job_locks.release") as release,
        patch.object(job, "run", side_effect=RetencionIncompleta("retención incompleta")),
        pytest.raises(RetencionIncompleta),
    ):
        _run_retention_cleanup()
    release.assert_called_once()
