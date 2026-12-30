"""Escenario del coste y el margen de la oferta (CU-44)."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pypdf import PdfReader

from db.upsert import Lote, replace_lotes
from shared.dates import hoy_peninsular
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import abrir_oportunidad, crear_equipo, exigir, mover
from tests.test_rls_tenant_scope_integration import rol_runtime  # noqa: F401 -- fixture

pytestmark = pytest.mark.usefixtures("kdf_barato")

#: Un concepto y una cifra que no pueden aparecer por casualidad en otra salida.
_CONCEPTO = "Consultor reservado Zeta"
_LINEAS = [
    {
        "categoria": "personal",
        "concepto": _CONCEPTO,
        "cantidad": 2000,
        "coste_unitario_eur": 37.13,
    },
    {
        "categoria": "subcontratacion",
        "concepto": "Pentesting",
        "cantidad": 1,
        "coste_unitario_eur": 5740,
    },
    {"categoria": "indirectos", "concepto": "Estructura", "porcentaje": 10},
]
_SIN_IVA = {"importe_tipo": "sin_iva", "importe_base_sin_iva": 100_000.0}


def _guardar(
    sesion: Sesion, pid: int, version: int, codigo: int = 200, *, lineas=_LINEAS, **params
) -> Any:
    cuerpo = {"expected_version": version, "lineas": lineas}
    return exigir(sesion.put(f"/pursuits/{pid}/costes", params=params, json=cuerpo), codigo)


def test_cu44_del_coste_al_margen_de_cada_precio(client, api_db):
    """CU-44 — sin coste no hay margen; con él, el de la oferta y el de cada baja."""
    plazo = (hoy_peninsular() + timedelta(days=7)).isoformat()
    sembrar_licitacion("EXP-COSTE", "Soporte SAP", **_SIN_IVA, fecha_limite=plazo)
    sesion = abrir_sesion("costes@example.com", client)
    pid = abrir_oportunidad(sesion, "EXP-COSTE")["id"]

    vacio = exigir(sesion.get(f"/pursuits/{pid}/costes"))
    assert (vacio["resumen"], vacio["margenes"]) == (None, [])

    guardado = _guardar(sesion, pid, vacio["version"])
    # 2000 h a 37,13 = 74.260; + 5.740 = 80.000 directos; 10 % = 8.000.
    assert guardado["resumen"] == {
        "directo_eur": 80_000.0,
        "indirectos_eur": 8_000.0,
        "total_eur": 88_000.0,
        "baja_equilibrio": 0.12,
    }
    assert [linea["importe_eur"] for linea in guardado["lineas"]] == [74_260.0, 5_740.0, 8_000.0]
    por_baja = {m["baja"]: m["margen_eur"] for m in guardado["margenes"]}
    assert (por_baja[0.1], por_baja[0.15]) == (2_000.0, -3_000.0)

    # El precio se guarda con la versión que devolvió el coste: es la misma.
    mover(sesion, pid, offer_price_eur=95_000, expected_version=guardado["version"])
    con_precio = sesion.get(f"/pursuits/{pid}/costes").json()
    prevista = con_precio["margenes"][0]
    assert prevista["origen"] == "oferta_prevista"
    assert (prevista["margen_eur"], prevista["margen_pct"]) == (7_000.0, 0.0737)
    cuadro = exigir(sesion.get("/pursuits/direccion"))
    probabilidades = exigir(sesion.get("/pursuits/metrics"))["probabilidades_etapa_usadas"]
    assert cuadro["con_margen_ponderado"] == 1
    assert cuadro["margen_ponderado_eur"] == 7000 * probabilidades["identified"] / 100
    url = f"/pursuits/{pid}/kit/control"
    supuesto = {
        "revision": 0,
        "huella": exigir(sesion.get(url))["huella"],
        "supuesto": {"baja_pct": 15, "rival_pct": 10, "tecnica_rival": 22},
    }
    escenario = exigir(sesion.put(url, json=supuesto))["historial"][0]["escenario"]
    assert escenario["margen_eur"] == -3000
    assert escenario["tecnica_para_empatar"] is None

    # Otra persona guardó antes: no se pisa.
    _guardar(sesion, pid, guardado["version"], 409, lineas=[])
    assert len(sesion.get(f"/pursuits/{pid}/costes").json()["lineas"]) == 3

    # Solo con los indirectos en % el total es cero: falta el coste directo, no
    # es un margen del 100 %.
    solo_indirectos = _guardar(sesion, pid, con_precio["version"], lineas=_LINEAS[2:])
    assert len(solo_indirectos["lineas"]) == 1
    assert (solo_indirectos["resumen"], solo_indirectos["margenes"]) == (None, [])
    assert exigir(sesion.get("/pursuits/direccion"))["margen_ponderado_eur"] is None

    # Vaciarlo vuelve a «falta el coste».
    sin_lineas = _guardar(sesion, pid, solo_indirectos["version"], lineas=[])
    assert (sin_lineas["resumen"], sin_lineas["margenes"]) == (None, [])


def test_cu44_un_presupuesto_con_iva_no_se_compara(client, api_db):
    """CU-44 — con IVA o base desconocida se dice y no salen escenarios."""
    sembrar_licitacion(
        "EXP-IVA",
        "Con IVA",
        importe=121_000.0,
        importe_tipo="con_iva",
        fecha_limite=(hoy_peninsular() + timedelta(days=7)).isoformat(),
    )
    sesion = abrir_sesion("iva@example.com", client)
    oportunidad = abrir_oportunidad(sesion, "EXP-IVA")
    coste = _guardar(sesion, oportunidad["id"], oportunidad["version"])
    assert coste["presupuesto"] == {
        "importe_eur": 121_000.0,
        "base": "con_iva",
        "ambito": "expediente",
    }
    assert coste["resumen"]["baja_equilibrio"] is None
    assert coste["margenes"] == []
    # El escenario dice la misma base: su precio no se guarda como sin IVA.
    escenarios = sesion.get("/licitaciones/EXP-IVA/escenarios-precio").json()
    assert escenarios["tender_amount_base"] == "con_iva"
    assert escenarios["scenarios"] == []
    metricas = sesion.get("/pursuits/metrics").json()
    assert (metricas["pipeline_sin_importe"], metricas["pipeline_value_eur"]) == (1, 0)
    pid = oportunidad["id"]
    mover(sesion, pid, offer_price_eur=125_000, expected_version=coste["version"])
    assert sesion.get("/pursuits/metrics").json()["pipeline_sin_importe"] == 0
    control = sesion.get(f"/pursuits/{pid}/kit/control").json()
    assert any("base sin IVA" in aviso for aviso in control["avisos"])
    assert not any("supera el presupuesto" in b for b in control["bloqueos"])


def test_cu05_cu28_cu44_dos_lotes_con_plazos_y_bases_distintos(client, api_db):
    """CU-05, CU-28, CU-44 — la ficha, el tablero, el ICS y el precio siguen al lote."""
    lic = "EXP-LOTES-IVA"
    hoy = hoy_peninsular()
    comun = hoy + timedelta(days=4)
    vencido = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=1)
    sembrar_licitacion(
        lic,
        "Dos lotes",
        fecha_limite=comun.isoformat(),
        importe_base_sin_iva=200_000,
        importe_tipo="sin_iva",
    )
    lotes = replace_lotes(
        lic,
        [
            Lote(
                lic, "1", importe=121_000, importe_tipo="con_iva", fecha_limite=vencido.isoformat()
            ),
            Lote(lic, "2", importe=100_000, importe_tipo="sin_iva"),
        ],
    )
    sesion = abrir_sesion("lotes-iva@example.com", client)
    parametros = {"organization_id": sesion.organization_id}
    ficha = sesion.get(f"/licitaciones/{lic}").json()
    assert [(fila["numero"], fila["importe_tipo"]) for fila in ficha["lotes"]] == [
        ("1", "con_iva"),
        ("2", "sin_iva"),
    ]
    assert ficha["lotes"][1]["fecha_limite"] == comun.isoformat()
    ids = {}
    for numero, lote_id in lotes.items():
        pid = ids[numero] = abrir_oportunidad(sesion, lic, lote_id=lote_id)["id"]
        detalle = sesion.get(f"/pursuits/{pid}").json()
        coste = _guardar(sesion, pid, detalle["version"])
        if numero == "1":
            assert datetime.fromisoformat(detalle["tender_deadline"]) == vencido
            assert coste["presupuesto"]["base"] == "con_iva"
            assert coste["margenes"] == [] and coste["resumen"]["baja_equilibrio"] is None
            precios = sesion.get(
                f"/licitaciones/{lic}/escenarios-precio", params={"lote_id": lote_id}
            ).json()
            assert precios["tender_amount_base"] == "con_iva" and precios["scenarios"] == []
        else:
            assert detalle["tender_deadline"][:10] == comun.isoformat()
            assert coste["resumen"]["baja_equilibrio"] == 0.12
    for plazo, numero in (("vencido", "1"), ("7d", "2")):
        lista = sesion.get("/pursuits", params={**parametros, "plazo": plazo}).json()
        assert lista["total"] == 1 and lista["items"][0]["id"] == ids[numero]
    agenda = sesion.get("/pursuits/agenda", params=parametros).json()
    filas = {i["pursuit_id"]: i for i in agenda["items"] if i["kind"] == "pursuit"}
    assert filas[ids["1"]]["banda"] == "plazo_pasado"
    assert filas[ids["2"]]["due_date"] == comun.isoformat()
    assert filas[ids["2"]]["due_hora"] is None
    metricas = sesion.get("/pursuits/metrics", params=parametros).json()
    assert metricas["pipeline_plazo_vencido"] == 1
    pid = ids["2"]
    version = sesion.get(f"/pursuits/{pid}").json()["version"]
    mover(sesion, pid, offer_price_eur=100_000.01, expected_version=version)
    control = sesion.get(f"/pursuits/{pid}/kit/control").json()
    assert any("supera el presupuesto" in b for b in control["bloqueos"])
    enlace = sesion.get("/exports/calendario/enlace").json()
    ics = sesion.client.get(enlace["path"]).text
    assert f"DTSTART:{vencido:%Y%m%dT%H%M%SZ}" in ics
    assert f"DTSTART;VALUE=DATE:{comun:%Y%m%d}" in ics


def test_cu44_el_coste_es_de_la_organizacion_y_no_sale_por_ningun_otro_sitio(
    client,
    api_db,
    rol_runtime,  # noqa: F811 -- la RLS solo se ejerce con un rol sin BYPASSRLS
):
    """CU-44 — ni otra organización, ni quien solo lee, ni las salidas del producto."""
    from db.database import connect_read

    sembrar_licitacion("EXP-SEC", "Reservado", **_SIN_IVA)
    duena = abrir_sesion("duena-coste@example.com", client)
    lectora = abrir_sesion("lectora-coste@example.com")
    ajena = abrir_sesion("ajena-coste@example.com")
    oid = crear_equipo(duena, "Consultora", viewer=lectora)
    suyo = {"organization_id": oid}
    oportunidad = abrir_oportunidad(duena, "EXP-SEC", oid)
    pid = oportunidad["id"]
    costes = f"/pursuits/{pid}/costes"
    version = _guardar(duena, pid, oportunidad["version"], **suyo)["version"]

    # Quien solo lee lo ve, pero no lo cambia.
    assert len(lectora.get(costes, params=suyo).json()["lineas"]) == 3
    _guardar(lectora, pid, version, 403, **suyo)

    # Otra organización, ni por la suya ni pidiendo la ajena.
    exigir(ajena.get(costes), 404)
    _guardar(ajena, pid, version, 404)
    exigir(ajena.get(costes, params=suyo), 403)
    _guardar(ajena, pid, version, 403, **suyo)

    with connect_read() as conn:
        publicados = conn.execute("SELECT payload_json FROM domain_events").fetchall()

    datos = duena.get("/me/data")
    assert datos.status_code == 200, datos.text
    with zipfile.ZipFile(io.BytesIO(datos.content)) as z:
        exportados = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
    pdf = duena.get(f"/pursuits/{pid}/ficha.pdf", params=suyo)
    assert pdf.status_code == 200, pdf.text
    en_csv = {**suyo, "recurso": "pursuits", "format": "csv"}
    detalle = duena.get(f"/pursuits/{pid}", params=suyo)
    salidas = {
        "detalle e historial": detalle.text,
        "tablero": duena.get("/pursuits", params=suyo).text,
        "crm": duena.get("/exports/crm", params=suyo).text,
        "csv": duena.get("/exports/download", params=en_csv).text,
        "actividad": duena.get("/pursuits/actividad", params=suyo).text,
        "ficha en pdf": "".join(
            p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf.content)).pages
        ),
        "mis datos": exportados,
        "webhooks": json.dumps([str(fila[0]) for fila in publicados]),
    }
    reservado = (_CONCEPTO, "Pentesting", "37.13", "37,13", "88000", "88.000")
    assert [(n, r) for n, texto in salidas.items() for r in reservado if r in texto] == []
    # El historial sí dice que alguien tocó el coste, sin decir cuánto.
    eventos = detalle.json()["events"]
    assert [e["payload"] for e in eventos if e["event_type"] == "pursuit.costs_updated"] == [
        {"lineas": 3}
    ]
