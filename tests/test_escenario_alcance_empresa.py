"""Escenario de Equipo › Empresa: a cuántos concursos llegas y qué te abriría más."""

from __future__ import annotations

from datetime import timedelta

import pytest

from db.repositories.certificados_ens import reemplazar
from services.pdf_tabular import construir_pdf_tabular
from shared.dates import hoy_peninsular
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import crear_equipo, exigir, hecho, sembrar_documento, sembrar_ficha
from tests.test_registro_ens import certificado

pytestmark = pytest.mark.usefixtures("kdf_barato")


def test_cu52_que_acreditacion_abre_mas_concursos(client, api_db):
    """CU-52 — el alcance cuenta los abiertos y dice qué papel abriría los que se resisten."""
    cierra = (hoy_peninsular() + timedelta(days=20)).isoformat()
    for ref in ("EXP-AL-1", "EXP-AL-2", "EXP-AL-3"):
        sembrar_licitacion(ref, f"Soporte {ref}", fecha_limite=cierra, tecnologia="SAP")
    for ref, norma in (("EXP-AL-1", "ISO/IEC 27001"), ("EXP-AL-2", "ISO 9001")):
        doc = sembrar_documento(ref)
        sembrar_ficha(ref, certifications=[hecho(doc, f"Certificado {norma}", name=norma)])

    duena = abrir_sesion("alcance-duena@example.com", client)
    lectora = abrir_sesion("alcance-lectora@example.com")
    ajena = abrir_sesion("alcance-ajena@example.com")
    oid = crear_equipo(duena, "Empresa de Pruebas", viewer=lectora)
    ruta = f"/organizations/{oid}/alcance"

    # Sin tecnologías en el ámbito no se levanta ningún edificio.
    assert exigir(duena.get(ruta))["tecnologias"] == []

    exigir(duena.put(f"/organizations/{oid}/settings", json={"tecnologias": ["SAP"]}))
    cert = {"nombre": "ISO 9001", "tipo": "certificacion_tecnica"}
    exigir(duena.put(f"/organizations/{oid}/capabilities", json={"certificaciones": [cert]}))

    alcance = exigir(lectora.get(ruta))
    estados = {
        lic["id_externo"]: lic["estado"]
        for tecnologia in alcance["tecnologias"]
        for lic in tecnologia["licitaciones"]
    }
    assert estados == {"EXP-AL-1": "falta", "EXP-AL-2": "cumple", "EXP-AL-3": "sin_leer"}
    assert (alcance["total"], alcance["cumple"], alcance["sin_leer"]) == (3, 1, 1)
    assert [(o["nombre"], o["abre"]) for o in alcance["opciones"]] == [("ISO 27001", 1)]

    # Qué le falta a cada documento de la oferta: la económica no pide el correo.
    datos = {"firmante_nombre": "Ana Ruiz", "firmante_cargo": "Gerencia", "domicilio": "C/ Uno, 1"}
    exigir(duena.put(f"/organizations/{oid}/settings", json={"datos_licitador": datos}))
    nif = {"nif": "B12345674", "razon_social": "Empresa de Pruebas, S. L.", "principal": True}
    exigir(duena.put(f"/organizations/{oid}/nifs", json={"nifs": [nif]}))
    faltan = {d["plantilla"]: d["faltan"] for d in exigir(lectora.get(ruta))["documentos"]}
    assert faltan["oferta_economica"] == []
    assert faltan["declaracion_responsable"] == ["correo electrónico"]
    assert "teléfono" in faltan["deuc"]

    exigir(ajena.get(ruta), 403)


def test_cu53_el_ens_que_dice_el_ccn_cuenta_desde_el_primer_dia(client, api_db):
    """CU-53 — sin contratos ganados, el NIF basta para traer el ENS y llegar a quien lo pide."""
    hoy = hoy_peninsular()
    reemplazar([certificado(1, caduca_en=hoy + timedelta(days=365))])
    cierra = (hoy + timedelta(days=20)).isoformat()
    sembrar_licitacion("EXP-ENS", "Soporte", fecha_limite=cierra, tecnologia="SAP")
    pide = "ENS categoría media"
    sembrar_ficha("EXP-ENS", certifications=[hecho(sembrar_documento("EXP-ENS"), pide, name=pide)])

    duena = abrir_sesion("alta-duena@example.com", client)
    sabemos = exigir(duena.get("/me/profile/propuesta", params={"nif": "B12345674"}))
    assert (sabemos["contratos"], sabemos["domicilio"]) == (0, "CALLE SOL, 1, GRANADA")

    oid = crear_equipo(duena, sabemos["empresa"])
    ajustes = {"tecnologias": ["SAP"], "datos_licitador": {"domicilio": sabemos["domicilio"]}}
    exigir(duena.put(f"/organizations/{oid}/settings", json=ajustes))
    capacidad = {"certificaciones": sabemos["certificaciones"]}
    exigir(duena.put(f"/organizations/{oid}/capabilities", json=capacidad))

    alcance = exigir(duena.get(f"/organizations/{oid}/alcance"))
    assert (alcance["total"], alcance["cumple"]) == (1, 1)


def test_cu10_cambiar_el_ambito_del_equipo_cambia_el_radar_en_el_momento(client, api_db):
    """CU-10 — el ranking se guarda cinco minutos, y el ámbito nuevo no espera a que caduquen."""
    cierra = (hoy_peninsular() + timedelta(days=20)).isoformat()
    for ref, tecnologia in (("EXP-AM-1", "SAP"), ("EXP-AM-2", "ORACLE")):
        sembrar_licitacion(ref, f"Soporte {ref}", fecha_limite=cierra, tecnologia=tecnologia)
    duena = abrir_sesion("ambito-duena@example.com", client)
    oid = crear_equipo(duena, "Empresa con ámbito")

    def en_el_radar() -> set[str]:
        ranking = exigir(duena.get(f"/analytics/scoring?limit=24&organization_id={oid}"))
        return {fila["id_externo"] for fila in ranking["opportunities"]}

    assert en_el_radar() == {"EXP-AM-1", "EXP-AM-2"}
    exigir(duena.put(f"/organizations/{oid}/settings", json={"tecnologias": ["SAP"]}))
    assert en_el_radar() == {"EXP-AM-1"}


def test_cu45_la_caducidad_se_lee_del_pdf_sin_guardar_nada(client, api_db):
    """CU-45 — soltar el certificado propone qué es y hasta cuándo; no crea el documento."""
    duena = abrir_sesion("lectura-duena@example.com", client)
    lectora = abrir_sesion("lectura-lectora@example.com")
    oid = crear_equipo(duena, "Certificados de Pruebas", viewer=lectora)
    documentos = f"/organizations/{oid}/documentos"
    pdf = construir_pdf_tabular([{"Válido hasta": "30/06/2027"}], "Certificado ISO 9001")

    def enviar(quien: Sesion, datos: bytes, tipo: str):
        cabeceras = {**quien.cab, "content-type": tipo}
        ruta = f"/api/v1{documentos}/lectura"
        return quien.client.post(ruta, content=datos, headers=cabeceras)

    lectura = exigir(enviar(duena, pdf, "application/pdf"))
    assert (lectura["tipo"], lectura["nombre"]) == ("certificacion_tecnica", "ISO 9001")
    assert lectura["vigente_hasta"] == "2027-06-30"
    assert exigir(duena.get(documentos)) == []

    exigir(enviar(lectora, pdf, "application/pdf"), 403)
    exigir(enviar(duena, b"GIF89a", "image/gif"), 415)
