"""El paso que mide la paridad de `follows` en cada pasada (ADR-031 §B).

Deja el número en `ops_events` y **no repara nada**: si lo hiciera, el medidor
pondría a cero su propia medida y la migración se quedaría sin señal.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from types import ModuleType
from unittest.mock import MagicMock, patch

import pytest

from db.repositories.watchlist import WatchlistRepository
from scheduler.jobs.follows_paridad import TIPO_EVENTO, ejecutar
from tests.escenarios import sembrar_licitacion
from tests.follows_comun import crear_seguidor, favorito_sin_reflejar


@pytest.fixture()
def evento() -> Iterator[MagicMock]:
    with patch("observability.ops_events.record_event") as registrar:
        yield registrar


def test_con_escritura_doble_la_paridad_sale_en_cero(db: ModuleType, evento: MagicMock) -> None:
    quien = crear_seguidor("job-paridad@example.test")
    sembrar_licitacion("LIC-JOB-OK", "Expediente")
    WatchlistRepository().add_item(quien.user_id, "LIC-JOB-OK", quien.organization_id, "private")

    resumen = ejecutar()

    assert (resumen.ok, resumen.faltan, resumen.pares) == (True, 0, 3)
    assert resumen.filas_origen >= 1
    evento.assert_called_once()
    assert evento.call_args.args[0] == TIPO_EVENTO
    assert evento.call_args.kwargs["value"] == 0.0


def test_una_fila_sin_reflejar_sale_en_el_evento_y_no_se_repara(
    db: ModuleType, evento: MagicMock
) -> None:
    quien = crear_seguidor("job-hueco@example.test")
    favorito_sin_reflejar(quien, "LIC-JOB-HUECO")

    resumen = ejecutar()

    assert (resumen.ok, resumen.faltan, resumen.usuarios_con_diferencias) == (False, 1, 1)
    assert evento.call_args.kwargs["value"] == 1.0
    detalle = evento.call_args.kwargs["detail"]
    assert json.loads(detalle)["watchlist_items"]["faltan"] == 1
    # `ops_events` se consulta sin ceremonia: no es sitio para identificar a nadie.
    assert quien.user_key not in detalle
    assert "LIC-JOB-HUECO" not in detalle
    with db.connect_read() as c:
        assert c.execute("SELECT COUNT(*) FROM follows").fetchone()[0] == 0


def test_un_favorito_con_otra_visibilidad_cuenta_como_diferencia(
    db: ModuleType, evento: MagicMock
) -> None:
    """La lectura filtra por organización y visibilidad: ahí desaparecería igual."""
    quien = crear_seguidor("job-ambito@example.test")
    sembrar_licitacion("LIC-JOB-AMBITO", "Expediente")
    WatchlistRepository().add_item(
        quien.user_id, "LIC-JOB-AMBITO", quien.organization_id, "private"
    )
    assert ejecutar().ok
    with db.connect() as c:
        c.execute("UPDATE follows SET visibility = 'organization'")
    assert ejecutar().diferencias == 1


@pytest.mark.parametrize(("kind", "diferencias"), [("seguir", 0), ("descartar", 1)])
def test_un_descarte_de_mas_bloquea_y_un_favorito_de_mas_no(
    db: ModuleType, evento: MagicMock, kind: str, diferencias: int
) -> None:
    """El descarte de más escondería una licitación que el usuario ya restauró."""
    quien = crear_seguidor("job-sobra@example.test")
    with db.connect() as c:
        c.execute(
            "INSERT INTO follows (organization_id, user_id, user_key, target_type, "
            " target_id, kind) VALUES (%s, %s, %s, 'licitacion', 'LIC-JOB-SOBRA', %s)",
            (quien.organization_id, quien.user_id, quien.user_key, kind),
        )
    assert ejecutar().diferencias == diferencias


def test_si_la_medicion_falla_el_paso_no_lanza(db: ModuleType, evento: MagicMock) -> None:
    """Sin medición no se registra nada: un cero es la señal de «ya se puede migrar»."""
    with patch("scripts.check_follows_paridad.medir", side_effect=RuntimeError("base caída")):
        assert ejecutar().pares == 0
    evento.assert_not_called()


def test_el_paso_esta_declarado_es_advisory_y_tiene_ejecutor() -> None:
    import scheduler.pipeline_pasos_impl as pasos
    from scheduler.pipeline_runs import CANONICAL_STEPS, STEP_TIER

    assert "follows_paridad" in CANONICAL_STEPS
    assert STEP_TIER["follows_paridad"] == "advisory"
    assert callable(pasos._run_follows_paridad)
