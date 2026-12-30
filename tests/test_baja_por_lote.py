"""La baja de una oferta a un lote se mide contra el presupuesto de ese lote.

Dividir entre el presupuesto del expediente entero daría una baja del 91 % a una
oferta de 90.000 € por un lote de 100.000 €. La base es siempre sin IVA (ADR-032);
si no se conoce la que toca, no hay baja.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect
from db.repositories.adjudicaciones import AdjudicacionRepository
from db.repositories.ml_dataset import MlDatasetRepository
from db.repositories.pricing import PricingRepository
from db.repositories.pursuits import PursuitRepository
from db.upsert import Licitacion, upsert_licitaciones
from services.competitive.batallas import construir_batallas
from tests.usuarios import crear_organizacion

_RIVAL = "A11111111"
_OTRO = "B22222222"


@pytest.fixture
def equipo(tmp_db: object) -> int:
    return crear_organizacion("baja-por-lote")


def _expediente(
    lic: str, *, tipo: str = "sin_iva", lotes: dict[str, float | None] | None = None
) -> None:
    """Un expediente de un millón sin IVA, con los lotes que se pidan."""
    upsert_licitaciones([Licitacion(id_externo=lic, titulo=f"Servicio {lic}", importe=1_000_000.0)])
    with connect() as conn:
        conn.execute(
            "UPDATE licitaciones SET importe_tipo = %s, importe_base_sin_iva = %s, "
            "cpv = '72220000' WHERE id_externo = %s",
            (tipo, 1_000_000.0 if tipo == "sin_iva" else None, lic),
        )
        for numero, importe in (lotes or {}).items():
            conn.execute(
                "INSERT INTO lotes (licitacion_id, numero, titulo, importe, importe_tipo, fecha_extraccion) "
                "VALUES (%s, %s, %s, %s, %s, '2026-04-01')",
                (lic, numero, f"Lote {numero}", importe, tipo),
            )


def _adjudicar(lic: str, nif: str, importe: float, lote: str | None = None) -> None:
    """Sin `empresa_id`, la clave del competidor es su NIF normalizado (`empresa_key_sql`)."""
    with connect() as conn:
        conn.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, importe_adjudicado, "
            " fecha_adjudicacion, fecha_extraccion, lote_id) "
            "VALUES (%s, %s, %s, %s, '2026-06-01', '2026-06-02', "
            " (SELECT id FROM lotes WHERE licitacion_id = %s AND numero = %s))",
            (lic, f"Adjudicataria {nif}", nif, importe, lic, lote),
        )


def _ofertar(equipo: int, lic: str, precio: float, lote: str | None = None) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, lote_numero, status, outcome, "
            " offer_price_eur, identified_at, submitted_at, created_at, updated_at) "
            "VALUES (%s, %s, %s, 'lost', 'lost', %s, '2026-05-01', '2026-05-15', "
            " '2026-05-01', '2026-06-02')",
            (equipo, lic, lote, precio),
        )


def _presupuestos(equipo: int) -> dict[str, float]:
    return {
        fila["licitacion_id"]: fila["presupuesto"]
        for fila in PursuitRepository().ofertas_presentadas(equipo)
    }


def _cruces(equipo: int, *claves: str) -> list[Any]:
    return PursuitRepository().cruces_con_competidor(equipo, claves, desde_iso="2026-01-01")


def _batallas(equipo: int, clave: str = _RIVAL) -> list[Any]:
    return construir_batallas(clave, _cruces(equipo, clave)).batallas


def test_mi_baja_compara_cada_oferta_con_lo_que_se_ofertaba(equipo: int) -> None:
    _expediente("LOTE", lotes={"1": 100_000.0, "2": 900_000.0})
    _expediente("ENTERO")
    _ofertar(equipo, "LOTE", 90_000.0, lote="1")
    _ofertar(equipo, "ENTERO", 800_000.0)

    assert _presupuestos(equipo) == {"LOTE": 100_000.0, "ENTERO": 1_000_000.0}


def test_mi_baja_no_inventa_el_presupuesto_de_un_lote(equipo: int) -> None:
    """Sin importe del lote, o con una base sin declarar, la oferta no cuenta."""
    _expediente("SIN-IMPORTE", lotes={"1": None})
    _expediente("SIN-LOTE")
    _expediente("SIN-BASE", tipo="desconocido", lotes={"1": 100_000.0})
    for lic in ("SIN-IMPORTE", "SIN-LOTE", "SIN-BASE"):
        _ofertar(equipo, lic, 90_000.0, lote="1")

    assert _presupuestos(equipo) == {}


def test_contra_mi_mide_las_dos_bajas_sobre_el_lote_disputado(equipo: int) -> None:
    _expediente("LOTE", lotes={"1": 100_000.0, "2": 900_000.0})
    _adjudicar("LOTE", _RIVAL, 80_000.0, lote="1")
    _adjudicar("LOTE", _OTRO, 450_000.0, lote="2")
    _ofertar(equipo, "LOTE", 90_000.0, lote="1")

    [batalla] = _batallas(equipo)

    assert batalla.resultado == "ellos_ganaron"
    assert batalla.importe == 100_000.0
    assert batalla.nuestra_baja == 0.1
    assert batalla.baja_ganadora == 0.2
    # Quien ganó el lote 2 no compitió por el nuestro.
    assert _batallas(equipo, _OTRO) == []


def test_la_base_del_lote_es_independiente_de_la_del_expediente(equipo: int) -> None:
    _expediente("BASE", lotes={"1": 121_000.0})
    _adjudicar("BASE", _RIVAL, 80_000.0, lote="1")
    _ofertar(equipo, "BASE", 90_000.0, lote="1")
    with connect() as conn:
        conn.execute("UPDATE lotes SET importe_tipo = 'con_iva' WHERE licitacion_id = 'BASE'")
    assert _presupuestos(equipo) == {}
    [batalla] = _batallas(equipo)
    assert batalla.nuestra_baja is None and batalla.baja_ganadora is None
    with connect() as conn:
        conn.execute("UPDATE licitaciones SET importe_tipo = 'con_iva' WHERE id_externo = 'BASE'")
        conn.execute("UPDATE lotes SET importe_tipo = 'sin_iva' WHERE licitacion_id = 'BASE'")
    assert _presupuestos(equipo) == {"BASE": 121_000.0}


def test_contra_mi_con_el_expediente_entero_mide_cada_baja_sobre_lo_suyo(equipo: int) -> None:
    """Ofertamos al expediente, y se adjudicó lote a lote o entero."""
    _expediente("POR-LOTES", lotes={"1": 100_000.0, "2": 900_000.0})
    _adjudicar("POR-LOTES", _RIVAL, 80_000.0, lote="1")
    _expediente("SIN-LOTES")
    _adjudicar("SIN-LOTES", _RIVAL, 700_000.0)
    for lic in ("POR-LOTES", "SIN-LOTES"):
        _ofertar(equipo, lic, 800_000.0)

    bajas = {b.licitacion_id: (b.nuestra_baja, b.baja_ganadora) for b in _batallas(equipo)}

    assert bajas == {"POR-LOTES": (0.2, 0.2), "SIN-LOTES": (0.2, 0.3)}


def test_contra_mi_sin_base_conocida_no_da_baja(equipo: int) -> None:
    """Una adjudicación que no dice de qué lote es, o un expediente sin base declarada."""
    _expediente("LOTE-MUDO", lotes={"1": 100_000.0, "2": 900_000.0})
    _expediente("SIN-BASE", tipo="desconocido")
    for lic in ("LOTE-MUDO", "SIN-BASE"):
        _adjudicar(lic, _RIVAL, 80_000.0)
        _ofertar(equipo, lic, 800_000.0)

    por_lic = {b.licitacion_id: b for b in _batallas(equipo)}

    assert por_lic["LOTE-MUDO"].nuestra_baja == 0.2
    assert por_lic["LOTE-MUDO"].baja_ganadora is None
    assert por_lic["SIN-BASE"].nuestra_baja is None
    assert por_lic["SIN-BASE"].baja_ganadora is None
    # La baja falta por la base, no porque no se registrara el precio.
    assert por_lic["SIN-BASE"].precio_registrado is True


def test_contra_mi_cruza_las_adjudicaciones_de_todas_las_claves(equipo: int) -> None:
    for lic, nif in (("GRP-1", _RIVAL), ("GRP-2", _OTRO), ("GRP-3", "C33333333")):
        _expediente(lic)
        _adjudicar(lic, nif, 88_000.0)
        _ofertar(equipo, lic, 90_000.0)

    assert {f["licitacion_id"] for f in _cruces(equipo, _RIVAL, _OTRO)} == {"GRP-1", "GRP-2"}
    assert [f["licitacion_id"] for f in _cruces(equipo, _RIVAL)] == ["GRP-1"]
    assert _cruces(equipo) == []


# ── El histórico del que salen el modelo de baja y los escenarios de precio ─


def test_el_dataset_cuenta_una_vez_el_presupuesto_de_un_lote_con_dos_adjudicatarias(
    tmp_db: object,
) -> None:
    _expediente("DOS", lotes={"1": 100_000.0})
    _adjudicar("DOS", _RIVAL, 40_000.0, lote="1")
    _adjudicar("DOS", _OTRO, 35_000.0, lote="1")

    [fila] = MlDatasetRepository().pares_baja_agregada()

    assert (fila["presupuesto_efectivo"], fila["total_adjudicado"]) == (100_000.0, 75_000.0)


def test_el_historico_de_precios_mide_contra_la_base_declarada(tmp_db: object) -> None:
    """La base sin IVA manda sobre el importe, y sin base declarada no hay fila.

    Si no, una baja del 21 % podía ser exactamente el impuesto.
    """
    _expediente("CON-BASE")
    _expediente("SIN-BASE", tipo="desconocido")
    with connect() as conn:
        conn.execute("UPDATE licitaciones SET importe = 1210000 WHERE id_externo = 'CON-BASE'")
    for lic in ("CON-BASE", "SIN-BASE"):
        _adjudicar(lic, _RIVAL, 800_000.0)

    [fila] = PricingRepository().load_history()

    assert (fila["licitacion_id"], fila["importe_licitacion"]) == ("CON-BASE", 1_000_000.0)


def test_competidores_no_mide_un_lote_sin_base_sin_iva(tmp_db: object) -> None:
    """Ni contra el importe con IVA del lote ni contra el expediente entero (ADR-032)."""
    _expediente("BUENO", lotes={"1": 100_000.0})
    _expediente("SIN-IMPORTE", lotes={"1": None})
    _expediente("CON-IVA", lotes={"1": 121_000.0})
    with connect() as conn:
        conn.execute("UPDATE lotes SET importe_tipo = 'con_iva' WHERE licitacion_id = 'CON-IVA'")
    for lic in ("BUENO", "SIN-IMPORTE", "CON-IVA"):
        _adjudicar(lic, _RIVAL, 80_000.0, lote="1")

    filas = AdjudicacionRepository().load_for_competitors()

    assert {f["licitacion_id"]: f["presupuesto_efectivo"] for f in filas} == {
        "BUENO": 100_000.0,
        "SIN-IMPORTE": None,
        "CON-IVA": None,
    }
