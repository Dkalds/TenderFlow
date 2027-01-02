"""``scheduler/aggregates_precompute.py`` y su paso bloqueante del pipeline."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest

import scheduler.aggregates_precompute as ap
from scheduler import pipeline_cierre
from scheduler.pipeline_pasos import STEP_ERROR, STEP_OK, pasos_bloqueantes_fallidos

_PRECALCULO = "scheduler.aggregates_precompute.run_aggregates_precompute"


@pytest.fixture()
def piezas() -> Iterator[MagicMock]:
    """Las cuatro piezas del precálculo y el evento, como hijos de un solo doble."""
    dobles = MagicMock()
    dobles.canonicas.return_value = 5
    dobles.empresas.return_value = 7
    dobles.tasas.return_value = 40
    dobles.relanzamientos.return_value = 3
    with (
        patch.object(ap, "refrescar_vista_canonicas", dobles.canonicas),
        patch("db.repositories.empresas.refrescar_agregados_empresas", dobles.empresas),
        patch.object(ap, "_recalcular_tasas_anulacion", dobles.tasas),
        patch("services.relanzamientos.recalcular_relanzamientos", dobles.relanzamientos),
        patch.object(ap, "record_event", dobles.evento),
    ):
        yield dobles


def test_el_refresco_deja_rastro_en_ops_events(tmp_db):
    """Es la única señal persistente que llega de Actions al healthcheck."""
    with patch.object(ap, "record_event") as record:
        result = ap.run_aggregates_precompute()

    assert result["status"] == "ok"
    assert result["n_canonicas"] is not None
    record.assert_called_once()
    assert record.call_args.args[0] == "mv_canonicas_refresh"
    assert record.call_args.kwargs["value"] == float(result["n_canonicas"])


def test_ya_no_recalcula_agregados_sin_lector(piezas):
    """``mat_clusters`` y ``mat_top_empresas_ccaa`` no tenían lector."""
    result = ap.run_aggregates_precompute()

    assert result["status"] == "ok"
    assert result["n_empresas_agregados"] == 7
    assert "n_clusters" not in result
    assert "n_empresas" not in result


def test_un_refresco_caido_es_error_sin_evento_y_las_tasas_corren_igual(piezas):
    """Un evento tras un fallo mentiría sobre la frescura de la vista."""
    piezas.canonicas.side_effect = RuntimeError("vista bloqueada")

    result = ap.run_aggregates_precompute()

    assert (result["status"], result["error"]) == ("error", "canonicas")
    assert result["n_canonicas"] is None
    piezas.evento.assert_not_called()
    piezas.tasas.assert_called_once()
    assert result["n_tasas_anulacion"] == 40
    assert result["n_relanzamientos"] == 3


@pytest.mark.parametrize(
    ("pieza", "nombre"),
    [("empresas", "empresas_agregados"), ("relanzamientos", "relanzamientos")],
)
def test_una_pieza_secundaria_caida_es_partial(piezas, pieza, nombre):
    """El orden de /empresas y los relanzamientos quedan como en la pasada anterior."""
    getattr(piezas, pieza).side_effect = RuntimeError("lock")

    result = ap.run_aggregates_precompute()

    assert (result["status"], result["error"]) == ("partial", nombre)
    assert result["n_canonicas"] == 5


# ── El paso bloqueante no puede salir verde con un precálculo roto ──────────


@pytest.mark.parametrize("status", ["error", "partial"])
def test_el_paso_lanza_si_el_precalculo_no_sale_ok(status):
    import scheduler.pipeline_pasos_impl as impl

    with (
        patch(_PRECALCULO, return_value={"status": status, "error": "canonicas"}),
        pytest.raises(RuntimeError, match=status),
    ):
        impl._run_aggregates_precompute()


def test_un_precalculo_roto_deja_el_paso_en_error_y_la_pasada_roja():
    with (
        patch.object(pipeline_cierre, "CANONICAL_STEPS", ["aggregates_precompute"]),
        patch(_PRECALCULO, return_value={"status": "error", "error": "canonicas"}),
        patch.object(pipeline_cierre, "_notify_step_failure") as aviso,
        patch.object(pipeline_cierre, "_cerrar_avisos_de_pasos_recuperados"),
    ):
        resultados = pipeline_cierre._run_post_ingestion_steps()

    assert resultados == {"aggregates_precompute": STEP_ERROR}
    aviso.assert_called_once()
    assert pasos_bloqueantes_fallidos(resultados) == ["aggregates_precompute"]


def test_un_precalculo_ok_deja_el_paso_ok():
    with patch(_PRECALCULO, return_value={"status": "ok", "n_canonicas": 5}):
        assert pipeline_cierre.ejecutar_paso("aggregates_precompute") == STEP_OK
