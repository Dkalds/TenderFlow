"""Escenarios de búsqueda, seguimiento y alertas."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator
from datetime import date, timedelta

import pytest

from db.database import connect
from db.feature_flags import set_flag
from tests.escenarios import abrir_sesion, sembrar_licitacion
from tests.recorridos import exigir
from tests.semilla_ficha import contrato, sap

pytestmark = pytest.mark.usefixtures("kdf_barato")


def _sembrar_mercado() -> None:
    """Dos expedientes de software, ya clasificados, y una obra sin tecnología."""
    for id_externo, titulo, cpv, importe, ccaa, tecnologia in (
        ("EXP-SEG-SAP", "Implantación SAP S/4HANA", "72000000", 400_000.0, "Madrid", "SAP"),
        ("EXP-SEG-ORACLE", "Mantenimiento Oracle", "72500000", 30_000.0, "Madrid", "Oracle"),
        ("EXP-SEG-OBRA", "Reforma de cubierta", "45000000", 900_000.0, "Galicia", None),
    ):
        sembrar_licitacion(
            id_externo, titulo, cpv=cpv, importe=importe, ccaa=ccaa, tecnologia=tecnologia
        )


def test_cu02_buscar_filtrar_y_abrir_la_ficha(client, api_db):
    """CU-02 — de la búsqueda a la ficha del expediente."""
    _sembrar_mercado()
    sesion = abrir_sesion("busca@example.com", client)

    # El universo de la búsqueda es lo clasificado: la obra sin tecnología no entra.
    todo = sesion.post("/licitaciones/search", json={"with_total": True})
    assert todo.status_code == 200, todo.text
    assert todo.json()["total"] == 2
    assert {i["id_externo"] for i in todo.json()["items"]} == {"EXP-SEG-SAP", "EXP-SEG-ORACLE"}

    por_texto = sesion.post("/licitaciones/search", json={"q": "SAP", "with_total": True}).json()
    assert [i["id_externo"] for i in por_texto["items"]] == ["EXP-SEG-SAP"]

    por_ambito = sesion.post(
        "/licitaciones/search",
        json={"ccaa": ["Madrid"], "importe_min": 100_000, "with_total": True},
    ).json()
    assert [i["id_externo"] for i in por_ambito["items"]] == ["EXP-SEG-SAP"]

    # Un filtro que no casa con nada devuelve cero, no un error.
    nada = sesion.post("/licitaciones/search", json={"q": "zzzinexistente", "with_total": True})
    assert nada.status_code == 200
    assert nada.json()["items"] == []

    ficha = sesion.get("/licitaciones/EXP-SEG-SAP")
    assert ficha.status_code == 200, ficha.text
    assert ficha.json()["titulo"] == "Implantación SAP S/4HANA"
    assert sesion.get("/licitaciones/EXP-NO-EXISTE").status_code == 404


def test_cu03_seguir_un_expediente_anotarlo_y_dejar_de_seguirlo(client, api_db):
    """CU-03 — el favorito con su nota, y la lista privada de cada persona."""
    _sembrar_mercado()
    sesion = abrir_sesion("sigue@example.com", client)

    assert sesion.get("/watchlist/items").json()["items"] == []
    seguido = sesion.post("/watchlist/items", json={"id_externo": "EXP-SEG-SAP"})
    assert seguido.status_code == 201, seguido.text

    nota = sesion.put("/watchlist/items/EXP-SEG-SAP/nota", json={"nota": "Llamar al cliente"})
    assert nota.status_code == 200, nota.text

    (item,) = sesion.get("/watchlist/items").json()["items"]
    assert item["id_externo"] == "EXP-SEG-SAP"
    assert item["titulo"] == "Implantación SAP S/4HANA"
    assert item["nota"] == "Llamar al cliente"

    # Otra persona no ve lo que sigue la primera.
    otra = abrir_sesion("otra-sigue@example.com")
    assert otra.get("/watchlist/items").json()["items"] == []

    assert sesion.delete("/watchlist/items/EXP-SEG-SAP").status_code == 204
    assert sesion.get("/watchlist/items").json()["items"] == []

    # «Deshacer»: la pantalla la vuelve a seguir y le repone la nota.
    assert sesion.post("/watchlist/items", json={"id_externo": "EXP-SEG-SAP"}).status_code == 201
    sesion.put("/watchlist/items/EXP-SEG-SAP/nota", json={"nota": "Llamar al cliente"})
    (repuesto,) = sesion.get("/watchlist/items").json()["items"]
    assert repuesto["nota"] == "Llamar al cliente"
    assert repuesto["organo_contratacion"] == item["organo_contratacion"] is not None


def test_cu04_regla_de_alerta_de_la_vista_previa_a_los_avisos(client, api_db):
    """CU-04 — probar una regla, guardarla, ver qué casa, afinarla y borrarla."""
    _sembrar_mercado()
    sesion = abrir_sesion("alertas@example.com", client)

    # La vista previa cuenta antes de guardar nada.
    previa = sesion.post("/watchlist/rules/preview", json={"cpv": "72"})
    assert previa.status_code == 200, previa.text
    assert previa.json()["total"] == 2
    assert sesion.get("/watchlist/rules").json()["items"] == []

    creada = sesion.post(
        "/watchlist/rules", json={"nombre": "Software", "cpv": "72", "frequency": "daily"}
    )
    assert creada.status_code == 201, creada.text
    rid = creada.json()["id"]

    # Lo que la regla casa es lo que la vista previa prometió.
    casan = sesion.get(f"/watchlist/rules/{rid}/matches").json()
    assert casan["total"] == previa.json()["total"]
    assert {m["id_externo"] for m in casan["items"]} == {"EXP-SEG-SAP", "EXP-SEG-ORACLE"}
    (regla,) = sesion.get("/watchlist/rules").json()["items"]
    assert regla["match_count"] == 2

    # Afinarla estrecha el resultado.
    afinada = sesion.put(f"/watchlist/rules/{rid}", json={"cpv": "72", "min_importe": 100_000})
    assert afinada.status_code == 200, afinada.text
    casan = sesion.get(f"/watchlist/rules/{rid}/matches").json()
    assert [m["id_externo"] for m in casan["items"]] == ["EXP-SEG-SAP"]

    # Un expediente nuevo que casa aparece sin tocar la regla, y aunque se publicara
    # hace semanas dice cuándo llegó: con eso la pantalla lo marca como nuevo.
    llegada = "2026-09-25T08:00:00+00:00"
    sembrar_licitacion(
        "EXP-SEG-NUEVO",
        "Evolutivo SAP BW",
        cpv="72200000",
        importe=150_000.0,
        primera_extraccion=llegada,
    )
    casan = sesion.get(f"/watchlist/rules/{rid}/matches").json()
    llegadas = {m["id_externo"]: m["primera_extraccion"] for m in casan["items"]}
    assert set(llegadas) == {"EXP-SEG-SAP", "EXP-SEG-NUEVO"}
    assert llegadas["EXP-SEG-NUEVO"] == llegada

    assert sesion.delete(f"/watchlist/rules/{rid}").status_code == 200
    assert sesion.get("/watchlist/rules").json()["items"] == []
    assert sesion.get(f"/watchlist/rules/{rid}/matches").status_code == 404


def test_cu04_de_mi_ambito_a_una_regla_escrita_en_una_frase(client, api_db):
    """CU-04 — ver qué área nadie mira, escribir la regla y saber qué se acaba en su mercado."""
    _sembrar_mercado()
    hoy = date.today()
    sembrar_licitacion(
        "EXP-SEG-ACABA",
        "Soporte SAP",
        estado="ADJ",
        ccaa="Madrid",
        tecnologia="SAP",
        fecha_limite=None,
        fecha_fin=(hoy + timedelta(days=90)).isoformat(),
        analysis_universe="technology_observed",
    )
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
            " fecha_extraccion) VALUES ('EXP-SEG-ACABA', 'Incumbente SA', 120000, '2026-09-01')"
        )
    ana = abrir_sesion("frase@example.com", client)
    exigir(
        ana.put(
            f"/organizations/{ana.organization_id}/settings",
            json={"tecnologias": ["SAP", "SALESFORCE"]},
        )
    )
    for regla in exigir(ana.get("/watchlist/rules"))["items"]:
        exigir(ana.delete(f"/watchlist/rules/{regla['id']}"))

    # Nadie mira nada: su ámbito se ofrece entero, con lo que hay abierto en cada área.
    sin_vigilar = exigir(ana.get("/watchlist/rules"))["sugeridas"]
    assert {(s["tecnologia"], s["match_count"]) for s in sin_vigilar} == {
        ("SAP", 1),
        ("SALESFORCE", 0),
    }
    assert exigir(ana.get("/watchlist/rules/vencimientos")) == {"items": [], "total": 0}

    previa = exigir(
        ana.post("/watchlist/rules/preview", json={"frase": "SAP en Madrid de más de 100K"})
    )
    assert (previa["total"], [m["id_externo"] for m in previa["muestra"]]) == (1, ["EXP-SEG-SAP"])
    assert previa["media_semanal"] == sum(s["n"] for s in previa["serie_semanal"]) / 8
    criterios = {
        campo: previa["regla"][campo] for campo in ("keyword", "tecnologia", "ccaa", "min_importe")
    }
    assert criterios == {
        "keyword": None,
        "tecnologia": "SAP",
        "ccaa": "Madrid",
        "min_importe": 100_000.0,
    }

    # Lo entendido se guarda tal cual, y esa área deja de ofrecerse.
    exigir(ana.post("/watchlist/rules", json=criterios), 201)
    listado = exigir(ana.get("/watchlist/rules"))
    assert [r["match_count"] for r in listado["items"]] == [previa["total"]]
    assert [s["tecnologia"] for s in listado["sugeridas"]] == ["SALESFORCE"]

    vence = exigir(ana.get("/watchlist/rules/vencimientos"))
    assert vence["total"] == 1
    assert (vence["items"][0]["licitacion_id"], vence["items"][0]["empresas"]) == (
        "EXP-SEG-ACABA",
        ["Incumbente SA"],
    )

    # Una frase sin criterios no promete el mercado entero.
    vacia = exigir(ana.post("/watchlist/rules/preview", json={"frase": "licitaciones"}))
    assert (vacia["total"], vacia["regla"]) == (0, None)
    exigir(
        ana.post("/watchlist/rules/preview", json={"frase": "SAP de más de 500K hasta 100K"}), 422
    )


def test_cu04_simular_omitidas_distingue_llegadas_tardias_y_no_guarda(client, api_db):
    """CU-04 — probar una regla contra adjudicaciones de un rival sin cambiarla."""
    from datetime import timedelta

    import db.database as db
    from shared.dates import hoy_peninsular
    from tests.test_competitive import insert_contract, resolve

    hoy = hoy_peninsular()
    publicada = (hoy - timedelta(days=20)).isoformat()
    cierre = (hoy - timedelta(days=6)).isoformat() + "T10:00:00Z"
    for lic, entrada in (("RECUPERABLE", publicada), ("TARDIA", cierre)):
        insert_contract(
            db, lic, "Rival SL", nif="B11111111", fecha_adjudicacion=hoy.isoformat(), ccaa="Madrid"
        )
        with db.connect() as conn:
            conn.execute(
                "UPDATE licitaciones SET estado='ADJ', fecha_publicacion=%s, fecha_limite=%s, "
                "primera_extraccion=%s WHERE id_externo=%s",
                (publicada, cierre, entrada, lic),
            )
    resolve(db)
    sesion = abrir_sesion("simulacion@example.com", client)
    rival = sesion.get("/analytics/competitors").json()["competitors"][0]
    vigilada = sesion.post("/competitive/watchlist", json={"empresa_id": rival["empresa_id"]})
    assert vigilada.status_code == 201
    regla = sesion.post("/watchlist/rules", json={"ccaa": "Galicia", "cpv": "72"}).json()["id"]
    url = f"/watchlist/rules/preview?comparar_regla_id={regla}"
    propuesta = {"cpv": "72", "plazo_min_dias": 10}
    previa = sesion.post(url, json=propuesta)
    assert previa.status_code == 200, previa.text
    revision = previa.json()["revision"]
    assert revision["analizadas"] == 2
    assert revision["recuperadas"] == 1
    assert revision["media_semanal_actual"] == 0
    assert revision["media_semanal_simulada"] == 2 / 8
    casos = {i["id_externo"]: i for i in revision["omitidas"]}
    assert casos["TARDIA"]["llegada_tardia"] is True
    assert casos["RECUPERABLE"]["exclusiones"] == ["Comunidad: Galicia"]
    assert casos["RECUPERABLE"]["exclusiones_simuladas"] == []
    assert sesion.get("/watchlist/rules").json()["items"][0]["ccaa"] == "Galicia"
    otra = abrir_sesion("otra-simulacion@example.com")
    assert otra.post(url, json=propuesta).status_code == 404

    # Al revés, estrechar una alerta avisa de la adjudicación que dejaría de llegar;
    # la tardía no cuenta: con la regla guardada tampoco se avisó a tiempo.
    amplia = sesion.post("/watchlist/rules", json={"cpv": "72"}).json()["id"]
    estrecha = sesion.post(
        f"/watchlist/rules/preview?comparar_regla_id={amplia}",
        json={"cpv": "72", "ccaa": "Galicia"},
    ).json()["revision"]
    assert (estrecha["perdidas"], estrecha["recuperadas"]) == (1, 0)


def test_cu04_alerta_por_defecto_al_guardar_el_ambito(client, api_db):
    """CU-04 — guardar las tecnologías de la organización deja una alerta editable."""
    _sembrar_mercado()
    sesion = abrir_sesion("ambito@example.com", client)
    ajustes = f"/organizations/{sesion.organization_id}/settings"
    assert sesion.get("/watchlist/rules").json()["items"] == []

    guardado = sesion.put(ajustes, json={"tecnologias": ["SAP"], "ccaas": ["Madrid"]})
    assert guardado.status_code == 200, guardado.text

    # La alerta aparece en Mi Watchlist, diaria y con el correo de quien guardó.
    (regla,) = sesion.get("/watchlist/rules").json()["items"]
    assert (regla["tecnologia"], regla["ccaa"]) == ("SAP", "Madrid")
    assert regla["frequency"] == "daily"
    assert regla["email"] == "ambito@example.com"
    casan = sesion.get(f"/watchlist/rules/{regla['id']}/matches").json()
    assert [m["id_externo"] for m in casan["items"]] == ["EXP-SEG-SAP"]

    # Se edita como cualquier otra, y volver a guardar el ámbito no la duplica.
    editada = sesion.put(
        f"/watchlist/rules/{regla['id']}",
        json={"nombre": "SAP en Madrid", "tecnologia": "SAP", "frequency": "weekly"},
    )
    assert editada.status_code == 200, editada.text
    assert sesion.put(ajustes, json={"tecnologias": ["SAP", "ORACLE"]}).status_code == 200
    (regla,) = sesion.get("/watchlist/rules").json()["items"]
    assert (regla["nombre"], regla["frequency"]) == ("SAP en Madrid", "weekly")

    # Borrarla es la baja: no vuelve al guardar otra vez.
    assert sesion.delete(f"/watchlist/rules/{regla['id']}").status_code == 200
    assert sesion.put(ajustes, json={"tecnologias": ["SAP"]}).status_code == 200
    assert sesion.get("/watchlist/rules").json()["items"] == []


def test_cu09_vista_guardada_sobrevive_y_se_borra(client, api_db):
    """CU-09 — guardar un ámbito con nombre, recuperarlo tal cual y borrarlo."""
    sesion = abrir_sesion("vistas@example.com", client)
    ambito = {"ccaa": ["Madrid"], "tecnologia": ["SAP"], "importe_min": 100000}

    guardada = sesion.post(
        "/saved-filters", json={"name": "Madrid SAP", "filters_json": json.dumps(ambito)}
    )
    assert guardada.status_code == 201, guardada.text

    (vista,) = sesion.get("/saved-filters").json()["items"]
    assert vista["name"] == "Madrid SAP"
    assert json.loads(vista["filters_json"]) == ambito

    # Es privada: otra persona no la encuentra.
    otra = abrir_sesion("otra-vistas@example.com")
    assert otra.get("/saved-filters").json()["items"] == []

    assert sesion.delete(f"/saved-filters/{vista['id']}").status_code == 200
    assert sesion.get("/saved-filters").json()["items"] == []


def test_cu10_descartar_del_radar_y_deshacerlo(client, api_db):
    """CU-10 — lo descartado deja de proponerse hasta que se restaura."""
    _sembrar_mercado()
    sesion = abrir_sesion("radar@example.com", client)

    assert sesion.get("/radar/dismissals").json()["ids"] == []
    descartada = sesion.post(
        "/radar/dismissals", json={"id_externo": "EXP-SEG-OBRA", "score": 12, "banda": "Descarte"}
    )
    assert descartada.status_code == 201, descartada.text
    assert descartada.json()["ids"] == ["EXP-SEG-OBRA"]

    # Descartar dos veces no duplica.
    assert sesion.post("/radar/dismissals", json={"id_externo": "EXP-SEG-OBRA"}).status_code == 201
    assert sesion.get("/radar/dismissals").json()["ids"] == ["EXP-SEG-OBRA"]

    assert sesion.delete("/radar/dismissals/EXP-SEG-OBRA").status_code == 204
    assert sesion.get("/radar/dismissals").json()["ids"] == []


def test_cu10_descartes_independientes_y_revision_del_equipo(client, api_db, monkeypatch):
    """CU-10 — un cambio avisa sin reabrir; cada ámbito conserva su decisión."""
    from config import settings
    from db import radar_dismissals
    from db.database import connect
    from db.repositories import agenda, follows
    from db.repositories.organizations import OrganizationRepository

    _sembrar_mercado()
    responsable = abrir_sesion("responsable-radar@example.com", client)
    colega = abrir_sesion("colega-radar@example.com")
    orgs = OrganizationRepository()
    org = orgs.create_organization("Consultoría", responsable.user_id)["id"]
    orgs.add_membership(org, colega.user_id, "member")
    ruta = "/radar/dismissals"
    lic = "EXP-SEG-SAP"
    baja = f"{ruta}/{lic}"
    alcance = {"organization_id": org}
    datos = {"id_externo": lic, "desglose": {"afinidad": 7}}
    assert responsable.post(ruta, json=datos).status_code == 201
    temporal = {**datos, "accion": "silenciar", "dias": 1}
    assert responsable.post(ruta, json=temporal).status_code == 409
    assert responsable.get(ruta, params=alcance).json()["ids"] == []
    assert responsable.post(ruta, json={**datos, **alcance}).status_code == 201
    assert colega.get(ruta, params=alcance).json()["historial"] == []
    assert responsable.delete(baja, params=alcance).status_code == 204
    personal = responsable.get(ruta).json()
    assert personal["ids"] == [lic]
    assert personal["historial"][0]["hasta"] is None
    assert radar_dismissals.descartes_con_desglose(org) == []
    equipo = {**datos, **alcance, "equipo": True, "motivo": "Plazo corto", "revisar_si": "plazo"}
    assert colega.post(ruta, json=equipo).status_code == 403
    alta = responsable.post(ruta, json=equipo)
    assert alta.status_code == 201, alta.text
    assert alta.json()["historial"][0]["cambio"] is False
    assert radar_dismissals.descartes_con_desglose(org) == ['{"afinidad": 7.0}']
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET fecha_limite = '2099-12-01' WHERE id_externo = %s", (lic,)
        )
    for flag in (True, False):
        monkeypatch.setattr(settings, "FOLLOWS_LECTURA", flag)
        vista = colega.get(ruta, params=alcance).json()
        assert vista["ids"] == [lic]
        (decision,) = vista["historial"]
        assert decision["cambio"] and decision["vigente"]
        assert decision["titulo"] == "Implantación SAP S/4HANA"
        assert decision["motivo"] == "Plazo corto"
        assert lic not in {
            d["id_externo"]
            for d in agenda.signal_rows([], organization_id=org, user_id=colega.user_id)
        }
    assert not follows.paridad_con_origen(*follows.PARES_DE_ORIGEN[-1])["faltan"]
    assert colega.delete(baja, params={**alcance, "equipo": True}).status_code == 403
    assert colega.delete(baja, params=alcance).status_code == 404
    assert responsable.delete(baja, params={**alcance, "equipo": True}).status_code == 204
    vista = colega.get(ruta, params=alcance).json()
    assert vista["ids"] == []
    assert vista["historial"][0]["restaurado_por"] == responsable.user_id
    personal = responsable.get(ruta).json()
    assert personal["ids"] == [lic]
    assert personal["historial"][0]["cambio"] is False


def test_cu23_el_investigador_entiende_la_frase_y_ensena_donde_casa(client, api_db):
    """CU-23 — de una frase escrita como se habla a la ficha del expediente."""
    sembrar_licitacion(
        "EXP-INV-MADRID",
        "Mantenimiento evolutivo de SAP S/4HANA",
        ccaa="Madrid",
        tecnologia="SAP",
        descripcion="Soporte y evolutivos del ERP SAP de la consejería",
    )
    sembrar_licitacion(
        "EXP-INV-GALICIA", "Mantenimiento de SAP para el servicio de salud", ccaa="Galicia"
    )
    sembrar_licitacion("EXP-INV-ORACLE", "Licencias Oracle Database", ccaa="Madrid")
    sesion = abrir_sesion("investiga@example.com", client)

    respuesta = sesion.post("/search/semantic", json={"q": "mantenimiento de SAP en Madrid"})
    assert respuesta.status_code == 200, respuesta.text
    datos = respuesta.json()

    # Dice qué entendió: el lugar sale de la frase y deja de ser un término.
    assert datos["interpretacion"]["ccaa"] == ["Madrid"]
    assert datos["interpretacion"]["terminos"] == ["mantenimiento", "sap"]

    # Y devuelve el que cumple las dos cosas, con lo que casó resaltado.
    (acierto,) = datos["hits"]
    assert acierto["id_externo"] == "EXP-INV-MADRID"
    assert acierto["coincide_en"] == ["anuncio"]
    resaltado = [t["texto"] for t in acierto["titulo_tramos"] if t["resaltado"]]
    assert resaltado == ["Mantenimiento", "SAP"]

    # Sin el lugar, la misma pregunta trae también el de Galicia.
    amplia = sesion.post("/search/semantic", json={"q": "mantenimiento de SAP"}).json()
    assert {h["id_externo"] for h in amplia["hits"]} == {"EXP-INV-MADRID", "EXP-INV-GALICIA"}

    # Una pregunta sin respuesta no es un error: cero resultados y lo entendido.
    vacia = sesion.post("/search/semantic", json={"q": "zzzqqq inexistente"})
    assert vacia.status_code == 200
    assert vacia.json()["hits"] == []
    assert vacia.json()["interpretacion"]["terminos"] == ["zzzqqq", "inexistente"]

    # Del resultado se llega a la ficha.
    ficha = sesion.get(f"/licitaciones/{acierto['id_externo']}")
    assert ficha.status_code == 200, ficha.text
    assert ficha.json()["titulo"] == acierto["titulo"]


def test_cu23_la_lista_el_asistente_y_la_alerta_hablan_de_los_mismos_contratos(
    client, api_db, monkeypatch
):
    """CU-23 — de la respuesta a una pregunta, al CSV, al asistente y a la alerta."""
    set_flag("investigador_preguntas", enabled=True, rollout_pct=100)
    # Sin plazo cerrado: la alerta solo avisa de lo que sigue a tiempo.
    plazo = {"fecha_limite": "2099-01-15T10:00:00+00:00"}
    sap("EXP-PREG-MADRID", ccaa="Madrid", **plazo)
    sap("EXP-PREG-GALICIA", ccaa="Galicia", **plazo)
    contrato("EXP-PREG-ORACLE", ccaa="Madrid", tecnologia="Oracle", **plazo)
    sesion = abrir_sesion("pregunta@example.com", client)
    ficha = {"tecnologias": ["SAP"], "ccaa": ["Madrid"]}

    respuesta = exigir(sesion.post("/investigador/preguntar", json={"ficha": ficha}))
    assert (respuesta["salida"], respuesta["total"]) == ("resultado", 1)
    assert [c["id_externo"] for c in respuesta["contratos"]] == ["EXP-PREG-MADRID"]

    descarga = sesion.post("/investigador/exportar", json=ficha)
    assert descarga.status_code == 200, descarga.text
    filas = csv.DictReader(io.StringIO(descarga.content.decode("utf-8-sig")), delimiter=";")
    assert [f["id_externo"] for f in filas] == ["EXP-PREG-MADRID"]

    leido: dict[str, object] = {}

    def _proveedor(**lo_que_lee: object) -> Iterator[str]:
        leido.update(lo_que_lee)
        yield "Uno."

    monkeypatch.setattr("llm.client.stream_llm_response", _proveedor)
    hablada = sesion.post("/ask", json={"question": "¿Cuántos hay?", "ficha": ficha})
    assert hablada.status_code == 200, hablada.text
    assert [d["id_externo"] for d in leido["docs"]] == ["EXP-PREG-MADRID"]
    assert "Contratos que lo cumplen: 1" in leido["datos_calculados"]

    # Lo que lleva «Crear alerta» al formulario (``alertaDeFicha``, en la web).
    criterios = {"nombre": "SAP en Madrid", "tecnologia": "SAP", "ccaa": "Madrid"}
    assert exigir(sesion.post("/watchlist/rules/preview", json=criterios))["total"] == 1
    regla = exigir(sesion.post("/watchlist/rules", json=criterios), 201)["id"]
    casados = exigir(sesion.get(f"/watchlist/rules/{regla}/matches"))["items"]
    assert [c["id_externo"] for c in casados] == ["EXP-PREG-MADRID"]


def test_cu17_el_perfil_reordena_el_radar_como_prometio_la_vista_previa(client, api_db):
    """CU-17 — probar un perfil, guardarlo, y que el Radar quede como la vista previa dijo."""
    for id_externo, titulo, tecnologia, importe in (
        ("EXP-PF-SAP", "Implantación SAP S/4HANA", "SAP", 900_000.0),
        ("EXP-PF-ORACLE", "Migración de bases de datos Oracle", "ORACLE", 60_000.0),
        ("EXP-PF-NET", "Desarrollo a medida en .NET", "MICROSOFT", 200_000.0),
    ):
        sembrar_licitacion(id_externo, titulo, estado="PUB", tecnologia=tecnologia, importe=importe)
    sesion = abrir_sesion("perfil-radar@example.com", client)

    def radar() -> list[tuple[str, int]]:
        cuerpo = sesion.get("/analytics/scoring").json()
        return [(o["id_externo"], o["score"]) for o in cuerpo["opportunities"]]

    de_fabrica = radar()
    assert de_fabrica[0][0] == "EXP-PF-SAP"  # sin perfil manda el importe

    perfil = {
        "weights": {"afinidad": 80, "importe": 10, "plazo": 10},
        "afinidad_keywords": ["oracle"],
    }

    # La vista previa no guarda nada: enseña cómo quedaría y cuánto se mueve cada uno.
    previa = sesion.post("/me/profile/preview", json=perfil)
    assert previa.status_code == 200, previa.text
    prometido = previa.json()["opportunities"]
    assert prometido[0]["id_externo"] == "EXP-PF-ORACLE"
    assert (prometido[0]["posicion"], prometido[0]["posicion_actual"]) == (1, 3)
    assert {o["id_externo"]: o["score_actual"] for o in prometido} == dict(de_fabrica)
    assert radar() == de_fabrica
    assert sesion.get("/me/profile").json()["weights"] is None

    # Guardado, el Radar es exactamente lo que la vista previa prometió.
    assert sesion.put("/me/profile", json=perfil).status_code == 200
    assert radar() == [(o["id_externo"], o["score"]) for o in prometido]
    assert sesion.get("/me/profile").json()["afinidad_keywords"] == ["oracle"]

    # Unos pesos que no suman cien no se guardan, y el perfil sigue como estaba.
    invalido = sesion.put(
        "/me/profile", json={"weights": {"afinidad": 10, "importe": 10, "plazo": 10}}
    )
    assert invalido.status_code == 422, invalido.text
    assert sesion.get("/me/profile").json()["weights"] == perfil["weights"]

    # En otra organización la misma persona puntúa de otra forma, sin pisar la primera.
    equipo = sesion.post("/organizations", json={"name": "Equipo Perfil"}).json()["id"]
    en_equipo = {"params": {"organization_id": equipo}}
    assert sesion.get("/me/profile", **en_equipo).json()["weights"] is None
    otro = {"weights": {"afinidad": 20, "importe": 80}, "organization_id": equipo}
    assert sesion.put("/me/profile", json=otro).status_code == 200
    assert sesion.get("/me/profile", **en_equipo).json()["weights"] == otro["weights"]
    assert sesion.get("/me/profile").json()["weights"] == perfil["weights"]

    # Borrarlo devuelve el Radar a como venía, y el del equipo sigue donde estaba.
    assert sesion.delete("/me/profile").status_code == 200
    assert radar() == de_fabrica
    assert sesion.get("/me/profile", **en_equipo).json()["weights"] == otro["weights"]
    assert sesion.delete("/me/profile", **en_equipo).status_code == 200
    assert sesion.get("/me/profile", **en_equipo).json()["weights"] is None
