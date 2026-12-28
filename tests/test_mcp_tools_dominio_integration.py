"""Tools de dominio del MCP contra Postgres (leen por ``DATABASE_URL``, no por el rol del MCP)."""

from __future__ import annotations

import json
from collections.abc import Callable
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


@pytest.fixture()
def pliego(expedientes: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("services.embeddings.embeddings_available", lambda: False)
    repo = DocumentosRepository()
    repo.upsert_meta(ID, [DocumentoReferencia(tipo="legal", uri="https://x/pcap.pdf")])
    doc = repo.list_pendientes()[0]
    repo.mark_extracted(doc["id"], texto="pliego", sha256="h", filename="PCAP.pdf")
    repo.replace_chunks(
        doc["id"],
        [
            "Plazo de ejecución de veinticuatro meses",
            "Solvencia económica: volumen anual de negocios",
            "penalidades " * 400,
        ],
        [[0.1] * 384, [0.2] * 384, [0.3] * 384],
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
    json.dumps(res)


@pytest.mark.parametrize(
    "filtro",
    [
        {"ccaa": ["Galicia"]},
        {"estado": ["ADJ"], "importe_min": 600_000},
        {"desde": "2026-01-01"},
        {"hasta": "2025-12-31"},
        {"tecnologia": ["ORACLE"]},
    ],
    ids=lambda f: "+".join(f),
)
def test_buscar_licitaciones_filtra(expedientes: None, filtro: dict[str, Any]) -> None:
    assert buscar_licitaciones("", **filtro)["total"] == 1


def test_buscar_licitaciones_sin_resultados_remite_a_sql(expedientes: None) -> None:
    vacio = buscar_licitaciones("", importe_max=5_000)
    assert vacio["total"] == 0
    assert "consultar_sql" in vacio["aviso"]


def test_buscar_licitaciones_pagina_con_desplazamiento(expedientes: None) -> None:
    primera = buscar_licitaciones("", limite=1)
    segunda = buscar_licitaciones("", limite=1, desplazamiento=1)
    assert primera["total"] == segunda["total"] == 3
    ((una,), (otra,)) = primera["resultados"], segunda["resultados"]
    assert una["id_externo"] != otra["id_externo"]
    assert buscar_licitaciones("", desplazamiento=3)["resultados"] == []


def test_ficha_inexistente(tmp_db: Any) -> None:
    with pytest.raises(ErrorHerramienta) as e:
        ficha_licitacion("NO-EXISTE")
    assert "No existe la licitación" in e.value.mensaje
    assert "buscar_licitaciones" in (e.value.pista or "")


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
