"""Eval del Investigador con consultas de preventa sobre anuncios reales.

``test_eval_investigador.py`` aísla cada dificultad con un corpus escrito para
ella. Este mide lo contrario: 145 anuncios publicados de verdad (título, órgano,
lugar, estado e importe leídos de producción el 2026-12-26, repartidos por
familia CPV para no elegirlos por las palabras que luego se buscan) y 59
consultas como las que haría un equipo de preventa. Conserva lo que hace difícil
el corpus: títulos en catalán, el mismo expediente por dos fuentes, provincias
vacías y comunidades mal puestas (la EMT de Madrid consta en Galicia).

Límites: los juicios de relevancia los escribió quien preparó el set, leyendo
los títulos; el título va recortado a 150-170 caracteres y sin descripción ni
pliego, así que lo que solo dicen estos no se mide aquí. shortcut: juicios
propios, sustituirlos por los del equipo de preventa cuando haya una sesión para
recogerlos.

Las fechas del fixture son días respecto a hoy (``publicada``, ``cierra``): con
fechas fijas, «en plazo» dejaría de casar nada al cabo de un mes.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

from tests.eval.test_eval_rag import _publicar, _reciprocal_rank

_FIXTURE = Path(__file__).parent / "fixtures" / "eval_preventa.json"
TOP_K = 10

# ``(MRR, recall@10)`` medidos el 2026-12-26 en Postgres 16 local. «Antes» es
# master (``cc5d05b``) con el mismo set:
#
#   categoría     antes           ahora
#   producto      0.939  0.955    0.939  0.955
#   necesidad     1.000  0.865    1.000  0.865   ← «firewall» no casa «firewalls»
#   organo        0.844  0.958    1.000  1.000   ← el órgano también se busca
#   lugar         1.000  0.833    1.000  0.833   ← comunidad mal puesta en origen
#   plazo         0.750  0.875    0.875  0.875   ← «en plazo» mira la fecha límite
#   importe       0.750  0.875    0.875  1.000   ← «un millón de euros»
#   catalan       0.833  0.722    0.833  0.722   ← «programari», «fiscalització»
#   parafrasis    0.571  0.383    0.571  0.383   ← sinónimos y siglas
#   global        0.866  0.821    0.904  0.835
#
# Un suelo es lo medido: si baja, se mira qué consulta cayó antes de tocarlo.
SUELOS = {
    "producto": (0.93, 0.95),
    "necesidad": (1.0, 0.86),
    "organo": (1.0, 1.0),
    "lugar": (1.0, 0.83),
    "plazo": (0.87, 0.87),
    "importe": (0.87, 1.0),
    "catalan": (0.83, 0.72),
    "parafrasis": (0.57, 0.38),
    "global": (0.90, 0.83),
}


def _cargar() -> dict[str, Any]:
    datos: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    return datos


def _dia(desplazamiento: int | None) -> str | None:
    if desplazamiento is None:
        return None
    return (date.today() + timedelta(days=desplazamiento)).isoformat()


def _sembrar(licitaciones: list[dict[str, Any]]) -> None:
    from db.upsert import Licitacion, upsert_licitaciones

    upsert_licitaciones(
        [
            Licitacion(
                id_externo=lic["id_externo"],
                titulo=lic["titulo"],
                organo_contratacion=lic["organo_contratacion"],
                ccaa=lic["ccaa"],
                provincia=lic["provincia"],
                estado=lic["estado"],
                importe=lic["importe"],
                fecha_publicacion=_dia(lic["publicada"]),
                fecha_limite=_dia(lic["cierra"]),
            )
            for lic in licitaciones
        ]
    )


def _medir(datos: dict[str, Any]) -> tuple[dict[str, tuple[float, float]], list[str]]:
    """``({categoría: (MRR, recall@10)}, consultas que no salen perfectas)``."""
    from services.licitaciones import search_for_ask

    por_categoria: dict[str, list[tuple[float, float]]] = defaultdict(list)
    fallos: list[str] = []
    titulos = {lic["id_externo"]: lic["titulo"][:60] for lic in datos["licitaciones"]}
    for consulta in datos["consultas"]:
        esperados = set(consulta["esperados"])
        ids = [doc["id_externo"] for doc in search_for_ask(consulta["q"], TOP_K)]
        rr = _reciprocal_rank(ids, esperados)
        recall = len(esperados & set(ids)) / len(esperados)
        for grupo in (consulta["categoria"], "global"):
            por_categoria[grupo].append((rr, recall))
        if rr < 1.0 or recall < 1.0:
            faltan = [titulos[i] for i in sorted(esperados - set(ids))]
            primero = titulos[ids[0]] if ids else "nada"
            fallos.append(
                f"[{consulta['categoria']}] {consulta['q']!r}: rr={rr:.2f} recall={recall:.2f}; "
                f"primero «{primero}»; faltan {faltan}"
            )
    medias = {
        cat: (sum(rr for rr, _ in v) / len(v), sum(rec for _, rec in v) / len(v))
        for cat, v in sorted(por_categoria.items())
    }
    return medias, fallos


def test_los_juicios_apuntan_a_anuncios_del_corpus() -> None:
    datos = _cargar()
    ids = [lic["id_externo"] for lic in datos["licitaciones"]]
    assert len(ids) == len(set(ids))
    consultas = [c["q"] for c in datos["consultas"]]
    assert len(consultas) == len(set(consultas))
    assert len(consultas) >= 50
    for consulta in datos["consultas"]:
        assert consulta["esperados"], consulta
        assert set(consulta["esperados"]) <= set(ids), consulta


def test_consultas_de_preventa(tmp_db: tuple[ModuleType, Path]) -> None:
    datos = _cargar()
    _sembrar(datos["licitaciones"])

    medias, fallos = _medir(datos)

    _publicar(
        "\neval_preventa:\n"
        + "\n".join(f"  {cat:<11} MRR={m:.3f}  recall@10={r:.3f}" for cat, (m, r) in medias.items())
    )
    for fallo in fallos:
        print(f"    - {fallo}")

    assert set(medias) == set(SUELOS)
    for categoria, (mrr_min, recall_min) in SUELOS.items():
        mrr, recall = medias[categoria]
        assert mrr >= mrr_min and recall >= recall_min, (
            f"{categoria}: MRR {mrr:.3f} (suelo {mrr_min}), recall {recall:.3f} "
            f"(suelo {recall_min}); fallos: {fallos}"
        )
