"""«Contra mí»: cómo se clasifica cada cruce y con qué claves se pregunta.

- La ficha suma varias identidades del maestro (`empresa_ids`): lo que gana
  cualquiera de ellas es victoria del competidor, no de un tercero.
- Un ``lost`` con adjudicación a **nuestro** NIF no es una derrota: el cierre o la
  adjudicación está mal, y la fila queda ``sin_resolver`` con ``contradiccion``.

La consulta contra Postgres se prueba en ``test_baja_por_lote.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from services.competitive.batallas import BatallasContraMi, batallas_de_usuario, construir_batallas
from services.pursuit_awards import IdentidadFiscal

_PROPIA = IdentidadFiscal(nifs=frozenset({"Q2826000H"}), empresa_ids=frozenset({42}))


def _cruce(adjudicatario: str = "7", **campos: Any) -> dict[str, Any]:
    return {
        "licitacion_id": f"LIC-{adjudicatario}",
        "importe": 100000.0,
        "offer_price_eur": 90000.0,
        "importe_adjudicado": 88000.0,
        "outcome": "lost",
        "adjudicatario_key": adjudicatario,
        "adjudicatario_nif": "A11111111",
        "adjudicatario_empresa_id": 7,
        **campos,
    }


@pytest.mark.parametrize(
    ("cruce", "opciones", "resultado", "contradiccion"),
    [
        pytest.param(_cruce("8"), {"grupo": ["8"]}, "ellos_ganaron", False, id="otra-del-grupo"),
        pytest.param(_cruce("8"), {}, "perdimos", False, id="sin-grupo-es-un-tercero"),
        pytest.param(_cruce("9"), {"grupo": ["8"]}, "perdimos", False, id="tercero-con-grupo"),
        pytest.param(
            _cruce(adjudicatario_nif="q-2826000-h", adjudicatario_empresa_id=None),
            {"nif_propio": "Q2826000H", "identidad": _PROPIA},
            "sin_resolver",
            True,
            id="perdido-con-nuestro-nif",
        ),
        pytest.param(
            _cruce(adjudicatario_nif=None, adjudicatario_empresa_id="42"),
            {"nif_propio": "Q2826000H", "identidad": _PROPIA},
            "sin_resolver",
            True,
            id="perdido-con-nuestro-empresa-id",
        ),
        pytest.param(
            _cruce(), {"identidad": _PROPIA}, "ellos_ganaron", False, id="perdido-contra-el-rival"
        ),
        pytest.param(
            _cruce(outcome="won", adjudicatario_nif="Q2826000H"),
            {"identidad": _PROPIA},
            "ganamos",
            False,
            id="ganado-con-nuestro-nif",
        ),
        pytest.param(
            _cruce(adjudicatario_nif="Q2826000H"),
            {},
            "ellos_ganaron",
            False,
            id="sin-identidad-no-se-inventa",
        ),
    ],
)
def test_clasificacion_de_un_cruce(
    cruce: dict[str, Any], opciones: dict[str, Any], resultado: str, contradiccion: bool
) -> None:
    salida = construir_batallas("7", [cruce], **opciones)

    [batalla] = salida.batallas
    assert (batalla.resultado, batalla.contradiccion) == (resultado, contradiccion)
    # La contradicción se cuenta como cruce: no desaparece.
    assert (salida.n, salida.contradicciones) == (1, int(contradiccion))


def test_declara_las_claves_cruzadas_sin_repetir() -> None:
    # La ficha manda el grupo entero, con su propio id dentro.
    assert construir_batallas("7", [], grupo=["7", "8", "8", ""]).claves == ["7", "8"]
    assert construir_batallas("7", []).claves == ["7"]


def test_el_servicio_consulta_todas_las_claves_con_la_identidad_completa() -> None:
    cruces = [_cruce("8"), _cruce("9", adjudicatario_nif="Q2826000H")]
    with (
        patch("services.organizations.resolve_organization", return_value=(5, "owner")),
        patch(
            "db.repositories.pursuits.PursuitRepository.cruces_con_competidor", return_value=cruces
        ) as consulta,
        patch("services.pursuit_awards.identidad_fiscal", return_value=_PROPIA),
    ):
        salida = batallas_de_usuario(3, "7", organization_id=5, grupo=["7", "8"])

    assert consulta.call_args.args == (5, ("7", "8"))
    assert salida.claves == ["7", "8"]
    assert salida.sin_nif_propio is False
    assert salida.contradicciones == 1
    assert {b.licitacion_id: b.resultado for b in salida.batallas} == {
        "LIC-8": "ellos_ganaron",
        "LIC-9": "sin_resolver",
    }


@pytest.mark.parametrize(
    ("consulta", "esperado"),
    [
        ("?empresa_ids=7,8&meses=12", {"grupo": ["7", "8"], "meses": 12}),
        ("", {"grupo": []}),
    ],
    ids=["con-grupo", "sin-grupo"],
)
def test_la_ruta_pasa_el_grupo_al_servicio(
    client, auth, consulta: str, esperado: dict[str, Any]
) -> None:
    with patch(
        "api.routes.competitive.batallas_de_usuario",
        return_value=BatallasContraMi(empresa_key="7", claves=["7", "8"]),
    ) as servicio:
        r = client.get(f"/api/v1/competitive/empresas/7/contra-mi{consulta}", headers=auth)

    assert r.status_code == 200, r.text
    assert r.json()["claves"] == ["7", "8"]
    assert esperado.items() <= servicio.call_args.kwargs.items()


def test_la_ruta_rechaza_ids_que_no_son_numeros(client, auth) -> None:
    r = client.get("/api/v1/competitive/empresas/7/contra-mi?empresa_ids=7,abc", headers=auth)
    assert r.status_code == 400
