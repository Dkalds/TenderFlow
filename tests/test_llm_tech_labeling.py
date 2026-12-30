"""Etiquetado de tecnología por LLM sobre metadata.

La frontera con el proveedor (``stream_llm_response``) se sustituye siempre. Lo que
se ejercita de verdad es el contrato de fallo del job: un item que falla no debe
quedar marcado como procesado.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

# Importado antes de la fixture ``job``: si su primera importación ocurriera con el
# repositorio ya sustituido, se quedaría con el doble el resto de la sesión.
import services.tech_signal  # noqa: F401
from config import settings
from db.repositories.feedback import FUENTE_REVISION_TI, FeedbackRepository
from db.repositories.tecnologia_pliego import (
    ES_TI_SENTINEL,
    NO_ES_TI_SENTINEL,
    SIN_EVIDENCIA_SENTINEL,
    TechSignal,
    TecnologiaPliegoRepository,
)
from llm import disponibilidad
from llm.providers import LLMAuthError, LLMModelUnavailableError
from scheduler.jobs.llm_tech_labeling import (
    FEEDBACK_SOURCE,
    _escribir_fila_feedback,
    batch_failed_systemically,
    run,
    run_cli,
)
from services.llm_tech_labeling import (
    METHOD,
    PREFIJO_VERSION,
    Clasificacion,
    build_docs,
    build_question,
    cita_verificable,
    classify_licitacion,
    normalizar_cita,
    parse_labels,
    signal_version,
    texto_enviado,
)
from services.ml.muestra_estratificada import SEMILLA_POR_DEFECTO, repartir_cuotas
from tests.escenarios import sembrar_licitacion

_VERSION = signal_version(settings.LLM_TECH_LABELING_MODEL)
_VACIA = '{"tecnologias": []}'


def _respuesta(*etiquetas: tuple[str, float, str | None], **campos: object) -> str:
    """JSON del LLM; cada etiqueta es ``(tecnologia, confianza, cita)``."""
    claves = ("tecnologia", "confidence", "evidencia")
    filas = [dict(zip(claves, etiqueta, strict=True)) for etiqueta in etiquetas]
    return json.dumps({"tecnologias": filas, **campos})


# ── Prompt y parseo ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "fragmento",
    [
        "cuya definición lo cubre",
        "Si ninguna definición lo cubre",
        # Sin el caso vacío declarado, el modelo fuerza la etiqueta más parecida.
        '"tecnologias": []',
        # Que la cita se verifica lo tiene que saber, o la parafrasea.
        "cita literal",
        "se descarta",
        # Sin definirla, un «no es TI» seguro llegaba con 0,95 y con 0,05.
        "confianza_es_ti es tu certeza en la respuesta que das en es_ti",
        "no es la probabilidad de que el contrato sea TI",
    ],
)
def test_la_pregunta_fija_el_contrato_de_la_respuesta(fragmento: str) -> None:
    assert fragmento in build_question()


class TestBuildDocs:
    def test_descripcion_travels_as_chunk_not_excerpt(self) -> None:
        """``_doc_block`` recorta ``descripcion`` a 300 chars; el chunk, a 3000."""
        [doc] = build_docs({"id_externo": "EXP-1", "titulo": "t", "descripcion": "x" * 2_000})
        assert doc["descripcion"] == ""
        assert doc["chunks"][0]["texto"] == "x" * 2_000

        [largo] = build_docs({"id_externo": "EXP-1", "descripcion": "x" * 10_000})
        assert len(largo["chunks"][0]["texto"]) == 3_000

    def test_carries_structural_metadata(self) -> None:
        metadata = {
            "cpv": "72260000",
            "importe": 245_000.0,
            "organo_contratacion": "Ayuntamiento",
        }
        [doc] = build_docs({"id_externo": "EXP-1", "titulo": "Soporte ERP", **metadata})
        assert {campo: doc[campo] for campo in metadata} == metadata

    def test_el_cliente_real_acepta_la_pregunta_y_monta_el_prompt(self) -> None:
        """``clasificacion`` es plantilla interna: supera los 2000 caracteres de /ask."""
        from llm.client import _validate_request
        from llm.prompts import build_messages

        docs = build_docs({"id_externo": "EXP-1", "titulo": "SAP", "descripcion": "d"})
        _validate_request(
            build_question(), docs, settings.LLM_TECH_LABELING_MODEL, mode="clasificacion"
        )

        system, messages = build_messages(build_question(), docs, [], mode="clasificacion")
        assert "JSON" in system
        assert "EXP-1" in messages[-1]["content"]


#: Lo «enviado» en los tests de parseo: una cita que no esté aquí se descarta.
_TEXTO = (
    "[EXP-1] Migración a SAP S/4HANA y soporte de Oracle Database\n"
    "Descripción: \n"
    "--- Fragmento de pliego (descripcion del anuncio) ---\n"
    "Licencias Oracle Database y mantenimiento evolutivo del ERP."
)
_ERP = ("ERP", 0.8, "mantenimiento evolutivo del ERP")
_FENCED = f"```json\n{_respuesta(('ORACLE', 0.7, 'Oracle Database'))}\n```"
_SIN_CITA = '{"tecnologias": [{"tecnologia": "SAP", "confidence": %s}]}'


def _parse(raw: str) -> Clasificacion:
    return parse_labels(raw, texto=_TEXTO, licitacion_id="EXP-1")


class TestParseLabels:
    @pytest.mark.parametrize(
        ("raw", "scores", "sin_evidencia"),
        [
            pytest.param(_respuesta(("SAP", 0.9, "S/4HANA")), {"SAP": 0.9}, (), id="json"),
            pytest.param(_FENCED, {"ORACLE": 0.7}, (), id="json-en-bloque-de-codigo"),
            pytest.param(_respuesta((" sap ", 0.8, "SAP")), {"SAP": 0.8}, (), id="normaliza"),
            pytest.param(
                _respuesta(("COBOL_MAINFRAME", 0.9, "ERP"), ("SAP", 0.6, "SAP")),
                {"SAP": 0.6},
                (),
                id="fuera-del-vocabulario",
            ),
            pytest.param(_SIN_CITA % 0.05, {}, (), id="ruido-por-confianza"),
            pytest.param(
                _respuesta(("SAP", 0.4, "SAP"), ("SAP", 0.85, "S/4HANA")),
                {"SAP": 0.85},
                (),
                id="repetida-gana-la-de-mas-confianza",
            ),
            pytest.param(
                _respuesta(("SAP", 0.95, "SAP Business One"), ("SAP", 0.7, "S/4HANA")),
                {"SAP": 0.7},
                (),
                id="repetida-gana-la-verificada",
            ),
            pytest.param(_VACIA, {}, (), id="ninguna"),
            pytest.param(_respuesta(("SAP", 0.9, "")), {}, ("SAP",), id="cita-vacia"),
            pytest.param(_SIN_CITA % 0.9, {}, ("SAP",), id="cita-ausente"),
            pytest.param(
                _respuesta(("SAP", 0.9, None), ("ORACLE", 0.8, "Oracle Database")),
                {"ORACLE": 0.8},
                ("SAP",),
                id="cita-null-tira-la-etiqueta-no-la-respuesta",
            ),
            pytest.param(
                _respuesta(("SAP", 0.9, "Migración a SAP S/4HANA"), ("WORKDAY", 0.8, "HCM")),
                {"SAP": 0.9},
                ("WORKDAY",),
                id="conserva-las-verificadas",
            ),
        ],
    )
    def test_etiquetas_que_quedan(
        self, raw: str, scores: dict[str, float], sin_evidencia: tuple[str, ...]
    ) -> None:
        resultado = _parse(raw)
        assert {t: s.score for t, s in resultado.scores.items()} == scores
        # Sin ``es_ti`` la respuesta sigue valiendo: el resto queda en su defecto.
        assert resultado == Clasificacion(scores=resultado.scores, sin_evidencia=sin_evidencia)

    def test_la_cita_verificada_queda_como_evidencia(self) -> None:
        scores = _parse(_respuesta(("SAP", 0.9, "S/4HANA"))).scores
        assert scores["SAP"].evidence == [{"quote": "S/4HANA", "source": "metadata"}]

    def test_a_quote_that_is_not_in_the_text_is_dropped_and_logged(self) -> None:
        cita = "Implantación de Salesforce Service Cloud"
        with patch("services.llm_tech_labeling.log") as mock_log:
            resultado = _parse(_respuesta(("SALESFORCE", 0.9, cita)))

        assert resultado == Clasificacion(scores={}, sin_evidencia=("SALESFORCE",))
        mock_log.info.assert_any_call(
            "llm_tech_label_sin_evidencia",
            licitacion_id="EXP-1",
            tecnologia="SALESFORCE",
            evidencia=cita,
        )

    @pytest.mark.parametrize(
        "raw",
        [_SIN_CITA % 4.2, "No he podido clasificar.", _respuesta(es_ti="puede")],
        ids=["confianza-fuera-de-rango", "sin-json", "es_ti-no-booleano"],
    )
    def test_respuesta_invalida(self, raw: str) -> None:
        with pytest.raises(ValueError):
            _parse(raw)

    @pytest.mark.parametrize(("es_ti", "familias"), [(True, {"ERP"}), (False, set())])
    def test_si_no_es_ti_se_descartan_las_familias(self, es_ti: bool, familias: set[str]) -> None:
        """Una familia en un contrato que no es TI es una contradicción: gana el nivel 1."""
        resultado = _parse(_respuesta(_ERP, es_ti=es_ti, confianza_es_ti=0.9))
        assert resultado.es_ti is es_ti
        assert resultado.confianza_es_ti == 0.9
        assert set(resultado.scores) == familias

    @pytest.mark.parametrize(
        ("campo", "valor", "esperado"),
        [
            ("otros_fabricantes", [" Qlik ", "qlik", "", "Z" * 90], ("Qlik", "Z" * 60)),
            ("otros_fabricantes", ["Qlik", 3, None, {"n": "x"}, "SUSE"], ("Qlik", "SUSE")),
            ("otros_fabricantes", None, ()),
            ("otros_fabricantes", "Qlik", ()),
            ("confianza_es_ti", 0.85, 0.85),
            ("confianza_es_ti", 1.5, None),
            ("confianza_es_ti", -0.1, None),
            ("confianza_es_ti", "alta", None),
            ("confianza_es_ti", True, None),  # pydantic lo convertiría en 1.0
            ("confianza_es_ti", [0.9], None),
        ],
    )
    def test_un_campo_informativo_mal_formado_no_anula_la_respuesta(
        self, campo: str, valor: object, esperado: object
    ) -> None:
        """Si la anulara, la licitación seguiría pendiente y se pagaría en cada corrida."""
        resultado = _parse(_respuesta(_ERP, **{"es_ti": True, campo: valor}))
        assert resultado.es_ti is True
        assert set(resultado.scores) == {"ERP"}
        assert getattr(resultado, campo) == esperado


class TestCitaVerificable:
    @pytest.mark.parametrize(
        ("cita", "texto"),
        [
            pytest.param(
                "Gestion economico financiera", "Gestión económico financiera", id="tildes"
            ),
            pytest.param("MANTENIMIENTO sap", "Mantenimiento SAP", id="mayusculas"),
            pytest.param('sistema "Aries"', "sistema «Aries»", id="comillas-angulares"),
            pytest.param(
                'sistema "Aries"',
                "sistema \N{LEFT DOUBLE QUOTATION MARK}Aries\N{RIGHT DOUBLE QUOTATION MARK}",
                id="comillas-tipograficas",
            ),
            pytest.param(
                "l'aplicació",
                "l\N{RIGHT SINGLE QUOTATION MARK}aplicació",
                id="apostrofo-tipografico",
            ),
            pytest.param("l'aplicació", "l\N{ACUTE ACCENT}aplicació", id="acento-como-apostrofo"),
            pytest.param("Lote 1 - Soporte", "Lote 1 \N{EN DASH} Soporte", id="guion-tipografico"),
            pytest.param("soporte del ERP", "soporte  del\nERP", id="espacios-y-saltos"),
            pytest.param(
                '"soporte del ERP."',
                "Contrato de soporte del ERP municipal",
                id="comillas-y-punto-de-la-cita",
            ),
        ],
    )
    def test_matches_after_normalising(self, cita: str, texto: str) -> None:
        assert cita_verificable(cita, normalizar_cita(texto))

    @pytest.mark.parametrize("cita", ["", "   ", '""', "...", " - "])
    def test_an_empty_quote_is_never_evidence(self, cita: str) -> None:
        assert not cita_verificable(cita, normalizar_cita('Soporte del ERP ... - ""'))

    def test_a_paraphrase_is_not_a_quote(self) -> None:
        texto = normalizar_cita("Mantenimiento del sistema SAP")
        assert not cita_verificable("mantenimiento SAP", texto)


_LIC_CON_SAP = {
    "id_externo": "EXP-T",
    "titulo": "Soporte del ERP municipal",
    "descripcion": "Mantenimiento evolutivo de SAP S/4HANA y de sus interfaces.",
    "cpv": "72267000",
    "organo_contratacion": "Ayuntamiento de Alcúdia",
}


def test_el_texto_enviado_es_el_bloque_de_contexto_que_recibe_el_modelo() -> None:
    from llm.prompts import build_messages

    docs = build_docs(_LIC_CON_SAP)
    _system, messages = build_messages(build_question(), docs, [], mode="clasificacion")
    bloque = texto_enviado(docs)

    assert "Mantenimiento evolutivo de SAP S/4HANA" in bloque
    assert f"<fuentes_no_confiables>\n{bloque}\n</fuentes_no_confiables>" in messages[-1]["content"]


@pytest.mark.parametrize(
    ("tecnologia", "cita", "vale"),
    [
        ("SAP", "mantenimiento evolutivo de SAP S/4HANA", True),
        ("DESARROLLO", "CPV: 72267000", True),
        # Copiada de las definiciones de la pregunta, no del anuncio.
        ("SAP", "Productos de SAP", False),
    ],
)
def test_la_cita_se_verifica_contra_el_anuncio(tecnologia: str, cita: str, vale: bool) -> None:
    raw = _respuesta((tecnologia, 0.9, cita))
    with patch("services.llm_tech_labeling.stream_llm_response", return_value=iter([raw])):
        resultado = classify_licitacion(_LIC_CON_SAP, model=settings.LLM_TECH_LABELING_MODEL)

    assert set(resultado.scores) == ({tecnologia} if vale else set())
    assert resultado.sin_evidencia == (() if vale else (tecnologia,))


def test_la_version_guarda_el_modelo_y_empieza_por_la_pregunta() -> None:
    """Lo pendiente se mira por la pregunta: cambiar de modelo no reetiqueta."""
    assert PREFIJO_VERSION == "llm-meta-v4/"
    assert signal_version("nvidia/modelo") == PREFIJO_VERSION + "nvidia/modelo"


# ── El job, sin BD ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("recuento", "sistemico"),
    [
        ({"error": 200}, True),
        ({"error": 3, "scored": 197}, False),
        ({"no_signal": 200}, False),
        ({}, False),
        ({"disabled": 1}, False),
        # Citas que no se sostienen no son infraestructura rota: el proveedor respondió.
        ({"error": 3, "sin_evidencia": 5}, False),
    ],
    ids=["todo-falla", "con-progreso", "sin-tecnologias", "vacio", "apagado", "sin-evidencia"],
)
def test_batch_failed_systemically(recuento: dict[str, int], sistemico: bool) -> None:
    counts = {"scored": 0, "no_signal": 0, "error": 0, "disabled": 0, **recuento}
    assert batch_failed_systemically(counts) is sistemico


@pytest.fixture
def job(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """El job con repositorio, guard, merge, feedback, eventos y LLM sustituidos."""
    monkeypatch.setattr(settings, "LLM_TECH_LABELING_ENABLED", True)
    monkeypatch.setattr(settings, "LLM_TECH_FEEDBACK_ENABLED", True)
    dobles = SimpleNamespace(repo=MagicMock(), feedback=MagicMock(), llm=MagicMock())
    dobles.llm.side_effect = lambda *_a, **_k: iter([_VACIA])
    dobles.repo.list_metadata_pending_llm_signal.return_value = [
        {
            "id_externo": "EXP-E1",
            "titulo": "Soporte del ERP municipal",
            "descripcion": "Mantenimiento evolutivo de la aplicación de nóminas.",
        }
    ]
    for ruta, doble in {
        "db.repositories.tecnologia_pliego.TecnologiaPliegoRepository": lambda: dobles.repo,
        "db.repositories.feedback.FeedbackRepository": lambda: dobles.feedback,
        "llm.budget.get_budget_guard": MagicMock(),
        "observability.ops_events.record_event": MagicMock(),
        "services.tech_signal.merge_doc_signals": lambda **_: {"licitaciones_merged": 0},
        "services.llm_tech_labeling.stream_llm_response": dobles.llm,
    }.items():
        monkeypatch.setattr(ruta, doble)
    return dobles


def _tres_pendientes() -> list[dict[str, str]]:
    return [{"id_externo": f"EXP-{i}", "titulo": "t", "descripcion": "d"} for i in range(3)]


class TestLoQuePersisteElJob:
    @staticmethod
    def _run_with(job: SimpleNamespace, raw: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """Corre el lote de una licitación: los contadores y la fila que guardó."""
        job.llm.side_effect = lambda *_a, **_k: iter([raw])
        counts = run()
        job.repo.upsert_signals.assert_called_once()
        args, fila = job.repo.upsert_signals.call_args
        assert args == ("EXP-E1",)
        assert fila.pop("method") == METHOD
        assert fila.pop("signal_version") == _VERSION
        return counts, fila

    def test_si_falla_el_feedback_no_se_guarda_la_senal(self, job) -> None:
        """La señal saca el expediente de los próximos lotes: esa fila no se escribiría nunca."""
        job.llm.side_effect = [iter([_respuesta(es_ti=True, confianza_es_ti=0.9)])]
        job.feedback.insert.side_effect = RuntimeError("BD caída")

        counts = run()

        job.feedback.insert.assert_called_once()
        job.repo.upsert_signals.assert_not_called()
        assert counts["error"] == 1
        assert counts["feedback_escrito"] == 0

    def test_all_labels_without_evidence_store_the_sin_evidencia_sentinel(self, job) -> None:
        """No es «ninguna tecnología»: el LLM afirmó una y no la sostuvo."""
        counts, fila = self._run_with(job, _respuesta(("SAP", 0.95, "Migración a SAP S/4HANA")))

        assert fila == {"scores": {}, "sin_evidencia": True}
        assert counts["sin_evidencia"] == counts["etiquetas_sin_evidencia"] == 1
        assert counts["no_signal"] == counts["scored"] == 0
        # Tampoco un «no relevante» en la cola humana: es justo lo dudoso.
        assert job.feedback.mock_calls == []

    def test_a_genuine_empty_answer_still_writes_no_signal(self, job) -> None:
        counts, fila = self._run_with(job, _VACIA)

        assert fila == {"scores": {}, "sin_evidencia": False}
        assert counts["no_signal"] == counts["es_ti_sin_respuesta"] == 1
        assert counts["sin_evidencia"] == counts["etiquetas_sin_evidencia"] == 0

    def test_a_partial_drop_keeps_the_verified_labels(self, job) -> None:
        counts, fila = self._run_with(
            job,
            _respuesta(
                ("DESARROLLO", 0.9, "Mantenimiento evolutivo de la aplicación"),
                ("SAP", 0.9, "SAP S/4HANA"),
            ),
        )

        # SAP queda a 0: consta que la nombró, sin que etiquete.
        assert {t: s.score for t, s in fila["scores"].items()} == {"DESARROLLO": 0.9, "SAP": 0.0}
        assert fila["sin_evidencia"] is False
        assert counts["scored"] == counts["etiquetas_sin_evidencia"] == 1
        assert counts["sin_evidencia"] == 0

    def test_no_es_ti_deja_su_marcador(self, job) -> None:
        counts, fila = self._run_with(job, _respuesta(es_ti=False, confianza_es_ti=0.85))

        marcador = TechSignal(
            score=0.0, evidence=[{"es_ti": False, "confianza": 0.85, "otros_fabricantes": []}]
        )
        assert fila == {"scores": {NO_ES_TI_SENTINEL: marcador}, "sin_evidencia": False}
        assert counts["es_ti_no"] == 1

    def test_una_sola_llamada_lleva_familias_y_marcador_juntos(self, job) -> None:
        """Dos llamadas al mismo ``method`` se pisarían: ``upsert_signals`` borra por él."""
        cita = "Mantenimiento evolutivo de la aplicación de nóminas"
        counts, fila = self._run_with(
            job, _respuesta(("SAP", 0.9, cita), es_ti=True, confianza_es_ti=0.9)
        )

        assert {t: s.score for t, s in fila["scores"].items()} == {"SAP": 0.9, ES_TI_SENTINEL: 0.0}
        assert counts["scored"] == counts["es_ti_si"] == 1


def test_con_muestra_se_procesa_la_muestra_entera_y_no_el_backlog(job, monkeypatch) -> None:
    """``LLM_TECH_LABELING_BATCH`` acota el backlog, no el drenado manual de la muestra."""
    monkeypatch.setattr(settings, "LLM_TECH_LABELING_BATCH", 1)
    tamanos = {"pscp|otros|es|sin_kw|sin_modelo": 5}
    job.repo.tamanos_estratos_muestra.return_value = tamanos
    job.repo.list_muestra_pending_llm_signal.return_value = _tres_pendientes()

    counts = run(muestra=50, semilla="sem-x")

    job.repo.list_metadata_pending_llm_signal.assert_not_called()
    job.repo.tamanos_estratos_muestra.assert_called_once_with()
    job.repo.list_muestra_pending_llm_signal.assert_called_once_with(
        cuotas=repartir_cuotas(tamanos, 50),
        semilla="sem-x",
        prefijo_version=PREFIJO_VERSION,
        method=METHOD,
    )
    assert counts["muestra"] == 50
    assert counts["muestra_pendientes"] == counts["no_signal"] == 3


@pytest.mark.parametrize(
    ("presupuesto_s", "instantes", "procesadas"),
    [
        # inicio, antes del 1.º (cabe) y antes del 2.º (agotado).
        (600.0, [0.0, 0.0, 700.0], 1),
        (None, [0.0], 3),
    ],
    ids=["agotado", "sin-tope"],
)
def test_agotado_el_reloj_lo_que_queda_sigue_pendiente(
    job, presupuesto_s: float | None, instantes: list[float], procesadas: int
) -> None:
    job.repo.list_metadata_pending_llm_signal.return_value = _tres_pendientes()
    with patch("scheduler.jobs.llm_tech_labeling.time") as reloj:
        reloj.monotonic.side_effect = instantes
        counts = run(presupuesto_s=presupuesto_s)

    assert job.repo.upsert_signals.call_count == counts["no_signal"] == procesadas
    assert counts["tiempo_agotado"] == (procesadas < 3)
    # Cortar por tiempo no es un lote caído: no suelta la ventana diaria.
    assert batch_failed_systemically(counts) is False


@pytest.mark.parametrize(
    ("error", "status_code", "clave", "ausente"),
    [
        (LLMAuthError, 401, "credencial_rechazada", "modelo_no_disponible"),
        (LLMModelUnavailableError, 410, "modelo_no_disponible", "credencial_rechazada"),
    ],
)
def test_key_rechazada_o_modelo_retirado_cortan_el_lote_y_dicen_por_que(
    job, error: Any, status_code: int, clave: str, ausente: str
) -> None:
    """Fallan igual en todo lo que queda: seguir repetiría la misma llamada 200 veces."""
    job.repo.list_metadata_pending_llm_signal.return_value = _tres_pendientes()
    job.llm.side_effect = error(model=settings.LLM_TECH_LABELING_MODEL, status_code=status_code)

    counts = run()

    assert job.llm.call_count == 1
    assert counts["error"] == 1
    assert f"HTTP {status_code}" in counts[clave]
    assert ausente not in counts
    job.repo.upsert_signals.assert_not_called()
    assert batch_failed_systemically(counts) is True


def test_un_modelo_que_contesta_vacio_se_releva_a_mitad_del_lote(job, monkeypatch) -> None:
    """Lo que queda del lote lo etiqueta otro, y la versión dice cuál."""
    monkeypatch.setattr(disponibilidad, "_sondeos", {})
    monkeypatch.setattr(disponibilidad, "_vacias_seguidas", {})
    monkeypatch.setattr(
        "services.modelos_llm.modelo_para",
        lambda _tarea, _conf: "z-ai/b" if "nvidia/a" in disponibilidad._sondeos else "nvidia/a",
    )
    job.repo.list_metadata_pending_llm_signal.return_value = [
        {"id_externo": f"EXP-V{i}", "titulo": "t", "descripcion": "d"} for i in range(5)
    ]
    job.llm.side_effect = lambda **k: iter(["" if k["model"] == "nvidia/a" else _VACIA])

    counts = run()

    assert counts["error"] == 3
    versiones = [c.kwargs["signal_version"] for c in job.repo.upsert_signals.call_args_list]
    assert versiones == [signal_version("z-ai/b")] * 2


@pytest.mark.parametrize(
    ("scores", "es_ti"),
    [
        ({}, True),
        ({"SAP": TechSignal(score=0.5), "ORACLE": TechSignal(score=0.3)}, True),
        ({}, False),
    ],
    ids=["ti-sin-familia", "ti-bajo-el-umbral", "no-ti"],
)
def test_relevante_es_la_respuesta_del_nivel_1(scores: dict[str, TechSignal], es_ti: bool) -> None:
    """No depende de si el nivel 2 encontró una familia por encima del umbral."""
    repo = MagicMock()
    _escribir_fila_feedback(
        repo, "EXP-U", Clasificacion(scores=scores, es_ti=es_ti), version="v-test", umbral=0.9
    )

    repo.insert.assert_called_once_with(
        expediente="EXP-U",
        relevante=es_ti,
        nota=f"{FEEDBACK_SOURCE}:v-test",
        tecnologia=None,
        tecnologias_secundarias=[],
        source=FEEDBACK_SOURCE,
    )


def test_sin_es_ti_no_escribe_fila() -> None:
    repo = MagicMock()
    _escribir_fila_feedback(repo, "EXP-U0", Clasificacion(scores={}), version="v", umbral=0.9)
    repo.insert.assert_not_called()


class TestRunCli:
    @pytest.fixture
    def run_mock(self, monkeypatch: pytest.MonkeyPatch) -> MagicMock:
        doble = MagicMock(return_value={"scored": 0, "no_signal": 0, "error": 0, "disabled": 0})
        monkeypatch.setattr("scheduler.jobs.llm_tech_labeling.run", doble)
        return doble

    @pytest.mark.parametrize(
        ("argv", "esperado"),
        [
            ([], {"muestra": None, "semilla": SEMILLA_POR_DEFECTO}),
            (["--muestra", "10", "--semilla", "x"], {"muestra": 10, "semilla": "x"}),
        ],
        ids=["sin-flags", "con-flags"],
    )
    def test_los_flags_llegan_a_run(self, run_mock, argv: list[str], esperado: dict) -> None:
        with patch("db.database.init_db") as init_db:
            assert run_cli(argv) == 0

        run_mock.assert_called_once_with(**esperado)
        init_db.assert_called_once_with()

    def test_muestra_cero_se_rechaza(self, run_mock) -> None:
        with patch("db.database.init_db"), pytest.raises(SystemExit):
            run_cli(["--muestra", "0"])

        run_mock.assert_not_called()


class TestPasoDelPipeline:
    """El paso canónico no puede quemar la ventana diaria en silencio."""

    @staticmethod
    def _correr(resumen: dict[str, object]) -> MagicMock:
        from scheduler.pipeline_pasos_impl import _run_llm_tech_labeling

        counts = {"scored": 0, "no_signal": 0, "error": 0, "disabled": 0, **resumen}
        with (
            patch("scheduler.jobs.llm_tech_labeling.run", return_value=counts) as run_mock,
            patch(
                "scheduler.pipeline_pasos_impl._run_periodic", side_effect=lambda _n, _t, fn: fn()
            ),
        ):
            _run_llm_tech_labeling()
        return run_mock

    @pytest.mark.parametrize(
        ("resumen", "mensaje"),
        [
            ({"error": 5}, "falló entero"),
            # El mensaje es el cuerpo del email de alerta: tiene que nombrar la causa.
            ({"error": 1, "credencial_rechazada": "rechazó la API key (HTTP 401)"}, "HTTP 401"),
            ({"error": 1, "modelo_no_disponible": "no sirve el modelo (HTTP 410)"}, "HTTP 410"),
        ],
        ids=["todo-falla", "key-rechazada", "modelo-retirado"],
    )
    def test_un_lote_caido_propaga_su_causa(self, resumen: dict, mensaje: str) -> None:
        """Lanzar es lo que hace a ``_run_periodic`` soltar el lock del día."""
        with pytest.raises(RuntimeError, match=mensaje):
            self._correr(resumen)

    @pytest.mark.parametrize(
        "resumen", [{"scored": 10, "no_signal": 2, "error": 1}, {"disabled": 1}]
    )
    def test_un_lote_normal_o_apagado_no_lanza(self, resumen: dict, monkeypatch) -> None:
        monkeypatch.setattr(settings, "LLM_TECH_LABELING_BUDGET_S", 321)
        # Comparte el step de cierre con lo que viene detrás: va acotado por reloj.
        self._correr(resumen).assert_called_once_with(presupuesto_s=321.0)


# ── Selección de pendientes y job, contra Postgres ────────────────────────


@pytest.fixture
def repo(tmp_db) -> TecnologiaPliegoRepository:
    return TecnologiaPliegoRepository()


#: Cita que sí está en el anuncio que siembra ``_sembrar``.
_CITA = "Mantenimiento del ERP"


def _sembrar(id_externo: str, fecha: str = "2026-06-01", **campos: object) -> None:
    sembrar_licitacion(
        id_externo,
        f"Contrato {id_externo}",
        **{"descripcion": _CITA, "fecha_publicacion": fecha, **campos},
    )


def _ids(filas: list[dict[str, Any]]) -> list[str]:
    return [f["id_externo"] for f in filas]


class TestListMetadataPendingLlmSignal:
    def test_most_recent_first(self, repo) -> None:
        _sembrar("EXP-OLD", fecha="2020-01-01")
        _sembrar("EXP-NEW", fecha="2026-08-01")

        pendientes = repo.list_metadata_pending_llm_signal(prefijo_version="v1")

        assert _ids(pendientes) == ["EXP-NEW", "EXP-OLD"]
        assert pendientes[0]["descripcion"] == _CITA

    @pytest.mark.parametrize(
        ("senal", "pendientes_v1"),
        [
            ({"method": METHOD, "scores": {"SAP": TechSignal(score=0.9)}}, []),
            ({"method": METHOD, "scores": {}}, []),
            ({"method": METHOD, "scores": {}, "sin_evidencia": True}, []),
            ({"method": "keywords", "scores": {"SAP": TechSignal(score=0.9)}}, ["EXP-P"]),
        ],
        ids=["etiquetada", "sin-tecnologia", "sin-evidencia", "senal-de-otro-metodo"],
    )
    def test_lo_ya_respondido_espera_al_siguiente_bump_de_version(
        self, repo, senal: dict[str, Any], pendientes_v1: list[str]
    ) -> None:
        _sembrar("EXP-P")
        # Con el nombre del modelo detrás: que lo respondiera otro no lo reabre.
        repo.upsert_signals("EXP-P", signal_version="v1/nvidia/retirado", **senal)

        assert _ids(repo.list_metadata_pending_llm_signal(prefijo_version="v1/")) == pendientes_v1
        assert _ids(repo.list_metadata_pending_llm_signal(prefijo_version="v2/")) == ["EXP-P"]


class TestMuestraEstratificada:
    _CLAVE = "pscp|otros|es|sin_kw|sin_modelo"

    @staticmethod
    def _sembrar_estrato(*ids: str, fuente: str = "pscp", **campos: object) -> None:
        for id_externo in ids:
            _sembrar(id_externo, **{"fuente": fuente, "cpv": None, **campos})

    def _muestra(self, repo, cuota: int, semilla: str) -> list[dict[str, Any]]:
        return repo.list_muestra_pending_llm_signal(
            cuotas={self._CLAVE: cuota}, semilla=semilla, prefijo_version="v1"
        )

    def test_sizes_per_stratum_cover_each_dimension(self, repo) -> None:
        """Las cinco dimensiones, con ``ccaa``/``ml_proba`` NULL y una fuente ``bulk_*``."""
        self._sembrar_estrato("EST-1", "EST-6", cpv="48000000-8")
        self._sembrar_estrato(
            "EST-2",
            fuente="ted",
            cpv="72212200-1",
            ccaa="Cataluña",
            ml_proba=0.1,
            tecnologia="SAP",
        )
        self._sembrar_estrato(
            "EST-3", fuente="bulk_202409", cpv="79999999-0", ccaa="País Vasco", ml_proba=0.5
        )
        self._sembrar_estrato(
            "EST-4",
            fuente="placsp_watched_company_awards",
            cpv="79999999-0",
            ccaa="Galicia",
            ml_proba=0.85,
            tecnologia="ERP",
        )
        self._sembrar_estrato("EST-5", fuente="otro_conector_raro", ccaa="Navarra")

        assert repo.tamanos_estratos_muestra() == {
            "pscp|48|es|sin_kw|sin_modelo": 2,
            "ted|72|ca|kw|baja": 1,
            "placsp|otros|eu|sin_kw|media": 1,
            "placsp|otros|gl|kw|alta": 1,
            "otras|otros|eu|sin_kw|sin_modelo": 1,
        }

    def test_respects_quotas_and_is_deterministic_for_a_seed(self, repo) -> None:
        """El orden es el de ``md5(id || semilla)``, precalculado con ``hashlib``."""
        self._sembrar_estrato("EST-Q1", "EST-Q2", "EST-Q3", "EST-Q4", "EST-Q5")

        primera = self._muestra(repo, 2, "test-seed")
        assert set(_ids(primera)) == {"EST-Q2", "EST-Q4"}
        assert set(_ids(self._muestra(repo, 2, "test-seed"))) == {"EST-Q2", "EST-Q4"}
        assert set(_ids(self._muestra(repo, 2, "otra-semilla"))) == {"EST-Q1", "EST-Q4"}

    def test_excludes_a_tender_with_a_current_answer(self, repo) -> None:
        self._sembrar_estrato("EXC-1", "EXC-2", "EXC-3")
        repo.upsert_signals("EXC-2", method=METHOD, signal_version="v1", scores={})

        assert set(_ids(self._muestra(repo, 3, "seed-excl"))) == {"EXC-1", "EXC-3"}

    def test_returns_the_same_rows_as_list_metadata_pending_llm_signal(self, repo) -> None:
        self._sembrar_estrato("EST-SHAPE")

        [de_la_muestra] = self._muestra(repo, 1, "shape-seed")
        [normal] = repo.list_metadata_pending_llm_signal(prefijo_version="v1")
        assert de_la_muestra == normal


def _filas(sql: str, id_externo: str) -> list[tuple]:
    from db.database import connect

    with connect() as c:
        return [tuple(f) for f in c.execute(sql, (id_externo,)).fetchall()]


def _resumen_ml(id_externo: str) -> str | None:
    [(resumen,)] = _filas(
        "SELECT ml_tecnologias FROM licitaciones WHERE id_externo = %s", id_externo
    )
    return resumen


class TestRunJob:
    @pytest.fixture(autouse=True)
    def _enable(self, monkeypatch) -> None:
        monkeypatch.setattr(settings, "LLM_TECH_LABELING_ENABLED", True)
        monkeypatch.setattr(settings, "LLM_TECH_LABELING_BATCH", 10)

    @staticmethod
    def _run(*respuestas: Any) -> dict[str, Any]:
        """Corre el job; cada respuesta es el texto del LLM de un item, o su excepción."""
        efectos = [r if isinstance(r, Exception) else iter([r] if r else []) for r in respuestas]
        with patch("services.llm_tech_labeling.stream_llm_response", side_effect=efectos):
            return run()

    @staticmethod
    def _pendientes(repo) -> list[str]:
        return _ids(repo.list_metadata_pending_llm_signal(prefijo_version=PREFIJO_VERSION))

    def test_disabled_flag_is_a_noop(self, repo, monkeypatch) -> None:
        monkeypatch.setattr(settings, "LLM_TECH_LABELING_ENABLED", False)
        _sembrar("EXP-J0")

        assert self._run()["disabled"] == 1
        assert repo.list_for_licitacion("EXP-J0") == []

    @pytest.mark.parametrize(
        ("confianza", "resumen"),
        [(0.92, "SAP"), (0.3, None)],
        ids=["llega-al-resumen", "baja-confianza-solo-trazable"],
    )
    def test_persists_signal_and_merges(self, repo, confianza: float, resumen: str | None) -> None:
        _sembrar("EXP-J1")

        counts = self._run(_respuesta(("SAP", confianza, _CITA)))

        assert (counts["scored"], counts["error"]) == (1, 0)
        senales = repo.list_for_licitacion("EXP-J1")
        assert [(s["tecnologia"], s["method"]) for s in senales] == [("SAP", METHOD)]
        assert (_resumen_ml("EXP-J1") or None) == resumen

    def test_empty_answer_writes_the_sentinel(self, repo) -> None:
        _sembrar("EXP-J3")

        assert self._run(_VACIA)["no_signal"] == 1
        assert self._pendientes(repo) == []

    @pytest.mark.parametrize("raw", ["", "lo siento, no puedo"], ids=["stream-vacio", "sin-json"])
    def test_un_fallo_cuenta_error_y_la_deja_pendiente(self, repo, raw: str) -> None:
        """Sin API key el provider no emite nada, y eso no es «sin tecnología»."""
        _sembrar("EXP-J4")

        counts = self._run(raw)

        assert (counts["scored"], counts["error"]) == (0, 1)
        assert self._pendientes(repo) == ["EXP-J4"]
        assert repo.list_for_licitacion("EXP-J4") == []

    def test_one_failure_does_not_abort_the_batch(self, repo) -> None:
        _sembrar("EXP-J6", fecha="2026-08-02")
        _sembrar("EXP-J7", fecha="2026-08-01")

        counts = self._run(RuntimeError("boom"), _respuesta(("SAP", 0.9, _CITA)))

        assert (counts["scored"], counts["error"]) == (1, 1)

    def test_budget_exhaustion_stops_cleanly(self, repo) -> None:
        from llm.budget import LLMBudgetExceeded

        _sembrar("EXP-J8", fecha="2026-08-02")
        _sembrar("EXP-J9", fecha="2026-08-01")
        agotado = LLMBudgetExceeded("daily", 6.0, 5.0)

        with patch("llm.budget.BudgetGuard.check", side_effect=[None, agotado]):
            counts = self._run(_respuesta(("SAP", 0.9, _CITA)))

        assert (counts["scored"], counts["error"], counts["budget_exhausted"]) == (1, 0, 1)
        assert self._pendientes(repo) == ["EXP-J9"]

    def test_labels_without_evidence_write_the_sin_evidencia_sentinel(self, repo) -> None:
        """Queda procesada para esta versión, pero ni como SAP ni como «sin tecnología»."""
        _sembrar("EXP-J11")

        counts = self._run(_respuesta(("SAP", 0.95, "Migración a SAP S/4HANA")))

        assert counts["sin_evidencia"] == counts["etiquetas_sin_evidencia"] == 1
        assert counts["no_signal"] == 0
        assert self._pendientes(repo) == []
        assert repo.list_for_licitacion("EXP-J11") == []
        filas = _filas(
            "SELECT tecnologia, score FROM licitacion_tecnologia_pliego WHERE licitacion_id = %s",
            "EXP-J11",
        )
        assert [(t, float(score)) for t, score in filas] == [(SIN_EVIDENCIA_SENTINEL, 0.0)]
        assert not _resumen_ml("EXP-J11")


class TestWriteFeedback:
    """El feedback automático vacía la cola humana sin realimentar al modelo."""

    @pytest.fixture(autouse=True)
    def _enable(self, repo, monkeypatch) -> None:
        monkeypatch.setattr(settings, "LLM_TECH_LABELING_ENABLED", True)
        monkeypatch.setattr(settings, "LLM_TECH_FEEDBACK_ENABLED", True)
        monkeypatch.setattr(settings, "LLM_TECH_FEEDBACK_MIN_CONF", 0.9)
        _sembrar("EXP-F")

    @staticmethod
    def _feedback() -> list[tuple]:
        return _filas(
            "SELECT relevante, tecnologia, source FROM ml_feedback WHERE expediente = %s", "EXP-F"
        )

    @pytest.mark.parametrize(
        ("raw", "filas", "recuento"),
        [
            pytest.param(
                _respuesta(("SAP", 0.97, _CITA), es_ti=True),
                [(1, "SAP", "llm_batch")],
                {"feedback_escrito": 1},
                id="ti-con-sap",
            ),
            pytest.param(
                _respuesta(("ORACLE", 0.95, _CITA), es_ti=True),
                [(1, "ORACLE", "llm_batch")],
                {"feedback_escrito": 1},
                id="relevante-no-es-solo-sap",
            ),
            pytest.param(
                _respuesta(es_ti=False),
                [(0, None, "llm_batch")],
                {"feedback_escrito": 1},
                id="no-ti",
            ),
            pytest.param(
                _respuesta(("SAP", 0.97, _CITA)),
                [],
                {"feedback_escrito": 0, "feedback_omitido": 1},
                id="sin-respuesta-de-nivel-1-queda-para-un-humano",
            ),
            pytest.param(
                _respuesta(("SAP", 0.99, "Licencias SAP ECC")),
                [],
                {"feedback_escrito": 0, "sin_evidencia": 1},
                id="sin-evidencia-queda-para-un-humano",
            ),
        ],
    )
    def test_que_fila_se_escribe(self, raw: str, filas: list, recuento: dict[str, int]) -> None:
        counts = TestRunJob._run(raw)

        assert {clave: counts[clave] for clave in recuento} == recuento
        assert self._feedback() == filas

    def test_disabled_flag_writes_nothing(self, monkeypatch) -> None:
        monkeypatch.setattr(settings, "LLM_TECH_FEEDBACK_ENABLED", False)

        counts = TestRunJob._run(_respuesta(("SAP", 0.99, _CITA), es_ti=True))

        assert (counts["scored"], counts["feedback_escrito"]) == (1, 0)
        assert self._feedback() == []

    def test_does_not_overwrite_an_existing_human_label(self) -> None:
        FeedbackRepository().insert(
            expediente="EXP-F", relevante=False, nota="revisado a mano", tecnologia=None
        )

        counts = TestRunJob._run(_respuesta(("SAP", 0.99, _CITA), es_ti=True))

        assert counts["feedback_omitido"] == 1
        assert self._feedback() == [(0, None, "human")]

    def test_written_label_removes_it_from_the_human_queue(self) -> None:
        from db.repositories.licitaciones import LicitacionRepository

        cola = LicitacionRepository()
        assert "EXP-F" in _ids(cola.get_unlabelled_candidates(10))

        TestRunJob._run(_respuesta(("SAP", 0.99, _CITA), es_ti=True))

        assert "EXP-F" not in _ids(cola.get_unlabelled_candidates(10))


class TestTrainingIgnoresAutomaticFeedback:
    """Guard anti-realimentación: el modelo no aprende de sus propias etiquetas."""

    @staticmethod
    def _etiqueta_de_entrenamiento(id_externo: str) -> int:
        """Lo que ``train_from_db`` aprendería; sin keyword ni tecnología la base es 0."""
        from db.repositories.ml_dataset import feedback_humano_es_ti
        from services.ml.classifier_training import etiquetar_dataset_sap

        lic = pd.DataFrame([{"id_externo": id_externo, "raw_keywords": None, "tecnologia": None}])
        [etiqueta] = etiquetar_dataset_sap(lic, feedback_humano_es_ti())["es_relevante"]
        return int(etiqueta)

    @pytest.mark.parametrize(
        ("source", "etiqueta"),
        # Una fila `human` (histórica) significaba «es SAP», no «es TI».
        [("llm_batch", 0), ("human", 0), (FUENTE_REVISION_TI, 1)],
    )
    def test_solo_la_revision_ti_pisa_la_etiqueta_base(
        self, tmp_db, source: str, etiqueta: int
    ) -> None:
        _sembrar("EXP-T")
        FeedbackRepository().insert(expediente="EXP-T", relevante=True, nota="x", source=source)

        assert self._etiqueta_de_entrenamiento("EXP-T") == etiqueta

    def test_una_correccion_manda_sobre_la_revision_anterior(self, tmp_db) -> None:
        """La corrección se inserta primero: en orden físico, la última fila es la vieja."""
        from db.database import connect

        _sembrar("EXP-T3")
        with connect() as c:
            for relevante, dia in ((1, "20"), (0, "01")):
                c.execute(
                    "INSERT INTO ml_feedback (expediente, relevante, source, created_at) "
                    "VALUES ('EXP-T3', %s, %s, %s)",
                    (relevante, FUENTE_REVISION_TI, f"2026-09-{dia}T10:00:00+00:00"),
                )

        assert self._etiqueta_de_entrenamiento("EXP-T3") == 1

    def test_retrain_counter_ignores_automatic_feedback(self, tmp_db) -> None:
        """Un lote del LLM no puede disparar el reentrenamiento semanal."""
        from db.model_registry import feedbacks_since_last_train

        repo = FeedbackRepository()
        for i in range(3):
            repo.insert(expediente=f"EXP-C{i}", relevante=False, nota="llm", source="llm_batch")
        assert feedbacks_since_last_train("nivel1") == 0

        repo.insert(expediente="EXP-CH", relevante=True, nota="a mano")
        assert feedbacks_since_last_train("nivel1") == 1
