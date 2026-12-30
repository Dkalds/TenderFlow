"""Las plantillas de organización que recibe un miembro nuevo: aceptar, definir y borrar. Sin BD.

Lo que copia ``aplicar_plantillas`` va contra Postgres en ``test_cuentas_objetivo_plantillas.py``.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any
from unittest.mock import MagicMock, create_autospec

import pytest
from pydantic import ValidationError

import services.organizations as org
import services.plantillas_miembro as svc
from db.repositories.cartera import PlantillasRepository
from services.plantillas_miembro import PlantillaMiembroIn
from services.watchlist_rules import WatchlistRule
from tests.dobles_tenencia import alcance_fijo

_EMAIL = "nuevo@example.com"


@pytest.fixture
def aplicar(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    doble = MagicMock()
    monkeypatch.setattr("services.cuentas.aplicar_plantillas", doble)
    return doble


@pytest.fixture
def repo_org(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El repositorio de organizaciones, con una invitación aceptada en la 7."""
    doble = MagicMock()
    doble.accept_invitations_for_email.return_value = [{"organization_id": 7}]
    monkeypatch.setattr(org, "_repo", doble)
    return doble


# La aceptación aplica las plantillas


@pytest.mark.parametrize(
    ("organizaciones", "aplicadas"),
    [([], []), ([7, 9, 7], [(7, 42), (9, 42)])],
    ids=["sin_invitaciones", "una_vez_por_organizacion"],
)
def test_aceptar_por_correo_aplica_las_plantillas_de_cada_organizacion(
    repo_org: MagicMock, aplicar: MagicMock, organizaciones: list[int], aplicadas: list[Any]
) -> None:
    repo_org.accept_invitations_for_email.return_value = [
        {"organization_id": o} for o in organizaciones
    ]
    assert org.accept_invitations_for_email(42, _EMAIL) == len(organizaciones)
    assert sorted(c.args for c in aplicar.call_args_list) == aplicadas


@pytest.mark.usefixtures("repo_org")
def test_un_fallo_copiando_no_deja_a_nadie_fuera(aplicar: MagicMock) -> None:
    aplicar.side_effect = RuntimeError("BD caída")
    assert org.accept_invitations_for_email(42, _EMAIL) == 1


def test_canjear_el_enlace_tambien_aplica_las_plantillas(
    repo_org: MagicMock, aplicar: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(org, "_invitation_signature_valid", lambda _token: True)
    monkeypatch.setattr(org, "OrganizationSummary", MagicMock())
    repo_org.get_pending_invitation_by_token.return_value = {"organization_id": 7, "email": _EMAIL}

    org.accept_invitation_token(42, _EMAIL, "token")

    aplicar.assert_called_once_with(7, 42)


# El contrato del alta


@pytest.mark.parametrize(
    "campos",
    [
        {"tipo": "regla"},
        # Una regla que no casaría con nada la recibiría cada miembro nuevo, y con una
        # provincia que no existe su lista de reglas dejaría de cargar.
        {"tipo": "regla", "regla": {"provincia": "sevilla"}},
        {"tipo": "regla", "regla": {"provincia": "Sevilla", "ccaa": "Galicia"}},
        {"tipo": "regla", "regla": {"min_importe": 200, "max_importe": 100}},
        {
            "tipo": "regla",
            "regla": {"cierre_desde": "2027-02-01", "cierre_hasta": "2027-01-01"},
        },
        {"tipo": "vista", "filters_json": "[1, 2]"},
        {"tipo": "vista", "filters_json": "no es json"},
        {"tipo": "tareas"},
    ],
    ids=str,
)
def test_una_plantilla_que_no_serviria_no_se_acepta(campos: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PlantillaMiembroIn.model_validate({"nombre": "x", **campos})


def test_la_regla_guarda_criterios_y_no_identidad() -> None:
    regla = WatchlistRule(
        id=99,
        keyword="SAP",
        ccaa="Madrid",
        organization_id=3,
        visibility="organization",
        cierre_hasta=date(2027, 3, 1),
    )
    plantilla = PlantillaMiembroIn(tipo="regla", nombre="SAP en Madrid", regla=regla)
    # Se guarda como JSON: ida y vuelta, como la base.
    contenido = json.loads(json.dumps(svc._contenido(plantilla)))
    assert not {"id", "organization_id", "visibility"} & set(contenido)
    # Es lo que `_copiar_para_miembro` hace con él: tiene que volver a ser una regla.
    copia = WatchlistRule(**contenido)
    assert (copia.keyword, copia.ccaa, copia.nombre) == ("SAP", "Madrid", "SAP en Madrid")
    assert copia.cierre_hasta == date(2027, 3, 1)


def test_la_vista_guarda_el_criterio_que_lee_la_copia() -> None:
    plantilla = PlantillaMiembroIn(tipo="vista", nombre="Madrid", filters_json='{"ccaa": "Madrid"}')
    assert svc._contenido(plantilla) == {"nombre": "Madrid", "criterio": {"ccaa": "Madrid"}}


# Leer, crear y borrar

_VISTA = PlantillaMiembroIn(tipo="vista", nombre="V", filters_json="{}")
_FILAS = [
    {"id": 1, "tipo": "regla", "nombre": "SAP", "contenido": {"keyword": "SAP"}},
    {"id": 2, "tipo": "vista", "nombre": "Madrid", "contenido": {"criterio": {"ccaa": "Madrid"}}},
    {"id": 3, "tipo": "tareas", "nombre": "Tareas", "contenido": {"tareas": []}},
]


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Una plantilla de cada tipo; quien llama es admin de la organización 7."""
    doble = create_autospec(PlantillasRepository, instance=True)
    doble.list_for_organization.return_value = _FILAS
    monkeypatch.setattr(svc, "_repo", doble)
    monkeypatch.setattr(svc, "alcance_resuelto", alcance_fijo(7, "admin"))
    return doble


def test_un_miembro_lee_las_de_miembro_y_no_puede_crear(
    repo: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(svc, "alcance_resuelto", alcance_fijo(7, "member"))

    salida = svc.leer_plantillas_miembro(5, 7)
    assert [p.id for p in salida.plantillas] == [1, 2]
    assert salida.plantillas[0].regla is not None
    assert json.loads(salida.plantillas[1].filters_json or "") == {"ccaa": "Madrid"}
    assert salida.puede_editar is False

    with pytest.raises(org.OrganizationPermissionError):
        svc.crear_plantilla_miembro(5, 7, _VISTA)
    repo.create.assert_not_called()


def test_un_admin_crea_y_el_tope_se_respeta(repo: MagicMock) -> None:
    svc.crear_plantilla_miembro(5, 7, _VISTA)
    creada = repo.create.call_args.kwargs
    assert (creada["tipo"], creada["organization_id"]) == ("vista", 7)

    repo.list_for_organization.return_value = [_FILAS[1]] * svc.MAX_PLANTILLAS
    with pytest.raises(svc.PlantillasLimiteError):
        svc.crear_plantilla_miembro(5, 7, _VISTA)
    repo.create.assert_called_once()


def test_borrar_la_plantilla_de_tareas_desde_aqui_es_no_encontrada(repo: MagicMock) -> None:
    with pytest.raises(svc.PlantillaNoEncontradaError):
        svc.borrar_plantilla_miembro(5, 7, 3)
    repo.delete.assert_not_called()

    svc.borrar_plantilla_miembro(5, 7, 1)
    repo.delete.assert_called_once_with(7, 1)
