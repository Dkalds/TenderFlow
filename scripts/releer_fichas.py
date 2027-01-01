"""Encola la relectura de las fichas abiertas cuyos criterios de adjudicación no cuadran.

Desde el #1150 los criterios se leen en su propia llamada, y solo lo nota una ficha
nueva. Aquí se piden otra vez las que suman menos de 90 puntos o pasan de 100 sin lotes
que lo expliquen. No sube la versión del extractor ni entra en el lote de cada día: las
lee la API, de una en una, por la cola del botón «Extraer ficha», donde el gasto cuenta.

La ficha guardada se queda como está si la lectura falla o es peor
(``services/rag/fact_sheet.py::_rescatar``). Sin ``--aplicar`` solo cuenta y lista,
también el antes y el después de las ya pedidas::

    python -m scripts.releer_fichas                          # cuenta
    python -m scripts.releer_fichas --aplicar --cuantas 10   # encola las 10 que antes cierran

La siguiente tanda sigue donde quedó esta: no repite las leídas ni las que esperan turno.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import datetime

from db.repositories.jobs import JobsRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from services.digest_pliego import encolar_fichas
from services.jobs import TIPO_FICHA_PLIEGO
from services.rag.fact_sheet import pregunta_vigente
from shared.tender_facts import TenderFactSheet, WeightedCriterion

#: Cuando se integró la pasada de criterios (#1150): lo leído después no vuelve.
_DESDE_EL_CAMBIO = datetime.fromisoformat("2027-01-01T01:57:26+00:00")
#: USD nocionales por ficha (docs/COSTES.md §5.1).
_COSTE = 0.0117


def _clase(pesos: Iterable[float | None]) -> str:
    puntos = sum(p or 0.0 for p in pesos)
    if not puntos:
        return "sin pesos"
    return "menos de 90" if puntos < 90 else "más de 100" if puntos > 100.5 else "de 90 a 100"


def _criterios(ficha: Mapping[str, object]) -> list[WeightedCriterion]:
    return TenderFactSheet.model_validate(ficha["facts"] or {}).award_criteria


def _ya_pedidas() -> tuple[set[str], set[str]]:
    """Escribe cómo fue cada relectura; devuelve las que siguen en cola y las que no mejoran."""
    en_cola: set[str] = set()
    sin_remedio: set[str] = set()
    cambios: Counter[str] = Counter()
    for job in reversed(JobsRepository().ultimos(TIPO_FICHA_PLIEGO, limite=5000)):
        payload = json.loads(job["payload_json"])
        if not payload.get("relectura"):
            continue
        lic = payload["licitacion_id"]
        resultado = json.loads(job["resultado_json"] or "{}")
        if job["estado"] in ("pending", "running"):
            en_cola.add(lic)
            cambios["en cola"] += 1
        elif "pesos_antes" in resultado:
            antes, despues = resultado["pesos_antes"], resultado["pesos_despues"]
            if motivo := resultado.get("motivo"):
                if not resultado["repetible"]:
                    sin_remedio.add(lic)
                cambios["falló y se queda la que había"] += 1
                print(f"FALLÓ {lic}: {motivo}")
                continue
            # shortcut: si solo falla la llamada de criterios, la ficha sale igual y no
            # vuelve, mirar `fact_sheet_pasada_dedicada_failed` si muchas no cambian.
            cambios[f"{_clase(antes)} → {_clase(despues)}"] += 1
            print(f"RELEÍDA {lic}: {antes} → {despues}")
        else:
            cambios["sin leer"] += 1
            print(f"SIN LEER {lic}: {job['error_detail'] or 'omitida'}")
    for cambio, n in cambios.most_common():
        print(f"  {n:>4}  {cambio}")
    return en_cola, sin_remedio


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--aplicar", action="store_true", help="las encola; sin él, cuenta")
    parser.add_argument("--cuantas", type=int, default=10, help="como mucho (%(default)s)")
    args = parser.parse_args(argv)

    en_cola, sin_remedio = _ya_pedidas()
    repo = TenderFactSheetsRepository()
    ids = [
        lic
        for lic in repo.list_con_pesos_incompletos(
            extraction_version=pregunta_vigente().version, leidas_antes_de=_DESDE_EL_CAMBIO
        )
        if lic not in en_cola | sin_remedio
    ]
    criterios = {lic: _criterios(ficha) for lic, ficha in repo.get_many(ids).items()}
    print(f"Fichas por releer: {len(ids)}, unos {len(ids) * _COSTE:.2f} USD nocionales.")
    for clase, n in Counter(_clase(c.weight_pct for c in criterios[i]) for i in ids).most_common():
        print(f"  {n:>4}  {clase}")
    tanda = ids[: max(0, args.cuantas)] if args.aplicar else ids
    for lic in tanda:
        pesos = "; ".join(f"{c.weight_pct} {c.name[:60]}" for c in criterios[lic])
        print(f"ANTES {lic}: [{pesos}]")
    if not args.aplicar:
        print("Sin encolar nada. Repetir con --aplicar.")
        return 0
    encolar_fichas(tanda, desde=len(en_cola), relectura=True)
    print(f"Encoladas: {len(tanda)}, una cada 5 minutos.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
