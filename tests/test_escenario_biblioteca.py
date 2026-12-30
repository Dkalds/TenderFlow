"""Escenarios de la biblioteca de documentos de la organización."""

from __future__ import annotations

import io
import json
import os
import zipfile
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from db.database import connect_read
from shared.dates import hoy_peninsular
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    almacen,  # noqa: F401 -- fixture
    crear_equipo,
    exigir,
    invitar,
    subir_adjunto,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")

_PDF = b"%PDF-1.4\n% certificado de prueba\n%%EOF\n"


def _dia(dias: int) -> str:
    return (hoy_peninsular() + timedelta(days=dias)).isoformat()


def _subir(
    sesion: Sesion,
    oid: int,
    nombre: str,
    datos: bytes = _PDF,
    content_type: str = "application/pdf",
    *,
    titulo: str = "",
    **query: str,
) -> Any:
    """La subida tal como la hace la consola: el título, en cabecera, no en la URL."""
    cabeceras = {**sesion.cab, "Content-Type": content_type, "X-Filename": quote(nombre, safe="")}
    if titulo:
        cabeceras["X-Titulo"] = quote(titulo, safe="")
    return sesion.client.post(
        f"/api/v1/organizations/{oid}/documentos",
        params={"tipo": "certificado", **query},
        content=datos,
        headers=cabeceras,
    )


def _binarios() -> list[bytes]:
    raiz = Path(os.environ["DOCUMENT_BLOB_DIR"])
    return sorted(f.read_bytes() for f in raiz.rglob("*") if f.is_file())


def _equipo(client: TestClient, sufijo: str) -> tuple[Sesion, Sesion, int]:
    """La propietaria, una persona de solo lectura y su organización compartida."""
    duena = abrir_sesion(f"duena.{sufijo}@example.com", client, nombre="Marta Díaz")
    lectora = abrir_sesion(f"lectora.{sufijo}@example.com")
    return duena, lectora, crear_equipo(duena, f"Integradora {sufijo}", viewer=lectora)


def _oportunidad(sesion: Sesion, expediente: str, oid: int) -> int:
    sembrar_licitacion(expediente, "Soporte de SAP")
    return int(abrir_oportunidad(sesion, expediente, oid)["id"])


def _copiar(sesion: Sesion, pid: int, oid: int, documento_id: int, codigo: int = 201) -> Any:
    copia = sesion.post(
        f"/pursuits/{pid}/adjuntos/desde-biblioteca",
        params={"organization_id": oid},
        json={"documento_id": documento_id},
    )
    return exigir(copia, codigo)


@pytest.mark.usefixtures("almacen")
def test_cu45_guardar_un_certificado_y_usarlo_en_una_oferta(client, api_db):
    """CU-45 — se sube una vez, avisa de su caducidad y se copia en la oferta que lo pide."""
    duena, lectora, oid = _equipo(client, "biblioteca")
    en = {"organization_id": oid}
    perfil = {"certificaciones": [{"nombre": "ISO 27001", "vigente_hasta": _dia(400)}]}
    exigir(duena.put(f"/organizations/{oid}/capabilities", json=perfil))

    # Sube el certificado: el título casa con la certificación declarada, sin ids.
    fichero = "Certificación — firmada.pdf"
    subida = _subir(duena, oid, fichero, titulo="iso  27001", vigente_hasta=_dia(10))
    iso = exigir(subida, 201)
    # Saneado como en los adjuntos: la tilde se queda, la raya no.
    assert iso["filename"] == "Certificación _ firmada.pdf"
    assert (iso["estado"], iso["dias_restantes"]) == ("caduca_pronto", 10)
    assert iso["certificacion"] == {"nombre": "ISO 27001", "vigente_hasta": _dia(400)}
    assert iso["uploaded_by_name"] == "Marta Díaz"
    assert "blob_key" not in iso

    # Guardar otra vez el perfil reescribe sus filas: el enlace por nombre aguanta.
    exigir(duena.put(f"/organizations/{oid}/capabilities", json=perfil))
    cv = exigir(_subir(duena, oid, "cv.txt", b"curriculo", "text/plain", tipo="curriculum"), 201)
    assert (cv["titulo"], cv["estado"], cv["certificacion"]) == ("cv", "sin_caducidad", None)
    ruta = f"/organizations/{oid}/documentos"
    uno = f"{ruta}/{iso['id']}"
    # Lo que caduca, primero; y el filtro por tipo.
    assert [d["titulo"] for d in duena.get(ruta).json()] == ["iso  27001", "cv"]
    solo_cv = duena.get(ruta, params={"tipo": "curriculum"}).json()
    assert [d["id"] for d in solo_cv] == [cv["id"]]
    certificados = duena.get(ruta, params={"tipo": "certificado"}).json()
    assert certificados[0]["certificacion"]["nombre"] == "ISO 27001"

    # El mismo fichero no se duplica y lo que no está en la lista blanca no entra.
    assert "iso  27001" in exigir(_subir(duena, oid, "otra.pdf"), 409)["detail"]
    exigir(_subir(duena, oid, "x.exe", b"MZ", "application/x-msdownload"), 415)

    # Se renueva la fecha sin volver a subirlo.
    cambio = {"titulo": "ISO 27001", "tipo": "certificado", "vigente_hasta": _dia(-1)}
    corregido = exigir(duena.patch(uno, json=cambio))
    assert (corregido["estado"], corregido["titulo"]) == ("caducado", "ISO 27001")

    # Quien solo lee ve y descarga, pero no sube, corrige ni borra.
    assert len(lectora.get(ruta).json()) == 2
    enlace = exigir(lectora.get(f"{uno}/enlace"))["path"]
    descarga = lectora.client.get(enlace)
    assert (descarga.status_code, descarga.content) == (200, _PDF)
    assert descarga.headers["content-disposition"].startswith("attachment")
    exigir(_subir(lectora, oid, "n.txt", content_type="text/plain"), 403)
    exigir(lectora.patch(uno, json=cambio), 403)
    exigir(lectora.delete(uno), 403)

    # En la oferta se añade desde la biblioteca, sin pasar por el navegador.
    pid = _oportunidad(duena, "EXP-BIB", oid)
    _copiar(lectora, pid, oid, iso["id"], 403)
    copia = _copiar(duena, pid, oid, iso["id"])
    assert copia["sha256"] == iso["sha256"]
    # Copiarlo no lo da por bueno ni lo indexa: eso sigue siendo cosa de una persona.
    assert copia["indexable"] is False
    _copiar(duena, pid, oid, iso["id"], 409)

    # Otra organización no lo ve, ni lo toca, ni lo adjunta aunque sepa su id.
    ajena = abrir_sesion("ajena.biblioteca@example.com")
    suya = crear_equipo(ajena, "Otra casa")
    exigir(ajena.get(ruta), 403)
    exigir(ajena.client.get(enlace), 403)
    en_la_suya = f"/organizations/{suya}/documentos/{iso['id']}"
    exigir(ajena.get(f"{en_la_suya}/enlace"), 404)
    exigir(ajena.patch(en_la_suya, json=cambio), 404)
    exigir(ajena.delete(en_la_suya), 404)
    _copiar(ajena, abrir_oportunidad(ajena, "EXP-BIB", suya)["id"], suya, iso["id"], 404)

    # Borrar borra de verdad: fila y binario. La copia de la oferta se queda.
    assert _binarios().count(_PDF) == 2
    exigir(duena.delete(uno), 204)
    exigir(duena.delete(uno), 404)
    assert _binarios().count(_PDF) == 1
    firmado = duena.get(f"/pursuits/adjuntos/{copia['id']}/enlace", params=en).json()["path"]
    assert duena.client.get(f"{firmado}&organization_id={oid}").content == _PDF

    # El rastro dice quién y qué, sin títulos ni nombres de fichero.
    rastro = duena.get(f"/organizations/{oid}/audit").json()["items"]
    eventos = [e for e in rastro if e["event_type"].startswith("org.document_")]
    assert sorted(e["event_type"].removeprefix("org.document_") for e in eventos) == [
        "deleted",
        "updated",
        "uploaded",
        "uploaded",
    ]
    assert all(set(json.loads(e["detail"])) == {"documento_id", "tipo"} for e in eventos)


@pytest.mark.usefixtures("almacen")
def test_cu45_la_cuota_es_una_para_adjuntos_y_biblioteca(client, api_db, monkeypatch):
    """CU-45 — llenar la biblioteca descuenta de los adjuntos, y borrar libera."""
    import services.pursuit_attachments as svc

    duena, _lectora, oid = _equipo(client, "cuota")
    monkeypatch.setattr(svc, "max_bytes_por_organizacion", lambda: 100)
    primero = exigir(_subir(duena, oid, "a.txt", b"a" * 60, "text/plain"), 201)
    pid = _oportunidad(duena, "EXP-CUOTA", oid)

    lleno = exigir(subir_adjunto(duena, pid, "b.txt", b"b" * 60, oid=oid), 413)
    assert "la biblioteca y los adjuntos" in lleno["detail"]
    exigir(duena.delete(f"/organizations/{oid}/documentos/{primero['id']}"), 204)
    exigir(subir_adjunto(duena, pid, "b.txt", b"b" * 60, oid=oid), 201)


@pytest.mark.usefixtures("almacen")
def test_cu45_borrar_la_organizacion_se_lleva_sus_documentos(client, api_db):
    """CU-45 — el aviso los cuenta y sus ficheros desaparecen del almacén."""
    duena, _lectora, oid = _equipo(client, "baja")
    exigir(_subir(duena, oid, "iso.pdf"), 201)

    aviso = duena.get(f"/organizations/{oid}/deletion-preview").json()
    assert (aviso["documentos"], aviso["adjuntos"]) == (1, 0)
    exigir(duena.post(f"/organizations/{oid}/delete", json={"confirmacion": "BORRAR"}))
    assert _binarios() == []


def _filas() -> list[int]:
    with connect_read() as c:
        filas = c.execute("SELECT organization_id FROM organization_documents").fetchall()
    return [int(f[0]) for f in filas]


def _borrar_cuenta(sesion: Sesion) -> Any:
    return exigir(sesion.delete("/me", json={"confirmation": "DELETE"}))


@pytest.mark.usefixtures("almacen")
def test_cu45_borrar_la_cuenta_vacia_la_biblioteca_personal_y_no_la_del_equipo(client, api_db):
    """CU-45 — quien trabaja solo la tiene, y al irse no deja un currículo huérfano."""
    duena, _lectora, oid = _equipo(client, "seva")
    sola = abrir_sesion("sola.biblioteca@example.com")
    invitar(duena, oid, sola, "member")
    mia = sola.organization_id
    del_equipo = b"%PDF-1.4 lo sube quien se va, pero es del equipo"
    exigir(_subir(sola, oid, "iso.pdf", del_equipo), 201)
    cv = exigir(_subir(sola, mia, "cv.pdf", tipo="curriculum", titulo="Mi CV"), 201)["id"]
    assert len(_binarios()) == 2

    # El export lleva la ficha de lo suyo: ni el fichero, ni su clave, ni lo del equipo.
    with zipfile.ZipFile(io.BytesIO(sola.get("/me/data").content)) as paquete:
        fichas = json.loads(paquete.read("biblioteca_personal.json"))
    assert [(f["titulo"], f["filename"]) for f in fichas] == [("Mi CV", "cv.pdf")]
    assert "blob_key" not in fichas[0]

    # Sus copias en oportunidades propias también se van, aunque una esté retirada:
    # retirar un adjunto conserva su binario. Lo que no salió de la biblioteca, no.
    primera = _oportunidad(sola, "EXP-CV-1", mia)
    _copiar(sola, primera, mia, cv)
    retirada = _copiar(sola, _oportunidad(sola, "EXP-CV-2", mia), mia, cv)["id"]
    exigir(sola.delete(f"/pursuits/adjuntos/{retirada}", params={"organization_id": mia}), 204)
    suelto = b"%PDF-1.4 adjunto a mano, nunca en la biblioteca"
    exigir(subir_adjunto(sola, primera, "oferta.pdf", suelto, "application/pdf"), 201)
    assert _binarios().count(_PDF) == 3

    baja = _borrar_cuenta(sola)
    assert baja["documentos_sin_borrar"] == 0 and "sin borrar" not in baja["message"]
    assert _binarios() == sorted([del_equipo, suelto])
    assert _filas() == [oid]
    with connect_read() as c:
        quedan = c.execute("SELECT filename FROM pursuit_attachments").fetchall()
    assert [f[0] for f in quedan] == ["oferta.pdf"]
    assert len(duena.get(f"/organizations/{oid}/documentos").json()) == 1


@pytest.mark.usefixtures("almacen")
def test_cu45_si_el_almacen_falla_la_cuenta_se_borra_y_queda_registrado(
    client, api_db, monkeypatch
):
    """CU-45 — la cuenta se cierra antes de esperar al almacén, y lo pendiente se dice."""
    from services.biblioteca import purgar_personal
    from shared.object_store import FilesystemObjectStore, ObjectStoreError

    sola = abrir_sesion("sola.fallo@example.com", client)
    mia = sola.organization_id
    for nombre in ("a.pdf", "b.pdf", "c.pdf"):
        ultimo = exigir(_subir(sola, mia, nombre, nombre.encode()), 201)
    # `c.pdf` está además en una oportunidad: si no se borra, su copia tampoco.
    _copiar(sola, _oportunidad(sola, "EXP-FALLO", mia), mia, ultimo["id"])

    borrar_de_verdad = FilesystemObjectStore.delete
    sesiones_vivas: list[int] = []

    def borrar(self: FilesystemObjectStore, key: str) -> bool:
        with connect_read() as c:
            vivas = c.execute(
                "SELECT COUNT(*) FROM sessions WHERE user_id = %s AND revoked = 0", (sola.user_id,)
            ).fetchone()
        sesiones_vivas.append(int(vivas[0]))
        if len(sesiones_vivas) == 2:
            raise ObjectStoreError("el almacén no responde")
        return borrar_de_verdad(self, key)

    monkeypatch.setattr(FilesystemObjectStore, "delete", borrar)
    baja = _borrar_cuenta(sola)
    assert baja["documentos_sin_borrar"] == 2 and "sin borrar (2)" in baja["message"]
    # Con el almacén colgado cada intento es un minuto: al primer fallo no se insiste,
    # y para entonces ya no quedaba ninguna sesión abierta.
    assert sesiones_vivas == [0, 0]
    exigir(sola.get("/me/sessions"), 401)
    # De lo que falló quedan las filas que lo señalan.
    assert (len(_binarios()), len(_filas())) == (3, 2)
    with connect_read() as c:
        detalle = c.execute(
            "SELECT detail FROM audit_log WHERE action LIKE 'gdpr.delete%'"
        ).fetchone()[0]
    assert '"documentos_sin_borrar": 2' in detalle, detalle

    monkeypatch.setattr(FilesystemObjectStore, "delete", borrar_de_verdad)
    assert purgar_personal(sola.user_id) == 0
    assert (_binarios(), _filas()) == ([], [])


@pytest.mark.usefixtures("almacen")
def test_cu45_dos_subidas_a_la_vez_no_pasan_los_topes(client, api_db, monkeypatch):
    """CU-45 — la segunda entra mientras la primera escribe en el almacén, tras su comprobación."""
    import services.biblioteca as biblioteca
    import services.pursuit_attachments as svc
    from shared.object_store import FilesystemObjectStore

    duena, _lectora, oid = _equipo(client, "carrera")
    pid = _oportunidad(duena, "EXP-CARRERA", oid)
    monkeypatch.setattr(svc, "max_bytes_por_organizacion", lambda: 100)
    guardar = FilesystemObjectStore.put

    def documento(letra: str) -> Any:
        return _subir(duena, oid, f"{letra}.txt", letra.encode() * 60, "text/plain")

    def adjunto(letra: str) -> Any:
        return subir_adjunto(duena, pid, f"{letra}.txt", letra.encode() * 60, oid=oid)

    def cruzar(primera: Any, codigo: int) -> tuple[str, str]:
        """La primera pierde con ``codigo``; devuelve su motivo y la ruta de la que ganó."""
        dentro: list[Any] = []

        def put(self: Any, key: str, data: bytes, **kw: Any) -> None:
            guardar(self, key, data, **kw)
            if not dentro:
                dentro.append(None)
                dentro.append(documento("z"))

        monkeypatch.setattr(FilesystemObjectStore, "put", put)
        motivo = exigir(primera("y"), codigo)["detail"]
        ganadora = exigir(dentro[1], 201)["id"]
        assert _binarios() == [b"z" * 60]  # el de la que no cupo no se queda suelto
        return motivo, f"/organizations/{oid}/documentos/{ganadora}"

    # Cuota de bytes: por la biblioteca y por los adjuntos.
    motivo, ganadora = cruzar(documento, 413)
    assert "la biblioteca y los adjuntos" in motivo
    exigir(duena.delete(ganadora), 204)
    _motivo, ganadora = cruzar(adjunto, 413)
    exigir(duena.delete(ganadora), 204)

    # Número de documentos.
    monkeypatch.setattr(svc, "max_bytes_por_organizacion", lambda: 10_000)
    monkeypatch.setattr(biblioteca, "MAX_DOCUMENTOS", 1)
    motivo, _ganadora = cruzar(documento, 422)
    assert "que es su tope" in motivo


def test_cu45_sin_almacen_o_con_firma_mala_lo_dice(client, api_db, monkeypatch):
    """CU-45 — sin almacén no se promete nada, y una firma que no vale es un 403."""
    from shared.object_store import reset_object_store_cache

    monkeypatch.setenv("DOCUMENT_BLOB_BACKEND", "disabled")
    reset_object_store_cache()
    duena, _lectora, oid = _equipo(client, "sinalmacen")
    exigir(_subir(duena, oid, "iso.pdf"), 503)
    firma_mala = {"exp": 1, "t": "x"}
    exigir(duena.get(f"/organizations/{oid}/documentos/1/descargar", params=firma_mala), 403)
    enorme = duena.client.post(
        f"/api/v1/organizations/{oid}/documentos?tipo=otro",
        content=b"x",
        headers={**duena.cab, "X-Filename": "a.pdf", "Content-Length": str(26 * 1024 * 1024)},
    )
    exigir(enorme, 413)
    reset_object_store_cache()
