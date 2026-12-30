"""S3.2 — ¿prioriza bien el Radar? ``calcular_radar_quality`` sobre filas de ``metric_rows``.

Que la consulta traiga la banda se prueba con base en ``tests/test_s3_lotes_api.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from services.pursuits_metricas import RADAR_QUALITY_MINIMO, calcular_radar_quality

_ESTADO = {"won": "won", "lost": "lost", "cancelled": "withdrawn", "pending": "submitted"}


def _filas(banda: str | None, outcome: str, dias: range) -> list[dict[str, Any]]:
    """Una fila por día de junio, tal como las devuelve ``metric_rows``."""
    return [
        {
            "status": _ESTADO[outcome],
            "outcome": outcome,
            "awarded_amount_eur": 100_000 if outcome == "won" else None,
            "identified_at": f"2026-06-{dia:02d}T09:00:00+00:00",
            "decision_at": f"2026-06-{dia:02d}T12:00:00+00:00",
            "submitted_at": f"2026-06-{dia:02d}T15:00:00+00:00",
            "closed_at": None if outcome == "pending" else f"2026-07-{dia:02d}T15:00:00+00:00",
            "banda_al_abrir": banda,
        }
        for dia in dias
    ]


#: 8 ganadas y 4 perdidas: doce y no diez, que es el umbral, para distinguir
#: «se publica porque llega» de «se publica siempre».
_DOCE = [
    *_filas("Caliente", "won", range(1, 9)),
    *_filas("Caliente", "lost", range(9, 13)),
]


def test_precision_de_la_banda_con_denominador_suficiente() -> None:
    calidad = calcular_radar_quality(_DOCE)

    assert calidad is not None
    # Una banda sin oportunidades no aparece con ceros: no hay nada que decir de ella.
    [caliente] = calidad.bandas
    assert caliente.banda == "Caliente"
    assert (caliente.ganadas, caliente.perdidas, caliente.resueltas) == (8, 4, 12)
    assert caliente.precision == 8 / 12
    assert caliente.suficiente is True
    # El umbral viaja con el dato: el cliente no lo reinventa (ADR-014).
    assert calidad.minimo_por_banda == RADAR_QUALITY_MINIMO
    # Sin periodo pedido, la ventana es la de las filas.
    assert calidad.ventana_origen == "historico_observado"
    assert calidad.ventana_desde == datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    assert calidad.ventana_hasta == datetime(2026, 6, 12, 9, 0, tzinfo=UTC)


def test_por_debajo_del_minimo_no_hay_porcentaje_sino_base() -> None:
    """``None`` y no ``0.0``: un cero diría «el Radar nunca acierta en esa banda»."""
    calidad = calcular_radar_quality(
        [*_filas("Atractiva", "won", range(1, 6)), *_filas("Atractiva", "lost", range(6, 10))]
    )

    assert calidad is not None
    [atractiva] = calidad.bandas
    assert atractiva.precision is None
    assert atractiva.suficiente is False
    # La base sí se publica: es lo que permite decir "9 de 10 necesarias".
    assert (atractiva.ganadas, atractiva.perdidas, atractiva.resueltas) == (5, 4, 9)


def test_las_retiradas_cuentan_para_el_cierre_pero_no_para_la_precision() -> None:
    """Una retirada no dice quién habría ganado, pero sí que dejó de ocupar."""
    retiradas = _filas("Caliente", "cancelled", range(13, 15))
    calidad = calcular_radar_quality(
        [*_DOCE, *retiradas, *_filas("Caliente", "pending", range(15, 17))]
    )

    assert calidad is not None
    [caliente] = calidad.bandas
    assert (caliente.resueltas, caliente.precision) == (12, 8 / 12)
    assert (caliente.abiertas, caliente.cerradas) == (16, 14)
    assert caliente.tasa_cierre == 14 / 16


def test_sin_ninguna_banda_sellada_la_metrica_no_existe() -> None:
    """``None``, no un objeto con ceros: no se midió, no es que salga 0 %."""
    assert calcular_radar_quality(_filas(None, "won", range(1, 13))) is None


def test_la_cobertura_declara_sobre_cuanto_habla() -> None:
    calidad = calcular_radar_quality([*_DOCE, *_filas(None, "won", range(1, 13))])

    assert calidad is not None
    assert (calidad.pursuits_con_banda, calidad.pursuits_total) == (12, 24)
    assert calidad.cobertura_pct == 50.0


def test_una_banda_que_el_scoring_renombre_no_contamina_la_metrica() -> None:
    """Contarla inflaría la cobertura con filas que ninguna banda puede explicar."""
    calidad = calcular_radar_quality([*_DOCE, *_filas("Ardiente", "won", range(1, 2))])

    assert calidad is not None
    assert (calidad.pursuits_con_banda, calidad.pursuits_total) == (12, 13)
    assert [b.banda for b in calidad.bandas] == ["Caliente"]


def test_la_ventana_pedida_manda_sobre_la_observada() -> None:
    desde, hasta = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 9, 1, tzinfo=UTC)

    calidad = calcular_radar_quality(_DOCE, period_from=desde, period_to=hasta)

    assert calidad is not None
    assert calidad.ventana_origen == "periodo_solicitado"
    assert (calidad.ventana_desde, calidad.ventana_hasta) == (desde, hasta)
