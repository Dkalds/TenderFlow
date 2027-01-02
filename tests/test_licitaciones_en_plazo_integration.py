"""``GET /licitaciones/en-plazo``: la lista entera de lo que se puede licitar hoy."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pandas as pd
import pytest

from db.database import connect
from db.kpi_precompute import compute_and_persist_snapshots
from db.repositories.aggregates import AggregateRepository
from db.repositories.kpi_snapshots import reescribir
from db.repositories.licitaciones import LicitacionRepository
from scheduler.jobs.documentos_embeddings import _run_precalculo_phase
from services.analytics.scoring import SENAL_TECNICA, _load_tech_signal
from services.classification import cpv_nombre
from services.licitaciones_lista import DE_OTRAS_TABLAS
from services.precalculo import filas_precalculadas
from shared.dates import hoy_peninsular, inicio_de_dia_de_plazo
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.ml_comun import registrar_version_de_baja, sembrar_prediccion
from tests.recorridos import hecho, insertar, sembrar_ficha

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


def test_un_sda_sigue_en_la_lista_mientras_dura(sesion: Sesion) -> None:
    """Se entra hasta que acaba, aunque ya conste adjudicado o cerrase la primera fase."""
    sda = {"sistema_contratacion": "sda", "fecha_limite": None, "fecha_publicacion": _dia(-90)}
    fin = _dia(900)[:10]
    for id_externo, campos in {
        # Navarra publica así sus admitidas: «adjudicado», con el fin del sistema.
        "SDA-ADMITIDAS": {"estado": "ADJ", "fecha_fin": fin},
        "SDA-PRIMERA-FASE": {"fecha_limite": _dia(-60), "fecha_fin": fin},
        # Sin fecha de fin: cuatro años desde que se publicó, y «sin fecha» en la lista.
        "SDA-DURACION": {"estado": "ADJ", "duracion_valor": 4, "duracion_unidad": "ANN"},
        "SDA-ACABADO": {"estado": "ADJ", "fecha_fin": _dia(-1)[:10]},
        "SDA-SIN-FECHAS": {"estado": "ADJ"},
        "SDA-ANUNCIADO": {"estado": "PRE", "fecha_fin": fin},
        "SDA-ANULADO": {"estado": "ANUL", "fecha_fin": fin},
        # En TED puede ser un contrato específico, que ya está cerrado a los de fuera.
        "SDA-TED": {"fuente": "ted", "fecha_fin": fin},
        # En un acuerdo marco adjudicado ya no se entra.
        "MARCO": {"estado": "ADJ", "fecha_fin": fin, "sistema_contratacion": "marco"},
    }.items():
        sembrar_licitacion(id_externo, "SDA de licencias", **{**sda, **campos})

    cierres = {i["id_externo"]: i["fecha_limite"] for i in _items(sesion)}
    assert {i: f for i, f in cierres.items() if i not in {"HOY", "CERCA", "LEJOS"}} == {
        "SDA-ADMITIDAS": fin,
        "SDA-PRIMERA-FASE": fin,
        "SDA-DURACION": None,
    }

    # Buscar entre las abiertas trae los mismos, y «fuera de plazo», los demás.
    busqueda = {"q": "licencias", "en_plazo": "true"}
    ids = sesion.get("/licitaciones/ids", params=busqueda).json()["ids"]
    assert set(ids) == {"SDA-ADMITIDAS", "SDA-PRIMERA-FASE", "SDA-DURACION"}
    fuera = sesion.get("/licitaciones/fuera-de-plazo").json()["id_externo"]
    assert not set(fuera) & set(ids)
    assert {"SDA-ACABADO", "SDA-SIN-FECHAS", "SDA-TED", "MARCO"} <= set(fuera)


def test_el_resumen_cuenta_los_de_la_lista(sesion: Sesion) -> None:
    """«N licitaciones en plazo» abre la lista: cuentan lo mismo, con los SDA vivos."""
    hoy, fin = _dia(0)[:10], _dia(900)[:10]
    sda = {"sistema_contratacion": "sda", "estado": "ADJ", "fecha_limite": None}
    nuevo, viejo = _dia(0)[:10], _dia(-90)[:10]
    for id_externo, campos in {
        "SDA-CON-FIN": {"fecha_fin": fin, "fecha_publicacion": nuevo},
        "SDA-SIN-FIN": {"duracion_valor": 4, "duracion_unidad": "ANN", "fecha_publicacion": viejo},
        "SDA-FASE-PASADA": {"fecha_limite": _dia(-60), "fecha_fin": fin},
        "SDA-ACABADO": {"fecha_fin": _dia(-1)[:10], "fecha_publicacion": nuevo},
    }.items():
        sembrar_licitacion(id_externo, "SDA", **{**sda, **campos})
    lista = {i["id_externo"]: i["fecha_limite"] for i in _items(sesion)}
    assert set(lista) == {
        *("HOY", "CERCA", "LEJOS"),
        *("SDA-CON-FIN", "SDA-SIN-FIN", "SDA-FASE-PASADA"),
    }

    ventana = {"desde": hoy, "hasta": _dia(30)[:10], "solo_abiertas": "true"}
    calendario = sesion.get("/analytics/calendario/vencimientos", params=ventana).json()
    kpis = calendario["kpis"]
    assert kpis["abiertas"] == len(lista)
    # «N después del …» abre la lista desde ese día.
    lejos = [f for f in lista.values() if f and f > _dia(31)[:10]]
    assert calendario["abiertas_despues"] == len(lejos) == 3
    # El calendario pinta cierres, y un SDA vivo no cierra: HOY, CERCA y LEJOS.
    assert (kpis["en_plazo"], calendario["despues"]) == (3, 1)
    assert sum(d["count"] for d in calendario["dias"]) == 2
    assert (kpis["vencen_hoy"], kpis["vencen_7d"]) == (1, 2)

    # Las nuevas son parte de las que están en plazo.
    novedades = sesion.get(
        "/analytics/resumen/novedades", params={"solo_abiertas": "true", "en_plazo": "true"}
    ).json()
    assert [n["id_externo"] for n in novedades["sample"]] == ["SDA-CON-FIN"]


def test_el_listado_con_clave_no_sabe_de_sda_vivos(sesion: Sesion) -> None:
    """Su contrato es público: «abierta» es el estado, y la fecha, la que publicó la fuente."""
    sda = {"sistema_contratacion": "sda", "fecha_fin": _dia(900)[:10]}
    sembrar_licitacion("SDA-FASE-HOY", "SDA", fecha_limite=_dia(0), **sda)
    sembrar_licitacion("SDA-FASE-PASADA", "SDA", fecha_limite=_dia(-60), **sda)
    sembrar_licitacion("SDA-ADJUDICADO", "SDA", fecha_limite=None, estado="ADJ", **sda)

    abiertas = {"solo_abiertas": "true", "cierre_desde": hoy_peninsular().isoformat()}
    for orden in ({}, {"sort": "-importe"}):
        pagina = sesion.get("/licitaciones/cursor", params={**abiertas, **orden}).json()
        cierres = {i["id_externo"]: i["fecha_limite"] for i in pagina["items"]}
        assert set(cierres) == {"HOY", "CERCA", "LEJOS", "SDA-FASE-HOY"}
        assert cierres["SDA-FASE-HOY"] == _dia(0)


def test_un_sda_no_cierra_el_dia_que_acaba_su_primera_fase(sesion: Sesion) -> None:
    """La lista quita a su hora lo que cierra hoy: ese día ya lleva el fin del sistema."""
    fin, hoy = _dia(900)[:10], _dia(0)[:10]
    casos = {
        "FASE-HOY": ({"fecha_limite": _dia(0), "fecha_fin": fin}, fin),
        "FASE-PASADA": ({"fecha_limite": _dia(-60), "fecha_fin": fin}, fin),
        "FASE-ABIERTA": ({"fecha_limite": _dia(30), "fecha_fin": fin}, _dia(30)),
        # Muchos órganos ponen de plazo el fin del sistema: el último día vale su hora.
        "ACABA-HOY": ({"fecha_limite": _dia(0), "fecha_fin": hoy}, _dia(0)),
        # De TED no se sabe si es el sistema o un contrato dentro de él.
        "TED": ({"fecha_limite": _dia(0), "fecha_fin": fin, "fuente": "ted"}, _dia(0)),
    }
    for id_externo, (campos, _) in casos.items():
        sembrar_licitacion(id_externo, "SDA", sistema_contratacion="sda", **campos)
    cierres = {i["id_externo"]: i["fecha_limite"] for i in _items(sesion)}
    assert {i: cierres[i] for i in casos} == {i: cierre for i, (_, cierre) in casos.items()}


def test_el_dia_de_cierre_es_el_peninsular_aunque_en_utc_sea_la_vispera(sesion: Sesion) -> None:
    hoy = hoy_peninsular().isoformat()
    a_las_0000 = {n: inicio_de_dia_de_plazo(hoy, mas_dias=n) for n in (0, 1)}
    sda = {"sistema_contratacion": "sda", "fecha_fin": _dia(900)[:10]}
    sembrar_licitacion("CIERRA-HOY", "SAP", fecha_limite=a_las_0000[0])
    sembrar_licitacion("CIERRA-MAÑANA", "SAP", fecha_limite=a_las_0000[1])
    sembrar_licitacion("SDA-MAÑANA", "SDA", fecha_limite=a_las_0000[1], **sda)

    cierres = {i["id_externo"]: i["fecha_limite"] for i in _items(sesion)}
    assert "CIERRA-HOY" in cierres
    # Su primera fase aún no ha cerrado: todavía no lleva el fin del sistema.
    assert cierres["SDA-MAÑANA"] == a_las_0000[1]

    ventana = {"desde": hoy, "hasta": _dia(30)[:10], "solo_abiertas": "true"}
    calendario = sesion.get("/analytics/calendario/vencimientos", params=ventana).json()
    dias = {d["fecha"]: d["count"] for d in calendario["dias"]}
    assert (dias[hoy], dias[_dia(1)[:10]]) == (2, 2)
    # Con «HOY», y sin las dos de mañana.
    assert calendario["kpis"]["vencen_hoy"] == 2


def test_sin_el_negocio_de_los_marcos_la_lista_se_sirve_igual_y_lo_dice(
    sesion: Sesion, monkeypatch: pytest.MonkeyPatch
) -> None:
    sembrar_licitacion("SDA", "SDA", fecha_limite=_dia(50), sistema_contratacion="sda")

    def _falla(*_a: object, **_k: object) -> None:
        raise RuntimeError("sin basados")

    with monkeypatch.context() as m:
        m.setattr("db.repositories.marcos.negocio", _falla)
        cuerpo = sesion.get("/licitaciones/en-plazo").json()
    assert (cuerpo["sin_negocio"], len(cuerpo["items"])) == (True, 4)
    assert (cuerpo["sin_score"], cuerpo["sin_pliegos"]) == (False, False)

    # No se guarda: la siguiente ya lo cuenta.
    assert sesion.get("/licitaciones/en-plazo").json()["sin_negocio"] is False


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


def test_trae_las_columnas_de_las_otras_tablas(sesion: Sesion) -> None:
    sembrar_licitacion(
        "COMPLETA",
        "Soporte SAP",
        fecha_limite=_dia(70),
        cpv="72260000-5||48000000-8",
        fuente="placsp_resto_bulk_202612",
        organo_ref_fuente="dir3:E0",
        sistema_contratacion="basado_marco",
        duracion_valor=2,
        duracion_unidad="ANN",
        prorroga_descripcion="Dos prórrogas de 12 meses",
        fecha_inicio="2027-03-01",
        fecha_fin="2999-12-31",
        valor_estimado=500_000.0,
        importe_con_iva=0,
        peso_precio_pct=40,
        tramitacion="02",
        primera_extraccion="2026-12-01T08:00:00+00:00",
    )
    for numero in ("1", "2"):
        insertar(
            "lotes", licitacion_id="COMPLETA", numero=numero, fecha_extraccion="2026-12-01T08:00"
        )
    for orden, (tipo, pct) in enumerate((("1", 3), ("2", 5))):
        insertar(
            "licitacion_garantias",
            licitacion_id="COMPLETA",
            orden=orden,
            tipo_codigo=tipo,
            porcentaje=pct,
            fecha_extraccion="2026-12-01T08:00",
        )
    documento = insertar(
        "documentos", licitacion_id="COMPLETA", tipo="legal", uri="https://ejemplo.test/pcap.pdf"
    )
    certificado = [
        hecho(
            documento,
            "ISO 27001 y ENS de categoría media",
            name="ISO 27001 y ENS de categoría media",
            scope="company",
        ),
        hecho(documento, "Certificación PMP", name="Certificación PMP", scope="team"),
        hecho(documento, "Partner del fabricante", name="Partner del fabricante", scope="other"),
    ]
    sembrar_ficha("COMPLETA", certifications=certificado)
    with connect() as c:
        c.execute(
            "INSERT INTO organo_adscripcion (clave, nombre, cadena, actividades, visto_en, "
            "updated_at, ministerio, sector) VALUES ('dir3:E0', 'Dirección', '{}', '{}', "
            "'placsp', '2026-12-01', 'Ministerio de Defensa', 'defensa')"
        )
        c.execute("INSERT INTO ofertas_esperadas VALUES ('COMPLETA', 2, '{}')")
        sembrar_prediccion(c, "COMPLETA", p50=0.1234)
        sembrar_prediccion(c, "COMPLETA", p50=0.9, lote_numero="1")

    cuerpo = sesion.get("/licitaciones/en-plazo").json()
    completa = cuerpo["items"][-1]
    esperado = {
        "grupo_cpv": "722",
        "origen": "placsp",
        "sistema_contratacion": "basado_marco",
        "duracion_meses": 24.0,
        "admite_prorroga": True,
        "fecha_inicio": "2027-03-01",
        # El año 2999 es «sin fecha», y 0 €, «sin publicar».
        "fecha_fin": None,
        "importe_con_iva": None,
        "valor_estimado": 500_000.0,
        "peso_precio_pct": 40.0,
        "tramitacion": "2",
        "n_lotes": 2,
        # La definitiva, no la provisional.
        "garantia_definitiva_pct": 5.0,
        # La del contrato, no la de un lote.
        "baja_esperada_pct": 12.3,
        "ofertas_esperadas": 2,
        "ministerio": "Ministerio de Defensa",
        "sector": "defensa",
        "pliegos": "leidos",
        # Lo que se pide al equipo no es un certificado de la empresa.
        "certificaciones": ["ENS", "ISO 27001", "Otras"],
        "primera_extraccion": "2026-12-01T08:00:00+00:00",
    }
    assert {campo: completa[campo] for campo in esperado} == esperado
    assert {"codigo": "722", "nombre": cpv_nombre("72200000")} in cuerpo["grupos_cpv"]
    assert len(cuerpo["grupos_cpv"]) == 2


@pytest.mark.parametrize("con_cifra", [False, True])
def test_la_baja_va_en_intervalo_mientras_la_mediana_no_valga_como_cifra(
    sesion: Sesion, con_cifra: bool
) -> None:
    registrar_version_de_baja(con_cifra=con_cifra)
    with connect() as c:
        sembrar_prediccion(c, "HOY", p10=0.016, p50=0.1234, p90=0.184, version=1)
        # La del baseline es la media del segmento: nunca va como cifra de este contrato.
        sembrar_prediccion(c, "CERCA", p10=0.06, p50=0.1, p90=0.14, version=None)

    hoy, cerca, _ = _items(sesion)

    campos = ("baja_esperada_pct", "baja_desde_pct", "baja_hasta_pct")
    assert [hoy[c] for c in campos] == ([12.3, None, None] if con_cifra else [12.3, 2, 18])
    assert [cerca[c] for c in campos] == [10.0, 6, 14]


def test_lo_que_no_se_publico_no_se_rellena(sesion: Sesion) -> None:
    insertar("documentos", licitacion_id="HOY", tipo="acta", uri="https://ejemplo.test/acta.pdf")
    insertar("documentos", licitacion_id="CERCA", tipo="legal", uri="https://ejemplo.test/a.pdf")
    hoy, cerca, _ = _items(sesion)
    sin_dato = {
        "duracion_meses",
        "admite_prorroga",
        "fecha_inicio",
        "fecha_fin",
        "valor_estimado",
        "importe_con_iva",
        "peso_precio_pct",
        "garantia_definitiva_pct",
        "baja_esperada_pct",
        "baja_desde_pct",
        "baja_hasta_pct",
        "ofertas_esperadas",
        "ministerio",
        "sector",
        "sistema_contratacion",
        "certificaciones",
    }
    assert {hoy[campo] for campo in sin_dato} == {None}
    assert (hoy["n_lotes"], hoy["pliegos"], cerca["pliegos"]) == (0, "sin_publicar", "publicados")


def test_la_garantia_de_pscp_va_por_su_nombre_porque_no_trae_codigo(sesion: Sesion) -> None:
    for orden, (descripcion, pct) in enumerate(
        (("Garantía definitiva", 5), ("Garantía complementaria", 10))
    ):
        insertar(
            "licitacion_garantias",
            licitacion_id="LEJOS",
            orden=orden,
            descripcion=descripcion,
            porcentaje=pct,
            fecha_extraccion="2026-12-01T08:00",
        )
    assert _items(sesion)[-1]["garantia_definitiva_pct"] == 5.0


def test_un_pliego_anunciado_que_placsp_aun_no_sirve_no_esta_publicado(sesion: Sesion) -> None:
    for id_externo, anuncios in (("ANUNCIADO", "DOC_CN"), ("SERVIDO", "DOC_CN,DOC_CD")):
        sembrar_licitacion(id_externo, "Soporte SAP", fecha_limite=_dia(60), tipos_anuncio=anuncios)
        insertar(
            "documentos",
            licitacion_id=id_externo,
            tipo="legal",
            uri="https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet?x="
            + id_externo,
        )
    pliegos = {i["id_externo"]: i["pliegos"] for i in _items(sesion)}
    assert (pliegos["ANUNCIADO"], pliegos["SERVIDO"]) == ("sin_publicar", "publicados")


def test_de_un_portal_que_no_da_lotes_ni_pliegos_no_se_dice_que_no_los_haya(sesion: Sesion) -> None:
    for id_externo, fuente in (("GAL", "galicia_rss"), ("ted:1-2026", "ted"), ("TED-CON", "ted")):
        sembrar_licitacion(id_externo, "Soporte SAP", fecha_limite=_dia(60), fuente=fuente)
    # El de TED es su propio anuncio: leerlo no es haber leído el pliego.
    anuncio = {"tipo": "additional", "uri": "https://ted.europa.eu/es/notice/1-2026/pdf"}
    insertar("documentos", licitacion_id="ted:1-2026", source_hash="ted-1-2026", **anuncio)
    sembrar_ficha("ted:1-2026", certifications=[])
    insertar("documentos", licitacion_id="TED-CON", tipo="legal", uri="https://ejemplo.test/p.pdf")
    items = {i["id_externo"]: i for i in _items(sesion)}
    assert {
        id_externo: (items[id_externo]["n_lotes"], items[id_externo]["pliegos"])
        for id_externo in ("GAL", "ted:1-2026", "TED-CON")
    } == {"GAL": (None, None), "ted:1-2026": (None, None), "TED-CON": (None, "publicados")}
    assert items["ted:1-2026"]["certificaciones"] is None


@pytest.mark.parametrize(("dias", "meses"), [(365, 12.0), (30, 1.0), (1, 0.1), (45, 1.5)])
def test_una_duracion_en_dias_cae_en_los_mismos_meses_que_dicha_en_meses(
    sesion: Sesion, dias: int, meses: float
) -> None:
    sembrar_licitacion(
        "DIAS", "Soporte SAP", fecha_limite=_dia(60), duracion_valor=dias, duracion_unidad="DAY"
    )
    assert _items(sesion)[-1]["duracion_meses"] == meses


def test_sin_las_fichas_la_lista_se_sirve_igual_y_no_dice_que_falten_por_leer(
    sesion: Sesion, monkeypatch: pytest.MonkeyPatch
) -> None:
    insertar("documentos", licitacion_id="CERCA", tipo="legal", uri="https://ejemplo.test/a.pdf")
    sembrar_ficha("CERCA", certifications=[])

    def _falla(*_a: object, **_k: object) -> None:
        raise RuntimeError("sin fichas")

    with monkeypatch.context() as m:
        m.setattr(
            "db.repositories.tender_fact_sheets.TenderFactSheetsRepository.certificaciones", _falla
        )
        cuerpo = sesion.get("/licitaciones/en-plazo").json()
    assert (cuerpo["sin_pliegos"], cuerpo["sin_score"]) == (True, False)
    assert {i["pliegos"] for i in cuerpo["items"]} == {None}

    # No se guarda: la siguiente ya los trae, y una lista vacía no es «sin leer».
    cuerpo = sesion.get("/licitaciones/en-plazo").json()
    assert cuerpo["sin_pliegos"] is False
    cerca = cuerpo["items"][1]
    assert (cerca["pliegos"], cerca["certificaciones"]) == ("leidos", [])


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


def test_sirve_lo_que_dejo_hecho_la_ingesta_igual_que_en_vivo(
    sesion: Sesion, monkeypatch: pytest.MonkeyPatch
) -> None:
    insertar("lotes", licitacion_id="CERCA", numero="1", fecha_extraccion="2026-12-01T08:00")
    with connect() as c:
        c.execute("INSERT INTO licitacion_tecnologia_score VALUES ('CERCA', 'SAP', 0.75, 0.5)")
    en_vivo = _items(sesion)
    assert en_vivo[1]["n_lotes"] == 1
    compute_and_persist_snapshots(filas_precalculadas([DE_OTRAS_TABLAS, SENAL_TECNICA]))

    def _no_se_lee(_repo: object, pedidas: object, **_k: object) -> dict[str, float]:
        assert pedidas == [], "se volvió a leer algo que la ingesta dejó hecho"
        return {}

    monkeypatch.setattr(LicitacionRepository, "de_otras_tablas", _no_se_lee)
    monkeypatch.setattr(AggregateRepository, "tech_signal_by_ids", _no_se_lee)
    # Otra persona, para no leer la respuesta guardada de la primera.
    assert _items(abrir_sesion("en-plazo-precalculada@example.com")) == en_vivo


def test_lo_que_cambia_despues_del_precalculo_sale_ya(sesion: Sesion) -> None:
    compute_and_persist_snapshots(filas_precalculadas([DE_OTRAS_TABLAS, SENAL_TECNICA]))
    sembrar_licitacion("NUEVA", "Soporte SAP", fecha_limite=_dia(60), tecnologia="SAP")
    insertar("lotes", licitacion_id="NUEVA", numero="1", fecha_extraccion="2026-12-01T08:00")
    with connect() as c:
        c.execute("UPDATE licitaciones SET estado = 'ANUL' WHERE id_externo = 'CERCA'")
        # Se amplía el plazo de una que ya había vencido, y el de una que vencía hoy.
        c.execute(
            "UPDATE licitaciones SET fecha_limite = %s WHERE id_externo IN ('AYER', 'HOY')",
            (_dia(50),),
        )
    items = _items(sesion)
    assert [(i["id_externo"], i["n_lotes"]) for i in items] == [
        ("LEJOS", 0),
        ("AYER", 0),
        ("HOY", 0),
        ("NUEVA", 1),
    ]
    assert items[2]["fecha_limite"] == _dia(50)


def test_el_lote_de_pliegos_pone_al_dia_lo_precalculado(
    sesion: Sesion, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run_precalculo_phase()
    assert DE_OTRAS_TABLAS.leer() is None, "sin pasada anterior no hay nada que poner al día"
    compute_and_persist_snapshots(filas_precalculadas([DE_OTRAS_TABLAS, SENAL_TECNICA]))
    antes = DE_OTRAS_TABLAS.leer()
    insertar("documentos", licitacion_id="CERCA", tipo="legal", uri="https://ejemplo.test/a.pdf")
    with connect() as c:
        c.execute("INSERT INTO licitacion_tecnologia_score VALUES ('CERCA', 'SAP', 0.75, 0.5)")
    _run_precalculo_phase()
    despues = DE_OTRAS_TABLAS.leer()
    senal = SENAL_TECNICA.leer()
    assert antes is not None and despues is not None and senal is not None
    assert (antes[1]["CERCA"]["con_pliegos"], despues[1]["CERCA"]["con_pliegos"]) == (False, True)
    assert senal[1]["CERCA"] == 0.75
    # La fecha no cambia: caduca cuando caducaba.
    assert despues[0] == antes[0]

    # Una pasada que guarda mientras se calcula es más nueva: no se pisa.
    [vieja] = DE_OTRAS_TABLAS.filas()
    compute_and_persist_snapshots([{**vieja, "valor_text": "{}"}])
    reescribir(vieja, computed_at=despues[0])
    nueva = DE_OTRAS_TABLAS.leer()
    assert nueva is not None and nueva[1] == {}

    # Si falla, el lote sigue: lo suyo ya está escrito.
    monkeypatch.setattr(LicitacionRepository, "list_en_plazo", lambda *_a: 1 / 0)
    _run_precalculo_phase()


def test_la_senal_de_lo_que_llego_despues_se_lee_en_vivo(sesion: Sesion) -> None:
    compute_and_persist_snapshots(filas_precalculadas([SENAL_TECNICA]))
    sembrar_licitacion("NUEVA", "Soporte SAP", fecha_limite=_dia(60), tecnologia="SAP")
    with connect() as c:
        for id_externo in ("NUEVA", "CERCA"):
            c.execute(
                "INSERT INTO licitacion_tecnologia_score VALUES (%s, 'SAP', 0.75, 0.5)",
                (id_externo,),
            )
    marco = pd.DataFrame({"id_externo": ["NUEVA", "CERCA", "HOY"]})
    # «CERCA» ya estaba, sin señal: la suya llega con la pasada siguiente.
    assert _load_tech_signal(marco, None) == {"NUEVA": 0.75}
    # Con una tecnología elegida no vale lo precalculado, que es la máxima de todas.
    assert _load_tech_signal(marco, "SAP") == {"NUEVA": 0.75, "CERCA": 0.75}


def test_no_deja_mirar_con_la_organizacion_de_otro(sesion: Sesion) -> None:
    otra = abrir_sesion("otra@example.com")
    respuesta = sesion.get(
        "/licitaciones/en-plazo", params={"organization_id": otra.organization_id}
    )
    assert respuesta.status_code == 403
