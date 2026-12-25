"""La variación interanual compara solo las fuentes que ya se recogían hace un año.

En producción, el 2026-12-22, contarlas todas daba un +30 % de licitaciones y un
+1.002 % de importe: TED y las plataformas agregadas habían entrado por el camino.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from itertools import count

import pytest

from db.upsert import Licitacion, upsert_licitaciones
from services.analytics.trends import TrendsFilters, TrendsResult, get_trends

ACTUAL, ANTERIOR = 100, 500  # días atrás
_ids = count()


def _sembrar(fuente: str, *, actual: int, anterior: int, ccaa: str = "Madrid") -> None:
    ahora = datetime.now(UTC)
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=f"yoy-{next(_ids)}",
                titulo="Contrato TI",
                importe=100.0,
                fecha_publicacion=(ahora - timedelta(days=dias)).isoformat(),
                ccaa=ccaa,
                fuente=fuente,
            )
            for dias, n in ((ACTUAL, actual), (ANTERIOR, anterior))
            for _ in range(n)
        ]
    )


def _tendencias(**filtros: str) -> TrendsResult:
    return get_trends(TrendsFilters.model_validate(filtros))


@pytest.mark.usefixtures("tmp_db")
def test_una_fuente_sin_ano_anterior_no_infla_la_variacion() -> None:
    _sembrar("pscp", actual=6, anterior=4)
    _sembrar("ted", actual=20, anterior=0)

    resultado = _tendencias()

    assert resultado.variacion_licitaciones == pytest.approx(50.0)
    assert resultado.variacion_importe == pytest.approx(50.0)
    assert resultado.fuentes_comparadas == ["pscp"]


@pytest.mark.usefixtures("tmp_db")
def test_unas_filas_sueltas_del_ano_anterior_no_la_hacen_comparable() -> None:
    """Las agregadas tenían 231 filas del año anterior y 3.329 del último."""
    _sembrar("pscp", actual=4, anterior=4)
    _sembrar("placsp_agregadas", actual=14, anterior=1)

    resultado = _tendencias()

    assert resultado.variacion_licitaciones == pytest.approx(0.0)
    assert resultado.fuentes_comparadas == ["pscp"]


@pytest.mark.usefixtures("tmp_db")
def test_una_fuente_que_dejo_de_llegar_tampoco_cuenta_como_caida() -> None:
    _sembrar("pscp", actual=4, anterior=4)
    _sembrar("galicia_rss", actual=1, anterior=10)

    assert _tendencias().variacion_licitaciones == pytest.approx(0.0)


@pytest.mark.usefixtures("tmp_db")
def test_los_lotes_mensuales_son_de_su_fuente() -> None:
    """El año anterior vive en ``bulk_*`` y lo reciente en ``placsp``: es la misma."""
    _sembrar("bulk_202501", actual=0, anterior=2)
    _sembrar("bulk_202502", actual=0, anterior=2)
    _sembrar("placsp", actual=5, anterior=0)
    _sembrar("pscp_bulk_202501", actual=0, anterior=4)
    _sembrar("pscp", actual=4, anterior=0)

    resultado = _tendencias()

    assert resultado.fuentes_comparadas == ["placsp", "pscp"]
    assert resultado.variacion_licitaciones == pytest.approx(12.5)


@pytest.mark.usefixtures("tmp_db")
def test_el_filtro_no_cambia_que_fuentes_se_comparan() -> None:
    """Con pocas filas en el ámbito la proporción salta sin que la fuente sea nueva."""
    _sembrar("pscp", actual=10, anterior=10)
    _sembrar("pscp", actual=3, anterior=1, ccaa="Galicia")

    resultado = _tendencias(ccaa="Galicia")

    assert resultado.fuentes_comparadas == ["pscp"]
    assert resultado.variacion_licitaciones == pytest.approx(200.0)


@pytest.mark.usefixtures("tmp_db")
def test_sin_ninguna_fuente_comparable_no_hay_variacion() -> None:
    _sembrar("ted", actual=5, anterior=0)

    resultado = _tendencias()

    assert resultado.variacion_licitaciones is None
    assert resultado.variacion_importe is None
    assert resultado.fuentes_comparadas == []
