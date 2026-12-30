"""Reproceso dirigido del lote de las adjudicaciones ya guardadas.

Las de expedientes multilote se guardaron sin ``lote_id`` hasta 2026-10. Este
reproceso lee los ZIP y lo asigna **en sitio**: la fila conserva su id y su
``empresa_id``, una asignación ambigua no se aplica y repetir no cambia nada.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from lxml import etree

from db.repositories.reproceso_lotes import AsignacionLote, asignar_lotes, multilote_sin_lote
from scraper import reproceso_lotes
from scraper.reproceso_lotes import asignaciones_de_entry, meses_entre, reprocesar
from tests.empresas_comun import filas
from tests.escenarios import sembrar_licitacion
from tests.recorridos import sembrar_adjudicacion, sembrar_lote

_FIXTURES = Path(__file__).parent / "fixtures" / "placsp"
#: La clave que escribe el conector; el reproceso la reconstruye con ``clave_de_entry``.
_LIC = "placsp:99000000000011:2026-MULTILOTE-0018"

_ALFA = ("Integradora Iberica SA", "A28000001", 398000.0)
_BETA = ("Consultoria Digital SL", "B28000002", 295500.0)
_SIN_NIF = ("Sin NIF SL", None, 1000.0)


def _entry(fichero: str = "18_lote_en_proyecto_adjudicado.xml") -> Any:
    return etree.fromstring((_FIXTURES / fichero).read_bytes())


def test_meses_entre_cruza_el_cambio_de_año() -> None:
    assert meses_entre("2025-11", "2026-02") == [(2025, 11), (2025, 12), (2026, 1), (2026, 2)]


@pytest.mark.parametrize(
    ("desde", "hasta"),
    [
        ("2025-13", "2026-01"),
        ("2025-1", "2026-01"),
        ("25-01", "2026-01"),
        ("", "2026-01"),
        ("2026-02", "2026-01"),
    ],
)
def test_meses_entre_rechaza_un_mes_mal_escrito_o_un_rango_al_reves(desde: str, hasta: str) -> None:
    with pytest.raises(ValueError):
        meses_entre(desde, hasta)


@pytest.mark.parametrize(
    ("fichero", "expediente", "esperadas"),
    [
        # El tercer resultado del fixture no dice lote: no hay nada que asignar.
        (
            "18_lote_en_proyecto_adjudicado.xml",
            _LIC,
            [("A28000001", 398000.0, "1"), ("B28000002", 295500.0, "2")],
        ),
        # Expediente real: el XML publica el lote en los cuatro. 188.800,9 y
        # 24.545,6 no caben exactos en ``real``, y eran los que seguían sin lote.
        (
            "25_multilote_real_por_lote.xml",
            "placsp:30550610096762:B070005/2022-0071",
            [
                ("B74172537", 188800.9, "1"),
                ("B22171151", 65500.0, "2"),
                ("B22171151", 24545.6, "3"),
                ("B88557061", 100369.0, "4"),
            ],
        ),
    ],
    ids=["sintetico", "real"],
)
def test_saca_las_adjudicaciones_con_lote_de_un_expediente_objetivo(
    fichero: str, expediente: str, esperadas: list[tuple[str, float, str]]
) -> None:
    asignaciones = asignaciones_de_entry(_entry(fichero), {expediente})
    assert [(a.nif, a.importe_adjudicado, a.lote_numero) for a in asignaciones] == esperadas


@pytest.mark.parametrize(
    "objetivo",
    # La segunda es la clave vieja, sin órgano: ya no reconoce la entry.
    ["OTRO", "2026-MULTILOTE-0018"],
)
def test_ignora_la_entry_de_un_expediente_que_no_es_objetivo(objetivo: str) -> None:
    assert asignaciones_de_entry(_entry(), {objetivo}) == []


# Contra Postgres


def _sembrar(*adjudicaciones: tuple[str, str | None, float]) -> None:
    sembrar_licitacion(_LIC, "Expediente multilote")
    for numero in ("1", "2"):
        sembrar_lote(_LIC, numero)
    for nombre, nif, importe in adjudicaciones:
        sembrar_adjudicacion(_LIC, nombre, nif=nif, importe_adjudicado=importe)


def _lotes() -> dict[str, str | None]:
    """``{nombre: número de su lote}``."""
    return dict(
        filas(
            "SELECT a.nombre, lo.numero FROM adjudicaciones a "
            "LEFT JOIN lotes lo ON lo.id = a.lote_id WHERE a.licitacion_id = %s",
            _LIC,
        )
    )


@pytest.fixture()
def multilote(tmp_db) -> None:
    _sembrar(_ALFA, _BETA, _SIN_NIF)


def test_asigna_el_lote_en_sitio_por_nif_e_importe(multilote: None) -> None:
    assert multilote_sin_lote() == {_LIC}

    cambiadas = asignar_lotes(
        [
            AsignacionLote(_LIC, *_ALFA, "1"),
            AsignacionLote(_LIC, *_BETA, "2"),
            AsignacionLote(_LIC, *_SIN_NIF, "2"),
        ]
    )

    assert cambiadas == 3
    assert _lotes() == {_ALFA[0]: "1", _BETA[0]: "2", _SIN_NIF[0]: "2"}
    assert multilote_sin_lote() == set()


@pytest.mark.parametrize(
    "asignaciones",
    [
        # La misma empresa por el mismo importe en dos lotes: no se sabe cuál.
        [AsignacionLote(_LIC, *_ALFA, "1"), AsignacionLote(_LIC, *_ALFA, "2")],
        [AsignacionLote(_LIC, "Otra", "Z99999999", 5.0, "1")],
    ],
    ids=["ambigua", "no_casa"],
)
def test_lo_que_no_se_sabe_asignar_se_queda_como_estaba(
    multilote: None, asignaciones: list[AsignacionLote]
) -> None:
    assert asignar_lotes(asignaciones) == 0
    assert set(_lotes().values()) == {None}


def test_reprocesar_lee_el_mes_y_asigna(multilote: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reproceso_lotes, "_entries_del_mes", lambda year, month: iter([_entry()]))

    contado = reprocesar("2026-06", "2026-06", aplicar=False)
    assert (contado.asignaciones, contado.filas_actualizadas) == (2, 0)
    assert set(_lotes().values()) == {None}

    aplicado = reprocesar("2026-06", "2026-06", aplicar=True)
    assert aplicado.filas_actualizadas == 2
    assert _lotes()[_BETA[0]] == "2"

    # Repetir no cambia nada: solo se rellena el `lote_id` vacío.
    assert reprocesar("2026-06", "2026-06", aplicar=True).filas_actualizadas == 0


@pytest.mark.parametrize(
    ("guardado", "leido", "casa"),
    [
        # ``importe_adjudicado`` fue ``real`` hasta v156: 39.567,94 quedó así, y
        # con la igualdad exacta 113 de 121 adjudicaciones seguían sin lote.
        pytest.param(39567.94140625, 39567.94, True, id="redondeado_a_real"),
        pytest.param(24415.51, 24415.51, True, id="exacto"),
        # Caen en el mismo float4, pero lo escrito en float8 se compara exacto:
        # serían dos lotes distintos de la misma empresa.
        pytest.param(12345678.95, 12345678.91, False, id="centimos_distintos"),
        # Hasta 2026-10-25 la ingesta guardaba como 0 el importe no informado.
        pytest.param(0, None, True, id="no_informado_guardado_como_0"),
        pytest.param(0, 500.0, False, id="informado_contra_0"),
    ],
)
def test_que_importe_guardado_casa_con_el_del_xml(
    tmp_db, guardado: float, leido: float | None, casa: bool
) -> None:
    _sembrar(("Una SL", "B28000003", guardado))

    assert asignar_lotes([AsignacionLote(_LIC, "Una SL", "B28000003", leido, "1")]) == casa
    assert _lotes() == {"Una SL": "1" if casa else None}
