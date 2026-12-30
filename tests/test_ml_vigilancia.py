"""Activar y volver atrás sin una persona (``scheduler.jobs.ml_vigilancia``).

Contra Postgres: el registro, las predicciones y los desenlaces son reales. Solo
se simulan la Release de GitHub y, donde el modelo da igual, su carga.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from config import settings
from db.model_registry import (
    activate_version,
    anotar_vigilancia,
    deactivate,
    get_active,
    historial,
    list_versions,
    register_version,
)
from db.repositories.ml_dataset import MlDatasetRepository
from db.repositories.predicciones import PrediccionesRepository
from scheduler.jobs import ml_predicciones as job
from scheduler.jobs.ml_vigilancia import revisar_modelos
from services.ml import vigilancia
from services.ml.retencion_labels import Desenlace
from tests.test_ml_baja_model import _entrenar_barato, _insertar_abierta, _sembrar_historico

BAJA, RETENCION = "baja_model", "retencion_model"


def _sha(version: int) -> str:
    return f"{version:02d}" * 32


@pytest.fixture()
def db(tmp_db):
    db_mod, _ = tmp_db
    return db_mod


@pytest.fixture()
def alertas(monkeypatch) -> list[str]:
    """Títulos de los avisos que pasarían el filtro de nivel de producción."""
    from observability import alerts

    titulos: list[str] = []

    def notify(level: str, title: str, body: str = "", **_kw: object) -> str:
        if alerts._LEVEL_NAMES[level] < alerts._min_level():
            return "suprimida_nivel"
        titulos.append(title)
        return "enviada"

    monkeypatch.setattr(settings, "ALERT_MIN_LEVEL", "warn")
    monkeypatch.setattr(alerts, "notify", notify)
    return titulos


@pytest.fixture()
def release(monkeypatch) -> dict[str, str]:
    """Assets publicados en ``ml-models`` (nombre → sha256); vacío, la API no responde."""
    assets: dict[str, str] = {}

    def leer() -> list[dict[str, Any]]:
        if not assets:
            return []
        publicados = [
            {"id": i, "name": n, "digest": f"sha256:{s}"}
            for i, (n, s) in enumerate(assets.items(), start=1)
        ]
        return [{"id": 1, "tag_name": "ml-models", "assets": publicados}]

    monkeypatch.setattr("services.ml.model_artifacts.fetch_model_releases", leer)
    monkeypatch.setattr("scheduler.jobs.ml_training_run._ESPERA_VERIFICACION_SEGUNDOS", 0.0)
    return assets


@pytest.fixture()
def cargables(monkeypatch) -> dict[int, Exception]:
    """La carga del artefacto, simulada; una versión que esté aquí lanza su error."""
    fallos: dict[int, Exception] = {}

    def cargar(_nombre: str, version: int) -> Path:
        if version in fallos:
            raise fallos[version]
        return Path("modelo.pkl")

    monkeypatch.setattr(job, "cargar_version", cargar)
    return fallos


def _registrar(
    release: dict[str, str],
    nombre: str,
    *,
    activa: bool = False,
    sirvio: bool = False,
    publicada: bool = True,
    **metricas,
) -> int:
    """``sirvio``: la activó la revisión, y queda anotado, antes de que llegara otra."""
    version = len(list_versions(nombre)) + 1
    asset = f"{nombre}-{version}.pkl"
    metricas = {"promocionable": True, "promotion_reason": f"pasa v{version}", **metricas}
    register_version(
        name=nombre, path=asset, sha256=_sha(version), metrics=metricas, activate=activa
    )
    if sirvio:
        activate_version(nombre, version, por="auto:gate_superado")
    if publicada:
        release[asset] = _sha(version)
    return version


def _activa(nombre: str = BAJA) -> int | None:
    fila = get_active(nombre)
    return fila["version"] if fila else None


def _comparacion(alternativa: int, activa: float, otra: float, *, n: int = 200, ee: float = 0.001):
    return {
        "alternativa": alternativa,
        "n": n,
        "perdida_activa": activa,
        "perdida_alternativa": otra,
        "error_estandar": ee,
    }


def _medida(*comparaciones: dict[str, Any], hace_dias: int = 1) -> dict[str, Any]:
    dia = date.today() - timedelta(days=hace_dias)
    return {"en": dia.isoformat(), "comparaciones": list(comparaciones)}


# ── Activar ──────────────────────────────────────────────────────────────────


def test_activa_la_candidata_publicada_y_deja_escrito_quien_y_por_que(
    db, release, cargables, alertas
):
    _registrar(release, BAJA, activa=True)
    _registrar(release, BAJA, version_activa=1, mejora_sobre_activa=0.04)

    resumen = revisar_modelos()

    assert _activa() == 2 and resumen["baja_model"].startswith("activada: v2")
    v2, v1 = list_versions(BAJA)
    assert [(a["accion"], a["por"], a["motivo"]) for a in historial(v2)] == [
        ("activada", "auto:gate_superado", "pasa v2")
    ]
    assert [a["accion"] for a in historial(v1)] == ["sustituida"]
    assert alertas == ["baja_model: activada la v2"]

    assert revisar_modelos()["baja_model"].startswith("sin_cambios")
    assert _activa() == 2 and len(alertas) == 1


def test_no_activa_lo_que_la_release_no_publica(db, release, cargables, alertas):
    _registrar(release, BAJA, activa=True)
    _registrar(release, BAJA, publicada=False, version_activa=1, mejora_sobre_activa=0.04)

    assert revisar_modelos()["baja_model"].startswith("avisada")
    assert _activa() == 1

    release["baja_model-2.pkl"] = _sha(2)
    revisar_modelos()
    assert _activa() == 2, "publicada después, la recoge la pasada siguiente"


@pytest.mark.parametrize(
    "metricas",
    [
        {"promocionable": False, "version_activa": 1, "mejora_sobre_activa": 0.04},
        {"version_activa": 1, "mejora_sobre_activa": -0.004},
        {"comparacion_activa": "artefacto_irresoluble"},
        {"version_activa": 7, "mejora_sobre_activa": 0.04},
        {},
    ],
    ids=["no pasó el gate", "peor", "sin comparar", "comparada con otra", "sin nada"],
)
def test_no_activa_sin_saber_que_no_es_peor_que_la_activa(
    db, release, cargables, alertas, metricas
):
    _registrar(release, BAJA, activa=True)
    _registrar(release, BAJA, **metricas)

    assert revisar_modelos()["baja_model"].startswith("sin_cambios")
    assert _activa() == 1 and alertas == []


@pytest.mark.parametrize(
    ("pr_auc", "hasta", "esperada"),
    [(0.43, "2025-07-02", 1), (0.47, "2025-07-02", 2), (0.47, "2025-09-30", 1)],
    ids=["dentro de la dispersión", "la supera", "otra ventana"],
)
def test_una_candidata_antigua_se_juzga_por_sus_metricas_registradas(
    db, release, cargables, alertas, pr_auc, hasta, esperada
):
    """Se registró antes de que el entrenamiento la comparara con la activa."""
    comun = {"valid_desde": "2025-03-29", "pr_auc_std_folds": 0.045}
    _registrar(release, RETENCION, activa=True, pr_auc=0.41, valid_hasta="2025-07-02", **comun)
    _registrar(release, RETENCION, pr_auc=pr_auc, valid_hasta=hasta, **comun)

    revisar_modelos()

    assert _activa(RETENCION) == esperada


def test_apagado_no_toca_nada(db, release, cargables, alertas, monkeypatch):
    _registrar(release, BAJA)
    monkeypatch.setattr(settings, "ML_PRED_AUTO_ACTIVATE", False)

    assert revisar_modelos() == {"status": "desactivado"}
    assert _activa() is None


def test_un_fallo_con_un_modelo_no_impide_revisar_el_otro(db, release, cargables, alertas):
    _registrar(release, BAJA, activa=True)
    cargables[1] = RuntimeError("disco lleno")
    _registrar(release, RETENCION)
    _registrar(release, RETENCION)

    resumen = revisar_modelos()

    assert resumen["status"] == "error" and resumen["baja_model"] == "error: disco lleno"
    assert _activa(RETENCION) == 2
    assert job.revisar_cli() == 1


# ── Volver atrás ─────────────────────────────────────────────────────────────


def test_vuelve_a_la_anterior_y_no_oscila(db, release, cargables, alertas):
    _registrar(release, BAJA, activa=True)
    _registrar(release, BAJA, version_activa=1, mejora_sobre_activa=0.04)
    revisar_modelos()
    anotar_vigilancia(BAJA, 2, _medida(_comparacion(0, 0.12, 0.11), _comparacion(1, 0.12, 0.08)))

    assert revisar_modelos()["baja_model"].startswith("revertida: v2 retirada, se sirve la v1")
    assert _activa() == 1
    v2 = list_versions(BAJA)[0]
    assert historial(v2)[-1]["accion"] == "retirada"
    assert historial(v2)[-1]["por"] == "auto:empeora"
    assert "200 desenlaces reales" in historial(v2)[-1]["motivo"]

    # La v2 sigue siendo promocionable, publicada y «mejor que la v1» en su gate.
    revisar_modelos()
    assert _activa() == 1

    # De ahí solo se sale con una versión entrenada después.
    _registrar(release, BAJA, version_activa=1, mejora_sobre_activa=0.02)
    revisar_modelos()
    assert _activa() == 3


def test_no_se_vuelve_a_una_que_nunca_llego_a_servir(db, release, cargables, alertas):
    """La v2 pasó su gate y suspendió después, en sombra: nadie la activó."""
    _registrar(release, BAJA, sirvio=True)
    _registrar(release, BAJA)
    _registrar(release, BAJA, activa=True)
    anterior = vigilancia.version_anterior(list_versions(BAJA))
    assert anterior is not None
    assert anterior["version"] == 1


@pytest.mark.parametrize("caso", ["gana el baseline", "la anterior no está publicada"])
def test_sin_anterior_que_valga_se_sirve_el_baseline(db, release, cargables, alertas, caso):
    _registrar(release, BAJA, sirvio=True, publicada=caso == "gana el baseline")
    _registrar(release, BAJA, activa=True)
    v1 = 0.13 if caso == "gana el baseline" else 0.08
    anotar_vigilancia(BAJA, 2, _medida(_comparacion(0, 0.12, 0.09), _comparacion(1, 0.12, v1)))

    assert "se sirve el baseline" in str(revisar_modelos()["baja_model"])
    assert _activa() is None
    revisar_modelos()
    assert _activa() is None, "la v1 es anterior a una retirada: no se reactiva sola"


def test_con_github_caido_no_se_cambia_la_activa_por_un_baseline_peor(
    db, release, cargables, alertas
):
    _registrar(release, BAJA, sirvio=True)
    _registrar(release, BAJA, activa=True)
    anotar_vigilancia(BAJA, 2, _medida(_comparacion(0, 0.12, 0.30), _comparacion(1, 0.12, 0.08)))
    publicados = dict(release)

    release.clear()  # la API de Releases no responde
    assert "se reintenta" in str(revisar_modelos()["baja_model"])
    assert _activa() == 2 and historial(list_versions(BAJA)[0]) == []

    release.update(publicados)
    revisar_modelos()
    assert _activa() == 1


def test_si_la_que_gana_no_se_puede_servir_no_se_cae_a_un_baseline_peor(
    db, release, cargables, alertas
):
    _registrar(release, BAJA, sirvio=True, publicada=False)
    _registrar(release, BAJA, activa=True)
    anotar_vigilancia(BAJA, 2, _medida(_comparacion(0, 0.12, 0.30), _comparacion(1, 0.12, 0.08)))

    assert revisar_modelos()["baja_model"].startswith("avisada")
    assert _activa() == 2 and alertas == ["baja_model v2 debería retirarse"]

    # Que la activa tenga un problema no cierra el paso a una más nueva y mejor.
    _registrar(release, BAJA, version_activa=2, mejora_sobre_activa=0.04)
    revisar_modelos()
    assert _activa() == 3


def test_no_se_retira_porque_gane_una_version_a_la_que_no_se_puede_volver(
    db, release, cargables, alertas
):
    """El histórico de retención no se limpia: guarda también la v1, retirada."""
    _registrar(release, RETENCION, activa=True)
    deactivate(RETENCION, por="auto:empeora")
    _registrar(release, RETENCION, activa=True)
    medida = _medida(_comparacion(0, 0.22, 0.60), _comparacion(1, 0.22, 0.01))
    anotar_vigilancia(RETENCION, 2, medida)

    assert revisar_modelos()["retencion_model"].startswith("sin_cambios")
    assert _activa(RETENCION) == 2


def test_no_retira_una_version_que_nadie_juzgo(db, release, cargables, alertas, monkeypatch):
    """Alguien activa la v2 mientras la revisión decide sobre la v1."""
    _registrar(release, BAJA, activa=True)
    _registrar(release, BAJA, promocionable=False)
    anotar_vigilancia(BAJA, 1, _medida(_comparacion(0, 0.12, 0.08)))
    juzgar = vigilancia.fijada_a_mano

    def juzgar_y_que_alguien_active(version):
        fijada = juzgar(version)
        activate_version(BAJA, 2)
        return fijada

    monkeypatch.setattr(vigilancia, "fijada_a_mano", juzgar_y_que_alguien_active)

    assert "durante la revisión" in str(revisar_modelos()["baja_model"])
    assert _activa() == 2 and alertas == []


def test_no_activa_encima_de_un_cambio_hecho_entretanto(
    db, release, cargables, alertas, monkeypatch
):
    _registrar(release, BAJA, activa=True)
    _registrar(release, BAJA, version_activa=1, mejora_sobre_activa=0.04)

    def cargar(_nombre: str, version: int) -> Path:
        if version == 2:
            deactivate(BAJA)
        return Path("modelo.pkl")

    monkeypatch.setattr(job, "cargar_version", cargar)

    assert revisar_modelos()["baja_model"].startswith("sin_cambios")
    assert _activa() is None and alertas == []


@pytest.mark.parametrize(
    "medida",
    [
        _medida(_comparacion(0, 0.12, 0.08, n=99)),
        _medida(_comparacion(0, 0.12, 0.08, ee=0.02)),
        _medida(_comparacion(0, 0.1002, 0.1000, ee=0.00001)),
        _medida(_comparacion(0, 0.12, 0.08), hace_dias=30),
    ],
    ids=["pocos desenlaces", "dentro del azar", "diferencia sin importancia", "medida vieja"],
)
def test_no_revierte_sin_pruebas(db, release, cargables, alertas, medida):
    _registrar(release, BAJA, activa=True)
    anotar_vigilancia(BAJA, 1, medida)

    assert revisar_modelos()["baja_model"].startswith("sin_cambios")
    assert _activa() == 1


def test_retira_la_que_aprendio_otra_etiqueta(db, release, cargables, alertas):
    """El caso de retención tras corregir la etiqueta: la última versión no pasa su
    gate, pero su prevalencia dice que la activa y la v2 predicen otro evento."""
    comun = {"valid_desde": "2025-03-29", "valid_hasta": "2025-07-02", "n_valid": 808}
    _registrar(release, RETENCION, activa=True, prevalencia=0.19, pr_auc=0.41, **comun)
    _registrar(release, RETENCION, prevalencia=0.18, pr_auc=0.60, **comun)
    _registrar(release, RETENCION, promocionable=False, prevalencia=0.64, n_valid=106)

    assert "se sirve el baseline" in str(revisar_modelos()["retencion_model"])
    assert historial(list_versions(RETENCION)[2])[-1]["por"] == "auto:objetivo_cambiado"
    # Y la v2, promocionable pero de la etiqueta vieja, tampoco entra.
    assert "aprendió otro objetivo" in str(revisar_modelos()["retencion_model"])
    assert _activa(RETENCION) is None


def test_un_entrenamiento_anomalo_no_retira_para_siempre(db, release, cargables, alertas):
    _registrar(release, RETENCION, activa=True, prevalencia=0.64, n_valid=800)
    _registrar(release, RETENCION, promocionable=False, prevalencia=0.05, n_valid=60)
    revisar_modelos()
    assert _activa(RETENCION) == 1, "60 pares no bastan para juzgar a la activa"

    _registrar(release, RETENCION, promocionable=False, prevalencia=0.30, n_valid=106)
    revisar_modelos()
    revisar_modelos()
    assert _activa(RETENCION) is None

    # El siguiente tampoco pasa su gate, pero desmiente al anterior.
    _registrar(release, RETENCION, promocionable=False, prevalencia=0.62, n_valid=800)
    revisar_modelos()
    assert _activa(RETENCION) == 1


def test_la_que_vuelve_a_poder_servirse_sustituye_a_la_anterior(db, release, cargables, alertas):
    """Es la v8 de baja: al entrenar no se pudo comparar con la que servía."""
    _registrar(release, BAJA, sirvio=True)
    _registrar(release, BAJA, activa=True, comparacion_activa="error: ModuleNotFoundError")
    cargables[2] = job.ActivacionRechazada("layout de features distinto")
    revisar_modelos()
    assert _activa() == 1

    cargables.clear()
    revisar_modelos()
    assert _activa() == 2


def test_la_que_no_se_puede_servir_se_retira_y_vuelve_cuando_se_puede(
    db, release, cargables, alertas
):
    _registrar(release, BAJA, activa=True)
    cargables[1] = job.ActivacionRechazada("layout de features distinto")
    revisar_modelos()
    assert _activa() is None

    cargables.clear()
    revisar_modelos()
    assert _activa() == 1


def test_con_github_caido_no_se_retira_nada(db, release, cargables, alertas):
    _registrar(release, BAJA, activa=True)
    cargables[1] = job.ArtefactoNoResuelto("no se encuentra")

    release.clear()  # la API no responde: nada dice que el artefacto no exista
    assert revisar_modelos()["baja_model"].startswith("sin_cambios")
    assert _activa() == 1

    release["otro-modelo.pkl"] = "00" * 32
    revisar_modelos()
    assert _activa() is None, "la Release se lee y no publica el artefacto"


def test_lo_que_una_persona_reactiva_no_se_vuelve_a_retirar(db, release, cargables, alertas):
    _registrar(release, BAJA, activa=True)
    anotar_vigilancia(BAJA, 1, _medida(_comparacion(0, 0.12, 0.08)))
    revisar_modelos()
    assert _activa() is None

    activate_version(BAJA, 1)
    assert revisar_modelos()["baja_model"].startswith("avisada: v1 activada a mano")
    assert _activa() == 1
    assert alertas[-1] == "baja_model v1 debería retirarse"


def test_lo_que_una_persona_activa_no_se_retira_ni_la_primera_vez(db, release, cargables, alertas):
    _registrar(release, RETENCION, prevalencia=0.19, n_valid=800)
    _registrar(release, RETENCION, promocionable=False, prevalencia=0.64, n_valid=106)
    activate_version(RETENCION, 1)

    assert revisar_modelos()["retencion_model"].startswith("avisada: v1 activada a mano")
    assert _activa(RETENCION) == 1


def test_lo_que_una_persona_retira_no_se_reactiva_solo(db, release, cargables, alertas):
    _registrar(release, BAJA, activa=True)
    deactivate(BAJA)

    revisar_modelos()

    assert _activa() is None
    apunte = historial(list_versions(BAJA)[0])[-1]
    assert (apunte["accion"], apunte["por"]) == ("retirada", "manual")


def test_lo_retirado_desde_la_operacion_manual_tampoco_se_reactiva(db, release, cargables, alertas):
    """``activar-predictivo`` con ``modelo:base``: lo firma una persona, no la revisión."""
    _registrar(release, BAJA, activa=True)
    assert job.activar_cli([f"{BAJA}:base", "--aplicar"]) == 0

    revisar_modelos()

    assert _activa() is None


# ── Medir contra la realidad ─────────────────────────────────────────────────


def _adjudicar(c: Any, licitacion_id: str, baja: float) -> None:
    c.execute(
        "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
        " fecha_adjudicacion, n_ofertas_recibidas, fecha_extraccion) "
        "VALUES (%s, 'E', %s, '2026-07-01', 3, CURRENT_TIMESTAMP)",
        (licitacion_id, 300_000 * (1 - baja)),
    )


def test_la_baja_activa_se_compara_sobre_los_expedientes_que_sirvio(db):
    ids = [f"AB-{i}" for i in range(4)]
    with db.connect() as c:
        for lic in ids:
            _insertar_abierta(c, lic)
        for lic in ids[:3]:  # AB-3 sigue abierta
            _adjudicar(c, lic, 0.20)
    register_version(name=BAJA, path="a.pkl", sha256="aa")
    register_version(name=BAJA, path="b.pkl", sha256="bb", activate=True)
    repo = PrediccionesRepository()
    # AB-2 la sirvió el baseline: no dice nada de la v2.
    servidas = {"AB-0": (0.30, 2), "AB-1": (0.24, 2), "AB-2": (0.99, None), "AB-3": (0.99, 2)}
    repo.guardar_baja(
        [(lic, None, 0.0, p50, 1.0, v, "t", None) for lic, (p50, v) in servidas.items()]
    )
    for version, p50 in ((0, 0.10), (1, 0.21), (3, 0.20)):
        repo.guardar_baja_sombra(
            [(lic, 0.0, p50, 1.0, None) for lic in ids],
            model_version=version,
            computed_at="t",
            conservar=(0, 1, 3),
        )

    base, anterior = MlDatasetRepository().comparacion_baja_servida(2)

    assert (base["alternativa"], base["n"]) == (0, 2)
    assert base["perdida_activa"] == pytest.approx(0.07)
    assert base["perdida_alternativa"] == pytest.approx(0.10)
    # Diferencias emparejadas 0,00 y -0,06: desviación 0,0424 entre √2.
    assert base["error_estandar"] == pytest.approx(0.03)
    assert anterior["alternativa"] == 1
    assert anterior["perdida_alternativa"] == pytest.approx(0.01)
    # El resumen del candidato sigue viendo solo al candidato.
    (candidato,) = MlDatasetRepository().calibracion_baja_sombra()
    assert candidato["model_version"] == 3

    assert vigilancia.medir_baja() == {"status": "sin_datos", "version": 2, "n": 2}
    guardada = list_versions(BAJA)[0]["metrics"]["vigilancia"]
    assert guardada["en"] == date.today().isoformat()
    assert [c["alternativa"] for c in guardada["comparaciones"]] == [0, 1]


def test_la_retencion_se_compara_con_lo_predicho_antes_de_la_sucesora(db):
    n = 120
    with db.connect() as c:
        c.executemany(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, fecha_extraccion) "
            "VALUES (%s, 'x', 'placsp', CURRENT_TIMESTAMP)",
            [(f"L{i}",) for i in range(n)],
        )
    desenlaces = [Desenlace(f"L{i}", 1, "2027-06-01", int(i % 3 > 0)) for i in range(n)]
    register_version(name=RETENCION, path="a.pkl", sha256="aa", activate=True)

    def registrar(version: int | None, proba: float, dia: str, ids: range = range(n)) -> None:
        PrediccionesRepository().registrar_retencion(
            [(f"L{i}", 1, proba, 1 - proba, version, f"{dia}T04:00:00+00:00") for i in ids]
        )

    # La activa dice 0,17 de un evento que pasa dos de cada tres veces.
    registrar(1, 0.17, "2027-01-01")
    registrar(None, 0.65, "2027-01-01", range(110))
    # El mismo día de la sucesora ya no es una predicción.
    registrar(None, 1.0, "2027-06-01", range(110, n))

    (comparacion,) = vigilancia.comparar_retencion(1, desenlaces)
    assert (comparacion["alternativa"], comparacion["n"]) == (0, 110)
    assert comparacion["perdida_activa"] > comparacion["perdida_alternativa"]
    assert vigilancia.medir_retencion(1, desenlaces)["status"] == "warn"


def test_de_entrenar_a_servir_sin_que_nadie_active(db, release, alertas, monkeypatch, tmp_path):
    """El recorrido entero con un modelo de verdad: entrenar registra sin activar,
    la revisión espera a la Release, y al servir el modelo se guarda en sombra lo
    que habría dicho el baseline."""
    from services.ml.baja_model import entrenar
    from services.ml.scoring import score_predicciones_baja

    _entrenar_barato(monkeypatch)
    with db.connect() as c:
        _sembrar_historico(c)
        _insertar_abierta(c, "AB-1")
    resumen = entrenar(model_path=tmp_path / "baja.pkl")
    assert resumen["activado"] is False and _activa() is None
    # Lo que decide el gate con datos sintéticos es ruido: se fija aquí.
    with db.connect() as c:
        c.execute(
            "UPDATE model_versions SET metrics_json = "
            '\'{"promocionable": true, "promotion_reason": "pasa"}\''
        )

    release["otro-modelo.pkl"] = "00" * 32
    revisar_modelos()
    assert _activa() is None

    fila = list_versions(BAJA)[0]
    release[fila["path"].rsplit("/", 1)[-1]] = fila["sha256"]
    revisar_modelos()
    assert _activa() == 1

    assert score_predicciones_baja()["serving"] == "modelo"
    with db.connect() as c:
        sombra = c.execute(
            "SELECT licitacion_id, model_version FROM predicciones_baja_sombra"
        ).fetchall()
    assert [tuple(f) for f in sombra] == [("AB-1", 0)]
