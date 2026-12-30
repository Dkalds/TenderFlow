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

pytestmark = pytest.mark.usefixtures("tmp_db")

_ids = count()


def _sembrar(
    fuente: str,
    actual: int,
    anterior: int,
    *,
    ccaa: str = "Madrid",
    dias_atras: tuple[int, int] = (45, 690),
) -> None:
    """``dias_atras``: por defecto, en los dos extremos: la fuente cubre los dos años."""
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
            for dias, n in zip(dias_atras, (actual, anterior), strict=True)
            for _ in range(n)
        ]
    )


def _tendencias(**filtros: str) -> TrendsResult:
    return get_trends(TrendsFilters.model_validate(filtros))


@pytest.mark.parametrize(
    ("fuente", "actual", "anterior", "dias_atras"),
    [
        ("ted", 20, 0, (45, 690)),
        # Las agregadas tenían 231 filas del año anterior y 3.329 del último.
        ("placsp_agregadas", 14, 1, (45, 690)),
        ("galicia_rss", 1, 10, (45, 690)),
        # A ritmo constante, 12 frente a 7 no llega a doblarse: es solo recogida.
        ("ted", 12, 7, (45, 500)),
        ("ted", 7, 12, (200, 690)),
    ],
    ids=[
        "sin_ano_anterior",
        "unas_filas_sueltas_del_anterior",
        "dejo_de_llegar",
        "arranco_a_mitad_de_ano",
        "se_paro_a_mitad_de_ano",
    ],
)
def test_una_fuente_que_no_cubre_los_dos_anos_no_cuenta(
    fuente: str, actual: int, anterior: int, dias_atras: tuple[int, int]
) -> None:
    _sembrar("pscp", 6, 4)
    _sembrar(fuente, actual, anterior, dias_atras=dias_atras)

    resultado = _tendencias()

    assert resultado.variacion_licitaciones == pytest.approx(50.0)
    assert resultado.variacion_importe == pytest.approx(50.0)
    assert resultado.fuentes_comparadas == ["pscp"]


def test_los_lotes_mensuales_son_de_su_fuente() -> None:
    """El año anterior vive en ``bulk_*`` y lo reciente en ``placsp``: es la misma."""
    _sembrar("bulk_202501", 0, 2)
    _sembrar("bulk_202502", 0, 2)
    _sembrar("placsp", 5, 0)
    _sembrar("pscp_bulk_202501", 0, 4)
    _sembrar("pscp", 4, 0)

    resultado = _tendencias()

    assert resultado.fuentes_comparadas == ["placsp", "pscp"]
    assert resultado.variacion_licitaciones == pytest.approx(12.5)


def test_el_filtro_no_cambia_que_fuentes_se_comparan() -> None:
    """Con pocas filas en el ámbito la proporción salta sin que la fuente sea nueva."""
    _sembrar("pscp", 10, 10)
    _sembrar("pscp", 3, 1, ccaa="Galicia")
    # Comparable, pero sin nada en Galicia: la pantalla no la nombra.
    _sembrar("placsp", 5, 5)

    hace_tres_anos = (datetime.now(UTC) - timedelta(days=1095)).date().isoformat()
    resultado = _tendencias(ccaa="Galicia", fecha_desde=hace_tres_anos)

    assert resultado.fuentes_comparadas == ["pscp"]
    assert resultado.variacion_licitaciones == pytest.approx(200.0)


def test_sin_ninguna_fuente_comparable_no_hay_variacion() -> None:
    _sembrar("ted", 5, 0)

    resultado = _tendencias()

    assert resultado.variacion_licitaciones is None
    assert resultado.variacion_importe is None
    assert resultado.fuentes_comparadas == []
