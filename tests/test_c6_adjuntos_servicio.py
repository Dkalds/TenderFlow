"""El orden entre repositorio y almacén en `services/pursuit_attachments.py`, con dobles.

Las reglas puras (lista blanca, topes, saneado del nombre, firma y caducidad) están en
`tests/test_c6_captura.py::TestAdjuntosPropios`.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest

import services.pursuit_attachments as mod
from tests.dobles_tenencia import alcance_fijo

PDF = b"%PDF-1.7 contenido de prueba"


class _AlmacenFalso:
    """Almacén en memoria con la interfaz de `shared/object_store.py`."""

    def __init__(self) -> None:
        self.enabled = True
        self.objetos: dict[str, bytes] = {}
        self.borrados: list[str] = []

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> None:
        self.objetos[key] = data

    def get(self, key: str) -> bytes | None:
        return self.objetos.get(key)

    def delete(self, key: str) -> bool:
        self.borrados.append(key)
        return self.objetos.pop(key, None) is not None


class _RepoFalso:
    """Lo justo de `PursuitAttachmentsRepository` que usa el servicio."""

    def __init__(self) -> None:
        self.crea = True
        self.ocupado = 0
        self.filas: dict[int, dict[str, Any]] = {}

    def ocupacion(self, organization_id: int) -> dict[str, int]:
        return {"n": len(self.filas), "bytes": self.ocupado}

    def create(self, **kwargs: Any) -> dict[str, Any] | None:
        if not self.crea:
            return None
        self.filas[1] = {"id": 1, **kwargs}
        return self.filas[1]

    def get(self, attachment_id: int, *, organization_id: int) -> dict[str, Any] | None:
        fila = self.filas.get(attachment_id)
        return None if fila is None or fila.get("deleted_at") else fila

    def delete(
        self, attachment_id: int, *, organization_id: int, actor_user_id: int | None = None
    ) -> str | None:
        """Borrado lógico, como el real: marca, no saca la fila."""
        fila = self.get(attachment_id, organization_id=organization_id)
        if fila is None:
            return None
        fila["deleted_at"] = "2026-09-15T00:00:00+00:00"
        return str(fila["blob_key"])

    def keys_de_organizacion(self, organization_id: int) -> list[str]:
        # Con las borradas: su objeto sigue en el almacén y la purga se lo lleva igual.
        return [str(f["blob_key"]) for f in self.filas.values()]


@pytest.fixture()
def almacen() -> _AlmacenFalso:
    return _AlmacenFalso()


@pytest.fixture(autouse=True)
def repo(almacen: _AlmacenFalso) -> Iterator[_RepoFalso]:
    falso = _RepoFalso()
    with (
        patch.object(mod, "alcance_resuelto", alcance_fijo(7)),
        patch.object(mod, "_require_pursuit"),
        patch.object(mod, "get_object_store", return_value=almacen),
        patch.object(mod, "PursuitAttachmentsRepository", return_value=falso),
    ):
        yield falso


def _subir(filename: str = "p.pdf", content_type: str = "application/pdf") -> Any:
    return mod.subir(1, 42, filename=filename, content_type=content_type, data=PDF)


def test_subir_guarda_el_binario_y_registra_la_fila(
    almacen: _AlmacenFalso, repo: _RepoFalso
) -> None:
    assert _subir() is not None

    [(clave, contenido)] = almacen.objetos.items()
    assert contenido == PDF
    # La clave lleva organización y expediente: ver `blob_key`.
    assert "/7/42/" in clave
    assert repo.filas[1]["size_bytes"] == len(PDF)


def test_sin_bucket_no_acepta_la_subida(almacen: _AlmacenFalso) -> None:
    """`NullObjectStore.put` no lanza: aceptar sería prometer una descarga."""
    almacen.enabled = False
    with pytest.raises(mod.AttachmentStoreUnavailable):
        _subir()
    assert almacen.objetos == {}


def test_un_rechazo_no_deja_bytes_en_el_bucket(almacen: _AlmacenFalso, repo: _RepoFalso) -> None:
    """Si el pursuit no era de esa organización, el objeto escrito se borra."""
    repo.crea = False

    assert _subir() is None
    assert almacen.objetos == {}, "quedaron bytes de un intento rechazado"
    assert almacen.borrados, "no se limpió el objeto huérfano"


def test_el_tope_por_organizacion_frena_antes_de_escribir(
    almacen: _AlmacenFalso, repo: _RepoFalso
) -> None:
    repo.ocupado = mod.max_bytes_por_organizacion()
    with pytest.raises(mod.AttachmentTooLarge):
        _subir()
    assert almacen.objetos == {}


def test_el_hueco_que_otra_subida_ocupa_no_deja_bytes(
    almacen: _AlmacenFalso, repo: _RepoFalso
) -> None:
    """El repositorio, que cuenta con la fila bloqueada, dice que ya no cabe."""
    with (
        patch.object(repo, "create", side_effect=mod.CuotaDeDocumentosSuperada(7)),
        pytest.raises(mod.AttachmentTooLarge),
    ):
        _subir()
    assert almacen.objetos == {}


def test_un_tipo_fuera_de_la_lista_no_llega_al_almacen(almacen: _AlmacenFalso) -> None:
    with pytest.raises(mod.AttachmentTypeRejected):
        _subir("virus.exe", "application/x-msdownload")
    assert almacen.objetos == {}


def test_descargar_devuelve_la_fila_y_los_bytes(almacen: _AlmacenFalso) -> None:
    _subir()

    resultado = mod.descargar(1, 1)

    assert resultado is not None
    fila, contenido = resultado
    assert contenido == PDF
    assert fila["filename"] == "p.pdf"

    # Sin el objeto en el bucket, mejor 404 que un fichero de cero bytes.
    almacen.objetos.clear()
    assert mod.descargar(1, 1) is None


def test_borrar_marca_la_fila_y_conserva_el_binario(
    almacen: _AlmacenFalso, repo: _RepoFalso
) -> None:
    """Borrar el objeto haría irreversible lo que la marca hace reversible."""
    _subir()

    assert mod.borrar(1, 1) is True
    assert repo.get(1, organization_id=7) is None
    assert almacen.objetos != {}
    assert almacen.borrados == []


def test_borrar_lo_que_no_es_tuyo_devuelve_false(almacen: _AlmacenFalso) -> None:
    assert mod.borrar(1, 999) is False
    assert almacen.borrados == []


def test_purgar_se_lleva_todas_las_claves_de_la_organizacion(repo: _RepoFalso) -> None:
    """ADR-030 §D: el adjunto es dato corporativo y muere con la organización."""
    with patch("shared.object_store.purge_keys", side_effect=len) as purgar:
        assert mod.purgar_organizacion(7) == 0
        purgar.assert_not_called()

        _subir()
        assert mod.purgar_organizacion(7) == 1
    purgar.assert_called_once_with(repo.keys_de_organizacion(7))
