"""``db.dlq`` (Dead Letter Queue) contra Postgres."""

from __future__ import annotations

import pytest

from db import dlq

pytestmark = pytest.mark.usefixtures("tmp_db")

ERROR = RuntimeError("x")


def test_los_prefijos_de_fuente_se_excluyen_antes_del_limite() -> None:
    for fuente in (
        "place_live_atom",
        "placsp_watched_company_awards",
        "placsp_watched_company_awards_bulk_202601",
        "bulk_202601",
        "bulk_202602",
    ):
        dlq.record_failure("run-1", fuente, ERROR)

    assert len(dlq.list_unresolved()) == 5
    filas = dlq.list_unresolved(
        exclude_fuente_prefixes=("bulk_", "placsp_watched_company_awards_bulk_")
    )
    assert {f["fuente"] for f in filas} == {"place_live_atom", "placsp_watched_company_awards"}
    # Con las bulk delante, un LIMIT justo tiene que dejar pasar la otra fila.
    (unica,) = dlq.list_unresolved(limit=1, exclude_fuente_prefixes=("bulk_", "placsp_"))
    assert unica["fuente"] == "place_live_atom"


def test_resolver_saca_de_la_lista_y_del_recuento() -> None:
    assert dlq.count_unresolved() == 0
    for ref in ("p1", "p2"):
        dlq.record_failure("run-1", "src", ERROR, payload_ref=ref)
    assert dlq.count_unresolved() == 2

    dlq.mark_resolved(dlq.list_unresolved()[0]["id"])

    assert dlq.count_unresolved() == len(dlq.list_unresolved()) == 1


def test_increment_retry() -> None:
    dlq.record_failure("run-1", "src", ERROR)
    failure_id = dlq.list_unresolved()[0]["id"]
    dlq.increment_retry(failure_id)
    dlq.increment_retry(failure_id)
    assert dlq.list_unresolved()[0]["retry_count"] == 2


def test_el_mensaje_se_trunca() -> None:
    dlq.record_failure(None, "src", RuntimeError("x" * 3000))
    assert len(dlq.list_unresolved()[0]["error_message"]) == 2000


@pytest.mark.parametrize("ref", ["f1.xml", None])  # NULL también dedupa: COALESCE en el índice
def test_la_misma_clave_es_una_fila_con_el_ultimo_error(ref: str | None) -> None:
    for i, error in enumerate((ValueError("primero"), ERROR, RuntimeError("tercero"))):
        dlq.record_failure(f"run-{i}", "bulk_202601", error, scope="parse", payload_ref=ref)

    (fila,) = dlq.list_unresolved()
    assert fila["fuente"] == "bulk_202601"
    assert fila["retry_count"] == 2
    assert (fila["error_type"], fila["error_message"]) == ("RuntimeError", "tercero")


def test_un_fallo_resuelto_no_bloquea_uno_nuevo_con_la_misma_clave() -> None:
    clave = {"scope": "parse", "payload_ref": "f.xml"}
    dlq.record_failure(None, "src", ERROR, **clave)
    dlq.mark_resolved(dlq.list_unresolved()[0]["id"])

    dlq.record_failure(None, "src", ERROR, **clave)

    (fila,) = dlq.list_unresolved()
    assert fila["retry_count"] == 0


def test_resumen_y_resolucion_por_fuente_y_ambito() -> None:
    for fuente, scope, ref in (
        ("bulk_202601", "parse", "a"),
        ("bulk_202601", "parse", "b"),
        ("bulk_202601", "download", None),
        ("bulk_202602", "parse", "a"),
    ):
        dlq.record_failure("run-1", fuente, ERROR, scope=scope, payload_ref=ref)

    assert {(r["fuente"], r["scope"]): r["n"] for r in dlq.unresolved_summary()} == {
        ("bulk_202601", "parse"): 2,
        ("bulk_202601", "download"): 1,
        ("bulk_202602", "parse"): 1,
    }
    assert dlq.mark_matching_resolved("bulk_202601", "parse") == 2
    assert {(f["fuente"], f["scope"]) for f in dlq.list_unresolved()} == {
        ("bulk_202601", "download"),
        ("bulk_202602", "parse"),
    }


def test_sin_ambito_solo_se_resuelven_los_fallos_sin_ambito() -> None:
    for scope, ref in ((None, "a"), (None, "b"), ("parse", None)):
        dlq.record_failure("run-1", "bulk_202601", ERROR, scope=scope, payload_ref=ref)

    assert dlq.mark_matching_resolved("bulk_202601") == 2
    assert [f["scope"] for f in dlq.list_unresolved()] == ["parse"]
