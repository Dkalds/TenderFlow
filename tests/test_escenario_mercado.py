"""Escenario de Mercado: las cifras de una tecnología y las listas que abren (CU-54)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from services.analytics.mercado import ventana
from shared.dates import hoy_peninsular
from tests.escenarios import abrir_sesion, sembrar_licitacion
from tests.recorridos import exigir

pytestmark = pytest.mark.usefixtures("kdf_barato")

CERRADA = {"estado": "ADJ", "fecha_limite": "2020-01-01"}
ORGANO = "Canal de Isabel II"


def _ambito(mercado: dict[str, Any], codigo: str) -> dict[str, Any]:
    (ambito,) = [a for a in mercado["ambitos"] if a["codigo"] == codigo]
    return ambito


def test_cu54_de_las_cifras_a_las_licitaciones(client, api_db):
    """CU-54 — lo que dice de una tecnología y de una comunidad es lo que abre cada enlace."""
    anterior, este, _ = ventana(hoy_peninsular())
    sap = {"tecnologia": "SAP", "ccaa": "Madrid", "organo_contratacion": ORGANO}
    sembrar_licitacion("SAP-1", "ERP", fecha_publicacion=f"{este}", **CERRADA, **sap)
    sembrar_licitacion("SAP-2", "Nóminas", fecha_publicacion=f"{este}", **sap)
    sembrar_licitacion(
        "SAP-3", "S/4HANA", fecha_publicacion=f"{este}", **{**sap, "ccaa": "Galicia"}
    )
    # Un sistema dinámico sigue en plazo mientras dura, aunque conste adjudicado, y que hoy
    # acabe su primera fase no es que cierre pronto.
    sembrar_licitacion(
        "SAP-SDA",
        "SDA de licencias",
        fecha_publicacion=f"{este}",
        fecha_fin=f"{hoy_peninsular() + timedelta(days=900)}",
        sistema_contratacion="sda",
        **{**CERRADA, "fecha_limite": f"{hoy_peninsular()}T12:00:00"},
        **sap,
    )
    # Con la primera fase aún abierta, su plazo es el de esa fase.
    fase = f"{hoy_peninsular() + timedelta(days=5)}"
    sembrar_licitacion(
        "DATOS-SDA",
        "SDA de analítica",
        fecha_publicacion=f"{este}",
        fecha_fin=f"{hoy_peninsular() + timedelta(days=900)}",
        sistema_contratacion="sda",
        tecnologia="DATOS_IA",
        fecha_limite=fase,
    )
    sembrar_licitacion("SAP-0", "El año antes", fecha_publicacion=f"{anterior}", **CERRADA, **sap)
    sembrar_licitacion("GIS-1", "Visor", fecha_publicacion=f"{este}", tecnologia="GIS")
    sembrar_licitacion("PAPEL", "Papelería", fecha_publicacion=f"{este}")
    sesion = abrir_sesion("mercado@example.com", client)

    mercado = exigir(sesion.get("/analytics/mercado"))
    assert mercado["ambitos"][0]["codigo"] == "TODO"
    todo, sap_ = _ambito(mercado, "TODO"), _ambito(mercado, "SAP")
    assert (todo["actual"], todo["en_plazo"]) == (6, 5)
    assert (sap_["anterior"], sap_["actual"], sap_["en_plazo"]) == (1, 4, 3)
    assert sap_["cierran_pronto"] == 0
    assert sap_["organos_principales"][0] == {"organo": ORGANO, "licitaciones": 4}

    # «Ver las N en plazo», del ámbito y de una comunidad.
    en_plazo = exigir(sesion.get("/licitaciones/en-plazo"))["items"]
    (sda,) = [x for x in en_plazo if x["id_externo"] == "DATOS-SDA"]
    assert (sda["fecha_limite"], _ambito(mercado, "DATOS_IA")["cierran_pronto"]) == (fase, 1)
    de_sap = {x["id_externo"]: x["ccaa"] for x in en_plazo if x["tecnologia"] == "SAP"}
    assert de_sap == {"SAP-2": "Madrid", "SAP-3": "Galicia", "SAP-SDA": "Madrid"}
    assert len([x for x in en_plazo if x["tecnologia"]]) == todo["en_plazo"]
    (madrid,) = [c for c in sap_["comunidades"] if c["ccaa"] == "Madrid"]
    assert (madrid["actual"], madrid["en_plazo"]) == (3, 2)

    # El primer órgano de la lista abre su ficha, y sus abiertas son las que trae su enlace.
    ficha = exigir(sesion.get("/organos/ficha", params={"organo": ORGANO}))
    assert ficha["organos"][0]["abiertas"] == len(de_sap)
