"""Las fichas que el cierre de la pasada pide por adelantado para el Radar.

CU-10 — quien abre las primeras de su Radar encuentra el pliego ya leído. Recorre
el camino real, del ranking de cada persona a la cola; el modelo no se llama.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from config import settings
from db import radar_dismissals
from db.repositories.organizations import OrganizationRepository
from db.users import deactivate_user
from scheduler import pipeline_pasos_impl
from scheduler import worker as worker_mod
from services import jobs
from services.analytics.scoring import ScoringFilters, get_scoring
from services.digest_pliego import MAX_FICHAS_POR_PASADA, encolar_fichas
from services.fichas_del_radar import PRIMERAS_POR_PERSONA, pedir_fichas_del_radar
from services.pursuits import create_pursuit
from shared.dto import PursuitCreate
from tests.escenarios import sembrar_licitacion
from tests.recorridos import sembrar_documento, sembrar_ficha
from tests.usuarios import crear_usuario_con_organizacion


def _abierta(lic: str) -> None:
    hoy = datetime.now(UTC)
    sembrar_licitacion(
        lic,
        f"Soporte {lic}",
        estado="PUB",
        tecnologia="SAP",
        fecha_publicacion=hoy.date().isoformat(),
        fecha_limite=(hoy + timedelta(days=20)).isoformat(),
    )
    sembrar_documento(lic, status="pending")


def _en_cola() -> list[jobs.Job]:
    """Los trabajos de ficha, en el orden en que se atenderán."""
    lista = []
    while (job := _reclamar()) is not None:
        lista.append(job)
    return lista


def _reclamar() -> jobs.Job | None:
    from db.connection import connect

    with connect() as c:
        c.execute("UPDATE jobs SET run_after = run_after - interval '1 hour'")
    return jobs.claim("test")


def _licitaciones(trabajos: Sequence[jobs.Job]) -> list[str]:
    return [str(job.payload["licitacion_id"]) for job in trabajos]


def test_el_cierre_pide_las_primeras_del_radar_de_la_persona(tmp_db: object) -> None:
    user, org = crear_usuario_con_organizacion("radar@example.test")
    for i in range(PRIMERAS_POR_PERSONA + 3):
        _abierta(f"RAD-{i:02d}")
    radar_dismissals.add("RAD-00", user_id=user, organization_id=org)
    sembrar_ficha("RAD-01")
    alta = PursuitCreate(licitacion_id="RAD-02", organization_id=org)
    pursuit, _creada = create_pursuit(user, alta)
    # Por ids sigue saliendo, con su oportunidad; del ranking desaparece.
    (anotada,) = get_scoring(
        ScoringFilters(ids=["RAD-02"]), organization_id=org, user_id=user
    ).opportunities
    assert (anotada.pursuit_id, anotada.pursuit_status) == (pursuit.id, "identified")
    ranking = get_scoring(
        ScoringFilters(
            limit=PRIMERAS_POR_PERSONA, exclude_dismissed=True, exclude_con_oportunidad=True
        ),
        organization_id=org,
        user_id=user,
    )
    primeras = [o.id_externo for o in ranking.opportunities]
    _en_cola()  # fuera el aviso que encola abrir la oportunidad

    with patch("scheduler.pipeline_pasos_impl._es_ventana_de_entrega", return_value=False):
        pipeline_pasos_impl._run_digests()

    trabajos = _en_cola()
    assert not {"RAD-00", "RAD-02"} & set(primeras)
    assert "RAD-01" in primeras
    # Solo las que ve primero: la que ya tiene ficha no deja su sitio a la undécima.
    assert _licitaciones(trabajos) == [lic for lic in primeras if lic != "RAD-01"]
    assert all(job.payload["anticipada"] and job.organization_id is None for job in trabajos)


@contextmanager
def _radares(*tops: list[str]) -> Iterator[None]:
    """Un Radar por cuenta, en el orden dado y con las primeras que se digan."""
    cuentas = [(i, i) for i in range(len(tops))]

    def _scoring(_filtros: object, *, organization_id: int, user_id: int) -> SimpleNamespace:
        return SimpleNamespace(
            opportunities=[SimpleNamespace(id_externo=lic) for lic in tops[user_id]]
        )

    with (
        patch.object(OrganizationRepository, "membresias_con_cuenta_activa", return_value=cuentas),
        patch("services.fichas_del_radar.get_scoring", side_effect=_scoring),
    ):
        yield


def test_el_cupo_se_reparte_por_rondas_y_despues_de_lo_del_correo(tmp_db: object) -> None:
    for lic in ("A1", "A2", "A3", "AMBAS", "B2", "CORREO"):
        _abierta(lic)
    encolar_fichas(["CORREO"])
    with _radares(["A1", "AMBAS", "A2", "A3"], ["AMBAS", "B2"]):
        assert pedir_fichas_del_radar(ya_pedidas=MAX_FICHAS_POR_PASADA - 4) == 4

    assert _licitaciones(_en_cola()) == ["CORREO", "A1", "AMBAS", "B2", "A2"]


def test_lo_que_ya_esta_en_cola_no_gasta_un_hueco(tmp_db: object) -> None:
    for lic in ("CORREO", "A1"):
        _abierta(lic)
    encolar_fichas(["CORREO"])
    with _radares(["CORREO", "A1"]):
        assert pedir_fichas_del_radar(ya_pedidas=MAX_FICHAS_POR_PASADA - 1) == 1
    assert _licitaciones(_en_cola()) == ["CORREO", "A1"]


def test_un_radar_que_falla_no_deja_sin_fichas_a_los_demas(tmp_db: object) -> None:
    _abierta("B1")
    with (
        _radares([], []),
        patch(
            "services.fichas_del_radar.get_scoring",
            side_effect=[
                RuntimeError("perfil roto"),
                SimpleNamespace(opportunities=[SimpleNamespace(id_externo="B1")]),
            ],
        ),
    ):
        assert pedir_fichas_del_radar(ya_pedidas=0) == 1


def test_la_que_espera_turno_no_tapa_la_que_pide_una_persona_o_el_correo(tmp_db: object) -> None:
    """«Extraer ficha» sigue disponible, y el correo no depende de una que puede omitirse."""
    _abierta("A1")
    (anticipada,) = encolar_fichas(["A1"], anticipada=True)

    def _en_marcha() -> jobs.Job | None:
        return jobs.job_activo(
            jobs.TIPO_FICHA_PLIEGO, campo="licitacion_id", valor="A1", anticipadas=False
        )

    assert _en_marcha() is None
    (del_correo,) = encolar_fichas(["A1"])
    assert del_correo != anticipada
    assert encolar_fichas(["A1"]) == [del_correo]
    en_marcha = _en_marcha()
    assert en_marcha is not None and en_marcha.id == del_correo


def test_la_anticipada_que_ya_se_esta_leyendo_si_se_ve(tmp_db: object) -> None:
    _abierta("A1")
    (anticipada,) = encolar_fichas(["A1"], anticipada=True)
    assert _reclamar() is not None
    # El correo espera a esa misma: ya se está leyendo.
    assert encolar_fichas(["A1"]) == [anticipada]


def test_sin_huecos_no_se_puntua_nada(tmp_db: object) -> None:
    with patch("services.fichas_del_radar.get_scoring") as ranking:
        assert pedir_fichas_del_radar(ya_pedidas=MAX_FICHAS_POR_PASADA) == 0
    ranking.assert_not_called()


def test_se_acaba_el_tiempo_y_se_pide_lo_de_quien_ya_salio(tmp_db: object) -> None:
    for lic in ("A1", "B1"):
        _abierta(lic)
    reloj = SimpleNamespace(monotonic=iter([0.0, 1.0, 1e6]).__next__)
    with _radares(["A1"], ["B1"]), patch("services.fichas_del_radar.time", reloj):
        assert pedir_fichas_del_radar(ya_pedidas=0) == 1
    assert _licitaciones(_en_cola()) == ["A1"]


def test_solo_cuentan_las_cuentas_que_pueden_entrar(tmp_db: object) -> None:
    activa = crear_usuario_con_organizacion("activa@example.test")
    baja, _ = crear_usuario_con_organizacion("baja@example.test")
    deactivate_user(baja)

    assert OrganizationRepository().membresias_con_cuenta_activa() == [(activa[1], activa[0])]


def test_un_fallo_del_radar_no_para_el_correo(tmp_db: object) -> None:
    with (
        patch("services.fichas_del_radar.pedir_fichas_del_radar", side_effect=RuntimeError("x")),
        patch("scheduler.pipeline_pasos_impl._es_ventana_de_entrega", return_value=True),
        patch("scheduler.watchlist_alerts.send_pending_digests", return_value=0) as envio,
    ):
        assert pipeline_pasos_impl._run_digests()["daily"] == "ok"
    assert [c.args[0] for c in envio.call_args_list] == ["immediate", "daily", "weekly"]


@pytest.mark.parametrize(
    ("anticipada", "estado_previo", "gastado", "se_lee"),
    [
        (True, None, 24.0, True),
        (True, None, 25.0, False),
        (True, "extracted", 0.0, False),
        # El reintento de la que falló hace un momento.
        (True, "failed", 0.0, True),
        # Lo que pide una persona o el correo no para a mitad de mes.
        (False, None, 25.0, True),
    ],
)
def test_lo_anticipado_para_a_mitad_del_presupuesto(
    anticipada: bool, estado_previo: str | None, gastado: float, se_lee: bool
) -> None:
    previa = estado_previo and MagicMock(status=estado_previo, updated_at="ayer")
    ficha = MagicMock(status="extracted", field_count=1, evidence_count=1, updated_at="hoy")
    payload = {"licitacion_id": "EXP-1", "model": "m", "anticipada": anticipada}
    with (
        patch("services.rag.fact_sheet.run_background_extraction") as extraer,
        patch(
            "services.rag.fact_sheet.get_fact_sheet",
            side_effect=[previa, ficha],
        ),
        patch("llm.budget.get_budget_guard", return_value=MagicMock(spent=lambda _v: gastado)),
        patch.object(settings, "LLM_BUDGET_USD_MONTHLY", 50.0),
    ):
        resultado = worker_mod.ejecutar_ficha_pliego(MagicMock(id=1, payload=payload, intentos=1))

    assert extraer.called is se_lee
    assert ("omitida" in resultado) is not se_lee
