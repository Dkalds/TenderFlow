"""Lecturas de ``db/repositories/licitaciones/`` contra Postgres."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from db.connection import connect_read
from db.database import connect
from db.repositories.licitaciones import LicitacionRepository, licitaciones_por_lote
from db.repositories.licitaciones import filas as f
from shared.dto import FiltrosLicitacion
from tests.escenarios import sembrar_licitacion

_AHORA = "2026-10-01T00:00:00+00:00"
_repo = LicitacionRepository()


@pytest.fixture()
def tres_sap(db) -> None:
    for i in range(3):
        sembrar_licitacion(
            f"L{i:03d}",
            f"Licitacion {i} SAP FI CO mantenimiento",
            descripcion="Implantacion",
            organo_contratacion="Ministerio",
            importe=None,
            tecnologia="SAP",
        )


def _score(licitacion_id: str, tecnologia: str, probabilidad: float) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitacion_tecnologia_score (licitacion_id, tecnologia, probabilidad, "
            "threshold_aplicado, computed_at) VALUES (%s, %s, %s, 0.5, %s)",
            (licitacion_id, tecnologia, probabilidad, _AHORA),
        )


def test_get_by_ids_preserva_el_orden_y_omite_lo_que_no_existe(tres_sap) -> None:
    filas = _repo.get_by_ids(["L002", "L000", "NOPE", "L001"])
    assert [r["id_externo"] for r in filas] == ["L002", "L000", "L001"]
    assert _repo.get_by_ids([]) == []


def test_list_cursor_filtra_por_tecnologia(tres_sap) -> None:
    sembrar_licitacion("OTRA", "Otro ERP implantacion", tecnologia="Oracle")
    # Lo observado sin clasificar no sale ni sin filtro.
    sembrar_licitacion(
        "SIN-CLASIFICAR",
        "Suministro de mobiliario",
        cpv="39100000",
        fuente="pscp",
        analysis_universe="pscp_observed",
    )

    sap = ["L000", "L001", "L002"]
    assert sorted(r["id_externo"] for r in _repo.list_cursor()) == [*sap, "OTRA"]
    filtradas = _repo.list_cursor(FiltrosLicitacion(tecnologia="SAP"))
    assert sorted(r["id_externo"] for r in filtradas) == sap


def test_search_fts_docs(tres_sap) -> None:
    sembrar_licitacion("OTRA", "Licencias de ofimática", tecnologia="Microsoft")

    filas = _repo.search_fts_docs("SAP FI mantenimiento")
    assert {r["id_externo"]: r["titulo"] for r in filas} == {
        f"L{i:03d}": f"Licitacion {i} SAP FI CO mantenimiento" for i in range(3)
    }
    assert _repo.search_fts_docs("XYZXYZXYZ123NUNCAEXISTE") == []


def test_get_last_extraction_date(db) -> None:
    assert _repo.get_last_extraction_date() is None
    sembrar_licitacion("L1", "Soporte", fecha_extraccion="2026-01-01")
    ultima = _repo.get_last_extraction_date()
    assert isinstance(ultima, str)
    assert "2026-01-01" in ultima


def test_get_filter_options_equivale_a_distinct(db) -> None:
    """El loose index scan (39 s -> 42 ms en prod) cambia el plan, no la semántica.

    Se compara con el ``DISTINCT`` que sustituyó, no con una lista escrita a mano.
    """
    vacias = {"estado": [], "ccaa": [], "tecnologia": [], "cpv": []}
    assert _repo.get_filter_options() == vacias

    filas = [
        ("Madrid", "PUB", "72000000", "SAP"),
        ("Madrid", "PUB", "72000000", "SAP"),
        ("Andalucía", "ADJ", "48000000", "ORACLE"),
        ("Cataluña", "RES", "30000000", None),
        (None, None, None, None),
        ("", "", "", ""),
    ]
    for i, (ccaa, estado, cpv, tecnologia) in enumerate(filas):
        sembrar_licitacion(
            f"F{i}", "Filtro", ccaa=ccaa, estado=estado, cpv=cpv, tecnologia=tecnologia
        )

    result = _repo.get_filter_options()

    with connect_read() as c:
        for col in vacias:
            rows = c.execute(
                f"SELECT DISTINCT {col} FROM licitaciones "  # noqa: S608 -- columna fijada por el test
                f"WHERE {col} IS NOT NULL AND {col} != '' ORDER BY {col}"
            ).fetchall()
            assert result[col] == [r[0] for r in rows], f"divergencia en {col}"
    assert set(result["ccaa"]) == {"Andalucía", "Cataluña", "Madrid"}
    assert set(result["tecnologia"]) == {"ORACLE", "SAP"}


def test_scores_de_una_licitacion_de_mayor_a_menor_probabilidad(db) -> None:
    for lic in ("L1", "L2"):
        sembrar_licitacion(lic, "Soporte")
    _score("L1", "SAP", 0.4)
    _score("L1", "SALESFORCE", 0.9)
    _score("L2", "ORACLE", 0.99)

    filas = _repo.tech_scores_for("L1")

    assert [(r["tecnologia"], r["probabilidad"]) for r in filas] == [
        ("SALESFORCE", 0.9),
        ("SAP", 0.4),
    ]


def test_la_ventana_de_drift_incluye_ambos_extremos(db) -> None:
    # El cpv lleva la fecha porque DriftRow no trae el id.
    for dia in ("2026-08-31", "2026-09-01", "2026-09-30", "2026-10-01"):
        sembrar_licitacion(dia, "Soporte", fecha_publicacion=dia, cpv=dia)

    cpvs = {r["cpv"] for r in _repo.load_drift_window("2026-09-01", "2026-09-30")}

    assert cpvs == {"2026-09-01", "2026-09-30"}


_CONSULTAS: list[tuple[type[Any], Callable[[], list[Any]]]] = [
    (f.LicitacionResumenRow, lambda: _repo.get_by_ids(["L1"])),
    (f.LicitacionResumenRow, lambda: _repo.list_cursor()),
    (f.LicitacionEnPlazoRow, lambda: _repo.list_de_ids(["L1"])),
    (f.ProximaRow, lambda: _repo.proximas(estados=["PRE"])[0]),
    (f.TechScoreRow, lambda: _repo.tech_scores_for("L1")),
    (f.CandidatoEtiquetadoRow, lambda: _repo.get_unlabelled_candidates()),
    (f.CandidatoEtiquetadoRow, lambda: _repo.get_unlabelled_random()),
    (f.DriftRow, lambda: _repo.load_drift_window("2026-09-01", "2026-09-30")),
    (
        f.RecienteRow,
        lambda: _repo.fetch_recent(since_extraccion="2000", since_actualizacion="2000", limit=5),
    ),
    (f.ExportPdfRow, lambda: _repo.fetch_for_pdf()),
    (f.HistorialRow, lambda: _repo.get_history("L1")),
    (f.LicitacionLoteRow, lambda: licitaciones_por_lote(["L1"])),
]


@pytest.mark.parametrize(
    ("forma", "consulta"),
    _CONSULTAS,
    ids=[f"{forma.__name__}-{i}" for i, (forma, _) in enumerate(_CONSULTAS)],
)
def test_cada_consulta_devuelve_exactamente_las_claves_de_su_forma(
    db, forma: type[Any], consulta: Callable[[], list[Any]]
) -> None:
    """``typed_rows`` no valida en runtime: un alias del SELECT que cambie sin su
    ``TypedDict`` deja mypy en verde y al consumidor leyendo una clave que no llega."""
    sembrar_licitacion("L1", "Soporte SAP", estado="PRE", importe=100.0, ml_proba=0.5)
    _score("L1", "SAP", 0.9)
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_history (id_externo, captured_at, source, snapshot_json, "
            "changed_fields) VALUES ('L1', %s, 'placsp', '{}', '[]')",
            (_AHORA,),
        )

    filas = consulta()

    assert filas, "la siembra no llegó a la consulta: el test no comprobaría nada"
    assert set(filas[0]) == forma.__required_keys__ | forma.__optional_keys__
