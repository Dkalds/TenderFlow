"""Escenario: lo que el anuncio dice de los lotes, del dinero y de a quién preguntar (CU-55)."""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect
from db.upsert import ContactoOrgano, Licitacion, Lote, replace_lotes, upsert_licitaciones
from tests.escenarios import abrir_sesion
from tests.recorridos import abrir_oportunidad, exigir, mover

pytestmark = pytest.mark.usefixtures("kdf_barato")


def test_cu55_del_filtro_de_fondos_al_aviso_de_lotes_de_mas(client: Any, api_db: Any) -> None:
    """CU-55 — encuentra lo que llega con fondos, lee el límite y el contacto, y no se pasa."""
    comun: dict[str, Any] = {
        "titulo": "Soporte SAP por lotes",
        "tecnologia": "SAP",
        "estado": "PUB",
        "fecha_limite": "2099-01-15T10:00:00+00:00",
    }
    upsert_licitaciones(
        [
            Licitacion(
                id_externo="CON-FONDOS",
                fondos_codigos="EU,PRTR",
                max_lotes_oferta=2,
                contacto=ContactoOrgano("contratacion@ayto.example", "912345678"),
                **comun,
            ),
            Licitacion(id_externo="NO-CONSTA", **comun),
        ]
    )
    replace_lotes("CON-FONDOS", [Lote("CON-FONDOS", n, f"Lote {n}") for n in ("1", "2", "3")])
    sesion = abrir_sesion("cu55@example.com", client)

    items = exigir(sesion.get("/licitaciones/en-plazo"))["items"]
    assert {i["id_externo"]: i["fondos_ue"] for i in items} == {
        "CON-FONDOS": True,
        "NO-CONSTA": None,
    }

    ficha = exigir(sesion.get("/licitaciones/CON-FONDOS"))
    assert (ficha["max_lotes_oferta"], len(ficha["lotes"])) == (2, 3)
    assert ficha["fondos"]["europeos"] is True
    assert ficha["contacto"] == {"email": "contratacion@ayto.example", "telefono": "912345678"}

    with connect() as c:
        lotes = [r[0] for r in c.execute("SELECT id FROM lotes ORDER BY numero").fetchall()]

    def aviso(pursuit_id: int) -> Any:
        return exigir(sesion.get(f"/pursuits/{pursuit_id}"))["limite_lotes"]

    primera, segunda = (
        abrir_oportunidad(sesion, "CON-FONDOS", lote_id=lote)["id"] for lote in lotes[:2]
    )
    assert aviso(primera) is None
    tercera = abrir_oportunidad(sesion, "CON-FONDOS", lote_id=lotes[2])["id"]
    dicho = {"abiertas": 3, "max_oferta": 2, "max_adjudicacion": None}
    assert aviso(primera) == aviso(tercera) == dicho

    # La del expediente entero no es un lote más, ni lleva el aviso.
    assert aviso(abrir_oportunidad(sesion, "CON-FONDOS")["id"]) is None
    assert aviso(primera) == dicho

    mover(sesion, tercera, status="withdrawn", outcome_reason="Solo caben dos")
    assert [aviso(p) for p in (primera, segunda, tercera)] == [None, None, None]
