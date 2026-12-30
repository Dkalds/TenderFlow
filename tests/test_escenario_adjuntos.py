"""Escenarios de los adjuntos propios de una oportunidad: lo que el equipo escribe."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

import pytest

from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    almacen,  # noqa: F401 -- fixture
    crear_equipo,
    exigir,
    subir_adjunto,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")

_PDF = b"%PDF-1.4\n% propuesta tecnica de prueba\n%%EOF\n"


@pytest.mark.usefixtures("almacen")
def test_cu27_adjuntos_subir_descargar_y_retirar(client, api_db):
    """CU-27 — la propuesta del equipo vive en la oportunidad, y solo quien escribe la toca."""
    sembrar_licitacion("EXP-ADJ-ESC", "Implantación de SAP S/4HANA")
    duena = abrir_sesion("duena.adjuntos@example.com", client, nombre="Marta Díaz")
    lectora = abrir_sesion("lectora.adjuntos@example.com")
    oid = crear_equipo(duena, "Integradora Adjuntos", viewer=lectora)
    en = {"organization_id": oid}
    pid = abrir_oportunidad(duena, "EXP-ADJ-ESC", oid)["id"]

    # Antes de elegir un fichero, la consola sabe si puede subirse y qué cabe.
    politica = duena.get("/pursuits/adjuntos/politica").json()
    assert politica["almacen_disponible"] is True
    assert politica["max_bytes"] == 25 * 1024 * 1024
    pdf = next(t for t in politica["tipos"] if t["content_type"] == "application/pdf")
    assert pdf["extensiones"] == [".pdf"]

    # Sube la propuesta; el nombre conserva la tilde y la fila dice quién la subió.
    subida = subir_adjunto(duena, pid, "Propuesta técnica.pdf", _PDF, "application/pdf", oid=oid)
    adjunto = exigir(subida, 201)
    assert adjunto["filename"] == "Propuesta técnica.pdf"
    assert adjunto["size_bytes"] == len(_PDF)
    assert adjunto["uploaded_by_name"] == "Marta Díaz"
    assert "blob_key" not in adjunto
    uno = f"/pursuits/adjuntos/{adjunto['id']}"

    # El mismo fichero otra vez no se duplica; un tipo fuera de la lista no entra.
    exigir(subir_adjunto(duena, pid, "copia.pdf", _PDF, "application/pdf", oid=oid), 409)
    exe = "application/x-msdownload"
    exigir(subir_adjunto(duena, pid, "instalador.exe", b"MZ", exe, oid=oid), 415)

    # Quien solo lee ve la lista y descarga, pero no sube ni retira.
    vista = exigir(lectora.get(f"/pursuits/{pid}/adjuntos", params=en))
    assert [a["filename"] for a in vista] == ["Propuesta técnica.pdf"]
    exigir(subir_adjunto(lectora, pid, "otra.txt", b"nota de la lectora", oid=oid), 403)
    exigir(lectora.delete(uno, params=en), 403)

    # La descarga va por un enlace firmado que caduca, con la sesión delante.
    enlace = exigir(lectora.get(f"{uno}/enlace", params=en))
    # La organización se añade a la query firmada, no la sustituye: el enlace ya
    # lleva `exp` y `t`, y es lo que hace la consola.
    descarga = lectora.client.get(f"{enlace['path']}&organization_id={oid}")
    assert (descarga.status_code, descarga.content) == (200, _PDF)
    assert "attachment" in descarga.headers["content-disposition"]

    # Otra organización no lo alcanza ni por su id.
    ajena = abrir_sesion("ajena.adjuntos@example.com")
    exigir(ajena.get(f"{uno}/enlace"), 404)
    # Ni con el enlace firmado que le pasen, ni leyendo, subiendo o retirando.
    exigir(ajena.client.get(enlace["path"]), 404)
    exigir(ajena.client.get(f"{enlace['path']}&organization_id={oid}"), 403)
    for organizacion, esperado in ((ajena.organization_id, 404), (oid, 403)):
        exigir(subir_adjunto(ajena, pid, "otro.txt", b"otro", oid=organizacion), esperado)
    exigir(ajena.get(f"/pursuits/{pid}/adjuntos"), 404)
    exigir(ajena.delete(uno), 404)
    suyos = duena.get(f"/pursuits/{pid}/adjuntos", params=en).json()
    assert [a["id"] for a in suyos] == [adjunto["id"]]

    # La dueña lo retira y deja de aparecer en la oportunidad.
    exigir(duena.delete(uno, params=en), 204)
    assert duena.get(f"/pursuits/{pid}/adjuntos", params=en).json() == []


def test_cu27_sin_almacen_la_politica_lo_dice_y_la_subida_no_promete(client, api_db, monkeypatch):
    """CU-27 — un entorno sin almacén lo declara antes de subir, y no acepta ficheros."""
    from shared.object_store import reset_object_store_cache

    monkeypatch.delenv("DOCUMENT_BLOB_DIR", raising=False)
    monkeypatch.delenv("DOCUMENT_BLOB_BUCKET", raising=False)
    reset_object_store_cache()

    sembrar_licitacion("EXP-ADJ-SIN", "Soporte de nóminas")
    ana = abrir_sesion("ana.sinalmacen@example.com", client)
    pid = abrir_oportunidad(ana, "EXP-ADJ-SIN")["id"]

    assert ana.get("/pursuits/adjuntos/politica").json()["almacen_disponible"] is False
    exigir(subir_adjunto(ana, pid, "propuesta.pdf", _PDF, "application/pdf"), 503)
    assert ana.get(f"/pursuits/{pid}/adjuntos").json() == []


# Memoria de la organización (ADR-040).

_PROPUESTA = (
    "Metodología de migración. En la Diputación migramos el ERP a SAP S/4HANA "
    "en nueve meses, con un equipo de doce personas y sin parada de servicio."
).encode()
_NOTA_AJENA = (
    "Metodología de migración de la otra empresa: pasamos el ERP a Oracle Fusion "
    "en dos años y con parada de servicio."
).encode()
_PREGUNTA = {"question": "¿Qué metodología de migración del ERP hemos seguido?"}


def _respuesta_de_prueba(*_args: object, **_kwargs: object) -> Any:
    yield "Respuesta de prueba."


def _preguntar(sesion: Sesion, oid: int) -> list[dict[str, Any]]:
    """Las citas de documentos propios que acompañan a una pregunta al Investigador."""
    with patch("llm.client.stream_llm_response", _respuesta_de_prueba):
        respuesta = sesion.post("/ask", params={"organization_id": oid}, json=_PREGUNTA)
    assert respuesta.status_code == 200, respuesta.text
    return [
        cita
        for linea in respuesta.text.splitlines()
        if linea.startswith("data: {")
        for cita in json.loads(linea[6:]).get("fuentes_organizacion", [])
    ]


def _indexar_lo_encolado() -> None:
    """Hace de worker: en los tests nadie consume la cola por su cuenta."""
    from services.jobs import procesar_uno

    while procesar_uno("escenario-memoria") is not None:
        pass


def _fragmentos_guardados(attachment_id: int) -> int:
    """Filas de texto indexado de un adjunto, leídas sin pasar por la API.

    La API no distingue «no se devuelve» de «no existe»; para afirmar que
    desmarcar **borra**, hay que mirar la tabla.
    """
    from db.database import connect_read

    with connect_read() as c:
        fila = c.execute(
            "SELECT COUNT(*) FROM pursuit_attachment_chunks WHERE attachment_id = %s",
            (attachment_id,),
        ).fetchone()
    return int(fila[0])


def _adjuntar_texto(sesion: Sesion, pursuit_id: int, oid: int, nombre: str, datos: bytes) -> int:
    adjunto = exigir(subir_adjunto(sesion, pursuit_id, nombre, datos, oid=oid), 201)
    assert adjunto["indexable"] is False
    return int(adjunto["id"])


def _marcar(sesion: Sesion, attachment_id: int, oid: int, valor: bool, codigo: int = 200) -> Any:
    marcado = sesion.put(
        f"/pursuits/adjuntos/{attachment_id}/indexable",
        params={"organization_id": oid},
        json={"indexable": valor},
    )
    return exigir(marcado, codigo)


@pytest.mark.usefixtures("almacen")
def test_cu37_documentos_propios_indexados_citados_y_aislados(client, api_db, monkeypatch):
    """CU-37 — una organización indexa sus documentos, el Investigador los cita y otra no los alcanza.

    Es también la parte de CU-13 que toca al texto indexado: ni preguntando lo
    mismo ni pidiendo el adjunto por su identificador.
    """
    import services.embeddings as embeddings

    # Como el proceso de la API en producción: sin motor para embeber documentos,
    # así que el recorrido usa la búsqueda por palabras, que es determinista.
    monkeypatch.setattr(embeddings, "embeddings_masivos_disponibles", lambda: False)
    monkeypatch.setattr(embeddings, "embeddings_available", lambda: False)
    monkeypatch.setenv("MEMORIA_ORG_MAX_DOCUMENTOS", "1")

    sembrar_licitacion("EXP-MEM-A", "Migración del ERP provincial")
    sembrar_licitacion("EXP-MEM-B", "Renovación del ERP municipal")
    duena = abrir_sesion("duena.memoria@example.com", client, nombre="Marta Díaz")
    lectora = abrir_sesion("lectora.memoria@example.com")
    ajena = abrir_sesion("ajena.memoria@example.com")
    oid = crear_equipo(duena, "Integradora Memoria", viewer=lectora)
    en = {"organization_id": oid}
    oid_ajena = ajena.organization_id

    pid = abrir_oportunidad(duena, "EXP-MEM-A", oid)["id"]
    propio = _adjuntar_texto(duena, pid, oid, "Propuesta técnica.txt", _PROPUESTA)
    anexo = _adjuntar_texto(duena, pid, oid, "Anexo.txt", b"Anexo de precios de la propuesta.")
    pid_ajeno = abrir_oportunidad(ajena, "EXP-MEM-B")["id"]
    de_la_otra = _adjuntar_texto(ajena, pid_ajeno, oid_ajena, "Nota.txt", _NOTA_AJENA)

    # Antes de activar nada, la pantalla sabe cuántos documentos caben y de qué tipos.
    politica = duena.get("/pursuits/adjuntos/politica").json()
    assert politica["indexado_max_documentos"] == 1
    assert "text/plain" in politica["indexado_tipos"]
    assert "image/png" not in politica["indexado_tipos"]

    # Sin permiso no se cita nada, aunque el fichero esté subido.
    assert _preguntar(duena, oid) == []

    # Quien solo lee no concede el permiso; quien escribe sí, y queda pendiente.
    _marcar(lectora, propio, oid, True, 403)
    assert _marcar(duena, propio, oid, True)["index_status"] == "pending"
    # El tope es por organización: el segundo documento no entra.
    assert "tope" in _marcar(duena, anexo, oid, True, 422)["detail"]

    # La otra organización indexa lo suyo, que habla de lo mismo.
    _marcar(ajena, de_la_otra, oid_ajena, True)
    _indexar_lo_encolado()

    listado = duena.get(f"/pursuits/{pid}/adjuntos", params=en).json()
    assert {a["id"]: a["index_status"] for a in listado} == {propio: "indexed", anexo: None}
    assert _fragmentos_guardados(propio) > 0

    # El Investigador cita el documento propio: extracto literal, fichero,
    # página y oportunidad de origen. La lectora de la organización también lo ve.
    (cita,) = _preguntar(duena, oid)
    assert cita["attachment_id"] == propio
    assert (cita["filename"], cita["page_number"]) == ("Propuesta técnica.txt", 1)
    assert (cita["pursuit_id"], cita["licitacion_id"]) == (pid, "EXP-MEM-A")
    assert cita["licitacion_titulo"] == "Migración del ERP provincial"
    assert cita["cita"].rstrip("…") in _PROPUESTA.decode()
    assert [c["attachment_id"] for c in _preguntar(lectora, oid)] == [propio]

    # La otra organización, con la misma pregunta, solo recibe lo suyo...
    assert [c["attachment_id"] for c in _preguntar(ajena, oid_ajena)] == [de_la_otra]
    # ...no pregunta como si fuera de la primera, ni alcanza el adjunto por su id.
    exigir(ajena.post("/ask", params=en, json=_PREGUNTA), 403)
    _marcar(ajena, propio, oid_ajena, False, 404)
    exigir(ajena.get(f"/pursuits/adjuntos/{propio}/enlace"), 404)
    assert _fragmentos_guardados(propio) > 0

    # Desmarcar borra el texto indexado, no solo lo esconde.
    assert _marcar(duena, propio, oid, False)["index_status"] is None
    assert _fragmentos_guardados(propio) == 0
    assert _preguntar(duena, oid) == []
    assert [c["attachment_id"] for c in _preguntar(ajena, oid_ajena)] == [de_la_otra]

    # Retirar un adjunto indexado también lo borra.
    _marcar(duena, propio, oid, True)
    _indexar_lo_encolado()
    assert _fragmentos_guardados(propio) > 0
    exigir(duena.delete(f"/pursuits/adjuntos/{propio}", params=en), 204)
    assert _fragmentos_guardados(propio) == 0
    assert _preguntar(duena, oid) == []

    # Cada cambio de permiso está en el rastro de la organización (CU-32), con
    # ids y sin el nombre del fichero.
    rastro = duena.get(f"/organizations/{oid}/audit").json()["items"]
    cambios = [e for e in rastro if e["event_type"] == "pursuit_attachment.indexing_changed"]
    assert len(cambios) == 4
    assert all(json.loads(e["detail"])["attachment_id"] == propio for e in cambios)
    assert json.loads(cambios[0]["detail"])["motivo"] == "adjunto_retirado"
    assert "Propuesta" not in "".join(e["detail"] for e in cambios)
