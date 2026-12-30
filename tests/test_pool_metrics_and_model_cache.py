"""Métricas de los pools de BD, salud de la base y activación de modelos."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

import api.model_cache as cache_mod
import db.connection as conn_mod
from api.routes.licitaciones import _get_classifier
from observability.runtime_metrics import db_pool_size, refresh_db_pool_metrics
from services.health import check_db
from tests.claves import clave_de_prueba, dueno_de_prueba

ACTIVAR = "/api/v1/models/sap_classifier/activate"


@pytest.mark.usefixtures("tmp_db")
def test_las_metricas_salen_de_los_dos_pools_vivos() -> None:
    for abrir in (conn_mod.connect, conn_mod.connect_read):
        with abrir() as c:
            c.execute("SELECT 1").fetchone()

    stats = conn_mod.pool_stats()
    refresh_db_pool_metrics()

    assert set(stats) == {"write", "read"}
    for nombre, datos in stats.items():
        assert datos["pool_max"] >= 2, nombre
        assert "pool_size" in datos, nombre
    assert db_pool_size.labels(pool="write")._value.get() >= 2


def test_medir_los_pools_no_los_abre(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conn_mod, "_pg_pool", None)
    monkeypatch.setattr(conn_mod, "_pg_read_pool", None)
    assert conn_mod.pool_stats() == {}


def _sin_bd(**_kwargs: object) -> Any:
    raise RuntimeError("BD caída")


def test_un_pool_que_no_informa_no_tumba_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conn_mod, "pool_stats", _sin_bd)
    refresh_db_pool_metrics()


@pytest.mark.usefixtures("tmp_db")
def test_la_salud_de_la_base_sigue_al_ping(monkeypatch: pytest.MonkeyPatch) -> None:
    assert conn_mod.ping() is True
    assert check_db() == "ok"

    monkeypatch.setattr(conn_mod, "_get_conn", _sin_bd)

    assert conn_mod.ping() is False
    assert check_db() == "error"


def test_ttl_zero_disables_time_based_reload(monkeypatch: pytest.MonkeyPatch) -> None:
    from config.settings import settings

    monkeypatch.setattr(settings, "API_MODEL_CACHE_TTL_SECONDS", 0.0, raising=False)
    monkeypatch.setattr(cache_mod, "_resolve_artifact", lambda _name: None)
    clasificador = SimpleNamespace(load=lambda _path: object())  # uno distinto en cada carga
    monkeypatch.setattr("services.ml.sap_classifier.SAPClassifier", clasificador)
    monkeypatch.setattr(cache_mod, "_cached", None)

    # `/explain` lo pide por `_get_classifier`: la misma caché, no otra copia.
    assert cache_mod.get_classifier() is _get_classifier()


@pytest.fixture()
def admin(api_db) -> dict[str, str]:
    """Activar es un rollback en producción: exige una persona admin detrás de la clave."""
    clave = clave_de_prueba("activar", scopes="*", user_id=dueno_de_prueba(admin=True))
    return {"X-API-Key": clave}


@pytest.fixture()
def invalidaciones(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    veces: list[int] = []
    monkeypatch.setattr(cache_mod, "invalidate_classifier_cache", lambda: veces.append(1))
    return veces


def test_una_clave_sin_dueno_admin_no_activa(client, auth) -> None:
    assert client.post(f"{ACTIVAR}/1", headers=auth).status_code == 403


def test_activar_una_version_invalida_la_cache_y_queda_auditado(
    client, admin, invalidaciones
) -> None:
    from db.model_registry import historial, list_versions, register_version

    register_version(name="sap_classifier", path="v1.pkl", sha256="a" * 64, activate=True)
    version_2 = register_version(name="sap_classifier", path="v2.pkl", sha256="b" * 64)

    resp = client.post(f"{ACTIVAR}/{version_2}", headers=admin)

    assert resp.status_code == 200, resp.text
    assert resp.json()["activated"] is True
    assert invalidaciones == [1], "la ruta no invalidó la caché del proceso"
    # Queda escrito que fue una persona: la revisión automática lo respeta.
    (apunte,) = historial(list_versions("sap_classifier")[0])
    assert (apunte["accion"], apunte["por"]) == ("activada", "manual")
    # Quién fue se audita, y no sale por el GET, que lee cualquier usuario.
    with conn_mod.connect_read() as c:
        (detalle, actor) = c.execute(
            "SELECT detail, user_id FROM audit_log WHERE action = 'model.activated'"
        ).fetchone()
    assert "model:sap_classifier" in detalle and actor is not None
    historico = client.get("/api/v1/models/sap_classifier/versions", headers=admin)
    assert historico.status_code == 200 and "user:" not in historico.text


def test_activar_una_version_desconocida_es_404_y_no_invalida(
    client, admin, invalidaciones
) -> None:
    assert client.post(f"{ACTIVAR}/9999", headers=admin).status_code == 404
    assert invalidaciones == []
