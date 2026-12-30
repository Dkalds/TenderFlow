"""Correcciones de la auditoría de seguridad de 2026-11 (TF-SEC-*), sin BD ni red."""

from __future__ import annotations

import asyncio
import io
import struct
import zipfile
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import BackgroundTasks, HTTPException, Response
from fastapi.testclient import TestClient
from starlette.requests import Request

from api.app import app
from api.auth import AuthContext
from api.identidad import resolver_id_externo
from api.routes import _exports_calendario as exports
from api.routes import metrics
from api.routes.licitaciones import pliegos
from db import users as users_mod
from db import watchlist_empresas as we_mod
from db.repositories import pursuit_tasks as tareas_repo
from db.repositories import watchlist as wl_mod
from llm.budget import LLMBudgetExceeded
from scheduler.worker import ejecutar_ficha_pliego
from scraper import document_fetcher as df
from services import jobs, pursuits_pesos
from services import organizations as organizaciones
from services import pursuit_tasks as tareas
from services.rag import fact_sheet as fs
from shared.ssrf import validate_outbound_url
from tests.dobles_tenencia import alcance_fijo
from tests.documentos_comun import zip_de
from tests.usuarios import autenticado_como


def _conexion() -> tuple[MagicMock, MagicMock]:
    """``(connect, conn)``: un ``connect`` que cede siempre la misma conexión falsa."""
    connect = MagicMock()
    connect.return_value.__exit__.return_value = False
    return connect, connect.return_value.__enter__.return_value


async def _run_db_directo(fn: Any, *args: Any, **kwargs: Any) -> Any:
    return fn(*args, **kwargs)


@pytest.mark.parametrize("sufijo", ["sslip.io", "xip.io"])
def test_un_dominio_que_resuelve_a_la_ip_que_lleva_en_el_nombre_se_rechaza(sufijo: str) -> None:
    with pytest.raises(ValueError, match="DNS rebinding"):
        validate_outbound_url(f"https://10.0.0.1.{sufijo}/callback")


# ── Ficha de pliego: una regeneración fallida no pisa la buena ──────────────────


@pytest.fixture
def ficha() -> Iterator[SimpleNamespace]:
    """La extracción con sus tres colaboradores —guard, proveedor y repositorio— doblados."""
    pagina = {
        "documento_id": 1,
        "page_number": 1,
        "texto": "pliego",
        "tipo": "legal",
        "filename": "PCAP.pdf",
    }
    guard = MagicMock()
    with (
        patch.object(fs, "DocumentosRepository") as docs,
        patch.object(fs, "TenderFactSheetsRepository") as fichas,
        patch.object(fs, "stream_llm_response", return_value=iter([])) as proveedor,
        patch("llm.budget.get_budget_guard", return_value=guard),
    ):
        docs.return_value.list_pages_by_licitacion.return_value = [pagina]
        yield SimpleNamespace(guard=guard, proveedor=proveedor, upsert=fichas.return_value.upsert)


@pytest.mark.parametrize("donde", ["antes de llamar", "a mitad de la extracción"])
def test_el_presupuesto_agotado_no_toca_la_ficha(ficha: SimpleNamespace, donde: str) -> None:
    agotado = LLMBudgetExceeded("daily", 5.0, 5.0)
    antes = donde == "antes de llamar"
    (ficha.guard.check if antes else ficha.proveedor).side_effect = agotado

    with pytest.raises(LLMBudgetExceeded):
        fs.extract_fact_sheet("EXP-1", model="m")

    ficha.upsert.assert_not_called()
    assert ficha.proveedor.called is not antes


def test_un_fallo_que_no_es_de_presupuesto_deja_failed(ficha: SimpleNamespace) -> None:
    """La protección de la ficha buena vive en el ``upsert``, no en saltarse el estado."""
    with pytest.raises(ValueError, match="respuesta vacía"):
        fs.extract_fact_sheet("EXP-1", model="m")

    assert ficha.upsert.call_args.kwargs["status"] == "failed"


def test_la_extraccion_del_job_ata_el_gasto_a_su_organizacion() -> None:
    """Sin ``bind_budget_org`` el tope diario por organización no se alimenta."""
    payload = {"licitacion_id": "EXP-1", "model": "m", "budget_subject": "u1"}
    fila = MagicMock(status="extracted")
    with (
        patch("llm.budget.bind_budget_org") as bind_org,
        patch("llm.budget.bind_budget_subject") as bind_subject,
        patch.object(fs, "extract_fact_sheet_on_demand", side_effect=RuntimeError("x")),
        patch.object(fs, "TenderFactSheetsRepository"),
        patch.object(fs, "get_fact_sheet", return_value=fila),
    ):
        ejecutar_ficha_pliego(MagicMock(payload=payload, organization_id=7, intentos=1))

    bind_subject.assert_called_once_with("u1")
    bind_org.assert_called_once_with("7")


# ── Cola: cuota de jobs activos por organización ───────────────────────────────


@pytest.fixture
def cola(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El repositorio de una cola llena, sin ningún job equivalente al que se encola."""
    repo = MagicMock()
    repo.buscar_activo.return_value = None
    repo.contar_activos.return_value = jobs.MAX_JOBS_ACTIVOS_POR_ORG
    repo.insertar.return_value = 99
    monkeypatch.setattr(jobs, "_repo", repo)
    return repo


@pytest.mark.parametrize(
    ("tipo", "deduplicar"), [(jobs.TIPO_FICHA_PLIEGO, True), (jobs.TIPO_EXPORT_PDF, False)]
)
def test_enqueue_corta_al_llegar_al_tope_de_la_organizacion(
    cola: MagicMock, tipo: str, deduplicar: bool
) -> None:
    with pytest.raises(jobs.CuotaDeJobsExcedida):
        jobs.enqueue(tipo, {"licitacion_id": "E"}, organization_id=7, deduplicar=deduplicar)

    cola.contar_activos.assert_called_once_with(tipo=tipo, organization_id=7)
    cola.insertar.assert_not_called()


def test_enqueue_por_debajo_del_tope_encola(cola: MagicMock) -> None:
    cola.contar_activos.return_value -= 1
    assert jobs.enqueue(jobs.TIPO_FICHA_PLIEGO, {"licitacion_id": "E"}, organization_id=7) == 99


def test_repetir_una_peticion_ya_en_cola_no_gasta_cupo(cola: MagicMock) -> None:
    cola.buscar_activo.return_value = {"id": 5}
    assert jobs.enqueue(jobs.TIPO_FICHA_PLIEGO, {"licitacion_id": "E"}, organization_id=7) == 5
    cola.contar_activos.assert_not_called()


@pytest.mark.parametrize(
    ("tipo", "organization_id"),
    [(jobs.TIPO_FICHA_PLIEGO, None), (jobs.TIPO_DESPACHO_EVENTOS, 7)],
    ids=["trabajo del sistema", "tipo que no es de usuario"],
)
def test_lo_que_no_tiene_cuota_no_se_cuenta(
    cola: MagicMock, tipo: str, organization_id: int | None
) -> None:
    assert jobs.enqueue(tipo, {"licitacion_id": "E"}, organization_id=organization_id) == 99
    cola.contar_activos.assert_not_called()


def test_la_ruta_async_responde_429_con_la_cola_de_la_organizacion_llena() -> None:
    contexto = AsyncMock(return_value={"organization_id": 7, "user_id": 1})
    with (
        autenticado_como({"user_id": 1}),
        autenticado_como(lambda: "E", resolver_id_externo),
        patch("api.tenancy.resolve_organization_ctx", contexto),
        patch.object(pliegos._lic_repo, "exists", return_value=True),
        patch("services.jobs.enqueue", side_effect=jobs.CuotaDeJobsExcedida("cola llena")),
    ):
        respuesta = TestClient(app).post("/api/v1/licitaciones/E/ficha-pliego/extract-async")

    assert (respuesta.status_code, respuesta.json()["detail"]) == (429, "cola llena")


# ── DOCX: bomba de descompresión ───────────────────────────────────────────────

_MIB = 1024 * 1024


def _bomba(megas: int, declarado: int | None = None) -> bytes:
    """Un ``word/document.xml`` de ceros (~1.000:1) que puede mentir su tamaño."""
    datos = bytearray(zip_de({"word/document.xml": b"\0" * (megas * _MIB)}))
    if declarado is not None:
        struct.pack_into("<I", datos, datos.rfind(b"PK\x01\x02") + 24, declarado)
        struct.pack_into("<I", datos, 22, declarado)
    return bytes(datos)


@pytest.mark.parametrize(
    ("docx", "tope", "mensaje"),
    [
        # Por debajo del tope por entrada (25 MiB): lo que la rechaza es el ratio.
        pytest.param(_bomba(20), None, "ratio de compresión", id="bomba"),
        # ``zipfile`` corta en lo declarado y el CRC no cuadra.
        pytest.param(_bomba(30, declarado=1000), None, "del DOCX: entrada ilegible", id="miente"),
        pytest.param(
            zip_de({"word/document.xml": bytes(range(256)) * 40}), 5000, "supera", id="tamaño"
        ),
    ],
)
def test_una_bomba_en_el_docx_se_rechaza_sin_materializarla(
    monkeypatch: pytest.MonkeyPatch, docx: bytes, tope: int | None, mensaje: str
) -> None:
    if tope is not None:
        monkeypatch.setattr(df.settings, "MAX_DOCUMENT_SIZE_BYTES", tope)
    with pytest.raises(df.DocumentFetchError, match=mensaje):
        df._extract_docx_paginas(docx)


def test_una_entrada_zip_con_crc_roto_es_document_fetch_error() -> None:
    """Acaba en ``error`` y no se reintenta: antes escapaba como ``BadZipFile``."""
    datos = bytearray(zip_de({"a.txt": b"hola mundo " * 100}, comprimir=zipfile.ZIP_STORED))
    datos[datos.find(b"hola mundo")] ^= 0xFF
    with (
        zipfile.ZipFile(io.BytesIO(bytes(datos))) as archivo,
        pytest.raises(df.DocumentFetchError, match="ilegible"),
    ):
        df._leer_entrada_acotada(archivo, archivo.infolist()[0], tope=_MIB, que="Entrada 'a.txt'")


# ── Calendario ICS ─────────────────────────────────────────────────────────────


@pytest.fixture
def calendario(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(exports, "run_db", _run_db_directo)
    monkeypatch.setattr(exports, "_organizacion_del_calendario", AsyncMock(return_value=1))
    monkeypatch.setattr(exports, "_eventos_calendario", lambda *_a: [])
    monkeypatch.setattr(exports, "_firma_calendario", lambda _uid: "kid.firma")
    monkeypatch.setattr(exports, "_verificar_firma_calendario", lambda *_a: True)
    monkeypatch.setattr(exports, "log_event", MagicMock())


def test_el_ics_con_enlace_firmado_no_es_cacheable(calendario: None) -> None:
    """Sin cookie ni cabecera el middleware no pone nada."""
    with patch("db.users.get_user_by_id", return_value={"id": 7, "email": "a@example.test"}):
        respuesta = asyncio.run(
            exports.calendario_ics(
                api_key_raw=None, u=7, t="kid.firma", background_tasks=BackgroundTasks()
            )
        )

    assert respuesta.headers["cache-control"] == "private, no-store"
    assert respuesta.media_type.startswith("text/calendar")


def test_el_enlace_del_calendario_se_entrega_con_no_store(calendario: None) -> None:
    salida = Response()
    enlace = asyncio.run(exports.calendario_enlace(salida, ctx={"user_id": 7, "user_key": "k"}))

    assert salida.headers["cache-control"] == "private, no-store"
    assert enlace.path.endswith("?u=7&t=kid.firma")


def test_el_enlace_del_calendario_con_api_key_exige_pursuits_read() -> None:
    ctx = {"user_id": 7, "auth_method": "api_key", "scopes": frozenset({"exports:read"})}
    with pytest.raises(HTTPException) as exc:
        asyncio.run(exports.calendario_enlace(Response(), ctx=ctx))
    assert exc.value.status_code == 403


# ── Permisos y tenencia ────────────────────────────────────────────────────────


def test_metrics_rechaza_la_clave_de_un_administrador_degradado() -> None:
    ctx = AuthContext(
        key_hash="h",
        key_id=1,
        scopes=frozenset({"metrics:read"}),
        user_id=7,
        owner={"id": 7, "is_admin": 0},
    )
    req = Request({"type": "http", "method": "GET", "path": "/metrics", "headers": []})
    with (
        patch.object(metrics, "validate_api_key_credential", AsyncMock(return_value=ctx)),
        pytest.raises(HTTPException) as exc,
    ):
        asyncio.run(
            metrics.require_metrics_reader(
                req, api_key_raw="raw", bearer=None, background_tasks=BackgroundTasks()
            )
        )
    assert exc.value.status_code == 403


def test_canjear_un_token_no_acepta_las_invitaciones_de_otras_organizaciones() -> None:
    fila = {"id": 42, "organization_id": 10, "email": "ana@empresa.test"}
    org = {
        "id": 10,
        "name": "Equipo A",
        "is_personal": False,
        "role": "member",
        "created_at": "2026-01-01T00:00:00Z",
    }
    repo = MagicMock()
    repo.get_pending_invitation_by_token.return_value = fila
    repo.accept_invitation_by_id.return_value = [fila]
    repo.get_for_user.return_value = org
    with (
        patch.object(organizaciones, "_repo", repo),
        patch.object(organizaciones, "_invitation_signature_valid", return_value=True),
    ):
        assert organizaciones.accept_invitation_token(7, "Ana@empresa.test", "tok.sig").id == 10
    repo.accept_invitation_by_id.assert_called_once_with(42, 7)
    repo.accept_invitations_for_email.assert_not_called()


def test_oauth_rechaza_una_cuenta_desactivada() -> None:
    connect, conn = _conexion()
    conn.execute.return_value.fetchone.return_value = (7, "2026-10-01T00:00:00Z")
    with (
        patch.object(users_mod, "connect", connect),
        pytest.raises(users_mod.CuentaDesactivadaError) as exc,
    ):
        users_mod.get_or_create_oauth_user(
            email="Ana@Empresa.test", oauth_provider="google", oauth_sub="sub-1"
        )
    assert exc.value.user_id == 7


def test_el_export_rgpd_de_tareas_enmascara_por_membresia_activa() -> None:
    connect, conn = _conexion()
    cursor = conn.execute.return_value
    cursor.description = (("id",), ("titulo",), ("vence",), ("estado",))
    cursor.fetchall.return_value = [(1, None, None, None)]
    with patch.object(tareas_repo, "connect_read", connect):
        tareas_repo.PursuitTasksRepository().export_for_user(7)

    sql = conn.execute.call_args.args[0]
    assert "organization_memberships" in sql
    assert "m.status = 'active'" in sql


def test_borrar_una_tarea_acota_por_su_oportunidad() -> None:
    alcance = MagicMock(side_effect=alcance_fijo(5, "member"))
    with (
        patch.object(tareas, "alcance_resuelto", alcance),
        patch.object(tareas, "_require_pursuit"),
        patch.object(tareas, "sincronizar_next_action"),
        patch.object(tareas._repo, "delete", return_value=True) as borrar,
    ):
        tareas.delete_task(7, 99, 12, organization_id=5)
    alcance.assert_called_once_with(7, 5, write=True)
    borrar.assert_called_once_with(5, 12, pursuit_id=99)


@pytest.mark.parametrize("propio", [False, True], ids=["ajeno", "propio"])
def test_aplicar_pesos_conserva_lo_propio_y_no_arrastra_lo_ajeno(propio: bool) -> None:
    """No copia el perfil que comparte otra persona ni vacía el propio."""
    visibilidad = "private" if propio else "organization"
    vigente = {
        "user_id": 7 if propio else 99,
        "visibility": visibilidad,
        "weights": {"afinidad": 50, "importe": 50, "organo_anula_frecuente": 0},
        "afinidad_keywords": ["sap"],
        "cpvs": ["72000000"],
    }
    propuesta = MagicMock(
        estado="propuesta",
        fuente="cierres",
        pesos_actuales={"afinidad": 25, "competencia": 25, "importe": 25, "plazo": 25},
        pesos_propuestos={"afinidad": 40, "competencia": 20, "importe": 20, "plazo": 20},
    )
    with (
        patch.object(pursuits_pesos, "alcance_resuelto", alcance_fijo(20)),
        patch.object(pursuits_pesos, "get_weights_proposal", return_value=propuesta),
        patch("db.repositories.user_profiles.get_user_profile", return_value=vigente) as leer,
        patch("db.repositories.user_profiles.upsert_user_profile") as guardar,
        patch("shared.cache.invalidate_user_scoped"),
        patch("shared.cache.invalidate_organization_scoped"),
        patch("db.audit.log_event") as auditoria,
    ):
        pursuits_pesos.apply_weights_proposal(7, organization_id=20)

    leer.assert_called_once_with(20, user_id=7)
    perfil, organization_id, guardada = guardar.call_args.args
    assert (organization_id, guardada) == (20, visibilidad)
    assert guardar.call_args.kwargs == {"user_id": 7}
    assert perfil["afinidad_keywords"] == (["sap"] if propio else None)
    assert perfil["cpvs"] == (["72000000"] if propio else None)
    assert ("organo_anula_frecuente" in perfil["weights"]) is propio
    assert perfil["weights"]["afinidad"] == 40
    # El autor del evento es el id, no una clave derivada del correo (ADR-030 §D).
    assert auditoria.call_args.kwargs["user_id"] == 7
    assert "user_key" not in auditoria.call_args.kwargs


def test_dejar_de_seguir_exige_ser_el_dueno_aunque_se_comparta() -> None:
    connect, conn = _conexion()
    conn.execute.return_value = MagicMock(rowcount=0, fetchone=lambda: None)
    with (
        patch.object(wl_mod, "connect", connect),
        patch.object(we_mod, "connect", connect),
        patch("db.repositories.follows.olvidar"),
    ):
        wl_mod.WatchlistRepository().remove_item(7, "EXP-1", 5)
        we_mod.remove_entry(7, 12, 5)

    sentencias = [llamada.args[0] for llamada in conn.execute.call_args_list]
    assert sum(s.startswith("DELETE") for s in sentencias) == 2
    assert not [s for s in sentencias if "visibility = 'organization'" in s]
