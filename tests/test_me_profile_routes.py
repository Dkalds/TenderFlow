"""GET/PUT/DELETE ``/api/v1/me/profile`` y su vista previa: el perfil de scoring del usuario.

Caso de uso: CU-17 (``docs/casos-de-uso.md``).
"""

from __future__ import annotations

import pytest

from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import exigir

PERFIL = {
    "weights": {"afinidad": 50, "importe": 30, "plazo": 20},
    "afinidad_keywords": ["sap", "s/4hana"],
    "importe_min": 50000,
}
# Casi todo el peso en afinidad: con cuatro filas los percentiles de importe
# salen del propio lote, y un reparto 70/30 dejaría el orden a merced de ellos.
PERFIL_DE_PRUEBA = {
    "weights": {"afinidad": 99, "importe": 1},
    "afinidad_keywords": ["consultoría"],
}


@pytest.fixture()
def sesion(client) -> Sesion:
    return abrir_sesion("perfil@example.com", client)


def _perfil(sesion: Sesion) -> dict:
    return exigir(sesion.get("/me/profile"))


def _previsualizar(sesion: Sesion, **params: int) -> dict:
    return exigir(sesion.post("/me/profile/preview", json=PERFIL_DE_PRUEBA, params=params))


def test_el_perfil_empieza_vacio_se_guarda_y_al_borrarlo_vuelve_a_los_defaults(sesion):
    assert _perfil(sesion)["weights"] is None
    assert _perfil(sesion)["visibility"] == "private"

    exigir(sesion.put("/me/profile", json=PERFIL))
    guardado = _perfil(sesion)
    assert {campo: guardado[campo] for campo in PERFIL} == PERFIL

    exigir(sesion.delete("/me/profile"))
    assert _perfil(sesion)["weights"] is None


@pytest.mark.parametrize(
    ("metodo", "ruta"), [("GET", "/me/profile"), ("POST", "/me/profile/preview")]
)
def test_exige_autenticacion(client, metodo, ruta):
    cuerpo = {} if metodo == "POST" else None
    assert client.request(metodo, f"/api/v1{ruta}", json=cuerpo).status_code in (401, 403)


@pytest.fixture()
def radar_vivo(api_db):
    """Cuatro licitaciones vivas; dos hablan de consultoría y dos no."""
    for id_externo, titulo, importe in [
        ("PRV-1", "Servicio de consultoría SAP", 100_000),
        ("PRV-2", "Suministro de mobiliario de oficina", 900_000),
        ("PRV-3", "Consultoría de implantación", 200_000),
        ("PRV-4", "Obras de reforma del edificio", 800_000),
    ]:
        sembrar_licitacion(
            id_externo,
            titulo,
            importe=importe,
            estado="PUB",
            fecha_limite="2999-01-01",
            organo_contratacion=None,
        )


def test_preview_puntua_con_el_perfil_del_cuerpo_y_no_lo_guarda(sesion, radar_vivo):
    body = _previsualizar(sesion)

    assert body["total_scored"] == 4
    assert body["afinidad_origen"] == "perfil"
    primeras = body["opportunities"]
    assert [o["posicion"] for o in primeras] == [1, 2, 3, 4]
    # Con el peso en afinidad, las dos de consultoría pasan delante.
    assert {o["id_externo"] for o in primeras[:2]} == {"PRV-1", "PRV-3"}
    for oportunidad in primeras:
        assert {"score", "band", "score_actual", "posicion_actual"} <= oportunidad.keys()

    # Es una pregunta, no una escritura.
    assert _perfil(sesion)["weights"] is None
    assert _perfil(sesion)["afinidad_keywords"] is None

    # Con límite salen las primeras de esa misma lista.
    assert _previsualizar(sesion, limit=2)["opportunities"] == primeras[:2]


def test_preview_sin_cambios_respecto_al_guardado_no_mueve_nada(sesion, radar_vivo):
    exigir(sesion.put("/me/profile", json=PERFIL_DE_PRUEBA))

    body = _previsualizar(sesion)

    assert body["salen"] == []
    assert len(body["opportunities"]) == 4
    assert all(o["posicion"] == o["posicion_actual"] for o in body["opportunities"])
    assert all(o["score"] == o["score_actual"] for o in body["opportunities"])


def test_preview_rechaza_pesos_que_no_suman_100(sesion):
    """La misma validación que el guardado: lo que no se podría guardar no se prueba."""
    pesos = {"afinidad": 10, "importe": 10, "plazo": 10}
    exigir(sesion.post("/me/profile/preview", json={"weights": pesos}), 422)


def test_preview_sin_universo_devuelve_listas_vacias(sesion):
    assert exigir(sesion.post("/me/profile/preview", json={})) == {
        "opportunities": [],
        "salen": [],
        "total_scored": 0,
        "afinidad_origen": "ninguno",
    }
