"""Conocimiento: citas, versión de embeddings, caché y voto del asistente (C5)."""

from __future__ import annotations

from types import ModuleType
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.routes.ask import AskRequest, _huella_contexto, _stream_ask
from db.repositories import asistente_feedback
from services.rag.chunking import chunk_text, chunk_text_with_offsets, pagina_de_offset
from services.rag.citas import (
    SIN_RESPALDO,
    con_respaldo,
    evento_sources,
    extraer_marcadores,
    requiere_cita,
    validar,
)
from shared.cache import LLM_NAMESPACE, llm_cache_key, reset_cache
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion


@pytest.mark.parametrize(
    ("chunk", "marcador", "extraidos"),
    [
        ({"documento_id": 12, "page_number": 3}, "[doc:12 p.3]", [(12, 3)]),
        ({"documento_id": 7}, "[doc:7]", [(7, None)]),
        # Un marcador sin documento sería incitar al modelo a inventarse uno.
        ({"tipo": "ficha estructurada verificada"}, "", []),
    ],
    ids=["con_pagina", "sin_pagina", "sin_documento"],
)
def test_el_prompt_y_el_extractor_usan_el_mismo_marcador(
    chunk: dict[str, Any], marcador: str, extraidos: list[tuple[int, int | None]]
) -> None:
    """Si divergen, todas las citas se descartan como inventadas."""
    from llm.prompts import marcador_de_chunk

    assert marcador_de_chunk(chunk) == marcador
    assert extraer_marcadores(f"El plazo es de 24 meses {marcador}.") == extraidos


def test_el_prompt_de_licitacion_pide_el_marcador() -> None:
    from llm.prompts import build_system_prompt

    prompt = build_system_prompt("licitacion", has_corpus_context=True)
    assert "[doc:N p.M]" in prompt
    assert "No inventes marcadores" in prompt


def test_los_marcadores_no_se_repiten() -> None:
    texto = "Uno [doc:1 p.2]. Dos [doc:1 p.2]. Tres [doc:1]."
    assert extraer_marcadores(texto) == [(1, 2), (1, None)]


_CHUNKS: list[dict[str, Any]] = [
    {
        "documento_id": 5,
        "page_number": pagina,
        "chunk_index": i,
        "texto": texto,
        "tipo": "legal",
        "filename": "pcap.pdf",
    }
    for i, (pagina, texto) in enumerate(
        [
            (2, "El plazo de ejecución es de 24 meses."),
            (9, "La solvencia técnica exige tres proyectos."),
        ]
    )
]


@pytest.mark.parametrize(
    ("texto", "validas", "invalidas"),
    [
        ("Dice tal cosa [doc:99 p.1].", [], [(99, 1)]),
        ("Son 24 meses [doc:5 p.2].", [2], []),
        # El documento sí estaba: cae a su primer chunk en vez de perder la cita.
        ("Algo [doc:5 p.404].", [2], []),
        ("Uno [doc:5 p.9] y dos [doc:88].", [9], [(88, None)]),
        ("Creo que son 24 meses.", [], []),
    ],
    ids=["ausente", "valida", "pagina_equivocada", "una_inventada", "sin_citas"],
)
def test_las_citas_se_validan_contra_lo_enviado(
    texto: str, validas: list[int], invalidas: list[tuple[int, int | None]]
) -> None:
    """C5.3 / D29 — no contra lo que el modelo diga."""
    citas, inventadas = validar(texto, _CHUNKS)

    assert [(c.documento_id, c.page_number, c.filename) for c in citas] == [
        (5, pagina, "pcap.pdf") for pagina in validas
    ]
    assert inventadas == invalidas
    assert evento_sources(texto, _CHUNKS) == {
        "sources": [c.as_dict() for c in citas],
        "sin_fuentes": not validas,
        "descartadas": len(invalidas),
    }


def test_la_cita_trae_el_extracto_de_su_fragmento() -> None:
    (cita,), _ = validar("Son 24 meses [doc:5 p.2].", _CHUNKS)
    assert "24 meses" in cita.cita


def test_las_citas_llevan_el_literal_y_la_naturaleza_de_cada_afirmacion() -> None:
    """También con varias afirmaciones de la misma página."""
    fuentes = [
        {"documento_id": 1, "page_number": 1, "texto": "Portada. " * 60},
        {"documento_id": 1, "page_number": 1, "texto": "Visita obligatoria. Garantía del 5 %."},
    ]
    respuesta = (
        "Obligación: visita obligatoria [doc:1 p.1]. "
        "Interpretación: garantía del 5% [doc:1 p.1]. "
        "Recomendación: preparar la visita [doc:1 p.1]."
    )
    citas, _ = validar(respuesta, fuentes)
    assert [(c.naturaleza, c.cita) for c in citas] == [
        ("obligacion", "Visita obligatoria"),
        ("interpretacion", "Garantía del 5 %"),
        ("recomendacion", "Visita obligatoria"),
    ]


_GARANTIA = {"documento_id": 1, "texto": "Garantía del 5% y penalidad del 10%."}
_DOS_EXPEDIENTES = [
    {"documento_id": 1, "id_externo": "A", "texto": "Garantía del 5%"},
    {"documento_id": 2, "id_externo": "B", "texto": "Garantía del 10%"},
]


@pytest.mark.parametrize(
    ("respuesta", "fuentes"),
    [
        ("24 meses [doc:5 p.2].", _CHUNKS),
        ("Garantía del 5% [doc:1]. Penalidad del 10% [doc:1].", [_GARANTIA]),
        ("[A] Garantía del 5% [doc:1]. [B] Garantía del 10% [doc:2].", _DOS_EXPEDIENTES),
    ],
)
def test_una_respuesta_con_respaldo_sale_tal_cual(
    respuesta: str, fuentes: list[dict[str, Any]]
) -> None:
    assert list(con_respaldo(iter(respuesta), fuentes)) == [respuesta]


@pytest.mark.parametrize(
    ("respuesta", "fuentes"),
    [
        *(
            (respuesta, _CHUNKS)
            for respuesta in (
                "Sin cita.",
                "Mal [doc:5 p.404]",
                "Mixta [doc:5 p.2] y [doc:99]",
                "24 meses [doc:5 p.2]. La visita es obligatoria.",
                "24 meses [doc:5 p.2] y se admiten variantes.",
                "Se admiten variantes [doc:5 p.2].",
                "La solvencia técnica exige cinco proyectos [doc:5 p.9].",
                "«La solvencia técnica exige tres proyectos europeos» [doc:5 p.9].",
                "24 días [doc:5 p.2].",
                "24 meses [doc:5].",
            )
        ),
        # La cifra es de la penalidad, no de la garantía.
        ("Garantía del 10% [doc:1].", [_GARANTIA]),
        ("5% [doc:1].", [_GARANTIA, {"documento_id": 2, "texto": "Garantía del 10%."}]),
        # La cita es real, pero de otro expediente.
        ("[B] Garantía del 5% [doc:1]", _DOS_EXPEDIENTES),
    ],
)
def test_cada_condicion_exige_su_propia_evidencia(
    respuesta: str, fuentes: list[dict[str, Any]]
) -> None:
    assert list(con_respaldo(iter(respuesta), fuentes)) == [SIN_RESPALDO]


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Garantía del 5 %", "Garantía del 10%"),
        ("Visita obligatoria", "Visita opcional"),
        ("Se aceptan variantes", "No se aceptan variantes"),
        ("Entrega el 02/03/2027", "Entrega el 03/02/2027"),
        ("Entrega el 2 de marzo de 2027", "Entrega el 2 de abril de 2027"),
        ("Solvencia de 15.000 €", "Solvencia de 25.000 euros"),
        ("Plazo de 20 días", "Plazo de 30 días"),
    ],
)
def test_no_se_elige_entre_condiciones_incompatibles(a: str, b: str) -> None:
    fuentes = [{"documento_id": i, "page_number": 1, "texto": t} for i, t in ((1, a), (2, b))]
    respuesta = f"{a} [doc:1 p.1]."
    assert list(con_respaldo(iter([respuesta]), fuentes)) == [SIN_RESPALDO]
    assert list(con_respaldo(iter([respuesta]), fuentes[:1])) == [respuesta]
    assert list(con_respaldo(iter([f"{b} [doc:1 p.1]"]), fuentes[:1])) == [SIN_RESPALDO]


def test_ni_el_stream_vacio_ni_el_aviso_de_resumen_sin_pliegos_son_una_condicion() -> None:
    assert list(con_respaldo(iter([]), _CHUNKS)) == []

    aviso = (
        "Resumen basado solo en los metadatos del anuncio; "
        "los pliegos no están disponibles o no se han procesado aún."
    )
    assert list(con_respaldo(iter([aviso]), [], exigir=False)) == [aviso]
    con_condicion = iter([aviso, " Visita obligatoria."])
    assert list(con_respaldo(con_condicion, [], exigir=False)) == [SIN_RESPALDO]


@pytest.mark.parametrize(
    "pregunta", ["¿Hay que visitar las instalaciones?", "¿Se admiten variantes?"]
)
def test_preguntar_por_una_condicion_del_pliego_requiere_cita(pregunta: str) -> None:
    assert requiere_cita(pregunta)


class TestRuta:
    """Citas y caché, por el stream de ``/ask``."""

    @pytest.fixture(autouse=True)
    def _cache_limpia(self):
        reset_cache(LLM_NAMESPACE)
        yield
        reset_cache(LLM_NAMESPACE)

    @staticmethod
    async def _preguntar(llm: MagicMock, modo: str = "licitacion", **campos: Any) -> str:
        docs = [] if modo == "general" else [{"id_externo": "EXP-1", "chunks": _CHUNKS}]
        with (
            patch("api.routes.ask._prepare_ask_context", return_value=(docs, modo, [], False)),
            patch("llm.client.stream_llm_response", llm),
        ):
            stream = await _stream_ask(AskRequest(question="¿plazo?", **campos), None)
            return "".join([evento async for evento in stream])

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("modo", "respuesta", "sin_fuentes", "sale"),
        [
            ("licitacion", ["24 meses [doc:5 p.2]."], False, True),
            # Borrar solo la cita inventada dejaría la afirmación con aspecto de
            # fundada: no sale nada de la respuesta.
            ("licitacion", ["Son 24 meses [doc:88]."], True, False),
            ("comparacion", ["Son 24 meses [doc:88]."], True, False),
            ("general", ["Son 24 meses [doc:88]."], None, True),
            # Degradada: `sin_fuentes` ahí sería una afirmación falsa.
            ("licitacion", [], None, True),
        ],
        ids=["licitacion", "licitacion_inventada", "comparacion", "general", "degradada"],
    )
    async def test_cuando_se_emiten_las_fuentes(
        self, modo: str, respuesta: list[str], sin_fuentes: bool | None, sale: bool
    ) -> None:
        salida = await self._preguntar(MagicMock(return_value=iter(respuesta)), modo)

        assert ('"sources"' in salida) is (sin_fuentes is not None)
        assert ('"sin_fuentes": true' in salida) is bool(sin_fuentes)
        assert all((trozo in salida) is sale for trozo in respuesta)
        assert (SIN_RESPALDO[:30] in salida) is not sale

    @pytest.mark.anyio
    async def test_la_misma_pregunta_no_se_paga_dos_veces_salvo_con_force(self) -> None:
        llm = MagicMock(side_effect=lambda **_kw: iter(["24 meses [doc:5 p.2]"]))
        with patch("observability.runtime_metrics.llm_cache_hit_total") as metrica:
            salidas = [
                await self._preguntar(llm, force=force) for force in (False, False, False, True)
            ]

        assert llm.call_count == 2
        assert len(set(salidas)) == 1
        assert [c.kwargs["resultado"] for c in metrica.labels.call_args_list] == [
            "miss",
            "hit",
            "hit",
            "miss",
        ]

    @pytest.mark.anyio
    async def test_no_se_cachea_una_respuesta_degradada(self) -> None:
        """Cachearla la convertiría en la respuesta oficial durante 24 h."""
        llm = MagicMock(side_effect=lambda **_kw: iter([]))
        for _ in range(2):
            assert "empty_response" in await self._preguntar(llm)

        assert llm.call_count == 2


def test_los_offsets_apuntan_al_chunk_que_dicen() -> None:
    texto = " ".join(f"palabra{i}" for i in range(900))
    con_offsets = chunk_text_with_offsets(texto)

    assert [c for c, _ in con_offsets] == chunk_text(texto), "las dos deben trocear igual"
    assert [texto[off : off + len(chunk)] for chunk, off in con_offsets] == chunk_text(texto)
    # Con el solape, buscar desde cero devolvería siempre la primera aparición.
    offsets = [off for _, off in con_offsets]
    assert offsets == sorted(set(offsets))


@pytest.mark.parametrize(
    ("offset", "inicios", "pagina"),
    [
        *((o, [(0, 1), (1000, 2), (2500, 3)], p) for o, p in [(0, 1), (999, 1), (1000, 2)]),
        (9999, [(0, 1), (1000, 2), (2500, 3)], 3),
        (50, [], None),
        # No cae a la primera «por si acaso».
        (10, [(100, 1)], None),
    ],
)
def test_la_pagina_es_la_ultima_que_empieza_antes(
    offset: int, inicios: list[tuple[int, int]], pagina: int | None
) -> None:
    assert pagina_de_offset(offset, inicios) == pagina


def test_la_busqueda_no_mezcla_versiones_y_cae_a_la_anterior(db: ModuleType) -> None:
    """C5.7 — dos modelos no comparten geometría, y sin la caída el corpus se
    queda sin retrieval mientras dura la migración."""
    from db.database import DocumentoReferencia
    from db.repositories.documentos import DocumentosRepository

    repo = DocumentosRepository()
    with db.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, fecha_extraccion) "
            "VALUES ('EXP-1', 'Contrato', 'placsp', CURRENT_TIMESTAMP)"
        )
    repo.upsert_meta(
        "EXP-1",
        [
            DocumentoReferencia(tipo=t, uri=f"https://x.example/{t}.pdf", source_hash=t)
            for t in ("legal", "technical")
        ],
    )
    ids = {str(d["tipo"]): int(d["id"]) for d in repo.list_by_licitacion("EXP-1")}
    vector = [0.1] * 384
    for tipo, texto, version in (("legal", "viejo", "v1"), ("technical", "nuevo", "v2")):
        repo.replace_chunks(ids[tipo], [texto])
        repo.guardar_vectores(ids[tipo], [vector], embedding_version=version)

    def textos(version: str) -> set[str]:
        filas = repo.search_chunks_by_embedding("EXP-1", vector, embedding_version=version)
        return {fila["texto"] for fila in filas}

    assert textos("v2") == {"nuevo"}
    assert textos("v3") == {"viejo", "nuevo"}


def test_la_clave_de_cache_distingue_prompt_modo_modelo_y_contexto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La versión sale del texto del prompt: un número a mano se olvida subirlo."""
    import llm.prompts as prompts

    antes = prompts.prompt_version("licitacion")
    monkeypatch.setattr(prompts, "_SYSTEM_LICITACION", prompts._SYSTEM_LICITACION + " extra.")
    base = {"modo": "licitacion", "modelo": "m1", "prompt_version": antes, "contexto": "ctx"}
    cambios = [
        {},
        {"modo": "general"},
        {"modelo": "m2"},
        {"contexto": "otro"},
        {"prompt_version": prompts.prompt_version("licitacion")},
        {"prompt_version": prompts.prompt_version("resumen")},
    ]

    assert len({llm_cache_key(**{**base, **c}) for c in cambios}) == len(cambios)


@pytest.mark.parametrize(
    ("historial", "chunk_index"),
    [([{"role": "user", "content": "resume los criterios"}], 0), ([], 4)],
    ids=["otro_historial", "otros_fragmentos"],
)
def test_la_huella_del_contexto(historial: list[Any], chunk_index: int) -> None:
    """La misma última pregunta en dos conversaciones es otra pregunta."""

    def huella(historial: list[Any], chunk_index: int) -> str:
        chunk = {"documento_id": 1, "chunk_index": chunk_index}
        return _huella_contexto(
            "¿y el plazo?", historial, [{"id_externo": "EXP-1", "chunks": [chunk]}]
        )

    assert huella(historial, chunk_index) != huella([], 0)


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("titulo", "Soporte de SAP y Oracle"),
        ("estado", "ADJ"),
        ("importe", 90_000),
        ("fecha_limite", "2027-02-01"),
        ("descripcion", "Otra descripción"),
    ],
)
def test_si_cambia_el_anuncio_no_vale_la_respuesta_guardada(campo: str, valor: object) -> None:
    anuncio: dict[str, Any] = {
        "id_externo": "EXP-1",
        "titulo": "Soporte de SAP",
        "estado": "PUB",
        "importe": 80_000,
        "fecha_limite": "2027-01-15",
        "descripcion": "Descripción",
        "_score": 0.5,
    }
    antes = _huella_contexto("¿y el plazo?", [], [anuncio])

    assert _huella_contexto("¿y el plazo?", [], [{**anuncio, campo: valor}]) != antes
    # La puntuación de la búsqueda no llega al modelo.
    assert _huella_contexto("¿y el plazo?", [], [{**anuncio, "_score": 0.7}]) == antes


class TestFeedbackDelAsistente:
    """C5.4 — el voto deja de morir como evento de telemetría."""

    def test_el_hash_normaliza_y_lleva_la_sal_del_servidor(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Sin sal, «¿cuál es el plazo?» se revierte con un diccionario. ``SIGNING_KEY``
        es ``SecretStr``: tratada como ``str``, votar daba un 500 en prod."""
        from pydantic import SecretStr

        from config import settings

        hashes = []
        for clave in ("", "k" * 40, "j" * 40):
            monkeypatch.setattr(settings, "SIGNING_KEY", SecretStr(clave))
            hashes.append(asistente_feedback.hash_pregunta("¿cuál es el plazo?"))
            assert hashes[-1] == asistente_feedback.hash_pregunta("¿Cuál es el   PLAZO?")

        assert len(set(hashes)) == 3

    @pytest.mark.parametrize(
        ("pregunta", "opt_in", "guardado"),
        [
            ("¿plazo?", True, "¿plazo?"),
            ("¿plazo?", False, None),
            ("x" * (asistente_feedback.MAX_PREGUNTA + 1), True, "x" * 1000),
        ],
        ids=["con_opt_in", "sin_opt_in", "recortada"],
    )
    def test_solo_guarda_texto_con_opt_in_y_el_motivo_es_cerrado(
        self, monkeypatch: pytest.MonkeyPatch, pregunta: str, opt_in: bool, guardado: str | None
    ) -> None:
        """Un motivo libre sería la vía por la que la pregunta acaba en la tabla."""
        conexion = MagicMock()
        monkeypatch.setattr(asistente_feedback, "connect", conexion)

        asistente_feedback.registrar(
            pregunta=pregunta, modo="pregunta", voto="no", motivo="mi NIF", texto_opt_in=opt_in
        )

        _sql, fila = conexion.return_value.__enter__.return_value.execute.call_args.args
        assert fila[5:7] == ("otro", guardado)

    def test_el_borrado_rgpd_borra_la_fila_entera_y_solo_las_de_quien_lo_pide(
        self, db: ModuleType
    ) -> None:
        ana, bea = crear_usuario("ana@example.test"), crear_usuario("bea@example.test")
        for user_id, pregunta in ((ana, "de Ana"), (bea, "de Bea")):
            asistente_feedback.registrar(
                pregunta=pregunta, modo="pregunta", voto="no", texto_opt_in=True, user_id=user_id
            )

        assert asistente_feedback.borrar_de_usuario(ana) == 1

        with db.connect_read() as c:
            filas = c.execute("SELECT user_id, pregunta_texto FROM asistente_feedback").fetchall()
        assert [tuple(f) for f in filas] == [(bea, "de Bea")]

    @pytest.mark.parametrize("ruta", ["resumen", "peores"])
    def test_el_panel_exige_admin(self, ruta: str) -> None:
        """Las preguntas agrupadas son datos de operación, no de producto."""
        from api.app import app

        # Con todos los scopes: lo que falta es administrar.
        with autenticado_como(principal_de_sesion(1, scopes=["*"])):
            respuesta = TestClient(app).get(f"/api/v1/feedback/asistente/{ruta}")
        assert respuesta.status_code == 403
