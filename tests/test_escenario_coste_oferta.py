"""Escenario del coste y el margen de la oferta (CU-44).

Recorrido por la API con sesión real y contra Postgres. Ver
``tests/escenarios.py`` y ``docs/casos-de-uso.md``.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from pypdf import PdfReader

from db.upsert import Lote, replace_lotes
from shared.dates import hoy_peninsular
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.test_rls_tenant_scope_integration import rol_runtime  # noqa: F401 -- fixture

pytestmark = pytest.mark.usefixtures("kdf_barato")

#: Un concepto y una cifra que no pueden aparecer por casualidad en otra salida.
_CONCEPTO = "Consultor reservado Zeta"
_UNITARIO = 37.13
_LINEAS = [
    {
        "categoria": "personal",
        "concepto": _CONCEPTO,
        "cantidad": 2000,
        "coste_unitario_eur": _UNITARIO,
    },
    {
        "categoria": "subcontratacion",
        "concepto": "Pentesting",
        "cantidad": 1,
        "coste_unitario_eur": 5740,
    },
    {"categoria": "indirectos", "concepto": "Estructura", "porcentaje": 10},
]


def _abrir(sesion: Sesion, licitacion_id: str, organization_id: int | None = None) -> dict:
    creada = sesion.post(
        "/pursuits",
        json={
            "licitacion_id": licitacion_id,
            "organization_id": organization_id or sesion.organization_id,
        },
    )
    assert creada.status_code == 201, creada.text
    return creada.json()


def _guardar(sesion: Sesion, pid: int, version: int, lineas=_LINEAS, **params):
    return sesion.put(
        f"/pursuits/{pid}/costes",
        params=params,
        json={"expected_version": version, "lineas": lineas},
    )


def test_cu44_del_coste_al_margen_de_cada_precio(client, api_db):
    """CU-44 — sin coste no hay margen; con él, el de la oferta y el de cada baja."""
    sembrar_licitacion(
        "EXP-COSTE",
        "Soporte SAP",
        importe_tipo="sin_iva",
        importe_base_sin_iva=100_000.0,
        fecha_limite=(hoy_peninsular() + timedelta(days=7)).isoformat(),
    )
    sesion = abrir_sesion("costes@example.com", client)
    pid = _abrir(sesion, "EXP-COSTE")["id"]

    vacio = sesion.get(f"/pursuits/{pid}/costes")
    assert vacio.status_code == 200, vacio.text
    vacio = vacio.json()
    assert vacio["resumen"] is None
    assert vacio["margenes"] == []

    guardado = _guardar(sesion, pid, vacio["version"])
    assert guardado.status_code == 200, guardado.text
    guardado = guardado.json()
    # 2000 h a 37,13 = 74.260; + 5.740 = 80.000 directos; 10 % = 8.000.
    assert guardado["resumen"] == {
        "directo_eur": 80_000.0,
        "indirectos_eur": 8_000.0,
        "total_eur": 88_000.0,
        "baja_equilibrio": 0.12,
    }
    assert [linea["importe_eur"] for linea in guardado["lineas"]] == [74_260.0, 5_740.0, 8_000.0]
    por_baja = {m["baja"]: m["margen_eur"] for m in guardado["margenes"]}
    assert por_baja[0.1] == 2_000.0
    assert por_baja[0.15] == -3_000.0

    # El precio se guarda con la versión que devolvió el coste: es la misma.
    precio = sesion.patch(
        f"/pursuits/{pid}",
        json={"offer_price_eur": 95_000, "expected_version": guardado["version"]},
    )
    assert precio.status_code == 200, precio.text
    con_precio = sesion.get(f"/pursuits/{pid}/costes").json()
    prevista = con_precio["margenes"][0]
    assert prevista["origen"] == "oferta_prevista"
    assert (prevista["margen_eur"], prevista["margen_pct"]) == (7_000.0, 0.0737)
    cuadro = sesion.get("/pursuits/direccion").json()
    assert cuadro["con_margen_ponderado"] == 1
    assert (
        cuadro["margen_ponderado_eur"]
        == 7000
        * sesion.get("/pursuits/metrics").json()["probabilidades_etapa_usadas"]["identified"]
        / 100
    )
    url = f"/pursuits/{pid}/kit/control"
    revision = sesion.get(url).json()
    guardada = sesion.put(
        url,
        json={
            "revision": 0,
            "huella": revision["huella"],
            "supuesto": {"baja_pct": 15, "rival_pct": 10, "tecnica_rival": 22},
        },
    )
    assert guardada.status_code == 200, guardada.text
    escenario = guardada.json()["historial"][0]["escenario"]
    assert escenario["margen_eur"] == -3000
    assert escenario["tecnica_para_empatar"] is None

    # Otra persona guardó antes: no se pisa.
    conflicto = _guardar(sesion, pid, guardado["version"], lineas=[])
    assert conflicto.status_code == 409, conflicto.text
    assert len(sesion.get(f"/pursuits/{pid}/costes").json()["lineas"]) == 3

    # Solo con los indirectos en % el total es cero: falta el coste directo, no
    # es un margen del 100 %.
    solo_indirectos = _guardar(sesion, pid, con_precio["version"], lineas=_LINEAS[2:]).json()
    assert len(solo_indirectos["lineas"]) == 1
    assert solo_indirectos["resumen"] is None
    assert solo_indirectos["margenes"] == []
    assert sesion.get("/pursuits/direccion").json()["margen_ponderado_eur"] is None

    # Vaciarlo vuelve a «falta el coste».
    sin_lineas = _guardar(sesion, pid, solo_indirectos["version"], lineas=[]).json()
    assert sin_lineas["resumen"] is None
    assert sin_lineas["margenes"] == []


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
    oportunidad = _abrir(sesion, "EXP-IVA")
    coste = _guardar(sesion, oportunidad["id"], oportunidad["version"]).json()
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
    assert metricas["pipeline_sin_importe"] == 1
    assert metricas["pipeline_value_eur"] == 0
    pid = oportunidad["id"]
    precio = sesion.patch(
        f"/pursuits/{pid}",
        json={"offer_price_eur": 125_000, "expected_version": coste["version"]},
    )
    assert precio.status_code == 200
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
        creada = sesion.post(
            "/pursuits",
            json={**parametros, "licitacion_id": lic, "lote_id": lote_id},
        )
        assert creada.status_code == 201, creada.text
        pid = ids[numero] = creada.json()["id"]
        detalle = sesion.get(f"/pursuits/{pid}").json()
        coste = _guardar(sesion, pid, detalle["version"]).json()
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
    assert (
        sesion.patch(
            f"/pursuits/{pid}", json={"offer_price_eur": 100_000.01, "expected_version": version}
        ).status_code
        == 200
    )
    control = sesion.get(f"/pursuits/{pid}/kit/control").json()
    assert any("supera el presupuesto" in b for b in control["bloqueos"])
    enlace = sesion.get("/exports/calendario/enlace").json()
    ics = sesion.client.get(enlace["path"]).text
    assert f"DTSTART:{vencido:%Y%m%dT%H%M%SZ}" in ics
    assert f"DTSTART;VALUE=DATE:{comun:%Y%m%d}" in ics


def test_cu44_el_coste_es_de_la_organizacion_y_no_sale_por_ningun_otro_sitio(
    client,
    api_db,
    tmp_db,
    rol_runtime,  # noqa: F811 -- la RLS solo se ejerce con un rol sin BYPASSRLS
):
    """CU-44 — ni otra organización, ni quien solo lee, ni las salidas del producto."""
    sembrar_licitacion(
        "EXP-SEC", "Reservado", importe_tipo="sin_iva", importe_base_sin_iva=100_000.0
    )
    duena = abrir_sesion("duena-coste@example.com", client)
    lectora = abrir_sesion("lectora-coste@example.com")
    ajena = abrir_sesion("ajena-coste@example.com")
    oid = duena.post("/organizations", json={"name": "Consultora"}).json()["id"]
    alta = duena.post(
        f"/organizations/{oid}/members", json={"email": lectora.email, "role": "viewer"}
    )
    assert alta.status_code == 201, alta.text
    oportunidad = _abrir(duena, "EXP-SEC", oid)
    pid, version = oportunidad["id"], oportunidad["version"]
    suyo = {"organization_id": oid}

    guardado = _guardar(duena, pid, version, **suyo)
    assert guardado.status_code == 200, guardado.text
    version = guardado.json()["version"]

    # Quien solo lee lo ve, pero no lo cambia.
    vista = lectora.get(f"/pursuits/{pid}/costes", params=suyo).json()
    assert len(vista["lineas"]) == 3
    assert _guardar(lectora, pid, version, **suyo).status_code == 403

    # Otra organización, ni por la suya ni pidiendo la ajena.
    assert ajena.get(f"/pursuits/{pid}/costes").status_code == 404
    assert _guardar(ajena, pid, version).status_code == 404
    assert ajena.get(f"/pursuits/{pid}/costes", params=suyo).status_code == 403
    assert _guardar(ajena, pid, version, **suyo).status_code == 403

    from db.database import connect_read

    with connect_read() as conn:
        publicados = conn.execute("SELECT payload_json FROM domain_events").fetchall()

    datos = duena.get("/me/data")
    assert datos.status_code == 200, datos.text
    try:
        with zipfile.ZipFile(io.BytesIO(datos.content)) as z:
            exportados = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
    except zipfile.BadZipFile:
        exportados = datos.text
    pdf = duena.get(f"/pursuits/{pid}/ficha.pdf", params=suyo)
    assert pdf.status_code == 200, pdf.text
    salidas = {
        "detalle e historial": duena.get(f"/pursuits/{pid}", params=suyo).text,
        "tablero": duena.get("/pursuits", params=suyo).text,
        "crm": duena.get("/exports/crm", params=suyo).text,
        "csv": duena.get(
            "/exports/download", params={**suyo, "recurso": "pursuits", "format": "csv"}
        ).text,
        "actividad": duena.get("/pursuits/actividad", params=suyo).text,
        "ficha en pdf": "".join(
            p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf.content)).pages
        ),
        "mis datos": exportados,
        "webhooks": json.dumps([str(fila[0]) for fila in publicados]),
    }
    for nombre, texto in salidas.items():
        assert _CONCEPTO not in texto, nombre
        assert "Pentesting" not in texto, nombre
        assert "37.13" not in texto and "37,13" not in texto, nombre
        assert "88000" not in texto and "88.000" not in texto, nombre
    # El historial sí dice que alguien tocó el coste, sin decir cuánto.
    eventos = duena.get(f"/pursuits/{pid}", params=suyo).json()["events"]
    assert [e["payload"] for e in eventos if e["event_type"] == "pursuit.costs_updated"] == [
        {"lineas": 3}
    ]
