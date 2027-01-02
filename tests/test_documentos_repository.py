"""``db/repositories/documentos.py`` contra Postgres."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
import requests

from db.database import DocumentoReferencia, connect
from db.repositories.documentos import (
    PREFIJO_HASH_ANUNCIO_TED,
    RECHAZO_DEL_CORTAFUEGOS,
    SIN_TURNO_DE_OCR,
    DocumentosRepository,
    _fallo_achacable_a_la_fuente,
    _toca_reintentar_descarga,
)
from scraper.document_fetcher import fetch_and_extract
from tests.escenarios import sembrar_licitacion

_VECTOR = [0.1] * 384


@pytest.fixture()
def repo(tmp_db):
    return DocumentosRepository()


def _licitacion(id_externo: str, *, plazo_en_dias: int | None = None, **campos: Any) -> None:
    """Un expediente sin estado, plazo ni tecnología salvo que ``campos`` los ponga."""
    if plazo_en_dias is not None:
        campos["fecha_limite_ts"] = datetime.now(UTC) + timedelta(days=plazo_en_dias)
    sembrar_licitacion(
        id_externo, f"Contrato {id_externo}", **{"estado": None, "fecha_limite": None, **campos}
    )


def _ref(uri: str = "https://x/pcap.pdf", tipo: str = "legal", **campos: Any) -> Any:
    return DocumentoReferencia(tipo=tipo, uri=uri, **campos)


def _con_documentos(repo, id_externo: str, *refs: Any, **campos: Any) -> list[int]:
    """Siembra el expediente con sus documentos y devuelve los ids, en el orden de ``refs``."""
    _licitacion(id_externo, **campos)
    repo.upsert_meta(id_externo, refs)
    ids = {d["uri"]: d["id"] for d in repo.list_by_licitacion(id_externo)}
    return [ids[ref.uri] for ref in refs]


def _extraido(repo, id_externo: str, *paginas: str, **campos: Any) -> int:
    [doc_id] = _con_documentos(repo, id_externo, _ref(f"https://x/{id_externo}.pdf"), **campos)
    repo.mark_extracted(doc_id, texto="\n".join(paginas), sha256="h", pages=list(paginas))
    return doc_id


def _set(documento_id: int, **columnas: str) -> None:
    """Fuerza columnas de la fila: los tests de orden no dependen del reloj."""
    with connect() as c:
        for columna, valor in columnas.items():
            c.execute(
                f"UPDATE documentos SET {columna} = %s WHERE id = %s",  # noqa: S608 -- columna fijada por el test
                (valor, documento_id),
            )


class TestUpsertMetaBatch:
    """``upsert_meta_batch``: lo que escribe la ingesta, una conexión por flush."""

    def test_escribe_varias_licitaciones_como_upsert_meta(self, repo):
        _licitacion("EXP-1")
        _licitacion("EXP-2")

        fallos = repo.upsert_meta_batch(
            {
                "EXP-1": [_ref("https://x/1.pdf")],
                "EXP-2": [_ref("https://x/2.pdf"), _ref("https://x/2t.pdf", "technical")],
                "EXP-VACIA": [],
            }
        )

        assert fallos == {}
        assert {(d["licitacion_id"], d["uri"]) for d in repo.list_pendientes()} == {
            ("EXP-1", "https://x/1.pdf"),
            ("EXP-2", "https://x/2.pdf"),
            ("EXP-2", "https://x/2t.pdf"),
        }

    def test_reingesta_en_lote_refresca_por_hash_sin_duplicar(self, repo):
        _licitacion("EXP-1")
        for token in (1, 2):
            repo.upsert_meta_batch({"EXP-1": [_ref(f"https://x/d?t={token}", source_hash="H")]})

        assert [d["uri"] for d in repo.list_pendientes()] == ["https://x/d?t=2"]

    def test_una_licitacion_que_falla_no_deja_sin_documentos_a_las_demas(self, repo):
        """La FK hace fallar la escritura conjunta; el reintento va una a una."""
        _licitacion("EXP-1")

        fallos = repo.upsert_meta_batch(
            {"EXP-1": [_ref("https://x/si.pdf")], "EXP-NO-EXISTE": [_ref("https://x/no.pdf")]}
        )

        assert set(fallos) == {"EXP-NO-EXISTE"}
        assert [d["uri"] for d in repo.list_pendientes()] == ["https://x/si.pdf"]


class TestUpsertMeta:
    def test_inserts_new_documentos_as_pending(self, repo):
        _licitacion("EXP-1")
        refs = [_ref(filename="PCAP.pdf"), _ref("https://x/ptt.pdf", "technical")]

        assert repo.upsert_meta("EXP-1", refs) == 2
        assert {(p["uri"], p["tipo"], p["filename"]) for p in repo.list_pendientes()} == {
            ("https://x/pcap.pdf", "legal", "PCAP.pdf"),
            ("https://x/ptt.pdf", "technical", None),
        }

    def test_empty_refs_is_noop(self, repo):
        _licitacion("EXP-1")
        assert repo.upsert_meta("EXP-1", []) == 0
        assert repo.list_pendientes() == []

    def test_reingesta_no_duplica_ni_resetea_status(self, repo):
        [doc_id] = _con_documentos(repo, "EXP-1", _ref())
        repo.mark_extracted(doc_id, texto="contenido del pliego", sha256="abc123")

        repo.upsert_meta("EXP-1", [_ref()])

        assert repo.list_pendientes() == []
        assert [d["id"] for d in repo.list_by_licitacion("EXP-1")] == [doc_id]
        row = repo.get(doc_id)
        assert (row["status"], row["texto"]) == ("extracted", "contenido del pliego")

    def test_distintas_licitaciones_mismo_uri_no_colisionan(self, repo):
        _con_documentos(repo, "EXP-1", _ref())
        _con_documentos(repo, "EXP-2", _ref())

        assert len(repo.list_pendientes()) == 2

    def test_reingesta_sin_cambios_no_toca_la_fila(self, repo):
        """``updated_at`` de una fila en ``error`` es su último intento, y de él
        cuelga la espera del reintento: la PSCP relee las mismas fichas cada ~4 h."""
        ref = _ref(filename="PCAP.pdf", source_hash="H1")
        [doc_id] = _con_documentos(repo, "EXP-1", ref)
        repo.mark_error(doc_id, error_detail="descarga fallida: Pinned HTTPS request failed")
        antes = repo.get(doc_id)

        repo.upsert_meta("EXP-1", [ref])

        despues = repo.get(doc_id)
        assert despues["updated_at"] == antes["updated_at"]
        assert despues["status"] == "error"


class TestUpsertMetaIdentidadEstable:
    """Identidad por ``(licitacion_id, tipo, source_hash)``: los enlaces de PLACSP
    llevan un token que la plataforma re-emite, así que la URI no identifica."""

    @pytest.mark.parametrize(
        ("error", "status"),
        [
            (None, "pending"),
            ("descarga fallida: token caducado (500): 500", "pending"),
            # Un formato ilegible lo seguirá siendo: revivirlo se comería el lote diario.
            ("content-type no soportado: 'application/zip'", "error"),
        ],
        ids=["pendiente", "revive-la-descarga", "no-revive-la-extraccion"],
    )
    def test_rotacion_de_token_refresca_en_vez_de_duplicar(self, repo, error, status):
        [doc_id] = _con_documentos(repo, "EXP-1", _ref("https://x/doc?token=V", source_hash="H1"))
        if error:
            repo.mark_error(doc_id, error_detail=error)

        repo.upsert_meta(
            "EXP-1", [_ref("https://x/doc?token=N", source_hash="H1", filename="PCAP.pdf")]
        )

        [fila] = repo.list_by_licitacion("EXP-1")
        assert (fila["id"], fila["uri"]) == (doc_id, "https://x/doc?token=N")
        assert (fila["filename"], fila["status"]) == ("PCAP.pdf", status)
        assert repo.get(doc_id)["error_detail"] == (error if status == "error" else None)

    def test_rotacion_conserva_el_texto_ya_extraido(self, repo):
        """Mismo hash = mismo contenido: re-extraer sería tirar trabajo bueno."""
        [doc_id] = _con_documentos(repo, "EXP-1", _ref("https://x/doc?token=V", source_hash="H1"))
        repo.mark_extracted(doc_id, texto="cláusulas del pliego", sha256="abc")

        repo.upsert_meta("EXP-1", [_ref("https://x/doc?token=N", source_hash="H1")])

        fila = repo.get(doc_id)
        assert (fila["status"], fila["texto"]) == ("extracted", "cláusulas del pliego")
        assert fila["uri"] == "https://x/doc?token=N"

    @pytest.mark.parametrize(
        ("uri", "tipo"),
        [
            ("https://x/doc?t=V", "legal"),
            # Casa solo por URI: la fila no puede quedarse con el tipo viejo y el hash nuevo.
            ("https://x/doc?t=V", "technical"),
            # Token ya rotado: se adopta porque es la única de su tipo.
            ("https://x/doc?t=N", "legal"),
        ],
        ids=["misma-uri", "corrige-el-tipo", "tipo-unico"],
    )
    def test_adopta_la_identidad_de_una_fila_sin_hash(self, repo, uri, tipo):
        [doc_id] = _con_documentos(repo, "EXP-1", _ref("https://x/doc?t=V"))

        repo.upsert_meta("EXP-1", [_ref(uri, tipo, source_hash="H1", filename="PCAP.pdf")])

        [fila] = repo.list_by_licitacion("EXP-1")
        assert (fila["id"], fila["uri"], fila["tipo"]) == (doc_id, uri, tipo)
        assert fila["filename"] == "PCAP.pdf"
        assert repo.get(doc_id)["source_hash"] == "H1"

    def test_no_adopta_cuando_el_mapeo_es_ambiguo(self, repo):
        """Con dos filas sin hash del mismo tipo se inserta, en vez de adivinar."""
        _con_documentos(repo, "EXP-1", _ref("https://x/a?token=V1"), _ref("https://x/b?token=V2"))

        repo.upsert_meta("EXP-1", [_ref("https://x/a?token=NUEVO", source_hash="H1")])

        uris = {f["uri"] for f in repo.list_by_licitacion("EXP-1")}
        assert uris == {"https://x/a?token=V1", "https://x/b?token=V2", "https://x/a?token=NUEVO"}

    def test_varios_documentos_del_mismo_tipo_conviven(self, repo):
        _licitacion("EXP-1")
        anexos = [_ref(f"https://x/{i}", "additional", source_hash=f"H{i}") for i in range(3)]

        assert repo.upsert_meta("EXP-1", anexos) == 3
        assert len(repo.list_by_licitacion("EXP-1")) == 3

    def test_no_adopta_una_fila_ya_extraida(self, repo):
        """Un pliego sustituido no puede heredar el texto del anterior: el asistente
        citaría el viejo mientras la ficha enlaza al nuevo."""
        [vieja] = _con_documentos(repo, "EXP-1", _ref("https://x/pcap-v1?token=V"))
        repo.mark_extracted(vieja, texto="PCAP versión 1", sha256="abc")

        repo.upsert_meta("EXP-1", [_ref("https://x/pcap-v2?token=N", source_hash="H2")])

        filas = repo.list_by_licitacion("EXP-1")
        assert len(filas) == 2, "el pliego corregido debe entrar como fila nueva"
        anterior = repo.get(vieja)
        assert (anterior["texto"], anterior["source_hash"]) == ("PCAP versión 1", None)
        nueva = next(f for f in filas if f["id"] != vieja)
        assert nueva["status"] == "pending"

    def test_referencia_repetida_en_el_mismo_lote_no_duplica(self, repo):
        _licitacion("EXP-1")
        ref = _ref(source_hash="H1")

        repo.upsert_meta("EXP-1", [ref, ref])

        assert len(repo.list_by_licitacion("EXP-1")) == 1


_ANUNCIO_TED = {"source_hash": f"{PREFIJO_HASH_ANUNCIO_TED}123456-2026"}


class TestListPendientes:
    def test_respects_limit(self, repo):
        _con_documentos(repo, "EXP-1", _ref(), _ref("https://x/b.pdf", "technical"))
        assert len(repo.list_pendientes(limit=1)) == 1

    def test_excludes_non_pending(self, repo):
        [doc_id] = _con_documentos(repo, "EXP-1", _ref())
        repo.mark_error(doc_id, error_detail="descarga fallida")
        assert repo.list_pendientes() == []

    @pytest.mark.parametrize(
        ("delante", "ref_delante", "detras", "ref_detras"),
        [
            ({"tecnologia": "SAP"}, _ref(), {}, _ref()),
            ({"ml_tecnologias": "ORACLE,SAP"}, _ref(), {}, _ref()),
            ({}, _ref(), {"tecnologia": "SAP"}, _ref(tipo="additional")),
            # De un expediente vivo se baja todo, también los anexos.
            (
                {"estado": "PUB", "plazo_en_dias": 10},
                _ref(tipo="additional"),
                {"tecnologia": "SAP"},
                _ref(),
            ),
            # Es ``additional`` sin ser un anexo: el único documento de un TED sin pareja.
            (
                {},
                _ref(tipo="additional", **_ANUNCIO_TED),
                {"tecnologia": "SAP"},
                _ref(tipo="additional"),
            ),
        ],
        ids=["tecnologia", "ml-tecnologias", "pliego", "plazo-abierto", "anuncio-ted"],
    )
    def test_la_prioridad_manda_sobre_la_fecha_de_alta(
        self, repo, delante, ref_delante, detras, ref_detras
    ):
        [antiguo] = _con_documentos(repo, "EXP-DELANTE", ref_delante, **delante)
        _set(antiguo, created_at="2020-01-01T00:00:00+00:00")
        _con_documentos(repo, "EXP-DETRAS", ref_detras, **detras)

        orden = [p["licitacion_id"] for p in repo.list_pendientes()]
        assert orden == ["EXP-DELANTE", "EXP-DETRAS"]

    def test_newest_first_within_same_priority_tier(self, repo):
        """Los enlaces de PLACSP caducan: el backlog viejo va al final."""
        [nuevo] = _con_documentos(repo, "EXP-NEW", _ref())
        [viejo] = _con_documentos(repo, "EXP-OLD", _ref())
        _set(viejo, created_at="2020-01-01T00:00:00+00:00")
        _set(nuevo, created_at="2026-08-04T00:00:00+00:00")

        assert [p["id"] for p in repo.list_pendientes()] == [nuevo, viejo]


_SERVLET = "https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet"
_EN_SERVLET = f"{_SERVLET}?cifrado=C&DocumentIdParam=D1"


class TestPliegoSinPublicar:
    """PLACSP anuncia los pliegos (``DOC_CN``) antes de servirlos (``DOC_CD``): hasta
    entonces el servlet contesta 500 a unos enlaces que después no cambian."""

    def test_no_entra_en_el_lote_hasta_que_se_publica_el_pliego(self, repo):
        _con_documentos(repo, "EXP-1", _ref(_EN_SERVLET), estado="PUB", tipos_anuncio="DOC_CN")
        assert repo.list_pendientes() == []

        with connect() as c:
            c.execute("UPDATE licitaciones SET tipos_anuncio = 'DOC_CD,DOC_CN'")

        assert [p["licitacion_id"] for p in repo.list_pendientes()] == ["EXP-1"]

    @pytest.mark.parametrize(
        ("estado", "tipos_anuncio", "uri"),
        [
            # Sin el dato no se presume nada.
            ("PUB", None, _EN_SERVLET),
            # Un adjudicado sin anuncio de pliegos sí sirve sus documentos.
            ("ADJ", "DOC_CAN_ADJ,DOC_CN", _EN_SERVLET),
            # Con solo el anuncio previo hay expedientes con sus documentos extraídos.
            ("PRE", "DOC_PIN", _EN_SERVLET),
            # Alojado fuera del servlet: no depende de que PLACSP publique nada.
            ("PUB", "DOC_CN", "https://contratacion.ejemplo.es/pliegos/pcap.pdf"),
        ],
    )
    def test_el_resto_de_casos_sigue_en_el_lote(self, repo, estado, tipos_anuncio, uri):
        _con_documentos(repo, "EXP-1", _ref(uri), estado=estado, tipos_anuncio=tipos_anuncio)

        assert [p["licitacion_id"] for p in repo.list_pendientes()] == ["EXP-1"]

    @pytest.mark.parametrize(
        ("tipos_anuncio", "status", "sin_publicar"),
        [
            ("DOC_CN", "pending", True),
            # El 500 de esa ventana no fue un enlace caducado: la ficha tiene que decirlo.
            ("DOC_CN", "error", True),
            # Si tenemos el texto, PLACSP lo sirvió.
            ("DOC_CN", "extracted", False),
            ("DOC_CD,DOC_CN", "pending", False),
        ],
    )
    def test_la_ficha_los_recibe_marcados(self, repo, tipos_anuncio, status, sin_publicar):
        ids = _con_documentos(
            repo,
            "EXP-1",
            _ref(_EN_SERVLET),
            _ref(f"{_SERVLET}?cifrado=C&DocumentIdParam=D2", "technical"),
            estado="PUB",
            tipos_anuncio=tipos_anuncio,
        )
        for doc_id in ids:
            if status == "error":
                repo.mark_error(doc_id, error_detail="descarga fallida: token caducado (500): 500")
            elif status == "extracted":
                repo.mark_extracted(doc_id, texto="cláusulas", sha256="abc")

        marcas = [f["sin_publicar"] for f in repo.list_by_licitacion("EXP-1")]
        assert marcas == [sin_publicar, sin_publicar]


class TestRechazoDelCortafuegos:
    """La ficha dice «PLACSP lo rechazó» solo si la fila lleva lo que escribe el fetcher."""

    def test_el_rechazo_que_guarda_el_fetcher_va_marcado(self, repo):
        _con_documentos(repo, "EXP-1", _ref(_EN_SERVLET))
        [doc] = repo.list_by_licitacion("EXP-1")
        assert doc["rechazado"] is False
        # El error con el texto exacto lo prueba ``test_document_fetcher``; aquí,
        # que el ``error_detail`` que deja ``fetch_and_extract`` casa con la marca.
        rechazo = requests.HTTPError(f"Pinned HTTPS response status 200: {RECHAZO_DEL_CORTAFUEGOS}")
        with patch("scraper.document_fetcher._download_bytes", side_effect=rechazo):
            assert fetch_and_extract(dict(doc)) == "error"

        assert repo.list_by_licitacion("EXP-1")[0]["rechazado"] is True

    def test_otro_error_de_descarga_no_va_marcado(self, repo):
        [doc_id] = _con_documentos(repo, "EXP-1", _ref(_EN_SERVLET))
        repo.mark_error(doc_id, error_detail="descarga fallida: token caducado (500): 500")

        assert repo.list_by_licitacion("EXP-1")[0]["rechazado"] is False


class TestListByLicitacion:
    def test_solo_los_suyos_y_en_orden_documental(self, repo):
        """PCAP, PPT y adicionales, sin importar en qué orden los devolviera el CODICE."""
        _con_documentos(
            repo,
            "EXP-1",
            _ref("https://x/anexo.pdf", "additional"),
            _ref("https://x/ppt.pdf", "technical"),
            _ref(filename="PCAP.pdf"),
        )
        _con_documentos(repo, "EXP-2", _ref("https://x/otro.pdf"))

        items = repo.list_by_licitacion("EXP-1")

        assert [(i["tipo"], i["uri"]) for i in items] == [
            ("legal", "https://x/pcap.pdf"),
            ("technical", "https://x/ppt.pdf"),
            ("additional", "https://x/anexo.pdf"),
        ]
        assert (items[0]["filename"], items[0]["status"]) == ("PCAP.pdf", "pending")
        assert "texto" not in items[0]

    def test_dentro_de_un_tipo_gana_el_mas_reciente(self, repo):
        """La copia vieja es justo la que ya ha caducado."""
        nuevo, viejo = _con_documentos(
            repo, "EXP-1", _ref("https://x/p?token=nuevo"), _ref("https://x/p?token=viejo")
        )
        _set(viejo, created_at="2026-01-01T00:00:00Z")
        _set(nuevo, created_at="2026-08-01T00:00:00Z")

        assert [i["id"] for i in repo.list_by_licitacion("EXP-1")] == [nuevo, viejo]

    def test_vacia_sin_documentos_o_sin_licitacion(self, repo):
        _licitacion("EXP-1")
        assert repo.list_by_licitacion("EXP-1") == []
        assert repo.list_by_licitacion("NOPE-DOC") == []


class TestMarkTransitions:
    def test_mark_downloaded_sets_metadata(self, repo):
        [doc_id] = _con_documentos(repo, "EXP-1", _ref())

        repo.mark_downloaded(
            doc_id, filename="d.pdf", content_type="application/pdf", size_bytes=1234, sha256="h1"
        )

        row = repo.get(doc_id)
        assert (row["status"], row["size_bytes"], row["sha256"]) == ("downloaded", 1234, "h1")
        assert row["fetched_at"] is not None

    def test_mark_extracted_sanea_nul_y_surrogates_sin_descuadrar_paginas(self, repo):
        """Un NUL o un surrogate suelto tumban el UPDATE entero."""
        doc_id = _extraido(repo, "EXP-1", "P\x00l\x00i\x00e\x00g\x00o", "importe \udbc0 euros")

        row = repo.get(doc_id)
        assert row["status"] == "extracted"
        assert row["texto"] == "Pliego\nimporte � euros"
        guardadas = repo.paginas_de([doc_id])[doc_id]
        assert [p["texto"] for p in guardadas] == ["Pliego", "importe � euros"]
        assert [row["texto"][p["start_offset"] : p["end_offset"]] for p in guardadas] == [
            p["texto"] for p in guardadas
        ]
        assert repo.inicios_de_pagina(doc_id) == [
            (p["start_offset"], p["page_number"]) for p in guardadas
        ]

    def test_mark_error_sets_detail_and_truncates(self, repo):
        [doc_id] = _con_documentos(repo, "EXP-1", _ref())

        repo.mark_error(doc_id, error_detail="x" * 5000)

        row = repo.get(doc_id)
        assert (row["status"], len(row["error_detail"])) == ("error", 2000)

    def test_get_returns_none_for_unknown_id(self, repo):
        assert repo.get(999999) is None


class TestListExtractedWithoutChunks:
    def test_lo_abierto_va_delante_y_despues_lo_mas_reciente(self, repo):
        viejo = _extraido(repo, "EXP-VIEJO", "a")
        abierto = _extraido(repo, "EXP-ABIERTO", "a", plazo_en_dias=5)
        reciente = _extraido(repo, "EXP-RECIENTE", "a")
        for dia, doc_id in enumerate([viejo, abierto, reciente], start=1):
            _set(doc_id, updated_at=f"2026-10-0{dia}T00:00:00+00:00")

        orden = [c["id"] for c in repo.list_extracted_without_chunks()]

        assert orden == [abierto, reciente, viejo]
        # Lo que cuenta el healthcheck: solo lo abierto y solo si ya esperó.
        assert repo.abiertos_sin_trocear("2026-10-03T00:00:00+00:00") == 1
        assert repo.abiertos_sin_trocear("2026-10-01T00:00:00+00:00") == 0
        repo.replace_chunks(abierto, ["texto"])
        # Uno en blanco no tendrá chunks nunca: no es un pendiente.
        blanco = _extraido(repo, "EXP-BLANCO", " \n\t", plazo_en_dias=5)
        _set(blanco, updated_at="2026-10-01T00:00:00+00:00")
        assert repo.abiertos_sin_trocear("2026-10-03T00:00:00+00:00") == 0

    def test_ni_los_troceados_ni_los_que_fallaron(self, repo):
        repo.replace_chunks(_extraido(repo, "EXP-1", "a"), ["chunk uno"])
        [fallido] = _con_documentos(repo, "EXP-2", _ref())
        repo.mark_error(fallido, error_detail="fallo")

        assert repo.list_extracted_without_chunks() == []


class TestReplaceChunks:
    def test_reemplaza_los_anteriores_y_numera_en_orden(self, repo):
        doc_id = _extraido(repo, "EXP-1", "a")

        for textos in (["primero", "segundo", "tercero"], ["v2 chunk unico"], []):
            assert repo.replace_chunks(doc_id, textos) == len(textos)
            assert repo.textos_de_chunks(doc_id) == textos
            # Los vectores de la pasada anterior cayeron con el texto del que salieron.
            assert repo.chunks_por_version() == []
            repo.guardar_vectores(doc_id, [_VECTOR] * len(textos), embedding_version="v-test")
            chunks = repo.list_chunks_by_licitacion("EXP-1")
            assert [(c["chunk_index"], c["texto"]) for c in chunks] == list(enumerate(textos))

    def test_mismatched_lengths_raises(self, repo):
        doc_id = _extraido(repo, "EXP-1", "a")
        with pytest.raises(ValueError, match="misma longitud"):
            repo.replace_chunks(doc_id, ["a", "b"], paginas=[1])

    def test_un_vector_guardado_junto_al_texto_sigue_valiendo_al_asistente(self, repo):
        """Ya no se escribe en ``documento_chunks``, pero lo que hay se lee."""
        doc_id = _extraido(repo, "EXP-1", "a")
        repo.replace_chunks(doc_id, ["penalidades"])
        assert repo.search_chunks_by_embedding("EXP-1", _VECTOR) == []
        with connect() as c:
            c.execute(
                "UPDATE documento_chunks SET embedding = %s::vector, embedding_version = 'v1' "
                "WHERE documento_id = %s",
                (str(_VECTOR), doc_id),
            )

        (hit,) = repo.search_chunks_by_embedding("EXP-1", _VECTOR, embedding_version="v1")

        assert (hit["texto"], hit["embedding_version"]) == ("penalidades", "v1")
        assert hit["score"] == pytest.approx(1.0)


def test_chunks_y_textos_de_una_licitacion_en_orden_documental(repo):
    tech, legal, _pendiente = _con_documentos(
        repo,
        "EXP-1",
        _ref("https://x/ppt.pdf", "technical", filename="PPT.pdf"),
        _ref(filename="PCAP.pdf"),
        _ref("https://x/anexo.pdf", "additional"),
    )
    repo.mark_extracted(tech, texto="contenido del PPT", sha256="h")
    repo.mark_extracted(legal, texto="contenido del PCAP", sha256="h")
    repo.replace_chunks(tech, ["ppt chunk 0"])
    repo.replace_chunks(legal, ["pcap chunk 0", "pcap chunk 1"])

    chunks = repo.list_chunks_by_licitacion("EXP-1")

    assert [(c["tipo"], c["chunk_index"], c["filename"], c["texto"]) for c in chunks] == [
        ("legal", 0, "PCAP.pdf", "pcap chunk 0"),
        ("legal", 1, "PCAP.pdf", "pcap chunk 1"),
        ("technical", 0, "PPT.pdf", "ppt chunk 0"),
    ]
    assert len(repo.list_chunks_by_licitacion("EXP-1", limit=2)) == 2
    # El que sigue ``pending`` no tiene texto que dar.
    assert [(t["tipo"], t["texto"]) for t in repo.list_textos_by_licitacion("EXP-1")] == [
        ("legal", "contenido del PCAP"),
        ("technical", "contenido del PPT"),
    ]


class TestCuandoTocaReintentarUnaDescarga:
    def test_un_enlace_que_no_vuelve_se_pide_siete_veces_en_un_mes(self):
        """Un lote al día: los intentos se espacian al doble y luego cada semana."""
        alta = datetime(2026, 9, 1, 19, 0, tzinfo=UTC).isoformat()
        lote = datetime(2026, 9, 2, 15, 0, tzinfo=UTC)
        ultimo_fallo = lote  # día 1: la fila estaba ``pending`` y falla
        dias_con_intento = [1]
        for dia in range(2, 31):
            lote += timedelta(days=1)
            if _toca_reintentar_descarga(alta, ultimo_fallo.isoformat(), lote):
                dias_con_intento.append(dia)
                ultimo_fallo = lote

        assert dias_con_intento == [1, 2, 4, 8, 15, 22, 29]

    @pytest.mark.parametrize(
        ("alta", "fallo", "ahora", "toca"),
        [
            # El cron no arranca a la misma hora: el lote siguiente reintenta aunque sea antes.
            ("2026-09-27T19:15:00+00:00", "2026-09-28T17:18:00+00:00", "2026-09-29T12:10", True),
            # La ficha bajo demanda falla a mediodía; el lote de esa tarde no insiste.
            ("2026-09-27T19:15:00+00:00", "2026-09-28T11:00:00+00:00", "2026-09-28T15:00", False),
            # Llegó tarde a su primer intento: espera una semana, no lo que llevaba en cola.
            ("2026-09-02T19:13:00+00:00", "2026-09-25T11:37:00+00:00", "2026-10-01T11:37", False),
            ("2026-09-02T19:13:00+00:00", "2026-09-25T11:37:00+00:00", "2026-10-02T11:37", True),
            # ``created_at`` lo escribe Postgres (``NOW()`` a texto) y ``updated_at``, Python.
            (
                "2026-09-26 19:24:13.241215+00",
                "2026-09-28T17:18:19+00:00",
                "2026-09-29T15:00",
                False,
            ),
            (
                "2026-09-26 19:24:13.241215+00",
                "2026-09-28T17:18:19+00:00",
                "2026-10-01T15:00",
                True,
            ),
            ("", "2026-09-28T17:18:19+00:00", "2026-10-01T15:00", False),
            ("ayer", "2026-09-28T17:18:19+00:00", "2026-10-01T15:00", False),
            (None, "2026-09-28T17:18:19+00:00", "2026-10-01T15:00", False),
            ("2026-09-26 19:24:13+00", "", "2026-10-01T15:00", False),
            ("2026-09-26 19:24:13+00", "ayer", "2026-10-01T15:00", False),
            ("2026-09-26 19:24:13+00", None, "2026-10-01T15:00", False),
        ],
    )
    def test_la_espera(self, alta, fallo, ahora, toca):
        momento = datetime.fromisoformat(ahora).replace(tzinfo=UTC)
        assert _toca_reintentar_descarga(alta, fallo, momento) is toca


_FALLO_DE_LA_FUENTE = (
    "descarga fallida: Pinned HTTPS response status 500: el servlet de PLACSP "
    "no sirve este documento (NullPointerException)"
)
_DEMASIADO_GRANDE = "descarga fallida: Descarga abortada: tamaño real supera 52,428,800 bytes."
_PDF_CORRUPTO = "PDF corrupto o ilegible: Stream has ended unexpectedly"


@pytest.mark.parametrize(
    ("detalle", "de_la_fuente"),
    [
        ("descarga fallida: token caducado (500): Pinned HTTPS response status 500", True),
        ("descarga fallida: Pinned HTTPS response status 500", True),
        (_FALLO_DE_LA_FUENTE, True),
        ("descarga fallida: Pinned HTTPS request failed", True),
        (
            "descarga fallida: HTTPSConnectionPool(host='contrataciondelestado.es', port=443): "
            "Max retries exceeded with url: /FileSystem/servlet/GetDocumentByIdServlet",
            True,
        ),
        (_DEMASIADO_GRANDE, False),
        (
            "descarga fallida: Content-Length 99,999,999 bytes supera el límite de "
            "52,428,800 bytes.",
            False,
        ),
        ("descarga fallida: private network", False),
        (_PDF_CORRUPTO, False),
        ("Error inesperado: Pinned HTTPS request failed", False),
        ("", False),
        (None, False),
    ],
)
def test_fallo_achacable_a_la_fuente(detalle, de_la_fuente):
    """Solo se vuelve a pedir lo que falló al otro lado; lo que frenan las guardas, no."""
    assert _fallo_achacable_a_la_fuente(detalle) is de_la_fuente


class TestRevivirDescargasFallidas:
    """Un corte de red o un enlace que vuelve a responder con la misma URI se reintentan."""

    @staticmethod
    def _fallido(
        repo,
        *,
        detalle: str = _FALLO_DE_LA_FUENTE,
        fallo_hace: timedelta = timedelta(days=2),
        **licitacion: Any,
    ) -> int:
        """Un documento dado de alta hace tres días, en ``error`` desde ``fallo_hace``."""
        [doc_id] = _con_documentos(repo, "EXP-1", _ref(source_hash="H1"), **licitacion)
        repo.mark_error(doc_id, error_detail=detalle)
        ahora = datetime.now(UTC)
        _set(
            doc_id,
            created_at=(ahora - timedelta(days=3)).isoformat(),
            updated_at=(ahora - fallo_hace).isoformat(),
        )
        return doc_id

    def test_revive_un_fallo_de_la_fuente_y_si_vuelve_a_fallar_espera_mas(self, repo):
        doc_id = self._fallido(repo, estado="PUB", plazo_en_dias=10)

        assert repo.revivir_descargas_fallidas() == 1

        fila = repo.get(doc_id)
        assert (fila["status"], fila["error_detail"]) == ("pending", None)
        assert [p["id"] for p in repo.list_pendientes()] == [doc_id]

        # El fallo nuevo pone el reloj a cero: el mismo día no se revive dos veces.
        repo.mark_error(doc_id, error_detail=_FALLO_DE_LA_FUENTE)
        assert repo.revivir_descargas_fallidas() == 0
        assert repo.get(doc_id)["status"] == "error"

    @pytest.mark.parametrize(
        "caso",
        [
            {"fallo_hace": timedelta(hours=2)},
            {"plazo_en_dias": -1},
            # El plazo es lo que acota los reintentos: sin fecha no hay cota.
            {"plazo_en_dias": None},
            {"estado": "ANUL"},
            {"detalle": _DEMASIADO_GRANDE},
            {"detalle": _PDF_CORRUPTO},
        ],
        ids=[
            "la-espera-no-ha-vencido",
            "plazo-vencido",
            "sin-plazo-conocido",
            "expediente-anulado",
            "lo-frenaron-nuestras-guardas",
            "fallo-de-extraccion",
        ],
    )
    def test_no_revive(self, repo, caso):
        doc_id = self._fallido(repo, **{"estado": "PUB", "plazo_en_dias": 10, **caso})

        assert repo.revivir_descargas_fallidas() == 0
        assert repo.get(doc_id)["status"] == "error"


def test_reencolar_sin_texto_solo_los_leidos_antes_del_ocr(repo):
    [viejo] = _con_documentos(repo, "EXP-1", _ref())
    [reciente] = _con_documentos(repo, "EXP-2", _ref())
    _set(viejo, status="sin_texto", fetched_at="2026-08-20T10:00:00+00:00")
    _set(reciente, status="sin_texto", fetched_at="2026-10-31T10:00:00+00:00")

    [en_parte] = _con_documentos(repo, "EXP-3", _ref())
    repo.mark_extracted(
        en_parte, texto="x", sha256="0", error_detail="leído en parte: falta a.pdf (sin OCR)"
    )
    # Lo que la noche no vuelve a descargar conserva su texto donde está.
    acta, retirado = _con_documentos(
        repo, "EXP-4", _ref("https://x/acta.zip", "acta"), _ref("https://x/viejo.zip")
    )
    for doc_id in (acta, retirado):
        repo.mark_extracted(
            doc_id, texto="x", sha256="0", error_detail=f"falta a.pdf ({SIN_TURNO_DE_OCR})"
        )
    _set(retirado, retirado_at="2026-12-01T10:00:00+00:00")

    assert repo.reencolar_sin_texto(antes_de="2026-09-08", aplicar=False) == 1
    assert repo.get(viejo)["status"] == "sin_texto"  # contar no escribe

    assert repo.reencolar_sin_texto(antes_de="2026-09-08", aplicar=True) == 1
    assert repo.get(viejo)["status"] == "pending"
    assert repo.get(reciente)["status"] == "sin_texto"
    assert {repo.get(d)["status"] for d in (en_parte, acta, retirado)} == {"extracted"}
    assert repo.reencolar_sin_texto(antes_de="2026-09-08", aplicar=True) == 0


def test_las_relecturas_pedidas_van_delante_dentro_del_mismo_tope(repo):
    """También la de un anexo de un expediente cerrado, y sin dejar de estar leída."""
    [releer] = _con_documentos(repo, "EXP-1", _ref("https://x/anexo.zip", "additional"))
    with connect() as c:
        c.execute("UPDATE licitaciones SET estado = 'RES' WHERE id_externo = 'EXP-1'")
    repo.mark_extracted(
        releer, texto="leído", sha256="0", error_detail=f"falta a.pdf ({SIN_TURNO_DE_OCR})"
    )
    for n in (2, 3):
        _con_documentos(repo, f"EXP-{n}", _ref())
    assert releer not in {d["id"] for d in repo.list_pendientes()}

    assert repo.reencolar_sin_texto(antes_de="2026-09-08", aplicar=True) == 1

    assert [d["id"] for d in repo.list_pendientes(limit=1)] == [releer]
    assert len(repo.list_pendientes(limit=2)) == 2
    assert [t["texto"] for t in repo.list_textos_by_licitacion("EXP-1")] == ["leído"]
    # La ingesta, que no tiene OCR, no la recoge.
    assert repo.list_pendientes_de(["EXP-1"]) == []
    assert repo.reencolar_sin_texto(antes_de="2026-09-08", aplicar=False) == 0
