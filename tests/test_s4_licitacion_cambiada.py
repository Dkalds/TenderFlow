"""Alertas de cambio en expedientes seguidos (S4.5).

Integración (``tmp_db``). ``licitaciones_history`` guardaba ``changed_fields``
desde hacía meses y solo lo leía la derivación de eventos de contrato: nadie
avisaba a quien seguía el expediente de que le habían movido el plazo.

Los tres cortes que definen «avisar bien» tienen aquí un test cada uno:
seguido → aviso con campo y valores; no seguido → nada; re-ingesta sin cambio
real → nada.
"""

from __future__ import annotations

import json

import pytest

from db.events import count_pending_events, pending_events
from services.contract_events import derive_new_events
from shared.identity import user_key_from_email

_ID = "S4-CAMBIO-1"
_ID_NO_SEGUIDO = "S4-CAMBIO-SIN-SEGUIDOR"


def _lic(id_externo: str, *, fecha_limite: str) -> None:
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, estado, fecha_limite, fecha_publicacion, fecha_extraccion) "
            "VALUES (%s, %s, 'PUB', %s, '2026-09-01', '2026-09-01')",
            (id_externo, f"Expediente {id_externo}", fecha_limite),
        )


def _historial(id_externo: str, *, snapshot: dict[str, object], changed: str) -> None:
    """Escribe la fila de historial que el upsert habría dejado tras un cambio."""
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_history "
            "(id_externo, captured_at, snapshot_json, changed_fields) "
            "VALUES (%s, %s, %s, %s)",
            (id_externo, "2026-09-05T10:00:00+00:00", json.dumps(snapshot), changed),
        )


_EMAIL_SEGUIDORA = "s4-seguidor@example.test"
_EMAIL_OTRA = "s4-seguidor-b@example.test"
# Los favoritos se siembran como las filas anteriores al backfill: solo con la
# clave que el correo de su dueña da, sin `user_id`. La consulta de seguidores
# tiene que resolverlos al id (`clave_legada_de_usuario`, v181).
_UK_SEGUIDOR = user_key_from_email(_EMAIL_SEGUIDORA, 0)


def _uid(email: str) -> int:
    from db.database import connect

    with connect() as c:
        return int(c.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()[0])


def _seguir(id_externo: str, organization_id: int, *, user_key: str = _UK_SEGUIDOR) -> None:
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_items (user_key, id_externo, created_at, organization_id) "
            "VALUES (%s, %s, '2026-09-01', %s)",
            (user_key, id_externo, organization_id),
        )


@pytest.fixture()
def base(tmp_db):
    _lic(_ID, fecha_limite="2026-12-01")
    _lic(_ID_NO_SEGUIDO, fecha_limite="2026-12-01")
    return tmp_db


@pytest.fixture()
def org_seguidora(base) -> int:
    """Organización real a la que pertenece el seguimiento.

    ``watchlist_items.organization_id`` tiene FK contra ``organizations`` desde
    la revisión v64; el ``organization_id=1`` literal que traía este fichero
    solo se sostenía porque la suite jamás había corrido contra Postgres. Los
    dos tests de oportunidades que hay más abajo ya creaban usuario y
    organización de verdad — esta fixture es ese mismo patrón para los que
    siguen el expediente por favoritos.
    """
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    user_id = create_user(
        email=_EMAIL_SEGUIDORA,
        password_hash="test-hash",  # pragma: allowlist secret
        display_name="Seguidora",
    )
    return int(OrganizationRepository().ensure_personal_organization(user_id)["id"])


def _eventos_de_cambio() -> list[dict[str, object]]:
    return [e for e in pending_events() if e["event_type"] == "licitacion.cambiada"]


def test_un_cambio_de_fecha_limite_en_expediente_seguido_genera_evento(org_seguidora):
    _seguir(_ID, org_seguidora)
    _historial(_ID, snapshot={"fecha_limite": "2026-11-01"}, changed="fecha_limite")

    derive_new_events()

    eventos = _eventos_de_cambio()
    assert len(eventos) == 1
    payload = eventos[0]["payload"]
    assert payload["id_externo"] == _ID
    assert payload["changed_fields"] == ["fecha_limite"]
    assert payload["valores"]["fecha_limite"] == {
        "antes": "2026-11-01",
        "despues": "2026-12-01",
    }
    # El favorito se sembró sólo con la clave; el seguidor sale con su id.
    assert payload["seguidores"] == [
        {"organization_id": org_seguidora, "user_id": _uid(_EMAIL_SEGUIDORA)}
    ]


def test_un_favorito_legado_cuya_clave_no_es_de_nadie_no_avisa(org_seguidora):
    """Sin usuario detrás de la clave no hay bandeja que lea el aviso."""
    _seguir(_ID, org_seguidora, user_key="uk-huerfana")
    _historial(_ID, snapshot={"fecha_limite": "2026-11-01"}, changed="fecha_limite")

    derive_new_events()

    assert _eventos_de_cambio() == []


def test_el_despachador_escribe_la_alerta_in_app_con_campo_y_valores(org_seguidora):
    """Criterio de S4.5: el seguidor ve QUÉ cambió y a QUÉ, no un «algo cambió»."""
    from db.database import connect
    from scheduler.jobs import event_dispatch

    _seguir(_ID, org_seguidora)
    _historial(_ID, snapshot={"fecha_limite": "2026-11-01"}, changed="fecha_limite")
    derive_new_events()
    event_dispatch.dispatch_pending()

    # El favorito legado se resolvió a su id: la alerta cae en su bandeja.
    with connect() as c:
        alertas = [
            {"licitacion_id": fila[0], "body": fila[1]}
            for fila in c.execute(
                "SELECT licitacion_id, body FROM user_notifications "
                "WHERE user_id = %s AND organization_id = %s",
                (_uid(_EMAIL_SEGUIDORA), org_seguidora),
            ).fetchall()
        ]
    assert len(alertas) == 1
    assert alertas[0]["licitacion_id"] == _ID
    assert "fecha_limite" in alertas[0]["body"]
    assert "2026-11-01" in alertas[0]["body"]
    assert "2026-12-01" in alertas[0]["body"]


def test_dos_organizaciones_que_siguen_el_expediente_reciben_cada_una_su_evento(org_seguidora):
    """Un evento sin dueño con los seguidores de todas hacía que el webhook de
    una organización recibiera quién seguía el expediente en las demás."""
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    otro = create_user(
        email=_EMAIL_OTRA,
        password_hash="test-hash",  # pragma: allowlist secret
        display_name="Otra",
    )
    org_b = int(OrganizationRepository().ensure_personal_organization(otro)["id"])
    _seguir(_ID, org_seguidora)
    _seguir(_ID, org_b, user_key=user_key_from_email(_EMAIL_OTRA, otro))
    _historial(_ID, snapshot={"fecha_limite": "2026-11-01"}, changed="fecha_limite")

    derive_new_events()

    eventos = _eventos_de_cambio()
    assert sorted(e["organization_id"] for e in eventos) == sorted([org_seguidora, org_b])
    for evento in eventos:
        organizaciones = {s["organization_id"] for s in evento["payload"]["seguidores"]}
        assert organizaciones == {evento["organization_id"]}


def test_los_seguidores_del_lote_salen_de_una_sola_consulta(
    org_seguidora, monkeypatch: pytest.MonkeyPatch
):
    """Uno sigue como favorito, otro como oportunidad: cada evento lleva los
    suyos, y la base se consulta una vez y solo por lo que cambió de verdad."""
    from db.database import connect
    from services import contract_events

    en_pursuit = "S4-CAMBIO-PURSUIT"
    sin_cambio_real = "S4-CAMBIO-IGUAL"
    for id_externo in (en_pursuit, sin_cambio_real):
        _lic(id_externo, fecha_limite="2026-12-01")
    user_id = _uid(_EMAIL_SEGUIDORA)
    _seguir(_ID, org_seguidora)
    _seguir(sin_cambio_real, org_seguidora)
    with connect() as c:
        c.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, responsible_user_id, "
            " status, created_at, updated_at, version) "
            "VALUES (%s, %s, %s, 'identified', '2026-09-01', '2026-09-01', 1)",
            (org_seguidora, en_pursuit, user_id),
        )
    for id_externo in (_ID, _ID_NO_SEGUIDO, en_pursuit):
        _historial(id_externo, snapshot={"fecha_limite": "2026-11-01"}, changed="fecha_limite")
    _historial(sin_cambio_real, snapshot={"fecha_limite": "2026-12-01"}, changed="fecha_limite")

    consultas: list[set[str]] = []
    real = contract_events.seguidores_de_licitaciones
    monkeypatch.setattr(
        contract_events,
        "seguidores_de_licitaciones",
        lambda ids: consultas.append(set(ids)) or real(ids),
    )

    derive_new_events()

    assert consultas == [{_ID, _ID_NO_SEGUIDO, en_pursuit}]
    assert {e["aggregate_id"]: e["payload"]["seguidores"] for e in _eventos_de_cambio()} == {
        _ID: [{"organization_id": org_seguidora, "user_id": user_id}],
        en_pursuit: [{"organization_id": org_seguidora, "user_id": user_id}],
    }


def test_una_reingesta_no_retrasa_el_aviso_que_llega_detras(org_seguidora):
    """Una llamada vacía la cola aunque ocupe varios lotes."""
    _seguir(_ID, org_seguidora)
    for _ in range(3):
        _historial(_ID_NO_SEGUIDO, snapshot={"descripcion": None}, changed="descripcion")
    _historial(_ID, snapshot={"fecha_limite": "2026-11-01"}, changed="fecha_limite")

    derive_new_events(batch_size=1)

    assert [e["aggregate_id"] for e in _eventos_de_cambio()] == [_ID]


def test_un_lote_lleno_deja_en_el_log_lo_que_queda_pendiente(base, monkeypatch: pytest.MonkeyPatch):
    """Sin presupuesto se procesa un solo lote: el resto espera a la llamada
    siguiente y tiene que verse cuánto es."""
    import structlog
    from structlog.testing import capture_logs

    # El del módulo puede venir atado a la configuración de otro test, y ese
    # `capture_logs` no lo ve.
    monkeypatch.setattr("services.contract_events.log", structlog.get_logger())
    for _ in range(3):
        _historial(_ID, snapshot={"fecha_limite": "2026-11-01"}, changed="fecha_limite")

    def _pendientes(batch_size: int) -> list[int]:
        with capture_logs() as logs:
            derive_new_events(batch_size=batch_size, presupuesto_s=0)
        return [e["pendientes"] for e in logs if e["event"] == "contract_events_pendientes"]

    assert _pendientes(1) == [2]
    # El lote que se llena justo con lo último no avisa: no queda nada.
    assert _pendientes(2) == []
    assert _pendientes(2) == []


def test_un_cambio_en_expediente_no_seguido_no_genera_evento(base):
    _historial(_ID_NO_SEGUIDO, snapshot={"fecha_limite": "2026-11-01"}, changed="fecha_limite")

    derive_new_events()

    assert _eventos_de_cambio() == []


def test_una_reingesta_sin_cambio_real_no_genera_evento(org_seguidora):
    """``values_equal``: el snapshot dice que cambió pero los valores son el
    mismo número con otra representación (float4 contra float8)."""
    _seguir(_ID, org_seguidora)
    _historial(_ID, snapshot={"fecha_limite": "2026-12-01"}, changed="fecha_limite")

    derive_new_events()

    assert _eventos_de_cambio() == []


def test_los_retoques_de_redaccion_no_despiertan_a_nadie(org_seguidora):
    """``titulo`` y ``descripcion`` no están en los campos seguidos: un cambio
    editorial no es una novedad del expediente."""
    _seguir(_ID, org_seguidora)
    _historial(_ID, snapshot={"titulo": "Título anterior"}, changed="titulo")

    derive_new_events()

    assert _eventos_de_cambio() == []


def test_el_cursor_evita_releer_el_historial_entero(org_seguidora):
    """Criterio de S4.5: el productor va sobre el cursor de ``contract_events``.

    Una segunda pasada sin filas nuevas no vuelve a emitir el mismo aviso.
    """
    _seguir(_ID, org_seguidora)
    _historial(_ID, snapshot={"fecha_limite": "2026-11-01"}, changed="fecha_limite")

    derive_new_events()
    pendientes_tras_la_primera = count_pending_events()
    derive_new_events()

    assert count_pending_events() == pendientes_tras_la_primera


def test_una_oportunidad_abierta_cuenta_como_seguimiento(base):
    """No hace falta tener el expediente en favoritos: si es una oportunidad
    viva de la organización, su responsable quiere enterarse."""
    from db.database import connect
    from db.users import create_user

    user_id = create_user(
        email="s4-cambio@example.test",
        password_hash="test-hash",  # pragma: allowlist secret
        display_name="Responsable",
    )
    from db.repositories.organizations import OrganizationRepository

    org_id = int(OrganizationRepository().ensure_personal_organization(user_id)["id"])
    with connect() as c:
        c.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, responsible_user_id, "
            " status, created_at, updated_at, version) "
            "VALUES (%s, %s, %s, 'identified', '2026-09-01', '2026-09-01', 1)",
            (org_id, _ID, user_id),
        )
    _historial(_ID, snapshot={"estado": "EV"}, changed="estado")

    derive_new_events()

    eventos = _eventos_de_cambio()
    assert len(eventos) == 1
    seguidores = eventos[0]["payload"]["seguidores"]
    assert any(s["organization_id"] == org_id for s in seguidores)


def test_una_oportunidad_terminal_ya_no_sigue_el_expediente(base):
    from db.database import connect
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    user_id = create_user(
        email="s4-cambio-perdida@example.test",
        password_hash="test-hash",  # pragma: allowlist secret
        display_name="Responsable",
    )
    org_id = int(OrganizationRepository().ensure_personal_organization(user_id)["id"])
    with connect() as c:
        c.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, responsible_user_id, "
            " status, created_at, updated_at, version) "
            "VALUES (%s, %s, %s, 'lost', '2026-09-01', '2026-09-01', 1)",
            (org_id, _ID, user_id),
        )
    _historial(_ID, snapshot={"estado": "EV"}, changed="estado")

    derive_new_events()

    assert _eventos_de_cambio() == []
