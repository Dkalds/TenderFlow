"""Ranking de órganos y su ficha: ``services.analytics.organos`` y ``organo_detail``."""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
from services.analytics.organo_detail import OrganoDetailFilters, get_organo_detail
from services.analytics.organos import OrganosFilters, get_organos
from tests.analitica_comun import dia, iso, sembrar, sembrar_adjudicaciones

_ORGANO_CON_TILDES = "Gerencia de Informática de la Seguridad Social"


@pytest.fixture()
def tres_licitaciones(tmp_db) -> None:
    """Dos licitaciones adjudicadas de ORG A y una publicada de ORG B."""
    org_a = {"organo_contratacion": "ORG A", "ccaa": "Madrid", "estado": "ADJ"}
    sembrar(
        {
            **org_a,
            "id_externo": "L1",
            "titulo": "Proyecto Centinela",
            "importe": 1_000_000.0,
            "url": "https://example.org/L1",
        },
        {**org_a, "id_externo": "L2", "titulo": "Mantenimiento ERP", "importe": 500_000.0},
        {
            "id_externo": "L3",
            "organo_contratacion": "ORG B",
            "importe": 200_000.0,
            "estado": "PUB",
            "ccaa": "Cataluña",
        },
        fecha_publicacion="2025-01-01",
        tipo_contrato="2",
    )


@pytest.mark.usefixtures("tres_licitaciones")
def test_ranking_y_totales():
    result = get_organos(OrganosFilters())

    assert result.total_organos == 2
    assert [o.organo_contratacion for o in result.organos] == ["ORG A", "ORG B"]
    primero = result.organos[0]
    assert primero.count == 2
    assert round(primero.pct) == 67
    assert primero.importe == 1_500_000.0
    assert primero.ccaa == "Madrid"


@pytest.mark.usefixtures("tres_licitaciones")
def test_los_totales_miden_el_ambito_y_no_el_top_devuelto():
    result = get_organos(OrganosFilters(limit=1))

    assert [o.organo_contratacion for o in result.organos] == ["ORG A"]
    assert result.importe_total == 1_700_000.0
    assert result.concentracion_top10 == 100.0


def test_ranking_sin_licitaciones(tmp_db):
    result = get_organos(OrganosFilters())
    assert result.total_organos == 0
    assert result.organos == []


@pytest.mark.usefixtures("tres_licitaciones")
@pytest.mark.parametrize(
    ("filtros", "organo"),
    [
        pytest.param({"q": "gerencia de informatica"}, _ORGANO_CON_TILDES, id="q_sin_tildes"),
        pytest.param({"q": "INFORMÁTICA"}, _ORGANO_CON_TILDES, id="q_mayusculas"),
        # Sin `q`, el top 1 sería ORG A: se busca antes de limitar.
        pytest.param(
            {"q": "seguridad social", "limit": 1}, _ORGANO_CON_TILDES, id="q_antes_del_limite"
        ),
        pytest.param({"q": "centinela"}, "ORG A", id="q_por_titulo"),
        pytest.param({"organo_q": "gerencia de informatica"}, _ORGANO_CON_TILDES, id="organo_q"),
    ],
)
def test_busquedas_del_ranking(filtros, organo):
    sembrar(
        {
            "id_externo": "L4",
            "organo_contratacion": _ORGANO_CON_TILDES,
            "importe": 50_000.0,
            "estado": "PUB",
            "fecha_publicacion": "2025-03-01",
        }
    )
    encontrados = get_organos(OrganosFilters(**filtros)).organos
    assert [o.organo_contratacion for o in encontrados] == [organo]


# Sin filtros, estas consultas recorren ~713k filas: un `COUNT(DISTINCT)`, un
# `mode() WITHIN GROUP` o dos pasadas las mandan a ordenar en disco hasta el
# `statement_timeout`. Este test fija la forma; los siguientes, el resultado.
@pytest.mark.parametrize(
    ("metodo", "extra", "apariciones"),
    [
        ("organos_totales", {}, {"COUNT(DISTINCT": 0, "GROUP BY 1": 1}),
        (
            "organos_ranking",
            {"limit": 50},
            {"WITHIN GROUP": 0, "DISTINCT ON (clave)": 1, "ORDER BY clave, n DESC, ccaa": 1},
        ),
        ("organos_treemap", {"top_organos": 30}, {"FROM licitaciones": 1}),
    ],
    ids=["totales", "ranking", "treemap"],
)
def test_las_consultas_de_organos_agregan_por_hash(metodo, extra, apariciones):
    conexion = MagicMock()
    conexion.__enter__.return_value = conexion
    conexion.execute.return_value = MagicMock(description=(), fetchone=lambda: None, fetchall=list)
    with patch("db.repositories.aggregates.organos.connect_read", return_value=conexion):
        getattr(AggregateRepository(), metodo)(LicitacionesFilters(), q_folded=None, **extra)

    conexion.execute.assert_called_once()
    sql = conexion.execute.call_args.args[0]
    assert {fragmento: sql.count(fragmento) for fragmento in apariciones} == apariciones


def _sembrar_por_organo(*filas: tuple[str, str, str | None, str | None, float | None]) -> None:
    """Filas ``(id, órgano, ccaa, tipo de contrato, importe)``."""
    campos = ("id_externo", "organo_contratacion", "ccaa", "tipo_contrato", "importe")
    sembrar(
        *(dict(zip(campos, fila, strict=True)) for fila in filas),
        estado="PUB",
        fecha_publicacion="2025-01-01",
    )


def test_la_ccaa_modal_desempata_por_orden_alfabetico(tmp_db):
    """La más frecuente gana, el empate va a la primera alfabética y NULL no cuenta."""
    _sembrar_por_organo(
        ("M1", "ORG MAYORIA", "Madrid", "2", 1000.0),
        ("M2", "ORG MAYORIA", "Cataluña", "2", 1000.0),
        ("M3", "ORG MAYORIA", "Cataluña", "2", 1000.0),
        ("E1", "ORG EMPATE", "Madrid", "2", 1000.0),
        ("E2", "ORG EMPATE", "Cataluña", "2", 1000.0),
        ("E3", "ORG EMPATE", None, "2", 1000.0),
        ("N1", "ORG SIN CCAA", None, "2", 1000.0),
    )

    result = get_organos(OrganosFilters())

    # La fila sin CCAA no cuenta para la moda, pero sí para el órgano.
    assert {o.organo_contratacion: (o.ccaa, o.count) for o in result.organos} == {
        "ORG MAYORIA": ("Cataluña", 3),
        "ORG EMPATE": ("Cataluña", 3),
        "ORG SIN CCAA": (None, 1),
    }


def _treemap(top_organos: int) -> dict[tuple[str, str], float]:
    filas = AggregateRepository().organos_treemap(
        LicitacionesFilters(), q_folded=None, top_organos=top_organos
    )
    return {(f["organo"], f["tipo_contrato"]): f["importe"] for f in filas}


def test_el_treemap_desglosa_por_tipo_solo_los_organos_mayores(tmp_db):
    """Sin tipo, sin importe o con suma cero no entra; el órgano menor tampoco."""
    _sembrar_por_organo(
        ("T1", "ORG A", "Madrid", "2", 100.0),
        ("T2", "ORG A", "Madrid", "2", 50.0),
        ("T3", "ORG A", "Madrid", "1", None),
        ("T4", "ORG A", "Madrid", None, 70.0),
        ("T5", "ORG B", "Madrid", "3", 0.0),
        ("T6", "ORG B", "Madrid", "2", 10.0),
        ("T7", "ORG C", "Madrid", "2", 5.0),
    )
    assert _treemap(top_organos=2) == {("ORG A", "2"): 150.0, ("ORG B", "2"): 10.0}


def test_el_treemap_desempata_por_nombre(tmp_db):
    _sembrar_por_organo(
        ("D1", "ORG Y", "Madrid", "2", 1000.0), ("D2", "ORG X", "Madrid", "2", 1000.0)
    )
    assert _treemap(top_organos=1) == {("ORG X", "2"): 1000.0}


@pytest.mark.usefixtures("tres_licitaciones")
def test_detalle_de_un_organo():
    sembrar_adjudicaciones(
        {
            "licitacion_id": "L1",
            "nombre": "EMPRESA UNO",
            "importe_adjudicado": 900_000.0,
            "fecha_adjudicacion": "2025-01-11",
        },
        {
            "licitacion_id": "L2",
            "nombre": "EMPRESA DOS",
            "importe_adjudicado": 450_000.0,
            "fecha_adjudicacion": "2025-01-21",
        },
    )

    result = get_organo_detail("ORG A", OrganoDetailFilters())

    assert result.kpis.total_licitaciones == 2
    assert result.kpis.importe_total == 1_500_000.0
    assert result.kpis.pct_adjudicado == 100.0
    assert result.kpis.lead_time_medio == 15.0  # mediana de 10 y 20 días
    assert result.kpis.top_adjudicatario in {"EMPRESA UNO", "EMPRESA DOS"}

    l1 = next(s for s in result.top_scored if s.id_externo == "L1")
    assert l1.estado_desc == "Adjudicada"
    assert l1.url == "https://example.org/L1"
    assert l1.empresa == "EMPRESA UNO"
    assert l1.tipo_contrato_desc == "Servicios"
    assert l1.tipo_proyecto is not None
    assert l1.baja_pct == pytest.approx(10.0)
    assert l1.fecha_adjudicacion == "11/01/2025"

    # Puntúa con el motor del Radar, no con uno propio.
    assert {s.banda for s in result.top_scored} <= {"Caliente", "Atractiva", "Tibia", "Descarte"}
    assert all(0 <= s.score <= 100 for s in result.top_scored)


@pytest.mark.usefixtures("tres_licitaciones")
def test_detalle_de_un_organo_desconocido():
    result = get_organo_detail("ORG INEXISTENTE", OrganoDetailFilters())
    assert result.kpis.total_licitaciones == 0
    assert result.top_scored == []


def test_la_ficha_no_puntua_la_competencia_de_un_negociado_sin_publicidad(tmp_db):
    """Como el Radar: de uno sin anuncio no se sabe cuántas ofertas esperar."""
    historicos = [f"H{i}" for i in range(3)]
    sembrar(
        *({"id_externo": h, "organo_contratacion": "ORG B", "estado": "ADJ"} for h in historicos),
        *(
            {
                "id_externo": f"P{procedimiento}",
                "organo_contratacion": "ORG A",
                "estado": "PUB",
                "fecha_limite": iso(20),
                "procedimiento": procedimiento,
            }
            for procedimiento in ("1", "3")
        ),
        cpv="72267000",
        importe=100_000.0,
        fecha_publicacion=dia(-5),
    )
    sembrar_adjudicaciones(
        *(
            {
                "licitacion_id": h,
                "nombre": "EMPRESA UNO",
                "fecha_adjudicacion": dia(-5),
                "n_ofertas_recibidas": 1,
            }
            for h in historicos
        )
    )
    detalle = get_organo_detail("ORG A", OrganoDetailFilters())
    puntos = {s.id_externo: s.score for s in detalle.top_scored}

    assert puntos["P1"] > puntos["P3"]


@pytest.fixture()
def dos_tecnologias(tmp_db) -> None:
    """ORG A con una licitación SAP adjudicada y otra no SAP abierta, cada una con su empresa."""
    sembrar(
        {
            "id_externo": "T1",
            "importe": 1_000_000.0,
            "estado": "ADJ",
            "fecha_publicacion": "2025-01-01",
            "tecnologia": "SAP",
        },
        {
            "id_externo": "T2",
            "importe": 40_000.0,
            "estado": "PUB",
            "fecha_publicacion": "2025-01-02",
            "tecnologia": "OTRO",
        },
        organo_contratacion="ORG A",
    )
    sembrar_adjudicaciones(
        {
            "licitacion_id": "T1",
            "nombre": "CONSULTORA SAP",
            "importe_adjudicado": 900_000.0,
            "fecha_adjudicacion": "2025-01-11",
        },
        {
            "licitacion_id": "T2",
            "nombre": "JARDINERIA SL",
            "importe_adjudicado": 38_000.0,
            "fecha_adjudicacion": "2025-01-12",
        },
    )


@pytest.mark.usefixtures("dos_tecnologias")
@pytest.mark.parametrize(
    ("ambito", "licitacion", "importe", "adjudicataria"),
    [
        ({"tecnologia": "SAP"}, "T1", 1_000_000.0, "CONSULTORA SAP"),
        ({"importe_min": 500_000.0}, "T1", 1_000_000.0, "CONSULTORA SAP"),
        ({"solo_abiertas": True}, "T2", 40_000.0, "JARDINERIA SL"),
        ({"fecha_desde": date(2025, 1, 2)}, "T2", 40_000.0, "JARDINERIA SL"),
    ],
    ids=["tecnologia", "importe_min", "solo_abiertas", "fecha_desde"],
)
def test_el_ambito_acota_el_ranking_y_el_detalle(ambito, licitacion, importe, adjudicataria):
    """Licitaciones y adjudicaciones se recortan con el mismo predicado."""
    detalle = get_organo_detail("ORG A", OrganoDetailFilters(**ambito))
    assert detalle.kpis.total_licitaciones == 1
    assert detalle.kpis.importe_total == importe
    assert [s.id_externo for s in detalle.top_scored] == [licitacion]
    assert [a.nombre for a in detalle.top_adjudicatarios] == [adjudicataria]
    assert detalle.kpis.top_adjudicatario == adjudicataria
    assert [(e.mes_numero, e.count) for e in detalle.estacionalidad] == [(1, 1)]

    ranking = get_organos(OrganosFilters(**ambito))
    assert ranking.total_organos == 1
    assert ranking.organos[0].count == 1
    assert ranking.importe_total == importe


@pytest.mark.usefixtures("dos_tecnologias")
@pytest.mark.parametrize(
    ("ambito", "importe", "ids"),
    [
        ({}, 1_040_000.0, {"T1", "T2"}),
        ({"tecnologia": "SAP"}, 1_000_000.0, {"T1"}),
        ({"importe_min": 500_000}, 1_000_000.0, {"T1"}),
        ({"solo_abiertas": "true"}, 40_000.0, {"T2"}),
    ],
    ids=["todo", "tecnologia", "importe_min", "solo_abiertas"],
)
def test_los_endpoints_reenvian_el_ambito(client, auth, ambito, importe, ids):
    """Un parámetro declarado en la ruta y no reenviado pasa los tests del servicio."""
    ranking = client.get("/api/v1/analytics/organos", params=ambito, headers=auth)
    assert ranking.status_code == 200, ranking.text
    assert ranking.json()["importe_total"] == importe

    detalle = client.get("/api/v1/analytics/organos/ORG A", params=ambito, headers=auth)
    assert detalle.status_code == 200, detalle.text
    assert detalle.json()["kpis"]["total_licitaciones"] == len(ids)
    assert {s["id_externo"] for s in detalle.json()["top_scored"]} == ids
