"""Tests para services/deadline_reminders.py.

El módulo no tenía ningún test que lo mencionara (auditoría 2026-08-07) pese a
ejecutar SQL propio y correr desde el job de alertas del scheduler. Cubre:

- Las tres ventanas (30/7/1 días) y su tipo de notificación.
- ``fecha_fin`` genera ``renovacion_*`` y ``fecha_limite`` genera ``deadline_*``.
- Idempotencia: re-ejecutar no duplica (la clave del evento en el outbox).
- Las licitaciones ya vencidas no generan aviso.
- ``check_all_users_deadlines`` recorre a todos los usuarios con favoritos.
- El aviso hereda la ``organization_id`` del favorito (S4.3): sin ella la fila
  existe pero la campana, que lee con ámbito, no la devuelve nunca.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest


@dataclass(frozen=True)
class Persona:
    """Usuario real y la clave con la que el despachador le entrega la campana.

    Los favoritos y los recordatorios se identifican por ``id`` (v181), y la
    bandeja también: con ``user_id`` la fila de ``user_notifications`` nace sin
    ``user_key`` (ADR-030 fase 3). La clave queda para sembrar filas legadas.
    """

    id: int
    key: str


def _persona(nombre: str) -> Persona:
    from db.users import create_user
    from shared.identity import user_key_from_email

    correo = f"{nombre}-plazos@example.test"
    user_id = create_user(
        email=correo,
        password_hash="test-hash",  # pragma: allowlist secret
    )
    return Persona(user_id, user_key_from_email(correo, user_id))


def _iso_in(days: float) -> str:
    """Fecha a ``days`` del ahora.

    El módulo cuenta días de calendario: medio día cae hoy o mañana según la
    hora a la que corra el test, y los dos entran en la ventana de 1 día.
    """
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


@pytest.fixture()
def organizacion(tmp_db) -> int:
    """Organización real a la que pertenecen los favoritos sembrados.

    Desde S4.3 ``WatchlistRepository.add_item`` exige ``organization_id`` y ya
    no tiene rama ``None``: la tuvo, y quien la omitía escribía una fila con
    organización nula, invisible para siempre a la consulta con ámbito. La
    organización necesita un dueño real porque ``organizations`` referencia
    ``users``.
    """
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    owner = create_user(
        email="plazos-owner@example.test",
        password_hash="test-hash",  # pragma: allowlist secret
    )
    return int(OrganizationRepository().create_organization("Equipo de plazos", owner)["id"])


@pytest.fixture()
def alice(tmp_db) -> Persona:
    return _persona("alice")


@pytest.fixture()
def bob(tmp_db) -> Persona:
    return _persona("bob")


@pytest.fixture()
def seeded(tmp_db, organizacion, alice):
    """Una licitación y un favorito de ``alice``; la fecha la pone cada test.

    ``alice`` y ``bob`` son dos usuarios de la MISMA organización, que es el
    caso real de dos personas de un equipo: cada una recibe sus propios avisos
    y los dos llevan el ámbito del equipo.
    """
    db_mod, _ = tmp_db

    def _seed(id_externo: str, persona: Persona = alice, **fechas: str | None) -> None:
        from db.repositories.watchlist import WatchlistRepository

        with db_mod.connect() as c:
            # `fecha_extraccion` es NOT NULL en `licitaciones`: omitirla aborta
            # el INSERT entero.
            c.execute(
                "INSERT INTO licitaciones "
                "(id_externo, titulo, fecha_limite, fecha_fin, fecha_extraccion) "
                "VALUES (%s, %s, %s, %s, %s)",
                (
                    id_externo,
                    f"Licitación {id_externo}",
                    fechas.get("fecha_limite"),
                    fechas.get("fecha_fin"),
                    datetime.now(UTC).isoformat(),
                ),
            )
        WatchlistRepository().add_item(
            user_id=persona.id,
            id_externo=id_externo,
            organization_id=organizacion,
        )

    return db_mod, _seed


def _repartir() -> None:
    """Los avisos salen del outbox: el despachador los lleva a la campana."""
    from scheduler.jobs import event_dispatch

    with (
        patch.object(event_dispatch, "_canal_webhook", lambda _e, _s: 0),
        patch.object(event_dispatch, "_canal_cache", lambda: None),
    ):
        event_dispatch.dispatch_pending()


def _notifications(db_mod, persona: Persona) -> list[tuple[str, str]]:
    _repartir()
    with db_mod.connect_read() as c:
        rows = c.execute(
            "SELECT type, licitacion_id FROM user_notifications WHERE user_id = %s ORDER BY type",
            (persona.id,),
        ).fetchall()
    return [(str(r[0]), str(r[1])) for r in rows]


@pytest.mark.parametrize(
    ("days_left", "expected"),
    [(0.5, "deadline_1"), (5, "deadline_7"), (20, "deadline_30")],
)
def test_deadline_window_picks_the_tightest_type(seeded, alice, days_left, expected):
    """Cada plazo cae en su ventana más ajustada."""
    from services.deadline_reminders import _notificar_favoritos

    db_mod, seed = seeded
    seed("EXP-1", fecha_limite=_iso_in(days_left))

    assert _notificar_favoritos([alice.id], {}) == 1
    assert [t.split(":")[0] for t, _ in _notifications(db_mod, alice)] == [expected]


def test_fecha_fin_genera_renovacion_no_deadline(seeded, alice):
    """``fecha_fin`` es fin de contrato: su aviso es de renovación."""
    from services.deadline_reminders import _notificar_favoritos

    db_mod, seed = seeded
    seed("EXP-2", fecha_fin=_iso_in(5))

    _notificar_favoritos([alice.id], {})
    tipos = {t.split(":")[0] for t, _ in _notifications(db_mod, alice)}
    assert tipos == {"renovacion_7"}
    assert not any(t.startswith("deadline_") for t in tipos)


def test_es_idempotente_entre_ejecuciones(seeded, alice):
    """Re-ejecutar el job no duplica avisos (la clave del evento en el outbox).

    Es la propiedad que hace seguro correrlo cada día desde el scheduler.
    """
    from services.deadline_reminders import _notificar_favoritos

    db_mod, seed = seeded
    seed("EXP-3", fecha_limite=_iso_in(5))

    primera = _notificar_favoritos([alice.id], {})
    tras_primera = _notifications(db_mod, alice)
    segunda = _notificar_favoritos([alice.id], {})

    assert primera >= 1
    assert segunda == 0
    assert _notifications(db_mod, alice) == tras_primera


def test_cambiar_la_hora_renueva_outbox_y_campana_pero_no_repetir_el_instante(seeded, alice):
    from services.deadline_reminders import _notificar_favoritos
    from shared.dates import hoy_peninsular

    db_mod, seed = seeded
    dia = (hoy_peninsular() + timedelta(days=1)).isoformat()
    seed("EXP-HORA", fecha_limite=f"{dia}T10:00:00Z")
    assert _notificar_favoritos([alice.id], {}) == 1
    assert len(_notifications(db_mod, alice)) == 1
    for hora, nuevas in [("12:00:00+02:00", 0), ("11:00:00Z", 1), ("11:00:00Z", 0)]:
        with db_mod.connect() as c:
            c.execute(
                "UPDATE licitaciones SET fecha_limite = %s WHERE id_externo = 'EXP-HORA'",
                (f"{dia}T{hora}",),
            )
        assert _notificar_favoritos([alice.id], {}) == nuevas
    assert len(_notifications(db_mod, alice)) == 2
    with db_mod.connect_read() as c:
        total = c.execute(
            "SELECT count(*) FROM domain_events WHERE event_type = 'plazo.recordatorio'"
        ).fetchone()[0]
        assert total == 2


def test_favorito_y_oportunidad_comparten_aviso_pero_cada_lote_abre_su_ficha(
    seeded, alice, organizacion
):
    from db.notifications import listar_alertas
    from services.deadline_reminders import check_all_users_deadlines

    db_mod, seed = seeded
    seed("EXP-LOTES", fecha_limite=_iso_in(3))
    with db_mod.connect() as c:
        ids = {
            c.execute(
                "INSERT INTO pursuits (organization_id, licitacion_id, lote_numero, status, "
                "responsible_user_id, created_at, updated_at) VALUES "
                "(%s, 'EXP-LOTES', %s, 'identified', %s, '2026-10-01', '2026-10-01') RETURNING id",
                (organizacion, lote, alice.id),
            ).fetchone()[0]
            for lote in (None, "1", "2")
        }
    assert check_all_users_deadlines() == 3
    assert check_all_users_deadlines() == 0
    _repartir()
    pagina = listar_alertas(organizacion, user_id=alice.id, estado="todas", limit=10, offset=0)
    assert pagina["total"] == 3
    assert {alerta["pursuit_id"] for alerta in pagina["items"]} == ids


def test_licitacion_vencida_no_genera_aviso(seeded, alice):
    """Un plazo ya pasado no avisa: no hay nada que preparar."""
    from services.deadline_reminders import _notificar_favoritos

    db_mod, seed = seeded
    seed("EXP-4", fecha_limite=_iso_in(-3))

    assert _notificar_favoritos([alice.id], {}) == 0
    assert _notifications(db_mod, alice) == []


def test_fecha_ilegible_no_rompe_el_job(seeded, alice):
    """Una fecha con forma ISO pero inexistente se salta sin abortar el resto.

    No vale cualquier basura: ``ck_licitaciones_fecha_limite_iso`` (v59) exige
    que el valor empiece por ``AAAA-MM-DD``, así que "no-es-una-fecha" ni entra
    en la tabla. Lo que la constraint NO comprueba es que la fecha exista —
    valida la forma con una regex—, y ahí es donde vive el guard del módulo:
    ``2026-13-45`` pasa el CHECK y revienta ``datetime.fromisoformat``. La
    constraint además se creó ``NOT VALID``, así que las filas anteriores a v59
    pueden contener cualquier cosa.
    """
    from services.deadline_reminders import _notificar_favoritos

    db_mod, seed = seeded
    seed("EXP-5", fecha_limite="2026-13-45")
    seed("EXP-6", fecha_limite=_iso_in(5))

    assert _notificar_favoritos([alice.id], {}) >= 1
    assert {lic for _, lic in _notifications(db_mod, alice)} == {"EXP-6"}


def test_check_all_users_recorre_cada_usuario_con_favoritos(seeded, alice, bob):
    """El job del scheduler cubre a todos los usuarios, no solo al primero."""
    from services.deadline_reminders import check_all_users_deadlines

    db_mod, seed = seeded
    seed("EXP-7", alice, fecha_limite=_iso_in(5))
    seed("EXP-8", bob, fecha_limite=_iso_in(5))

    total = check_all_users_deadlines()

    assert total >= 2
    assert _notifications(db_mod, alice)
    assert _notifications(db_mod, bob)


def _lecturas_del_job(monkeypatch) -> list[str]:
    """Registra los SELECT del job: favoritos, licitaciones, outbox y condiciones."""
    from db import connection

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


def test_check_all_users_lee_por_lote_y_no_por_usuario(seeded, organizacion, alice, monkeypatch):
    """Las lecturas no crecen con el número de usuarios (era un N+1).

    Una pasada con un usuario y otra con seis más leen lo mismo. Uno de ellos
    tiene además un favorito legado (sin ``user_id``, con la clave de su
    correo): la rama legada de la lectura por lote también lo encuentra. Las
    claves del outbox incluyen aviso, vencimiento, expediente, persona y
    organización. Todas se publicaron hace tres días, dentro del horizonte del
    recurso: sus condiciones también se leen por lote y no por expediente.
    """
    from services.deadline_reminders import check_all_users_deadlines

    db_mod, seed = seeded

    def _publicadas_hace_poco() -> None:
        with db_mod.connect() as c:
            c.execute("UPDATE licitaciones SET fecha_publicacion = %s", (_iso_in(-3)[:10],))

    # Plazo y renovación: la primera pasada ya emite los dos tipos de evento,
    # y con ellos la idempotencia lee una vez por tipo en las dos pasadas.
    seed("EXP-L0", fecha_limite=_iso_in(5), fecha_fin=_iso_in(5))
    _publicadas_hace_poco()
    lecturas = _lecturas_del_job(monkeypatch)

    assert check_all_users_deadlines() == 2
    con_uno = len(lecturas)

    otros = [_persona(f"lote{i}") for i in range(6)]
    for i, persona in enumerate(otros):
        seed(f"EXP-L{i + 1}", persona, fecha_limite=_iso_in(5))
    legado = otros[0]
    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, fecha_fin, fecha_extraccion) VALUES (%s, %s, %s, %s)",
            ("EXP-LEG", "Favorito legado", _iso_in(5), datetime.now(UTC).isoformat()),
        )
        c.execute(
            "INSERT INTO watchlist_items (user_key, user_id, id_externo, organization_id) "
            "VALUES (%s, NULL, %s, %s)",
            (legado.key, "EXP-LEG", organizacion),
        )
    _publicadas_hace_poco()
    lecturas.clear()

    # Seis usuarios con un plazo a 5 días (solo la ventana de 7) y la renovación
    # del favorito legado; alice ya tiene los suyos.
    assert check_all_users_deadlines() == 7
    assert len(lecturas) == con_uno

    with db_mod.connect_read() as c:
        claves = {
            (str(r[0]).split(":")[0], *str(r[0]).rsplit(":", 3)[-3:])
            for r in c.execute(
                "SELECT aggregate_id FROM domain_events WHERE aggregate_type = 'recordatorio'"
            ).fetchall()
        }
    esperadas = {
        ("deadline_7", f"EXP-L{i}", str(persona.id), str(organizacion))
        for i, persona in enumerate([alice, *otros])
    } | {
        ("renovacion_7", "EXP-L0", str(alice.id), str(organizacion)),
        ("renovacion_7", "EXP-LEG", str(legado.id), str(organizacion)),
    }
    assert claves == esperadas
    assert any("licitacion_solvencia" in s for s in lecturas), "no se leyeron las condiciones"


def test_quien_solo_tiene_favoritos_legados_tambien_recibe_el_recordatorio(seeded, organizacion):
    """Un favorito sin ``user_id``, guardado con la clave de su correo, avisa.

    ``usuarios_con_favoritos`` solo contaba las filas con id: quien no tenía
    ninguna no entraba en la pasada aunque la lectura de favoritos sí
    resolviera sus filas legadas.
    """
    from services.deadline_reminders import check_all_users_deadlines

    db_mod, _ = seeded
    solo_legado = _persona("solo-legado")
    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, fecha_limite, fecha_extraccion) VALUES (%s, %s, %s, %s)",
            ("EXP-SOLO-LEG", "Solo legado", _iso_in(5), datetime.now(UTC).isoformat()),
        )
        c.execute(
            "INSERT INTO watchlist_items (user_key, user_id, id_externo, organization_id) "
            "VALUES (%s, NULL, %s, %s)",
            (solo_legado.key, "EXP-SOLO-LEG", organizacion),
        )

    assert check_all_users_deadlines() == 1
    with db_mod.connect_read() as c:
        claves = {
            str(r[0])
            for r in c.execute(
                "SELECT aggregate_id FROM domain_events WHERE aggregate_type = 'recordatorio'"
            ).fetchall()
        }
    (clave,) = claves
    assert clave.startswith("deadline_7:")
    assert clave.endswith(f":EXP-SOLO-LEG:{solo_legado.id}:{organizacion}")


# ── Ámbito de organización del aviso (S4.3) ──────────────────────────────────


def _organizaciones_de_avisos(db_mod, persona: Persona) -> set[int | None]:
    _repartir()
    with db_mod.connect_read() as c:
        rows = c.execute(
            "SELECT organization_id FROM user_notifications WHERE user_id = %s",
            (persona.id,),
        ).fetchall()
    return {r[0] for r in rows}


def test_el_aviso_hereda_la_organizacion_del_favorito(seeded, organizacion, alice):
    """Un aviso sin organización existe en la tabla y no lo ve nadie.

    ``services/notifications.get_user_alerts`` y sus vecinas filtran por
    ``organization_id``, y la ruta se lo pasa siempre resuelto (``api/tenancy``
    nunca manda ``None``). Hasta 2026-09 este job escribía su propio ``INSERT``
    sin la columna: la fila quedaba fuera del alcance de la campana para
    siempre. Es la misma clase de bug que S4.3 cerró en los repositorios de
    tenencia, y este era el productor de alertas que se había quedado fuera.
    """
    from services.deadline_reminders import _notificar_favoritos
    from services.notifications import get_user_alerts

    db_mod, seed = seeded
    seed("EXP-ORG", fecha_limite=_iso_in(5))

    assert _notificar_favoritos([alice.id], {}) >= 1

    assert _organizaciones_de_avisos(db_mod, alice) == {organizacion}
    # Y lo que importa de verdad: la lectura CON ámbito —la que hace la
    # campana— los devuelve. Un plazo a 5 días solo genera un aviso.
    avisos = get_user_alerts(organization_id=organizacion, user_id=alice.id)
    assert {a["licitacion_id"] for a in avisos} == {"EXP-ORG"}
    assert [a["type"].split(":")[0] for a in avisos] == ["deadline_7"]


def test_un_favorito_legacy_sin_organizacion_no_genera_un_aviso_invisible(seeded, alice):
    """Un favorito anterior al ámbito no produce una alerta huérfana.

    Esas filas existen: se escribieron cuando ``organization_id`` era opcional
    y por eso hubo un backfill de tenencia (ya ejecutado y retirado).
    Avisar sobre ellas escribiría una notificación que nadie ve y que además
    quema la clave ``UNIQUE(user_key, licitacion_id, type)``; saltarlas es
    reversible: en cuanto el backfill adjudica el favorito, la siguiente pasada
    del job —corre en cada ciclo de la pipeline— sí avisa.
    """
    from services.deadline_reminders import _notificar_favoritos

    db_mod, _seed = seeded
    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, fecha_limite, fecha_extraccion) VALUES (%s, %s, %s, %s)",
            ("EXP-LEGACY", "Favorito legacy", _iso_in(5), datetime.now(UTC).isoformat()),
        )
        # A propósito por SQL crudo: el repositorio ya no permite construir
        # esta fila, y es justo la que hay en producción desde antes de S4.3.
        # Sin ``user_id`` y con la clave que da el correo de ``alice``: así la
        # lectura (id, o clave legada si no hay id) la encuentra.
        c.execute(
            "INSERT INTO watchlist_items (user_key, user_id, id_externo, organization_id) "
            "VALUES (%s, %s, %s, NULL)",
            (alice.key, None, "EXP-LEGACY"),
        )

    assert _notificar_favoritos([alice.id], {}) == 0
    assert _notifications(db_mod, alice) == []


# ── La misma regla, sin base de datos ────────────────────────────────────────
#
# Los dos tests de arriba necesitan Postgres. Estos comprueban la misma regla
# —de dónde sale la ``organization_id`` del aviso— sustituyendo la lectura por
# filas ya cargadas y la escritura por un registro en memoria, para que la
# propiedad quede cubierta también donde no hay motor (mismo patrón que
# ``tests/test_unit_deadline_reminders_pursuits.py``).


class _CursorFalso:
    def __init__(self, filas: list[tuple[Any, ...]], columnas: list[str] | None = None) -> None:
        self._filas = filas
        self.description = None if columnas is None else [(c,) for c in columnas]

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._filas


class _ConexionFalsa:
    """Responde a las dos lecturas del módulo, distinguidas por su tabla."""

    def __init__(
        self, favoritos: list[tuple[Any, ...]], licitaciones: list[tuple[Any, ...]]
    ) -> None:
        self._favoritos = favoritos
        self._licitaciones = licitaciones

    def execute(self, sql: str, params: Any = None) -> _CursorFalso:
        if "watchlist_items" in sql:
            return _CursorFalso(self._favoritos)
        return _CursorFalso(
            self._licitaciones,
            # Las filas de cuatro valores se leen sin `fecha_publicacion`.
            ["id_externo", "titulo", "fecha_limite", "fecha_fin", "fecha_publicacion"],
        )

    def __enter__(self) -> _ConexionFalsa:
        return self

    def __exit__(self, *_: object) -> bool:
        return False


def test_unit_el_aviso_lleva_la_organizacion_del_favorito_y_salta_al_huerfano():
    """La ``organization_id`` sale del favorito; el favorito sin ámbito no escribe.

    La conexión falsa devuelve a propósito la licitación del favorito huérfano
    —la consulta real ya no la pediría— para ejercitar también el guard que
    impide que un ``None`` llegue a la escritura por cualquier otro camino.
    """
    import services.deadline_reminders as mod

    escritas: list[dict[str, Any]] = []

    def _append(
        _tipo: str, _clave: str, _agregado: str, payload: dict[str, Any], **_: object
    ) -> int:
        escritas.append(payload)
        return len(escritas)

    conexion = _ConexionFalsa(
        favoritos=[(3, "EXP-A", 42), (3, "EXP-HUERFANO", None)],
        licitaciones=[
            ("EXP-A", "Con ámbito", _iso_in(5), None),
            ("EXP-HUERFANO", "Legacy sin ámbito", _iso_in(5), None),
        ],
    )

    with (
        patch("db.repositories.watchlist.connect_read", return_value=conexion),
        patch.object(mod, "agregados_con_evento", return_value=set()),
        patch.object(mod, "append_domain_event", side_effect=_append),
        patch.object(mod, "condiciones_oficiales_de", return_value={}),
    ):
        total = mod._notificar_favoritos([3], {})

    assert total == len(escritas) == 1
    assert {e["licitacion_id"] for e in escritas} == {"EXP-A"}
    assert {e["organization_id"] for e in escritas} == {42}
    assert escritas[0]["aviso"].startswith("deadline_7:")
    assert "hora peninsular" in escritas[0]["detalle"]


@pytest.mark.parametrize(
    ("ahora", "fecha_limite", "dias"),
    [
        # Mañana es mañana, no «0 dias» porque falten menos de 24 horas.
        ("2026-07-15T10:00:00+00:00", "2026-07-16", 1),
        # El propio día del plazo todavía se puede presentar.
        ("2026-07-15T10:00:00+00:00", "2026-07-15", 0),
        # A la 01:30 de la península ya es el 15.
        ("2026-07-14T23:30:00+00:00", "2026-07-17", 2),
        ("2026-07-14T23:30:00+00:00", "2026-07-14", None),
        ("2026-07-14T23:30:00+00:00", "2026-07-14T23:45:00Z", 0),
        ("2026-07-14T23:30:00+00:00", "2026-07-15T01:30:00+02:00", None),
    ],
)
def test_unit_el_favorito_cuenta_dias_del_calendario_peninsular(
    monkeypatch: pytest.MonkeyPatch, ahora: str, fecha_limite: str, dias: int | None
) -> None:
    """Los mismos días que cuenta la oportunidad del mismo expediente."""
    import services.deadline_reminders as mod

    class _Reloj(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return datetime.fromisoformat(ahora)

    monkeypatch.setattr("shared.dates.datetime", _Reloj)
    monkeypatch.setattr(mod, "datetime", _Reloj)
    conexion = _ConexionFalsa(
        favoritos=[(3, "EXP-A", 42)], licitaciones=[("EXP-A", "Servicio", fecha_limite, None)]
    )
    escritas: list[dict[str, Any]] = []
    with (
        patch("db.repositories.watchlist.connect_read", return_value=conexion),
        patch.object(mod, "agregados_con_evento", return_value=set()),
        patch.object(mod, "append_domain_event", side_effect=lambda *a, **_: escritas.append(a[3])),
        patch.object(mod, "condiciones_oficiales_de", return_value={}),
    ):
        mod._notificar_favoritos([3], {})

    titulos = {e["aviso_titulo"] for e in escritas}
    cuando = {0: "hoy", 1: "mañana", 2: "en 2 días"}
    assert titulos == (set() if dias is None else {f"Plazo de presentación {cuando[dias]}"})


def test_unit_un_favorito_con_indicios_avisa_del_plazo_de_recurso_con_la_presentacion_cerrada():
    """El aviso de recurso no depende de ``fecha_limite``: aquí ya pasó."""
    import services.deadline_reminders as mod
    from shared.dto import CondicionesOficiales, IndicioPliego, PlazoRecursoEspecial

    vence = (datetime.now(UTC) + timedelta(days=1)).date().isoformat()
    condiciones = CondicionesOficiales(
        licitacion_id="EXP-R",
        indicios=[
            IndicioPliego(
                codigo="juicio_de_valor_mayoritario",
                titulo="Juicio de valor",
                detalle="60 %.",
                base_legal="Art. 146.2.a) LCSP",
            )
        ],
        plazo_recurso=PlazoRecursoEspecial(vence=vence, desde="2026-01-01", base_legal="Art. 50"),
    )
    conexion = _ConexionFalsa(
        favoritos=[(3, "EXP-R", 42)],
        licitaciones=[("EXP-R", "Servicio TI", _iso_in(-3), None, _iso_in(-14)[:10])],
    )
    escritas: list[dict[str, Any]] = []

    with (
        patch("db.repositories.watchlist.connect_read", return_value=conexion),
        patch.object(mod, "agregados_con_evento", return_value=set()),
        patch.object(mod, "append_domain_event", side_effect=lambda *a, **_: escritas.append(a[3])),
        patch.object(mod, "condiciones_oficiales_de", return_value={"EXP-R": condiciones}),
    ):
        mod._notificar_favoritos([3], {})

    assert [e["aviso"] for e in escritas] == [f"recurso_1:{vence}:o42"]
    assert {e["organization_id"] for e in escritas} == {42}


def test_unit_todos_los_favoritos_huerfanos_equivalen_a_no_tener_favoritos():
    import services.deadline_reminders as mod

    conexion = _ConexionFalsa(favoritos=[(3, "EXP-X", None)], licitaciones=[])

    with (
        patch("db.repositories.watchlist.connect_read", return_value=conexion),
        patch.object(mod, "append_domain_event") as append,
    ):
        assert mod._notificar_favoritos([3], {}) == 0

    append.assert_not_called()
