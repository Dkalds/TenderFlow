"""La ficha del expediente (`GET /licitaciones/{id}`) dice quién lo ganó.

Una fila por adjudicatario y lote, tal como la publicó la fuente, sin resolver a
empresa canónica. El lote va por su **número** y su título: el id de `lotes` lo
renumera la re-ingesta.
"""

from __future__ import annotations

from tests.escenarios import sembrar_licitacion
from tests.recorridos import sembrar_adjudicacion, sembrar_lote


def _adjudicatarios(client, auth, id_externo: str) -> list[dict]:
    ficha = client.get(f"/api/v1/licitaciones/{id_externo}", headers=auth)
    assert ficha.status_code == 200, ficha.text
    return ficha.json()["adjudicatarios"]


def test_sin_adjudicacion_la_lista_va_vacia(client, auth) -> None:
    sembrar_licitacion("EXP-ADJ-0", "Soporte SAP sin adjudicar")

    assert _adjudicatarios(client, auth, "EXP-ADJ-0") == []


def test_el_adjudicatario_del_expediente_completo(client, auth) -> None:
    sembrar_licitacion("EXP-ADJ-1", "Migración a S/4HANA", estado="ADJ")
    publicado = {
        "nombre": "Integra SL",
        "nif": "B12345678",  # pragma: allowlist secret -- NIF de prueba
        "importe_adjudicado": 198_000.0,
        "n_ofertas_recibidas": 4,
        "fecha_adjudicacion": "2026-10-01",
    }
    sembrar_adjudicacion("EXP-ADJ-1", **publicado)

    assert _adjudicatarios(client, auth, "EXP-ADJ-1") == [
        {**publicado, "lote_numero": None, "lote_titulo": None}
    ]


def test_por_lote_con_su_numero_y_su_titulo(client, auth) -> None:
    """Dos lotes, dos adjudicatarios: cada uno con el lote que ganó."""
    sembrar_licitacion("EXP-ADJ-2", "Servicios TI en dos lotes", estado="ADJ")
    lote_1 = sembrar_lote("EXP-ADJ-2", "1", "Mantenimiento")
    lote_2 = sembrar_lote("EXP-ADJ-2", "2", "Desarrollo evolutivo")
    sembrar_adjudicacion("EXP-ADJ-2", "Integra SL", importe_adjudicado=80_000.0, lote_id=lote_1)
    sembrar_adjudicacion("EXP-ADJ-2", "Consultora Norte SA", lote_id=lote_2)

    adjudicatarios = _adjudicatarios(client, auth, "EXP-ADJ-2")

    # Lo que la fuente no publicó llega como `null`, no como cero: un importe o
    # un número de ofertas inventados se leerían como dato.
    sin_publicar = {"nif": None, "n_ofertas_recibidas": None, "fecha_adjudicacion": None}
    assert sorted(adjudicatarios, key=lambda a: a["lote_numero"]) == [
        {
            "nombre": "Integra SL",
            "importe_adjudicado": 80_000.0,
            "lote_numero": "1",
            "lote_titulo": "Mantenimiento",
            **sin_publicar,
        },
        {
            "nombre": "Consultora Norte SA",
            "importe_adjudicado": None,
            "lote_numero": "2",
            "lote_titulo": "Desarrollo evolutivo",
            **sin_publicar,
        },
    ]
