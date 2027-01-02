"""El derecho al olvido y el de acceso, sin BD.

El orden y el alcance de la cadena de borrado, el bloqueo del borrado del único
owner de una organización compartida y los ficheros y avisos del export. Las
consultas SQL que lo respaldan están en ``tests/test_gdpr_cadena.py``.
"""

from __future__ import annotations

import io
import json
import zipfile
from contextlib import ExitStack
from typing import Any
from unittest.mock import MagicMock, call, patch

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import services.gdpr as gdpr
from api.routes import me, security
from shared.identity import user_key_from_email

_CTX = {
    "user_id": 42,
    "user_key": "clave-opaca",
    "email": "yo@example.test",
    "auth_method": "session",
}
_BORRAR = me.DeleteMyDataRequest(confirmation="DELETE")


def test_la_baja_del_panel_borra_los_datos_antes_de_anonimizar_la_cuenta() -> None:
    """`anonymize_user` borra el correo; las invitaciones y la clave se sacan de él."""
    cadena = MagicMock()
    with (
        patch.object(gdpr, "anonymize_user_data", cadena.datos),
        patch("db.users.anonymize_user", cadena.cuenta),
    ):
        gdpr.anonymize_account(7, "Persona@Example.test")

    clave = user_key_from_email("persona@example.test", 7)
    assert cadena.mock_calls == [call.datos(clave, user_id=7), call.cuenta(7)]


#: Lo que el borrado alcanza por ``user_id`` y nada más nombraba: ruta → llamada.
_POR_USER_ID = {
    "db.repositories.follows.borrar_de_usuario": call(user_id=5),
    "db.saved_filters.delete_all_for_user": call(user_id=5),
    "db.repositories.asistente_feedback.borrar_de_usuario": call(5),
    "db.repositories.notification_preferences.borrar_de_usuario": call(5),
    "db.repositories.notification_settings.borrar_de_usuario": call(5),
    "db.repositories.push_subscriptions.borrar_de_usuario": call(5),
    "db.repositories.consultas_recientes.borrar_de_usuario": call(5),
    "db.watchlist_empresas.borrar_de_usuario": call(5),
    "db.repositories.report_schedules.quitar_destinatario": call(5),
    "services.gdpr.delete_totp": call(5),
    "services.gdpr._pursuit_repo.anonymize_user_references": call(5),
    "services.gdpr._pursuit_task_repo.anonymize_user_references": call(5),
    "services.gdpr._organization_repo.remove_memberships_for_user": call(5),
}
_OTROS_BORRADOS = (
    "services.gdpr._watchlist_repo",
    "services.gdpr.delete_user_profile",
    "services.gdpr.radar_dismissals",
    "services.gdpr._feedback_repo",
    "services.gdpr._pursuit_comment_repo",
    "services.watchlist_rules.delete_all_for_user",
    "db.notifications.borrar_alertas_de_usuario",
    "db.notifications.borrar_preferencias_email",
)


@pytest.mark.parametrize(
    ("user_id", "esperadas"),
    # Sin id no hay nada suyo que borrar en estas tablas.
    [(5, {ruta: [llamada] for ruta, llamada in _POR_USER_ID.items()}), (None, {})],
    ids=["con_user_id", "sin_user_id"],
)
def test_el_borrado_alcanza_todo_lo_que_se_guarda_por_user_id(
    user_id: int | None, esperadas: dict[str, list[Any]]
) -> None:
    with ExitStack() as pila:
        for ruta in _OTROS_BORRADOS:
            pila.enter_context(patch(ruta))
        dobles = {ruta: pila.enter_context(patch(ruta)) for ruta in _POR_USER_ID}
        gdpr.anonymize_user_data("clave", user_id=user_id)

    assert {r: d.call_args_list for r, d in dobles.items() if d.called} == esperadas


def test_export_follows_delega_en_el_repositorio() -> None:
    filas = [{"id": 1}]
    with patch("db.repositories.follows.exportar_de_usuario", return_value=filas) as exportar:
        assert gdpr.export_follows(5) == filas
    exportar.assert_called_once_with(user_id=5)


def test_no_se_borra_la_cuenta_del_unico_owner_de_una_organizacion_compartida() -> None:
    with (
        patch.object(me, "organizaciones_con_unico_owner", return_value=["Norte", "Sur"]),
        patch.object(me, "anonymize_user_data") as borrar,
        pytest.raises(HTTPException) as exc,
    ):
        me.delete_my_data(_BORRAR, _CTX)

    assert exc.value.status_code == 409
    # Por su nombre: un «12, 31» no le dice a nadie a qué organización ir.
    assert "«Norte», «Sur»" in str(exc.value.detail)
    borrar.assert_not_called()


def test_sin_organizaciones_huerfanas_el_borrado_sigue_adelante(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Los ficheros, al final: el almacén puede tardar y la cuenta ya está cerrada.
    pasos = [
        "api.routes.me.anonymize_user_data",
        "db.users.anonymize_user",
        "api.routes.me.revoke_all_sessions",
        "api.routes.me.revoke_all_api_keys_for_user",
        "api.routes.me.revocar_tokens_mcp",
        "services.biblioteca.purgar_personal",
    ]
    hechos: list[str] = []
    for paso in pasos:
        monkeypatch.setattr(paso, lambda *a, paso=paso, **k: hechos.append(paso) or 0)
    monkeypatch.setattr(me, "organizaciones_con_unico_owner", lambda uid: [])
    monkeypatch.setattr(me, "log_event", lambda **k: None)

    me.delete_my_data(_BORRAR, _CTX)

    assert hechos == pasos


def test_secciones_truncadas_solo_lista_las_que_llegan_al_tope() -> None:
    secciones = {
        "audit": [{}] * gdpr.EXPORT_TOPES["audit"],
        "pursuits": [{}] * (gdpr.EXPORT_TOPES["pursuits"] - 1),
        "accesos": [],
        "organization_memberships": [{}] * 10_000,  # sin tope declarado
    }
    assert gdpr.secciones_truncadas(secciones) == {"audit": gdpr.EXPORT_TOPES["audit"]}


def test_la_sesion_se_exporta_con_su_id_publico_y_sin_el_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empresa = {"empresa_id": 8, "email": "yo@example.test"}
    sesion = {"token_hash": "a" * 64, "ip": "10.0.0.1", "created_at": "2026-01-01"}
    for ruta, filas in {
        "db.users.export_account": [{"id": 3}],
        "db.users.export_access_log": [],
        "db.sessions.exportar_de_usuario": [sesion],
        "db.repositories.notification_preferences.listar": [],
        "db.repositories.notification_settings.exportar_de_usuario": [],
        "db.repositories.push_subscriptions.exportar_de_usuario": [],
        "services.gdpr.radar_dismissals.exportar_de_usuario": [],
        "db.repositories.asistente_feedback.exportar_de_usuario": [],
        "services.gdpr._pursuit_task_repo.export_for_user": [],
        "db.repositories.consultas_recientes.listar": ["sap"],
        "services.biblioteca.exportar_personal": [],
        "services.gdpr._audit_repo.export_mcp": [],
        "services.gdpr.watchlist_empresas.exportar_de_usuario": [empresa],
        "services.gdpr._watchlist_repo.exportar_digests": [],
        "services.gdpr._organization_repo.personal_de": None,
        "db.access_grants.exportar_de_usuario": [],
    }.items():
        monkeypatch.setattr(ruta, MagicMock(return_value=filas))

    cuenta = gdpr.export_account_data(3)

    (exportada,) = cuenta.pop("sesiones")
    assert "token_hash" not in exportada
    assert exportada["ip"] == "10.0.0.1"
    assert exportada["id"] and exportada["id"] != "a" * 64
    assert cuenta == {
        "cuenta": [{"id": 3}],
        "accesos": [],
        "auditoria_mcp": [],
        "preferencias_notificacion": [],
        "entrega_avisos": [],
        "dispositivos_con_avisos": [],
        "descartes_radar": [],
        "asistente_feedback": [],
        "pursuit_tasks": [],
        "vigilancia_empresas": [empresa],
        "avisos_por_correo": [],
        "consultas_recientes": [{"consulta": "sap"}],
        "biblioteca_personal": [],
        "organizacion_personal": [],
        "concesion_acceso": [],
    }


def test_el_export_incluye_los_ficheros_nuevos_y_avisa_de_los_topes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Al llegar al ``LIMIT`` de su consulta el fichero puede estar cortado, y
    ``metadata.json`` tiene que decirlo."""
    audit = gdpr.EXPORT_TOPES["audit"]
    topes = {"audit": audit, "watchlist": 5000, "watchlist_items": 5000, "feedback": 10_000}
    contenido: dict[str, Any] = {
        "export_audit_log": [{}] * topes["audit"],
        "export_watchlist": [{}] * topes["watchlist"],
        "export_watchlist_items": [{}] * topes["watchlist_items"],
        "export_feedback": [{}] * topes["feedback"],
        "export_follows": [],
        "export_watchlist_rules": [],
        "export_saved_filters": [],
        "export_user_notifications": [],
        "export_user_profiles": [],
        "export_collaboration_data": {"organization_memberships": []},
        "export_account_data": {"cuenta": [{"id": 5}], "accesos": []},
        "log_event": None,
    }
    for nombre, valor in contenido.items():
        monkeypatch.setattr(me, nombre, MagicMock(return_value=valor))
    monkeypatch.setattr(me._key_repo, "get_all_for_user", lambda uid: [])

    respuesta = me.export_my_data({**_CTX, "user_id": 5})

    with zipfile.ZipFile(io.BytesIO(bytes(respuesta.body))) as zf:
        assert {"cuenta.json", "accesos.json", "audit.json"} <= set(zf.namelist())
        assert json.loads(zf.read("cuenta.json")) == [{"id": 5}]
        assert json.loads(zf.read("metadata.json"))["truncated_sections"] == topes


def test_el_mensaje_de_un_error_de_cliente_se_redacta_antes_de_persistirse() -> None:
    """Es texto que manda un anónimo."""
    app = FastAPI()
    app.include_router(security.router, prefix="/api/v1")
    with (
        patch.object(security, "registrar_client_error") as registrar,
        patch.object(security, "get_rate_limiter") as limitador,
    ):
        limitador.return_value.check.return_value = True
        resp = TestClient(app).post(
            "/api/v1/security/client-error",
            json={"message": "No se pudo cargar el perfil de ana@example.test"},
        )

    assert resp.status_code == 204
    registrar.assert_called_once()
    mensaje = registrar.call_args.kwargs["mensaje"]
    assert "ana@example.test" not in mensaje
    assert "perfil" in mensaje
