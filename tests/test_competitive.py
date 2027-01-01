"""Tests para services/competitive (renovaciones, bajas, mercado) y watchlist de empresas."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from db.database import connect, connect_read
from db.repositories.cuentas import CuentasRepository, SegmentoRepository
from db.repositories.mercado import concentracion_hhi, cuota_mercado
from db.sql_fragments import plegar_organo
from db.upsert import (
    Adjudicacion,
    Licitacion,
    Lote,
    replace_adjudicaciones_batch,
    replace_lotes,
    upsert_licitaciones,
)
from db.watchlist_empresas import WatchlistEmpresaEntry, add_entry, list_entries, remove_entry
from services.analytics.competitors import CompetitorFilters, get_competitors
from services.competitive.bajas import baja_de_referencia, bajas_agregadas
from services.competitive.mercado import (
    listar_adjudicaciones_empresa,
    metric_scope,
    perfil_empresa,
)
from services.competitive.renovaciones import (
    DIAS_CALIENTE,
    RIESGO_ALTO,
    cartera_en_juego,
    proximas_renovaciones,
    resumen_renovaciones,
    totales_renovaciones,
)
from services.entity_resolution import resolve_all_unlinked
from shared.dto import CompetitiveCompanyAwardsDTO, CompetitiveCompanyProfileDTO
from tests.usuarios import crear_organizacion, crear_usuario, crear_usuario_con_organizacion


def _date(days_from_now: int) -> str:
    return (datetime.now(UTC) + timedelta(days=days_from_now)).strftime("%Y-%m-%d")


def insert_contract(
    db: Any,
    lic_id: str,
    empresa: str,
    *,
    nif: str | None = None,
    importe: float = 100000.0,
    adjudicado: float = 80000.0,
    importe_lote: float | None = None,
    fecha_adjudicacion: str = "2025-06-01",
    cpv: str = "72000000",
    ccaa: str = "Madrid",
    organo: str = "Ministerio X",
    n_ofertas: int = 4,
    fuente: str = "placsp",
    **campos: Any,
) -> None:
    """Inserta licitación + adjudicación; con ``importe_lote``, la adjudicación es de ese lote."""
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=lic_id,
                titulo=f"Contrato {lic_id}",
                organo_contratacion=organo,
                importe=importe,
                cpv=cpv,
                ccaa=ccaa,
                fecha_publicacion="2025-05-01",
                fuente=fuente,
                **campos,
            )
        ]
    )
    lote_id = None
    if importe_lote is not None:
        lote = Lote(licitacion_id=lic_id, numero="1", importe=importe_lote, importe_tipo="sin_iva")
        lote_id = replace_lotes(lic_id, [lote])["1"]
    adj = Adjudicacion(
        licitacion_id=lic_id,
        nombre=empresa,
        nif=nif,
        importe_adjudicado=adjudicado,
        fecha_adjudicacion=fecha_adjudicacion,
        n_ofertas_recibidas=n_ofertas,
        ccaa=ccaa,
        lote_id=lote_id,
    )
    _total, _dropped, failed = replace_adjudicaciones_batch({lic_id: [adj]})
    assert failed == 0


def resolve(db: Any) -> Any:
    return resolve_all_unlinked()


def empresa_de(lic_id: str) -> int | None:
    """La empresa enlazada a la adjudicación de ``lic_id``, o ``None`` si aún no lo está."""
    with connect_read() as c:
        return c.execute(
            "SELECT empresa_id FROM adjudicaciones WHERE licitacion_id = %s", (lic_id,)
        ).fetchone()[0]


def test_market_aggregates_exclude_watched_company_awards_universe(db):
    """El namespace de observación NIF no duplica el corpus tecnológico."""
    observado = "watched_company_awards_observed"
    insert_contract(db, "TECH-ONE", "Tecnológica S.L.", importe=120.0, adjudicado=100.0)
    insert_contract(
        db, "WATCHED-ONE", "Empresa vigilada S.L.", adjudicado=900.0, analysis_universe=observado
    )
    resolve(db)

    scope = metric_scope()
    assert scope.denominator_records == 1
    assert scope.denominator_amount_eur == 100.0
    (primera,) = cuota_mercado()
    assert primera["empresa"] != "Empresa vigilada S.L."
    bajas, base = bajas_agregadas(min_contratos=1)
    assert bajas[0]["contratos"] == 1
    assert base == "mixta"

    watched = listar_adjudicaciones_empresa(empresa_de("WATCHED-ONE"), analysis_universe=observado)
    assert watched["total"] == 1
    assert watched["items"][0]["licitacion_id"] == "WATCHED-ONE"


# ── Renovaciones ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("fecha", "dias", "duracion", "restantes"),
    [
        pytest.param("fecha_fin", 60, {}, (55, 60), id="fecha-fin-explicita"),
        pytest.param(
            "fecha_inicio",
            -300,
            {"duracion_valor": 12.0, "duracion_unidad": "MON"},
            (60, 67),
            id="inicio-mas-meses",
        ),
        pytest.param(
            "fecha_adjudicacion",
            -335,
            {"duracion_valor": 1.0, "duracion_unidad": "ANN"},
            (25, 32),
            id="adjudicacion-mas-anios",
        ),
    ],
)
def test_renovacion_por_cada_via_a_la_fecha_de_fin(db, fecha, dias, duracion, restantes):
    insert_contract(db, "R-1", "Acme S.L.", **{fecha: _date(dias)}, **duracion)
    resolve(db)

    (fila,) = proximas_renovaciones(months_ahead=6)
    assert fila["licitacion_id"] == "R-1"
    assert restantes[0] <= fila["dias_restantes"] <= restantes[1]


def test_renovacion_fuera_de_ventana_no_aparece(db):
    insert_contract(db, "R-004", "Delta SA", fecha_fin=_date(400))  # > 6 meses
    insert_contract(db, "R-005", "Epsilon SL", fecha_fin=_date(-10))  # ya vencido
    resolve(db)

    assert proximas_renovaciones(months_ahead=6) == []


def test_renovaciones_cuenta_una_vez_el_contrato_que_tambien_publica_ted(db):
    """Ni el duplicado confirmado de PLACSP ni la re-publicación TED ``pending`` repiten.

    Un ``pending`` cuya canónica adjudica a otra empresa (otro lote) se queda.
    """
    fin = _date(60)
    insert_contract(db, "placsp:1:EXP-1", "Acme S.L.", nif="B12345674", fecha_fin=fin)
    insert_contract(db, "ted:1-2026", "Acme S.L.", nif="B12345674", fecha_fin=fin, fuente="ted")
    insert_contract(db, "ted:2-2026", "Beta S.L.", nif="B76543214", fecha_fin=fin, fuente="ted")
    insert_contract(db, "ted:3-2026", "Beta S.L.", nif="B76543214", fecha_fin=fin, fuente="ted")
    insert_contract(db, "ted:4-2026", "Gamma S.L.", nif="B11223344", fecha_fin=fin, fuente="ted")
    resolve(db)
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, confianza, "
            "status, detectado_en) VALUES ('ted:1-2026', 'placsp:1:EXP-1', 1.0, 'confirmed', %s), "
            "('ted:3-2026', 'ted:2-2026', 0.8, 'pending', %s), "
            "('ted:4-2026', 'ted:2-2026', 0.8, 'pending', %s)",
            (fin, fin, fin),
        )

    listado = proximas_renovaciones(months_ahead=6)
    assert sorted((f["licitacion_id"], f["fecha_fin_efectiva"]) for f in listado) == [
        ("placsp:1:EXP-1", fin),
        ("ted:2-2026", fin),
        ("ted:4-2026", fin),
    ]
    assert totales_renovaciones(months_ahead=6)["contratos_venciendo"] == 3
    resumen = resumen_renovaciones(months_ahead=6)
    assert [f["contratos_venciendo"] for f in resumen] == [1, 1, 1]


def test_renovaciones_filtro_por_empresa(db):
    insert_contract(db, "R-006", "Zeta Solutions", nif="B11111119", fecha_fin=_date(30))
    insert_contract(db, "R-007", "Omega Digital", nif="B22222228", fecha_fin=_date(30))
    resolve(db)

    insert_contract(db, "R-008", "Tercera SL", nif="B33333337", fecha_fin=_date(30))
    resolve(db)

    zeta, omega = empresa_de("R-006"), empresa_de("R-007")
    (fila,) = proximas_renovaciones(months_ahead=2, empresa_id=zeta)
    assert fila["empresa"] == "Zeta Solutions"
    # Una empresa que el maestro tiene partida en dos identidades.
    juntas = proximas_renovaciones(months_ahead=2, empresa_ids=[zeta, omega])
    assert {f["empresa"] for f in juntas} == {"Zeta Solutions", "Omega Digital"}


_POR_TECNOLOGIA = {"Sap SL": "SAP", "Sf SL": "SALESFORCE", "Erp SL": "ERP,SAP", "Ora SL": "ORACLE"}


@pytest.mark.parametrize(
    ("tecnologias", "empresas"),
    [
        (None, set(_POR_TECNOLOGIA)),
        ([], set(_POR_TECNOLOGIA)),
        (["SAP"], {"Sap SL", "Erp SL"}),
        (["SAP", "SALESFORCE"], {"Sap SL", "Sf SL", "Erp SL"}),
    ],
    ids=["sin-filtro", "lista-vacia", "una-tambien-en-el-csv", "varias"],
)
def test_renovaciones_filtro_por_tecnologia(db, tecnologias, empresas):
    """``tecnologia`` guarda un CSV: «ERP,SAP» también es SAP, en las tres consultas."""
    for i, (empresa, tecnologia) in enumerate(_POR_TECNOLOGIA.items()):
        insert_contract(db, f"R-T{i}", empresa, fecha_fin=_date(30), tecnologia=tecnologia)
    resolve(db)

    listado = proximas_renovaciones(months_ahead=3, tecnologias=tecnologias)
    assert sorted(f["empresa"] for f in listado) == sorted(empresas)
    resumen = resumen_renovaciones(months_ahead=3, tecnologias=tecnologias)
    assert {f["empresa"]: f["contratos_venciendo"] for f in resumen} == dict.fromkeys(empresas, 1)
    totales = totales_renovaciones(months_ahead=3, tecnologias=tecnologias)
    assert totales["contratos_venciendo"] == len(empresas)


def test_resumen_renovaciones_agrega_por_empresa(db):
    nif = "B33333337"
    insert_contract(db, "R-008", "Acme S.L.", nif=nif, fecha_fin=_date(30), adjudicado=50000)
    insert_contract(db, "R-009", "ACME SL", nif=nif, fecha_fin=_date(60), adjudicado=70000)
    resolve(db)

    (fila,) = resumen_renovaciones(months_ahead=6)  # mismo NIF → misma empresa canónica
    assert fila["contratos_venciendo"] == 2
    assert fila["importe_en_juego"] == 120000


def test_totales_renovaciones_dataset_vacio(db):
    totales = totales_renovaciones(months_ahead=6)
    assert totales["contratos_venciendo"] == 0
    assert totales["importe_en_juego"] == 0


def test_totales_renovaciones_incluye_kpis_de_riesgo(db):
    """Los KPIs del panel se calculan en servidor sobre el dataset completo (ADR-014)."""
    alto, bajo = RIESGO_ALTO + 0.1, RIESGO_ALTO - 0.3
    for lic_id, empresa, nif, dias, adjudicado, riesgo in (
        ("R-K1", "Alpha SL", "B10000008", 10, 50000, alto),  # vence pronto: «caliente»
        ("R-K2", "Beta SL", "B10000016", 120, 30000, alto),  # lejos: solo alto riesgo
        ("R-K3", "Gamma SL", "B10000024", 15, 20000, bajo),  # a ninguno de los dos
    ):
        insert_contract(db, lic_id, empresa, nif=nif, fecha_fin=_date(dias), adjudicado=adjudicado)
        resolve(db)
        with connect() as c:
            c.execute(
                "INSERT INTO predicciones_retencion "
                "(licitacion_id, empresa_id, prob_retencion, riesgo_cambio) "
                "VALUES (%s, %s, %s, %s)",
                (lic_id, empresa_de(lic_id), 1.0 - riesgo, riesgo),
            )

    totales = totales_renovaciones(months_ahead=6)
    assert totales["contratos_venciendo"] == 3
    assert totales["importe_en_juego"] == 100000
    assert totales["importe_alto_riesgo"] == 80000
    assert totales["calientes"] == 1
    assert DIAS_CALIENTE == 30
    # La pantalla rotula y colorea con el mismo corte que contó.
    servidos = cartera_en_juego(months=6).totales
    assert (servidos.importe_alto_riesgo, servidos.riesgo_alto) == (80000, RIESGO_ALTO)


# ── Bajas ────────────────────────────────────────────────────────────────────


def test_bajas_agregadas_por_empresa(db):
    for i in range(3):
        insert_contract(db, f"B-{i}", "Lowball SL", nif="B44444446")
    resolve(db)

    (fila,), base = bajas_agregadas(group_by="empresa", min_contratos=3)
    assert fila["baja_media_pct"] == 20.0
    assert fila["contratos"] == 3
    # `mixta` es el default honesto mientras el histórico siga en `desconocido`.
    assert base == "mixta"


def test_bajas_descarta_outliers_e_invalidos(db):
    insert_contract(db, "B-10", "Weird SL", importe=100000, adjudicado=200000)  # adj > 1.5x
    insert_contract(db, "B-11", "Weird SL", importe=0, adjudicado=50000)  # sin presupuesto
    resolve(db)

    assert bajas_agregadas(group_by="empresa", min_contratos=1) == ([], "mixta")


def test_baja_de_referencia_por_organo(db):
    insert_contract(db, "B-20", "Empresa A", organo="Ayto Madrid", adjudicado=90000)
    insert_contract(db, "B-21", "Empresa B", organo="Ayto Madrid", adjudicado=70000)
    insert_contract(db, "B-22", "Empresa C", organo="Otro Organo", adjudicado=50000)
    resolve(db)

    ref = baja_de_referencia(organo="Ayto Madrid")
    assert ref["contratos"] == 2
    assert ref["baja_media_pct"] == 20.0  # (10 + 30) / 2


def test_bajas_group_by_invalido(db):
    with pytest.raises(ValueError):
        bajas_agregadas(group_by="'; DROP TABLE--")


def test_las_bajas_usan_el_presupuesto_del_lote_no_el_del_expediente(db):
    """25 % contra los 20.000 del lote; contra los 100.000 del expediente saldría 85 %."""
    insert_contract(db, "LB-01", "Lotera SL", importe_lote=20_000, adjudicado=15_000)
    resolve(db)

    (fila,), base = bajas_agregadas(group_by="empresa", min_contratos=1)
    assert fila["baja_media_pct"] == 25.0
    assert base == "mixta"
    ref = baja_de_referencia()
    assert ref["contratos"] == 1
    assert ref["baja_media_pct"] == 25.0


# ── Mercado: cuota, HHI, listado y perfil ────────────────────────────────────


def test_cuota_mercado_suma_100(db):
    insert_contract(db, "M-01", "Big Corp", nif="B55555551", adjudicado=750000)
    insert_contract(db, "M-02", "Small SL", nif="B66666660", adjudicado=250000)
    resolve(db)

    items = cuota_mercado()
    assert [(i["empresa"], i["cuota_pct"]) for i in items] == [("Big Corp", 75.0), ("Small SL", 25)]


def test_hhi_monopolio_es_10000(db):
    for i in range(5):
        insert_contract(db, f"M-1{i}", "Monopolist SA", nif="B77777779", cpv="48000000")
    resolve(db)

    (segmento,) = concentracion_hhi(segment_by="cpv", min_contratos=5)
    assert segmento["segmento"] == "48"
    assert segmento["hhi"] == 10000


def test_listar_adjudicaciones_empresa_filtra_ordena_y_pagina(db):
    for sufijo, importe, organo, tecnologia in (
        ("A", 10000, "Cámara de Comercio de Álava", None),
        ("B", 30000, "Ministerio X", "ERP,SAP"),
        ("C", 20000, "Ministerio X", "SALESFORCE"),
    ):
        insert_contract(
            db,
            f"M-LIST-{sufijo}",
            "Listado Profile SL",
            nif="B12340022",
            adjudicado=importe,
            organo=organo,
            tecnologia=tecnologia,
            fecha_adjudicacion=_date(-10),
        )
    resolve(db)
    empresa_id = empresa_de("M-LIST-A")

    def _ids(**filtros: Any) -> tuple[int, list[str]]:
        page = listar_adjudicaciones_empresa(empresa_id, **filtros)
        return page["total"], [item["licitacion_id"] for item in page["items"]]

    assert _ids(sort="importe_desc", limit=2) == (3, ["M-LIST-B", "M-LIST-C"])
    assert _ids(q="M-LIST-A") == (1, ["M-LIST-A"])
    # Sin tildes ni mayúsculas, como en el resto de búsquedas (``fold_expr``).
    assert _ids(q="camara de comercio de alava") == (1, ["M-LIST-A"])
    assert _ids(organo="CAMARA") == (1, ["M-LIST-A"])
    # La tecnología se busca dentro del CSV.
    assert _ids(tecnologias=["SAP"]) == (1, ["M-LIST-B"])


def test_listar_adjudicaciones_empresa_mide_la_baja_contra_el_lote(db):
    """La baja de cada fila se mide contra el lote, y el par imposible sale sin baja.

    Contra el expediente, 87.095 € en un lote de 100 € pasaba por una baja del 29,5 %.
    """
    for lic_id, expediente, lote, adjudicado in (
        ("LB-LIST-1", 123_504, 100, 87_095),
        ("LB-LIST-2", 100_000, 20_000, 15_000),
    ):
        insert_contract(
            db,
            lic_id,
            "Lotera Listado SL",
            nif="B12340048",
            importe=expediente,
            importe_lote=lote,
            adjudicado=adjudicado,
        )
    resolve(db)

    page = listar_adjudicaciones_empresa(empresa_de("LB-LIST-1"))
    # Por el DTO de la ruta: un campo que le falte, FastAPI lo descartaría.
    filas = {i.licitacion_id: i for i in CompetitiveCompanyAwardsDTO.model_validate(page).items}
    imposible, normal = filas["LB-LIST-1"], filas["LB-LIST-2"]
    assert imposible.baja_pct is None
    assert (imposible.presupuesto_licitacion, imposible.presupuesto_comparable) == (123_504, 100)
    assert normal.baja_pct == pytest.approx(25.0)
    assert (normal.presupuesto_licitacion, normal.presupuesto_comparable) == (100_000, 20_000)


def test_perfil_empresa_desglosa_por_ccaa_anio_y_cpv(db):
    for lic_id, ccaa, cpv, fecha in (
        ("P-1", "Madrid", "72000000", "2023-04-01"),
        ("P-2", "Madrid", "72000000", "2024-07-01"),
        ("P-3", "Cataluña", "48000000", "2024-07-02"),
        ("P-4", "Galicia", "48000000", "2024-07-03"),
    ):
        insert_contract(
            db, lic_id, "Solo SL", nif="B99999997", ccaa=ccaa, cpv=cpv, fecha_adjudicacion=fecha
        )
    resolve(db)

    perfil = perfil_empresa(empresa_de("P-1"))
    assert perfil["totales"]["contratos"] == 4
    assert {r["ccaa"]: r["contratos"] for r in perfil["por_ccaa"]} == {
        "Madrid": 2,
        "Cataluña": 1,
        "Galicia": 1,
    }
    assert [(r["anio"], r["contratos"]) for r in perfil["por_anio"]] == [(2023, 1), (2024, 3)]
    assert len(perfil["por_cpv"]) == 2
    recientes = [c["licitacion_id"] for c in perfil["contratos_recientes"]]
    assert recientes == ["P-4", "P-3", "P-2", "P-1"]
    assert perfil["participaciones_ute"] == []


def test_una_fecha_futura_no_es_lo_ultimo_que_ha_ganado(db):
    """Un anuncio de 2033 salía como el «Último» de la empresa y el primero de su lista."""
    for lic_id, fecha in (("F-1", "2024-07-01"), ("F-2", "2033-03-21"), ("F-3", "2024-07-02")):
        insert_contract(db, lic_id, "Solo SL", nif="B99999997", fecha_adjudicacion=fecha)
    resolve(db)

    perfil = perfil_empresa(empresa_de("F-1"))
    # Cuenta como contrato, sin fecha.
    assert perfil["totales"]["contratos"] == 3
    assert [
        (c["licitacion_id"], c["fecha_adjudicacion"], bool(c["titulo"]))
        for c in perfil["contratos_recientes"]
    ] == [("F-3", "2024-07-02", True), ("F-1", "2024-07-01", True), ("F-2", None, True)]
    assert [r["anio"] for r in perfil["por_anio"]] == [2024]
    for resumen in (perfil["totales"], perfil["actividad_historica"]):
        assert resumen["ultima_adjudicacion"] == "2024-07-02"

    lista = listar_adjudicaciones_empresa(empresa_de("F-1"), sort="fecha_desc")
    assert [item["licitacion_id"] for item in lista["items"]] == ["F-3", "F-1", "F-2"]


def test_los_doce_ultimos_llevan_titulo_y_las_paginas_no_repiten(db):
    """El SQL pone título a los doce que Python enseña: han de elegir los mismos."""
    insert_contract(db, "P-00", "Solo SL", nif="B99999997", fecha_adjudicacion="2033-03-21")
    for n in range(1, 15):
        insert_contract(
            db, f"P-{n:02d}", "Solo SL", nif="B99999997", fecha_adjudicacion="2024-07-01"
        )
    resolve(db)
    empresa = empresa_de("P-01")

    recientes = perfil_empresa(empresa)["contratos_recientes"]
    assert [c["licitacion_id"] for c in recientes] == [f"P-{n:02d}" for n in range(14, 2, -1)]
    assert all(c["titulo"] for c in recientes)

    paginas = [
        listar_adjudicaciones_empresa(empresa, sort="fecha_desc", limit=5, offset=offset)["items"]
        for offset in (0, 5, 10)
    ]
    ids = [item["licitacion_id"] for pagina in paginas for item in pagina]
    assert ids == [f"P-{n:02d}" for n in range(14, 0, -1)] + ["P-00"]


def test_una_empresa_con_solo_una_fecha_futura_no_dice_desde_cuando(db):
    """La ficha escribía «1 contrato desde 2033»."""
    insert_contract(db, "S-1", "Solo SL", nif="B99999997", fecha_adjudicacion="2033-03-21")
    resolve(db)
    historia = perfil_empresa(empresa_de("S-1"))["actividad_historica"]
    assert (historia["contratos"], historia["primera_adjudicacion"]) == (1, None)


def test_el_ranking_y_el_perfil_cuentan_los_mismos_contratos(db):
    """El resumen de una empresa decía 69 contratos y su análisis, 41."""
    catalana: dict[str, Any] = {"analysis_universe": "pscp_observed", "ccaa": "Cataluña"}
    menor = "placsp_menores:1:2026/1"
    for lic_id, campos in (
        ("U-PLACSP", {}),
        ("U-PSCP-TEC", {**catalana, "tecnologia": "SAP"}),
        ("U-PSCP-CPV", {**catalana, "inclusion_reason": "cpv_ti_universe"}),
        # Ni lo que no es tecnología ni los contratos menores, con cualquiera de sus formas.
        ("U-PSCP-OTRO", catalana),
        ("U-PSCP-LISTA", {**catalana, "tecnologia": "SAP", "estado": "AGR"}),
        (menor, {"tecnologia": "SAP"}),
    ):
        insert_contract(db, lic_id, "Ancha SL", nif="B99999997", **campos)
    resolve(db)

    perfil = perfil_empresa(empresa_de("U-PLACSP"))
    assert {c["licitacion_id"] for c in perfil["contratos_recientes"]} == {
        *("U-PLACSP", "U-PSCP-TEC", "U-PSCP-CPV"),
    }
    (fila,) = get_competitors(CompetitorFilters()).competitors
    assert fila.count == perfil["totales"]["contratos"] == 3
    assert perfil["posicion_mercado"]["cuota_pct"] == 100.0


def test_perfil_empresa_con_un_anio_imposible_responde_sin_esa_fecha(db):
    """PLACSP publicó una adjudicación con año «0025»: el contrato cuenta, su fecha no."""
    insert_contract(db, "I-1", "Prórroga SL", nif="B12121224", fecha_adjudicacion="0025-07-18")
    insert_contract(db, "I-2", "Prórroga SL", nif="B12121224", fecha_adjudicacion="2024-07-01")
    resolve(db)

    perfil = perfil_empresa(empresa_de("I-1"))
    perfil.pop("_exists")
    dto = CompetitiveCompanyProfileDTO.model_validate(perfil)  # lo que valida la ruta

    assert [(a.anio, a.contratos) for a in dto.por_anio] == [(2024, 1)]
    assert dto.totales.contratos == dto.actividad_historica.contratos == 2
    assert dto.totales.primera_adjudicacion == "2024-07-01"
    assert dto.actividad_historica.primera_adjudicacion == "2024-07-01"


def test_perfil_empresa_dossier_filtrado_y_posicion(db):
    alpha: dict[str, Any] = {"nif": "B12340006", "organo": "Ministerio A"}
    insert_contract(
        db, "D-PREV", "Dossier Alpha SL", **alpha, adjudicado=1e5, fecha_adjudicacion=_date(-500)
    )
    insert_contract(
        db, "D-1", "Dossier Alpha SL", **alpha, adjudicado=1e5, fecha_adjudicacion=_date(-60)
    )
    insert_contract(
        db,
        "D-2",
        "Dossier Alpha SL",
        **alpha | {"organo": "Xunta de Galicia"},
        ccaa="Galicia",
        adjudicado=2e5,
        fecha_adjudicacion=_date(-30),
    )
    insert_contract(
        db,
        "D-RIVAL",
        "Dossier Beta SA",
        nif="B12340014",
        adjudicado=4e5,
        fecha_adjudicacion=_date(-20),
    )
    resolve(db)

    profile = perfil_empresa(
        empresa_de("D-1"),
        fecha_desde=date.today() - timedelta(days=364),
        fecha_hasta=date.today(),
    )

    assert profile.pop("_exists") is True
    assert profile["actividad_historica"]["contratos"] == 3
    assert profile["actividad_historica"]["importe_total"] == 400000
    assert profile["totales"]["contratos"] == 2
    assert profile["totales"]["importe_total"] == 300000
    assert profile["totales"]["importe_mediano"] == 150000
    assert profile["totales"]["cobertura_ofertas_pct"] == 100
    assert profile["posicion_mercado"]["rank"] == 2
    assert profile["posicion_mercado"]["empresas"] == 2
    assert profile["por_ccaa"][0]["label"] == "Galicia"
    assert any(item["kind"] == "territory" for item in profile["movimientos"])
    # Año a año van los dos recuentos: el del tramo y el de siempre.
    for clave, contratos, importe in (("por_anio", 2, 300000), ("evolucion_anual", 3, 400000)):
        assert sum(anio["contratos"] for anio in profile[clave]) == contratos
        assert sum(anio["importe"] for anio in profile[clave]) == importe
    CompetitiveCompanyProfileDTO.model_validate(
        {key: value for key, value in profile.items() if not key.startswith("_")}
    )


def test_perfil_empresa_incluye_participaciones_ute_sin_duplicar_totales(db):
    """Lo de la UTE no entra en los totales del miembro (cuenta en la empresa UTE), pero se ve."""
    insert_contract(
        db, "UTE-01", "UTE Empresa Alfa - Empresa Beta", importe=200_000, adjudicado=180_000
    )
    insert_contract(db, "SOLO-01", "Empresa Alfa", adjudicado=90_000)
    resolve(db)

    perfil = perfil_empresa(empresa_de("SOLO-01"))
    assert perfil["totales"]["contratos"] == 1
    assert perfil["totales"]["importe_total"] == pytest.approx(90_000.0)

    (participacion,) = perfil["participaciones_ute"]
    assert participacion["contratos"] == 1
    assert participacion["importe_total"] == pytest.approx(180_000.0)
    assert any("BETA" in m.upper() for m in participacion["otros_miembros"])
    # «Otros» miembros: la propia empresa del dossier no se lista a sí misma.
    assert not any("ALFA" in m.upper() for m in participacion["otros_miembros"])


# ── Watchlist de empresas y segmento ─────────────────────────────────────────


def test_watchlist_crud(db):
    """La organización y el dueño son condición necesaria tanto para listar como para borrar."""
    insert_contract(db, "W-01", "Watched SL", nif="B99999997")
    resolve(db)
    empresa_id = empresa_de("W-01")
    dueno, equipo = crear_usuario_con_organizacion("competidores-equipo@example.test")
    otro_equipo = crear_organizacion("competidores-otro-equipo")
    otro_usuario = crear_usuario("competidores-otro-usuario@example.test")
    entry = WatchlistEmpresaEntry(
        user_id=dueno,
        empresa_id=empresa_id,
        organization_id=equipo,
        email="a@b.com",
        # Compartida: la ve el equipo, y aun así solo la borra su dueño.
        visibility="organization",
    )

    assert add_entry(entry) is not None
    assert add_entry(entry) is None  # duplicado → no-op
    assert [e["nombre_canonico"] for e in list_entries(dueno, equipo)] == ["Watched SL"]

    # La entrada no se ve ni se borra desde otra organización.
    assert list_entries(dueno, otro_equipo) == []
    assert remove_entry(dueno, empresa_id, otro_equipo) is False
    assert len(list_entries(dueno, equipo)) == 1

    # Ni desde la propia organización si el que borra no es el dueño.
    assert remove_entry(otro_usuario, empresa_id, equipo) is False
    assert len(list_entries(dueno, equipo)) == 1

    assert remove_entry(dueno, empresa_id, equipo) is True
    assert remove_entry(dueno, empresa_id, equipo) is False
    assert list_entries(dueno, equipo) == []


def test_reingesta_conserva_el_enlace_con_la_empresa(db):
    """El reemplazo borra e inserta la fila: sin conservar ``empresa_id`` la dejaba sin enlazar."""
    insert_contract(db, "W-01", "Watched SL", nif="B99999997")
    resolve(db)
    empresa_id = empresa_de("W-01")
    assert empresa_id is not None

    insert_contract(db, "W-01", "Watched SL", nif="B99999997")

    assert empresa_de("W-01") == empresa_id


def test_segmento_cruza_cuenta_objetivo_y_oportunidad_abierta(db):
    """La consulta inversa del segmento, contra Postgres de verdad."""
    por_cuenta = crear_organizacion("segmento-cuenta")
    por_oportunidad = crear_organizacion("segmento-oportunidad")
    CuentasRepository().follow(
        organization_id=por_cuenta, organo_nombre="Ayuntamiento de Segmento", user_id=None
    )
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, cpv, fecha_extraccion) "
            "VALUES ('SEG-01', 'Soporte SAP', '72260000', '2026-09-01')"
        )
        c.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, status, created_at, "
            " updated_at) VALUES (%s, 'SEG-01', 'identified', '2026-09-01', '2026-09-01')",
            (por_oportunidad,),
        )

    segmento = SegmentoRepository()
    organo = plegar_organo("Ayuntamiento de Segmento")

    ambos = dict(segmento.organizaciones_en_segmento(organo_norm=organo, cpv="72261000"))
    assert ambos[por_cuenta]["motivo"] == "cuenta"
    assert ambos[por_oportunidad] == {"motivo": "oportunidad_abierta", "referencia": "Soporte SAP"}

    # Con un criterio a None, Postgres no sabe el tipo del parámetro si falta el cast.
    solo_cpv = segmento.organizaciones_en_segmento(organo_norm=None, cpv="72261000")
    assert [org for org, _ in solo_cpv] == [por_oportunidad]
    solo_organo = segmento.organizaciones_en_segmento(organo_norm=organo, cpv=None)
    assert [org for org, _ in solo_organo] == [por_cuenta]
