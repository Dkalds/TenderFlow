"""``POST /ask``, ``GET /ask/models`` y ``POST /licitaciones/{id}/resumen``."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from api.routes._ask_contexto import _RecuperacionFallida
from api.routes._ask_sse import _stream_sse
from config import settings
from llm.budget import LLMBudgetExceeded
from llm.client import stream_llm_response
from services.rag.citas import SIN_RESPALDO
from shared.cache import LLM_NAMESPACE, get_cache, reset_cache
from tests.claves import clave_de_prueba
from tests.semilla_ficha import sap

_ASK = "/api/v1/ask"
_RESUMEN = "/api/v1/licitaciones/EXP-1/resumen"
_PREGUNTA = "¿Cuántas licitaciones de SAP hay?"
_RETRIEVE = "api.routes._ask_contexto._retrieve_docs"


@pytest.fixture(autouse=True)
def _cache_limpia():
    """Las cachés del LLM son del proceso: sin vaciarlas, un test recibe la respuesta de otro."""
    get_cache(LLM_NAMESPACE).clear()
    for namespace in (LLM_NAMESPACE, "llm_resumen"):
        reset_cache(namespace)
    yield
    for namespace in (LLM_NAMESPACE, "llm_resumen"):
        reset_cache(namespace)


def _cliente_con(scopes: str) -> TestClient:
    client = TestClient(app, raise_server_exceptions=False)
    client.headers.update({"X-API-Key": clave_de_prueba("ask-test-key", scopes=scopes)})
    return client


@pytest.fixture()
def ask_client(api_db):
    return _cliente_con("ask:read,licitaciones:read")


class _LLM:
    """Sustituye al proveedor: apunta cada llamada y emite ``trozos`` (o revienta)."""

    def __init__(self, *trozos: str, falla: bool = False) -> None:
        self.trozos = trozos
        self.falla = falla
        self.llamadas: list[dict[str, Any]] = []

    def __call__(self, question, docs, model, keywords, **kwargs) -> Iterator[str]:
        self.llamadas.append({"question": question, "docs": docs, **kwargs})
        if self.falla:
            raise RuntimeError("proveedor caído")
        yield from self.trozos


_DOC = {
    "id_externo": "LIC-001",
    "titulo": "Implantación SAP S/4HANA",
    "organo_contratacion": "AEAT",
    "importe": 150000.0,
    "estado": "PUB",
    "descripcion": "Proyecto de transformación digital con SAP.",
    "ccaa": "Madrid",
    "tecnologia": "SAP",
    "fecha_publicacion": "2026-01-01",
    "fecha_limite": "2026-02-01",
}


def _fake_ctx(**cambios: Any) -> dict[str, Any]:
    return {
        "detail": {
            "titulo": "Implantación SAP S/4HANA",
            "organo_contratacion": "AEAT",
            "importe": 150000.0,
            "estado": "PUB",
            "descripcion": "Proyecto de transformación digital.",
            "fecha_publicacion": "2026-01-01",
            "fecha_limite": "2026-09-01",
            "cpv": "48000000",
            "ccaa": "Madrid",
            "url": "https://placsp/EXP-1",
        },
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
        **cambios,
    }


def _preguntar(client, llm: _LLM, docs: list[dict[str, Any]] | None = None, **body: Any):
    """``POST /ask`` con el retrieval y el proveedor sustituidos."""
    with (
        patch(_RETRIEVE, return_value=[_DOC] if docs is None else docs),
        patch("llm.client.stream_llm_response", llm),
    ):
        resp = client.post(_ASK, json={"question": _PREGUNTA, **body})
    assert resp.status_code == 200
    return resp


def _resumir(client, llm: _LLM, ctx: dict[str, Any] | None = None, **body: Any):
    """``POST /resumen`` con el contexto de la licitación y el proveedor sustituidos."""
    with (
        patch("services.rag.context.build_licitacion_context", return_value=ctx or _fake_ctx()),
        patch("llm.client.stream_llm_response", llm),
    ):
        resp = client.post(_RESUMEN, json=body)
    assert resp.status_code == 200
    return resp


def _datos(resp) -> list[dict[str, Any]]:
    """Los eventos JSON del stream, en orden; comprueba que acaba en ``[DONE]``."""
    lineas = [ln[len("data: ") :] for ln in resp.text.splitlines() if ln.startswith("data: ")]
    assert lineas[-1] == "[DONE]"
    return [json.loads(ln) for ln in lineas[:-1]]


def _evento(resp, clave: str) -> Any:
    """El único evento que lleva ``clave``."""
    (evento,) = [e for e in _datos(resp) if clave in e]
    return evento


class TestAcceso:
    @pytest.mark.parametrize("cabeceras", [{}, {"X-API-Key": "invalid-key"}])
    @pytest.mark.parametrize(
        ("metodo", "ruta"), [("POST", _ASK), ("POST", _RESUMEN), ("GET", f"{_ASK}/models")]
    )
    def test_sin_clave_valida_es_401(self, client, metodo, ruta, cabeceras):
        resp = client.request(metodo, ruta, json={"question": _PREGUNTA}, headers=cabeceras)
        assert resp.status_code == 401

    @pytest.mark.parametrize("ruta", [_ASK, _RESUMEN])
    def test_sin_ask_read_es_403(self, api_db, ruta):
        client = _cliente_con("licitaciones:read")
        assert client.post(ruta, json={"question": _PREGUNTA}).status_code == 403


class TestValidacion:
    @pytest.mark.parametrize(
        ("cuerpo", "campo"),
        [
            ({"question": "ab"}, ["question"]),
            ({"top_k": 999}, ["top_k"]),
            ({"top_k": 0}, ["top_k"]),
            (
                {"messages": [{"role": "user", "content": f"m{i}"} for i in range(21)]},
                ["messages"],
            ),
            (
                {"messages": [{"role": "system", "content": "inyección"}]},
                ["messages", 0, "role"],
            ),
            (
                {"messages": [{"role": "user", "content": "x" * 4001}]},
                ["messages", 0, "content"],
            ),
        ],
        ids=["corta", "top_k alto", "top_k 0", "21 mensajes", "rol", "mensaje largo"],
    )
    def test_cuerpo_invalido_es_422_solo_por_su_campo(self, ask_client, cuerpo, campo):
        resp = ask_client.post(_ASK, json={"question": _PREGUNTA, **cuerpo})
        assert resp.status_code == 422
        assert [e["loc"] for e in resp.json()["errors"]] == [["body", *campo]]

    def test_sin_pregunta_es_422(self, ask_client):
        resp = ask_client.post(_ASK, json={})
        assert resp.status_code == 422
        assert [e["loc"] for e in resp.json()["errors"]] == [["body", "question"]]

    @pytest.mark.parametrize("ruta", [_ASK, _RESUMEN])
    def test_modelo_desconocido_es_400(self, ask_client, ruta):
        with patch(_RETRIEVE, return_value=[]):
            resp = ask_client.post(ruta, json={"question": _PREGUNTA, "model": "modelo-raro-xyz"})
        assert resp.status_code == 400
        assert "'modelo-raro-xyz' no disponible" in resp.json()["detail"]


class TestAskStreaming:
    def test_stream_con_texto_y_ambito_declarado(self, ask_client):
        resp = _preguntar(ask_client, _LLM("Respuesta de prueba", " con datos."))

        assert "text/event-stream" in resp.headers["content-type"]
        assert "Respuesta de prueba" in resp.text
        meta = _evento(resp, "ask_meta")["ask_meta"]
        assert meta["contexto"] == "general"
        assert meta["id_externo"] is None
        # Lo que el modelo puede citar, aunque no traiga pliego y por eso no
        # salga en `fuentes_documentos`.
        assert meta["ids_contexto"] == ["LIC-001"]
        assert "fuentes_documentos" not in resp.text

    def test_sin_documentos_responde_en_modo_general(self, ask_client):
        llm = _LLM("Un PCAP es el pliego de cláusulas administrativas particulares.")
        resp = _preguntar(ask_client, llm, docs=[], question="¿Qué es un PCAP?")

        assert "No se encontraron" not in resp.text
        assert "Un PCAP es" in resp.text
        assert llm.llamadas[0]["docs"] == []
        assert llm.llamadas[0]["mode"] == "general"

    def test_sin_respuesta_del_proveedor_degrada(self, ask_client):
        """Un proveedor sin API key devuelve un iterador vacío: no se cierra en silencio."""
        evento = _evento(_preguntar(ask_client, _LLM()), "degraded")
        assert evento["degraded"] is True
        assert evento["reason"] == "empty_response"

    def test_ask_llm_error_degrada_a_docs_sin_sintesis(self, ask_client):
        evento = _evento(_preguntar(ask_client, _LLM(falla=True)), "degraded")

        assert evento["degraded"] is True
        assert evento["reason"] == "provider_error"
        assert evento["docs"][0]["id_externo"] == "LIC-001"
        assert evento["docs"][0]["titulo"] == "Implantación SAP S/4HANA"
        # Sin la prosa, de quién es y cuándo cierra es lo que queda para decidir.
        assert evento["docs"][0]["organo_contratacion"] == "AEAT"
        assert evento["docs"][0]["fecha_limite"] == "2026-02-01"
        # Los campos internos del retrieval no se filtran al cliente
        assert "_score" not in evento["docs"][0]
        assert "descripcion" not in evento["docs"][0]

    def test_ask_timeout_degrada_a_docs(self, ask_client, monkeypatch):
        monkeypatch.setattr(settings, "ASK_LLM_TIMEOUT_SECONDS", 0.1, raising=False)

        def _lento(*_args, **kwargs):
            # La ruta levanta ``stop`` al vencer su timeout: no hace falta un sleep fijo.
            kwargs["stop"].wait(5)
            yield "tarde"

        evento = _evento(_preguntar(ask_client, _lento), "degraded")
        assert evento["degraded"] is True
        assert evento["reason"] == "timeout"

    @pytest.mark.parametrize(
        ("enviado", "recibido"),
        [
            (
                {"ccaa": ["Galicia", "Madrid"], "fecha_desde": "2026-01-01"},
                {"ccaa": ["Galicia", "Madrid"], "fecha_desde": "2026-01-01"},
            ),
            # Una cadena, la forma anterior del contrato, llega como lista.
            ({"tecnologia": "SAP"}, {"tecnologia": ["SAP"]}),
        ],
    )
    def test_los_filtros_llegan_al_retrieval(self, ask_client, enviado, recibido):
        with patch(_RETRIEVE, return_value=[]) as retrieve:
            resp = ask_client.post(_ASK, json={"question": _PREGUNTA, **enviado})

        assert resp.status_code == 200
        assert retrieve.call_args.kwargs == {
            "question": _PREGUNTA,
            "top_k": 5,
            "ccaa": [],
            "tecnologia": [],
            "fecha_desde": None,
            "fecha_hasta": None,
            "interpretar": True,
            "omitir": [],
            # La flag ``busqueda_semantica``, apagada mientras no tenga fila.
            "semantica": False,
            **recibido,
        }

    def test_las_cifras_calculadas_llegan_al_modelo_y_a_la_huella(self, ask_client):
        """Con la muestra igual y otra cuenta, la respuesta de ayer ya no vale."""
        llm = _LLM("Hay las que dice la base.")
        with patch("services.investigador.cifras.cifras_para_ask") as cifras:
            for valor in ("total: 7", "total: 7", "total: 8"):
                cifras.return_value = valor
                _preguntar(ask_client, llm, ccaa=["Madrid"])

        recibidas = [ll["datos_calculados"] for ll in llm.llamadas]
        assert recibidas == ["total: 7", "total: 8"], "la segunda sale de la caché"
        assert cifras.call_args.kwargs["ccaa"] == ["Madrid"]

    def test_con_ficha_responde_de_sus_contratos_sin_buscar_la_pregunta(self, ask_client):
        sap("de-la-ficha", descripcion="Soporte")
        ficha = {"tecnologias": ["SAP"]}
        llm = _LLM("Uno.")
        # Lo que devolvería la búsqueda por palabras es otro expediente, `_DOC`.
        resp = _preguntar(ask_client, llm, ficha=ficha)

        (llamada,) = llm.llamadas
        assert [d["id_externo"] for d in llamada["docs"]] == ["de-la-ficha"]
        assert "Contratos que lo cumplen: 1" in llamada["datos_calculados"]
        meta = _evento(resp, "ask_meta")["ask_meta"]
        assert (meta["contexto"], meta["ids_contexto"]) == ("general", ["de-la-ficha"])

    def test_con_un_expediente_marcado_la_ficha_no_cuenta(self, ask_client):
        llm = _LLM("ok")
        with patch("services.rag.context.build_licitacion_context", return_value=_fake_ctx()):
            resp = _preguntar(
                ask_client, llm, ids_externos=["EXP-1"], ficha={"tecnologias": ["SAP"]}
            )

        assert _evento(resp, "ask_meta")["ask_meta"]["contexto"] == "licitacion"
        assert llm.llamadas[0]["datos_calculados"] == ""

    def test_si_la_consulta_de_la_ficha_falla_se_declara(self, ask_client):
        llm = _LLM("ok")
        with patch(
            "services.investigador.contexto_ficha.contexto_de_ficha", side_effect=RuntimeError
        ):
            resp = _preguntar(ask_client, llm, ficha={"tecnologias": ["SAP"]})

        assert _evento(resp, "ask_meta")["ask_meta"]["recuperacion_fallida"] is True
        assert llm.llamadas[0]["docs"] == []

    def test_fuentes_documentos_solo_lleva_los_docs_con_chunks(self, ask_client):
        chunks = [{"chunk_id": 1, "chunk_index": 0, "texto": "cláusula técnica"}]
        docs = [
            {"id_externo": "LIC-HYB-1", "titulo": "Implantación SAP S/4HANA", "chunks": chunks},
            {"id_externo": "LIC-NOHYB", "titulo": "Sin chunks (solo FTS)"},
        ]
        resp = _preguntar(ask_client, _LLM("ok"), docs=docs)

        (fuente,) = _evento(resp, "fuentes_documentos")["fuentes_documentos"]
        assert fuente["id_externo"] == "LIC-HYB-1"
        assert fuente["chunks"] == chunks

    def test_el_historial_llega_al_modelo(self, ask_client):
        history = [
            {"role": "user", "content": "Resume los criterios de adjudicación"},
            {"role": "assistant", "content": "Los criterios son precio y plazo."},
        ]
        llm = _LLM("ok")
        _preguntar(ask_client, llm, question="¿y la solvencia?", messages=history)

        assert llm.llamadas[0]["history"] == history
        assert llm.llamadas[0]["question"] == "¿y la solvencia?"

    def test_ask_meta_declara_que_la_busqueda_fallo(self, ask_client):
        """Una caída no se presenta como «el corpus no cubre la pregunta», ni se cachea."""
        with (
            patch(_RETRIEVE, side_effect=_RecuperacionFallida),
            patch("llm.client.stream_llm_response", _LLM("ok")),
            patch("shared.cache.aget_cache") as aget_cache,
        ):
            resp = ask_client.post(_ASK, json={"question": _PREGUNTA})

        assert resp.status_code == 200
        meta = _evento(resp, "ask_meta")["ask_meta"]
        assert meta["contexto"] == "general"
        assert meta["recuperacion_fallida"] is True
        aget_cache.assert_not_called()


class TestAskSobreUnaLicitacion:
    def test_el_contexto_es_la_licitacion_y_no_se_busca_en_el_corpus(self, ask_client):
        llm = _LLM("ok")
        with (
            patch("services.rag.context.build_licitacion_context", return_value=_fake_ctx()),
            patch(_RETRIEVE) as retrieve,
            patch("llm.client.stream_llm_response", llm),
        ):
            resp = ask_client.post(_ASK, json={"question": _PREGUNTA, "id_externo": "EXP-1"})

        assert resp.status_code == 200
        retrieve.assert_not_called()
        (llamada,) = llm.llamadas
        assert llamada["mode"] == "licitacion"
        doc = llamada["docs"][0]
        assert doc["id_externo"] == "EXP-1"
        assert doc["titulo"] == "Implantación SAP S/4HANA"
        assert doc["chunks"][0]["texto"].startswith("la solvencia")
        fuente = _evento(resp, "fuentes_documentos")["fuentes_documentos"][0]
        assert fuente["id_externo"] == "EXP-1"
        assert fuente["chunks"][0]["tipo"] == "legal"
        assert fuente["chunks"][0]["filename"] == "PCAP.pdf"

    def test_un_id_inexistente_cae_al_corpus_y_lo_declara(self, ask_client):
        """Sin declararlo, la UI presentaría la respuesta como si fuera del expediente."""
        llm = _LLM("Solvencia de 100.000 euros.")
        cuerpo = {"question": "¿qué solvencia exige?", "id_externo": "EXP-STALE"}
        with patch("services.rag.context.build_licitacion_context", return_value=None):
            resp = _preguntar(ask_client, llm, **cuerpo)

        # El corpus general no acredita lo que exige el expediente pedido.
        assert _evento(resp, "text")["text"] == SIN_RESPALDO
        assert "100.000" not in resp.text
        assert llm.llamadas[0]["mode"] == "general"
        assert llm.llamadas[0]["docs"][0]["id_externo"] == "LIC-001"
        meta = _evento(resp, "ask_meta")["ask_meta"]
        assert meta["contexto"] == "general"
        assert meta["id_externo"] == "EXP-STALE"

    @pytest.mark.parametrize(
        ("pregunta", "ctx", "cacheada"),
        [
            pytest.param(
                "¿Qué se pide?",
                _fake_ctx(
                    chunks=[{"documento_id": 1, "page_number": 2, "texto": "Garantía del 5%"}]
                ),
                "Garantía del 10% [doc:1 p.2].",
                id="otra_cifra_con_cita_real",
            ),
            pytest.param(
                "¿Qué solvencia hay?", _fake_ctx(), "Un millón [doc:999].", id="cita_ajena"
            ),
        ],
    )
    def test_lo_cacheado_sin_respaldo_no_se_sirve(self, ask_client, pregunta, ctx, cacheada):
        llm = _LLM("ok")
        with (
            patch("services.rag.context.build_licitacion_context", return_value=ctx),
            patch("shared.cache.aget_cache") as cache,
        ):
            cache.return_value.aget.return_value = cacheada
            resp = _preguntar(ask_client, llm, question=pregunta, id_externo="EXP-1")

        assert llm.llamadas == []
        assert _evento(resp, "text")["text"] == SIN_RESPALDO

    def test_una_pregunta_de_pliego_sin_pliego_se_abstiene_sin_proveedor(self, ask_client):
        llm = _LLM("ok")
        ctx = _fake_ctx(chunks=[])
        with patch("services.rag.context.build_licitacion_context", return_value=ctx):
            resp = _preguntar(ask_client, llm, question="¿Qué garantías hay?", id_externo="EXP-1")

        assert llm.llamadas == []
        assert _evento(resp, "text")["text"] == SIN_RESPALDO
        assert '"sin_fuentes": true' in resp.text

    def test_una_cita_inventada_no_sale_como_respuesta(self, ask_client):
        llm = _LLM("Un millón [doc:999].")
        with patch("services.rag.context.build_licitacion_context", return_value=_fake_ctx()):
            resp = _preguntar(ask_client, llm, question="¿Qué solvencia hay?", id_externo="EXP-1")

        assert _evento(resp, "text")["text"] == SIN_RESPALDO
        assert "999" not in resp.text

    def test_un_fallo_al_calcular_las_citas_no_rompe_la_respuesta(self, ask_client):
        """El texto ya se entregó: el stream se cierra bien, sin evento de fuentes."""
        with (
            patch("services.rag.context.build_licitacion_context", return_value=_fake_ctx()),
            patch("services.rag.citas.evento_sources", side_effect=RuntimeError("citas")) as citas,
        ):
            resp = _preguntar(
                ask_client,
                _LLM("Respuesta de prueba", " con datos."),
                question="¿De qué trata?",
                id_externo="EXP-1",
            )

        citas.assert_called_once()
        eventos = _datos(resp)
        assert "".join(e.get("text", "") for e in eventos) == "Respuesta de prueba con datos."
        assert not [e for e in eventos if "sources" in e or "sin_fuentes" in e]


class TestResumenEndpoint:
    def test_licitacion_desconocida_es_404(self, ask_client):
        with patch("services.rag.context.build_licitacion_context", return_value=None):
            resp = ask_client.post("/api/v1/licitaciones/EXP-NADA/resumen", json={})
        assert resp.status_code == 404

    def test_el_id_con_barras_llega_entero(self, ask_client):
        """Con el conversor por defecto, estos expedientes daban 404 antes del handler."""
        with (
            patch(
                "services.rag.context.build_licitacion_context", return_value=_fake_ctx()
            ) as build,
            patch("llm.client.stream_llm_response", _LLM("ok")),
        ):
            resp = ask_client.post("/api/v1/licitaciones/PA-S 2026/000058/resumen", json={})

        assert resp.status_code == 200
        assert build.call_args.args[0] == "PA-S 2026/000058"

    def test_primero_la_meta_y_luego_el_texto(self, ask_client):
        llm = _LLM("## Qué se licita\n...")
        resp = _resumir(ask_client, llm)

        assert "text/event-stream" in resp.headers["content-type"]
        meta = _datos(resp)[0]["resumen_meta"]
        assert meta["has_pliego_text"] is True
        assert meta["documentos"][0]["filename"] == "PCAP.pdf"
        assert _evento(resp, "text")["text"] == "## Qué se licita\n..."
        (llamada,) = llm.llamadas
        assert llamada["mode"] == "resumen"
        assert llamada["max_tokens"] == 1500
        assert llamada["question"].startswith("Genera el resumen estructurado de esta licitación.")
        assert "[doc:N p.M]" in llamada["question"]
        assert llamada["docs"][0]["chunks"]

    def test_la_meta_dice_que_falta_el_texto_del_pliego(self, ask_client):
        resp = _resumir(ask_client, _LLM("ok"), _fake_ctx(chunks=[], has_pliego_text=False))
        assert _datos(resp)[0]["resumen_meta"]["has_pliego_text"] is False

    def test_un_fallo_del_proveedor_degrada(self, ask_client):
        evento = _evento(_resumir(ask_client, _LLM(falla=True)), "degraded")
        assert evento["degraded"] is True
        assert evento["reason"] == "provider_error"

    def test_presupuesto_agotado_es_429(self, ask_client):
        guard = MagicMock()
        guard.check.side_effect = LLMBudgetExceeded("daily", 10.0, 5.0)
        with patch("llm.budget.get_budget_guard", return_value=guard):
            assert ask_client.post(_RESUMEN, json={}).status_code == 429

    def test_el_segundo_sale_de_la_cache_salvo_con_force(self, ask_client):
        llm = _LLM("resumen generado")
        primero = _resumir(ask_client, llm)
        segundo = _resumir(ask_client, llm)

        assert len(llm.llamadas) == 1
        assert _datos(primero)[0]["resumen_meta"]["cached"] is False
        assert _datos(segundo)[0]["resumen_meta"]["cached"] is True
        assert "resumen generado" in segundo.text

        _resumir(ask_client, llm, force=True)
        assert len(llm.llamadas) == 2

    def test_una_respuesta_degradada_no_se_cachea(self, ask_client):
        assert _evento(_resumir(ask_client, _LLM()), "degraded")["degraded"] is True
        assert "Respuesta de prueba" in _resumir(ask_client, _LLM("Respuesta de prueba")).text


def test_ask_models_lista_los_modelos_y_el_de_por_defecto(ask_client):
    resp = ask_client.get(f"{_ASK}/models")
    assert resp.status_code == 200
    data = resp.json()
    assert any("gpt" in m for m in data["models"])
    assert any("claude" in m for m in data["models"])
    assert data["default"] in data["models"]


class TestStreamSseParada:
    """Cancelar la tarea de ``to_thread`` no detiene el hilo; la señal ``stop`` sí.

    Sin BD: ``_stream_sse``, el cliente LLM y los providers son los reales y solo
    se simulan los SDK. ``asyncio.run`` espera al executor antes de cerrar el loop,
    así que al volver los conteos son definitivos.
    """

    @pytest.fixture()
    def hilo_terminado(self) -> threading.Event:
        return threading.Event()

    @staticmethod
    def _factory(hilo_terminado: threading.Event):
        def _stream(stop: threading.Event) -> Iterator[str]:
            try:
                yield from stream_llm_response(
                    "pregunta de prueba", [], "gpt-6-luna", [], stop=stop
                )
            finally:
                hilo_terminado.set()

        return _stream

    def test_timeout_no_arranca_mas_llamadas_al_proveedor(self, monkeypatch, hilo_terminado):
        monkeypatch.setattr(settings, "ASK_LLM_TIMEOUT_SECONDS", 0.2, raising=False)
        # Con key, la cadena tiene cuatro candidatos de tres intentos por delante.
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")  # pragma: allowlist secret
        monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")  # pragma: allowlist secret
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # pragma: allowlist secret
        llamadas: list[str] = []
        timeout_vencido = threading.Event()

        def _lectura_colgada(*_args, **kwargs):
            # Una lectura HTTP que ``stop`` no despierta: el timeout de /ask vence mientras dura.
            llamadas.append(kwargs["model"])
            timeout_vencido.wait(5)
            raise TimeoutError("read timeout")

        openai_mod = MagicMock()
        openai_mod.OpenAI.return_value.chat.completions.create.side_effect = _lectura_colgada
        anthropic_mod = MagicMock()
        anthropic_mod.Anthropic.return_value.messages.stream.side_effect = _lectura_colgada

        async def _consumir() -> list[str]:
            eventos = [e async for e in _stream_sse(self._factory(hilo_terminado), [])]
            timeout_vencido.set()  # el stream ya entregó el timeout: la lectura puede fallar
            return eventos

        with patch.dict("sys.modules", {"openai": openai_mod, "anthropic": anthropic_mod}):
            eventos = asyncio.run(_consumir())

        assert '"reason": "timeout"' in "".join(eventos)
        assert eventos[-1] == "data: [DONE]\n\n"
        assert hilo_terminado.wait(5)
        assert llamadas == ["gpt-6-luna"]

    def test_desconexion_a_mitad_cierra_el_stream_del_proveedor(self, monkeypatch, hilo_terminado):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")  # pragma: allowlist secret

        class _StreamLento:
            total = 200
            leidos = 0
            cerrado = False

            def __iter__(self):
                for i in range(self.total):
                    threading.Event().wait(0.01)
                    self.leidos += 1
                    chunk = MagicMock()
                    chunk.choices = [MagicMock(**{"delta.content": f"t{i} "})]
                    yield chunk

            def close(self) -> None:
                self.cerrado = True

        sdk_stream = _StreamLento()
        openai_mod = MagicMock()
        openai_mod.OpenAI.return_value.chat.completions.create.return_value = sdk_stream

        async def _leer_un_chunk_y_desconectar() -> None:
            gen = _stream_sse(self._factory(hilo_terminado), [])
            async for evento in gen:
                if '"text"' in evento:
                    break
            await gen.aclose()  # lo que hace Starlette cuando el cliente se va

        with patch.dict("sys.modules", {"openai": openai_mod}):
            asyncio.run(_leer_un_chunk_y_desconectar())

        assert hilo_terminado.wait(5)
        assert sdk_stream.cerrado
        assert sdk_stream.leidos < sdk_stream.total
