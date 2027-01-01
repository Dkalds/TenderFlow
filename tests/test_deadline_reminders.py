"""``services/deadline_reminders.py`` contra Postgres: del favorito a la campana.

La lógica de ventanas y destinatarios, sin base, está en
``test_unit_deadline_reminders_pursuits.py``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db import connection, radar_dismissals
from db.database import connect, connect_read
from db.notifications import listar_alertas
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuits import PursuitRepository
from db.repositories.watchlist import WatchlistRepository
from db.repositories.webhooks import WebhookRepository
from db.users import deactivate_user
from scheduler.jobs import event_dispatch
from services.deadline_reminders import _notificar_favoritos, check_all_users_deadlines
from services.notifications import get_user_alerts
from services.pursuits import create_pursuit
from shared.dates import hoy_peninsular
from shared.dto import PursuitCreate
from shared.identity import user_key_from_email
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_miembro, crear_organizacion, crear_usuario_con_organizacion

_ALICE = "alice@example.test"


@pytest.fixture()
def organizacion(tmp_db: Any) -> int:
    return crear_organizacion("plazos")


@pytest.fixture()
def alice(organizacion: int) -> int:
    return crear_miembro(organizacion, _ALICE)


def _iso_in(days: float) -> str:
    """El módulo cuenta días de calendario: medio día cae hoy o mañana según la
    hora a la que corra el test, y los dos entran en la ventana de 1 día."""
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def _licitacion(id_externo: str, **fechas: str) -> None:
    base = {"fecha_limite": None, "fecha_publicacion": None}
    sembrar_licitacion(id_externo, f"Licitación {id_externo}", **{**base, **fechas})


def _favorito(
    user_id: int, organizacion: int, id_externo: str, *, visibility: str = "private", **fechas: str
) -> None:
    _licitacion(id_externo, **fechas)
    WatchlistRepository().add_item(
        user_id=user_id, id_externo=id_externo, organization_id=organizacion, visibility=visibility
    )


def _oportunidad(responsable: int, organizacion: int, id_externo: str) -> None:
    alta = PursuitCreate(
        licitacion_id=id_externo, organization_id=organizacion, responsible_user_id=responsable
    )
    create_pursuit(responsable, alta)


def _favorito_legado(
    user_id: int, correo: str, organizacion: int | None, id_externo: str, **fechas: str
) -> None:
    """Sin ``user_id`` y con la clave que da su correo. El repositorio ya no la
    permite construir, pero en producción las hay de antes de S4.3."""
    _licitacion(id_externo, **fechas)
    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_items (user_key, user_id, id_externo, organization_id) "
            "VALUES (%s, NULL, %s, %s)",
            (user_key_from_email(correo, user_id), id_externo, organizacion),
        )


def _campana(monkeypatch: pytest.MonkeyPatch, user_id: int) -> list[tuple[str, str]]:
    """``(aviso, expediente)`` de lo que el despachador lleva del outbox a la campana.

    El tipo lleva detrás el vencimiento y la organización, que aquí sobran.
    """
    monkeypatch.setattr(event_dispatch, "_canal_webhook", lambda _e, _s: 0)
    monkeypatch.setattr(event_dispatch, "_canal_cache", lambda: None)
    event_dispatch.dispatch_pending()
    return _ya_en_la_campana(user_id)


def _ya_en_la_campana(user_id: int) -> list[tuple[str, str]]:
    with connect_read() as c:
        filas = c.execute(
            "SELECT type, licitacion_id FROM user_notifications WHERE user_id = %s", (user_id,)
        ).fetchall()
    assert len(filas) == len(set(map(tuple, filas)))
    return sorted((str(f[0]).split(":")[0], str(f[1])) for f in filas)


def _claves_del_outbox() -> set[tuple[str, ...]]:
    """``(aviso, expediente, persona, organización)``; el vencimiento va en medio."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT aggregate_id FROM domain_events WHERE aggregate_type = 'recordatorio'"
        ).fetchall()
    return {(str(f[0]).split(":")[0], *str(f[0]).rsplit(":", 3)[-3:]) for f in filas}


@pytest.mark.parametrize(
    ("campo", "dias", "esperado"),
    [
        ("fecha_limite", 0.5, ["deadline_1"]),
        ("fecha_limite", 5, ["deadline_7"]),
        ("fecha_limite", 20, ["deadline_30"]),
        # `fecha_fin` es fin de contrato: su aviso es de renovación.
        ("fecha_fin", 5, ["renovacion_7"]),
        ("fecha_limite", -3, []),
    ],
)
def test_cada_fecha_avisa_en_su_ventana_mas_proxima_y_una_sola_vez(
    monkeypatch: pytest.MonkeyPatch,
    organizacion: int,
    alice: int,
    campo: str,
    dias: float,
    esperado: list[str],
) -> None:
    _favorito(alice, organizacion, "EXP-1", **{campo: _iso_in(dias)})
    en_campana = [(tipo, "EXP-1") for tipo in esperado]

    assert _notificar_favoritos([alice], {}) == len(esperado)
    assert _campana(monkeypatch, alice) == en_campana
    # Re-ejecutar no duplica: es lo que hace seguro correrlo cada día.
    assert _notificar_favoritos([alice], {}) == 0
    assert _campana(monkeypatch, alice) == en_campana


def test_si_el_reparto_se_retrasa_solo_se_pierde_el_aviso_de_un_plazo_encima(
    monkeypatch: pytest.MonkeyPatch, organizacion: int, alice: int
) -> None:
    """Lo que tiene margen no se vuelve a emitir: si no sale tarde, no sale."""
    manana, en_un_mes = (_iso_in(dias)[:10] for dias in (1, 28))
    _favorito(alice, organizacion, "EXP-ENCIMA", fecha_limite=manana, fecha_fin=en_un_mes)
    _favorito(alice, organizacion, "EXP-LEJOS", fecha_limite=en_un_mes, fecha_fin=manana)
    assert _notificar_favoritos([alice], {}) == 4
    with connect() as c:
        c.execute("UPDATE domain_events SET created_at = %s", (_iso_in(-2.5),))

    assert _campana(monkeypatch, alice) == [
        ("deadline_30", "EXP-LEJOS"),
        ("renovacion_30", "EXP-ENCIMA"),
    ]
    assert _notificar_favoritos([alice], {}) == 0


def test_cambiar_la_hora_renueva_el_aviso_pero_no_repetir_el_instante(
    monkeypatch: pytest.MonkeyPatch, organizacion: int, alice: int
) -> None:
    dia = (hoy_peninsular() + timedelta(days=1)).isoformat()
    _favorito(alice, organizacion, "EXP-HORA", fecha_limite=f"{dia}T10:00:00Z")
    assert _notificar_favoritos([alice], {}) == 1
    assert _campana(monkeypatch, alice) == [("deadline_1", "EXP-HORA")]

    for hora, nuevas in [("12:00:00+02:00", 0), ("11:00:00Z", 1), ("11:00:00Z", 0)]:
        with connect() as c:
            c.execute("UPDATE licitaciones SET fecha_limite = %s", (f"{dia}T{hora}",))
        assert _notificar_favoritos([alice], {}) == nuevas
    assert _campana(monkeypatch, alice) == [("deadline_1", "EXP-HORA")] * 2


def test_favorito_y_oportunidad_comparten_aviso_pero_cada_lote_abre_su_ficha(
    monkeypatch: pytest.MonkeyPatch, organizacion: int, alice: int
) -> None:
    _favorito(alice, organizacion, "EXP-LOTES", fecha_limite=_iso_in(3))
    with connect() as c:
        ids = {
            c.execute(
                "INSERT INTO pursuits (organization_id, licitacion_id, lote_numero, status, "
                "responsible_user_id, created_at, updated_at) VALUES "
                "(%s, 'EXP-LOTES', %s, 'identified', %s, '2026-10-01', '2026-10-01') RETURNING id",
                (organizacion, lote, alice),
            ).fetchone()[0]
            for lote in (None, "1", "2")
        }

    assert check_all_users_deadlines() == 3
    assert check_all_users_deadlines() == 0
    assert len(_campana(monkeypatch, alice)) == 3
    pagina = listar_alertas(organizacion, user_id=alice, estado="todas", limit=10, offset=0)
    assert pagina["total"] == 3
    assert {alerta["pursuit_id"] for alerta in pagina["items"]} == ids


def test_fecha_ilegible_no_rompe_el_job(
    monkeypatch: pytest.MonkeyPatch, organizacion: int, alice: int
) -> None:
    """El CHECK de v59 valida la forma ``AAAA-MM-DD``, no que la fecha exista."""
    _favorito(alice, organizacion, "EXP-5", fecha_limite="2026-13-45")
    _favorito(alice, organizacion, "EXP-6", fecha_limite=_iso_in(5))

    assert _notificar_favoritos([alice], {}) == 1
    assert _campana(monkeypatch, alice) == [("deadline_7", "EXP-6")]


def _lecturas_del_job(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Registra los SELECT del job: favoritos, licitaciones, outbox y condiciones."""
    tablas = (
        "watchlist_items",
        "licitaciones",
        "domain_events",
        "licitacion_criterios_adjudicacion",
        "licitacion_garantias",
        "licitacion_solvencia",
        "lotes",
    )
    sentencias: list[str] = []
    original = connection._PgConnAdapter.execute

    def _espia(self: Any, sql: str, params: Any = None) -> Any:
        texto = " ".join(sql.split())
        if texto.upper().startswith("SELECT") and any(tabla in texto for tabla in tablas):
            sentencias.append(texto)
        return original(self, sql, params)

    monkeypatch.setattr(connection._PgConnAdapter, "execute", _espia)
    return sentencias


def test_check_all_users_lee_por_lote_y_no_por_usuario(
    monkeypatch: pytest.MonkeyPatch, organizacion: int, alice: int
) -> None:
    """Las lecturas no crecen con el número de usuarios (era un N+1).

    Una pasada con un usuario y otra con seis más leen lo mismo. Uno de ellos
    tiene además un favorito legado. Todo se publicó hace tres días, dentro del
    horizonte del recurso: sus condiciones también se leen por lote.
    """
    en_plazo = {"fecha_limite": _iso_in(5), "fecha_publicacion": _iso_in(-3)[:10]}
    # Plazo y renovación: la primera pasada ya emite los dos tipos de evento,
    # y con ellos la idempotencia lee una vez por tipo en las dos pasadas.
    _favorito(alice, organizacion, "EXP-L0", fecha_fin=_iso_in(5), **en_plazo)
    lecturas = _lecturas_del_job(monkeypatch)

    assert check_all_users_deadlines() == 2
    con_uno = len(lecturas)

    otros = [crear_miembro(organizacion, f"lote{i}@example.test") for i in range(6)]
    for i, user_id in enumerate(otros, start=1):
        _favorito(user_id, organizacion, f"EXP-L{i}", **en_plazo)
    renovacion = {"fecha_fin": _iso_in(5), "fecha_publicacion": _iso_in(-3)[:10]}
    _favorito_legado(otros[0], "lote0@example.test", organizacion, "EXP-LEG", **renovacion)
    lecturas.clear()

    # Seis usuarios con un plazo a 5 días (solo la ventana de 7) y la renovación
    # del favorito legado; alice ya tiene los suyos.
    assert check_all_users_deadlines() == 7
    assert len(lecturas) == con_uno
    assert any("licitacion_solvencia" in s for s in lecturas), "no se leyeron las condiciones"

    con_plazo = [(f"EXP-L{i}", user_id) for i, user_id in enumerate([alice, *otros])]
    con_renovacion = [("EXP-L0", alice), ("EXP-LEG", otros[0])]
    assert _claves_del_outbox() == {
        (aviso, lic, str(user_id), str(organizacion))
        for aviso, seguidos in (("deadline_7", con_plazo), ("renovacion_7", con_renovacion))
        for lic, user_id in seguidos
    }


def test_quien_solo_tiene_favoritos_legados_tambien_recibe_el_recordatorio(
    organizacion: int, alice: int
) -> None:
    """``usuarios_con_favoritos`` solo contaba las filas con id."""
    _favorito_legado(alice, _ALICE, organizacion, "EXP-LEG", fecha_limite=_iso_in(5))

    # Por su clave: la fila sin id no aporta un usuario nulo.
    assert WatchlistRepository().usuarios_con_favoritos() == [alice]
    assert check_all_users_deadlines() == 1
    assert _claves_del_outbox() == {("deadline_7", "EXP-LEG", str(alice), str(organizacion))}


def test_el_aviso_hereda_la_organizacion_del_favorito(
    monkeypatch: pytest.MonkeyPatch, organizacion: int, alice: int
) -> None:
    """La campana lee con ámbito: un aviso sin organización existe y no lo ve nadie."""
    _favorito(alice, organizacion, "EXP-ORG", fecha_limite=_iso_in(5))
    _notificar_favoritos([alice], {})
    assert _campana(monkeypatch, alice) == [("deadline_7", "EXP-ORG")]

    (aviso,) = get_user_alerts(organization_id=organizacion, user_id=alice)
    assert (aviso["type"].split(":")[0], aviso["licitacion_id"]) == ("deadline_7", "EXP-ORG")


def test_un_favorito_legacy_sin_organizacion_no_genera_un_aviso_invisible(
    monkeypatch: pytest.MonkeyPatch, alice: int
) -> None:
    """Avisar escribiría una notificación que nadie ve y que quema su clave única;
    saltarla es reversible en cuanto el favorito tenga organización."""
    _favorito_legado(alice, _ALICE, None, "EXP-LEGACY", fecha_limite=_iso_in(5))

    assert _notificar_favoritos([alice], {}) == 0
    assert _campana(monkeypatch, alice) == []


@pytest.fixture()
def al_webhook(monkeypatch: pytest.MonkeyPatch, organizacion: int) -> list[dict[str, Any]]:
    """Los recordatorios que recibe el webhook del equipo."""
    recibidos: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "db.webhooks.entregar_firmado",
        lambda **kw: recibidos.append(json.loads(kw["body"])["data"]) or True,
    )
    WebhookRepository().create(
        name="Equipo",
        url="https://hooks.example.test/equipo",
        event_types=["plazo.*", "renovacion.*"],
        organization_id=organizacion,
    )
    return recibidos


def _pasada() -> None:
    check_all_users_deadlines()
    event_dispatch.dispatch_pending()


def _avisos(recibidos: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return sorted((d["aviso"].split(":")[0], d["id_externo"]) for d in recibidos)


def test_al_webhook_del_equipo_no_sale_lo_que_es_de_una_persona(
    organizacion: int, alice: int, al_webhook: list[dict[str, Any]]
) -> None:
    """El favorito privado y el aplazamiento se quedan en la campana de su dueña."""
    plazo = {"fecha_limite": _iso_in(5)}
    _favorito(alice, organizacion, "EXP-PRIVADO", fecha_fin=_iso_in(5), **plazo)
    _favorito(alice, organizacion, "EXP-COMPARTIDO", visibility="organization", **plazo)
    _licitacion("EXP-OPORTUNIDAD", **plazo)
    _oportunidad(alice, organizacion, "EXP-OPORTUNIDAD")
    radar_dismissals.add(
        "EXP-APLAZADO",
        user_id=alice,
        organization_id=organizacion,
        hasta=_iso_in(-1),
        accion="posponer",
    )
    _pasada()

    del_equipo = [("deadline_7", "EXP-COMPARTIDO"), ("deadline_7", "EXP-OPORTUNIDAD")]
    assert _avisos(al_webhook) == del_equipo
    assert not any("personal" in datos for datos in al_webhook)
    assert _ya_en_la_campana(alice) == [
        *del_equipo,
        ("deadline_7", "EXP-PRIVADO"),
        ("radar_recordatorio", "EXP-APLAZADO"),
        ("renovacion_7", "EXP-PRIVADO"),
    ]


def test_el_webhook_de_su_organizacion_personal_si_recibe_lo_suyo(
    al_webhook: list[dict[str, Any]],
) -> None:
    """Ahí no hay nadie más: el webhook es de la misma persona que el favorito. El de la
    instancia, no, y no lo recibe."""
    sola, personal = crear_usuario_con_organizacion("sola@example.test")
    for nombre, organizacion in (("mio", personal), ("instancia", None)):
        WebhookRepository().create(
            name=nombre,
            url=f"https://hooks.example.test/{nombre}",
            event_types=["plazo.*"],
            organization_id=organizacion,
        )
    _favorito(sola, personal, "EXP-MIO", fecha_limite=_iso_in(5))
    _pasada()

    assert _avisos(al_webhook) == [("deadline_7", "EXP-MIO")]


def test_la_oportunidad_avisa_al_equipo_aunque_su_responsable_ya_la_tuviera_en_favoritos(
    organizacion: int, alice: int, al_webhook: list[dict[str, Any]]
) -> None:
    """Guardarlo primero y abrir la oportunidad después es el orden habitual."""
    _favorito(alice, organizacion, "EXP-1", fecha_limite=_iso_in(5))
    _pasada()
    assert al_webhook == []

    _oportunidad(alice, organizacion, "EXP-1")
    for _ in range(2):
        _pasada()
        assert _avisos(al_webhook) == [("deadline_7", "EXP-1")]
    # La persona ya lo sabía: su campana no lo repite.
    assert _ya_en_la_campana(alice) == [("deadline_7", "EXP-1")]


@pytest.mark.parametrize(
    "se_va",
    [
        pytest.param(OrganizationRepository().salir, id="sale-del-equipo"),
        pytest.param(lambda _org, persona: deactivate_user(persona), id="cuenta-de-baja"),
    ],
)
def test_los_favoritos_de_quien_ya_no_esta_no_generan_recordatorios(
    organizacion: int, alice: int, se_va: Callable[[int, int], object]
) -> None:
    plazo = {"fecha_limite": _iso_in(5)}
    _favorito(alice, organizacion, "EXP-PRIVADO", **plazo)
    _favorito(alice, organizacion, "EXP-COMPARTIDO", visibility="organization", **plazo)
    _favorito_legado(alice, _ALICE, organizacion, "EXP-LEGADO", **plazo)
    bruno = crear_miembro(organizacion, "bruno@example.test")
    _favorito(bruno, organizacion, "EXP-BRUNO", **plazo)
    se_va(organizacion, alice)

    assert check_all_users_deadlines() == 1
    assert _claves_del_outbox() == {("deadline_7", "EXP-BRUNO", str(bruno), str(organizacion))}


def test_deadline_rows_incluye_lo_publicado_desde_el_horizonte_aunque_cierre_lejos(
    tmp_db: Any,
) -> None:
    """El plazo para recurrir corre desde la publicación, no desde la presentación."""
    owner, org = crear_usuario_con_organizacion("recurso@example.test")
    for id_externo, publicada in (("RECIENTE", "2026-11-25"), ("ANTIGUA", "2026-09-01")):
        _licitacion(id_externo, fecha_publicacion=publicada, fecha_limite="2027-01-30T10:00:00")
        alta = PursuitCreate(
            licitacion_id=id_externo, organization_id=org, responsible_user_id=owner
        )
        create_pursuit(owner, alta)

    rango = {"desde": "2026-12-01", "hasta": "2026-12-31"}
    (fila,) = PursuitRepository().deadline_rows(**rango, publicadas_desde="2026-11-01")
    assert (fila["licitacion_id"], fila["fecha_publicacion"]) == ("RECIENTE", "2026-11-25")
    # Sin horizonte solo cuenta el rango de fechas.
    assert PursuitRepository().deadline_rows(**rango) == []
