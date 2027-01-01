"""PLACSP guarda de quién depende cada organismo al ingerir sus anuncios."""

from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from lxml import etree

from db.repositories import organo_adscripcion as repo
from scraper.codice_parser import ESQUEMAS_ORGANO_AGREGADAS, NS, adscripcion_de_entry
from scraper.connectors.base import ConnectorRunResult, ParsedTender, escribir_relectura
from scraper.connectors.placsp import _PlacspParseCore
from scraper.connectors.placsp_agregadas import PlacspAgregadasHistorico

_FIXTURES = Path(__file__).parent / "fixtures"
_AEAT = "10000380051262"


def _entry(clave: str = _AEAT) -> Any:
    if clave == _AEAT:
        raiz = etree.parse(_FIXTURES / "placsp" / "09_deadline_hora_local.xml").getroot()
    else:
        raiz = etree.parse(_FIXTURES / "placsp_sindicaciones" / "agregadas_1044.atom").getroot()
    nodo = raiz.xpath(
        f"descendant-or-self::atom:entry[.//cbc:ID[normalize-space() = '{clave}']]", namespaces=NS
    )
    return nodo[0]


def _sin_jerarquia(entry: Any) -> Any:
    for ruta in ("cacext:ParentLocatedParty", "cbc:ActivityCode"):
        for nodo in entry.xpath(f".//cacext:LocatedContractingParty/{ruta}", namespaces=NS):
            nodo.getparent().remove(nodo)
    return entry


def _con_fecha(entry: Any, fecha: str) -> Any:
    entry.xpath("./atom:updated", namespaces=NS)[0].text = fecha
    return entry


def test_unit_lee_la_cadena_de_abajo_arriba_y_la_actividad() -> None:
    fila = adscripcion_de_entry(_entry(), _AEAT)
    assert fila is not None
    assert fila.cadena == (
        "Servicio de Gestión Económica",
        "Agencia Estatal de Administración Tributaria",
        "Secretaría de Estado de Hacienda",
        "Ministerio de Hacienda",
        "ADMINISTRACIÓN GENERAL DEL ESTADO",
        "Sector Público",
    )
    assert fila.clave == _AEAT
    assert fila.nombre.startswith("Dirección del Servicio de Gestión Económica")
    assert (fila.actividades, fila.ministerio, fila.sector) == (
        (4,),
        "Ministerio de Hacienda",
        "economia",
    )
    assert fila.visto_en == "2026-10-23T14:05:36.408+02:00"


def test_unit_agregadas_publica_la_cadena_de_arriba_abajo() -> None:
    clave = "24446_24448_25089"
    fila = adscripcion_de_entry(_entry(clave), clave, esquemas=ESQUEMAS_ORGANO_AGREGADAS)
    assert fila is not None
    assert fila.cadena == ("Área de Cultura y Gobernanza", "Ayuntamiento de Bilbao")
    assert fila.actividades == ()


def test_unit_sin_cadena_ni_actividad_no_hay_fila() -> None:
    assert adscripcion_de_entry(_sin_jerarquia(_entry()), _AEAT) is None


@pytest.mark.parametrize("codigo", ["otros", "32768", "9" * 5000])
def test_unit_una_actividad_que_no_es_un_codigo_se_ignora(codigo: str) -> None:
    entry = _entry()
    entry.xpath(".//cbc:ActivityCode", namespaces=NS)[0].text = codigo
    fila = adscripcion_de_entry(entry, _AEAT)
    assert fila is not None
    assert (fila.actividades, fila.sector) == ((), None)


# ── Ingesta ──────────────────────────────────────────────────────────────────


@pytest.fixture()
def bd(tmp_db: tuple[ModuleType, Path]) -> ModuleType:
    return tmp_db[0]


def _parsear(entry: Any) -> ParsedTender:
    titulo = entry.xpath("./atom:title", namespaces=NS)[0]
    titulo.text = "Mantenimiento SAP"
    for nombre in entry.xpath(".//cac:ProcurementProject/cbc:Name", namespaces=NS):
        nombre.text = "Mantenimiento SAP"
    parsed = _PlacspParseCore().parse_entry_elem(
        entry, fuente="placsp", updated_str=entry.findtext("{http://www.w3.org/2005/Atom}updated")
    )
    assert parsed is not None
    return parsed


def _ingerir(*entries: Any) -> ConnectorRunResult:
    conector: Any = SimpleNamespace(source_id="placsp")
    return escribir_relectura(conector, [_parsear(e) for e in entries])


def test_ingerir_un_anuncio_guarda_su_organismo(bd: ModuleType) -> None:
    assert _ingerir(_entry()).nuevas == 1
    (fila,) = repo.todas()
    assert (fila.clave, fila.ministerio) == (_AEAT, "Ministerio de Hacienda")
    # La clave es la que guarda la licitación: no le queda nada pendiente.
    assert repo.claves_pendientes() == set()


def test_un_anuncio_posterior_sin_cadena_no_borra_la_guardada(bd: ModuleType) -> None:
    _ingerir(_entry())
    _ingerir(_con_fecha(_sin_jerarquia(_entry()), "2026-11-01T00:00:00+01:00"))
    assert repo.todas()[0].ministerio == "Ministerio de Hacienda"


def test_un_anuncio_posterior_solo_con_actividad_no_borra_la_cadena(bd: ModuleType) -> None:
    solo_actividad = _con_fecha(_entry(), "2026-11-01T00:00:00+01:00")
    for nodo in solo_actividad.xpath(
        ".//cacext:LocatedContractingParty/cacext:ParentLocatedParty", namespaces=NS
    ):
        nodo.getparent().remove(nodo)
    _ingerir(_entry())
    _ingerir(solo_actividad)
    assert repo.todas()[0].ministerio == "Ministerio de Hacienda"


def test_el_conector_de_agregadas_endereza_la_cadena() -> None:
    clave = "24446_24448_25089"
    parsed = PlacspAgregadasHistorico(2026, 1)._core.parse_entry_elem(
        _entry(clave), fuente="placsp_agregadas", updated_str="2026-12-01T00:00:00+01:00"
    )
    assert parsed is not None and parsed.adscripcion is not None
    assert parsed.adscripcion.cadena[-1] == "Ayuntamiento de Bilbao"


def test_si_falla_la_adscripcion_la_licitacion_se_guarda(bd: ModuleType) -> None:
    with patch.object(repo, "guardar", side_effect=RuntimeError("caída")):
        assert _ingerir(_entry()).nuevas == 1
    with bd.connect() as c:
        assert c.execute("SELECT count(*) FROM licitaciones").fetchone()[0] == 1


def test_la_pasada_enlaza_el_organismo_con_su_ficha(bd: ModuleType) -> None:
    from scheduler.pipeline_pasos_impl import _run_organos_resolve

    _ingerir(_entry())
    _run_organos_resolve()
    with bd.connect() as c:
        assert (
            c.execute(
                "SELECT count(*) FROM organo_adscripcion a "
                "JOIN licitaciones l ON l.organo_id = a.organo_id"
            ).fetchone()[0]
            == 1
        )


def test_la_pasada_cruza_por_nombre_lo_que_no_trae_codigo(bd: ModuleType) -> None:
    from scheduler.pipeline_pasos_impl import _run_organos_resolve

    _ingerir(_entry())
    with bd.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, organo_contratacion, "
            "fecha_extraccion) SELECT 'ted:1', 'x', 'ted', organo_contratacion, '2026-12-30' "
            "FROM licitaciones"
        )
    _run_organos_resolve()
    assert [f.clave.startswith("nombre:") for f in repo.todas()] == [False, True]
