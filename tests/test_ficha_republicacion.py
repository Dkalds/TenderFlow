"""El pliego de una republicación confirmada es el de su canónica.

TED no trae adjuntos: sin esto, la ficha, sus citas y el guion de la oportunidad
abierta sobre el anuncio TED se quedaban sin documentos, con los pliegos de la
canónica ya extraídos.
"""

from __future__ import annotations

import json
from unittest.mock import patch

from db.database import DocumentoReferencia, connect
from db.repositories.dedupe import canonical_for
from db.repositories.documentos import DocumentosRepository
from services.dedupe import expediente_del_pliego
from services.rag.fact_sheet import (
    extract_fact_sheet_on_demand,
    get_fact_sheet,
    run_background_extraction,
)
from services.rag.paginas import get_pagina
from tests.escenarios import sembrar_licitacion

TED = "ted:657574-2026"
PLACSP = "2549/2026"
CITA = "criterio precio tendrá una ponderación del 60 por ciento"
TEXTO = f"El {CITA}."


def _par_ted_placsp(status: str = "confirmed") -> None:
    sembrar_licitacion(PLACSP, "Licencias SAP S/4HANA")
    sembrar_licitacion(TED, "Licencias SAP S/4HANA", fuente="ted")
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, confianza, status, clave_match) "
            "VALUES (%s, %s, 0.9, %s, 'idEvl:test')",
            (TED, PLACSP, status),
        )


def _pliego_extraido() -> int:
    """El PCAP de la canónica, con su texto; devuelve el id del documento."""
    repo = DocumentosRepository()
    pcap = DocumentoReferencia(
        tipo="legal", uri="https://example.test/pcap.pdf", filename="PCAP.pdf"
    )
    repo.upsert_meta(PLACSP, [pcap])
    documento_id = int(repo.list_by_licitacion(PLACSP)[0]["id"])
    repo.mark_extracted(documento_id, texto=TEXTO, sha256="abc", pages=[TEXTO])
    return documento_id


class TestResolucion:
    def test_una_republicacion_confirmada_usa_los_pliegos_de_su_canonica(self, tmp_db):
        _par_ted_placsp()
        assert expediente_del_pliego(TED) == PLACSP
        # La canónica y cualquier otra licitación son su propio pliego.
        assert expediente_del_pliego(PLACSP) == PLACSP
        assert expediente_del_pliego("SIN-DUPLICADO") == "SIN-DUPLICADO"

    def test_un_par_pending_no_sustituye_el_pliego(self, tmp_db):
        """Puede ser otro contrato: enseñar sus requisitos sería peor que nada."""
        _par_ted_placsp("pending")
        assert expediente_del_pliego(TED) == TED
        # El aviso del Detalle sigue viendo el par.
        assert canonical_for(TED) == PLACSP
        assert canonical_for(TED, solo_confirmadas=True) is None


class TestFicha:
    def test_extraer_desde_el_anuncio_ted_extrae_la_de_la_canonica(self, tmp_db):
        _par_ted_placsp()
        criterio = {
            "name": "Precio",
            "description": "Criterio económico",
            "weight_pct": 60,
            "criterion_type": "price",
            "confidence": 0.95,
            "evidence": [{"documento_id": _pliego_extraido(), "page_number": 1, "quote": CITA}],
        }
        with patch(
            "services.rag.fact_sheet.stream_llm_response",
            return_value=iter([json.dumps({"award_criteria": [criterio]})]),
        ):
            record = extract_fact_sheet_on_demand(TED, model="gpt-6-luna")

        assert (record.licitacion_id, record.status) == (PLACSP, "extracted")
        leida = get_fact_sheet(TED)
        assert leida is not None and leida.facts is not None
        assert leida.licitacion_id == PLACSP
        assert [c.name for c in leida.facts.award_criteria] == ["Precio"]

    def test_el_fallo_sin_paginas_queda_donde_se_va_a_leer(self, tmp_db):
        """El `failed` en la fila del anuncio TED no lo leería nadie: el polling
        vería «Aún no hay ficha» para siempre en vez del motivo."""
        _par_ted_placsp()

        run_background_extraction(TED, model="gpt-6-luna")  # nunca lanza

        ficha = get_fact_sheet(TED)
        assert ficha is not None
        assert (ficha.licitacion_id, ficha.status) == (PLACSP, "failed")
        assert ficha.error_detail


def test_la_pagina_y_los_documentos_se_sirven_desde_el_anuncio_ted(client, auth):
    _par_ted_placsp()
    pagina = get_pagina(TED, _pliego_extraido(), 1)
    assert pagina is not None
    assert CITA in pagina.texto

    r = client.get(f"/api/v1/licitaciones/{TED}/documentos", headers=auth)
    assert r.status_code == 200
    assert r.json()["id_externo"] == TED
    assert [d["filename"] for d in r.json()["items"]] == ["PCAP.pdf"]
