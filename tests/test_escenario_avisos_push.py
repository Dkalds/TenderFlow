"""Escenario de los avisos en el dispositivo: qué llega, a quién y cuántas veces.

El navegador y su servicio push son lo único que no es de verdad: ``Navegador`` descifra
con sus claves lo que recibe, como haría el de una persona (RFC 8291). El despachador y el
envío los lanza el test, en el orden en que los corre la cola.
"""

from __future__ import annotations

import json
import os
import socket
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import SecretStr

from config import settings
from db.access_grants import revoke_access
from db.database import connect
from db.events import append_domain_event
from db.repositories.push_subscriptions import MAX_DISPOSITIVOS
from scheduler import pipeline_pasos_impl, worker
from scheduler.jobs import event_dispatch
from scheduler.watchlist_rules_alerts import check_rules_and_notify
from services import jobs
from services.avisos_push import enviar_pendientes
from shared.dates import hoy_peninsular
from shared.outbound_http import pinned_https_request
from shared.web_push import b64url
from tests.concesiones import conceder
from tests.escenarios import PASSWORD, Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import abrir_oportunidad, crear_equipo, exigir

pytestmark = pytest.mark.usefixtures("kdf_barato")

PUSH = "/me/notification-preferences/push"
_X962 = (serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


class Navegador:
    """Un navegador suscrito: su dirección, sus claves y lo que le ha llegado."""

    def __init__(self, endpoint: str) -> None:
        self.endpoint = endpoint
        self.estado = 201
        self.recibidos: list[dict[str, str]] = []
        self._privada = ec.generate_private_key(ec.SECP256R1())
        self._publica = self._privada.public_key().public_bytes(*_X962)
        self._auth = os.urandom(16)

    @property
    def suscripcion(self) -> dict[str, str]:
        return {
            "endpoint": self.endpoint,
            "p256dh": b64url(self._publica),
            "auth": b64url(self._auth),
        }

    def recibir(self, cuerpo: bytes) -> None:
        salt, remitente, cifrado = cuerpo[:16], cuerpo[21:86], cuerpo[86:]
        secreto = self._privada.exchange(
            ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), remitente)
        )
        ikm = _hkdf(self._auth, b"WebPush: info\0" + self._publica + remitente, 32, secreto)
        clave = _hkdf(salt, b"Content-Encoding: aes128gcm\0", 16, ikm)
        nonce = _hkdf(salt, b"Content-Encoding: nonce\0", 12, ikm)
        claro = AESGCM(clave).decrypt(nonce, cifrado, None)
        self.recibidos.append(json.loads(claro.rstrip(b"\0")[:-1]))


def _hkdf(salt: bytes, info: bytes, largo: int, clave: bytes) -> bytes:
    return HKDF(hashes.SHA256(), largo, salt, info).derive(clave)


class ServicioPush:
    """Los servicios de los fabricantes: reparten a los navegadores dados de alta."""

    def __init__(self) -> None:
        self.navegadores: dict[str, Navegador] = {}
        self.cabeceras: list[dict[str, str]] = []

    def navegador(self, nombre: str, servicio: str = "fcm.googleapis.com/fcm/send") -> Navegador:
        nuevo = Navegador(f"https://{servicio}/{nombre}")
        self.navegadores[nuevo.endpoint] = nuevo
        return nuevo

    def __call__(
        self, metodo: str, url: str, *, headers: dict[str, str], body: bytes, **_: Any
    ) -> Any:
        assert metodo == "POST"
        self.cabeceras.append(headers)
        navegador = self.navegadores[url]
        if navegador.estado == 201:
            navegador.recibir(body)
        return type(
            "Respuesta", (), {"status_code": navegador.estado, "close": lambda _self: None}
        )()


@pytest.fixture()
def servicio(monkeypatch: pytest.MonkeyPatch) -> ServicioPush:
    """La instalación con su clave VAPID, y el servicio push al otro lado."""
    clave = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", SecretStr(b64url(clave.to_bytes(32))))
    doble = ServicioPush()
    monkeypatch.setattr("services.avisos_push.pinned_https_request", doble)
    resolver = socket.getaddrinfo

    def dns(host: str, *args: Any, **kwargs: Any) -> Any:
        if not str(host).endswith(("googleapis.com", "apple.com")):
            return resolver(host, *args, **kwargs)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.184.10", 443))]

    monkeypatch.setattr(socket, "getaddrinfo", dns)
    return doble


def _activar(sesion: Sesion, navegador: Navegador) -> None:
    exigir(sesion.put(PUSH, json=navegador.suscripcion), 204)


def _dispositivos(sesion: Sesion) -> int:
    with connect() as c:
        fila = c.execute(
            "SELECT count(*) FROM push_subscriptions WHERE user_id = %s", (sesion.user_id,)
        ).fetchone()
    return int(fila[0])


def _repartir() -> int:
    """Una pasada entera: el despachador y el envío que deja encolado."""
    event_dispatch.dispatch_pending()
    event_dispatch.pedir_envio_push()
    return enviar_pendientes()


def _regla(sesion: Sesion, palabra: str, frecuencia: str = "daily") -> int:
    regla = {
        "nombre": palabra,
        "keyword": palabra,
        "frequency": frecuencia,
        "organization_id": sesion.organization_id,
    }
    return int(exigir(sesion.post("/watchlist/rules", json=regla), 201)["id"])


def _llega(licitacion: str, titulo: str, cierra_en: int = 60) -> None:
    ahora = datetime.now(UTC)
    sembrar_licitacion(
        licitacion,
        titulo,
        fecha_publicacion=ahora.date().isoformat(),
        fecha_extraccion=ahora.isoformat(),
        fecha_limite=(hoy_peninsular() + timedelta(days=cierra_en)).isoformat(),
    )


def _casar() -> None:
    """Las reglas vuelven a mirar, como en la pasada siguiente."""
    with connect() as c:
        c.execute("UPDATE watchlist_rules SET last_notified_at = NULL")
    check_rules_and_notify()


def test_cu62_activo_los_avisos_en_el_movil_y_me_llega_lo_mio(client, api_db, servicio):
    """CU-62 — activar, probar, recibir una mención una sola vez, y cerrar la sesión."""
    ana = abrir_sesion("push-ana@example.com", client, nombre="Ana")
    bea = abrir_sesion("push-bea@example.com", nombre="Bea")
    oid = crear_equipo(ana, "Consultora Push", member=bea)
    movil, portatil = servicio.navegador("movil"), servicio.navegador("portatil")
    preferencias = exigir(ana.get("/me/notification-preferences"))
    assert len(preferencias["push_clave_publica"]) == 87

    # Sin activarlo no hay nada que probar. Activarlo dos veces es activarlo una.
    assert ana.post(f"{PUSH}/prueba").status_code == 409
    _activar(ana, movil)
    _activar(ana, movil)
    assert _dispositivos(ana) == 1
    assert exigir(ana.post(f"{PUSH}/prueba")) == {"enviado": True}
    assert movil.recibidos.pop()["ruta"] == "/mi-perfil?vista=avisos"

    # El mismo usuario, en otro navegador: otra sesión y otro dispositivo.
    otra_sesion = abrir_sesion_de_nuevo(ana)
    _activar(otra_sesion, portatil)

    sembrar_licitacion("EXP-PUSH", "Soporte SAP secreto", importe=123456)
    pid = abrir_oportunidad(ana, "EXP-PUSH", oid)["id"]
    en = {"organization_id": oid}
    comentario = {"body": "@Ana ¿miras la solvencia?"}
    exigir(bea.post(f"/pursuits/{pid}/comments", params=en, json=comentario), 201)
    assert _repartir() == 1

    esperado = {
        "titulo": "Te han mencionado en un comentario",
        "cuerpo": "",
        "ruta": f"/oportunidades/{pid}?tab=conversacion&org={oid}",
    }
    assert movil.recibidos == portatil.recibidos == [esperado]
    # El contacto y la firma van; lo del expediente, no: se lee con la pantalla bloqueada.
    assert servicio.cabeceras[-1]["Authorization"].startswith("vapid t=")
    assert servicio.cabeceras[-1]["Content-Encoding"] == "aes128gcm"

    # Repetir la pasada, o el trabajo de la cola, no vuelve a avisar.
    assert (_repartir(), enviar_pendientes()) == (0, 0)
    assert len(movil.recibidos) == 1

    # Cerrar la sesión da de baja ese dispositivo y no el otro.
    exigir(ana.post("/auth/logout"))
    assert _dispositivos(ana) == 1
    exigir(otra_sesion.delete(PUSH), 204)
    assert _dispositivos(ana) == 0


def abrir_sesion_de_nuevo(sesion: Sesion) -> Sesion:
    """La misma cuenta en otro navegador."""
    from fastapi.testclient import TestClient

    from api.app import app

    cliente = TestClient(app, raise_server_exceptions=True)
    exigir(cliente.post("/api/v1/auth/login", json={"email": sesion.email, "password": PASSWORD}))
    return Sesion(
        client=cliente,
        csrf=str(cliente.cookies["csrf_token"]),
        user_id=sesion.user_id,
        organization_id=sesion.organization_id,
        email=sesion.email,
    )


def test_sin_clave_no_se_ofrece_ni_se_intenta_nada(client, api_db, servicio, monkeypatch):
    ana = abrir_sesion("push-sin-clave@example.com", client)
    navegador = servicio.navegador("sin-clave")
    _activar(ana, navegador)
    _regla(ana, "SAP")
    _llega("EXP-SIN-CLAVE", "Soporte SAP")
    _casar()
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", SecretStr(""))

    assert exigir(ana.get("/me/notification-preferences"))["push_clave_publica"] is None
    assert ana.put(PUSH, json=navegador.suscripcion).status_code == 404
    assert ana.post(f"{PUSH}/prueba").status_code == 409
    assert _repartir() == 0
    assert servicio.cabeceras == []


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/fcm/send/x",
        "https://127.0.0.1/x",
        "https://169.254.169.254/latest/meta-data",
        "https://malo.example.com/x",
        "https://fcm.googleapis.com.malo.example.com/x",
        "https://fcm.googleapis.com@malo.example.com/x",
    ],
)
def test_la_direccion_solo_puede_ser_de_un_servicio_push(client, api_db, servicio, endpoint):
    """La manda el navegador y la API va a llamar ahí (SSRF)."""
    ana = abrir_sesion("push-ssrf@example.com", client)
    suscripcion = {**servicio.navegador("x").suscripcion, "endpoint": endpoint}

    respuesta = ana.put(PUSH, json=suscripcion)

    assert respuesta.status_code == 422, respuesta.text
    assert _dispositivos(ana) == 0


def test_una_clave_de_api_no_es_un_dispositivo(client, auth, servicio):
    navegador = servicio.navegador("maquina")
    respuesta = client.put(f"/api/v1{PUSH}", headers=auth, json=navegador.suscripcion)
    assert respuesta.status_code == 403, respuesta.text


def test_el_dispositivo_que_ya_no_esta_se_borra(client, api_db, servicio):
    ana = abrir_sesion("push-baja@example.com", client)
    navegador = servicio.navegador("baja")
    _activar(ana, navegador)
    navegador.estado = 410

    assert ana.post(f"{PUSH}/prueba").status_code == 409
    assert _dispositivos(ana) == 0


def _sin_dns(*_args: Any, **_kwargs: Any) -> Any:
    raise socket.gaierror("sin respuesta")


@pytest.mark.parametrize("fallo", ["503", "dns"])
def test_con_el_servicio_caido_la_cola_lo_repite(client, api_db, servicio, monkeypatch, fallo):
    """Sin DNS no ha salido nada de aquí: repetirlo no puede avisar dos veces."""
    ana = abrir_sesion("push-caido@example.com", client)
    navegador = servicio.navegador("caido")
    _activar(ana, navegador)
    _regla(ana, "SAP")
    _llega("EXP-CAIDO", "Soporte SAP")
    _casar()
    with monkeypatch.context() as caido:
        if fallo == "503":
            caido.setattr(navegador, "estado", 503)
        else:
            caido.setattr("services.avisos_push.pinned_https_request", pinned_https_request)
            caido.setattr("shared.ssrf.socket.getaddrinfo", _sin_dns)
            caido.setattr("time.sleep", lambda _s: None)
        event_dispatch.dispatch_pending()
        with pytest.raises(RuntimeError, match="1 avisos"):
            enviar_pendientes()

    assert enviar_pendientes() == 1
    assert navegador.recibidos == [
        {
            "titulo": "Licitación nueva de tus alertas",
            "cuerpo": "",
            "ruta": "/detalle?lic=EXP-CAIDO",
        }
    ]


def test_las_alertas_llegan_juntas_y_al_ritmo_de_su_regla(client, api_db, servicio):
    """Diaria, una vez al día; semanal, solo lo que no llega al resumen; inmediata, siempre."""
    ana = abrir_sesion("push-reglas@example.com", client)
    navegador = servicio.navegador("reglas")
    _activar(ana, navegador)
    _regla(ana, "SAP")
    _regla(ana, "Oracle", "weekly")
    _llega("DIARIA-1", "Soporte SAP uno")
    _llega("DIARIA-2", "Soporte SAP dos")
    _llega("SEMANAL-LEJOS", "Licencias Oracle", cierra_en=60)
    _casar()
    assert _repartir() == 1
    (aviso,) = navegador.recibidos
    assert aviso["titulo"] == "2 licitaciones nuevas de tus alertas"
    assert aviso["ruta"] == f"/radar?alertas=1&org={ana.organization_id}"

    # Otra del mismo día no vuelve a sonar; la de una regla inmediata, sí.
    _llega("DIARIA-3", "Soporte SAP tres")
    _casar()
    assert _repartir() == 0
    _regla(ana, "Kubernetes", "immediate")
    _llega("INMEDIATA", "Plataforma Kubernetes")
    _casar()
    assert _repartir() == 1
    assert navegador.recibidos[-1]["ruta"] == "/detalle?lic=INMEDIATA"


def test_lo_semanal_que_cierra_pronto_no_espera(client, api_db, servicio):
    ana = abrir_sesion("push-semanal@example.com", client)
    navegador = servicio.navegador("semanal")
    _activar(ana, navegador)
    _regla(ana, "Oracle", "weekly")
    _llega("SEMANAL-YA", "Licencias Oracle", cierra_en=3)
    _casar()
    assert _repartir() == 1
    assert navegador.recibidos[-1]["ruta"] == "/detalle?lic=SEMANAL-YA"


def test_en_pausa_no_suena_y_lo_leido_tampoco(client, api_db, servicio):
    ana = abrir_sesion("push-pausa@example.com", client)
    navegador = servicio.navegador("pausa")
    _activar(ana, navegador)
    _regla(ana, "SAP")
    hasta = (hoy_peninsular() + timedelta(days=3)).isoformat()
    exigir(ana.put("/me/notification-preferences/entrega", json={"pausa_hasta": hasta}))
    _llega("EN-PAUSA", "Soporte SAP")
    _casar()
    assert _repartir() == 0

    exigir(ana.put("/me/notification-preferences/entrega", json={"pausa_hasta": None}))
    en = {"organization_id": ana.organization_id}
    exigir(ana.post("/notifications/alerts/read", json={"all": True, **en}))
    assert enviar_pendientes() == 0
    assert navegador.recibidos == []


def test_un_plazo_suena_la_ultima_semana_y_en_pausa_le_suena_al_relevo(client, api_db, servicio):
    ana = abrir_sesion("push-plazo@example.com", client, nombre="Ana")
    bea = abrir_sesion("push-relevo@example.com", nombre="Bea")
    oid = crear_equipo(ana, "Consultora Plazos", member=bea)
    de_ana, de_bea = servicio.navegador("plazo"), servicio.navegador("relevo")
    _activar(ana, de_ana)
    _activar(bea, de_bea)

    def vence(tarea: int, dias: int) -> str:
        dia = hoy_peninsular() + timedelta(days=dias)
        licitacion = f"PLAZO-{tarea}"
        _llega(licitacion, "Migración SAP")
        append_domain_event(
            "pursuit.task_due",
            1,
            "pursuit",
            {
                "pursuit_id": 1,
                "licitacion_id": licitacion,
                "task_id": tarea,
                "vence": dia.isoformat(),
                "destinatarios": [ana.user_id],
            },
            organization_id=oid,
        )
        return f"Vence una tarea · {dia:%d/%m}"

    vence(1, 30)
    assert _repartir() == 0
    titulo = vence(2, 3)
    assert _repartir() == 1
    assert [a["titulo"] for a in de_ana.recibidos] == [titulo]

    pausa = {
        "pausa_hasta": (hoy_peninsular() + timedelta(days=3)).isoformat(),
        "relevo_user_id": bea.user_id,
    }
    exigir(ana.put("/me/notification-preferences/entrega", json=pausa))
    titulo = vence(3, 1)
    assert _repartir() == 1
    assert len(de_ana.recibidos) == 1
    assert [a["titulo"] for a in de_bea.recibidos] == [titulo]


@pytest.mark.parametrize(
    ("ahora", "sale"),
    [
        # 23:30 y 2:00 en la península esperan a las 6; a las 10:00 sale ya.
        ("2027-01-11T22:30:00+00:00", "2027-01-12T05:00:00+00:00"),
        ("2027-01-12T01:00:00+00:00", "2027-01-12T05:00:00+00:00"),
        ("2027-01-12T09:00:00+00:00", "2027-01-12T09:00:00+00:00"),
    ],
)
def test_de_noche_espera_a_la_manana(client, api_db, servicio, monkeypatch, ahora, sale):
    ana = abrir_sesion("push-noche@example.com", client)
    _activar(ana, servicio.navegador("noche"))
    _regla(ana, "SAP")
    _llega("DE-NOCHE", "Soporte SAP")
    _casar()
    event_dispatch.dispatch_pending()
    monkeypatch.setattr(event_dispatch, "now_utc", lambda: datetime.fromisoformat(ahora))

    event_dispatch.pedir_envio_push()
    event_dispatch.pedir_envio_push()

    with connect() as c:
        filas = c.execute(
            "SELECT run_after FROM jobs WHERE tipo = %s", (jobs.TIPO_AVISOS_PUSH,)
        ).fetchall()
    assert [f[0].astimezone(UTC).isoformat() for f in filas] == [sale]


@pytest.mark.parametrize("de_dia", [True, False])
def test_si_la_cola_llega_de_noche_lo_deja_para_la_manana(
    client, api_db, servicio, monkeypatch, de_dia
):
    """El trabajo se encoló a tiempo, pero la cola iba con retraso o lo está repitiendo."""
    ana = abrir_sesion("push-tarde@example.com", client)
    navegador = servicio.navegador("tarde")
    _activar(ana, navegador)
    _regla(ana, "SAP")
    _llega("TARDE", "Soporte SAP")
    _casar()
    event_dispatch.dispatch_pending()
    monkeypatch.setattr(pipeline_pasos_impl, "_es_ventana_de_entrega", lambda *_: de_dia)

    trabajo = SimpleNamespace(payload={"turno": "con retraso"})
    assert worker.ejecutar_avisos_push(trabajo)["avisadas"] == int(de_dia)

    assert len(navegador.recibidos) == int(de_dia)
    with connect() as c:
        (encolados,) = c.execute(
            "SELECT count(*) FROM jobs WHERE tipo = %s", (jobs.TIPO_AVISOS_PUSH,)
        ).fetchone()
    assert encolados == int(not de_dia)


_OTRA_CLAVE = "Otra-Clave-2027-Segura"


@pytest.mark.parametrize(
    "cerrar",
    [
        pytest.param(lambda s, _id: s.post("/auth/logout-all"), id="cerrar todas"),
        pytest.param(lambda s, _id: s.delete("/me/sessions"), id="cerrar las demás"),
        pytest.param(lambda s, id_: s.delete(f"/me/sessions/{id_}"), id="cerrar esa"),
        pytest.param(
            lambda s, _id: s.post(
                "/auth/password/change",
                json={"current_password": PASSWORD, "new_password": _OTRA_CLAVE},
            ),
            id="cambiar la contraseña",
        ),
    ],
)
@pytest.mark.parametrize("caducada", [False, True])
def test_cerrar_a_distancia_el_movil_perdido_le_quita_los_avisos(
    client, api_db, servicio, cerrar, caducada
):
    """También si su sesión ya caducó: sigue recibiendo, y por eso sigue en la lista."""
    ana = abrir_sesion("push-perdido@example.com", client)
    movil = abrir_sesion_de_nuevo(ana)
    _activar(movil, servicio.navegador("perdido"))
    if caducada:
        with connect() as c:
            c.execute(
                "UPDATE sessions SET expires_at = '2026-01-01T00:00:00+00:00' WHERE token_hash IN "
                "(SELECT session_hash FROM push_subscriptions WHERE user_id = %s)",
                (ana.user_id,),
            )
        # Al usarla se cierra sola, y ni así pierde los avisos.
        assert movil.get("/me/account").status_code == 401
    perdida = next(s for s in exigir(ana.get("/me/sessions"))["items"] if not s["actual"])
    assert perdida["expires_at"].startswith("2026-01-01") is caducada

    assert cerrar(ana, perdida["id"]).status_code < 300

    assert _dispositivos(ana) == 0


def test_retirar_el_acceso_a_una_cuenta_le_quita_los_avisos(client, api_db, servicio, monkeypatch):
    monkeypatch.setattr("db.access_grants.oauth_email_allowed", lambda _email: False)
    concesion = conceder("email", "push-concedida@cliente.es")
    ana = abrir_sesion("push-concedida@cliente.es", client)
    _activar(ana, servicio.navegador("concedida"))

    revoke_access(concesion["id"])

    assert _dispositivos(ana) == 0


def test_exportar_y_borrar_la_cuenta_se_lleva_los_dispositivos(client, api_db, servicio):
    from services.gdpr import anonymize_user_data, export_account_data
    from shared.identity import user_key_from_email

    ana = abrir_sesion("push-rgpd@example.com", client)
    navegador = servicio.navegador("rgpd", "web.push.apple.com")
    _activar(ana, navegador)

    (fila,) = export_account_data(ana.user_id)["dispositivos_con_avisos"]
    assert fila["servicio"] == urlsplit(navegador.endpoint).hostname
    assert navegador.endpoint not in str(fila)

    anonymize_user_data(user_key_from_email(ana.email, ana.user_id), user_id=ana.user_id)
    assert _dispositivos(ana) == 0


def test_un_navegador_es_de_quien_lo_activo_el_ultimo_y_hay_un_tope(client, api_db, servicio):
    ana = abrir_sesion("push-uno@example.com", client)
    bea = abrir_sesion("push-dos@example.com")
    compartido = servicio.navegador("compartido")
    _activar(ana, compartido)
    _activar(bea, compartido)
    assert (_dispositivos(ana), _dispositivos(bea)) == (0, 1)

    # Sobra el que lleva más sin abrirse, aunque haya otro con la sesión más antigua.
    for numero in range(MAX_DISPOSITIVOS):
        _activar(abrir_sesion_de_nuevo(ana), servicio.navegador(f"n{numero}"))
    with connect() as c:
        c.execute(
            "UPDATE sessions SET last_seen_at = '2999-01-01T00:00:00+00:00' WHERE token_hash = "
            "(SELECT session_hash FROM push_subscriptions WHERE endpoint LIKE '%%/n0')"
        )
    _activar(abrir_sesion_de_nuevo(ana), servicio.navegador("de-mas"))
    with connect() as c:
        quedan = {
            str(fila[0]).rsplit("/", 1)[1]
            for fila in c.execute(
                "SELECT endpoint FROM push_subscriptions WHERE user_id = %s", (ana.user_id,)
            ).fetchall()
        }
    assert quedan == {"de-mas", *(f"n{n}" for n in range(MAX_DISPOSITIVOS) if n != 1)}
