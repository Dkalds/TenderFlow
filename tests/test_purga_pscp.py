"""Purga de PSCP: la base de datos acaba con lo que el conector admitiría hoy.

`scripts/purgar_pscp_sin_tecnologia.py` decide con la misma puerta que el
conector (`senal_tecnologica`).
"""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect
from db.repositories.purga_licitaciones import purgar
from scripts.purgar_pscp_sin_tecnologia import BORRAR, CONSERVAR, decidir, recorrer
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar, sembrar_adjudicacion
from tests.usuarios import crear_organizacion

_NETEJA = {"titulo": "Servei de neteja de l'escola", "cpv": "90910000-9"}
_SAP = {
    "titulo": "Manteniment SAP S/4HANA",
    "cpv": "72267000-4",
    "tecnologia": "SAP",
    "raw_keywords": "s/4hana,sap",
    "analysis_universe": "pscp_observed",
}
_PROGRAMARI = {"titulo": "Desenvolupament de programari de gestió", "cpv": "72212000-4"}
#: Etiquetada «SALESFORCE» por un cable Lightning: la puerta de hoy la rechaza.
_CABLE = {
    "titulo": "CABLE APPLE LIGHTNING USB-A 1m BLANC",
    "cpv": "32000000-3",
    "tecnologia": "SALESFORCE",
    "raw_keywords": "lightning",
    "analysis_universe": "pscp_observed",
}


@pytest.mark.parametrize(
    ("campos", "accion", "motivo", "desactualizada"),
    [
        pytest.param(_NETEJA, BORRAR, "sin_senal_tecnologica", False, id="sin_senal"),
        pytest.param(_CABLE, BORRAR, "keyword_ambigua_sin_cpv_ti", False, id="falso_positivo"),
        pytest.param(_SAP, CONSERVAR, "keyword", False, id="bien_etiquetada"),
        # Sin universo cuenta como `technology_observed` en las lecturas.
        pytest.param(
            _SAP | {"analysis_universe": None}, CONSERVAR, "keyword", True, id="sin_universo"
        ),
    ],
)
def test_decidir(campos: dict[str, Any], accion: str, motivo: str, desactualizada: bool) -> None:
    vacia = dict.fromkeys(("tecnologia", "raw_keywords", "analysis_universe"))
    d = decidir({"id_externo": "pscp:X", **vacia, **campos})
    assert (d.accion, d.motivo) == (accion, motivo)
    if accion == CONSERVAR:
        assert d.desactualizada is desactualizada


def test_la_fila_de_ti_sin_etiqueta_se_conserva_y_se_marca_desactualizada() -> None:
    """El caso que impide borrar por `tecnologia IS NULL`.

    Se ingirió antes de que el diccionario tuviera términos en catalán. La purga no la
    reescribe (`tecnologia` solo la escribe el upsert de ingesta): la reingesta la corrige.
    """
    universo = {"tecnologia": None, "raw_keywords": None, "analysis_universe": "pscp_observed"}
    d = decidir({"id_externo": "pscp:X", **universo, **_PROGRAMARI})
    assert (d.accion, d.desactualizada) == (CONSERVAR, True)
    assert (d.tecnologia, d.raw_keywords) == ("DESARROLLO", "desenvolupament de programari")


def _notificacion(licitacion_id: str) -> None:
    aviso = {"type": "rule_match", "title": "Aviso", "licitacion_id": licitacion_id}
    insertar("user_notifications", user_key="uk", created_at="2026-09-01", **aviso)


@pytest.fixture
def _sembrada(tmp_db: object) -> None:
    observada = {"analysis_universe": "pscp_observed"}
    for id_externo, campos in {
        "pscp:NETEJA": _NETEJA,
        "pscp:SAP": _SAP,
        "pscp:PROGRAMARI": _PROGRAMARI,
        "pscp:REACTIUS": {
            "titulo": "Subministrament de reactius de laboratori",
            "cpv": "33696500-0",
            **observada,
        },
        "pscp:CABLE": _CABLE,
        # TI sin keyword: el CPV 48/72 la conserva, sin etiquetas.
        "pscp:WORKSPACE": {
            "titulo": "Business starter anual i google workspace",
            "cpv": "48218000-9",
            **observada,
        },
        # Otra fuente, sin señal: la purga de PSCP no puede tocarla.
        "placsp:NETEJA": {"titulo": "Servicio de limpieza", "cpv": "90910000-9"},
    }.items():
        sembrar_licitacion(id_externo, fuente=id_externo.split(":")[0], **campos)

    # Dependientes con FK en cascada. El score, además, dispara al COMMIT el
    # trigger diferido de v136, que intenta reescribir el resumen ML de una
    # licitación que ya no existe: tiene que no hacer nada, no fallar.
    sembrar_adjudicacion("pscp:NETEJA", "Neteges SL")
    with connect() as c:
        c.execute(
            "INSERT INTO licitacion_tecnologia_score "
            "(licitacion_id, tecnologia, probabilidad, threshold_aplicado, computed_at) "
            "VALUES ('pscp:NETEJA', 'SAP', 0.91, 0.5, '2026-09-01T00:00:00+00:00')"
        )
        c.execute(
            "INSERT INTO follows (user_key, target_type, target_id, kind) "
            "VALUES ('uk', 'licitacion', 'pscp:NETEJA', 'descartar')"
        )
    _notificacion("pscp:NETEJA")
    # Trabajo de usuario sobre una fila sin señal: se conserva.
    insertar(
        "pursuits",
        organization_id=crear_organizacion("purga"),
        licitacion_id="pscp:REACTIUS",
        status="identified",
        created_at="2026-09-01",
        updated_at="2026-09-01",
    )


def _estado() -> dict[str, tuple[Any, ...]]:
    with connect() as c:
        filas = c.execute(
            "SELECT id_externo, tecnologia, raw_keywords, analysis_universe FROM licitaciones"
        ).fetchall()
    return {str(f[0]): tuple(f[1:]) for f in filas}


def _cuentas() -> tuple[int, ...]:
    """Cuántas adjudicaciones, scores, notificaciones, follows y pursuits quedan."""
    with connect() as c:
        fila = c.execute(
            "SELECT (SELECT COUNT(*) FROM adjudicaciones), "
            "(SELECT COUNT(*) FROM licitacion_tecnologia_score), "
            "(SELECT COUNT(*) FROM user_notifications), "
            "(SELECT COUNT(*) FROM follows), "
            "(SELECT COUNT(*) FROM pursuits)"
        ).fetchone()
    return tuple(fila)


@pytest.mark.usefixtures("_sembrada")
def test_el_dry_run_mide_y_no_toca_nada() -> None:
    antes = _estado(), _cuentas()

    balance = recorrer(aplicar=False, lote_lectura=100, lote_borrado=100, ejemplos=3)

    assert (_estado(), _cuentas()) == antes
    assert balance.leidas == 6  # solo PSCP
    assert balance.acciones == {BORRAR: 3, CONSERVAR: 3}
    assert balance.motivos_conservadas == {"keyword": 2, "cpv_ti": 1}
    assert balance.desactualizadas == 1
    assert balance.motivos_borrado == {"sin_senal_tecnologica": 2, "keyword_ambigua_sin_cpv_ti": 1}
    assert balance.protegidas == 1


@pytest.mark.usefixtures("_sembrada")
def test_la_purga_deja_solo_lo_que_el_conector_admitiria() -> None:
    """Lotes de 2 y borrados de 1: el recorrido por clave sobrevive a sus propios borrados."""
    balance = recorrer(aplicar=True, lote_lectura=2, lote_borrado=1, ejemplos=3)

    # Sin la de limpieza ni el falso positivo; lo que queda, sin reetiquetar.
    limpia = {
        "pscp:SAP": ("SAP", "s/4hana,sap", "pscp_observed"),
        "pscp:PROGRAMARI": (None, None, None),
        "pscp:REACTIUS": (None, None, "pscp_observed"),
        "pscp:WORKSPACE": (None, None, "pscp_observed"),
        "placsp:NETEJA": (None, None, None),
    }
    assert _estado() == limpia
    assert balance.borradas["licitaciones"] == 2
    assert balance.borradas["user_notifications"] == 1
    assert balance.borradas["follows_descartes"] == 1
    assert (balance.desactualizadas, balance.protegidas) == (1, 1)
    # La cascada y las referencias blandas se fueron con la fila; el pursuit, no.
    assert _cuentas() == (0, 0, 0, 0, 1)

    # Reanudable: la segunda pasada solo encuentra la protegida, y no la borra.
    segunda = recorrer(aplicar=True, lote_lectura=100, lote_borrado=100, ejemplos=0)
    assert _estado() == limpia
    assert segunda.borradas["licitaciones"] == 0
    assert (segunda.acciones[BORRAR], segunda.protegidas) == (1, 1)


@pytest.mark.usefixtures("_sembrada")
def test_purgar_no_borra_filas_de_otra_fuente() -> None:
    """El filtro por `fuente` del DELETE es un seguro contra ids equivocados."""
    _notificacion("placsp:NETEJA")
    antes = _estado(), _cuentas()

    assert purgar(["placsp:NETEJA"], fuente="pscp")["licitaciones"] == 0

    assert (_estado(), _cuentas()) == antes
