"""``GET /licitaciones/en-plazo``: la lista entera de lo que se puede licitar hoy."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from db.database import connect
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


def test_la_provincia_sale_del_codigo_nuts_cuando_no_viene_el_nombre(sesion: Sesion) -> None:
    sembrar_licitacion(
        "BCN", "Soporte SAP", fecha_limite=_dia(60), ccaa="Cataluña", nuts_code="ES511"
    )
    assert _items(sesion)[-1]["provincia"] == "Barcelona"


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


def test_no_llama_caliente_a_lo_que_la_organizacion_no_puede_ganar(
    sesion: Sesion, monkeypatch: pytest.MonkeyPatch
) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitacion_solvencia (licitacion_id, orden, clase, tipo_codigo, "
            "umbral_importe, moneda, fecha_extraccion) "
            "VALUES ('LEJOS', 1, 'economica', '5', 1350000, 'EUR', '2026-09-01')"
        )
    # Todas en la banda más alta: lo que se comprueba es quién la pierde.
    monkeypatch.setattr("services.analytics._scoring_core._band", lambda _score: "Caliente")

    def _bandas() -> dict[str, str]:
        bandas = {i["id_externo"]: i["band"] for i in _items(sesion)}
        ranking = sesion.get("/analytics/scoring", params={"ids": "HOY,CERCA,LEJOS"}).json()
        assert bandas == {o["id_externo"]: o["band"] for o in ranking["opportunities"]}
        return bandas

    assert _bandas()["LEJOS"] == "Caliente"

    # Declarar la facturación lo cambia ya, no cuando caduque la caché.
    declarada = sesion.put(
        f"/organizations/{sesion.organization_id}/capabilities",
        json={"facturacion": [{"ejercicio": 2025, "importe_eur": 100_000}]},
    )
    assert declarada.status_code == 200, declarada.text
    bandas = _bandas()
    assert bandas["CERCA"] == "Caliente"
    assert bandas["LEJOS"] != "Caliente"


def test_el_procedimiento_y_el_importe_van_como_en_el_resto_del_producto(sesion: Sesion) -> None:
    sembrar_licitacion("CERO", "Soporte SAP", fecha_limite=_dia(50), importe=0, procedimiento="01")
    cero = _items(sesion)[-1]
    # «01» y «1» son el mismo procedimiento, y 0 € es que no se publicó.
    assert (cero["id_externo"], cero["procedimiento"], cero["importe"]) == ("CERO", "1", None)


@pytest.mark.parametrize(
    "roto",
    ["services.analytics.scoring._puntuar", "db.repositories.user_profiles.get_user_profile"],
)
def test_sin_score_la_lista_se_sirve_igual_lo_dice_y_no_se_guarda(
    sesion: Sesion, monkeypatch: pytest.MonkeyPatch, roto: str
) -> None:
    def _falla(*_a: object, **_k: object) -> None:
        raise RuntimeError("sin señales")

    with monkeypatch.context() as m:
        m.setattr(roto, _falla)
        cuerpo = sesion.get("/licitaciones/en-plazo").json()
    assert cuerpo["sin_score"] is True
    assert len(cuerpo["items"]) == 3
    assert {(i["score"], i["band"]) for i in cuerpo["items"]} == {(None, None)}

    # Un fallo de un momento no deja la lista sin Score hasta que caduque la caché.
    cuerpo = sesion.get("/licitaciones/en-plazo").json()
    assert cuerpo["sin_score"] is False
    assert None not in {i["score"] for i in cuerpo["items"]}

    # Y la buena sí se guarda: otro fallo después no la toca.
    monkeypatch.setattr(roto, _falla)
    assert sesion.get("/licitaciones/en-plazo").json() == cuerpo


def test_no_deja_mirar_con_la_organizacion_de_otro(sesion: Sesion) -> None:
    otra = abrir_sesion("otra@example.com")
    respuesta = sesion.get(
        "/licitaciones/en-plazo", params={"organization_id": otra.organization_id}
    )
    assert respuesta.status_code == 403
