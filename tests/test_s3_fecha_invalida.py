"""O0.3 — una fecha no ISO no puede abortar el reentrenamiento mensual.

- ``_fecha_dt`` es **estricto** (una fecha inventada mueve un corte temporal), pero
  normaliza antes con ``shared.dates.to_iso_date``: los formatos españoles valen;
- lo que no parsea se **descarta con log**, no aborta, y el descarte se cuenta.
"""

from __future__ import annotations

import pytest

from services.ml.baja_model import (
    _folds_rolling,
    filtrar_fechas_invalidas,
    sanear_fechas_label,
)
from services.ml.features import FilaDataset, _fecha_dt, fecha_valida

# La fila real que tumbó el job: dos dígitos de año, formato no ISO.
FECHA_ROTA = "19-12-10"


def _fila(licitacion_id: str, fecha: str) -> FilaDataset:
    return FilaDataset(
        licitacion_id=licitacion_id,
        fecha=fecha,
        features={"cpv4": "7200", "log_importe": 11.0},
        baja=0.15,
    )


def _filas_validas(n: int) -> list[FilaDataset]:
    """``n`` filas con fechas ISO repartidas por meses consecutivos."""
    return [_fila(f"lic-{i}", f"2025-{((1 + i) % 12) + 1:02d}-15") for i in range(n)]


@pytest.mark.parametrize("fecha", ["2025-03-04", "04/03/2025", "04-03-2025"])
def test_fecha_dt_acepta_iso_y_formatos_espanoles(fecha: str) -> None:
    assert fecha_valida(fecha)
    assert _fecha_dt(fecha).isoformat().startswith("2025-03-04")


def test_fecha_dt_no_inventa_una_fecha() -> None:
    with pytest.raises(ValueError, match=FECHA_ROTA):
        _fecha_dt(FECHA_ROTA)


@pytest.mark.parametrize("fecha", [FECHA_ROTA, None, ""])
def test_fecha_valida_rechaza_lo_que_no_parsea(fecha: str | None) -> None:
    assert not fecha_valida(fecha)


def test_filtrar_descarta_solo_la_fila_rota_y_la_cuenta() -> None:
    filas = _filas_validas(5)

    assert filtrar_fechas_invalidas(filas) == (filas, 0)
    assert filtrar_fechas_invalidas([*filas, _fila("lic-rota", FECHA_ROTA)]) == (filas, 1)


def test_los_folds_exigen_haber_filtrado_antes() -> None:
    """El descarte es un paso **previo** obligatorio: en ``_folds_rolling`` la fecha ya
    tiene que ser una fecha."""
    filas = [*_filas_validas(60), _fila("lic-rota", FECHA_ROTA)]

    with pytest.raises(ValueError, match=FECHA_ROTA):
        _folds_rolling(filas, valid_meses=6, n_folds=3, fechas_label={})

    validas, _descartadas = filtrar_fechas_invalidas(filas)
    folds = _folds_rolling(validas, valid_meses=6, n_folds=3, fechas_label={})
    assert folds  # al menos el split único de respaldo
    assert "lic-rota" not in {f.licitacion_id for tr, va in folds for f in (*tr, *va)}


@pytest.mark.parametrize(
    ("crudo", "conservadas", "invalidas"),
    [
        ({"lic-0": "2025-04-01"}, {"lic-0"}, 0),
        # Sin entrada en el mapa, la fila sobrevive y se cae a su propio ancla.
        (
            {"lic-0": "2025-04-01", "lic-1": FECHA_ROTA, "lic-2": "01/04/2025"},
            {"lic-0", "lic-2"},
            1,
        ),
    ],
    ids=["mapa-limpio", "entrada-rota"],
)
def test_sanear_fechas_label(crudo: dict[str, str], conservadas: set[str], invalidas: int) -> None:
    limpio, n = sanear_fechas_label(crudo)

    assert (set(limpio), n) == (conservadas, invalidas)
    assert limpio["lic-0"] == "2025-04-01"
