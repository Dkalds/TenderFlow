"""Un NIF de relleno o enmascarado no casa adjudicaciones por NIF.

Medido el 2026-12-01: el NIF ``0`` reunía 106 adjudicaciones con 36 nombres
distintos en una sola empresa, y un enmascarado (``*****0413**``) 476 con 11.
La resolución los trata como ausentes y casa por nombre, igual que un CIF con
la letra de control mal. Sin Postgres: las funciones de ``db.empresas`` del lote
se sustituyen por dobles que anotan lo que reciben.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from db.empresas import EmpresaCaches
from services import entity_resolution

#: Empresas que ya existen con una clave de NIF en el maestro.
_CERO, _ENMASCARADA, _SUECA = 10, 11, 12


@pytest.fixture()
def lote(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """Sustituye la persistencia del lote; devuelve las empresas creadas y los enlaces."""
    anotado: dict[str, list[Any]] = {"creadas": [], "enlaces": []}
    filas = [
        {"id": 1, "nombre": "ACME SOLUCIONES SL", "nif": "0", "es_pyme": None},
        {"id": 2, "nombre": "BETA SERVICIOS SA", "nif": "*****0413**", "es_pyme": None},
        {"id": 3, "nombre": "NORDIC SYSTEMS AB", "nif": "SE556677889901", "es_pyme": None},
    ]

    def create_empresa(_conn: object, **campos: Any) -> int:
        anotado["creadas"].append(campos)
        return 100 + len(anotado["creadas"])

    def link_adjudicaciones(_conn: object, enlaces: list[tuple[int, int]]) -> None:
        anotado["enlaces"].extend(enlaces)

    def en_transaccion(fn: Callable[[object], None]) -> None:
        fn(object())

    dobles: dict[str, object] = {
        "en_transaccion": en_transaccion,
        "load_caches": lambda _conn: EmpresaCaches(
            nif={"0": _CERO, "*****0413**": _ENMASCARADA, "SE556677889901": _SUECA},
            alias={},
            alias_by_length={},
            nif_canonico={_CERO: "0", _ENMASCARADA: "*****0413**", _SUECA: "SE556677889901"},
        ),
        "pending_review_keys": lambda _conn: set(),
        "fetch_unlinked": lambda _conn, *_a, **_k: filas,
        "create_empresa": create_empresa,
        "add_aliases": lambda _conn, _variantes: None,
        "link_adjudicaciones": link_adjudicaciones,
    }
    for nombre, doble in dobles.items():
        monkeypatch.setattr(entity_resolution, nombre, doble)
    return anotado


def test_el_relleno_y_el_enmascarado_se_resuelven_por_nombre(lote: dict[str, list[Any]]) -> None:
    stats = entity_resolution.resolve_unlinked_adjudicaciones(fuzzy=False)

    assert stats.nif_relleno == 2
    assert stats.created == 2
    # Ninguna de las dos va a parar a la empresa que ya tenía ese «NIF».
    assert (_CERO, 1) not in lote["enlaces"]
    assert (_ENMASCARADA, 2) not in lote["enlaces"]
    # Y el relleno no se convierte en NIF canónico de las empresas nuevas.
    assert [c["nif_canonico"] for c in lote["creadas"]] == [None, None]


def test_un_identificador_opaco_sigue_casando_por_nif(lote: dict[str, list[Any]]) -> None:
    stats = entity_resolution.resolve_unlinked_adjudicaciones(fuzzy=False)

    assert stats.linked_nif == 1
    assert (_SUECA, 3) in lote["enlaces"]


def test_el_contador_viaja_en_el_resumen_del_lote(lote: dict[str, list[Any]]) -> None:
    stats = entity_resolution.resolve_unlinked_adjudicaciones(fuzzy=False)

    assert stats.as_dict()["nif_relleno"] == 2
