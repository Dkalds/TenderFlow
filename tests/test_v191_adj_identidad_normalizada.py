"""v191: identidad normalizada de cada adjudicación y su uso en el healthcheck."""

from __future__ import annotations

from typing import Any

from db.database import connect
from shared.normalization import normalize_company, normalize_nif


def _sembrar(nombre: str, nif: str | None) -> None:
    from db.upsert import (
        Adjudicacion,
        Licitacion,
        replace_adjudicaciones_batch,
        upsert_licitaciones,
    )

    lic_id = f"NORM-{nombre[:6]}"
    upsert_licitaciones([Licitacion(id_externo=lic_id, titulo="Contrato")])
    _, _, fallidas = replace_adjudicaciones_batch(
        {lic_id: [Adjudicacion(licitacion_id=lic_id, nombre=nombre, nif=nif)]}
    )
    assert fallidas == 0


def test_el_upsert_escribe_la_identidad_normalizada(tmp_db: Any) -> None:
    nombre, nif = "Acme Soluciones, S.L.", "b-1234567-4"
    _sembrar(nombre, nif)
    with connect() as c:
        fila = c.execute(
            "SELECT nombre_normalizado, nif_normalizado FROM adjudicaciones"
        ).fetchone()
    assert tuple(fila) == (normalize_company(nombre), normalize_nif(nif))


def _en_revision() -> int:
    """El recuento del healthcheck: SQL para lo normalizado, Python para el resto."""
    from scheduler.healthcheck import run_check

    resolucion = run_check()["info"]["empresa_resolution"]
    assert isinstance(resolucion, dict)
    return int(resolucion["en_revision"])


def test_el_recuento_en_revision_no_cambia_con_el_backfill(tmp_db: Any) -> None:
    from scripts.backfill_adj_normalizado import rellenar

    _sembrar("Revisada Consultores SA", None)
    _sembrar("Otra Empresa SL", "B12345674")
    with connect() as c:
        c.execute(
            "INSERT INTO empresa_review_queue (alias_normalizado, nif, nombre_original, "
            "score, status, created_at) VALUES (%s, NULL, 'Revisada Consultores SA', 0.8, "
            "'pending', now()::text)",
            (normalize_company("Revisada Consultores SA"),),
        )
    normalizadas = _en_revision()

    # Como estaban antes de v191: sin identidad normalizada.
    with connect() as c:
        c.execute("UPDATE adjudicaciones SET nombre_normalizado = NULL, nif_normalizado = NULL")
    sin_normalizar = _en_revision()

    assert rellenar(lote=1) == 2
    assert rellenar() == 0  # idempotente
    assert normalizadas == sin_normalizar == _en_revision() == 1
