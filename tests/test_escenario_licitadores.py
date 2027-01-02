"""Escenario de licitadores: de la ficha del portal del comprador a saber quién perdió.

El portal lo hace un doble con las fichas de ``tests/test_actas_plataforma.py``; lo demás es
la tubería entera: pasada, tablas y API.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

import db.database as db_mod
from db.database import connect
from scraper.actas_plataforma import completar_actas
from tests.escenarios import abrir_sesion, sembrar_licitacion
from tests.recorridos import exigir, sembrar_documento
from tests.test_actas_plataforma import _PSCP, _URL_PSCP, _servir
from tests.test_competitive import insert_contract, resolve

pytestmark = pytest.mark.usefixtures("kdf_barato")

_GANADORA, _PERDEDORA = "ALFA SISTEMES, S.L.", "BETA DADES, S.A."


def test_cu63_de_una_adjudicacion_que_nadie_sigue_a_quien_perdio(client, api_db):
    """CU-63 — quién se presentó, qué ofertó y qué ha perdido una empresa."""
    insert_contract(
        db_mod, "CAT-1", _GANADORA, nif="B11111111", importe=70_000, adjudicado=52_406, n_ofertas=3
    )
    insert_contract(db_mod, "CAT-2", _PERDEDORA, nif="A22222222", importe=9_000, adjudicado=8_000)
    sembrar_licitacion("SIN-ACTA", "Otro contrato", estado="ADJ")
    resolve(db_mod)
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET fuente = 'pscp', url = %s WHERE id_externo = 'CAT-1'",
            (_URL_PSCP,),
        )
    sesion = abrir_sesion("licitadores@example.com", client)
    ficha = "/licitaciones/CAT-1/licitadores"

    # Antes de leer la ficha del portal no se dice que no haya acta: nadie la ha buscado.
    assert exigir(sesion.get(ficha)) == {"estado": "pendiente", "lotes": []}
    # Lo que PLACSP no enlaza en su feed sí se ha buscado.
    assert exigir(sesion.get("/licitaciones/SIN-ACTA/licitadores"))["estado"] == "sin_acta"

    completar_actas(
        "pscp", obtener=_servir(_PSCP), pausa_s=0, ahora=datetime(2027, 1, 4, 20, tzinfo=UTC)
    )

    leido = exigir(sesion.get(ficha))
    assert leido["estado"] == "ok"
    lote = leido["lotes"][0]
    assert [(f["licitador"], f["total"], f["oferta"], f["excluida"]) for f in lote["filas"]] == [
        (_GANADORA, 93.33, 52_406.0, False),
        (_PERDEDORA, 80.0, 61_000.5, False),
        ("GAMMA NUVOL, S.L.", None, None, True),
    ]
    assert (lote["fila_ganadora"], lote["ganadora_es_mayor_puntuacion"]) == (0, False)
    # La cita se abre: la página existe y trae a quien perdió.
    perdedora = lote["filas"][1]
    pagina = exigir(
        sesion.get(
            f"/licitaciones/CAT-1/documentos/{perdedora['documento_id']}"
            f"/paginas/{perdedora['pagina']}"
        )
    )
    assert _PERDEDORA in pagina["texto"]

    # En Competencia, lo que perdió la segunda; la ganadora no ha perdido ese lote.
    def perdidas(nombre: str) -> list[dict[str, object]]:
        mercado = exigir(sesion.get("/analytics/competitors"))
        empresa = next(c["empresa_id"] for c in mercado["competitors"] if c["nombre"] == nombre)
        perfil = exigir(sesion.get(f"/competitive/empresas/{empresa}/perfil"))
        return list(perfil["puntuaciones_acta"]["ultimas_perdidas"])

    (perdida,) = perdidas(_PERDEDORA)
    assert (perdida["licitacion_id"], perdida["lote_numero"]) == ("CAT-1", "1")
    assert perdida["ganadoras"] == [_GANADORA]
    assert (perdida["oferta"], perdida["importe_adjudicado"]) == (61_000.5, 52_406.0)
    assert perdidas(_GANADORA) == []


def test_cu63_un_acta_que_la_plataforma_no_deja_descargar_se_dice(client, api_db):
    """CU-63 — «pendiente» sería mentira: nadie va a poder leerla."""
    sembrar_licitacion("PLACSP-1", "Soporte", estado="ADJ")
    sembrar_documento(
        "PLACSP-1",
        tipo="acta",
        uri="https://contrataciondelestado.es/wps/wcm/connect/acta.pdf",
        status="pending",
    )
    sesion = abrir_sesion("licitadores-wcm@example.com", client)
    ficha = "/licitaciones/PLACSP-1/licitadores"
    assert exigir(sesion.get(ficha))["estado"] == "error"

    sembrar_documento(
        "PLACSP-1",
        tipo="acta",
        uri="https://contrataciondelestado.es/FileSystem/a",
        status="pending",
    )
    assert exigir(sesion.get(ficha))["estado"] == "pendiente"
