"""Escenarios de la cuenta y el acceso: contraseña, segundo factor y organización."""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.escenarios import (
    PASSWORD,
    Sesion,
    abrir_sesion,
    codigo_totp,
    esperar_al_siguiente_codigo,
    sembrar_licitacion,
)
from tests.recorridos import Buzon, abrir_oportunidad, crear_equipo, exigir, maquina, navegador

pytestmark = pytest.mark.usefixtures("kdf_barato")

#: Una contraseña actual que no es la de la cuenta.
_EQUIVOCADA = "-".join(("No", "Es", "2026", "La"))


def _volver_a_entrar(sesion: Sesion) -> Sesion:
    """Cierra la sesión y entra de nuevo con contraseña: la cookie y el CSRF cambian."""
    exigir(sesion.post("/auth/logout"))
    credenciales = {"email": sesion.email, "password": PASSWORD}
    login = sesion.client.post("/api/v1/auth/login", json=credenciales)
    assert login.status_code == 200, login.text
    return replace(sesion, csrf=str(login.cookies["csrf_token"]))


def test_cu25_verificacion_en_dos_pasos_activar_entrar_y_quitar(client, api_db, monkeypatch):
    """CU-25 — la activa, entrar le pide el código, y solo la quita con un código."""
    sesion = abrir_sesion("dosfactores@example.com", client)
    assert sesion.get("/auth/me").json()["mfa_required"] is False

    def verificar(codigo: str, estado: int) -> None:
        exigir(sesion.post("/auth/totp/verify", json={"code": codigo}), estado)

    # Un alta a medias no bloquea: el segundo intento empieza de cero.
    exigir(sesion.post("/auth/totp/setup"))
    uri = exigir(sesion.post("/auth/totp/setup"))["otpauth_uri"]
    assert "issuer=TenderFlow" in uri

    primero = codigo_totp(uri)
    confirmada = exigir(sesion.post("/auth/totp/confirm", json={"code": primero}))
    recuperacion = confirmada["recovery_codes"]
    assert len(recuperacion) == 10
    assert sesion.get("/auth/me").json()["mfa_required"] is True

    # Entrar con la contraseña ya no basta: la sesión queda pendiente del código.
    sesion = _volver_a_entrar(sesion)
    exigir(sesion.get("/me/keys"), 403)
    # Cada código vale una vez: el del alta ya no abre, el siguiente sí.
    verificar(primero, 401)
    esperar_al_siguiente_codigo(monkeypatch)
    verificar(codigo_totp(uri), 200)
    exigir(sesion.get("/me/keys"))

    # Sin el móvil, un código de recuperación abre la cuenta… una sola vez.
    sesion = _volver_a_entrar(sesion)
    verificar(recuperacion[0], 200)
    exigir(sesion.get("/me/keys"))
    sesion = _volver_a_entrar(sesion)
    verificar(recuperacion[0], 401)
    verificar(recuperacion[1], 200)

    # Quitarla pide un código: ni la sesión sola ni uno inventado bastan.
    exigir(sesion.delete("/auth/totp"), 422)
    assert sesion.delete("/auth/totp", json={"code": "000000"}).status_code in (400, 429)
    assert sesion.get("/auth/me").json()["mfa_required"] is True
    esperar_al_siguiente_codigo(monkeypatch)
    exigir(sesion.delete("/auth/totp", json={"code": codigo_totp(uri)}))

    # Y la cuenta vuelve a abrirse solo con la contraseña.
    sesion = _volver_a_entrar(sesion)
    assert sesion.get("/auth/me").json()["mfa_required"] is False
    exigir(sesion.get("/me/keys"))


def _organizaciones(sesion: Sesion) -> set[int]:
    return {int(o["id"]) for o in sesion.get("/organizations").json()}


def test_cu26_salir_traspasar_y_borrar_la_organizacion(client, api_db):
    """CU-26 — quien se va, se va; la propiedad cambia de manos; y borrarla avisa antes."""
    sembrar_licitacion("EXP-CICLO-1", "Soporte de la plataforma de contratación")
    duena = abrir_sesion("duena-ciclo@example.com", client, nombre="Dora Dueña")
    colega = abrir_sesion("colega-ciclo@example.com", nombre="Carla Colega")
    socia = abrir_sesion("socia-ciclo@example.com", nombre="Sara Socia")

    oid = crear_equipo(duena, "Consultora Ciclo", member=colega, admin=socia)
    org = f"/organizations/{oid}"
    en = {"organization_id": oid}
    pid = abrir_oportunidad(duena, "EXP-CICLO-1", oid)["id"]
    comentario = {"body": "Pedir el pliego"}
    exigir(duena.post(f"/pursuits/{pid}/comments", params=en, json=comentario), 201)

    # La propietaria no puede irse dejando la organización sin nadie al mando,
    # y el motivo dice qué hacer, en castellano.
    assert "traspasa la propiedad" in exigir(duena.post(f"{org}/leave"), 409)["detail"]

    # Una miembro sí se va, y deja de ver la organización.
    exigir(colega.post(f"{org}/leave"))
    assert oid not in _organizaciones(colega)
    exigir(colega.get("/pursuits", params=en), 403)

    # Traspasar es solo de la propietaria; tras hacerlo queda como administradora.
    traspaso = f"{org}/transfer-ownership"
    exigir(socia.post(traspaso, json={"nuevo_owner_user_id": duena.user_id}), 403)
    exigir(duena.post(traspaso, json={"nuevo_owner_user_id": socia.user_id}))
    roles = {m["email"]: m["role"] for m in duena.get(f"{org}/members").json()}
    assert (roles[socia.email], roles[duena.email]) == ("owner", "admin")

    # Borrar avisa antes de lo que se lleva, y solo lo ve quien puede borrar.
    exigir(duena.get(f"{org}/deletion-preview"), 403)
    assert exigir(socia.get(f"{org}/deletion-preview")) == {
        "oportunidades": 1,
        "comentarios": 1,
        "miembros": 2,
        "adjuntos": 0,
        "documentos": 0,
    }

    # Sin la palabra exacta no se borra nada.
    exigir(socia.post(f"{org}/delete", json={"confirmacion": "borrar"}), 409)
    assert oid in _organizaciones(socia)

    borrada = exigir(socia.post(f"{org}/delete", json={"confirmacion": "BORRAR"}))
    assert borrada["oportunidades"] == 1
    assert oid not in _organizaciones(socia)
    assert oid not in _organizaciones(duena)
    exigir(duena.get("/pursuits", params=en), 403)

    # La personal no se borra por aquí: el motivo dice dónde se cierra la cuenta.
    de_la_personal = f"/organizations/{socia.organization_id}/delete"
    personal = exigir(socia.post(de_la_personal, json={"confirmacion": "BORRAR"}), 409)
    assert "Ajustes, en Datos y cuenta" in personal["detail"]


def test_cu19_cambiar_la_contrasena_y_recuperarla(client, api_db, monkeypatch):
    """CU-19 — la cambia con la actual sin salir; la recupera por correo; las dos avisan."""
    monkeypatch.setattr(
        "services.app_urls.settings.CORS_ALLOWED_ORIGINS", "https://app.example", raising=False
    )
    buzon = Buzon()
    monkeypatch.setattr("services.password_reset.enviar_email_transaccional", buzon)
    aviso = "Tu contraseña de TenderFlow ha cambiado"
    nueva = "-".join(("Cambiada", "2026", "Segura"))
    recuperada = "-".join(("Recuperada", "2026", "Segura"))
    sesion = abrir_sesion("contrasena@example.com", client)
    portatil, fuera = navegador(), navegador()
    credenciales = {"email": sesion.email, "password": PASSWORD}
    exigir(portatil.post("/api/v1/auth/login", json=credenciales))

    def nueva_integracion() -> object:
        volcado = maquina(sesion.post("/me/keys", json={"name": "Integración"}).json()["api_key"])
        exigir(volcado.get("/api/v1/licitaciones"))
        return volcado

    volcado = nueva_integracion()

    # Con una actual equivocada no cambia nada.
    cambio = {"current_password": _EQUIVOCADA, "new_password": nueva}
    exigir(sesion.post("/auth/password/change", json=cambio), 400)
    exigir(portatil.get("/api/v1/auth/me"))
    assert buzon.enviados == []

    # Con la buena: sigue dentro, el portátil y la clave dejan de valer, y avisa.
    cambio["current_password"] = PASSWORD
    exigir(sesion.post("/auth/password/change", json=cambio))
    exigir(sesion.get("/auth/me"))
    exigir(portatil.get("/api/v1/auth/me"), 401)
    exigir(volcado.get("/api/v1/licitaciones"), 401)
    assert buzon.enviados[-1]["subject"] == aviso
    buzon.enviados.clear()

    # La olvida: pide el enlace, elige otra, y le llega otra vez el aviso. Las
    # sesiones —también la de antes— y las claves nuevas caen igual.
    volcado = nueva_integracion()
    exigir(fuera.post("/api/v1/auth/password-reset/request", json={"email": sesion.email}), 202)
    token = buzon.enlace(r"#token=\S+").removeprefix("#token=")
    eleccion = {"token": token, "password": recuperada}
    exigir(fuera.post("/api/v1/auth/password-reset/confirm", json=eleccion))
    assert buzon.enviados[-1]["subject"] == aviso
    exigir(sesion.get("/auth/me"), 401)
    exigir(volcado.get("/api/v1/licitaciones"), 401)
    exigir(fuera.post("/api/v1/auth/login", json={**credenciales, "password": recuperada}))
