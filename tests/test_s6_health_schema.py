"""El endpoint de salud compara el código desplegado con el schema aplicado (S6.2).

Corren **sin base de datos**: se inyectan la revisión aplicada y la del repo. La
comparación vive en ``db/schema_revision.py``, compartida con el preflight de los
jobs (``tests/test_unit_schema_revision.py``); aquí se fija lo que es del
endpoint: el vocabulario que publica, que solo ``behind`` y ``ahead`` degradan,
que un fallo nunca propaga y la caché.
"""

from __future__ import annotations

import asyncio
import json
from unittest.mock import MagicMock

import pytest

from api.routes import health
from db import schema_revision

_CABEZA = "v98_mv_canonicas_universo_tecnologico"
_ANTERIOR = "v97_pursuit_comments"
_CONOCIDAS = (_ANTERIOR, _CABEZA)


@pytest.mark.parametrize(
    ("aplicadas", "cabezas", "esperado"),
    [
        # `alembic_version` vacía es el caso de una BD nueva, no un error.
        pytest.param([], [_CABEZA], f"behind (ninguna < {_CABEZA})", id="base-sin-migrar"),
        # Un repo sin cabezas legibles no autoriza a decir «behind».
        pytest.param([_ANTERIOR], [], "unknown", id="sin-cabezas"),
        pytest.param(
            [_ANTERIOR, _CABEZA],
            [_CABEZA, _ANTERIOR],
            f"ok ({_ANTERIOR},{_CABEZA})",
            id="varias-cabezas",
        ),
        pytest.param(
            [_CABEZA, _ANTERIOR],
            [_ANTERIOR, _CABEZA],
            f"ok ({_ANTERIOR},{_CABEZA})",
            id="varias-cabezas-en-otro-orden",
        ),
    ],
)
def test_comparar_revisiones(aplicadas: list[str], cabezas: list[str], esperado: str) -> None:
    assert schema_revision.comparar_revisiones(aplicadas, cabezas, _CONOCIDAS) == esperado


@pytest.mark.parametrize(
    ("db", "schema", "esperado"),
    [
        ("ok", "behind (v97 < v98)", "degraded"),
        ("ok", "ahead (v99 > v98)", "degraded"),
        # «No lo sé» no es «está mal»: si degradara, la señal dejaría de significar algo.
        ("ok", "unknown", "ok"),
        ("ok", "unconfigured", "ok"),
        ("ok", "ok (v98)", "ok"),
        ("error", "ok (v98)", "degraded"),
    ],
)
def test_solo_el_schema_desalineado_degrada_el_estado_global(
    db: str, schema: str, esperado: str
) -> None:
    assert health._overall_status(db, "ok", "ok", schema) == esperado


@pytest.fixture(autouse=True)
def aplicadas(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El sondeo de la revisión aplicada (al día), sin la caché de módulo."""
    sondeo = MagicMock(return_value=(_CABEZA,))
    monkeypatch.setattr(health, "_schema_cache", None)
    monkeypatch.setenv("HEALTH_SCHEMA_TTL_SECONDS", "0")
    monkeypatch.setattr(health, "_database_url", lambda: "postgresql://x/y")
    monkeypatch.setattr(health, "_repo_revisions", lambda: ((_CABEZA,), _CONOCIDAS))
    monkeypatch.setattr(health, "_applied_revisions", sondeo)
    return sondeo


def test_check_schema_sin_database_url_es_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health, "_database_url", lambda: "")
    assert health._check_schema() == "unconfigured"


@pytest.mark.parametrize(("ttl", "sondeos"), [("300", 1), ("0", 2)])
def test_la_cache_ahorra_una_conexion_por_probe_y_ttl_cero_la_desactiva(
    monkeypatch: pytest.MonkeyPatch, aplicadas: MagicMock, ttl: str, sondeos: int
) -> None:
    """El sondeo abre su propia conexión ``NullPool``, fuera del presupuesto de los
    pools; en un incidente, en cambio, hay que ver la migración al instante."""
    monkeypatch.setenv("HEALTH_SCHEMA_TTL_SECONDS", ttl)

    assert health._check_schema() == health._check_schema() == f"ok ({_CABEZA})"
    assert aplicadas.call_count == sondeos


def test_un_fallo_del_sondeo_es_unknown_y_se_loguea_sin_credenciales(
    monkeypatch: pytest.MonkeyPatch, aplicadas: MagicMock
) -> None:
    registro = MagicMock()
    monkeypatch.setattr(health, "log", registro)
    aplicadas.side_effect = RuntimeError(
        "no conecta: postgresql+psycopg://app:secreta@db.example/tf"  # pragma: allowlist secret
    )

    assert health._check_schema() == "unknown"
    registro.warning.assert_called_once()
    argumentos, campos = registro.warning.call_args
    assert argumentos == ("health_schema_check_failed",)
    assert campos["error"].startswith("RuntimeError: no conecta")
    assert "secreta" not in campos["error"]


@pytest.mark.parametrize(
    ("revision", "schema", "status"),
    [
        (_CABEZA, f"ok ({_CABEZA})", "ok"),
        (_ANTERIOR, f"behind ({_ANTERIOR} < {_CABEZA})", "degraded"),
        ("v99_futura", f"ahead (v99_futura > {_CABEZA})", "degraded"),
    ],
)
def test_readiness_publica_el_schema_y_solo_el_desfase_degrada(
    monkeypatch: pytest.MonkeyPatch, aplicadas: MagicMock, revision: str, schema: str, status: str
) -> None:
    """Siempre con 200: el 503 (Render retira la instancia) es de la BD caída, y
    esto se arregla corriendo una migración."""
    monkeypatch.setattr(health, "_check_db", lambda: "ok")
    monkeypatch.setattr(health, "_check_redis", lambda: "unconfigured")
    monkeypatch.setattr(health, "_check_disk", lambda: "ok")
    aplicadas.return_value = (revision,)

    respuesta = asyncio.run(health.readiness())

    assert respuesta.status_code == 200
    cuerpo = json.loads(respuesta.body)
    assert (cuerpo["schema_revision"], cuerpo["status"]) == (schema, status)


# Capturado al importar, antes de que la fixture sustituya los sondeos.
_ALIAS = (health._database_url, health._repo_revisions, health._applied_revisions)


def test_endpoint_y_preflight_comparten_las_fuentes() -> None:
    """Una copia aquí podría discrepar del preflight sobre qué es un desfase."""
    assert (
        schema_revision.database_url,
        schema_revision.revisiones_repo,
        schema_revision.revisiones_aplicadas,
    ) == _ALIAS


def test_el_repo_tiene_una_sola_cabeza() -> None:
    """Dos son una bifurcación de migraciones sin mergear."""
    cabezas, todas = schema_revision.revisiones_repo()
    assert len(cabezas) == 1, f"el repo tiene {len(cabezas)} cabezas alembic: {cabezas}"
    assert cabezas[0] in todas
    assert len(todas) > 50


def test_el_payload_declara_el_campo_de_schema() -> None:
    """En el modelo y no colgado del JSON: si no, el cliente tipado no lo ve."""
    modelo = health.HealthResponse(
        status="ok", db="ok", redis="ok", disk="ok", timestamp="2026-09-03T00:00:00+00:00"
    )
    assert modelo.schema_revision == "unknown"
