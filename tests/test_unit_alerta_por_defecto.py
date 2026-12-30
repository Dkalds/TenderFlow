"""Alerta por defecto (D53): qué reglas salen del ámbito y a nombre de quién, sin BD."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import services.watchlist_rules as mod
from shared.dto import OrganizationSettings


def _reglas(**ambito: Any) -> list[mod.WatchlistRule]:
    return mod.reglas_por_defecto(OrganizationSettings(**ambito))


def test_una_regla_diaria_por_tecnologia() -> None:
    reglas = _reglas(tecnologias=["sap", "Oracle"])
    assert [(r.tecnologia, r.nombre) for r in reglas] == [
        ("SAP", "Alerta por defecto · SAP"),
        ("ORACLE", "Alerta por defecto · ORACLE"),
    ]
    assert {r.frequency for r in reglas} == {"daily"}
    assert all(r.active for r in reglas)


@pytest.mark.parametrize(
    ("ambito", "esperado"),
    [
        pytest.param({}, (None, None, None, (), ()), id="sin_declarar"),
        # Con uno rellena el campo de un valor; con varios, las listas.
        pytest.param(
            {"cpvs": ["72"], "ccaas": ["Madrid"]},
            ("72", "Madrid", None, ("72",), ("Madrid",)),
            id="uno",
        ),
        pytest.param(
            {"cpvs": ["72", "48"], "ccaas": ["Madrid", "Galicia"]},
            (None, None, None, ("72", "48"), ("Madrid", "Galicia")),
            id="varios",
        ),
        pytest.param({"importe_min": 100_000}, (None, None, 100_000, (), ()), id="importe"),
        pytest.param({"importe_min": 0}, (None, None, None, (), ()), id="importe_cero"),
    ],
)
def test_la_regla_filtra_por_todo_lo_declarado(
    ambito: dict[str, Any], esperado: tuple[Any, ...]
) -> None:
    (regla,) = _reglas(tecnologias=["SAP"], **ambito)
    assert (
        regla.cpv,
        regla.ccaa,
        regla.min_importe,
        regla.cpvs_efectivos,
        regla.ccaas_efectivas,
    ) == esperado


def test_con_el_ambito_al_maximo_se_puede_pausar_y_editar() -> None:
    """El PUT manda la regla entera: con un tope menor que el del ámbito daba 422."""
    from api.routes.watchlist_rules import WatchlistRuleBody

    cpvs = [str(n) for n in range(10, 60)]
    ccaas = [f"Comunidad {n}" for n in range(25)]
    (regla,) = _reglas(tecnologias=["SAP"], cpvs=cpvs, ccaas=ccaas)
    cuerpo = WatchlistRuleBody(**regla.model_dump(include=set(WatchlistRuleBody.model_fields)))
    assert (cuerpo.cpvs, cuerpo.ccaas) == (cpvs, ccaas)


def test_como_mucho_cinco_reglas_en_el_orden_guardado() -> None:
    tecnologias = ["SAP", "ORACLE", "MICROSOFT", "SALESFORCE", "SERVICENOW", "WORKDAY", "IBM"]
    assert mod.MAX_REGLAS_POR_DEFECTO == 5
    assert [r.tecnologia for r in _reglas(tecnologias=tecnologias)] == tecnologias[:5]


def test_sin_tecnologias_una_por_cpv() -> None:
    reglas = _reglas(cpvs=["72", "48"], ccaas=["Madrid"])
    assert [(r.cpv, r.tecnologia, r.ccaa) for r in reglas] == [
        ("72", None, "Madrid"),
        ("48", None, "Madrid"),
    ]
    assert reglas[0].nombre == "Alerta por defecto · CPV 72"


def test_sin_tecnologias_ni_cpvs_ninguna() -> None:
    """Una regla sin criterio casaría con el corpus entero."""
    assert _reglas() == []
    assert _reglas(ccaas=["Madrid"], importe_min=1) == []


# ── La escritura ────────────────────────────────────────────────────────────


@pytest.fixture()
def crear() -> Iterator[MagicMock]:
    with patch.object(mod, "crear_reglas_por_defecto", return_value=[41]) as doble:
        yield doble


def test_queda_a_nombre_de_quien_guarda_y_con_su_correo(crear: MagicMock) -> None:
    with patch("db.users.get_user_by_id", return_value={"email": "owner@example.test"}):
        ids = mod.asegurar_alerta_por_defecto(7, 3, OrganizationSettings(tecnologias=["SAP"]))

    assert ids == [41]
    # Solo el id: la clave heredada la deriva la base (v181, ADR-030 fase 3).
    organization_id, user_id, (valor,) = crear.call_args.args
    assert (organization_id, user_id) == (7, 3)
    assert crear.call_args.kwargs["email"] == "owner@example.test"
    assert (valor["tecnologia"], valor["frequency"], valor["active"]) == ("SAP", "daily", 1)


def test_sin_correo_no_crea_nada(crear: MagicMock) -> None:
    ajustes = OrganizationSettings(tecnologias=["SAP"])
    with patch("db.users.get_user_by_id", return_value={"email": None}):
        assert mod.asegurar_alerta_por_defecto(7, 3, ajustes) == []
    crear.assert_not_called()


def test_sin_ambito_ni_siquiera_lee_al_usuario(crear: MagicMock) -> None:
    with patch("db.users.get_user_by_id") as leer:
        assert mod.asegurar_alerta_por_defecto(7, 3, OrganizationSettings()) == []
    leer.assert_not_called()
    crear.assert_not_called()
