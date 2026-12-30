"""``scripts/sample_golden_candidates.py --desde``: muestrear desde un export.

El export se lee como lo leería la BD (vacíos como ausencia, sinónimos de columna), y su
``ml_proba`` sustituye a puntuar con un modelo local.
"""

from __future__ import annotations

import csv
import json
from unittest.mock import MagicMock

import pytest

from scripts import sample_golden_candidates as sgc
from services.ml.sap_classifier import SAPClassifier


@pytest.fixture
def ruta(tmp_path):
    return tmp_path / "export.csv"


def _fila(i: int, **extra: object) -> dict[str, object]:
    return {
        "id_externo": f"exp-{i}",
        "titulo": f"Servicio de mantenimiento {i}",
        "descripcion": "",
        "cpv": "50000000",
        "importe": "1000.5" if i % 2 else "",
        "organo_contratacion": f"Órgano {i}",
        **extra,
    }


def _csv(ruta, filas):
    with ruta.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(filas[0] if filas else _fila(0)))
        w.writeheader()
        w.writerows(filas)


@pytest.fixture
def puntuar(monkeypatch):
    doble = MagicMock(side_effect=lambda candidatos: [None] * len(candidatos))
    monkeypatch.setattr(sgc, "_puntuar", doble)
    return doble


def test_lee_el_csv_normalizando_vacios_e_importe(ruta):
    """Y descarta las filas sin id o sin título."""
    _csv(ruta, [_fila(1), _fila(2), _fila(3, titulo=""), _fila(4, id_externo="")])

    filas = sgc._leer_export(ruta, pool=10)
    assert [f["id_externo"] for f in filas] == ["exp-1", "exp-2"]
    assert filas[0]["importe"] == 1000.5
    assert filas[1]["importe"] is None
    assert filas[1]["descripcion"] is None


def test_acepta_un_jsonl_con_los_nombres_del_golden(tmp_path):
    ruta = tmp_path / "export.jsonl"
    ruta.write_text(
        "# comentario\n" + json.dumps({"id": "x", "titulo": "T", "organo": "O", "importe": 5}),
        encoding="utf-8",
    )
    (fila,) = sgc._leer_export(ruta, pool=10)
    assert fila["id_externo"] == "x"
    assert fila["organo_contratacion"] == "O"
    assert fila["importe"] == 5.0


def test_respeta_el_pool(ruta):
    _csv(ruta, [_fila(i) for i in range(10)])
    assert len(sgc._leer_export(ruta, pool=3)) == 3


def test_muestrea_desde_el_export_con_su_ml_proba(ruta, puntuar):
    _csv(ruta, [_fila(i, ml_proba=f"{(i % 10) / 10:.1f}") for i in range(40)])

    salida = sgc.muestrear(n=12, pool=100, seed=1, desde=ruta)
    assert len({f["id"] for f in salida}) == len(salida) == 12
    assert all(f["label"] is None for f in salida)
    assert all(str(f["organo"]).startswith("Órgano") for f in salida)
    assert all("ml_proba=" in f["note"] for f in salida)
    puntuar.assert_not_called()


def test_ml_proba_parcial_se_ignora_y_se_puntua(ruta, puntuar):
    """Mezclar filas con y sin probabilidad desequilibraría los estratos."""
    _csv(ruta, [_fila(1, ml_proba="0.9"), _fila(2, ml_proba="")])

    sgc.muestrear(n=2, pool=10, seed=1, desde=ruta)
    puntuar.assert_called_once()
    assert len(puntuar.call_args.args[0]) == 2


def test_main_escribe_el_fichero_desde_el_export(ruta, tmp_path, puntuar):
    _csv(ruta, [_fila(i, ml_proba="0.5") for i in range(5)])
    out = tmp_path / "cand.jsonl"

    assert sgc.main(["--desde", str(ruta), "--n", "5", "--out", str(out)]) == 0
    lineas = [ln for ln in out.read_text(encoding="utf-8").splitlines() if not ln.startswith("#")]
    assert len(lineas) == 5
    puntuar.assert_not_called()


def test_un_export_vacio_falla_con_codigo_1(ruta, tmp_path):
    _csv(ruta, [])
    assert sgc.main(["--desde", str(ruta), "--out", str(tmp_path / "o.jsonl")]) == 1


@pytest.mark.parametrize("hay_artefacto", [True, False])
def test_puntua_solo_con_el_artefacto_verificado(monkeypatch, tmp_path, hay_artefacto):
    """El que resuelve ``resolve_artifact``, cotejado por sha256: ``load()`` sin ruta caería
    al pkl local. ``_puntuar`` se traga cualquier excepción: las cargas se registran."""
    resuelto = tmp_path / "sap_classifier-abc123.pkl" if hay_artefacto else None
    cargar = MagicMock()
    cargar.return_value.predict_proba.return_value = [(0.2, 0.8)]
    monkeypatch.setattr(SAPClassifier, "resolve_artifact", lambda: resuelto)
    monkeypatch.setattr(SAPClassifier, "load", cargar)

    candidato = {"titulo": "SAP S/4HANA", "descripcion": "", "cpv": "72000000", "importe": 1}
    assert sgc._puntuar([candidato]) == [0.8 if hay_artefacto else None]
    assert [c.args or tuple(c.kwargs.values()) for c in cargar.call_args_list] == (
        [(resuelto,)] if hay_artefacto else []
    )
