"""`services/biblioteca.py`: lo que decide sin Postgres.

El orden entre almacén y base, y que la firma de un adjunto no valga para un
documento con el mismo id. Las consultas y las rutas, en
``tests/test_escenario_biblioteca.py``.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import Any

import pytest

from shared.object_store import ObjectStoreError


class _Almacen:
    enabled = True

    def __init__(self, pasos: list[str], *, falla: bool = False) -> None:
        self.pasos = pasos
        self.falla = falla
        self.objetos: dict[str, bytes] = {}

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> None:
        self.objetos[key] = data

    def get(self, key: str) -> bytes | None:
        return self.objetos.get(key)

    def delete(self, key: str) -> bool:
        if self.falla:
            raise ObjectStoreError("el bucket no responde")
        self.pasos.append("binario")
        return self.objetos.pop(key, None) is not None


class _Repo:
    def __init__(self, pasos: list[str], *, documentos: int = 0) -> None:
        self.pasos = pasos
        self.documentos = documentos

    def get(self, documento_id: int, *, organization_id: int) -> dict[str, object]:
        return {"id": documento_id, "blob_key": f"adjuntos/{organization_id}/biblioteca/x"}

    def list_for_organization(self, organization_id: int, tipo: str | None) -> list[Any]:
        return [self.get(3, organization_id=organization_id)]

    def delete(self, documento_id: int, **_: object) -> bool:
        self.pasos.append("fila")
        return True

    def antes_de_subir(self, organization_id: int, *, sha256: str) -> tuple[int, None]:
        return self.documentos, None

    def create(self, **_: object) -> int:
        raise RuntimeError("Postgres se cayó")


@pytest.fixture
def pasos(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    import services.biblioteca as mod

    @contextmanager
    def alcance(user_id: int, organization_id: int, *, write: bool = False) -> Any:
        yield organization_id, "member"

    monkeypatch.setattr(mod, "alcance_resuelto", alcance)
    return []


def _subir() -> object:
    import services.biblioteca as mod

    return mod.subir(
        1,
        7,
        tipo="certificado",
        titulo=None,
        vigente_hasta=None,
        filename="iso.pdf",
        content_type="application/pdf",
        data=b"%PDF",
    )


def test_borrar_quita_el_binario_antes_que_la_fila(
    pasos: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import services.biblioteca as mod

    monkeypatch.setattr(mod, "_repo", _Repo(pasos))
    monkeypatch.setattr(mod, "get_object_store", lambda: _Almacen(pasos))

    assert mod.borrar(1, 7, 3) is True
    assert pasos == ["binario", "fila"]


def test_si_el_almacen_falla_la_fila_se_queda_para_reintentar(
    pasos: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Al revés, el currículo seguiría en el bucket sin nada que lo señalara."""
    import services.biblioteca as mod

    monkeypatch.setattr(mod, "_repo", _Repo(pasos))
    monkeypatch.setattr(mod, "get_object_store", lambda: _Almacen(pasos, falla=True))

    with pytest.raises(ObjectStoreError):
        mod.borrar(1, 7, 3)
    assert pasos == []


def test_sin_almacen_no_se_dice_que_se_ha_borrado(
    pasos: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import services.biblioteca as mod
    from services.pursuit_attachments import AttachmentStoreUnavailable
    from shared.object_store import NullObjectStore

    monkeypatch.setattr(mod, "_repo", _Repo(pasos))
    monkeypatch.setattr(mod, "get_object_store", NullObjectStore)

    with pytest.raises(AttachmentStoreUnavailable):
        mod.borrar(1, 7, 3)
    assert pasos == []


def test_borrar_la_cuenta_sin_almacen_cuenta_lo_pendiente_y_no_pierde_la_fila(
    pasos: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un almacén apagado no es un almacén vacío: el binario puede seguir en el bucket."""
    import services.biblioteca as mod
    from shared.object_store import NullObjectStore

    class _Organizaciones:
        def personal_de(self, user_id: int) -> int:
            return 7

    monkeypatch.setattr(mod, "OrganizationRepository", _Organizaciones)
    monkeypatch.setattr(mod, "_repo", _Repo(pasos))
    monkeypatch.setattr(mod, "get_object_store", NullObjectStore)

    assert mod.purgar_personal(1) == 1
    assert pasos == []


def test_una_subida_que_no_se_registra_no_deja_el_binario(
    pasos: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import services.biblioteca as mod

    almacen = _Almacen(pasos)
    monkeypatch.setattr(mod, "_repo", _Repo(pasos))
    monkeypatch.setattr(mod.adjuntos, "almacen_con_hueco", lambda org, n: almacen)

    with pytest.raises(RuntimeError, match="Postgres"):
        _subir()
    assert almacen.objetos == {}


def test_la_biblioteca_tiene_tope_de_documentos(
    pasos: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import services.biblioteca as mod

    monkeypatch.setattr(mod, "_repo", _Repo(pasos, documentos=mod.MAX_DOCUMENTOS))
    with pytest.raises(mod.BibliotecaLlena, match="Borra los que ya no uses"):
        _subir()


def test_la_firma_de_un_adjunto_no_abre_un_documento_ni_al_reves(
    pasos: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Los ids de las dos tablas coinciden: sin otro prefijo, el enlace valdría."""
    import services.biblioteca as mod
    from services import pursuit_attachments as adjuntos

    monkeypatch.setattr(mod, "_repo", _Repo(pasos))
    documento = mod.enlace(1, 7, 3)
    assert documento is not None
    token_documento = documento.path.rpartition("&t=")[2]
    adjunto = adjuntos.firmar_descarga(3)
    token_adjunto = adjunto.path.rpartition("&t=")[2]

    assert mod.verificar_descarga(3, exp=documento.expira_en, token=token_documento)
    assert not mod.verificar_descarga(3, exp=adjunto.expira_en, token=token_adjunto)
    assert not adjuntos.verificar_descarga(3, exp=documento.expira_en, token=token_documento)
    # Ni para otro documento, ni con la caducidad estirada.
    assert not mod.verificar_descarga(4, exp=documento.expira_en, token=token_documento)
    assert not mod.verificar_descarga(3, exp=documento.expira_en + 60, token=token_documento)


def test_la_vigencia_cuenta_los_dias_desde_el_hoy_peninsular(
    pasos: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pasada la medianoche peninsular, lo que venció ayer ya está caducado.

    Contaba desde el día UTC: durante una hora (dos en verano) decía «caduca
    pronto» de un certificado que la tarjeta de Capacidad daba por caducado.
    """
    import services.biblioteca as mod

    fila = {
        "id": 3,
        "organization_id": 7,
        "tipo": "otro",
        "titulo": "Póliza",
        "vigente_hasta": date(2026, 10, 14),
        "filename": "poliza.pdf",
        "content_type": "application/pdf",
        "size_bytes": 4,
        "sha256": "x",
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
    }
    monkeypatch.setattr(mod, "_repo", _Repo(pasos))
    monkeypatch.setattr(mod._repo, "list_for_organization", lambda *_, **__: [fila])
    monkeypatch.setattr(mod, "hoy_peninsular", lambda: date(2026, 10, 15))

    [documento] = mod.listar(1, 7)

    assert (documento.estado, documento.dias_restantes) == ("caducado", -1)


def test_el_titulo_por_defecto_es_el_nombre_sin_extension() -> None:
    from services.biblioteca import _titulo
    from services.pursuit_attachments import AttachmentError

    assert _titulo("  ", "ISO 27001.pdf") == "ISO 27001"
    assert _titulo("ISO\x00 9001 ", "x.pdf") == "ISO 9001"
    with pytest.raises(AttachmentError, match="300"):
        _titulo("a" * 301, "x.pdf")
