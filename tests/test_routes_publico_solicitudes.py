"""``POST /api/v1/publico/solicitudes-acceso``: el único endpoint anónimo de escritura.

Nunca da un 5xx, no guarda nada sin consentimiento y al bot que cae en el campo trampa le
responde como si todo hubiera ido bien.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx2 import Response

import api.routes.publico_solicitudes as modulo
from db.events import get_events_by_type
from db.solicitudes_acceso import actualizar_estado, contar_pendientes, listar_solicitudes

RUTA = "/api/v1/publico/solicitudes-acceso"
RECIBIDA = "/solicitud-recibida"
BUENO = {"email": "ana@empresa.example", "consentimiento": "si"}


def _enviar(client, campos: dict[str, str], cabeceras: dict[str, str] | None = None) -> Response:
    respuesta = client.post(RUTA, data=campos, headers=cabeceras, follow_redirects=False)
    assert respuesta.status_code == 303
    return respuesta


@pytest.fixture()
def origen_propio(monkeypatch) -> None:
    monkeypatch.setattr(modulo, "_origenes_validos", lambda: {"https://tenderflow.example"})


@pytest.mark.parametrize(
    ("campos", "cabeceras"),
    [
        pytest.param({"empresa": "Empresa", "origen": "landing"}, {}, id="completa"),
        pytest.param({"empresa": "Uno\0", "mensaje": "Hola\0"}, {}, id="caracter_nulo"),
        pytest.param({}, {"Origin": "https://tenderflow.example"}, id="origen_propio"),
        # Una cabecera malformada no es prueba de origen ajeno.
        pytest.param({}, {"Referer": "no-es-una-url"}, id="referer_ilegible"),
    ],
)
def test_un_envio_valido_y_anonimo_se_guarda(client, origen_propio, campos, cabeceras):
    respuesta = _enviar(client, BUENO | campos, cabeceras)
    assert respuesta.headers["location"] == RECIBIDA
    assert contar_pendientes() == 1


@pytest.mark.parametrize(
    ("campos", "cabeceras", "destino"),
    [
        # Destino exacto: el email no vuelve en la URL, que acaba en logs e historial.
        pytest.param(
            {"email": "ana@empresa.example"}, {}, "?estado=consentimiento", id="sin_consentimiento"
        ),
        *(
            pytest.param(BUENO | {"email": email}, {}, "?estado=email", id=f"email:{email}")
            for email in ("", "noesunemail", "sin@arroba", "a@b", "@dominio.example")
        ),
        pytest.param(BUENO, {"Origin": "https://evil.example"}, "?estado=error", id="origen_ajeno"),
        # Un error le diría al bot qué campo evitar la próxima vez.
        pytest.param(BUENO | {"website": "http://spam"}, {}, "", id="campo_trampa"),
    ],
)
def test_lo_que_no_vale_no_se_guarda(client, origen_propio, campos, cabeceras, destino):
    assert _enviar(client, campos, cabeceras).headers["location"] == f"{RECIBIDA}{destino}"
    assert contar_pendientes() == 0


def test_json_no_es_un_formulario(client):
    respuesta = client.post(RUTA, json=BUENO, follow_redirects=False)
    assert respuesta.status_code == 303
    assert respuesta.headers["location"] == f"{RECIBIDA}?estado=error"
    assert contar_pendientes() == 0


def test_cuerpo_basura_no_da_5xx(client):
    tipo = {"Content-Type": "application/x-www-form-urlencoded"}
    r = client.post(RUTA, content=b"\xff\xfe%%%=&&&", headers=tipo, follow_redirects=False)
    assert r.status_code < 500


def test_reenviar_actualiza_la_pendiente_en_vez_de_duplicarla(client):
    """La segunda vez es la misma petición mejor contada, no otra distinta."""
    _enviar(client, BUENO)
    segunda = _enviar(client, BUENO | {"empresa": "Acme", "mensaje": "Con detalle"})

    assert segunda.headers["location"] == RECIBIDA
    (fila,) = listar_solicitudes(limit=100)
    assert (fila["empresa"], fila["mensaje"]) == ("Acme", "Con detalle")


def test_tras_descartarla_se_puede_volver_a_pedir_acceso(client):
    """El índice único es parcial: solo una pendiente por email."""
    _enviar(client, BUENO)
    actualizar_estado(listar_solicitudes(limit=1)[0]["id"], "descartada")
    assert contar_pendientes() == 0

    _enviar(client, BUENO)

    assert contar_pendientes() == 1


def test_una_solicitud_nueva_avisa_al_operador_sin_datos_personales(client, monkeypatch):
    """El aviso sale del sistema por un webhook: la dirección se lee en el panel."""
    pedidas: list[str] = []
    monkeypatch.setattr(modulo, "solicitar_despacho_de_eventos", pedidas.append)

    _enviar(client, BUENO | {"empresa": "Acme", "mensaje": "secreto"})

    (evento,) = get_events_by_type("solicitud_acceso.creada", limit=5000)
    payload: dict[str, Any] = evento["payload"]
    assert (payload["empresa"], payload["pendientes"]) == ("Acme", 1)
    assert BUENO["email"] not in str(payload)
    assert "secreto" not in str(payload)
    assert pedidas == ["solicitud_acceso.creada"]


def _revienta(*_a: object, **_k: object) -> None:
    raise RuntimeError("caída")


def test_la_cola_de_trabajo_caida_no_rompe_el_formulario(client, monkeypatch):
    """El evento ya está en el outbox y sale en el cierre."""
    monkeypatch.setattr("services.jobs.enqueue", _revienta)
    assert _enviar(client, BUENO).headers["location"] == RECIBIDA
    assert contar_pendientes() == 1


def test_un_fallo_de_base_de_datos_no_asoma_como_5xx(client, monkeypatch):
    monkeypatch.setattr(modulo, "crear_solicitud", _revienta)
    assert _enviar(client, BUENO).headers["location"] == f"{RECIBIDA}?estado=error"


def test_campos_largos_se_recortan_sin_romper(client):
    _enviar(client, BUENO | {"empresa": "x" * 5000})
    assert listar_solicitudes(limit=1)[0]["empresa"] == "x" * 200


def test_sin_origenes_configurados_no_se_bloquea_a_nadie(client, monkeypatch):
    """Rechazar por defecto convertiría un olvido de configuración en un embudo roto."""
    monkeypatch.setattr(modulo, "_origenes_validos", set)
    _enviar(client, BUENO, {"Origin": "https://cualquiera.example"})
    assert contar_pendientes() == 1


def test_los_origenes_salen_de_la_configuracion(monkeypatch):
    """Sin barras finales, y en dev añade localhost."""
    monkeypatch.setattr(
        modulo.settings, "CORS_ALLOWED_ORIGINS", "https://uno.example/, https://dos.example"
    )
    monkeypatch.setattr(modulo.settings, "ENV", "prod")
    assert modulo._origenes_validos() == {"https://uno.example", "https://dos.example"}

    monkeypatch.setattr(modulo.settings, "ENV", "dev")
    assert "http://localhost:3000" in modulo._origenes_validos()
