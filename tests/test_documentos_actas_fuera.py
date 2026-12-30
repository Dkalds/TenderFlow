"""Las actas de la mesa (``tipo='acta'``) no entran en el pipeline de pliegos.

El acta queda como referencia ``pending``: no se descarga, ni entra en chunks,
RAG, ficha o señal tecnológica, ni infla los recuentos. Quien la necesita la
pide por su tipo. El filtro es SQL: solo Postgres dice qué filas deja pasar.
"""

from __future__ import annotations

import pytest

from db.database import DocumentoReferencia
from db.repositories.documentos import TIPO_ACTA, DocumentosRepository
from db.repositories.tecnologia_pliego import TecnologiaPliegoRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from tests.escenarios import sembrar_licitacion

EXP = "EXP-ACTA"


@pytest.fixture
def repo(tmp_db) -> DocumentosRepository:
    return DocumentosRepository()


def _sembrar(
    repo: DocumentosRepository, licitacion_id: str = EXP, *, extraidos: tuple[str, ...] = ()
) -> dict[str, int]:
    """Un expediente con un pliego y un acta; los ``extraidos``, con dos páginas.

    Devuelve ``{tipo: documento_id}``.
    """
    sembrar_licitacion(licitacion_id, f"Contrato {licitacion_id}")
    repo.upsert_meta(
        licitacion_id,
        [
            DocumentoReferencia(
                tipo=tipo,
                uri=f"https://x.example/{licitacion_id}/{tipo}.pdf",
                source_hash=f"{licitacion_id}-{tipo}",
            )
            for tipo in ("legal", TIPO_ACTA)
        ],
    )
    # Este listado no filtra: la ficha puede mostrar el acta como documento.
    ids = {str(fila["tipo"]): int(fila["id"]) for fila in repo.list_by_licitacion(licitacion_id)}
    assert set(ids) == {"legal", TIPO_ACTA}
    for tipo in extraidos:
        repo.mark_extracted(
            ids[tipo],
            texto=f"texto del {tipo}",
            sha256=f"hash-{tipo}",
            pages=[f"página 1 del {tipo}", f"página 2 del {tipo}"],
        )
    return ids


def test_un_acta_pendiente_no_se_descarga_ni_cuenta(repo):
    assert repo.status_counts()["actas"] == 0
    ids = _sembrar(repo)

    assert [fila["id"] for fila in repo.list_pendientes()] == [ids["legal"]]
    (sin_formato,) = [f for f in repo.formato_counts() if f["content_type"] is None]
    assert sin_formato["pendientes"] == 1
    counts = repo.status_counts()
    assert (counts["pending"], counts["total"], counts["actas"]) == (1, 1, 1)


def test_un_acta_extraida_no_se_trocea(repo):
    _sembrar(repo, "EXP-SOLO-ACTA", extraidos=(TIPO_ACTA,))
    ids = _sembrar(repo, extraidos=("legal", TIPO_ACTA))

    assert [fila["id"] for fila in repo.list_extracted_without_chunks()] == [ids["legal"]]


def test_las_paginas_y_los_textos_son_del_pliego_salvo_que_se_pida_el_acta(repo):
    ids = _sembrar(repo, extraidos=("legal", TIPO_ACTA))

    def paginas(**filtro) -> list[tuple[str, int, int]]:
        filas = repo.list_pages_by_licitacion(EXP, **filtro)
        return [(f["tipo"], f["documento_id"], f["page_number"]) for f in filas]

    assert paginas() == [("legal", ids["legal"], n) for n in (1, 2)]
    assert paginas(tipos=frozenset({TIPO_ACTA})) == [(TIPO_ACTA, ids[TIPO_ACTA], n) for n in (1, 2)]
    assert [fila["id"] for fila in repo.list_textos_by_licitacion(EXP)] == [ids["legal"]]


def test_un_acta_troceada_tampoco_llega_al_rag(repo):
    """Ni por la búsqueda por vector, con y sin versión, ni por su caída al listado."""
    ids = _sembrar(repo, extraidos=("legal", TIPO_ACTA))
    vector = [0.1] * 384
    for documento_id in ids.values():
        repo.replace_chunks(documento_id, ["un chunk"])
        repo.guardar_vectores(documento_id, [vector], embedding_version="v-test")

    for filas in (
        repo.list_chunks_by_licitacion(EXP),
        repo.search_chunks_by_embedding(EXP, vector),
        repo.search_chunks_by_embedding(EXP, vector, embedding_version="v-test"),
    ):
        assert [fila["documento_id"] for fila in filas] == [ids["legal"]]


def test_un_expediente_con_solo_paginas_de_acta_no_es_candidato_a_senal_ni_a_ficha(repo):
    _sembrar(repo, "EXP-SOLO-ACTA", extraidos=(TIPO_ACTA,))
    _sembrar(repo, extraidos=(TIPO_ACTA, "legal"))
    senales, fichas = TecnologiaPliegoRepository(), TenderFactSheetsRepository()

    assert senales.list_licitaciones_pending_signal(signal_version="v-test") == [EXP]
    assert fichas.list_pending_licitaciones(extraction_version="v-test") == [EXP]
    (candidata,) = fichas.list_candidatas_golden()
    assert candidata["licitacion_id"] == EXP
    # Dos páginas del pliego; las dos del acta del mismo expediente no suman.
    assert (candidata["documentos"], candidata["paginas"]) == (1, 2)
