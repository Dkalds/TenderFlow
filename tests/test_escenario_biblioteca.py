"""Escenarios de la biblioteca de documentos de la organización.

Cada test es un recorrido completo por la API con sesión real y Postgres. Ver
``tests/escenarios.py`` y ``docs/casos-de-uso.md``.
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from db.database import connect_read
from shared.dates import hoy_peninsular
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion

pytestmark = pytest.mark.usefixtures("kdf_barato")

_PDF = b"%PDF-1.4\n% certificado de prueba\n%%EOF\n"


def _dia(dias: int) -> str:
    return (hoy_peninsular() + timedelta(days=dias)).isoformat()


def _subir(
    sesion: Sesion,
    oid: int,
    *,
    nombre: str,
    datos: bytes = _PDF,
    tipo: str = "certificado",
    titulo: str | None = None,
    vigente_hasta: str | None = None,
    content_type: str = "application/pdf",
) -> Any:
    """La subida tal como la hace la consola: el título, en cabecera, no en la URL."""
    cabeceras = {**sesion.cab, "Content-Type": content_type, "X-Filename": quote(nombre, safe="")}
    if titulo:
        cabeceras["X-Titulo"] = quote(titulo, safe="")
    query = {"tipo": tipo, **({"vigente_hasta": vigente_hasta} if vigente_hasta else {})}
    return sesion.client.post(
        f"/api/v1/organizations/{oid}/documentos", params=query, content=datos, headers=cabeceras
    )


@pytest.fixture
def almacen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    from shared.object_store import reset_object_store_cache

    monkeypatch.setenv("DOCUMENT_BLOB_DIR", str(tmp_path / "almacen"))
    reset_object_store_cache()
    yield tmp_path / "almacen"
    reset_object_store_cache()


def _binarios(almacen: Path) -> list[bytes]:
    return sorted(f.read_bytes() for f in almacen.rglob("*") if f.is_file())


def _equipo(client: TestClient, sufijo: str) -> tuple[Sesion, Sesion, int]:
    """La propietaria, una persona de solo lectura y su organización compartida."""
    from api.app import app

    duena = abrir_sesion(f"duena.{sufijo}@example.com", client, nombre="Marta Díaz")
    lectora = abrir_sesion(f"lectora.{sufijo}@example.com", TestClient(app))
    creada = duena.post("/organizations", json={"name": f"Integradora {sufijo}"})
    assert creada.status_code == 201, creada.text
    oid = int(creada.json()["id"])
    alta = duena.post(
        f"/organizations/{oid}/members", json={"email": lectora.email, "role": "viewer"}
    )
    assert alta.status_code == 201, alta.text
    return duena, lectora, oid


def test_cu45_guardar_un_certificado_y_usarlo_en_una_oferta(client, api_db, almacen):
    """CU-45 — se sube una vez, avisa de su caducidad y se copia en la oferta que lo pide."""
    from api.app import app

    duena, lectora, oid = _equipo(client, "biblioteca")
    en = {"organization_id": oid}
    perfil = {"certificaciones": [{"nombre": "ISO 27001", "vigente_hasta": _dia(400)}]}
    declarada = duena.put(f"/organizations/{oid}/capabilities", json=perfil)
    assert declarada.status_code == 200, declarada.text

    # Sube el certificado: el título casa con la certificación declarada, sin ids.
    subida = _subir(
        duena,
        oid,
        nombre="Certificación — firmada.pdf",
        titulo="iso  27001",
        vigente_hasta=_dia(10),
    )
    assert subida.status_code == 201, subida.text
    iso = subida.json()
    # Saneado como en los adjuntos: la tilde se queda, la raya no.
    assert iso["filename"] == "Certificación _ firmada.pdf"
    assert (iso["estado"], iso["dias_restantes"]) == ("caduca_pronto", 10)
    assert iso["certificacion"] == {"nombre": "ISO 27001", "vigente_hasta": _dia(400)}
    assert iso["uploaded_by_name"] == "Marta Díaz"
    assert "blob_key" not in iso

    # Guardar otra vez el perfil reescribe sus filas: el enlace por nombre aguanta.
    assert duena.put(f"/organizations/{oid}/capabilities", json=perfil).status_code == 200
    cv = _subir(
        duena,
        oid,
        nombre="cv.txt",
        datos=b"curriculo",
        tipo="curriculum",
        content_type="text/plain",
    )
    assert cv.status_code == 201, cv.text
    assert cv.json()["titulo"] == "cv"
    assert (cv.json()["estado"], cv.json()["certificacion"]) == ("sin_caducidad", None)
    ruta = f"/organizations/{oid}/documentos"
    # Lo que caduca, primero; y el filtro por tipo.
    assert [d["titulo"] for d in duena.get(ruta).json()] == ["iso  27001", "cv"]
    solo_cv = duena.get(ruta, params={"tipo": "curriculum"}).json()
    assert [d["id"] for d in solo_cv] == [cv.json()["id"]]
    certificados = duena.get(ruta, params={"tipo": "certificado"}).json()
    assert certificados[0]["certificacion"]["nombre"] == "ISO 27001"

    # El mismo fichero no se duplica y lo que no está en la lista blanca no entra.
    repetida = _subir(duena, oid, nombre="otra.pdf")
    assert repetida.status_code == 409, repetida.text
    assert "iso  27001" in repetida.json()["detail"]
    exe = _subir(duena, oid, nombre="x.exe", datos=b"MZ", content_type="application/x-msdownload")
    assert exe.status_code == 415, exe.text

    # Se renueva la fecha sin volver a subirlo.
    corregido = duena.patch(
        f"{ruta}/{iso['id']}",
        json={"titulo": "ISO 27001", "tipo": "certificado", "vigente_hasta": _dia(-1)},
    )
    assert corregido.status_code == 200, corregido.text
    assert (corregido.json()["estado"], corregido.json()["titulo"]) == ("caducado", "ISO 27001")

    # Quien solo lee ve y descarga, pero no sube, corrige ni borra.
    assert len(lectora.get(ruta).json()) == 2
    enlace = lectora.get(f"{ruta}/{iso['id']}/enlace")
    assert enlace.status_code == 200, enlace.text
    descarga = lectora.client.get(enlace.json()["path"])
    assert (descarga.status_code, descarga.content) == (200, _PDF)
    assert descarga.headers["content-disposition"].startswith("attachment")
    assert _subir(lectora, oid, nombre="n.txt", content_type="text/plain").status_code == 403
    cambio = {"titulo": "x", "tipo": "otro", "vigente_hasta": None}
    assert lectora.patch(f"{ruta}/{iso['id']}", json=cambio).status_code == 403
    assert lectora.delete(f"{ruta}/{iso['id']}").status_code == 403

    # En la oferta se añade desde la biblioteca, sin pasar por el navegador.
    sembrar_licitacion("EXP-BIB", "Soporte de SAP")
    creada = duena.post("/pursuits", json={"licitacion_id": "EXP-BIB", **en})
    pid = int(creada.json()["id"])
    desde = f"/pursuits/{pid}/adjuntos/desde-biblioteca"
    assert lectora.post(desde, params=en, json={"documento_id": iso["id"]}).status_code == 403
    copia = duena.post(desde, params=en, json={"documento_id": iso["id"]})
    assert copia.status_code == 201, copia.text
    assert copia.json()["sha256"] == iso["sha256"]
    # Copiarlo no lo da por bueno ni lo indexa: eso sigue siendo cosa de una persona.
    assert copia.json()["indexable"] is False
    otra_vez = duena.post(desde, params=en, json={"documento_id": iso["id"]})
    assert otra_vez.status_code == 409, otra_vez.text

    # Otra organización no lo ve, ni lo toca, ni lo adjunta aunque sepa su id.
    ajena = abrir_sesion("ajena.biblioteca@example.com", TestClient(app))
    suya = int(ajena.post("/organizations", json={"name": "Otra casa"}).json()["id"])
    assert ajena.get(ruta).status_code == 403
    assert ajena.client.get(enlace.json()["path"]).status_code == 403
    en_la_suya = f"/organizations/{suya}/documentos/{iso['id']}"
    assert ajena.get(f"{en_la_suya}/enlace").status_code == 404
    assert ajena.patch(en_la_suya, json=cambio).status_code == 404
    assert ajena.delete(en_la_suya).status_code == 404
    pid_ajeno = int(
        ajena.post("/pursuits", json={"licitacion_id": "EXP-BIB", "organization_id": suya}).json()[
            "id"
        ]
    )
    robo = ajena.post(
        f"/pursuits/{pid_ajeno}/adjuntos/desde-biblioteca",
        params={"organization_id": suya},
        json={"documento_id": iso["id"]},
    )
    assert robo.status_code == 404, robo.text

    # Borrar borra de verdad: fila y binario. La copia de la oferta se queda.
    assert _binarios(almacen).count(_PDF) == 2
    assert duena.delete(f"{ruta}/{iso['id']}").status_code == 204
    assert duena.delete(f"{ruta}/{iso['id']}").status_code == 404
    assert _binarios(almacen).count(_PDF) == 1
    adjunto = copia.json()["id"]
    firmado = duena.get(f"/pursuits/adjuntos/{adjunto}/enlace", params=en).json()["path"]
    assert duena.client.get(f"{firmado}&organization_id={oid}").content == _PDF

    # El rastro dice quién y qué, sin títulos ni nombres de fichero.
    rastro = duena.get(f"/organizations/{oid}/audit").json()["items"]
    eventos = [e for e in rastro if e["event_type"].startswith("org.document_")]
    assert sorted(e["event_type"] for e in eventos) == [
        "org.document_deleted",
        "org.document_updated",
        "org.document_uploaded",
        "org.document_uploaded",
    ]
    assert all(set(json.loads(e["detail"])) == {"documento_id", "tipo"} for e in eventos)


def test_cu45_la_cuota_es_una_para_adjuntos_y_biblioteca(client, api_db, almacen, monkeypatch):
    """CU-45 — llenar la biblioteca descuenta de los adjuntos, y borrar libera."""
    import services.pursuit_attachments as svc

    duena, _lectora, oid = _equipo(client, "cuota")
    monkeypatch.setattr(svc, "max_bytes_por_organizacion", lambda: 100)
    primero = _subir(duena, oid, nombre="a.txt", datos=b"a" * 60, content_type="text/plain")
    assert primero.status_code == 201, primero.text

    sembrar_licitacion("EXP-CUOTA", "Soporte")
    pid = duena.post(
        "/pursuits", json={"licitacion_id": "EXP-CUOTA", "organization_id": oid}
    ).json()["id"]

    def adjuntar() -> Any:
        return duena.client.post(
            f"/api/v1/pursuits/{pid}/adjuntos",
            params={"organization_id": oid},
            content=b"b" * 60,
            headers={**duena.cab, "Content-Type": "text/plain", "X-Filename": "b.txt"},
        )

    lleno = adjuntar()
    assert lleno.status_code == 413, lleno.text
    assert "la biblioteca y los adjuntos" in lleno.json()["detail"]
    ruta = f"/organizations/{oid}/documentos/{primero.json()['id']}"
    assert duena.delete(ruta).status_code == 204
    assert adjuntar().status_code == 201


def test_cu45_borrar_la_organizacion_se_lleva_sus_documentos(client, api_db, almacen):
    """CU-45 — el aviso los cuenta y sus ficheros desaparecen del almacén."""
    duena, _lectora, oid = _equipo(client, "baja")
    assert _subir(duena, oid, nombre="iso.pdf").status_code == 201

    aviso = duena.get(f"/organizations/{oid}/deletion-preview").json()
    assert (aviso["documentos"], aviso["adjuntos"]) == (1, 0)
    borrada = duena.post(f"/organizations/{oid}/delete", json={"confirmacion": "BORRAR"})
    assert borrada.status_code == 200, borrada.text
    assert _binarios(almacen) == []


def _filas() -> list[int]:
    with connect_read() as c:
        filas = c.execute("SELECT organization_id FROM organization_documents").fetchall()
    return [int(f[0]) for f in filas]


def _borrar_cuenta(sesion: Sesion) -> dict[str, Any]:
    baja = sesion.client.request(
        "DELETE", "/api/v1/me", json={"confirmation": "DELETE"}, headers=sesion.cab
    )
    assert baja.status_code == 200, baja.text
    return dict(baja.json())


def _oportunidad(sesion: Sesion, expediente: str, oid: int) -> int:
    sembrar_licitacion(expediente, "Soporte de SAP")
    creada = sesion.post("/pursuits", json={"licitacion_id": expediente, "organization_id": oid})
    assert creada.status_code == 201, creada.text
    return int(creada.json()["id"])


def _copiar(sesion: Sesion, pid: int, oid: int, documento_id: int) -> int:
    copia = sesion.post(
        f"/pursuits/{pid}/adjuntos/desde-biblioteca",
        params={"organization_id": oid},
        json={"documento_id": documento_id},
    )
    assert copia.status_code == 201, copia.text
    return int(copia.json()["id"])


def test_cu45_borrar_la_cuenta_vacia_la_biblioteca_personal_y_no_la_del_equipo(
    client, api_db, almacen
):
    """CU-45 — quien trabaja solo la tiene, y al irse no deja un currículo huérfano."""
    from api.app import app

    duena, _lectora, oid = _equipo(client, "seva")
    sola = abrir_sesion("sola.biblioteca@example.com", TestClient(app))
    alta = duena.post(f"/organizations/{oid}/members", json={"email": sola.email, "role": "member"})
    assert alta.status_code == 201, alta.text
    del_equipo = b"%PDF-1.4 lo sube quien se va, pero es del equipo"
    assert _subir(sola, oid, nombre="iso.pdf", datos=del_equipo).status_code == 201
    propio = _subir(sola, sola.organization_id, nombre="cv.pdf", tipo="curriculum", titulo="Mi CV")
    assert propio.status_code == 201, propio.text
    assert len(_binarios(almacen)) == 2

    # El export lleva la ficha de lo suyo: ni el fichero, ni su clave, ni lo del equipo.
    with zipfile.ZipFile(io.BytesIO(sola.get("/me/data").content)) as paquete:
        fichas = json.loads(paquete.read("biblioteca_personal.json"))
    assert [(f["titulo"], f["filename"]) for f in fichas] == [("Mi CV", "cv.pdf")]
    assert "blob_key" not in fichas[0]

    # Sus copias en oportunidades propias también se van, aunque una esté retirada:
    # retirar un adjunto conserva su binario. Lo que no salió de la biblioteca, no.
    cv, mia = int(propio.json()["id"]), sola.organization_id
    primera = _oportunidad(sola, "EXP-CV-1", mia)
    _copiar(sola, primera, mia, cv)
    retirada = _copiar(sola, _oportunidad(sola, "EXP-CV-2", mia), mia, cv)
    fuera = sola.delete(f"/pursuits/adjuntos/{retirada}", params={"organization_id": mia})
    assert fuera.status_code == 204, fuera.text
    suelto = b"%PDF-1.4 adjunto a mano, nunca en la biblioteca"
    a_mano = sola.client.post(
        f"/api/v1/pursuits/{primera}/adjuntos",
        params={"organization_id": mia},
        content=suelto,
        headers={**sola.cab, "Content-Type": "application/pdf", "X-Filename": "oferta.pdf"},
    )
    assert a_mano.status_code == 201, a_mano.text
    assert _binarios(almacen).count(_PDF) == 3

    baja = _borrar_cuenta(sola)
    assert baja["documentos_sin_borrar"] == 0 and "sin borrar" not in baja["message"]
    assert _binarios(almacen) == sorted([del_equipo, suelto])
    assert _filas() == [oid]
    with connect_read() as c:
        quedan = c.execute("SELECT filename FROM pursuit_attachments").fetchall()
    assert [f[0] for f in quedan] == ["oferta.pdf"]
    assert len(duena.get(f"/organizations/{oid}/documentos").json()) == 1


def test_cu45_si_el_almacen_falla_la_cuenta_se_borra_y_queda_registrado(
    client, api_db, almacen, monkeypatch
):
    """CU-45 — la cuenta se cierra antes de esperar al almacén, y lo pendiente se dice."""
    from services.biblioteca import purgar_personal
    from shared.object_store import FilesystemObjectStore, ObjectStoreError

    sola = abrir_sesion("sola.fallo@example.com", client)
    mia = sola.organization_id
    for nombre in ("a.pdf", "b.pdf", "c.pdf"):
        subida = _subir(sola, mia, nombre=nombre, datos=nombre.encode())
        assert subida.status_code == 201, subida.text
    # `c.pdf` está además en una oportunidad: si no se borra, su copia tampoco.
    _copiar(sola, _oportunidad(sola, "EXP-FALLO", mia), mia, int(subida.json()["id"]))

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
    assert sola.get("/me/sessions").status_code == 401
    # De lo que falló quedan las filas que lo señalan.
    assert (len(_binarios(almacen)), len(_filas())) == (3, 2)
    with connect_read() as c:
        detalle = c.execute(
            "SELECT detail FROM audit_log WHERE action LIKE 'gdpr.delete%'"
        ).fetchone()[0]
    assert '"documentos_sin_borrar": 2' in detalle, detalle

    monkeypatch.setattr(FilesystemObjectStore, "delete", borrar_de_verdad)
    assert purgar_personal(sola.user_id) == 0
    assert (_binarios(almacen), _filas()) == ([], [])


def test_cu45_dos_subidas_a_la_vez_no_pasan_los_topes(client, api_db, almacen, monkeypatch):
    """CU-45 — la segunda entra mientras la primera escribe en el almacén, tras su comprobación."""
    import services.biblioteca as biblioteca
    import services.pursuit_attachments as svc
    from shared.object_store import FilesystemObjectStore

    duena, _lectora, oid = _equipo(client, "carrera")
    pid = _oportunidad(duena, "EXP-CARRERA", oid)
    monkeypatch.setattr(svc, "max_bytes_por_organizacion", lambda: 100)
    guardar = FilesystemObjectStore.put

    def documento(letra: str) -> Any:
        return _subir(
            duena,
            oid,
            nombre=f"{letra}.txt",
            datos=letra.encode() * 60,
            content_type="text/plain",
        )

    def adjunto(letra: str) -> Any:
        return duena.client.post(
            f"/api/v1/pursuits/{pid}/adjuntos",
            params={"organization_id": oid},
            content=letra.encode() * 60,
            headers={**duena.cab, "Content-Type": "text/plain", "X-Filename": f"{letra}.txt"},
        )

    def cruzar(primera: Any, segunda: Any) -> tuple[Any, Any]:
        dentro: list[Any] = []

        def put(self: Any, key: str, data: bytes, **kw: Any) -> None:
            guardar(self, key, data, **kw)
            if not dentro:
                dentro.append(None)
                dentro.append(segunda("z"))

        monkeypatch.setattr(FilesystemObjectStore, "put", put)
        return primera("y"), dentro[1]

    # Cuota de bytes: por la biblioteca y por los adjuntos.
    perdedora, ganadora = cruzar(documento, documento)
    assert (perdedora.status_code, ganadora.status_code) == (413, 201), perdedora.text
    assert "la biblioteca y los adjuntos" in perdedora.json()["detail"]
    assert _binarios(almacen) == [b"z" * 60]  # el de la que no cupo no se queda suelto
    ruta = f"/organizations/{oid}/documentos"
    assert duena.delete(f"{ruta}/{ganadora.json()['id']}").status_code == 204
    perdedora, ganadora = cruzar(adjunto, documento)
    assert (perdedora.status_code, ganadora.status_code) == (413, 201), perdedora.text
    assert _binarios(almacen) == [b"z" * 60]

    # Número de documentos.
    assert duena.delete(f"{ruta}/{ganadora.json()['id']}").status_code == 204
    monkeypatch.setattr(svc, "max_bytes_por_organizacion", lambda: 10_000)
    monkeypatch.setattr(biblioteca, "MAX_DOCUMENTOS", 1)
    perdedora, ganadora = cruzar(documento, documento)
    assert (perdedora.status_code, ganadora.status_code) == (422, 201), perdedora.text
    assert "que es su tope" in perdedora.json()["detail"]
    assert _binarios(almacen) == [b"z" * 60]


def test_cu45_sin_almacen_o_con_firma_mala_lo_dice(client, api_db, monkeypatch):
    """CU-45 — sin almacén no se promete nada, y una firma que no vale es un 403."""
    from shared.object_store import reset_object_store_cache

    monkeypatch.setenv("DOCUMENT_BLOB_BACKEND", "disabled")
    reset_object_store_cache()
    duena, _lectora, oid = _equipo(client, "sinalmacen")
    assert _subir(duena, oid, nombre="iso.pdf").status_code == 503
    mala = duena.get(f"/organizations/{oid}/documentos/1/descargar", params={"exp": 1, "t": "x"})
    assert mala.status_code == 403
    enorme = duena.client.post(
        f"/api/v1/organizations/{oid}/documentos?tipo=otro",
        content=b"x",
        headers={**duena.cab, "X-Filename": "a.pdf", "Content-Length": str(26 * 1024 * 1024)},
    )
    assert enorme.status_code == 413
    reset_object_store_cache()
