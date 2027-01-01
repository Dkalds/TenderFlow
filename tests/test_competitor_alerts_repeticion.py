"""El correo de competidores: qué avisa, a quién, y que no repite ni pierde nada entre pasadas."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from db.database import connect
from db.email_supresion import registrar_incidencia
from db.events import get_events, pending_events
from db.repositories import notification_preferences as prefs
from db.repositories import notification_settings
from db.repositories.cuentas import CuentasRepository
from db.repositories.notification_settings import Entrega
from db.repositories.organizations import OrganizationRepository
from db.watchlist_empresas import (
    WatchlistEmpresaEntry,
    add_entry,
    list_all,
    update_last_notified,
)
from observability.mailer import ResultadoEnvio
from scheduler.competitor_alerts import check_and_notify
from scheduler.jobs.event_dispatch import _sale_al_equipo, dispatch_pending
from shared.dates import hoy_peninsular
from shared.events import CATALOGO
from tests.test_competitive import empresa_de, insert_contract, resolve
from tests.usuarios import (
    crear_miembro,
    crear_organizacion,
    crear_usuario,
    crear_usuario_con_organizacion,
)

_RIVAL = {"empresa": "Rival SL", "nif": "B99999997"}
_ORGANO = "Ayuntamiento de Prueba"


class _Buzon:
    """El transporte de correo: apunta lo que sale y puede estar caído."""

    def __init__(self) -> None:
        self.mensajes: list = []
        self.caido = False

    def enviar(self, mensaje):
        if self.caido:
            return ResultadoEnvio(ok=False, motivo="network", error="caído")
        self.mensajes.append(mensaje)
        return ResultadoEnvio(ok=True)


@pytest.fixture()
def buzon(monkeypatch: pytest.MonkeyPatch) -> _Buzon:
    b = _Buzon()
    monkeypatch.setattr("observability.mailer.enviar", b.enviar)
    return b


def _dia(dias: int) -> str:
    return (datetime.now(UTC) + timedelta(days=dias)).date().isoformat()


def _contrato(db, lic_id: str, *, vence_en: int = 400, **campos) -> int:
    """Un contrato del rival ya enlazado: recién adjudicado y, salvo ``vence_en``, sin vencer."""
    campos = {"fecha_adjudicacion": _dia(-5), "fecha_fin": _dia(vence_en), **campos}
    insert_contract(db, lic_id, **_RIVAL, **campos)
    resolve(db)
    empresa_id = empresa_de(lic_id)
    assert empresa_id is not None
    return empresa_id


def _entrada(user_id: int, org: int, empresa_id: int, frequency: str) -> int:
    entry_id = add_entry(
        WatchlistEmpresaEntry(
            user_id=user_id,
            empresa_id=empresa_id,
            organization_id=org,
            email="x@example.test",
            frequency=frequency,
        )
    )
    assert entry_id is not None
    return entry_id


def _vigilar(empresa_id: int, nombre: str, frequency: str = "daily") -> tuple[int, int, int]:
    """``(entry_id, user_id, organization_id)`` de un usuario nuevo que vigila a la empresa."""
    user_id, org = crear_usuario_con_organizacion(f"{nombre}@example.test")
    return _entrada(user_id, org, empresa_id, frequency), user_id, org


def _seguir_organo(org: int) -> None:
    CuentasRepository().follow(organization_id=org, organo_nombre=_ORGANO, user_id=None)


def _avisada_hace(entry_id: int, desde: datetime | None = None, **hace: float) -> str:
    marca = ((desde or datetime.now(UTC)) - timedelta(**hace)).isoformat()
    update_last_notified(entry_id, marca)
    return marca


def _marca(entry_id: int) -> str | None:
    return next(e["last_notified_at"] for e in list_all() if e["id"] == entry_id)


def test_sin_entradas_no_hay_nada_que_avisar(db) -> None:
    assert check_and_notify() == 0


def test_avisa_cada_adjudicacion_una_vez_y_solo_cuando_esta_enlazada(db, buzon: _Buzon) -> None:
    _vigilar(_contrato(db, "W-01"), "competidores-alertas", "immediate")

    assert check_and_notify() == 1  # W-01, dentro del lookback inicial
    # El destinatario es el correo de la cuenta, no el guardado en la fila.
    assert buzon.mensajes[0].to == "competidores-alertas@example.test"
    assert "Rival SL" in buzon.mensajes[0].text

    # Reingerir borra e inserta la adjudicación y re-sella su extracción: no es novedad.
    _contrato(db, "W-01")
    assert check_and_notify() == 0

    # Una que se enlaza después de una pasada, en CCAA nueva, sale en la siguiente.
    insert_contract(db, "W-02", **_RIVAL, ccaa="Galicia", fecha_adjudicacion=_dia(-5))
    assert empresa_de("W-02") is None
    assert check_and_notify() == 0
    resolve(db)
    assert check_and_notify() == 1
    assert len(buzon.mensajes) == 2
    assert "Galicia" in buzon.mensajes[1].text


def test_cada_vencimiento_se_avisa_una_vez_al_entrar_en_la_ventana(db, buzon: _Buzon) -> None:
    empresa = _contrato(db, "V-30", vence_en=30, adjudicado=1_234_567.0)
    entry_id, _, _ = _vigilar(empresa, "una-vez", "immediate")

    assert check_and_notify() == 1
    (primero,) = buzon.mensajes
    assert "V-30" in primero.text
    assert "1.234.567 €" in primero.text
    assert "1,234,567" not in primero.text

    # La pasada siguiente no tiene nada nuevo que contar.
    assert check_and_notify() == 0
    assert len(buzon.mensajes) == 1

    # Dos días después: V-89 acaba de cruzar los 90 días, V-60 ya estaba dentro
    # y V-95 todavía no. Ninguno es una adjudicación recién vista.
    for lic_id, dias in (("V-89", 89), ("V-60", 60), ("V-95", 95)):
        _contrato(db, lic_id, vence_en=dias)
    with connect() as c:
        c.execute("UPDATE adjudicaciones SET primera_extraccion = '2025-06-01T00:00:00+00:00'")
    _avisada_hace(entry_id, days=2)
    assert check_and_notify() == 1
    texto = buzon.mensajes[-1].text
    assert "V-89" in texto
    assert not any(lic_id in texto for lic_id in ("V-30", "V-60", "V-95"))


def test_lo_que_trae_una_carga_de_historico_no_es_una_adjudicacion_nueva(db, buzon: _Buzon) -> None:
    def contrato(lic_id: str, fecha: str | None, **campos) -> int:
        return _contrato(db, lic_id, organo=_ORGANO, fecha_adjudicacion=fecha, **campos)

    empresa = contrato("H-RECIENTE", _dia(-5))
    contrato("H-2024", "2024-11-05")
    contrato("H-2024-VENCE", "2024-11-06", vence_en=40)
    contrato("H-SIN-FECHA", None, fecha_actualizacion_fuente=_dia(-3))
    contrato("H-SIN-FECHA-2024", None, fecha_actualizacion_fuente="2024-11-05")
    _, _, org = _vigilar(empresa, "historico")
    _seguir_organo(org)

    assert check_and_notify() == 1
    texto = buzon.mensajes[0].text
    nuevas = texto.split("H-2024-VENCE")[0]
    assert "Adjudicaciones nuevas (2)" in nuevas
    assert "Contrato H-RECIENTE" in nuevas and "Contrato H-SIN-FECHA\n" in nuevas
    assert "Contrato H-2024\n" not in texto and "H-SIN-FECHA-2024" not in texto
    # Que venza en 40 días sí es noticia, se adjudicara cuando se adjudicara.
    assert "H-2024-VENCE" in texto
    con_evento = [
        i for i in ("H-RECIENTE", "H-2024", "H-2024-VENCE") if get_events("licitacion", i)
    ]
    assert con_evento == ["H-RECIENTE"]


def test_pscp_publica_hoy_adjudicaciones_de_hace_medio_ano(db, buzon: _Buzon) -> None:
    def contrato(lic_id: str, fuente: str, adjudicada: int, tocada: int) -> int:
        fechas = {
            "fecha_adjudicacion": _dia(-adjudicada),
            "fecha_actualizacion_fuente": _dia(-tocada),
        }
        return _contrato(db, lic_id, fuente=fuente, **fechas)

    empresa = contrato("P-TARDIA", "pscp", 190, 1)
    contrato("P-HISTORICO", "pscp", 190, 168)
    # Un lote que rescata una relectura: la fuente lo publicó hace meses.
    contrato("P-RESCATADA", "pscp", 110, 100)
    # La misma fecha en otra fuente no dice nada: allí la marca cambia por cualquier cosa.
    contrato("P-PLACSP", "placsp", 190, 1)
    _vigilar(empresa, "pscp-tardia")

    assert check_and_notify() == 1
    texto = buzon.mensajes[0].text
    assert "P-TARDIA" in texto
    assert not any(i in texto for i in ("P-HISTORICO", "P-RESCATADA", "P-PLACSP"))


@pytest.mark.parametrize(
    ("frequency", "aun_no", "ya_toca"),
    [("daily", {"hours": 5}, {"hours": 23, "minutes": 58}), ("weekly", {"days": 3}, {"days": 8})],
)
def test_respeta_la_frecuencia_elegida(
    db,
    buzon: _Buzon,
    monkeypatch: pytest.MonkeyPatch,
    frequency: str,
    aun_no: dict[str, float],
    ya_toca: dict[str, float],
) -> None:
    entry_id, _, _ = _vigilar(_contrato(db, "F-1"), f"frecuencia-{frequency}", frequency)
    # El día de avisos corta a las 5:00 de Madrid: de madrugada, «hace 5 horas» ya es otro día.
    mediodia = datetime.now(UTC).replace(hour=12, minute=0)
    monkeypatch.setattr(
        "scheduler.competitor_alerts.datetime", Mock(now=Mock(return_value=mediodia))
    )

    marca = _avisada_hace(entry_id, mediodia, **aun_no)
    assert check_and_notify() == 0
    assert buzon.mensajes == []
    # Y no mueve la marca: la espera se cuenta desde el último aviso.
    assert _marca(entry_id) == marca

    _avisada_hace(entry_id, mediodia, **ya_toca)
    assert check_and_notify() == 1
    assert "F-1" in buzon.mensajes[0].text


def test_si_el_correo_falla_se_reintenta_sin_repetir_el_evento(db, buzon: _Buzon) -> None:
    entry_id, _, org = _vigilar(_contrato(db, "E-1", organo=_ORGANO), "reintento")
    _seguir_organo(org)

    buzon.caido = True
    assert check_and_notify() == 0
    assert _marca(entry_id) is None
    assert len(get_events("licitacion", "E-1")) == 1

    buzon.caido = False
    assert check_and_notify() == 1
    assert "E-1" in buzon.mensajes[0].text
    assert _marca(entry_id) is not None
    assert len(get_events("licitacion", "E-1")) == 1


def test_el_evento_llega_a_quien_vigila_aunque_hoy_no_le_toque_correo(db, buzon: _Buzon) -> None:
    """Sale una vez por organización: quien tiene frecuencia semanal no tendría otro."""
    empresa = _contrato(db, "E-2", organo=_ORGANO)
    _, ana, org = _vigilar(empresa, "equipo-ana", "daily")
    _seguir_organo(org)
    bea = crear_usuario("equipo-bea@example.test")
    OrganizationRepository().add_membership(org, bea, "member")
    _avisada_hace(_entrada(bea, org, empresa, "weekly"), days=1)

    assert check_and_notify() == 1
    assert [m.to for m in buzon.mensajes] == ["equipo-ana@example.test"]
    (evento,) = get_events("licitacion", "E-2")
    assert {s["user_id"] for s in evento["payload"]["seguidores"]} == {ana, bea}


def test_en_pausa_espera_el_correo_y_no_el_aviso_del_equipo(db, buzon: _Buzon) -> None:
    entry_id, ana, org = _vigilar(_contrato(db, "E-3", organo=_ORGANO), "de-viaje")
    _seguir_organo(org)
    hoy = hoy_peninsular()
    notification_settings.guardar(Entrega(ana, pausa_hasta=hoy + timedelta(days=7)))

    for _ in range(2):  # cada pasada la vuelve a mirar, y el evento sigue siendo uno
        assert check_and_notify() == 0
        assert _marca(entry_id) is None
        assert len(get_events("licitacion", "E-3")) == 1
    assert buzon.mensajes == []

    notification_settings.guardar(Entrega(ana, pausa_hasta=hoy))
    assert check_and_notify() == 1
    assert "E-3" in buzon.mensajes[0].text
    assert len(get_events("licitacion", "E-3")) == 1


@pytest.mark.parametrize("compartida", [False, True])
def test_una_empresa_que_solo_se_vigila_en_privado_no_sale_al_equipo(
    db, buzon: _Buzon, compartida: bool
) -> None:
    empresa = _contrato(db, "E-3", organo=_ORGANO)
    org = crear_organizacion("privada")
    _seguir_organo(org)
    ana, bea = (crear_miembro(org, f"privada-{n}@example.test") for n in ("ana", "bea"))
    _entrada(ana, org, empresa, "daily")
    entrada = _entrada(bea, org, empresa, "daily")
    if compartida:
        with connect() as c:
            c.execute(
                "UPDATE watchlist_empresas SET visibility = 'organization' WHERE id = %s",
                (entrada,),
            )

    check_and_notify()

    (evento,) = pending_events()
    assert evento["event_type"] == "competidor.adjudicacion_en_mi_segmento"
    assert {s["user_id"] for s in evento["payload"]["seguidores"]} == {ana, bea}
    assert _sale_al_equipo(evento, CATALOGO[evento["event_type"]]) is compartida


def test_lo_que_se_comparte_despues_de_avisar_en_privado_sale_al_equipo_una_vez(
    db, buzon: _Buzon
) -> None:
    empresa = _contrato(db, "E-3", organo=_ORGANO)
    org = crear_organizacion("luego-compartida")
    _seguir_organo(org)
    ana, bea = (crear_miembro(org, f"luego-{n}@example.test") for n in ("ana", "bea"))
    _entrada(ana, org, empresa, "daily")
    check_and_notify()
    dispatch_pending()

    entrada = _entrada(bea, org, empresa, "daily")
    with connect() as c:
        c.execute(
            "UPDATE watchlist_empresas SET visibility = 'organization', last_notified_at = NULL"
        )
    assert entrada
    for _ in range(2):
        check_and_notify()
    dispatch_pending()

    privado, equipo = get_events("licitacion", "E-3")
    spec = CATALOGO[privado["event_type"]]
    assert [_sale_al_equipo(e, spec) for e in (privado, equipo)] == [False, True]
    with connect() as c:
        campana = c.execute("SELECT user_id FROM user_notifications ORDER BY user_id").fetchall()
    assert [fila[0] for fila in campana] == [ana, bea]


def test_es_un_correo_de_producto_y_dice_como_dejar_de_vigilar(
    db, buzon: _Buzon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("config.settings.CORS_ALLOWED_ORIGINS", "https://app.example.test")
    _vigilar(_contrato(db, "P-1", vence_en=20), "producto")

    assert check_and_notify() == 1
    (mensaje,) = buzon.mensajes
    assert mensaje.subject == "Outvey · Novedades en 1 empresa que vigilas"
    assert "https://app.example.test/competencia" in mensaje.text
    assert 'href="https://app.example.test/competencia"' in mensaje.html


def test_apagar_el_correo_no_apaga_la_campana_ni_acumula_novedades(db, buzon: _Buzon) -> None:
    _, user_id, org = _vigilar(_contrato(db, "BAJA-1", organo=_ORGANO), "baja", "immediate")
    _seguir_organo(org)
    assert check_and_notify() == 1

    prefs.apagar_canal(user_id, tipo=prefs.EMPRESAS_VIGILADAS, canal="email")
    _contrato(db, "BAJA-2", organo=_ORGANO)
    assert check_and_notify() == 0
    assert len(buzon.mensajes) == 1
    assert len(get_events("licitacion", "BAJA-2")) == 1

    # Al volver a encenderlo no llega de golpe lo que pasó mientras tanto.
    prefs.guardar_varias(user_id, [(prefs.EMPRESAS_VIGILADAS, "email", "daily", None)])
    _contrato(db, "BAJA-3")
    assert check_and_notify() == 1
    assert "BAJA-3" in buzon.mensajes[-1].text
    assert "BAJA-2" not in buzon.mensajes[-1].text


def test_la_baja_vale_para_una_fila_antigua_sin_usuario_del_mismo_correo(db, buzon: _Buzon) -> None:
    """Aunque ese día solo toque la antigua, que por sí sola no dice de quién es."""
    empresa = _contrato(db, "ANT-1")
    entry_id, user_id, org = _vigilar(empresa, "antigua", "weekly")
    _avisada_hace(entry_id, days=1)
    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_empresas "
            "(user_key, empresa_id, email, frequency, created_at, organization_id, visibility) "
            "VALUES ('legada', %s, 'antigua@example.test', 'daily', '2025-01-01', %s, 'private')",
            (empresa, org),
        )
    prefs.apagar_canal(user_id, tipo=prefs.EMPRESAS_VIGILADAS, canal="email")

    assert check_and_notify() == 0
    assert buzon.mensajes == []


def test_si_no_se_puede_leer_la_preferencia_ni_envia_ni_lo_da_por_avisado(
    db, buzon: _Buzon, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry_id, _, _ = _vigilar(_contrato(db, "PREF-1"), "preferencia-ilegible")

    def _roto(*_a, **_kw):
        raise RuntimeError("sin base")

    with monkeypatch.context() as m:
        m.setattr("db.repositories.notification_preferences.resolver", _roto)
        assert check_and_notify() == 0
    assert buzon.mensajes == []
    assert _marca(entry_id) is None

    assert check_and_notify() == 1


def test_a_una_direccion_suprimida_no_se_le_reintenta(db, buzon: _Buzon) -> None:
    entry_id, _, _ = _vigilar(_contrato(db, "SUP-1", vence_en=40), "vigia_suprimida")
    # Se escribe al correo de la cuenta, no al guardado en la entrada.
    destino = "vigia_suprimida@example.test"
    registrar_incidencia(proveedor="smtp", tipo="rebote", emails=[destino])

    assert check_and_notify() == 0
    assert buzon.mensajes == []
    assert _marca(entry_id) is not None
