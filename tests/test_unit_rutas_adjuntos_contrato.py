"""Adjuntos propios de una oportunidad, por sus rutas y sin base (C6.3).

La subida tiene un código por fallo, y un ``except`` en el orden equivocado los
intercambia sin que nada falle: ``AttachmentTooLarge`` hereda de ``AttachmentError``, así
que capturar antes la general haría que un fichero grande devolviera 422 en vez de 413.
"""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from db.repositories.pursuit_attachments import PursuitAttachmentExists
from services import pursuit_attachments as svc
from services.organizations import OrganizationAccessError, OrganizationPermissionError
from services.pursuits import PursuitNotFoundError
from tests.usuarios import autenticado_como

_LISTA = "/api/v1/pursuits/3/adjuntos"
_UNO = "/api/v1/pursuits/adjuntos/1"
_CABECERAS = {"X-Filename": "pliego.pdf", "Content-Type": "application/pdf"}

_ADJUNTO = {
    "id": 1,
    "pursuit_id": 3,
    "organization_id": 7,
    "filename": "pliego.pdf",
    "content_type": "application/pdf",
    "size_bytes": 1024,
    "sha256": "a" * 64,
    "uploaded_by_user_id": 5,
    "uploaded_by_name": "Ana",
    "indexable": False,
    "created_at": "2026-09-08T10:00:00Z",
}


@pytest.fixture
def client() -> Iterator[TestClient]:
    from api.app import app

    with autenticado_como({"user_id": 5, "scopes": ["*"]}):
        yield TestClient(app)


def _servicio(monkeypatch: pytest.MonkeyPatch, nombre: str, resultado: Any) -> Mock:
    """Sustituye ``svc.<nombre>``: si ``resultado`` es una excepción, la lanza."""
    es_fallo = isinstance(resultado, Exception)
    doble = Mock(**{"side_effect" if es_fallo else "return_value": resultado})
    monkeypatch.setattr(svc, nombre, doble)
    return doble


def _subir(client: TestClient, **cabeceras: str) -> Any:
    return client.post(_LISTA, content=b"x", headers={**_CABECERAS, **cabeceras})


def test_el_listado_nunca_lleva_la_clave_del_bucket(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Publicarla invitaría a construir URLs a mano contra el almacén."""
    _servicio(monkeypatch, "listar", [{**_ADJUNTO, "blob_key": "org7/secreta"}])

    cuerpo = client.get(_LISTA).json()
    assert cuerpo[0]["filename"] == "pliego.pdf"
    assert "blob_key" not in str(cuerpo)


@pytest.mark.parametrize(
    ("resultado", "codigo"),
    [
        (_ADJUNTO, 201),
        # Sin fila, la oportunidad no era suya.
        (None, 404),
        (svc.AttachmentTooLarge("supera el tope"), 413),
        (svc.AttachmentTypeRejected("tipo no admitido"), 415),
        (svc.AttachmentStoreUnavailable("sin bucket"), 503),
        (PursuitAttachmentExists("ya está"), 409),
        (svc.AttachmentError("extensión y tipo no concuerdan"), 422),
        (OrganizationPermissionError("solo lectura"), 403),
    ],
    ids=lambda v: type(v).__name__ if isinstance(v, Exception) else None,
)
def test_cada_resultado_de_la_subida_tiene_su_codigo(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, resultado: Any, codigo: int
) -> None:
    _servicio(monkeypatch, "subir", resultado)

    respuesta = _subir(client)

    assert respuesta.status_code == codigo
    if codigo == 201:
        assert respuesta.json()["sha256"] == "a" * 64


def test_el_tope_se_comprueba_antes_de_leer_el_cuerpo(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Traer 500 MB a memoria para descartarlos después es lo que se evita."""
    subir = _servicio(monkeypatch, "subir", _ADJUNTO)

    assert _subir(client, **{"Content-Length": str(svc.MAX_BYTES + 1)}).status_code == 413
    subir.assert_not_called()


def test_sin_nombre_de_fichero_el_contrato_lo_para(client: TestClient) -> None:
    assert client.post(_LISTA, content=b"x").status_code == 422


@pytest.mark.parametrize(
    ("cabecera", "nombre"),
    [
        # `encodeURIComponent(file.name)`: una cabecera solo lleva Latin-1.
        ("Propuesta%20t%C3%A9cnica.pdf", "Propuesta técnica.pdf"),
        ("pliego.pdf", "pliego.pdf"),
    ],
)
def test_el_nombre_llega_decodificado_al_servicio(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, cabecera: str, nombre: str
) -> None:
    subir = _servicio(monkeypatch, "subir", _ADJUNTO)

    assert _subir(client, **{"X-Filename": cabecera}).status_code == 201
    assert subir.call_args.kwargs["filename"] == nombre


@pytest.mark.parametrize("disponible", [True, False])
def test_la_politica_es_la_que_aplica_la_subida(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, disponible: bool
) -> None:
    """Las mismas constantes que ``validar``: la consola no lleva su copia."""
    _servicio(monkeypatch, "get_object_store", SimpleNamespace(enabled=disponible))

    cuerpo = client.get("/api/v1/pursuits/adjuntos/politica").json()

    assert cuerpo["almacen_disponible"] is disponible
    assert cuerpo["max_bytes"] == svc.MAX_BYTES
    tipos = {t["content_type"]: tuple(t["extensiones"]) for t in cuerpo["tipos"]}
    assert tipos == svc.TIPOS_PERMITIDOS


def test_el_enlace_se_emite_con_la_sesion_delante(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    enlace = SimpleNamespace(path=f"{_UNO}/descargar?exp=1&t=abc", expira_en=1_800_000_000)
    _servicio(monkeypatch, "obtener", _ADJUNTO)
    _servicio(monkeypatch, "firmar_descarga", enlace)

    cuerpo = client.get(f"{_UNO}/enlace").json()
    assert cuerpo["expira_en"] == 1_800_000_000
    assert "t=abc" in cuerpo["path"]


def _descargar(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, *, firma: bool, resultado: Any
) -> Any:
    _servicio(monkeypatch, "verificar_descarga", firma)
    _servicio(monkeypatch, "descargar", resultado)
    return client.get(f"{_UNO}/descargar", params={"exp": 1, "t": "firma"})


@pytest.mark.parametrize(
    ("firma", "resultado"),
    [
        # 403 y no 410: el fichero sigue ahí, lo que caducó es el permiso.
        pytest.param(False, (_ADJUNTO, b"x"), id="enlace-caducado"),
        # Un enlace reenviado no abre nada a quien ya no está en la organización.
        pytest.param(True, OrganizationAccessError("no sos miembro"), id="firma-sin-membresia"),
    ],
)
def test_una_descarga_sin_permiso_es_403(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, firma: bool, resultado: Any
) -> None:
    respuesta = _descargar(client, monkeypatch, firma=firma, resultado=resultado)
    assert respuesta.status_code == 403


@pytest.mark.parametrize(
    ("nombre", "en_la_cabecera"),
    [
        ("pliego.pdf", ['filename="pliego.pdf"']),
        # Las cabeceras van en Latin-1: el nombre entero viaja en `filename*` (RFC 5987).
        (
            "Oferta Łódź.pdf",
            ["filename*=UTF-8''Oferta%20%C5%81%C3%B3d%C5%BA.pdf", 'filename="Oferta '],
        ),
    ],
)
def test_la_descarga_sirve_el_binario_con_su_nombre(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, nombre: str, en_la_cabecera: list[str]
) -> None:
    servido = ({**_ADJUNTO, "filename": nombre}, b"%PDF-1.7")

    respuesta = _descargar(client, monkeypatch, firma=True, resultado=servido)

    assert respuesta.status_code == 200
    assert respuesta.content == b"%PDF-1.7"
    cabecera = respuesta.headers["content-disposition"]
    assert all(trozo in cabecera for trozo in en_la_cabecera), cabecera


def test_el_permiso_de_indexar_es_por_adjunto(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un currículum y el pliego técnico pueden ir en el mismo expediente."""
    marcar = _servicio(monkeypatch, "marcar_indexable", {**_ADJUNTO, "indexable": True})

    cuerpo = client.put(f"{_UNO}/indexable", json={"indexable": True}).json()

    assert cuerpo["indexable"] is True
    marcar.assert_called_once()
    assert marcar.call_args.args[1] == 1
    assert marcar.call_args.kwargs["indexable"] is True


@pytest.mark.parametrize(
    ("funcion", "resultado", "metodo", "ruta", "codigo"),
    [
        ("listar", PursuitNotFoundError("no existe"), "GET", _LISTA, 404),
        ("obtener", None, "GET", f"{_UNO}/enlace", 404),
        ("marcar_indexable", None, "PUT", f"{_UNO}/indexable", 404),
        ("borrar", True, "DELETE", _UNO, 204),
        ("borrar", False, "DELETE", _UNO, 404),
        ("borrar", OrganizationPermissionError("solo lectura"), "DELETE", _UNO, 403),
    ],
)
def test_lo_ajeno_es_404_y_sin_permiso_403(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    funcion: str,
    resultado: Any,
    metodo: str,
    ruta: str,
    codigo: int,
) -> None:
    _servicio(monkeypatch, funcion, resultado)
    cuerpo = {"indexable": True} if metodo == "PUT" else None
    assert client.request(metodo, ruta, json=cuerpo).status_code == codigo
