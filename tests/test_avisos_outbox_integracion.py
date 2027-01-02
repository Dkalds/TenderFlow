"""Despachador cableado y avisos del outbox contra Postgres.

Complementa a ``test_event_dispatch_cableado.py`` y ``test_avisos_outbox.py``, que prueban la
política sin BD: aquí se prueba el SQL —la caducidad, la identidad por ``source_hash``, el
cruce de cuentas por órgano plegado y la lectura del digest con ``entry_id`` negativo—.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest

from db.database import connect, get_cursor, set_cursor
from db.events import (
    append_domain_event,
    caducar_pendientes,
    claim_channel,
    count_pending_events,
    get_events_by_type,
    mark_dispatched,
    pending_events,
)
from db.repositories.cuentas import CuentasRepository
from db.repositories.watchlist import WatchlistRepository
from scheduler.jobs import event_dispatch
from services import avisos_outbox
from services.notifications import get_user_alerts
from shared.identity import user_key_from_email
from tests.semilla_ficha import duplicado
from tests.usuarios import crear_miembro, crear_usuario_con_organizacion

_ID = "G1-EXP-1"
_FIN = (date.today() + timedelta(days=180)).isoformat()


def _hace(**tiempo: float) -> str:
    return (datetime.now(UTC) - timedelta(**tiempo)).isoformat()


def _lic(id_externo: str, *, adjudicada: bool = False, **campos: Any) -> None:
    """Un expediente publicado hoy."""
    fila = {
        "id_externo": id_externo,
        "titulo": f"Expediente {id_externo}",
        "estado": "PUB",
        "organo_contratacion": "Ayuntamiento de Pruebas",
        "fecha_publicacion": _hace()[:10],
        "fecha_extraccion": "2025-01-01",
        "primera_extraccion": "2025-01-01T00:00:00+00:00",
        "fuente": "placsp",
        **campos,
    }
    with connect() as c:
        c.execute(
            f"INSERT INTO licitaciones ({', '.join(fila)}) VALUES ({', '.join(['%s'] * len(fila))})",  # noqa: S608 -- columnas fijadas por el test, valores parametrizados
            tuple(fila.values()),
        )
        if adjudicada:
            c.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, fecha_extraccion) "
                "VALUES (%s, 'Incumbente SA', '2026-09-01')",
                (id_externo,),
            )


def _seguir(email: str, user_id: int, org_id: int, *, id_externo: str = _ID) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_items (user_key, user_id, id_externo, created_at, "
            " organization_id) VALUES (%s, %s, %s, '2026-09-01', %s)",
            (user_key_from_email(email, user_id), user_id, id_externo, org_id),
        )


def _documento(tipo: str, uri: str, source_hash: str) -> int:
    with connect() as c:
        row = c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri, status, created_at, "
            " updated_at, source_hash) "
            "VALUES (%s, %s, %s, 'pending', '2026-09-19', '2026-09-19', %s) RETURNING id",
            (_ID, tipo, uri, source_hash),
        ).fetchone()
    return int(row[0])


def _payloads(tipo: str) -> list[dict[str, Any]]:
    return [e["payload"] for e in get_events_by_type(tipo)]


@pytest.fixture()
def correo(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Ni SMTP ni webhooks ni señal de caché: sólo lo que queda en la BD."""
    envio = MagicMock(return_value=True)
    monkeypatch.setattr("observability.alerts.enviar_email_transaccional", envio)
    monkeypatch.setattr(event_dispatch, "_canal_webhook", lambda _e, _s: 0)
    monkeypatch.setattr(event_dispatch, "_canal_cache", lambda: None)
    return envio


def _creada(n: int, *, hace_horas: int = 0) -> int:
    event_id = append_domain_event(
        "pursuit.created",
        n,
        "pursuit",
        {"pursuit_id": n, "licitacion_id": f"G1-{n}", "organization_id": 7},
        organization_id=7,
    )
    if hace_horas:
        with connect() as c:
            c.execute(
                "UPDATE domain_events SET created_at = %s WHERE id = %s",
                (_hace(hours=hace_horas), event_id),
            )
    return event_id


def test_caducar_pendientes_solo_toca_lo_anterior_al_corte(tmp_db):
    _creada(1, hace_horas=72)
    _creada(2)

    corte = _hace(hours=48)
    assert caducar_pendientes(corte) == {"pursuit.created": 1}
    assert count_pending_events() == 1
    # Idempotente: lo ya caducado no vuelve a contar.
    assert caducar_pendientes(corte) == {}


def test_caducar_reabre_el_lease_vencido_salvo_que_ya_sea_viejo(tmp_db):
    """Lo que un proceso muerto dejó a medias vuelve a la cola en la pasada del
    despachador, pero sujeto a la misma antigüedad máxima que el resto."""
    reciente, viejo = _creada(1), _creada(2, hace_horas=72)
    for event_id in (reciente, viejo):
        assert claim_channel(event_id, "webhook")
        assert mark_dispatched(event_id)
    with connect() as c:
        c.execute("UPDATE domain_event_dispatches SET lease_until = %s", (_hace(minutes=10),))
    assert count_pending_events() == 0

    assert caducar_pendientes(_hace(hours=48)) == {"pursuit.created": 1}

    assert [e["id"] for e in pending_events()] == [reciente]


def test_la_cola_acumulada_no_se_entrega_y_lo_reciente_si(tmp_db, correo, monkeypatch):
    _creada(1, hace_horas=24 * 10)
    reciente = _creada(2)
    repartidos: list[int] = []
    monkeypatch.setattr(
        event_dispatch, "_canal_webhook", lambda evento, _s: repartidos.append(evento["id"]) or 1
    )

    resultado = event_dispatch.dispatch_pending(max_age_hours=48)

    assert resultado.caducados == 1
    assert resultado.procesados == 1
    assert repartidos == [reciente]
    assert count_pending_events() == 0


@pytest.mark.parametrize(("hace_horas", "por_webhook"), [(47, True), (49, False)])
def test_lo_que_no_caduca_deja_de_salir_por_webhook_al_pasar_la_antiguedad_maxima(
    tmp_db, monkeypatch, hace_horas, por_webhook
):
    """La campana y el correo de una alerta salen aunque sea tarde; el webhook, no."""
    event_id = append_domain_event(
        "watchlist_rule.matched",
        5,
        "watchlist_rule",
        {"rule_id": 5, "user_key": "clave", "total_matches": 1, "licitaciones": ["L1"]},
        organization_id=7,
    )
    with connect() as c:
        c.execute(
            "UPDATE domain_events SET created_at = %s WHERE id = %s",
            (_hace(hours=hace_horas), event_id),
        )
    canales: list[str] = []
    monkeypatch.setattr(
        event_dispatch, "_despachar_canal", lambda canal, *_resto: canales.append(canal)
    )

    assert event_dispatch.dispatch_pending(max_age_hours=48).procesados == 1

    assert canales == ["in_app", "digest", *(["webhook"] if por_webhook else [])]
    assert count_pending_events() == 0


@pytest.fixture()
def seguidora(tmp_db) -> tuple[int, int]:
    """``(user_id, org_id)`` de quien sigue el expediente, con el cursor de documentos a cero."""
    user_id, org_id = crear_usuario_con_organizacion("g1-seguidora@example.test")
    _lic(_ID)
    _seguir("g1-seguidora@example.test", user_id, org_id)
    set_cursor(avisos_outbox.CURSOR_DOCUMENTOS, last_entry_id="0")
    return user_id, org_id


def test_un_pliego_con_el_token_rotado_no_es_un_documento_nuevo(seguidora):
    """La misma huella con otra URL es el mismo pliego, y el aviso sería ruido diario."""
    primero = _documento("legal", "https://x/pcap?t=1", "H1")
    set_cursor(avisos_outbox.CURSOR_DOCUMENTOS, last_entry_id=str(primero))
    _documento("additional", "https://x/pcap?t=2", "H1")
    nuevo = _documento("technical", "https://x/ppt?t=1", "H2")

    assert avisos_outbox.emitir_documentos_nuevos() == 1

    (payload,) = _payloads("licitacion.documento_nuevo")
    assert (payload["documento_id"], payload["tipo"]) == (nuevo, "technical")
    # Segunda pasada sin nada nuevo: no repite.
    assert avisos_outbox.emitir_documentos_nuevos() == 0


def test_el_documento_nuevo_llega_a_la_campana_y_al_digest(seguidora, correo):
    user_id, org_id = seguidora
    _documento("technical", "https://x/ppt", "H9")
    avisos_outbox.emitir_documentos_nuevos()

    event_dispatch.dispatch_pending()

    (alerta,) = get_user_alerts(organization_id=org_id, user_id=user_id)
    assert alerta["title"].startswith("Documento nuevo: Pliego técnico (PPT)")
    # Por defecto `daily`: una línea en el digest, con el evento cruzado.
    (fila,) = WatchlistRepository().load_pending_digests("daily")
    assert int(fila["entry_id"]) < 0
    assert fila["evento_tipo"] == "licitacion.documento_nuevo"
    correo.assert_not_called()


def test_dos_seguidores_del_mismo_expediente_tienen_su_linea_de_digest(seguidora, correo):
    """El único de ``pending_digests`` es (entry_id, licitacion_id): con un
    ``entry_id`` por evento el segundo seguidor se perdería en silencio."""
    otro = crear_miembro(seguidora[1], "g1-otro@example.test")
    _seguir("g1-otro@example.test", otro, seguidora[1])
    _documento("legal", "https://x/pcap", "H7")
    avisos_outbox.emitir_documentos_nuevos()

    event_dispatch.dispatch_pending()

    destinatarios = {
        str(f["recipient_email"]) for f in WatchlistRepository().load_pending_digests("daily")
    }
    assert destinatarios == {"g1-seguidora@example.test", "g1-otro@example.test"}


def test_un_basado_nuevo_del_marco_que_sigues_avisa_una_vez(seguidora, correo):
    user_id, org_id = seguidora
    ayer = _hace(days=1)
    for ident, campos in {
        "ted:NUEVO": {"marco_ref": _ID, "primera_extraccion": ayer, "titulo": "Licencias"},
        "ted:VISTO-HACE-UN-MES": {"marco_ref": _ID, "primera_extraccion": _hace(days=30)},
        # Una carga de histórico: recién visto, pero de hace un año.
        "ted:HISTORICO": {
            "marco_ref": _ID,
            "primera_extraccion": ayer,
            "fecha_publicacion": _hace(days=365)[:10],
        },
        "ted:MARCO-AJENO": {},
        "ted:DE-OTRO": {"marco_ref": "ted:MARCO-AJENO", "primera_extraccion": ayer},
    }.items():
        _lic(ident, fuente="ted", **campos)

    assert avisos_outbox.emitir_basados_nuevos() == 1
    (payload,) = _payloads("licitacion.cambiada")
    assert (payload["id_externo"], payload["basado_id"]) == (_ID, "ted:NUEVO")
    assert payload["organization_id"] == org_id
    # La ventana lo vuelve a leer en cada pasada.
    assert avisos_outbox.emitir_basados_nuevos() == 0

    event_dispatch.dispatch_pending()
    (alerta,) = get_user_alerts(organization_id=org_id, user_id=user_id)
    assert alerta["title"].startswith("Contrato basado nuevo")
    assert alerta["body"] == "Licencias"
    (linea,) = WatchlistRepository().load_pending_digests("daily")
    assert linea["licitacion_id"] == _ID


def test_un_basado_que_despues_se_empareja_con_su_fila_de_placsp_no_avisa_otra_vez(seguidora):
    _lic("ted:BASADO", fuente="ted", marco_ref=_ID, primera_extraccion=_hace(days=1))
    assert avisos_outbox.emitir_basados_nuevos() == 1

    _lic("BASADO", primera_extraccion=_hace())
    duplicado("ted:BASADO", "BASADO", "confirmed")
    assert avisos_outbox.emitir_basados_nuevos() == 0


@pytest.mark.parametrize("compartido", [_ID, "OTRO-MARCO"])
def test_un_basado_que_cita_dos_marcos_avisa_una_vez_a_quien_sigue_cualquiera(
    seguidora, compartido
):
    user_id, org_id = seguidora
    otro = crear_miembro(org_id, "g1-otro@example.test")
    _lic("OTRO-MARCO")
    _seguir("g1-otro@example.test", otro, org_id, id_externo="OTRO-MARCO")
    with connect() as c:
        c.execute(
            "UPDATE watchlist_items SET visibility = CASE WHEN id_externo = %s "
            "THEN 'organization' ELSE 'private' END",
            (compartido,),
        )
    _lic("ted:BASADO", fuente="ted", marco_ref=_ID, primera_extraccion=_hace(days=6))
    _lic("pscp:BASADO", fuente="pscp", marco_ref="OTRO-MARCO", primera_extraccion=_hace(days=2))
    duplicado("ted:BASADO", "pscp:BASADO", "confirmed")

    assert avisos_outbox.emitir_basados_nuevos() == 1
    (payload,) = _payloads("licitacion.cambiada")
    assert {s["user_id"] for s in payload["seguidores"]} == {user_id, otro}
    # Sale al webhook del equipo: nombra el marco compartido, no el favorito privado.
    assert (payload["id_externo"], payload.get("personal")) == (compartido, None)

    # Un enlace sale de la ventana antes que el otro, y el aviso pudo ir por ese.
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET primera_extraccion = %s WHERE id_externo = 'ted:BASADO'",
            (_hace(days=8),),
        )
    assert avisos_outbox.emitir_basados_nuevos() == 0


@pytest.mark.parametrize("solo_la_duplicada", [True, False])
def test_avisa_a_quien_sigue_cualquier_fila_del_marco(tmp_db, solo_la_duplicada):
    """La que enseña el producto es la de PLACSP, pero se pudo seguir antes la de TED."""
    ana, org_id = crear_usuario_con_organizacion("g1-ana@example.test")
    luis = crear_miembro(org_id, "g1-luis@example.test")
    _lic(_ID)
    _lic("ted:MARCO", fuente="ted")
    duplicado("ted:MARCO", _ID, "confirmed")
    _seguir("g1-ana@example.test", ana, org_id, id_externo="ted:MARCO")
    if not solo_la_duplicada:
        _seguir("g1-luis@example.test", luis, org_id)
    _lic("ted:BASADO", fuente="ted", marco_ref="ted:MARCO", primera_extraccion=_hace(days=1))

    # Un aviso para la organización, aunque se sigan las dos filas.
    assert avisos_outbox.emitir_basados_nuevos() == 1
    (payload,) = _payloads("licitacion.cambiada")
    assert payload["id_externo"] == _ID
    esperados = {ana} if solo_la_duplicada else {ana, luis}
    assert {s["user_id"] for s in payload["seguidores"]} == esperados


@pytest.fixture()
def cuenta(tmp_db) -> tuple[int, int]:
    """Quien sigue al «Ayuntamiento de Pruebas», con el cursor de publicaciones a cinco días."""
    user_id, org_id = crear_usuario_con_organizacion("g1-comercial@example.test")
    CuentasRepository().follow(
        organization_id=org_id, organo_nombre="Ayuntamiento de Pruebas", user_id=user_id
    )
    set_cursor(avisos_outbox.CURSOR_CUENTAS, last_seen_updated=_hace(days=5))
    return user_id, org_id


def test_publicacion_nueva_de_una_cuenta_seguida(cuenta):
    user_id, org_id = cuenta
    ayer = _hace(days=1)
    # Otra grafía del mismo órgano: el plegado de los dos lados es el mismo.
    _lic("G1-CTA-1", organo_contratacion="  AYUNTAMIENTO DE PRUEBAS ", primera_extraccion=ayer)
    _lic("G1-CTA-VIEJA", primera_extraccion=_hace(days=10))
    _lic("G1-OTRO", organo_contratacion="Diputación Ajena", primera_extraccion=ayer)

    assert avisos_outbox.emitir_avisos_de_cuentas() == 1

    (payload,) = _payloads("cuenta.publicacion_nueva")
    assert payload["id_externo"] == "G1-CTA-1"
    assert [s["user_id"] for s in payload["seguidores"]] == [user_id]
    assert payload["organization_id"] == org_id


@pytest.mark.parametrize("fuente", ["placsp_consultas", "placsp", "ted"])
def test_lo_antiguo_no_avisa_al_ingerirlo_por_primera_vez(cuenta, fuente):
    """La cola de fallos, una carga a mano o la primera página de consultas traen histórico."""
    ingerida = {"primera_extraccion": _hace(hours=2), "fuente": fuente}
    set_cursor(avisos_outbox.CURSOR_CUENTAS, last_seen_updated=_hace(hours=4))
    hace_90 = _hace(days=90)[:10]
    # Más vieja que el cursor y aun así reciente: el feed publica a rachas.
    hace_10 = _hace(days=10)[:10]
    _lic("G1-VIEJA", fecha_publicacion=hace_90, **ingerida)
    _lic("G1-CERRADA", fecha_publicacion=hace_90, fecha_limite=hace_10, **ingerida)
    _lic("G1-SIN-FECHAS", fecha_publicacion=None, **ingerida)
    _lic("G1-RECIENTE", fecha_publicacion=hace_10, **ingerida)
    # Llega tarde, pero aún se puede presentar oferta.
    en_plazo = _hace(days=-5)[:10]
    _lic("G1-EN-PLAZO", fecha_publicacion=hace_90, fecha_limite=en_plazo, **ingerida)
    assert avisos_outbox.emitir_avisos_de_cuentas() == 2

    avisadas = {p["id_externo"] for p in _payloads("cuenta.publicacion_nueva")}
    assert avisadas == {"G1-RECIENTE", "G1-EN-PLAZO"}


def test_un_anuncio_previo_sin_fecha_avisa_por_la_marca_de_la_fuente(cuenta):
    """PSCP publica el previo sin fecha de publicación: solo su marca dice que es de hoy."""
    set_cursor(avisos_outbox.CURSOR_CUENTAS, last_seen_updated=_hace(hours=4))
    for id_externo, dias in (("G1-PREVIO", 1), ("G1-PREVIO-VIEJO", 168)):
        _lic(
            id_externo,
            primera_extraccion=_hace(hours=2),
            fuente="pscp",
            fecha_publicacion=None,
            fecha_actualizacion_fuente=_hace(days=dias),
        )

    assert avisos_outbox.emitir_avisos_de_cuentas() == 1
    (payload,) = _payloads("cuenta.publicacion_nueva")
    assert payload["id_externo"] == "G1-PREVIO"


def test_vencimiento_a_seis_meses_de_una_cuenta_una_sola_vez(cuenta):
    _lic("G1-CTA-FIN", fecha_fin=_FIN, adjudicada=True)
    _lic("G1-CTA-LEJOS", fecha_fin="2030-01-01", adjudicada=True)

    assert avisos_outbox.emitir_vencimientos_de_cuentas() == 1
    assert avisos_outbox.emitir_vencimientos_de_cuentas() == 0

    (payload,) = _payloads("cuenta.vencimiento_proximo")
    assert payload["id_externo"] == "G1-CTA-FIN"
    assert payload["fecha_fin"] == _FIN


def test_un_empate_partido_entre_paginas_no_pierde_publicaciones(cuenta, monkeypatch):
    """Las filas de un mismo chunk de la ingesta comparten ``primera_extraccion``: con un
    cursor ``>`` estricto, la página llena en medio del empate dejaría el resto sin avisar."""
    monkeypatch.setattr(avisos_outbox, "LOTE_PUBLICACIONES", 2)
    ahora = datetime.now(UTC)
    ayer = _hace(days=1)
    ids = [f"G1-EMP-{i}" for i in range(5)]
    for id_externo in ids:
        _lic(id_externo, primera_extraccion=ayer)

    assert avisos_outbox.emitir_avisos_de_cuentas(ahora) == 5
    assert avisos_outbox.emitir_avisos_de_cuentas() == 0

    assert sorted(p["id_externo"] for p in _payloads("cuenta.publicacion_nueva")) == ids
    cursor = get_cursor(avisos_outbox.CURSOR_CUENTAS)
    assert cursor is not None
    assert cursor["last_seen_updated"] >= (ahora - avisos_outbox.MARGEN_COMMIT_CUENTAS).isoformat()


def test_una_pasada_cortada_a_mitad_no_repite_lo_ya_emitido(cuenta, monkeypatch):
    ids = [f"G1-CORTE-{i}" for i in range(3)]
    for id_externo in ids:
        _lic(id_externo, primera_extraccion=_hace(days=1))
    emitir = avisos_outbox.append_domain_event

    def cortada(tipo, agregado, *resto, **campos):
        if agregado == ids[-1]:
            raise RuntimeError("corte")
        return emitir(tipo, agregado, *resto, **campos)

    with monkeypatch.context() as m:
        m.setattr(avisos_outbox, "append_domain_event", cortada)
        with pytest.raises(RuntimeError):
            avisos_outbox.emitir_avisos_de_cuentas()

    assert avisos_outbox.emitir_avisos_de_cuentas() == 1
    assert sorted(p["id_externo"] for p in _payloads("cuenta.publicacion_nueva")) == ids


def test_los_vencimientos_que_no_caben_en_una_pagina_tambien_avisan(cuenta, monkeypatch):
    """La consulta no excluye lo ya avisado: sin paginar, los últimos no saldrían nunca."""
    monkeypatch.setattr(avisos_outbox, "LOTE_VENCIMIENTOS", 2)
    for i in range(5):
        _lic(f"G1-VEN-{i}", fecha_fin=_FIN, adjudicada=True)

    assert avisos_outbox.emitir_vencimientos_de_cuentas() == 5
    assert avisos_outbox.emitir_vencimientos_de_cuentas() == 0


def test_una_cuenta_de_varios_organos_avisa_de_todos_y_nombra_al_cliente(cuenta):
    """El titular nombra al cliente, que es lo que el comercial reconoce, y ``organo``
    sigue diciendo qué órgano publicó."""
    user_id, org_id = cuenta
    informatica = "Organismo Autónomo Informática del Ayuntamiento de Madrid"
    economia = "Área de Gobierno de Economía del Ayuntamiento de Madrid"
    CuentasRepository().crear(
        organization_id=org_id,
        nombre="Ayuntamiento de Madrid",
        organos=[economia, informatica],
        user_id=user_id,
    )
    for id_externo, organo in (
        ("G1-MAD-1", informatica),
        ("G1-MAD-2", economia.upper()),
        # Un órgano que no es de la cuenta aunque se le parezca.
        ("G1-MAD-3", "Alcaldía del Ayuntamiento de Madridejos"),
    ):
        _lic(id_externo, organo_contratacion=organo, primera_extraccion=_hace(days=1))

    assert avisos_outbox.emitir_avisos_de_cuentas() == 2

    payloads = {p["id_externo"]: p for p in _payloads("cuenta.publicacion_nueva")}
    assert set(payloads) == {"G1-MAD-1", "G1-MAD-2"}
    payload = payloads["G1-MAD-1"]
    assert payload["aviso_titulo"] == "Publicación nueva de Ayuntamiento de Madrid"
    assert payload["cuenta_nombre"] == "Ayuntamiento de Madrid"
    assert payload["organo"] == informatica


def _duplicado(
    licitacion_id: str,
    canonical_id: str,
    status: str = "confirmed",
    resolved_by: str | None = None,
) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, confianza, status, clave_match, resolved_by) "
            "VALUES (%s, %s, 0.8, %s, 'test', %s)",
            (licitacion_id, canonical_id, status, resolved_by),
        )


@pytest.mark.parametrize(
    ("estado", "decidido_por", "avisados"),
    [
        ("pending", None, {"ted:10-2026"}),
        # La regla lo separó por no saber; una persona, por saber que es otro.
        ("rejected", "auto:sin_evidencia", {"ted:10-2026"}),
        ("rejected", "7", {"ted:10-2026", "ted:11-2026"}),
    ],
)
def test_la_republicacion_ted_pendiente_no_avisa_dos_veces_del_vencimiento(
    cuenta, estado, decidido_por, avisados
):
    """El aviso TED sin decidir cuya canónica adjudica a la misma empresa es el mismo contrato."""
    for id_externo in ("ted:10-2026", "ted:11-2026"):
        _lic(id_externo, fecha_fin=_FIN, fuente="ted", adjudicada=True)
    _duplicado("ted:11-2026", "ted:10-2026", estado, decidido_por)

    assert avisos_outbox.emitir_vencimientos_de_cuentas() == len(avisados)
    assert {p["id_externo"] for p in _payloads("cuenta.vencimiento_proximo")} == avisados
    (fila,) = CuentasRepository().resumen(cuenta[1], meses_vencimiento=12)
    assert fila["vencen"] == len(avisados)


def test_los_avisos_de_cuenta_salen_del_mismo_universo_que_la_ficha(cuenta):
    """Ni lo que no es tecnología, ni los contratos que PSCP publica ya celebrados, ni los
    duplicados confirmados avisan: mandarían al comercial a buscar un expediente que la ficha
    no enseña. Una fila sin universo es legado del radar y sí cuenta.
    """
    ayer = _hace(days=1)
    _lic("G1-U-TEC", primera_extraccion=ayer, analysis_universe="technology_observed")
    _lic("G1-U-LEGADO", primera_extraccion=ayer)
    _lic("G1-U-PSCP", primera_extraccion=ayer, analysis_universe="pscp_observed")
    de_pscp = {"analysis_universe": "pscp_observed", "tecnologia": "SAP"}
    _lic("G1-U-PSCP-TEC", primera_extraccion=ayer, **de_pscp)
    _lic("G1-U-PSCP-AGR", primera_extraccion=ayer, estado="AGR", **de_pscp)
    _lic("G1-U-DUP", primera_extraccion=ayer)
    _duplicado("G1-U-DUP", "G1-U-TEC")
    _lic("G1-V-TEC", fecha_fin=_FIN, adjudicada=True)
    _lic("G1-V-PSCP", fecha_fin=_FIN, adjudicada=True, analysis_universe="pscp_observed")
    _lic("G1-V-DUP", fecha_fin=_FIN, adjudicada=True)
    _duplicado("G1-V-DUP", "G1-V-TEC")

    assert avisos_outbox.emitir_avisos_de_cuentas() == 3
    assert avisos_outbox.emitir_vencimientos_de_cuentas() == 1

    publicadas = {p["id_externo"] for p in _payloads("cuenta.publicacion_nueva")}
    assert publicadas == {"G1-U-TEC", "G1-U-LEGADO", "G1-U-PSCP-TEC"}
    (vencimiento,) = _payloads("cuenta.vencimiento_proximo")
    assert vencimiento["id_externo"] == "G1-V-TEC"
