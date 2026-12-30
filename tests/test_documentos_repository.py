"""Tests de db/repositories/documentos.py (plan Pliegos+RAG, F6)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from db.database import DocumentoReferencia
from db.repositories.documentos import PREFIJO_HASH_ANUNCIO_TED, DocumentosRepository


@pytest.fixture()
def repo(tmp_db):
    _db_mod, _ = tmp_db
    return DocumentosRepository()


def _insert_licitacion(
    id_externo: str,
    *,
    tecnologia: str | None = None,
    ml_tecnologias: str | None = None,
    estado: str | None = None,
    tipos_anuncio: str | None = None,
) -> None:
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, fuente, fecha_extraccion, tecnologia, ml_tecnologias, "
            "estado, tipos_anuncio) "
            "VALUES (%s, %s, 'placsp', CURRENT_TIMESTAMP, %s, %s, %s, %s)",
            (
                id_externo,
                f"Contrato {id_externo}",
                tecnologia,
                ml_tecnologias,
                estado,
                tipos_anuncio,
            ),
        )


def _set_tipos_anuncio(id_externo: str, tipos_anuncio: str) -> None:
    from db.database import connect

    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET tipos_anuncio = %s WHERE id_externo = %s",
            (tipos_anuncio, id_externo),
        )


def _set_created_at(documento_id: int, created_at: str) -> None:
    """Fuerza ``created_at`` para tests deterministas de orden (evita depender
    de la resolución del reloj entre dos INSERT sucesivos)."""
    from db.database import connect

    with connect() as c:
        c.execute(
            "UPDATE documentos SET created_at = %s WHERE id = %s",
            (created_at, documento_id),
        )


class TestUpsertMetaBatch:
    """``upsert_meta_batch``: lo que escribe la ingesta, una conexión por flush."""

    def test_escribe_varias_licitaciones_como_upsert_meta(self, repo):
        _insert_licitacion("EXP-B1")
        _insert_licitacion("EXP-B2")

        fallos = repo.upsert_meta_batch(
            {
                "EXP-B1": [DocumentoReferencia(tipo="legal", uri="https://x/b1.pdf")],
                "EXP-B2": [
                    DocumentoReferencia(tipo="legal", uri="https://x/b2.pdf"),
                    DocumentoReferencia(tipo="technical", uri="https://x/b2t.pdf"),
                ],
                "EXP-VACIA": [],
            }
        )

        assert fallos == {}
        por_lic: dict[str, set[str]] = {}
        for doc in repo.list_pendientes():
            por_lic.setdefault(doc["licitacion_id"], set()).add(doc["uri"])
        assert por_lic == {
            "EXP-B1": {"https://x/b1.pdf"},
            "EXP-B2": {"https://x/b2.pdf", "https://x/b2t.pdf"},
        }

    def test_reingesta_en_lote_refresca_por_hash_sin_duplicar(self, repo):
        _insert_licitacion("EXP-B3")
        repo.upsert_meta_batch(
            {"EXP-B3": [DocumentoReferencia(tipo="legal", uri="https://x/d?t=1", source_hash="H")]}
        )
        repo.upsert_meta_batch(
            {"EXP-B3": [DocumentoReferencia(tipo="legal", uri="https://x/d?t=2", source_hash="H")]}
        )

        docs = repo.list_pendientes()
        assert [d["uri"] for d in docs] == ["https://x/d?t=2"]

    def test_una_licitacion_que_falla_no_deja_sin_documentos_a_las_demas(self, repo):
        """Fail-open por licitación: la FK hace fallar la escritura conjunta, y
        el reintento una a una escribe las buenas y devuelve la mala."""
        _insert_licitacion("EXP-B4")

        fallos = repo.upsert_meta_batch(
            {
                "EXP-B4": [DocumentoReferencia(tipo="legal", uri="https://x/b4.pdf")],
                "EXP-NO-EXISTE": [DocumentoReferencia(tipo="legal", uri="https://x/no.pdf")],
            }
        )

        assert set(fallos) == {"EXP-NO-EXISTE"}
        assert [d["uri"] for d in repo.list_pendientes()] == ["https://x/b4.pdf"]


class TestUpsertMeta:
    def test_inserts_new_documentos_as_pending(self, repo):
        _insert_licitacion("EXP-1")
        refs = [
            DocumentoReferencia(tipo="legal", uri="https://x/pcap.pdf", filename="PCAP.pdf"),
            DocumentoReferencia(tipo="technical", uri="https://x/ptt.pdf"),
        ]

        n = repo.upsert_meta("EXP-1", refs)

        assert n == 2
        pendientes = repo.list_pendientes()
        assert {p["uri"] for p in pendientes} == {"https://x/pcap.pdf", "https://x/ptt.pdf"}
        legal = next(p for p in pendientes if p["tipo"] == "legal")
        assert legal["filename"] == "PCAP.pdf"

    def test_empty_refs_is_noop(self, repo):
        _insert_licitacion("EXP-2")
        assert repo.upsert_meta("EXP-2", []) == 0
        assert repo.list_pendientes() == []

    def test_reingesta_no_duplica_ni_resetea_status(self, repo):
        """Idempotencia (UNIQUE licitacion_id+uri): re-ingerir la misma
        licitación no duplica filas ni resetea el status de un doc ya extraído."""
        _insert_licitacion("EXP-3")
        ref = DocumentoReferencia(tipo="legal", uri="https://x/pcap.pdf")
        repo.upsert_meta("EXP-3", [ref])

        doc = repo.list_pendientes()[0]
        repo.mark_extracted(doc["id"], texto="contenido del pliego", sha256="abc123")

        # Re-scrape del mismo día vuelve a ver la misma referencia
        repo.upsert_meta("EXP-3", [ref])

        assert repo.list_pendientes() == []  # sigue "extracted", no volvió a "pending"
        row = repo.get(doc["id"])
        assert row is not None
        assert row["status"] == "extracted"
        assert row["texto"] == "contenido del pliego"

        from db.database import connect

        with connect() as c:
            count = c.execute(
                "SELECT COUNT(*) FROM documentos WHERE licitacion_id = 'EXP-3'"
            ).fetchone()[0]
        assert count == 1  # no duplicado

    def test_distintas_licitaciones_mismo_uri_no_colisionan(self, repo):
        """UNIQUE es compuesto (licitacion_id, uri) — dos licitaciones pueden
        referenciar la misma URL de plantilla sin pisarse."""
        _insert_licitacion("EXP-4")
        _insert_licitacion("EXP-5")
        ref = DocumentoReferencia(tipo="legal", uri="https://x/plantilla-comun.pdf")

        repo.upsert_meta("EXP-4", [ref])
        repo.upsert_meta("EXP-5", [ref])

        assert len(repo.list_pendientes()) == 2

    def test_reingesta_sin_cambios_no_toca_la_fila(self, repo):
        """Volver a ver la misma referencia no es una actualización de la fila.

        ``updated_at`` de una fila en ``error`` es el momento de su último
        intento, y de él cuelga la espera de :func:`_toca_reintentar_descarga`.
        La pasada de la PSCP relee las mismas fichas cada ~4 h (68 expedientes
        en 5 de 5 pasadas el 2026-10-04): si cada relectura lo adelantara, la
        espera de esos documentos no vencería nunca.
        """
        _insert_licitacion("EXP-NOOP")
        ref = DocumentoReferencia(
            tipo="legal", uri="https://x/pcap.pdf", filename="PCAP.pdf", source_hash="H1"
        )
        repo.upsert_meta("EXP-NOOP", [ref])
        doc = repo.list_pendientes()[0]
        repo.mark_error(doc["id"], error_detail="descarga fallida: Pinned HTTPS request failed")
        antes = repo.get(doc["id"])

        repo.upsert_meta("EXP-NOOP", [ref])

        despues = repo.get(doc["id"])
        assert despues["updated_at"] == antes["updated_at"]
        assert despues["status"] == "error"


class TestUpsertMetaIdentidadEstable:
    """Identidad por ``(licitacion_id, tipo, source_hash)`` — v88.

    Los enlaces de PLACSP llevan un token que la plataforma re-emite, así que
    la URI no identifica al documento: antes de v88 cada rotación insertaba una
    fila nueva (262 grupos duplicados en producción).
    """

    def _uno(self, repo, licitacion_id: str) -> dict:
        filas = repo.list_by_licitacion(licitacion_id)
        assert len(filas) == 1, f"esperaba 1 fila, hay {len(filas)}"
        return filas[0]

    def test_rotacion_de_token_refresca_en_vez_de_duplicar(self, repo):
        _insert_licitacion("EXP-H1")
        repo.upsert_meta(
            "EXP-H1",
            [DocumentoReferencia(tipo="legal", uri="https://x/doc?token=VIEJO", source_hash="H1")],
        )

        repo.upsert_meta(
            "EXP-H1",
            [
                DocumentoReferencia(
                    tipo="legal",
                    uri="https://x/doc?token=NUEVO",
                    source_hash="H1",
                    filename="PCAP.pdf",
                )
            ],
        )

        fila = self._uno(repo, "EXP-H1")
        assert fila["uri"] == "https://x/doc?token=NUEVO"
        assert fila["filename"] == "PCAP.pdf"

    def test_rotacion_conserva_el_texto_ya_extraido(self, repo):
        """Mismo hash = mismo contenido: re-extraer sería tirar trabajo bueno."""
        _insert_licitacion("EXP-H2")
        repo.upsert_meta(
            "EXP-H2",
            [DocumentoReferencia(tipo="legal", uri="https://x/doc?token=V", source_hash="H1")],
        )
        doc = repo.list_pendientes()[0]
        repo.mark_extracted(doc["id"], texto="cláusulas del pliego", sha256="abc")

        repo.upsert_meta(
            "EXP-H2",
            [DocumentoReferencia(tipo="legal", uri="https://x/doc?token=N", source_hash="H1")],
        )

        fila = repo.get(doc["id"])
        assert fila is not None
        assert fila["status"] == "extracted"
        assert fila["texto"] == "cláusulas del pliego"
        assert fila["uri"] == "https://x/doc?token=N"

    def test_revive_un_error_de_descarga_cuando_llega_token_nuevo(self, repo):
        _insert_licitacion("EXP-H3")
        repo.upsert_meta(
            "EXP-H3",
            [DocumentoReferencia(tipo="legal", uri="https://x/doc?token=V", source_hash="H1")],
        )
        doc = repo.list_pendientes()[0]
        repo.mark_error(doc["id"], error_detail="descarga fallida: token caducado (500): 500")

        repo.upsert_meta(
            "EXP-H3",
            [DocumentoReferencia(tipo="legal", uri="https://x/doc?token=N", source_hash="H1")],
        )

        fila = repo.get(doc["id"])
        assert fila is not None
        assert fila["status"] == "pending"
        assert fila["error_detail"] is None

    def test_no_revive_un_error_de_extraccion(self, repo):
        """Un .docx sigue sin poder extraerse por mucho que cambie el enlace;
        revivirlo lo metería en un ciclo perpetuo comiéndose el lote diario."""
        _insert_licitacion("EXP-H4")
        repo.upsert_meta(
            "EXP-H4",
            [DocumentoReferencia(tipo="legal", uri="https://x/doc?token=V", source_hash="H1")],
        )
        doc = repo.list_pendientes()[0]
        repo.mark_error(doc["id"], error_detail="content-type no soportado: 'application/zip'")

        repo.upsert_meta(
            "EXP-H4",
            [DocumentoReferencia(tipo="legal", uri="https://x/doc?token=N", source_hash="H1")],
        )

        fila = repo.get(doc["id"])
        assert fila is not None
        assert fila["status"] == "error"

    def test_adopta_identidad_de_una_fila_legacy_con_la_misma_uri(self, repo):
        """Filas anteriores a v88 (sin hash) ganan identidad sin duplicarse."""
        _insert_licitacion("EXP-H5")
        repo.upsert_meta("EXP-H5", [DocumentoReferencia(tipo="legal", uri="https://x/doc?t=X")])

        repo.upsert_meta(
            "EXP-H5",
            [
                DocumentoReferencia(
                    tipo="legal", uri="https://x/doc?t=X", source_hash="H1", filename="PCAP.pdf"
                )
            ],
        )

        fila = self._uno(repo, "EXP-H5")
        assert fila["filename"] == "PCAP.pdf"
        assert repo.get(fila["id"])["source_hash"] == "H1"

    def test_adopcion_por_tipo_unico_repara_el_enlace_legacy(self, repo):
        """Fila legacy + token ya rotado: sin esto, cada re-scrape duplicaría
        (y un backfill histórico completo metería decenas de miles de filas)."""
        _insert_licitacion("EXP-H6")
        repo.upsert_meta(
            "EXP-H6", [DocumentoReferencia(tipo="legal", uri="https://x/doc?token=VIEJO")]
        )

        repo.upsert_meta(
            "EXP-H6",
            [DocumentoReferencia(tipo="legal", uri="https://x/doc?token=NUEVO", source_hash="H1")],
        )

        fila = self._uno(repo, "EXP-H6")
        assert fila["uri"] == "https://x/doc?token=NUEVO"

    def test_no_adopta_cuando_el_mapeo_es_ambiguo(self, repo):
        """Con dos filas legacy del mismo tipo no hay forma de saber cuál es:
        se inserta y no se toca ninguna, en vez de adivinar."""
        _insert_licitacion("EXP-H7")
        repo.upsert_meta(
            "EXP-H7",
            [
                DocumentoReferencia(tipo="legal", uri="https://x/a?token=V1"),
                DocumentoReferencia(tipo="legal", uri="https://x/b?token=V2"),
            ],
        )

        repo.upsert_meta(
            "EXP-H7",
            [DocumentoReferencia(tipo="legal", uri="https://x/a?token=NUEVO", source_hash="H1")],
        )

        uris = {f["uri"] for f in repo.list_by_licitacion("EXP-H7")}
        assert uris == {"https://x/a?token=V1", "https://x/b?token=V2", "https://x/a?token=NUEVO"}

    def test_varios_documentos_del_mismo_tipo_conviven(self, repo):
        """Un expediente con tres anexos son tres documentos, no un duplicado:
        por eso la identidad incluye el hash y no es solo (licitacion, tipo)."""
        _insert_licitacion("EXP-H8")

        n = repo.upsert_meta(
            "EXP-H8",
            [
                DocumentoReferencia(
                    tipo="additional", uri=f"https://x/anexo{i}", source_hash=f"H{i}"
                )
                for i in range(3)
            ],
        )

        assert n == 3
        assert len(repo.list_by_licitacion("EXP-H8")) == 3

    def test_no_adopta_una_fila_ya_extraida(self, repo):
        """Un pliego sustituido no puede heredar el texto del anterior.

        La adopción por tipo único es una inferencia, no una prueba: si la fila
        legacy ya tiene texto extraído, atarle la identidad del documento nuevo
        dejaría al asistente citando el pliego viejo mientras la UI enlaza al
        nuevo, y de forma permanente (no volvería a la cola de pendientes ni a
        la de chunking).
        """
        _insert_licitacion("EXP-H10")
        repo.upsert_meta(
            "EXP-H10", [DocumentoReferencia(tipo="legal", uri="https://x/pcap-v1?token=V")]
        )
        vieja = repo.list_pendientes()[0]
        repo.mark_extracted(vieja["id"], texto="PCAP versión 1", sha256="abc")

        # El órgano publica una corrección: documento distinto (hash nuevo).
        repo.upsert_meta(
            "EXP-H10",
            [DocumentoReferencia(tipo="legal", uri="https://x/pcap-v2?token=N", source_hash="H2")],
        )

        filas = repo.list_by_licitacion("EXP-H10")
        assert len(filas) == 2, "el pliego corregido debe entrar como fila nueva"
        anterior = repo.get(vieja["id"])
        assert anterior is not None
        assert anterior["texto"] == "PCAP versión 1"
        assert anterior["source_hash"] is None  # no se le inventó identidad
        nueva = next(f for f in filas if f["id"] != vieja["id"])
        assert nueva["status"] == "pending"  # se descargará de verdad

    def test_adopcion_por_uri_corrige_el_tipo(self, repo):
        """La adopción por URI casa solo por ``uri``: si el CODICE reclasifica
        el documento, la fila no puede quedarse con el tipo viejo y el hash
        del nuevo."""
        _insert_licitacion("EXP-H11")
        repo.upsert_meta("EXP-H11", [DocumentoReferencia(tipo="legal", uri="https://x/doc")])

        repo.upsert_meta(
            "EXP-H11",
            [DocumentoReferencia(tipo="technical", uri="https://x/doc", source_hash="H1")],
        )

        filas = repo.list_by_licitacion("EXP-H11")
        assert len(filas) == 1
        assert filas[0]["tipo"] == "technical"

    def test_referencia_repetida_en_el_mismo_lote_no_duplica(self, repo):
        _insert_licitacion("EXP-H9")
        ref = DocumentoReferencia(tipo="legal", uri="https://x/doc", source_hash="H1")

        repo.upsert_meta("EXP-H9", [ref, ref])

        assert len(repo.list_by_licitacion("EXP-H9")) == 1


class TestListPendientes:
    def test_respects_limit(self, repo):
        _insert_licitacion("EXP-6")
        repo.upsert_meta(
            "EXP-6",
            [
                DocumentoReferencia(tipo="legal", uri="https://x/a.pdf"),
                DocumentoReferencia(tipo="technical", uri="https://x/b.pdf"),
            ],
        )
        pendientes = repo.list_pendientes(limit=1)
        assert len(pendientes) == 1

    def test_excludes_non_pending(self, repo):
        _insert_licitacion("EXP-7")
        repo.upsert_meta("EXP-7", [DocumentoReferencia(tipo="legal", uri="https://x/c.pdf")])
        doc = repo.list_pendientes()[0]
        repo.mark_error(doc["id"], error_detail="descarga fallida")
        assert repo.list_pendientes() == []

    def test_tecnologia_keyword_match_goes_first(self, repo):
        """Licitaciones con `tecnologia` (keyword match en título) priman
        sobre las que no tienen ninguna señal de tecnología, sin importar
        cuál se ingirió antes."""
        _insert_licitacion("EXP-PRIO-1")
        _insert_licitacion("EXP-PRIO-2", tecnologia="SAP")
        repo.upsert_meta("EXP-PRIO-1", [DocumentoReferencia(tipo="legal", uri="https://x/p1.pdf")])
        repo.upsert_meta("EXP-PRIO-2", [DocumentoReferencia(tipo="legal", uri="https://x/p2.pdf")])
        doc1 = next(p for p in repo.list_pendientes() if p["licitacion_id"] == "EXP-PRIO-1")
        _set_created_at(doc1["id"], "2026-08-04T00:00:00+00:00")  # más antigua

        pendientes = repo.list_pendientes()

        assert [p["licitacion_id"] for p in pendientes] == ["EXP-PRIO-2", "EXP-PRIO-1"]

    def test_ml_tecnologias_also_counts_as_tech_relevant(self, repo):
        """El clasificador (ml_tecnologias) es la segunda señal de prioridad,
        incluso sin keyword match en título (tecnologia NULL)."""
        _insert_licitacion("EXP-PRIO-3")
        _insert_licitacion("EXP-PRIO-4", ml_tecnologias="ORACLE,SAP")
        repo.upsert_meta("EXP-PRIO-3", [DocumentoReferencia(tipo="legal", uri="https://x/p3.pdf")])
        repo.upsert_meta("EXP-PRIO-4", [DocumentoReferencia(tipo="legal", uri="https://x/p4.pdf")])
        doc3 = next(p for p in repo.list_pendientes() if p["licitacion_id"] == "EXP-PRIO-3")
        _set_created_at(doc3["id"], "2026-08-04T00:00:00+00:00")

        pendientes = repo.list_pendientes()

        assert [p["licitacion_id"] for p in pendientes] == ["EXP-PRIO-4", "EXP-PRIO-3"]

    def test_newest_first_within_same_priority_tier(self, repo):
        """Dentro del mismo nivel de prioridad, más reciente primero (mitiga
        el backlog viejo con tokens PLACSP caducados)."""
        _insert_licitacion("EXP-OLD")
        _insert_licitacion("EXP-NEW")
        repo.upsert_meta("EXP-OLD", [DocumentoReferencia(tipo="legal", uri="https://x/old.pdf")])
        repo.upsert_meta("EXP-NEW", [DocumentoReferencia(tipo="legal", uri="https://x/new.pdf")])
        old_doc = next(p for p in repo.list_pendientes() if p["licitacion_id"] == "EXP-OLD")
        new_doc = next(p for p in repo.list_pendientes() if p["licitacion_id"] == "EXP-NEW")
        _set_created_at(old_doc["id"], "2020-01-01T00:00:00+00:00")
        _set_created_at(new_doc["id"], "2026-08-04T00:00:00+00:00")

        pendientes = repo.list_pendientes()

        assert [p["licitacion_id"] for p in pendientes] == ["EXP-NEW", "EXP-OLD"]

    def test_un_pliego_va_antes_que_un_anexo_mas_nuevo_y_con_tecnologia(self, repo):
        """Con el plazo cerrado, el pliego pasa delante de un anexo aunque el
        anexo sea más reciente y su licitación tenga señal de tecnología."""
        _insert_licitacion("EXP-PLIEGO")
        _insert_licitacion("EXP-ANEXO", tecnologia="SAP")
        repo.upsert_meta(
            "EXP-PLIEGO", [DocumentoReferencia(tipo="legal", uri="https://x/pcap.pdf")]
        )
        repo.upsert_meta(
            "EXP-ANEXO", [DocumentoReferencia(tipo="additional", uri="https://x/an.pdf")]
        )
        pliego = next(p for p in repo.list_pendientes() if p["licitacion_id"] == "EXP-PLIEGO")
        _set_created_at(pliego["id"], "2020-01-01T00:00:00+00:00")

        pendientes = repo.list_pendientes()

        assert [p["licitacion_id"] for p in pendientes] == ["EXP-PLIEGO", "EXP-ANEXO"]

    def test_con_el_plazo_abierto_el_anexo_va_antes_que_un_pliego_cerrado(self, repo):
        """La prioridad de los pliegos va detrás de la del plazo abierto: de un
        expediente vivo se baja todo, también los anexos."""
        _insert_licitacion_con_plazo("EXP-ABIERTO")
        _insert_licitacion("EXP-CERRADO", tecnologia="SAP")
        repo.upsert_meta(
            "EXP-ABIERTO", [DocumentoReferencia(tipo="additional", uri="https://x/a.pdf")]
        )
        repo.upsert_meta("EXP-CERRADO", [DocumentoReferencia(tipo="legal", uri="https://x/c.pdf")])

        pendientes = repo.list_pendientes()

        assert [p["licitacion_id"] for p in pendientes] == ["EXP-ABIERTO", "EXP-CERRADO"]

    def test_el_anuncio_ted_va_con_los_pliegos_y_no_con_los_anexos(self, repo):
        """El PDF del anuncio TED es ``additional`` sin ser un anexo: es el
        único documento de una convocatoria TED sin pareja."""
        _insert_licitacion("EXP-TED")
        _insert_licitacion("EXP-ANEXO-TEC", tecnologia="SAP")
        anuncio = DocumentoReferencia(
            tipo="additional",
            uri="https://x/ted.pdf",
            source_hash=f"{PREFIJO_HASH_ANUNCIO_TED}123456-2026",
        )
        repo.upsert_meta("EXP-TED", [anuncio])
        repo.upsert_meta(
            "EXP-ANEXO-TEC", [DocumentoReferencia(tipo="additional", uri="https://x/an.pdf")]
        )
        ted = next(p for p in repo.list_pendientes() if p["licitacion_id"] == "EXP-TED")
        _set_created_at(ted["id"], "2020-01-01T00:00:00+00:00")

        pendientes = repo.list_pendientes()

        assert [p["licitacion_id"] for p in pendientes] == ["EXP-TED", "EXP-ANEXO-TEC"]


_SERVLET = "https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet"


def _ref_servlet(tipo: str = "legal", doc_id: str = "D1") -> DocumentoReferencia:
    return DocumentoReferencia(
        tipo=tipo,
        uri=f"{_SERVLET}?cifrado=C&DocumentIdParam={doc_id}",
        filename=f"{tipo}.pdf",
        source_hash=f"H-{doc_id}",
    )


class TestPliegoSinPublicar:
    """PLACSP anuncia los pliegos antes de servirlos.

    El CODICE referencia el PCAP y el PPT desde que se publica el anuncio de
    licitación (``DOC_CN``), pero el servlet contesta 500 a esos enlaces hasta
    que se publica el pliego (``DOC_CD``). Medido el 2026-10-04 sobre el feed
    vivo: 60 de 60 expedientes abiertos con ``DOC_CN`` y sin ``DOC_CD`` daban
    500, y 100 de 101 con ``DOC_CD`` respondían. Descargarlos en esa ventana
    los dejaba en ``error`` para siempre —la URI no cambia cuando el pliego se
    publica, así que nada los revivía— y cinco seguidos abrían el circuito de
    PLACSP y saltaban el resto del lote (255 documentos el 2026-10-01).
    """

    def test_no_entra_en_el_lote_mientras_el_pliego_no_este_publicado(self, repo):
        _insert_licitacion("EXP-SP-1", estado="PUB", tipos_anuncio="DOC_CN")
        repo.upsert_meta("EXP-SP-1", [_ref_servlet()])

        assert repo.list_pendientes() == []

    def test_entra_en_el_lote_en_cuanto_se_publica_el_pliego(self, repo):
        """La fila nunca dejó de estar ``pending``: basta con que la re-emisión
        del expediente traiga ``DOC_CD`` para que el lote siguiente la tome."""
        _insert_licitacion("EXP-SP-2", estado="PUB", tipos_anuncio="DOC_CN")
        repo.upsert_meta("EXP-SP-2", [_ref_servlet()])

        _set_tipos_anuncio("EXP-SP-2", "DOC_CD,DOC_CN")

        assert [p["licitacion_id"] for p in repo.list_pendientes()] == ["EXP-SP-2"]

    @pytest.mark.parametrize(
        ("estado", "tipos_anuncio", "uri"),
        [
            # Sin el dato (fila anterior a v138, o un camino que no lee los
            # anuncios) no se presume nada.
            ("PUB", None, f"{_SERVLET}?cifrado=C&DocumentIdParam=T"),
            # Un adjudicado sin anuncio de pliegos sí sirve sus documentos
            # (28 de 36 en el feed del 2026-10-04): la regla es de la convocatoria.
            ("ADJ", "DOC_CAN_ADJ,DOC_CN", f"{_SERVLET}?cifrado=C&DocumentIdParam=T"),
            # Solo anuncio previo: en producción hay expedientes así con sus
            # documentos extraídos, así que no se excluyen.
            ("PRE", "DOC_PIN", f"{_SERVLET}?cifrado=C&DocumentIdParam=T"),
            # Un adjunto alojado fuera del servlet de PLACSP no depende de que
            # PLACSP publique nada.
            ("PUB", "DOC_CN", "https://contratacion.ejemplo.es/pliegos/pcap.pdf"),
        ],
    )
    def test_el_resto_de_casos_sigue_en_el_lote(self, repo, estado, tipos_anuncio, uri):
        _insert_licitacion("EXP-SP-3", estado=estado, tipos_anuncio=tipos_anuncio)
        repo.upsert_meta("EXP-SP-3", [DocumentoReferencia(tipo="legal", uri=uri)])

        assert [p["licitacion_id"] for p in repo.list_pendientes()] == ["EXP-SP-3"]

    def test_la_ficha_los_recibe_marcados(self, repo):
        _insert_licitacion("EXP-SP-4", estado="PUB", tipos_anuncio="DOC_CN")
        repo.upsert_meta("EXP-SP-4", [_ref_servlet("legal", "D1"), _ref_servlet("technical", "D2")])

        filas = repo.list_by_licitacion("EXP-SP-4")

        assert [f["sin_publicar"] for f in filas] == [True, True]

    def test_un_error_de_descarga_en_esa_ventana_tambien_va_marcado(self, repo):
        """Los que ya se intentaron antes de este arreglo: el 500 no fue un
        enlace caducado, y la ficha tiene que poder decirlo."""
        _insert_licitacion("EXP-SP-5", estado="PUB", tipos_anuncio="DOC_CN")
        repo.upsert_meta("EXP-SP-5", [_ref_servlet()])
        doc = repo.list_by_licitacion("EXP-SP-5")[0]
        repo.mark_error(doc["id"], error_detail="descarga fallida: token caducado (500): 500")

        assert repo.list_by_licitacion("EXP-SP-5")[0]["sin_publicar"] is True

    def test_lo_que_ya_se_descargo_no_va_marcado(self, repo):
        """Si tenemos el texto, PLACSP lo sirvió: los hechos mandan sobre la
        inferencia por los anuncios."""
        _insert_licitacion("EXP-SP-6", estado="PUB", tipos_anuncio="DOC_CN")
        repo.upsert_meta("EXP-SP-6", [_ref_servlet()])
        doc = repo.list_by_licitacion("EXP-SP-6")[0]
        repo.mark_extracted(doc["id"], texto="cláusulas", sha256="abc")

        assert repo.list_by_licitacion("EXP-SP-6")[0]["sin_publicar"] is False

    def test_con_el_pliego_publicado_no_va_marcado(self, repo):
        _insert_licitacion("EXP-SP-7", estado="PUB", tipos_anuncio="DOC_CD,DOC_CN")
        repo.upsert_meta("EXP-SP-7", [_ref_servlet()])

        assert repo.list_by_licitacion("EXP-SP-7")[0]["sin_publicar"] is False


class TestRechazoDelCortafuegos:
    """La ficha dice «PLACSP lo rechazó» solo si la fila lleva lo que escribe el fetcher."""

    def _documento(self, repo, licitacion_id: str) -> dict:
        _insert_licitacion(licitacion_id, estado="PUB", tipos_anuncio="DOC_CD,DOC_CN")
        repo.upsert_meta(licitacion_id, [_ref_servlet()])
        return dict(repo.list_by_licitacion(licitacion_id)[0])

    def test_el_rechazo_que_guarda_el_fetcher_va_marcado(self, repo):
        from unittest.mock import patch

        import requests

        from db.repositories.documentos import RECHAZO_DEL_CORTAFUEGOS
        from scraper.document_fetcher import fetch_and_extract

        doc = self._documento(repo, "EXP-CF-1")
        # El error con el texto exacto lo prueba ``test_document_fetcher``; aquí,
        # que el ``error_detail`` que deja ``fetch_and_extract`` casa con la marca.
        rechazo = requests.HTTPError(f"Pinned HTTPS response status 200: {RECHAZO_DEL_CORTAFUEGOS}")
        with patch("scraper.document_fetcher._download_bytes", side_effect=rechazo):
            assert fetch_and_extract(doc) == "error"

        assert repo.list_by_licitacion("EXP-CF-1")[0]["rechazado"] is True

    def test_otro_error_de_descarga_no_va_marcado(self, repo):
        doc = self._documento(repo, "EXP-CF-2")
        repo.mark_error(doc["id"], error_detail="descarga fallida: token caducado (500): 500")

        assert repo.list_by_licitacion("EXP-CF-2")[0]["rechazado"] is False

    def test_sin_error_no_va_marcado(self, repo):
        self._documento(repo, "EXP-CF-3")

        assert repo.list_by_licitacion("EXP-CF-3")[0]["rechazado"] is False


class TestListByLicitacion:
    def test_returns_docs_of_that_licitacion_only(self, repo):
        _insert_licitacion("EXP-DOC1")
        _insert_licitacion("EXP-DOC2")
        repo.upsert_meta(
            "EXP-DOC1",
            [
                DocumentoReferencia(tipo="legal", uri="https://x/pcap.pdf", filename="PCAP.pdf"),
                DocumentoReferencia(tipo="technical", uri="https://x/ppt.pdf"),
            ],
        )
        repo.upsert_meta("EXP-DOC2", [DocumentoReferencia(tipo="legal", uri="https://x/otro.pdf")])

        items = repo.list_by_licitacion("EXP-DOC1")

        assert {i["uri"] for i in items} == {"https://x/pcap.pdf", "https://x/ppt.pdf"}
        pcap = next(i for i in items if i["uri"] == "https://x/pcap.pdf")
        assert pcap["filename"] == "PCAP.pdf"
        assert pcap["status"] == "pending"
        assert "texto" not in pcap

    def test_orden_documental_legal_technical_additional(self, repo):
        """El PCAP manda sobre el PPT y este sobre los adicionales, sin importar
        en qué orden los devolviera el CODICE (mismo criterio que
        ``list_chunks_by_licitacion``)."""
        _insert_licitacion("EXP-DOC-ORD")
        repo.upsert_meta(
            "EXP-DOC-ORD",
            [
                DocumentoReferencia(tipo="additional", uri="https://x/anexo.pdf"),
                DocumentoReferencia(tipo="technical", uri="https://x/ppt.pdf"),
                DocumentoReferencia(tipo="legal", uri="https://x/pcap.pdf"),
            ],
        )

        tipos = [i["tipo"] for i in repo.list_by_licitacion("EXP-DOC-ORD")]

        assert tipos == ["legal", "technical", "additional"]

    def test_dentro_de_un_tipo_gana_el_mas_reciente(self, repo):
        """Cuando la rotación de token dejó dos filas del mismo pliego, la UI
        debe ver primero la nueva: la vieja es justo la que ya ha caducado."""
        _insert_licitacion("EXP-DOC-DUP")
        repo.upsert_meta(
            "EXP-DOC-DUP",
            [
                DocumentoReferencia(tipo="legal", uri="https://x/pcap.pdf?token=viejo"),
                DocumentoReferencia(tipo="legal", uri="https://x/pcap.pdf?token=nuevo"),
            ],
        )
        filas = {i["uri"]: i["id"] for i in repo.list_by_licitacion("EXP-DOC-DUP")}
        _set_created_at(filas["https://x/pcap.pdf?token=viejo"], "2026-01-01T00:00:00Z")
        _set_created_at(filas["https://x/pcap.pdf?token=nuevo"], "2026-08-01T00:00:00Z")

        uris = [i["uri"] for i in repo.list_by_licitacion("EXP-DOC-DUP")]

        assert uris[0] == "https://x/pcap.pdf?token=nuevo"

    def test_returns_empty_list_when_no_documentos(self, repo):
        _insert_licitacion("EXP-DOC3")
        assert repo.list_by_licitacion("EXP-DOC3") == []

    def test_returns_empty_list_for_unknown_licitacion(self, repo):
        assert repo.list_by_licitacion("NOPE-DOC") == []


class TestMarkTransitions:
    def test_mark_downloaded_sets_metadata(self, repo):
        _insert_licitacion("EXP-8")
        repo.upsert_meta("EXP-8", [DocumentoReferencia(tipo="legal", uri="https://x/d.pdf")])
        doc_id = repo.list_pendientes()[0]["id"]

        repo.mark_downloaded(
            doc_id, filename="d.pdf", content_type="application/pdf", size_bytes=1234, sha256="h1"
        )

        row = repo.get(doc_id)
        assert row is not None
        assert row["status"] == "downloaded"
        assert row["size_bytes"] == 1234
        assert row["sha256"] == "h1"
        assert row["fetched_at"] is not None

    def test_mark_extracted_sets_texto(self, repo):
        _insert_licitacion("EXP-9")
        repo.upsert_meta("EXP-9", [DocumentoReferencia(tipo="legal", uri="https://x/e.pdf")])
        doc_id = repo.list_pendientes()[0]["id"]

        repo.mark_extracted(doc_id, texto="texto extraído del PDF", sha256="h2")

        row = repo.get(doc_id)
        assert row is not None
        assert row["status"] == "extracted"
        assert row["texto"] == "texto extraído del PDF"

    def test_mark_extracted_sanea_nul_y_surrogates_sin_descuadrar_paginas(self, repo):
        """Un NUL o un surrogate suelto tumbaban el UPDATE entero, y el
        documento se quedaba `pending` para siempre (64 en septiembre de 2026)."""
        _insert_licitacion("EXP-9B")
        repo.upsert_meta("EXP-9B", [DocumentoReferencia(tipo="legal", uri="https://x/n.pdf")])
        doc_id = repo.list_pendientes()[0]["id"]
        paginas = ["P\x00l\x00i\x00e\x00g\x00o", "importe \udbc0 euros"]

        repo.mark_extracted(doc_id, texto="\n".join(paginas), sha256="h3", pages=paginas)

        row = repo.get(doc_id)
        assert row is not None
        assert row["status"] == "extracted"
        assert row["texto"] == "Pliego\nimporte � euros"
        guardadas = repo.list_pages(doc_id)
        assert [p["texto"] for p in guardadas] == ["Pliego", "importe � euros"]
        for pagina in guardadas:
            assert row["texto"][pagina["start_offset"] : pagina["end_offset"]] == pagina["texto"]
        assert repo.inicios_de_pagina(doc_id) == [
            (p["start_offset"], p["page_number"]) for p in guardadas
        ]

    def test_mark_error_sets_detail_and_truncates(self, repo):
        _insert_licitacion("EXP-10")
        repo.upsert_meta("EXP-10", [DocumentoReferencia(tipo="legal", uri="https://x/f.pdf")])
        doc_id = repo.list_pendientes()[0]["id"]

        repo.mark_error(doc_id, error_detail="x" * 5000)

        row = repo.get(doc_id)
        assert row is not None
        assert row["status"] == "error"
        assert len(row["error_detail"]) == 2000

    def test_get_returns_none_for_unknown_id(self, repo):
        assert repo.get(999999) is None


# ── documento_chunks (F8) ────────────────────────────────────────────────


def _seed_extracted(repo, licitacion_id: str, texto: str = "contenido del pliego") -> dict:
    _insert_licitacion(licitacion_id)
    repo.upsert_meta(
        licitacion_id, [DocumentoReferencia(tipo="legal", uri=f"https://x/{licitacion_id}.pdf")]
    )
    doc = repo.list_pendientes()[0]
    repo.mark_extracted(doc["id"], texto=texto, sha256="hash1")
    return repo.get(doc["id"])


class TestListExtractedWithoutChunks:
    def test_returns_extracted_docs_without_chunks(self, repo):
        doc = _seed_extracted(repo, "EXP-E1")
        candidatos = repo.list_extracted_without_chunks()
        assert [c["id"] for c in candidatos] == [doc["id"]]

    def test_lo_abierto_va_delante_y_despues_lo_mas_reciente(self, repo):
        """Salía por antigüedad: lo abierto esperaba detrás del histórico."""
        from db.database import connect

        ids = {}
        for dia, exp in enumerate(["EXP-VIEJO", "EXP-ABIERTO", "EXP-RECIENTE"], start=1):
            ids[exp] = _seed_extracted(repo, exp)["id"]
            with connect() as c:
                c.execute(
                    "UPDATE documentos SET updated_at = %s WHERE id = %s",
                    (f"2026-10-0{dia}T00:00:00+00:00", ids[exp]),
                )
        with connect() as c:
            c.execute(
                "UPDATE licitaciones SET fecha_limite_ts = now() + interval '5 days' "
                "WHERE id_externo = 'EXP-ABIERTO'"
            )

        orden = [c["id"] for c in repo.list_extracted_without_chunks()]

        assert orden == [ids["EXP-ABIERTO"], ids["EXP-RECIENTE"], ids["EXP-VIEJO"]]
        # Lo que cuenta el healthcheck: solo lo abierto y solo si ya esperó.
        assert repo.abiertos_sin_trocear("2026-10-03T00:00:00+00:00") == 1
        assert repo.abiertos_sin_trocear("2026-10-01T00:00:00+00:00") == 0
        repo.replace_chunks(ids["EXP-ABIERTO"], ["texto"])
        assert repo.abiertos_sin_trocear("2026-10-03T00:00:00+00:00") == 0

    def test_excludes_docs_that_already_have_chunks(self, repo):
        doc = _seed_extracted(repo, "EXP-E2")
        repo.replace_chunks(doc["id"], ["chunk uno"])
        assert repo.list_extracted_without_chunks() == []

    def test_excludes_pending_and_error_docs(self, repo):
        _insert_licitacion("EXP-E3")
        repo.upsert_meta("EXP-E3", [DocumentoReferencia(tipo="legal", uri="https://x/p.pdf")])
        pendiente = repo.list_pendientes()[0]
        repo.mark_error(pendiente["id"], error_detail="fallo")
        assert repo.list_extracted_without_chunks() == []


class TestReplaceChunks:
    def test_los_vectores_caen_con_el_texto_del_que_salieron(self, repo):
        doc = _seed_extracted(repo, "EXP-C1")
        assert repo.replace_chunks(doc["id"], ["chunk a", "chunk b"]) == 2
        assert repo.textos_de_chunks(doc["id"]) == ["chunk a", "chunk b"]
        vectores = [[0.1] * 384, [0.2] * 384]
        assert repo.guardar_vectores(doc["id"], vectores, embedding_version="v-test") == 2
        assert repo.count_chunks(doc["id"]) == 2
        assert repo.count_chunks(doc["id"], con_vector=True) == 2

        repo.replace_chunks(doc["id"], ["chunk a corregido", "chunk b"])

        assert repo.count_chunks(doc["id"], con_vector=True) == 0

    def test_un_vector_de_antes_de_v236_sigue_valiendo_al_asistente(self, repo):
        """Ya no se escribe en ``documento_chunks``, pero lo que hay se lee."""
        from db.database import connect

        doc = _seed_extracted(repo, "EXP-VIEJO")
        repo.replace_chunks(doc["id"], ["penalidades"])
        assert repo.search_chunks_by_embedding("EXP-VIEJO", [0.1] * 384) == []
        with connect() as c:
            c.execute(
                "UPDATE documento_chunks SET embedding = %s::vector, embedding_version = 'v1' "
                "WHERE documento_id = %s",
                (str([0.1] * 384), doc["id"]),
            )

        (hit,) = repo.search_chunks_by_embedding("EXP-VIEJO", [0.1] * 384, embedding_version="v1")

        assert (hit["texto"], hit["embedding_version"]) == ("penalidades", "v1")
        assert hit["score"] == pytest.approx(1.0)

    def test_replace_deletes_previous_chunks(self, repo):
        """delete+insert: la segunda llamada reemplaza, no acumula."""
        doc = _seed_extracted(repo, "EXP-C2")
        repo.replace_chunks(doc["id"], ["v1 chunk a", "v1 chunk b"])
        repo.replace_chunks(doc["id"], ["v2 chunk unico"])

        assert repo.count_chunks(doc["id"]) == 1
        from db.database import connect

        with connect() as c:
            texto = c.execute(
                "SELECT texto FROM documento_chunks WHERE documento_id = %s", (doc["id"],)
            ).fetchone()[0]
        assert texto == "v2 chunk unico"

    def test_empty_chunks_deletes_and_returns_zero(self, repo):
        doc = _seed_extracted(repo, "EXP-C3")
        repo.replace_chunks(doc["id"], ["algo"])
        n = repo.replace_chunks(doc["id"], [])
        assert n == 0
        assert repo.count_chunks(doc["id"]) == 0

    def test_mismatched_lengths_raises(self, repo):
        doc = _seed_extracted(repo, "EXP-C4")
        with pytest.raises(ValueError, match="misma longitud"):
            repo.replace_chunks(doc["id"], ["a", "b"], paginas=[1])

    def test_chunk_index_matches_order(self, repo):
        doc = _seed_extracted(repo, "EXP-C5")
        repo.replace_chunks(doc["id"], ["primero", "segundo", "tercero"])
        from db.database import connect

        with connect() as c:
            rows = c.execute(
                "SELECT chunk_index, texto FROM documento_chunks "
                "WHERE documento_id = %s ORDER BY chunk_index",
                (doc["id"],),
            ).fetchall()
        assert [r[1] for r in rows] == ["primero", "segundo", "tercero"]
        assert [r[0] for r in rows] == [0, 1, 2]


class TestListChunksByLicitacion:
    def test_joins_tipo_filename_and_orders_documentally(self, repo):
        _insert_licitacion("EXP-CH1")
        repo.upsert_meta(
            "EXP-CH1",
            [
                DocumentoReferencia(tipo="technical", uri="https://x/ppt.pdf", filename="PPT.pdf"),
                DocumentoReferencia(tipo="legal", uri="https://x/pcap.pdf", filename="PCAP.pdf"),
            ],
        )
        pendientes = repo.list_pendientes()
        for p in pendientes:
            repo.mark_extracted(p["id"], texto=f"texto {p['tipo']}", sha256="h")
        tech = next(p for p in pendientes if p["tipo"] == "technical")
        legal = next(p for p in pendientes if p["tipo"] == "legal")
        repo.replace_chunks(tech["id"], ["ppt chunk 0"])
        repo.replace_chunks(legal["id"], ["pcap chunk 0", "pcap chunk 1"])

        chunks = repo.list_chunks_by_licitacion("EXP-CH1")

        assert [(c["tipo"], c["chunk_index"]) for c in chunks] == [
            ("legal", 0),
            ("legal", 1),
            ("technical", 0),
        ]
        assert chunks[0]["filename"] == "PCAP.pdf"
        assert chunks[0]["texto"] == "pcap chunk 0"

    def test_respects_limit(self, repo):
        doc = _seed_extracted(repo, "EXP-CH2")
        repo.replace_chunks(doc["id"], ["a", "b", "c"])
        assert len(repo.list_chunks_by_licitacion("EXP-CH2", limit=2)) == 2

    def test_empty_when_no_chunks(self, repo):
        _seed_extracted(repo, "EXP-CH3")
        assert repo.list_chunks_by_licitacion("EXP-CH3") == []


class TestListTextosByLicitacion:
    def test_returns_only_extracted_with_texto(self, repo):
        _insert_licitacion("EXP-T1")
        repo.upsert_meta(
            "EXP-T1",
            [
                DocumentoReferencia(tipo="legal", uri="https://x/pcap.pdf"),
                DocumentoReferencia(tipo="technical", uri="https://x/ppt.pdf"),
            ],
        )
        legal = next(p for p in repo.list_pendientes() if p["tipo"] == "legal")
        repo.mark_extracted(legal["id"], texto="contenido del PCAP", sha256="h")
        # el technical queda pending → no debe aparecer

        textos = repo.list_textos_by_licitacion("EXP-T1")

        assert len(textos) == 1
        assert textos[0]["tipo"] == "legal"
        assert textos[0]["texto"] == "contenido del PCAP"


# ── Reintento acotado de las descargas fallidas ─────────────────────────────


def _iso(momento: datetime) -> str:
    return momento.isoformat()


class TestCuandoTocaReintentarUnaDescarga:
    """La regla, sin BD: cuánto se espera entre dos intentos del mismo documento."""

    def test_un_enlace_que_no_vuelve_se_pide_siete_veces_en_un_mes(self):
        """Un lote al día: los intentos se espacian al doble y luego cada semana."""
        from db.repositories.documentos import _toca_reintentar_descarga

        alta = datetime(2026, 9, 1, 19, 0, tzinfo=UTC)
        lote = datetime(2026, 9, 2, 15, 0, tzinfo=UTC)
        ultimo_fallo = lote  # día 1: la fila estaba ``pending`` y falla
        dias_con_intento = [1]
        for dia in range(2, 31):
            lote += timedelta(days=1)
            if _toca_reintentar_descarga(_iso(alta), _iso(ultimo_fallo), lote):
                dias_con_intento.append(dia)
                ultimo_fallo = lote

        assert dias_con_intento == [1, 2, 4, 8, 15, 22, 29]

    def test_el_lote_siguiente_lo_reintenta_aunque_arranque_antes(self):
        """El cron no arranca a la misma hora: 12:10–17:05 UTC en septiembre de 2026."""
        from db.repositories.documentos import _toca_reintentar_descarga

        alta = datetime(2026, 9, 27, 19, 15, tzinfo=UTC)
        fallo = datetime(2026, 9, 28, 17, 18, tzinfo=UTC)

        assert _toca_reintentar_descarga(
            _iso(alta), _iso(fallo), datetime(2026, 9, 29, 12, 10, tzinfo=UTC)
        )

    def test_el_mismo_dia_no_se_repite(self):
        """La ficha bajo demanda falla a mediodía; el lote de esa tarde no insiste."""
        from db.repositories.documentos import _toca_reintentar_descarga

        alta = datetime(2026, 9, 27, 19, 15, tzinfo=UTC)
        fallo = datetime(2026, 9, 28, 11, 0, tzinfo=UTC)

        assert not _toca_reintentar_descarga(
            _iso(alta), _iso(fallo), datetime(2026, 9, 28, 15, 0, tzinfo=UTC)
        )

    def test_un_documento_que_llego_tarde_al_primer_intento_espera_una_semana(self):
        """Sin el techo esperaría lo que llevaba en cola, y el plazo se le pasaría."""
        from db.repositories.documentos import _toca_reintentar_descarga

        alta = datetime(2026, 9, 2, 19, 13, tzinfo=UTC)
        fallo = datetime(2026, 9, 25, 11, 37, tzinfo=UTC)

        assert not _toca_reintentar_descarga(_iso(alta), _iso(fallo), fallo + timedelta(days=6))
        assert _toca_reintentar_descarga(_iso(alta), _iso(fallo), fallo + timedelta(days=7))

    def test_lee_las_dos_grafias_que_hay_en_la_tabla(self):
        """``created_at`` lo escribe Postgres (``NOW()`` a texto) y ``updated_at``, Python."""
        from db.repositories.documentos import _toca_reintentar_descarga

        creado = "2026-09-26 19:24:13.241215+00"
        fallo = "2026-09-28T17:18:19.787544+00:00"

        assert not _toca_reintentar_descarga(
            creado, fallo, datetime(2026, 9, 29, 15, 0, tzinfo=UTC)
        )
        assert _toca_reintentar_descarga(creado, fallo, datetime(2026, 10, 1, 15, 0, tzinfo=UTC))

    @pytest.mark.parametrize("ilegible", ["", "ayer", None])
    def test_una_fecha_ilegible_no_reintenta(self, ilegible):
        from db.repositories.documentos import _toca_reintentar_descarga

        ahora = datetime(2026, 10, 1, 15, 0, tzinfo=UTC)

        assert not _toca_reintentar_descarga(ilegible, "2026-09-28T17:18:19+00:00", ahora)
        assert not _toca_reintentar_descarga("2026-09-26 19:24:13+00", ilegible, ahora)


class TestFalloAchacableALaFuente:
    """Solo se vuelve a pedir lo que falló al otro lado; lo que frenan las guardas, no."""

    @pytest.mark.parametrize(
        "detalle",
        [
            # Las cinco formas que había en producción el 2026-10-04, más la nueva.
            "descarga fallida: token caducado (500): Pinned HTTPS response status 500",
            "descarga fallida: Pinned HTTPS response status 500",
            "descarga fallida: Pinned HTTPS response status 500: el servlet de PLACSP "
            "no sirve este documento (NullPointerException)",
            "descarga fallida: Pinned HTTPS request failed",
            "descarga fallida: HTTPSConnectionPool(host='contrataciondelestado.es', port=443): "
            "Max retries exceeded with url: /FileSystem/servlet/GetDocumentByIdServlet",
        ],
    )
    def test_fallos_de_red_y_de_respuesta(self, detalle):
        from db.repositories.documentos import _fallo_achacable_a_la_fuente

        assert _fallo_achacable_a_la_fuente(detalle)

    @pytest.mark.parametrize(
        "detalle",
        [
            "descarga fallida: Descarga abortada: tamaño real supera 52,428,800 bytes.",
            "descarga fallida: Content-Length 99,999,999 bytes supera el límite de 52,428,800 bytes.",
            "descarga fallida: private network",
            "PDF corrupto o ilegible: Stream has ended unexpectedly",
            "Error inesperado: Pinned HTTPS request failed",
            "",
            None,
        ],
    )
    def test_guardas_propias_y_fallos_de_extraccion(self, detalle):
        from db.repositories.documentos import _fallo_achacable_a_la_fuente

        assert not _fallo_achacable_a_la_fuente(detalle)


def _insert_licitacion_con_plazo(
    id_externo: str, *, estado: str | None = "PUB", dias_hasta_limite: int | None = 10
) -> None:
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, fuente, fecha_extraccion, estado, fecha_limite_ts) "
            "VALUES (%s, %s, 'placsp', CURRENT_TIMESTAMP, %s, "
            "        now() + make_interval(days => %s))",
            (id_externo, f"Contrato {id_externo}", estado, dias_hasta_limite),
        )


_FALLO_DE_LA_FUENTE = (
    "descarga fallida: Pinned HTTPS response status 500: el servlet de PLACSP "
    "no sirve este documento (NullPointerException)"
)


def _documento_fallido(
    repo,
    licitacion_id: str,
    *,
    detalle: str = _FALLO_DE_LA_FUENTE,
    creado_hace: timedelta = timedelta(days=3),
    fallo_hace: timedelta = timedelta(days=2),
) -> int:
    """Un documento en ``error`` con las fechas de alta y de último intento dadas."""
    from db.database import connect

    repo.upsert_meta(
        licitacion_id,
        [DocumentoReferencia(tipo="legal", uri=f"https://x/{licitacion_id}.pdf", source_hash="H1")],
    )
    documento_id = int(repo.list_by_licitacion(licitacion_id)[0]["id"])
    repo.mark_error(documento_id, error_detail=detalle)
    ahora = datetime.now(UTC)
    with connect() as c:
        c.execute(
            "UPDATE documentos SET created_at = %s, updated_at = %s WHERE id = %s",
            (_iso(ahora - creado_hace), _iso(ahora - fallo_hace), documento_id),
        )
    return documento_id


class TestRevivirDescargasFallidas:
    """Hasta ahora un fallo de descarga solo volvía a ``pending`` si cambiaba la URI.

    Un corte de red o un enlace del servlet que vuelve a responder con la misma
    URI —10 de los 27 expedientes abiertos con documentos en error que se
    probaron el 2026-10-04— no se reintentaban nunca en el lote nocturno.
    """

    def test_revive_un_fallo_de_la_fuente_con_el_plazo_abierto(self, repo):
        _insert_licitacion_con_plazo("EXP-RV1")
        documento_id = _documento_fallido(repo, "EXP-RV1")

        assert repo.revivir_descargas_fallidas() == 1

        fila = repo.get(documento_id)
        assert fila["status"] == "pending"
        assert fila["error_detail"] is None
        assert [p["id"] for p in repo.list_pendientes()] == [documento_id]

    def test_no_revive_antes_de_que_venza_la_espera(self, repo):
        _insert_licitacion_con_plazo("EXP-RV2")
        documento_id = _documento_fallido(repo, "EXP-RV2", fallo_hace=timedelta(hours=2))

        assert repo.revivir_descargas_fallidas() == 0
        assert repo.get(documento_id)["status"] == "error"

    def test_la_fila_revivida_que_vuelve_a_fallar_espera_mas(self, repo):
        """El mismo día no se revive dos veces: el fallo nuevo pone el reloj a cero."""
        _insert_licitacion_con_plazo("EXP-RV3")
        documento_id = _documento_fallido(repo, "EXP-RV3")
        assert repo.revivir_descargas_fallidas() == 1
        repo.mark_error(documento_id, error_detail=_FALLO_DE_LA_FUENTE)

        assert repo.revivir_descargas_fallidas() == 0
        assert repo.get(documento_id)["status"] == "error"

    def test_no_revive_con_el_plazo_de_ofertas_vencido(self, repo):
        _insert_licitacion_con_plazo("EXP-RV4", dias_hasta_limite=-1)
        documento_id = _documento_fallido(repo, "EXP-RV4")

        assert repo.revivir_descargas_fallidas() == 0
        assert repo.get(documento_id)["status"] == "error"

    def test_no_revive_sin_plazo_conocido(self, repo):
        """El plazo es lo que acota los reintentos: sin fecha no hay cota."""
        _insert_licitacion_con_plazo("EXP-RV5", dias_hasta_limite=None)
        documento_id = _documento_fallido(repo, "EXP-RV5")

        assert repo.revivir_descargas_fallidas() == 0
        assert repo.get(documento_id)["status"] == "error"

    def test_no_revive_un_expediente_cerrado(self, repo):
        """Anulado antes de que venza el plazo: ya no hay a qué presentarse."""
        _insert_licitacion_con_plazo("EXP-RV6", estado="ANUL")
        documento_id = _documento_fallido(repo, "EXP-RV6")

        assert repo.revivir_descargas_fallidas() == 0
        assert repo.get(documento_id)["status"] == "error"

    def test_no_revive_lo_que_frenaron_nuestras_guardas(self, repo):
        """Un fichero de más de 50 MB lo seguirá siendo: bajarlo otra vez no arregla nada."""
        _insert_licitacion_con_plazo("EXP-RV7")
        documento_id = _documento_fallido(
            repo,
            "EXP-RV7",
            detalle="descarga fallida: Descarga abortada: tamaño real supera 52,428,800 bytes.",
        )

        assert repo.revivir_descargas_fallidas() == 0
        assert repo.get(documento_id)["status"] == "error"

    def test_no_revive_un_fallo_de_extraccion(self, repo):
        _insert_licitacion_con_plazo("EXP-RV8")
        documento_id = _documento_fallido(
            repo, "EXP-RV8", detalle="PDF corrupto o ilegible: Stream has ended unexpectedly"
        )

        assert repo.revivir_descargas_fallidas() == 0
        assert repo.get(documento_id)["status"] == "error"


class TestRepararLetrasCambiadas:
    """``ids_con_huella`` y ``reescribir_texto``: la reparación de lo ya guardado."""

    def _extraido(self, repo, id_externo: str, paginas: list[str]) -> int:
        _insert_licitacion(id_externo)
        repo.upsert_meta(
            id_externo,
            [DocumentoReferencia(tipo="legal", uri=f"https://x/{id_externo}", source_hash="h")],
        )
        doc_id = int(repo.list_pendientes()[0]["id"])
        repo.mark_extracted(doc_id, texto="\n".join(paginas), sha256="h", pages=paginas)
        return doc_id

    def test_preselecciona_por_tramo_y_reescribe_sin_tocar_offsets(self, repo):
        from db.database import connect
        from shared.letras_cambiadas import HUELLA_SQL

        afectado = self._extraido(repo, "EXP-LC1", ["La ClÆusula", "segœn los tØrminos"])
        sano = self._extraido(repo, "EXP-LC2", ["La Cláusula sana"])
        with connect() as c:
            c.execute(
                "INSERT INTO documento_chunks (documento_id, chunk_index, texto) VALUES (%s, 0, 'x')",
                (afectado,),
            )

        tope = repo.max_documento_id() + 1
        assert repo.ids_con_huella(HUELLA_SQL, desde_id=0, hasta_id=tope) == [afectado]
        assert repo.ids_con_huella(HUELLA_SQL, desde_id=afectado + 1, hasta_id=tope) == []
        offsets_antes = [(p["start_offset"], p["end_offset"]) for p in repo.list_pages(afectado)]

        repo.reescribir_texto(
            afectado,
            texto="La Cláusula\nsegún los términos",
            paginas={1: "La Cláusula", 2: "según los términos"},
        )

        paginas = repo.list_pages(afectado)
        assert [p["texto"] for p in paginas] == ["La Cláusula", "según los términos"]
        assert [(p["start_offset"], p["end_offset"]) for p in paginas] == offsets_antes
        assert repo.get(afectado)["texto"] == "La Cláusula\nsegún los términos"
        # Los trozos se hicieron con el texto viejo: el job de embeddings los rehace.
        assert repo.count_chunks(afectado) == 0
        assert [p["texto"] for p in repo.list_pages(sano)] == ["La Cláusula sana"]


class TestReencolarSinTexto:
    """Los PDF ``sin_texto`` anteriores al OCR del runner vuelven a ``pending``."""

    def _sin_texto(self, repo, id_externo: str, leido: str) -> int:
        from db.database import connect

        _insert_licitacion(id_externo)
        repo.upsert_meta(
            id_externo,
            [DocumentoReferencia(tipo="legal", uri=f"https://x/{id_externo}", source_hash="h")],
        )
        doc_id = int(repo.list_pendientes()[0]["id"])
        with connect() as c:
            c.execute(
                "UPDATE documentos SET status = 'sin_texto', fetched_at = %s WHERE id = %s",
                (leido, doc_id),
            )
        return doc_id

    def test_solo_los_leidos_antes_del_ocr(self, repo):
        viejo = self._sin_texto(repo, "EXP-ST1", "2026-08-20T10:00:00+00:00")
        reciente = self._sin_texto(repo, "EXP-ST2", "2026-10-31T10:00:00+00:00")

        assert repo.reencolar_sin_texto(antes_de="2026-09-08", aplicar=False) == 1
        assert repo.get(viejo)["status"] == "sin_texto"  # contar no escribe

        assert repo.reencolar_sin_texto(antes_de="2026-09-08", aplicar=True) == 1
        assert repo.get(viejo)["status"] == "pending"
        assert repo.get(reciente)["status"] == "sin_texto"
        assert repo.reencolar_sin_texto(antes_de="2026-09-08", aplicar=True) == 0
