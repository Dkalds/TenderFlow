"""Despachador cableado y avisos del outbox contra Postgres (S4.1, F1.5, F5.1–F5.3).

Integración (``tmp_db``). Complementa a ``test_event_dispatch_cableado.py`` y
``test_avisos_outbox.py``, que prueban la política sin BD: aquí se prueba el
SQL —la caducidad por ``created_at``, la identidad por ``source_hash`` de los
documentos, el cruce de cuentas por órgano plegado y la lectura del digest con
``entry_id`` negativo—.
"""

from __future__ import annotations

from contextvars import copy_context
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from db.database import connect, get_cursor, set_cursor
from db.events import (
    append_domain_event,
    caducar_pendientes,
    claim_channel,
    complete_channel,
    count_pending_events,
    mark_dispatched,
    pending_events,
)
from scheduler.jobs import event_dispatch
from services import avisos_outbox

_ID = "G1-EXP-1"


def _usuario(email: str) -> tuple[int, int, str]:
    """Crea usuario + organización personal. ``(user_id, org_id, clave)``."""
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user
    from shared.identity import user_key_from_email

    user_id = create_user(
        email=email,
        password_hash="test-hash",  # pragma: allowlist secret
        display_name=email.split("@")[0],
    )
    org_id = int(OrganizationRepository().ensure_personal_organization(user_id)["id"])
    return user_id, org_id, user_key_from_email(email, user_id)


def _lic(
    id_externo: str,
    *,
    organo: str = "Órgano de prueba",
    primera_extraccion: str = "2026-09-01T00:00:00+00:00",
    fecha_fin: str | None = None,
    universo: str | None = None,
    fuente: str = "placsp",
    publicada: str | None = "",
    fecha_limite: str | None = None,
) -> None:
    """``publicada=""`` es hoy."""
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, estado, organo_contratacion, fecha_limite, fecha_publicacion, "
            " fecha_extraccion, primera_extraccion, fecha_fin, analysis_universe, fuente) "
            "VALUES (%s, %s, 'PUB', %s, %s, %s, '2026-09-01', %s, %s, %s, %s)",
            (
                id_externo,
                f"Expediente {id_externo}",
                organo,
                fecha_limite,
                datetime.now(UTC).date().isoformat() if publicada == "" else publicada,
                primera_extraccion,
                fecha_fin,
                universo,
                fuente,
            ),
        )


def _seguir(id_externo: str, *, clave: str, user_id: int, org_id: int) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_items (user_key, user_id, id_externo, created_at, "
            " organization_id) VALUES (%s, %s, %s, '2026-09-01', %s)",
            (clave, user_id, id_externo, org_id),
        )


def _documento(id_externo: str, *, tipo: str, uri: str, source_hash: str | None) -> int:
    with connect() as c:
        row = c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri, status, created_at, "
            " updated_at, source_hash) "
            "VALUES (%s, %s, %s, 'pending', '2026-09-19', '2026-09-19', %s) RETURNING id",
            (id_externo, tipo, uri, source_hash),
        ).fetchone()
    return int(row[0])


def _eventos(tipo: str) -> list[dict[str, Any]]:
    from db.events import get_events_by_type

    return get_events_by_type(tipo)


@pytest.fixture()
def sin_salidas_externas(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    """Ni SMTP ni webhooks ni señal de caché: sólo lo que queda en la BD."""
    correos: list[dict[str, str]] = []

    def _enviar(*, to_addr: str, subject: str, texto: str, html: str) -> bool:
        correos.append({"to": to_addr, "subject": subject})
        return True

    monkeypatch.setattr("observability.alerts.enviar_email_transaccional", _enviar)
    monkeypatch.setattr(event_dispatch, "_canal_webhook", lambda _e, _s: 0)
    monkeypatch.setattr(event_dispatch, "_canal_cache", lambda: None)
    return correos


# ── S4.1: antigüedad máxima ──────────────────────────────────────────────────


def _envejecer(event_id: int, horas: int) -> None:
    marca = (datetime.now(UTC) - timedelta(hours=horas)).isoformat()
    with connect() as c:
        c.execute("UPDATE domain_events SET created_at = %s WHERE id = %s", (marca, event_id))


def _creada(n: int) -> int:
    return append_domain_event(
        "pursuit.created",
        n,
        "pursuit",
        {"pursuit_id": n, "licitacion_id": f"G1-{n}", "organization_id": 7},
        organization_id=7,
    )


def test_caducar_pendientes_solo_toca_lo_anterior_al_corte(tmp_db):
    viejo = _creada(1)
    _creada(2)
    _envejecer(viejo, 72)

    corte = (datetime.now(UTC) - timedelta(hours=48)).isoformat()
    assert caducar_pendientes(corte) == {"pursuit.created": 1}
    assert count_pending_events() == 1
    # Idempotente: lo ya caducado no vuelve a contar.
    assert caducar_pendientes(corte) == {}


def test_caducar_reabre_el_lease_vencido_salvo_que_ya_sea_viejo(tmp_db):
    """Lo que un proceso muerto dejó a medias vuelve a la cola en la pasada del
    despachador, pero sujeto a la misma antigüedad máxima que el resto."""
    reciente, viejo = _creada(1), _creada(2)
    _envejecer(viejo, 72)
    for event_id in (reciente, viejo):
        assert claim_channel(event_id, "webhook")
        assert mark_dispatched(event_id)
    vencido = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
    with connect() as c:
        c.execute("UPDATE domain_event_dispatches SET lease_until = %s", (vencido,))
    assert count_pending_events() == 0

    corte = (datetime.now(UTC) - timedelta(hours=48)).isoformat()
    assert caducar_pendientes(corte) == {"pursuit.created": 1}

    assert [e["id"] for e in pending_events()] == [reciente]


def test_quien_pierde_el_lease_no_cierra_el_canal_de_quien_lo_retomo(tmp_db):
    """Dos despachadores: el lento vuelve cuando otro ya tiene su canal."""
    evento = _creada(1)
    # El token del lease vive en una ContextVar: un contexto por despachador.
    lento, rapido = copy_context(), copy_context()
    vencido = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()

    def _vencer() -> None:
        with connect() as c:
            c.execute("UPDATE domain_event_dispatches SET lease_until = %s", (vencido,))

    def _cerrado() -> bool:
        with connect() as c:
            fila = c.execute("SELECT completed_at FROM domain_event_dispatches").fetchone()
        return fila[0] is not None

    assert lento.run(claim_channel, evento, "webhook")
    assert not rapido.run(claim_channel, evento, "webhook"), "el lease sigue vigente"
    _vencer()
    assert rapido.run(claim_channel, evento, "webhook")

    lento.run(complete_channel, evento, "webhook")
    assert not _cerrado()
    rapido.run(complete_channel, evento, "webhook")
    assert _cerrado()

    # Un canal entregado no se vuelve a reclamar, tampoco con el lease vencido.
    _vencer()
    assert not lento.run(claim_channel, evento, "webhook")


def test_la_cola_acumulada_no_se_entrega_y_lo_reciente_si(
    tmp_db, sin_salidas_externas, monkeypatch: pytest.MonkeyPatch
):
    """La decisión de S4.1 sobre la cola histórica: lo que supera la antigüedad
    máxima sale de la cola sin entregarse; lo reciente se reparte."""
    viejo = _creada(1)
    reciente = _creada(2)
    _envejecer(viejo, 24 * 10)
    repartidos: list[int] = []
    monkeypatch.setattr(
        event_dispatch, "_canal_webhook", lambda evento, _s: repartidos.append(evento["id"]) or 1
    )

    resultado = event_dispatch.dispatch_pending(max_age_hours=48)

    assert resultado.caducados == 1
    assert resultado.procesados == 1
    assert repartidos == [reciente]
    assert count_pending_events() == 0


# ── F5.1: documentos nuevos ──────────────────────────────────────────────────


@pytest.fixture()
def seguidora(tmp_db) -> tuple[int, int, str]:
    user_id, org_id, clave = _usuario("g1-seguidora@example.test")
    _lic(_ID)
    _seguir(_ID, clave=clave, user_id=user_id, org_id=org_id)
    return user_id, org_id, clave


def test_un_pliego_con_el_token_rotado_no_es_un_documento_nuevo(seguidora):
    """Identidad por ``source_hash`` (v88): la misma huella con otra URL es el
    mismo pliego, y el aviso sería ruido diario."""
    primero = _documento(_ID, tipo="legal", uri="https://x/pcap?t=1", source_hash="H1")
    set_cursor(avisos_outbox.CURSOR_DOCUMENTOS, last_entry_id=str(primero))
    _documento(_ID, tipo="additional", uri="https://x/pcap?t=2", source_hash="H1")
    nuevo = _documento(_ID, tipo="technical", uri="https://x/ppt?t=1", source_hash="H2")

    assert avisos_outbox.emitir_documentos_nuevos() == 1

    eventos = _eventos("licitacion.documento_nuevo")
    assert [e["payload"]["documento_id"] for e in eventos] == [nuevo]
    assert eventos[0]["payload"]["tipo"] == "technical"
    # Segunda pasada sin nada nuevo: no repite.
    assert avisos_outbox.emitir_documentos_nuevos() == 0


def test_el_documento_nuevo_llega_a_la_campana_y_al_digest(seguidora, sin_salidas_externas):
    from db.repositories.watchlist import WatchlistRepository
    from services.notifications import get_user_alerts

    user_id, org_id, _ = seguidora
    set_cursor(avisos_outbox.CURSOR_DOCUMENTOS, last_entry_id="0")
    _documento(_ID, tipo="technical", uri="https://x/ppt", source_hash="H9")
    avisos_outbox.emitir_documentos_nuevos()

    event_dispatch.dispatch_pending()

    alertas = get_user_alerts(organization_id=org_id, user_id=user_id)
    assert len(alertas) == 1
    assert alertas[0]["title"].startswith("Documento nuevo: Pliego técnico (PPT)")
    # Por defecto `daily`: una línea en el digest, con el evento cruzado.
    filas = WatchlistRepository().load_pending_digests("daily")
    assert len(filas) == 1
    assert int(filas[0]["entry_id"]) < 0
    assert filas[0]["evento_tipo"] == "licitacion.documento_nuevo"
    assert sin_salidas_externas == []


def test_dos_seguidores_del_mismo_expediente_tienen_su_linea_de_digest(
    seguidora, sin_salidas_externas
):
    """El único de ``pending_digests`` es (entry_id, licitacion_id): con un
    ``entry_id`` por evento el segundo seguidor se perdía en silencio."""
    from db.repositories.watchlist import WatchlistRepository

    _, org_id, _ = seguidora
    otro_id, _, otra_clave = _usuario("g1-otro@example.test")
    _seguir(_ID, clave=otra_clave, user_id=otro_id, org_id=org_id)
    set_cursor(avisos_outbox.CURSOR_DOCUMENTOS, last_entry_id="0")
    _documento(_ID, tipo="legal", uri="https://x/pcap", source_hash="H7")
    avisos_outbox.emitir_documentos_nuevos()

    event_dispatch.dispatch_pending()

    destinatarios = {
        str(f["recipient_email"]) for f in WatchlistRepository().load_pending_digests("daily")
    }
    assert destinatarios == {"g1-seguidora@example.test", "g1-otro@example.test"}


# ── F5.2: recursos ───────────────────────────────────────────────────────────


def test_un_recurso_sobre_un_expediente_seguido_emite_con_su_sentido(seguidora):
    set_cursor(avisos_outbox.CURSOR_RECURSOS, last_entry_id="0")
    _lic("NADIE-LO-SIGUE")  # existe (FK de resoluciones_recurso) pero nadie la sigue
    with connect() as c:
        c.execute(
            "INSERT INTO resoluciones_recurso (tribunal, numero_resolucion, fecha, sentido, "
            " licitacion_id, fecha_extraccion) "
            "VALUES ('TACRC', '123/2026', '2026-09-18', 'estimado', %s, '2026-09-19')",
            (_ID,),
        )
        c.execute(
            "INSERT INTO resoluciones_recurso (tribunal, numero_resolucion, fecha, sentido, "
            " licitacion_id, fecha_extraccion) "
            "VALUES ('TACRC', '124/2026', '2026-09-18', 'desestimado', 'NADIE-LO-SIGUE', "
            " '2026-09-19')"
        )

    assert avisos_outbox.emitir_recursos() == 1

    evento = _eventos("licitacion.recurso")[0]
    assert evento["payload"]["sentido"] == "estimado"
    assert evento["payload"]["aviso_titulo"] == "Recurso estimado"


def _resolucion(numero: str, *, licitacion_id: str | None) -> int:
    with connect() as c:
        row = c.execute(
            "INSERT INTO resoluciones_recurso (tribunal, numero_resolucion, fecha, sentido, "
            " licitacion_id, fecha_extraccion) "
            "VALUES ('TACRC', %s, '2026-09-18', 'estimado', %s, '2026-09-19') RETURNING id",
            (numero, licitacion_id),
        ).fetchone()
    return int(row[0])


def _vincular(resolucion_id: str | int, *, hace_minutos: int) -> None:
    """Lo que hace ``db.resoluciones.vincular_pendientes``, con el instante fijado."""
    with connect() as c:
        c.execute(
            "UPDATE resoluciones_recurso SET licitacion_id = %s, "
            " vinculada_en = now() - make_interval(mins => %s) WHERE id = %s",
            (_ID, hace_minutos, resolucion_id),
        )


def test_un_recurso_que_se_vincula_tarde_avisa_una_vez(seguidora):
    """La resolución llega sin expediente, el cursor por id la deja atrás y
    días después el vinculador la enlaza con algo que alguien sigue."""
    set_cursor(avisos_outbox.CURSOR_RECURSOS, last_entry_id="0")
    hace_una_hora = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    set_cursor(
        avisos_outbox.CURSOR_RECURSOS_VINCULADOS,
        last_seen_updated=hace_una_hora,
        last_entry_id="0",
    )
    resolucion_id = _resolucion("200/2026", licitacion_id=None)
    assert avisos_outbox.emitir_recursos() == 0

    _vincular(resolucion_id, hace_minutos=30)

    assert avisos_outbox.emitir_recursos_vinculados_tarde() == 1
    (evento,) = _eventos("licitacion.recurso")
    assert evento["payload"]["resolucion_id"] == resolucion_id
    # El cursor avanza solo, no depende de que la comprobación de eventos frene la repetición.
    cursor = get_cursor(avisos_outbox.CURSOR_RECURSOS_VINCULADOS)
    assert cursor is not None
    assert str(cursor["last_seen_updated"]) > hace_una_hora
    assert avisos_outbox.emitir_recursos_vinculados_tarde() == 0


def test_un_recurso_ya_avisado_por_id_no_repite_al_vincularse(seguidora):
    """Enlazada antes de que la viera el cursor por id: ya avisó por esa vía."""
    hace_una_hora = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    set_cursor(avisos_outbox.CURSOR_RECURSOS, last_entry_id="0")
    set_cursor(
        avisos_outbox.CURSOR_RECURSOS_VINCULADOS,
        last_seen_updated=hace_una_hora,
        last_entry_id="0",
    )
    resolucion_id = _resolucion("201/2026", licitacion_id=None)
    _vincular(resolucion_id, hace_minutos=30)

    assert avisos_outbox.emitir_recursos() == 1
    assert avisos_outbox.emitir_recursos_vinculados_tarde() == 0
    assert len(_eventos("licitacion.recurso")) == 1


def test_el_cursor_de_vinculadas_se_fija_sin_mirar_atras(seguidora):
    resolucion_id = _resolucion("202/2026", licitacion_id=None)
    _vincular(resolucion_id, hace_minutos=60 * 24)

    assert avisos_outbox.emitir_recursos_vinculados_tarde() == 0
    assert avisos_outbox.emitir_recursos_vinculados_tarde() == 0
    assert _eventos("licitacion.recurso") == []


# ── F1.5: cuentas objetivo ───────────────────────────────────────────────────


@pytest.fixture()
def cuenta(tmp_db) -> tuple[int, int]:
    from db.repositories.cuentas import CuentasRepository

    user_id, org_id, _ = _usuario("g1-comercial@example.test")
    CuentasRepository().follow(
        organization_id=org_id, organo_nombre="Ayuntamiento de Pruebas", user_id=user_id
    )
    return user_id, org_id


def test_publicacion_nueva_de_una_cuenta_seguida(cuenta):
    user_id, org_id = cuenta
    ahora = datetime.now(UTC)
    ayer = (ahora - timedelta(days=1)).isoformat()
    set_cursor(
        avisos_outbox.CURSOR_CUENTAS, last_seen_updated=(ahora - timedelta(days=5)).isoformat()
    )
    # Otra grafía del mismo órgano: el plegado de los dos lados es el mismo.
    _lic("G1-CTA-1", organo="  AYUNTAMIENTO DE PRUEBAS ", primera_extraccion=ayer)
    _lic(
        "G1-CTA-VIEJA",
        organo="Ayuntamiento de Pruebas",
        primera_extraccion=(ahora - timedelta(days=10)).isoformat(),
    )
    _lic("G1-OTRO", organo="Diputación Ajena", primera_extraccion=ayer)

    assert avisos_outbox.emitir_avisos_de_cuentas() == 1

    evento = _eventos("cuenta.publicacion_nueva")[0]
    assert evento["payload"]["id_externo"] == "G1-CTA-1"
    assert [s["user_id"] for s in evento["payload"]["seguidores"]] == [user_id]
    assert evento["payload"]["organization_id"] == org_id


@pytest.mark.parametrize("fuente", ["placsp_consultas", "placsp", "ted"])
def test_lo_antiguo_no_avisa_al_ingerirlo_por_primera_vez(cuenta, fuente):
    """La cola de fallos, una carga a mano o la primera página de consultas traen histórico."""
    ahora = datetime.now(UTC)
    ingerida = {
        "organo": "Ayuntamiento de Pruebas",
        "primera_extraccion": (ahora - timedelta(hours=2)).isoformat(),
        "fuente": fuente,
    }
    set_cursor(
        avisos_outbox.CURSOR_CUENTAS, last_seen_updated=(ahora - timedelta(hours=4)).isoformat()
    )
    hace_90 = (ahora - timedelta(days=90)).date().isoformat()
    # Más vieja que el cursor y aun así reciente: el feed publica a rachas.
    hace_10 = (ahora - timedelta(days=10)).date().isoformat()
    en_plazo = (ahora + timedelta(days=5)).date().isoformat()
    _lic("G1-VIEJA", publicada=hace_90, **ingerida)
    _lic("G1-CERRADA", publicada=hace_90, fecha_limite=hace_10, **ingerida)
    _lic("G1-SIN-FECHAS", publicada=None, **ingerida)
    _lic("G1-RECIENTE", publicada=hace_10, **ingerida)
    # Llega tarde, pero aún se puede presentar oferta.
    _lic("G1-EN-PLAZO", publicada=hace_90, fecha_limite=en_plazo, **ingerida)
    assert avisos_outbox.emitir_avisos_de_cuentas(ahora) == 2

    avisadas = {e["payload"]["id_externo"] for e in _eventos("cuenta.publicacion_nueva")}
    assert avisadas == {"G1-RECIENTE", "G1-EN-PLAZO"}


def test_un_anuncio_previo_sin_fecha_avisa_por_la_marca_de_la_fuente(cuenta):
    """PSCP publica el previo sin fecha de publicación: solo su marca dice que es de hoy."""
    ahora = datetime.now(UTC)
    set_cursor(
        avisos_outbox.CURSOR_CUENTAS, last_seen_updated=(ahora - timedelta(hours=4)).isoformat()
    )
    for id_externo, dias in (("G1-PREVIO", 1), ("G1-PREVIO-VIEJO", 168)):
        _lic(
            id_externo,
            organo="Ayuntamiento de Pruebas",
            primera_extraccion=(ahora - timedelta(hours=2)).isoformat(),
            fuente="pscp",
            publicada=None,
        )
        with connect() as c:
            c.execute(
                "UPDATE licitaciones SET fecha_actualizacion_fuente = %s WHERE id_externo = %s",
                ((ahora - timedelta(days=dias)).isoformat(), id_externo),
            )

    assert avisos_outbox.emitir_avisos_de_cuentas(ahora) == 1
    assert _eventos("cuenta.publicacion_nueva")[0]["payload"]["id_externo"] == "G1-PREVIO"


def test_vencimiento_a_seis_meses_de_una_cuenta_una_sola_vez(cuenta):
    fin = (date.today() + timedelta(days=180)).isoformat()
    _lic("G1-CTA-FIN", organo="Ayuntamiento de Pruebas", fecha_fin=fin)
    _lic("G1-CTA-LEJOS", organo="Ayuntamiento de Pruebas", fecha_fin="2030-01-01")
    with connect() as c:
        for id_externo in ("G1-CTA-FIN", "G1-CTA-LEJOS"):
            c.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, fecha_extraccion) "
                "VALUES (%s, 'Incumbente SA', '2026-09-01')",
                (id_externo,),
            )

    assert avisos_outbox.emitir_vencimientos_de_cuentas() == 1
    assert avisos_outbox.emitir_vencimientos_de_cuentas() == 0

    evento = _eventos("cuenta.vencimiento_proximo")[0]
    assert evento["payload"]["id_externo"] == "G1-CTA-FIN"
    assert evento["payload"]["fecha_fin"] == fin


def test_un_empate_partido_entre_paginas_no_pierde_publicaciones(cuenta, monkeypatch):
    """Las filas de un mismo chunk de la ingesta comparten ``primera_extraccion``.

    Con un cursor ``>`` estricto sobre esa fecha, la página llena en medio del
    empate dejaba el resto detrás del cursor y no avisaba nunca.
    """
    monkeypatch.setattr(avisos_outbox, "LOTE_PUBLICACIONES", 2)
    ahora = datetime.now(UTC)
    ayer = (ahora - timedelta(days=1)).isoformat()
    set_cursor(
        avisos_outbox.CURSOR_CUENTAS, last_seen_updated=(ahora - timedelta(days=5)).isoformat()
    )
    for i in range(5):
        _lic(f"G1-EMP-{i}", organo="Ayuntamiento de Pruebas", primera_extraccion=ayer)

    assert avisos_outbox.emitir_avisos_de_cuentas(ahora) == 5
    assert avisos_outbox.emitir_avisos_de_cuentas() == 0

    avisadas = [e["payload"]["id_externo"] for e in _eventos("cuenta.publicacion_nueva")]
    assert sorted(avisadas) == [f"G1-EMP-{i}" for i in range(5)]
    cursor = get_cursor(avisos_outbox.CURSOR_CUENTAS)
    assert cursor is not None
    assert cursor["last_seen_updated"] >= (ahora - avisos_outbox.MARGEN_COMMIT_CUENTAS).isoformat()


def test_una_pasada_cortada_a_mitad_no_repite_lo_ya_emitido(cuenta, monkeypatch):
    ahora = datetime.now(UTC)
    set_cursor(
        avisos_outbox.CURSOR_CUENTAS, last_seen_updated=(ahora - timedelta(days=5)).isoformat()
    )
    for i in range(3):
        _lic(
            f"G1-CORTE-{i}",
            organo="Ayuntamiento de Pruebas",
            primera_extraccion=(ahora - timedelta(days=1)).isoformat(),
        )
    emitir = avisos_outbox.append_domain_event

    def cortada(tipo, agregado, *resto, **campos):
        if agregado == "G1-CORTE-2":
            raise RuntimeError("corte")
        return emitir(tipo, agregado, *resto, **campos)

    monkeypatch.setattr(avisos_outbox, "append_domain_event", cortada)
    with pytest.raises(RuntimeError):
        avisos_outbox.emitir_avisos_de_cuentas()
    monkeypatch.setattr(avisos_outbox, "append_domain_event", emitir)

    assert avisos_outbox.emitir_avisos_de_cuentas() == 1
    avisadas = [e["payload"]["id_externo"] for e in _eventos("cuenta.publicacion_nueva")]
    assert sorted(avisadas) == [f"G1-CORTE-{i}" for i in range(3)]


def test_los_vencimientos_que_no_caben_en_una_pagina_tambien_avisan(cuenta, monkeypatch):
    """La consulta no excluye lo ya avisado: sin paginar, los últimos no salían nunca."""
    monkeypatch.setattr(avisos_outbox, "LOTE_VENCIMIENTOS", 2)
    fin = (date.today() + timedelta(days=180)).isoformat()
    for i in range(5):
        _lic(f"G1-VEN-{i}", organo="Ayuntamiento de Pruebas", fecha_fin=fin)
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, fecha_extraccion) "
            "SELECT id_externo, 'Incumbente SA', '2026-09-01' FROM licitaciones"
        )

    assert avisos_outbox.emitir_vencimientos_de_cuentas() == 5
    assert avisos_outbox.emitir_vencimientos_de_cuentas() == 0


def test_una_cuenta_de_varios_organos_avisa_de_todos_y_nombra_al_cliente(tmp_db):
    """v145: el aviso sale por cualquier órgano de la cuenta, una vez.

    El titular nombra al cliente —la cuenta— y ``organo`` sigue diciendo qué
    órgano publicó: «Área de Gobierno de Economía… del Ayuntamiento de Madrid»
    no es lo que el comercial reconoce, «Ayuntamiento de Madrid» sí.
    """
    from db.repositories.cuentas import CuentasRepository

    user_id, org_id, _ = _usuario("g1-cliente@example.test")
    CuentasRepository().crear(
        organization_id=org_id,
        nombre="Ayuntamiento de Madrid",
        organos=[
            "Área de Gobierno de Economía del Ayuntamiento de Madrid",
            "Organismo Autónomo Informática del Ayuntamiento de Madrid",
        ],
        user_id=user_id,
    )
    ahora = datetime.now(UTC)
    ayer = (ahora - timedelta(days=1)).isoformat()
    set_cursor(
        avisos_outbox.CURSOR_CUENTAS, last_seen_updated=(ahora - timedelta(days=5)).isoformat()
    )
    _lic(
        "G1-MAD-1",
        organo="Organismo Autónomo Informática del Ayuntamiento de Madrid",
        primera_extraccion=ayer,
    )
    _lic(
        "G1-MAD-2",
        organo="ÁREA DE GOBIERNO DE ECONOMÍA DEL AYUNTAMIENTO DE MADRID",
        primera_extraccion=ayer,
    )
    # Un órgano que no es de la cuenta aunque se le parezca.
    _lic("G1-MAD-3", organo="Alcaldía del Ayuntamiento de Madridejos", primera_extraccion=ayer)

    assert avisos_outbox.emitir_avisos_de_cuentas() == 2

    eventos = {
        e["payload"]["id_externo"]: e["payload"] for e in _eventos("cuenta.publicacion_nueva")
    }
    assert set(eventos) == {"G1-MAD-1", "G1-MAD-2"}
    payload = eventos["G1-MAD-1"]
    assert payload["aviso_titulo"] == "Publicación nueva de Ayuntamiento de Madrid"
    assert payload["cuenta_nombre"] == "Ayuntamiento de Madrid"
    assert payload["organo"] == "Organismo Autónomo Informática del Ayuntamiento de Madrid"


@pytest.mark.parametrize(
    ("estado", "decidido_por", "vencen"),
    [
        ("pending", None, 1),
        # La regla lo separó por no saber; una persona, por saber que es otro.
        ("rejected", "auto:sin_evidencia", 1),
        ("rejected", "7", 2),
    ],
)
def test_la_republicacion_ted_pendiente_no_avisa_dos_veces_del_vencimiento(
    cuenta, estado, decidido_por, vencen
):
    """El aviso TED sin decidir cuya canónica adjudica a la misma empresa es el mismo contrato."""
    from db.repositories.cuentas import CuentasRepository

    _user_id, org_id = cuenta
    fin = (date.today() + timedelta(days=180)).isoformat()
    for id_externo in ("ted:10-2026", "ted:11-2026"):
        _lic(id_externo, organo="Ayuntamiento de Pruebas", fecha_fin=fin, fuente="ted")
    with connect() as c:
        for id_externo in ("ted:10-2026", "ted:11-2026"):
            c.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, fecha_extraccion) "
                "VALUES (%s, 'Incumbente SA', '2026-09-01')",
                (id_externo,),
            )
        c.execute(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, confianza, status, clave_match, resolved_by) "
            "VALUES ('ted:11-2026', 'ted:10-2026', 0.8, %s, 'test', %s)",
            (estado, decidido_por),
        )

    assert avisos_outbox.emitir_vencimientos_de_cuentas() == vencen
    avisados = {e["payload"]["id_externo"] for e in _eventos("cuenta.vencimiento_proximo")}
    assert avisados == ({"ted:10-2026", "ted:11-2026"} if vencen == 2 else {"ted:10-2026"})
    (fila,) = CuentasRepository().resumen(org_id, meses_vencimiento=12)
    assert fila["vencen"] == vencen


def _duplicado_confirmado(licitacion_id: str, canonical_id: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, confianza, status, clave_match) "
            "VALUES (%s, %s, 1.0, 'confirmed', 'test')",
            (licitacion_id, canonical_id),
        )


def test_los_avisos_de_cuenta_salen_del_mismo_universo_que_la_ficha(cuenta):
    """Ni el censo regional ni los duplicados confirmados avisan.

    La ficha y el resumen cuentan sobre el universo analítico sin duplicados;
    un aviso de algo que la ficha no enseña manda al comercial a buscar un
    expediente que no está. ``pscp_observed`` es el censo entero de Cataluña,
    de cualquier materia, y un duplicado confirmado es el mismo contrato otra
    vez. Una fila sin universo es legado del radar y sí cuenta.
    """
    ahora = datetime.now(UTC)
    ayer = (ahora - timedelta(days=1)).isoformat()
    set_cursor(
        avisos_outbox.CURSOR_CUENTAS, last_seen_updated=(ahora - timedelta(days=5)).isoformat()
    )
    organo = "Ayuntamiento de Pruebas"
    fin = (date.today() + timedelta(days=180)).isoformat()
    _lic("G1-U-TEC", organo=organo, primera_extraccion=ayer, universo="technology_observed")
    _lic("G1-U-LEGADO", organo=organo, primera_extraccion=ayer)
    _lic("G1-U-PSCP", organo=organo, primera_extraccion=ayer, universo="pscp_observed")
    _lic("G1-U-DUP", organo=organo, primera_extraccion=ayer)
    _duplicado_confirmado("G1-U-DUP", "G1-U-TEC")
    _lic("G1-V-TEC", organo=organo, fecha_fin=fin, primera_extraccion="2025-01-01T00:00:00+00:00")
    _lic(
        "G1-V-PSCP",
        organo=organo,
        fecha_fin=fin,
        primera_extraccion="2025-01-01T00:00:00+00:00",
        universo="pscp_observed",
    )
    _lic("G1-V-DUP", organo=organo, fecha_fin=fin, primera_extraccion="2025-01-01T00:00:00+00:00")
    _duplicado_confirmado("G1-V-DUP", "G1-V-TEC")
    with connect() as c:
        for id_externo in ("G1-V-TEC", "G1-V-PSCP", "G1-V-DUP"):
            c.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, fecha_extraccion) "
                "VALUES (%s, 'Incumbente SA', '2026-09-01')",
                (id_externo,),
            )

    assert avisos_outbox.emitir_avisos_de_cuentas() == 2
    assert avisos_outbox.emitir_vencimientos_de_cuentas() == 1

    publicadas = {e["payload"]["id_externo"] for e in _eventos("cuenta.publicacion_nueva")}
    assert publicadas == {"G1-U-TEC", "G1-U-LEGADO"}
    (vencimiento,) = _eventos("cuenta.vencimiento_proximo")
    assert vencimiento["payload"]["id_externo"] == "G1-V-TEC"
