"""La frontera services↔db de ``services/ml/retencion_labels.py``, sin Postgres.

Fija qué consume ``construir_pares`` de la capa de datos y el emparejamiento con
los datos inyectados. La excepción es la consulta de adjudicaciones: su orden y sus
exclusiones solo los demuestra el motor. El camino de punta a punta contra Postgres está en
``tests/test_ml_retencion.py``.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import services.ml.retencion_labels as rl
from db.contrato_eventos import contar_por_licitacion_y_tipo
from db.repositories.adjudicaciones import AdjudicacionRepository
from tests.dedupe_comun import marcar
from tests.escenarios import sembrar_licitacion
from tests.recorridos import sembrar_adjudicacion
from tests.retencion_comun import adjudicacion, cerrar_ventanas, construir


@pytest.fixture(autouse=True)
def _ventanas_cerradas(monkeypatch: pytest.MonkeyPatch) -> None:
    cerrar_ventanas(monkeypatch)


def _historico(
    *, ganadora: int = 7, sucesor: str = "2024-02-01", **original: Any
) -> list[dict[str, Any]]:
    """Un contrato de la empresa 7 que vence el 2024-01-10 y el siguiente del órgano."""
    return [
        adjudicacion("LIC-1", 7, "2023-01-10", "2024-01-10", **original),
        adjudicacion("LIC-2", ganadora, sucesor),
    ]


def _conexion(filas: list[tuple[Any, ...]], columnas: tuple[str, ...]) -> tuple[Any, Any]:
    """``(conexión, context manager)`` que devuelve ``filas`` con esas columnas."""
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = filas
    conn.execute.return_value.description = [(c,) for c in columnas]
    cm = MagicMock()
    cm.__enter__.return_value = conn
    return conn, cm


def test_el_modulo_no_importa_ninguna_conexion() -> None:
    importados = {
        alias.name
        for nodo in ast.walk(ast.parse(Path(rl.__file__).read_text(encoding="utf-8")))
        if isinstance(nodo, ast.ImportFrom) and (nodo.module or "").startswith("db.")
        for alias in nodo.names
    }
    assert not importados & {"connect", "connect_read"}


# Las dos consultas conservan lo que el etiquetado da por hecho


def test_load_para_retencion_ordena_ascendente_y_excluye_duplicados(db) -> None:
    """El orden ascendente es contractual: ``previos[0]`` es el primer contrato de la
    relación órgano-empresa en las features anti-fuga."""
    for lic, fecha in (
        ("SEGUNDO", "2023-05-01"),
        ("DUPLICADO", "2023-03-01"),
        ("TERCERO", "2024-01-15"),
        ("SIN-FECHA", None),
        ("PRIMERO", "2022-11-30"),
    ):
        sembrar_licitacion(lic, "Soporte", fecha_fin="2025-12-31")
        sembrar_adjudicacion(lic, "ALFA SA", importe_adjudicado=80.0, fecha_adjudicacion=fecha)
    marcar("DUPLICADO", "SEGUNDO")

    filas = AdjudicacionRepository().load_para_retencion()

    assert [(f["licitacion_id"], str(f["fecha_fin_efectiva"])[:10]) for f in filas] == [
        ("PRIMERO", "2025-12-31"),
        ("SEGUNDO", "2025-12-31"),
        ("TERCERO", "2025-12-31"),
    ]


@pytest.mark.parametrize(
    ("filas", "esperado"),
    [
        (
            [("LIC-1", "modificacion", 2), ("LIC-1", "prorroga", 1)],
            {"LIC-1": {"modificacion": 2, "prorroga": 1}},
        ),
        ([], {}),
    ],
    ids=["con_eventos", "sin_eventos"],
)
def test_contar_por_licitacion_y_tipo_agrupa_y_parametriza_los_tipos(filas, esperado) -> None:
    conn, cm = _conexion(filas, ("licitacion_id", "tipo", "n"))
    with patch("db.contrato_eventos.connect_read", return_value=cm):
        assert contar_por_licitacion_y_tipo() == esperado

    sql, params = conn.execute.call_args[0]
    assert "GROUP BY licitacion_id, tipo" in sql
    # Los tipos viajan como parámetros, no interpolados en el SQL.
    assert "modificacion" not in sql
    assert tuple(params) == ("modificacion", "prorroga")


# Cuántas veces se lee cada fuente


@pytest.fixture()
def fuentes(monkeypatch: pytest.MonkeyPatch) -> tuple[MagicMock, MagicMock]:
    """``(adjudicaciones, eventos)``, vacías."""
    adjudicaciones, eventos = MagicMock(return_value=[]), MagicMock(return_value={})
    monkeypatch.setattr(rl, "_cargar_adjudicaciones", adjudicaciones)
    monkeypatch.setattr(rl, "_eventos_por_licitacion", eventos)
    return adjudicaciones, eventos


def test_construir_pares_usa_las_dos_consultas_y_nada_mas(fuentes) -> None:
    assert rl.construir_pares() == []

    for fuente in fuentes:
        fuente.assert_called_once_with()


def test_etiquetas_sin_historico_lo_cargan_una_vez_y_no_miran_eventos(fuentes) -> None:
    adjudicaciones, eventos = fuentes

    assert rl.etiquetas_por_segmento().conteos == {}

    adjudicaciones.assert_called_once_with()
    eventos.assert_not_called()


def test_las_piezas_de_serving_no_consultan_nada_con_el_historico_dado(fuentes) -> None:
    """El scoring carga el histórico UNA vez y se lo pasa a todas las piezas.

    Si alguna volviera a consultar por su cuenta, el batch cargaría otra vez
    las ~698K adjudicaciones (2026-09-24: ~1 min por carga).
    """
    historico = _historico()

    assert rl.vencimientos_proximos(historico, months_ahead=12) == []
    conteos = rl.etiquetas_por_segmento(historico).conteos
    assert sum(n for _, n in conteos.values()) == 1
    assert rl.vencimientos_con_features(historico, months_ahead=12) == []

    for fuente in fuentes:
        fuente.assert_not_called()


# El etiquetado con los datos inyectados


@pytest.mark.parametrize(
    ("ganadora", "label"), [(7, 1), (99, 0)], ids=["repite_el_incumbente", "gana_otra"]
)
def test_la_etiqueta_dice_si_el_incumbente_repite(ganadora: int, label: int) -> None:
    (par,) = construir(_historico(ganadora=ganadora))

    assert (par.licitacion_id, par.sucesor_id, par.label) == ("LIC-1", "LIC-2", label)


def test_sucesor_fuera_de_ventana_no_genera_par() -> None:
    # +18 meses sobre el vencimiento con margen.
    assert construir(_historico(sucesor="2026-06-01")) == []


def test_eventos_alimentan_las_features_de_satisfaccion(fuentes) -> None:
    """El dict de ``contrato_eventos`` entra tal cual en las features."""
    adjudicaciones, eventos = fuentes
    adjudicaciones.return_value = _historico()
    eventos.return_value = {"LIC-1": {"modificacion": 2, "prorroga": 1}}

    (par,) = rl.construir_pares()

    assert (par.features["n_modificaciones"], par.features["n_prorrogas"]) == (2.0, 1.0)


def test_baja_original_se_calcula_sobre_importe_e_importe_adjudicado() -> None:
    (par,) = construir(_historico(importe=100_000.0, importe_adjudicado=80_000.0))

    assert par.features["baja_original"] == 0.2


def test_muestra_auditoria_proyecta_los_pares(fuentes) -> None:
    fuentes[0].return_value = _historico()

    assert rl.muestra_auditoria(10) == [
        {
            "original": "LIC-1",
            "titulo_original": "Servicio de soporte",
            "empresa_original": "Empresa 7",
            "sucesor": "LIC-2",
            "titulo_sucesor": "Servicio de soporte",
            "empresa_sucesora": "Empresa 7",
            "fecha_fin": "2024-01-10",
            "fecha_sucesor": "2024-02-01",
            "label": 1,
        }
    ]
