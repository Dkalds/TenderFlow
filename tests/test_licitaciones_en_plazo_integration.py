"""``GET /licitaciones/en-plazo``: la lista entera de lo que se puede licitar hoy."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from shared.dates import hoy_peninsular
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion

pytestmark = pytest.mark.usefixtures("kdf_barato")


def _dia(dias: int) -> str:
    return f"{(hoy_peninsular() + timedelta(days=dias)).isoformat()}T12:00:00+00:00"


@pytest.fixture()
def sesion(client: Any, api_db: Any) -> Sesion:
    for id_externo, campos in {
        "LEJOS": {"fecha_limite": _dia(40), "importe": 900_000.0, "tipo_contrato": "02"},
        "CERCA": {"fecha_limite": _dia(3), "provincia": "Sevilla", "tipo_contrato": "Serveis"},
        "HOY": {"fecha_limite": _dia(0), "importe": None},
        "AYER": {"fecha_limite": _dia(-1)},
        "ADJUDICADA": {"fecha_limite": _dia(10), "estado": "ADJ"},
        "SIN-PLAZO": {"fecha_limite": None},
    }.items():
        sembrar_licitacion(id_externo, "Mantenimiento SAP", **{"tecnologia": "SAP", **campos})
    # Fuera del universo del producto, como en el listado.
    sembrar_licitacion(
        "OBRA", "Reforma de cubierta", fecha_limite=_dia(5), analysis_universe="pscp_observed"
    )
    return abrir_sesion("en-plazo@example.com", client)


def _items(sesion: Sesion) -> list[dict[str, Any]]:
    respuesta = sesion.get("/licitaciones/en-plazo")
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()["items"]


def test_trae_todo_lo_que_se_puede_licitar_y_nada_mas(sesion: Sesion) -> None:
    items = _items(sesion)
    assert [i["id_externo"] for i in items] == ["HOY", "CERCA", "LEJOS"]
    # Las fuentes escriben el tipo de tres maneras: la lista solo enseña el código.
    assert {i["id_externo"]: i["tipo_contrato"] for i in items} == {
        "HOY": None,
        "CERCA": "2",
        "LEJOS": "2",
    }
    assert items[1]["provincia"] == "Sevilla"


def test_es_el_mismo_conjunto_que_cuenta_el_cursor(sesion: Sesion) -> None:
    cursor = sesion.get(
        "/licitaciones/cursor",
        params={
            "solo_abiertas": "true",
            "cierre_desde": hoy_peninsular().isoformat(),
            "with_total": "true",
        },
    ).json()
    assert cursor["total"] == len(_items(sesion))


def test_el_score_es_el_del_ranking_y_cambia_con_el_perfil(sesion: Sesion) -> None:
    def del_ranking() -> dict[str, tuple[int, str]]:
        filas = sesion.get("/analytics/scoring", params={"ids": "HOY,CERCA,LEJOS"}).json()
        return {o["id_externo"]: (o["score"], o["band"]) for o in filas["opportunities"]}

    antes = {i["id_externo"]: (i["score"], i["band"]) for i in _items(sesion)}
    assert antes == del_ranking()

    # Guardar el perfil no puede dejar la lista con el Score viejo de la caché.
    perfil = sesion.put("/me/profile", json={"importe_min": 1_000_000})
    assert perfil.status_code == 200, perfil.text
    despues = {i["id_externo"]: (i["score"], i["band"]) for i in _items(sesion)}
    assert despues == del_ranking()
    assert despues != antes


def test_sin_score_la_lista_se_sirve_igual(sesion: Sesion, monkeypatch: pytest.MonkeyPatch) -> None:
    def _falla(*_a: object, **_k: object) -> None:
        raise RuntimeError("sin señales")

    monkeypatch.setattr("api.routes.licitaciones.en_plazo.puntuar_lista", _falla)
    items = _items(sesion)
    assert len(items) == 3
    assert {(i["score"], i["band"]) for i in items} == {(None, None)}


def test_no_deja_mirar_con_la_organizacion_de_otro(sesion: Sesion) -> None:
    otra = abrir_sesion("otra@example.com")
    respuesta = sesion.get(
        "/licitaciones/en-plazo", params={"organization_id": otra.organization_id}
    )
    assert respuesta.status_code == 403
