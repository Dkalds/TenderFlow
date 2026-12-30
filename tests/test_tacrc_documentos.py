"""El PDF de una resolución TACRC vinculada entra como documento de su licitación."""

from __future__ import annotations

import pytest

from config import settings
from db.repositories.documentos import DocumentosRepository
from scraper.connectors import REGISTERED_SOURCES, tacrc
from scraper.connectors.tacrc import referencia_documento, registrar_documentos, run
from scraper.resilience import breaker_para_host, placsp_breaker
from tests.escenarios import sembrar_licitacion

_PDFS = "https://www.hacienda.gob.es/tacrc"
_INDEX_HTML = f"""
<html><body><table>
  <tr>
    <td><a href="{_PDFS}/resoluciones/año 2026/recurso 99-2026 (res 123) 15-03-2026.pdf">Resolución nº 123/2026</a></td>
    <td>Recurso nº 99/2026 — Expediente: EXP-2026-42 — 15/03/2026 — Estimado.</td>
  </tr>
  <tr>
    <td><a href="{_PDFS}/res_0124_2026.pdf">Resolución nº 124/2026</a></td>
    <td>Recurso nº 101/2026 — Expediente: SIN-LICITACION — 2026-03-16 — Desestimado.</td>
  </tr>
</table></body></html>
"""


@pytest.mark.parametrize(
    ("url", "uri"),
    [
        (
            "/resoluciones/año 2025/recurso 1745-2025 (res 1758).pdf",
            "/resoluciones/a%C3%B1o%202025/recurso%201745-2025%20(res%201758).pdf",
        ),
        (
            "/documentos/resoluci%c3%b3n%20recurso%201028-2022.pdf",
            "/documentos/resoluci%c3%b3n%20recurso%201028-2022.pdf",
        ),
    ],
    ids=["escapa-y-respeta-parentesis", "no-escapa-dos-veces"],
)
def test_la_referencia_es_un_adjunto_additional_con_identidad_estable(url, uri):
    ref = referencia_documento("1758/2025", _PDFS + url)
    assert ref.tipo == "additional"
    assert ref.source_hash == "tacrc-1758-2025"
    assert ref.filename == "Resolución TACRC 1758/2025.pdf"
    assert ref.uri == _PDFS + uri


def test_registrar_documentos_escribe_todas_las_licitaciones_en_un_lote(monkeypatch):
    """Una escritura por pasada, no una por licitación; la que falla no cuenta."""
    filas = [
        {"licitacion_id": lic, "numero_resolucion": f"{n}/2026", "url_pdf": f"https://x.es/{n}.pdf"}
        for n, lic in enumerate("AAB", start=1)
    ]
    lotes: list[dict[str, list[object]]] = []

    class _Repo:
        """Sin ``upsert_meta``: una escritura por licitación reventaría."""

        def upsert_meta_batch(self, docs, *, origen=None) -> dict[str, Exception]:
            assert origen == "tacrc"
            lotes.append(docs)
            return {"B": RuntimeError("roto")}

    monkeypatch.setattr(
        "db.resoluciones.resoluciones_vinculadas_sin_documento", lambda *_a, **_k: filas
    )
    monkeypatch.setattr("db.repositories.documentos.DocumentosRepository", _Repo)

    assert registrar_documentos() == 2  # las dos de A; la de B falló
    (lote,) = lotes
    assert {lic: len(refs) for lic, refs in lote.items()} == {"A": 2, "B": 1}


def test_el_host_de_los_pdfs_esta_en_la_allowlist_y_en_el_inventario():
    fuente = next(f for f in REGISTERED_SOURCES if f.source_id == "tacrc")
    assert "www.hacienda.gob.es" in fuente.dominios_documentos
    assert "www.hacienda.gob.es" in settings.DOCUMENT_ALLOWED_HOSTS.split(",")
    # Su propio circuito: cinco fallos de Hacienda no paran PLACSP.
    assert breaker_para_host("www.hacienda.gob.es") is not placsp_breaker


@pytest.fixture()
def db(tmp_db, monkeypatch):
    sembrar_licitacion("EXP-2026-42", "Contrato recurrido")
    monkeypatch.setattr(tacrc, "fetch_index", lambda url=None, session=None: _INDEX_HTML)
    return tmp_db[0]


def test_run_da_de_alta_solo_el_pdf_de_la_vinculada_y_una_sola_vez(db):
    stats = run(f"{_PDFS}/indice")
    assert stats["vinculadas"] == 1
    assert stats["documentos"] == 1

    (doc,) = DocumentosRepository().list_by_licitacion("EXP-2026-42")
    assert doc["tipo"] == "additional"
    assert doc["status"] == "pending"
    assert doc["uri"].startswith(f"{_PDFS}/resoluciones/a%C3%B1o%202026/")

    # Segunda pasada: nada nuevo que dar de alta, ni una fila de más.
    assert run(f"{_PDFS}/indice")["documentos"] == 0
    assert registrar_documentos() == 0
    with db.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM documentos").fetchone()[0] == 1


def test_un_fallo_al_registrar_documentos_no_tumba_la_pasada(db, monkeypatch):
    def _rompe(**_kwargs):
        raise RuntimeError("bd caída")

    monkeypatch.setattr(tacrc, "registrar_documentos", _rompe)
    stats = run(f"{_PDFS}/indice")
    assert (stats["errores"], stats["documentos"], stats["nuevas"]) == (0, 0, 2)
