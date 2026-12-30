"""Limpieza del ruido de float4 en ``licitaciones_history`` (sin BD).

El SQL se prueba contra Postgres en ``tests/test_ruido_importe_pg.py``.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.historial_ruido import CandidatoRuido, _numero
from scripts import limpiar_ruido_importe_historial as script


@pytest.mark.parametrize(
    ("antes", "despues", "esperado"),
    [
        pytest.param(12345.67, 12345.669921875, True, id="redondeo-float4"),
        pytest.param(1_000_004.0, 1_000_000.0, True, id="seis-cifras-al-leer"),
        pytest.param(1_000_000.0, 1_000_000.0, True, id="iguales-en-bits"),
        pytest.param(0.0, 0.0, True, id="cero"),
        pytest.param(1_000_000.0, 1_000_100.0, False, id="cambio-real-0.01pct"),
        pytest.param(100.0, 200.0, False, id="cambio-real"),
        pytest.param(None, 100.0, False, id="sin-antes"),
        pytest.param(100.0, None, False, id="sin-despues"),
        pytest.param(None, None, False, id="sin-ninguno"),
    ],
)
def test_es_ruido(antes: float | None, despues: float | None, esperado: bool) -> None:
    assert script.es_ruido(antes, despues) is esperado


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (None, None),
        ("null", None),
        ("12345.67", 12345.67),
        (" 1e+06", 1_000_000.0),
        ('"12.5"', 12.5),
        ("1234...(truncado)", None),
        (12345.669921875, 12345.669921875),
        (7, 7.0),
    ],
)
def test_numero_lee_el_importe_del_snapshot(valor: Any, esperado: float | None) -> None:
    assert _numero(valor) == esperado


def _candidato(history_id: int, antes: float | None, despues: float | None) -> CandidatoRuido:
    return CandidatoRuido(
        history_id=history_id, id_externo=f"x{history_id}", antes=antes, despues=despues
    )


_LOTE = [
    _candidato(10, 12345.67, 12345.669921875),  # ruido
    _candidato(11, 100.0, 200.0),  # cambio real
    _candidato(12, None, 5.0),  # snapshot truncado
    _candidato(13, 1_000_004.0, 1_000_000.0),  # ruido
]
_RESPALDO = {
    "licitaciones_history": [{"id": 10, "snapshot_json": '{"importe": 12345.67}'}],
    "contrato_eventos": [{"id": 7, "history_id": 10, "campo": "importe"}],
}


def _borrar_y_respaldar(_ids: list[int], respaldar: Any) -> tuple[int, int]:
    """Como el de db/: entrega lo borrado a `respaldar` dentro de la transacción."""
    respaldar(_RESPALDO)
    return 1, 2


def _correr(
    tmp_path: Path, *extra: str, borrar: Any = _borrar_y_respaldar
) -> tuple[MagicMock, MagicMock]:
    argumentos = ["--csv", str(tmp_path / "ruido.csv"), "--desde-id", "5", *extra]
    with (
        patch.object(script, "candidatos_ruido_importe", side_effect=[_LOTE, []]) as candidatos,
        patch.object(script, "borrar_ruido_importe", side_effect=borrar) as borrado,
        patch.object(script, "configure_logging"),
    ):
        assert script.main(argumentos) == 0
    return candidatos, borrado


def _volcadas(tmp_path: Path) -> list[str]:
    with (tmp_path / "ruido.csv").open(encoding="utf-8") as f:
        return [fila[0] for fila in csv.reader(f)]


def test_sin_aplicar_no_borra_y_vuelca_el_plan(tmp_path: Path) -> None:
    candidatos, borrado = _correr(tmp_path)

    borrado.assert_not_called()
    assert not (tmp_path / "ruido.respaldo.jsonl").exists()
    assert _volcadas(tmp_path) == ["history_id", "10", "13"]
    # El segundo lote empieza tras el último id del primero.
    assert [c.args for c in candidatos.call_args_list] == [(5, 1000), (13, 1000)]


def test_aplicar_borra_solo_el_ruido_y_respalda_las_filas_enteras(tmp_path: Path) -> None:
    _, borrado = _correr(tmp_path, "--aplicar")

    borrado.assert_called_once()
    assert borrado.call_args.args[0] == [10, 13]
    assert _volcadas(tmp_path) == ["history_id", "10", "13"]
    lineas = (tmp_path / "ruido.respaldo.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(linea) for linea in lineas] == [
        {"tabla": tabla, "fila": fila} for tabla, filas in _RESPALDO.items() for fila in filas
    ]


def test_si_el_respaldo_falla_el_borrado_no_sigue(tmp_path: Path) -> None:
    """El respaldo va antes del commit: un fallo al escribirlo aborta (y revierte) el lote."""

    def _disco_lleno(ids: list[int], respaldar: Any) -> tuple[int, int]:
        with patch("builtins.open", side_effect=OSError("disco lleno")):
            return _borrar_y_respaldar(ids, respaldar)

    with pytest.raises(OSError, match="disco lleno"):
        _correr(tmp_path, "--aplicar", borrar=_disco_lleno)
