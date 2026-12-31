"""La concesión automática contra Postgres: concede, deja en la cola y no se pasa.

Se sustituyen el DNS (``_motivo_para_no_conceder`` se prueba en
``tests/test_unit_concesion_automatica.py``) y el envío del correo.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from threading import Thread
from typing import Any
from unittest.mock import patch

import pytest

from config.settings import settings
from db import access_grants
from db.access_grants import (
    conceder_invitado_por_regla,
    grant_access,
    grant_access_request,
    is_access_granted,
    list_access_grants,
    revoke_access,
)
from db.database import connect, connect_read
from db.repositories.organizations import OrganizationRepository
from db.solicitudes_acceso import actualizar_estado, crear_solicitud, obtener_solicitud
from db.users import deactivate_user
from scheduler.worker import Worker
from services.concesion_automatica import (
    REGLA,
    REGLA_INVITACION,
    DominioSinComprobar,
    revisar_invitacion,
    revisar_solicitud,
)
from services.jobs import TIPO_SOLICITUD_ACCESO, enqueue
from services.rate_limiting import DbRateLimiter
from tests.concesiones import conceder
from tests.escenarios import abrir_sesion
from tests.recorridos import crear_equipo, exigir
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
    admin = crear_usuario("operadora@outvey.example")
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


def _jobs(tipo: str = "solicitud_acceso") -> list[str]:
    with connect_read() as c:
        filas = c.execute("SELECT payload_json FROM jobs WHERE tipo = %s ORDER BY id", (tipo,))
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


# ── Desde la invitación de un equipo ────────────────────────────────────────

_REPO = OrganizationRepository()


@pytest.fixture()
def equipo(avisos) -> int:
    return _equipo("duena@cliente.es")


def _equipo(duena: str) -> int:
    return int(_REPO.create_organization("Equipo", crear_usuario(duena))["id"])


def _invitar(equipo: int, email: str, *, dias: int = 7) -> int:
    fila = _REPO.create_invitation(
        equipo,
        email,
        "member",
        token_hash=f"digest-{equipo}-{email}",
        invited_by_user_id=_duena_de(equipo),
        expires_at=datetime.now(UTC) + timedelta(days=dias),
    )
    return int(fila["id"])


def _duena_de(equipo: int) -> int:
    [duena] = [m for m in _REPO.list_members(equipo) if m["role"] == "owner"]
    return int(duena["user_id"])


def _al_invitar(equipo: int, email: str) -> str:
    return revisar_invitacion(_invitar(equipo, email), equipo, ultimo_intento=False)


def test_al_invitado_se_le_concede_la_direccion_y_nunca_el_dominio(equipo, avisos):
    assert _al_invitar(equipo, "Ana@Cliente.es") == "concedida"

    [grant] = list_access_grants()
    assert (grant["kind"], grant["value"]) == ("email", "ana@cliente.es")
    assert (grant["granted_by"], grant["granted_by_rule"]) == (None, REGLA_INVITACION)
    assert not is_access_granted("otra@cliente.es")
    assert _rastro() == [("access_grant.granted", REGLA_INVITACION)]
    # Ya le llega la invitación: ni otro correo ni aviso al operador.
    assert avisos.persona == [] and avisos.operador == []

    # Reenviarla no concede ni audita otra vez.
    assert _al_invitar(equipo, "ana@cliente.es") == "ya_entraba"
    assert len(_rastro()) == 1


@pytest.mark.parametrize("motivo", ["correo_publico", "dominio_sin_correo", "direccion_no_valida"])
def test_el_invitado_que_no_pasa_la_regla_espera_en_ops(equipo, monkeypatch, motivo):
    from services.access_grants import invitados_sin_entrar

    monkeypatch.setattr(_MOD + "_motivo_para_no_conceder", lambda _email: motivo)
    assert _al_invitar(equipo, "ana@cliente.es") == motivo
    assert list_access_grants() == []
    assert [i["email"] for i in invitados_sin_entrar()] == ["ana@cliente.es"]


@pytest.mark.parametrize(
    "email", ["revocada+otra@cliente.es", "descartada@cliente.es", "baja@cliente.es", "a@otra.es"]
)
def test_invitar_no_deshace_lo_que_decidio_una_persona(equipo, decisiones_en_contra, email):
    assert _al_invitar(equipo, email) == "decision_previa"
    assert not is_access_granted(email)


def test_una_invitacion_que_ya_no_vale_no_concede_nada(equipo):
    retirada = _invitar(equipo, "retirada@cliente.es")
    assert _REPO.revoke_invitation(equipo, retirada, _duena_de(equipo))
    usada = _invitar(equipo, "usada@cliente.es")
    _REPO.accept_invitation_by_id(usada, _duena_de(equipo))
    caducada = _invitar(equipo, "caducada@cliente.es", dias=-1)

    for invitacion in (retirada, usada, caducada, 999_999):
        assert revisar_invitacion(invitacion, equipo, ultimo_intento=False) == "no_pendiente"
    assert list_access_grants() == []


def test_si_el_dns_no_contesta_se_reintenta_y_al_final_espera_en_ops(equipo, monkeypatch):
    def _sin_dns(_email: str) -> str | None:
        raise DominioSinComprobar

    monkeypatch.setattr(_MOD + "_motivo_para_no_conceder", _sin_dns)
    invitacion = _invitar(equipo, "ana@cliente.es")

    with pytest.raises(DominioSinComprobar):
        revisar_invitacion(invitacion, equipo, ultimo_intento=False)
    # Agotados los intentos no es una avería de la cola: es alguien por decidir.
    assert revisar_invitacion(invitacion, equipo, ultimo_intento=True) == "sin_comprobar"
    assert list_access_grants() == []


def test_los_topes_de_invitar_van_por_dominio_y_por_equipo(equipo, monkeypatch):
    monkeypatch.setattr(settings, "ACCESO_AUTO_INVITACION_MAX_POR_DOMINIO", 2)
    monkeypatch.setattr(settings, "ACCESO_AUTO_INVITACION_MAX_POR_ORGANIZACION", 3)
    otro = _equipo("jefa@otra-empresa.es")

    assert [_al_invitar(equipo, f"{n}@cliente.es") for n in range(3)] == ["concedida"] * 2 + [
        "tope"
    ]
    assert _al_invitar(equipo, "ana@socio.es") == "concedida"
    assert _al_invitar(equipo, "ana@tercera.es") == "tope"
    # Un equipo gasta el suyo con lo que consiguió él: que coincidan en a quién
    # invitan no le quita nada al otro. El del dominio es de todos.
    for ya_dentro in ("0@cliente.es", "1@cliente.es", "ana@socio.es"):
        assert _al_invitar(otro, ya_dentro) == "ya_entraba"
    assert _al_invitar(otro, "ana@tercera.es") == "concedida"
    assert _al_invitar(otro, "3@cliente.es") == "tope"

    with connect() as c:
        c.execute("UPDATE access_grants SET created_at = NOW() - INTERVAL '25 hours'")
        c.execute(
            "UPDATE audit_log SET created_at = %s",
            ((datetime.now(UTC) - timedelta(hours=25)).isoformat(),),
        )
    assert _al_invitar(equipo, "3@cliente.es") == "concedida"


@pytest.mark.parametrize("borra_la_primera", [False, True])
def test_crear_otro_equipo_no_devuelve_el_tope_del_dia(equipo, monkeypatch, borra_la_primera):
    monkeypatch.setattr(settings, "ACCESO_AUTO_INVITACION_MAX_POR_ORGANIZACION", 2)
    duena = _duena_de(equipo)
    assert _al_invitar(equipo, "ana@cliente.es") == "concedida"
    assert _al_invitar(equipo, "ana@socio.es") == "concedida"
    if borra_la_primera:
        assert _REPO.borrar(equipo)

    otro_suyo = int(_REPO.create_organization("Otro", duena)["id"])
    assert _al_invitar(otro_suyo, "eva@tercera.es") == "tope"
    # Y otra persona sigue teniendo los suyos.
    assert _al_invitar(_equipo("jefa@otra-empresa.es"), "eva@tercera.es") == "concedida"


def test_el_total_para_una_cadena_de_equipos(equipo, monkeypatch):
    monkeypatch.setattr(settings, "ACCESO_AUTO_INVITACION_MAX_DIARIAS", 1)
    assert _al_invitar(equipo, "ana@cliente.es") == "concedida"
    assert _al_invitar(_equipo("jefa@otra-empresa.es"), "eva@socio.es") == "tope"


def test_invitar_y_pedir_acceso_no_se_gastan_los_topes(equipo, monkeypatch):
    for ajuste in ("ACCESO_AUTO_MAX_DIARIAS", "ACCESO_AUTO_INVITACION_MAX_DIARIAS"):
        monkeypatch.setattr(settings, ajuste, 1)

    assert _al_invitar(equipo, "ana@cliente.es") == "concedida"
    assert _revisar("eva@cliente.es")[1] == "concedida"
    assert _al_invitar(equipo, "luz@cliente.es") == "tope"
    assert _revisar("sol@cliente.es")[1] == "tope"


def test_la_solicitud_que_esperaba_queda_atendida_al_invitar(equipo, avisos):
    solicitud_id = _solicitud("ana@cliente.es")
    assert _al_invitar(equipo, "ana@cliente.es") == "concedida"
    assert _estado(solicitud_id) == "atendida"
    # Su job, que venía detrás, no le escribe un segundo correo.
    assert revisar_solicitud(solicitud_id, ultimo_intento=False) == "no_pendiente"
    assert avisos.persona == []


def test_dos_equipos_que_invitan_a_la_vez_dejan_una_sola_concesion(equipo):
    """Los dos jobs vieron que no entraba; el segundo lo encuentra ya concedido."""
    topes = {"max_diarias": 9, "max_por_organizacion": 9, "max_por_dominio": 9}
    otro = _equipo("jefa@otra-empresa.es")
    invitaciones = [_invitar(e, "ana@cliente.es") for e in (equipo, otro)]

    resultados = [
        conceder_invitado_por_regla(i, regla=REGLA_INVITACION, **topes) for i in invitaciones
    ]

    assert resultados == ["concedida", "ya_entraba"]
    assert len(_rastro()) == 1


def test_si_mientras_tanto_se_concede_su_dominio_no_se_le_da_otra(equipo):
    """Si no, al revocar el dominio la persona seguiría entrando por la suya."""
    topes = {"max_diarias": 9, "max_por_organizacion": 9, "max_por_dominio": 9}
    invitacion = _invitar(equipo, "Ana@Cliente.es")
    grant_access("domain", "cliente.es", granted_by=_duena_de(equipo))

    resultado = conceder_invitado_por_regla(invitacion, regla=REGLA_INVITACION, **topes)

    assert resultado == "ya_entraba"
    assert [g["kind"] for g in list_access_grants()] == ["domain"]


def _trabajo_de_invitar(equipo: int, email: str) -> tuple[Thread, list[str]]:
    invitacion = _invitar(equipo, email)
    resultado: list[str] = []

    def _revisar_en_su_hilo() -> None:
        resultado.append(revisar_invitacion(invitacion, equipo, ultimo_intento=False))

    return Thread(target=_revisar_en_su_hilo), resultado


def test_descartar_la_solicitud_a_la_vez_que_corre_la_regla_gana_la_persona(equipo):
    solicitud_id = _solicitud("ana@cliente.es")
    trabajo, resultado = _trabajo_de_invitar(equipo, "ana@cliente.es")

    with connect() as c:
        c.execute(
            "UPDATE solicitudes_acceso SET estado = 'descartada' WHERE id = %s", (solicitud_id,)
        )
        trabajo.start()
        trabajo.join(timeout=1)
        assert trabajo.is_alive(), "el trabajo no ha esperado al descarte"
    trabajo.join(timeout=20)

    assert resultado == ["decision_previa"]
    assert not is_access_granted("ana@cliente.es")


@pytest.mark.parametrize("con_solicitud", [False, True])
def test_lo_que_concede_una_persona_no_se_lo_apropia_la_regla(equipo, monkeypatch, con_solicitud):
    """La operadora le da acceso justo cuando corre el trabajo de su invitación."""
    solicitud_id = _solicitud("ana@cliente.es") if con_solicitud else None
    trabajo, resultado = _trabajo_de_invitar(equipo, "ana@cliente.es")
    conceder_de_verdad = access_grants._conceder

    def _a_la_vez(*args: Any, **kwargs: Any) -> Any:
        if "granted_by" in kwargs:
            trabajo.start()
            trabajo.join(timeout=1)
            assert trabajo.is_alive(), "el trabajo no ha esperado a la operadora"
        return conceder_de_verdad(*args, **kwargs)

    monkeypatch.setattr(access_grants, "_conceder", _a_la_vez)
    operadora = _duena_de(equipo)
    if solicitud_id is not None:
        grant_access_request(solicitud_id, "email", granted_by=operadora)
    else:
        grant_access("email", "ana@cliente.es", granted_by=operadora)
    trabajo.join(timeout=20)

    assert resultado == ["ya_entraba"]
    [grant] = list_access_grants()
    assert (grant["granted_by"], grant["granted_by_rule"]) == (operadora, None)


@pytest.fixture()
def desde_equipo(client, avisos, monkeypatch, kdf_barato):
    """La dueña de un equipo con sesión, la cola en marcha y el equipo."""
    monkeypatch.setattr("services.organizations.jobs_consumidor_en_api", lambda _env: True)
    monkeypatch.setattr("services.organizations._send_invitation_email", lambda *_a: True)
    conceder("email", "duena@cliente.es")
    duena = abrir_sesion("duena@cliente.es", client)
    return duena, crear_equipo(duena, "Cliente SL")


def test_a_quien_invita_no_se_le_nota_si_se_concedio(desde_equipo, monkeypatch):
    """Ni al invitar, ni en la lista de pendientes, ni preguntando por el trabajo encolado."""
    duena, equipo = desde_equipo
    monkeypatch.setattr(
        _MOD + "_motivo_para_no_conceder",
        lambda email: "correo_publico" if email.endswith("gmail.com") else None,
    )
    conceder("domain", "yaentra.es")
    correos = ("ana@cliente.es", "ana@gmail.com", "ana@yaentra.es")

    def _sin_lo_propio(invitacion: dict[str, Any]) -> dict[str, Any]:
        propio = {"id", "email", "created_at", "expires_at"}
        return {k: v for k, v in invitacion.items() if k not in propio}

    respuestas = [
        exigir(
            duena.post(f"/organizations/{equipo}/members", json={"email": c, "role": "member"}), 201
        )
        for c in correos
    ]
    assert Worker().procesar_tanda(maximo=10, worker_id="test") == 3
    assert [is_access_granted(c) for c in correos] == [True, False, True]

    pendientes = exigir(duena.get(f"/organizations/{equipo}/invitations"))
    for iguales in (respuestas, pendientes):
        assert len(iguales) == 3
        assert all(_sin_lo_propio(i) == _sin_lo_propio(iguales[0]) for i in iguales)
    with connect_read() as c:
        jobs = c.execute(
            "SELECT id, organization_id FROM jobs WHERE tipo = 'acceso_invitado'"
        ).fetchall()
    assert [j[1] for j in jobs] == [None] * 3
    for job_id, _ in jobs:
        en_su_equipo = {"organization_id": equipo}
        assert duena.get(f"/jobs/{job_id}", params=en_su_equipo).status_code == 404
    assert "@" not in "".join(_jobs("acceso_invitado"))


def test_reenviar_la_invitacion_lo_vuelve_a_intentar(desde_equipo, monkeypatch):
    """Lo que ayer paró el tope sale hoy al reenviar, sin pasar por Ops."""
    duena, equipo = desde_equipo
    monkeypatch.setattr(settings, "ACCESO_AUTO_INVITACION_MAX_DIARIAS", 0)
    ana = {"email": "ana@cliente.es", "role": "member"}
    invitacion = exigir(duena.post(f"/organizations/{equipo}/members", json=ana), 201)
    Worker().procesar_tanda(maximo=10, worker_id="test")
    assert not is_access_granted("ana@cliente.es")

    monkeypatch.setattr(settings, "ACCESO_AUTO_INVITACION_MAX_DIARIAS", 9)
    exigir(duena.post(f"/organizations/{equipo}/invitations/{invitacion['id']}/resend"))
    Worker().procesar_tanda(maximo=10, worker_id="test")
    assert is_access_granted("ana@cliente.es")


@pytest.mark.parametrize("caso", ["apagada", "sin consumidor", "cola caída"])
def test_si_nadie_va_a_darle_acceso_se_le_invita_igual(desde_equipo, monkeypatch, caso):
    duena, equipo = desde_equipo
    ruta = "services.organizations."
    monkeypatch.setattr(settings, "ACCESO_AUTO_INVITACION", caso != "apagada")
    monkeypatch.setattr(ruta + "jobs_consumidor_en_api", lambda _env: caso != "sin consumidor")
    if caso == "cola caída":
        monkeypatch.setattr(ruta + "enqueue", lambda *_a, **_k: 1 / 0)

    ana = {"email": "ana@cliente.es", "role": "member"}
    invitacion = exigir(duena.post(f"/organizations/{equipo}/members", json=ana), 201)

    assert invitacion["email_sent"] is True
    assert _jobs("acceso_invitado") == []
