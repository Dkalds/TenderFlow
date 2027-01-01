"""Los lotes salen en la ficha y en el export: un multilote no es uno solo con el total."""

from __future__ import annotations

from db.repositories.licitaciones import licitaciones_por_lote
from tests.escenarios import sembrar_licitacion


def test_la_ficha_y_el_export_por_lote_traen_los_lotes_en_orden_numerico(client, auth) -> None:
    from db.database import connect

    sembrar_licitacion("LIC-A-LOTES", "Multilote")
    sembrar_licitacion("LIC-B-SIN", "Lote único implícito")
    with connect() as c:
        for numero in ("10", "2", "1.A", "20260000123", "1"):
            c.execute(
                "INSERT INTO lotes (licitacion_id, numero, titulo, cpv, importe, fecha_limite, "
                "fecha_extraccion) VALUES ('LIC-A-LOTES', %s, 'Soporte', '72000000', 5000, "
                "'2027-01-15T10:00:00+00:00', '2026-09-01')",
                (numero,),
            )

    def lotes(id_externo: str) -> list[dict]:
        respuesta = client.get(f"/api/v1/licitaciones/{id_externo}", headers=auth)
        assert respuesta.status_code == 200, respuesta.text
        return respuesta.json()["lotes"]

    # Como texto, el 10 iría antes del 2; los que no son enteros, o no caben en uno, al final.
    orden = ["1", "2", "10", "1.A", "20260000123"]
    assert [lote["numero"] for lote in lotes("LIC-A-LOTES")] == orden
    primero = lotes("LIC-A-LOTES")[0]
    assert primero["fecha_limite"].startswith("2027-01-15")
    assert {**primero, "titulo": "Soporte", "cpv": "72000000", "importe": 5000.0} == primero
    assert lotes("LIC-B-SIN") == []

    # El export no pierde los expedientes sin lotes, que son la mayoría.
    filas = licitaciones_por_lote(["LIC-A-LOTES", "LIC-B-SIN"])
    assert [(f["id_externo"], f["lote_numero"]) for f in filas] == [
        *(("LIC-A-LOTES", numero) for numero in orden),
        ("LIC-B-SIN", None),
    ]
    descarga = client.get("/api/v1/exports/download?format=csv&por_lote=true", headers=auth)
    assert descarga.status_code == 200, descarga.text
    lineas = [linea.split(";") for linea in descarga.content.decode("utf-8-sig").splitlines()]
    n = lineas[0].index("lote_numero")
    assert [celdas[n] for celdas in lineas[1:] if celdas[0] == "LIC-A-LOTES"] == orden


def test_por_lote_es_opcional_en_el_export() -> None:
    """Añadirlo no puede cambiar lo que reciben los clientes de hoy."""
    from api.app import app

    operacion = app.openapi()["paths"]["/api/v1/exports/download"]["get"]
    param = next(p for p in operacion["parameters"] if p["name"] == "por_lote")
    assert not param.get("required", False)
    assert param["schema"].get("default") is False


def test_la_lista_vacia_no_lanza_consulta() -> None:
    assert licitaciones_por_lote([]) == []
