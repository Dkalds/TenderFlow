"""Limpieza de los adjudicatarios compuestos de PSCP (``db.empresas.limpiar_adjudicatarios_compuestos``).

Se parte de lo que dejó el parser anterior al 2026-11-06: una adjudicación con
dos empresas unidas por ``||`` enlazada a una empresa compuesta, y otra
compuesta que ya no usa nada (resto de una fila purgada).
"""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect
from db.empresas import limpiar_adjudicatarios_compuestos
from db.upsert import Adjudicacion, Licitacion, replace_adjudicaciones_batch, upsert_licitaciones

_LIC = "pscp:6f1c2a3b-0d4e-4f5a-9b8c-7d6e5f4a3b2c:CTTI-2026-00123"
_COMPUESTA = ("SEIDOR SL||INETUM ESPAÑA SA", "B61420352||A28237469")


@pytest.fixture()
def empresas(tmp_db: Any) -> dict[str, int]:
    """``empresa_id`` por nombre."""
    nombre, nif = _COMPUESTA
    upsert_licitaciones([Licitacion(id_externo=_LIC, titulo="Suport SAP", fuente="pscp")])
    adjudicacion = Adjudicacion(
        licitacion_id=_LIC,
        nombre=nombre,
        nif=nif,
        importe_adjudicado=500000.0,
        n_ofertas_recibidas=3,
        fecha_adjudicacion="2026-08-01",
    )
    replace_adjudicaciones_batch({_LIC: [adjudicacion]})
    ids: dict[str, int] = {}
    with connect() as c:
        for empresa in (
            _COMPUESTA,
            ("A SL||B SL", "B1||B2"),
            ("SEIDOR SL", "B61420352"),
            ("INETUM ESPAÑA SA", "A28237469"),
        ):
            (ids[empresa[0]],) = c.execute(
                "INSERT INTO empresas (nombre_canonico, nif_canonico) VALUES (%s, %s) "
                "RETURNING empresa_id",
                empresa,
            ).fetchone()
        c.execute(
            "INSERT INTO empresa_aliases (empresa_id, alias_normalizado) VALUES (%s, 'A SL B SL')",
            (ids["A SL||B SL"],),
        )
        c.execute("UPDATE adjudicaciones SET empresa_id = %s", (ids[nombre],))
    return ids


def _filas(sql: str, *params: Any) -> list[tuple[Any, ...]]:
    with connect() as c:
        return [tuple(r) for r in c.execute(sql, params).fetchall()]


_ADJUDICACIONES = (
    "SELECT nombre, nif, importe_adjudicado, n_ofertas_recibidas, fecha_adjudicacion, "
    "empresa_id FROM adjudicaciones ORDER BY nombre"
)


@pytest.mark.usefixtures("empresas")
def test_sin_aplicar_solo_cuenta() -> None:
    antes = _filas(_ADJUDICACIONES)
    recuento = limpiar_adjudicatarios_compuestos(aplicar=False)

    assert (recuento.adjudicaciones_compuestas, recuento.adjudicaciones_nuevas) == (1, 2)
    assert recuento.empresas_borradas == 2
    assert _filas(_ADJUDICACIONES) == antes


def test_parte_borra_las_compuestas_enlaza_por_nif_y_es_idempotente(
    empresas: dict[str, int],
) -> None:
    from scripts.partir_adjudicatarios_pscp import main

    assert main(["--apply"]) == 0

    # Una fila por empresa, enlazada a la real; el importe único no se reparte.
    partidas = [
        ("INETUM ESPAÑA SA", "A28237469", None, 3, "2026-08-01", empresas["INETUM ESPAÑA SA"]),
        ("SEIDOR SL", "B61420352", None, 3, "2026-08-01", empresas["SEIDOR SL"]),
    ]
    assert _filas(_ADJUDICACIONES) == partidas
    assert set(_filas("SELECT nombre_canonico FROM empresas")) == {
        ("SEIDOR SL",),
        ("INETUM ESPAÑA SA",),
    }
    huerfana = empresas["A SL||B SL"]
    assert _filas("SELECT 1 FROM empresa_aliases WHERE empresa_id = %s", huerfana) == []

    recuento = limpiar_adjudicatarios_compuestos(aplicar=True)
    assert recuento == type(recuento)(0, 0, 0)
    assert _filas(_ADJUDICACIONES) == partidas
