"""Las cuatro herramientas de análisis del mercado del MCP, contra Postgres."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from db.upsert import (
    Adjudicacion,
    Licitacion,
    replace_adjudicaciones_batch,
    upsert_licitaciones,
)
from mcp_server.tools import ErrorHerramienta
from mcp_server.tools.mercado import (
    ficha_empresa,
    ficha_organo,
    similares,
    vencimientos_mercado,
)
from services.competitive.renovaciones import FiltrosRenovaciones, listado_renovaciones
from services.entity_resolution import resolve_unlinked_adjudicaciones
from services.relicitacion import ConcursoPublicado
from tests.empresas_comun import OTRA_SL, SL, filas
from tests.relicitacion_comun import tabla_de_ejemplo

ORGANO = "Consejería de Hacienda"
#: Lo que pide la pantalla de Renovaciones, a doce meses.
_RENOVACIONES = FiltrosRenovaciones(months=12)


def _en_dias(dias: int) -> str:
    return (datetime.now(UTC).date() + timedelta(days=dias)).isoformat()


def _contrato(
    id_externo: str,
    titulo: str = "Mantenimiento de SAP",
    *,
    gana: tuple[str, str | None] | None = None,
    por: float = 100_000.0,
    adjudicado: str = "2026-02-01",
    **campos: Any,
) -> None:
    datos: dict[str, Any] = {
        "organo_contratacion": ORGANO,
        "ccaa": "Madrid",
        "cpv": "72000000",
        "importe": 120_000.0,
        "estado": "RES" if gana else "PUB",
        "fecha_publicacion": "2026-01-01",
        "tecnologia": "SAP",
        **campos,
    }
    upsert_licitaciones([Licitacion(id_externo=id_externo, titulo=titulo, **datos)])
    if gana is not None:
        nombre, nif = gana
        adjudicacion = Adjudicacion(
            licitacion_id=id_externo,
            nombre=nombre,
            nif=nif,
            importe_adjudicado=por,
            fecha_adjudicacion=adjudicado,
        )
        assert replace_adjudicaciones_batch({id_externo: [adjudicacion]})[2] == 0


@pytest.fixture()
def mercado(tmp_db: Any) -> None:
    """Alfa gana dos de SAP y uno de Oracle; Alfa Sur, uno. Hay uno abierto."""
    _contrato(
        "M-1",
        "Mantenimiento de la plataforma corporativa SAP",
        gana=("ALFA CONSULTORIA SL", SL),
        por=100_000.0,
        fecha_fin=_en_dias(40),
    )
    _contrato(
        "M-2",
        "Evolutivos de SAP",
        gana=("ALFA CONSULTORIA SL", SL),
        por=50_000.0,
        adjudicado="2026-03-01",
        fecha_fin=_en_dias(200),
        ccaa="Galicia",
        organo_contratacion="Ayuntamiento de Lugo",
    )
    _contrato(
        "M-3",
        "Licencias Oracle",
        gana=("ALFA CONSULTORIA SL", SL),
        por=10_000.0,
        tecnologia="ORACLE",
        fecha_fin=_en_dias(900),
    )
    _contrato(
        "M-4",
        "Soporte SAP",
        gana=("ALFA CONSULTORIA SUR SL", OTRA_SL),
        por=900_000.0,
        fecha_fin=_en_dias(20),
    )
    _contrato("M-5", "Soporte técnico de SAP", fecha_limite=_en_dias(10))
    resolve_unlinked_adjudicaciones()


# ── ficha_empresa ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("empresa", [SL, f"ES{SL}".lower(), "alfa consultoría sl"])
def test_ficha_empresa_por_nif_o_por_su_nombre_exacto(mercado: None, empresa: str) -> None:
    salida = ficha_empresa(empresa)

    ficha = salida["ficha"]
    assert ficha["empresa"]["nombre"] == "ALFA CONSULTORIA SL"
    assert ficha["empresa"]["nif"] == SL
    assert ficha["totales"]["contratos"] == 3
    assert ficha["totales"]["importe_total"] == 160_000.0
    assert ficha["posicion_mercado"]["rank"] == 2
    assert {d["label"]: d["contratos"] for d in ficha["por_tecnologia"]} == {"SAP": 2, "ORACLE": 1}
    assert ficha["contratos_recientes"][0]["licitacion_id"] == "M-2"
    json.dumps(salida)


def test_ficha_empresa_con_filtros_y_por_su_numero(mercado: None) -> None:
    (numero,) = filas("SELECT empresa_id FROM empresas WHERE nif_canonico = %s", SL)[0]

    ficha = ficha_empresa(str(numero), tecnologia=["sap"], ccaa=["madrid"])["ficha"]
    assert ficha["totales"]["contratos"] == 1
    ficha = ficha_empresa(SL, desde="2026-02-15", hasta="2026-03-31")["ficha"]
    assert [c["licitacion_id"] for c in ficha["contratos_recientes"]] == ["M-2"]


def test_ficha_empresa_no_se_deja_los_ultimos_anos(tmp_db: Any) -> None:
    """Diez filas por desglose, pero los años van del más antiguo al más reciente."""
    for anio in range(2015, 2027):
        _contrato(f"A-{anio}", gana=("ALFA CONSULTORIA SL", SL), adjudicado=f"{anio}-06-01")
    resolve_unlinked_adjudicaciones()

    ficha = ficha_empresa(SL)["ficha"]
    assert [a["anio"] for a in ficha["por_anio"]] == list(range(2015, 2027))


def test_ficha_empresa_ambigua_da_las_candidatas_y_no_elige(mercado: None) -> None:
    salida = ficha_empresa("alfa")

    assert salida["ficha"] is None
    # La que más contratos tiene, primero: el orden alfabético no dice nada.
    assert [(c["nombre"], c["contratos"]) for c in salida["candidatas"]] == [
        ("ALFA CONSULTORIA SL", 3),
        ("ALFA CONSULTORIA SUR SL", 1),
    ]
    assert all(c["empresa_id"] and c["nif"] for c in salida["candidatas"])
    assert "empresa_id" in str(salida["aviso"])


def test_ficha_empresa_con_mas_casos_de_los_que_mira_lo_dice(
    mercado: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("mcp_server.tools.mercado._MAX_EMPRESAS_MIRADAS", 1)
    salida = ficha_empresa("alfa")
    assert salida["ficha"] is None and len(salida["candidatas"]) == 1
    assert "2 empresas" in str(salida["aviso"])


@pytest.mark.parametrize("empresa", ["No Existe SA", "B99999999", "987654321", "9" * 40])
def test_ficha_empresa_desconocida_es_error_con_pista(mercado: None, empresa: str) -> None:
    with pytest.raises(ErrorHerramienta) as error:
        ficha_empresa(empresa)
    assert empresa in error.value.mensaje and error.value.pista


# ── ficha_organo ─────────────────────────────────────────────────────────────


def test_ficha_organo_dice_cuanto_licita_a_quien_y_como(mercado: None) -> None:
    salida = ficha_organo("hacienda")

    ficha = salida["ficha"]
    assert ficha["organo"] == ORGANO
    assert (ficha["licitaciones"], ficha["abiertas"]) == (4, 1)
    assert ficha["adjudicadas_pct"] == 75.0
    assert ficha["dias_adjudicar"] == 31.0
    assert [(a["nombre"], a["importe"]) for a in ficha["mayores_adjudicatarios"]] == [
        ("ALFA CONSULTORIA SUR SL", 900_000.0),
        ("ALFA CONSULTORIA SL", 110_000.0),
    ]
    assert ficha["adjudicatarios_frecuentes"][0] == {
        "nombre": "ALFA CONSULTORIA SL",
        "contratos": 2,
        "importe": 110_000.0,
    }
    assert [p["id_externo"] for p in ficha["plazos_abiertos"]] == ["M-5"]
    assert ficha["pagos"] == []
    json.dumps(salida)


def test_ficha_organo_con_filtros(mercado: None) -> None:
    ficha = ficha_organo(ORGANO, tecnologia=["Oracle"])["ficha"]
    assert ficha["licitaciones"] == 1
    assert [a["importe"] for a in ficha["mayores_adjudicatarios"]] == [10_000.0]
    # Existe, aunque en ese ámbito no haya nada: cero, no «no existe».
    vacia = ficha_organo(ORGANO, tecnologia=["Microsoft"])["ficha"]
    assert (vacia["organo"], vacia["licitaciones"]) == (ORGANO, 0)


def test_ficha_organo_ambigua_da_los_candidatos(mercado: None) -> None:
    _contrato("M-6", organo_contratacion="Consejería de Educación")

    salida = ficha_organo("consejeria")
    assert salida["ficha"] is None
    # El que más publica, primero.
    assert salida["candidatos"] == [ORGANO, "Consejería de Educación"]
    assert salida["aviso"]


def test_ficha_organo_con_el_nombre_exacto_no_duda(
    mercado: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aunque esté dentro de otros más largos que publican más: los da, pero aparte."""
    largo = f"{ORGANO} y Empleo"
    for n in range(5):
        _contrato(f"L-{n}", organo_contratacion=largo)
    monkeypatch.setattr("mcp_server.tools.mercado._MAX_CANDIDATAS", 0)
    assert ficha_organo(ORGANO.upper())["ficha"]["organo"] == ORGANO

    monkeypatch.undo()
    salida = ficha_organo(ORGANO)
    assert salida["ficha"]["organo"] == ORGANO
    assert salida["candidatos"] == [largo]


def test_ficha_organo_desconocido_es_error_con_pista(mercado: None) -> None:
    with pytest.raises(ErrorHerramienta) as error:
        ficha_organo("Ayuntamiento de Ninguna Parte")
    assert error.value.pista


# ── similares ────────────────────────────────────────────────────────────────


def test_similares_da_el_contrato_anterior_y_los_parecidos(mercado: None) -> None:
    _contrato(
        "M-NUEVA",
        "Plataforma corporativa SAP: mantenimiento",
        fecha_publicacion="2026-11-01",
        fecha_limite=_en_dias(15),
    )

    salida = similares("M-NUEVA")

    anterior = salida["contrato_anterior"]
    assert anterior["id_externo"] == "M-1"
    assert anterior["adjudicatario"] == "ALFA CONSULTORIA SL"
    assert anterior["importe_adjudicado"] == 100_000.0
    assert {"M-2", "M-5"} <= {s["id_externo"] for s in salida["similares"]}
    assert "M-NUEVA" not in {s["id_externo"] for s in salida["similares"]}
    # Identidad interna del adjudicatario: no se publica, tampoco en la API.
    assert not {"adjudicatario_clave", "adjudicatario_nif"} & set(anterior)
    assert len(similares("M-NUEVA", limite=1)["similares"]) == 1
    json.dumps(salida)


def test_similares_sin_expediente_es_error_con_pista(mercado: None) -> None:
    with pytest.raises(ErrorHerramienta) as error:
        similares("NO-EXISTE")
    assert "buscar_licitaciones" in str(error.value.pista)


# ── vencimientos_mercado ─────────────────────────────────────────────────────


def test_vencimientos_mercado_ordena_por_fecha_y_da_los_totales(mercado: None) -> None:
    salida = vencimientos_mercado(meses=12, tecnologia=["SAP"])

    assert [f["id_externo"] for f in salida["resultados"]] == ["M-4", "M-1", "M-2"]
    primera = salida["resultados"][0]
    assert primera["empresa"] == "ALFA CONSULTORIA SUR SL"
    assert primera["fecha_fin"] == _en_dias(20)
    assert primera["origen_de_la_fecha"] == "real"
    assert salida["total"] == 3
    assert salida["importe_en_juego"] == 1_050_000.0
    assert [(e["empresa"], e["contratos"]) for e in salida["por_empresa"]] == [
        ("ALFA CONSULTORIA SUR SL", 1),
        ("ALFA CONSULTORIA SL", 2),
    ]
    json.dumps(salida)


def test_vencimientos_mercado_no_trae_los_que_ya_acabaron(mercado: None) -> None:
    """Renovaciones enseña también los que pueden seguir en prórroga; «vencen» no es eso."""
    _contrato(
        "M-PRORROGA",
        gana=("ALFA CONSULTORIA SL", SL),
        fecha_inicio=_en_dias(-760),
        fecha_fin=_en_dias(-30),
        duracion_valor=2,
        duracion_unidad="ANN",
        importe_base_sin_iva=100_000.0,
        valor_estimado=200_000.0,
    )
    assert "M-PRORROGA" in {f.licitacion_id for f in listado_renovaciones(_RENOVACIONES).items}

    salida = vencimientos_mercado(meses=12, tecnologia=["SAP"], limite=50)
    assert salida["total"] == len(salida["resultados"]) == 3


def test_vencimientos_mercado_dice_cuando_se_espera_el_concurso(
    mercado: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    hasta = datetime.now(UTC).date() + timedelta(days=12)
    publicado = ConcursoPublicado(licitacion_id="M-5", limite=hasta)
    tabla = tabla_de_ejemplo(publicados={"M-4": publicado})
    monkeypatch.setattr("services.competitive.renovaciones.tabla_vigente", lambda: tabla)

    ya_salio, por_salir, _ = vencimientos_mercado(meses=12, tecnologia=["SAP"])["resultados"]
    assert ya_salio["concurso_nuevo"] == "M-5"
    assert ya_salio["plazo_del_concurso_nuevo"] == hasta.isoformat()
    assert por_salir["concurso_nuevo"] is None
    assert por_salir["relicitacion_desde"] < por_salir["relicitacion_hasta"]
    assert por_salir["contratos_parecidos"] == 120


def test_vencimientos_mercado_acota_y_pagina(mercado: None) -> None:
    def ids(**argumentos: Any) -> list[str]:
        return [f["id_externo"] for f in vencimientos_mercado(**argumentos)["resultados"]]

    assert ids(meses=3) == ["M-4", "M-1"]
    assert ids(meses=36) == ["M-4", "M-1", "M-2", "M-3"]
    assert ids(ccaa=["galicia"]) == ["M-2"]
    assert ids(organo="ayuntamiento de lugo") == ["M-2"]
    assert ids(texto="evolutivos") == ["M-2"]
    assert ids(importe_min=90_000, orden="importe") == ["M-4", "M-1"]
    assert ids(cpv="48") == []
    assert ids(limite=1, desplazamiento=1) == ["M-1"]


def test_vencimientos_mercado_de_una_empresa(mercado: None) -> None:
    (numero,) = filas("SELECT empresa_id FROM empresas WHERE nif_canonico = %s", SL)[0]

    salida = vencimientos_mercado(empresa_id=int(numero))

    assert [f["id_externo"] for f in salida["resultados"]] == ["M-1", "M-2"]
    # Los totales son de todo el segmento: con una empresa no dirían lo que parece.
    assert not {"total", "importe_en_juego", "por_empresa"} & set(salida)


@pytest.mark.parametrize(
    ("tool", "argumentos", "campo"),
    [
        (ficha_empresa, {"empresa": ""}, "empresa"),
        (ficha_empresa, {"empresa": "alfa", "desde": "ayer"}, "desde"),
        (ficha_organo, {"organo": "ab"}, "organo"),
        (similares, {"id_externo": "M-1", "limite": 0}, "limite"),
        (vencimientos_mercado, {"meses": 61}, "meses"),
        (vencimientos_mercado, {"cpv": "72%"}, "cpv"),
        (vencimientos_mercado, {"importe_min": 10, "importe_max": 5}, "importe_min"),
    ],
)
def test_argumentos_fuera_de_rango(
    mercado: None, tool: Any, argumentos: dict[str, Any], campo: str
) -> None:
    with pytest.raises(ValidationError, match=campo):
        tool(**argumentos)


@pytest.mark.parametrize("tool", [ficha_empresa, ficha_organo])
def test_una_tecnologia_que_no_existe_da_las_validas(mercado: None, tool: Any) -> None:
    with pytest.raises(ErrorHerramienta) as error:
        tool("alfa", tecnologia=["sapo"])
    assert "SAP" in str(error.value.pista)
