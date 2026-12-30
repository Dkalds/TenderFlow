"""¿La búsqueda por significado completa la lista, o la empeora?

Corre las consultas juzgadas de ``test_eval_investigador.py`` dos veces, con el texto
solo y con la fusión, y deja las cifras en ``SEMANTICA_RESULTADO``. Con ellas
``.github/workflows/busqueda-semantica.yml`` decide cada semana si la flag
``busqueda_semantica`` sigue encendida (``scheduler/jobs/cambios_solos.py``).

Las de ``test_eval_preventa.py`` no entran: su corpus no tiene pliegos y la fusión
solo mira fragmentos de pliego, así que saldrían iguales.

Necesita el modelo ONNX de la API en ``EMBEDDINGS_ONNX_DIR``; sin él se salta, y con
él pero sin que la fusión sirva nada, falla: eso no es una medición.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from config import settings
from tests.eval.test_eval_investigador import TOP_K, _cargar, _sembrar
from tests.eval.test_eval_rag import _publicar, _reciprocal_rank


def _vectorizar() -> None:
    """Como en producción: solo quedan los vectores de los pliegos en juego."""
    from db.database import connect_read
    from db.repositories.documentos import DocumentosRepository
    from services.embeddings import encode_texts

    repo = DocumentosRepository()
    with connect_read() as c:
        ids = [int(f[0]) for f in c.execute("SELECT id FROM documentos ORDER BY id").fetchall()]
    for documento_id in ids:
        vectores = encode_texts(repo.textos_de_chunks(documento_id))
        repo.guardar_vectores(documento_id, vectores.tolist(), embedding_version="eval")
    repo.retirar_vectores_fuera_de_juego()


def _medir(consultas: list[dict[str, Any]], *, semantica: bool) -> dict[str, float]:
    """MRR y recall medios, y en cuántas consultas respondió la fusión."""
    from services.investigador.busqueda import SEMANTICA_SERVIDA, buscar, preparar

    rr = recall = servidas = 0.0
    for consulta in consultas:
        esperados = set(consulta["esperados"])
        interpretada, ambito = preparar(consulta["q"])
        resultado = buscar(interpretada, ambito, TOP_K, semantica=semantica)
        ids = [str(hit["id_externo"]) for hit in resultado.hits]
        rr += _reciprocal_rank(ids, esperados)
        recall += len(esperados & set(ids)) / len(esperados)
        servidas += resultado.semantica == SEMANTICA_SERVIDA
    n = len(consultas)
    return {"mrr": rr / n, "recall": recall / n, "servidas": servidas}


@pytest.mark.skipif(not settings.EMBEDDINGS_ONNX_DIR, reason="sin modelo en EMBEDDINGS_ONNX_DIR")
def test_medir_con_y_sin_significado(tmp_db: tuple[ModuleType, Path]) -> None:
    datos = _cargar()
    _sembrar(datos["licitaciones"])
    _vectorizar()

    texto = _medir(datos["consultas"], semantica=False)
    significado = _medir(datos["consultas"], semantica=True)

    _publicar(
        f"\neval_semantica ({len(datos['consultas'])} consultas):\n  {texto=}\n  {significado=}"
    )
    assert significado["servidas"] > 0, "la fusión no respondió ninguna consulta"
    if destino := os.environ.get("SEMANTICA_RESULTADO"):
        Path(destino).write_text(
            json.dumps({"texto": texto, "significado": significado}), encoding="utf-8"
        )
