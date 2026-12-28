"""``scripts/medir_cobertura_features.py``: cobertura de las features de procedimiento."""

from __future__ import annotations

from typing import Any

from scripts.medir_cobertura_features import CAMPOS, con_porcentajes, render_markdown
from services.ml.features import FEATURE_COLUMNS
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar


def test_lo_que_mide_son_features_del_modelo() -> None:
    assert set(CAMPOS) <= set(FEATURE_COLUMNS)


def _fila(poblacion: str, n: int, **kw: Any) -> dict[str, Any]:
    ceros = dict.fromkeys(("procedimiento", "tramitacion", "peso_precio_pct"), 0)
    cortes = {"por_fuente": False, "por_anio": False, "fuente": None, "anio": None}
    return {"poblacion": poblacion, "n": n, **cortes, **ceros, **kw}


def test_porcentajes_y_poblacion_vacia() -> None:
    dataset, abierto = con_porcentajes(
        [
            _fila("dataset_baja", 200, procedimiento=150, tramitacion=40),
            _fila("universo_abierto", 0),
        ]
    )
    assert dataset["procedimiento_pct"] == 75.0
    assert dataset["tramitacion_pct"] == 20.0
    assert dataset["peso_precio_pct_pct"] == 0.0
    # Sin filas no hay porcentaje: None, nunca un 0 % inventado.
    assert abierto["procedimiento_pct"] is None


def test_el_veredicto_solo_mira_el_total_del_dataset() -> None:
    filas = con_porcentajes(
        [
            _fila("dataset_baja", 100, procedimiento=50, tramitacion=49, peso_precio_pct=10),
            # Un corte al 100 % no convierte el total en «supera».
            _fila("dataset_baja", 10, por_fuente=True, fuente="placsp", tramitacion=10),
            _fila("universo_abierto", 100, tramitacion=100),
        ]
    )
    informe = render_markdown(filas)
    assert "`procedimiento`: 50.0 % — supera" in informe
    assert "`tramitacion`: 49.0 % — no supera" in informe
    assert "`peso_precio_pct`: 10.0 % — no supera" in informe
    assert "fuente=placsp" in informe


def test_sin_dataset_no_hay_veredicto() -> None:
    assert "sin filas en el dataset de baja" in render_markdown(con_porcentajes([]))


def test_cuenta_el_dataset_y_el_universo_abierto(tmp_db: Any) -> None:
    from db.repositories.ml_dataset import MlDatasetRepository

    for lic_id, procedimiento in (("COB1", "1"), ("COB2", None), ("COB3", "2")):
        sembrar_licitacion(lic_id, "Lic", tipo_contrato="Servicios", procedimiento=procedimiento)
    for lic_id in ("COB1", "COB2"):
        insertar(
            "adjudicaciones",
            licitacion_id=lic_id,
            nombre="E1",
            importe_adjudicado=80_000,
            fecha_adjudicacion="2026-10-01",
            n_ofertas_recibidas=3,
            fecha_extraccion="2026-10-02",
        )

    filas = MlDatasetRepository().cobertura_features_pendientes()

    def corte(**grupo: Any) -> dict[str, tuple[int, int]]:
        """``{población: (filas, con procedimiento)}`` de un corte."""
        return {
            f["poblacion"]: (f["n"], f["procedimiento"])
            for f in filas
            if {c: f[c] for c in ("por_fuente", "por_anio", "fuente", "anio")}
            == {"por_fuente": False, "por_anio": False, "fuente": None, "anio": None, **grupo}
        }

    esperado = {"dataset_baja": (2, 1), "universo_abierto": (1, 1)}
    assert corte() == esperado
    assert corte(por_fuente=True, fuente="placsp") == esperado
    assert corte(por_anio=True, anio="2026") == esperado
