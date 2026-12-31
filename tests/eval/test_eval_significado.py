"""La búsqueda por significado contra el texto solo, por categoría y con pliegos reales.

350 anuncios en plazo leídos de producción el 2026-12-31, elegidos al azar (por el hash
de su id), y hasta seis fragmentos de pliego de cada uno, también al azar y recortados a
lo que lee el modelo. Sin los fragmentos con nombres de persona, firmas, correos o DNI.
Las 136 consultas y lo esperado se fijaron antes de medir ningún orden. La mitad lleva
``reserva`` y ya está gastada: se miró al elegir el orden de
``services.investigador.busqueda.combinar``. Para probar otro hacen falta consultas nuevas.

Medido el 2026-12-31 con las 136 (MRR / recall@10):

- solo texto, 0,746 / 0,714;
- lo parecido delante de lo que casa en parte, como estaba, 0,590 / 0,549;
- lo parecido detrás de todo, como está, 0,750 / 0,730, sin que baje ninguna categoría;
- alternado con lo que casa en parte a partir del cuarto, 0,754 / 0,749, pero pierden un
  expediente «control horario del personal», «suministro de electrodomésticos», «còpies de
  seguretat» y «renovar la centralita», y «necesidad» baja de recall.

Aquí 64 de las 136 llenan la página solo con el texto. En producción, con 135.000
anuncios, la llenaron las 53 que se probaron: ahí lo parecido casi no tiene hueco si no
hay un filtro que acote.

Necesita el modelo ONNX de la API en ``EMBEDDINGS_ONNX_DIR``; sin él se salta. No decide
la flag: eso es de ``test_eval_semantica.py``.

shortcut: juicios propios y seis fragmentos por expediente (en producción, unos 250),
juzgarlo con preventa y volver a medir cuando ``documento_vectores`` tenga filas.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from config import settings
from tests.eval.test_eval_preventa import _dia
from tests.eval.test_eval_rag import _publicar, _reciprocal_rank
from tests.eval.test_eval_semantica import _vectorizar

_FIXTURE = Path(__file__).parent / "fixtures" / "eval_significado.json"
TOP_K = 10

#: ``{categoría: (MRR, recall@10)}``, y las mismas bajo ``global``.
Medias = dict[str, tuple[float, float]]


def _cargar() -> dict[str, Any]:
    datos: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    return datos


def _sembrar(licitaciones: list[dict[str, Any]]) -> None:
    from db.database import connect
    from db.upsert import Licitacion, upsert_licitaciones

    propias = ("publicada", "cierra", "pliego")
    upsert_licitaciones(
        [
            Licitacion(
                **{k: v for k, v in lic.items() if k not in propias},
                fecha_publicacion=_dia(lic["publicada"]),
                fecha_limite=_dia(lic["cierra"]),
            )
            for lic in licitaciones
        ]
    )
    with connect() as c:
        for lic in licitaciones:
            por_tipo: dict[str, list[tuple[int | None, str]]] = defaultdict(list)
            for tipo, pagina, texto in lic["pliego"]:
                por_tipo[tipo].append((pagina, texto))
            for tipo, fragmentos in por_tipo.items():
                documento_id = c.execute(
                    "INSERT INTO documentos (licitacion_id, tipo, uri, filename, status, texto) "
                    "VALUES (%s, %s, %s, 'pliego.pdf', 'extracted', %s) RETURNING id",
                    (
                        lic["id_externo"],
                        tipo,
                        f"https://example.com/{lic['id_externo']}/{tipo}.pdf",
                        "\n".join(texto for _, texto in fragmentos),
                    ),
                ).fetchone()[0]
                for i, (pagina, texto) in enumerate(fragmentos):
                    c.execute(
                        "INSERT INTO documento_chunks "
                        "(documento_id, chunk_index, texto, page_number) VALUES (%s, %s, %s, %s)",
                        (documento_id, i, texto, pagina),
                    )


def _medir(consultas: list[dict[str, Any]], *, semantica: bool) -> Medias:
    from services.investigador.busqueda import SEMANTICA_ERROR, buscar, preparar

    por_categoria: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for consulta in consultas:
        esperados = set(consulta["esperados"])
        interpretada, ambito = preparar(consulta["q"])
        resultado = buscar(interpretada, ambito, TOP_K, semantica=semantica)
        assert resultado.semantica != SEMANTICA_ERROR, consulta["q"]
        ids = [hit["id_externo"] for hit in resultado.hits]
        medida = (
            _reciprocal_rank(ids, esperados),
            len(esperados & set(ids)) / min(len(esperados), TOP_K),
        )
        for grupo in (consulta["categoria"], "global"):
            por_categoria[grupo].append(medida)
    return {
        cat: (sum(rr for rr, _ in v) / len(v), sum(rec for _, rec in v) / len(v))
        for cat, v in por_categoria.items()
    }


def test_los_juicios_apuntan_a_anuncios_del_corpus() -> None:
    datos = _cargar()
    ids = [lic["id_externo"] for lic in datos["licitaciones"]]
    consultas = [c["q"] for c in datos["consultas"]]
    assert len(ids) == len(set(ids))
    assert len(consultas) == len(set(consultas))
    assert all(c["esperados"] and set(c["esperados"]) <= set(ids) for c in datos["consultas"])


@pytest.mark.skipif(not settings.EMBEDDINGS_ONNX_DIR, reason="sin modelo en EMBEDDINGS_ONNX_DIR")
def test_el_significado_no_empeora_ninguna_categoria(tmp_db: tuple[ModuleType, Path]) -> None:
    datos = _cargar()
    _sembrar(datos["licitaciones"])
    _vectorizar()

    peores: list[str] = []
    for parte in (False, True):
        consultas = [c for c in datos["consultas"] if c["reserva"] is parte]
        texto = _medir(consultas, semantica=False)
        significado = _medir(consultas, semantica=True)
        nombre = "reserva" if parte else "ajuste"
        _publicar(
            f"\neval_significado, {nombre} (MRR / recall@10, texto solo → con significado):\n"
            + "\n".join(
                f"  {cat:<11} {texto[cat][0]:.3f} / {texto[cat][1]:.3f} → "
                f"{significado[cat][0]:.3f} / {significado[cat][1]:.3f}"
                for cat in texto
            )
        )
        peores += [
            f"{nombre}, {cat}: {texto[cat]} → {significado[cat]}"
            for cat in texto
            if any(s < t for s, t in zip(significado[cat], texto[cat], strict=True))
        ]
    assert not peores, peores
