"""F4.3 — el escritor de la cartera, sus avisos y «preparar renovación», sin BD.

La parte pura —qué contrato sale de una oportunidad ganada, cuándo se reescribe y
qué ventana de aviso toca— y el cableado con el repositorio y el outbox doblados.
El camino contra Postgres está en ``tests/test_cartera_escritor_integration.py``.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import MagicMock, call

import pytest

# Se importa aquí para que no se cargue por primera vez con ``alcance_resuelto``
# doblado: se quedaría con el doble para el resto de la suite.
import services.pursuit_comments  # noqa: F401
from scheduler import pipeline_pasos_impl as pasos
from services import cartera
from services.cartera import (
    EVENTO_CARTERA_VENCE,
    CarteraNoEncontradaError,
    FechaFinInvalidaError,
    RenovacionInvalidaError,
    accion_para,
    contrato_de_fuente,
    emitir_avisos_de_fin,
    fijar_fecha_fin,
    preparar_renovacion,
    registrar_ganada,
    sincronizar_cartera,
    ventana_cruzada,
)
from tests.dobles_tenencia import alcance_doble
from tests.relicitacion_comun import tabla_de_ejemplo

_HOY = date(2026, 9, 19)


def _fuente(**extra: Any) -> dict[str, Any]:
    return {
        "pursuit_id": 7,
        "organization_id": 3,
        "licitacion_id": "LIC-1",
        "lote_numero": None,
        "awarded_amount_eur": None,
        "fecha_fin": None,
        "fecha_inicio": None,
        "duracion_valor": None,
        "duracion_unidad": None,
        "fecha_adjudicacion": None,
        "importe_adjudicaciones": None,
        "prorrogas": 0,
        "cartera_id": None,
        **extra,
    }


def _con_cartera(**previo: Any) -> dict[str, Any]:
    return _fuente(
        fecha_fin="2027-03-31",
        fecha_inicio="2025-04-01",
        **{
            "cartera_id": 11,
            "cartera_fecha_inicio": "2025-04-01",
            "cartera_fecha_fin_efectiva": "2027-03-31",
            "cartera_fecha_fin_origen": "publicada",
            "cartera_importe_adjudicado": None,
            "cartera_prorrogas_aplicadas": 0,
            **previo,
        },
    )


def _contrato(**extra: Any) -> dict[str, Any]:
    """Una fila de ``contratos_cartera`` con su licitación."""
    return {
        "id": 11,
        "organization_id": 3,
        "pursuit_id": 7,
        "licitacion_id": "LIC-1",
        "titulo": "Mantenimiento SAP",
        "organo_contratacion": "Ayuntamiento",
        "fecha_inicio": "2025-04-01",
        "fecha_fin_efectiva": "2026-11-30",
        "fecha_fin_origen": "publicada",
        "importe_adjudicado": 480_000.0,
        "prorrogas_aplicadas": 0,
        "renovacion_pursuit_id": None,
        "responsible_user_id": 42,
        **extra,
    }


@pytest.fixture()
def repo(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    doble = MagicMock()
    monkeypatch.setattr(cartera, "_repo", doble)
    return doble


@pytest.mark.parametrize(
    ("campos", "esperado"),
    [
        pytest.param(
            {"fecha_fin": "2027-03-31", "fecha_inicio": "2025-04-01"},
            {
                "fecha_fin_efectiva": "2027-03-31",
                "fecha_fin_origen": "publicada",
                "fecha_inicio": "2025-04-01",
            },
            id="fecha-publicada",
        ),
        # Misma prioridad que el horizonte de renovaciones.
        pytest.param(
            {
                "fecha_adjudicacion": "2025-06-15T00:00:00",
                "duracion_valor": 24,
                "duracion_unidad": "MON",
            },
            {
                "fecha_inicio": "2025-06-15",
                "fecha_fin_efectiva": "2027-06-15",
                "fecha_fin_origen": "duracion",
            },
            id="sin-inicio-usa-la-adjudicacion",
        ),
        # La prórroga ya movió `fecha_fin` en la licitación: sumarla la contaría dos veces.
        pytest.param(
            {"fecha_fin": "2028-03-31", "prorrogas": 1},
            {
                "fecha_fin_efectiva": "2028-03-31",
                "fecha_fin_origen": "prorroga",
                "prorrogas_aplicadas": 1,
            },
            id="prorroga-sin-sumar-meses",
        ),
        pytest.param(
            {"prorrogas": 2},
            {"fecha_fin_efectiva": None, "fecha_fin_origen": None},
            id="sin-fecha-no-se-inventa",
        ),
        pytest.param(
            {"awarded_amount_eur": 120_000, "importe_adjudicaciones": 999_999},
            {"importe_adjudicado": 120_000.0},
            id="importe-del-cierre-gana",
        ),
        pytest.param(
            {"importe_adjudicaciones": 80_000},
            {"importe_adjudicado": 80_000.0},
            id="suma-del-expediente",
        ),
        pytest.param(
            {"lote_numero": "2", "importe_adjudicaciones": 80_000},
            {"importe_adjudicado": None},
            id="con-lote-no-suma-los-ajenos",
        ),
    ],
)
def test_contrato_de_fuente(campos: dict[str, Any], esperado: dict[str, Any]) -> None:
    contrato = contrato_de_fuente(_fuente(**campos))
    assert {clave: contrato[clave] for clave in esperado} == esperado


@pytest.mark.parametrize(
    ("fila", "accion"),
    [
        (_fuente(fecha_fin="2027-03-31"), "nuevo"),
        (_con_cartera(), "sin_cambios"),
        (_con_cartera(cartera_fecha_fin_efectiva="2026-12-31"), "actualizado"),
        # Lo puesto a mano sobrevive a la resincronización diaria.
        (
            _con_cartera(
                cartera_fecha_fin_origen="manual", cartera_fecha_fin_efectiva="2030-01-01"
            ),
            "manual",
        ),
    ],
    ids=["nuevo", "igual", "fecha-movida", "manual"],
)
def test_accion_para(fila: dict[str, Any], accion: str) -> None:
    assert accion_para(fila)[0] == accion


def test_registrar_ganada_escribe_el_contrato(repo: MagicMock) -> None:
    repo.fuentes_ganadas.return_value = [_fuente(fecha_fin="2027-03-31")]

    assert registrar_ganada(3, 7) is True

    repo.fuentes_ganadas.assert_called_once_with(organization_id=3, pursuit_id=7)
    kwargs = repo.upsert.call_args.kwargs
    assert (kwargs["pursuit_id"], kwargs["fecha_fin_efectiva"]) == (7, "2027-03-31")


def test_una_oportunidad_no_ganada_no_escribe(repo: MagicMock) -> None:
    repo.fuentes_ganadas.return_value = []

    assert registrar_ganada(3, 7) is False
    repo.upsert.assert_not_called()


def test_dry_run_cuenta_pero_no_escribe(repo: MagicMock) -> None:
    repo.fuentes_ganadas.return_value = [
        _fuente(fecha_fin="2027-03-31"),
        _con_cartera(),
        _con_cartera(cartera_fecha_fin_efectiva="2026-01-01"),
        _con_cartera(cartera_fecha_fin_origen="manual"),
        _fuente(pursuit_id=8),
    ]

    resumen = sincronizar_cartera()

    assert resumen.dry_run is True
    assert (resumen.ganadas, resumen.nuevos, resumen.actualizados) == (5, 2, 1)
    assert (resumen.sin_cambios, resumen.manuales, resumen.sin_fecha) == (1, 1, 1)
    repo.upsert.assert_not_called()


def test_apply_escribe_solo_lo_que_cambia(repo: MagicMock) -> None:
    repo.fuentes_ganadas.return_value = [_fuente(fecha_fin="2027-03-31"), _con_cartera()]

    sincronizar_cartera(dry_run=False)

    assert repo.upsert.call_count == 1


def test_un_contrato_que_falla_no_deja_fuera_a_los_demas(repo: MagicMock) -> None:
    ilegible = _fuente(pursuit_id=1, prorrogas="no-es-un-numero")
    rechazado, bueno = (_fuente(pursuit_id=i, fecha_fin="2027-03-31") for i in (2, 3))
    repo.fuentes_ganadas.return_value = [ilegible, rechazado, bueno]
    repo.upsert.side_effect = [RuntimeError("la base lo rechaza"), None]

    resumen = sincronizar_cartera(dry_run=False)

    assert [c.kwargs["pursuit_id"] for c in repo.upsert.call_args_list] == [2, 3]
    assert (resumen.ganadas, resumen.nuevos, resumen.fallidos) == (3, 1, 2)


def test_el_paso_avisa_aunque_falle_un_contrato_y_despues_lo_dice(
    monkeypatch: pytest.MonkeyPatch, repo: MagicMock, eventos: MagicMock
) -> None:
    """El paso acaba en error: es lo que ve el operador."""
    monkeypatch.setattr(pasos, "_run_periodic", lambda _nombre, _ttl, fn: fn() or "ok")
    monkeypatch.setattr(cartera, "hoy_peninsular", lambda: _HOY)
    repo.fuentes_ganadas.return_value = [_fuente(prorrogas="no-es-un-numero")]
    repo.vencen_entre.return_value = [_contrato()]

    with pytest.raises(RuntimeError, match="1 contrato"):
        pasos._run_cartera_avisos()

    eventos.append_domain_event.assert_called_once()


def test_el_fallo_del_escritor_no_rompe_el_cierre(repo: MagicMock) -> None:
    from services.pursuits import _registrar_en_cartera

    repo.fuentes_ganadas.side_effect = RuntimeError("boom")
    _registrar_en_cartera(3, 7)  # no lanza
    repo.fuentes_ganadas.assert_called_once()


@pytest.mark.parametrize(
    ("fin", "esperada"),
    [
        ("2027-06-01", None),  # más de seis meses
        ("2027-03-19", 6),  # justo seis meses
        ("2027-01-10", 6),
        ("2026-12-19", 3),
        ("2026-11-01", 3),
        ("2026-10-19", 1),
        ("2026-09-20", 1),
        ("2026-09-19", None),  # vence hoy: ya no hay renovación que preparar
        ("2026-01-01", None),
        (None, None),
    ],
)
def test_avisa_de_la_ventana_mas_urgente(fin: str | None, esperada: int | None) -> None:
    assert ventana_cruzada(fin, _HOY) == esperada


@pytest.fixture()
def eventos(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El outbox: ``get_events`` lee lo ya avisado y ``append_domain_event`` escribe."""
    doble = MagicMock()
    doble.get_events.return_value = []
    monkeypatch.setattr("db.events.get_events", doble.get_events)
    monkeypatch.setattr("db.events.append_domain_event", doble.append_domain_event)
    return doble


def test_emite_un_evento_por_contrato_y_ventana(repo: MagicMock, eventos: MagicMock) -> None:
    from db.repositories.notification_preferences import TIPOS
    from shared.events import especificacion, validar_payload

    repo.vencen_entre.return_value = [_contrato()]

    assert emitir_avisos_de_fin(_HOY) == 1

    eventos.get_events.assert_called_once_with(
        "contrato_cartera", 11, event_type=EVENTO_CARTERA_VENCE
    )
    tipo, agregado, tipo_agregado, payload = eventos.append_domain_event.call_args.args
    assert (tipo, agregado, tipo_agregado) == (EVENTO_CARTERA_VENCE, 11, "contrato_cartera")
    assert (payload["meses"], payload["fecha_fin"]) == (3, "2026-11-30")
    assert payload["vence"] == "2026-11-30"
    assert payload["destinatarios"] == [42]
    assert eventos.append_domain_event.call_args.kwargs == {"organization_id": 3}
    # La consulta mira de mañana a seis meses vista.
    repo.vencen_entre.assert_called_once_with(desde_iso="2026-09-20", hasta_iso="2027-03-20")

    # El payload cumple el catálogo y el aviso se puede apagar en Ajustes.
    validar_payload(EVENTO_CARTERA_VENCE, payload)
    spec = especificacion(EVENTO_CARTERA_VENCE)
    assert spec.clave_ajustes == "pursuit.cartera_vence"
    assert spec.clave_ajustes in dict(TIPOS)
    assert "in_app" in spec.canales


def test_no_repite_la_misma_ventana_pero_si_avisa_de_una_prorroga(
    repo: MagicMock, eventos: MagicMock
) -> None:
    eventos.get_events.return_value = [{"payload": {"meses": 3, "fecha_fin": "2026-11-30"}}]

    repo.vencen_entre.return_value = [_contrato()]
    assert emitir_avisos_de_fin(_HOY) == 0
    eventos.append_domain_event.assert_not_called()

    repo.vencen_entre.return_value = [_contrato(fecha_fin_efectiva="2026-12-30")]
    assert emitir_avisos_de_fin(_HOY) == 1
    assert eventos.append_domain_event.call_args.args[3]["fecha_fin"] == "2026-12-30"


def test_sin_responsable_sale_sin_destinatarios(repo: MagicMock, eventos: MagicMock) -> None:
    repo.vencen_entre.return_value = [_contrato(responsible_user_id=None)]

    emitir_avisos_de_fin(_HOY)

    assert eventos.append_domain_event.call_args.args[3]["destinatarios"] == []


def test_cada_ventana_es_una_notificacion_distinta() -> None:
    """El único de `user_notifications` es por tipo y expediente: sin el
    discriminante, el aviso de tres meses chocaría con el de seis."""
    from scheduler.jobs.event_dispatch import _tipo_notificacion
    from shared.events import especificacion

    tipos = {
        _tipo_notificacion(
            {"id": i, "payload": {"cartera_id": 11, "meses": m, "fecha_fin": "2026-11-30"}},
            especificacion(EVENTO_CARTERA_VENCE),
        )
        for i, m in enumerate((6, 3, 1))
    }
    assert len(tipos) == 3
    assert all(t.startswith("cartera_vence:11:") for t in tipos)


def test_el_paso_diario_es_advisory() -> None:
    from scheduler.pipeline_runs import CANONICAL_STEPS, STEP_TIER

    assert "cartera_avisos" in CANONICAL_STEPS
    assert STEP_TIER["cartera_avisos"] == "advisory"


def test_el_paso_diario_sincroniza_antes_de_avisar(monkeypatch: pytest.MonkeyPatch) -> None:
    """Al revés, el aviso saldría con la fecha de fin anterior a la prórroga."""
    orden = MagicMock()
    orden.sincronizar.return_value = cartera.ResumenSincronizacion()
    monkeypatch.setattr(pasos, "_run_periodic", lambda _nombre, _ttl, fn: fn() or "ok")
    monkeypatch.setattr(cartera, "sincronizar_cartera", orden.sincronizar)
    monkeypatch.setattr(cartera, "emitir_avisos_de_fin", orden.avisar)

    assert pasos._run_cartera_avisos() == "ok"

    assert orden.mock_calls[0] == call.sincronizar(dry_run=False)
    assert orden.mock_calls[-1] == call.avisar()


@pytest.fixture()
def escrituras(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Ámbito en la organización 3; anota si cada resolución pidió escribir."""
    pedidas: list[bool] = []

    def _resolver(*_a: object, write: bool) -> tuple[int, str]:
        pedidas.append(write)
        return 3, "member"

    monkeypatch.setattr("services.organizations.alcance_resuelto", alcance_doble(_resolver))
    return pedidas


@pytest.fixture()
def oportunidad(monkeypatch: pytest.MonkeyPatch, escrituras: list[bool]) -> MagicMock:
    """``crear`` da la oportunidad 99 y ``comentar`` escribe su nota."""
    doble = MagicMock()
    doble.crear.return_value = (MagicMock(id=99), True)
    monkeypatch.setattr("services.pursuits.create_pursuit", doble.crear)
    monkeypatch.setattr("services.pursuit_comments.add_comment", doble.comentar)
    return doble


def test_preparar_renovacion_crea_la_oportunidad_y_la_enlaza(
    repo: MagicMock, oportunidad: MagicMock
) -> None:
    repo.get.return_value = _contrato()
    repo.marcar_renovacion.return_value = True

    resultado = preparar_renovacion(5, 11, " LIC-2 ")

    assert resultado.model_dump() == {
        "cartera_id": 11,
        "renovacion_pursuit_id": 99,
        "creada": True,
    }
    cuerpo = oportunidad.crear.call_args.args[1]
    assert (cuerpo.licitacion_id, cuerpo.organization_id) == ("LIC-2", 3)
    repo.marcar_renovacion.assert_called_once_with(
        organization_id=3, cartera_id=11, renovacion_pursuit_id=99
    )
    nota = oportunidad.comentar.call_args.args[2].body
    assert "LIC-1" in nota and "#7" in nota


def test_idempotente_si_ya_habia_renovacion(repo: MagicMock, oportunidad: MagicMock) -> None:
    repo.get.return_value = _contrato(renovacion_pursuit_id=55)

    resultado = preparar_renovacion(5, 11, "LIC-2")

    assert (resultado.renovacion_pursuit_id, resultado.creada) == (55, False)
    oportunidad.crear.assert_not_called()


def test_carrera_gana_el_enlace_ya_escrito(repo: MagicMock, oportunidad: MagicMock) -> None:
    repo.get.side_effect = [_contrato(), _contrato(renovacion_pursuit_id=60)]
    repo.marcar_renovacion.return_value = False

    resultado = preparar_renovacion(5, 11, "LIC-2")

    assert (resultado.renovacion_pursuit_id, resultado.creada) == (60, False)
    oportunidad.comentar.assert_not_called()


@pytest.mark.parametrize(
    ("contrato", "licitacion", "error"),
    [
        (_contrato(), "LIC-1", RenovacionInvalidaError),
        (None, "LIC-2", CarteraNoEncontradaError),
    ],
    ids=["el-expediente-vigente", "de-otra-organizacion"],
)
def test_preparar_renovacion_rechaza(
    repo: MagicMock,
    oportunidad: MagicMock,
    contrato: dict[str, Any] | None,
    licitacion: str,
    error: type[Exception],
) -> None:
    repo.get.return_value = contrato

    with pytest.raises(error):
        preparar_renovacion(5, 11, licitacion)
    oportunidad.crear.assert_not_called()


def test_la_nota_fallida_no_deshace_la_renovacion(repo: MagicMock, oportunidad: MagicMock) -> None:
    repo.get.return_value = _contrato()
    repo.marcar_renovacion.return_value = True
    oportunidad.comentar.side_effect = RuntimeError("x")

    assert preparar_renovacion(5, 11, "LIC-2").creada is True


def test_guarda_la_fecha_de_fin_manual_y_devuelve_el_contrato_con_su_ventana(
    repo: MagicMock, escrituras: list[bool], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cartera, "tabla_vigente", tabla_de_ejemplo)
    # La cláusula de prórroga sale del pliego, en la base.
    monkeypatch.setattr(cartera, "clausulas_de_prorroga", lambda _descripciones: {})
    repo.get.return_value = _contrato(fecha_fin_efectiva=None, fecha_fin_origen=None)
    repo.fijar_fecha_fin.return_value = True
    repo.list_for_organization.return_value = [
        _contrato(
            fecha_fin_efectiva="2027-06-30",
            fecha_fin_origen="manual",
            cpv="72250000",
            sistema_contratacion=None,
            duracion_meses=27,
            importe_base_sin_iva=100_000.0,
            valor_estimado=200_000.0,
        )
    ]

    contrato = fijar_fecha_fin(5, 11, date(2027, 6, 30))

    repo.fijar_fecha_fin.assert_called_once_with(
        organization_id=3, cartera_id=11, fecha_fin="2027-06-30"
    )
    assert (contrato.fecha_fin_efectiva, contrato.fecha_fin_origen) == ("2027-06-30", "manual")
    # La relicitación se espera a partir de la fecha recién puesta.
    assert (contrato.relicitacion_desde, contrato.relicitacion_hasta) == (
        date(2027, 11, 29),
        date(2028, 9, 1),
    )
    assert (contrato.relicitacion_grupo, contrato.relicitacion_n) == ("una", 91)
    assert escrituras == [True]


@pytest.mark.parametrize(
    ("contrato", "fecha", "error", "motivo"),
    [
        (None, date(2027, 6, 30), CarteraNoEncontradaError, None),
        (_contrato(), date(2025, 3, 31), FechaFinInvalidaError, "anterior al inicio"),
    ],
    ids=["de-otra-organizacion", "anterior-al-inicio"],
)
def test_fijar_fecha_fin_rechaza(
    repo: MagicMock,
    escrituras: list[bool],
    contrato: dict[str, Any] | None,
    fecha: date,
    error: type[Exception],
    motivo: str | None,
) -> None:
    repo.get.return_value = contrato

    with pytest.raises(error, match=motivo):
        fijar_fecha_fin(5, 11, fecha)
    repo.fijar_fecha_fin.assert_not_called()
