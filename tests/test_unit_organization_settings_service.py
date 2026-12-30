"""Configuración de la organización, sin BD: quién lee, quién escribe y qué se valida."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

import services.organizations as mod
from shared.dto import OrganizationSettings


@pytest.fixture()
def repo(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El repositorio con lo guardado en memoria; quien llama es ``owner``."""
    guardado: dict[str, Any] = {}

    def _guardar(_oid: int, cambios: dict[str, Any], **_: Any) -> dict[str, Any]:
        guardado.update(cambios)
        return dict(guardado)

    doble = MagicMock()
    doble.get_settings.return_value = guardado
    doble.update_settings.side_effect = _guardar
    monkeypatch.setattr(mod, "_repo", doble)
    _rol(doble, "owner")
    return doble


@pytest.fixture(autouse=True)
def alerta(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Guardar crea la alerta por defecto (D53), que escribe en la base."""
    doble = MagicMock()
    monkeypatch.setattr("services.watchlist_rules.asegurar_alerta_por_defecto", doble)
    return doble


def _rol(repo: MagicMock, rol: str) -> None:
    repo.get_active_membership.return_value = {
        "organization_id": 7,
        "user_id": 1,
        "role": rol,
        "status": "active",
    }


@pytest.mark.parametrize(
    ("guardado", "tecnologias"),
    [
        ({"tecnologias": ["SAP"]}, ["SAP"]),
        ({"tecnologias": None}, []),
        # ``settings_json`` admite claves nuevas: una no puede tirar el resto.
        ({"tecnologias": ["SAP"], "clave_de_otra_version": 1}, ["SAP"]),
    ],
)
def test_cualquier_miembro_lee_y_recibe_el_catalogo_de_familias(
    repo: MagicMock, guardado: dict[str, Any], tecnologias: list[str]
) -> None:
    _rol(repo, "viewer")
    repo.get_settings.return_value = guardado
    out = mod.get_settings(1, 7)
    assert (out.organization_id, out.tecnologias) == (7, tecnologias)
    assert {"SAP", "MICROSOFT"} <= set(out.tecnologias_disponibles)


@pytest.mark.parametrize("rol", ["member", "viewer"])
def test_solo_owner_o_admin_escriben(repo: MagicMock, alerta: MagicMock, rol: str) -> None:
    _rol(repo, rol)
    with pytest.raises(mod.OrganizationPermissionError):
        mod.update_settings(1, 7, OrganizationSettings(tecnologias=["SAP"]))
    repo.update_settings.assert_not_called()
    alerta.assert_not_called()


def test_una_familia_desconocida_se_rechaza_antes_de_escribir(repo: MagicMock) -> None:
    with pytest.raises(ValueError, match="INVENTADA"):
        mod.update_settings(1, 7, OrganizationSettings(tecnologias=["SAP", "inventada"]))
    repo.update_settings.assert_not_called()


@pytest.mark.parametrize("rol", ["owner", "admin"])
def test_se_persiste_el_ambito_entero_y_se_pide_la_alerta(
    repo: MagicMock, alerta: MagicMock, rol: str
) -> None:
    """Escribir solo ``tecnologias`` devolvía 200 tirando el resto en silencio. La
    alerta (D53) se pide con lo que quedó guardado y a nombre de quien guarda."""
    _rol(repo, rol)
    ambito = {
        "tecnologias": ["SAP", "ORACLE"],
        "cpvs": ["72"],
        "importe_min": 100_000,
        "procedimientos_excluidos": ["6"],
        "probabilidades_etapa": {"submitted": 80},
    }
    out = mod.update_settings(
        1, 7, OrganizationSettings(**{**ambito, "tecnologias": ["sap", "Oracle"]})
    )

    organization_id, escrito = repo.update_settings.call_args.args
    assert (organization_id, escrito) == (7, ambito)
    assert out.organization_id == 7
    assert out.model_dump(include=set(ambito)) == ambito

    alerta.assert_called_once()
    organization_id, user_id, ajustes = alerta.call_args.args
    assert (organization_id, user_id) == (7, 1)
    assert ajustes.tecnologias == ["SAP", "ORACLE"]


def test_un_fallo_de_la_alerta_no_tumba_el_guardado(repo: MagicMock, alerta: MagicMock) -> None:
    """Los ajustes ya están escritos: responder error haría creer que no."""
    alerta.side_effect = RuntimeError("sin base")
    out = mod.update_settings(1, 7, OrganizationSettings(tecnologias=["SAP"]))
    assert out.tecnologias == ["SAP"]
