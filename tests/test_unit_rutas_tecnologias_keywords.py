"""El diccionario de tecnologías como dato, por sus rutas y sin BD (C5.6, D28).

Lo que lo hace gobernable vive en la ruta: el ``fuente`` que distingue «configurado» de
«sin sembrar», el impacto medido **antes** de escribir y las dos versiones en la auditoría.
"""

from __future__ import annotations

from collections.abc import Iterator
from itertools import chain, repeat
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from tests.usuarios import autenticado_como

RUTA = "/api/v1/tecnologias/keywords"
_KEYWORD = {"tecnologia": "cloud", "keyword": "aws"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    from api.app import app
    from api.routes.dual_auth import require_admin, require_any_auth

    admin = {"user_id": 5, "scopes": ["*"], "is_admin": True}
    with autenticado_como(admin, require_any_auth, require_admin):
        yield TestClient(app)


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """El repositorio, el diccionario vigente y, en ``repo.evento``, la auditoría."""
    import api.routes.tecnologias_keywords as rutas

    repo = Mock()
    repo.listar.return_value = []
    repo.impacto.side_effect = lambda keyword, *, dias=90: {
        "keyword": keyword,
        "dias": dias,
        "expedientes_nuevos": 4200,
    }
    versiones = chain(["antes"], repeat("despues"))
    monkeypatch.setattr(rutas, "_repo", repo)
    monkeypatch.setattr(
        rutas, "vigente", lambda forzar=False: ({"cloud": ["cloud", "aws"]}, next(versiones))
    )
    monkeypatch.setattr(rutas, "invalidar", lambda: None)
    monkeypatch.setattr(rutas, "asegurar_copia_editable", lambda: 0)
    monkeypatch.setattr(rutas, "log_event", repo.evento)
    return repo


def test_una_tabla_vacia_se_declara_como_semilla(client: TestClient, repo: Mock) -> None:
    """Sin ese campo, un entorno sin sembrar se ve idéntico a uno configurado."""
    cuerpo = client.get(RUTA).json()
    assert cuerpo["fuente"] == "semilla"
    # El recuento sale del diccionario vigente, que es el que gobierna el filtro.
    assert (cuerpo["tecnologias"], cuerpo["keywords"]) == (1, 2)


def test_con_filas_manda_la_tabla(client: TestClient, repo: Mock) -> None:
    repo.listar.return_value = [
        {**_KEYWORD, "activa": True, "origen": "manual", "updated_at": "2026-09-08T10:00:00Z"}
    ]
    cuerpo = client.get(RUTA).json()
    assert cuerpo["fuente"] == "tabla"
    assert cuerpo["items"][0]["keyword"] == "aws"


def test_el_impacto_cuenta_lo_que_la_keyword_anadiria(client: TestClient, repo: Mock) -> None:
    cuerpo = client.get(f"{RUTA}/impacto", params={"keyword": "cloud", "dias": 30}).json()
    assert cuerpo["expedientes_nuevos"] == 4200
    assert cuerpo["dias"] == 30


@pytest.mark.parametrize("params", [{"keyword": "a"}, {"keyword": "cloud", "dias": 0}])
def test_el_contrato_acota_la_consulta(client: TestClient, params: dict[str, Any]) -> None:
    assert client.get(f"{RUTA}/impacto", params=params).status_code == 422


def test_el_impacto_se_mide_antes_de_escribir_y_se_audita(client: TestClient, repo: Mock) -> None:
    """Después, la siguiente ingesta ya habría asignado tecnología y no se podría reconstruir."""
    assert client.put(RUTA, json=_KEYWORD).status_code == 200

    # Después relee el diccionario para responder con él.
    assert [llamada[0] for llamada in repo.method_calls][:3] == ["impacto", "upsert", "evento"]
    assert repo.upsert.call_args.kwargs["keyword"] == "aws"
    evento = repo.evento.call_args.kwargs
    assert evento["user_id"] == 5
    detalle = {
        "expedientes_nuevos_estimados": 4200,
        "filter_version_antes": "antes",
        "filter_version_despues": "despues",
    }
    assert detalle.items() <= evento["detail"].items()


def test_retirar_desactiva_y_no_borra(client: TestClient, repo: Mock) -> None:
    repo.desactivar.return_value = True

    assert client.delete(RUTA, params=_KEYWORD).status_code == 200
    repo.desactivar.assert_called_once_with(**_KEYWORD)
    assert repo.evento.call_args.kwargs["event_type"] == "tecnologias_keyword.removed"


def test_retirar_lo_que_no_esta_activo_es_404(client: TestClient, repo: Mock) -> None:
    repo.desactivar.return_value = False

    assert client.delete(RUTA, params=_KEYWORD).status_code == 404
    repo.evento.assert_not_called()


def test_resembrar_queda_contado(
    client: TestClient, repo: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("api.routes.tecnologias_keywords.sembrar_desde_semilla", lambda: 7)

    assert client.post(f"{RUTA}/sembrar").json() == {"status": "ok"}
    assert repo.evento.call_args.kwargs["detail"]["insertadas"] == 7
