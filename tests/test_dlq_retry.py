"""``scheduler/dlq_retry.py``: el backoff, qué conector corre cada fuente y qué se da por resuelto."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, tzinfo
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db import dlq
from scheduler import dlq_retry
from scheduler.dlq_retry import _BASE_BACKOFF_S, _MAX_BACKOFF_S, dispatch_retry

ERROR = RuntimeError("x")


def _pasada(*, errores: int = 0, fetch_failed: bool = False) -> SimpleNamespace:
    return SimpleNamespace(errores=errores, fetch_failed=fetch_failed)


@pytest.fixture
def run_connector() -> Iterator[MagicMock]:
    """Las pasadas de los conectores: no corren y salen sin errores."""
    with (
        patch("scraper.connectors.base.run_connector", return_value=_pasada()) as doble,
        patch(
            "db.repositories.watched_companies.WatchedCompanyRepository.list_canonical_nifs",
            return_value={"A00000000"},
        ),
    ):
        yield doble


@pytest.fixture
def vencida(tmp_db: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Todo lo de la cola ha cumplido ya su espera."""
    monkeypatch.setattr(dlq_retry, "_is_due", lambda _f: True)


@pytest.fixture
def notify() -> Iterator[MagicMock]:
    with patch("scheduler.dlq_retry.notify") as doble:
        yield doble


@pytest.mark.parametrize(
    ("reintentos", "espera"),
    [
        (0, _BASE_BACKOFF_S),
        (1, _BASE_BACKOFF_S * 2),
        (2, _BASE_BACKOFF_S * 4),
        (20, _MAX_BACKOFF_S),
    ],
)
def test_la_espera_se_dobla_hasta_un_tope(reintentos: int, espera: int) -> None:
    assert dlq_retry._backoff_seconds(reintentos) == float(espera)


@pytest.mark.parametrize("creada", [None, "not-a-date"], ids=["sin-fecha", "ilegible"])
def test_sin_fecha_legible_ya_ha_vencido(creada: str | None) -> None:
    fallo: Any = {"created_at": creada, "retry_count": 0}
    assert dlq_retry._is_due(fallo) is True


@pytest.mark.parametrize(
    ("horas", "zona", "vence"),
    [(0, UTC, False), (2, UTC, True), (2, None, True)],
    ids=["reciente", "antigua", "antigua-sin-zona"],
)
def test_is_due(horas: int, zona: tzinfo | None, vence: bool) -> None:
    # La hora se toma aquí: al recolectar, «reciente» caducaría en una suite larga.
    creada = (datetime.now(UTC) - timedelta(hours=horas)).replace(tzinfo=zona)
    fallo: Any = {"created_at": creada.isoformat(), "retry_count": 0}
    assert dlq_retry._is_due(fallo) is vence


def test_sin_nada_vencido_no_se_reintenta(tmp_db: Any, run_connector: MagicMock) -> None:
    assert dlq_retry.retry_failed_extractions() == 0
    dlq.record_failure("run-1", "bulk_202601", ERROR)
    assert dlq_retry.retry_failed_extractions() == 0
    run_connector.assert_not_called()


@pytest.mark.usefixtures("vencida")
class TestCola:
    def test_con_los_reintentos_gastados_ya_no_se_intenta(self, run_connector: MagicMock) -> None:
        dlq.record_failure("run-1", "bulk_202601", ERROR)
        for _ in range(5):
            dlq.increment_retry(dlq.list_unresolved()[0]["id"])

        assert dlq_retry.retry_failed_extractions(max_retries=5) == 0
        run_connector.assert_not_called()

    @pytest.mark.parametrize("fuente", ["unknown_source_xyz", "bulk_BADVAL"])
    def test_una_fuente_sin_conector_se_agota_sin_quemar_reintentos(self, fuente: str) -> None:
        dlq.record_failure("run-1", fuente, ERROR)

        assert dlq_retry.retry_failed_extractions() == 0
        assert dlq.list_unresolved() == []
        assert [f["fuente"] for f in dlq.list_exhausted()] == [fuente]

    @pytest.mark.parametrize(
        ("fuente", "scope"),
        [
            ("pscp", "fetch"),
            ("bulk_202601", "fetch"),
            # Reprocesar un mes sí vuelve a leer el aviso; una pasada incremental no.
            ("bulk_202601", "parse"),
        ],
    )
    def test_una_pasada_limpia_resuelve_la_entrada(
        self, run_connector: MagicMock, fuente: str, scope: str
    ) -> None:
        dlq.record_failure(None, fuente, ERROR, scope=scope, payload_ref="f.xml")

        assert dlq_retry.retry_failed_extractions() == 1
        run_connector.assert_called_once()
        assert dlq.list_unresolved() == []

    @pytest.mark.parametrize(
        ("fuente", "resultado"),
        [
            ("bulk_202601", _pasada(fetch_failed=True)),
            ("bulk_202601", RuntimeError("scraper crash")),
            ("atom_live", _pasada(errores=1)),
        ],
        ids=["mes-no-leido", "excepcion", "atom-con-errores"],
    )
    def test_una_pasada_fallida_quema_un_reintento(
        self, run_connector: MagicMock, fuente: str, resultado: Any
    ) -> None:
        dlq.record_failure("run-1", fuente, ERROR)
        run_connector.side_effect = [resultado]

        assert dlq_retry.retry_failed_extractions() == 0
        assert dlq.list_unresolved()[0]["retry_count"] == 1

    @pytest.mark.parametrize("fuente", ["bulk_202601", "placsp_watched_company_awards_bulk_202601"])
    def test_el_carril_diario_no_reprocesa_meses(
        self, run_connector: MagicMock, fuente: str
    ) -> None:
        dlq.record_failure("run-1", fuente, ERROR)

        assert dlq_retry.retry_failed_extractions(include_bulk=False) == 0
        run_connector.assert_not_called()
        # Sigue pendiente y sin quemar un reintento: la cubre `scrape-bulk.yml`.
        (pendiente,) = dlq.list_unresolved()
        assert (pendiente["fuente"], pendiente["retry_count"]) == (fuente, 0)

    def test_los_meses_no_copan_el_lote_del_carril_diario(
        self, run_connector: MagicMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """El filtro va en SQL, antes del LIMIT."""
        meses = {f"bulk_2026{i:02d}" for i in range(1, 7)}
        for fuente in (*sorted(meses), "placsp"):
            dlq.record_failure("run-1", fuente, ERROR)
        monkeypatch.setenv("DLQ_BATCH_SIZE", "2")

        assert dlq_retry.retry_failed_extractions(include_bulk=False) == 1
        run_connector.assert_called_once()
        assert type(run_connector.call_args.args[0]).__name__ == "PlacspAtomConnector"
        assert {f["fuente"] for f in dlq.list_unresolved()} == meses

    def test_un_aviso_de_una_fuente_con_cursor_se_agota_sin_correr_el_conector(
        self, run_connector: MagicMock, notify: MagicMock
    ) -> None:
        """Quedó detrás del cursor: otra pasada saldría limpia sin haberlo releído."""
        ambitos = {"parse", "licitacion", "adjudicacion"}
        for scope in ambitos:
            dlq.record_failure(None, "placsp", ERROR, scope=scope, payload_ref="a1")

        assert dlq_retry.retry_failed_extractions() == 0
        run_connector.assert_not_called()
        assert dlq.list_unresolved() == []
        assert {f["scope"] for f in dlq.list_exhausted()} == ambitos
        notify.assert_called_once()

    @pytest.mark.parametrize("fuente", ["bulk_202601", "placsp_watched_company_awards_bulk_202601"])
    def test_el_aviso_que_recae_al_reprocesar_el_mes_se_agota(
        self, run_connector: MagicMock, notify: MagicMock, fuente: str
    ) -> None:
        """Mismos bytes y mismo parser: no se reprocesa el mes otras cuatro veces."""

        def registrar_aviso(*_: Any) -> SimpleNamespace:
            dlq.record_failure(None, fuente, ERROR, scope="parse", payload_ref="f.xml")
            return _pasada(errores=1)

        registrar_aviso()
        dlq.record_failure(None, fuente, ERROR, scope="download")
        run_connector.side_effect = registrar_aviso

        # La descarga sí se arregló; el aviso, no.
        assert dlq_retry.retry_failed_extractions() == 1
        assert dlq.list_unresolved() == []
        assert [f["scope"] for f in dlq.list_exhausted()] == ["parse"]
        notify.assert_called_once()

    def test_una_sindicacion_apagada_se_agota_con_su_causa(self, notify: MagicMock) -> None:
        for ref in ("p1", "p2"):
            dlq.record_failure(None, "placsp_menores", ERROR, payload_ref=ref)
        with patch("scraper.connectors.placsp_menores.ejecutar", return_value=None):
            assert dlq_retry.retry_failed_extractions() == 0

        assert dlq.list_unresolved() == []
        assert len(dlq.list_exhausted()) == 2
        notify.assert_called_once()
        assert "apagada" in notify.call_args.args[2]

    def test_un_fallo_de_una_fuente_retirada_se_cierra_sin_avisar(self, notify: MagicMock) -> None:
        """Agotada, ``dlq_agotadas`` la devolvería a la cola cada día y avisaría cada vez."""
        dlq.record_failure(None, "tacrc", ERROR, scope="fetch")

        assert dlq_retry.retry_failed_extractions() == 1
        assert dlq.list_unresolved() == []
        assert dlq.list_exhausted() == []
        notify.assert_not_called()

    def test_una_sola_pasada_por_conector_resuelve_todas_sus_entradas(
        self, run_connector: MagicMock
    ) -> None:
        for ref in ("p1", "p2", "p3"):
            dlq.record_failure(None, "pscp", ERROR, scope="fetch", payload_ref=ref)
        # Tres etiquetas del mismo feed.
        for fuente in ("ted", "placsp", "place_live_atom", "atom_live"):
            dlq.record_failure(None, fuente, ERROR, scope="fetch")

        assert dlq_retry.retry_failed_extractions() == 7
        assert run_connector.call_count == 3
        assert dlq.list_unresolved() == []

    def test_si_la_pasada_compartida_falla_cada_entrada_quema_su_reintento(
        self, run_connector: MagicMock
    ) -> None:
        for ref in ("p1", "p2"):
            dlq.record_failure(None, "pscp", ERROR, scope="fetch", payload_ref=ref)
        run_connector.return_value = _pasada(errores=1)

        assert dlq_retry.retry_failed_extractions() == 0
        run_connector.assert_called_once()
        assert [f["retry_count"] for f in dlq.list_unresolved()] == [1, 1]


@pytest.mark.parametrize("fuente", ["placsp", "place_live_atom", "atom_live"])
def test_las_etiquetas_del_carril_diario_retirado_van_por_el_conector_atom(
    run_connector: MagicMock, fuente: str
) -> None:
    assert dispatch_retry(fuente, "fetch") is True
    conector = run_connector.call_args.args[0]
    assert type(conector).__name__ == "PlacspAtomConnector"
    # Con el tope entero (35 min) el reintento se llevaría el step de cierre.
    assert conector._presupuesto_s == dlq_retry.PRESUPUESTO_ATOM_S


@pytest.mark.parametrize(
    ("fuente", "clase"),
    [
        ("ted", "TedConnector"),
        ("galicia_rss", "GaliciaRssConnector"),
        ("euskadi_rss", "EuskadiRssConnector"),
        ("placsp_watched_company_awards", "PlacspWatchedCompanyAwardsConnector"),
    ],
)
def test_cada_fuente_corre_su_conector_y_sus_errores_son_un_fallo(
    run_connector: MagicMock, fuente: str, clase: str
) -> None:
    run_connector.side_effect = [_pasada(), _pasada(errores=2)]

    assert [dispatch_retry(fuente, "fetch") for _ in range(2)] == [True, False]
    assert [type(c.args[0]).__name__ for c in run_connector.call_args_list] == [clase, clase]


@pytest.mark.parametrize("modulo", ["placsp_agregadas", "placsp_menores", "placsp_consultas"])
def test_las_sindicaciones_placsp_corren_su_pasada_incremental(modulo: str) -> None:
    with patch(f"scraper.connectors.{modulo}.ejecutar", return_value=_pasada()) as ejecutar:
        assert dispatch_retry(modulo, "fetch") is True
        ejecutar.assert_called_once_with()
        ejecutar.return_value = _pasada(errores=2)
        assert dispatch_retry(modulo, "fetch") is False
        # Fuente apagada (sin URL): no hay pasada que dé la entrada por buena.
        ejecutar.return_value = None
        with pytest.raises(dlq_retry.FuenteApagadaError):
            dispatch_retry(modulo, "fetch")


def test_un_mes_de_empresas_vigiladas_se_reprocesa_aunque_tenga_errores(
    run_connector: MagicMock,
) -> None:
    run_connector.return_value = _pasada(errores=3)

    assert dispatch_retry("placsp_watched_company_awards_bulk_202601", "fetch") is True
    conector = run_connector.call_args.args[0]
    assert type(conector).__name__ == "PlacspWatchedCompanyAwardsBulkConnector"
    assert (conector.year, conector.month) == (2026, 1)
