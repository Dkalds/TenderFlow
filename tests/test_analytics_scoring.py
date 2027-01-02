"""Los dos modos de ``services.analytics.scoring.get_scoring``, sin BD.

- top-N: ranking por score, truncado a ``limit``.
- por ``ids``: puntúa exactamente las filas visibles, con la misma normalización
  global P10/P90 (ADR-014).

La fórmula se prueba en ``test_scoring_formula.py``; ``test_scoring_preview.py``
reutiliza los dobles de aquí.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

import services.analytics.scoring as sc_mod
from config import settings
from services.analytics._scoring_core import _effective_weights
from services.analytics.scoring import ScoringFilters, score_dataframe
from services.analytics.scoring_signals import CompetenciaStats, ImportePercentiles, MargenStats

_COLUMNAS = (
    "id_externo",
    "titulo",
    "descripcion",
    "organo_contratacion",
    "importe",
    "cpv",
    "fecha_limite",
    "estado",
    "ccaa",
    "tecnologia",
    "fecha_publicacion",
    "procedimiento",
)


@contextmanager
def _repo_data(rows: list[dict]):
    """Las lecturas de ``get_scoring`` servidas desde ``rows``, con sus P10/P90."""
    filas = [{k: r.get(k) for k in _COLUMNAS} for r in rows]
    importes = pd.Series([r["importe"] for r in filas], dtype=float).dropna()
    p10, p90 = (float(importes.quantile(q)) if len(importes) else 0.0 for q in (0.10, 0.90))

    def _por_ids(ids: list[str]) -> list[dict]:
        return [f for f in filas if f["id_externo"] in ids]

    with (
        patch.object(sc_mod._repo, "scoring_candidates", return_value=filas),
        patch.object(sc_mod._repo, "licitaciones_by_ids", side_effect=_por_ids),
        patch.object(
            sc_mod,
            "load_importe_percentiles",
            return_value=ImportePercentiles(p10=p10, p90=p90, fuente="universo_vivo"),
        ),
        # Sin estos dos irían a Postgres y la salud saldría degradada.
        patch.object(sc_mod._repo, "tech_signal_by_ids", return_value={}),
        patch("db.repositories.tasas_anulacion.tasas_por_organos", return_value={}),
    ):
        yield


def _patch_signals(comp: CompetenciaStats | None = None, marg: MargenStats | None = None):
    """Los loaders de señales, vacíos salvo que se diga otra cosa."""
    return (
        patch.object(sc_mod, "load_competencia_stats", return_value=comp or CompetenciaStats()),
        patch.object(sc_mod, "load_margen_stats", return_value=marg or MargenStats()),
    )


@contextmanager
def _patch_dismissals(ids: list[str]):
    with patch("db.radar_dismissals.list_ids", return_value=ids):
        yield


def _rows(n: int = 30) -> list[dict]:
    return [
        {
            "id_externo": f"L{i:03d}",
            "titulo": (
                "Contrato de consultoría y soporte técnico"
                if i % 2
                else "Servicio generico de limpieza"
            ),
            "organo_contratacion": f"Organo {i % 3}",
            "importe": float(10_000 * (i + 1)),
            "estado": "PUB",
            "ccaa": "Madrid",
            "tecnologia": "SAP",
            "cpv": "72000000",
            "fecha_publicacion": "2026-03-01T00:00:00+00:00",
            "fecha_limite": "2026-04-15T00:00:00+00:00",
        }
        for i in range(n)
    ]


def _fila(id_externo: str, **campos) -> dict:
    """Licitación mínima, sin plazo."""
    base = {"titulo": "Servicio TI", "importe": 100_000.0, "cpv": "72000000"}
    return {"id_externo": id_externo, **base, **campos}


def _puntuar(rows, *, comp=None, marg=None, organization_id=None, user_id=None, **filtros):
    comp_patch, marg_patch = _patch_signals(comp, marg)
    with _repo_data(rows), comp_patch, marg_patch:
        return sc_mod.get_scoring(
            ScoringFilters(**filtros), organization_id=organization_id, user_id=user_id
        )


def test_top_n_ordena_trunca_y_cuenta_antes_de_truncar():
    res = _puntuar(_rows(30), limit=5)

    scores = [o.score for o in res.opportunities]
    assert len(scores) == 5
    assert scores == sorted(scores, reverse=True)
    assert res.total_scored == 30


def test_total_scored_descuenta_las_filtradas_por_min_score():
    todas = _puntuar(_rows(30), limit=500).opportunities
    umbral = sorted((o.score for o in todas), reverse=True)[9]

    res = _puntuar(_rows(30), min_score=umbral, limit=3)

    assert len(res.opportunities) == 3
    assert 0 < res.total_scored < 30
    assert res.total_scored == sum(1 for o in todas if o.score >= umbral)


def test_por_ids_puntua_exactamente_esas_filas_con_la_normalizacion_global():
    """Ni ``min_score`` ni ``limit`` recortan la página que se está viendo."""
    pedidas = ["L005", "L020", "L029", "L002"]
    globales = {o.id_externo: o.score for o in _puntuar(_rows(30), limit=500).opportunities}

    res = _puntuar(_rows(30), ids=pedidas, min_score=99, limit=1)

    assert len(res.opportunities) == 4
    assert {o.id_externo: o.score for o in res.opportunities} == {i: globales[i] for i in pedidas}


def test_por_ids_puntua_tambien_las_vencidas():
    vencida = _fila("L000", fecha_limite="2020-01-01T00:00:00+00:00")
    res = _puntuar([vencida], ids=["L000"])
    assert [o.id_externo for o in res.opportunities] == ["L000"]


def test_el_score_no_depende_del_formato_de_fecha_de_las_demas_filas():
    """La fecha límite se guarda con hora o solo con el día, según la fuente."""
    solo_dia = _fila("DIA", fecha_limite="2027-01-20")
    con_hora = _fila("HORA", fecha_limite="2027-01-29T22:59:00+00:00")

    [sola] = _puntuar([con_hora], ids=["HORA"]).opportunities
    juntas = _puntuar([solo_dia, con_hora], ids=["DIA", "HORA"]).opportunities

    assert {o.id_externo: o.score for o in juntas}["HORA"] == sola.score
    assert not [o.id_externo for o in juntas if "sin_plazo" in o.risk_flags]


@pytest.mark.parametrize("filas", [_rows(10), []], ids=["id_desconocido", "dataset_vacio"])
def test_por_ids_sin_coincidencias(filas):
    res = _puntuar(filas, ids=["NOPE"])
    assert res.opportunities == []
    assert res.total_scored == 0


def test_top_n_pide_al_repo_universo_vivo_y_filtrado():
    """El recorte viaja en la consulta: en pandas habría que traer la tabla entera."""
    comp, marg = _patch_signals()
    with _repo_data(_rows(3)), comp, marg:
        sc_mod.get_scoring(ScoringFilters(limit=5, tecnologia="SAP"))
        kwargs = sc_mod._repo.scoring_candidates.call_args.kwargs

    assert kwargs["filters"].tecnologia == "SAP"
    # El corte de plazo es una fecha ISO concreta, no `None` ni `now()` en SQL.
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", kwargs["hoy_iso"])


@pytest.mark.parametrize(
    ("dimension", "senales"),
    [
        ("competencia", {"comp": CompetenciaStats(media_por_cpv4={"7200": 2.0, "3300": 9.0})}),
        ("margen", {"marg": MargenStats(p50_por_licitacion={"MEJOR": 0.05, "PEOR": 0.35})}),
    ],
    ids=["menos_ofertas", "menos_baja"],
)
def test_menos_competencia_y_menos_baja_puntuan_mas(dimension, senales):
    res = _puntuar([_fila("MEJOR"), _fila("PEOR", cpv="33000000")], **senales)

    puntos = {o.id_externo: o.desglose[dimension] for o in res.opportunities}
    assert puntos["MEJOR"] > puntos["PEOR"]


@pytest.mark.parametrize(
    ("dimension", "flag", "senales"),
    [
        (
            "competencia",
            "sin_historico_competencia",
            {"comp": CompetenciaStats(media_por_cpv4={"3300": 9.0}, media_global=3.0)},
        ),
        ("margen", "sin_prediccion", {"marg": MargenStats(baja_media_por_cpv4={"7200": 0.10})}),
    ],
    ids=["media_global", "media_del_cpv4"],
)
def test_sin_dato_propio_se_usa_el_del_grupo(dimension, flag, senales):
    (opp,) = _puntuar([_fila("L1")], **senales).opportunities
    assert opp.desglose[dimension] > 0
    assert flag not in opp.risk_flags


def test_de_un_negociado_sin_publicidad_no_se_espera_competencia():
    """La ficha no da estimación: el Score no puede decir «2 ofertas de media en este CPV»."""
    stats = CompetenciaStats(media_por_cpv4={"7200": 2.0}, media_global=3.0)
    filas = [_fila("ABIERTO", procedimiento="1"), _fila("NEGOCIADO", procedimiento="3")]
    res = _puntuar(filas, comp=stats)
    con_flag = {
        o.id_externo for o in res.opportunities if "sin_historico_competencia" in o.risk_flags
    }
    assert con_flag == {"NEGOCIADO"}


def test_sin_ningun_dato_la_senal_es_neutral_y_deja_su_flag():
    (opp,) = _puntuar([_fila("L1")]).opportunities

    pesos = _effective_weights(
        dict(settings.SCORING_WEIGHTS), list(settings.SCORING_AFINIDAD_KEYWORDS)
    )
    assert opp.desglose["competencia"] == pytest.approx(pesos["competencia"] * 0.5, abs=0.1)
    assert opp.desglose["margen"] == pytest.approx(pesos["margen"] * 0.5, abs=0.1)
    assert {"sin_historico_competencia", "sin_prediccion"} <= set(opp.risk_flags)


def test_afinidad_puntua_mas_a_la_fila_con_las_keywords(monkeypatch):
    monkeypatch.setattr("config.settings.SCORING_AFINIDAD_KEYWORDS", ["consultoría", "soporte"])
    res = _puntuar(
        [
            _fila("AFIN", titulo="Contrato de consultoría y soporte"),
            _fila("OTRA", titulo="Limpieza de oficinas"),
        ]
    )
    puntos = {o.id_externo: o.desglose["afinidad"] for o in res.opportunities}
    assert puntos["AFIN"] > puntos["OTRA"]


def test_afinidad_sin_keywords_no_sale_en_el_desglose(monkeypatch):
    monkeypatch.setattr("config.settings.SCORING_AFINIDAD_KEYWORDS", [])
    (opp,) = _puntuar([_fila("L1")]).opportunities
    assert "afinidad" not in opp.desglose


def test_unos_pesos_sin_afinidad_no_se_redistribuyen():
    pesos = {"importe": 40, "plazo": 30, "competencia": 30}
    assert _effective_weights(pesos, []) == pesos


def test_riesgo_acumula_importe_titulo_y_plazo_ausentes():
    (opp,) = _puntuar([_fila("L1", titulo="", importe=None)]).opportunities
    assert opp.desglose["riesgo"] == pytest.approx(-10.0, abs=0.01)
    assert {"sin_importe", "sin_titulo", "sin_plazo"} <= set(opp.risk_flags)


def _score_dataframe(base: list[dict], target: list[dict]) -> pd.DataFrame:
    comp, marg = _patch_signals()
    with comp, marg:
        return score_dataframe(pd.DataFrame(base), pd.DataFrame(target))


def test_score_dataframe_target_vacio_devuelve_columnas_vacias():
    out = _score_dataframe(_rows(5), [])
    assert list(out.columns) == ["id_externo", "score", "band"]
    assert out.empty


def test_score_dataframe_coincide_con_get_scoring():
    # Sin `fecha_limite`: solo `get_scoring` parsea las fechas.
    filas = [{k: v for k, v in r.items() if k != "fecha_limite"} for r in _rows(10)]

    out = _score_dataframe(filas, filas)

    assert dict(zip(out["id_externo"], out["score"], strict=True)) == {
        o.id_externo: o.score for o in _puntuar(filas, limit=500).opportunities
    }
    assert out["band"].isin(["Caliente", "Atractiva", "Tibia", "Descarte"]).all()


def test_score_dataframe_toma_los_percentiles_de_la_base_y_no_del_target():
    base = _rows(30)
    target = base[:1]
    # Con una sola fila de base, P10 == P90 y el importe queda neutral.
    con_base = _score_dataframe(base, target)["score"].iloc[0]
    assert con_base != _score_dataframe(target, target)["score"].iloc[0]


def test_un_importe_cero_puntua_y_se_ensena_como_no_informado():
    """Ni la fila sale con «0 €» ni mueve los percentiles de las demás."""
    filas = _rows(10)
    ceros = [{**filas[0], "id_externo": f"CERO-{i}", "importe": 0.0} for i in range(10)]
    acompanadas = _score_dataframe(filas + ceros, filas)
    assert acompanadas["score"].tolist() == _score_dataframe(filas, filas)["score"].tolist()

    (opp,) = _puntuar(ceros[:1]).opportunities
    assert opp.importe is None
    assert "sin_importe" in opp.risk_flags


_COMP_OK = CompetenciaStats(media_global=4.0, status="ok")
_MARG_OK = MargenStats(baja_media_global=0.2, status="ok")


def test_signals_dice_que_senal_fallo():
    signals = _puntuar(_rows(10), comp=_COMP_OK, marg=MargenStats(status="error")).signals
    assert signals is not None
    assert signals.competencia == "ok"
    assert signals.margen == "error"


def test_signals_con_todas_las_senales_sanas():
    signals = _puntuar(_rows(10), comp=_COMP_OK, marg=_MARG_OK).signals
    assert signals is not None
    assert signals.competencia == "ok"
    assert signals.margen == "ok"
    assert signals.senal_tecnica == "ok"
    assert signals.perfil == "ok"
    assert signals.anulacion_organo != "error"
    assert signals.percentiles_fuente == "universo_vivo"


def test_el_perfil_se_lee_por_organizacion_y_usuario():
    with patch("db.repositories.user_profiles.get_user_profile", return_value=None) as leer:
        _puntuar(_rows(10), organization_id=7, user_id=11)
    leer.assert_called_once_with(7, user_id=11)


def test_un_perfil_ilegible_se_ve_en_la_salud_de_las_senales():
    with patch(
        "db.repositories.user_profiles.get_user_profile",
        side_effect=RuntimeError("profile unavailable"),
    ):
        signals = _puntuar(_rows(10), organization_id=7, user_id=11).signals
    assert signals is not None
    assert signals.perfil == "error"


def test_las_descartadas_salen_del_ranking_y_el_corte_se_rellena():
    completo = _puntuar(_rows(30), limit=5)
    descartadas = {o.id_externo for o in completo.opportunities[:3]}

    with _patch_dismissals(sorted(descartadas)):
        res = _puntuar(_rows(30), limit=5, exclude_dismissed=True, user_id=1)

    devueltas = {o.id_externo for o in res.opportunities}
    assert len(devueltas) == 5
    assert not devueltas & descartadas
    assert res.total_scored == 27


def test_si_falla_la_lectura_de_descartes_se_puntua_el_universo_entero():
    """Un ranking con filas de más es mejor que ninguno."""
    with patch("db.radar_dismissals.list_ids", side_effect=RuntimeError("boom")) as leer:
        res = _puntuar(_rows(10), limit=50, exclude_dismissed=True, user_id=1)

    leer.assert_called_once()
    assert res.total_scored == len(res.opportunities) == 10


def test_con_todo_descartado_el_ranking_sale_vacio():
    filas = _rows(10)
    with _patch_dismissals([f["id_externo"] for f in filas]):
        res = _puntuar(filas, limit=50, exclude_dismissed=True, user_id=1)

    assert (res.opportunities, res.total_scored) == ([], 0)


@pytest.mark.parametrize(
    "peticion",
    [
        pytest.param(
            {"ids": ["L001"], "exclude_dismissed": True, "user_id": 1}, id="por_ids_manda_la_pagina"
        ),
        pytest.param({"exclude_dismissed": True}, id="sin_usuario_no_hay_descartes"),
        pytest.param({"user_id": 1}, id="es_opt_in"),
    ],
)
def test_una_descartada_sigue_saliendo(peticion):
    with _patch_dismissals(["L001"]):
        res = _puntuar(_rows(10), limit=50, **peticion)
    assert "L001" in {o.id_externo for o in res.opportunities}


# ── Lo que ya tiene oportunidad en la organización ──────────────────────────


@contextmanager
def _patch_oportunidades(oportunidades: dict[str, tuple[int, str]]):
    """La organización tiene estas oportunidades: ``{licitacion_id: (id, fase)}``."""
    filas = {
        lic: {"licitacion_id": lic, "id": id_, "status": fase}
        for lic, (id_, fase) in oportunidades.items()
    }
    with (
        patch(
            "db.repositories.pursuits.PursuitRepository.licitacion_ids",
            return_value=set(oportunidades),
        ),
        patch.object(sc_mod._repo, "oportunidad_por_ids", return_value=filas) as por_ids,
    ):
        yield por_ids


def test_lo_que_ya_tiene_oportunidad_sale_antes_del_corte():
    completo = _puntuar(_rows(30), limit=5)
    abiertas = {o.id_externo: (i, "lost") for i, o in enumerate(completo.opportunities[:3])}

    with _patch_oportunidades(abiertas):
        res = _puntuar(_rows(30), limit=5, exclude_con_oportunidad=True, organization_id=7)

    devueltas = {o.id_externo for o in res.opportunities}
    assert len(devueltas) == 5
    assert not devueltas & set(abiertas)
    assert res.total_scored == 27


@pytest.mark.parametrize(
    "peticion",
    [
        pytest.param({"organization_id": 7}, id="es_opt_in"),
        pytest.param({"exclude_con_oportunidad": True}, id="sin_organizacion"),
        pytest.param(
            {"exclude_con_oportunidad": True, "organization_id": 7, "ids": ["L001"]},
            id="por_ids_manda_la_pagina",
        ),
    ],
)
def test_lo_que_ya_tiene_oportunidad_sigue_saliendo(peticion):
    with _patch_oportunidades({"L001": (41, "preparing")}):
        res = _puntuar(_rows(10), limit=50, **peticion)
    assert "L001" in {o.id_externo for o in res.opportunities}


def test_cada_fila_devuelta_dice_su_oportunidad_con_una_sola_consulta():
    with _patch_oportunidades({"L001": (41, "preparing")}) as por_ids:
        res = _puntuar(_rows(10), limit=50, organization_id=7)

    por_ids.assert_called_once()
    assert {
        o.id_externo: (o.pursuit_id, o.pursuit_status)
        for o in res.opportunities
        if o.pursuit_id is not None or o.pursuit_status is not None
    } == {"L001": (41, "preparing")}


def test_si_falla_la_lectura_de_oportunidades_el_ranking_sale_entero():
    with (
        patch(
            "db.repositories.pursuits.PursuitRepository.licitacion_ids",
            side_effect=RuntimeError("boom"),
        ),
        patch.object(sc_mod._repo, "oportunidad_por_ids", side_effect=RuntimeError("boom")),
    ):
        res = _puntuar(_rows(10), limit=50, exclude_con_oportunidad=True, organization_id=7)

    assert res.total_scored == len(res.opportunities) == 10
    assert all(o.pursuit_id is None for o in res.opportunities)


def test_cada_fila_cita_de_donde_salio_su_baja():
    """Con el modelo activo, una fila sin predicción no la atribuye al modelo."""
    marg = MargenStats(
        baja_media_por_cpv4={"7200": 0.2, "4800": 0.2},
        baja_media_global=0.05,
        status="ok",
        n_modelo=1,
    )
    filas = [_fila("MODELO"), _fila("CPV", cpv="48000000"), _fila("GLOBAL", cpv="33000000")]

    with patch(
        "services.analytics.scoring_signals._repo_predicciones.baja_p50_por_ids",
        return_value={"MODELO": 0.1},
    ):
        res = _puntuar(filas, marg=marg)

    frases = {
        o.id_externo: next(f for f in o.explicacion if f.startswith("Baja "))
        for o in res.opportunities
    }
    # «Esperada» solo la que se estimó para esa licitación: lo demás es la media de otras.
    assert frases == {
        "MODELO": "Baja esperada del 10 % según el modelo de baja.",
        "CPV": "Baja media del 20 % según el histórico del CPV.",
        "GLOBAL": "Baja media del 5 % según el histórico.",
    }
    assert res.signals is not None
    assert res.signals.margen_origen == "modelo"


def test_ningun_modulo_que_puntue_usa_keywords_de_vendor():
    """Un ranking que premia decir «sap» en el título deja de ser genérico.

    Se audita el módulo que asigne ``score``/``banda``: los descriptivos, como el
    desglose por módulo SAP de ``tecnologias.py``, sí pueden nombrar marcas.
    """
    vendor = re.compile(r"""["'](sap|erp|s/?4hana|hana|abap|fiori)["']""", re.IGNORECASE)
    puntua = re.compile(r"^\s*(score|banda|band)\s*[:=]", re.MULTILINE)

    ofensores = [
        f"{ruta.name}: {linea.strip()}"
        for ruta in sorted(Path(sc_mod.__file__).parent.glob("*.py"))
        if puntua.search(fuente := ruta.read_text(encoding="utf-8"))
        for linea in fuente.splitlines()
        if vendor.search(linea) and not linea.strip().startswith("#")
    ]
    assert ofensores == []
