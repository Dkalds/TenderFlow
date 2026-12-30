"""Escenario del DEUC y los anexos prerrellenados (CU-46).

Recorrido por la API con sesión real y contra Postgres. Ver
``tests/escenarios.py`` y ``docs/casos-de-uso.md``.
"""

from __future__ import annotations

from typing import Any

import pytest

from scraper._document_extractors import _extract_docx_paginas
from services.docx_minimo import CONTENT_TYPE_DOCX
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.test_escenario_adjuntos import _PDF, _subir, almacen  # noqa: F401 -- fixture
from tests.test_escenario_biblioteca import _dia
from tests.test_escenario_biblioteca import _subir as _subir_a_biblioteca
from tests.test_rls_tenant_scope_integration import rol_runtime  # noqa: F401 -- fixture

pytestmark = pytest.mark.usefixtures("kdf_barato")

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
    from db.database import connect
    from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
    from services.rag.fact_sheet import EXTRACTION_VERSION
    from shared.tender_facts import TenderFactSheet

    with connect() as c:
        documento_id = int(
            c.execute(
                "INSERT INTO documentos (licitacion_id, tipo, uri, filename, status, created_at, "
                "updated_at) VALUES (%s, 'legal', 'https://example.com/pcap.pdf', 'PCAP.pdf', "
                "'extracted', '2026-09-02', '2026-09-02') RETURNING id",
                (licitacion_id,),
            ).fetchone()[0]
        )
        inicio = 0
        for numero, texto in enumerate(_PAGINAS, start=1):
            c.execute(
                "INSERT INTO documento_pages (documento_id, page_number, texto, start_offset, "
                "end_offset, ocr) VALUES (%s, %s, %s, %s, %s, FALSE)",
                (documento_id, numero, texto, inicio, inicio + len(texto)),
            )
            inicio += len(texto) + 1

    def hecho(descripcion: str, pagina: int, **extra: Any) -> dict[str, Any]:
        cita = {
            "documento_id": documento_id,
            "page_number": pagina,
            "quote": _PAGINAS[pagina - 1],
        }
        return {"description": descripcion, "confidence": 0.9, "evidence": [cita], **extra}

    facts = TenderFactSheet.model_validate(
        {
            "economic_solvency": [hecho("Resumen redactado por el modelo", 2)],
            "required_documents": [
                hecho("DEUC", 2, name="DEUC", scope="sobre_a"),
                hecho("Anexo II", 3, name="Declaración responsable", scope="sobre_a"),
                hecho("Precio", 3, name="Oferta económica", scope="sobre_c"),
                hecho("Memoria", 3, name="Memoria técnica", scope="sobre_b"),
            ],
        }
    )
    TenderFactSheetsRepository().upsert(
        licitacion_id=licitacion_id,
        status="extracted",
        extraction_version=EXTRACTION_VERSION,
        model="prueba",
        facts=facts.model_dump(mode="json"),
        field_count=5,
        evidence_count=5,
    )
    return documento_id


def _oportunidad(sesion: Sesion, licitacion_id: str, organization_id: int) -> dict[str, Any]:
    creada = sesion.post(
        "/pursuits", json={"licitacion_id": licitacion_id, "organization_id": organization_id}
    )
    assert creada.status_code == 201, creada.text
    return creada.json()


def _ajustar(sesion: Sesion, organization_id: int, **cambios: Any) -> Any:
    return sesion.put(f"/organizations/{organization_id}/settings", json=cambios)


def _word(sesion: Sesion, pid: int, plantilla: str, **params: Any) -> str:
    descarga = sesion.get(f"/pursuits/{pid}/kit/documentos/{plantilla}.docx", params=params)
    assert descarga.status_code == 200, descarga.text
    assert descarga.headers["content-type"] == CONTENT_TYPE_DOCX
    assert descarga.headers["content-disposition"].startswith("attachment;")
    return "\n".join(_extract_docx_paginas(descarga.content))


def test_cu46_control_de_entrega_y_esfuerzo(client, api_db, rol_runtime):  # noqa: F811
    """CU-46, CU-24 — ni una revisión obsoleta ni otra organización pisan la entrega."""
    sembrar_licitacion("EXP-ENTREGA", "Soporte")
    _sembrar_pliego("EXP-ENTREGA")
    sesion = abrir_sesion("entrega@example.com", client)
    pid = _oportunidad(sesion, "EXP-ENTREGA", sesion.organization_id)["id"]
    url = f"/pursuits/{pid}/kit/control"
    control = sesion.get(url).json()
    assert control["bloqueos"]
    datos = {"revision": 0, "huella": control["huella"], "horas": 2.5, "coste_eur": 100}
    assert sesion.put(url, json={**datos, "confirmar": True}).status_code == 422
    guardado = sesion.put(url, json=datos)
    assert guardado.status_code == 200, guardado.text
    assert guardado.json()["horas"] == 2.5
    assert sesion.put(url, json=datos).status_code == 409
    item = sesion.get(f"/pursuits/{pid}/kit").json()["items"][0]
    marca = {"clave": item["clave"], "listo": True, "huella": item["huella"]}
    assert sesion.post(f"/pursuits/{pid}/kit", json=marca).status_code == 200
    assert sesion.put(url, json={**datos, "revision": 1}).status_code == 409
    actual = sesion.get(url).json()
    assert actual["revisar"] and not actual["vigente"]
    revision = {**datos, "revision": 1, "huella": actual["huella"], "confirmar": True}
    assert sesion.put(url, json={**revision, "excepcion": "   "}).status_code == 422
    assert (
        sesion.put(url, json={**revision, "excepcion": "En papel", "oferta_id": 99999}).status_code
        == 409
    )
    respuesta = sesion.put(url, json={**revision, "excepcion": "Revisado en papel"})
    assert respuesta.json()["vigente"]
    assert respuesta.json()["historial"][0]["excepcion"] == "Revisado en papel"
    preventa = sesion.get("/pursuits/direccion").json()["preventa"]
    assert preventa["coste_eur"] == 100 and preventa["horas"] == 2.5
    otra = abrir_sesion("otra-entrega@example.com", client)
    assert otra.get(url).status_code == 404


def test_cu46_doble_revision_de_la_misma_matriz(client, api_db, almacen):  # noqa: F811
    sembrar_licitacion("EXP-DOBLE", "Soporte")
    documento = _sembrar_pliego("EXP-DOBLE")
    primera = abrir_sesion("primera@example.com", client)
    segunda = abrir_sesion("segunda@example.com")
    oid = primera.post("/organizations", json={"name": "Comité"}).json()["id"]
    assert (
        primera.post(
            f"/organizations/{oid}/members", json={"email": segunda.email, "role": "member"}
        ).status_code
        == 201
    )
    pid = _oportunidad(primera, "EXP-DOBLE", oid)["id"]
    original = _subir_a_biblioteca(
        primera, oid, nombre="DEUC.pdf", datos=_PDF, vigente_hasta=_dia(7)
    )
    assert original.status_code == 201, original.text
    adjunto = _subir(primera, pid, oid, nombre="DEUC.pdf", tipo="application/pdf", datos=_PDF)
    url = f"/pursuits/{pid}/kit/control?organization_id={oid}"
    control = primera.get(url).json()
    requisito = control["requisitos"][0]
    assert requisito["origen"][0]["documento_id"] == documento
    datos = {
        "revision": 0,
        "huella": control["huella"],
        "doble": True,
        "confirmar": True,
        "evidencias": {requisito["clave"]: adjunto.json()["id"]},
        "excepcion": "Resto en papel",
    }
    assert primera.put(url, json={**datos, "evidencias": {"inexistente": 1}}).status_code == 422
    guardada = primera.put(url, json=datos).json()
    assert guardada["pendiente_segunda"] and not guardada["vigente"]
    validar = {**datos, "segunda": True, "revision": 1}
    assert primera.put(url, json=validar).status_code == 422
    assert segunda.put(url, json={**validar, "evidencias": {}}).status_code == 409
    assert segunda.put(url, json={**validar, "doble": False}).status_code == 422
    # Aquí la primera persona no comprobó la firma: el aviso habla de la casilla,
    # no de un cambio de versión que no ha ocurrido.
    solo_firma = segunda.put(url, json={**validar, "firma": True})
    assert solo_firma.status_code == 422
    assert "desmarca la casilla" in solo_firma.json()["detail"]
    final = segunda.put(url, json=validar)
    assert final.status_code == 200, final.text
    assert final.json()["vigente"] and not final.json()["pendiente_segunda"]
    assert final.json()["historial"][0]["evidencias"] == datos["evidencias"]

    cambio = primera.patch(
        f"/organizations/{oid}/documentos/{original.json()['id']}",
        json={"titulo": "DEUC", "tipo": "certificado", "vigente_hasta": _dia(-1)},
    )
    assert cambio.status_code == 200, cambio.text
    caducada = segunda.get(url).json()
    assert caducada["revisar"] and not caducada["vigente"]
    assert any("Evidencia caducada: DEUC.pdf" in aviso for aviso in caducada["avisos"])

    # Con la firma ya comprobada, a la segunda persona solo le falta marcarla.
    nueva = {**datos, "revision": 2, "huella": caducada["huella"], "firma": True}
    assert primera.put(url, json=nueva).status_code == 200
    sin_marcar = segunda.put(url, json={**nueva, "segunda": True, "revision": 3, "firma": False})
    assert sin_marcar.status_code == 422
    assert "Comprueba la firma y marca su casilla" in sin_marcar.json()["detail"]
    # Un cambio de verdad sigue pidiendo otra primera revisión.
    otro_vinculo = {**nueva, "segunda": True, "revision": 3, "firma": False, "evidencias": {}}
    assert segunda.put(url, json=otro_vinculo).status_code == 409


def test_cu46_de_los_datos_de_la_empresa_al_documento_relleno(client, api_db):
    """CU-46 — se rellena lo guardado, se dice lo que falta y manda el modelo del pliego."""
    sembrar_licitacion("EXP-DOCS", "Soporte SAP")
    documento_id = _sembrar_pliego("EXP-DOCS")
    sesion = abrir_sesion("documentos@example.com", client)
    oid = sesion.organization_id
    oportunidad = _oportunidad(sesion, "EXP-DOCS", oid)
    pid = oportunidad["id"]

    kit = sesion.get(f"/pursuits/{pid}/kit").json()
    assert {i["nombre"]: i["plantilla"] for i in kit["items"]} == {
        "DEUC": "deuc",
        "Declaración responsable": "declaracion_responsable",
        "Oferta económica": "oferta_economica",
        "Memoria técnica": None,
    }

    # Antes de guardar nada, la pantalla ya dice qué falta y dónde.
    antes = sesion.get(f"/pursuits/{pid}/kit/documentos/declaracion_responsable").json()
    faltan = {h["campo"]: h["donde"] for h in antes["faltan"]}
    assert faltan["NIF"] == "identidad_fiscal"
    assert faltan["domicilio"] == "organizacion"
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
    assert pagina.status_code == 200, pagina.text
    pagina = pagina.json()
    assert pagina["resaltado_omitido"] is None, pagina

    # Se guardan una vez los datos de la empresa.
    assert _ajustar(sesion, oid, datos_licitador=_LICITADOR).status_code == 200
    nifs = sesion.put(
        f"/organizations/{oid}/nifs",
        json={"nifs": [{"nif": _NIF, "razon_social": "Consultora Zeta, S. L.", "principal": True}]},
    )
    assert nifs.status_code == 200, nifs.text
    precio = sesion.patch(
        f"/pursuits/{pid}",
        json={"offer_price_eur": 95_000.5, "expected_version": oportunidad["version"]},
    )
    assert precio.status_code == 200, precio.text

    despues = sesion.get(f"/pursuits/{pid}/kit/documentos/declaracion_responsable").json()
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

    fuera_de_rango = sesion.get(
        f"/pursuits/{pid}/kit/documentos/oferta_economica", params={"iva_pct": 101}
    )
    assert fuera_de_rango.status_code == 422
    assert sesion.get(f"/pursuits/{pid}/kit/documentos/otro").status_code == 422


def test_cu46_una_oportunidad_de_un_lote_lo_dice_en_el_documento(client, api_db):
    """CU-46 — el DEUC nombra el lote; sin él, lo deja por completar."""
    from db.database import connect

    sembrar_licitacion("EXP-LOTES", "Suministro por lotes")
    with connect() as c:
        lote_id = c.execute(
            "INSERT INTO lotes (licitacion_id, numero, titulo, fecha_extraccion) "
            "VALUES ('EXP-LOTES', '2', 'Licencias', '2026-09-01T08:00:00+00:00') RETURNING id"
        ).fetchone()[0]
    sesion = abrir_sesion("lotes-docs@example.com", client)
    creada = sesion.post(
        "/pursuits",
        json={
            "licitacion_id": "EXP-LOTES",
            "organization_id": sesion.organization_id,
            "lote_id": lote_id,
        },
    )
    assert creada.status_code == 201, creada.text
    assert "Lote 2 — Licencias" in _word(sesion, creada.json()["id"], "deuc")
    entera = _oportunidad(sesion, "EXP-LOTES", sesion.organization_id)["id"]
    assert "[Completar: lotes a los que te presentas" in _word(sesion, entera, "deuc")


def test_cu46_sin_texto_del_pliego_no_dice_que_no_haya_modelo(client, api_db):
    """CU-46 — «no lo hemos podido mirar» no es «el pliego no trae modelo»."""
    sembrar_licitacion("EXP-SIN-TEXTO", "Sin pliegos")
    sesion = abrir_sesion("sintexto@example.com", client)
    pid = _oportunidad(sesion, "EXP-SIN-TEXTO", sesion.organization_id)["id"]
    vista = sesion.get(f"/pursuits/{pid}/kit/documentos/deuc").json()
    assert vista["modelos_pliego"] == []
    assert vista["modelos_sin_comprobar"] is True


def test_cu46_quien_ve_y_quien_edita_los_datos_de_la_empresa(
    client,
    api_db,
    tmp_db,
    rol_runtime,  # noqa: F811 -- la RLS solo se ejerce con un rol sin BYPASSRLS
):
    """CU-46 — edita quien administra; el DNI no se admite; otra organización no llega."""
    sembrar_licitacion("EXP-PERMISOS", "Reservado")
    duena = abrir_sesion("duena-docs@example.com", client)
    lectora = abrir_sesion("lectora-docs@example.com")
    ajena = abrir_sesion("ajena-docs@example.com")
    oid = duena.post("/organizations", json={"name": "Consultora"}).json()["id"]
    alta = duena.post(
        f"/organizations/{oid}/members", json={"email": lectora.email, "role": "viewer"}
    )
    assert alta.status_code == 201, alta.text
    pid = _oportunidad(duena, "EXP-PERMISOS", oid)["id"]
    suyo = {"organization_id": oid}
    ruta = f"/pursuits/{pid}/kit/documentos/declaracion_responsable"

    assert _ajustar(duena, oid, datos_licitador=_LICITADOR).status_code == 200
    con_dni = _ajustar(duena, oid, datos_licitador={**_LICITADOR, "firmante_dni": "00000000T"})
    assert con_dni.status_code == 422
    assert _ajustar(lectora, oid, datos_licitador=_LICITADOR).status_code == 403
    # Quien guarda otra cosa sin conocer estos datos no los borra.
    assert _ajustar(duena, oid, objetivo_anual_eur=500_000).status_code == 200
    guardado = duena.get(f"/organizations/{oid}/settings").json()
    assert guardado["datos_licitador"]["firmante_nombre"] == "Persona Firmante"
    # Vaciarlos es explícito.
    assert _ajustar(duena, oid, datos_licitador=None).status_code == 200
    assert duena.get(f"/organizations/{oid}/settings").json()["datos_licitador"] is None
    assert _ajustar(duena, oid, datos_licitador=_LICITADOR).status_code == 200

    nifs = duena.put(
        f"/organizations/{oid}/nifs",
        json={"nifs": [{"nif": _NIF, "razon_social": "Consultora Zeta", "principal": True}]},
    )
    assert nifs.status_code == 200, nifs.text
    assert _NIF in _word(duena, pid, "declaracion_responsable", **suyo)

    # El NIF con el que concurre la casa solo lo lee quien la administra.
    vista = lectora.get(ruta, params=suyo).json()
    assert vista["identidad_restringida"] is True
    assert "NIF" in {h["campo"] for h in vista["faltan"]}
    de_lectora = _word(lectora, pid, "declaracion_responsable", **suyo)
    assert _NIF not in de_lectora
    assert "Persona Firmante" in de_lectora

    for sufijo in ("", ".docx"):
        assert ajena.get(ruta + sufijo).status_code == 404
        assert ajena.get(ruta + sufijo, params=suyo).status_code == 403
