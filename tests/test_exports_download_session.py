"""``GET /exports/download`` y el calendario de punta a punta, con credenciales reales."""

from __future__ import annotations

import pytest

from db.repositories.organizations import OrganizationRepository
from db.repositories.watchlist import WatchlistRepository
from tests.claves import clave_de_prueba
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.usuarios import crear_usuario_con_organizacion


@pytest.fixture()
def sesion(client) -> Sesion:
    return abrir_sesion("exportador@example.com", client)


def _csv(sesion: Sesion, consulta: str) -> str:
    resp = sesion.get(f"/exports/download?format=csv&{consulta}")
    assert resp.status_code == 200, resp.text
    return resp.content.decode("utf-8-sig")


@pytest.mark.parametrize(
    ("fmt", "content_type", "extension"),
    [
        ("csv", "text/csv", ".csv"),
        ("excel", "application/vnd.openxmlformats", ".xlsx"),
        ("pdf", "application/pdf", ".pdf"),
    ],
)
def test_download_devuelve_el_documento_en_los_tres_formatos(sesion, fmt, content_type, extension):
    sembrar_licitacion("EXP-DL-1", "Servicio de mantenimiento")

    resp = sesion.get(f"/exports/download?format={fmt}")

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith(content_type)
    assert extension in resp.headers["content-disposition"]
    assert resp.content


def test_download_filtra_por_tecnologia_en_la_query(sesion):
    """Con `limit=1`, un filtro aplicado en Python tras el fetch dejaría el CSV vacío:
    la no coincidente se publica después y encabeza el ORDER BY."""
    sembrar_licitacion("OTRA", "Servicio", tecnologia="Oracle", fecha_publicacion="2026-05-01")
    sembrar_licitacion("EXP-SAP", "Servicio", tecnologia="SAP", fecha_publicacion="2026-01-15")

    cuerpo = _csv(sesion, "tecnologia=SAP&limit=1")

    assert "EXP-SAP" in cuerpo
    assert "OTRA" not in cuerpo


def test_download_filtra_por_rango_de_fechas(sesion):
    sembrar_licitacion("VIEJA", "Servicio", fecha_publicacion="2025-01-01")
    sembrar_licitacion("NUEVA", "Servicio", fecha_publicacion="2026-06-01")

    cuerpo = _csv(sesion, "fecha_desde=2026-01-01&fecha_hasta=2026-12-31")

    assert "NUEVA" in cuerpo
    assert "VIEJA" not in cuerpo


def test_download_exige_credencial_y_acepta_una_clave_con_scope_exports(client, api_db):
    sembrar_licitacion("EXP-DL-API", "Servicio")
    ruta = "/api/v1/exports/download?format=csv"

    assert client.get(ruta).status_code in (401, 403)

    token = clave_de_prueba("export-download", scopes="exports:read")
    resp = client.get(ruta, headers={"X-API-Key": token})
    assert resp.status_code == 200, resp.text
    assert "EXP-DL-API" in resp.content.decode("utf-8-sig")


# ── GET /exports/calendario.ics ──────────────────────────────────────────────


@pytest.fixture()
def calendario(client, api_db) -> tuple[str, int]:
    """``(token, user_id)`` de una clave cuyo dueño sigue un expediente con dos plazos.

    El calendario lee siempre la organización personal (ver
    ``_organizacion_del_calendario`` en `api/routes/_exports_calendario.py`).
    """
    user_id, organization_id = crear_usuario_con_organizacion("calendario@example.com")
    sembrar_licitacion(
        "EXP-ICS-1", "Licitación con plazos", fecha_limite="2026-09-30", fecha_fin="2027-09-30"
    )
    WatchlistRepository().add_item(
        user_id=user_id, id_externo="EXP-ICS-1", organization_id=organization_id
    )
    return clave_de_prueba("calendario-key", scopes="*", user_id=user_id), user_id


def _ics(client, token: str) -> str:
    resp = client.get("/api/v1/exports/calendario.ics", headers={"X-API-Key": token})
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/calendar")
    cuerpo = resp.content.decode()
    assert cuerpo.startswith("BEGIN:VCALENDAR")
    assert "END:VCALENDAR" in cuerpo
    return cuerpo


def test_calendario_ics_devuelve_los_favoritos_con_fecha(client, calendario):
    cuerpo = _ics(client, calendario[0])

    assert "EXP-ICS-1" in cuerpo
    assert cuerpo.count("BEGIN:VEVENT") == 2  # fecha_limite + fecha_fin


def test_calendario_ics_no_saca_los_favoritos_de_otra_organizacion(client, calendario):
    """Lo sirve un enlace firmado de larga vida y sin sesión: un favorito privado en
    otra organización no viaja en el calendario personal."""
    token, user_id = calendario
    otra = int(OrganizationRepository().create_organization("Otro equipo", user_id)["id"])
    sembrar_licitacion("EXP-ICS-OTRA", "De otro equipo", fecha_limite="2026-10-30")
    WatchlistRepository().add_item(user_id=user_id, id_externo="EXP-ICS-OTRA", organization_id=otra)

    cuerpo = _ics(client, token)

    assert "EXP-ICS-1" in cuerpo
    assert "EXP-ICS-OTRA" not in cuerpo


def test_calendario_ics_sin_favoritos_sigue_siendo_valido(client, api_key):
    assert "BEGIN:VEVENT" not in _ics(client, api_key)


def test_calendario_ics_exige_la_cabecera_no_la_query(client, calendario):
    """El token va en X-API-Key y solo ahí: en la URL acabaría en los logs."""
    resp = client.get(f"/api/v1/exports/calendario.ics?token={calendario[0]}")

    assert resp.status_code in (401, 403)
