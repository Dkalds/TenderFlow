"""La ruta ``/search/semantic`` entera, con los dos motores sustituidos.

Qué ``source`` sale por cada camino y qué recibe cada motor. Las piezas sueltas están en
``tests/test_search_semantic_source.py`` y el SQL en ``tests/test_search_semantic_hybrid.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import anyio
import pytest
from pydantic import ValidationError

import api.routes.search as ruta
import services.investigador.busqueda as busqueda
import services.investigador.search_engine as motor_fusion
from api.routes.search import SemanticHit, SemanticSearchRequest, SemanticSearchResponse
from db.search_backend import document_embeddings_available
from services.investigador.busqueda import FUENTE_FILTROS as SOURCE_FILTROS
from services.investigador.busqueda import FUENTE_FUSION as SOURCE_RRF
from services.investigador.busqueda import FUENTE_LITERAL as SOURCE_LIKE
from services.investigador.busqueda import FUENTE_TEXTO as SOURCE_FTS
from services.investigador.busqueda import FUENTES as SEARCH_SOURCES
from services.investigador.busqueda import Resultado


def _doc(id_externo: str) -> dict[str, Any]:
    """Un documento de ``hybrid_search_docs``, con el fragmento que lo hace «por significado»."""
    chunks = [{"chunk_id": 1, "chunk_index": 0, "texto": "fragmento"}]
    return {"id_externo": id_externo, "rrf_score": 0.03, "chunks": chunks}


def _hit(id_externo: str, **extra: Any) -> dict[str, Any]:
    """Un resultado tal como lo devuelve ``services.investigador.busqueda``."""
    return {
        **dict.fromkeys(SemanticHit.model_fields),
        "id_externo": id_externo,
        "titulo": f"Licitación {id_externo}",
        "score": 1.0,
        "coincide_en": ["anuncio"],
        "terminos_ausentes": [],
        "titulo_tramos": [],
        "extracto": [],
        **extra,
    }


class _MotorFalso:
    """Doble de la fusión y del texto; registra con qué y en qué orden se llaman."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.fused = [_doc("A")]
        self.texto = [_hit("B")]
        self.fuente = SOURCE_FTS
        self.fusion_falla = False
        self.fusion: dict[str, Any] = {}
        self.consulta: Any = None
        self.ambito: Any = None
        self.llamadas: list[str] = []
        self.pools: list[str] = []
        self.log = MagicMock()
        # La flag vive en BD: aquí, encendida salvo que el test la apague.
        self.semantica_activa = MagicMock(return_value=True)
        self.embeddings_available = MagicMock(return_value=True)

        monkeypatch.setattr(ruta, "log", self.log)
        monkeypatch.setattr(ruta, "run_db", self._pool("db"))
        monkeypatch.setattr(ruta, "run_ml", self._pool("ml"))
        monkeypatch.setattr(motor_fusion, "hybrid_search", self._hybrid_search)
        monkeypatch.setattr(busqueda, "semantica_activa", self.semantica_activa)
        monkeypatch.setattr("services.embeddings.embeddings_available", self.embeddings_available)
        monkeypatch.setattr(busqueda, "buscar_por_texto", self._buscar_por_texto)
        monkeypatch.setattr(
            busqueda.repo, "anuncios_por_id", lambda ids, _ambito=None: {i: _hit(i) for i in ids}
        )

    def _pool(self, nombre: str) -> Any:
        async def _run(fn: Any, *args: Any, **kwargs: Any) -> Any:
            self.pools.append(nombre)
            return fn(*args, **kwargs)

        return _run

    def _hybrid_search(self, pregunta: str, _top_k: int, **kwargs: Any) -> list[dict[str, Any]]:
        self.llamadas.append("hybrid")
        self.fusion = {"pregunta": pregunta, **kwargs}
        if self.fusion_falla:
            raise RuntimeError("pgvector no responde")
        return self.fused

    def _buscar_por_texto(self, consulta: Any, ambito: Any, top_k: int, **_: object) -> Resultado:
        self.llamadas.append("texto")
        self.consulta, self.ambito = consulta, ambito
        return Resultado(self.texto[:top_k], self.fuente)


@pytest.fixture
def motor(monkeypatch: pytest.MonkeyPatch) -> _MotorFalso:
    return _MotorFalso(monkeypatch)


def _buscar(q: str = "sap", **body: Any) -> SemanticSearchResponse:
    # El dict es lo que inyectaría ``require_any_auth``.
    ctx = {"user_id": "test", "email": "ana@example.com"}
    return anyio.run(ruta.semantic_search, SemanticSearchRequest(q=q, **body), ctx)


@pytest.mark.parametrize(
    ("ajustes", "semantica"),
    [
        ({}, "servida"),
        ({"fused": []}, "sin_aporte"),
        # Un fallo del lado vectorial no tumba una búsqueda que el texto resolvía.
        ({"fusion_falla": True}, "error"),
    ],
)
def test_la_fusion_completa_al_texto_o_degrada_a_el(
    motor: _MotorFalso, ajustes: dict[str, Any], semantica: str
) -> None:
    vars(motor).update(ajustes)
    resp = _buscar()

    servida = semantica == "servida"
    assert resp.source == (SOURCE_RRF if servida else SOURCE_FTS)
    assert [(h.id_externo, h.coincide_en) for h in resp.hits] == [
        ("B", ["anuncio"]),
        *([("A", ["significado"])] if servida else []),
    ]
    # El pool de modelos admite dos tareas a la vez: solo lo ocupa la fusión, no el texto.
    assert list(zip(motor.pools, motor.llamadas, strict=True)) == [
        ("db", "texto"),
        ("ml", "hybrid"),
    ]
    # La flag se despliega por porcentaje o por correo: necesita saber quién busca.
    motor.semantica_activa.assert_called_once_with("ana@example.com")
    ((evento,), campos) = motor.log.info.call_args
    assert evento == "semantic_search.ok"
    assert campos["semantica"] == semantica
    assert isinstance(campos["fusion_ms"], int)


@pytest.mark.parametrize(
    ("q", "alpha"),
    [
        # La lista vectorial no sabe excluir ni respetar comillas, y su orden es de parecido.
        pytest.param('"baja temeraria" sap', 0.7, id="comillas"),
        pytest.param("mantenimiento -limpieza", 0.7, id="exclusion"),
        pytest.param("las más recientes de sap", 0.7, id="recientes"),
        pytest.param("abiertas en Madrid", 0.7, id="solo filtros"),
        pytest.param("sap", 0.0, id="el significado no pesa"),
    ],
)
def test_sin_fusion_cuando_no_aplica(motor: _MotorFalso, q: str, alpha: float) -> None:
    resp = _buscar(q, alpha=alpha)

    assert (motor.llamadas, motor.pools) == (["texto"], ["db"])
    assert resp.source == SOURCE_FTS
    assert [h.id_externo for h in resp.hits] == ["B"]
    assert motor.log.info.call_args.kwargs["semantica"] == "no_aplica"


def test_con_la_flag_apagada_no_se_intenta_la_fusion(motor: _MotorFalso) -> None:
    motor.semantica_activa.return_value = False
    assert _buscar().source == SOURCE_FTS

    assert (motor.llamadas, motor.pools) == (["texto"], ["db"])
    campos = motor.log.info.call_args.kwargs
    assert (campos["semantica"], campos["fusion_ms"]) == ("apagada", None)


def test_sin_modelo_de_embeddings_responde_por_texto(motor: _MotorFalso) -> None:
    motor.embeddings_available.return_value = False
    assert _buscar().source == SOURCE_FTS

    assert motor.llamadas == ["texto"]
    assert motor.log.info.call_args.kwargs["semantica"] == "sin_motor"


@pytest.mark.parametrize("fuente", [SOURCE_LIKE, SOURCE_FILTROS])
def test_la_fuente_del_motor_de_texto_no_se_reetiqueta(motor: _MotorFalso, fuente: str) -> None:
    motor.fused, motor.fuente = [], fuente
    assert _buscar().source == fuente


@pytest.mark.parametrize(
    ("de_la_fusion", "top_k", "hay_mas"), [(True, 2, True), (False, 2, True), (False, 3, False)]
)
def test_hay_mas_solo_si_llega_el_que_se_pide_de_mas(
    motor: _MotorFalso, de_la_fusion: bool, top_k: int, hay_mas: bool
) -> None:
    ids = ["A", "B", "C"]
    motor.texto = [] if de_la_fusion else [_hit(i) for i in ids]
    motor.fused = [_doc(i) for i in ids] if de_la_fusion else []
    resp = _buscar(top_k=top_k)

    assert [h.id_externo for h in resp.hits] == ids[:top_k]
    assert resp.hay_mas is hay_mas


def test_el_log_no_lleva_el_texto_de_la_consulta(motor: _MotorFalso) -> None:
    """El término es la estrategia comercial de quien lo escribe."""
    _buscar("consultoría secreta SAP")

    (llamada,) = motor.log.method_calls
    assert "secreta" not in repr(llamada)
    assert "q" not in llamada.kwargs
    assert llamada.kwargs["q_len"] == len("consultoría secreta SAP")


def test_lo_que_devuelve_el_motor_llega_a_la_respuesta(motor: _MotorFalso) -> None:
    """La ruta no cruza campos ni pierde el score ni la fuente del motor."""
    motor.fused = []
    motor.texto = [_hit("B", organo_contratacion="AEAT", importe=120_000.0, score=0.95)]
    resp = _buscar("SAP S/4HANA", top_k=7)

    assert (resp.q, resp.top_k, resp.source) == ("SAP S/4HANA", 7, SOURCE_FTS)
    (hit,) = resp.hits
    assert (hit.id_externo, hit.titulo) == ("B", "Licitación B")
    assert (hit.organo_contratacion, hit.importe, hit.score) == ("AEAT", 120_000.0, 0.95)


def test_los_campos_internos_del_motor_no_salen(motor: _MotorFalso) -> None:
    """``chunks`` es el fragmento entero, para que ``/ask`` lo cite."""
    motor.fused, motor.texto = [], [_hit("B", chunks=[{"texto": "fragmento entero"}])]
    (hit,) = _buscar().hits
    assert "chunks" not in hit.model_dump()


@pytest.mark.parametrize(
    ("body", "terminos", "ccaa", "ccaa_del_texto", "entendida"),
    [
        pytest.param({}, ("sap",), (), ("Andalucía",), ["Andalucía"], id="acota y se declara"),
        # Lo entendido no declara una comunidad que no se aplicó.
        pytest.param({"ccaa": ["Madrid"]}, ("sap",), ("Madrid",), (), [], id="manda la barra"),
        pytest.param({"interpretar": False}, ("sap", "andalucía"), (), (), [], id="tal cual"),
    ],
)
def test_la_comunidad_que_dice_la_frase(
    motor: _MotorFalso,
    body: dict[str, Any],
    terminos: tuple[str, ...],
    ccaa: tuple[str, ...],
    ccaa_del_texto: tuple[str, ...],
    entendida: list[str],
) -> None:
    interpretacion = _buscar("SAP en Andalucía", **body).interpretacion

    assert motor.consulta.terminos == terminos
    assert (motor.ambito.ccaa, motor.ambito.ccaa_del_texto) == (ccaa, ccaa_del_texto)
    assert interpretacion is not None
    assert interpretacion.ccaa == entendida
    assert interpretacion.texto == motor.consulta.texto


@pytest.mark.parametrize(("body", "alpha"), [({}, 0.70), ({"alpha": 0.15}, 0.15)])
def test_la_fusion_recibe_el_texto_limpio_el_ambito_y_alpha(
    motor: _MotorFalso, body: dict[str, Any], alpha: float
) -> None:
    """Sin ``alpha`` viaja el default publicado, no el ``None`` del RAG."""
    _buscar("soporte SAP en Madrid de más de 500K", tecnologia=["SAP"], **body)

    assert motor.fusion == {
        "pregunta": "soporte sap",
        "alpha": pytest.approx(alpha),
        "filtros": {"ccaa": ["Madrid"], "tecnologia": ["SAP"], "importe_min": 500000.0},
        # Un fallo tiene que llegar a la ruta como fallo, no como «sin aporte».
        "raise_on_error": True,
    }


@pytest.mark.parametrize(
    "body",
    [
        {"q": "consulta\x00maliciosa"},
        {"ccaa": ["Mad\x00rid"]},
        {"tecnologia": ["S\x00AP"]},
        {"fecha_desde": "2026\x00-01-01"},
    ],
    ids=lambda body: next(iter(body)),
)
def test_un_nul_se_corta_antes_de_postgres(body: dict[str, Any]) -> None:
    """Postgres lo rechaza con ``DataError``: un 5xx por una entrada del cliente."""
    with pytest.raises(ValidationError, match="NUL"):
        SemanticSearchRequest(**{"q": "consulta normal", **body})


def test_un_filtro_enviado_como_null_es_no_filtrar() -> None:
    assert SemanticSearchRequest(q="consulta normal", fecha_desde=None).fecha_desde is None


def test_la_descripcion_de_score_distingue_la_escala_de_cada_fuente() -> None:
    """ADR-014: con ``filtros`` no hubo texto que casar; ahí no hay relevancia que prometer."""
    desc = SemanticHit.model_fields["score"].description or ""
    assert all(s in desc for s in SEARCH_SOURCES)
    assert "filtros vale 0" in desc


@pytest.mark.parametrize(
    ("respuesta", "activa"),
    [
        ({"return_value": True}, True),
        ({"return_value": False}, False),
        ({"side_effect": RuntimeError("BD caída")}, False),
    ],
    ids=["encendida", "apagada", "la tabla no responde"],
)
def test_semantica_activa(
    monkeypatch: pytest.MonkeyPatch, respuesta: dict[str, Any], activa: bool
) -> None:
    is_enabled = MagicMock(**respuesta)
    monkeypatch.setattr(busqueda, "is_enabled", is_enabled)

    assert busqueda.semantica_activa("ana@example.com") is activa
    is_enabled.assert_called_once_with("busqueda_semantica", user_email="ana@example.com")


@pytest.mark.parametrize(
    ("respuesta", "hay"),
    [
        ({"return_value": (1,)}, True),
        ({"return_value": None}, False),
        # Sin poder mirar, no se etiqueta como ``rrf`` una fusión que quizá no ocurrió.
        ({"side_effect": RuntimeError("sin BD")}, False),
    ],
    ids=["un chunk embebido", "tabla vacía", "la BD falla"],
)
def test_document_embeddings_available(
    monkeypatch: pytest.MonkeyPatch, respuesta: dict[str, Any], hay: bool
) -> None:
    connect_read = MagicMock()
    execute = connect_read.return_value.__enter__.return_value.execute
    execute.return_value.fetchone.configure_mock(**respuesta)
    # ``MagicMock.__exit__`` devuelve algo truthy y se tragaría la excepción.
    connect_read.return_value.__exit__.return_value = False
    monkeypatch.setattr("db.database.connect_read", connect_read)

    assert document_embeddings_available() is hay
    assert "documento_vectores" in execute.call_args.args[0]


def test_hybrid_search_pasa_los_filtros_a_la_consulta(monkeypatch: pytest.MonkeyPatch) -> None:
    consulta = MagicMock(return_value=[])
    monkeypatch.setattr("services.embeddings.embeddings_available", lambda: True)
    monkeypatch.setattr("services.embeddings.encode_texts", MagicMock())
    monkeypatch.setattr("db.search_backend.document_embeddings_available", lambda: True)
    monkeypatch.setattr("db.search_backend.hybrid_search_docs", consulta)
    filtros = {"ccaa": ["Madrid"], "solo_abiertas": True}

    motor_fusion.hybrid_search("sap", 10, filtros=filtros)

    assert filtros.items() <= consulta.call_args.kwargs.items()
