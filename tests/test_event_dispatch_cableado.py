"""El despachador del outbox, cableado al cierre — sin base de datos.

- el paso ``event_dispatch`` del cierre, con su interruptor ``EVENT_DISPATCH_ENABLED``;
- la antigüedad máxima (``EVENT_DISPATCH_MAX_AGE_HOURS``): la cola acumulada
  mientras nadie la repartía no se entrega de golpe;
- destinatarios sólo con ``user_id``, titulares con nombre y el ``entry_id`` del digest.

Lo que exige Postgres está en ``test_avisos_outbox_integracion.py``.
"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from config.settings import event_dispatch_enabled, event_dispatch_max_age_hours
from scheduler.jobs import event_dispatch
from scheduler.pipeline_pasos import EnvioDeCorreoFallido
from shared.events import especificacion


def _no(*_a: object, **_k: object) -> Any:
    raise AssertionError("con el despachador apagado no se reparte ni se emite nada")


@pytest.mark.parametrize(
    ("valor", "encendido"),
    [(None, True), *((v, False) for v in ("0", "false", "no", "off", "OFF"))],
)
def test_interruptor_del_despachador(
    monkeypatch: pytest.MonkeyPatch, valor: str | None, encendido: bool
) -> None:
    monkeypatch.delenv("EVENT_DISPATCH_ENABLED", raising=False)
    if valor is not None:
        monkeypatch.setenv("EVENT_DISPATCH_ENABLED", valor)
    assert event_dispatch_enabled() is encendido


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(None, 48), ("72", 72), ("0", 1), ("no-es-un-numero", 48)],
)
def test_antiguedad_maxima_por_defecto_y_suelo(
    monkeypatch: pytest.MonkeyPatch, valor: str | None, esperado: int
) -> None:
    """Nunca cero: caducaría todo, incluido lo que se acaba de escribir."""
    monkeypatch.delenv("EVENT_DISPATCH_MAX_AGE_HOURS", raising=False)
    if valor is not None:
        monkeypatch.setenv("EVENT_DISPATCH_MAX_AGE_HOURS", valor)
    assert event_dispatch_max_age_hours() == esperado


def test_caducar_viejos_pasa_la_marca_de_corte_y_registra_la_metrica(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cortes: list[str] = []
    registrados: list[tuple[str, float | None, str | None]] = []
    caducados = {"pursuit.assigned": 3, "licitacion.cambiada": 2}
    monkeypatch.setattr(
        "db.events.caducar_pendientes", lambda corte, **_kw: cortes.append(corte) or caducados
    )
    monkeypatch.setattr(
        "observability.ops_events.record_event",
        lambda tipo, value=None, detail=None: registrados.append((tipo, value, detail)),
    )

    antes = datetime.now(UTC)
    assert event_dispatch.caducar_viejos(48) == 5

    # El corte es «ahora menos 48 h», no la marca de otra zona horaria.
    corte = datetime.fromisoformat(cortes[0])
    assert abs((antes - timedelta(hours=48) - corte).total_seconds()) < 5
    ((tipo, valor, detalle),) = registrados
    assert (tipo, valor) == ("domain_events_caducados", 5.0)
    assert "pursuit.assigned" in (detalle or "")


def test_sin_nada_que_caducar_no_se_registra_metrica(monkeypatch: pytest.MonkeyPatch) -> None:
    registrados: list[str] = []
    monkeypatch.setattr("db.events.caducar_pendientes", lambda _corte, **_kw: {})
    monkeypatch.setattr(
        "observability.ops_events.record_event", lambda tipo, **_: registrados.append(tipo)
    )

    assert event_dispatch.caducar_viejos(48) == 0
    assert registrados == []


def test_dispatch_pending_caduca_y_sella_antes_de_repartir(monkeypatch: pytest.MonkeyPatch) -> None:
    """El lote de la pasada no se gasta en eventos que no se van a entregar."""
    orden: list[str] = []
    monkeypatch.setattr(
        event_dispatch, "caducar_viejos", lambda _horas=None: orden.append("caducar") or 7
    )
    monkeypatch.setattr(
        event_dispatch, "sellar_sin_canal", lambda _tipos: orden.append("sellar") or 3
    )
    monkeypatch.setattr(
        event_dispatch,
        "pending_events",
        lambda _limit, *, salvo: orden.append("pendientes") or [],
    )

    resultado = event_dispatch.dispatch_pending()

    assert orden == ["caducar", "sellar", "pendientes"]
    assert (resultado.caducados, resultado.ignorados, resultado.procesados) == (7, 3, 0)


def test_run_no_hace_nada_con_el_interruptor_apagado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENT_DISPATCH_ENABLED", "0")
    monkeypatch.setattr(event_dispatch, "dispatch_pending", _no)
    monkeypatch.setattr("services.avisos_outbox.emitir_avisos", _no)

    assert event_dispatch.run() == 0


def test_run_emite_los_avisos_antes_de_repartir(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EVENT_DISPATCH_ENABLED", raising=False)
    orden: list[str] = []
    monkeypatch.setattr(
        "services.pursuit_tasks.emitir_tareas_que_vencen", lambda: orden.append("tareas") or 0
    )
    monkeypatch.setattr("services.avisos_outbox.emitir_avisos", lambda: orden.append("avisos"))
    reparto = event_dispatch.ResultadoDespacho(procesados=4)
    monkeypatch.setattr(
        event_dispatch, "dispatch_pending", lambda: orden.append("reparto") or reparto
    )

    assert event_dispatch.run() == 4
    assert orden == ["tareas", "avisos", "reparto"]


@pytest.mark.parametrize(("correos", "lanza"), [(0, True), (1, False)])
def test_run_solo_falla_si_no_salio_ningun_correo(
    monkeypatch: pytest.MonkeyPatch, correos: int, lanza: bool
) -> None:
    monkeypatch.delenv("EVENT_DISPATCH_ENABLED", raising=False)
    monkeypatch.setattr("services.pursuit_tasks.emitir_tareas_que_vencen", lambda: 0)
    monkeypatch.setattr("services.avisos_outbox.emitir_avisos", lambda: None)
    reparto = event_dispatch.ResultadoDespacho(procesados=4, correos=correos, correos_fallidos=2)
    monkeypatch.setattr(event_dispatch, "dispatch_pending", lambda: reparto)

    with pytest.raises(EnvioDeCorreoFallido, match="fallaron los 2") if lanza else nullcontext():
        assert event_dispatch.run() == 4


def test_event_dispatch_es_un_paso_canonico_entre_notify_y_digests() -> None:
    """Después de quienes escriben eventos y antes del digest, que así incluye en la
    misma pasada lo que el despachador encoló."""
    from scheduler.pipeline_runs import CANONICAL_STEPS, STEP_DEPS, step_tier

    i = CANONICAL_STEPS.index("event_dispatch")
    assert CANONICAL_STEPS.index("watchlist_notify") < i
    assert CANONICAL_STEPS.index("cartera_avisos") < i
    assert CANONICAL_STEPS[i + 1] == "digests"
    assert step_tier("event_dispatch") == "advisory"
    assert "event_dispatch" not in STEP_DEPS


def test_el_paso_invoca_run_solo_con_el_interruptor_encendido(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scheduler.pipeline_runs import STEP_OK, STEP_SKIPPED, ejecutar_paso

    llamado: list[bool] = []
    monkeypatch.setattr(event_dispatch, "run", lambda: llamado.append(True) or 0)

    monkeypatch.setenv("EVENT_DISPATCH_ENABLED", "0")
    assert ejecutar_paso("event_dispatch") == STEP_SKIPPED
    assert llamado == []

    monkeypatch.delenv("EVENT_DISPATCH_ENABLED")
    assert ejecutar_paso("event_dispatch") == STEP_OK
    assert llamado == [True]


@pytest.mark.parametrize(("event_id", "posicion"), [(1, 0), (1, 1), (4242, 99), (21_000_000, 3)])
def test_entry_id_de_digest_es_negativo_y_reversible(event_id: int, posicion: int) -> None:
    """``load_pending_digests`` recupera el evento con ``(-entry_id) / 100``."""
    entry = event_dispatch.entry_id_de_digest(event_id, posicion)
    assert entry is not None and entry < 0
    assert -entry // 100 == event_id


def test_dos_seguidores_del_mismo_evento_no_chocan_en_el_unico_del_digest() -> None:
    """El único de ``pending_digests`` es (entry_id, licitacion_id)."""
    assert event_dispatch.entry_id_de_digest(10, 0) != event_dispatch.entry_id_de_digest(10, 1)


def test_sin_hueco_no_se_encola_con_un_id_ambiguo() -> None:
    assert event_dispatch.entry_id_de_digest(5, 100) is None
    assert event_dispatch.entry_id_de_digest(30_000_000, 0) is None


def test_seguidores_solo_con_user_id_se_resuelven_en_el_despachador(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        event_dispatch,
        "_usuario_a_destinatario",
        lambda user_id, organization_id: event_dispatch.Destinatario(
            user_key=f"clave-{user_id}", organization_id=organization_id, user_id=user_id
        ),
    )
    seguidores = [
        {"user_id": 3, "organization_id": 9},
        {"user_id": 3, "organization_id": 9},
        {"user_id": 4},
        {"organization_id": 9},
    ]
    evento = {
        "id": 1,
        "event_type": "cuenta.publicacion_nueva",
        "organization_id": 9,
        "payload": {"seguidores": seguidores},
    }

    destinatarios = event_dispatch._destinatarios(evento)

    assert [(d.user_key, d.user_id, d.organization_id) for d in destinatarios] == [
        ("clave-3", 3, 9),
        ("clave-4", 4, 9),
    ]


def test_el_titular_usa_el_aviso_con_nombre() -> None:
    evento = {
        "payload": {
            "titulo": "Soporte SAP",
            "aviso_titulo": "Plazo ampliado al 12/10/2026",
            "aviso_detalle": "Antes cerraba el 01/10/2026.",
            "valores": {"fecha_limite": {"antes": "2026-10-01", "despues": "2026-10-12"}},
        }
    }
    titulo, cuerpo = event_dispatch._titulo_y_cuerpo(evento, especificacion("licitacion.cambiada"))
    assert titulo == "Plazo ampliado al 12/10/2026: Soporte SAP"
    assert "Antes cerraba el 01/10/2026." in cuerpo
    # Los valores siguen en el cuerpo: el aviso con nombre no esconde el dato.
    assert "2026-10-01" in cuerpo and "2026-10-12" in cuerpo


def test_sin_aviso_el_titular_es_el_del_catalogo() -> None:
    evento = {"payload": {"titulo": "Soporte SAP", "detalle": "algo"}}
    titulo, cuerpo = event_dispatch._titulo_y_cuerpo(evento, especificacion("licitacion.cambiada"))
    assert titulo == "Cambio en un expediente que sigues: Soporte SAP"
    assert cuerpo == "algo"


@pytest.mark.parametrize(
    ("tipo", "payload", "esperado"),
    [
        ("licitacion.documento_nuevo", {"documento_id": 55}, "licitacion_documento_nuevo:55"),
        (
            "competidor.adjudicacion_en_mi_segmento",
            {"empresa_id": 12},
            "competidor_en_mi_segmento:12",
        ),
        (
            "cuenta.vencimiento_proximo",
            {"fecha_fin": "2027-03-01"},
            "cuenta_vencimiento_proximo:2027-03-01",
        ),
        ("cuenta.publicacion_nueva", {}, "cuenta_publicacion_nueva"),
    ],
)
def test_tipo_de_notificacion_discrimina_por_hecho(
    tipo: str, payload: dict[str, Any], esperado: str
) -> None:
    """Dos documentos del mismo expediente son dos avisos; el mismo documento
    reemitido choca con el único de la bandeja y no duplica."""
    evento = {"id": 999, "payload": payload}
    assert event_dispatch._tipo_notificacion(evento, especificacion(tipo)) == esperado
