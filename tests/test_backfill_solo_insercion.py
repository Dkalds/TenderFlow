"""Backfill de PLACSP en modo solo inserción (``--solo-insercion``).

Para cargar meses anteriores al histórico (2024) sin regresar lo ya guardado:
el ZIP mensual no trae ``<updated>``, así que una versión del feed vivo o de un
ZIP posterior es más nueva que la del mes que se procesa y no se pisa. Una de
un ZIP igual o anterior sí, para que el tramo ascendente acabe en la última.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from scraper.connectors.base import RawNotice
from scraper.connectors.placsp import PlacspBulkConnector

_ID = "placsp:50767610120521:CP00133/2022"
_DESCARTE = "placsp_bulk_ya_guardada_mas_reciente"


def _conector(
    guardadas: dict[str, str] | None, *, solo_insercion: bool = True
) -> PlacspBulkConnector:
    """El ZIP de 2024-09 con el núcleo de parseo simulado y lo guardado ya leído."""
    conector = PlacspBulkConnector(2024, 9, solo_insercion=solo_insercion)
    conector._core = MagicMock()
    conector._core.parse_entry_elem.return_value = SimpleNamespace(
        licitacion=SimpleNamespace(id_externo=_ID)
    )
    conector._core.contadores_de_descarte.return_value = {}
    conector._fuentes_guardadas = guardadas
    return conector


def _parse(conector: PlacspBulkConnector) -> object:
    return conector.parse(RawNotice("f", (object(), None)))


@pytest.mark.parametrize("guardada", ["placsp", "bulk_202501", "bulk_202410"])
def test_no_pisa_la_version_del_feed_vivo_ni_la_de_un_zip_posterior(guardada: str) -> None:
    conector = _conector({_ID: guardada})

    assert _parse(conector) is None
    assert conector.contadores_de_descarte()[_DESCARTE] == 1


@pytest.mark.parametrize(
    "guardadas",
    [{}, {_ID: "bulk_202409"}, {_ID: "bulk_202403"}],
    ids=["falta", "mismo_mes", "mes_anterior"],
)
def test_escribe_lo_que_falta_y_lo_que_vino_de_un_zip_no_posterior(
    guardadas: dict[str, str],
) -> None:
    conector = _conector(guardadas)

    assert _parse(conector) is not None
    assert conector.contadores_de_descarte()[_DESCARTE] == 0


def test_sin_el_modo_no_mira_lo_guardado_ni_cuenta_el_descarte() -> None:
    conector = _conector(None, solo_insercion=False)

    assert _parse(conector) is not None
    assert _DESCARTE not in conector.contadores_de_descarte()


def test_sin_haber_leido_lo_guardado_no_escribe_a_ciegas() -> None:
    with pytest.raises(RuntimeError, match="fetch"):
        _parse(_conector(None))


def test_fetch_lee_lo_guardado_antes_del_primer_aviso(tmp_path: Path) -> None:
    conector = PlacspBulkConnector(2024, 9, solo_insercion=True)

    with (
        patch("scraper.bulk_downloader.download_month", return_value=tmp_path / "m.zip"),
        patch("scraper.bulk_downloader.iter_xml_files", return_value=iter(())),
        patch(
            "scraper.connectors.placsp.fuentes_placsp_guardadas", return_value={_ID: "placsp"}
        ) as leer,
    ):
        assert list(conector.fetch(None)) == []

    leer.assert_called_once_with()
    assert conector._fuentes_guardadas == {_ID: "placsp"}


def test_fuentes_placsp_guardadas_lee_solo_las_claves_placsp(tmp_db: object) -> None:
    """Las demás familias tienen su propio prefijo y nunca chocan con una fila del ZIP."""
    from db.database import connect
    from db.upsert import fuentes_placsp_guardadas

    filas = [
        ("placsp:1:A", "placsp"),
        ("placsp:1:B", "bulk_202501"),
        ("placsp_agregadas:1:C", "placsp_agregadas"),
        ("ted:123-2026", "ted"),
    ]
    with connect() as c:
        for id_externo, fuente in filas:
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion, fuente) "
                "VALUES (%s, 'Expediente', '2026-12-10', %s)",
                (id_externo, fuente),
            )

    assert fuentes_placsp_guardadas() == {"placsp:1:A": "placsp", "placsp:1:B": "bulk_202501"}
