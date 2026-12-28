"""Memoria de la organización (ADR-040): las carreras del indexado de adjuntos.

Cada test cruza dos transacciones reales: una se queda abierta a mitad de su
escritura y la otra corre mientras tanto. La comprobación tiene que ir en la misma
sentencia que escribe (o tras un cerrojo que la serializa), no antes.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import pytest

from db.repositories.pursuit_attachments import PursuitAttachmentsRepository
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario_con_organizacion

_ESPERA = 10.0


def _sembrar(adjuntos: int) -> tuple[int, int, list[int]]:
    """Un usuario dueño de su organización, una oportunidad y ``adjuntos`` PDF."""
    from db.repositories.pursuits import PursuitRepository

    user_id, org_id = crear_usuario_con_organizacion("carreras@example.test")
    sembrar_licitacion("LIC-CARRERAS", "Expediente")
    pursuit, _ = PursuitRepository().create(
        organization_id=org_id,
        licitacion_id="LIC-CARRERAS",
        responsible_user_id=None,
        actor_user_id=user_id,
    )
    ids = []
    for i in range(adjuntos):
        fila = PursuitAttachmentsRepository().create(
            pursuit_id=int(pursuit["id"]),
            organization_id=org_id,
            blob_key=f"adjuntos/{org_id}/{pursuit['id']}/{i:064x}",
            filename=f"doc-{i}.pdf",
            content_type="application/pdf",
            size_bytes=1024,
            sha256=f"{i:064x}",
            uploaded_by_user_id=user_id,
        )
        assert fila is not None
        ids.append(int(fila["id"]))
    return user_id, org_id, ids


def _esperar_bloqueo(db: Any, hilo: threading.Thread) -> None:
    """Vuelve cuando ``hilo`` acabó o hay una sesión esperando un cerrojo de adjuntos."""
    limite = time.monotonic() + _ESPERA
    while hilo.is_alive() and time.monotonic() < limite:
        with db.connect_read() as c:
            esperando = c.execute(
                "SELECT COUNT(*) FROM pg_stat_activity "
                "WHERE wait_event_type = 'Lock' AND pid <> pg_backend_pid() "
                "AND query ILIKE ANY(%s)",
                (["%pursuit_attachments%", "%tope_adjuntos_indexables%", "%cuota_documentos%"],),
            ).fetchone()[0]
        if esperando:
            return
        time.sleep(0.05)


def _en_hilo(nombre: str, fn: Callable[[], Any], salida: dict[str, Any]) -> threading.Thread:
    def _correr() -> None:
        try:
            salida[nombre] = fn()
        except Exception as exc:
            salida[nombre] = exc

    return threading.Thread(target=_correr, name=nombre, daemon=True)


class _Cruce:
    """A se para donde llame a ``parar`` hasta que B acaba o se bloquea."""

    def __init__(self, db: Any) -> None:
        self._db = db
        self._dentro, self._liberar = threading.Event(), threading.Event()

    def parar(self) -> None:
        if threading.current_thread().name == "A":
            self._dentro.set()
            self._liberar.wait(_ESPERA)

    def correr(self, a: Callable[[], Any], b: Callable[[], Any]) -> dict[str, Any]:
        salida: dict[str, Any] = {}
        hilo_a, hilo_b = _en_hilo("A", a, salida), _en_hilo("B", b, salida)
        hilo_a.start()
        assert self._dentro.wait(_ESPERA)
        hilo_b.start()
        _esperar_bloqueo(self._db, hilo_b)
        self._liberar.set()
        hilo_a.join(_ESPERA)
        hilo_b.join(_ESPERA)
        return salida


def test_dos_altas_simultaneas_no_pasan_el_tope_de_la_organizacion(
    db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A da el permiso y no ha confirmado: contando antes del ``UPDATE``, B no la veía."""
    import db.repositories.pursuit_attachments as repo_mod
    import services.pursuit_attachments as adjuntos

    monkeypatch.setenv("MEMORIA_ORG_MAX_DOCUMENTOS", "1")
    monkeypatch.setattr(adjuntos, "_encolar_indexado", lambda *_: 1)
    user_id, org_id, (primero, segundo) = _sembrar(2)
    cruce = _Cruce(db)
    registrar = repo_mod._registrar_permiso

    def _parar_y_registrar(*args: Any, **kwargs: Any) -> None:
        cruce.parar()
        registrar(*args, **kwargs)

    monkeypatch.setattr(repo_mod, "_registrar_permiso", _parar_y_registrar)

    salida = cruce.correr(
        lambda: adjuntos.marcar_indexable(user_id, primero, indexable=True),
        lambda: adjuntos.marcar_indexable(user_id, segundo, indexable=True),
    )

    assert isinstance(salida["A"], dict)
    assert isinstance(salida["B"], adjuntos.IndexadoRechazado)
    assert "su tope" in str(salida["B"])
    assert PursuitAttachmentsRepository().contar_indexables(org_id) == 1


def test_dos_documentos_simultaneos_no_pasan_la_cuota_de_la_organizacion(
    db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Caben los bytes de uno. A ya ha contado y no ha confirmado cuando B inserta."""
    import db.repositories.organization_documents as repo_mod
    from db.repositories.pursuit_attachments import CuotaDeDocumentosSuperada
    from shared.tenant_context import tenant_scope

    user_id, org_id, _ = _sembrar(0)
    cruce = _Cruce(db)
    exigir = repo_mod.exigir_cuota

    def _exigir_y_parar(*args: Any) -> None:
        exigir(*args)
        cruce.parar()

    monkeypatch.setattr(repo_mod, "exigir_cuota", _exigir_y_parar)

    def _alta(letra: str) -> int:
        with tenant_scope(org_id):
            return repo_mod.OrganizationDocumentsRepository().create(
                organization_id=org_id,
                tipo="otro",
                titulo=letra,
                vigente_hasta=None,
                blob_key=f"prueba/{letra}",
                filename=f"{letra}.pdf",
                content_type="application/pdf",
                size_bytes=60,
                sha256=letra * 64,
                uploaded_by_user_id=user_id,
                max_bytes=100,
            )

    salida = cruce.correr(lambda: _alta("a"), lambda: _alta("b"))

    assert isinstance(salida["A"], int)
    assert isinstance(salida["B"], CuotaDeDocumentosSuperada)
    with tenant_scope(org_id):
        assert PursuitAttachmentsRepository().ocupacion(org_id) == {"n": 1, "bytes": 60}


def test_marcar_agotado_no_pisa_un_indexado_que_cierra_a_la_vez(db: Any) -> None:
    """La barrida da por agotado un adjunto que ya está en ``indexed`` sin confirmar."""
    import services.memoria_organizacion as memoria

    _, org_id, (adjunto,) = _sembrar(1)
    repo = PursuitAttachmentsRepository()
    pendiente = repo.set_indexable(adjunto, organization_id=org_id, indexable=True)
    assert pendiente is not None
    assert pendiente["index_status"] == "pending"

    salida: dict[str, Any] = {}
    barrida = _en_hilo("barrida", lambda: memoria.marcar_agotado(adjunto, org_id), salida)
    with db.connect() as c:
        # La última sentencia de `reemplazar_fragmentos`, sin confirmar todavía.
        c.execute(
            "UPDATE pursuit_attachments SET index_status = 'indexed', index_error = NULL "
            "WHERE id = %s AND organization_id = %s",
            (adjunto, org_id),
        )
        barrida.start()
        _esperar_bloqueo(db, barrida)
    barrida.join(_ESPERA)

    assert salida["barrida"] is False
    fila = repo.get(adjunto, organization_id=org_id)
    assert fila is not None
    assert (fila["index_status"], fila["index_error"]) == ("indexed", None)
