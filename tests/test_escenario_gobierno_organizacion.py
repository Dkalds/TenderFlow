"""Escenarios de gobierno de la organización: cómo decide y qué quedó escrito.

Son lo que la consola hace desde Equipo › Organización (los pesos del go/no-go)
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

    # Un miembro que no administra no lo lee.
    exigir(colega.get(rastro), 403)
