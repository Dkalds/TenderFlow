"""Conocimiento: citas, versión de embeddings, caché y voto (C5).

Cuatro huecos que el plan complementario mide:

- ``/ask`` no cita: los fragmentos entran al prompt con su documento y su
  página, y la respuesta sale como texto libre (hecho 20).
- El voto del asistente es un evento de telemetría que no llega a ninguna tabla
  (hecho 21).
- ``EMBEDDING_VERSION`` no lo lee ningún módulo y ``documento_chunks`` no guarda
  modelo ni versión: cambiar de modelo no tiene camino (hecho 6).
- No hay caché de respuestas del LLM: la misma pregunta sobre el mismo pliego se
  paga cada vez.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any, ClassVar
from unittest.mock import MagicMock

import pytest


class TestMarcadoresDeCita:
    """C5.3 — emisor y lector tienen que coincidir literalmente."""

    def test_ida_y_vuelta_entre_el_prompt_y_el_extractor(self) -> None:
        """El test que impide que las dos mitades se separen en silencio.

        Si el bloque de contexto imprime una forma y el extractor espera otra,
        **todas** las citas se descartan como inventadas y la respuesta parece
        infundada aunque el modelo haya hecho justo lo que se le pidió.
        """
        from llm.prompts import marcador_de_chunk
        from services.rag.citas import extraer_marcadores

        chunk = {"documento_id": 12, "page_number": 3}
        marcador = marcador_de_chunk(chunk)
        assert marcador == "[doc:12 p.3]"
        assert extraer_marcadores(f"El plazo es de 24 meses {marcador}.") == [(12, 3)]

    def test_ida_y_vuelta_sin_pagina(self) -> None:
        from llm.prompts import marcador_de_chunk
        from services.rag.citas import extraer_marcadores

        marcador = marcador_de_chunk({"documento_id": 7})
        assert marcador == "[doc:7]"
        assert extraer_marcadores(f"…{marcador}") == [(7, None)]

    def test_un_chunk_sin_documento_no_produce_marcador(self) -> None:
        """Un marcador sin documento sería incitar al modelo a inventarse uno."""
        from llm.prompts import marcador_de_chunk

        assert marcador_de_chunk({"tipo": "ficha estructurada verificada"}) == ""

    def test_el_prompt_de_licitacion_pide_el_marcador(self) -> None:
        from llm.prompts import build_system_prompt

        prompt = build_system_prompt("licitacion", has_corpus_context=True)
        assert "[doc:N p.M]" in prompt
        assert "No inventes marcadores" in prompt

    def test_los_marcadores_no_se_repiten(self) -> None:
        from services.rag.citas import extraer_marcadores

        texto = "Uno [doc:1 p.2]. Dos [doc:1 p.2]. Tres [doc:1]."
        assert extraer_marcadores(texto) == [(1, 2), (1, None)]


class TestValidacionDeCitas:
    """C5.3 / D29 — se valida contra lo enviado, no contra lo que el modelo diga."""

    CHUNKS: ClassVar[list[dict[str, Any]]] = [
        {
            "documento_id": 5,
            "page_number": 2,
            "texto": "El plazo de ejecución es de 24 meses.",
            "tipo": "legal",
            "filename": "pcap.pdf",
        },
        {
            "documento_id": 5,
            "page_number": 9,
            "texto": "La solvencia técnica exige tres proyectos.",
            "tipo": "legal",
            "filename": "pcap.pdf",
        },
    ]

    def test_una_cita_de_un_documento_ausente_se_descarta(self) -> None:
        from services.rag.citas import validar

        validas, invalidas = validar("Dice tal cosa [doc:99 p.1].", self.CHUNKS)
        assert validas == []
        assert invalidas == [(99, 1)]

    def test_la_cita_valida_trae_pagina_y_extracto(self) -> None:
        from services.rag.citas import validar

        validas, _ = validar("Son 24 meses [doc:5 p.2].", self.CHUNKS)
        assert len(validas) == 1
        assert validas[0].documento_id == 5
        assert validas[0].page_number == 2
        assert "24 meses" in validas[0].cita
        assert validas[0].filename == "pcap.pdf"

    def test_una_pagina_equivocada_no_tira_la_cita_entera(self) -> None:
        """El documento sí estaba; perder la cita castigaría al lector."""
        from services.rag.citas import validar

        validas, invalidas = validar("Algo [doc:5 p.404].", self.CHUNKS)
        assert invalidas == []
        assert len(validas) == 1
        assert validas[0].page_number == 2, "cae al primer chunk de ese documento"

    def test_sin_citas_el_evento_lo_declara(self) -> None:
        """`sin_fuentes` es la señal que la UI necesita para pintar distinto."""
        from services.rag.citas import evento_sources

        evento = evento_sources("Creo que son 24 meses.", self.CHUNKS)
        assert evento["sin_fuentes"] is True
        assert evento["sources"] == []

    def test_no_se_emite_una_respuesta_de_pliego_sin_cita_exacta(self) -> None:
        from services.rag.citas import SIN_RESPALDO, con_respaldo

        for texto in ("Sin cita.", "Mal [doc:5 p.404]", "Mixta [doc:5 p.2] y [doc:99]"):
            assert list(con_respaldo(iter([texto]), self.CHUNKS)) == [SIN_RESPALDO]
        valida = "24 meses [doc:5 p.2]."
        assert list(con_respaldo(iter([valida]), self.CHUNKS)) == [valida]
        assert list(con_respaldo(iter([]), self.CHUNKS)) == []

    def test_el_evento_cuenta_las_inventadas(self) -> None:
        """Es la métrica que dice si el prompt funciona; después no se reconstruye."""
        from services.rag.citas import evento_sources

        evento = evento_sources("Uno [doc:5 p.2] y dos [doc:88].", self.CHUNKS)
        assert evento["sin_fuentes"] is False
        assert evento["descartadas"] == 1
        assert len(evento["sources"]) == 1

    def test_cada_condicion_exige_su_propia_evidencia(self) -> None:
        from services.rag.citas import SIN_RESPALDO, con_respaldo, requiere_cita

        assert requiere_cita("¿Hay que visitar las instalaciones?")
        assert requiere_cita("¿Se admiten variantes?")
        for respuesta in (
            "24 meses [doc:5 p.2]. La visita es obligatoria.",
            "24 meses [doc:5 p.2] y se admiten variantes.",
            "Se admiten variantes [doc:5 p.2].",
            "La solvencia técnica exige cinco proyectos [doc:5 p.9].",
            "«La solvencia técnica exige tres proyectos europeos» [doc:5 p.9].",
            "24 días [doc:5 p.2].",
            "24 meses [doc:5].",
        ):
            assert list(con_respaldo(iter(respuesta), self.CHUNKS)) == [SIN_RESPALDO]

    def test_no_se_elige_entre_condiciones_incompatibles(self) -> None:
        from services.rag.citas import SIN_RESPALDO, con_respaldo

        for a, b in (
            ("Garantía del 5 %", "Garantía del 10%"),
            ("Visita obligatoria", "Visita opcional"),
            ("Se aceptan variantes", "No se aceptan variantes"),
            ("Entrega el 02/03/2027", "Entrega el 03/02/2027"),
            ("Entrega el 2 de marzo de 2027", "Entrega el 2 de abril de 2027"),
            ("Solvencia de 15.000 €", "Solvencia de 25.000 euros"),
            ("Plazo de 20 días", "Plazo de 30 días"),
        ):
            fuentes = [
                {"documento_id": 1, "page_number": 1, "texto": a},
                {"documento_id": 2, "page_number": 1, "texto": b},
            ]
            respuesta = f"{a} [doc:1 p.1]."
            assert list(con_respaldo(iter([respuesta]), fuentes)) == [SIN_RESPALDO]
            assert list(con_respaldo(iter([respuesta]), fuentes[:1])) == [respuesta]
            assert list(con_respaldo(iter([f"{b} [doc:1 p.1]"]), fuentes[:1])) == [SIN_RESPALDO]

    def test_fragmento_literal_por_afirmacion_incluso_en_la_misma_pagina(self) -> None:
        from services.rag.citas import evento_sources

        fuentes = [
            {"documento_id": 1, "page_number": 1, "texto": "Portada. " * 60},
            {"documento_id": 1, "page_number": 1, "texto": "Visita obligatoria. Garantía del 5 %."},
        ]
        respuesta = (
            "Obligación: visita obligatoria [doc:1 p.1]. "
            "Interpretación: garantía del 5% [doc:1 p.1]. "
            "Recomendación: preparar la visita [doc:1 p.1]."
        )
        evento = evento_sources(respuesta, fuentes)
        assert [(s["naturaleza"], s["cita"]) for s in evento["sources"]] == [
            ("obligacion", "Visita obligatoria"),
            ("interpretacion", "Garantía del 5 %"),
            ("recomendacion", "Visita obligatoria"),
        ]

    def test_una_cifra_de_otra_condicion_no_justifica_la_garantia(self) -> None:
        from services.rag.citas import SIN_RESPALDO, con_respaldo

        fuentes = [{"documento_id": 1, "texto": "Garantía del 5% y penalidad del 10%."}]
        assert list(con_respaldo(iter(["Garantía del 10% [doc:1]."]), fuentes)) == [SIN_RESPALDO]
        correcta = "Garantía del 5% [doc:1]. Penalidad del 10% [doc:1]."
        assert list(con_respaldo(iter([correcta]), fuentes)) == [correcta]
        fuentes.append({"documento_id": 2, "texto": "Garantía del 10%."})
        assert list(con_respaldo(iter(["5% [doc:1]."]), fuentes)) == [SIN_RESPALDO]

    def test_no_atribuye_a_otro_expediente_una_cita_real(self) -> None:
        from services.rag.citas import SIN_RESPALDO, con_respaldo

        fuentes = [
            {"documento_id": 1, "id_externo": "A", "texto": "Garantía del 5%"},
            {"documento_id": 2, "id_externo": "B", "texto": "Garantía del 10%"},
        ]
        correcta = "[A] Garantía del 5% [doc:1]. [B] Garantía del 10% [doc:2]."
        assert list(con_respaldo(iter([correcta]), fuentes)) == [correcta]
        assert list(con_respaldo(iter(["[B] Garantía del 5% [doc:1]"]), fuentes)) == [SIN_RESPALDO]

    def test_el_aviso_de_resumen_sin_pliegos_no_es_una_condicion(self) -> None:
        from services.rag.citas import SIN_RESPALDO, con_respaldo

        aviso = (
            "Resumen basado solo en los metadatos del anuncio; "
            "los pliegos no están disponibles o no se han procesado aún."
        )
        assert list(con_respaldo(iter([aviso]), [], exigir=False)) == [aviso]
        assert list(con_respaldo(iter([aviso, " Visita obligatoria."]), [], exigir=False)) == [
            SIN_RESPALDO
        ]


@pytest.fixture
def preguntar(api_db: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """``preguntar(tokens, **cuerpo)``: los eventos SSE de una pregunta a ``/ask``.

    ``tokens`` es lo que el proveedor escribiría; ``preguntar.llamadas`` cuenta
    cuántas veces se le llamó de verdad. La caché de respuestas empieza vacía.
    """
    from fastapi.testclient import TestClient

    from api.app import app
    from shared.cache import LLM_NAMESPACE, get_cache, reset_cache
    from tests.claves import clave_de_prueba

    get_cache(LLM_NAMESPACE).clear()
    reset_cache(LLM_NAMESPACE)
    monkeypatch.setattr("api.routes._ask_contexto._retrieve_docs", lambda *_a, **_k: [])
    cliente = TestClient(app)
    cliente.headers["X-API-Key"] = clave_de_prueba("c5-ask", scopes="ask:read,licitaciones:read")

    def _preguntar(tokens: list[str], **cuerpo: Any) -> list[dict[str, Any]]:
        def _proveedor(*_args: Any, **_kwargs: Any) -> Iterator[str]:
            _preguntar.llamadas += 1
            yield from tokens

        monkeypatch.setattr("llm.client.stream_llm_response", _proveedor)
        respuesta = cliente.post(
            "/api/v1/ask", json={"question": "¿Cuántas licitaciones de SAP hay?", **cuerpo}
        )
        assert respuesta.status_code == 200, respuesta.text
        return [
            json.loads(linea.removeprefix("data: "))
            for linea in respuesta.text.splitlines()
            if linea.startswith("data: {")
        ]

    _preguntar.llamadas = 0
    yield _preguntar
    get_cache(LLM_NAMESPACE).clear()
    reset_cache(LLM_NAMESPACE)


class TestCitasEnLaRuta:
    """C5.3 — el evento es aditivo al stream y solo si se pregunta por expedientes."""

    CONTEXTO: ClassVar[dict[str, Any]] = {
        "detail": {"titulo": "Implantación SAP", "organo_contratacion": "AEAT", "estado": "PUB"},
        "documentos": [{"tipo": "legal", "filename": "PCAP.pdf", "status": "extracted"}],
        "chunks": [
            {
                "documento_id": 1,
                "tipo": "legal",
                "filename": "PCAP.pdf",
                "chunk_index": 0,
                "texto": "la solvencia técnica exigida es ISO 9001",
            }
        ],
        "has_pliego_text": True,
        "truncated": False,
    }

    def test_una_pregunta_general_no_emite_sources(self, preguntar) -> None:
        eventos = preguntar(["Hay doce."])
        assert {"text": "Hay doce."} in eventos
        assert not [e for e in eventos if "sources" in e or "sin_fuentes" in e]

    def test_una_respuesta_degradada_no_emite_sources(self, preguntar, monkeypatch) -> None:
        """No hay respuesta que citar: `sin_fuentes` ahí sería una afirmación falsa."""
        monkeypatch.setattr(
            "services.rag.context.build_licitacion_context", lambda *_a, **_k: self.CONTEXTO
        )

        degradada = preguntar([], id_externo="EXP-1")
        assert [e["reason"] for e in degradada if e.get("degraded")] == ["empty_response"]
        assert not [e for e in degradada if "sources" in e or "sin_fuentes" in e]

        # El mismo expediente con respuesta sí lo emite: el evento existe y se vería.
        assert [e for e in preguntar(["Es una licitación."], id_externo="EXP-1") if "sources" in e]

    def test_una_comparacion_de_expedientes_tambien_cita(self, preguntar, monkeypatch) -> None:
        monkeypatch.setattr(
            "services.rag.context.build_licitacion_context", lambda *_a, **_k: self.CONTEXTO
        )

        eventos = preguntar(["Son dos licitaciones."], ids_externos=["EXP-1", "EXP-2"])
        assert [e for e in eventos if "sources" in e]


class TestPaginaDelChunk:
    """C5.3 — sin página, una cita a un pliego de 200 páginas no es referencia."""

    def test_los_offsets_apuntan_al_chunk_que_dicen(self) -> None:
        from services.rag.chunking import chunk_text, chunk_text_with_offsets

        texto = " ".join(f"palabra{i}" for i in range(600))
        con_offsets = chunk_text_with_offsets(texto)
        assert [c for c, _ in con_offsets] == chunk_text(texto), (
            "las dos funciones deben trocear igual"
        )
        for chunk, offset in con_offsets:
            assert texto.strip()[offset : offset + len(chunk)] == chunk

    def test_el_solape_no_colapsa_los_offsets(self) -> None:
        """Buscar desde cero devolvería siempre la primera aparición."""
        from services.rag.chunking import chunk_text_with_offsets

        texto = " ".join(f"palabra{i}" for i in range(900))
        offsets = [off for _, off in chunk_text_with_offsets(texto)]
        assert offsets == sorted(offsets)
        assert len(set(offsets)) == len(offsets)

    def test_la_pagina_es_la_ultima_que_empieza_antes(self) -> None:
        from services.rag.chunking import pagina_de_offset

        inicios = [(0, 1), (1000, 2), (2500, 3)]
        assert pagina_de_offset(0, inicios) == 1
        assert pagina_de_offset(999, inicios) == 1
        assert pagina_de_offset(1000, inicios) == 2
        assert pagina_de_offset(9999, inicios) == 3

    def test_sin_paginas_no_se_inventa_una(self) -> None:
        from services.rag.chunking import pagina_de_offset

        assert pagina_de_offset(50, []) is None
        assert pagina_de_offset(10, [(100, 1)]) is None, "no cae a la primera «por si acaso»"


class TestVersionDeEmbeddings:
    """C5.7 — `EMBEDDING_VERSION` deja de ser una variable que nadie lee."""

    @pytest.fixture
    def dos_versiones(self, tmp_db) -> Any:
        """Un expediente a medio re-embeber: el documento en ``v1`` es el más cercano."""
        from db.database import DocumentoReferencia
        from db.repositories.documentos import DocumentosRepository
        from tests.escenarios import sembrar_licitacion

        sembrar_licitacion("EXP-VERSION", "Servicio")
        repo = DocumentosRepository()
        for tipo, version, vector in (
            ("legal", "v1", [1.0] + [0.0] * 383),
            ("technical", "v2", [0.0, 1.0] + [0.0] * 382),
        ):
            repo.upsert_meta(
                "EXP-VERSION", [DocumentoReferencia(tipo=tipo, uri=f"https://x.test/{tipo}.pdf")]
            )
            [doc] = repo.list_pendientes()
            repo.mark_downloaded(
                doc["id"],
                filename="p.pdf",
                content_type="application/pdf",
                size_bytes=1,
                sha256="h",
            )
            repo.mark_extracted(doc["id"], texto=version, sha256="h")
            repo.replace_chunks(doc["id"], [f"texto {version}"])
            repo.guardar_vectores(doc["id"], [vector], embedding_version=version)

        def buscar(version: str) -> list[str]:
            filas = repo.search_chunks_by_embedding(
                "EXP-VERSION", [1.0] + [0.0] * 383, embedding_version=version
            )
            return [str(f["texto"]) for f in filas]

        return buscar

    def test_los_nuevos_van_antes_que_el_reembedding_y_todos_con_la_version_vigente(
        self, monkeypatch
    ) -> None:
        import numpy as np

        import scheduler.jobs.documentos_embeddings as mod
        from config.settings import settings

        repo = MagicMock()
        repo.list_chunks_sin_vector.return_value = [{"id": 1, "licitacion_id": "EXP-1"}]
        repo.documentos_con_embedding_obsoleto.return_value = [{"id": 2, "licitacion_id": "EXP-2"}]
        repo.textos_de_chunks.return_value = ["palabra"]
        repo.guardar_vectores.side_effect = lambda _id, vectores, **_k: len(vectores)
        monkeypatch.setattr("db.repositories.documentos.DocumentosRepository", lambda: repo)
        monkeypatch.setattr("services.embeddings.embeddings_available", lambda: True)
        monkeypatch.setattr(
            "services.embeddings.encode_texts", lambda textos: np.zeros((len(textos), 384))
        )
        monkeypatch.setattr(settings, "EMBEDDING_VERSION", "v-prueba")

        assert mod._run_embed_phase()["reembebidos"] == 1

        guardados = [
            (c.args[0], c.kwargs["embedding_version"]) for c in repo.guardar_vectores.call_args_list
        ]
        assert guardados == [(1, "v-prueba"), (2, "v-prueba")]

    def test_solo_se_busca_en_la_version_vigente(self, dos_versiones) -> None:
        """Dos modelos no comparten geometría: el orden no significaría nada."""
        assert dos_versiones("v2") == ["texto v2"]

    def test_la_busqueda_cae_a_la_version_anterior(self, dos_versiones) -> None:
        """Filtrar sin caída deja sin retrieval a todo el corpus durante la migración."""
        assert dos_versiones("v3")


class TestCacheDeRespuestas:
    """C5.5 — la misma pregunta sobre el mismo pliego no se paga dos veces."""

    def test_la_version_del_prompt_sale_del_prompt(self) -> None:
        """Un número a mano funciona hasta el día que alguien olvida subirlo."""
        from llm.prompts import prompt_version

        antes = prompt_version("licitacion")
        assert len(antes) == 8
        assert prompt_version("resumen") != antes

    def test_cambiar_el_prompt_cambia_la_clave(self, monkeypatch) -> None:
        import llm.prompts as prompts
        from shared.cache import llm_cache_key

        def clave() -> str:
            return llm_cache_key(
                modo="licitacion",
                modelo="m",
                prompt_version=prompts.prompt_version("licitacion"),
                contexto="ctx",
            )

        original = clave()
        monkeypatch.setattr(prompts, "_SYSTEM_LICITACION", prompts._SYSTEM_LICITACION + " extra.")
        assert clave() != original

    def test_la_clave_distingue_modo_modelo_y_contexto(self) -> None:
        from shared.cache import llm_cache_key

        base = {
            "modo": "licitacion",
            "modelo": "m1",
            "prompt_version": "abc12345",
            "contexto": "ctx",
        }
        claves = {
            llm_cache_key(**base),
            llm_cache_key(**{**base, "modo": "general"}),
            llm_cache_key(**{**base, "modelo": "m2"}),
            llm_cache_key(**{**base, "contexto": "otro"}),
        }
        assert len(claves) == 4

    def test_la_huella_del_contexto_incluye_el_historial(self) -> None:
        """La misma última pregunta en dos conversaciones es otra pregunta."""
        from api.routes.ask import _huella_contexto

        docs = [{"id_externo": "EXP-1", "chunks": [{"documento_id": 1, "chunk_index": 0}]}]
        a = _huella_contexto("¿y el plazo?", [], docs)
        b = _huella_contexto(
            "¿y el plazo?", [{"role": "user", "content": "resume los criterios"}], docs
        )
        assert a != b

    def test_la_huella_cambia_si_cambian_los_fragmentos(self) -> None:
        from api.routes.ask import _huella_contexto

        uno = [{"id_externo": "EXP-1", "chunks": [{"documento_id": 1, "chunk_index": 0}]}]
        dos = [{"id_externo": "EXP-1", "chunks": [{"documento_id": 1, "chunk_index": 4}]}]
        assert _huella_contexto("q", [], uno) != _huella_contexto("q", [], dos)

    def test_la_misma_pregunta_se_paga_una_vez_salvo_con_force(self, preguntar) -> None:
        """Un hit sin su miss no permite calcular la ratio: se cuentan los dos."""
        from observability.runtime_metrics import llm_cache_hit_total

        def cuenta() -> list[float]:
            return [
                llm_cache_hit_total.labels(modo="general", resultado=r)._value.get()
                for r in ("miss", "hit")
            ]

        antes = cuenta()
        for _ in range(2):
            assert {"text": "Hay doce."} in preguntar(["Hay doce."])
        assert preguntar.llamadas == 1
        assert [d - a for a, d in zip(antes, cuenta(), strict=True)] == [1, 1]

        assert {"text": "Hay trece."} in preguntar(["Hay trece."], force=True)
        assert preguntar.llamadas == 2

    def test_no_se_cachea_una_respuesta_degradada(self, preguntar) -> None:
        """Cachearla la convertiría en la respuesta oficial durante 24 h."""
        assert [e for e in preguntar([]) if e.get("degraded")]
        assert {"text": "Hay doce."} in preguntar(["Hay doce."])
        assert preguntar.llamadas == 2

    def test_el_ttl_es_de_un_dia(self) -> None:
        from shared.cache import LLM_CACHE_TTL_SECONDS

        assert LLM_CACHE_TTL_SECONDS == 24 * 3600


class TestFeedbackDelAsistente:
    """C5.4 — el voto deja de morir como evento de telemetría."""

    @staticmethod
    def _votar(pregunta: str, *, opt_in: bool, user_id: int | None = None) -> None:
        from db.repositories.asistente_feedback import registrar

        assert registrar(
            pregunta=pregunta, modo="pregunta", voto="no", texto_opt_in=opt_in, user_id=user_id
        )

    def test_el_hash_normaliza_espacios_y_mayusculas(self) -> None:
        from db.repositories.asistente_feedback import hash_pregunta

        assert hash_pregunta("¿Cuál es el   PLAZO?") == hash_pregunta("¿cuál es el plazo?")

    def test_con_la_clave_configurada_el_hash_lleva_sal(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``SIGNING_KEY`` es ``SecretStr``: tratada como ``str``, votar daba un 500 en prod."""
        from pydantic import SecretStr

        from config import settings
        from db.repositories.asistente_feedback import hash_pregunta

        monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr(""))
        sin_clave = hash_pregunta("¿cuál es el plazo?")
        monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr("k" * 40))

        con_clave = hash_pregunta("¿cuál es el plazo?")

        assert con_clave == hash_pregunta("¿Cuál es el   PLAZO?")
        assert con_clave != sin_clave

    def test_el_motivo_es_una_lista_cerrada(self) -> None:
        """Un campo libre sería la vía por la que la pregunta acaba en la tabla."""
        from db.repositories.asistente_feedback import MOTIVOS

        assert "otro" in MOTIVOS
        assert len(MOTIVOS) <= 8

    def test_el_texto_solo_con_opt_in(self, tmp_db) -> None:
        from db.database import connect
        from db.repositories.asistente_feedback import MAX_PREGUNTA

        self._votar("¿cuál es el plazo?", opt_in=False)
        self._votar("x" * (MAX_PREGUNTA + 1), opt_in=True)

        with connect() as conn:
            filas = conn.execute(
                "SELECT pregunta_texto FROM asistente_feedback ORDER BY id"
            ).fetchall()
        assert [f[0] for f in filas] == [None, "x" * MAX_PREGUNTA]

    @pytest.mark.parametrize("panel", ["resumen", "peores"])
    def test_el_panel_exige_admin(self, api_db, panel: str) -> None:
        """Las preguntas agrupadas son datos de operación, no de producto."""
        from fastapi.testclient import TestClient

        from api.app import app
        from tests.claves import clave_de_prueba, dueno_de_prueba

        def pedir(*, admin: bool) -> int:
            """Los dos con todos los scopes: solo cambia si quien pide administra."""
            clave = clave_de_prueba("c5-panel", scopes="*", user_id=dueno_de_prueba(admin=admin))
            return (
                TestClient(app)
                .get(f"/api/v1/feedback/asistente/{panel}", headers={"X-API-Key": clave})
                .status_code
            )

        assert pedir(admin=False) == 403
        assert pedir(admin=True) == 200

    def test_el_borrado_rgpd_borra_la_fila_entera(self, tmp_db) -> None:
        """Y solo las de quien lo pide."""
        from db.database import connect
        from db.repositories.asistente_feedback import borrar_de_usuario
        from db.users import create_user

        ana, bea = (
            create_user(
                email=f"{nombre}@example.test",
                password_hash="x",  # pragma: allowlist secret -- literal de test
            )
            for nombre in ("ana", "bea")
        )
        self._votar("de Ana", opt_in=True, user_id=ana)
        self._votar("de Bea", opt_in=True, user_id=bea)

        assert borrar_de_usuario(ana) == 1

        with connect() as conn:
            filas = conn.execute(
                "SELECT user_id, pregunta_texto FROM asistente_feedback"
            ).fetchall()
        assert [tuple(f) for f in filas] == [(bea, "de Bea")]
