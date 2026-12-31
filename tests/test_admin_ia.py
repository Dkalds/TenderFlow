"""Ops › Ejecuciones: el gasto de la IA, sus modelos y el interruptor que la apaga."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

import llm.budget as budget_mod
from api.errors import TIPO_IA_APAGADA
from config import settings
from db.feature_flags import FLAG_IA_APAGADA, set_flag
from db.repositories import modelos_llm
from db.repositories.modelos_llm import Evaluacion
from db.users import anonymize_user
from llm.budget import BudgetGuard, IAApagada
from tests.escenarios import sembrar_licitacion
from tests.test_llm_budget import FakeRedis
from tests.usuarios import (
    autenticado_como,
    crear_organizacion,
    crear_usuario,
    crear_usuario_con_organizacion,
    principal_de_sesion,
)

RUTA = "/api/v1/admin/ia"


@pytest.fixture
def admin(client: Any) -> Iterator[Any]:
    with autenticado_como(principal_de_sesion(1, is_admin=True)):
        yield client


@pytest.fixture
def guard(monkeypatch: pytest.MonkeyPatch) -> BudgetGuard:
    """El guard del proceso, con un Redis de pega y sin nada recordado de otro test."""
    nuevo = BudgetGuard(
        daily_limit_usd=5.0, monthly_limit_usd=50.0, mode="enforce", redis_client=FakeRedis()
    )
    monkeypatch.setattr(budget_mod, "_guard", nuevo)
    return nuevo


def test_solo_la_ve_un_administrador(client: Any) -> None:
    with autenticado_como(principal_de_sesion(2)):
        assert client.get(RUTA).status_code == 403


def test_dice_lo_gastado_y_quien_mas_gasta_hoy(admin: Any, guard: BudgetGuard) -> None:
    ana = crear_usuario("ana@example.test")
    crear_usuario("bea@example.test")
    carla, personal = crear_usuario_con_organizacion("carla@example.test")
    equipo = crear_organizacion("Equipo")
    guard.record(3.0, str(ana), str(equipo))
    guard.record(1.0, str(carla), str(personal))

    estado = admin.get(RUTA).json()

    assert (estado["apagada"], estado["modo"]) == (False, "corta")
    assert estado["hoy"] == {"gastado_usd": 4.0, "tope_usd": 5.0, "pct": 80}
    assert estado["mes"] == {"gastado_usd": 4.0, "tope_usd": 50.0, "pct": 8}
    # El espacio personal de Carla no se repite como organización.
    assert estado["organizaciones"] == [{"id": equipo, "nombre": "Equipo", "gastado_usd": 3.0}]
    assert [(u["nombre"], u["gastado_usd"]) for u in estado["usuarios"]] == [
        ("ana@example.test", 3.0),
        ("carla@example.test", 1.0),
    ]


def test_lo_de_los_trabajos_automaticos_es_lo_que_no_gasto_ninguna_persona(
    admin: Any, guard: BudgetGuard
) -> None:
    """Sin restar dos veces a una persona y su equipo, ni sumar lo de quien borró su cuenta hoy."""
    ana = crear_usuario("ana@example.test")
    borrada = crear_usuario("borrada@example.test")
    guard.record(1.0, str(ana), str(crear_organizacion("Equipo")))
    guard.record(0.5, str(borrada))
    guard.record(3.2)
    anonymize_user(borrada)

    estado = admin.get(RUTA).json()

    assert estado["trabajos_automaticos_hoy_usd"] == pytest.approx(3.2)
    assert [u["nombre"] for u in estado["usuarios"]] == ["ana@example.test", "Cuenta eliminada"]


def test_sin_trabajos_automaticos_el_redondeo_no_da_un_gasto_negativo(
    admin: Any, guard: BudgetGuard
) -> None:
    personas = [crear_usuario(f"p{i}@example.test") for i in range(3)]
    # Sumadas de una en una, como en Redis, dan un pelo menos que con ``sum``.
    for usd, persona in zip((0.1, 0.4, 0.1), personas, strict=True):
        guard.record(usd, str(persona))

    assert admin.get(RUTA).json()["trabajos_automaticos_hoy_usd"] == 0


def test_sin_redis_no_hay_dato_en_vez_de_un_cero(
    admin: Any, guard: BudgetGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(guard, "_redis", FakeRedis("incrbyfloat", "mget"))
    guard.record(3.0)  # queda en la memoria del proceso, que solo sabe de lo suyo
    monkeypatch.setattr(guard, "monthly_limit_usd", 0.0)

    estado = admin.get(RUTA).json()

    assert estado["hoy"] == {"gastado_usd": None, "tope_usd": 5.0, "pct": None}
    assert estado["mes"] == {"gastado_usd": None, "tope_usd": None, "pct": None}
    assert (estado["organizaciones"], estado["usuarios"]) == (None, None)
    assert estado["trabajos_automaticos_hoy_usd"] is None


def test_dice_que_modelo_hace_cada_tarea_y_que_saco(admin: Any, guard: BudgetGuard) -> None:
    def _examinado(modelo: str, estado: Any, medida: float) -> None:
        modelos_llm.guardar(Evaluacion(modelo, "etiquetado", estado, medida, 40, 2.0, None))

    _examinado("casa/titular", "apto", 0.86)
    _examinado("casa/reserva", "apto", 0.95)
    _examinado("casa/suspenso", "descartado", 0.2)
    modelos_llm.poner_titular("etiquetado", "casa/titular", referencia=0.95)

    etiquetado, fichas = admin.get(RUTA).json()["modelos"]

    assert (etiquetado["modelo"], etiquetado["aprobado"]) == ("casa/titular", True)
    assert (etiquetado["medida"], etiquetado["degradado"]) == (0.86, True)
    assert etiquetado["examinados"] == 3
    assert etiquetado["evaluado_at"] and etiquetado["titular_desde"]
    # Sin examen: el de la configuración, sin nota.
    assert fichas["modelo"] == settings.PLIEGO_FACTS_MODEL
    assert (fichas["aprobado"], fichas["examinados"], fichas["medida"]) == (False, 0, None)


# ── El interruptor ───────────────────────────────────────────────────────────


def test_el_boton_apaga_la_ia_y_la_vuelve_a_encender(admin: Any, guard: BudgetGuard) -> None:
    """CU-20 — con la bandera real: quien la lee es el registro que hace ``db/connection.py``."""

    def _poner(apagada: bool) -> None:
        cuerpo = {"flags": [{"flag": FLAG_IA_APAGADA, "enabled": apagada, "rollout_pct": 100}]}
        assert admin.put("/api/v1/feature-flags", json=cuerpo).status_code == 200
        guard._releer_apagada_en = 0.0  # pasa el minuto

    guard.mode = "monitor"
    _poner(True)
    assert admin.get(RUTA).json()["apagada"] is True
    with pytest.raises(IAApagada):
        guard.check()

    _poner(False)
    assert admin.get(RUTA).json()["apagada"] is False
    guard.check()


def test_un_porcentaje_a_medias_no_la_apaga(admin: Any, guard: BudgetGuard) -> None:
    set_flag(FLAG_IA_APAGADA, rollout_pct=50)
    assert admin.get(RUTA).json()["apagada"] is False
    guard.check()


@pytest.mark.parametrize(
    ("ruta", "cuerpo"),
    [
        ("ask", {"question": "¿Qué licitaciones de SAP hay abiertas?"}),
        ("licitaciones/EXP-IA/resumen", {}),
        ("licitaciones/EXP-IA/guion", None),
        ("licitaciones/EXP-IA/ficha-pliego/extract-async", None),
    ],
    ids=["asistente", "resumen", "guion", "ficha"],
)
@pytest.mark.parametrize(
    ("apagada", "tipo", "detalle"),
    [
        (True, TIPO_IA_APAGADA, "La IA está apagada por el administrador de la plataforma."),
        (
            False,
            "https://licitaciones-sap/errors/too-many-requests",
            "La plataforma ha llegado a su límite de uso de la IA por hoy. "
            "Vuelve a intentarlo mañana.",
        ),
    ],
    ids=["apagada", "tope-agotado"],
)
def test_sin_ia_quien_la_pide_lee_por_que_sin_importes(
    client: Any,
    auth: dict[str, str],
    guard: BudgetGuard,
    monkeypatch: pytest.MonkeyPatch,
    apagada: bool,
    tipo: str,
    detalle: str,
    ruta: str,
    cuerpo: dict[str, Any] | None,
) -> None:
    from db.repositories.jobs import JobsRepository
    from services.jobs import TIPO_FICHA_PLIEGO

    sembrar_licitacion("EXP-IA", "Mantenimiento SAP")
    # El guion mira la IA solo si hay pliego que leer; aquí basta con que llegue a mirarla.
    monkeypatch.setattr("api.routes.licitaciones.pliegos.generar_guion", lambda _id: guard.check())
    if apagada:
        set_flag(FLAG_IA_APAGADA)
    else:
        monkeypatch.setattr("observability.alerts.notify", MagicMock(return_value="enviada"))
        guard.record(5.0032)

    respuesta = client.post(f"/api/v1/{ruta}", json=cuerpo, headers=auth)

    assert respuesta.status_code == 429, respuesta.text
    problema = respuesta.json()
    assert (problema["type"], problema["detail"]) == (tipo, detalle)
    assert not JobsRepository().buscar_activo(
        tipo=TIPO_FICHA_PLIEGO, campo="licitacion_id", valor="EXP-IA"
    )


def test_el_navegador_reconoce_el_tipo() -> None:
    fuente = Path(__file__).resolve().parents[1] / "web" / "src" / "lib" / "query-feedback.ts"
    assert f'"{TIPO_IA_APAGADA}"' in fuente.read_text(encoding="utf-8")
