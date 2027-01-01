"""Escenario de competencia: del ranking a vigilar a un rival.

Las adjudicaciones las trae la ingesta, así que se siembran con los mismos
ayudantes que ``tests/test_competitive.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

import db.database as db_mod
from tests.escenarios import abrir_sesion
from tests.recorridos import crear_equipo, declarar_nif, exigir, navegador
from tests.test_competitive import insert_contract, resolve

pytestmark = pytest.mark.usefixtures("kdf_barato")


def test_cu18_del_ranking_al_perfil_del_rival_y_a_vigilarlo(client, api_db):
    """CU-18 — quién gana, cómo es el que más gana, y enterarse de lo siguiente que haga."""
    rival_sl, menor_sa = "Rival Consultores SL", "Pequeña Integradora SA"
    insert_contract(db_mod, "CMP-1", rival_sl, nif="B11111111", importe=350e3, adjudicado=300e3)
    insert_contract(
        db_mod,
        "CMP-2",
        rival_sl,
        nif="B11111111",
        importe=210e3,
        adjudicado=200e3,
        ccaa="Galicia",
        fecha_adjudicacion=(datetime.now(UTC) - timedelta(days=5)).strftime("%Y-%m-%d"),
    )
    insert_contract(db_mod, "CMP-3", menor_sa, nif="A22222222", importe=60e3, adjudicado=50e3)
    resolve(db_mod)
    sesion = abrir_sesion("competencia@example.com", client)

    # El ranking ordena por lo adjudicado y reparte la cuota entre todas.
    mercado = exigir(sesion.get("/analytics/competitors"))
    assert [c["nombre"] for c in mercado["competitors"]] == [rival_sl, menor_sa]
    assert (mercado["total_adjudicaciones"], mercado["importe_total"]) == (3, 550_000)
    assert round(sum(c["cuota"] for c in mercado["competitors"])) == 100
    rival = mercado["competitors"][0]
    assert (rival["count"], rival["importe"]) == (2, 500_000)
    empresa = f"/competitive/empresas/{rival['empresa_id']}"

    # Su perfil cuenta lo mismo que el ranking, y dice dónde está en el mercado.
    ficha = exigir(sesion.get(f"{empresa}/perfil"))
    assert ficha["empresa"]["nombre"] == rival_sl
    assert (ficha["totales"]["contratos"], ficha["totales"]["importe_total"]) == (2, 500_000)
    assert (ficha["posicion_mercado"]["rank"], ficha["posicion_mercado"]["empresas"]) == (1, 2)
    assert ficha["totales"]["territorios"] == 2

    # Y sus adjudicaciones, la más reciente primero.
    contratos = sesion.get(f"{empresa}/adjudicaciones").json()
    assert [c["licitacion_id"] for c in contratos["items"]] == ["CMP-2", "CMP-1"]
    assert contratos["total"] == ficha["totales"]["contratos"]

    # Vigilarlo trae lo que ha hecho en el último mes, explicado.
    vigiladas = "/competitive/watchlist"
    assert sesion.get(vigiladas).json()["items"] == []
    exigir(sesion.post(vigiladas, json={"empresa_id": rival["empresa_id"]}), 201)
    (entrada,) = sesion.get(vigiladas).json()["items"]
    assert entrada["nombre_canonico"] == rival_sl

    movimientos = sesion.get(f"{vigiladas}/movimientos", params={"dias": 30}).json()
    assert [(e["nombre"], e["adjudicaciones"]) for e in movimientos["empresas"]] == [(rival_sl, 1)]
    (senal,) = movimientos["senales"]
    assert (senal["tipo"], senal["licitacion_id"]) == ("nueva_ccaa", "CMP-2")

    # Otra persona no hereda la vigilancia.
    assert abrir_sesion("otra-competencia@example.com").get(vigiladas).json()["items"] == []

    exigir(sesion.delete(f"{vigiladas}/{rival['empresa_id']}"))
    assert sesion.get(vigiladas).json()["items"] == []
    assert sesion.get(f"{vigiladas}/movimientos").json()["empresas"] == []


def test_cu18_cualquiera_del_equipo_sabe_cual_es_su_empresa(client, api_db):
    """CU-18 — declarar el NIF señala la propia entre las que ganan, también a quien solo lee."""
    insert_contract(db_mod, "MIA-1", "Empresa de Pruebas SL", nif="B12345674")
    insert_contract(db_mod, "MIA-2", "Rival SL", nif="B11111111")
    resolve(db_mod)
    duena = abrir_sesion("mia-duena@example.com", client)
    lectora = abrir_sesion("mia-lectora@example.com")
    oid = crear_equipo(duena, "Otro nombre", viewer=lectora)
    exigir(lectora.get(f"/organizations/{oid}/nifs"), 403)

    def quien_soy() -> tuple[list[int], bool]:
        ajustes = exigir(lectora.get(f"/organizations/{oid}/settings"))
        return ajustes["empresas_propias"], ajustes["sin_nif_propio"]

    assert quien_soy() == ([], True)
    declarar_nif(duena, "B12345674", oid)
    mercado = exigir(lectora.get("/analytics/competitors"))["competitors"]
    (mia,) = [c for c in mercado if c["nombre"] == "Empresa de Pruebas SL"]
    assert quien_soy() == ([mia["empresa_id"]], False)
    # Guardar los ajustes devuelve lo mismo: la consola se queda con esa respuesta.
    guardado = exigir(duena.put(f"/organizations/{oid}/settings", json={"tecnologias": ["SAP"]}))
    assert guardado["empresas_propias"] == [mia["empresa_id"]]

    # Con un NIF que no ha ganado nada se sabe quién es, y que no está entre ellas.
    declarar_nif(duena, "A28000008", oid)
    assert quien_soy() == ([], False)


def test_cu18_darse_de_baja_del_correo_de_empresas_vigiladas(client, api_db, monkeypatch):
    """CU-18 — el enlace del correo lo apaga sin iniciar sesión, y solo ese."""
    from observability.mailer import ResultadoEnvio
    from scheduler.competitor_alerts import check_and_notify

    monkeypatch.setattr("config.settings.CORS_ALLOWED_ORIGINS", "https://app.example.test")
    mensajes = []
    monkeypatch.setattr(
        "observability.mailer.enviar",
        lambda mensaje: mensajes.append(mensaje) or ResultadoEnvio(ok=True),
    )
    hoy = datetime.now(UTC).date().isoformat()
    insert_contract(db_mod, "BAJA-1", "Rival SL", nif="B11111111", fecha_adjudicacion=hoy)
    resolve(db_mod)
    sesion = abrir_sesion("baja-vigiladas@example.com", client)
    empresa_id = sesion.get("/analytics/competitors").json()["competitors"][0]["empresa_id"]
    alta = {"empresa_id": empresa_id, "frequency": "immediate"}
    exigir(sesion.post("/competitive/watchlist", json=alta), 201)

    assert check_and_notify() == 1
    (mensaje,) = mensajes
    url = mensaje.unsubscribe_url
    assert url.startswith("https://app.example.test/api/v1/notifications/baja?")
    assert url in mensaje.text
    assert url.replace("&", "&amp;") in mensaje.html

    # Desde el correo, en un navegador donde nadie ha entrado.
    ruta = url.removeprefix("https://app.example.test")
    sin_sesion = navegador()
    pulsado = sin_sesion.get(ruta, follow_redirects=False)
    assert pulsado.status_code == 303, pulsado.text
    # Abrirlo solo lleva a la página que pregunta: también lo abren los filtros de correo.
    consulta = ruta.partition("?")[2]
    assert pulsado.headers["location"] == f"https://app.example.test/baja-correo?{consulta}"
    assert sesion.get("/me/notification-preferences").json()["items"] == []

    # Su botón, y el «un clic» del cliente de correo, son este POST.
    exigir(sin_sesion.post(ruta))
    ajustes = sesion.get("/me/notification-preferences").json()
    assert [(p["tipo"], p["canal"], p["frecuencia"]) for p in ajustes["items"]] == [
        ("empresas_vigiladas", "email", "off")
    ]
    assert "empresas_vigiladas" in {t["tipo"] for t in ajustes["tipos"]}
    assert len(sesion.get("/competitive/watchlist").json()["items"]) == 1

    insert_contract(db_mod, "BAJA-2", "Rival SL", nif="B11111111", fecha_adjudicacion=hoy)
    resolve(db_mod)
    assert check_and_notify() == 0
    assert len(mensajes) == 1


def test_cu18_de_la_concentracion_del_segmento_a_la_baja_de_referencia(client, api_db):
    """CU-18 — qué segmento está concentrado, quién se lo reparte y a qué baja se gana.

    Es el recorrido de «Mercado por segmento» en Competencia: el HHI ordena los
    segmentos, la cuota dice quién manda en el elegido y la baja de referencia,
    cuánto se rebajó para ganarlo. Las tres cifras miden el mismo universo.
    """
    # CPV 72: una empresa con casi todo. CPV 48: tres a partes iguales.
    insert_contract(db_mod, "SEG-72-1", "Dominante SL", importe=500_000.0, adjudicado=400_000.0)
    insert_contract(db_mod, "SEG-72-2", "Dominante SL", importe=250_000.0, adjudicado=200_000.0)
    insert_contract(db_mod, "SEG-72-3", "Menor SA", importe=40_000.0, adjudicado=36_000.0)
    en_48 = {"cpv": "48000000", "organo": "Diputación Z", "importe": 125_000.0}
    for i, nombre in enumerate(("Uno SL", "Dos SL", "Tres SL")):
        insert_contract(db_mod, f"SEG-48-{i}", nombre, adjudicado=100_000.0, **en_48)
    resolve(db_mod)
    sesion = abrir_sesion("segmentos@example.com", client)

    # El más concentrado primero; el reparto a tercios es exactamente 3.333.
    concentracion = {"segment_by": "cpv", "min_contratos": 1}
    s72, s48 = exigir(sesion.get("/competitive/hhi", params=concentracion))["items"]
    assert (s72["segmento"], s48["segmento"]) == ("72", "48")
    assert s72["hhi"] > 2500
    assert round(s48["hhi"]) == 3333
    assert (s72["empresas"], s72["contratos"]) == (2, 3)

    # Quién se reparte el segmento 72, con su cuota sobre ese segmento.
    cuota = exigir(sesion.get("/competitive/cuota", params={"cpv": "72", "limit": 10}))
    reparto = [(c["empresa"], c["contratos"], c["cuota_pct"]) for c in cuota["items"]]
    assert reparto == [("Dominante SL", 2, 94.34), ("Menor SA", 1, 5.66)]
    assert cuota["scope"]["filters"] == {"cpv_prefix": "72"}
    assert cuota["scope"]["denominator_records"] == 3

    # A qué baja se gana ahí: 20 % y 10 %, y sobre qué base de importe.
    ref = exigir(sesion.get("/competitive/bajas/referencia", params={"cpv": "72"}))
    assert (ref["contratos"], ref["baja_min_pct"], ref["baja_max_pct"]) == (3, 10, 20)
    assert ref["base"] == "mixta"

    # Y por órgano, las bajas del ámbito con su masa mínima.
    por_grupo = {"group_by": "organo", "min_contratos": 3}
    bajas = exigir(sesion.get("/competitive/bajas", params=por_grupo))
    por_organo = {b["grupo"]: b for b in bajas["items"]}
    assert set(por_organo) == {"Ministerio X", "Diputación Z"}
    assert por_organo["Diputación Z"]["baja_media_pct"] == 20
    assert bajas["base"] == "mixta"
