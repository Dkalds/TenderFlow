"""Límite de lotes, fondos europeos y contacto del órgano: de cada fuente a la pantalla (v250).

Los casos reales de PLACSP están en ``golden.jsonl``; aquí, lo que el corpus no trae.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from db.database import connect
from db.repositories.licitaciones import contacto_de
from db.repositories.publico import refrescar_vista_canonicas
from db.upsert import (
    CondicionesCodice,
    CondicionesDeAviso,
    ContactoOrgano,
    Licitacion,
    guardar_condiciones_de_avisos,
    upsert_licitaciones,
)
from mcp_server.catalogo import CATALOGO, Visibilidad
from scraper.pscp_anuncio import contacto_del_organo, leer_anuncio
from services.licitaciones_fuera_de_plazo import olvidar_fuera_de_plazo
from shared.dates import hoy_peninsular
from shared.fondos_ue import hay_fondos_ue, nombres_de_programas
from shared.public_ref import codificar_ref
from tests.codice_comun import LOS_DOS_PARSERS, entry
from tests.conectores_comun import parsear_pscp, parsear_ted
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import abrir_oportunidad, navegador

CORREO = "contratacion@ayto.example"


# ── Lo que lee cada fuente ───────────────────────────────────────────────────


@LOS_DOS_PARSERS
@pytest.mark.parametrize(
    ("proceso", "esperado"),
    [
        ("<cbc:MaximumLotPresentationQuantity>3</cbc:MaximumLotPresentationQuantity>", (3, None)),
        (
            "<cbc:MaximumLotPresentationQuantity>5</cbc:MaximumLotPresentationQuantity>"
            "<cbc:MaximumTendererAwardedLotsQuantity>2</cbc:MaximumTendererAwardedLotsQuantity>",
            (5, 2),
        ),
        # «A un solo lote» no da la cifra; «a uno o varios» (3) no limita.
        ("<cbc:PartPresentationCode>1</cbc:PartPresentationCode>", (1, None)),
        ("<cbc:PartPresentationCode>3</cbc:PartPresentationCode>", (None, None)),
        # Un cero no es un límite: nadie publica un contrato al que no se puede ir.
        (
            "<cbc:MaximumLotPresentationQuantity>0</cbc:MaximumLotPresentationQuantity>",
            (None, None),
        ),
        ("", (None, None)),
    ],
)
def test_placsp_limite_de_lotes(
    parse: Any, proceso: str, esperado: tuple[int | None, int | None]
) -> None:
    lic = parse(entry(f"<cac:TenderingProcess>{proceso}</cac:TenderingProcess>"))

    assert (lic.max_lotes_oferta, lic.max_lotes_adjudicacion) == esperado


@LOS_DOS_PARSERS
def test_placsp_guarda_los_codigos_de_fondos_y_el_programa(parse: Any) -> None:
    lic = parse(
        entry(
            "<cac:TenderingTerms><cbc:FundingProgramCode>FEDER</cbc:FundingProgramCode>"
            "<cbc:FundingProgramCode>EU</cbc:FundingProgramCode>"
            "<cbc:FundingProgram>Programa Operativo 2021-2027</cbc:FundingProgram>"
            "</cac:TenderingTerms>"
        )
    )

    assert (lic.fondos_codigos, lic.fondos_programa) == ("EU,FEDER", "Programa Operativo 2021-2027")
    assert parse(entry("<cac:TenderingTerms/>")).fondos_codigos is None


@pytest.mark.parametrize("correo", ["no consta", 'a@b.es?bcc="x"', "a@b.es, c@d.es"])
def test_lo_que_no_es_un_correo_no_se_guarda(correo: str) -> None:
    assert ContactoOrgano(email=correo, telefono="912345678") == ContactoOrgano(
        telefono="912345678"
    )


def test_ted_lee_los_tres_datos() -> None:
    lic = parsear_ted(
        {
            "lots-max-allowed-proc": "4",
            "lots-max-awarded-proc": "2",
            "eu-fund-lot": ["eu-funds", "no-eu-funds"],
            "eu-funds-programme-lot": ["ERDF_2021", "SPACE"],
            "buyer-email": ["sas@example.org"],
            "organisation-tel-buyer": ["+34 955000000"],
        }
    ).licitacion

    assert (lic.max_lotes_oferta, lic.max_lotes_adjudicacion) == (4, 2)
    assert (lic.fondos_codigos, lic.fondos_programa) == ("EU,FEDER,NO-EU", "SPACE")
    assert hay_fondos_ue(lic.fondos_codigos) is True
    assert lic.contacto == ContactoOrgano("sas@example.org", "+34 955000000")


def test_ted_con_varios_compradores_no_mezcla_el_telefono_de_uno_con_el_correo_de_otro() -> None:
    lic = parsear_ted(
        {
            "buyer-email": ["uno@example.org", "dos@example.org"],
            "organisation-tel-buyer": ["955000000"],
        }
    ).licitacion

    assert lic.contacto == ContactoOrgano("uno@example.org", None)


@pytest.mark.parametrize(
    ("publicado", "codigos"),
    [
        ("FEDER (Fons Europeu de Desenvolupament Regional)", "EU,FEDER"),
        ("MRR (Mecanisme de Recuperació i Resiliència)||FSE+ (Fons Social)", "EU,FSE+,PRTR"),
        ("Altres fons europeus", "EU,OFE"),
        ("Recursos propis", None),
        (None, None),
    ],
)
def test_pscp_traduce_el_financiamiento(publicado: str | None, codigos: str | None) -> None:
    assert parsear_pscp(tipus_financament=publicado).licitacion.fondos_codigos == codigos


@pytest.mark.parametrize(("dicho", "codigos"), [(True, "EU"), (False, "NO-EU"), (None, None)])
def test_el_anuncio_de_la_pscp_dice_si_hay_fondos(dicho: bool | None, codigos: str | None) -> None:
    datos = {"contracteRelacionatFinanciatFonsUnioEuropea": dicho}

    assert leer_anuncio("pscp:X", {"dadesPublicacio": datos}).fondos_codigos == codigos


def test_de_la_pscp_solo_el_buzon_del_organo() -> None:
    organ = {
        "email": CORREO,
        "telefon": "935000000",
        "personesContacte": [{"nom": "Persona", "email": "persona@ayto.example"}],
    }

    assert contacto_del_organo(organ) == ContactoOrgano(CORREO, "935000000")
    assert contacto_del_organo(None) == ContactoOrgano()


def test_lo_que_no_publica_el_dato_no_es_sin_fondos() -> None:
    dichos = {c: hay_fondos_ue(c) for c in (None, "NO-EU", "EU,FEDER", "FSE+", "NAC")}

    assert dichos == {None: None, "NO-EU": False, "EU,FEDER": True, "FSE+": True, "NAC": None}
    assert nombres_de_programas("EU,FEDER,ZZ") == ["FEDER (desarrollo regional)"]


# ── Lo que se guarda ─────────────────────────────────────────────────────────


def _guardar(**campos: Any) -> None:
    upsert_licitaciones([Licitacion(id_externo="LFC-1", titulo="Soporte SAP", **campos)])


def _fondos(db: Any) -> tuple[Any, ...]:
    with db.connect() as c:
        fila = c.execute(
            "SELECT max_lotes_oferta, fondos_codigos, fondos_programa FROM licitaciones "
            "WHERE id_externo = 'LFC-1'"
        ).fetchone()
    return tuple(fila)


def test_releer_no_borra_lo_que_otra_fase_no_publica(db: Any) -> None:
    completo: dict[str, Any] = {
        "max_lotes_oferta": 2,
        "fondos_codigos": "EU,FEDER",
        "fondos_programa": "PO 2021-2027",
        "contacto": ContactoOrgano(CORREO, "912345678"),
    }
    _guardar(**completo)
    _guardar(**completo)
    _guardar()

    assert _fondos(db) == (2, "EU,FEDER", "PO 2021-2027")
    assert contacto_de("LFC-1") == {"email": CORREO, "telefono": "912345678"}


def test_una_correccion_cambia_enteros_el_contacto_y_los_fondos(db: Any) -> None:
    _guardar(
        fondos_codigos="EU,FEDER",
        fondos_programa="PO 2021-2027",
        contacto=ContactoOrgano(CORREO, "912345678"),
    )
    _guardar(fondos_codigos="NO-EU", contacto=ContactoOrgano("otro@ayto.example"))

    # Ni el programa ni el teléfono eran de lo que se publica ahora.
    assert _fondos(db) == (None, "NO-EU", None)
    assert contacto_de("LFC-1") == {"email": "otro@ayto.example", "telefono": None}


def test_el_aviso_de_la_pscp_no_pisa_el_programa_que_da_el_dataset(db: Any) -> None:
    def aviso(codigos: str) -> None:
        guardar_condiciones_de_avisos(
            [
                CondicionesDeAviso(
                    "LFC-1",
                    condiciones=CondicionesCodice(),
                    fondos_codigos=codigos,
                    contacto=ContactoOrgano(CORREO),
                )
            ]
        )

    _guardar()
    aviso("NO-EU")
    assert _fondos(db)[1] == "NO-EU"
    assert contacto_de("LFC-1") == {"email": CORREO, "telefono": None}

    # Rectificado: lo que había no nombra ningún programa, así que vale lo de ahora.
    aviso("EU")
    assert _fondos(db)[1] == "EU"
    aviso("NO-EU")
    assert _fondos(db)[1] == "NO-EU"

    _guardar(fondos_codigos="EU,FEDER")
    aviso("EU")
    assert _fondos(db)[1] == "EU,FEDER"


def test_el_programa_se_guarda_aunque_no_vengan_los_codigos(db: Any) -> None:
    _guardar(fondos_codigos="EU,FEDER")
    _guardar(fondos_programa="PO 2021-2027")
    assert _fondos(db)[1:] == ("EU,FEDER", "PO 2021-2027")


def test_el_contacto_se_borra_con_su_expediente(db: Any) -> None:
    _guardar(contacto=ContactoOrgano(CORREO))
    with db.connect() as c:
        c.execute("DELETE FROM licitaciones WHERE id_externo = 'LFC-1'")

    assert contacto_de("LFC-1") is None


# ── Lo que se enseña ─────────────────────────────────────────────────────────


def test_el_contacto_solo_lo_da_la_ficha_con_sesion(client: Any, auth: dict[str, str]) -> None:
    upsert_licitaciones(
        [
            Licitacion(
                id_externo="LFC-1",
                titulo="Servicio de mantenimiento de sistemas SAP",
                cpv="72000000",
                organo_contratacion="Ayuntamiento de Pruebas",
                fecha_publicacion="2026-09-01",
                importe=250_000.0,
                fondos_codigos="EU,FEDER",
                max_lotes_oferta=2,
                contacto=ContactoOrgano(CORREO, "912345678"),
            )
        ]
    )
    refrescar_vista_canonicas()
    ficha = "/api/v1/licitaciones/LFC-1"

    con_clave = client.get(ficha, headers=auth)
    assert con_clave.status_code == 200, con_clave.text
    assert con_clave.json()["contacto"] is None
    # Lo demás sí: son datos del contrato.
    assert con_clave.json()["max_lotes_oferta"] == 2
    assert con_clave.json()["fondos"] == {
        "europeos": True,
        "programas": ["FEDER (desarrollo regional)"],
        "descripcion": None,
    }

    exportado = client.get("/api/v1/exports/download?format=csv", headers=auth)
    assert exportado.status_code == 200 and "LFC-1" in exportado.text
    publica = client.get(f"/api/v1/publico/licitaciones/{codificar_ref('LFC-1')}")
    for respuesta in (con_clave, exportado, publica):
        assert CORREO not in respuesta.text and "912345678" not in respuesta.text
    assert publica.status_code == 200, publica.text
    assert CATALOGO["licitacion_contacto"].visibilidad is Visibilidad.OCULTA

    sesion = abrir_sesion("contacto@example.com", client)
    assert sesion.get("/licitaciones/LFC-1").json()["contacto"] == {
        "email": CORREO,
        "telefono": "912345678",
    }


def test_la_ficha_dice_que_no_consta(client: Any, auth: dict[str, str]) -> None:
    sembrar_licitacion("LFC-VACIA", "Soporte SAP")
    ficha = client.get("/api/v1/licitaciones/LFC-VACIA", headers=auth).json()

    assert ficha["fondos"] is None
    assert ficha["max_lotes_oferta"] is ficha["max_lotes_adjudicacion"] is None


def test_la_lista_trae_los_fondos_en_plazo_y_fuera_de_el(client: Any, api_db: Any) -> None:
    def dia(dias: int) -> str:
        return f"{(hoy_peninsular() + timedelta(days=dias)).isoformat()}T12:00:00+00:00"

    for sufijo, codigos in (("SI", "EU,PRTR"), ("NO", "NO-EU"), ("NC", None)):
        for cuando, plazo in (("ABIERTA", dia(20)), ("CERRADA", dia(-20))):
            sembrar_licitacion(
                f"{cuando}-{sufijo}",
                "Soporte SAP",
                tecnologia="SAP",
                fecha_limite=plazo,
                fondos_codigos=codigos,
            )
    sesion = abrir_sesion("fondos@example.com", client)
    olvidar_fuera_de_plazo()

    en_plazo = sesion.get("/licitaciones/en-plazo").json()["items"]
    fuera = sesion.get("/licitaciones/fuera-de-plazo").json()
    assert {i["id_externo"]: i["fondos_ue"] for i in en_plazo} | dict(
        zip(fuera["id_externo"], fuera["fondos_ue"], strict=True)
    ) == {
        f"{cuando}-{sufijo}": hay
        for cuando in ("ABIERTA", "CERRADA")
        for sufijo, hay in (("SI", True), ("NO", False), ("NC", None))
    }


# ── El aviso de la oportunidad ───────────────────────────────────────────────


@pytest.fixture()
def por_lotes(client: Any, api_db: Any) -> tuple[Sesion, list[int]]:
    """Un expediente de tres lotes, a dos de los cuales deja presentarse, y sus tres oportunidades."""
    sembrar_licitacion("LFC-L", "Soporte SAP por lotes", max_lotes_oferta=2)
    with connect() as c:
        lotes = [
            c.execute(
                "INSERT INTO lotes (licitacion_id, numero, titulo, fecha_extraccion) "
                "VALUES ('LFC-L', %s, 'Soporte', '2026-09-01') RETURNING id",
                (numero,),
            ).fetchone()[0]
            for numero in ("1", "2", "3")
        ]
    sesion = abrir_sesion("lotes@example.com", client)
    return sesion, [abrir_oportunidad(sesion, "LFC-L", lote_id=lote)["id"] for lote in lotes]


def _aviso(sesion: Sesion, pursuit_id: int) -> Any:
    respuesta = sesion.get(f"/pursuits/{pursuit_id}")
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()["limite_lotes"]


def test_el_limite_de_adjudicacion_tambien_avisa_y_sin_limites_no(
    por_lotes: tuple[Sesion, list[int]], db: Any
) -> None:
    sesion, (primera, *_) = por_lotes
    for oferta, adjudicacion, esperado in (
        (3, 1, {"abiertas": 3, "max_oferta": 3, "max_adjudicacion": 1}),
        (None, 3, None),
        (None, None, None),
    ):
        with db.connect() as c:
            c.execute(
                "UPDATE licitaciones SET max_lotes_oferta = %s, max_lotes_adjudicacion = %s "
                "WHERE id_externo = 'LFC-L'",
                (oferta, adjudicacion),
            )
        assert _aviso(sesion, primera) == esperado


def test_las_oportunidades_de_otra_organizacion_no_cuentan(
    por_lotes: tuple[Sesion, list[int]],
) -> None:
    with connect() as c:
        lote = c.execute("SELECT min(id) FROM lotes WHERE licitacion_id = 'LFC-L'").fetchone()[0]
    ajena = abrir_sesion("ajena-lotes@example.com", navegador())

    assert _aviso(ajena, abrir_oportunidad(ajena, "LFC-L", lote_id=lote)["id"]) is None
