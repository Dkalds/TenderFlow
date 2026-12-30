"""La baja de una oferta a un lote se mide contra el presupuesto de ese lote.

«Mi baja» y «Contra mí» dividían el precio ofertado a un lote entre el
presupuesto del expediente entero: una oferta de 90.000 € a un lote de 100.000 €
salía como una baja del 91 % en un expediente de un millón. La base es siempre
sin IVA (ADR-032); si no se conoce la que toca, no hay baja.
"""

from __future__ import annotations

from typing import Any

import pytest

from services.competitive.batallas import construir_batallas

_RIVAL = "A11111111"
_OTRO = "B22222222"


@pytest.fixture
def equipo(tmp_db: object) -> int:
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    owner = create_user(
        email="baja-por-lote@example.test",
        password_hash="test-hash",  # pragma: allowlist secret -- literal de test
        display_name="Baja por lote",
    )
    return int(OrganizationRepository().create_organization("Baja por lote", owner)["id"])


def _expediente(
    lic: str, *, tipo: str = "sin_iva", lotes: dict[str, float | None] | None = None
) -> None:
    """Un expediente de un millón sin IVA, con los lotes que se pidan."""
    from db.database import connect
    from db.upsert import Licitacion, upsert_licitaciones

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


def _adjudicar(lic: str, nif: str, importe: float | None, lote: str | None = None) -> None:
    from db.database import connect

    with connect() as conn:
        conn.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, importe_adjudicado, "
            " fecha_adjudicacion, fecha_extraccion, lote_id) "
            "VALUES (%s, %s, %s, %s, '2026-06-01', '2026-06-02', "
            " (SELECT id FROM lotes WHERE licitacion_id = %s AND numero = %s))",
            (lic, f"Adjudicataria {nif}", nif, importe, lic, lote),
        )


def _ofertar(equipo: int, lic: str, precio: float, lote: str | None = None) -> None:
    from db.database import connect

    with connect() as conn:
        conn.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, lote_numero, status, outcome, "
            " offer_price_eur, identified_at, submitted_at, created_at, updated_at) "
            "VALUES (%s, %s, %s, 'lost', 'lost', %s, '2026-05-01', '2026-05-15', "
            " '2026-05-01', '2026-06-02')",
            (equipo, lic, lote, precio),
        )


def _presupuestos(equipo: int) -> dict[str, float]:
    from db.repositories.pursuits import PursuitRepository

    return {
        fila["licitacion_id"]: fila["presupuesto"]
        for fila in PursuitRepository().ofertas_presentadas(equipo)
    }


def _batallas(equipo: int, clave: str = _RIVAL) -> list[Any]:
    from db.repositories.pursuits import PursuitRepository

    cruces = PursuitRepository().cruces_con_competidor(equipo, [clave], desde_iso="2026-01-01")
    return construir_batallas(clave, cruces).batallas


# ── Mi baja ─────────────────────────────────────────────────────────────────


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


# ── Contra mí ───────────────────────────────────────────────────────────────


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
    from db.database import connect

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
    """Ofertamos al expediente, pero se adjudica lote a lote."""
    _expediente("ENTERO", lotes={"1": 100_000.0, "2": 900_000.0})
    _adjudicar("ENTERO", _RIVAL, 80_000.0, lote="1")
    _ofertar(equipo, "ENTERO", 800_000.0)

    [batalla] = _batallas(equipo)

    assert batalla.nuestra_baja == 0.2
    assert batalla.baja_ganadora == 0.2


def test_contra_mi_sin_lotes_usa_el_presupuesto_del_expediente(equipo: int) -> None:
    _expediente("SIMPLE")
    _adjudicar("SIMPLE", _RIVAL, 700_000.0)
    _ofertar(equipo, "SIMPLE", 800_000.0)

    [batalla] = _batallas(equipo)

    assert (batalla.nuestra_baja, batalla.baja_ganadora) == (0.2, 0.3)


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


# ── El histórico del que salen el modelo de baja y los escenarios de precio ─


def test_el_dataset_cuenta_una_vez_el_presupuesto_de_un_lote_con_dos_adjudicatarias(
    tmp_db: object,
) -> None:
    from db.repositories.ml_dataset import MlDatasetRepository

    _expediente("DOS", lotes={"1": 100_000.0})
    _adjudicar("DOS", _RIVAL, 40_000.0, lote="1")
    _adjudicar("DOS", _OTRO, 35_000.0, lote="1")

    [fila] = MlDatasetRepository().pares_baja_agregada()

    assert (fila["presupuesto_efectivo"], fila["total_adjudicado"]) == (100_000.0, 75_000.0)


def test_el_historico_de_precios_mide_contra_la_base_declarada(tmp_db: object) -> None:
    """La base sin IVA manda sobre el importe, y sin base declarada no hay fila.

    Si no, una baja del 21 % podía ser exactamente el impuesto.
    """
    from db.database import connect
    from db.repositories.pricing import PricingRepository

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
    from db.database import connect
    from db.repositories.adjudicaciones import AdjudicacionRepository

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


_TODOS = [
    "LIMPIO",
    "PARCIALES",
    "SIN-DECIR-LOTE",
    "TED",
    "UNITARIO",
    "AGREGADO",
    "ESTIMADO",
    "INCOMPLETO",
]


def _sembrar_pares_no_comparables() -> None:
    """Una baja de verdad (10 %) y siete adjudicaciones que no son una puja por el total."""
    from db.database import connect

    for lic in ("LIMPIO", "PARCIALES", "TED", "UNITARIO", "AGREGADO", "ESTIMADO", "INCOMPLETO"):
        _expediente(lic)
    _expediente("SIN-DECIR-LOTE", lotes={"1": 100_000.0, "2": 900_000.0})
    _adjudicar("INCOMPLETO", _RIVAL, 600_000.0)
    _adjudicar("INCOMPLETO", _OTRO, None)
    _adjudicar("ESTIMADO", _RIVAL, 600_000.0)
    with connect() as conn:
        conn.execute(
            "UPDATE licitaciones SET importe_base_sin_iva = NULL WHERE id_externo = 'ESTIMADO'"
        )
        conn.execute("UPDATE licitaciones SET organo_contratacion = 'Ayuntamiento de Prueba'")
        conn.execute("UPDATE licitaciones SET fuente = 'ted' WHERE id_externo = 'TED'")
        conn.execute("UPDATE licitaciones SET estado = 'AGR' WHERE id_externo = 'AGREGADO'")
    _adjudicar("LIMPIO", _RIVAL, 900_000.0)
    for importe in (300_000.0, 310_000.0, 320_000.0):
        _adjudicar("PARCIALES", _RIVAL, importe)
    _adjudicar("SIN-DECIR-LOTE", _RIVAL, 90_000.0)
    _adjudicar("TED", _RIVAL, 1_000_000.0)
    _adjudicar("UNITARIO", _RIVAL, 40.0)
    _adjudicar("AGREGADO", _RIVAL, 500_000.0)


def _bajas_del_ranking() -> dict[str, float]:
    from db.repositories.bajas import filas_bajas_agregadas

    [fila] = filas_bajas_agregadas(
        group_by="organo",
        filtro_base="TRUE",
        min_contratos=1,
        cpv_prefix=None,
        ccaa=None,
        limit=10,
        fecha_desde=None,
        fecha_hasta=None,
        importe_min=None,
    )
    assert fila["contratos"] == 1
    return {"LIMPIO": float(fila["baja_media_pct"])}


def _bajas_de_competidores() -> dict[str, float]:
    from db.repositories.adjudicaciones import AdjudicacionRepository

    return {
        f["licitacion_id"]: round(100 * (1 - f["importe_adjudicado"] / f["presupuesto_efectivo"]))
        for f in AdjudicacionRepository().load_for_competitors()
        if f["presupuesto_efectivo"]
    }


def _bajas_de_la_ficha_del_organo() -> dict[str, float]:
    from db.repositories.adjudicaciones import AdjudicacionRepository
    from services.analytics.organo_detail import _adj_lookup_for

    filas = AdjudicacionRepository().mejor_adjudicacion_por_licitacion(
        "Ayuntamiento de Prueba", _TODOS
    )
    assert len(filas) == len(_TODOS)
    return {
        lic: round(a["baja_pct"])
        for lic, a in _adj_lookup_for(filas).items()
        if a["baja_pct"] is not None
    }


def _bajas_del_predecesor() -> dict[str, float]:
    from db.repositories.similares import candidatos_a_predecesor
    from services.similares import _a_candidato

    filas = candidatos_a_predecesor(
        id_externo="OTRO",
        organo_id=None,
        organo_contratacion="Ayuntamiento de Prueba",
        cpv4="7222",
        antes_de=None,
    )
    candidatos = [_a_candidato(f, 1.0, con_adjudicacion=True) for f in filas]
    assert {c.id_externo for c in candidatos} >= {"LIMPIO", "PARCIALES", "TED"}
    return {c.id_externo: c.baja_pct for c in candidatos if c.baja_pct is not None}


def _bajas_de_la_alerta() -> dict[str, float]:
    from db.database import connect
    from db.monitorizacion import adjudicaciones_ultimas_24h

    with connect() as conn:
        conn.execute(
            "UPDATE adjudicaciones SET fecha_adjudicacion = to_char(CURRENT_DATE, 'YYYY-MM-DD')"
        )
    return {
        str(f["licitacion_id"]): round(
            100 * (1 - float(str(f["importe_adjudicado"])) / float(str(f["importe_licitacion"])))
        )
        for f in adjudicaciones_ultimas_24h()
    }


@pytest.mark.parametrize(
    "bajas",
    [
        _bajas_del_ranking,
        _bajas_de_competidores,
        _bajas_de_la_ficha_del_organo,
        _bajas_del_predecesor,
        _bajas_de_la_alerta,
    ],
)
def test_solo_se_ensena_la_baja_de_una_puja_por_el_total(tmp_db: object, bajas: Any) -> None:
    """Un tercio del expediente contra el expediente entero daba una baja del 70 %."""
    _sembrar_pares_no_comparables()

    assert bajas() == {"LIMPIO": 10.0}


def _bajas_contra_mi() -> dict[str, float]:
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    persona = create_user(
        email="contra-mi@example.test",
        password_hash="test-hash",  # pragma: allowlist secret -- literal de test
        display_name="Contra mí",
    )
    equipo = int(OrganizationRepository().create_organization("Contra mí", persona)["id"])
    for lic in _TODOS:
        _ofertar(equipo, lic, 800_000.0)
    return {
        b.licitacion_id: round(100 * b.baja_ganadora)
        for b in _batallas(equipo)
        if b.baja_ganadora is not None
    }


def test_contra_mi_solo_ensena_la_baja_de_una_puja_por_el_total(tmp_db: object) -> None:
    _sembrar_pares_no_comparables()

    assert _bajas_contra_mi() == {"LIMPIO": 10}


# ── Las bajas que suman todo lo adjudicado antes de dividir ─────────────────


def _bajas_de_la_ficha() -> dict[str, float]:
    from services.ml.scoring import prediccion_baja

    datos = {lic: prediccion_baja(lic) for lic in _TODOS}
    return {lic: 100 * d["baja_real"] for lic, d in datos.items() if d}


def _bajas_de_los_mayores_contratos() -> dict[str, float]:
    from services.analytics.resumen import TopLicitacionesFilters, get_top_licitaciones

    items = get_top_licitaciones(TopLicitacionesFilters(n=50)).items
    assert {i.id_externo for i in items} == set(_TODOS)
    return {i.id_externo: i.baja_pct for i in items if i.baja_pct is not None}


def _bajas_de_la_relicitacion() -> dict[str, float]:
    from db.database import connect
    from services.analytics.forecast_svc import RetenderingFilters, get_retendering_forecast

    with connect() as conn:
        conn.execute("UPDATE licitaciones SET fecha_fin = to_char(CURRENT_DATE + 30, 'YYYY-MM-DD')")
    filtros = RetenderingFilters(solo_mantenimiento=False)
    entradas = get_retendering_forecast(filtros).forecast_entries
    assert {e.id_externo for e in entradas} == set(_TODOS)
    return {e.id_externo: e.baja_pct for e in entradas if e.baja_pct is not None}


def _bajas_del_investigador() -> dict[str, float]:
    from db.database import connect_read
    from db.sql_fragments import bajas_por_lote_sql

    with connect_read() as conn:
        filas = conn.execute(bajas_por_lote_sql()).fetchall()
    return {str(fila[0]): float(fila[5]) for fila in filas}


def _bajas_del_simulador() -> dict[str, float]:
    from db.repositories.pricing import PricingRepository

    return {
        f["licitacion_id"]: 100 * (1 - f["importe_adjudicado"] / f["importe_licitacion"])
        for f in PricingRepository().load_history()
    }


@pytest.mark.parametrize(
    "bajas",
    [
        _bajas_de_la_ficha,
        _bajas_de_los_mayores_contratos,
        _bajas_de_la_relicitacion,
        _bajas_del_investigador,
        _bajas_del_simulador,
    ],
)
def test_la_baja_del_contrato_entero_suma_sus_partes(tmp_db: object, bajas: Any) -> None:
    """Las tres partes suman 930.000 €; lo que no es una puja por el total no da baja."""
    _sembrar_pares_no_comparables()

    assert bajas() == {"LIMPIO": pytest.approx(10.0), "PARCIALES": pytest.approx(7.0)}


@pytest.mark.parametrize("dataset", ["pares_baja_agregada", "pares_baja_por_lote"])
def test_el_modelo_aprende_de_las_mismas_pujas_que_se_ensenan(tmp_db: object, dataset: str) -> None:
    """Salvo la de importe incompleto, que cuenta por lo que consta (ADR-049)."""
    from db.repositories.ml_dataset import MlDatasetRepository

    _sembrar_pares_no_comparables()

    filas = getattr(MlDatasetRepository(), dataset)()

    assert {f["id_externo"] for f in filas} == {"LIMPIO", "PARCIALES", "INCOMPLETO"}


def test_el_modelo_mide_contra_la_base_sin_iva_del_expediente(tmp_db: object) -> None:
    from db.database import connect
    from db.repositories.ml_dataset import MlDatasetRepository

    for lic in ("CON-BASE", "CON-IVA"):
        _expediente(lic)
        _adjudicar(lic, _RIVAL, 800_000.0)
    with connect() as conn:
        conn.execute("UPDATE licitaciones SET importe = 1210000")
        conn.execute(
            "UPDATE licitaciones SET importe_tipo = 'con_iva', importe_base_sin_iva = NULL "
            "WHERE id_externo = 'CON-IVA'"
        )

    repo = MlDatasetRepository()
    for [fila] in (repo.pares_baja_agregada(), repo.pares_baja_por_lote()):
        assert (fila["id_externo"], fila["presupuesto_efectivo"]) == ("CON-BASE", 1_000_000.0)


def test_el_ejemplo_del_asistente_aplica_la_misma_regla(tmp_db: object) -> None:
    from db.database import connect_read
    from tests.glosario import ejemplos_sql_del_glosario

    _sembrar_pares_no_comparables()
    [sql] = [s for s in ejemplos_sql_del_glosario() if "baja_media_pct" in s]

    with connect_read() as conn:
        n, baja = conn.execute(sql).fetchone()
    assert (n, float(baja)) == (1, 10.0)


def test_con_un_solo_lote_no_hace_falta_decir_cual(tmp_db: object) -> None:
    """La fuente omite el número cuando el expediente publica un lote: es ese."""
    _expediente("LOTE-UNICO", lotes={"1": 1_000_000.0})
    _adjudicar("LOTE-UNICO", _RIVAL, 900_000.0)

    assert _bajas_de_competidores() == {"LOTE-UNICO": 10}
    assert _bajas_del_investigador() == {"LOTE-UNICO": pytest.approx(10.0)}


def test_dos_miembros_de_una_ute_siguen_teniendo_su_baja(tmp_db: object) -> None:
    """El mismo importe repetido es un contrato, no dos mitades."""
    from services.ml.scoring import prediccion_baja

    _expediente("UTE")
    _adjudicar("UTE", _RIVAL, 900_000.0)
    _adjudicar("UTE", _OTRO, 900_000.0)

    assert _bajas_de_competidores() == {"UTE": 10.0}
    datos = prediccion_baja("UTE")
    assert datos is not None
    assert (datos["baja_real"], datos["importe_adjudicado"]) == (pytest.approx(0.1), 900_000.0)
