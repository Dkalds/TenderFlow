"""Tools de dominio del MCP contra Postgres (leen por ``DATABASE_URL``, no por el rol del MCP)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from db.database import DocumentoReferencia, connect
from db.repositories.documentos import DocumentosRepository
from db.upsert import (
    Adjudicacion,
    Licitacion,
    Lote,
    replace_adjudicaciones,
    replace_lotes,
    upsert_licitaciones,
)
from mcp_server.tools import ErrorHerramienta
from mcp_server.tools.dominio import buscar_en_pliegos, buscar_licitaciones, ficha_licitacion

ID = "EXP-MCP-1"


@pytest.fixture()
def expedientes(tmp_db: Any) -> None:
    """Tres licitaciones; la ``ID``, con un lote y su adjudicación."""
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=ID,
                titulo="Soporte SAP S/4HANA",
                organo_contratacion="Consejería de Hacienda",
                importe=640_000.0,
                estado="ADJ",
                ccaa="Madrid",
                fecha_publicacion="2026-03-01",
                tecnologia="SAP",
            ),
            Licitacion(
                id_externo="EXP-MCP-2",
                titulo="Licencias Oracle",
                importe=10_000.0,
                estado="PUB",
                ccaa="Galicia",
                fecha_publicacion="2025-01-15",
                tecnologia="ORACLE",
            ),
            Licitacion(id_externo="EXP-MCP-SINTEC", titulo="Soporte SAP sin tecnología"),
        ]
    )
    mapa = replace_lotes(ID, [Lote(licitacion_id=ID, numero="1", titulo="Lote uno")])
    replace_adjudicaciones(
        ID,
        [
            Adjudicacion(
                licitacion_id=ID,
                nombre="ALFA CONSULTORÍA SA",
                importe_adjudicado=500_000.0,
                lote_id=mapa["1"],
            )
        ],
    )


def _indexar_pliego(id_externo: str, trozos: list[str], paginas: list[int] | None = None) -> None:
    repo = DocumentosRepository()
    uri = f"https://x/{id_externo}/pcap.pdf"
    repo.upsert_meta(id_externo, [DocumentoReferencia(tipo="legal", uri=uri)])
    (doc,) = repo.list_pendientes()
    repo.mark_extracted(doc["id"], texto="pliego", sha256=id_externo, filename="PCAP.pdf")
    repo.replace_chunks(doc["id"], trozos, paginas=paginas)


@pytest.fixture()
def pliego(expedientes: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("services.embeddings.embeddings_available", lambda: False)
    _indexar_pliego(
        ID,
        [
            "Plazo de ejecución de veinticuatro meses",
            "Solvencia económica: volumen anual de negocios",
            "penalidades " * 400,
        ],
        paginas=[1, 7, 9],
    )


@pytest.mark.parametrize(
    ("tool", "argumentos", "error"),
    [
        (buscar_licitaciones, {"limite": 51}, "limite"),
        (buscar_licitaciones, {"limite": 0}, "limite"),
        (buscar_licitaciones, {"desplazamiento": -1}, "desplazamiento"),
        (buscar_licitaciones, {"desde": "2026-13-01"}, "desde"),
        (buscar_licitaciones, {"desde": "01/03/2026"}, "desde"),
        (buscar_licitaciones, {"desde": "2026-3-1"}, "desde"),
        (buscar_licitaciones, {"desde": "ayer"}, "desde"),
        (buscar_licitaciones, {"desde": "2026-05-01", "hasta": "2026-01-01"}, "posterior"),
        (
            buscar_licitaciones,
            {"cierre_desde": "2026-02-01", "cierre_hasta": "2026-01-01"},
            "posterior",
        ),
        (buscar_licitaciones, {"cpv": ["72%"]}, "cpv"),
        (buscar_en_pliegos, {"limite": 0}, "limite"),
        (buscar_en_pliegos, {"limite": 21}, "limite"),
    ],
)
def test_argumentos_fuera_de_rango_se_rechazan(
    tool: Callable[..., Any], argumentos: dict[str, Any], error: str
) -> None:
    with pytest.raises(ValidationError, match=error):
        tool("x", **argumentos)


def test_buscar_licitaciones_encuentra_y_avisa_de_la_cobertura(expedientes: None) -> None:
    res = buscar_licitaciones("sap")
    # Cubre toda `licitaciones`, incluida la fila sin `tecnologia` asignada.
    assert res["total"] == 2
    assert {r["id_externo"] for r in res["resultados"]} == {ID, "EXP-MCP-SINTEC"}
    assert "ml_tecnologias" in res["aviso"] and "consultar_sql" in res["aviso"]
    assert all("importe_tipo" in r for r in res["resultados"])
    json.dumps(res)


@pytest.mark.parametrize(
    "filtro",
    [
        {"ccaa": ["Galicia"]},
        {"estado": ["ADJ"], "importe_min": 600_000},
        {"desde": "2026-01-01"},
        {"hasta": "2025-12-31"},
        {"tecnologia": ["ORACLE"]},
        # Como los escribe una persona.
        {"tecnologia": ["sap"]},
        {"ccaa": ["Comunidad de Madrid"]},
        {"ccaa": ["madrid"]},
        {"estado": ["adjudicada"]},
        {"estado": ["adj"]},
    ],
    ids=str,
)
def test_buscar_licitaciones_filtra(expedientes: None, filtro: dict[str, Any]) -> None:
    assert buscar_licitaciones("", **filtro)["total"] == 1


def test_buscar_licitaciones_sin_resultados_remite_a_sql(expedientes: None) -> None:
    vacio = buscar_licitaciones("", importe_max=5_000)
    assert vacio["total"] == 0
    assert "consultar_sql" in vacio["aviso"]


@pytest.mark.parametrize(
    ("filtro", "valido"),
    [
        ({"tecnologia": ["cobol"]}, "SAP"),
        ({"ccaa": ["Madrid", "Lisboa"]}, "País Vasco"),
        ({"estado": ["abierta"]}, "admite_ofertas=true"),
    ],
)
def test_buscar_licitaciones_un_filtro_desconocido_es_error_y_no_cero(
    tmp_db: Any, filtro: dict[str, list[str]], valido: str
) -> None:
    with pytest.raises(ErrorHerramienta) as e:
        buscar_licitaciones("", **filtro)
    assert valido in (e.value.pista or "")


def test_buscar_licitaciones_plazo_organo_cpv_y_orden(tmp_db: Any) -> None:
    hoy = datetime.now(UTC).date()

    def lic(id_: str, dias: int | None, importe: float | None, **campos: str) -> Licitacion:
        limite = None if dias is None else f"{hoy + timedelta(days=dias)}T14:00:00"
        base: dict[str, Any] = {"estado": "PUB", "organo_contratacion": "Otro órgano"}
        return Licitacion(
            id_externo=id_, titulo=id_, fecha_limite=limite, importe=importe, **{**base, **campos}
        )

    upsert_licitaciones(
        [
            lic("A-20", 20, 10.0, cpv="72000000", organo_contratacion="Diputación de León"),
            lic("B-5", 5, None, cpv="48000000"),
            lic("C-VENCIDA", -5, 30.0, cpv="72200000"),
            lic("D-RESUELTA", 5, 20.0, estado="RES"),
            lic("E-SIN-PLAZO", None, 5.0),
        ]
    )

    def ids(**filtros: Any) -> list[str]:
        return [r["id_externo"] for r in buscar_licitaciones("", **filtros)["resultados"]]

    assert ids(admite_ofertas=True, orden="cierre") == ["B-5", "A-20"]
    dia = (hoy + timedelta(days=5)).isoformat()
    # El último día entra entero, aunque el plazo lleve hora.
    assert set(ids(cierre_desde=dia, cierre_hasta=dia)) == {"B-5", "D-RESUELTA"}
    assert ids(organo="diputacion de leon") == ["A-20"]
    assert set(ids(cpv=["72"])) == {"A-20", "C-VENCIDA"}
    # Sin importe, al final: `ORDER BY importe DESC` a secas las pondría primero.
    assert ids(orden="importe")[0] == "C-VENCIDA"
    assert ids(orden="importe")[-1] == "B-5"


def test_buscar_licitaciones_pagina_con_desplazamiento(expedientes: None) -> None:
    primera = buscar_licitaciones("", limite=1)
    segunda = buscar_licitaciones("", limite=1, desplazamiento=1)
    assert primera["total"] == segunda["total"] == 3
    ((una,), (otra,)) = primera["resultados"], segunda["resultados"]
    assert una["id_externo"] != otra["id_externo"]
    assert buscar_licitaciones("", desplazamiento=3)["resultados"] == []


def test_ficha_serializa_a_json(expedientes: None) -> None:
    ficha = ficha_licitacion(ID)
    json.dumps(ficha)
    assert ficha["licitacion"]["titulo"] == "Soporte SAP S/4HANA"
    assert len(ficha["lotes"]) == 1
    assert len(ficha["adjudicaciones"]) == 1


def test_buscar_en_pliegos_con_expediente(pliego: None) -> None:
    res = buscar_en_pliegos("solvencia económica", id_externo=ID)
    json.dumps(res)
    primero = res["fragmentos"][0]
    assert "Solvencia" in primero["texto"]
    assert primero["pagina"] == 7
    assert primero["documento"] == "PCAP.pdf"


def test_buscar_en_pliegos_sin_expediente_encuentra_clausulas_ausentes_del_titulo(
    pliego: None,
) -> None:
    """«volumen anual de negocios» solo está en el pliego, no en el título del anuncio."""
    primero = buscar_en_pliegos("volumen anual de negocios")["fragmentos"][0]
    assert primero["id_externo"] == ID
    assert "volumen anual" in primero["texto"].lower()


@pytest.mark.parametrize(
    ("filtro", "esperado"),
    [
        ({"ccaa": ["comunidad de madrid"]}, ID),
        ({"tecnologia": ["oracle"]}, "EXP-MCP-2"),
        ({"desde": "2026-01-01"}, ID),
        ({"hasta": "2025-12-31"}, "EXP-MCP-2"),
        ({"admite_ofertas": True}, "EXP-ABIERTA"),
    ],
    ids=str,
)
def test_buscar_en_pliegos_acota_el_corpus(
    pliego: None, filtro: dict[str, Any], esperado: str
) -> None:
    plazo = (datetime.now(UTC).date() + timedelta(days=5)).isoformat()
    upsert_licitaciones(
        [
            Licitacion(
                id_externo="EXP-ABIERTA",
                titulo="Red wifi",
                estado="PUB",
                ccaa="Murcia",
                fecha_limite=plazo,
            )
        ]
    )
    _indexar_pliego("EXP-MCP-2", ["Solvencia económica de dos ejercicios"])
    _indexar_pliego("EXP-ABIERTA", ["Solvencia económica y técnica"])

    assert len({f["id_externo"] for f in buscar_en_pliegos("solvencia")["fragmentos"]}) == 3
    acotado = buscar_en_pliegos("solvencia", **filtro)
    assert {f["id_externo"] for f in acotado["fragmentos"]} == {esperado}


def test_buscar_en_pliegos_tampoco_sale_del_filtro_al_buscar_por_el_anuncio(pliego: None) -> None:
    """Nada del pliego dice «SAP»: los fragmentos salen del anuncio, que es de Madrid."""
    assert buscar_en_pliegos("soporte sap", ccaa=["Madrid"])["fragmentos"]
    assert buscar_en_pliegos("soporte sap", ccaa=["Galicia"])["fragmentos"] == []


def test_buscar_en_pliegos_avisa_si_no_puntuo_todo_lo_que_casa(pliego: None) -> None:
    _indexar_pliego("EXP-MCP-2", [f"Garantía definitiva {i}" for i in range(2_001)])

    assert "acota" in buscar_en_pliegos("garantía definitiva")["aviso"].lower()
    assert "aviso" not in buscar_en_pliegos("garantía definitiva", id_externo="EXP-MCP-2")
    assert "aviso" not in buscar_en_pliegos("veinticuatro meses")


def test_buscar_en_pliegos_rechaza_un_filtro_que_no_existe(tmp_db: Any) -> None:
    with pytest.raises(ErrorHerramienta, match="tecnologia"):
        buscar_en_pliegos("solvencia", tecnologia=["cobol"])


def test_buscar_en_pliegos_recorta_el_fragmento_a_1500(pliego: None) -> None:
    (fragmento,) = buscar_en_pliegos("penalidades", id_externo=ID)["fragmentos"]
    assert len(fragmento["texto"]) == 1_500
    assert "…[+" not in fragmento["texto"]


def test_buscar_en_pliegos_resuelve_un_id_anterior(pliego: None) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_id_anterior (id_anterior, id_externo, motivo, creado_en) "
            "VALUES ('EXP-VIEJO-1', %s, 'rekey_placsp_organo', '2026-10-24T10:00:00+00:00')",
            (ID,),
        )
    res = buscar_en_pliegos("solvencia económica", id_externo="EXP-VIEJO-1")
    assert {f["id_externo"] for f in res["fragmentos"]} == {ID}
    assert "aviso" not in res


def test_buscar_en_pliegos_sin_resultados_sugiere_reintentar_si_no_hay_expediente(
    tmp_db: Any,
) -> None:
    sin_id = buscar_en_pliegos("palabras que no existen en ninguna parte")
    assert "otras palabras clave" in sin_id["aviso"]
    con_id = buscar_en_pliegos("nada", id_externo="NO-EXISTE")
    assert con_id["fragmentos"] == []
    assert con_id["aviso"] and "otras palabras clave" not in con_id["aviso"]
