"""Gate de calidad del matching del dedupe sobre el golden set etiquetado a mano.

``test_dedup_guardrail.py`` verifica que las queries filtren duplicados; esto, que el
matching acierte. El fixture trae pares cross-fuente ``duplicate``/``distinct`` (RFC
2026-06-30) y se mide:

- **precision (confirmed)**: el gate. Un falso positivo confirmado borra una licitación
  real del análisis de competencia.
- **recall (cualquier marca)**: solo informativo, sale con ``pytest -s``.

Baseline sobre 59 pares: precision 0.900 (36 TP, 4 FP conocidos), recall 0.857 (36/42).
Es el peor caso: un par sin importe ni plazo en el fixture los lleva iguales, así que lo
único que separa a los ``distinct`` es la clave. Los que traen los suyos prueban además la
regla que confirma. ``PRECISION_MIN`` es un ratchet: solo puede subir.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from services.dedupe import detect_duplicates
from services.dedupe_revision import resolver_cola
from tests.dedupe_comun import marcas, sembrar

_FIXTURE = Path(__file__).parent / "fixtures" / "dedupe_golden.jsonl"

PRECISION_MIN = 0.90
# Si el harness se rompe y no marca nada, la precision sería 0/0.
MIN_CONFIRMED_EXPECTED = 20


def test_dedupe_golden_precision_gate(db: Any) -> None:
    pares = [
        json.loads(linea)
        for linea in _FIXTURE.read_text(encoding="utf-8").splitlines()
        if linea.strip() and not linea.lstrip().startswith("#")
    ]
    assert len(pares) >= 50, "el golden set solo puede crecer"
    sembrar(
        *(
            {
                "id_externo": lado["id"],
                "organo_contratacion": lado.get("organo"),
                "cpv": lado.get("cpv"),
                "fecha_publicacion": lado.get("fecha_pub"),
                "fuente": lado["fuente"],
                "fecha_extraccion": lado.get("extraccion"),
                "titulo": f"Contrato con el expediente {lado['id']}",
                # Sin estos campos en el fixture, importe y plazo quedan iguales en los
                # dos lados y el título distinto: el peor caso para la precisión.
                **{k: lado[k] for k in ("titulo", "importe", "fecha_limite") if k in lado},
            }
            for par in pares
            for lado in (par["a"], par["b"])
        )
    )

    for fuente in sorted({par["b"]["fuente"] for par in pares}):
        detect_duplicates(fuente=fuente)
    # El detector propone y la revisión decide: se mide lo que queda confirmado.
    resolver_cola(presupuesto_s=60)

    status = {frozenset((lic, marca[0])): marca[1] for lic, marca in marcas().items()}
    par_de = {frozenset((par["a"]["id"], par["b"]["id"])): par for par in pares}
    assert status.keys() <= par_de.keys(), "colisión de expedientes entre pares del fixture"

    confirmados = [par_de[ids] for ids, estado in status.items() if estado == "confirmed"]
    falsos = [par.get("case", "?") for par in confirmados if par["label"] != "duplicate"]
    aciertos = len(confirmados) - len(falsos)
    assert aciertos >= MIN_CONFIRMED_EXPECTED, "¿harness roto o golden set recortado?"

    duplicados = {ids for ids, par in par_de.items() if par["label"] == "duplicate"}
    sin_marcar = [par_de[ids].get("case", "?") for ids in duplicados - status.keys()]
    precision = aciertos / len(confirmados)
    print(
        f"\ndedupe golden: precision_confirmed={precision:.3f} FP={falsos} "
        f"recall_any={1 - len(sin_marcar) / len(duplicados):.3f} FN={sin_marcar}"
    )

    assert precision >= PRECISION_MIN, (
        f"precision del dedupe {precision:.3f} < {PRECISION_MIN}. FP: {falsos}. Revisá el "
        "cambio de matching/normalización antes que el umbral (RFC dedupe)."
    )
