"""Tests de los entrypoints CLI que reemplazan los heredocs de los workflows.

Antes esta lógica vivía como ``python -c "..."`` dentro de
``.github/workflows/{ml-scoring,pliegos,train-model}.yml``, fuera del alcance
de ruff/mypy/pytest. Estos tests cubren el contrato que los workflows
dependen: **el código de salida**, que es lo único que GitHub Actions mira
para decidir si el step falla.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from scheduler.jobs import documentos_embeddings as docs_job
from scheduler.jobs import ml_predicciones as ml_job
from scheduler.jobs import ml_training_run as training_job

# ---------------------------------------------------------------------------
# ml_predicciones — scoring
# ---------------------------------------------------------------------------


@pytest.fixture
def sin_entorno_actions(monkeypatch):
    """Quita del entorno lo que el CLI de ml_predicciones lee o escribe.

    La suite corre dentro de GitHub Actions, donde ``GITHUB_OUTPUT`` y
    ``GITHUB_STEP_SUMMARY`` existen: sin esto, cada test del CLI de scoring
    escribiría sus outputs y su resumen en el step de CI que ejecuta pytest.
    """
    for nombre in (
        "GITHUB_OUTPUT",
        "GITHUB_STEP_SUMMARY",
        "ML_VERIFY_COMPUTED_AT",
        "ML_VERIFY_FILAS",
        "ML_SCORING_FORZAR",
    ):
        monkeypatch.delenv(nombre, raising=False)


@pytest.mark.usefixtures("sin_entorno_actions")
@pytest.mark.parametrize("status", ["ok", "sin_abiertas"])
def test_scoring_cli_ok_statuses_exit_zero(status):
    """``sin_abiertas`` no es un fallo: no hay licitaciones que puntuar."""
    resumen = {"baja": {"status": status}, "retencion": {}, "drift": {}, "calibracion": {}}
    with (
        patch.object(ml_job, "run_scoring", return_value=resumen),
        patch("db.database.init_db"),
    ):
        assert ml_job.run_scoring_cli() == 0


@pytest.mark.usefixtures("sin_entorno_actions")
@pytest.mark.parametrize("status", ["error", "modelo_ausente", None])
def test_scoring_cli_failure_statuses_exit_nonzero(status):
    resumen = {"baja": {"status": status}, "retencion": {}, "drift": {}, "calibracion": {}}
    with (
        patch.object(ml_job, "run_scoring", return_value=resumen),
        patch("db.database.init_db"),
    ):
        assert ml_job.run_scoring_cli() == 1


@pytest.mark.usefixtures("sin_entorno_actions")
def test_scoring_cli_ok_when_baseline_sin_modelo_activo():
    """Baseline SIN versión activa es el contrato del RFC, no una avería."""
    resumen = {
        "baja": {"status": "ok", "serving": "baseline", "model_version": None, "degradado": None},
        "retencion": {"status": "baseline", "degradado": None},
        "drift": {},
        "calibracion": {},
    }
    with (
        patch.object(ml_job, "run_scoring", return_value=resumen),
        patch("db.database.init_db"),
    ):
        assert ml_job.run_scoring_cli() == 0


@pytest.mark.usefixtures("sin_entorno_actions")
@pytest.mark.parametrize(
    "motivo", ["artefacto_irresoluble", "artefacto_incompatible", "feature_schema_mismatch"]
)
def test_scoring_cli_fails_when_serving_degradado(motivo):
    """Modelo activo que no llega a servirse: job en rojo + alerta.

    Es el fallo que dejaba el batch en verde sirviendo baseline durante
    semanas: `status` seguía siendo "ok" porque las filas se escribían.
    """
    resumen = {
        "baja": {"status": "ok", "serving": "baseline", "degradado": motivo},
        "retencion": {},
        "drift": {},
        "calibracion": {},
    }
    with (
        patch.object(ml_job, "run_scoring", return_value=resumen),
        patch("db.database.init_db"),
        patch("observability.alerts.notify") as notify,
    ):
        assert ml_job.run_scoring_cli() == 1
    notify.assert_called_once()
    assert notify.call_args.kwargs["baja"] == motivo


@pytest.mark.usefixtures("sin_entorno_actions")
def test_scoring_cli_fails_when_only_retencion_degradado():
    resumen = {
        "baja": {"status": "ok", "degradado": None},
        "retencion": {"status": "baseline", "degradado": "artefacto_irresoluble"},
        "drift": {},
        "calibracion": {},
    }
    with (
        patch.object(ml_job, "run_scoring", return_value=resumen),
        patch("db.database.init_db"),
        patch("observability.alerts.notify"),
    ):
        assert ml_job.run_scoring_cli() == 1


# ---------------------------------------------------------------------------
# ml_predicciones — verify
# ---------------------------------------------------------------------------


_REPO_PREDICCIONES = "db.repositories.predicciones.PrediccionesRepository"
_COMPUTED_AT = "2026-09-24T10:03:12.345678+00:00"


def _ahora_iso(horas_atras: float = 0.0) -> str:
    from datetime import UTC, datetime, timedelta

    return (datetime.now(UTC) - timedelta(hours=horas_atras)).isoformat()


# Sin ML_VERIFY_COMPUTED_AT en el entorno (uso manual, plano local): la
# comprobación de frescura de siempre.


@pytest.mark.usefixtures("sin_entorno_actions")
def test_verify_cli_fails_when_table_empty():
    estado = {"filas": 0, "ultimo_computed_at": None}
    with patch(f"{_REPO_PREDICCIONES}.estado", return_value=estado):
        assert ml_job.verify_predicciones_cli() == 1


@pytest.mark.usefixtures("sin_entorno_actions")
def test_verify_cli_ok_when_rows_are_fresh():
    estado = {"filas": 42, "ultimo_computed_at": _ahora_iso(1)}
    with patch(f"{_REPO_PREDICCIONES}.estado", return_value=estado):
        assert ml_job.verify_predicciones_cli() == 0


@pytest.mark.usefixtures("sin_entorno_actions")
def test_verify_cli_fails_when_rows_are_stale():
    """Filas de una corrida vieja: el upsert no purga, así que sobreviven a un
    batch que no escribió ninguna y hacían pasar la verificación."""
    estado = {"filas": 42, "ultimo_computed_at": _ahora_iso(72)}
    with patch(f"{_REPO_PREDICCIONES}.estado", return_value=estado):
        assert ml_job.verify_predicciones_cli() == 1


@pytest.mark.usefixtures("sin_entorno_actions")
@pytest.mark.parametrize("valor", [None, "", "no-es-una-fecha"])
def test_verify_cli_fails_when_timestamp_unusable(valor):
    """Con filas pero sin timestamp legible no se puede afirmar frescura."""
    estado = {"filas": 42, "ultimo_computed_at": valor}
    with patch(f"{_REPO_PREDICCIONES}.estado", return_value=estado):
        assert ml_job.verify_predicciones_cli() == 1


@pytest.mark.usefixtures("sin_entorno_actions")
def test_verify_cli_accepts_naive_timestamp():
    """Un ``computed_at`` sin tz se interpreta como UTC, no como local."""
    from datetime import UTC, datetime, timedelta

    naive = (datetime.now(UTC) - timedelta(hours=2)).replace(tzinfo=None).isoformat()
    estado = {"filas": 7, "ultimo_computed_at": naive}
    with patch(f"{_REPO_PREDICCIONES}.estado", return_value=estado):
        assert ml_job.verify_predicciones_cli() == 0


# Con los outputs del step de scoring (ml-scoring.yml los pasa siempre, vacíos
# si el scoring no pudo escribirlos): se verifican las filas de ESA corrida.


def _verify_con_outputs(monkeypatch, computed_at, filas, *, escritas=0, estado=None):
    """Corre el verify con los outputs del scoring; ``filas=None`` = ausente."""
    monkeypatch.setenv("ML_VERIFY_COMPUTED_AT", computed_at)
    if filas is not None:
        monkeypatch.setenv("ML_VERIFY_FILAS", filas)
    estado = estado or {"filas": 0, "ultimo_computed_at": None}
    with (
        patch(f"{_REPO_PREDICCIONES}.contar_baja_de_corrida", return_value=escritas) as contar,
        patch(f"{_REPO_PREDICCIONES}.estado", return_value=estado),
    ):
        codigo = ml_job.verify_predicciones_cli()
    return codigo, contar


@pytest.mark.usefixtures("sin_entorno_actions")
def test_verify_cli_exacto_ok_si_la_corrida_escribio_lo_que_reporto(monkeypatch):
    codigo, contar = _verify_con_outputs(monkeypatch, _COMPUTED_AT, "42", escritas=42)
    assert codigo == 0
    contar.assert_called_once_with(_COMPUTED_AT)


@pytest.mark.usefixtures("sin_entorno_actions")
@pytest.mark.parametrize("escritas", [0, 41, 43])
def test_verify_cli_exacto_falla_si_no_cuadra(monkeypatch, escritas):
    """Filas frescas de otra corrida no cuentan: con el cron arrancando a horas
    distintas cada día, "reciente" no distinguía la corrida de hoy de la de ayer."""
    fresca = {"filas": 500, "ultimo_computed_at": _ahora_iso(1)}
    codigo, _ = _verify_con_outputs(
        monkeypatch, _COMPUTED_AT, "42", escritas=escritas, estado=fresca
    )
    assert codigo == 1


@pytest.mark.usefixtures("sin_entorno_actions")
def test_verify_cli_exacto_falla_con_cero_filas_reportadas(monkeypatch):
    """Un ``ok`` escribe una fila por abierta: con ``computed_at`` y 0 filas algo va mal."""
    codigo, _ = _verify_con_outputs(monkeypatch, _COMPUTED_AT, "0", escritas=0)
    assert codigo == 1


@pytest.mark.usefixtures("sin_entorno_actions")
@pytest.mark.parametrize("filas", ["", "muchas", None])
def test_verify_cli_exacto_falla_con_filas_ilegibles(monkeypatch, filas):
    codigo, contar = _verify_con_outputs(monkeypatch, _COMPUTED_AT, filas, escritas=42)
    assert codigo == 1
    contar.assert_not_called()


@pytest.mark.usefixtures("sin_entorno_actions")
def test_verify_cli_sin_abiertas_sale_verde_sin_mirar_la_tabla(monkeypatch):
    """``sin_abiertas`` es legítimo; con la tabla vacía la frescura habría fallado."""
    codigo, contar = _verify_con_outputs(monkeypatch, "", "0")
    assert codigo == 0
    contar.assert_not_called()


@pytest.mark.usefixtures("sin_entorno_actions")
@pytest.mark.parametrize("filas", ["", None, "12"])
def test_verify_cli_sin_outputs_cae_a_la_frescura(monkeypatch, filas):
    """Outputs vacíos (el scoring no pudo escribirlos) no son por sí solos un fallo."""
    fresca = {"filas": 42, "ultimo_computed_at": _ahora_iso(1)}
    codigo, contar = _verify_con_outputs(monkeypatch, "", filas, estado=fresca)
    assert codigo == 0
    contar.assert_not_called()

    rancia = {"filas": 42, "ultimo_computed_at": _ahora_iso(72)}
    codigo, _ = _verify_con_outputs(monkeypatch, "", filas, estado=rancia)
    assert codigo == 1


# ---------------------------------------------------------------------------
# ml_predicciones — retrain (ml-entrenar.yml (modelo predictivos))
# ---------------------------------------------------------------------------


def test_retrain_cli_publishes_artifacts_to_github_output(tmp_path, monkeypatch):
    """El workflow sube lo que emite este output: sin él el .pkl muere con el
    runner y `model_versions` queda apuntando a una ruta irresoluble."""
    pkl = tmp_path / "baja_model.pkl"
    pkl.write_bytes(b"modelo")
    (tmp_path / "baja_model.sha256").write_text("deadbeef", encoding="utf-8")
    salida = tmp_path / "gh_output"
    salida.touch()
    monkeypatch.setenv("GITHUB_OUTPUT", str(salida))

    resultados = {
        "baja": {"status": "ok", "version": 3, "path": str(pkl)},
        "retencion": {"status": "datos_insuficientes", "n": 12},
    }
    with (
        patch.object(ml_job, "run_retrain", return_value=resultados),
        patch("db.database.init_db"),
    ):
        assert ml_job.run_retrain_cli() == 0

    escrito = salida.read_text(encoding="utf-8")
    assert escrito.startswith("artefactos=")
    assert str(pkl) in escrito
    # El checksum co-ubicado viaja con el .pkl: verify_model_integrity lo exige
    # en ENV=prod antes de deserializar.
    assert str(tmp_path / "baja_model.sha256") in escrito


def test_retrain_cli_fails_on_unexpected_status(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    resultados = {"baja": {"status": "error"}, "retencion": {"status": "ok", "path": ""}}
    with (
        patch.object(ml_job, "run_retrain", return_value=resultados),
        patch("db.database.init_db"),
    ):
        assert ml_job.run_retrain_cli() == 1


def test_retrain_cli_ok_without_data(monkeypatch):
    """Sin histórico suficiente no hay artefacto ni fallo: se sigue con baseline."""
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    resultados = {
        "baja": {"status": "datos_insuficientes", "n": 3},
        "retencion": {"status": "datos_insuficientes", "n": 5},
    }
    with (
        patch.object(ml_job, "run_retrain", return_value=resultados),
        patch("db.database.init_db"),
    ):
        assert ml_job.run_retrain_cli() == 0


# ---------------------------------------------------------------------------
# documentos_embeddings — run
# ---------------------------------------------------------------------------


def test_docs_cli_fails_only_when_whole_batch_failed():
    """Lote entero caído (errores y cero extraídos) = fallo sistémico."""
    resumen = {"fetch": {"extracted": 0, "error": 7}, "embed": {}, "facts": {}}
    with patch.object(docs_job, "run", return_value=resumen), patch("db.database.init_db"):
        assert docs_job.run_cli() == 1


@pytest.mark.parametrize(
    "fetch",
    [
        {"extracted": 3, "error": 2},  # PDFs corruptos sueltos: normal
        {"extracted": 0, "error": 0},  # nada pendiente
        {"extracted": 5, "error": 0},
    ],
)
def test_docs_cli_tolerates_partial_failures(fetch):
    with (
        patch.object(docs_job, "run", return_value={"fetch": fetch, "embed": {}, "facts": {}}),
        patch("db.database.init_db"),
    ):
        assert docs_job.run_cli() == 0


def test_docs_report_cli_exits_zero(tmp_db):
    """El reporting nunca rompe el workflow, solo informa."""
    assert docs_job.report_cli() == 0


# ---------------------------------------------------------------------------
# ml_training_run
# ---------------------------------------------------------------------------


# -- verificar_publicacion: sin artefacto publicado no se activa nada ----------

_SHA_CANDIDATO = "ab" * 32
_ASSET_CANDIDATO = f"nivel1-{_SHA_CANDIDATO[:12]}.pkl"


def _release_con(sha256: str | None) -> list[dict[str, object]]:
    """Las Releases tal como las devuelve la API tras `gh release upload`.

    `ml-models` con el asset del candidato, y *latest* (`v1.0.0-models`) con otro
    de nombre fijo, que no debe confundir al cotejo: se busca por el registrado.
    """
    return [
        {
            "id": 1,
            "tag_name": "ml-models",
            "assets": [
                {
                    "name": _ASSET_CANDIDATO,
                    "id": 11,
                    "digest": f"sha256:{sha256}" if sha256 else None,
                }
            ],
        },
        {
            "id": 2,
            "tag_name": "v1.0.0-models",
            "assets": [{"name": "sap_classifier.pkl", "id": 21, "digest": "sha256:" + "5d" * 32}],
        },
    ]


@pytest.mark.parametrize(
    ("releases", "estado", "esperas_previstas"),
    [
        pytest.param([_release_con(_SHA_CANDIDATO)], "ok", 0, id="publicado"),
        # Tres lecturas, dos esperas: se rinde, no se queda colgado.
        pytest.param([_release_con("cd" * 32)] * 3, "divergente", 2, id="otro-contenido"),
        pytest.param([[]] * 3, "sin_publicar", 2, id="sin-subir"),
        pytest.param([[], _release_con(_SHA_CANDIDATO)], "ok", 1, id="fallo-pasajero"),
    ],
)
def test_verificar_publicacion_coteja_la_release_y_reintenta(releases, estado, esperas_previstas):
    esperas: list[float] = []
    fila = {
        "name": "nivel1",
        "version": 3,
        "path": f"/home/runner/work/TenderFlow/TenderFlow/data/models/{_ASSET_CANDIDATO}",
        "sha256": _SHA_CANDIDATO,
        "is_active": 0,
    }
    with patch("services.ml.model_artifacts.fetch_model_releases", side_effect=releases):
        publicado = training_job.verificar_publicacion(fila, sleep=esperas.append)

    assert publicado.estado == estado
    assert len(esperas) == esperas_previstas


# -- rescore -----------------------------------------------------------------


def test_rescore_recalcula_todo_con_el_modelo_que_se_sirve():
    with patch(
        "services.ml.classifier_training.precompute_ml_proba",
        return_value={"updated": 24594, "skipped_no_model": False},
    ) as precompute:
        assert training_job.rescore()["updated"] == 24594
    precompute.assert_called_once_with(force=True)


def test_rescore_sin_modelo_es_un_fallo_no_un_verde(sin_entorno_actions):
    """Un rescore que no puntúa nada y sale en verde es peor que uno que falla."""
    sin_modelo = {"updated": 0, "skipped_no_model": True}
    with patch("services.ml.classifier_training.precompute_ml_proba", return_value=sin_modelo):
        with pytest.raises(RuntimeError, match="No hay modelo servible"):
            training_job.rescore()
        assert training_job.main(["rescore"]) == 1


# ---------------------------------------------------------------------------
# PrediccionesRepository
# ---------------------------------------------------------------------------


def test_predicciones_repo_rejects_unknown_table(tmp_db):
    from db.repositories.predicciones import PrediccionesRepository

    with pytest.raises(ValueError, match="no permitida"):
        PrediccionesRepository().estado("licitaciones; DROP TABLE users")


def test_predicciones_repo_empty_table(tmp_db):
    from db.repositories.predicciones import PrediccionesRepository

    estado = PrediccionesRepository().estado("predicciones_baja")
    assert estado == {"filas": 0, "ultimo_computed_at": None}
