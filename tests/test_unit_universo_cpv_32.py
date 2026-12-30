"""El universo tecnológico: qué entra por CPV en la ingesta y su predicado SQL.

La división 32 (telecomunicaciones) entra desde el 2026-10-30 como 48/72: un aviso
se guarda aunque el título no case con el diccionario, en todas las fuentes con
CPV. Lo que **no** cambia: la 32 no corrobora keywords ambiguas ni entra en la
población del clasificador, que se entrenó con 48/72.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from lxml import etree

import services.tecnologias_diccionario as diccionario
from db.sql_fragments import (
    ORIGENES_FECHA_FIN,
    TECHNOLOGY_OBSERVED_SQL,
    UNIVERSOS_TECNOLOGICOS,
    fecha_fin_origen_sql,
    universo_tecnologico_sql,
)
from scraper.connectors.base import RawNotice
from scraper.connectors.placsp import PlacspBulkConnector
from scraper.connectors.pscp import PscpConnector
from scraper.connectors.ted import TedConnector
from scraper.pipeline import INCLUSION_CPV_TI, _ml_classify_entry
from scraper.puerta_tecnologica import (
    MOTIVO_AMBIGUA_SIN_CPV_TI,
    MOTIVO_CPV_TI,
    MOTIVO_SIN_SENAL,
    senal_tecnologica,
)
from tests.codice_comun import entry


def _entry(*cpvs: str) -> etree._Element:
    """Una ``<entry>`` con solo los CPV del proyecto, que es lo que mira el filtro."""
    clasificaciones = "".join(
        "<cac:RequiredCommodityClassification>"
        f"<cbc:ItemClassificationCode>{cpv}</cbc:ItemClassificationCode>"
        "</cac:RequiredCommodityClassification>"
        for cpv in cpvs
    )
    return entry(f"<cac:ProcurementProject>{clasificaciones}</cac:ProcurementProject>")


@pytest.mark.parametrize(
    ("titulo", "cpv", "motivo"),
    [
        ("Subministrament d'equips de radiocomunicació", "32344000-8", MOTIVO_CPV_TI),
        # CCTV con «seguridad perimetral» es seguridad física: la 32 no corrobora.
        (
            "Mejora de la seguridad perimetral del depósito",
            "32323500",
            MOTIVO_AMBIGUA_SIN_CPV_TI,
        ),
        ("Suministro de mobiliario", "39100000", MOTIVO_SIN_SENAL),
    ],
    ids=["32_sin_keyword", "32_con_ambigua", "fuera_del_universo"],
)
def test_la_puerta_deja_pasar_la_32_sin_etiquetas(titulo: str, cpv: str, motivo: str) -> None:
    senal = senal_tecnologica(titulo, cpv)
    assert senal.motivo == motivo
    if motivo == MOTIVO_CPV_TI:
        assert senal.tecnologias == ()


def test_el_rescate_de_placsp_guarda_la_32_sin_puntuar() -> None:
    """La 32 no es población del modelo: ni se carga ni se le pide nada."""
    lic = MagicMock()
    with (
        patch("scraper.pipeline.parse_entry_unfiltered", return_value=lic),
        patch("scraper.pipeline._get_tech_clf") as get_clf,
    ):
        assert _ml_classify_entry(_entry("32412100")) is lic
    assert lic.inclusion_reason == INCLUSION_CPV_TI
    get_clf.assert_not_called()


@pytest.mark.parametrize("familia", ["48", "72", "32"])
def test_la_query_de_ted_incluye_cada_familia(familia: str) -> None:
    assert f"classification-cpv IN ({familia}*)" in TedConnector()._build_query("20260101")


@pytest.mark.parametrize(
    ("solo_cpv", "cpvs", "se_parsea"),
    [
        ({"solo_cpv": ("32",)}, ("72267000-4",), False),
        # Basta un CPV del proyecto; lo que entre lo decide el núcleo de siempre.
        ({"solo_cpv": ("32",)}, ("45000000-7", "32412100-5"), True),
        ({}, ("90910000-9",), True),
    ],
    ids=["otra_familia", "la_familia", "sin_filtro"],
)
def test_el_backfill_de_placsp_solo_parsea_su_familia(
    solo_cpv: dict[str, Any], cpvs: tuple[str, ...], se_parsea: bool
) -> None:
    conector = PlacspBulkConnector(2026, 10, **solo_cpv)
    conector._core = MagicMock()
    elemento = _entry(*cpvs)

    resultado = conector.parse(RawNotice("f", (elemento, None)))

    if se_parsea:
        conector._core.parse_entry_elem.assert_called_once_with(
            elemento, fuente="bulk_202610", updated_str=None
        )
    else:
        assert resultado is None
        conector._core.parse_entry_elem.assert_not_called()


def _pasada_pscp(cursor: str, **kwargs: Any) -> tuple[str, Any]:
    """``$where`` de la primera petición y cursor tras una página con un registro."""
    sesion = MagicMock()
    sesion.get.return_value.json.return_value = [
        {
            "codi_expedient": "X-1",
            "enllac_publicacio": {
                "url": "https://contractaciopublica.cat/ca/detall-publicacio/"
                "0a1b2c3d-4e5f-6789-abcd-ef0123456789/123"
            },
            ":updated_at": "2026-10-01T00:00:00.000Z",
            ":id": "row-1",
        }
    ]
    conector = PscpConnector(dataset_id="abcd-1234", session=sesion, **kwargs)
    list(conector.fetch({"last_seen_updated": cursor}))
    return sesion.get.call_args_list[0].kwargs["params"]["$where"], conector.new_cursor()


def test_el_backfill_de_pscp_filtra_en_el_servidor_y_no_mueve_el_cursor() -> None:
    """`codi_cpv` es `32420000-3||72000000-5`: la familia puede ir en cualquier posición.
    Y la marca más alta de una pasada filtrada saltaría filas de otras familias sin leer."""
    where, cursor = _pasada_pscp("2000-01-01", solo_cpv=("32",))
    assert ":updated_at >= '2000-01-01'" in where
    assert "codi_cpv like '32%' OR codi_cpv like '%||32%'" in where
    assert cursor is None

    where, cursor = _pasada_pscp("2026-09-01")
    assert "codi_cpv" not in where
    assert cursor is not None


def test_pscp_solo_admite_prefijos_numericos() -> None:
    """El prefijo va dentro del `$where`."""
    with pytest.raises(ValueError, match="numéricos"):
        PscpConnector(dataset_id="abcd-1234", solo_cpv=("32' OR 1=1 --",))


def test_el_universo_entra_en_filter_version() -> None:
    """Con otro universo, las mismas keywords no dejan entrar lo mismo."""
    terminos = {"SAP": ["sap hana"]}
    antes = diccionario._hash_de(terminos)
    with patch.object(diccionario, "CPV_PREFIXES_UNIVERSO", ["48", "72"]):
        assert diccionario._hash_de(terminos) != antes


def test_el_sql_del_universo_cubre_los_filtrados_en_ingesta_y_lo_etiquetado() -> None:
    """Un expediente de PSCP que casó con el diccionario es tecnología aunque su universo
    sea ``pscp_observed``. El primer disyunto es, byte a byte, el del índice parcial v84."""
    sql = universo_tecnologico_sql("l")
    assert sql.startswith(f"({TECHNOLOGY_OBSERVED_SQL} OR ") and sql.endswith(")")
    assert not [u for u in UNIVERSOS_TECNOLOGICOS if f"'{u}'" not in sql]
    assert "pscp_observed" not in sql
    assert "watched_company_awards_observed" not in sql

    otro_alias = universo_tecnologico_sql("c")
    assert "c.tecnologia IS NOT NULL AND c.tecnologia <> ''" in otro_alias
    assert "COALESCE(c.analysis_universe, 'technology_observed')" in otro_alias


def test_origen_de_fecha_fin_en_el_orden_de_prioridad_de_la_fecha() -> None:
    """El de ``FECHA_FIN_SQL``: real → inicio → adjudicación."""
    sql = fecha_fin_origen_sql()
    posiciones = [sql.index(f"'{origen}'") for origen in ORIGENES_FECHA_FIN]
    assert ORIGENES_FECHA_FIN[:3] == ("real", "estimada_inicio", "estimada_adjudicacion")
    assert posiciones[:3] == sorted(posiciones[:3])
