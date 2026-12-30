"""Pasos que repiten los recorridos de ``tests/test_escenario_*.py``."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from tests.escenarios import Sesion


@pytest.fixture
def almacen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Un entorno con almacén de objetos en disco, que es como se configura sin bucket S3."""
    from shared.object_store import reset_object_store_cache

    monkeypatch.setenv("DOCUMENT_BLOB_DIR", str(tmp_path / "almacen"))
    reset_object_store_cache()
    yield tmp_path / "almacen"
    reset_object_store_cache()


def exigir(respuesta: Any, codigo: int = 200) -> Any:
    """El cuerpo de una respuesta que tiene que llegar con ``codigo``."""
    assert respuesta.status_code == codigo, respuesta.text
    return respuesta.json() if respuesta.content else None


def crear_equipo(duena: Sesion, nombre: str, **personas: Sesion) -> int:
    """Una organización compartida, con cada persona en su rol: ``viewer=lectora``."""
    oid = int(exigir(duena.post("/organizations", json={"name": nombre}), 201)["id"])
    for rol, persona in personas.items():
        invitar(duena, oid, persona, rol)
    return oid


def invitar(duena: Sesion, oid: int, persona: Sesion, rol: str) -> None:
    miembro = {"email": persona.email, "role": rol}
    exigir(duena.post(f"/organizations/{oid}/members", json=miembro), 201)


def abrir_oportunidad(
    sesion: Sesion, licitacion_id: str, organization_id: int | None = None, **campos: Any
) -> dict[str, Any]:
    """Sin ``organization_id``, en la organización personal de la sesión."""
    cuerpo = {
        "licitacion_id": licitacion_id,
        "organization_id": organization_id or sesion.organization_id,
        **campos,
    }
    creada: dict[str, Any] = exigir(sesion.post("/pursuits", json=cuerpo), 201)
    return creada


def mover(
    sesion: Sesion, pursuit_id: int, codigo: int = 200, *, oid: int | None = None, **cambios: Any
) -> Any:
    """El PATCH de la oportunidad; sin ``oid``, en la organización activa de la sesión."""
    en = {"organization_id": oid} if oid else {}
    return exigir(sesion.patch(f"/pursuits/{pursuit_id}", params=en, json=cambios), codigo)


def presentar(
    sesion: Sesion,
    pursuit_id: int,
    *,
    oid: int | None = None,
    motivo: str = "Encaja",
    **oferta: Any,
) -> Any:
    """De recién abierta a oferta presentada: GO con motivo, preparar y presentar."""
    decidida = {"decision": "go", "decision_reason": motivo, "status": "preparing"}
    mover(sesion, pursuit_id, oid=oid, **decidida)
    return mover(sesion, pursuit_id, oid=oid, status="submitted", **oferta)


def subir_adjunto(
    sesion: Sesion,
    pursuit_id: int,
    nombre: str,
    datos: bytes,
    tipo: str = "text/plain",
    *,
    oid: int | None = None,
) -> Any:
    """La subida tal como la hace la consola: cuerpo crudo y nombre en cabecera.

    El nombre va codificado como URI (`encodeURIComponent` en el navegador): una
    cabecera solo lleva Latin-1, y así el recorrido cubre también la tilde.
    """
    return sesion.client.post(
        f"/api/v1/pursuits/{pursuit_id}/adjuntos",
        params={"organization_id": oid or sesion.organization_id},
        content=datos,
        headers={**sesion.cab, "Content-Type": tipo, "X-Filename": quote(nombre, safe="")},
    )


def bandeja(sesion: Sesion, oid: int, **filtros: Any) -> Any:
    """La campana de la persona en esa organización."""
    en = {"organization_id": oid, **filtros}
    return exigir(sesion.get("/notifications/alerts", params=en))


def navegador() -> TestClient:
    """Un cliente nuevo, sin sesión ni cookies."""
    from api.app import app

    return TestClient(app)


def maquina(token: str) -> TestClient:
    """Una integración: sin cookies, con la clave de API en la cabecera."""
    cliente = navegador()
    cliente.headers["X-API-Key"] = token
    return cliente


class Buzon:
    """Sustituye a ``enviar_email_transaccional`` y busca en lo enviado."""

    def __init__(self) -> None:
        self.enviados: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> bool:
        self.enviados.append(kwargs)
        return True

    def enlace(self, patron: str) -> str:
        for correo in reversed(self.enviados):
            if m := re.search(patron, correo["texto"]):
                return m.group(0)
        raise AssertionError(f"ningún correo con {patron!r}: {self.enviados}")


def sembrar_ficha(licitacion_id: str, **hechos: list[dict[str, Any]]) -> None:
    """La ficha del pliego ya extraída; cada campo de ``TenderFactSheet``, con sus hechos."""
    from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
    from services.rag.fact_sheet import EXTRACTION_VERSION

    total = sum(map(len, hechos.values()))
    TenderFactSheetsRepository().upsert(
        licitacion_id=licitacion_id,
        status="extracted",
        extraction_version=EXTRACTION_VERSION,
        model="test",
        facts=dict(hechos),
        field_count=total,
        evidence_count=total,
    )


def hecho(
    documento_id: int, texto: str, pagina: int = 1, cita: str | None = None, **campos: Any
) -> dict[str, Any]:
    """Un hecho de la ficha con su cita; sin ``cita``, la cita es el propio texto."""
    evidencia = {"documento_id": documento_id, "page_number": pagina, "quote": cita or texto}
    return {"description": texto, "confidence": 0.9, "evidence": [evidencia], **campos}


def insertar(tabla: str, **fila: Any) -> int:
    """Lo que escribe la ingesta, y no el usuario. Devuelve el ``id`` de la fila."""
    from db.database import connect

    with connect() as conn:
        creada = conn.execute(
            f"INSERT INTO {tabla} ({', '.join(fila)}) "  # noqa: S608 -- nombres fijados por el test
            f"VALUES ({', '.join(['%s'] * len(fila))}) RETURNING id",
            tuple(fila.values()),
        ).fetchone()
    return int(creada[0])


_EXTRAIDO = "2026-09-01T08:00:00+00:00"


def sembrar_documento(licitacion_id: str, **campos: Any) -> int:
    uri = f"https://placsp.example/{licitacion_id}.pdf"
    pliego = {"tipo": "legal", "uri": uri, "filename": "PCAP.pdf", **campos}
    return insertar("documentos", licitacion_id=licitacion_id, **pliego)


def sembrar_lote(licitacion_id: str, numero: str, titulo: str | None = None) -> int:
    lote = {"numero": numero, "titulo": titulo or f"Lote {numero}"}
    return insertar("lotes", licitacion_id=licitacion_id, fecha_extraccion=_EXTRAIDO, **lote)


def sembrar_adjudicacion(licitacion_id: str, nombre: str, **campos: Any) -> int:
    fila = {"nombre": nombre, "fecha_extraccion": _EXTRAIDO, **campos}
    return insertar("adjudicaciones", licitacion_id=licitacion_id, **fila)


def declarar_nif(sesion: Sesion, nif: str, oid: int | None = None, **campos: Any) -> None:
    """El NIF con el que concurre la organización."""
    ruta = f"/organizations/{oid or sesion.organization_id}/nifs"
    exigir(sesion.put(ruta, json={"nifs": [{"nif": nif, "principal": True, **campos}]}))
