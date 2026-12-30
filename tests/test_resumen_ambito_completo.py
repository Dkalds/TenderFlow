"""El Resumen aplica el ámbito entero: ``/resumen/hoy``, ``/resumen/timeline``,
``/trends`` y ``solo_abiertas`` en ``/overview``.

FastAPI descarta sin decir nada los query params que una ruta no declara, y las
tres primeras solo declaraban fecha, CCAA y tecnología: con un chip de estado
contaban otro universo que la tira de al lado. Por eso va por HTTP y no contra
el servicio: lo que fallaba era la declaración de la ruta.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.aggregates import AggregateRepository
from tests.analitica_comun import iso
from tests.escenarios import sembrar_licitacion


def _licitacion(id_externo: str, titulo: str, limite_en_dias: float = 1, **campos: Any) -> None:
    hace_seis_horas = iso(-0.25)
    base = {
        "estado": "PUB",
        "ccaa": "Madrid",
        "tecnologia": "SAP",
        "fecha_publicacion": hace_seis_horas,
        "fecha_extraccion": hace_seis_horas,
        "fecha_limite": iso(limite_en_dias),
    }
    sembrar_licitacion(id_externo, titulo, **{**base, **campos})


@pytest.fixture()
def pedir(client, auth):
    """Tres expedientes que vencen en 24 h y dos que no; todos de hoy."""
    _licitacion("AMB-SAP", "Mantenimiento SAP", importe=100_000)
    _licitacion("AMB-ORACLE", "Licencias Oracle", importe=300_000, estado="EV")
    _licitacion("AMB-ANULADA", "Soporte anulado", importe=50_000, estado="ANUL")
    _licitacion("AMB-LEJOS-1", "Consultoría", 30, importe=200_000)
    _licitacion("AMB-LEJOS-2", "Formación", 30, importe=400_000, ccaa="Cataluña")

    def _pedir(ruta: str, **ambito: Any) -> dict[str, Any]:
        respuesta = client.get(f"/api/v1/analytics/{ruta}", params=ambito, headers=auth)
        assert respuesta.status_code == 200, respuesta.text
        return respuesta.json()

    return _pedir


@pytest.mark.parametrize(
    ("ambito", "esperado"),
    [
        # AMB-SAP y AMB-ORACLE; la anulada tiene el plazo en la ventana y no cuenta.
        ({}, 2),
        ({"estado": "PUB"}, 1),
        ({"q": "Oracle"}, 1),
        ({"importe_min": 200_000}, 1),
        ({"importe_max": 200_000}, 1),
        ({"solo_abiertas": "true"}, 2),
    ],
)
def test_hoy_cuenta_solo_las_abiertas_del_ambito_que_vencen_en_48h(pedir, ambito, esperado):
    assert pedir("resumen/hoy", **ambito)["vencen_48h"] == esperado


@pytest.mark.parametrize("a_cero", [0, 3], ids=["todos_informados", "con_importes_a_cero"])
def test_hoy_publica_el_p75_del_ambito(pedir, a_cero):
    """Con un filtro el P75 es el del subconjunto, que es con el que contó ``calientes``.

    Madrid: 50k, 100k, 200k, 300k → ``percentile_cont(0.75)`` = 225k. El global
    (con los 400k de Cataluña) sería 300k. Un 0 es «no informado»: no baja el
    umbral ni con filtro ni sin él.
    """
    for i in range(a_cero):
        _licitacion(f"AMB-CERO-{i}", "Sin importe", importe=0)

    madrid = pedir("resumen/hoy", ccaa="Madrid")

    assert madrid["importe_p75"] == pytest.approx(225_000)
    assert madrid["calientes"] == 1  # abiertas, en plazo y ≥ 225k → Oracle
    assert pedir("resumen/hoy")["importe_p75"] == pytest.approx(300_000)
    assert AggregateRepository().importe_p75() == pytest.approx(300_000)


def test_timeline_aplica_el_resto_del_ambito(pedir):
    def publicadas(**ambito: Any) -> set[str]:
        cuerpo = pedir("resumen/timeline", **ambito)
        ids = {fila["id_externo"] for fila in cuerpo["items"]}
        assert cuerpo["total"] == len(ids)
        return ids

    todas = publicadas()
    assert len(todas) == 5
    assert publicadas(estado="EV") == {"AMB-ORACLE"}
    assert publicadas(solo_abiertas="true") == todas - {"AMB-ANULADA"}


@pytest.mark.parametrize(
    ("ambito", "esperado"), [({}, 5), ({"q": "Oracle"}, 1), ({"solo_abiertas": "true"}, 4)]
)
def test_trends_aplica_el_resto_del_ambito(pedir, ambito, esperado):
    serie = pedir("trends", group_by="day", **ambito)["series"]
    assert sum(punto["count"] for punto in serie) == esperado


def test_overview_aplica_solo_abiertas(pedir):
    assert pedir("overview")["total_licitaciones"] == 5
    assert pedir("overview", solo_abiertas="true")["total_licitaciones"] == 4
