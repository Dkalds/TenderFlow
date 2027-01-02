"""La ficha del Investigador → contratos, contra Postgres (spec 2026-12-30, §4 y §5.2)."""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect
from db.repositories.investigador_ficha import (
    Listado,
    casi_cumplen,
    listado,
    nombres_sin_resolver,
    organismos_incluidos,
)
from shared.dto import Ficha
from tests.semilla_ficha import (
    FIRMES,
    HOY,
    contrato,
    duplicado,
    empresa,
    organismo,
    sap,
)

pytestmark = pytest.mark.usefixtures("tmp_db")


def _listar(*, limite: int = 50, desde: int = 0, **campos: Any) -> Listado:
    ficha = Ficha.model_validate(campos)
    return listado(ficha, FIRMES, hoy=HOY, limite=limite, desde=desde)


def _ids(**campos: Any) -> set[str]:
    r = _listar(**campos)
    assert r.total == len(r.contratos)
    return {c.id_externo for c in r.contratos}


def _dudosos(r: Listado) -> set[str]:
    assert r.total_dudosos == len(r.dudosos)
    return {c.id_externo for c in r.dudosos}


def _avisos(r: Listado) -> dict[str, int]:
    return {a.tipo: a.n for a in r.avisos}


def test_sap_en_defensa() -> None:
    organismo("CESTIC", "Subsecretaría", ministerio="Ministerio de Defensa", sector="defensa")
    organismo("HOSP", "Consejería de Sanidad", sector="sanidad")
    sap("sap-cestic", organo_ref_fuente="CESTIC")
    sap("sap-hospital", organo_ref_fuente="HOSP")
    contrato("obra-cestic", organo_ref_fuente="CESTIC")
    assert _ids(tecnologias=["SAP"], ministerio="Ministerio de Defensa") == {"sap-cestic"}
    assert _ids(tecnologias=["SAP"], sector="defensa") == {"sap-cestic"}
    assert organismos_incluidos(Ficha(sector="defensa")) == ["Organismo CESTIC"]


def test_sap_ambiguo() -> None:
    sap("film", raw_keywords="sap", titulo="Apartamentos de verano SAP", cpv="55000000")
    sap("licencias", raw_keywords="sap", titulo="Licencias SAP", cpv="30200000")
    sap("cursos", raw_keywords="sap", titulo="Màster en SAP", cpv="80000000")
    sap("s4", titulo="Soporte S/4HANA", cpv="79000000")
    contrato("modelo", ml_tecnologias="SAP", ml_proba=0.9)
    r = _listar(tecnologias=["SAP"])
    assert {c.id_externo for c in r.contratos} == {"licencias", "cursos", "s4"}
    assert _dudosos(r) == {"film", "modelo"}
    assert all(c.dudas == ["tecnologia_posible"] for c in r.dudosos)


def test_ambigua_no_sap_pide_cpv_ti() -> None:
    ambigua = {"tecnologia": "SALESFORCE", "raw_keywords": "lightning", "titulo": "Licencias"}
    contrato("cables", cpv="30200000", **ambigua)
    contrato("crm", cpv="48000000", **ambigua)
    r = _listar(tecnologias=["SALESFORCE"])
    assert {c.id_externo for c in r.contratos} == {"crm"}
    assert _dudosos(r) == {"cables"}


def test_keyword_firme_de_otra_etiqueta_no_vale() -> None:
    contrato("mixto", tecnologia="SAP,ERP", raw_keywords="sap,erp", cpv="55000000")
    assert _dudosos(_listar(tecnologias=["SAP"])) == {"mixto"}
    assert _ids(tecnologias=["ERP"]) == {"mixto"}


def test_inta_no_es_quintanar() -> None:
    contrato("inta", organo_contratacion="Dirección General del INTA")
    contrato("quintanar", organo_contratacion="Ayuntamiento de Quintanar")
    assert _ids(organos=["INTA"]) == {"inta"}
    assert _ids(organos_excluir=["inta"]) == {"quintanar"}


def test_organo_con_variantes() -> None:
    contrato("vic", organo_contratacion="Ajuntament de Vic")
    contrato("granada", organo_contratacion="Diputación Provincial de Granada")
    assert _ids(organos=["Ayuntamiento de Vic"]) == {"vic"}
    assert _ids(organos=["Diputación de Granada", "Ayuntamiento de Vic"]) == {"vic", "granada"}


def test_organo_con_parentesis_o_guion() -> None:
    nombres = {
        "vic": "Ayuntamiento de Vic (Barcelona)",
        "adif": "ADIF - Presidencia",
        "sepe": "Servicio Público de Empleo Estatal (SEPE)",
    }
    for id_, nombre in nombres.items():
        contrato(id_, organo_contratacion=nombre)
    for id_, nombre in nombres.items():
        assert _ids(organos=[nombre]) == {id_}
        assert nombres_sin_resolver(Ficha(organos=(nombre,))) == []
    assert _ids(organos=["SEPE"]) == {"sepe"}
    assert _ids(organos_excluir=[nombres["adif"]]) == {"vic", "sepe"}


def test_excluir_un_organo_excluye_lo_que_cuelga_de_el() -> None:
    organismo("REC", "Universidad de Vigo", "Entidades públicas")
    contrato("rectorado", organo_contratacion="Rectorado", organo_ref_fuente="REC")
    contrato("otro", organo_contratacion="Rectorado", organo_ref_fuente="OTRO")
    assert _ids(organos_excluir=["Universidad de Vigo"]) == {"otro"}


def test_organo_por_su_cadena() -> None:
    organismo("REC", "Universidad de Vigo", "Entidades públicas")
    contrato("rectorado", organo_contratacion="Rectorado", organo_ref_fuente="REC")
    contrato("otro", organo_contratacion="Rectorado", organo_ref_fuente="OTRO")
    assert _ids(organos=["universidad de vigo"]) == {"rectorado"}


def test_universidad_no_es_el_ministerio_de_universidades() -> None:
    cadenas = {
        "rectorado": "UNIVERSIDADES",
        "rectorat": "Universitats",
        "csic": "Ministerio de Ciencia, Innovación y Universidades",
        "recerca": "Departament de Recerca i Universitats",
    }
    for id_, nombre in cadenas.items():
        organismo(id_, nombre)
        contrato(id_, organo_contratacion="Gerencia", organo_ref_fuente=id_)
    contrato("vigo", organo_contratacion="Universidade de Vigo")
    assert _ids(organos=["universidad"]) == {"rectorado", "rectorat", "vigo"}
    assert _ids(organos=[cadenas["csic"]]) == {"csic"}


def test_nombre_publicado_o_canonico() -> None:
    contrato("everis", adjudicaciones=[{"nombre": "EVERIS SPAIN, S.L."}])
    contrato("otra", adjudicaciones=[{"nombre": "ACME SL"}])
    empresa("NTT DATA SPAIN", "everis")
    for nombre in ("Everis", "NTT Data", "NTT DATA SPAIN SLU"):
        assert _ids(empresas=[nombre]) == {"everis"}


def test_nombre_con_simbolos() -> None:
    contrato("cpp", adjudicaciones=[{"nombre": "C++ SYSTEMS (GRUPO) 50% SL"}])
    contrato("otra", adjudicaciones=[{"nombre": "ACME SL"}])
    assert _ids(empresas=["C++ Systems (Grupo) 50%"]) == {"cpp"}
    for rara in ("((", "\\", "100%_"):
        assert _ids(empresas=[rara]) == set()
        assert _ids(organos=[rara]) == set()
    ficha = Ficha(empresas=("((", "ACME"), organos=("INTA",))
    assert nombres_sin_resolver(ficha) == ["((", "INTA"]


def test_misma_adjudicacion() -> None:
    contrato(
        "dos",
        adjudicaciones=[
            {"nombre": "INDRA SISTEMAS SA", "fecha_adjudicacion": "2024-05-01"},
            {"nombre": "ACCENTURE SL", "fecha_adjudicacion": "2025-05-01"},
        ],
    )
    en_2025 = {"adjudicada_desde": "2025-01-01", "adjudicada_hasta": "2025-12-31"}
    assert _ids(empresas=["Indra"], **en_2025) == set()
    r = _listar(empresas=["Accenture"], **en_2025)
    assert [c.adjudicatarias for c in r.contratos] == [["ACCENTURE SL"]]
    assert r.contratos[0].fecha_adjudicacion == "2025-05-01"


def test_ultimo_dia_incluido() -> None:
    contrato(
        "nochevieja",
        fecha_publicacion="2025-12-31T20:00:00+00:00",
        fecha_limite="2026-12-31T10:00:00+00:00",
        adjudicaciones=[{"fecha_adjudicacion": "2025-12-31"}],
    )
    assert _ids(publicada_hasta="2025-12-31", adjudicada_hasta="2025-12-31") == {"nochevieja"}
    assert _ids(cierra_desde="2026-12-31", cierra_hasta="2026-12-31") == {"nochevieja"}
    assert _ids(publicada_hasta="2025-12-30") == set()


def test_sin_clasificar_se_cuenta() -> None:
    sap("suelto", organo_ref_fuente="NADIE", organo_contratacion="Nadie")
    contrato("sin-sap", organo_ref_fuente="NADIE", organo_contratacion="Nadie")
    r = _listar(tecnologias=["SAP"], ministerio="Ministerio de Defensa")
    assert (r.contratos, r.total, _avisos(r)) == ([], 0, {"organismos_sin_clasificar": 1})


def test_sin_clasificar_se_cuenta_aunque_no_tenga_baja() -> None:
    sap(
        "suelto",
        organo_ref_fuente="NADIE",
        importe=121.0,
        importe_tipo="con_iva",
        adjudicaciones=[{"importe_adjudicado": 60.0}],
    )
    r = _listar(tecnologias=["SAP"], ministerio="Ministerio de Defensa", baja_min=20)
    assert (r.total, r.total_dudosos, _avisos(r)) == (0, 0, {"organismos_sin_clasificar": 1})


def test_de_otro_ministerio_no_es_sin_clasificar() -> None:
    organismo("AEAT", "Hacienda", ministerio="Ministerio de Hacienda")
    organismo("AYTO", "Entidades locales")
    sap("aeat", organo_ref_fuente="AEAT")
    sap("ayto", organo_ref_fuente="AYTO")
    r = _listar(tecnologias=["SAP"], ministerio="Ministerio de Defensa")
    assert (r.total, r.avisos) == (0, [])
    r = _listar(tecnologias=["SAP"], sector="defensa")
    assert _avisos(r) == {"organismos_sin_clasificar": 2}


def test_pendiente_de_duplicado() -> None:
    sap("uno")
    sap("repetido")
    sap("confirmado")
    duplicado("repetido", "uno", "pending")
    duplicado("confirmado", "uno", "confirmed")
    r = _listar(tecnologias=["SAP"])
    assert [c.id_externo for c in r.contratos] == ["uno"]
    assert _avisos(r) == {"posibles_repetidos": 1}


def test_paginas_sin_repetir() -> None:
    for n in range(5):
        contrato(f"c{n}")
    paginas = [_listar(limite=2, desde=d) for d in (0, 2, 4)]
    assert [c.id_externo for p in paginas for c in p.contratos] == [f"c{n}" for n in range(5)]
    assert {p.total for p in paginas} == {5}
    assert _listar(limite=2, desde=50).total == 5


def test_plazo_vencido_no_admite_ofertas() -> None:
    contrato("ayer", fecha_limite="2026-12-29")
    contrato("manana", fecha_limite="2026-12-31")
    contrato("adjudicado", estado="ADJ", fecha_limite="2026-12-31")
    assert _ids(situacion="admite_ofertas") == {"manana"}
    assert _ids(situacion="adjudicada") == {"adjudicado"}
    r = _listar(orden="plazo")
    assert [c.id_externo for c in r.contratos] == ["adjudicado", "manana", "ayer"]


def test_dinero_ofertas_peso_y_procedimiento() -> None:
    contrato(
        "grande",
        importe=600_000.0,
        importe_base_sin_iva=500_000.0,
        importe_tipo="sin_iva",
        procedimiento="01",
        peso_precio_pct=35.0,
        adjudicaciones=[{"importe_adjudicado": 450_000.0, "n_ofertas_recibidas": 1}],
    )
    contrato("con-iva", importe=700_000.0, importe_tipo="con_iva", procedimiento="6")
    contrato("sin-importe", importe=0.0)
    assert _ids(presupuesto_min=500_000) == {"grande"}
    assert _ids(presupuesto_max=500_000) == {"grande"}
    assert _ids(adjudicado_min=450_000, ofertas_max=1) == {"grande"}
    assert _ids(peso_precio_max=40) == {"grande"}
    assert _ids(procedimiento=["1"]) == {"grande"}
    [c] = _listar(presupuesto_min=1).contratos
    assert (c.presupuesto, c.adjudicado) == (500_000.0, 450_000.0)


def test_vencimiento() -> None:
    marcha = {"estado": "ADJ", "duracion_valor": 12.0, "duracion_unidad": "MON"}
    contrato("vence", adjudicaciones=[{"fecha_adjudicacion": "2026-03-01"}], **marcha)
    contrato("vencido", adjudicaciones=[{"fecha_adjudicacion": "2020-03-01"}], **marcha)
    r = _listar(vence_desde="2026-12-30", vence_hasta="2027-06-30")
    assert [(c.id_externo, c.vence) for c in r.contratos] == [("vence", "2027-03-01")]
    r = _listar(orden="vencimiento")
    assert [c.id_externo for c in r.contratos] == ["vence", "vencido"]


def test_duracion() -> None:
    def dura(id_: str, valor: float | None, unidad: str | None = None, **resto: Any) -> None:
        contrato(id_, duracion_valor=valor, duracion_unidad=unidad, **resto)

    dura("3-anios", 3.0, "ANN")
    dura("36-meses", 36.0, "MON")
    dura("1095-dias", 1095.0, "DAY")
    dura("1-anio", 1.0, "ANN")
    dura("por-fechas", None, fecha_inicio="2026-01-01", fecha_fin="2030-01-01")
    dura("cero", 0.0, "MON")
    dura("sin-unidad", 48.0)
    dura("al-reves", None, fecha_inicio="2026-01-01", fecha_fin="2025-01-01")
    contrato("nada")
    largos = {"3-anios", "36-meses", "1095-dias", "por-fechas"}
    assert _ids(duracion_min=36) == largos
    assert _ids(duracion_max=36) == largos - {"por-fechas"} | {"1-anio"}
    ficha = Ficha(duracion_min=36)
    assert _casi(ficha) == {"duracion_desconocida": 4}
    # Solo los que cumplen lo demás.
    assert _casi(Ficha(duracion_min=36, texto=("3-anios",))) == {}
    assert _casi(Ficha()) == {}


def _casi(ficha: Ficha) -> dict[str, int]:
    return {a.tipo: a.n for a in casi_cumplen(ficha, FIRMES, hoy=HOY)}


def test_ganados_por_una_ute() -> None:
    contrato("ute", adjudicaciones=[{"nombre": "UTE ACME BETA"}])
    contrato("sola", adjudicaciones=[{}])
    contrato("sin-ganador")
    empresa("UTE ACME BETA", "ute")
    empresa("ACME", "sola")
    with connect() as c:
        c.execute("UPDATE empresas SET es_ute = 1 WHERE nombre_canonico LIKE 'UTE%'")
    assert _ids(adjudicataria="ute") == {"ute"}
    assert _casi(Ficha(adjudicataria="ute")) == {}


def test_ganados_por_una_pyme() -> None:
    pyme, grande, no_consta = ({"es_pyme": x} for x in (1, 0, None))
    contrato("pyme", adjudicaciones=[pyme])
    contrato("grande", adjudicaciones=[grande])
    contrato("no-consta", adjudicaciones=[no_consta])
    contrato("sin-ganador")
    # Un lote que se sabe de una pyme basta; otro que no se sabe no lo pone en duda.
    lotes = [{"numero": "1"}, {"numero": "2"}]
    de_dos = [pyme | {"lote": "1"}, no_consta | {"lote": "2", "nombre": "BETA SL"}]
    contrato("dos-lotes", lotes=lotes, adjudicaciones=de_dos)
    assert _ids(adjudicataria="pyme") == {"pyme", "dos-lotes"}
    assert _casi(Ficha(adjudicataria="pyme")) == {"pyme_desconocida": 1}
    # La pyme y lo demás, sobre la misma adjudicación.
    beta = Ficha(adjudicataria="pyme", empresas=("BETA",))
    assert _ids(adjudicataria="pyme", empresas=["BETA"]) == set()
    assert _casi(beta) == {"pyme_desconocida": 1}


def test_desiertas() -> None:
    contrato("desierta", estado="RES", algun_lote_desierto=True)
    contrato("anulada-desierta", estado="ANUL", algun_lote_desierto=True)
    contrato("en-parte", estado="RES", algun_lote_desierto=True, adjudicaciones=[{}])
    contrato("adjudicada", estado="RES", algun_lote_desierto=False, adjudicaciones=[{}])
    contrato("desistida", estado="RES", algun_lote_desierto=False)
    contrato("no-consta", estado="RES")
    contrato("sin-resolver", estado="PUB")
    # Con un lote desierto y otros a los que aún se puede ir.
    contrato("lotes-vivos", estado="PUB", algun_lote_desierto=True)
    contrato("lotes-en-evaluacion", estado="EV", algun_lote_desierto=True)
    assert _ids(situacion="desierta") == {"desierta", "anulada-desierta"}
    assert _casi(Ficha(situacion="desierta")) == {
        "desierta_en_parte": 3,
        "desierta_desconocida": 1,
    }
    solo = Ficha(situacion="desierta", texto=("sin-resolver",))
    assert _casi(solo) == {}


@pytest.mark.parametrize(
    ("desde", "hasta", "meses"),
    [
        ("2025-01-01", "2027-12-31", 36),
        ("2026-01-01", "2027-06-30", 18),
        ("2026-01-01", "2026-06-30", 6),
        ("2026-02-01", "2026-02-28", 1),
        ("2025-01-01", "2028-01-01", 36),
    ],
)
def test_la_duracion_por_fechas_cuenta_el_ultimo_dia(desde: str, hasta: str, meses: int) -> None:
    contrato("x", fecha_inicio=desde, fecha_fin=hasta)
    assert _ids(duracion_min=meses, duracion_max=meses) == {"x"}


def test_cpv() -> None:
    contrato("grupo", cpv="72000000-5")
    contrato("dentro", cpv="72260000")
    contrato("segundo", cpv="48000000-8||72212000-4")
    contrato("otro", cpv="48720000")
    contrato("sin")
    assert _ids(cpv=["72000000-5"]) == {"grupo", "dentro", "segundo"}
    assert _ids(cpv=["72212000", "48720000"]) == {"segundo", "otro"}


def test_texto_y_lugar() -> None:
    contrato("migra", titulo="Migración a S/4HANA", ccaa="Madrid")
    contrato("sevilla", titulo="Limpieza", ccaa="Andalucía", provincia="Sevilla")
    contrato("cadiz", titulo="Limpieza", ccaa="Andalucía", provincia="Cádiz")
    assert _ids(texto=["s/4hana", "50%_"]) == {"migra"}
    assert _ids(texto=["limpiezas"]) == {"sevilla", "cadiz"}
    assert _ids(provincia=["Sevilla"]) == {"sevilla"}
    # Los sitios son alternativas: «en Madrid o en Sevilla».
    assert _ids(provincia=["Sevilla"], ccaa=["Madrid"]) == {"migra", "sevilla"}
    # La comunidad de una provincia pedida no la ensancha.
    assert _ids(provincia=["Sevilla"], ccaa=["Andalucía"]) == {"sevilla"}


def test_texto_por_palabras_enteras() -> None:
    contrato("tac", titulo="Mantenimiento de un equipo TAC")
    contrato("contacto", titulo="Centro de contacto ciudadano")
    contrato("registro", descripcion="Registro civil")
    assert _ids(texto=["TAC"]) == {"tac"}
    assert _ids(texto=["GIS"]) == set()


def test_texto_con_su_plural_catalan() -> None:
    contrato("webs", titulo="Manteniment de webs municipals")
    contrato("servidors", titulo="Subministrament de servidors")
    contrato("escaners", titulo="Compra d'escàners")
    for palabra, id_ in (("web", "webs"), ("servidor", "servidors"), ("escáner", "escaners")):
        assert _ids(texto=[palabra]) == {id_}


def test_texto_con_cifras_da_igual_como_se_separe() -> None:
    for n, escrito in enumerate(("S/4HANA", "S/4 HANA", "S4/HANA", "S4HANA", "S/4-HANA")):
        contrato(f"s{n}", titulo=f"Migración a {escrito}")
    contrato("hana", titulo="Base de datos HANA")
    contrato("cs4", titulo="Licencias CS4 y HANA")
    todos = {f"s{n}" for n in range(5)}
    assert _ids(texto=["S/4HANA"]) == _ids(texto=["s4 hana"]) == todos
    contrato("office", titulo="Licencias de Office365")
    assert _ids(texto=["Office 365"]) == {"office"}
    # Entre dos cifras el separador sí distingue.
    contrato("iso", titulo="Certificado ISO 270012")
    assert _ids(texto=["27001-2"]) == set()
    # Una letra suelta delante de una cifra es texto corriente.
    contrato("a3", titulo="Impresoras A3")
    contrato("plazo", titulo="Mantenimiento de 1 a 3 años")
    assert _ids(texto=["A3"]) == {"a3"}


def test_sin_filtros_no_rompe() -> None:
    contrato("uno")
    assert _ids() == {"uno"}
