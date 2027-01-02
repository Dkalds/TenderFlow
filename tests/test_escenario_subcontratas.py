"""Escenario de a quién ofrecerte como subcontrata (CU-61)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.database import Adjudicacion, Licitacion, upsert_licitaciones
from db.upsert import replace_adjudicaciones_batch
from services.entity_resolution import resolve_unlinked_adjudicaciones
from tests.escenarios import abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    declarar_nif,
    exigir,
    hecho,
    sembrar_adjudicacion,
    sembrar_documento,
    sembrar_ficha,
    sembrar_lote,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")

# NIF inventados, con el control correcto.
_PROPIO, _RIVAL, _SOCIA = "B11223344", "A58818501", "A82018474"


def _hace(dias: int) -> str:
    return (datetime.now(UTC).date() - timedelta(days=dias)).isoformat()


def _adjudicado(
    id_externo: str,
    *ganadores: tuple[str, str | None],
    titulo: str = "Mantenimiento de SAP",
    importes: tuple[float, ...] = (500_000.0,),
    hace: int = 10,
    **campos: Any,
) -> None:
    sembrar_licitacion(
        id_externo,
        titulo,
        **{"estado": "RES", "importe": 1_000_000.0, "ccaa": "Madrid", "tecnologia": "SAP"} | campos,
    )
    replace_adjudicaciones_batch(
        {
            id_externo: [
                Adjudicacion(
                    licitacion_id=id_externo,
                    nombre=nombre,
                    nif=nif,
                    importe_adjudicado=importe,
                    fecha_adjudicacion=_hace(hace),
                )
                for nombre, nif in ganadores
                for importe in importes
            ]
        }
    )


def test_cu61_a_quien_ofrecerte_como_subcontrata(client, api_db):
    """CU-61 — lo grande de tu perfil que acaba de ganar otra, sin lo tuyo ni los marcos."""
    rival = ("Rival Grande SA", _RIVAL)
    _adjudicado("LOTES", rival, importes=(200_000.0, 150_000.0), hace=5, duracion_valor=24.0)
    _adjudicado("PLIEGO", rival, hace=20, subcontratacion="40 %. Ver la cláusula 12 del PCAP")
    texto = "Se puede subcontratar hasta el 40 % con aviso previo"
    sembrar_ficha("PLIEGO", subcontracting=[hecho(sembrar_documento("PLIEGO"), texto)])
    _adjudicado("BASADO", rival, hace=30, sistema_contratacion="basado_marco")
    # Tres lotes del mismo importe son tres contratos.
    sembrar_licitacion("IGUALES", "Soporte SAP", importe=1_000_000.0, ccaa="Madrid")
    for numero in "123":
        sembrar_adjudicacion(
            "IGUALES",
            rival[0],
            nif=_RIVAL,
            lote_id=sembrar_lote("IGUALES", numero),
            importe_adjudicado=150_000.0,
            fecha_adjudicacion=_hace(40),
        )

    # Lo que no es una oportunidad de subcontratar.
    _adjudicado("MIO", ("Mi Empresa SL", _PROPIO))
    _adjudicado("MI-UTE", ("UTE Mi Empresa SL - Socia Datos SA", None))
    _adjudicado("UTE-POR-SOCIAS", ("Mi Empresa SL", _PROPIO), ("Socia Datos SA", _SOCIA))
    _adjudicado("MARCO", rival, sistema_contratacion="marco")
    _adjudicado("PEQUENO", rival, importes=(120_000.0,))
    _adjudicado("REPETIDO", rival, importes=(120_000.0, 120_000.0, 120_000.0))
    _adjudicado("IMPOSIBLE", rival, importe=100_000.0)
    _adjudicado("ANTIGUO", rival, hace=120)
    # Y lo que no es de su perfil.
    _adjudicado("OTRO-TEMA", rival, titulo="Cableado de un edificio")
    _adjudicado("OTRA-ZONA", rival, ccaa="Galicia")
    _adjudicado("EXCLUIDA", rival, titulo="Mantenimiento de SAP en un hospital")
    resolve_unlinked_adjudicaciones()

    sesion = abrir_sesion("subcontrata@example.com", client)
    sin_perfil = exigir(sesion.get("/radar/subcontratas"))
    assert (sin_perfil["terminos_perfil"], sin_perfil["items"]) == (0, [])

    # Su importe máximo no aparta lo grande: es justo lo que no puede ganar en solitario.
    perfil = {"afinidad_keywords": ["sap"], "ccaa": ["Madrid"], "importe_max": 200_000}
    exigir(sesion.put("/me/profile", json=perfil | {"excluidas": ["hospital"]}))
    sin_nif = exigir(sesion.get("/radar/subcontratas"))
    assert sin_nif["identidad_conocida"] is False
    assert "MIO" in {item["id_externo"] for item in sin_nif["items"]}

    declarar_nif(sesion, _PROPIO)
    pagina = exigir(sesion.get("/radar/subcontratas"))
    assert pagina["identidad_conocida"] is True
    assert (pagina["importe_minimo"], pagina["dias"], pagina["total"]) == (300_000, 90, 4)
    lotes, pliego, basado, iguales = pagina["items"]
    assert [lotes["id_externo"], pliego["id_externo"], basado["id_externo"]] == [
        "LOTES",
        "PLIEGO",
        "BASADO",
    ]
    assert (iguales["id_externo"], iguales["importe"]) == ("IGUALES", 450_000)
    assert (lotes["empresa"], lotes["importe"]) == ("Rival Grande SA", 350_000)
    assert lotes["empresa_id"] and not lotes["es_ute"]
    assert (lotes["fecha_adjudicacion"], lotes["duracion_valor"]) == (_hace(5), 24)
    assert (lotes["segun_anuncio"], lotes["segun_pliego"]) == (None, None)
    assert pliego["segun_anuncio"] == "40 %. Ver la cláusula 12 del PCAP"
    assert pliego["segun_pliego"] == texto

    corta = exigir(sesion.get("/radar/subcontratas", params={"limit": 1}))
    assert [item["id_externo"] for item in corta["items"]] == ["LOTES"]
    assert corta["total"] == 4


def test_releer_un_expediente_sin_el_dato_no_lo_borra(api_db):
    """El anuncio de adjudicación puede no repetir las condiciones del de licitación."""
    from db.database import connect_read

    for texto in ("30 %", None):
        upsert_licitaciones(
            [Licitacion(id_externo="EXP", titulo="Soporte SAP", subcontratacion=texto)]
        )
    with connect_read() as c:
        guardado = c.execute("SELECT subcontratacion FROM licitaciones").fetchone()
    assert guardado[0] == "30 %"
