"""Las relecturas de la fuente, contra Postgres y con el conector simulado."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest

from config import settings
from db.database import connect
from scheduler import dlq_retry, relecturas
from scheduler.relecturas import PLACSP, PSCP, TED, estado, releer_placsp, releer_pscp, releer_ted
from scheduler.reprocesos import Avance
from scraper.connectors.base import ConnectorRunResult, run_connector
from scraper.connectors.placsp import PlacspBulkConnector
from scraper.connectors.pscp import PscpConnector
from scraper.connectors.ted import TedConnector
from tests.test_connectors import _ted_notice_cn
from tests.test_connectors_pscp import _pscp_record, _SesionConGuion
from tests.test_escenario_modificaciones import _aviso_modificacion
from tests.test_identidad_placsp_fase_b import _xml

pytestmark = pytest.mark.usefixtures("tmp_db")


@pytest.fixture
def conector() -> Any:
    bueno = ConnectorRunResult("x", fetched=100, parsed=100)
    with (
        patch("scraper.connectors.base.run_connector", return_value=bueno) as run,
        patch.object(relecturas, "mes_actual", lambda: "2025-02"),
    ):
        yield run


def _fila(id_externo: str, fuente: str, provincia: str = "Madrid") -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, fecha_extraccion, provincia, "
            "importe_tipo) VALUES (%s, 't', %s, '2026-01-02', %s, 'sin_iva')",
            (id_externo, fuente, provincia),
        )


def test_placsp_relee_un_mes_por_noche_hasta_el_actual(conector: MagicMock) -> None:
    _fila("placsp:1", "placsp")
    primero = releer_placsp("")
    assert primero == Avance("2024-12", terminado=False)
    enero = releer_placsp(primero.cursor)
    assert (enero.cursor, enero.terminado, enero.pausa) == ("2025-01", False, True)
    # Un ZIP que no baja se repite la noche siguiente.
    conector.return_value = ConnectorRunResult("x", fetch_failed=True)
    assert releer_placsp(enero.cursor) == Avance("2025-01", terminado=False, pausa=True)
    conector.return_value = ConnectorRunResult(
        "x", fetched=100, parsed=100, ausentes=3, repetidos=2, errores=1
    )
    febrero = releer_placsp(enero.cursor)
    assert (febrero.cursor, febrero.terminado) == ("2025-02", True)
    assert [(c.args[0].year, c.args[0].month) for c in conector.call_args_list] == [
        (2025, 1),
        (2025, 2),
        (2025, 2),
    ]
    e = estado(PLACSP)
    assert e is not None and e.ausentes == {"2025-02": 3}
    assert (e.repetidos, e.fallos) == ({"2025-02": 2}, {"2025-02": 1})


def test_un_zip_que_no_se_publica_no_cuenta_como_mes_leido(monkeypatch: pytest.MonkeyPatch) -> None:
    """``download_month`` contesta ``None`` a un 404 y a lo que no es un ZIP, sin fallar."""
    _fila("placsp:1", "placsp")
    monkeypatch.setattr("scraper.bulk_downloader.download_month", lambda *_a, **_k: None)
    cursor = releer_placsp("").cursor
    for _ in range(2):
        assert releer_placsp(cursor) == Avance(cursor, terminado=False, pausa=True)
    assert releer_placsp(cursor).cursor == "2025-01"
    e = estado(PLACSP)
    assert e is not None and e.saltados == ["2025-01"]


def test_placsp_se_para_y_avisa_si_un_mes_empeora_el_dato(conector: MagicMock) -> None:
    """Simulacro: un lector que vuelve a escribir «España» como provincia."""
    _fila("placsp:1", "placsp")

    def escribe_mal(_conector: object) -> ConnectorRunResult:
        for n in range(11):
            _fila(f"placsp:mala{n}", "bulk_202501", "España")
        return ConnectorRunResult("x", fetched=100, parsed=100)

    conector.side_effect = escribe_mal
    cursor = releer_placsp("").cursor
    with patch.object(relecturas, "notify") as aviso:
        avance = releer_placsp(cursor)
    assert (avance.cursor, avance.terminado) == (cursor, True)
    assert "11 provincias" in aviso.call_args.args[2]
    e = estado(PLACSP)
    assert e is not None and e.descartada
    assert releer_placsp(cursor).terminado
    assert conector.call_count == 1


def test_un_mes_que_mata_el_job_dos_veces_se_salta(conector: MagicMock) -> None:
    """El tope del job no deja apuntar nada al morir: cuenta lo escrito antes de empezar."""
    _fila("placsp:1", "placsp")
    cursor = releer_placsp("").cursor
    conector.side_effect = SystemExit
    for _ in range(2):
        with pytest.raises(SystemExit):
            releer_placsp(cursor)
    avance = releer_placsp(cursor)
    assert (avance.cursor, avance.terminado) == ("2025-01", False)
    assert conector.call_count == 2
    e = estado(PLACSP)
    assert e is not None and e.saltados == ["2025-01"]


@pytest.mark.parametrize("fallo", ["fetch_failed", "modificaciones_perdidas"])
def test_ted_lee_el_mes_y_repite_el_que_falla(conector: MagicMock, fallo: str) -> None:
    """De antes de que la base tuviera TED, solo las modificaciones, y de una vez."""
    _fila("ted:1", "ted")

    def consulta() -> str:
        ted = conector.call_args.args[0]
        return str(ted._build_query(ted._since({"last_seen_updated": "2026-12-01"})))

    with patch.object(relecturas, "mes_actual", lambda: "2026-07"):
        cursor = releer_ted("").cursor
        conector.return_value = ConnectorRunResult("ted", fetched=5, **{fallo: True})
        assert releer_ted(cursor) == Avance(cursor, terminado=False, pausa=True)
        conector.return_value = ConnectorRunResult("ted", fetched=5, parsed=5)
        cursor = releer_ted(cursor).cursor
        assert cursor == "2026-05"
        assert (
            "publication-date >= 20241101 AND publication-date <= 20260531 "
            "AND notice-type = can-modif AND" in consulta()
        )
        cursor = releer_ted(cursor).cursor
        assert cursor == "2026-06"
        assert "publication-date >= 20260601 AND publication-date <= 20260630 AND (" in consulta()
        assert releer_ted(cursor).terminado


class _SesionTed:
    """Contesta la consulta de avisos con uno de licitación y uno de modificación."""

    def post(self, _url: str, *, json: dict[str, Any], timeout: float) -> Any:
        avisos = [_ted_notice_cn(), _aviso_modificacion("800001-2026")]
        if "publication-date" not in json["query"]:
            avisos = []
        cuerpo = {"notices": avisos, "totalNoticeCount": len(avisos)}
        return SimpleNamespace(json=lambda: cuerpo, raise_for_status=lambda: None)


def _ted(*, relee: bool) -> TedConnector:
    ventana = ("20260601", "20260630") if relee else None
    return TedConnector(ventana=ventana, session=cast(Any, _SesionTed()))


def _placsp(*, relee: bool) -> PlacspBulkConnector:
    return PlacspBulkConnector(2026, 6, solo_existentes=relee)


def _pscp(*, relee: bool) -> PscpConnector:
    return PscpConnector(
        dataset_id="abcd-1234",
        session=cast(Any, _SesionConGuion([_pscp_record()])),
        desde="2000-01-01" if relee else None,
        solo_existentes=relee,
    )


@pytest.mark.parametrize("crear", [_ted, _placsp, _pscp])
def test_una_relectura_no_mete_lo_que_no_estaba(
    crear: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ampliaría el corpus y avisaría de anuncios de hace años. Lo cuenta."""
    feed = b'<feed xmlns="http://www.w3.org/2005/Atom">' + _xml() + b"</feed>"
    monkeypatch.setattr("scraper.pipeline._ml_classify_entry", lambda *_a, **_k: None)
    monkeypatch.setattr("scraper.bulk_downloader.download_month", lambda *_a, **_k: Path("x.zip"))
    monkeypatch.setattr(
        "scraper.bulk_downloader.iter_xml_files", lambda _p: iter([("a.atom", feed)])
    )
    for clase in (TedConnector, PlacspBulkConnector, PscpConnector):
        monkeypatch.setattr(clase, "completar_documentos", None, raising=False)

    def _cuantas(tabla: str) -> int:
        with connect() as c:
            fila = c.execute(f"SELECT count(*) FROM {tabla}").fetchone()  # noqa: S608 — fijos
        return int(fila[0]) if fila else 0

    antes = run_connector(crear(relee=True))
    assert (antes.fetch_failed, antes.nuevas, antes.ausentes) == (False, 0, 1)
    for tabla in ("licitaciones", "lotes", "adjudicaciones", "documentos", "domain_events"):
        assert _cuantas(tabla) == 0, tabla
    # La modificación de TED no es una licitación: se guarda, y se enlaza cuando la haya.
    assert _cuantas("contrato_modificaciones") == (crear is _ted)

    assert run_connector(crear(relee=False)).nuevas == 1
    despues = run_connector(crear(relee=True))
    assert (despues.nuevas, despues.ausentes) == (0, 0)
    assert _cuantas("licitaciones") == 1


def test_una_ventana_de_ted_no_mueve_el_cursor_de_la_fuente() -> None:
    """Volvería atrás y la pasada diaria releería dos años."""
    for ventana, cursor in (
        (None, {"last_seen_updated": "2024-11-04"}),
        (("20241101", "20241130"), None),
    ):
        ted = TedConnector(ventana=ventana)
        ted._max_pub_date = "2024-11-04"
        assert ted.new_cursor() == cursor


def test_pscp_se_relee_entera_y_una_vez(monkeypatch: pytest.MonkeyPatch) -> None:
    _fila("pscp:1", "pscp")
    cursor = releer_pscp("").cursor
    with patch("scraper.connectors.pscp.ejecutar") as ejecutar:
        monkeypatch.setattr(settings, "PSCP_DATASET_ID", "")
        # Apagada no es terminada: cuando se encienda, se relee.
        assert releer_pscp(cursor) == Avance(cursor, terminado=False, pausa=True)
        ejecutar.assert_not_called()
        monkeypatch.setattr(settings, "PSCP_DATASET_ID", "abcd-1234")
        ejecutar.return_value = ConnectorRunResult("pscp", fetched=9, parsed=7, ausentes=2)
        assert releer_pscp(cursor).terminado
    ejecutar.assert_called_once_with(desde="2000-01-01", solo_existentes=True)
    e = estado(PSCP)
    assert e is not None and e.ausentes == {"entera": 2}


def test_pscp_que_no_acaba_en_dos_sabados_se_descarta_al_tercero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fila("pscp:1", "pscp")
    monkeypatch.setattr(settings, "PSCP_DATASET_ID", "abcd-1234")
    cursor = releer_pscp("").cursor
    with (
        patch("scraper.connectors.pscp.ejecutar", side_effect=SystemExit) as ejecutar,
        patch.object(relecturas, "notify") as aviso,
    ):
        for _ in range(2):
            with pytest.raises(SystemExit):
                releer_pscp(cursor)
        assert releer_pscp(cursor).terminado
    assert ejecutar.call_count == 2
    aviso.assert_called_once()
    e = estado(PSCP)
    assert e is not None and e.descartada


def test_sin_filas_de_la_fuente_no_hay_nada_que_releer(conector: MagicMock) -> None:
    """Releer corrige lo guardado; no es la forma de llenar una base."""
    assert all(releer("").terminado for releer in (releer_placsp, releer_ted, releer_pscp))
    conector.assert_not_called()
    assert estado(TED) is not None


@pytest.mark.parametrize(("tardo", "relee"), [(2.0, True), (900.0, False)])
def test_la_hora_del_mes_es_para_la_cola_y_si_no_para_la_relectura(
    tardo: float, relee: bool
) -> None:
    with (
        patch("scheduler.reprocesos.ingesta_a_la_espera", return_value=False),
        patch("scheduler.reprocesos.correr", return_value=False) as correr,
        patch.object(dlq_retry, "retry_failed_extractions") as cola,
        patch.object(dlq_retry.time, "monotonic", side_effect=[0.0, tardo]),
    ):
        salida = dlq_retry.main()
    cola.assert_called_once_with(un_solo_mes=True)
    assert (correr.called, salida) == (relee, int(relee))
    if relee:
        assert correr.call_args.kwargs["carril"] == "mes"
