"""``get_overview``: consultas en paralelo acotado y piezas tomadas del snapshot.

Sin Postgres: el repositorio es un doble que anota cada llamada.
"""

from __future__ import annotations

import threading
from functools import partial
from typing import Any

import pytest

from db.repositories.kpi_snapshots import OverviewSnapshot
from services.analytics import overview as ov
from shared.tenant_context import current_organization, tenant_scope

_ADJ_SNAPSHOT: dict[str, float | None] = {
    "hhi": 1234.0,
    "pct_oferta_unica": 40.0,
    "lead_time_medio": 55.0,
    "pct_pyme": 12.0,
    "adj_total": 100.0,
    "adj_con_n_ofertas": 80.0,
}

#: Las tres primeras de la cola con filtros (con filtros, ``ccaa`` no se lanza).
_EN_BARRERA = {"adj", "tasa", "kpis"}

_SIN_FILTROS = ov.OverviewFilters()
_MADRID = ov.OverviewFilters(ccaa="Madrid")


class _RepoAnotador:
    """Repositorio doble: formas válidas y una traza de quién pidió qué, y desde dónde.

    ``barrera`` retiene las consultas de ``_EN_BARRERA`` hasta que coinciden,
    para demostrar que corren a la vez; ``falla`` hace lanzar a una concreta.
    """

    def __init__(
        self, *, barrera: threading.Barrier | None = None, falla: str | None = None
    ) -> None:
        self.barrera = barrera
        self.falla = falla
        self.llamadas: list[tuple[str, int, int | None]] = []
        self._lock = threading.Lock()

    def _anota(self, nombre: str) -> None:
        with self._lock:
            self.llamadas.append((nombre, threading.get_ident(), current_organization()))
        if self.falla == nombre:
            raise RuntimeError(f"{nombre} caída")
        if self.barrera is not None and nombre in _EN_BARRERA:
            self.barrera.wait()

    @property
    def nombres(self) -> list[str]:
        return [n for n, _hilo, _org in self.llamadas]

    def overview_adjudicaciones_indicadores(self) -> dict[str, float | None]:
        self._anota("adj")
        return {**_ADJ_SNAPSHOT, "hhi": 999.0}

    def overview_ccaa_cubiertas(self, _f: Any) -> int:
        self._anota("ccaa")
        return 4

    def overview_tasa_anulacion(self, _f: Any, **_kw: object) -> tuple[int, int]:
        self._anota("tasa")
        return (1, 20)

    def overview_kpis(self, _f: Any) -> dict[str, Any]:
        self._anota("kpis")
        return {"total": 20, "importe_total": 2000.0, "importe_medio": 100.0, "organos": 5}

    def overview_para_hoy(self, _f: Any, **kw: Any) -> dict[str, int]:
        self._anota("para_hoy")
        self.para_hoy_kw = kw
        return {"calientes_hoy": 1, "vencen_48h": 2, "nuevas_24h": 3}

    def overview_yoy_and_recent(self, _f: Any, **_kw: object) -> dict[str, float]:
        self._anota("yoy")
        return {"lics_30d": 6.0, "lics_prev30d": 3.0, "importe_30d": 600.0}

    def overview_concentracion_organos(self, _f: Any, **_kw: object) -> tuple[float, float]:
        self._anota("conc_organos")
        return (500.0, 1000.0)

    def overview_por_ccaa(self, _f: Any) -> list[dict[str, Any]]:
        self._anota("por_ccaa")
        # Top 3 = 900 de 1000; la comunidad sin importe no cuenta.
        return [
            {"ccaa": "A", "n": 5, "importe": 500.0},
            {"ccaa": "B", "n": 3, "importe": 300.0},
            {"ccaa": "C", "n": 2, "importe": None},
            {"ccaa": "D", "n": 1, "importe": 100.0},
            {"ccaa": "E", "n": 1, "importe": 100.0},
        ]

    def overview_top_organos(self, _f: Any) -> list[dict[str, Any]]:
        self._anota("top_organos")
        return [{"organo_contratacion": "O1", "n": 3, "importe": 30.0}]

    def overview_por_mes(self, _f: Any) -> list[dict[str, Any]]:
        self._anota("por_mes")
        return [{"mes": "2026-08", "n_licitaciones": 20, "importe": 2000.0}]

    def overview_por_estado_y_embudo(self, _f: Any) -> tuple[list[dict[str, Any]], dict[str, int]]:
        self._anota("estados")
        return (
            [{"estado": "PUB", "n": 20}],
            {"total": 20, "PUB": 10, "EV": 4, "RES": 3, "ADJ": 2, "ANUL": 1},
        )


_SIEMPRE = {
    "adj",
    "tasa",
    "kpis",
    "para_hoy",
    "yoy",
    "conc_organos",
    "por_ccaa",
    "top_organos",
    "por_mes",
    "estados",
}


def _preparar(
    monkeypatch: pytest.MonkeyPatch,
    repo: _RepoAnotador,
    *,
    cupo: int,
    snap: OverviewSnapshot | None = None,
    adj_suelto: dict[str, float | None] | None = None,
) -> threading.BoundedSemaphore:
    """Monta el doble, fija el cupo global de ayudantes y el snapshot que se lee.

    ``cupo=0`` equivale a un proceso con todos sus ayudantes ocupados.
    """
    semaforo = threading.BoundedSemaphore(cupo)
    monkeypatch.setattr(ov, "_repo", repo)
    monkeypatch.setattr(ov, "_semaforo_ayudantes", lambda: semaforo)
    monkeypatch.setattr(ov, "read_overview_snapshot_for", lambda _f, **_kw: snap)
    monkeypatch.setattr(ov, "read_adj_indicadores_snapshot", lambda **_kw: adj_suelto)
    return semaforo


@pytest.mark.parametrize(
    ("filtros", "consultas", "ccaa_cubiertas"),
    [
        pytest.param(_SIN_FILTROS, _SIEMPRE | {"ccaa"}, 4, id="sin_filtros"),
        # Las CCAA cubiertas salen de las cinco filas de `por_ccaa`: su consulta
        # propia sería un segundo escaneo con el mismo WHERE.
        pytest.param(ov.OverviewFilters(tecnologia="SAP", q="erp"), _SIEMPRE, 5, id="con_filtros"),
    ],
)
def test_en_serie_y_en_paralelo_dan_la_misma_respuesta(
    monkeypatch: pytest.MonkeyPatch,
    filtros: ov.OverviewFilters,
    consultas: set[str],
    ccaa_cubiertas: int,
) -> None:
    serie = _RepoAnotador()
    _preparar(monkeypatch, serie, cupo=0)
    en_serie = ov.get_overview(filtros)

    paralelo = _RepoAnotador()
    _preparar(monkeypatch, paralelo, cupo=2)
    assert ov.get_overview(filtros).model_dump() == en_serie.model_dump()

    # Cada consulta, una sola vez.
    assert sorted(serie.nombres) == sorted(paralelo.nombres) == sorted(consultas)
    # Los números salen de las consultas, no de valores por defecto.
    assert en_serie.total_licitaciones == 20
    assert en_serie.tasa_anulacion == pytest.approx(5.0)
    assert en_serie.concentracion_geo_top3 == pytest.approx(90.0)
    assert [c.ccaa for c in en_serie.por_ccaa] == ["A", "B", "C", "D", "E"]
    assert en_serie.por_ccaa[2].importe == 0.0
    assert en_serie.hhi == 999.0
    assert en_serie.ccaa_cubiertas == ccaa_cubiertas


@pytest.mark.parametrize("cupo", [2, 10], ids=["cupo_justo", "cupo_de_sobra"])
def test_tres_hilos_por_peticion_con_su_contexto_y_devolviendo_el_cupo(
    monkeypatch: pytest.MonkeyPatch, cupo: int
) -> None:
    """Las tres primeras de la cola solo pasan la barrera si coinciden.

    Un hilo nuevo no hereda ``contextvars``: sin la copia explícita, los
    ayudantes abrirían su conexión sin ``SET LOCAL app.organization_id`` y RLS
    vería otra cosa que la petición.
    """
    repo = _RepoAnotador(barrera=threading.Barrier(3, timeout=10))
    semaforo = _preparar(monkeypatch, repo, cupo=cupo)

    with tenant_scope(42):
        ov.get_overview(_MADRID)

    assert len({hilo for nombre, hilo, _org in repo.llamadas if nombre in _EN_BARRERA}) == 3
    assert len({hilo for _n, hilo, _org in repo.llamadas}) == 3, "tope por petición"
    assert {org for _n, _hilo, org in repo.llamadas} == {42}
    assert all(semaforo.acquire(blocking=False) for _ in range(cupo))


def test_sin_cupo_global_la_peticion_va_en_serie_en_su_propio_hilo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Con los ayudantes del proceso ocupados no se espera: se hace todo aquí."""
    repo = _RepoAnotador()
    _preparar(monkeypatch, repo, cupo=0)

    ov.get_overview(_MADRID)

    assert {hilo for _n, hilo, _org in repo.llamadas} == {threading.get_ident()}


@pytest.mark.parametrize(
    ("lectura", "general", "esperado"),
    [(12, 12, 2), (0, 12, 2), (0, 5, 1), (5, 12, 1), (0, 3, 0), (40, 40, 2)],
)
def test_el_cupo_global_es_una_cuarta_parte_del_pool_de_lectura_con_tope(
    monkeypatch: pytest.MonkeyPatch, lectura: int, general: int, esperado: int
) -> None:
    """``DB_READ_POOL_SIZE`` a 0 hereda ``DB_POOL_SIZE``, igual que ``db/connection.py``."""
    monkeypatch.setattr(ov.settings, "DB_READ_POOL_SIZE", lectura)
    monkeypatch.setattr(ov.settings, "DB_POOL_SIZE", general)
    assert ov._cupo_ayudantes() == esperado


def test_un_fallo_se_relanza_y_no_arranca_mas_consultas(monkeypatch: pytest.MonkeyPatch) -> None:
    """En serie el corte es exacto: lo que venía detrás de la consulta caída no corre."""
    repo = _RepoAnotador(falla="tasa")
    _preparar(monkeypatch, repo, cupo=0)

    with pytest.raises(RuntimeError, match="tasa caída"):
        ov.get_overview(_MADRID)

    assert repo.nombres == ["adj", "tasa"]


def test_un_fallo_en_paralelo_llega_al_llamante_y_devuelve_el_cupo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    semaforo = _preparar(monkeypatch, _RepoAnotador(falla="estados"), cupo=2)

    with pytest.raises(RuntimeError, match="estados caída"):
        ov.get_overview(_MADRID)

    assert semaforo.acquire(blocking=False)


@pytest.fixture
def avisos(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    """Los ``log.warning`` del módulo, con sus campos."""
    grabados: list[tuple[str, dict[str, Any]]] = []
    # `append` es atómico: lo llaman varios hilos a la vez.
    monkeypatch.setattr(ov.log, "warning", lambda evento, **kw: grabados.append((evento, kw)))
    return grabados


def test_dos_fallos_a_la_vez_se_relanza_uno_y_quedan_registrados_los_dos(
    monkeypatch: pytest.MonkeyPatch, avisos: list[tuple[str, dict[str, Any]]]
) -> None:
    """Solo una excepción llega al llamante; la otra no puede perderse sin rastro."""
    barrera = threading.Barrier(2, timeout=10)

    def _cae_a_la_vez(nombre: str) -> int:
        barrera.wait()
        raise RuntimeError(f"{nombre} caída")

    monkeypatch.setattr(ov, "_semaforo_ayudantes", lambda: threading.BoundedSemaphore(1))

    with pytest.raises(RuntimeError, match=r"^[ab] caída$"):
        ov._en_paralelo([ov._Tarea(partial(_cae_a_la_vez, nombre)) for nombre in "ab"])

    fallidas = [campos for evento, campos in avisos if evento == "overview_consulta_fallida"]
    assert [campos.get("exc_info") for campos in fallidas] == [True, True]


def test_el_log_nombra_la_consulta_aunque_vaya_envuelta_en_partial(
    avisos: list[tuple[str, dict[str, Any]]],
) -> None:
    repo = _RepoAnotador(falla="estados")

    tarea = ov._Tarea(partial(repo.overview_por_estado_y_embudo, None))
    assert isinstance(tarea.ejecutar(), RuntimeError)

    evento, campos = avisos[0]
    assert evento == "overview_consulta_fallida"
    assert campos["consulta"] == "overview_por_estado_y_embudo"


def test_una_tarea_guarda_su_excepcion_y_la_relanza_al_pedir_el_resultado() -> None:
    def _cae() -> int:
        raise KeyError("x")

    tarea = ov._Tarea(_cae)
    assert tarea.pendiente
    assert isinstance(tarea.ejecutar(), KeyError)
    assert not tarea.pendiente
    with pytest.raises(KeyError):
        tarea.resultado()

    resuelta = ov._Tarea.resuelta(7)
    assert not resuelta.pendiente
    assert resuelta.resultado() == 7


def test_con_filtros_los_indicadores_de_adjudicaciones_salen_del_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La pieza más cara del overview no se recalcula en cada búsqueda."""
    repo = _RepoAnotador()
    _preparar(monkeypatch, repo, cupo=2, adj_suelto=_ADJ_SNAPSHOT)

    resultado = ov.get_overview(ov.OverviewFilters(q="erp", ccaa="Madrid"))

    assert "adj" not in repo.nombres
    assert resultado.hhi == 1234.0
    assert resultado.cobertura_oferta_unica.cobertura_pct == pytest.approx(80.0)


def test_con_snapshot_aplicable_no_se_relee_la_fila_suelta(monkeypatch: pytest.MonkeyPatch) -> None:
    """Si el snapshot ya trae la pieza (aunque sea ``None`` por ilegible), manda él."""
    repo = _RepoAnotador()
    snap = OverviewSnapshot(
        computed_at="2026-09-24T00:00:00+00:00",
        kpis=None,
        adj_indicadores=None,
        tasa_anulacion=None,
        importe_p75=None,
        total_activas=None,
    )
    _preparar(monkeypatch, repo, cupo=0, snap=snap)
    monkeypatch.setattr(
        ov, "read_adj_indicadores_snapshot", lambda **_kw: pytest.fail("relee la fila suelta")
    )

    ov.get_overview(_SIN_FILTROS)

    assert repo.nombres.count("adj") == 1


def test_una_variante_por_tecnologia_ahorra_kpis_y_tasa(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _RepoAnotador()
    snap = OverviewSnapshot(
        computed_at="2026-09-24T00:00:00+00:00",
        kpis={"total": 7, "importe_total": 70.0, "importe_medio": 10.0, "organos": 2},
        adj_indicadores=_ADJ_SNAPSHOT,
        tasa_anulacion=(2, 8),
        importe_p75=None,
        total_activas=None,
        dimension="tecnologia:SAP",
    )
    _preparar(monkeypatch, repo, cupo=2, snap=snap)

    resultado = ov.get_overview(ov.OverviewFilters(tecnologia="SAP"))

    assert {"kpis", "tasa", "adj"}.isdisjoint(repo.nombres)
    assert resultado.total_licitaciones == 7
    assert resultado.tasa_anulacion == pytest.approx(25.0)
    assert resultado.hhi == 1234.0
    # "Para hoy" sigue en vivo con el filtro, sin umbral global inyectado.
    assert repo.para_hoy_kw["p75"] is None
    assert repo.para_hoy_kw["total_activas"] is None
