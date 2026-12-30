"""La concesión automática contra Postgres: concede, deja en la cola y no se pasa.

Se sustituyen el DNS (``_motivo_para_no_conceder`` se prueba en
``tests/test_unit_concesion_automatica.py``) y el envío del correo.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from config.settings import settings
from db.access_grants import (
    grant_access_request,
    is_access_granted,
    list_access_grants,
    revoke_access,
)
from db.database import connect, connect_read
from db.solicitudes_acceso import actualizar_estado, crear_solicitud, obtener_solicitud
from db.users import deactivate_user
from scheduler.worker import Worker
from services.concesion_automatica import REGLA, DominioSinComprobar, revisar_solicitud
from services.jobs import TIPO_SOLICITUD_ACCESO, enqueue
from services.rate_limiting import DbRateLimiter
from tests.concesiones import conceder
from tests.usuarios import crear_usuario

_MOD = "services.concesion_automatica."


class _Avisos:
    def __init__(self) -> None:
        self.persona: list[str] = []
        self.operador: list[str] = []
        self.sale = True

    def a_la_persona(self, *, email: str, empresa: str | None = None) -> bool:
        self.persona.append(email)
        return self.sale

    def al_operador(self, **datos: Any) -> bool:
        self.operador.append(str(datos["motivo"]))
        return True


@pytest.fixture()
def avisos(api_db, monkeypatch):
    registro = _Avisos()
    monkeypatch.setattr(_MOD + "notificar_acceso_concedido", registro.a_la_persona)
    monkeypatch.setattr(_MOD + "avisar_operador_de_solicitud", registro.al_operador)
    monkeypatch.setattr(_MOD + "_motivo_para_no_conceder", lambda _email: None)
    # La mitad estática de la allowlist: en producción no deja entrar a nadie.
    monkeypatch.setattr("services.access_grants.oauth_email_allowed", lambda _email: False)
    return registro


def _solicitud(email: str) -> int:
    return crear_solicitud(email=email, empresa="Cliente SL", mensaje=None, origen="landing")


def _revisar(email: str) -> tuple[int, str]:
    solicitud_id = _solicitud(email)
    return solicitud_id, revisar_solicitud(solicitud_id, ultimo_intento=False)


def _estado(solicitud_id: int) -> str:
    fila = obtener_solicitud(solicitud_id)
    assert fila is not None
    return str(fila["estado"])


def _rastro() -> list[tuple[str, str]]:
    with connect_read() as c:
        return c.execute(
            "SELECT action, user_key FROM audit_log WHERE action IN "
            "('access_grant.granted', 'solicitud_acceso.estado') ORDER BY id"
        ).fetchall()


def test_concede_la_direccion_y_nunca_el_dominio(avisos):
    solicitud_id, resultado = _revisar("Ana@Cliente.es")

    assert resultado == "concedida"
    [grant] = list_access_grants()
    assert (grant["kind"], grant["value"]) == ("email", "ana@cliente.es")
    assert (grant["granted_by"], grant["granted_by_rule"]) == (None, REGLA)
    assert is_access_granted("ana@cliente.es")
    assert not is_access_granted("otra@cliente.es")
    assert _estado(solicitud_id) == "atendida"
    assert _rastro() == [("solicitud_acceso.estado", REGLA), ("access_grant.granted", REGLA)]
    assert avisos.persona == ["ana@cliente.es"] and avisos.operador == []


def test_repetir_el_job_no_concede_ni_escribe_dos_veces(avisos):
    solicitud_id, _ = _revisar("ana@cliente.es")
    assert revisar_solicitud(solicitud_id, ultimo_intento=False) == "no_pendiente"
    assert len(avisos.persona) == 1 and len(_rastro()) == 2


@pytest.mark.parametrize("motivo", ["correo_publico", "dominio_sin_correo", "direccion_no_valida"])
def test_lo_que_la_regla_no_concede_espera_con_aviso(avisos, monkeypatch, motivo):
    monkeypatch.setattr(_MOD + "_motivo_para_no_conceder", lambda _email: motivo)
    solicitud_id, resultado = _revisar("ana@cliente.es")

    assert resultado == motivo
    assert _estado(solicitud_id) == "pendiente"
    assert list_access_grants() == [] and avisos.persona == []
    assert len(avisos.operador) == 1


def test_si_el_dns_falla_reintenta_y_en_el_ultimo_intento_avisa(avisos, monkeypatch):
    def _sin_dns(_email: str) -> None:
        raise DominioSinComprobar("sin respuesta")

    monkeypatch.setattr(_MOD + "_motivo_para_no_conceder", _sin_dns)
    solicitud_id = _solicitud("ana@cliente.es")

    with pytest.raises(DominioSinComprobar):
        revisar_solicitud(solicitud_id, ultimo_intento=False)
    assert avisos.operador == []
    assert revisar_solicitud(solicitud_id, ultimo_intento=True) == "sin_comprobar"

    assert _estado(solicitud_id) == "pendiente"
    assert list_access_grants() == []
    assert len(avisos.operador) == 1


@pytest.fixture()
def decisiones_en_contra(avisos):
    revoke_access(conceder("email", "revocada@cliente.es")["id"])
    revoke_access(conceder("email", "alias+viejo@cliente.es")["id"])
    revoke_access(conceder("domain", "otra.es")["id"])
    actualizar_estado(_solicitud("Descartada@cliente.es"), "descartada")
    deactivate_user(crear_usuario("Baja@cliente.es"))


@pytest.mark.parametrize(
    "email",
    [
        "revocada@cliente.es",
        "descartada@cliente.es",
        "baja@cliente.es",
        "a@otra.es",
        # `ana+x@` llega al buzón de `ana@`: la etiqueta no esquiva la decisión.
        "revocada+otra@cliente.es",
        "alias@cliente.es",
        "alias+nuevo@cliente.es",
        "descartada+otra@cliente.es",
        "baja+otra@cliente.es",
    ],
)
def test_no_deshace_lo_que_decidio_una_persona(avisos, decisiones_en_contra, email):
    solicitud_id, resultado = _revisar(email)
    assert resultado == "decision_previa"
    assert _estado(solicitud_id) == "pendiente"
    assert not is_access_granted(email)
    assert avisos.persona == []


def test_la_decision_sobre_una_persona_no_alcanza_a_otra(decisiones_en_contra):
    assert _revisar("revocadax@cliente.es")[1] == "concedida"
    assert _revisar("eva+licitaciones@cliente.es")[1] == "concedida"


def test_si_el_proceso_muere_al_escribir_el_reintento_avisa_a_la_persona(avisos, monkeypatch):
    """La concesión ya está confirmada cuando sale el correo: un corte entre medias
    no puede dejar un acceso del que nadie se entera."""

    class _Corte(BaseException):
        pass

    def _muere(**_datos: Any) -> bool:
        raise _Corte

    # Con el tope de verdad: el intento cortado ya lo dejó gastado.
    monkeypatch.setattr(_MOD + "get_rate_limiter", DbRateLimiter)
    monkeypatch.setattr(_MOD + "notificar_acceso_concedido", _muere)
    solicitud_id = _solicitud("ana@cliente.es")
    with pytest.raises(_Corte):
        revisar_solicitud(solicitud_id, ultimo_intento=False)
    assert _estado(solicitud_id) == "atendida"

    monkeypatch.setattr(_MOD + "notificar_acceso_concedido", avisos.a_la_persona)
    resultado = revisar_solicitud(solicitud_id, ultimo_intento=False, reintento=True)

    assert resultado == "concedida"
    assert avisos.persona == ["ana@cliente.es"] and avisos.operador == []
    assert len(_rastro()) == 2, "no se concede ni se audita dos veces"


def test_el_reintento_no_escribe_si_mientras_la_atendio_una_persona(avisos):
    """Conceder a mano ya escribe; el job que vuelve no manda otro correo."""
    solicitud_id = _solicitud("ana@cliente.es")
    assert grant_access_request(solicitud_id, "email", granted_by=None) is not None

    assert revisar_solicitud(solicitud_id, ultimo_intento=False, reintento=True) == "no_pendiente"
    assert avisos.persona == []


def test_quien_ya_entra_por_su_dominio_se_atiende_sin_otra_concesion(avisos, monkeypatch):
    monkeypatch.setattr(
        _MOD + "_motivo_para_no_conceder",
        lambda _email: pytest.fail("no hace falta mirar el dominio"),
    )
    # La suite apaga el limiter; aquí evita que se le llene el buzón.
    monkeypatch.setattr(_MOD + "get_rate_limiter", DbRateLimiter)
    conceder("domain", "cliente.es")

    for _ in range(3):
        solicitud_id, resultado = _revisar("ana@cliente.es")
        assert resultado == "ya_entraba"
        assert _estado(solicitud_id) == "atendida"

    assert [g["kind"] for g in list_access_grants()] == ["domain"]
    assert avisos.persona == ["ana@cliente.es"] and avisos.operador == []


def test_los_topes_diarios_dejan_el_resto_en_la_cola(avisos, monkeypatch):
    monkeypatch.setattr(settings, "ACCESO_AUTO_MAX_POR_DOMINIO", 2)
    monkeypatch.setattr(settings, "ACCESO_AUTO_MAX_DIARIAS", 3)
    # Las de una persona no gastan el cupo de la regla.
    conceder("email", "a-mano@cliente.es")

    assert [_revisar(f"{n}@cliente.es")[1] for n in range(3)] == ["concedida"] * 2 + ["tope"]
    assert _revisar("ana@otra.es")[1] == "concedida"
    assert _revisar("ana@tercera.es")[1] == "tope"
    assert len(avisos.operador) == 2

    with connect() as c:
        c.execute("UPDATE access_grants SET created_at = NOW() - INTERVAL '25 hours'")
    assert _revisar("ana@tercera.es")[1] == "concedida"


def test_si_el_correo_no_sale_se_entera_el_operador(avisos):
    avisos.sale = False
    assert _revisar("ana@cliente.es")[1] == "concedida"
    assert "no se pudo escribir" in avisos.operador[0]


def test_conceder_a_mano_despues_deja_la_concesion_a_nombre_de_la_persona(avisos):
    admin = crear_usuario("operadora@tenderflow.example")
    _revisar("ana@cliente.es")

    concedida = grant_access_request(_solicitud("ana@cliente.es"), "email", granted_by=admin)

    assert concedida is not None
    assert concedida["grant"]["granted_by"] == admin
    assert concedida["grant"]["granted_by_rule"] is None


# ── Desde el formulario ─────────────────────────────────────────────────────


def _enviar(client: Any, email: str) -> Any:
    return client.post(
        "/api/v1/publico/solicitudes-acceso",
        data={"email": email, "consentimiento": "1"},
        follow_redirects=False,
    )


def _jobs() -> list[str]:
    with connect_read() as c:
        filas = c.execute("SELECT payload_json FROM jobs WHERE tipo = 'solicitud_acceso'")
        return [str(f[0]) for f in filas.fetchall()]


def test_el_formulario_encola_y_responde_igual_se_conceda_o_no(client, monkeypatch):
    """La petición anónima no decide nada: ni la respuesta ni su tiempo lo dicen."""
    monkeypatch.setattr("api.routes.publico_solicitudes.jobs_consumidor_en_api", lambda _env: True)
    conceder("domain", "cliente.es")

    with (
        patch(_MOD + "revisar_solicitud") as revisar,
        patch("api.routes.publico_solicitudes.avisar_operador_de_solicitud") as aviso,
    ):
        ya_entra, publico = _enviar(client, "ana@cliente.es"), _enviar(client, "ana@gmail.com")

    assert ya_entra.status_code == publico.status_code == 303
    assert ya_entra.headers["location"] == publico.headers["location"]
    revisar.assert_not_called()
    aviso.assert_not_called()  # avisa la revisión, y solo de lo que no concede
    assert len(_jobs()) == 2
    assert "@" not in "".join(_jobs()), "el payload lleva el id, no la dirección"


@pytest.mark.parametrize("caso", ["apagada", "sin consumidor", "cola caída"])
def test_si_nadie_va_a_revisarla_se_avisa_como_siempre(client, monkeypatch, caso):
    ruta = "api.routes.publico_solicitudes."
    monkeypatch.setattr(settings, "ACCESO_AUTO_CONCEDER", caso != "apagada")
    monkeypatch.setattr(ruta + "jobs_consumidor_en_api", lambda _env: caso != "sin consumidor")
    if caso == "cola caída":
        monkeypatch.setattr(ruta + "enqueue", lambda *_a, **_k: 1 / 0)

    with patch(ruta + "avisar_operador_de_solicitud") as aviso:
        assert _enviar(client, "ana@cliente.es").status_code == 303

    aviso.assert_called_once()
    assert _jobs() == []


def test_el_worker_ejecuta_la_revision_de_un_job_encolado(avisos):
    solicitud_id = _solicitud("ana@cliente.es")
    job_id = enqueue(TIPO_SOLICITUD_ACCESO, {"solicitud_id": solicitud_id})
    assert enqueue(TIPO_SOLICITUD_ACCESO, {"solicitud_id": solicitud_id}) == job_id

    assert Worker().procesar_tanda(maximo=1, worker_id="test") == 1

    assert _estado(solicitud_id) == "atendida"
    assert is_access_granted("ana@cliente.es")
