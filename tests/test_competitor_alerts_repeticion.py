"""El correo de competidores no se repite en cada pasada ni pierde lo que no salió.

El cierre corre varias veces al día. Hasta 2026-12 cada pasada volvía a mandar
los mismos vencimientos, no miraba la frecuencia que eligió la persona y daba
por avisado lo que el correo no había podido entregar.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.test_competitive import _usuario_y_organizacion, insert_contract, resolve

_NIF = "B99999997"


class _Buzon:
    """El transporte de correo: apunta lo que sale y puede estar caído."""

    def __init__(self) -> None:
        self.mensajes: list = []
        self.caido = False

    def enviar(self, mensaje):
        from observability.mailer import ResultadoEnvio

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


def _contrato(db, lic_id: str, *, vence_en: int, importe: float = 80_000.0, **campos) -> int:
    from db.database import connect_read

    campos = {"fecha_adjudicacion": _dia(-5), "adjudicado": importe, **campos}
    insert_contract(db, lic_id, "Rival SL", nif=_NIF, fecha_fin=_dia(vence_en), **campos)
    resolve(db)
    with connect_read() as c:
        fila = c.execute(
            "SELECT empresa_id FROM empresas WHERE nif_canonico = %s", (_NIF,)
        ).fetchone()
    return int(fila[0])


def _vigilar(empresa_id: int, nombre: str, frequency: str = "daily") -> tuple[int, int, int]:
    from db.watchlist_empresas import WatchlistEmpresaEntry, add_entry

    user_id, org = _usuario_y_organizacion(nombre)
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
    return entry_id, user_id, org


def _avisada_hace(entry_id: int, ahora: datetime | None = None, **hace: float) -> str:
    from db.watchlist_empresas import update_last_notified

    marca = ((ahora or datetime.now(UTC)) - timedelta(**hace)).isoformat()
    update_last_notified(entry_id, marca)
    return marca


def _marca(entry_id: int) -> str | None:
    from db.watchlist_empresas import list_all

    return next(e["last_notified_at"] for e in list_all() if e["id"] == entry_id)


def _pasada() -> int:
    from scheduler.competitor_alerts import check_and_notify

    return check_and_notify()


@pytest.fixture()
def mediodia(monkeypatch: pytest.MonkeyPatch) -> datetime:
    """El último mediodía UTC, que es la hora que ve la pasada.

    El día de avisos cambia a las 5:00 peninsulares: con la hora real, «hace 5 h»
    es otro día durante toda la mañana.
    """
    real = datetime.now(UTC)
    ahora = real.replace(hour=12, minute=0, second=0, microsecond=0)
    if ahora > real:
        ahora -= timedelta(days=1)

    class _Reloj(datetime):
        @classmethod
        def now(cls, tz=None):
            return ahora

    monkeypatch.setattr("scheduler.competitor_alerts.datetime", _Reloj)
    return ahora


@pytest.fixture()
def db(tmp_db):
    return tmp_db[0]


def test_cada_vencimiento_se_avisa_una_vez_al_entrar_en_la_ventana(db, buzon: _Buzon) -> None:
    empresa = _contrato(db, "V-30", vence_en=30, importe=1_234_567.0)
    entry_id, _, _ = _vigilar(empresa, "una-vez", "immediate")

    assert _pasada() == 1
    (primero,) = buzon.mensajes
    assert "V-30" in primero.text
    assert "1.234.567 €" in primero.text
    assert "1,234,567" not in primero.text

    # La pasada siguiente no tiene nada nuevo que contar.
    assert _pasada() == 0
    assert len(buzon.mensajes) == 1

    # Dos días después: V-89 acaba de cruzar los 90 días, V-60 ya estaba dentro
    # y V-95 todavía no. Ninguno es una adjudicación recién vista.
    for lic_id, dias in (("V-89", 89), ("V-60", 60), ("V-95", 95)):
        _contrato(db, lic_id, vence_en=dias)
    from db.database import connect

    with connect() as c:
        c.execute("UPDATE adjudicaciones SET primera_extraccion = '2025-06-01T00:00:00+00:00'")
    _avisada_hace(entry_id, days=2)
    assert _pasada() == 1
    texto = buzon.mensajes[-1].text
    assert "V-89" in texto
    assert not any(lic_id in texto for lic_id in ("V-30", "V-60", "V-95"))


def test_lo_que_trae_una_carga_de_historico_no_es_una_adjudicacion_nueva(db, buzon: _Buzon) -> None:
    from db.database import connect
    from db.events import get_events
    from db.repositories.cuentas import CuentasRepository

    organo = "Ayuntamiento de Prueba"
    empresa = _contrato(db, "H-RECIENTE", vence_en=400, organo=organo)
    _contrato(db, "H-2024", vence_en=400, organo=organo, fecha_adjudicacion="2024-11-05")
    _contrato(db, "H-2024-VENCE", vence_en=40, organo=organo, fecha_adjudicacion="2024-11-06")
    for lic_id, tocada in (("H-SIN-FECHA", _dia(-3)), ("H-SIN-FECHA-2024", "2024-11-05")):
        _contrato(db, lic_id, vence_en=400, organo=organo, fecha_adjudicacion=None)
        with connect() as c:
            c.execute(
                "UPDATE licitaciones SET fecha_actualizacion_fuente = %s WHERE id_externo = %s",
                (tocada, lic_id),
            )
    _, _, org = _vigilar(empresa, "historico")
    CuentasRepository().follow(organization_id=org, organo_nombre=organo, user_id=None)

    assert _pasada() == 1
    texto = buzon.mensajes[0].text
    nuevas, vencimientos = texto.split("H-2024-VENCE")[0], texto
    assert "Adjudicaciones nuevas (2)" in nuevas
    assert "Contrato H-RECIENTE" in nuevas and "Contrato H-SIN-FECHA\n" in nuevas
    assert "Contrato H-2024\n" not in texto and "H-SIN-FECHA-2024" not in texto
    # Que venza en 40 días sí es noticia, se adjudicara cuando se adjudicara.
    assert "H-2024-VENCE" in vencimientos
    con_evento = {
        i for i in ("H-RECIENTE", "H-2024", "H-2024-VENCE") if get_events("licitacion", i)
    }
    assert con_evento == {"H-RECIENTE"}


def test_pscp_publica_hoy_adjudicaciones_de_hace_medio_ano(db, buzon: _Buzon) -> None:
    from db.database import connect

    empresa = _contrato(db, "P-TARDIA", vence_en=400, fecha_adjudicacion=_dia(-190))
    _contrato(db, "P-HISTORICO", vence_en=400, fecha_adjudicacion=_dia(-190))
    # Un lote que rescata una relectura: la fuente lo publicó hace meses.
    _contrato(db, "P-RESCATADA", vence_en=400, fecha_adjudicacion=_dia(-110))
    # La misma fecha en otra fuente no dice nada: allí la marca cambia por cualquier cosa.
    _contrato(db, "P-PLACSP", vence_en=400, fecha_adjudicacion=_dia(-190))
    with connect() as c:
        for lic_id, fuente, tocada in (
            ("P-TARDIA", "pscp", _dia(-1)),
            ("P-HISTORICO", "pscp", _dia(-168)),
            ("P-RESCATADA", "pscp", _dia(-100)),
            ("P-PLACSP", "placsp", _dia(-1)),
        ):
            c.execute(
                "UPDATE licitaciones SET fuente = %s, fecha_actualizacion_fuente = %s"
                " WHERE id_externo = %s",
                (fuente, tocada, lic_id),
            )
    _vigilar(empresa, "pscp-tardia")

    assert _pasada() == 1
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
    mediodia: datetime,
    frequency: str,
    aun_no: dict[str, float],
    ya_toca: dict[str, float],
) -> None:
    empresa = _contrato(db, "F-1", vence_en=400)
    entry_id, _, _ = _vigilar(empresa, f"frecuencia-{frequency}", frequency)

    marca = _avisada_hace(entry_id, mediodia, **aun_no)
    assert _pasada() == 0
    assert buzon.mensajes == []
    # Y no mueve la marca: la espera se cuenta desde el último aviso.
    assert _marca(entry_id) == marca

    _avisada_hace(entry_id, mediodia, **ya_toca)
    assert _pasada() == 1
    assert "F-1" in buzon.mensajes[0].text


def test_si_el_correo_falla_se_reintenta_sin_repetir_el_evento(db, buzon: _Buzon) -> None:
    from db.events import get_events
    from db.repositories.cuentas import CuentasRepository

    empresa = _contrato(db, "E-1", vence_en=400, organo="Ayuntamiento de Prueba")
    entry_id, _, org = _vigilar(empresa, "reintento")
    CuentasRepository().follow(
        organization_id=org, organo_nombre="Ayuntamiento de Prueba", user_id=None
    )

    buzon.caido = True
    assert _pasada() == 0
    assert _marca(entry_id) is None
    assert len(get_events("licitacion", "E-1")) == 1

    buzon.caido = False
    assert _pasada() == 1
    assert "E-1" in buzon.mensajes[0].text
    assert _marca(entry_id) is not None
    assert len(get_events("licitacion", "E-1")) == 1


def test_el_evento_llega_a_quien_vigila_aunque_hoy_no_le_toque_correo(db, buzon: _Buzon) -> None:
    """Sale una vez por organización: quien tiene frecuencia semanal no tendría otro."""
    from db.events import get_events
    from db.repositories.cuentas import CuentasRepository
    from db.repositories.organizations import OrganizationRepository
    from db.watchlist_empresas import WatchlistEmpresaEntry, add_entry

    empresa = _contrato(db, "E-2", vence_en=400, organo="Ayuntamiento de Prueba")
    _, ana, org = _vigilar(empresa, "equipo-ana", "daily")
    CuentasRepository().follow(
        organization_id=org, organo_nombre="Ayuntamiento de Prueba", user_id=None
    )
    bea, _ = _usuario_y_organizacion("equipo-bea")
    OrganizationRepository().add_membership(org, bea, "member")
    semanal = add_entry(
        WatchlistEmpresaEntry(
            user_id=bea,
            empresa_id=empresa,
            organization_id=org,
            email="x@example.test",
            frequency="weekly",
        )
    )
    assert semanal is not None
    _avisada_hace(semanal, days=1)

    assert _pasada() == 1
    assert [m.to for m in buzon.mensajes] == ["equipo-ana@example.test"]
    (evento,) = get_events("licitacion", "E-2")
    assert {s["user_id"] for s in evento["payload"]["seguidores"]} == {ana, bea}


def test_es_un_correo_de_producto_y_dice_como_dejar_de_vigilar(
    db, buzon: _Buzon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("config.settings.CORS_ALLOWED_ORIGINS", "https://app.example.test")
    empresa = _contrato(db, "P-1", vence_en=20)
    _vigilar(empresa, "producto")

    assert _pasada() == 1
    (mensaje,) = buzon.mensajes
    assert mensaje.subject == "TenderFlow · Novedades en 1 empresa que vigilas"
    assert "https://app.example.test/competencia" in mensaje.text
    assert 'href="https://app.example.test/competencia"' in mensaje.html


def test_apagar_el_correo_no_apaga_la_campana_ni_acumula_novedades(db, buzon: _Buzon) -> None:
    from db.events import get_events
    from db.repositories import notification_preferences as prefs
    from db.repositories.cuentas import CuentasRepository

    empresa = _contrato(db, "BAJA-1", vence_en=400, organo="Ayuntamiento de Prueba")
    _, user_id, org = _vigilar(empresa, "baja", "immediate")
    CuentasRepository().follow(
        organization_id=org, organo_nombre="Ayuntamiento de Prueba", user_id=None
    )
    assert _pasada() == 1

    prefs.apagar_canal(user_id, tipo=prefs.EMPRESAS_VIGILADAS, canal="email")
    _contrato(db, "BAJA-2", vence_en=400, organo="Ayuntamiento de Prueba")
    assert _pasada() == 0
    assert len(buzon.mensajes) == 1
    assert len(get_events("licitacion", "BAJA-2")) == 1

    # Al volver a encenderlo no llega de golpe lo que pasó mientras tanto.
    prefs.guardar_varias(user_id, [(prefs.EMPRESAS_VIGILADAS, "email", "daily", None)])
    _contrato(db, "BAJA-3", vence_en=400)
    assert _pasada() == 1
    assert "BAJA-3" in buzon.mensajes[-1].text
    assert "BAJA-2" not in buzon.mensajes[-1].text


def test_la_baja_vale_para_una_fila_antigua_sin_usuario_del_mismo_correo(db, buzon: _Buzon) -> None:
    """Aunque ese día solo toque la antigua, que por sí sola no dice de quién es."""
    from db.database import connect
    from db.repositories import notification_preferences as prefs

    empresa = _contrato(db, "ANT-1", vence_en=400)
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

    assert _pasada() == 0
    assert buzon.mensajes == []


def test_si_no_se_puede_leer_la_preferencia_ni_envia_ni_lo_da_por_avisado(
    db, buzon: _Buzon, monkeypatch: pytest.MonkeyPatch
) -> None:
    empresa = _contrato(db, "PREF-1", vence_en=400)
    entry_id, _, _ = _vigilar(empresa, "preferencia-ilegible")

    def _roto(*_a, **_kw):
        raise RuntimeError("sin base")

    with monkeypatch.context() as m:
        m.setattr("db.repositories.notification_preferences.resolver", _roto)
        assert _pasada() == 0
    assert buzon.mensajes == []
    assert _marca(entry_id) is None

    assert _pasada() == 1


def test_a_una_direccion_suprimida_no_se_le_reintenta(tmp_db, buzon):
    from db.email_supresion import registrar_incidencia
    from db.watchlist_empresas import list_all
    from scheduler.competitor_alerts import check_and_notify

    entry_id, _, _ = _vigilar(_contrato(tmp_db, "SUP-1", vence_en=40), "vigia_suprimida")
    # Se escribe al correo de la cuenta, no al guardado en la entrada.
    destino = next(e["email"] for e in list_all() if e["id"] == entry_id)
    registrar_incidencia(proveedor="smtp", tipo="rebote", emails=[destino])

    assert check_and_notify() == 0
    assert buzon.mensajes == []
    assert _marca(entry_id) is not None
