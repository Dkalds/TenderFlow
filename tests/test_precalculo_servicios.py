"""Lo que ``kpi_precompute`` deja hecho para las consolas da lo mismo que en vivo.

Cubre las piezas de ``services/precalculo.py``: «Verdad del dato», «Calidad»,
frescura de fuentes y calibración de la baja. Para cada una, tres cosas: leída
del snapshot es igual que calculada, con el snapshot no se vuelve a calcular, y
sin él —o caducado, o con otra forma— se calcula.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import TypeAdapter

from services import source_health, verdad_dominio
from services.analytics import quality
from services.ml import calibration
from services.precalculo import Precalculo, filas_precalculadas

PIEZAS = (
    verdad_dominio.VERDAD,
    *quality.PRECALCULOS_CALIDAD,
    source_health.LATENCIA,
    calibration.CALIBRACION_BAJA,
)


@pytest.fixture
def corpus(tmp_db):
    """Tres expedientes con huecos distintos y una adjudicación."""
    db_mod, _ = tmp_db
    hoy = datetime.now(UTC)
    with db_mod.connect() as c:
        for i, (cpv, importe, tramitacion) in enumerate(
            [("48000000", 1000.0, "01"), ("", None, "1"), ("72000000", 500.5, None)]
        ):
            publicada = (hoy - timedelta(days=5 + 40 * i)).date().isoformat()
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, fuente, organo_contratacion, "
                "cpv, importe, tramitacion, fecha_publicacion, fecha_extraccion, "
                "fecha_actualizacion_fuente) VALUES (%s, %s, 'placsp', 'Órgano', %s, %s, %s, "
                "%s, %s, %s)",
                (
                    f"PRE-{i}",
                    f"Expediente {i}",
                    cpv,
                    importe,
                    tramitacion,
                    publicada,
                    hoy.isoformat(),
                    (hoy - timedelta(hours=3 + 20 * i)).isoformat(),
                ),
            )
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
            "fecha_extraccion) VALUES ('PRE-0', 'Empresa', 900, %s)",
            (hoy.isoformat(),),
        )
    return db_mod


def _precalcular(antiguedad: timedelta = timedelta()) -> None:
    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()
    if antiguedad:
        from db.database import connect

        with connect() as c:
            c.execute(
                "UPDATE kpi_snapshots SET computed_at = %s",
                ((datetime.now(UTC) - antiguedad).isoformat(),),
            )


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
    _precalcular()

    leido = pieza.leer()

    assert leido is not None
    assert leido[1] == en_vivo


def test_las_pantallas_dan_lo_mismo_sin_recalcular(corpus, monkeypatch) -> None:
    def _pantallas():
        frescura = source_health.get_source_freshness().model_dump(exclude={"generated_at"})
        return (
            quality.get_quality(),
            verdad_dominio.medir_bd_precalculado()[1],
            frescura,
            calibration.calibracion_baja_dto(),
        )

    en_vivo = _pantallas()
    _precalcular()
    _prohibir_calculo(monkeypatch)

    assert _pantallas() == en_vivo


def test_caducado_se_calcula(corpus) -> None:
    _precalcular(antiguedad=timedelta(hours=13))

    assert verdad_dominio.VERDAD.leer() is None
    medido_en, medidas = verdad_dominio.medir_bd_precalculado()
    assert medido_en is None
    assert list(medidas) == [clave for clave, _ in verdad_dominio.SECCIONES_BD]


def test_los_seguimientos_huerfanos_se_miden_siempre_en_vivo(corpus, monkeypatch) -> None:
    """Los borra un usuario: no pueden esperar a la próxima ingesta."""
    _precalcular()
    huerfanos = [("follows_huerfanos", lambda: {"total": 7})]
    monkeypatch.setattr(
        verdad_dominio,
        "SECCIONES_BD",
        (*verdad_dominio._SECCIONES_DE_INGESTA, *huerfanos),
    )

    medido_en, medidas = verdad_dominio.medir_bd_precalculado()

    assert medido_en is not None
    assert medidas["follows_huerfanos"] == {"total": 7}


def test_una_seccion_que_fallo_no_se_queda_fijada(monkeypatch) -> None:
    def _explota():
        raise RuntimeError("tiempo agotado")

    monkeypatch.setattr(
        verdad_dominio, "_SECCIONES_DE_INGESTA", (("ute", lambda: {"n": 1}), ("baja", _explota))
    )

    assert verdad_dominio._medir_lo_ingerido() == {"ute": {"n": 1}}


def test_la_tendencia_no_usa_la_ventana_de_otro_mes(monkeypatch) -> None:
    """Lo calculado el 31 a las 23 h no vale el día 1: la ventana ya es otra."""
    guardada = ("2026-08-31T23:00:00+00:00", [])
    pedidas: list[str] = []

    class _Repo:
        def quality_completitud_mensual(self, *, desde_iso: str):
            pedidas.append(desde_iso)
            return []

    monkeypatch.setattr(Precalculo, "leer", lambda self: guardada)
    monkeypatch.setattr(quality, "_repo", _Repo())

    quality._tendencia_completitud(datetime(2026, 8, 31, 23, 30, tzinfo=UTC))
    assert pedidas == []
    quality._tendencia_completitud(datetime(2026, 9, 1, 0, 30, tzinfo=UTC))
    assert pedidas == ["2025-10-01"]


def test_una_pieza_que_falla_no_impide_las_demas() -> None:
    def _explota() -> int:
        raise RuntimeError("tiempo agotado")

    numero = TypeAdapter(int)
    filas = filas_precalculadas(
        (Precalculo("mala", numero, _explota), Precalculo("buena", numero, lambda: 3))
    )

    assert [(f["metrica"], f["valor_text"]) for f in filas] == [("buena", "3")]
