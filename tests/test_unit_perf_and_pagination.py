"""Paginación, lecturas en lote y trabajo que no se repite, sin BD."""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from datetime import date
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import api.routes.follows as ruta_follows
import api.routes.licitaciones.documentos as ruta_documentos
import api.routes.watchlist_items as ruta_favoritos
import db.repositories.follows as follows_repo
import db.repositories.licitaciones.ml as ml_repo
import db.repositories.pursuit_attachments as adjuntos_repo
import services.memoria_organizacion as memoria
import services.watchlist_rules as reglas_svc
from db.repositories.documentos import DocumentosRepository
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.watchlist import WatchlistRepository
from services.watchlist_rules import WatchlistRule

_CTX = {"user_id": 7, "organization_id": 3}


class _FakeConn:
    """Una conexión que contesta por orden, sin ejecutar nada."""

    def __init__(self, *respuestas: list[dict[str, Any]]) -> None:
        self._respuestas = list(respuestas)
        self.calls: list[tuple[str, Any]] = []

    def execute(self, sql: str, params: Any = None) -> SimpleNamespace:
        self.calls.append((sql, params))
        filas = self._respuestas.pop(0) if self._respuestas else []
        valores = [tuple(f.values()) for f in filas]
        return SimpleNamespace(
            description=[(col,) for col in (filas[0] if filas else [])],
            fetchall=lambda: valores,
            fetchone=lambda: valores[0] if valores else None,
        )

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


# Paginación


def test_get_follows_devuelve_total_real_distinto_de_len_items() -> None:
    fila = {
        "id": 1,
        "user_key": "u:7",
        "user_id": 7,
        "organization_id": 3,
        "target_type": "licitacion",
        "target_id": "LIC-1",
        "kind": "seguir",
        "visibility": "private",
        "hasta": None,
        "channels": None,
        "created_at": "2026-11-01T10:00:00+00:00",
    }
    pedido = {"target_type": "licitacion", "kind": "seguir", "vigentes": True, "limit": 1}
    with patch.object(ruta_follows.repo, "listar_con_total", return_value=([fila], 42)) as listar:
        resultado = asyncio.run(ruta_follows.get_follows(**pedido, organization_id=3, ctx=_CTX))

    assert (len(resultado.items), resultado.total) == (1, 42)
    listar.assert_called_once_with(user_id=7, organization_id=3, **pedido)


def test_follows_trae_el_total_en_la_misma_consulta(monkeypatch: pytest.MonkeyPatch) -> None:
    fila = {
        "id": 10,
        "organization_id": 3,
        "user_id": 7,
        "user_key": "k",
        "target_type": "cpv",
        "target_id": "72000000",
        "kind": "seguir",
        "visibility": "private",
        "channels_json": None,
        "hasta": None,
        "created_at": "2026-11-01",
        "_total_count": 15,
    }
    conn = _FakeConn([fila])
    monkeypatch.setattr(follows_repo, "connect_read", lambda: conn)

    items, total = follows_repo.listar_con_total(user_id=7, organization_id=3, limit=1, offset=5)

    assert (len(items), total) == (1, 15)
    assert "_total_count" not in items[0]
    ((sql, params),) = conn.calls
    assert "COUNT(*) OVER() AS _total_count" in sql
    assert "LIMIT %s OFFSET %s" in sql
    assert params[-2:] == (1, 5)


def test_follows_con_el_offset_pasado_el_final_consulta_el_total(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _FakeConn([], [{"count": 9}])
    monkeypatch.setattr(follows_repo, "connect_read", lambda: conn)

    assert follows_repo.listar_con_total(user_id=7, limit=5, offset=50) == ([], 9)
    assert len(conn.calls) == 2
    assert "SELECT COUNT(*) FROM follows" in conn.calls[1][0]


def test_las_rutas_de_favoritos_y_documentos_pasan_el_limite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with patch.object(ruta_favoritos._repo, "list_items", return_value=[]) as listar:
        favoritos = asyncio.run(ruta_favoritos.get_items(organization_id=None, limit=25, ctx=_CTX))
    assert favoritos.items == []
    listar.assert_called_once_with(7, 3, limit=25)

    monkeypatch.setattr("services.dedupe.expediente_del_pliego", lambda ident: ident)
    with patch.object(ruta_documentos._doc_repo, "list_by_licitacion", return_value=[]) as listar:
        documentos = asyncio.run(
            ruta_documentos.get_documentos(limit=15, _ctx={}, id_externo="EXP-9")
        )
    assert documentos.id_externo == "EXP-9"
    listar.assert_called_once_with("EXP-9", incluir_retirados=True, limit=15)


@pytest.mark.parametrize(
    ("modulo", "listar", "args"),
    [
        ("watchlist", WatchlistRepository().list_items, (7, 3)),
        ("documentos", DocumentosRepository().list_by_licitacion, ("EXP-9",)),
    ],
    ids=["favoritos", "documentos"],
)
def test_el_repositorio_solo_pagina_si_se_le_pide(
    monkeypatch: pytest.MonkeyPatch, modulo: str, listar: Any, args: tuple[Any, ...]
) -> None:
    monkeypatch.setattr(follows_repo, "lectura_desde_follows", lambda: False)
    conn = _FakeConn()
    monkeypatch.setattr(f"db.repositories.{modulo}.connect_read", lambda: conn)

    listar(*args, limit=25, offset=10)
    listar(*args)

    (paginada, params), (entera, _) = conn.calls
    assert "LIMIT %s OFFSET %s" in paginada
    assert params[-2:] == (25, 10)
    assert "LIMIT" not in entera


# Muestra aleatoria para etiquetar


@pytest.mark.parametrize(
    ("filas_estimadas", "en_tabla", "esperadas", "tablesample"),
    [(500_000, 10, 5, True), (3, 2, 2, False)],
    ids=["grande", "pequena"],
)
def test_la_muestra_aleatoria_no_ordena_la_tabla_entera(
    monkeypatch: pytest.MonkeyPatch,
    filas_estimadas: int,
    en_tabla: int,
    esperadas: int,
    tablesample: bool,
) -> None:
    filas = [{"id_externo": f"LIC-{i}", "titulo": f"T{i}"} for i in range(en_tabla)]
    conn = _FakeConn([{"est": filas_estimadas}], filas)
    monkeypatch.setattr(ml_repo, "connect_read", lambda: conn)

    muestra = LicitacionRepository().get_unlabelled_random(limit=5)

    assert len({r["id_externo"] for r in muestra}) == len(muestra) == esperadas
    assert ("TABLESAMPLE SYSTEM" in conn.calls[1][0]) is tablesample
    assert all("ORDER BY RANDOM()" not in sql for sql, _ in conn.calls)
    assert LicitacionRepository().get_unlabelled_random(limit=0) == []


# Reglas con el mismo predicado

_REGLAS = [
    WatchlistRule(id=1, keyword="SAP", cpv="72"),
    WatchlistRule(id=2, keyword="sap", cpv="72"),  # la misma: no distingue mayúsculas
    WatchlistRule(id=3, keyword="Oracle", cpv="45"),
]


def test_los_matches_en_lote_no_repiten_un_predicado_y_el_feed_declara_su_recorte(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import services.watchlist as wl_svc

    monkeypatch.setattr("db.connection.lecturas_agrupadas", nullcontext)
    consultadas: list[int | None] = []

    def _list_matches(rule: WatchlistRule, *, limit: int = 50) -> list[dict[str, Any]]:
        consultadas.append(rule.id)
        return [
            {"id_externo": f"LIC-{rule.cpv}", "titulo": "SAP", "fecha_publicacion": "2026-11-01"}
        ]

    monkeypatch.setattr(reglas_svc, "list_matches", _list_matches)

    resultados = reglas_svc.list_matches_batch(_REGLAS, limit_per_rule=10)
    assert [r[0]["id_externo"] for r in resultados] == ["LIC-72", "LIC-72", "LIC-45"]
    assert consultadas == [1, 3]

    muchas = [WatchlistRule(id=i, cpv=f"72{i:02d}") for i in range(wl_svc.MAX_REGLAS_FEED + 3)]
    monkeypatch.setattr(reglas_svc, "list_rules", lambda uid, org=None: muchas)
    xml = wl_svc.generate_atom_feed(7, limit=5)
    assert "<subtitle>" in xml
    assert f"{wl_svc.MAX_REGLAS_FEED} de {len(muchas)}" in xml


def test_la_agenda_no_repite_un_predicado_y_agrupa_sus_lecturas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import services.pursuits_agenda_montaje as pursuits_svc

    consultas, grupos = MagicMock(), MagicMock(side_effect=nullcontext)
    consultas.side_effect = lambda criterios, **_k: [
        {"id_externo": f"SEN-{criterios[0]}", "titulo": "Exp", "fecha_limite": "2026-12-01"}
    ]
    monkeypatch.setattr(pursuits_svc, "lecturas_agrupadas", grupos)
    monkeypatch.setattr(pursuits_svc, "predicado_de_regla", lambda regla, **_k: [regla.cpv])
    monkeypatch.setattr(pursuits_svc, "signal_rows", consultas)

    senales, _truncadas = pursuits_svc._agenda_senales(
        _REGLAS, 1, 7, date(2026, 11, 20), tecnologias=[], ccaas=[]
    )
    assert consultas.call_count == 2
    grupos.assert_called_once()  # las dos consultas comparten conexión
    assert {s.licitacion_id for s in senales} == {"SEN-72", "SEN-45"}


# Memoria de la organización


def _fragmento(attachment_id: int, **resto: Any) -> dict[str, Any]:
    return {
        "attachment_id": attachment_id,
        "chunk_index": 0,
        "page_number": 1,
        "texto": f"Cita {attachment_id}",
        "filename": "doc.pdf",
        "pursuit_id": 10,
        "licitacion_id": "LIC-1",
        "licitacion_titulo": None,
        "score": 0.8,
        **resto,
    }


def test_las_citas_se_buscan_en_un_solo_lote(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("db.connection.lecturas_agrupadas", nullcontext)
    monkeypatch.setattr(memoria, "tenant_scope", lambda _org: nullcontext())
    monkeypatch.setattr(memoria, "_vectores", lambda qs: [[0.1, 0.2] for _ in qs])
    repo = MagicMock(spec=adjuntos_repo.PursuitAttachmentsRepository)
    repo.contar_indexables.return_value = 2
    palabras = {"n_terminos": 2, "cobertura": 2, "extracto": "Cita"}
    repo.buscar_por_significado_lote.return_value = [
        [_fragmento(100 + i, n_terminos=2, cobertura=0, extracto="Cita")] for i in range(4)
    ]
    repo.buscar_por_palabras_lote.return_value = [
        [_fragmento(200 + i, **palabras)] for i in range(4)
    ]
    monkeypatch.setattr(memoria, "_repo", lambda: repo)

    consultas = ["experiencia SAP", "certificación ISO", "plan transición", "equipo técnico"]
    citas = memoria.citas(7, consultas)

    assert [c[0].attachment_id for c in citas] == [100, 101, 102, 103]
    repo.buscar_por_significado_lote.assert_called_once()
    repo.buscar_por_palabras_lote.assert_called_once()


@pytest.mark.parametrize(
    ("buscar", "filas", "sql_propio", "esperado"),
    [
        (
            lambda repo: repo.buscar_por_palabras_lote(7, [["sap", "erp"], [], ["iso"]]),
            [
                _fragmento(11, consulta_idx=0, n_terminos=2, cobertura=2, extracto="A"),
                _fragmento(12, consulta_idx=2, n_terminos=1, cobertura=1, extracto="C"),
            ],
            "unnest(",
            [[11], [], [12]],
        ),
        (
            lambda repo: repo.buscar_por_significado_lote(
                7, [[0.1, 0.2], [0.3, 0.4]], embedding_version="v1"
            ),
            [_fragmento(22, consulta_idx=1)],
            "WITH ORDINALITY",
            [[], [22]],
        ),
    ],
    ids=["palabras", "significado"],
)
def test_los_lotes_de_adjuntos_ejecutan_una_sola_consulta(
    monkeypatch: pytest.MonkeyPatch, buscar: Any, filas: list[Any], sql_propio: str, esperado: Any
) -> None:
    conn = _FakeConn(filas)
    monkeypatch.setattr(adjuntos_repo, "connect_read", lambda: conn)

    grupos = buscar(adjuntos_repo.PursuitAttachmentsRepository())

    ((sql, _params),) = conn.calls
    assert sql_propio in sql
    assert "a.deleted_at IS NULL" in sql
    assert [[f["attachment_id"] for f in g] for g in grupos] == esperado


# Entrenamiento y competidores


def test_tech_training_run_lee_etiquetas_una_sola_vez() -> None:
    from scheduler.jobs import tech_training_run
    from services.ml import tech_classifier

    idents = [f"LIC-{i}" for i in range(60)]
    clf = MagicMock()
    clf.return_value.train.return_value = {"n_samples": 60}
    with (
        patch.object(
            LicitacionRepository,
            "etiquetas_tecnologia_no_circulares",
            return_value={i: {"tecnologia_humana": "SAP", "tecnologia_llm": None} for i in idents},
        ) as etiquetas,
        patch.object(tech_training_run, "umbral_etiquetas_independientes", return_value=50),
        patch(
            "db.repositories.ml_dataset.filas_entrenamiento_tecnologia",
            return_value=[{"id_externo": i, "titulo": "SAP"} for i in idents],
        ),
        patch.object(tech_classifier, "TechnologyClassifier", clf),
        patch.object(tech_classifier, "registrar_entrenamiento"),
    ):
        metricas = tech_training_run.run()

    etiquetas.assert_called_once()
    assert metricas["n_etiquetas_independientes"] == 60
    (df,) = clf.return_value.train.call_args.args
    assert set(df["tecnologia_humana"]) == {"SAP"}


def test_get_competitors_sin_graficos_no_los_calcula_y_conserva_la_tabla(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import services.analytics.competitors as comp

    def _fila(n: int, ccaa: str, ofertas: int, pyme: int) -> dict[str, Any]:
        return {
            "licitacion_id": f"L{n}",
            "nombre": f"Empresa {n}",
            "nif": f"B{n}",
            "empresa_id": n,
            "importe_adjudicado": 80_000.0 * n,
            "presupuesto_efectivo": 100_000.0 * n,
            "organo_contratacion": f"Órgano {n}",
            "ccaa": ccaa,
            "fecha_adjudicacion": f"2026-0{n}-15",
            "n_ofertas_recibidas": ofertas,
            "es_pyme": pyme,
        }

    filas = [_fila(1, "Madrid", 1, 1), _fila(2, "Cataluña", 3, 0)]
    monkeypatch.setattr(comp, "load_for_competitors", lambda **_k: filas)
    monkeypatch.setattr(
        comp, "_sql_identity_keys", lambda df, *_: [f"id:{i}" for i in df["_empresa_id_key"]]
    )

    con_graficos = comp.get_competitors(comp.CompetitorFilters(), incluir_graficos=True)
    assert len(con_graficos.competitors) == 2
    graficos = {"scatter_data": [], "heatmap_ccaa": [], "estacionalidad": []}
    assert [len(getattr(con_graficos, campo)) for campo in graficos] == [2, 2, 2]

    with (
        patch.object(comp, "_calcular_visualizaciones") as calcular,
        patch.object(comp, "_completar_detalle") as completar,
    ):
        sin_graficos = comp.get_competitors(comp.CompetitorFilters(), incluir_graficos=False)
    calcular.assert_not_called()
    completar.assert_not_called()

    def tabla(resultado: Any) -> Any:
        resumen = ("baja_media", "comparables", "primera_fecha", "meses", "ultimos", "segmentos")
        return resultado.model_dump(
            exclude={
                "competitors": {"__all__": set(comp.DetalleCompetidor.model_fields)},
                **dict.fromkeys(resumen, True),
            }
        )

    assert tabla(sin_graficos) == {**tabla(con_graficos), **graficos}


def test_el_export_de_competidores_se_pide_sin_graficos() -> None:
    from services import exports
    from services.analytics.competitors import CompetitorEntry, CompetitorResult

    acme = CompetitorEntry(nombre="ACME", count=2, importe=500.0, cuota=50.0)
    with patch.object(
        exports, "get_competitors", return_value=CompetitorResult(competitors=[acme])
    ) as pedir:
        (fila,) = exports.filas_de_seccion("competidores", {"ccaa": "Madrid"})

    assert fila["Nombre"] == "ACME"
    assert pedir.call_count == 1
    assert pedir.call_args.kwargs["incluir_graficos"] is False
