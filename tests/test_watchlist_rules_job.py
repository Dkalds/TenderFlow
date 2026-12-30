"""Las alertas de las reglas, contra Postgres: qué avisa cada pasada, y que no repite.

La evaluación (``scheduler/watchlist_rules_alerts.py``) solo escribe
``watchlist_rule.matched`` en el outbox; la campana y el digest los escribe el
despachador. :func:`_pasada` hace lo que el cierre canónico: una cosa y después la otra.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

import db.webhooks as salida
from config import settings
from db.database import connect
from db.events import pending_events
from db.repositories.webhooks import WebhookRepository
from scheduler import watchlist_rules_alerts as alertas
from scheduler.jobs import watchlist_rules as job
from scheduler.jobs.event_dispatch import dispatch_pending
from services.watchlist_rules import WatchlistRule, create_rule
from shared.dates import hoy_peninsular
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario_con_organizacion

pytestmark = pytest.mark.usefixtures("tmp_db")


def _hace(dias: int) -> str:
    return (datetime.now(UTC) - timedelta(days=dias)).isoformat()


def _lic(lic_id: str, publicada_hace: int = 0, **campos: object) -> None:
    """Un expediente de SAP sin plazo que acaba de entrar en la base."""
    fila = {
        "fecha_publicacion": _hace(publicada_hace)[:10],
        "fecha_limite": None,
        "fecha_extraccion": _hace(0),
        **campos,
    }
    sembrar_licitacion(lic_id, "Soporte SAP", **fila)


def _regla(**criterios: object) -> int:
    """Una regla como las crea la API: de un usuario real y con organización.

    Sin organización la alerta no saldría en ninguna campana (v162) y sin usuario
    el job no la evalúa (v181).
    """
    regla = WatchlistRule(**{"keyword": "SAP", **criterios})
    dueno, organizacion = crear_usuario_con_organizacion(f"{regla.frequency}@example.test")
    return create_rule(dueno, regla, organization_id=organizacion)


def _ultimo_aviso(rule_id: int, cuando: str | None) -> None:
    with connect() as c:
        c.execute(
            "UPDATE watchlist_rules SET last_notified_at = %s WHERE id = %s", (cuando, rule_id)
        )


def _ventana(rule_id: int) -> str | None:
    with connect() as c:
        fila = c.execute("SELECT last_notified_at FROM watchlist_rules WHERE id = %s", (rule_id,))
        return fila.fetchone()[0]


def _pasada(**kwargs: int) -> int:
    """La evaluación y el despachador, en el orden del cierre canónico."""
    avisaron = alertas.check_rules_and_notify(**kwargs)
    dispatch_pending()
    return avisaron


def _campana() -> list[str]:
    with connect() as c:
        filas = c.execute(
            "SELECT licitacion_id FROM user_notifications "
            "WHERE type = 'rule_match' ORDER BY licitacion_id"
        ).fetchall()
    return [f[0] for f in filas]


def _eventos() -> list[dict]:
    return [e["payload"] for e in pending_events() if e["event_type"] == "watchlist_rule.matched"]


def test_una_regla_con_coincidencias_escribe_un_evento_y_mueve_su_ventana():
    rid = _regla(frequency="immediate")
    _lic("L1")

    assert alertas.check_rules_and_notify() == 1
    (evento,) = _eventos()
    esperado = {"rule_id": rid, "keyword": "SAP", "total_matches": 1, "licitaciones": ["L1"]}
    assert esperado.items() <= evento.items()
    assert _ventana(rid) is not None

    # Con el aviso en cola no se reevalúa: el anti-join mira la campana, que
    # todavía no existe, y el webhook recibiría lo mismo dos veces.
    assert alertas.check_rules_and_notify() == 0
    assert len(_eventos()) == 1


def test_sin_coincidencias_no_hay_evento_pero_la_ventana_avanza():
    assert alertas.check_rules_and_notify() == 0  # sin reglas siquiera
    rid = _regla(keyword="NOEXISTE")
    assert alertas.check_rules_and_notify() == 0
    assert _eventos() == []
    assert _ventana(rid) is not None


def test_ni_la_pausada_ni_la_recien_avisada_se_evaluan():
    _regla(frequency="weekly", active=False)
    _ultimo_aviso(_regla(frequency="daily"), _hace(0))
    _lic("L1")

    assert alertas.check_rules_and_notify() == 0
    assert _eventos() == []


def test_aplica_importe_maximo_provincia_y_cierre():
    """El job lee la fila campo a campo: un criterio olvidado aquí sería una
    alerta que avisa de todo aunque la tarjeta diga otra cosa."""
    cierre = datetime.now(UTC).date() + timedelta(days=20)
    _regla(max_importe=1000, provincia="Sevilla", cierre_desde=cierre, cierre_hasta=cierre)
    casa = {"importe": 1000, "provincia": "Sevilla", "fecha_limite": cierre.isoformat()}
    _lic("CASA", **casa)
    _lic("CARA", **casa | {"importe": 1001})
    _lic("LEJOS", **casa | {"provincia": "Huelva"})
    _lic("TARDE", **casa | {"fecha_limite": (cierre + timedelta(days=1)).isoformat()})

    assert _pasada() == 1
    assert _campana() == ["CASA"]


def test_si_el_outbox_falla_la_ventana_no_avanza(monkeypatch):
    """El evento es la alerta: si no se escribe, la regla sigue pendiente."""

    def _boom(*_args, **_kwargs):
        raise RuntimeError("outbox no disponible")

    rid = _regla()
    _lic("L1")
    with monkeypatch.context() as m:
        m.setattr(alertas, "append_domain_event", _boom)
        assert _pasada() == 0  # el fallo de una regla no propaga
    assert _ventana(rid) is None
    assert _campana() == []

    assert _pasada() == 1  # la pasada siguiente lo recupera


# ── Qué es nuevo ─────────────────────────────────────────────────────────────


def test_avisa_de_lo_publicado_el_mismo_dia_en_que_la_regla_ya_se_evaluo():
    """Regresión del P0: con el corte exclusivo (``>``) y una ventana que avanza en
    cada pasada, lo del mismo día quedaba fuera para siempre."""
    _ultimo_aviso(_regla(frequency="immediate"), _hace(0))
    _lic("HOY")

    assert _pasada() == 1
    assert _campana() == ["HOY"]


def test_avisa_de_lo_que_entra_despues_del_corte_y_aun_sirve():
    """El corte mira cuándo entró: 407 de 2.257 altas de un mes llegaron más de dos
    días después de publicarse y aún en plazo (medido el 2026-12-27)."""
    _ultimo_aviso(_regla(), _hace(2))
    hoy = hoy_peninsular()
    en_plazo = (hoy + timedelta(days=10)).isoformat()

    _lic("TARDE", 20, fecha_limite=en_plazo)
    _lic("CIERRA-HOY", 20, fecha_limite=hoy.isoformat())
    _lic("NUEVA", 1)
    # Sin plazo, hasta 30 días antes del corte solo llega tarde; más es histórico.
    _lic("SIN-PLAZO", 10)
    _lic("SIN-PLAZO-VIEJA", 40)
    _lic("VENCIDA", 20, fecha_limite=(hoy - timedelta(days=1)).isoformat())
    # Ya estaba en la base, aunque una pasada posterior la haya vuelto a sellar.
    _lic("YA-VISTA", 30, fecha_limite=en_plazo, primera_extraccion=_hace(30))

    assert _pasada() == 1
    assert _campana() == ["CIERRA-HOY", "NUEVA", "SIN-PLAZO", "TARDE"]


# ── Páginas: un evento por página, ni una coincidencia perdida ───────────────


@pytest.mark.parametrize(
    ("coincidencias", "pagina", "por_evento"),
    [(5, {"tamano_pagina": 2}, [2, 2, 1]), (55, {}, [55])],
    ids=["varias-paginas", "mas-que-el-tope-antiguo-de-50"],
)
def test_todas_las_coincidencias_salen_en_la_misma_pasada(coincidencias, pagina, por_evento):
    _regla(frequency="immediate")
    ids = [f"L{i:02}" for i in range(coincidencias)]
    for lic_id in ids:
        _lic(lic_id, 5)

    assert alertas.check_rules_and_notify(**pagina) == 1
    assert [e["total_matches"] for e in _eventos()] == por_evento
    dispatch_pending()
    assert _campana() == ids
    assert _pasada(**pagina) == 0


def test_una_pagina_que_falla_no_pierde_ni_repite(monkeypatch):
    """La ventana avanza al final: la pasada siguiente recupera lo que faltó."""
    _regla()
    for lic_id in ("L0", "L1", "L2"):
        _lic(lic_id)
    original = alertas.matches_since

    def _falla_en_la_segunda(*args, **kwargs):
        if kwargs["despues_de"] is not None:
            raise RuntimeError("timeout")
        return original(*args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(alertas, "matches_since", _falla_en_la_segunda)
        assert _pasada(tamano_pagina=2) == 0

    assert _pasada(tamano_pagina=2) == 1
    assert _campana() == ["L0", "L1", "L2"]


# ── No repetir ───────────────────────────────────────────────────────────────


def test_el_job_apagado_no_hace_nada(monkeypatch):
    monkeypatch.setattr(settings, "WATCHLIST_RULES_JOB_ENABLED", False)
    rid = _regla()
    _lic("L1")

    assert job.run() == 0
    assert _eventos() == []
    assert _ventana(rid) is None


@pytest.mark.parametrize(
    "pasadas",
    [(alertas.check_rules_and_notify, job.run), (job.run, alertas.check_rules_and_notify)],
    ids=["pipeline-y-job", "job-y-pipeline"],
)
def test_anti_doble_ejecucion_pipeline_y_job_activos_una_sola_notificacion(monkeypatch, pasadas):
    """La pipeline canónica y el job sobre la misma BD, como en un cambio de plano
    de orquestación (ADR-012): una notificación por usuario y licitación."""
    monkeypatch.setattr(settings, "WATCHLIST_RULES_JOB_ENABLED", True)
    _regla(frequency="immediate")
    _lic("L1")

    avisaron = []
    for pasada in pasadas:
        avisaron.append(pasada())
        dispatch_pending()

    assert avisaron == [1, 0]
    assert _campana() == ["L1"]


def test_repetir_la_pasada_no_duplica_campana_digest_ni_webhook(monkeypatch):
    """Una regla de equipo con correo y un webhook suscrito: dos pasadas, una salida de cada.

    El correo de la regla no llega al webhook: el despachador lo lee de la regla.
    """
    entregas: list[bytes] = []
    suscriptor = {
        "id": 1,
        "url": "https://hooks.example.test/x",
        "secret": "s",  # pragma: allowlist secret -- literal de test
        "event_types": ["watchlist_rule.matched"],
        "formato": "json",
    }
    monkeypatch.setattr(
        WebhookRepository, "list_active_subscribers", lambda self, **_: [suscriptor]
    )
    monkeypatch.setattr(
        salida, "entregar_firmado", lambda **kw: entregas.append(kw["body"]) or True
    )
    rid = _regla(frequency="weekly")
    with connect() as c:
        c.execute(
            "UPDATE watchlist_rules SET email = 'regla-privada@example.test', "
            "visibility = 'organization'"
        )
    _lic("L1", fecha_limite=(hoy_peninsular() + timedelta(days=30)).isoformat())
    _lic("L2", 1)

    assert _pasada() == 1
    assert _pasada() == 0
    _ultimo_aviso(rid, None)
    assert _pasada() == 0  # ventana reabierta: el anti-join ya ve la campana

    with connect() as c:
        campana = c.execute(
            "SELECT n.licitacion_id, n.rule_id, n.user_id = r.user_id FROM user_notifications n "
            "JOIN watchlist_rules r ON r.id = n.rule_id "
            "WHERE n.type = 'rule_match' ORDER BY n.licitacion_id"
        ).fetchall()
        digest = c.execute(
            "SELECT licitacion_id, recipient_email, frequency, entry_id FROM pending_digests "
            "ORDER BY licitacion_id"
        ).fetchall()
    assert [tuple(f) for f in campana] == [("L1", rid, True), ("L2", rid, True)]
    assert [tuple(f) for f in digest] == [
        ("L1", "regla-privada@example.test", "weekly", rid),
        ("L2", "regla-privada@example.test", "weekly", rid),
    ]
    assert len(entregas) == 1
    assert b"regla-privada" not in entregas[0]
