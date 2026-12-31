"""GET/PUT/DELETE ``/api/v1/me/profile`` y su vista previa: el perfil de scoring del usuario.

Caso de uso: CU-17 (``docs/casos-de-uso.md``).
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from db.database import connect
from services.entity_resolution import resolve_all_unlinked
from shared.dates import hoy_peninsular
from tests.empresas_comun import SL, adjudicar, filas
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
    vacia = exigir(sesion.post("/me/profile/preview", json={}))

    assert (vacia["opportunities"], vacia["salen"], vacia["puntos"]) == ([], [], [])
    assert (vacia["total_scored"], vacia["para_ti"]) == (0, 0)
    assert vacia["afinidad_origen"] == "ninguno"


def test_preview_aprende_de_las_fichas_abiertas_y_de_lo_que_salio_en_el_anio(sesion, radar_vivo):
    """Lo que sugiere sale de tus visitas, y una palabra sin abiertas dice si merece alerta."""
    ayer = (hoy_peninsular() - timedelta(days=1)).isoformat()
    sembrar_licitacion(
        "PRV-9",
        "Soporte de SuccessFactors",
        estado="RES",
        fecha_publicacion=ayer,
        fecha_limite=(hoy_peninsular() + timedelta(days=9)).isoformat(),
    )
    for id_externo in ("PRV-3", "PRV-9"):
        exigir(sesion.post(f"/licitaciones/{id_externo}/visita"))
    perfil = {"afinidad_keywords": ["SuccessFactors"]}

    body = exigir(sesion.post("/me/profile/preview", json=perfil))

    assert body["chequeo"] == [
        {
            "codigo": "palabra_sin_abiertas",
            "termino": "SuccessFactors",
            "cuenta": 1,
            "subir_a": None,
            "ejemplos": [],
        }
    ]
    sugeridas = {s["termino"]: s["licitaciones"] for s in body["sugerencias"]["anadir"]}
    assert sugeridas == {"consultoría": 2, "implantación": 1}

    # Con una alerta suya ya no hay nada que afinar.
    exigir(
        sesion.post(
            "/watchlist/rules", json={"nombre": "SuccessFactors", "keyword": "SuccessFactors"}
        ),
        201,
    )
    body = exigir(sesion.post("/me/profile/preview", json=perfil))
    assert body["chequeo"] == []
    assert body["palabras"][0]["con_alerta"] is True


def _encaje(sesion: Sesion, id_externo: str, **perfil: object) -> dict:
    return exigir(
        sesion.post("/me/profile/encaje", params={"licitacion_id": id_externo}, json=perfil)
    )


def test_encaje_dice_por_que_falta_y_que_la_traeria(sesion, radar_vivo):
    falta = _encaje(sesion, "PRV-3", afinidad_keywords=["SAP"])
    assert falta["encaje"] == "sin_coincidencia"
    assert falta["arreglo"] == {"campo": "palabra", "valor": "implantación"}

    encaja = _encaje(sesion, "PRV-3", afinidad_keywords=["SAP", "implantación"])
    assert (encaja["encaje"], encaja["palabras"]) == ("para_ti", ["implantación"])
    assert encaja["fuera"] is None
    assert encaja["pesos"].keys() <= encaja["desglose"].keys()


def test_encaje_dice_por_que_no_puede_salir_en_el_radar(sesion, radar_vivo):
    sembrar_licitacion("PRV-CERRADA", "SAP", estado="RES", fecha_limite="2020-01-01")
    exigir(sesion.post("/radar/dismissals", json={"id_externo": "PRV-1"}), 201)
    exigir(sesion.post("/pursuits", json={"licitacion_id": "PRV-3"}), 201)

    assert _encaje(sesion, "PRV-CERRADA")["fuera"] == "cerrada"
    assert _encaje(sesion, "PRV-1")["fuera"] == "descartada"
    assert _encaje(sesion, "PRV-3")["fuera"] == "con_oportunidad"
    exigir(sesion.post("/me/profile/encaje", params={"licitacion_id": "NO"}, json={}), 404)


def test_propuesta_sale_de_los_contratos_de_la_empresa(sesion):
    for i, (titulo, ccaa, cpv, importe) in enumerate(
        [
            ("Mantenimiento SAP", "Madrid", "72267100", 60_000.0),
            ("Mantenimiento SAP HANA", "Madrid", "72267000", 90_000.0),
            ("Soporte SAP", "Madrid", "72000000", 200_000.0),
            ("Mantenimiento de web", "Aragón", "72267100", 400_000.0),
            ("Consultoría", "Aragón", "72222300", 900_000.0),
        ]
    ):
        adjudicar(f"ADJ-{i}", ("Ejemplo Consultores SL", SL))
        with connect() as c:
            c.execute(
                "UPDATE licitaciones SET titulo = %s, ccaa = %s, cpv = %s, importe = %s, "
                "organo_contratacion = %s WHERE id_externo = %s",
                (titulo, ccaa, cpv, importe, f"Órgano {i % 2}", f"ADJ-{i}"),
            )
            c.execute("UPDATE adjudicaciones SET fecha_adjudicacion = '2021-05-04'")
    resolve_all_unlinked()
    [(empresa_id,)] = filas("SELECT DISTINCT empresa_id FROM adjudicaciones")

    p = exigir(sesion.get("/me/profile/propuesta", params={"empresa_id": empresa_id}))

    assert (p["contratos"], p["organismos"], p["desde"]) == (5, 2, 2021)
    assert p["importe_adjudicado"] == 5_000.0
    # El producto se marca; la palabra amplia, aunque salga igual de veces, no.
    palabras = {w["termino"]: (w["contratos"], w["marcada"]) for w in p["palabras"]}
    assert palabras["SAP"] == (3, True)
    assert palabras["mantenimiento"] == (3, False)
    # 72000000 es toda la informática: no dice nada de esta empresa.
    assert [(c["codigo"], c["contratos"], c["marcada"]) for c in p["cpvs"]] == [
        ("72260000", 3, True),
        ("72220000", 1, True),
    ]
    assert {c["ccaa"]: c["contratos"] for c in p["comunidades"]} == {"Madrid": 3, "Aragón": 2}
    assert (p["importe_min"], p["importe_max"]) == (50_000.0, 750_000.0)
    exigir(sesion.get("/me/profile/propuesta", params={"empresa_id": 999_999}), 404)
