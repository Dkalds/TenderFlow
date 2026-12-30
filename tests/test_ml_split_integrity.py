"""Integridad del dataset y del split temporal del clasificador SAP."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

import pandas as pd
import pytest

from services.ml.classifier_pipeline import (
    TemporalSplitImposible,
    _clave_grupo,
    build_dataset_rows,
    split_dataset_rows,
)

_SAP = "Implantacion de SAP S/4HANA modulo financiero"
_NO_SAP = "Suministro de material de oficina para dependencias"

# Palabras que hacen que cada licitación sintética sea un expediente distinto:
# con títulos idénticos salvo un número, `_clave_grupo` los colapsa en un solo
# grupo (a propósito: así agrupa los lotes) y no habría nada que repartir.
_VARIANTES = [
    "central",
    "autonomico",
    "provincial",
    "municipal",
    "consorcio",
    "hospitalario",
    "universitario",
    "portuario",
    "tributario",
    "judicial",
]


def _variante(i: int) -> str:
    return " ".join(_VARIANTES[(i // len(_VARIANTES) ** k) % len(_VARIANTES)] for k in range(3))


def _fila(titulo: str, *, sap: bool, **campos: object) -> dict[str, object]:
    return {
        "titulo": titulo,
        "descripcion": "",
        "raw_keywords": "SAP" if sap else None,
        "cpv": "72000000" if sap else "30000000",
        **campos,
    }


def _df(
    n: int,
    *,
    lotes: int = 1,
    sufijo: Callable[[int], str] = _variante,
    es_sap: Callable[[int], bool] = lambda i: i % 3 == 0,
) -> pd.DataFrame:
    """``n`` expedientes, uno por día; por defecto, un positivo de cada tres."""
    return pd.DataFrame(
        [
            _fila(
                f"{_SAP if es_sap(i) else _NO_SAP} {sufijo(i)} lote {lote}",
                sap=es_sap(i),
                importe=100_000.0,
                fecha_publicacion=(date(2024, 1, 1) + timedelta(days=i)).isoformat(),
            )
            for i in range(n)
            for lote in range(lotes)
        ]
    )


class TestSplitTemporal:
    def test_las_filas_salen_en_el_orden_del_dataframe(self) -> None:
        """En bloques de positivos y negativos, el split temporal no podría cortar."""
        filas = build_dataset_rows(_df(120))
        assert [f.label for f in filas] == [int(i % 3 == 0) for i in range(120)]
        fechas = [f.fecha for f in filas if f.fecha]
        assert fechas and fechas == sorted(fechas)

    def test_corta_por_fecha_con_las_dos_clases_a_cada_lado(self) -> None:
        filas = build_dataset_rows(_df(180))
        split = split_dataset_rows(filas)

        assert split.strategy == "temporal"
        assert split.fecha_corte is not None
        for i in split.test:
            fecha = filas[i].fecha
            assert fecha is not None and fecha > split.fecha_corte
        assert {filas[i].label for i in split.train} == {0, 1}
        assert {filas[i].label for i in split.test} == {0, 1}

    def test_sin_corte_valido_aborta_en_vez_de_caer_a_aleatorio(self) -> None:
        # Todos los positivos al principio: ningún corte deja las dos clases a
        # ambos lados, y un split aleatorio publicaría otra métrica con el mismo nombre.
        filas = build_dataset_rows(_df(120, sufijo=str, es_sap=lambda i: i < 40))
        with pytest.raises(TemporalSplitImposible):
            split_dataset_rows(filas)


class TestIntegridadDeGrupo:
    @pytest.mark.parametrize(
        ("sin", "strategy"), [([], "temporal"), (["fecha_publicacion"], "grouped_random")]
    )
    def test_un_expediente_no_puede_estar_en_los_dos_lados(self, sin, strategy) -> None:
        """Con sus lotes repartidos, F1/PR-AUC miden memorización."""
        filas = build_dataset_rows(_df(90, lotes=3).drop(columns=sin))
        split = split_dataset_rows(filas)

        assert split.strategy == strategy
        assert split.test, "el split no dejó nada en test"
        assert not {filas[i].grupo for i in split.train} & {filas[i].grupo for i in split.test}

    def test_la_clave_de_grupo_colapsa_lotes_y_prorrogas(self) -> None:
        assert _clave_grupo("Servicio SAP lote 3", "") == _clave_grupo("Servicio SAP lote 7", "")
        assert _clave_grupo("Servicio SAP 2024", "") == _clave_grupo("Servicio SAP 2025", "")
        assert _clave_grupo("Servicio SAP", "") != _clave_grupo("Obra de reforma", "")

    def test_un_grupo_gigante_no_bloquea_el_split(self) -> None:
        # Si la normalización colapsa medio dataset en una sola clave no es un
        # expediente sino un artefacto, y la guarda lo desagrupa.
        split = split_dataset_rows(build_dataset_rows(_df(180, sufijo=lambda i: f"num {i}")))
        assert split.strategy == "temporal"
        assert split.train and split.test


@pytest.mark.parametrize(
    ("feedback", "etiqueta"),
    [
        # Las keywords casan pero un humano confirma que no es SAP: si no ganara, el
        # modelo solo podría aprender a reproducir los falsos positivos del filtro.
        ({"es_relevante": [0, 1, 0]}, 0),
        ({"es_relevante": [None, None, None]}, 1),
        ({}, 1),
    ],
    ids=["no relevante", "nulo", "sin columna"],
)
def test_el_feedback_humano_gana_a_las_keywords_y_sin_el_mandan_ellas(feedback, etiqueta) -> None:
    df = pd.DataFrame(
        [
            _fila("Mantenimiento de sistemas de gestion", sap=True),
            _fila(_SAP, sap=True),
            _fila(_NO_SAP, sap=False),
        ]
    ).assign(**feedback)
    assert [f.label for f in build_dataset_rows(df)] == [etiqueta, 1, 0]


def test_las_filas_marcan_si_su_cpv_es_ti() -> None:
    df = pd.DataFrame(
        [
            _fila(_SAP, sap=True),
            _fila(_SAP, sap=True, cpv="48200000"),
            _fila(_NO_SAP, sap=False),
        ]
    )
    assert [f.cpv_ti for f in build_dataset_rows(df)] == [True, True, False]
