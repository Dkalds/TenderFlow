"""Memoria de la organización (ADR-040): las dos carreras del indexado de adjuntos.

Cada test fuerza el cruce que antes rompía el dato, con dos transacciones
reales sobre Postgres: una se queda abierta a mitad de su escritura y la otra
corre mientras tanto. Lo que se fija es que la comprobación va en la misma
sentencia que escribe (o tras un cerrojo que la serializa), no antes.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_ESPERA = 10.0


def _sembrar(db_mod: Any, adjuntos: int) -> tuple[int, int, list[int]]:
    """Un usuario dueño de su organización, una oportunidad y ``adjuntos`` PDF."""
    from db.repositories.organizations import OrganizationRepository
    from db.repositories.pursuit_attachments import PursuitAttachmentsRepository
    from db.repositories.pursuits import PursuitRepository
    from db.users import create_user

    user_id = create_user(
        email="carreras@example.test",
        password_hash="test-hash",  # pragma: allowlist secret
        display_name="Carreras",
    )
    org_id = int(OrganizationRepository().ensure_personal_organization(user_id)["id"])
    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_limite, fecha_extraccion) "
            "VALUES (%s, %s, %s, %s)",
            (
                "LIC-CARRERAS",
                "Expediente",
                "2026-12-01T10:00:00+00:00",
                "2026-11-01T00:00:00+00:00",
            ),
        )
    pursuit, _ = PursuitRepository().create(
        organization_id=org_id,
        licitacion_id="LIC-CARRERAS",
        responsible_user_id=None,
        actor_user_id=user_id,
    )
    repo = PursuitAttachmentsRepository()
    ids = []
    for i in range(adjuntos):
        fila = repo.create(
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


def _esperar_bloqueo(db_mod: Any, hilo: threading.Thread) -> None:
    """Vuelve cuando ``hilo`` acabó o hay una sesión esperando un cerrojo de adjuntos."""
    limite = time.monotonic() + _ESPERA
    while hilo.is_alive() and time.monotonic() < limite:
        with db_mod.connect_read() as c:
            fila = c.execute(
                "SELECT COUNT(*) AS n FROM pg_stat_activity "
                "WHERE wait_event_type = 'Lock' AND pid <> pg_backend_pid() "
                "AND query ILIKE ANY(%s)",
                (["%pursuit_attachments%", "%tope_adjuntos_indexables%", "%cuota_documentos%"],),
            ).fetchone()
        if fila is not None and int(fila["n"] if isinstance(fila, dict) else fila[0]) > 0:
            return
        time.sleep(0.05)


def _en_hilo(nombre: str, fn: Callable[[], Any], salida: dict[str, Any]) -> threading.Thread:
    def _correr() -> None:
        try:
            salida[nombre] = fn()
        except Exception as exc:
            salida[nombre] = exc

    return threading.Thread(target=_correr, name=nombre, daemon=True)


def test_dos_altas_simultaneas_no_pasan_el_tope_de_la_organizacion(
    tmp_db: tuple[ModuleType, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con tope 1, A da el permiso y se queda con la transacción abierta justo
    antes de escribir el rastro; B pide otro adjunto mientras tanto. Contando
    antes del ``UPDATE``, B no veía la fila de A y las dos entraban."""
    import db.repositories.pursuit_attachments as repo_mod
    import services.pursuit_attachments as adjuntos

    db_mod, _ = tmp_db
    monkeypatch.setenv("MEMORIA_ORG_MAX_DOCUMENTOS", "1")
    monkeypatch.setattr(adjuntos, "_encolar_indexado", lambda *_: 1)
    user_id, org_id, (primero, segundo) = _sembrar(db_mod, 2)

    dentro, liberar = threading.Event(), threading.Event()
    registrar = repo_mod._registrar_permiso

    def _registrar_y_esperar(*args: Any, **kwargs: Any) -> None:
        if threading.current_thread().name == "A":
            dentro.set()
            liberar.wait(_ESPERA)
        registrar(*args, **kwargs)

    monkeypatch.setattr(repo_mod, "_registrar_permiso", _registrar_y_esperar)

    salida: dict[str, Any] = {}
    hilo_a = _en_hilo(
        "A", lambda: adjuntos.marcar_indexable(user_id, primero, indexable=True), salida
    )
    hilo_b = _en_hilo(
        "B", lambda: adjuntos.marcar_indexable(user_id, segundo, indexable=True), salida
    )
    hilo_a.start()
    assert dentro.wait(_ESPERA)
    hilo_b.start()
    _esperar_bloqueo(db_mod, hilo_b)
    liberar.set()
    hilo_a.join(_ESPERA)
    hilo_b.join(_ESPERA)

    assert isinstance(salida["A"], dict)
    assert isinstance(salida["B"], adjuntos.IndexadoRechazado)
    assert "su tope" in str(salida["B"])
    assert repo_mod.PursuitAttachmentsRepository().contar_indexables(org_id) == 1


def test_dos_documentos_simultaneos_no_pasan_la_cuota_de_la_organizacion(
    tmp_db: tuple[ModuleType, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Caben los bytes de uno. A ya ha contado y no ha confirmado cuando B inserta:
    sin cerrojo, B no veía la fila de A y entraban los dos."""
    import db.repositories.organization_documents as repo_mod
    from db.repositories.pursuit_attachments import (
        CuotaDeDocumentosSuperada,
        PursuitAttachmentsRepository,
    )
    from shared.tenant_context import tenant_scope

    db_mod, _ = tmp_db
    user_id, org_id, _ = _sembrar(db_mod, 0)
    dentro, liberar = threading.Event(), threading.Event()
    exigir = repo_mod.exigir_cuota

    def _exigir_y_esperar(*args: Any) -> None:
        exigir(*args)
        if threading.current_thread().name == "A":
            dentro.set()
            liberar.wait(_ESPERA)

    monkeypatch.setattr(repo_mod, "exigir_cuota", _exigir_y_esperar)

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

    salida: dict[str, Any] = {}
    hilo_a = _en_hilo("A", lambda: _alta("a"), salida)
    hilo_b = _en_hilo("B", lambda: _alta("b"), salida)
    hilo_a.start()
    assert dentro.wait(_ESPERA)
    hilo_b.start()
    _esperar_bloqueo(db_mod, hilo_b)
    liberar.set()
    hilo_a.join(_ESPERA)
    hilo_b.join(_ESPERA)

    assert isinstance(salida["A"], int)
    assert isinstance(salida["B"], CuotaDeDocumentosSuperada)
    with tenant_scope(org_id):
        assert PursuitAttachmentsRepository().ocupacion(org_id) == {"n": 1, "bytes": 60}


def test_marcar_agotado_no_pisa_un_indexado_que_cierra_a_la_vez(
    tmp_db: tuple[ModuleType, Path],
) -> None:
    """El indexado deja el adjunto en ``indexed`` y aún no ha confirmado cuando
    la barrida lo da por agotado. Leyendo ``pending`` antes de escribir, la
    barrida esperaba al cerrojo y luego lo pisaba con ``error``."""
    import services.memoria_organizacion as memoria
    from db.repositories.pursuit_attachments import PursuitAttachmentsRepository

    db_mod, _ = tmp_db
    _, org_id, (adjunto,) = _sembrar(db_mod, 1)
    repo = PursuitAttachmentsRepository()
    pendiente = repo.set_indexable(adjunto, organization_id=org_id, indexable=True)
    assert pendiente is not None
    assert pendiente["index_status"] == "pending"

    salida: dict[str, Any] = {}
    barrida = _en_hilo("barrida", lambda: memoria.marcar_agotado(adjunto, org_id), salida)
    with db_mod.connect() as c:
        # La última sentencia de `reemplazar_fragmentos`, sin confirmar todavía.
        c.execute(
            "UPDATE pursuit_attachments SET index_status = 'indexed', index_error = NULL "
            "WHERE id = %s AND organization_id = %s",
            (adjunto, org_id),
        )
        barrida.start()
        _esperar_bloqueo(db_mod, barrida)
    barrida.join(_ESPERA)

    assert salida["barrida"] is False
    fila = repo.get(adjunto, organization_id=org_id)
    assert fila is not None
    assert (fila["index_status"], fila["index_error"]) == ("indexed", None)
