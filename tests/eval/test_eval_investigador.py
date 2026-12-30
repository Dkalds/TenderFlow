"""Eval de recuperación del Investigador por tipo de consulta (lista y ``/ask``).

Mide lo que hace difícil este buscador y ``test_eval_rag.py`` no distingue. El MRR
se publica por **categoría**, para que un cambio de ranking —o encender la búsqueda
por significado, hoy apagada— se lea donde mueve algo; y además cuántas veces el
expediente esperado llega a ``/ask`` **con un fragmento de su pliego**, que es lo
que el asistente puede citar.

shortcut: juicios propios sobre un corpus sembrado, sustituirlos por consultas
reales de preventa juzgadas contra una copia de producción en cuanto haya una
sesión para recogerlas. Hasta entonces, ninguna categoría se da por medida con
menos de dos consultas.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

from tests.eval.test_eval_rag import _publicar, _reciprocal_rank

_FIXTURE = Path(__file__).parent / "fixtures" / "eval_investigador.json"
TOP_K = 5

# Suelos medidos el 2026-11-07 en Postgres 16 local, tres corridas idénticas: si
# una consulta baja de puesto, se mira por qué antes de tocar el número.
#
# Las frecuencias relativas del corpus importan, porque el ranking pondera por
# rareza entre los candidatos: «hospital» sale en más anuncios que «SAP», como en
# producción. En «parafrasis», «cámaras» y «cama» comparten raíz en el diccionario
# español: la lavandería («ropa de cama») sale con «CCTV».
MRR_MIN_GLOBAL = 0.89
MRR_MIN_POR_CATEGORIA = {
    "filtros": 1.0,
    "pliego": 1.0,
    "vigencia": 1.0,  # lo abierto delante a igual coincidencia
    "parcial": 1.0,
    "hablada": 1.0,
    "tilde": 1.0,
    "parafrasis": 0.33,  # solo texto: la línea base del significado
}
PLIEGO_EN_CONTEXTO_MIN = 1.0


def _cargar() -> dict[str, Any]:
    datos: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    return datos


def _sembrar(licitaciones: list[dict[str, Any]]) -> None:
    from db.database import connect
    from db.upsert import Licitacion, upsert_licitaciones

    # «Abiertas» mira la fecha límite, no el estado: lo que el corpus da por
    # abierto cierra dentro de un mes, contado desde hoy para que no venza.
    cierre = (date.today() + timedelta(days=30)).isoformat()
    upsert_licitaciones(
        [
            Licitacion(
                **{k: v for k, v in lic.items() if k != "pliego"},
                fecha_limite=cierre if lic["estado"] == "PUB" else None,
            )
            for lic in licitaciones
        ]
    )
    with connect() as c:
        for lic in licitaciones:
            if not lic.get("pliego"):
                continue
            uri = f"https://example.com/{lic['id_externo']}.pdf"
            documento_id = c.execute(
                "INSERT INTO documentos (licitacion_id, tipo, uri, filename, status, texto) "
                "VALUES (%s, 'legal', %s, 'PCAP.pdf', 'extracted', %s) RETURNING id",
                (lic["id_externo"], uri, "\n".join(lic["pliego"])),
            ).fetchone()[0]
            for i, texto in enumerate(lic["pliego"]):
                c.execute(
                    "INSERT INTO documento_chunks (documento_id, chunk_index, texto, page_number) "
                    "VALUES (%s, %s, %s, %s)",
                    (documento_id, i, texto, i + 1),
                )


def _medir(datos: dict[str, Any]) -> tuple[dict[str, float], float, float, list[str]]:
    """``(MRR por categoría, MRR global, pliego en contexto, fallos)``."""
    from services.licitaciones import search_for_ask

    con_pliego = {lic["id_externo"] for lic in datos["licitaciones"] if lic.get("pliego")}
    por_categoria: dict[str, list[float]] = defaultdict(list)
    con_fragmento: list[bool] = []
    fallos: list[str] = []
    for consulta in datos["consultas"]:
        esperados = set(consulta["esperados"])
        docs = search_for_ask(consulta["q"], TOP_K)
        ids = [d["id_externo"] for d in docs]
        rr = _reciprocal_rank(ids, esperados)
        por_categoria[consulta["categoria"]].append(rr)
        if rr < 1.0:
            fallos.append(f"[{consulta['categoria']}] {consulta['q']!r} -> {ids}")
        for doc in docs:
            if doc["id_externo"] in esperados and doc["id_externo"] in con_pliego:
                con_fragmento.append(bool(doc.get("chunks")))
    mrr = {cat: sum(v) / len(v) for cat, v in sorted(por_categoria.items())}
    todos = [rr for v in por_categoria.values() for rr in v]
    cobertura = sum(con_fragmento) / len(con_fragmento) if con_fragmento else 0.0
    return mrr, sum(todos) / len(todos), cobertura, fallos


def test_el_set_cubre_cada_categoria_con_al_menos_dos_consultas() -> None:
    datos = _cargar()
    ids = {lic["id_externo"] for lic in datos["licitaciones"]}
    por_categoria: dict[str, int] = defaultdict(int)
    for consulta in datos["consultas"]:
        por_categoria[consulta["categoria"]] += 1
        assert set(consulta["esperados"]) <= ids, consulta
    assert set(por_categoria) == set(MRR_MIN_POR_CATEGORIA)
    assert min(por_categoria.values()) >= 2, dict(por_categoria)


def test_mrr_por_categoria_y_pliego_en_contexto(tmp_db: tuple[ModuleType, Path]) -> None:
    datos = _cargar()
    _sembrar(datos["licitaciones"])

    mrr, global_, cobertura, fallos = _medir(datos)

    lineas = [f"  {cat:<12} MRR={valor:.3f}" for cat, valor in mrr.items()]
    _publicar(
        "\neval_investigador:\n"
        + "\n".join(lineas)
        + f"\n  global       MRR={global_:.3f}"
        + f"\n  pliego en contexto de /ask = {cobertura:.3f}"
    )

    assert global_ >= MRR_MIN_GLOBAL, f"MRR global {global_:.3f}; fallos: {fallos}"
    for categoria, suelo in MRR_MIN_POR_CATEGORIA.items():
        assert mrr[categoria] >= suelo, (
            f"MRR de {categoria} {mrr[categoria]:.3f} < {suelo}; fallos: {fallos}"
        )
    assert cobertura >= PLIEGO_EN_CONTEXTO_MIN, (
        f"solo {cobertura:.0%} de los expedientes esperados con pliego llegan a /ask con él"
    )
