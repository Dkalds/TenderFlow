"""La foto mensual del previsto: una por organización y mes, y la que ve Dirección."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuits import PursuitRepository
from services.direccion import cuadro_de_direccion
from services.previsto_mensual import guardar_previstos_del_mes, previstos_desde
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar
from tests.usuarios import crear_usuario

HOY = date(2026, 9, 14)


def _organizacion(nombre: str) -> tuple[int, int]:
    user_id = crear_usuario(f"{nombre}@example.test")
    return user_id, int(OrganizationRepository().create_organization(nombre, user_id)["id"])


def _ganada(equipo: tuple[int, int], clave: str, importe: float | None, cierre: str) -> None:
    user_id, org_id = equipo
    sembrar_licitacion(clave, clave)
    insertar(
        "pursuits",
        licitacion_id=clave,
        organization_id=org_id,
        responsible_user_id=user_id,
        status="won",
        outcome="won",
        awarded_amount_eur=importe,
        identified_at="2026-01-10T00:00:00+00:00",
        closed_at=cierre,
        created_at="2026-01-10T00:00:00+00:00",
        updated_at="2026-01-10T00:00:00+00:00",
    )


def _guardados(org_id: int) -> list[tuple[str, float]]:
    return [
        (p.mes.isoformat(), p.fin_previsto_eur) for p in previstos_desde(org_id, date(2026, 1, 1))
    ]


def test_se_guarda_una_vez_al_mes_y_la_primera_manda(tmp_db: object) -> None:
    equipo = _organizacion("norte")
    _ganada(equipo, "PRE-1", 100_000, "2026-03-01T00:00:00+00:00")

    assert guardar_previstos_del_mes(HOY) == 1
    _ganada(equipo, "PRE-2", 50_000, "2026-09-10T00:00:00+00:00")
    assert guardar_previstos_del_mes(date(2026, 9, 30)) == 0
    assert _guardados(equipo[1]) == [("2026-09-01", 100_000)]

    assert guardar_previstos_del_mes(date(2026, 10, 2)) == 1
    assert _guardados(equipo[1]) == [("2026-09-01", 100_000), ("2026-10-01", 150_000)]


def test_sin_nada_que_prever_no_se_guarda_un_cero(tmp_db: object) -> None:
    """Con un cero guardado, el previsto que se vea a mitad de mes ya no entraría."""
    equipo = _organizacion("nueva")
    _ganada(equipo, "PRE-1", None, "2026-03-01T00:00:00+00:00")
    _organizacion("sin-oportunidades")

    assert guardar_previstos_del_mes(HOY) == 0
    _ganada(equipo, "PRE-2", 50_000, "2026-09-10T00:00:00+00:00")
    assert guardar_previstos_del_mes(HOY) == 1


def test_una_organizacion_que_falla_no_deja_a_las_demas_sin_el_suyo(
    tmp_db: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    rota, sana = _organizacion("rota"), _organizacion("sana")
    _ganada(rota, "PRE-1", 10_000, "2026-03-01T00:00:00+00:00")
    _ganada(sana, "PRE-2", 20_000, "2026-03-01T00:00:00+00:00")
    leer = PursuitRepository.metric_rows

    def _leer(self: PursuitRepository, organization_id: int, **kwargs: Any) -> Any:
        if organization_id == rota[1]:
            raise ValueError("fila rota")
        return leer(self, organization_id, **kwargs)

    monkeypatch.setattr(PursuitRepository, "metric_rows", _leer)
    with pytest.raises(RuntimeError, match="1 organización"):
        guardar_previstos_del_mes(HOY)
    assert (_guardados(rota[1]), _guardados(sana[1])) == ([], [("2026-09-01", 20_000)])


def test_direccion_ensena_los_de_este_anio_y_el_pasado_con_su_misma_cifra(
    tmp_db: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    equipo = _organizacion("norte")
    _ganada(equipo, "PRE-1", 100_000, "2026-03-01T00:00:00+00:00")
    sembrar_licitacion("PRE-2", "Presentada", importe=200_000, fecha_limite="2026-08-01")
    insertar(
        "pursuits",
        licitacion_id="PRE-2",
        organization_id=equipo[1],
        status="submitted",
        outcome="pending",
        offer_price_eur=180_000,
        identified_at="2026-06-01T00:00:00+00:00",
        created_at="2026-06-01T00:00:00+00:00",
        updated_at="2026-06-01T00:00:00+00:00",
    )
    for dia in (date(2024, 12, 1), date(2025, 11, 5), HOY):
        guardar_previstos_del_mes(dia)

    monkeypatch.setattr("services.direccion.hoy_peninsular", lambda *_: HOY)
    cuadro = cuadro_de_direccion(*equipo)
    assert cuadro.cumbre is not None
    assert [p.mes for p in cuadro.previstos][-1] == date(2026, 9, 1)
    assert date(2024, 12, 1) not in [p.mes for p in cuadro.previstos]
    assert cuadro.previstos[-1].fin_previsto_eur == cuadro.cumbre.fin_previsto_eur > 100_000
