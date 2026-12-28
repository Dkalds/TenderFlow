"""Monitor de drift del modelo de baja: con qué filas mide, qué ve y a quién avisa.

Con el baseline servido mide y lo deja en el log, pero no manda correo.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

import observability.alerts as alerts_mod
import services.ml.drift as drift_mod
import services.ml.features as features_mod
from services.ml.drift import comprobar_drift_baja
from services.ml.features import FilaDataset
from tests.ml_comun import fila_sintetica

_SIN_DERIVA = [fila_sintetica()] * 50
#: ``log_importe`` presente al entrenar y ausente en todo el scoring.
_DERIVA_CRIT = [fila_sintetica(log_importe=None)] * 50
#: Ausente en el 30%: delta de nulos entre el umbral de aviso y el crítico.
_DERIVA_WARN = _DERIVA_CRIT[:15] + _SIN_DERIVA[:35]


@pytest.fixture(autouse=True)
def canal(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El canal real intenta mandar email: cada test que alerta esperaría al SMTP."""
    doble = MagicMock(return_value="enviada")
    monkeypatch.setattr(alerts_mod, "notify", doble)
    return doble


@pytest.fixture()
def construidas(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Qué construye el monitor por su cuenta, en orden."""
    llamadas: list[str] = []

    def construir_dataset_baja() -> tuple[list[FilaDataset], None]:
        llamadas.append("entrenamiento")
        return _SIN_DERIVA, None

    def features_licitaciones_abiertas() -> list[FilaDataset]:
        llamadas.append("abiertas")
        return _DERIVA_CRIT

    monkeypatch.setattr(features_mod, "construir_dataset_baja", construir_dataset_baja)
    monkeypatch.setattr(
        features_mod, "features_licitaciones_abiertas", features_licitaciones_abiertas
    )
    return llamadas


# Con qué filas mide


def test_con_las_filas_del_batch_no_reconstruye_las_abiertas(construidas):
    """Construirlas otra vez en el job nocturno era ~1 min tirado."""
    resultado = comprobar_drift_baja(scoring=_DERIVA_CRIT, regimen="modelo")

    assert construidas == ["entrenamiento"]
    assert resultado["n_scoring"] == 50
    # El PSI solo compara los presentes; la ausente la caza el delta de nulos.
    assert resultado["status"] == "crit"
    assert resultado["missing_delta"]["log_importe"] == pytest.approx(1.0)
    # 50 filas no dan ventana de referencia: cae al histórico completo y lo dice.
    assert resultado["ventana_ref"] is None


def test_sin_filas_las_construye_como_siempre(construidas):
    resultado = comprobar_drift_baja(regimen="modelo")

    assert construidas == ["abiertas", "entrenamiento"]
    assert resultado["status"] == "crit"


def test_sin_abiertas_ni_construye_el_dataset_de_entrenamiento(canal, construidas):
    resultado = comprobar_drift_baja(scoring=[], regimen="modelo")

    assert construidas == []
    assert resultado == {"status": "sin_datos", "regimen_servido": "modelo", "alerta": "no_aplica"}
    canal.assert_not_called()


# A quién avisa


def test_con_el_baseline_servido_mide_pero_no_manda_correo(canal, construidas, monkeypatch):
    log = MagicMock()
    monkeypatch.setattr(drift_mod, "log", log)

    resultado = comprobar_drift_baja(scoring=_DERIVA_CRIT, regimen="baseline")

    canal.assert_not_called()
    # La medida es la misma que con el modelo: solo cambia a quién se le cuenta.
    assert resultado["status"] == "crit"
    assert resultado["regimen_servido"] == "baseline"
    assert resultado["alerta"] == "suprimida_regimen"
    assert log.info.call_args.args[0] == "ml_drift_detected_no_servido"
    assert log.info.call_args.kwargs["regimen_servido"] == "baseline"
    log.warning.assert_not_called()


def test_con_el_modelo_servido_alerta_con_clave_y_ventana_por_severidad(canal, construidas):
    """warn y crit no comparten ventana: la escalada avisa al momento."""
    comprobar_drift_baja(scoring=_DERIVA_WARN, regimen="modelo")
    resultado = comprobar_drift_baja(scoring=_DERIVA_CRIT, regimen="modelo")

    assert [(c.args[0], c.kwargs["dedup_key"]) for c in canal.call_args_list] == [
        ("warn", "ml_drift_baja:warn"),
        ("error", "ml_drift_baja:crit"),
    ]
    assert canal.call_args.kwargs["cooldown_s"] == alerts_mod.COOLDOWN_MONITOR_DIARIO_S
    assert resultado["regimen_servido"] == "modelo"
    assert resultado["alerta"] == "enviada"


def test_publica_lo_que_hizo_el_canal(canal, construidas):
    canal.return_value = "suprimida_cooldown"

    resultado = comprobar_drift_baja(scoring=_DERIVA_CRIT, regimen="modelo")

    assert resultado["alerta"] == "suprimida_cooldown"


def test_sin_deriva_no_hay_nada_que_alertar(canal, construidas):
    resultado = comprobar_drift_baja(scoring=_SIN_DERIVA, regimen="modelo")

    assert resultado["status"] == "ok"
    assert resultado["alerta"] == "no_aplica"
    canal.assert_not_called()


@pytest.mark.parametrize(
    ("leer", "regimen", "alerta"),
    [
        ({"return_value": "baseline"}, "baseline", "suprimida_regimen"),
        # Fail-open: callar por no saber qué se sirve perdería la alerta.
        ({"side_effect": RuntimeError("db caída")}, None, "enviada"),
    ],
    ids=["lo_resuelve", "no_puede"],
)
def test_sin_regimen_lo_pregunta_al_repositorio(
    canal, construidas, monkeypatch, leer, regimen, alerta
):
    import db.repositories.ml_dataset as ml_dataset

    repo = MagicMock(**{f"regimen_servido.{k}": v for k, v in leer.items()})
    monkeypatch.setattr(ml_dataset, "MlDatasetRepository", lambda: repo)

    resultado = comprobar_drift_baja(scoring=_DERIVA_CRIT)

    assert resultado["regimen_servido"] == regimen
    assert resultado["alerta"] == alerta
    assert canal.call_count == (alerta == "enviada")


# Qué ve: la referencia es el tramo reciente del histórico, no la serie entera


def _fila(fecha: str, **numericas: float | None) -> FilaDataset:
    mes = int(fecha[5:7])
    return fila_sintetica(
        fecha=fecha, mes=float(mes), trimestre=float((mes - 1) // 3 + 1), **numericas
    )


def _historico_con_rampa(n: int = 3000) -> list[FilaDataset]:
    """Serie 2022-01 → 2026-08 con la forma real del dataset de entrenamiento.

    Los ``n_obs`` arrancan en cero y se llenan con el histórico, y
    ``baja_media_organo``, que sí gobierna la severidad, sube con ellos.
    ``log_importe`` es estacionario.
    """
    filas = []
    for i in range(n):
        mes = i * 55 // n
        filas.append(
            _fila(
                f"{2022 + mes // 12}-{mes % 12 + 1:02d}-15",
                n_obs_organo=float(i * 200 // n),
                n_obs_cpv4=float(i * 400 // n),
                n_obs_organo_cpv4=float(i * 100 // n),
                baja_media_organo=0.100 + (i / n) * 0.050,
                log_importe=11.0 + (i % 40) * 0.05,
            )
        )
    return filas


def _abiertas_del_tramo_reciente(n: int = 500, **numericas: float) -> list[FilaDataset]:
    """Scoring sacado de la misma distribución que el tramo reciente del histórico."""
    return [
        _fila(
            f"2026-{i * 8 // n + 1:02d}-10",
            **{
                "n_obs_organo": float(174 + i % 26),
                "n_obs_cpv4": float(348 + i % 52),
                "n_obs_organo_cpv4": float(87 + i % 13),
                "baja_media_organo": 0.1437 + (i / n) * 0.0063,
                "log_importe": 11.0 + (i % 40) * 0.05,
                **numericas,
            },
        )
        for i in range(n)
    ]


@pytest.fixture()
def con_rampa(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        features_mod, "construir_dataset_baja", lambda: (_historico_con_rampa(), None)
    )


def test_no_alerta_por_la_rampa_de_arranque_del_historico(con_rampa):
    resultado = comprobar_drift_baja(scoring=_abiertas_del_tramo_reciente(), regimen="modelo")

    assert resultado["status"] == "ok"
    assert resultado["ventana_ref"] is not None
    assert resultado["n_ref"] < 3000
    # Contadores y calendario se miden, pero no gobiernan la severidad.
    assert {"n_obs_organo", "mes"} <= set(resultado["psi_informativo"])
    assert "n_obs_organo" not in resultado["psi"]


def test_con_historico_completo_alertaria_por_la_rampa(con_rampa, monkeypatch):
    """Contraprueba de la anterior: el mismo dato, sin acotar la referencia."""
    monkeypatch.setattr(drift_mod, "_MIN_REF_VENTANA", 10**9)  # fuerza el fallback

    resultado = comprobar_drift_baja(scoring=_abiertas_del_tramo_reciente(), regimen="modelo")

    assert resultado["status"] == "crit"
    assert resultado["ventana_ref"] is None


def test_ve_una_deriva_real_dentro_de_la_ventana(con_rampa):
    resultado = comprobar_drift_baja(
        scoring=_abiertas_del_tramo_reciente(log_importe=14.0), regimen="modelo"
    )

    assert resultado["status"] == "crit"
    assert resultado["psi_peor_feature"] == "log_importe"
    assert resultado["bins_vacios"]["log_importe"] > 0


def test_alerta_si_el_historico_acumulado_se_desploma(con_rampa):
    """Que ``n_obs`` suba es el sistema acumulando; que se hunda es la ingesta
    rota, y el PSI no los distingue: lo caza el cociente de medianas."""
    scoring = _abiertas_del_tramo_reciente(n_obs_organo=2.0, n_obs_cpv4=2.0, n_obs_organo_cpv4=1.0)

    resultado = comprobar_drift_baja(scoring=scoring, regimen="modelo")

    assert resultado["status"] == "crit"
    assert resultado["contadores"]["n_obs_organo"]["ratio"] < 0.25
