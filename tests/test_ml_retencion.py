"""Etiquetado y modelo de retención contra Postgres (Fase 6.2, RFC 20260611-2)."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

import services.ml.retencion_labels as rl
import services.ml.retencion_model as retencion_model_mod
from services.ml.drift import _psi_detalle, comprobar_drift_baja
from services.ml.retencion_model import MODEL_NAME, RetencionModel, entrenar
from services.ml.scoring import score_predicciones_retencion
from tests.retencion_comun import cerrar_ventanas


@pytest.fixture(autouse=True)
def _ventanas_cerradas(monkeypatch):
    cerrar_ventanas(monkeypatch)


def _empresa(c, nombre):
    return c.execute(
        "INSERT INTO empresas (nombre_canonico) VALUES (%s) RETURNING empresa_id", (nombre,)
    ).fetchone()[0]


def _contrato(
    c, lic_id, empresa_id, fecha_adj, fecha_fin=None, *, organo="Organo A", adjudicado=90_000.0
):
    c.execute(
        "INSERT INTO licitaciones (id_externo, titulo, organo_contratacion, cpv, ccaa, "
        " importe, fecha_fin, fuente, fecha_publicacion, fecha_extraccion) "
        "VALUES (%s, 'Servicio de mantenimiento', %s, '72000000', 'Madrid', 100000, %s, "
        " 'placsp', %s, CURRENT_TIMESTAMP)",
        (lic_id, organo, fecha_fin, fecha_adj),
    )
    c.execute(
        "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
        " fecha_adjudicacion, empresa_id, fecha_extraccion) "
        "VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP)",
        (lic_id, f"Empresa {empresa_id}", adjudicado, fecha_adj, empresa_id),
    )


def _dia(offset_dias: int) -> str:
    """Fecha ISO a ``offset_dias`` de hoy.

    Los vencimientos se filtran por una ventana anclada en el reloj: una fecha fija
    solo vale hasta que el calendario la deja fuera.
    """
    return (date.today() + timedelta(days=offset_dias)).isoformat()


# ── Etiquetado vencimiento→sucesor ───────────────────────────────────────────


def test_features_anti_fuga_y_auditoria(db):
    with db.connect() as c:
        incumbente = _empresa(c, "Incumbente SL")
        rival = _empresa(c, "Rival SA")
        # Órgano A: relación previa, y el contrato que vence lo renueva el mismo.
        _contrato(c, "OLD", incumbente, "2022-01-01")
        _contrato(c, "C1", incumbente, "2023-06-01", "2025-06-01", adjudicado=80_000.0)
        _contrato(c, "C1-SIG", incumbente, "2025-07-01")
        # Órgano B: lo gana otro.
        _contrato(c, "C2", incumbente, "2023-09-01", "2025-09-01", organo="Organo B")
        _contrato(c, "C2-SIG", rival, "2025-10-01", organo="Organo B")

    pares = rl.construir_pares()

    assert {(p.licitacion_id, p.sucesor_id, p.label) for p in pares} == {
        ("C1", "C1-SIG", 1),
        ("C2", "C2-SIG", 0),
    }
    features = next(p for p in pares if p.licitacion_id == "C1").features
    # Dos contratos previos al vencimiento: OLD y el propio C1.
    assert features["contratos_previos_organo"] == 2.0
    assert features["antiguedad_relacion_meses"] == pytest.approx(41, abs=2)
    assert features["baja_original"] == pytest.approx(0.20)
    assert features["cuota_segmento"] == pytest.approx(1.0)  # monopolio


# ── Modelo y scoring ─────────────────────────────────────────────────────────


def _sembrar_pares(c, n=120):
    """La empresa «fiel» retiene siempre y la «frágil» pierde; devuelve la fiel."""
    fiel, fragil, rival = (_empresa(c, nombre) for nombre in ("Fiel SL", "Fragil SL", "Rival SA"))
    for i in range(n):
        yyyy, mm = divmod(i, 12)
        if i % 2 == 0:
            letra, empresa, ganadora, adjudicado = "F", fiel, fiel, 92_000.0
        else:
            letra, empresa, ganadora, adjudicado = "G", fragil, rival, 70_000.0
        organo = f"Organo {letra}{i % 7}"
        adj, fin = f"{2020 + yyyy}-{mm + 1:02d}-01", f"{2022 + yyyy}-{mm + 1:02d}-01"
        _contrato(c, f"{letra}{i}", empresa, adj, fin, organo=organo, adjudicado=adjudicado)
        _contrato(c, f"{letra}{i}-SIG", ganadora, f"{fin[:8]}20", organo=organo)
    return fiel


def _par(lic: str, *, fin: str, sucesor: str, fecha_sucesor: str) -> rl.ParRetencion:
    return rl.ParRetencion(
        licitacion_id=lic,
        sucesor_id=sucesor,
        empresa_id=1,
        organo="Organo A",
        fecha_fin=fin,
        fecha_sucesor=fecha_sucesor,
        label=1,
        features=dict.fromkeys(rl.FEATURE_COLUMNS_RETENCION, 1.0),
    )


def test_un_artefacto_anterior_se_sirve_con_sus_columnas():
    """Añadir features no puede tumbar la versión activa hasta que se reentrene."""
    recibidas = []

    class _Clf:
        def predict_proba(self, X):
            recibidas.append(X.shape)
            return np.array([[0.7, 0.3]] * len(X))

    columnas = list(rl.FEATURE_COLUMNS_RETENCION[:8])
    modelo = RetencionModel(clf=_Clf(), metadata={"feature_columns": columnas})
    par = _par("C1", fin="2025-01-01", sucesor="S1", fecha_sucesor="2025-02-01")

    assert modelo.predict_proba_retencion([par]) == [pytest.approx(0.3)]
    assert recibidas == [(1, 8)]


def test_la_validacion_no_entrena_con_desenlaces_que_aun_no_se_sabian():
    valid = [_par("V", fin="2025-01-01", sucesor="SV", fecha_sucesor="2024-12-01")]
    conocido = _par("OK", fin="2024-01-01", sucesor="S1", fecha_sucesor="2024-02-01")
    # Venció antes, pero su sucesora llegó con la validación empezada.
    tardio = _par("TARDE", fin="2024-06-01", sucesor="S2", fecha_sucesor="2025-03-01")
    # Comparte sucesora con el de validación: es el mismo desenlace.
    compartido = _par("MISMA", fin="2024-11-01", sucesor="SV", fecha_sucesor="2024-12-01")

    previos = [conocido, tardio, compartido]
    assert retencion_model_mod._conocidos_antes(previos, valid) == [conocido]


def test_con_la_base_vacia_ni_se_entrena_ni_se_mide_el_drift(db):
    assert entrenar()["status"] == "datos_insuficientes"
    assert comprobar_drift_baja()["status"] == "sin_datos"


@pytest.mark.parametrize(
    ("ece", "azar", "limite", "rechaza"),
    [
        (0.10, 0.20, 0.20, False),  # el azar lo explica
        (0.25, 0.20, 0.20, True),
        (0.10, 0.03, 0.08, True),  # con muchas filas manda el del RFC
    ],
)
def test_entrenar_rechaza_por_calibracion_solo_lo_que_no_explica_el_azar(
    db, monkeypatch, tmp_path, ece, azar, limite, rechaza
):
    monkeypatch.setattr(retencion_model_mod, "MIN_TRAIN_SAMPLES", 60)
    monkeypatch.setattr(retencion_model_mod, "_ece", lambda *_: ece)
    monkeypatch.setattr(retencion_model_mod, "_ece_por_azar", lambda *_: azar)
    with db.connect() as c:
        _sembrar_pares(c)

    resumen = entrenar(activar=False, model_path=tmp_path / "ret.pkl")

    assert resumen["ece_max"] == limite
    assert ("no están calibradas" in resumen["promotion_reason"]) is rechaza


def test_entrenar_y_puntuar_retencion(db, monkeypatch, tmp_path):
    from db.model_registry import activate_version, list_versions
    from services.competitive.renovaciones import proximas_renovaciones

    monkeypatch.setattr(retencion_model_mod, "MIN_TRAIN_SAMPLES", 60)
    with db.connect() as c:
        fiel = _sembrar_pares(c)
        _contrato(c, "FUTURO", fiel, _dia(-365), _dia(90), organo="Organo F1", adjudicado=92_000.0)

    resumen = entrenar(activar=False, model_path=tmp_path / "ret.pkl")

    assert resumen["status"] == "ok"
    assert {"brier", "ece", "promotion_reason"} <= resumen.keys()
    # El rival del gate es el mejor de los dos, y la mejora se mide contra él.
    rival = max(resumen["prevalencia"], resumen["pr_auc_baseline_antiguedad"])
    assert resumen["pr_auc_baseline"] == rival
    assert resumen["mejora_sobre_baseline"] == pytest.approx(resumen["pr_auc"] - rival, abs=2e-4)

    # Sin versión activa se sirve la línea base.
    assert score_predicciones_retencion()["status"] == "baseline"

    activate_version(MODEL_NAME, list_versions(MODEL_NAME)[0]["version"])
    stats = score_predicciones_retencion()

    assert stats["status"] == "ok" and stats["filas"] >= 1
    with db.connect() as c:
        retencion, riesgo, version = c.execute(
            "SELECT prob_retencion, riesgo_cambio, model_version FROM predicciones_retencion "
            "WHERE licitacion_id = 'FUTURO'"
        ).fetchone()
        anotadas = c.execute(
            "SELECT model_version FROM predicciones_retencion_historico "
            "WHERE licitacion_id = 'FUTURO' ORDER BY model_version"
        ).fetchall()
    assert retencion + riesgo == pytest.approx(1.0)
    assert version == 1
    # Lo que habría dicho la línea base queda anotado junto a lo servido: es contra
    # lo que se juzga a la activa cuando se renueve el contrato.
    assert [f[0] for f in anotadas] == [0, 1]
    assert stats["vigilancia"]["status"] == "sin_datos"

    # Un reentrenamiento se compara con la receta activa sobre los mismos pares.
    segundo = entrenar(model_path=tmp_path / "ret2.pkl")
    assert segundo["activado"] is False
    assert (segundo["version_activa"], segundo["mejora_sobre_activa"]) == (1, 0.0)
    assert segundo["pr_auc_activa"] == segundo["pr_auc"]

    # Repetir el batch no duplica.
    assert score_predicciones_retencion()["filas"] == stats["filas"]
    with db.connect() as c:
        total = c.execute("SELECT COUNT(*) FROM predicciones_retencion").fetchone()[0]
    assert total == stats["filas"]

    futuro = next(
        r for r in proximas_renovaciones(months_ahead=12) if r["licitacion_id"] == "FUTURO"
    )
    assert futuro["riesgo_cambio"] is not None
    assert futuro["retencion_model_version"] == 1


# ── Drift ────────────────────────────────────────────────────────────────────


def test_psi_detecta_cambio_de_distribucion():
    ref = [float(i % 100) for i in range(500)]
    assert _psi_detalle(ref, ref).valor == pytest.approx(0.0, abs=1e-6)
    assert _psi_detalle(ref, [v + 80 for v in ref]).valor > 0.25


def test_psi_no_da_falso_verde_cuando_los_bins_colapsan():
    """Si casi todo es 0, los cortes por cuantiles colapsan en un bin y el PSI da 0
    contra cualquier distribución: ``bins_ref`` es lo que delata que no distingue nada."""
    sin_resolucion = _psi_detalle([0.0] * 990 + [1.0] * 10, [40.0] * 300)

    assert sin_resolucion.valor == pytest.approx(0.0)
    assert sin_resolucion.bins_ref == 1

    # Con una cola que la referencia sí separa, la diferencia se ve.
    con_cola = [0.0] * 900 + [float(i % 9 + 1) for i in range(100)]
    visible = _psi_detalle(con_cola, [40.0] * 300)

    assert visible.bins_ref > 1
    assert visible.valor > 0.25
    assert visible.vacios > 0
