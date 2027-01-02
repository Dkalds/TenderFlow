"""Lo que ``kpi_precompute`` deja hecho para las consolas da lo mismo que en vivo.

Para cada pieza de ``services/precalculo.py``, tres cosas: leída del snapshot es igual que
calculada, con el snapshot no se vuelve a calcular, y sin él —o caducado— se calcula.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from pydantic import TypeAdapter

from scheduler.kpi_precompute import run_kpi_precompute
from services import source_health, verdad_dominio
from services.analytics import quality
from services.ml import calibration
from services.precalculo import Precalculo, filas_precalculadas
from tests.analitica_comun import dia, iso
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar

PIEZAS = (
    verdad_dominio.VERDAD,
    *quality.PRECALCULOS_CALIDAD,
    source_health.LATENCIA,
    calibration.CALIBRACION_BAJA,
)


@pytest.fixture
def corpus(tmp_db):
    """Tres expedientes con huecos distintos y una adjudicación."""
    for i, (cpv, importe, tramitacion) in enumerate(
        [("48000000", 1000.0, "01"), ("", None, "1"), ("72000000", 500.5, None)]
    ):
        sembrar_licitacion(
            f"PRE-{i}",
            f"Expediente {i}",
            cpv=cpv,
            importe=importe,
            tramitacion=tramitacion,
            estado=None,
            fecha_limite=None,
            fecha_publicacion=dia(-5 - 40 * i),
            fecha_extraccion=iso(),
            fecha_actualizacion_fuente=iso(-(3 + 20 * i) / 24),
        )
    insertar(
        "adjudicaciones",
        licitacion_id="PRE-0",
        nombre="Empresa",
        importe_adjudicado=900,
        fecha_extraccion=iso(),
    )
    return tmp_db[0]


def _explota(*_a: object, **_kw: object) -> int:
    raise RuntimeError("tiempo agotado")


def _prohibir_calculo(monkeypatch) -> None:
    def _no(*_a, **_kw):
        raise AssertionError("se recalculó algo que estaba en el snapshot")

    monkeypatch.setattr("db.domain_truth_audit.fecha_limite_gap_by_source", _no)
    monkeypatch.setattr("db.domain_truth_audit.fechas_no_iso", _no)
    for metodo in ("quality_completitud", "codigos_codelist", "quality_completitud_mensual"):
        monkeypatch.setattr(type(quality._repo), metodo, _no)
    monkeypatch.setattr("db.repositories.adjudicaciones.completitud_por_fuente", _no)
    monkeypatch.setattr(source_health.SourceHealthRepository, "latency_summary", _no)
    monkeypatch.setattr(calibration.MlDatasetRepository, "calibracion_baja", _no)


@pytest.mark.parametrize("pieza", PIEZAS, ids=lambda p: p.metrica)
def test_leido_es_igual_que_calculado(corpus, pieza) -> None:
    en_vivo = pieza.calcular()
    run_kpi_precompute()

    leido = pieza.leer()

    assert leido is not None
    assert leido[1] == en_vivo


def test_las_pantallas_dan_lo_mismo_sin_recalcular(corpus, monkeypatch) -> None:
    def _pantallas():
        return (
            quality.get_quality(),
            verdad_dominio.medir_bd_precalculado()[1],
            source_health.get_source_freshness().model_dump(exclude={"generated_at"}),
            calibration.calibracion_baja_dto(),
        )

    en_vivo = _pantallas()
    run_kpi_precompute()
    _prohibir_calculo(monkeypatch)

    assert _pantallas() == en_vivo


def test_caducado_se_calcula(corpus) -> None:
    run_kpi_precompute()
    with corpus.connect() as c:
        c.execute("UPDATE kpi_snapshots SET computed_at = %s", (iso(-13 / 24),))

    assert verdad_dominio.VERDAD.leer() is None
    medido_en, medidas = verdad_dominio.medir_bd_precalculado()
    assert medido_en is None
    assert list(medidas) == [clave for clave, _ in verdad_dominio.SECCIONES_BD]


def test_los_seguimientos_huerfanos_se_miden_siempre_en_vivo(corpus, monkeypatch) -> None:
    """Los borra un usuario: no pueden esperar a la próxima ingesta."""
    run_kpi_precompute()
    huerfanos = ("follows_huerfanos", lambda: {"total": 7})
    monkeypatch.setattr(
        verdad_dominio, "SECCIONES_BD", (*verdad_dominio._SECCIONES_DE_INGESTA, huerfanos)
    )

    medido_en, medidas = verdad_dominio.medir_bd_precalculado()

    assert medido_en is not None
    assert medidas["follows_huerfanos"] == {"total": 7}


def test_una_seccion_que_fallo_no_se_queda_fijada(monkeypatch) -> None:
    monkeypatch.setattr(
        verdad_dominio, "_SECCIONES_DE_INGESTA", (("ute", lambda: {"n": 1}), ("baja", _explota))
    )

    assert verdad_dominio._medir_lo_ingerido() == {"ute": {"n": 1}}


def test_la_tendencia_no_usa_la_ventana_de_otro_mes(monkeypatch) -> None:
    """Lo calculado el 31 a las 23 h no vale el día 1: la ventana ya es otra."""
    pedidas: list[str] = []

    class _Repo:
        def quality_completitud_mensual(self, *, desde_iso: str):
            pedidas.append(desde_iso)
            return []

    monkeypatch.setattr(Precalculo, "leer", lambda self: ("2026-08-31T23:00:00+00:00", []))
    monkeypatch.setattr(quality, "_repo", _Repo())

    quality._tendencia_completitud(datetime(2026, 8, 31, 23, 30, tzinfo=UTC))
    assert pedidas == []
    quality._tendencia_completitud(datetime(2026, 9, 1, 0, 30, tzinfo=UTC))
    assert pedidas == ["2025-10-01"]


def test_una_pieza_que_falla_no_impide_las_demas(monkeypatch: pytest.MonkeyPatch) -> None:
    registro = MagicMock()
    monkeypatch.setattr("services.precalculo.log", registro)
    numero = TypeAdapter(int)
    filas = filas_precalculadas(
        (Precalculo("mala", numero, _explota), Precalculo("buena", numero, lambda: 3))
    )

    assert [(f["metrica"], f["valor_text"]) for f in filas] == [("buena", "3")]
    # De las dos queda cuánto tardaron: el log es lo único que dice dónde se va el paso.
    medidas = [c.kwargs for c in registro.info.call_args_list if c.args == ("precalculo_medido",)]
    assert [m["metrica"] for m in medidas] == ["mala", "buena"]
    assert all(m["elapsed_ms"] >= 0 for m in medidas)
