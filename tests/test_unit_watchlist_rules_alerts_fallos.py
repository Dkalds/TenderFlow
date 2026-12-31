"""Un fallo al escribir una alerta no se traga, no avanza la ventana ni bloquea a otras reglas.

Se perdían en silencio: el error se registraba en ``debug`` y la regla se marcaba
como avisada *antes* de escribir. La campana la escribe ahora el despachador
(``event_dispatch._campana_de_regla``) y el job, el evento; cada garantía se prueba
donde vive. Sin BD: la capa de persistencia es un doble.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock, patch

import pytest
from psycopg import errors as pg_errors

from scheduler import watchlist_rules_alerts as alertas
from scheduler.jobs import event_dispatch


def _escribir_alerta(monkeypatch: pytest.MonkeyPatch, fallo: Exception) -> int:
    monkeypatch.setattr(event_dispatch, "_licitaciones", lambda ids: {})
    regla = {"id": 1, "user_key": "k", "user_id": 3, "keyword": "SAP", "organization_id": 7}
    with patch("db.notifications.insert_user_notifications", side_effect=fallo):
        return event_dispatch._campana_de_regla(regla, ["L1"], "2026-11-05T00:00:00+00:00")


def test_un_fallo_al_escribir_la_alerta_no_se_traga(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(pg_errors.OperationalError):
        _escribir_alerta(monkeypatch, pg_errors.OperationalError("connection reset by peer"))


def test_sin_tabla_de_notificaciones_no_escribe_y_no_falla(monkeypatch: pytest.MonkeyPatch) -> None:
    ausente = pg_errors.UndefinedTable('relation "user_notifications" does not exist')
    assert _escribir_alerta(monkeypatch, ausente) == 0


def _fila(rule_id: int, **campos: Any) -> dict[str, Any]:
    return {
        "id": rule_id,
        "user_key": f"k{rule_id}",
        "keyword": "SAP",
        "frequency": "daily",
        "last_notified_at": None,
        "email": f"privado{rule_id}@example.test",
        "organization_id": 7,
        "user_id": 100 + rule_id,
        **campos,
    }


def _pasada(
    monkeypatch: pytest.MonkeyPatch,
    filas: list[dict[str, Any]],
    *,
    casan: tuple[str, ...] = ("L1",),
    falla: tuple[int, ...] = (),
    en_cola: str | None = None,
) -> tuple[list[tuple[str, int]], list[dict[str, Any]]]:
    """La pasada sin BD: lo que hizo con cada regla, en orden, y los payloads."""
    pasos: list[tuple[str, int]] = []
    payloads: list[dict[str, Any]] = []

    def emitir(_tipo: str, rule_id: int, _agregado: str, payload: dict[str, Any], **_: Any) -> int:
        pasos.append(("evento", rule_id))
        if rule_id in falla:
            raise pg_errors.OperationalError("connection reset by peer")
        payloads.append(payload)
        return 1

    dobles = {
        "filas_de_reglas_a_evaluar": lambda: filas,
        "get_cursor": lambda _fuente: None,
        "agregados_pendientes": lambda *_: {en_cola},
        "matches_since": lambda *_, **__: [{"id_externo": lic_id} for lic_id in casan],
        "append_domain_event": emitir,
        "marcar_regla_notificada": lambda rule_id, _ts: pasos.append(("ventana", rule_id)),
    }
    for nombre, doble in dobles.items():
        monkeypatch.setattr(alertas, nombre, doble)
    avisaron = alertas.check_rules_and_notify()
    assert avisaron == len(payloads)
    return pasos, payloads


@pytest.mark.parametrize(
    ("filas", "opciones", "pasos"),
    [
        pytest.param([_fila(1)], {}, [("evento", 1), ("ventana", 1)], id="primero-el-evento"),
        pytest.param([_fila(1)], {"casan": ()}, [("ventana", 1)], id="sin-coincidencias"),
        # La 1 se intentó y sigue pendiente; la 2 se evaluó entera.
        pytest.param(
            [_fila(1), _fila(2)],
            {"falla": (1,)},
            [("evento", 1), ("evento", 2), ("ventana", 2)],
            id="una-que-falla-no-bloquea",
        ),
        # Una sola regla rota no deja sin resumen a los demás: la pasada no se cae.
        pytest.param([_fila(1)], {"falla": (1,)}, [("evento", 1)], id="la-unica-que-falla"),
        # Sin `user_id` no hay anti-join contra la campana: reevaluaría lo mismo cada pasada.
        pytest.param(
            [_fila(1, user_id=None), _fila(2)],
            {},
            [("evento", 2), ("ventana", 2)],
            id="sin-usuario",
        ),
        pytest.param(
            [_fila(1), _fila(2)],
            {"en_cola": "1"},
            [("evento", 2), ("ventana", 2)],
            id="con-su-aviso-en-cola",
        ),
    ],
)
def test_la_ventana_de_una_regla_avanza_solo_si_su_evento_quedo_escrito(
    monkeypatch: pytest.MonkeyPatch,
    filas: list[dict[str, Any]],
    opciones: dict[str, Any],
    pasos: list[tuple[str, int]],
) -> None:
    assert _pasada(monkeypatch, filas, **opciones)[0] == pasos


def test_si_fallan_todas_las_que_tocaban_el_paso_se_entera(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No es una regla rota: el resumen saldría vacío y gastaría su turno."""
    no_toca = _fila(3, last_notified_at=datetime.now(UTC).isoformat())
    with pytest.raises(RuntimeError, match="las 2 reglas"):
        _pasada(monkeypatch, [_fila(1), _fila(2), no_toca], falla=(1, 2))


def test_el_escalado_de_equipo_roto_no_tumba_la_evaluacion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    roto = Mock(side_effect=pg_errors.OperationalError("connection reset by peer"))
    monkeypatch.setattr(alertas, "encolar_escalados", roto)

    pasos, _ = _pasada(monkeypatch, [_fila(1, visibility="organization")])

    assert pasos == [("evento", 1), ("ventana", 1)]
    roto.assert_called_once_with([1])


def test_el_evento_no_lleva_el_correo_ni_la_frecuencia_de_la_regla(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El payload es también el cuerpo del webhook de la organización."""
    _, (payload,) = _pasada(monkeypatch, [_fila(1)])

    assert "email" not in payload and "frequency" not in payload
    assert "privado1@example.test" not in repr(payload)
    assert payload["licitaciones"] == ["L1"]
