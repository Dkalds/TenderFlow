"""Escenarios de gobierno de la organización: cómo decide y qué quedó escrito.

Son lo que la consola hace desde Equipo › Método (los pesos del go/no-go)
y Equipo › Actividad (el rastro).
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta

import pytest

from tests.escenarios import abrir_sesion, sembrar_licitacion
from tests.recorridos import abrir_oportunidad, crear_equipo, exigir

pytestmark = pytest.mark.usefixtures("kdf_barato")

_PESOS = "/organizations/go-no-go/weights"


def test_cu06_los_pesos_de_la_organizacion_cambian_la_recomendacion(client, api_db):
    """CU-06 — quien dirige pondera los criterios y la matriz los usa; un lector no.

    Encaje 4 y riesgo 1 con pesos iguales dan 2,5: por debajo del umbral. Si la
    organización decide que el encaje pesa el triple, la misma ficha da 3,25 y
    la recomendación cambia sin tocar las puntuaciones.
    """
    sembrar_licitacion("EXP-PESOS-1", "Soporte de la plataforma de expedientes")
    duena = abrir_sesion("pesos-duena@example.com", client)
    lectora = abrir_sesion("pesos-lectora@example.com")
    oid = crear_equipo(duena, "Preventa de Pruebas", viewer=lectora)
    en = {"organization_id": oid}

    # De partida, los cinco criterios con el mismo peso y el umbral en 3.
    pesos = exigir(duena.get(_PESOS, params=en))
    assert pesos["umbral"] == 3
    iguales = dict.fromkeys(("encaje", "capacidad", "competencia", "rentabilidad", "riesgo"), 1)
    assert {c["criterio"]: c["peso"] for c in pesos["criterios"]} == iguales

    matriz = f"/pursuits/{abrir_oportunidad(duena, 'EXP-PESOS-1', oid)['id']}/go-no-go"
    for criterio, puntuacion in (("encaje", 4), ("riesgo", 1)):
        voto = {"criterio": criterio, "puntuacion": puntuacion}
        puntuada = exigir(duena.put(matriz, params=en, json=voto))
    assert (puntuada["total"], puntuada["recomendacion"]) == (2.5, "no_go")

    # La lectora ve los pesos, pero no los cambia.
    exigir(lectora.get(_PESOS, params=en))
    exigir(lectora.put(_PESOS, params=en, json={"pesos": {"encaje": 9}}), 403)

    # La dueña sube el encaje y solo cambia ese: el resto conserva su peso.
    guardada = exigir(duena.put(_PESOS, params=en, json={"pesos": {"encaje": 3}}))
    assert {c["criterio"]: c["peso"] for c in guardada["criterios"]} == {**iguales, "encaje": 3}

    recalculada = duena.get(matriz, params=en).json()
    assert (recalculada["total"], recalculada["recomendacion"]) == (3.25, "go")


def test_cu06_el_ensayo_avisa_si_no_caben_todas_las_ofertas(client, api_db, monkeypatch):
    """CU-06 — con más ofertas por decidir de las que se ensayan, lo dice."""
    duena = abrir_sesion("truncado-duena@example.com", client)
    oid = crear_equipo(duena, "Preventa con Muchas")
    for ref in ("EXP-TR-1", "EXP-TR-2"):
        sembrar_licitacion(ref, f"Soporte {ref}")
        abrir_oportunidad(duena, ref, oid)

    def ensayar():
        en = {"organization_id": oid}
        return exigir(duena.post("/organizations/go-no-go/efecto", params=en, json={"pesos": {}}))

    todas = ensayar()
    assert (len(todas["ofertas"]), todas["truncado"]) == (2, False)
    monkeypatch.setattr("services.go_no_go_puntuacion._MAX_OFERTAS_EFECTO", 1)
    recortadas = ensayar()
    assert (len(recortadas["ofertas"]), recortadas["truncado"]) == (1, True)


def test_cu06_se_ve_el_efecto_antes_de_guardar_el_corte(client, api_db):
    """CU-06 — ensayar pesos y corte dice qué ofertas pasarían, y no guarda nada."""
    duena = abrir_sesion("efecto-duena@example.com", client)
    oid = crear_equipo(duena, "Preventa de Efectos")
    en = {"organization_id": oid}
    ids = {}
    for ref in ("EXP-EF-1", "EXP-EF-2", "EXP-EF-3"):
        sembrar_licitacion(ref, f"Soporte {ref}")
        ids[ref] = abrir_oportunidad(duena, ref, oid)["id"]
    for ref, puntuacion in (("EXP-EF-1", 3), ("EXP-EF-2", 5)):
        voto = {"criterio": "encaje", "puntuacion": puntuacion}
        exigir(duena.put(f"/pursuits/{ids[ref]}/go-no-go", params=en, json=voto))

    efecto = "/organizations/go-no-go/efecto"
    hoy = exigir(duena.post(efecto, params=en, json={"pesos": {}}))
    # De mayor a menor, y al final la que nadie ha puntuado, que no cuenta como suspensa.
    assert [(o["pursuit_id"], o["total"]) for o in hoy["ofertas"]] == [
        (ids["EXP-EF-2"], 5.0),
        (ids["EXP-EF-1"], 3.0),
        (ids["EXP-EF-3"], None),
    ]
    assert (hoy["umbral"], hoy["puntuadas"], hoy["pasan"]) == (3.0, 2, 2)

    exigente = {"pesos": {}, "umbral": 4}
    assert exigir(duena.post(efecto, params=en, json=exigente))["pasan"] == 1
    assert exigir(duena.get(_PESOS, params=en))["umbral"] == 3
    ajena = abrir_sesion("efecto-ajena@example.com")
    exigir(ajena.post(efecto, params=en, json={"pesos": {}}), 403)

    # Guardado, el corte manda también en la matriz de cada oportunidad.
    assert exigir(duena.put(_PESOS, params=en, json=exigente))["umbral"] == 4
    matriz = exigir(duena.get(f"/pursuits/{ids['EXP-EF-1']}/go-no-go", params=en))
    assert (matriz["umbral"], matriz["recomendacion"]) == (4, "no_go")

    # Un peso negativo se ensaya como se guardaría: cero, y cuenta solo el otro criterio.
    voto = {"criterio": "rentabilidad", "puntuacion": 1}
    exigir(duena.put(f"/pursuits/{ids['EXP-EF-2']}/go-no-go", params=en, json=voto))
    ensayo = exigir(duena.post(efecto, params=en, json={"pesos": {"encaje": -3}}))
    totales = {o["pursuit_id"]: o["total"] for o in ensayo["ofertas"]}
    assert totales[ids["EXP-EF-2"]] == 1.0


def test_cu32_rastro_de_la_organizacion_filtrar_paginar_y_exportar(client, api_db):
    """CU-32 — lo que cambió en la organización, quién lo hizo y llevárselo en CSV."""
    duena = abrir_sesion("rastro-duena@example.com", client)
    colega = abrir_sesion("rastro-colega@example.com")
    oid = crear_equipo(duena, "Auditoría de Pruebas", member=colega)
    nuevos = {"pesos": {"rentabilidad": 2}}
    exigir(duena.put(_PESOS, params={"organization_id": oid}, json=nuevos))
    rastro = f"/organizations/{oid}/audit"

    # Del más reciente al más antiguo, con el actor por id y nunca por correo.
    entradas = exigir(duena.get(rastro))["items"]
    tipos = [e["event_type"] for e in entradas]
    # El cambio de pesos es configuración de la organización: tiene que estar
    # en su rastro aunque se escribiera como `organization:<id>`.
    assert tipos[0] == "go_no_go.weights_updated"
    assert "org.member_added" in tipos
    assert {e["actor_user_id"] for e in entradas} == {duena.user_id}
    assert all(colega.email not in e["detail"] for e in entradas)

    # Página a página por cursor: sin repetir ni saltarse nada.
    primera = duena.get(rastro, params={"limit": 1}).json()
    assert primera["has_more"] is True
    cursor = primera["next_cursor"]
    segunda = duena.get(rastro, params={"limit": 1, "cursor": cursor}).json()
    assert [e["id"] for e in primera["items"] + segunda["items"]] == [e["id"] for e in entradas[:2]]

    # Un rango que no toca hoy no trae nada.
    ayer = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
    assert duena.get(rastro, params={"hasta": ayer}).json()["items"] == []

    # El CSV es la misma página, con el cursor de la siguiente en la cabecera.
    descarga = duena.get(rastro, params={"formato": "csv", "limit": 1})
    assert descarga.status_code == 200, descarga.text
    assert descarga.headers["content-type"].startswith("text/csv")
    assert f"auditoria-org-{oid}.csv" in descarga.headers["content-disposition"]
    assert descarga.headers["x-next-cursor"] == cursor
    assert descarga.text.startswith("\ufeff")
    (fila,) = csv.DictReader(io.StringIO(descarga.text.lstrip("\ufeff")), delimiter=";")
    assert fila["event_type"] == "go_no_go.weights_updated"

    # Llevarse el tablero también deja rastro, con quién lo hizo. Lo que exporta de
    # su organización personal no es del equipo.
    en = {"organization_id": oid}
    assert colega.get("/exports/crm", params=en).status_code == 200
    csv_del_tablero = {**en, "recurso": "pursuits", "format": "csv"}
    assert colega.get("/exports/download", params=csv_del_tablero).status_code == 200
    assert colega.get("/exports/crm").status_code == 200
    descargas = duena.get(rastro, params={"limit": 3}).json()["items"]
    assert [(e["event_type"], e["actor_user_id"]) for e in descargas[:2]] == [
        ("export.downloaded", colega.user_id)
    ] * 2
    assert descargas[2]["event_type"] == "go_no_go.weights_updated"

    # Un miembro que no administra no lo lee.
    exigir(colega.get(rastro), 403)
