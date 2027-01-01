"""Escenario del DEUC y los anexos prerrellenados (CU-46)."""

from __future__ import annotations

from typing import Any

import pytest

from scraper._document_extractors import _extract_docx_paginas
from services import control_oferta
from services.docx_minimo import CONTENT_TYPE_DOCX
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    almacen,  # noqa: F401 -- fixture
    crear_equipo,
    declarar_nif,
    exigir,
    hecho,
    insertar,
    mover,
    sembrar_documento,
    sembrar_ficha,
    sembrar_lote,
    subir_adjunto,
)
from tests.test_escenario_biblioteca import _PDF, _dia, _subir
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


def test_cu46_control_de_entrega_y_esfuerzo(client, api_db, rol_runtime):  # noqa: F811
    """CU-46, CU-24 — ni una revisión obsoleta ni otra organización pisan la entrega."""
    sembrar_licitacion("EXP-ENTREGA", "Soporte")
    _sembrar_pliego("EXP-ENTREGA")
    sesion = abrir_sesion("entrega@example.com", client)
    pid = abrir_oportunidad(sesion, "EXP-ENTREGA")["id"]
    url = f"/pursuits/{pid}/kit/control"

    def guardar(cuerpo: dict[str, Any], codigo: int = 200, **cambios: Any) -> Any:
        return exigir(sesion.put(url, json={**cuerpo, **cambios}), codigo)

    control = sesion.get(url).json()
    assert control["bloqueos"]
    datos = {"revision": 0, "huella": control["huella"], "horas": 2.5, "coste_eur": 100}
    guardar(datos, 422, confirmar=True)
    assert guardar(datos)["horas"] == 2.5
    guardar(datos, 409)
    item = sesion.get(f"/pursuits/{pid}/kit").json()["items"][0]
    marca = {"clave": item["clave"], "listo": True, "huella": item["huella"]}
    exigir(sesion.post(f"/pursuits/{pid}/kit", json=marca))
    guardar(datos, 409, revision=1)
    actual = sesion.get(url).json()
    assert actual["revisar"] and not actual["vigente"]
    revision = {**datos, "revision": 1, "huella": actual["huella"], "confirmar": True}
    guardar(revision, 422, excepcion="   ")
    guardar(revision, 409, excepcion="En papel", oferta_id=99999)
    revisada = guardar(revision, excepcion="Revisado en papel")
    assert revisada["vigente"]
    assert revisada["historial"][0]["excepcion"] == "Revisado en papel"
    preventa = sesion.get("/pursuits/direccion").json()["preventa"]
    assert preventa["coste_eur"] == 100 and preventa["horas"] == 2.5
    otra = abrir_sesion("otra-entrega@example.com", client)
    exigir(otra.get(url), 404)


def test_cu46_un_campo_nuevo_del_contraste_no_deja_obsoleta_la_revision(
    client, api_db, monkeypatch
):
    """CU-46 — lo ya revisado sigue vigente aunque el contraste gane `falta_declarar`."""
    sembrar_licitacion("EXP-HUELLA", "Soporte")
    _sembrar_pliego("EXP-HUELLA")
    sesion = abrir_sesion("huella@example.com", client)
    url = f"/pursuits/{abrir_oportunidad(sesion, 'EXP-HUELLA')['id']}/kit/control"
    antes = exigir(sesion.get(url))["huella"]
    contrastar = control_oferta.build_checklist
    marcados = []

    def con_el_campo(*args: Any, **kwargs: Any) -> Any:
        contraste = contrastar(*args, **kwargs)
        for item in (item for familia in contraste.familias for item in familia.items):
            item.falta_declarar = True
            marcados.append(item)
        return contraste

    monkeypatch.setattr(control_oferta, "build_checklist", con_el_campo)
    assert exigir(sesion.get(url))["huella"] == antes
    assert marcados


def test_cu46_doble_revision_de_la_misma_matriz(client, api_db, almacen):  # noqa: F811
    sembrar_licitacion("EXP-DOBLE", "Soporte")
    documento = _sembrar_pliego("EXP-DOBLE")
    primera = abrir_sesion("primera@example.com", client)
    segunda = abrir_sesion("segunda@example.com")
    oid = crear_equipo(primera, "Comité", member=segunda)
    pid = abrir_oportunidad(primera, "EXP-DOBLE", oid)["id"]
    original = exigir(_subir(primera, oid, "DEUC.pdf", vigente_hasta=_dia(7)), 201)
    adjunto = exigir(subir_adjunto(primera, pid, "DEUC.pdf", _PDF, "application/pdf", oid=oid), 201)
    url = f"/pursuits/{pid}/kit/control?organization_id={oid}"
    control = primera.get(url).json()
    requisito = control["requisitos"][0]
    assert requisito["origen"][0]["documento_id"] == documento
    datos = {
        "revision": 0,
        "huella": control["huella"],
        "doble": True,
        "confirmar": True,
        "evidencias": {requisito["clave"]: adjunto["id"]},
        "excepcion": "Resto en papel",
    }
    exigir(primera.put(url, json={**datos, "evidencias": {"inexistente": 1}}), 422)
    guardada = exigir(primera.put(url, json=datos))
    assert guardada["pendiente_segunda"] and not guardada["vigente"]
    validar = {**datos, "segunda": True, "revision": 1}
    exigir(primera.put(url, json=validar), 422)
    exigir(segunda.put(url, json={**validar, "evidencias": {}}), 409)
    exigir(segunda.put(url, json={**validar, "doble": False}), 422)
    # La primera persona no comprobó la firma: el aviso habla de la casilla, no de
    # un cambio de versión que no ha ocurrido.
    solo_firma = exigir(segunda.put(url, json={**validar, "firma": True}), 422)
    assert "desmarca la casilla" in solo_firma["detail"]
    final = exigir(segunda.put(url, json=validar))
    assert final["vigente"] and not final["pendiente_segunda"]
    assert final["historial"][0]["evidencias"] == datos["evidencias"]

    vencido = {"titulo": "DEUC", "tipo": "certificado", "vigente_hasta": _dia(-1)}
    exigir(primera.patch(f"/organizations/{oid}/documentos/{original['id']}", json=vencido))
    caducada = segunda.get(url).json()
    assert caducada["revisar"] and not caducada["vigente"]
    assert any("Evidencia caducada: DEUC.pdf" in aviso for aviso in caducada["avisos"])

    # Con la firma ya comprobada, a la segunda persona solo le falta marcarla.
    nueva = {**datos, "revision": 2, "huella": caducada["huella"], "firma": True}
    exigir(primera.put(url, json=nueva))
    sin_firma = {**nueva, "segunda": True, "revision": 3, "firma": False}
    sin_marcar = exigir(segunda.put(url, json=sin_firma), 422)
    assert "Comprueba la firma y marca su casilla" in sin_marcar["detail"]
    # Un cambio de verdad sigue pidiendo otra primera revisión.
    exigir(segunda.put(url, json={**sin_firma, "evidencias": {}}), 409)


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
