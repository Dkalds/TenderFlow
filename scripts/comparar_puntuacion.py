#!/usr/bin/env python3
"""¿Puntúan igual los modelos ya entrenados con las dependencias de este PR? (ADR-047)

Un ``.pkl`` escrito con una versión de scikit-learn puede no abrirse con otra, o
abrirse y predecir otra cosa. Lo corre el job ``puntuacion`` de ``ci.yml`` cuando un
PR cambia el pin de algo que carga modelos:

``cambia BASE PR``       (solo biblioteca estándar) escribe ``cambia=true|false``.
``guardar CARPETA``      con las dependencias de ``master``: entrena cada modelo con
                         datos sintéticos y guarda el artefacto y lo que predice.
``comparar CARPETA``     con las del PR: abre esos artefactos y vuelve a predecir.

shortcut: compara modelos pequeños de las mismas clases, no los que sirven hoy, que
están en almacenamiento privado y este job corre código de un PR sin secretos. Pasar a
los reales si uno de estos cambios pasa la comparación y falla al servir.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from services.ml.features import FilaDataset
    from services.ml.retencion_labels import ParRetencion

_RAIZ = Path(__file__).resolve().parents[1]
if str(_RAIZ) not in sys.path:
    sys.path.insert(0, str(_RAIZ))

#: Los que intervienen al abrir un modelo o puntuar con él: el grupo de
#: ``renovate.json`` (tests/test_unit_workflows_entrega.py los compara).
PAQUETES = frozenset(
    {
        "scikit-learn",
        "numpy",
        "scipy",
        "pandas",
        "joblib",
        "lightgbm",
        "statsmodels",
        "onnxruntime",
        "tokenizers",
    }
)
#: Mayor que el ruido de coma flotante y menor que cualquier decimal que se muestra.
TOLERANCIA = 1e-6
_FILAS = 240

Puntuaciones = dict[str, list[float]]


def pines(texto: str) -> dict[str, str]:
    """Versión de cada paquete de :data:`PAQUETES` en un lockfile."""
    todos = re.findall(r"^([A-Za-z0-9._-]+)==([^\s;\\]+)", texto, re.MULTILINE)
    return {nombre: version for nombre, version in todos if nombre in PAQUETES}


def _texto(i: int) -> str:
    return (
        f"Implantación de SAP S/4HANA, módulo financiero {i % 7}"
        if i % 3 == 0
        else f"Suministro de material de oficina para la sede {i % 7}"
    )


def _entrenar(carpeta: Path) -> None:
    import numpy as np
    import pandas as pd
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.ensemble import HistGradientBoostingClassifier

    from services.ml import baja_model as baja
    from services.ml import retencion_model as retencion
    from services.ml.features import CATEGORICAL_COLUMNS, FEATURE_COLUMNS
    from services.ml.retencion_labels import FEATURE_COLUMNS_RETENCION
    from services.ml.sap_classifier import SAPClassifier
    from services.ml.tech_classifier import TechnologyClassifier

    filas = _filas_baja()
    X, categorias = baja._codificar(filas)
    y, pesos = baja._y_de(filas), np.ones(len(filas))
    mascara = [c in CATEGORICAL_COLUMNS for c in FEATURE_COLUMNS]
    baja.BajaModel(
        {q: baja._fit_quantil(q, X, y, pesos, mascara, baja._HIPER_BASE) for q in baja.QUANTILES},
        categorias,
        {"feature_columns": list(FEATURE_COLUMNS), "prob_sin_baja_util": True},
        baja._fit_sin_baja(X, y, pesos, mascara),
    ).save(carpeta / "baja.pkl")

    pares = _pares_retencion()
    columnas = list(FEATURE_COLUMNS_RETENCION)
    clf = CalibratedClassifierCV(
        HistGradientBoostingClassifier(random_state=42), method="isotonic", cv=3
    ).fit(retencion._matriz(pares, columnas), np.array([p.label for p in pares]))
    retencion.RetencionModel(clf, {"feature_columns": columnas}).save(carpeta / "retencion.pkl")

    tabla = pd.DataFrame(
        {
            "titulo": [_texto(i) for i in range(_FILAS)],
            "descripcion": "",
            "raw_keywords": ["SAP" if i % 3 == 0 else None for i in range(_FILAS)],
            "tecnologia": ["SAP" if i % 3 == 0 else "" for i in range(_FILAS)],
            "cpv": ["72000000" if i % 3 == 0 else "30000000" for i in range(_FILAS)],
            "importe": 250_000.0,
            "fecha_publicacion": pd.date_range("2024-01-01", periods=_FILAS).strftime("%Y-%m-%d"),
        }
    )
    for nombre, clase in (("sap", SAPClassifier), ("tecnologia", TechnologyClassifier)):
        modelo = clase()
        metricas = modelo.train(tabla)
        if "error" in metricas:
            raise SystemExit(f"{nombre} no se entrenó: {metricas['error']}")
        modelo.save(carpeta / f"{nombre}.pkl")


def _filas_baja() -> list[FilaDataset]:
    from services.ml.features import CATEGORICAL_COLUMNS, FEATURE_COLUMNS, FilaDataset

    return [
        FilaDataset(
            licitacion_id=f"lic-{i}",
            fecha=f"2025-{i % 12 + 1:02d}-10",
            features={
                col: f"c{(i + j) % 4}" if col in CATEGORICAL_COLUMNS else float(i * (j + 3) % 17)
                for j, col in enumerate(FEATURE_COLUMNS)
            },
            baja=(i % 11) / 40,
        )
        for i in range(_FILAS)
    ]


def _pares_retencion() -> list[ParRetencion]:
    from services.ml.retencion_labels import FEATURE_COLUMNS_RETENCION, ParRetencion

    return [
        ParRetencion(
            licitacion_id=f"lic-{i}",
            sucesor_id=f"suc-{i}",
            empresa_id=i,
            organo="Órgano sintético",
            fecha_fin="2025-01-01",
            fecha_sucesor="2025-02-01",
            label=int(i * 7 % 10 < 4),
            features={
                col: float(i * (j + 3) % 17) for j, col in enumerate(FEATURE_COLUMNS_RETENCION)
            },
        )
        for i in range(_FILAS)
    ]


def puntuar(carpeta: Path) -> Puntuaciones:
    """Lo que predice cada artefacto de ``carpeta``, leído como lo lee la aplicación."""
    from services.ml.baja_model import BajaModel
    from services.ml.retencion_model import RetencionModel
    from services.ml.sap_classifier import SAPClassifier
    from services.ml.tech_classifier import TechnologyClassifier

    textos = [_texto(i) for i in range(21)] + ["Soporte del ERP corporativo en la nube"]
    baja = BajaModel.load(carpeta / "baja.pkl").predict(_filas_baja())
    retencion = RetencionModel.load(carpeta / "retencion.pkl")
    sap = SAPClassifier.load(carpeta / "sap.pkl")
    tecnologia = TechnologyClassifier.load(carpeta / "tecnologia.pkl")
    puntuaciones = {
        "baja": [v for p in baja for v in (p.p10, p.p50, p.p90, p.prob_sin_baja or 0.0)],
        "retencion": retencion.predict_proba_retencion(_pares_retencion()),
        "sap": [float(p[1]) for p in sap.predict_proba(textos)],
        "tecnologia": [
            float(p["scores"][etiqueta])
            for p in tecnologia.predict_batch([{"text": t} for t in textos])
            for etiqueta in sorted(p["scores"])
        ],
    }
    if directorio := os.environ.get("EMBEDDINGS_ONNX_DIR"):
        from services.embeddings_onnx import CodificadorOnnx

        vectores = CodificadorOnnx.desde_directorio(Path(directorio)).codificar(textos)
        puntuaciones["embeddings"] = [float(v) for v in vectores.ravel()]
    return puntuaciones


def diferencias(antes: Puntuaciones, ahora: Puntuaciones) -> list[str]:
    """Un aviso por cada modelo que no puntúa igual."""
    fallos = []
    for modelo in sorted(antes.keys() | ahora.keys()):
        a, b = antes.get(modelo, []), ahora.get(modelo, [])
        if not a or len(a) != len(b):
            fallos.append(f"{modelo}: {len(a)} puntuaciones antes y {len(b)} ahora")
        # `not <=` y no `>`: un NaN también es una diferencia.
        elif distintas := [
            d for x, y in zip(a, b, strict=True) if not (d := abs(x - y)) <= TOLERANCIA
        ]:
            fallos.append(
                f"{modelo}: cambian {len(distintas)} de {len(a)} puntuaciones, "
                f"hasta {max(distintas):.2g}"
            )
    return fallos


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="orden", required=True)
    cambia = sub.add_parser("cambia")
    cambia.add_argument("base", type=Path)
    cambia.add_argument("pr", type=Path)
    for orden in ("guardar", "comparar"):
        sub.add_parser(orden).add_argument("carpeta", type=Path)
    args = parser.parse_args(argv)

    if args.orden == "cambia":
        base, pr = (pines(f.read_text(encoding="utf-8")) for f in (args.base, args.pr))
        print(f"cambia={str(base != pr).lower()}")
        return 0
    guardadas = args.carpeta / "puntuaciones.json"
    if args.orden == "guardar":
        args.carpeta.mkdir(parents=True, exist_ok=True)
        _entrenar(args.carpeta)
        guardadas.write_text(json.dumps(puntuar(args.carpeta)), encoding="utf-8")
        return 0
    antes = json.loads(guardadas.read_text(encoding="utf-8"))
    fallos = diferencias(antes, puntuar(args.carpeta))
    for fallo in fallos:
        print(f"::error title=Un modelo no puntúa igual::{fallo}")
    if not fallos:
        print(f"Puntúan igual: {', '.join(sorted(antes))}")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
