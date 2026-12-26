"""Tests unitarios de rendimiento, paginación y eliminación de N+1.

Sin BD ni red (auto-marcado ``unit`` por nombre de módulo). Cubre:
- ``get_follows`` (total real distinto de ``len(items)``) y ``offset`` en repo.
- ``get_items`` y ``get_documentos`` con ``limit``/``offset`` en repo y rutas.
- ``get_unlabelled_random`` sin ``ORDER BY RANDOM()`` (muestreo acotado + fallback).
- ``list_matches_batch``, ``generate_atom_feed`` (subtítulo de truncado) y
  ``_agenda_senales`` (deduplicación de predicados idénticos).
- ``memoria_organizacion.citas`` en lote (sin multiplicar round-trips por criterio).
- ``tech_training_run`` + ``train_from_db(etiquetas_precargadas=...)`` sin doble lectura.
- ``get_competitors(..., incluir_graficos=False)`` y ``exports.filas_de_seccion``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from contextlib import nullcontext
from datetime import date
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

# ── Dobles de conexión SQL sin Postgres ─────────────────────────────────────


class _FakeCursor:
    def __init__(self, cols: list[str], rows: list[tuple[Any, ...]]) -> None:
        self.description = [(col,) for col in cols]
        self._rows = rows

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


class _FakeConn:
    def __init__(self, responses: list[_FakeCursor]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, Any]] = []

    def execute(self, sql: str, params: Any = None) -> _FakeCursor:
        self.calls.append((sql, params))
        if self._responses:
            return self._responses.pop(0)
        return _FakeCursor(["x"], [])

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


# ── 1 y 3. follows: total real y offset ─────────────────────────────────────


def test_get_follows_devuelve_total_real_distinto_de_len_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import api.routes.follows as follows_route

    capturado: dict[str, Any] = {}

    def _falso_listar_con_total(**kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        capturado.update(kwargs)
        filas = [
            {
                "id": i,
                "user_key": "u:7",
                "user_id": 7,
                "organization_id": 3,
                "target_type": "licitacion",
                "target_id": f"LIC-{i}",
                "kind": "seguir",
                "visibility": "private",
                "hasta": None,
                "channels": None,
                "created_at": "2026-11-01T10:00:00+00:00",
            }
            for i in (1, 2)
        ]
        return filas, 42

    monkeypatch.setattr(follows_route.repo, "listar_con_total", _falso_listar_con_total)

    resultado = asyncio.run(
        follows_route.get_follows(
            target_type="licitacion",
            kind="seguir",
            vigentes=True,
            limit=2,
            organization_id=3,
            ctx={"user_id": 7, "organization_id": 3},
        )
    )

    assert len(resultado.items) == 2
    assert resultado.total == 42
    assert capturado["limit"] == 2
    assert capturado["target_type"] == "licitacion"


def test_follows_repo_listar_con_total_usa_offset_y_window_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import db.repositories.follows as follows_repo

    cols = [
        "id",
        "organization_id",
        "user_id",
        "user_key",
        "target_type",
        "target_id",
        "kind",
        "visibility",
        "channels_json",
        "hasta",
        "created_at",
        "_total_count",
    ]
    conn = _FakeConn(
        [
            _FakeCursor(
                cols,
                [
                    (
                        10,
                        3,
                        7,
                        "k",
                        "cpv",
                        "72000000",
                        "seguir",
                        "private",
                        None,
                        None,
                        "2026-11-01",
                        15,
                    )
                ],
            )
        ]
    )
    monkeypatch.setattr(follows_repo, "connect_read", lambda: conn)

    items, total = follows_repo.listar_con_total(user_id=7, organization_id=3, limit=1, offset=5)

    assert total == 15
    assert len(items) == 1
    assert "_total_count" not in items[0]
    sql, params = conn.calls[0]
    assert "COUNT(*) OVER() AS _total_count" in sql
    assert "LIMIT %s OFFSET %s" in sql
    assert params[-2:] == (1, 5)


def test_follows_repo_listar_con_total_offset_pasado_el_final_consulta_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import db.repositories.follows as follows_repo

    conn = _FakeConn([_FakeCursor(["id"], []), _FakeCursor(["count"], [(9,)])])
    monkeypatch.setattr(follows_repo, "connect_read", lambda: conn)

    items, total = follows_repo.listar_con_total(user_id=7, organization_id=3, limit=5, offset=50)

    assert items == []
    assert total == 9
    assert len(conn.calls) == 2
    assert "SELECT COUNT(*) FROM follows" in conn.calls[1][0]


# ── 1 y 2. get_items y get_documentos respetan limit/offset ─────────────────


def test_get_items_y_watchlist_repo_respetan_limit_y_offset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import api.routes.watchlist_items as wl_route
    import db.repositories.follows as follows_repo
    import db.repositories.watchlist as wl_repo

    llamadas: list[tuple[Any, ...]] = []

    def _falso_list_items(
        user_id: int,
        organization_id: int,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        llamadas.append((user_id, organization_id, limit, offset))
        return []

    monkeypatch.setattr(wl_route._repo, "list_items", _falso_list_items)
    res = asyncio.run(
        wl_route.get_items(
            organization_id=None,
            limit=25,
            ctx={"user_id": 7, "organization_id": 3},
        )
    )
    assert res.items == []
    assert llamadas == [(7, 3, 25, 0)]

    # SQL del repositorio: con limit+offset añade LIMIT/OFFSET; sin limit lo omite.
    monkeypatch.setattr(follows_repo, "lectura_desde_follows", lambda: False)
    conn_pag = _FakeConn([_FakeCursor(["id"], [])])
    monkeypatch.setattr(wl_repo, "connect_read", lambda: conn_pag)
    wl_repo.WatchlistRepository().list_items(7, 3, limit=25, offset=10)
    sql_pag, params_pag = conn_pag.calls[0]
    assert "LIMIT %s OFFSET %s" in sql_pag
    assert params_pag[-2:] == (25, 10)

    conn_all = _FakeConn([_FakeCursor(["id"], [])])
    monkeypatch.setattr(wl_repo, "connect_read", lambda: conn_all)
    wl_repo.WatchlistRepository().list_items(7, 3)
    assert "LIMIT" not in conn_all.calls[0][0]


def test_get_documentos_y_repo_respetan_limit_y_offset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import api.routes.licitaciones.documentos as docs_route
    import db.repositories.documentos as docs_repo

    capturado: list[tuple[str, int | None, int, bool]] = []

    def _falso_list(
        licitacion_id: str,
        limit: int | None = None,
        offset: int = 0,
        *,
        incluir_retirados: bool = False,
    ) -> list[dict[str, Any]]:
        capturado.append((licitacion_id, limit, offset, incluir_retirados))
        return []

    monkeypatch.setattr("services.dedupe.expediente_del_pliego", lambda ident: ident)
    monkeypatch.setattr(docs_route._doc_repo, "list_by_licitacion", _falso_list)

    res = asyncio.run(docs_route.get_documentos(limit=15, _ctx={}, id_externo="EXP-9"))
    assert res.id_externo == "EXP-9"
    assert capturado == [("EXP-9", 15, 0, True)]

    conn_pag = _FakeConn([_FakeCursor(["id"], [])])
    monkeypatch.setattr(docs_repo, "connect_read", lambda: conn_pag)
    docs_repo.DocumentosRepository().list_by_licitacion("EXP-9", limit=15, offset=30)
    sql_pag, params_pag = conn_pag.calls[0]
    assert "LIMIT %s OFFSET %s" in sql_pag
    assert params_pag[-2:] == (15, 30)

    conn_all = _FakeConn([_FakeCursor(["id"], [])])
    monkeypatch.setattr(docs_repo, "connect_read", lambda: conn_all)
    docs_repo.DocumentosRepository().list_by_licitacion("EXP-9")
    assert "LIMIT" not in conn_all.calls[0][0]


# ── 4. get_unlabelled_random sin ORDER BY RANDOM() ──────────────────────────


def test_get_unlabelled_random_usa_tablesample_en_tabla_grande_y_fallback_en_pequena(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import db.repositories.licitaciones.ml as ml_mod
    from db.repositories.licitaciones import LicitacionRepository

    cols = [
        "id_externo",
        "titulo",
        "descripcion",
        "cpv",
        "importe",
        "organo_contratacion",
        "ccaa",
        "fecha_publicacion",
        "url",
        "tecnologia",
        "ml_tecnologias",
        "ml_proba_max",
        "ml_tech_principal",
    ]

    def _fila(idx: int) -> tuple[Any, ...]:
        return (
            f"LIC-{idx}",
            f"T{idx}",
            None,
            "72",
            100.0,
            "Org",
            "Madrid",
            "2026-01-01",
            None,
            None,
            None,
            None,
            None,
        )

    # Tabla grande -> TABLESAMPLE SYSTEM sin ORDER BY RANDOM()
    conn_grande = _FakeConn(
        [
            _FakeCursor(["est"], [(500_000,)]),
            _FakeCursor(cols, [_fila(i) for i in range(10)]),
        ]
    )
    monkeypatch.setattr(ml_mod, "connect_read", lambda: conn_grande)
    res_grande = LicitacionRepository().get_unlabelled_random(limit=5)
    assert len(res_grande) == 5
    assert len({r["id_externo"] for r in res_grande}) == 5
    assert "TABLESAMPLE SYSTEM" in conn_grande.calls[1][0]
    assert "ORDER BY RANDOM()" not in conn_grande.calls[1][0]

    # Tabla pequeña (tests) -> fallback acotado sin TABLESAMPLE, sin fallar con < limit filas
    conn_pequena = _FakeConn(
        [
            _FakeCursor(["est"], [(3,)]),
            _FakeCursor(cols, [_fila(1), _fila(2)]),
        ]
    )
    monkeypatch.setattr(ml_mod, "connect_read", lambda: conn_pequena)
    res_pequena = LicitacionRepository().get_unlabelled_random(limit=10)
    assert {r["id_externo"] for r in res_pequena} == {"LIC-1", "LIC-2"}
    assert all("ORDER BY RANDOM()" not in sql for sql, _ in conn_pequena.calls)
    assert LicitacionRepository().get_unlabelled_random(limit=0) == []


# ── 5. Batch / deduplicación en watchlist y agenda ──────────────────────────


def test_list_matches_batch_deduplica_predicados_y_feed_declara_truncado(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import db.connection as conn_mod
    import services.watchlist as wl_svc
    import services.watchlist_rules as wr_svc
    from services.watchlist_rules import WatchlistRule

    monkeypatch.setattr(conn_mod, "lecturas_agrupadas", nullcontext)
    llamadas: list[int | None] = []

    def _fake_list_matches(rule: WatchlistRule, *, limit: int = 50) -> list[dict[str, Any]]:
        llamadas.append(rule.id)
        return [
            {"id_externo": f"LIC-{rule.cpv}", "titulo": "SAP", "fecha_publicacion": "2026-11-01"}
        ]

    monkeypatch.setattr(wr_svc, "list_matches", _fake_list_matches)

    reglas = [
        WatchlistRule(id=1, keyword="SAP", cpv="72"),
        WatchlistRule(id=2, keyword="sap", cpv="72"),  # mismo predicado (keyword case-insensitive)
        WatchlistRule(id=3, keyword="Oracle", cpv="72"),
    ]
    resultados = wr_svc.list_matches_batch(reglas, limit_per_rule=10)
    assert len(resultados) == 3
    assert resultados[0] == resultados[1]
    assert llamadas == [1, 3]

    # Feed con más reglas que MAX_REGLAS_FEED declara <subtitle>
    muchas = [WatchlistRule(id=i, cpv=f"72{i:02d}") for i in range(wl_svc.MAX_REGLAS_FEED + 3)]
    monkeypatch.setattr(wr_svc, "list_rules", lambda uid, org=None: muchas)
    xml = wl_svc.generate_atom_feed(7, limit=5)
    assert "<subtitle>" in xml
    assert f"{wl_svc.MAX_REGLAS_FEED} de {len(muchas)}" in xml


def test_agenda_senales_deduplica_reglas_con_mismo_predicado(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import db.connection as conn_mod
    import services.pursuits as pursuits_svc
    from services.watchlist_rules import WatchlistRule

    consultas: list[object] = []

    grupos: list[int] = []
    monkeypatch.setattr(conn_mod, "lecturas_agrupadas", lambda: grupos.append(1) or nullcontext())
    monkeypatch.setattr(pursuits_svc, "predicado_de_regla", lambda regla, **_k: [regla.cpv])
    monkeypatch.setattr(
        pursuits_svc,
        "signal_rows",
        lambda criterios, **_k: (
            consultas.append(criterios)
            or [
                {
                    "id_externo": f"SEN-{criterios[0]}",
                    "titulo": "Exp",
                    "fecha_limite": "2026-12-01",
                }
            ]
        ),
    )

    reglas = [
        WatchlistRule(id=1, cpv="72", keyword="SAP"),
        WatchlistRule(id=2, cpv="72", keyword="sap"),  # duplicada
        WatchlistRule(id=3, cpv="45"),
    ]
    senales, _truncadas = pursuits_svc._agenda_senales(
        reglas, 1, 7, date(2026, 11, 20), tecnologias=[], ccaas=[]
    )
    assert len(consultas) == 2
    assert grupos == [1]  # las dos consultas comparten conexión
    assert {s.licitacion_id for s in senales} == {"SEN-72", "SEN-45"}


# ── 6. memoria_organizacion.citas en lote ───────────────────────────────────


def test_memoria_citas_usa_busqueda_en_lote_en_vez_de_n_consultas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import db.connection as conn_mod
    import services.memoria_organizacion as memoria
    from db.repositories.pursuit_attachments import FragmentoEncontrado

    monkeypatch.setattr(conn_mod, "lecturas_agrupadas", nullcontext)
    monkeypatch.setattr(memoria, "tenant_scope", lambda _org: nullcontext())
    monkeypatch.setattr(memoria, "_vectores", lambda qs: [[0.1, 0.2] for _ in qs])

    def _frag(
        att_id: int, texto: str, *, score: float = 0.0, cobertura: int = 0
    ) -> FragmentoEncontrado:
        return FragmentoEncontrado(
            attachment_id=att_id,
            chunk_index=0,
            page_number=1,
            texto=texto,
            filename=f"doc-{att_id}.pdf",
            pursuit_id=10,
            licitacion_id="LIC-1",
            licitacion_titulo="Contrato",
            score=score,
            n_terminos=2,
            cobertura=cobertura,
            extracto=texto,
        )

    class _RepoLote:
        def __init__(self) -> None:
            self.llamadas_vec = 0
            self.llamadas_fts = 0

        def contar_indexables(self, organization_id: int) -> int:
            return 2

        def buscar_por_significado_lote(
            self,
            organization_id: int,
            embeddings: Sequence[Sequence[float]],
            *,
            embedding_version: str,
            limit: int = 12,
        ) -> list[list[FragmentoEncontrado]]:
            self.llamadas_vec += 1
            return [[_frag(100 + i, f"Cita vector {i}", score=0.8)] for i in range(len(embeddings))]

        def buscar_por_palabras_lote(
            self,
            organization_id: int,
            terminos_por_consulta: Sequence[Sequence[str]],
            *,
            limit: int = 12,
        ) -> list[list[FragmentoEncontrado]]:
            self.llamadas_fts += 1
            return [
                [_frag(200 + i, f"Cita palabras {i}", cobertura=2)]
                for i in range(len(terminos_por_consulta))
            ]

        def buscar_por_significado(
            self, *args: object, **kwargs: object
        ) -> list[FragmentoEncontrado]:
            raise AssertionError("No debe caer a búsqueda unitaria cuando existe el lote")

        def buscar_por_palabras(self, *args: object, **kwargs: object) -> list[FragmentoEncontrado]:
            raise AssertionError("No debe caer a búsqueda unitaria cuando existe el lote")

    repo = _RepoLote()
    with patch.object(memoria, "_repo", return_value=repo):
        consultas = ["experiencia SAP", "certificación ISO", "plan transición", "equipo técnico"]
        res = memoria.citas(7, consultas)

    assert repo.llamadas_vec == 1
    assert repo.llamadas_fts == 1
    assert len(res) == 4
    assert [c[0].attachment_id for c in res] == [100, 101, 102, 103]


def test_pursuit_attachments_repo_lotes_ejecutan_una_sola_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import db.repositories.pursuit_attachments as pa_repo

    cols_fts = [
        "consulta_idx",
        "attachment_id",
        "chunk_index",
        "page_number",
        "texto",
        "filename",
        "pursuit_id",
        "licitacion_id",
        "licitacion_titulo",
        "n_terminos",
        "cobertura",
        "score",
        "extracto",
    ]
    conn_fts = _FakeConn(
        [
            _FakeCursor(
                cols_fts,
                [
                    (0, 11, 0, 2, "Texto A", "a.pdf", 1, "L1", "T1", 2, 2, 0.9, "Texto A"),
                    (2, 12, 1, 4, "Texto C", "c.pdf", 2, "L2", "T2", 1, 1, 0.5, "Texto C"),
                ],
            )
        ]
    )
    monkeypatch.setattr(pa_repo, "connect_read", lambda: conn_fts)
    repo = pa_repo.PursuitAttachmentsRepository()
    por_palabras = repo.buscar_por_palabras_lote(7, [["sap", "erp"], [], ["iso"]])
    assert len(conn_fts.calls) == 1
    assert "unnest(" in conn_fts.calls[0][0]
    assert "a.deleted_at IS NULL" in conn_fts.calls[0][0]
    assert [[f["attachment_id"] for f in g] for g in por_palabras] == [[11], [], [12]]

    cols_vec = [
        "consulta_idx",
        "attachment_id",
        "chunk_index",
        "page_number",
        "texto",
        "filename",
        "pursuit_id",
        "licitacion_id",
        "licitacion_titulo",
        "score",
    ]
    conn_vec = _FakeConn(
        [
            _FakeCursor(
                cols_vec,
                [(1, 22, 0, 1, "Texto V", "v.pdf", 3, "L3", None, 0.85)],
            )
        ]
    )
    monkeypatch.setattr(pa_repo, "connect_read", lambda: conn_vec)
    por_vec = repo.buscar_por_significado_lote(7, [[0.1, 0.2], [0.3, 0.4]], embedding_version="v1")
    assert len(conn_vec.calls) == 1
    assert "WITH ORDINALITY" in conn_vec.calls[0][0]
    assert "a.deleted_at IS NULL" in conn_vec.calls[0][0]
    assert [[f["attachment_id"] for f in g] for g in por_vec] == [[], [22]]


# ── 7. tech_training_run reutiliza etiquetas precargadas ────────────────────


def test_tech_training_run_lee_etiquetas_una_sola_vez(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scheduler.jobs import tech_training_run
    from services.ml import tech_classifier

    etiquetas = {
        f"LIC-{i}": {"tecnologia_humana": "SAP", "tecnologia_llm": None} for i in range(60)
    }
    mock_etiquetas = MagicMock(return_value=etiquetas)
    filas = [
        {
            "id_externo": f"LIC-{i}",
            "titulo": "SAP",
            "descripcion": "ERP",
            "organo_contratacion": "Org",
            "cpv": "72",
            "importe": 1000.0,
            "tecnologia": "SAP",
        }
        for i in range(60)
    ]
    df_capturado: list[Any] = []

    class _FakeClf:
        def train(self, df: Any) -> dict[str, Any]:
            df_capturado.append(df)
            return {
                "labels_circulares": False,
                "n_models": 1,
                "n_samples": len(df),
                "label_source_counts": {"human": 60, "llm": 0, "keywords": 0},
            }

        def save(self) -> None:
            return None

    with (
        patch(
            "db.repositories.licitaciones.LicitacionRepository.etiquetas_tecnologia_no_circulares",
            mock_etiquetas,
        ),
        patch.object(tech_training_run, "umbral_etiquetas_independientes", return_value=50),
        patch("db.repositories.ml_dataset.filas_entrenamiento_tecnologia", return_value=filas),
        patch.object(tech_classifier, "TechnologyClassifier", _FakeClf),
        patch.object(tech_classifier, "registrar_entrenamiento", return_value=None),
    ):
        metricas = tech_training_run.run()

    assert mock_etiquetas.call_count == 1
    assert metricas["n_etiquetas_independientes"] == 60
    assert len(df_capturado) == 1
    assert list(df_capturado[0]["tecnologia_humana"].head(2)) == ["SAP", "SAP"]


# ── 8. get_competitors(..., incluir_graficos=False) y exports ───────────────


def test_get_competitors_sin_graficos_omite_visualizaciones_y_conserva_tabla(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import services.analytics.competitors as comp

    filas = [
        {
            "licitacion_id": "L1",
            "adjudicatario": "ACME SL",
            "nif": "B11111111",
            "empresa_id": 10,
            "importe_adjudicado": 80_000.0,
            "presupuesto_efectivo": 100_000.0,
            "organo_contratacion": "Ayuntamiento A",
            "ccaa": "Madrid",
            "fecha_adjudicacion": "2026-03-15",
            "n_ofertas_recibidas": 1,
            "es_pyme": 1,
        },
        {
            "licitacion_id": "L2",
            "adjudicatario": "BETA SA",
            "nif": "A22222222",
            "empresa_id": 20,
            "importe_adjudicado": 120_000.0,
            "presupuesto_efectivo": 150_000.0,
            "organo_contratacion": "Ministerio B",
            "ccaa": "Cataluña",
            "fecha_adjudicacion": "2026-06-20",
            "n_ofertas_recibidas": 3,
            "es_pyme": 0,
        },
    ]

    monkeypatch.setattr(comp, "load_for_competitors", lambda **_k: filas)
    monkeypatch.setattr(
        comp,
        "_sql_identity_keys",
        lambda df, eff_name, eff_nif: [f"id:{i}" for i in df["_empresa_id_key"]],
    )

    con_graficos = comp.get_competitors(comp.CompetitorFilters(), incluir_graficos=True)
    assert len(con_graficos.competitors) == 2
    assert len(con_graficos.scatter_data) == 2
    assert len(con_graficos.heatmap_ccaa) == 2
    assert len(con_graficos.estacionalidad) == 2

    with patch.object(
        comp,
        "_calcular_visualizaciones",
        side_effect=AssertionError("No debe calcular visualizaciones con incluir_graficos=False"),
    ):
        sin_graficos = comp.get_competitors(comp.CompetitorFilters(), incluir_graficos=False)

    assert sin_graficos.competitors == con_graficos.competitors
    assert sin_graficos.hhi == con_graficos.hhi
    assert sin_graficos.pct_oferta_unica == con_graficos.pct_oferta_unica
    assert sin_graficos.pct_pyme == con_graficos.pct_pyme
    assert sin_graficos.scatter_data == []
    assert sin_graficos.heatmap_ccaa == []
    assert sin_graficos.estacionalidad == []


def test_exports_filas_de_seccion_competidores_pide_sin_graficos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services import exports
    from services.analytics.competitors import CompetitorEntry, CompetitorFilters, CompetitorResult

    llamadas: list[tuple[CompetitorFilters, bool]] = []

    def _falso(filtros: CompetitorFilters, incluir_graficos: bool = True) -> CompetitorResult:
        llamadas.append((filtros, incluir_graficos))
        return CompetitorResult(
            competitors=[CompetitorEntry(nombre="ACME", count=2, importe=500.0, cuota=50.0)]
        )

    monkeypatch.setattr(exports, "get_competitors", _falso)
    filas = exports.filas_de_seccion("competidores", {"ccaa": "Madrid"})

    assert len(filas) == 1
    assert filas[0]["Nombre"] == "ACME"
    assert len(llamadas) == 1
    assert llamadas[0][1] is False
