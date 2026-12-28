"""Escenario del DEUC y los anexos prerrellenados (CU-46)."""

from __future__ import annotations

from typing import Any

from scraper._document_extractors import _extract_docx_paginas
from services.docx_minimo import CONTENT_TYPE_DOCX
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    crear_equipo,
    declarar_nif,
    exigir,
    hecho,
    insertar,
    mover,
    sembrar_documento,
    sembrar_ficha,
    sembrar_lote,
)
from tests.test_rls_tenant_scope_integration import rol_runtime  # noqa: F401 -- fixture

_NIF = "B12345674"  # pragma: allowlist secret -- NIF de prueba
_LICITADOR = {
    "domicilio": "Calle Mayor, 1, 28001 Madrid",
    "persona_contacto": "Departamento de licitaciones",
    "telefono": "910000000",
    "email": "ofertas@example.com",
    "pyme": True,
    "firmante_nombre": "Persona Firmante",
    "firmante_cargo": "administración única",
}
_PAGINAS = [
    "ÍNDICE\nANEXO II. MODELO DE DECLARACIÓN RESPONSABLE ........ 3",
    "La solvencia económica se acredita con un volumen anual de 300.000 euros.",
    "ANEXO II\nMODELO DE DECLARACIÓN RESPONSABLE\nD./Dª ............ con DNI ........",
]


def _sembrar_pliego(licitacion_id: str) -> int:
    """El pliego extraído y su ficha, como los deja la ingesta."""
    documento_id = sembrar_documento(licitacion_id, status="extracted")
    inicio = 0
    for numero, texto in enumerate(_PAGINAS, start=1):
        insertar(
            "documento_pages",
            documento_id=documento_id,
            page_number=numero,
            texto=texto,
            start_offset=inicio,
            end_offset=inicio + len(texto),
            ocr=False,
        )
        inicio += len(texto) + 1

    def pide(texto: str, pagina: int, **campos: Any) -> dict[str, Any]:
        return hecho(documento_id, texto, pagina, _PAGINAS[pagina - 1], **campos)

    sembrar_ficha(
        licitacion_id,
        economic_solvency=[pide("Resumen redactado por el modelo", 2)],
        required_documents=[
            pide("DEUC", 2, name="DEUC", scope="sobre_a"),
            pide("Anexo II", 3, name="Declaración responsable", scope="sobre_a"),
            pide("Precio", 3, name="Oferta económica", scope="sobre_c"),
            pide("Memoria", 3, name="Memoria técnica", scope="sobre_b"),
        ],
    )
    return documento_id


def _ajustar(sesion: Sesion, oid: int, codigo: int = 200, **cambios: Any) -> None:
    exigir(sesion.put(f"/organizations/{oid}/settings", json=cambios), codigo)


def _word(sesion: Sesion, pid: int, plantilla: str, **params: Any) -> str:
    descarga = sesion.get(f"/pursuits/{pid}/kit/documentos/{plantilla}.docx", params=params)
    assert descarga.status_code == 200, descarga.text
    assert descarga.headers["content-type"] == CONTENT_TYPE_DOCX
    assert descarga.headers["content-disposition"].startswith("attachment;")
    return "\n".join(_extract_docx_paginas(descarga.content))


def test_cu46_de_los_datos_de_la_empresa_al_documento_relleno(client, api_db):
    """CU-46 — se rellena lo guardado, se dice lo que falta y manda el modelo del pliego."""
    sembrar_licitacion("EXP-DOCS", "Soporte SAP")
    documento_id = _sembrar_pliego("EXP-DOCS")
    sesion = abrir_sesion("documentos@example.com", client)
    oportunidad = abrir_oportunidad(sesion, "EXP-DOCS")
    pid = oportunidad["id"]
    documentos = f"/pursuits/{pid}/kit/documentos"

    kit = sesion.get(f"/pursuits/{pid}/kit").json()
    assert {i["nombre"]: i["plantilla"] for i in kit["items"]} == {
        "DEUC": "deuc",
        "Declaración responsable": "declaracion_responsable",
        "Oferta económica": "oferta_economica",
        "Memoria técnica": None,
    }

    # Antes de guardar nada, la pantalla ya dice qué falta y dónde.
    antes = sesion.get(f"{documentos}/declaracion_responsable").json()
    faltan = {h["campo"]: h["donde"] for h in antes["faltan"]}
    assert (faltan["NIF"], faltan["domicilio"]) == ("identidad_fiscal", "organizacion")
    assert antes["identidad_restringida"] is False
    [modelo] = antes["modelos_pliego"]
    assert modelo["titulo"] == "ANEXO II MODELO DE DECLARACIÓN RESPONSABLE"
    cita = modelo["evidencia"]
    assert (cita["documento_id"], cita["page_number"]) == (documento_id, 3)
    # Y el enlace abre esa página con el encabezado resaltado.
    pagina = sesion.get(
        f"/licitaciones/EXP-DOCS/documentos/{documento_id}/paginas/3",
        params={"inicio": cita["start_offset"], "fin": cita["end_offset"]},
    )
    assert exigir(pagina)["resaltado_omitido"] is None

    # Se guardan una vez los datos de la empresa.
    _ajustar(sesion, sesion.organization_id, datos_licitador=_LICITADOR)
    declarar_nif(sesion, _NIF, razon_social="Consultora Zeta, S. L.")
    mover(sesion, pid, offer_price_eur=95_000.5, expected_version=oportunidad["version"])

    despues = sesion.get(f"{documentos}/declaracion_responsable").json()
    assert {h["donde"] for h in despues["faltan"]} == {"documento"}
    declaracion = _word(sesion, pid, "declaracion_responsable")
    for dato in ("Consultora Zeta, S. L.", _NIF, "Persona Firmante", "Calle Mayor, 1"):
        assert dato in declaracion, dato
    assert "[Completar: DNI de quien firma]" in declaracion

    deuc = _word(sesion, pid, "deuc")
    assert f"El pliego dice: «{_PAGINAS[1]}» [PCAP.pdf p. 2]" in deuc
    assert "Resumen redactado por el modelo" not in deuc

    oferta = _word(sesion, pid, "oferta_economica", iva_pct="21")
    # El 21 % de 95.000,50 es 19.950,105, que redondea a 19.950,11.
    for importe in ("95.000,50 €", "19.950,11 €", "114.950,61 €"):
        assert importe in oferta, importe
    assert "[Completar: tipo de IVA]" in _word(sesion, pid, "oferta_economica")

    exigir(sesion.get(f"{documentos}/oferta_economica", params={"iva_pct": 101}), 422)
    exigir(sesion.get(f"{documentos}/otro"), 422)


def test_cu46_una_oportunidad_de_un_lote_lo_dice_en_el_documento(client, api_db):
    """CU-46 — el DEUC nombra el lote; sin él, lo deja por completar."""
    sembrar_licitacion("EXP-LOTES", "Suministro por lotes")
    lote_id = sembrar_lote("EXP-LOTES", "2", "Licencias")
    sesion = abrir_sesion("lotes-docs@example.com", client)
    del_lote = abrir_oportunidad(sesion, "EXP-LOTES", lote_id=lote_id)["id"]
    assert "Lote 2 — Licencias" in _word(sesion, del_lote, "deuc")
    entera = abrir_oportunidad(sesion, "EXP-LOTES")["id"]
    assert "[Completar: lotes a los que te presentas" in _word(sesion, entera, "deuc")


def test_cu46_sin_texto_del_pliego_no_dice_que_no_haya_modelo(client, api_db):
    """CU-46 — «no lo hemos podido mirar» no es «el pliego no trae modelo»."""
    sembrar_licitacion("EXP-SIN-TEXTO", "Sin pliegos")
    sesion = abrir_sesion("sintexto@example.com", client)
    pid = abrir_oportunidad(sesion, "EXP-SIN-TEXTO")["id"]
    vista = sesion.get(f"/pursuits/{pid}/kit/documentos/deuc").json()
    assert (vista["modelos_pliego"], vista["modelos_sin_comprobar"]) == ([], True)


def test_cu46_quien_ve_y_quien_edita_los_datos_de_la_empresa(
    client,
    api_db,
    rol_runtime,  # noqa: F811 -- la RLS solo se ejerce con un rol sin BYPASSRLS
):
    """CU-46 — edita quien administra; el DNI no se admite; otra organización no llega."""
    sembrar_licitacion("EXP-PERMISOS", "Reservado")
    duena = abrir_sesion("duena-docs@example.com", client)
    lectora = abrir_sesion("lectora-docs@example.com")
    ajena = abrir_sesion("ajena-docs@example.com")
    oid = crear_equipo(duena, "Consultora", viewer=lectora)
    pid = abrir_oportunidad(duena, "EXP-PERMISOS", oid)["id"]
    suyo = {"organization_id": oid}
    ruta = f"/pursuits/{pid}/kit/documentos/declaracion_responsable"

    def guardado() -> Any:
        return duena.get(f"/organizations/{oid}/settings").json()["datos_licitador"]

    _ajustar(duena, oid, datos_licitador=_LICITADOR)
    _ajustar(duena, oid, 422, datos_licitador={**_LICITADOR, "firmante_dni": "00000000T"})
    _ajustar(lectora, oid, 403, datos_licitador=_LICITADOR)
    # Quien guarda otra cosa sin conocer estos datos no los borra.
    _ajustar(duena, oid, objetivo_anual_eur=500_000)
    assert guardado()["firmante_nombre"] == "Persona Firmante"
    # Vaciarlos es explícito.
    _ajustar(duena, oid, datos_licitador=None)
    assert guardado() is None
    _ajustar(duena, oid, datos_licitador=_LICITADOR)

    declarar_nif(duena, _NIF, oid, razon_social="Consultora Zeta")
    assert _NIF in _word(duena, pid, "declaracion_responsable", **suyo)

    # El NIF con el que concurre la casa solo lo lee quien la administra.
    vista = lectora.get(ruta, params=suyo).json()
    assert vista["identidad_restringida"] is True
    assert "NIF" in {h["campo"] for h in vista["faltan"]}
    de_lectora = _word(lectora, pid, "declaracion_responsable", **suyo)
    assert _NIF not in de_lectora
    assert "Persona Firmante" in de_lectora

    for documento in (ruta, f"{ruta}.docx"):
        exigir(ajena.get(documento), 404)
        exigir(ajena.get(documento, params=suyo), 403)
