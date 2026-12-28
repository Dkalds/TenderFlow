"""CLI de ``scheduler.jobs.ml_predicciones``, que orquesta ``ml-scoring.yml``.

El código de salida de cada subcomando está en ``test_unit_workflow_entrypoints.py``.
Aquí va el resto del contrato con el workflow: el guard de una corrida al día, los
outputs que consume el verify, el resumen del job y el cableado de ``run_scoring``.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from scheduler.jobs import build_default_registry
from scheduler.jobs import ml_predicciones as ml_job

_REPO = "db.repositories.predicciones.PrediccionesRepository"
_COMPUTED_AT = "2026-09-25T08:14:03.123456+00:00"
_VACIO = {"filas": 0, "ultimo_computed_at": None}


@pytest.fixture(autouse=True)
def _sin_entorno_actions(monkeypatch):
    """La suite corre dentro de GitHub Actions, donde estas variables existen."""
    for nombre in (
        "GITHUB_OUTPUT",
        "GITHUB_STEP_SUMMARY",
        "ML_VERIFY_COMPUTED_AT",
        "ML_VERIFY_FILAS",
        "ML_SCORING_FORZAR",
    ):
        monkeypatch.delenv(nombre, raising=False)


@pytest.fixture
def outputs(tmp_path, monkeypatch):
    """``$GITHUB_OUTPUT`` en un fichero; devuelve lo que el step ha publicado."""
    ruta = tmp_path / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(ruta))
    return lambda: dict(
        linea.split("=", 1) for linea in ruta.read_text(encoding="utf-8").splitlines()
    )


# debe_correr: una corrida por día UTC

_HOY = datetime(2026, 9, 25, 10, 0, tzinfo=UTC)
_MADRID = timezone(timedelta(hours=2))
_YA = (False, "ya_puntuado_hoy")
_PRIMERA = (True, "primera_del_dia")
_ILEGIBLE = (True, "ultimo_scoring_ilegible")


@pytest.mark.parametrize(
    ("ultimo", "ahora", "esperado"),
    [
        (None, _HOY, (True, "sin_scoring_previo")),
        ("", _HOY, (True, "sin_scoring_previo")),
        ("2026-09-25T08:00:00+00:00", _HOY, _YA),
        ("2026-09-25T00:00:00.000001+00:00", _HOY, _YA),
        (datetime(2026, 9, 25, 9, 59, tzinfo=UTC), _HOY, _YA),
        ("2026-09-24T23:59:59.999999+00:00", _HOY, _PRIMERA),
        ("2026-09-20T12:00:00Z", _HOY, _PRIMERA),
        (datetime(2026, 9, 24, 8, 0, tzinfo=UTC), _HOY, _PRIMERA),
        # Decide el día UTC, no las horas: 20 min después corre; 23 h 50 min después, no.
        ("2026-09-24T23:50:00+00:00", datetime(2026, 9, 25, 0, 10, tzinfo=UTC), _PRIMERA),
        ("2026-09-25T00:05:00+00:00", datetime(2026, 9, 25, 23, 55, tzinfo=UTC), _YA),
        # Los dos lados se llevan a UTC: las 01:30 del 25 en Madrid son las 23:30 del 24.
        ("2026-09-25T01:30:00+02:00", _HOY, _PRIMERA),
        ("2026-09-25T08:00:00Z", datetime(2026, 9, 26, 1, 0, tzinfo=_MADRID), _YA),
        # Sin zona es UTC (lo que escribe `now_utc_iso`), no la hora local del runner.
        ("2026-09-25T00:30:00", _HOY, _YA),
        (datetime(2026, 9, 24, 23, 30), _HOY, _PRIMERA),
        ("2026-09-25T00:30:00Z", datetime(2026, 9, 25, 23, 0), _YA),
        # Ante la duda corre: saltarse el día en silencio es peor que puntuar dos veces.
        ("no-es-una-fecha", _HOY, _ILEGIBLE),
        ("2026-13-45", _HOY, _ILEGIBLE),
        (20260925, _HOY, _ILEGIBLE),
        (3.5, _HOY, _ILEGIBLE),
        # Una sola fila futura fijaría el MAX y el guard saltaría todos los días.
        ("2099-01-01T00:00:00Z", _HOY, (True, "ultimo_scoring_futuro")),
    ],
)
def test_debe_correr(ultimo, ahora, esperado):
    assert ml_job.debe_correr(ultimo, ahora, forzar=False) == esperado


def test_debe_correr_forzado_aunque_ya_se_puntuara_hoy():
    assert ml_job.debe_correr("2026-09-25T08:00:00+00:00", _HOY, forzar=True) == (True, "forzado")


# debe-correr: el step de guard


def test_guard_cli_publica_lo_que_decide_debe_correr(outputs):
    estado = {"filas": 10, "ultimo_computed_at": _COMPUTED_AT}
    with (
        patch(f"{_REPO}.estado", return_value=estado),
        patch.object(ml_job, "debe_correr", return_value=_YA) as decidir,
    ):
        assert ml_job.debe_correr_cli() == 0

    assert outputs() == {"correr": "false", "motivo": "ya_puntuado_hoy"}
    ultimo, ahora = decidir.call_args.args
    assert ultimo == _COMPUTED_AT
    assert ahora.tzinfo is not None
    assert decidir.call_args.kwargs == {"forzar": False}


@pytest.mark.parametrize(
    ("estado", "motivo"),
    [
        ({"return_value": _VACIO}, "sin_scoring_previo"),
        # Fail-open: los steps reales enseñarán el error en vez de saltarse el día.
        ({"side_effect": RuntimeError("connection refused")}, "lectura_fallida"),
    ],
)
def test_guard_cli_corre_sin_scoring_previo_o_sin_bd(outputs, estado, motivo):
    with patch(f"{_REPO}.estado", **estado):
        assert ml_job.debe_correr_cli() == 0
    assert outputs() == {"correr": "true", "motivo": motivo}


@pytest.mark.parametrize("valor", ["true", "TRUE", " True "])
def test_guard_cli_forzado_no_consulta_la_bd(outputs, monkeypatch, valor):
    monkeypatch.setenv("ML_SCORING_FORZAR", valor)
    with patch(f"{_REPO}.estado") as estado:
        assert ml_job.debe_correr_cli() == 0
    estado.assert_not_called()
    assert outputs() == {"correr": "true", "motivo": "forzado"}


@pytest.mark.parametrize("valor", ["false", "", "1", "yes"])
def test_guard_cli_solo_el_literal_true_fuerza(monkeypatch, valor):
    """Sin ``GITHUB_OUTPUT``, además, no intenta escribir nada."""
    monkeypatch.setenv("ML_SCORING_FORZAR", valor)
    with (
        patch(f"{_REPO}.estado", return_value=_VACIO) as estado,
        patch.object(ml_job, "debe_correr", return_value=(True, "x")) as decidir,
    ):
        assert ml_job.debe_correr_cli() == 0
    estado.assert_called_once()
    assert decidir.call_args.kwargs == {"forzar": False}


def test_guard_cli_en_rojo_si_no_puede_escribir_el_output(tmp_path, monkeypatch):
    """Sin ``correr`` el YAML saltaría todos los steps y el día se perdería en verde."""
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path))  # un directorio: open() falla
    with patch(f"{_REPO}.estado", return_value=_VACIO):
        assert ml_job.debe_correr_cli() == 1


# scoring: outputs para el verify y resumen del job


def _resumen(**baja):
    return {
        "baja": {
            "status": "ok",
            "filas": 4414,
            "serving": "modelo",
            "degradado": None,
            "conformal_offset_baseline": None,
            "computed_at": _COMPUTED_AT,
            **baja,
        },
        "baja_por_lote": {"status": "desactivado"},
        "retencion": {
            "status": "baseline",
            "filas": 3003,
            "serving": "baseline",
            "degradado": None,
        },
        "drift": {"status": "ok", "psi_max": 0.0412, "psi_peor_feature": "plazo_dias"},
        "calibracion": {"status": "ok", "cobertura": 0.79, "n": 406, "mae_p50": 0.0512},
        "purga": {
            "cerradas": {"status": "ok", "borradas": 3, "corte": "2026-06-27"},
            "sin_adjudicar": {"status": "ok", "borradas": 220, "corte": "2025-09-30"},
        },
        "duraciones_s": {
            "baja": 135.2,
            "baja_por_lote": 0.0,
            "retencion": 60.4,
            "drift": 55.1,
            "calibracion": 4.0,
            "purga": 1.3,
            "total": 256.0,
        },
    }


_DEGRADADO = {"serving": "baseline", "degradado": "artefacto_irresoluble"}


def _scoring_cli(resumen):
    with (
        patch.object(ml_job, "run_scoring", return_value=resumen),
        patch("db.database.init_db"),
        patch("observability.alerts.notify"),
    ):
        return ml_job.run_scoring_cli()


@pytest.mark.parametrize(
    ("baja", "computed_at", "filas"),
    [
        (_resumen()["baja"], _COMPUTED_AT, "4414"),
        ({"status": "sin_abiertas", "filas": 0, "granularidad": "expediente"}, "", "0"),
        # Sin corrida verificable nunca un `0`: el verify leería `sin_abiertas` y la daría por buena.
        ({"status": "error", "filas": 0}, "", ""),
        ({"status": "ok", "filas": 12}, "", ""),
        (
            {"status": "ok", "filas": 12, "computed_at": datetime(2026, 9, 25, tzinfo=UTC)},
            "",
            "",
        ),
    ],
    ids=["ok", "sin_abiertas", "error", "sin_computed_at", "computed_at_no_es_texto"],
)
def test_scoring_cli_publica_computed_at_y_filas_para_el_verify(outputs, baja, computed_at, filas):
    codigo = _scoring_cli({**_resumen(), "baja": baja})
    assert codigo == (1 if baja["status"] == "error" else 0)
    assert outputs() == {"baja_computed_at": computed_at, "baja_filas": filas}


def test_scoring_cli_escribe_el_resumen_tambien_en_rojo(tmp_path, monkeypatch):
    resumen_md = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(resumen_md))
    assert _scoring_cli(_resumen(**_DEGRADADO)) == 1
    texto = resumen_md.read_text(encoding="utf-8")
    assert texto.startswith("### ML scoring")
    assert "**degradado: artefacto_irresoluble**" in texto


def test_scoring_cli_sigue_si_no_puede_escribir_outputs_ni_resumen(tmp_path, monkeypatch):
    """Las filas ya están escritas: fallar al publicar no pone en rojo una corrida buena."""
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path))  # directorios: open() falla
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path))
    assert _scoring_cli(_resumen()) == 0


def test_scoring_cli_publica_outputs_aunque_el_resumen_reviente(outputs, tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    with patch.object(ml_job, "resumen_markdown", side_effect=KeyError("psi_max")):
        assert _scoring_cli(_resumen()) == 0
    assert outputs()["baja_filas"] == "4414"


def test_escribir_github_output_una_linea_por_clave(outputs, tmp_path):
    ml_job._escribir_github_output({"motivo": "a\r\nb", "vacio": ""})
    assert (tmp_path / "gh_output").read_text(encoding="utf-8") == "motivo=a b\nvacio=\n"


# run_scoring_programado: el mismo contrato, en un plano de cron (ADR-033)


def _programado(resumen, *, ultimo=None, escritas=4414, estado_falla=False):
    repo = MagicMock()
    repo.estado.return_value = {"ultimo_computed_at": ultimo}
    repo.estado.side_effect = RuntimeError("sin BD") if estado_falla else None
    repo.contar_baja_de_corrida.return_value = escritas
    with (
        patch(_REPO, return_value=repo),
        patch.object(ml_job, "run_scoring", return_value=resumen) as run_scoring,
    ):
        return ml_job.run_scoring_programado(), run_scoring, repo


def test_programado_salta_si_ya_se_puntuo_hoy():
    """El job pide turno cada 4 h y puntúa una vez al día."""
    resultado, run_scoring, _ = _programado(_resumen(), ultimo=datetime.now(UTC).isoformat())
    assert resultado == {"guard": "ya_puntuado_hoy"}
    run_scoring.assert_not_called()


def test_programado_puntua_la_primera_vez_del_dia_y_verifica_la_corrida():
    ayer = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    resultado, run_scoring, repo = _programado(_resumen(), ultimo=ayer)
    run_scoring.assert_called_once()
    assert resultado["guard"] == "primera_del_dia"
    repo.contar_baja_de_corrida.assert_called_once_with(_COMPUTED_AT)


def test_programado_puntua_si_no_puede_leer_la_bd():
    resultado, run_scoring, _ = _programado(_resumen(), estado_falla=True)
    run_scoring.assert_called_once()
    assert resultado["guard"] == "lectura_fallida"


@pytest.mark.parametrize(
    ("baja", "escritas", "error"),
    [
        ({"status": "error"}, 4414, "no completó"),
        (_DEGRADADO, 4414, "degradado a baseline"),
        ({}, 10, "no tiene las filas"),
    ],
    ids=["no_completo", "degradado", "faltan_filas"],
)
def test_programado_falla_sin_mandar_su_propio_correo(baja, escritas, error):
    """El plano ya avisa del fallo una vez (``_run_job``)."""
    with (
        patch("observability.alerts.notify") as notify,
        pytest.raises(RuntimeError, match=error),
    ):
        _programado(_resumen(**baja), escritas=escritas)
    notify.assert_not_called()


def test_programado_sin_abiertas_no_verifica_filas():
    _, _, repo = _programado(_resumen(status="sin_abiertas", computed_at=None, filas=0))
    repo.contar_baja_de_corrida.assert_not_called()


def test_el_registry_puntua_con_el_guard():
    """Los planos de cron llaman a la versión con guard, no a ``run_scoring`` a secas."""
    job = next(j for j in build_default_registry() if j.name == "ml_scoring_baja")
    assert job.fn is ml_job.run_scoring_programado


# resumen_markdown


def _filas_tabla(markdown):
    """Filas de la tabla indexadas por la primera celda."""
    return {
        linea.split("|")[1].strip(): linea
        for linea in markdown.splitlines()
        if linea.startswith("| ")
    }


def test_resumen_markdown_pinta_cada_fase_con_sus_cifras():
    resumen = _resumen(conformal_offset_baseline=0.01234567)
    resumen["retencion"].update(purgadas=440, resueltos_detectados=12)
    resumen["drift"].update(regimen_servido="modelo", alerta="suprimida_regimen")
    resumen["calibracion"]["regimen_servido"] = "baseline"
    resumen["calibracion_retencion"] = {"status": "ok", "n": 120, "pr_auc": 0.31}
    md = ml_job.resumen_markdown(resumen)

    assert md.startswith("### ML scoring\n")
    assert f"`{_COMPUTED_AT}`" in md
    filas = _filas_tabla(md)
    esperadas = {
        "Baja (agregada)": (
            "ok | 4414 filas · serving modelo · offset conformal 0.0123 | 135.2 s |"
        ),
        "Baja por lote": "desactivado | — | 0.0 s |",
        "Drift": (
            "ok | PSI máx 0.0412 (plazo_dias) · régimen modelo · alerta suprimida_regimen | 55.1 s |"
        ),
        "Calibración": (
            "ok | cobertura 0.79 · n 406 · mae_p50 0.0512 · régimen baseline | 4.0 s |"
        ),
        "Calibración de retención": "ok | n 120 · PR-AUC 0.31 | — |",
        "Purgas": "ok | cerradas: 3 borradas · sin adjudicar: 220 borradas | 1.3 s |",
        "**Total**": "| | **256.0 s** |",
    }
    for fase, celdas in esperadas.items():
        assert filas[fase] == f"| {fase} | {celdas}"
    assert "440 purgadas · 12 resueltos detectados" in filas["Retención"]


def test_resumen_markdown_tolera_monitores_sin_cifras():
    """``error``/``sin_datos`` no traen cifras; una fase ausente sale con guion."""
    md = ml_job.resumen_markdown(
        {
            "baja": {"status": "sin_abiertas", "filas": 0},
            "drift": {"status": "error", "error": "boom"},
            "calibracion": {"status": "sin_datos", "n": 12, "regimen_servido": None},
        }
    )
    filas = _filas_tabla(md)
    assert filas["Baja (agregada)"] == "| Baja (agregada) | sin_abiertas | 0 filas | — |"
    assert filas["Drift"] == "| Drift | error | error: boom | — |"
    assert filas["Calibración"] == "| Calibración | sin_datos | n 12 | — |"
    assert filas["Retención"] == "| Retención | — | — | — |"
    assert filas["Purgas"] == "| Purgas | — | — | — |"
    assert "Total" not in md
    assert "Corrida de baja" not in md
    # Cabecera + las doce fases, también en un resumen vacío.
    assert len(filas) == len(_filas_tabla(ml_job.resumen_markdown({}))) == 13


def test_resumen_markdown_marca_la_purga_que_fallo():
    purga = {
        "cerradas": {"status": "error", "borradas": 0, "error": "lock timeout"},
        "sin_adjudicar": {"status": "ok", "borradas": 5},
    }
    assert _filas_tabla(ml_job.resumen_markdown({"purga": purga}))["Purgas"] == (
        "| Purgas | error | cerradas: 0 borradas (error: lock timeout) · "
        "sin adjudicar: 5 borradas | — |"
    )


def test_resumen_markdown_no_rompe_la_tabla_con_errores_largos():
    error = "a | b\nTraceback (most recent call last):\n" + "x" * 500
    md = ml_job.resumen_markdown({"drift": {"status": "error", "error": error}})
    fila = _filas_tabla(md)["Drift"]
    assert "a \\| b Traceback" in fila
    assert fila.endswith("... | — |")
    # Cinco separadores sin escapar: la fila sigue teniendo cuatro columnas.
    assert len(re.findall(r"(?<!\\)\|", fila)) == 5


def test_resumen_markdown_pinta_el_candidato_en_sombra():
    sombra = {
        "status": "warn",
        "version": 6,
        "filas": 900,
        "version_medida": 6,
        "n": 120,
        "mae_p50": 0.1,
        "mae_servido": 0.12,
        "mejora_sobre_servido": 0.1667,
        "motivos": ["cola superior 0.2000 > 0.15"],
    }
    fila = _filas_tabla(ml_job.resumen_markdown({"sombra": sombra}))["Candidato en sombra"]
    for texto in ("v6 puntuada", "n 120", "mejora 0.1667", "cola superior"):
        assert texto in fila


# main: despacho y cierre del pool


def test_main_cierra_el_pool_aunque_el_subcomando_reviente():
    with (
        patch.object(ml_job, "run_scoring_cli", side_effect=RuntimeError("boom")),
        patch("db.database.close_pool") as close_pool,
        pytest.raises(RuntimeError, match="boom"),
    ):
        ml_job.main(["scoring"])
    close_pool.assert_called_once_with()


@pytest.mark.parametrize(
    ("args", "subcomando"),
    [
        ([[]], "run_scoring_cli"),
        ([["scoring"]], "run_scoring_cli"),
        ([["verify"]], "verify_predicciones_cli"),
        ([["retrain"]], "run_retrain_cli"),
        ([["debe-correr"]], "debe_correr_cli"),
        ([], "verify_predicciones_cli"),
    ],
    ids=["por_defecto", "scoring", "verify", "retrain", "debe_correr", "lee_sys_argv"],
)
def test_main_despacha_y_devuelve_el_codigo_del_subcomando(monkeypatch, args, subcomando):
    monkeypatch.setattr("sys.argv", ["ml_predicciones", "verify"])
    with (
        patch.object(ml_job, subcomando, return_value=7) as ejecutar,
        patch("db.database.close_pool") as close_pool,
    ):
        assert ml_job.main(*args) == 7
    ejecutar.assert_called_once_with()
    close_pool.assert_called_once_with()


def test_main_subcomando_desconocido_sale_con_2():
    with patch("db.database.close_pool") as close_pool:
        assert ml_job.main(["puntuar"]) == 2
    close_pool.assert_not_called()


# run_scoring: cableado de las fases

_CORTE_VIVAS = "2025-09-30"
_FILAS = [object(), object()]

#: Fase → (qué sustituye, qué devuelve), en el orden en que tienen que correr.
_FASES = {
    "corte": ("services.ml.features.corte_abiertas_vivas", _CORTE_VIVAS),
    # Antes de puntuar: lo que se active o se retire se sirve en esta pasada.
    "modelos": ("scheduler.jobs.ml_vigilancia.revisar_modelos", {"status": "ok"}),
    "features": ("services.ml.features.features_licitaciones_abiertas", _FILAS),
    "baja": (
        "services.ml.scoring.score_predicciones_baja",
        {"status": "ok", "serving": "modelo", "filas": 2, "computed_at": _COMPUTED_AT},
    ),
    "por_lote": (
        "scheduler.jobs.ml_predicciones._score_baja_por_lote_si_activo",
        {"status": "desactivado"},
    ),
    "retencion": (
        "services.ml.scoring.score_predicciones_retencion",
        {"status": "baseline", "calibracion": {"status": "ok", "n": 120, "pr_auc": 0.31}},
    ),
    "drift": ("services.ml.drift.comprobar_drift_baja", {"status": "ok"}),
    "calibracion": ("services.ml.calibration.comprobar_calibracion_baja", {"status": "ok"}),
    "sombra": ("services.ml.calibration.calibracion_sombra", {"status": "sin_candidato"}),
    "vigilancia": ("services.ml.vigilancia.medir_baja", {"status": "ok", "version": 8, "n": 439}),
    "cerradas": (
        "scheduler.jobs.ml_predicciones.purgar_predicciones_cerradas",
        {"status": "ok", "borradas": 1},
    ),
    "sin_adjudicar": (
        "scheduler.jobs.ml_predicciones.purgar_predicciones_sin_adjudicar",
        {"status": "ok", "borradas": 2},
    ),
    "precalculo": (
        "scheduler.kpi_precompute.run_kpi_precompute",
        {"n_metricas": 40, "elapsed_ms": 900},
    ),
}


@pytest.fixture
def fases(monkeypatch):
    """Sustituye cada fase de ``run_scoring``; ``mock_calls`` del padre da el orden."""
    padre = MagicMock()
    for nombre, (ruta, resultado) in _FASES.items():
        getattr(padre, nombre).return_value = resultado
        monkeypatch.setattr(ruta, getattr(padre, nombre))
    return padre


def test_run_scoring_purga_despues_de_escribir_con_el_corte_del_inicio(fases):
    resumen = ml_job.run_scoring()

    assert [llamada[0] for llamada in fases.mock_calls] == list(_FASES)
    fases.sin_adjudicar.assert_called_once_with(_CORTE_VIVAS)
    assert resumen["purga"] == {
        "cerradas": {"status": "ok", "borradas": 1},
        "sin_adjudicar": {"status": "ok", "borradas": 2},
    }
    filas = _filas_tabla(ml_job.resumen_markdown(resumen))
    assert filas["Precálculo"].startswith("| Precálculo | ok | 40 métricas |")
    assert "n 120 · PR-AUC 0.31" in filas["Calibración de retención"]


def test_run_scoring_construye_las_features_una_vez_y_las_comparte_con_drift(fases):
    ml_job.run_scoring()
    fases.features.assert_called_once_with()
    assert fases.baja.call_args.kwargs["filas"] is _FILAS
    assert fases.drift.call_args.kwargs["scoring"] is _FILAS
    assert fases.drift.call_args.kwargs["regimen"] == "modelo"


def test_run_scoring_sin_abiertas_no_tiene_regimen(fases):
    fases.baja.return_value = {"status": "sin_abiertas", "filas": 0}
    ml_job.run_scoring()
    assert fases.drift.call_args.kwargs["regimen"] is None


def test_un_precalculo_que_falla_no_tumba_el_scoring(fases):
    """Las predicciones ya están escritas: lo que se pierde es refrescar un snapshot."""
    fases.precalculo.side_effect = RuntimeError("tiempo agotado")
    resumen = ml_job.run_scoring()
    assert resumen["baja"]["status"] == "ok"
    assert resumen["precalculo"] == {"status": "error", "error": "tiempo agotado"}


def test_run_scoring_cronometra_cada_fase_con_un_decimal(fases, monkeypatch):
    # El reloj avanza 0,34 s por lectura: cada fase lee dos veces, el total una más.
    lecturas = iter(range(1, 1000))
    monkeypatch.setattr(ml_job, "time", MagicMock(monotonic=lambda: 1000.0 + 0.34 * next(lecturas)))
    fases_esperadas = (
        "modelos",
        "baja",
        "baja_por_lote",
        "retencion",
        "drift",
        "calibracion",
        "sombra",
        "vigilancia",
        "purga",
        "precalculo",
    )
    assert ml_job.run_scoring()["duraciones_s"] == {
        **dict.fromkeys(fases_esperadas, 0.3),
        "total": 7.1,
    }


def test_cronometrar_anota_la_fase_aunque_el_bloque_lance():
    """Si una fase revienta o el job muere por timeout, su duración queda en el log."""
    duraciones: dict[str, float] = {}
    with pytest.raises(RuntimeError), ml_job._cronometrar(duraciones, "retencion"):
        raise RuntimeError("statement timeout")
    assert "retencion" in duraciones


# purgar_predicciones_sin_adjudicar


@pytest.mark.parametrize(
    ("args", "corte"), [([_CORTE_VIVAS], _CORTE_VIVAS), ([], "2025-09-29")], ids=["dado", "propio"]
)
def test_purga_sin_adjudicar_usa_el_corte_recibido_o_el_de_la_poblacion(args, corte):
    with (
        patch("services.ml.features.corte_abiertas_vivas", return_value="2025-09-29"),
        patch(f"{_REPO}.purgar_sin_adjudicar", return_value=7) as purgar,
    ):
        resultado = ml_job.purgar_predicciones_sin_adjudicar(*args)
    assert resultado == {"status": "ok", "borradas": 7, "corte": corte}
    purgar.assert_called_once_with(antes_de=corte)


def test_purga_sin_adjudicar_es_fail_open():
    """No haber borrado filas muertas nunca es peor que no publicar las nuevas."""
    with patch(f"{_REPO}.purgar_sin_adjudicar", side_effect=RuntimeError("lock timeout")):
        resultado = ml_job.purgar_predicciones_sin_adjudicar(_CORTE_VIVAS)
    assert resultado["status"] == "error"
    assert resultado["borradas"] == 0
    assert "lock timeout" in resultado["error"]
