"""Competidores sin filtros se sirve de lo que dejó la ingesta, y es lo mismo que en vivo.

Con cualquier filtro —o con otra masa mínima— se calcula: servir ahí lo guardado
enseñaría el mercado entero como si fuera el ámbito pedido.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from services.analytics import competitors
from services.analytics.competitors import CompetitorFilters, get_competitors
from services.competitive import bajas, mercado
from services.competitive.bajas import bajas_agregadas

PIEZAS = (
    competitors.COMPETIDORES,
    mercado.HHI,
    mercado.SCOPE_GLOBAL,
    mercado.IMPORTE_POR_EMPRESA,
    bajas.BAJAS,
)
GRUPOS = ("empresa", "organo", "cpv", "ccaa")


@pytest.fixture
def corpus(tmp_db):
    """Dos empresas en dos CCAA, con importes que dan bajas y cuotas distintas."""
    from db.database import now_utc_iso
    from services.entity_resolution import resolve_all_unlinked

    db_mod, _ = tmp_db
    ahora = now_utc_iso()
    with db_mod.connect() as c:
        for i in range(12):
            cpv, ccaa = ("72000000", "Madrid") if i % 3 else ("48000000", "Galicia")
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, fuente, organo_contratacion, cpv, "
                "ccaa, tecnologia, importe, estado, fecha_publicacion, fecha_extraccion) "
                "VALUES (%s, 'Título', 'placsp', %s, %s, %s, 'SAP', 100000, 'RES', "
                "'2026-01-10', %s)",
                (f"CP-{i}", f"Órgano {i % 2}", cpv, ccaa, ahora),
            )
            nombre, nif = ("Alfa SA", "A58818501") if i % 2 else ("Beta SL", "B78596323")
            c.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, importe_adjudicado, "
                "fecha_adjudicacion, ccaa, n_ofertas_recibidas, fecha_extraccion) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    f"CP-{i}",
                    nombre,
                    nif,
                    70_000 + 1_234.5 * i,
                    f"2026-{i % 9 + 1:02d}-15",
                    ccaa,
                    i % 4 + 1,
                    ahora,
                ),
            )
    resolve_all_unlinked()
    return db_mod


def _precalcular() -> None:
    from db.kpi_precompute import compute_and_persist_snapshots
    from services.precalculo import filas_precalculadas

    compute_and_persist_snapshots(filas_precalculadas(PIEZAS))


def _pantalla() -> dict[str, Any]:
    hhi = {
        corte: mercado.hhi_por_segmento(segment_by=corte, min_contratos=5)
        for corte in mercado.SEGMENTACIONES_HHI
    }
    return {
        "ranking": get_competitors(CompetitorFilters(limit=100)),
        "hhi": {corte: items for corte, (items, _scope) in hhi.items()},
        "scope": [s.model_dump(exclude={"computed_at"}) for _items, s in hhi.values()],
        "bajas": {g: bajas_agregadas(group_by=g, limit=1) for g in GRUPOS},
    }


def _prohibir_calculo(monkeypatch: pytest.MonkeyPatch) -> None:
    def _no(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("se recalculó algo que estaba guardado")

    monkeypatch.setattr(competitors, "_load_df", _no)
    monkeypatch.setattr(mercado.mercado_repo, "concentracion_hhi", _no)
    monkeypatch.setattr(mercado.mercado_repo, "denominador_cuota", _no)
    monkeypatch.setattr(bajas, "filas_bajas_agregadas", _no)


def test_la_pantalla_da_lo_mismo_sin_recalcular(corpus, monkeypatch) -> None:
    en_vivo = _pantalla()
    assert len(en_vivo["ranking"].competitors) == 2
    assert all(en_vivo["hhi"].values())
    assert all(filas for filas, _base in en_vivo["bajas"].values())

    _precalcular()
    _prohibir_calculo(monkeypatch)

    assert _pantalla() == en_vivo


def test_el_alcance_guardado_llega_hasta_hoy(corpus, monkeypatch) -> None:
    """La fila puede ser de ayer: la ventana declarada es la del día en que se pide."""

    class _Manana(date):
        @classmethod
        def today(cls) -> date:
            return date(2099, 1, 2)

    _precalcular()
    monkeypatch.setattr(mercado, "date", _Manana)

    _items, scope = mercado.hhi_por_segmento(segment_by="cpv", min_contratos=5)
    assert scope.window_to == "2099-01-02"


@pytest.mark.parametrize(
    "pedir",
    [
        lambda: get_competitors(CompetitorFilters(limit=100, ccaa="Galicia")),
        lambda: get_competitors(CompetitorFilters(limit=1)),
        lambda: get_competitors(CompetitorFilters(limit=100), incluir_graficos=False),
        lambda: mercado.hhi_por_segmento(segment_by="cpv", min_contratos=6)[0],
        lambda: mercado.metric_scope(ccaa="Galicia").denominator_records,
        lambda: bajas_agregadas(group_by="cpv", ccaa="Galicia"),
        lambda: bajas_agregadas(group_by="cpv", cpv_prefix="48"),
        lambda: bajas_agregadas(group_by="cpv", min_contratos=1),
        lambda: bajas_agregadas(group_by="cpv", importe_min=0.0),
        lambda: bajas_agregadas(group_by="cpv", fecha_desde=date(2026, 6, 1)),
        lambda: bajas_agregadas(group_by="cpv", solo_base_declarada=True),
        lambda: bajas_agregadas(group_by="cpv", limit=101),
    ],
)
def test_con_filtros_se_calcula(corpus, monkeypatch, pedir) -> None:
    en_vivo = pedir()
    _precalcular()
    assert pedir() == en_vivo

    _prohibir_calculo(monkeypatch)
    with pytest.raises(AssertionError, match="se recalculó"):
        pedir()


@pytest.mark.parametrize("juntas", [False, True])
def test_la_posicion_del_perfil_sale_de_los_importes_guardados(corpus, monkeypatch, juntas) -> None:
    """Una identidad o varias del mismo competidor: mismo puesto y cuota que en vivo."""
    with corpus.connect() as c:
        ids = [
            int(f[0]) for f in c.execute("SELECT empresa_id FROM empresas ORDER BY 1").fetchall()
        ]
    assert len(ids) == 2

    def perfil() -> dict[str, object]:
        return mercado.perfil_empresa(ids[0], empresa_ids=ids if juntas else None)

    en_vivo = perfil()
    assert en_vivo["posicion_mercado"]["empresas"] == (1 if juntas else 2)
    _precalcular()
    servidas = []
    de_lo_guardado = mercado._posicion
    monkeypatch.setattr(
        mercado, "_posicion", lambda *a: servidas.append(de_lo_guardado(*a)) or servidas[-1]
    )
    assert perfil() == en_vivo
    assert [s is not None for s in servidas] == [True], "la posición se volvió a consultar"

    # Con un filtro de mercado la posición es otra y se consulta.
    monkeypatch.setattr(mercado, "_posicion", lambda *_a: pytest.fail("posición sin filtrar"))
    filtrada = mercado.perfil_empresa(ids[0], ccaas=["Galicia"])["posicion_mercado"]
    assert filtrada != en_vivo["posicion_mercado"]


def test_una_empresa_posterior_a_la_ingesta_tiene_posicion(corpus) -> None:
    """Nace al resolver una revisión: no está en lo guardado, y no es que no tenga contratos."""
    _precalcular()
    with corpus.connect() as c:
        nueva = c.execute(
            "INSERT INTO empresas (nombre_canonico, created_at, updated_at) "
            "VALUES ('Gamma SL', '2026-01-01', '2026-01-01') RETURNING empresa_id"
        ).fetchone()[0]
        c.execute(
            "UPDATE adjudicaciones SET empresa_id = %s WHERE licitacion_id = 'CP-1'", (nueva,)
        )

    posicion = mercado.perfil_empresa(int(nueva))["posicion_mercado"]

    assert (posicion["rank"], posicion["empresas"]) == (3, 3)


def test_posicion_con_empate_y_empresa_ausente() -> None:
    importes = {1: 10.0, 2: 30.0, 3: 10.0, 4: 50.0}
    filas = mercado._posicion([1], importes)
    assert filas is not None
    assert (filas[0]["rank"], filas[0]["empresas"], filas[0]["cuota_pct"]) == (3, 4, 10.0)
    assert mercado._posicion([1, 9], importes) is None
