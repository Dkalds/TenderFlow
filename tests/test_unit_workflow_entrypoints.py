"""El contrato de los entrypoints CLI con los workflows que los llaman.

Vivían como ``python -c`` dentro del YAML. Lo que cuenta es **el código de salida**,
lo único que GitHub Actions mira para decidir si el step falla, y los outputs.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest

from db.repositories.predicciones import PrediccionesRepository
from scheduler.jobs import documentos_embeddings as docs_job
from scheduler.jobs import ml_predicciones as ml_job
from scheduler.jobs import ml_training_run as training_job


@pytest.fixture(autouse=True)
def _sin_entorno_actions(monkeypatch):
    """La suite corre dentro de GitHub Actions: sin esto escribiría en el step de CI."""
    for nombre in (
        "GITHUB_OUTPUT",
        "GITHUB_STEP_SUMMARY",
        "ML_VERIFY_COMPUTED_AT",
        "ML_VERIFY_FILAS",
        "ML_SCORING_FORZAR",
    ):
        monkeypatch.delenv(nombre, raising=False)


@pytest.fixture
def github_output(tmp_path, monkeypatch):
    """``$GITHUB_OUTPUT`` en un fichero; devuelve lo que el step ha publicado."""
    ruta = tmp_path / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(ruta))
    return lambda: dict(
        linea.split("=", 1) for linea in ruta.read_text(encoding="utf-8").splitlines()
    )


# ── ml_predicciones: scoring ─────────────────────────────────────────────────

_BASELINE = {"status": "ok", "serving": "baseline"}


@pytest.mark.parametrize(
    ("baja", "retencion", "codigo", "aviso"),
    [
        ({"status": "ok"}, {}, 0, None),
        # No es un fallo: no hay licitaciones que puntuar.
        ({"status": "sin_abiertas"}, {}, 0, None),
        # Baseline SIN versión activa es el contrato del RFC, no una avería.
        (
            {**_BASELINE, "model_version": None, "degradado": None},
            {"status": "baseline", "degradado": None},
            0,
            None,
        ),
        ({"status": "error"}, {}, 1, None),
        ({"status": "modelo_ausente"}, {}, 1, None),
        ({"status": None}, {}, 1, None),
        # Modelo activo que no llega a servirse: dejaba el batch en verde sirviendo
        # baseline durante semanas, porque las filas se escribían.
        *(
            ({**_BASELINE, "degradado": motivo}, {}, 1, {"baja": motivo})
            for motivo in (
                "artefacto_irresoluble",
                "artefacto_incompatible",
                "feature_schema_mismatch",
            )
        ),
        (
            {"status": "ok", "degradado": None},
            {"status": "baseline", "degradado": "artefacto_irresoluble"},
            1,
            {"retencion": "artefacto_irresoluble"},
        ),
    ],
    ids=str,
)
def test_scoring_cli(baja, retencion, codigo, aviso):
    resumen = {"baja": baja, "retencion": retencion, "drift": {}, "calibracion": {}}
    with (
        patch.object(ml_job, "run_scoring", return_value=resumen),
        patch("db.database.init_db"),
        patch("observability.alerts.notify") as notify,
    ):
        assert ml_job.run_scoring_cli() == codigo
    assert [llamada.kwargs for llamada in notify.call_args_list] == ([aviso] if aviso else [])


# ── ml_predicciones: verify ──────────────────────────────────────────────────

_COMPUTED_AT = "2026-09-24T10:03:12.345678+00:00"


def _hace(horas: float) -> datetime:
    return datetime.now(UTC) - timedelta(hours=horas)


def _verify(*, filas: int = 0, ultimo: str | None = None, escritas: int = 0):
    """``(código de salida, doble de contar_baja_de_corrida)`` con esa tabla."""
    estado = {"filas": filas, "ultimo_computed_at": ultimo}
    with (
        patch.object(
            PrediccionesRepository, "contar_baja_de_corrida", return_value=escritas
        ) as contar,
        patch.object(PrediccionesRepository, "estado", return_value=estado),
    ):
        return ml_job.verify_predicciones_cli(), contar


@pytest.mark.parametrize(
    ("filas", "horas", "codigo"),
    [
        pytest.param(42, 1, 0, id="frescas"),
        # El upsert no purga: sobreviven a un batch que no escribió ninguna.
        pytest.param(42, 72, 1, id="de-una-corrida-vieja"),
        pytest.param(0, None, 1, id="tabla-vacia"),
        pytest.param(42, None, 1, id="sin-timestamp"),
    ],
)
@pytest.mark.parametrize("outputs", [None, "", "12"], ids=["manual", "vacios", "incoherentes"])
def test_verify_cli_sin_computed_at_mira_la_frescura(monkeypatch, outputs, filas, horas, codigo):
    """Uso manual (sin outputs), o un scoring que no pudo escribirlos: no es por sí solo un fallo."""
    if outputs is not None:
        monkeypatch.setenv("ML_VERIFY_COMPUTED_AT", "")
        monkeypatch.setenv("ML_VERIFY_FILAS", outputs)
    ultimo = None if horas is None else _hace(horas).isoformat()

    salida, contar = _verify(filas=filas, ultimo=ultimo)
    assert salida == codigo
    contar.assert_not_called()


@pytest.mark.parametrize("ultimo", ["", "no-es-una-fecha"])
def test_verify_cli_falla_con_un_timestamp_ilegible(ultimo):
    assert _verify(filas=42, ultimo=ultimo)[0] == 1


def test_verify_cli_lee_un_timestamp_sin_zona_como_utc():
    assert _verify(filas=7, ultimo=_hace(2).replace(tzinfo=None).isoformat())[0] == 0


@pytest.mark.parametrize(
    ("reportadas", "escritas", "codigo"),
    [
        ("42", 42, 0),
        # Filas frescas de otra corrida no cuentan: tiene que cuadrar la cifra exacta.
        ("42", 0, 1),
        ("42", 41, 1),
        ("42", 43, 1),
        ("0", 0, 1),  # un ``ok`` escribe una fila por abierta
    ],
)
def test_verify_cli_con_los_outputs_exige_las_filas_de_esa_corrida(
    monkeypatch, reportadas, escritas, codigo
):
    monkeypatch.setenv("ML_VERIFY_COMPUTED_AT", _COMPUTED_AT)
    monkeypatch.setenv("ML_VERIFY_FILAS", reportadas)

    salida, contar = _verify(filas=500, ultimo=_hace(1).isoformat(), escritas=escritas)
    assert salida == codigo
    contar.assert_called_once_with(_COMPUTED_AT)


@pytest.mark.parametrize("reportadas", ["", "muchas", None])
def test_verify_cli_falla_con_filas_reportadas_ilegibles(monkeypatch, reportadas):
    monkeypatch.setenv("ML_VERIFY_COMPUTED_AT", _COMPUTED_AT)
    if reportadas is not None:
        monkeypatch.setenv("ML_VERIFY_FILAS", reportadas)

    salida, contar = _verify(escritas=42)
    assert salida == 1
    contar.assert_not_called()


def test_verify_cli_sin_abiertas_sale_verde_sin_mirar_la_tabla(monkeypatch):
    """``sin_abiertas`` es legítimo; con la tabla vacía la frescura habría fallado."""
    monkeypatch.setenv("ML_VERIFY_COMPUTED_AT", "")
    monkeypatch.setenv("ML_VERIFY_FILAS", "0")

    salida, contar = _verify()
    assert salida == 0
    contar.assert_not_called()


# ── ml_predicciones: retrain ─────────────────────────────────────────────────


def _retrain(baja: dict[str, Any], retencion: dict[str, Any]) -> int:
    resultados = {"baja": baja, "retencion": retencion}
    with (
        patch.object(ml_job, "run_retrain", return_value=resultados),
        patch("db.database.init_db"),
    ):
        return ml_job.run_retrain_cli()


def test_retrain_cli_publica_los_artefactos(tmp_path, github_output):
    """El workflow sube lo que emite este output: sin él el .pkl muere con el runner."""
    pkl = tmp_path / "baja_model.pkl"
    pkl.write_bytes(b"modelo")
    # El checksum co-ubicado viaja con el .pkl: ENV=prod lo exige antes de deserializar.
    checksum = tmp_path / "baja_model.sha256"
    checksum.write_text("deadbeef", encoding="utf-8")

    entrenado = {"status": "ok", "version": 3, "path": str(pkl)}
    assert _retrain(entrenado, {"status": "datos_insuficientes", "n": 12}) == 0

    artefactos = github_output()["artefactos"]
    assert str(pkl) in artefactos
    assert str(checksum) in artefactos


@pytest.mark.parametrize(
    ("baja", "retencion", "codigo"),
    [
        ({"status": "error"}, {"status": "ok", "path": ""}, 1),
        # Sin histórico suficiente no hay artefacto ni fallo: se sigue con baseline.
        ({"status": "datos_insuficientes", "n": 3}, {"status": "datos_insuficientes", "n": 5}, 0),
    ],
    ids=["estado-inesperado", "sin-datos"],
)
def test_retrain_cli_sin_artefactos(baja, retencion, codigo):
    assert _retrain(baja, retencion) == codigo


# ── documentos_embeddings ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("extraidos", "errores", "codigo"),
    [
        pytest.param(0, 7, 1, id="lote-entero-caido"),
        pytest.param(3, 2, 0, id="pdfs-corruptos-sueltos"),
        pytest.param(0, 0, 0, id="nada-pendiente"),
        pytest.param(5, 0, 0, id="todo-bien"),
    ],
)
def test_docs_cli_solo_falla_si_cayo_el_lote_entero(extraidos, errores, codigo):
    resumen = {"fetch": {"extracted": extraidos, "error": errores}, "embed": {}, "facts": {}}
    with patch.object(docs_job, "run", return_value=resumen), patch("db.database.init_db"):
        assert docs_job.run_cli() == codigo


def test_docs_report_cli_exits_zero(tmp_db):
    """El reporting nunca rompe el workflow, solo informa."""
    assert docs_job.report_cli() == 0


# ── ml_training_run: entrenar ────────────────────────────────────────────────

# Lo que devuelve `train_from_db()` cuando el gate pasa: hay artefacto que subir, y
# la versión espera a que esté publicado (el gate no activa nunca).
_PENDIENTE = {
    "f1": 0.8,
    "promotion": {"pendiente_de_activar": True, "version": 3, "motivos_rechazo": []},
}
_RECHAZADO = {
    "f1": 0.8,
    "promotion": {"version": 4, "motivos_rechazo": ["recall_no_keyword 0.0000 < 0.05"]},
}
_ENTRENAMIENTO = "services.ml.classifier_training"


@pytest.mark.parametrize(
    "metricas",
    [_PENDIENTE, _RECHAZADO, {"error": "sin datos"}],
    ids=["pasa-el-gate", "rechazado", "falla"],
)
def test_entrenar_no_activa_ni_retira_ni_precomputa(metricas):
    """Eso va DESPUÉS de subir el artefacto (:func:`activar_publicada`): hacerlo antes
    dejaba activa una versión sin publicar, o a los runners sin modelo."""
    with (
        patch("scraper.seed_negatives.seed_negatives") as seed,
        patch(f"{_ENTRENAMIENTO}.train_from_db", return_value=metricas) as train,
        patch(f"{_ENTRENAMIENTO}.precompute_ml_proba") as precompute,
        patch("db.model_registry.deactivate") as deactivate,
        patch("db.model_registry.activate_version") as activate,
    ):
        if "error" in metricas:
            with pytest.raises(RuntimeError, match="Training failed"):
                training_job.run()
        else:
            assert training_job.run() == metricas

    train.assert_called_once_with()
    # De la población de serving (CPV 48/72) y de varios meses: con uno solo y sin TI
    # el modelo aprende un separador de CPV que en producción es constante.
    seed.assert_called_once_with(include_ti=True, spread_months=6)
    for posterior in (precompute, deactivate, activate):
        posterior.assert_not_called()


def test_sin_subcomando_entrena():
    """`ml-entrenar.yml` (modelo `sap`) llama sin argumentos, y un rechazo no es un fallo."""
    with patch.object(training_job, "run", return_value=_RECHAZADO) as run:
        assert training_job.main([]) == 0
    run.assert_called_once_with()


@pytest.mark.parametrize(
    ("metricas", "esperado"),
    # Sin bloque `promotion` no cuenta como promoción: ante la duda, no se publica.
    [(_PENDIENTE, True), (_RECHAZADO, False), ({"f1": 0.9}, False)],
)
def test_promocionado_distingue_los_desenlaces(metricas, esperado):
    assert training_job.promocionado(metricas) is esperado


# ── ml_training_run: activar, el paso de después de la subida ────────────────

_SHA = "ab" * 32
_ASSET = f"sap_classifier-{_SHA[:12]}.pkl"
_CANDIDATA = {
    "name": "sap_classifier",
    "version": 3,
    "path": f"/home/runner/work/TenderFlow/TenderFlow/data/models/{_ASSET}",
    "sha256": _SHA,
    "is_active": 0,
}


def _releases(sha256: str) -> list[dict[str, Any]]:
    """`ml-models` con el asset del candidato, y *latest* con el `sap_classifier.pkl` de
    nombre fijo, que no debe confundir al cotejo: se busca por el nombre registrado."""
    return [
        {
            "id": 1,
            "tag_name": "ml-models",
            "assets": [{"name": _ASSET, "id": 11, "digest": f"sha256:{sha256}"}],
        },
        {
            "id": 2,
            "tag_name": "v1.0.0-models",
            "assets": [{"name": "sap_classifier.pkl", "id": 21, "digest": "sha256:" + "5d" * 32}],
        },
    ]


@pytest.fixture
def al_activar(monkeypatch):
    """Registro, Releases y precompute simulados.

    Llamado con las respuestas sucesivas de `fetch_model_releases`, devuelve las
    listas donde se apuntan, en orden, los pasos dados y las esperas.
    """

    def _montar(*respuestas):
        pasos: list[str] = []
        esperas: list[float] = []
        pendientes = iter(respuestas)

        def _activate(_name, _version, *, por, motivo):
            assert por == "auto:gate_superado"
            assert motivo
            pasos.append("activar")
            return True

        def _precompute(*, force):
            pasos.append(f"precompute(force={force})")
            return {"updated": 24113, "skipped_no_model": False}

        monkeypatch.setattr("db.model_registry.list_versions", lambda _name: [_CANDIDATA])
        monkeypatch.setattr("db.model_registry.activate_version", _activate)
        monkeypatch.setattr(
            "services.ml.model_artifacts.fetch_model_releases", lambda: next(pendientes)
        )
        monkeypatch.setattr(f"{_ENTRENAMIENTO}.precompute_ml_proba", _precompute)
        return pasos, esperas

    return _montar


@pytest.mark.parametrize(
    "respuestas",
    [[_releases(_SHA)], [[], _releases(_SHA)]],
    ids=["a-la-primera", "tras-un-fallo-pasajero-de-la-api"],
)
def test_activa_solo_despues_de_ver_el_artefacto_publicado(al_activar, respuestas):
    """Y recalcula `ml_proba` entero, con el modelo ya activo: con ``force=False`` solo
    se rellenarían los NULL y se seguirían mostrando los scores del anterior."""
    pasos, esperas = al_activar(*respuestas)

    resultado = training_job.activar_publicada(3, sleep=esperas.append)

    assert pasos == ["activar", "precompute(force=True)"]
    assert len(esperas) == len(respuestas) - 1
    assert (resultado["version"], resultado["sha256"]) == (3, _SHA)
    assert resultado["release"] == "ml-models"
    assert resultado["ml_proba"]["updated"] == 24113


@pytest.mark.parametrize(
    ("version", "publicado", "motivo", "esperas_previstas"),
    [
        # Tres lecturas, dos esperas: se rinde, no se queda colgado.
        pytest.param(3, _releases("cd" * 32), "divergente", 2, id="otro-contenido"),
        pytest.param(3, [], "sin_publicar", 2, id="sin-el-asset"),
        pytest.param(9, _releases(_SHA), "No existe la versión 9", 0, id="version-inexistente"),
    ],
)
def test_no_activa_sin_un_artefacto_que_la_respalde(
    al_activar, version, publicado, motivo, esperas_previstas
):
    pasos, esperas = al_activar(*[publicado] * 3)

    with pytest.raises(RuntimeError, match=motivo):
        training_job.activar_publicada(version, sleep=esperas.append)
    assert pasos == []
    assert len(esperas) == esperas_previstas


@pytest.mark.parametrize(
    ("version", "codigo", "titulo", "detalle"),
    [("3", 0, "Versión activada", _SHA), ("9", 1, "Versión NO activada", "No existe la versión 9")],
)
def test_activar_cli_sale_con_su_codigo_y_deja_el_resumen(
    tmp_path, monkeypatch, al_activar, version, codigo, titulo, detalle
):
    resumen = tmp_path / "resumen.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(resumen))
    pasos, _ = al_activar(_releases(_SHA))

    assert training_job.main(["activar", "--version", version]) == codigo

    assert bool(pasos) is (codigo == 0)
    texto = resumen.read_text(encoding="utf-8")
    assert titulo in texto
    assert detalle in texto


# ── ml_training_run: rescore ─────────────────────────────────────────────────


def test_rescore_recalcula_todo_con_el_modelo_que_se_sirve():
    resultado = {"updated": 24594, "skipped_no_model": False}
    with patch(f"{_ENTRENAMIENTO}.precompute_ml_proba", return_value=resultado) as precompute:
        assert training_job.rescore()["updated"] == 24594
    precompute.assert_called_once_with(force=True)


def test_rescore_sin_modelo_es_un_fallo_no_un_verde():
    sin_modelo = {"updated": 0, "skipped_no_model": True}
    with patch(f"{_ENTRENAMIENTO}.precompute_ml_proba", return_value=sin_modelo):
        with pytest.raises(RuntimeError, match="No hay modelo servible"):
            training_job.rescore()
        assert training_job.main(["rescore"]) == 1


# ── ml_training_run: lo que lee el workflow ──────────────────────────────────


def test_salida_github_permite_al_workflow_distinguir_rechazo_de_fallo(github_output):
    """En los dos casos falta el `.pkl`, y el paso de verificación moría sin explicar nada."""
    promocion = {**_RECHAZADO["promotion"], "golden": {"recall_no_keyword": 0.0}}
    training_job._emitir_salida_github(
        {**_RECHAZADO, "n_train": 900, "n_test": 240, "promotion": promocion}
    )

    # Una línea por clave: un salto dentro del valor rompería el parseo de `$GITHUB_OUTPUT`.
    assert github_output() == {
        "promoted": "false",
        "version": "4",
        "artefactos": "",  # rechazado: nada que subir
        "rejection_reasons": "recall_no_keyword 0.0000 < 0.05",
        "recall_no_keyword": "0.0",
        "n_train": "900",
        "n_test": "240",
    }


def _con_artefacto(pkl: object) -> dict[str, Any]:
    return {**_PENDIENTE, "promotion": {**_PENDIENTE["promotion"], "artefacto": str(pkl)}}


def test_salida_github_lleva_el_artefacto_con_nombre_por_contenido(tmp_path, github_output):
    """Es lo que `ml-entrenar.yml` sube: el `.pkl` registrado y su `.sha256`, por ruta."""
    pkl = tmp_path / _ASSET
    pkl.write_bytes(b"modelo")
    pkl.with_suffix(".sha256").write_text(_SHA, encoding="utf-8")

    training_job._emitir_salida_github(_con_artefacto(pkl))

    salida = github_output()
    assert salida["promoted"] == "true"
    assert salida["artefactos"] == f"{pkl} {pkl.with_suffix('.sha256')}"


def test_artefactos_publicados_no_inventa_rutas(tmp_path):
    """Sin promoción, sin `artefacto` o sin fichero en disco: mejor un `promoted=true` sin
    artefactos, que el workflow para, que subir un nombre que no se registró."""
    assert training_job.artefactos_publicados(_RECHAZADO) == []
    assert training_job.artefactos_publicados(_PENDIENTE) == []
    assert training_job.artefactos_publicados(_con_artefacto(tmp_path / _ASSET)) == []


def test_salida_github_es_no_op_fuera_de_actions():
    training_job._emitir_salida_github(_PENDIENTE)  # no debe lanzar


# ── PrediccionesRepository ───────────────────────────────────────────────────


def test_predicciones_repo_solo_lee_sus_tablas(tmp_db):
    repo = PrediccionesRepository()
    with pytest.raises(ValueError, match="no permitida"):
        repo.estado("licitaciones; DROP TABLE users")
    assert repo.estado("predicciones_baja") == {"filas": 0, "ultimo_computed_at": None}
