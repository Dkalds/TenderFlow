"""Conector de la sindicación 1403 de PLACSP: consultas preliminares de mercado.

Una consulta entra en «Próximas» (estado ``CPM``) y **nunca** en el universo
puntuable del Radar: su plazo es para responder, no para ofertar. Pasa la misma
puerta tecnológica que PLACSP, sobre el objeto y no sobre el párrafo.

El apagado, la URL y el ``--check``, comunes a las tres sindicaciones, están en
``tests/test_connectors_placsp_sindicaciones.py``. La fixture es un recorte real
del feed (``tests/fixtures/placsp_sindicaciones/README.md``).
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from db.repositories.aggregates import AggregateRepository
from db.repositories.licitaciones import LicitacionRepository
from scraper.connectors import placsp_consultas as consultas
from scraper.connectors.base import RawNotice, run_connector
from scraper.puerta_tecnologica import MOTIVO_CPV_TI, MOTIVO_OTRO_CPV_TI
from services.classification import ESTADOS_PRE_LICITACION
from shared.estados import ESTADOS_CERRADOS
from tests.conectores_comun import entradas_atom, servir_feed

_FICHERO = "consultas_1403.atom"
# Entradas de la fixture, por posición.
_CIBERSEGURIDAD, _ATRM, _BOADILLA, _MICROSCOPIO, _PLANTAS_DE_AGUA = range(5)
_ID_CIBERSEGURIDAD = "placsp_consultas:51272410171001:24744/2026"
# «1/2026» lo publican cuatro órganos en la página medida: la clave lo acota.
_ID_ATRM = "placsp_consultas:21261630169923:1/2026"
_ID_BOADILLA = "placsp_consultas:31018610145621:01/26 CM Boadilla"


def _conector() -> consultas.PlacspConsultasConnector:
    return consultas.PlacspConsultasConnector(consultas.URL_SINDICACION_1403)


def _licitacion(raw: RawNotice) -> Any:
    parsed = _conector().parse(raw)
    assert parsed is not None
    return parsed.licitacion


def test_una_consulta_entra_en_proximas_sin_plazo_de_ofertas():
    lic = _licitacion(entradas_atom(_FICHERO)[_CIBERSEGURIDAD])

    assert lic.id_externo == _ID_CIBERSEGURIDAD
    assert lic.fuente == "placsp_consultas"
    assert lic.estado == "CPM"
    assert lic.fecha_limite is None
    assert lic.fecha_inicio is None
    assert lic.titulo == "Servicios de ciberseguridad"
    assert lic.fecha_publicacion == "2026-10-30"
    assert lic.tipos_anuncio == "DOC_CON"
    assert lic.analysis_universe == "technology_observed"
    # Entra por keyword, con su etiqueta y sin CPV.
    assert lic.inclusion_reason == "keyword"
    assert lic.tecnologia == "CIBERSEGURIDAD"
    assert lic.cpv is None
    # El plazo para responder viaja en la descripción.
    assert lic.descripcion.startswith("Conocer la capacidad y la estructura del mercado")
    assert lic.descripcion.endswith("Plazo para responder a la consulta: 2026-11-10.")


def test_una_consulta_realizada_sigue_en_proximas():
    """``REA``: la consulta terminó, la licitación aún no ha salido."""
    lic = _licitacion(entradas_atom(_FICHERO)[_BOADILLA])

    assert (lic.id_externo, lic.estado) == (_ID_BOADILLA, "CPM")


def test_una_consulta_anulada_se_guarda_cerrada():
    raw = entradas_atom(_FICHERO)[_CIBERSEGURIDAD]
    raw.payload[0].find(".//{*}PreliminaryMarketConsultationStatusCode").text = "ANU"

    assert _licitacion(raw).estado == "ANUL"
    assert "ANUL" in ESTADOS_CERRADOS


def test_entra_por_cpv_del_universo_con_el_organo_del_bloque_de_la_consulta():
    """La entrada real entra por keyword: se le cambia el objeto por uno sin ninguna."""
    raw = entradas_atom(_FICHERO)[_ATRM]
    raw.payload[0].find(".//{*}ProcurementProject/{*}Name").text = "Servicio de asistencia"
    lic = _licitacion(raw)

    assert lic.titulo == "Servicio de asistencia"
    assert lic.id_externo == _ID_ATRM
    assert lic.organo_contratacion == "Agencia Tributaria de la Región de Murcia (ATRM)"
    assert lic.organo_ref_fuente == "21261630169923"
    assert lic.cpv == "72263000"
    assert lic.inclusion_reason == MOTIVO_CPV_TI
    assert lic.tecnologia is None


@pytest.mark.parametrize(("otro", "motivo"), [("72000000", MOTIVO_OTRO_CPV_TI), ("60000000", None)])
def test_de_otro_sector_entra_si_otro_cpv_es_de_informatica(
    otro: str, motivo: str | None, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr("scraper.reglas_guardadas._se_quedan", lambda ids: set())
    raw = entradas_atom(_FICHERO)[_ATRM]
    raw.payload[0].find(".//{*}ProcurementProject/{*}Name").text = "Desarrollo evolutivo"
    primero = raw.payload[0].find(".//{*}RequiredCommodityClassification")
    segundo = deepcopy(primero)
    primero.addnext(segundo)
    primero.find("{*}ItemClassificationCode").text = "60112000"
    segundo.find("{*}ItemClassificationCode").text = otro
    parsed = _conector().parse(raw)

    assert (parsed and parsed.licitacion.inclusion_reason) == motivo


@pytest.mark.parametrize("posicion", [_MICROSCOPIO, _PLANTAS_DE_AGUA])
def test_sin_senal_en_el_objeto_se_descarta_y_se_cuenta(posicion):
    """El microscopio entraba como ``CLOUD_INFRA`` si la puerta leía el párrafo."""
    conector = _conector()

    assert conector.parse(entradas_atom(_FICHERO)[posicion]) is None
    assert conector.contadores_de_descarte()["placsp_consultas_sin_senal_tecnologica"] == 1


def test_una_entrada_sin_identificador_de_organo_se_descarta_y_se_cuenta():
    raw = entradas_atom(_FICHERO)[_CIBERSEGURIDAD]
    for nodo in raw.payload[0].iter("{*}PartyIdentification"):
        nodo.getparent().remove(nodo)
    conector = _conector()

    assert conector.parse(raw) is None
    assert conector.contadores_de_descarte()["placsp_consultas_sin_identificador_de_organo"] == 1


def test_integration_las_consultas_salen_en_proximas_y_no_en_el_radar(db, monkeypatch):
    servir_feed(monkeypatch, _FICHERO)
    resultado = run_connector(_conector())
    # La segunda pasada no duplica: misma clave, mismo upsert.
    run_connector(_conector())

    assert (resultado.parsed, resultado.descartadas, resultado.errores) == (3, 2, 0)
    ids = {_ID_CIBERSEGURIDAD, _ID_ATRM, _ID_BOADILLA}
    proximas, total, _ = LicitacionRepository().proximas(estados=ESTADOS_PRE_LICITACION)
    assert {str(f["id_externo"]) for f in proximas} == ids
    assert total == 3
    # Con el plazo de respuesta todavía vivo el día de la fixture.
    radar = AggregateRepository().scoring_candidates(hoy_iso="2026-10-31")
    assert not ids & {str(r["id_externo"]) for r in radar}
