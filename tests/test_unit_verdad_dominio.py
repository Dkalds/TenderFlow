"""Resumen tipado de la auditoría de verdad del dato (``services/verdad_dominio.py``).

La consola y el correo del cron no pueden discrepar: una sección sale en ``violacion``
exactamente cuando :func:`evaluar` la denuncia.
"""

from __future__ import annotations

from typing import Any

import pytest

from services.verdad_dominio import (
    MIN_LICITACIONES_PARA_EVALUAR,
    UMBRAL_UTE,
    UMBRALES_FECHA_LIMITE,
    SeccionVerdad,
    evaluar,
    resumir,
)


def _fuente(nombre: str, total: int, sin: int, pct: float) -> dict[str, Any]:
    return {
        "fuente": nombre,
        "total": total,
        "sin_fecha_limite": sin,
        "pct_sin_fecha_limite": pct,
    }


#: Una medición entera dentro de rango, como la devolvería ``medir_bd``.
_EN_RANGO: dict[str, Any] = {
    "fecha_limite": {
        "por_fuente": [_fuente("placsp", 1000, 100, 10.0), _fuente("nueva", 3, 3, 100)]
    },
    "ute": {"pct_filas_afectadas": 0.0, "filas_afectadas": 0, "total_filas": 10},
    "baja": {
        "baja_media_pct_por_adjudicacion": 20.0,
        "baja_media_pct_por_licitacion": 19.5,
        "delta_puntos": 0.5,
    },
    "ml_proba": {
        "umbral": 0.7,
        "puntuadas": 10,
        "por_encima": 2,
        "pct_puntuadas_por_encima": 20.0,
        "fuera_poblacion": {"total": 5, "puntuadas": 0},
    },
    "fechas_imposibles": {"antes_de_1990": 10},
    "importe_tipo": {"desde": "2026-09-06", "sin_tipo": 0},
    "fechas_iso": {"total_no_iso": 0, "por_columna": []},
    "follows_huerfanos": {
        "por_tipo": [{"target_type": "licitacion", "total": 4, "huerfanos": 0}],
        "total_huerfanos": 0,
    },
}


def _por_clave(**cambios: Any) -> dict[str, SeccionVerdad]:
    return {s.clave: s for s in resumir({**_EN_RANGO, **cambios})}


def test_todo_en_rango_es_ok_y_evaluar_no_dice_nada() -> None:
    assert evaluar(_EN_RANGO) == []
    assert [(s.clave, s.estado) for s in resumir(_EN_RANGO)] == [(c, "ok") for c in _EN_RANGO]


def test_una_fuente_con_poco_volumen_se_informa_sin_limite() -> None:
    placsp, nueva = _por_clave()["fecha_limite"].metricas
    assert placsp.limite == UMBRALES_FECHA_LIMITE["placsp"].limite
    assert placsp.detalle == "100 de 1000"
    # 3 de 3 sin plazo es 100 %, pero con menos de MIN no se evalúa.
    assert MIN_LICITACIONES_PARA_EVALUAR > 3
    assert (nueva.valor, nueva.limite, nueva.supera) == (100, None, False)


@pytest.mark.parametrize(
    ("clave", "medida", "prefijo", "detalle"),
    [
        (
            "ute",
            {
                "pct_filas_afectadas": UMBRAL_UTE.limite + 1,
                "filas_afectadas": 9,
                "total_filas": 10,
            },
            "UTE",
            None,
        ),
        (
            "importe_tipo",
            {"desde": "2026-09-06", "sin_tipo": 3},
            "",
            "ingeridas desde 2026-09-06",
        ),
        ("fechas_iso", {"total_no_iso": 2, "por_columna": []}, "", None),
        (
            "follows_huerfanos",
            {
                "por_tipo": [{"target_type": "empresa", "total": 5, "huerfanos": 1}],
                "total_huerfanos": 1,
            },
            "follows:",
            "empresa 1 de 5",
        ),
    ],
)
def test_la_violacion_coincide_con_la_de_evaluar(
    clave: str, medida: dict[str, Any], prefijo: str, detalle: str | None
) -> None:
    secciones = _por_clave(**{clave: medida})

    assert {c for c, s in secciones.items() if s.estado != "ok"} == {clave}
    assert secciones[clave].estado == "violacion"
    metrica = secciones[clave].metricas[0]
    assert metrica.supera is True
    assert detalle is None or metrica.detalle == detalle
    (violacion,) = evaluar({**_EN_RANGO, clave: medida})
    assert violacion.startswith(prefijo)


def test_una_seccion_que_no_pudo_medirse_es_error_y_no_tumba_las_demas() -> None:
    secciones = _por_clave(ute={"error": "statement timeout"}, multi_lote={"disponible": False})

    assert (secciones["ute"].estado, secciones["ute"].error) == ("error", "statement timeout")
    # La (b) es del script (lee ZIP en disco): la consola no la resume.
    assert "multi_lote" not in secciones
    assert secciones["baja"].estado == "ok"


def test_sin_dato_no_hay_metrica() -> None:
    secciones = _por_clave(baja={"delta_puntos": None}, fechas_imposibles={})

    assert secciones["baja"].metricas[0].valor is None
    assert secciones["baja"].estado == "ok"
    assert secciones["fechas_imposibles"].estado == "sin_datos"
