"""El tope diario LLM por organización se aplica en las rutas que gastan.

Van por HTTP y con dos personas de la misma organización: el principal de
``require_any_auth`` no trae ``organization_id``, así que el cubo solo se alimenta si la
ruta resuelve la organización.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.repositories.organizations import OrganizationRepository
from llm.budget import BudgetGuard, LLMBudgetExceeded, _current_org
from tests.claves import clave_de_prueba, dueno_de_prueba
from tests.recorridos import maquina

_ASK = "/api/v1/ask"
_LICITACION = "/api/v1/licitaciones/EXP-C29"
_PREGUNTA = {"question": "¿Qué licitaciones de SAP hay abiertas?"}


@pytest.fixture()
def equipo(api_db: Any) -> dict[str, Any]:
    """Una organización con miembro y viewer, cada uno con su cliente."""
    repo = OrganizationRepository()
    org_id = int(repo.create_organization("Equipo", dueno_de_prueba("owner"))["id"])

    def persona(rol: str) -> Any:
        user_id = dueno_de_prueba(rol)
        repo.add_membership(org_id, user_id, rol)
        scopes = "ask:read,licitaciones:read,licitaciones:write"
        return maquina(clave_de_prueba(rol, scopes=scopes, user_id=user_id))

    return {
        "org": {"organization_id": org_id},
        "miembro": persona("member"),
        "lector": persona("viewer"),
    }


@pytest.mark.parametrize(
    ("ruta", "cuerpo"), [(_ASK, _PREGUNTA), (f"{_LICITACION}/resumen", {})], ids=["ask", "resumen"]
)
def test_el_gasto_de_un_companero_agota_el_tope_de_la_organizacion(
    equipo: dict[str, Any], ruta: str, cuerpo: dict[str, Any]
) -> None:
    guard = BudgetGuard(
        daily_limit_usd=1000.0,
        monthly_limit_usd=10000.0,
        daily_limit_usd_per_user=1000.0,
        daily_limit_usd_per_org=1.0,
        mode="enforce",
    )
    guard.record(2.0, "otra-persona", str(equipo["org"]["organization_id"]))
    with patch("llm.budget.get_budget_guard", return_value=guard):
        resp = equipo["miembro"].post(ruta, params=equipo["org"], json=cuerpo)
    assert resp.status_code == 429, resp.text
    assert "organización" in resp.json()["detail"]


def test_sin_organizacion_explicita_el_cubo_es_el_de_la_personal(equipo: dict[str, Any]) -> None:
    """Omitir ``organization_id`` resuelve la personal: hay cubo, pero es otro."""
    guard = MagicMock()
    guard.check.side_effect = LLMBudgetExceeded("daily", 2.0, 1.0, scope="org")
    with patch("llm.budget.get_budget_guard", return_value=guard):
        resp = equipo["miembro"].post(_ASK, json=_PREGUNTA)
    assert resp.status_code == 429
    _sujeto, organizacion = guard.check.call_args.args
    assert organizacion not in (None, str(equipo["org"]["organization_id"]))


def test_quien_no_es_del_equipo_no_puede_gastar_a_su_cuenta(equipo: dict[str, Any]) -> None:
    ajena = maquina(clave_de_prueba("ajena", scopes="ask:read"))
    assert ajena.post(_ASK, params=equipo["org"], json=_PREGUNTA).status_code == 403


def test_el_guion_atribuye_el_gasto_a_la_organizacion(equipo: dict[str, Any]) -> None:
    """Aquí el gasto se apunta dentro del servicio, con la organización del contexto."""
    vista: list[str | None] = []

    def _captura(*_args: object, **_kwargs: object) -> Any:
        vista.append(_current_org.get())
        raise ValueError("sin pliegos")

    with patch("api.routes.licitaciones.pliegos.generar_guion", side_effect=_captura):
        equipo["miembro"].post(f"{_LICITACION}/guion", params=equipo["org"])
    assert vista == [str(equipo["org"]["organization_id"])]


def test_la_extraccion_se_encola_a_cuenta_de_la_organizacion(equipo: dict[str, Any]) -> None:
    """El worker cobra al ``organization_id`` del job (``ejecutar_ficha_pliego``).

    Un viewer no la lanza: extraer sobrescribe la ficha vigente.
    """
    ruta = f"{_LICITACION}/ficha-pliego/extract-async"
    with (
        patch("api.routes.licitaciones.pliegos._lic_repo.exists", return_value=True),
        patch("services.jobs.enqueue", return_value=1) as encolar,
    ):
        assert equipo["lector"].post(ruta, params=equipo["org"]).status_code == 403
        encolar.assert_not_called()

        assert equipo["miembro"].post(ruta, params=equipo["org"]).status_code == 202
    assert encolar.call_args.kwargs == equipo["org"]
