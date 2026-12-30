"""Contratos de mentira para los tests de ``db/repositories/investigador_ficha.py``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from db.database import connect
from db.repositories.organo_adscripcion import FilaAdscripcion, guardar
from db.upsert import (
    Adjudicacion,
    Licitacion,
    Lote,
    replace_adjudicaciones,
    replace_lotes,
    upsert_licitaciones,
)

HOY = date(2026, 12, 30)
FIRMES: Mapping[str, Sequence[str]] = {
    "SAP": ("s/4hana", "sap hana"),
    "ERP": ("erp",),
    "SALESFORCE": ("salesforce",),
    "CIBERSEGURIDAD": ("ciberseguridad",),
}


def contrato(id_externo: str, **campos: Any) -> None:
    """Un contrato. ``adjudicaciones`` y ``lotes`` son listas de sus campos."""
    adjudicaciones = campos.pop("adjudicaciones", ())
    lotes = campos.pop("lotes", ())
    base = {"titulo": f"Contrato {id_externo}", "estado": "PUB", "fecha_publicacion": "2026-06-01"}
    upsert_licitaciones([Licitacion(id_externo=id_externo, **(base | campos))])
    ids = (
        replace_lotes(id_externo, [Lote(licitacion_id=id_externo, **x) for x in lotes])
        if lotes
        else {}
    )
    replace_adjudicaciones(
        id_externo,
        [
            Adjudicacion(
                licitacion_id=id_externo,
                lote_id=ids.get(str(a.get("lote"))),
                **{"nombre": "ACME SL", "fecha_adjudicacion": "2026-07-01"}
                | {k: v for k, v in a.items() if k != "lote"},
            )
            for a in adjudicaciones
        ],
    )


def sap(id_externo: str, **campos: Any) -> None:
    """Un contrato de SAP comprobado por su palabra."""
    base = {"tecnologia": "SAP", "raw_keywords": "s/4hana", "cpv": "79000000"}
    contrato(id_externo, **(base | campos))


def organismo(
    clave: str, *cadena: str, ministerio: str | None = None, sector: str | None = None
) -> None:
    guardar(
        [
            FilaAdscripcion(
                clave, f"Organismo {clave}", cadena, (), ministerio, sector, "2026-01-01T00:00:00Z"
            )
        ]
    )


def empresa(nombre_canonico: str, *contratos: str) -> None:
    with connect() as c:
        fila = c.execute(
            "INSERT INTO empresas (nombre_canonico, created_at, updated_at) "
            "VALUES (%s, '2026-01-01', '2026-01-01') RETURNING empresa_id",
            (nombre_canonico,),
        ).fetchone()
        c.execute(
            "UPDATE adjudicaciones SET empresa_id = %s WHERE licitacion_id = ANY(%s)",
            (fila[0], list(contratos)),
        )


def duplicado(id_externo: str, canonico: str, status: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, clave_match, confianza, status, detectado_en) "
            "VALUES (%s, %s, 'k', 1.0, %s, '2026-01-01')",
            (id_externo, canonico, status),
        )
