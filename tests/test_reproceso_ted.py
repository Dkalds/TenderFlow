"""Reproceso dirigido de los expedientes de PLACSP que esperan avisos TED (``scraper.reproceso_ted``).

Del ZIP solo se parsea lo que un aviso TED sin pareja enlaza, una fila que ya
existe nunca se pisa, los meses van del más nuevo al más viejo, y tras escribir
el aviso TED queda detrás del expediente de PLACSP.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.dlq import list_unresolved, record_failure
from scheduler import dlq_retry
from scraper import reproceso_ted
from scraper.connectors.base import RawNotice, run_connector
from scraper.connectors.placsp import EsperadasPorTed, PlacspBulkConnector, ya_existe
from scraper.reproceso_ted import BulkEsperadasPorTed, reprocesar
from tests.analitica_comun import dia
from tests.empresas_comun import filas
from tests.escenarios import sembrar_licitacion
from tests.test_placsp_esperadas_por_ted import _DEEPLINK, _entry_fuera_de_la_puerta

_ID_PLACSP = "placsp:10000000000001:2026-JORNADAS"
_ID_TED = "ted:500000-2026"
_TITULO = "Organización de jornadas municipales"
_DEL_ATOM = "Versión del ATOM"


@pytest.fixture()
def zip_falso(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """El ZIP de cualquier mes trae la entry de las jornadas; devuelve los meses pedidos."""
    pedidos: list[tuple[int, int]] = []

    def fetch(self: PlacspBulkConnector, cursor: Any) -> Any:
        pedidos.append((self.year, self.month))
        yield RawNotice(natural_id="x.atom", payload=(_entry_fuera_de_la_puerta(), None))

    monkeypatch.setattr(PlacspBulkConnector, "fetch", fetch)
    monkeypatch.setattr("scraper.bulk_downloader.download_month", lambda *_a, **_kw: None)
    monkeypatch.setattr("scraper.pipeline._ml_classify_entry", lambda entry: None)
    return pedidos


@pytest.fixture()
def guardados(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Los expedientes que ya están en la BD: ninguno, salvo los que añada el test."""
    ids: list[str] = []
    monkeypatch.setattr(
        "db.repositories.dedupe.filas_por_id",
        lambda pedidos: [{"id_externo": i} for i in pedidos if i in ids],
    )
    return ids


def _parsear(objetivo: str) -> tuple[BulkEsperadasPorTed, Any]:
    conector = BulkEsperadasPorTed(2026, 10, frozenset({objetivo}))
    conector._core.esperadas = EsperadasPorTed(cargar=lambda: [f"{_DEEPLINK}JORNADAS%3D%3D"])
    (parsed,) = [conector.parse(raw) for raw in conector.fetch(None)]
    return conector, parsed


def test_parsea_la_entry_que_espera_un_aviso_ted(zip_falso, guardados):
    conector, parsed = _parsear("JORNADAS==")

    lic = parsed.licitacion
    assert (lic.id_externo, lic.inclusion_reason, lic.fuente) == (
        _ID_PLACSP,
        "referencia_ted",
        "bulk_202610",
    )
    assert (conector.candidatas, conector.escribibles) == (1, 1)


def test_ignora_la_entry_que_no_espera_ninguno(zip_falso):
    conector, parsed = _parsear("OTRO==")

    assert (parsed, conector.candidatas) == (None, 0)


def test_no_pisa_una_fila_que_ya_existe(zip_falso, guardados):
    """El ZIP no trae ``<updated>``: su versión puede ser más vieja que la guardada."""
    guardados.append(_ID_PLACSP)
    conector, parsed = _parsear("JORNADAS==")

    assert parsed is None
    assert (conector.candidatas, conector.ya_existian, conector.escribibles) == (1, 1, 0)


def test_una_entry_sin_clave_previa_se_mira_al_parsearla(guardados):
    """Sin ``ContractFolderID`` la clave no sale hasta el parser: tampoco se pisa."""
    guardados.append(_ID_PLACSP)

    assert ya_existe(_ID_PLACSP, {})
    assert not ya_existe(_ID_PLACSP, {_ID_PLACSP: False})


def test_recorre_los_meses_del_mas_nuevo_al_mas_viejo(zip_falso, guardados, monkeypatch):
    """Así la primera versión escrita es la más reciente y las viejas la encuentran."""
    monkeypatch.setattr(reproceso_ted, "id_evls_esperados", lambda: frozenset({"JORNADAS=="}))
    monkeypatch.setattr(
        "scraper.connectors.placsp._urls_ted_con_id_evl", lambda: [f"{_DEEPLINK}JORNADAS%3D%3D"]
    )

    resumen = reprocesar("2026-08", "2026-10", aplicar=False)

    assert zip_falso == [(2026, 10), (2026, 9), (2026, 8)]
    assert (resumen.meses, resumen.candidatas, resumen.escribibles) == (3, 3, 3)


def test_sin_avisos_ted_esperando_no_descarga_nada(zip_falso, monkeypatch):
    monkeypatch.setattr(reproceso_ted, "id_evls_esperados", lambda: frozenset())

    resumen = reprocesar("2026-09", "2026-10", aplicar=True)

    assert (zip_falso, resumen.meses) == ([], 0)


# Contra Postgres


@pytest.fixture()
def aviso_ted(tmp_db) -> None:
    sembrar_licitacion(
        _ID_TED,
        _TITULO,
        organo_contratacion="Ayuntamiento de Prueba",
        importe=90000.0,
        cpv=None,
        url=f"{_DEEPLINK}JORNADAS%3d%3d",
        fecha_publicacion=dia(-30),
        fecha_limite=dia(20),
        estado="PUB",
        fuente="ted",
        fecha_extraccion=dia(),
        analysis_universe="technology_observed",
    )


def test_integration_el_aviso_ted_queda_detras_del_expediente_reprocesado(
    aviso_ted, zip_falso
) -> None:
    resumen = reprocesar("2026-10", "2026-10", aplicar=True)
    # Ya emparejado, el aviso deja de esperar: repetir no escribe nada.
    segunda = reprocesar("2026-10", "2026-10", aplicar=True)

    assert (resumen.objetivo, resumen.nuevas, resumen.emparejadas) == (1, 1, 1)
    assert segunda.objetivo == 0
    assert filas(
        "SELECT canonical_id, status FROM licitaciones_duplicados WHERE licitacion_id = %s",
        _ID_TED,
    ) == [(_ID_PLACSP, "confirmed")]
    assert filas("SELECT count(*) FROM documentos WHERE licitacion_id = %s", _ID_PLACSP) == [(1,)]


@pytest.mark.parametrize(
    ("guardada", "esperado"),
    [
        ("2026-12-20T10:00:00+01:00", (_DEL_ATOM, "ADJ", 0)),  # posterior a la del ZIP
        ("2026-05-01T10:00:00+02:00", (_TITULO, "PUB", 1)),
    ],
)
def test_integration_releer_un_mes_no_pisa_una_version_posterior(
    aviso_ted, zip_falso, guardada: str, esperado: tuple[str, str, int]
) -> None:
    """La cola de fallos relee meses sola: el ZIP puede traer lo de hace medio año."""
    sembrar_licitacion(
        _ID_PLACSP,
        _DEL_ATOM,
        estado="ADJ",
        importe=None,  # pasar de no informado a informado no es un evento
        fecha_extraccion="2026-12-20",
        fecha_actualizacion_fuente=guardada,
    )

    assert dlq_retry.dispatch_retry("bulk_202606", "fetch")

    assert zip_falso == [(2026, 6)]
    assert filas(
        "SELECT titulo, estado, (SELECT count(*) FROM documentos WHERE licitacion_id = id_externo) "
        "FROM licitaciones WHERE id_externo = %s",
        _ID_PLACSP,
    ) == [esperado]


def test_integration_la_dlq_vuelve_a_buscar_solo_lo_que_esperaba_ted(
    aviso_ted, zip_falso, monkeypatch
) -> None:
    monkeypatch.setattr(dlq_retry, "_is_due", lambda _f: True)
    record_failure(None, "ted_bulk_202606", ConnectionError("503"), scope="fetch")

    assert dlq_retry.retry_failed_extractions(include_bulk=False) == 0  # el carril diario, no
    assert zip_falso == []
    leidos: list[int] = []
    original = BulkEsperadasPorTed.parse

    def parse(self: BulkEsperadasPorTed, raw: RawNotice) -> Any:
        leidos.append(1)
        return original(self, raw)

    monkeypatch.setattr(BulkEsperadasPorTed, "parse", parse)
    assert dlq_retry.retry_failed_extractions(un_solo_mes=True) == 1
    assert (zip_falso, leidos, list_unresolved()) == ([(2026, 6)], [1], [])


def test_integration_un_aviso_que_no_parsea_deja_su_expediente_en_la_dlq(
    tmp_db, zip_falso, monkeypatch
) -> None:
    def roto(*_: Any, **__: Any) -> None:
        raise ValueError("formato nuevo")

    monkeypatch.setattr("scraper.connectors.placsp._PlacspParseCore.parse_entry_elem", roto)
    run_connector(PlacspBulkConnector(2026, 6))

    assert filas("SELECT payload_ref FROM failed_extractions") == [(_ID_PLACSP,)]


def test_integration_no_pisa_la_fila_de_placsp_que_ya_estaba(aviso_ted, zip_falso) -> None:
    sembrar_licitacion(_ID_PLACSP, _DEL_ATOM, fecha_extraccion="2026-11-03")

    resumen = reprocesar("2026-10", "2026-10", aplicar=True)

    assert (resumen.ya_existian, resumen.nuevas) == (1, 0)
    assert filas("SELECT titulo FROM licitaciones WHERE id_externo = %s", _ID_PLACSP) == [
        (_DEL_ATOM,)
    ]
