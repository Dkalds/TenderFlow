"""Eval determinista de recuperación para RAG: ¿el documento correcto entra al contexto?

Sin LLM real ni red. Cada licitación del golden set (``fixtures/eval_rag.jsonl``)
lleva un nombre en clave inventado («Fénix», «Nébula»…) en el título y en la
pregunta, y se siembra junto a «ruido» con vocabulario que se solapa.

Este set ya no discrimina (cualquier motor lo acierta): el ranking por tipo de
consulta lo mide ``test_eval_investigador.py``. Se conserva como red de que el
paso de la recuperación al contexto de ``/ask`` no se rompe.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from unittest.mock import patch

_FIXTURE = Path(__file__).parent / "fixtures" / "eval_rag.jsonl"

HIT_RATE_MIN = 0.85
TOP_K = 5

# Ratchet de ``search_for_ask``. Medido 2026-10-17 en Postgres 16 local, tres
# corridas idénticas: hit_rate@5 = 1.000 · MRR = 1.000. El umbral es lo medido
# menos un margen de una pregunta: si una de las 15 baja del primer puesto al
# segundo, el MRR queda en 0.967 y pasa. Dos, o una que caiga más abajo, ya son
# una regresión de ranking que hay que mirar, no un umbral que bajar.
MRR_MIN = 0.95

# (título, descripción, cpv): sin vocabulario que se solape con el golden set
# (SAP, ERP, cloud, IA...) cualquier recuperador acertaría por defecto.
_RUIDO = [
    (
        "Soporte SAP genérico para organismo público",
        "Servicio de soporte y mantenimiento SAP estándar sin proyecto asociado.",
        "72267100",
    ),
    (
        "Consultoría de transformación digital genérica",
        "Consultoría de transformación digital sin denominación de proyecto específica.",
        "72224000",
    ),
    (
        "Licencias Microsoft 365 para oficinas centrales",
        "Renovación estándar de licencias Microsoft 365 sin proyecto asociado.",
        "48219000",
    ),
    (
        "Servicios de inteligencia artificial genéricos",
        "Consultoría de inteligencia artificial de propósito general.",
        "73300000",
    ),
]


def _load_golden_set() -> list[dict[str, Any]]:
    lineas = [raw.strip() for raw in _FIXTURE.read_text(encoding="utf-8").splitlines()]
    return [json.loads(linea) for linea in lineas if linea and not linea.startswith("#")]


def _seed(entries: list[dict[str, Any]]) -> None:
    from db.database import connect

    ruido = [
        {
            "id_externo": f"NOISE-{i}",
            "titulo": titulo,
            "descripcion": descripcion,
            "organo": f"Organismo genérico {i}",
            "cpv": cpv,
        }
        for i, (titulo, descripcion, cpv) in enumerate(_RUIDO, start=1)
    ]
    with connect() as c:
        for lic in [e["licitacion"] for e in entries] + ruido:
            c.execute(
                "INSERT INTO licitaciones "
                "(id_externo, titulo, descripcion, organo_contratacion, cpv, "
                " fuente, fecha_extraccion) VALUES (%(id_externo)s, %(titulo)s, "
                "%(descripcion)s, %(organo)s, %(cpv)s, 'placsp', CURRENT_TIMESTAMP)",
                lic,
            )


def _publicar(texto: str) -> None:
    """Imprime ``texto`` y, en GitHub Actions, lo añade al resumen del job.

    El ``print`` solo no llega a CI: pytest captura la salida de los tests que
    pasan. Un fallo al escribir el resumen no puede tumbar el eval.
    """
    print(texto)
    destino = os.environ.get("GITHUB_STEP_SUMMARY")
    if not destino:
        return
    try:
        with open(destino, "a", encoding="utf-8") as resumen:
            resumen.write(f"```\n{texto.strip()}\n```\n")
    except OSError:
        pass


def _reciprocal_rank(result_ids: list[str], expected_ids: set[str]) -> float:
    for i, rid in enumerate(result_ids, start=1):
        if rid in expected_ids:
            return 1.0 / i
    return 0.0


def test_publicar_llega_al_resumen_del_job(tmp_path, monkeypatch):
    resumen = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(resumen))
    _publicar("\neval_rag: MRR=0.700")
    assert "eval_rag: MRR=0.700" in resumen.read_text(encoding="utf-8")


def test_publicar_fuera_de_actions_solo_imprime(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    _publicar("eval_rag: MRR=0.700")
    assert "MRR=0.700" in capsys.readouterr().out


def test_retrieval_hit_rate_and_mrr_meet_ratchet(tmp_db):
    from services.licitaciones import search_for_ask

    entries = _load_golden_set()
    assert len(entries) >= 15, "el golden set solo puede crecer"
    _seed(entries)

    rangos: list[float] = []
    fallos: list[str] = []
    for entry in entries:
        ids = [d["id_externo"] for d in search_for_ask(entry["question"], TOP_K)]
        rangos.append(_reciprocal_rank(ids, set(entry["expected_ids"])))
        if not rangos[-1]:
            fallos.append(f"{entry['question']!r} -> {entry['expected_ids']}, obtuvo {ids}")
    hit_rate = 1 - len(fallos) / len(entries)
    mrr = sum(rangos) / len(entries)

    _publicar(f"\neval_rag: hit_rate@{TOP_K}={hit_rate:.3f} MRR={mrr:.3f} (n={len(entries)})")

    assert hit_rate >= HIT_RATE_MIN, (
        f"hit_rate@{TOP_K} {hit_rate:.3f} < {HIT_RATE_MIN} — el contexto recuperado "
        f"para /ask se rompió. Fallos: {fallos}"
    )
    assert mrr >= MRR_MIN, f"MRR {mrr:.3f} < {MRR_MIN} — el ranking de retrieval empeoró."


def test_ask_endpoint_context_includes_expected_licitacion(tmp_db, client):
    """El contexto que llega al generador de /ask (doblado) incluye la licitación correcta."""
    from tests.claves import clave_de_prueba

    # Un subconjunto: el test de arriba ya cubre el set completo.
    entries = _load_golden_set()
    _seed(entries)
    client.headers.update({"X-API-Key": clave_de_prueba("eval-rag-key", scopes="ask:read")})
    contextos: list[set[str]] = []

    def _fake_stream(question, docs, model, keywords, **_kwargs):
        contextos.append({d["id_externo"] for d in docs})
        yield "respuesta simulada"

    for entry in entries[:5]:
        with patch("llm.client.stream_llm_response", _fake_stream):
            resp = client.post("/api/v1/ask", json={"question": entry["question"]})
        assert resp.status_code == 200
        assert set(entry["expected_ids"]) & contextos[-1], (
            f"contexto de /ask para {entry['question']!r} no incluyó "
            f"{entry['expected_ids']} (obtuvo {contextos[-1]})"
        )
    assert len(contextos) == 5
