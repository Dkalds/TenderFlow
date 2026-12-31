"""Go/no-go: quién puede qué y la forma de la salida (C6.4, D30).

Puntuar no es decidir, pero mover los pesos sí es gobernar cómo decide el equipo.
La aritmética de la plantilla está en ``test_c6_captura.py``.
"""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any
from unittest.mock import MagicMock, create_autospec, patch

import pytest

import services.go_no_go_puntuacion as mod
from services.organizations import OrganizationPermissionError
from services.pursuits import PursuitNotFoundError
from shared.go_no_go_template import CRITERIOS, UMBRAL_DEFECTO
from tests.dobles_tenencia import alcance_fijo


@pytest.fixture
def pursuits(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    doble = create_autospec(type(mod._pursuits), instance=True)
    doble.get.return_value = {"id": 3, "decision": None}
    monkeypatch.setattr(mod, "_pursuits", doble)
    return doble


@pytest.fixture(autouse=True)
def repo(monkeypatch: pytest.MonkeyPatch, pursuits: MagicMock) -> MagicMock:
    """Un miembro raso y la oportunidad 3, sin decidir y con el encaje puntuado."""
    doble = create_autospec(type(mod._repo), instance=True)
    doble.pesos.return_value = {}
    doble.puntuar.return_value = True
    doble.puntuaciones.return_value = [
        {"criterio": "encaje", "puntuacion": 5, "motivo": "encaja", "author_name": "Ana"}
    ]
    monkeypatch.setattr(mod, "_repo", doble)
    organizaciones = create_autospec(type(mod._organizaciones), instance=True)
    organizaciones.get_settings.return_value = {"umbral_go_no_go": "no es un número"}
    monkeypatch.setattr(mod, "_organizaciones", organizaciones)
    monkeypatch.setattr(mod, "alcance_resuelto", alcance_fijo(rol="member"))
    monkeypatch.setattr(mod, "lecturas_agrupadas", nullcontext)
    return doble


class TestPesos:
    def test_salen_con_los_cinco_criterios_y_solo_el_riesgo_invertido(self) -> None:
        salida = mod.get_weights(1)

        assert (salida["organization_id"], salida["umbral"]) == (7, UMBRAL_DEFECTO)
        assert [c["criterio"] for c in salida["criterios"]] == list(CRITERIOS)
        assert all(c["etiqueta"] for c in salida["criterios"])
        assert [c["criterio"] for c in salida["criterios"] if c["invertido"]] == ["riesgo"]

    def test_un_miembro_raso_no_mueve_los_pesos(self, repo: MagicMock) -> None:
        with pytest.raises(OrganizationPermissionError):
            mod.set_weights(1, {"encaje": 3.0})
        repo.guardar_pesos.assert_not_called()

    @pytest.mark.parametrize("rol", ["owner", "admin"])
    def test_owner_y_admin_si_los_mueven_y_queda_auditado(
        self, rol: str, repo: MagicMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(mod, "alcance_resuelto", alcance_fijo(rol=rol))

        with patch("db.audit.log_event") as evento:
            salida = mod.set_weights(1, {"encaje": 3.0, "ruido": 9.0})

        repo.guardar_pesos.assert_called_once_with(7, {"encaje": 3.0, "ruido": 9.0})
        assert salida["organization_id"] == 7
        assert evento.call_args.kwargs["event_type"] == "go_no_go.weights_updated"
        # Lo que no es criterio no entra en la auditoría.
        assert evento.call_args.kwargs["detail"]["pesos"] == {"encaje": 3.0}


class TestPuntuacion:
    def test_una_oportunidad_ajena_no_existe(self, pursuits: MagicMock) -> None:
        pursuits.get.return_value = None

        with pytest.raises(PursuitNotFoundError):
            mod.get_score(1, 3)

    def test_un_criterio_sin_puntuar_sale_en_blanco_y_no_ausente(self) -> None:
        """La UI necesita las cinco filas para poder pedir la que falta."""
        criterios: dict[str, Any] = {c["criterio"]: c for c in mod.get_score(1, 3)["criterios"]}

        assert len(criterios) == len(CRITERIOS)
        campos = ("puntuacion", "motivo", "author_name")
        assert [criterios["encaje"][c] for c in campos] == [5, "encaja", "Ana"]
        assert [criterios["riesgo"][c] for c in campos] == [None, None, None]

    @pytest.mark.parametrize(("decision", "discrepa"), [("no_go", True), (None, False)])
    def test_la_discrepancia_viaja_con_la_decision_ya_tomada(
        self, pursuits: MagicMock, decision: str | None, discrepa: bool
    ) -> None:
        """Para que la UI la señale sin una segunda petición."""
        pursuits.get.return_value = {"id": 3, "decision": decision}

        salida = mod.get_score(1, 3)
        assert (salida["decision"], salida["recomendacion"]) == (decision, "go")
        assert salida["discrepa"] is discrepa


class TestPuntuar:
    def test_puntuar_no_es_decidir(self, repo: MagicMock) -> None:
        """Cualquier miembro con escritura puntúa, y recibe la ficha completa."""
        salida = mod.set_score(1, 3, criterio="encaje", puntuacion=4, motivo="encaja")

        guardado = repo.puntuar.call_args.kwargs
        assert (guardado["criterio"], guardado["author_user_id"]) == ("encaje", 1)
        assert (salida["pursuit_id"], len(salida["criterios"])) == (3, 5)

    def test_puntuar_una_oportunidad_ajena_no_encuentra_nada(self, repo: MagicMock) -> None:
        repo.puntuar.return_value = False

        with pytest.raises(PursuitNotFoundError):
            mod.set_score(1, 3, criterio="encaje", puntuacion=4)
