"""Tests for db/model_registry.py — model version lifecycle."""

from __future__ import annotations

import pytest

from db.model_registry import (
    activate_version,
    active_model_summary,
    deactivate,
    feedbacks_since_last_train,
    get_active,
    list_active,
    list_versions,
    next_version,
    register_version,
)


@pytest.fixture(autouse=True)
def _bd(tmp_db):
    pass


def test_sin_versiones_registradas():
    assert get_active("m") is None
    assert next_version("m") == 1
    assert activate_version("m", 999) is False
    assert list_active() == []
    resumen = active_model_summary("m")
    assert resumen["active"] is None
    assert resumen["history"] == []


def test_registrar_activar_y_volver_atras():
    assert register_version(name="m", path="p1", sha256="a1", activate=True) == 1
    assert get_active("m")["is_active"] == 1
    register_version(name="m", path="p2", sha256="a2", activate=True)
    activa = get_active("m")
    assert (activa["version"], activa["path"]) == (2, "p2")

    assert activate_version("m", 1) is True

    assert get_active("m")["version"] == 1
    assert [v["version"] for v in list_versions("m")] == [2, 1]
    # Se numera desde el máximo, no desde la activa.
    assert next_version("m") == 3


def test_next_version_cuenta_las_versiones_inactivas():
    """Quien numera desde la versión activa empieza otra vez en 1 cuando no hay
    ninguna activa, y la fila que se inserta es la 2."""
    register_version(name="m", path="p1", sha256="a1")
    register_version(name="otro", path="q1", sha256="b1", activate=True)
    assert get_active("m") is None

    assert next_version("m") == 2
    assert register_version(name="m", path="p2", sha256="a2") == 2


def test_active_model_summary_composes_loop_state():
    """Versión activa + histórico + feedbacks (panel de active learning)."""
    register_version(name="sap", path="p1", sha256="s1", metrics={"f1": 0.80}, activate=True)
    register_version(name="sap", path="p2", sha256="s2", metrics={"f1": 0.88}, activate=True)

    summary = active_model_summary("sap")

    assert summary["name"] == "sap"
    assert summary["active"]["version"] == 2
    assert summary["active"]["metrics"]["f1"] == 0.88
    assert [h["version"] for h in summary["history"]] == [2, 1]
    assert summary["feedbacks_since_train"] == 0


def test_list_active_devuelve_la_activa_de_cada_modelo():
    """Lo que recorre el canary de artefactos: una fila por modelo, la activa."""
    register_version(name="a", path="p/a1.pkl", sha256="a1", activate=True)
    register_version(name="a", path="p/a2.pkl", sha256="a2", activate=True)
    register_version(name="b", path="p/b1.pkl", sha256="b1", activate=True)
    register_version(name="c", path="p/c1.pkl", sha256="c1")  # nunca activada

    assert [(f["name"], f["version"], f["path"], f["sha256"]) for f in list_active()] == [
        ("a", 2, "p/a2.pkl", "a2"),
        ("b", 1, "p/b1.pkl", "b1"),
    ]


def test_deactivate_deja_el_modelo_sin_version_activa():
    """Y no toca ni las filas del modelo ni la versión activa de los demás."""
    register_version(name="m", path="p1", sha256="a1", activate=True)
    register_version(name="otro", path="p2", sha256="a2", activate=True)

    assert deactivate("m") == 1

    assert get_active("m") is None
    assert len(list_versions("m")) == 1
    assert get_active("otro")["version"] == 1
    # Idempotente: sin versión activa no hay nada que tocar.
    assert deactivate("m") == 0


# ── Feedback desde el último entrenamiento ───────────────────────────────────


def _feedback(db, expediente: str, fecha: str | None = None, *, relevante: int = 1) -> None:
    with db.connect() as c:
        c.execute(
            "INSERT INTO ml_feedback (expediente, relevante, created_at) "
            "VALUES (%s, %s, COALESCE(%s::text, CURRENT_TIMESTAMP::text))",
            (expediente, relevante, fecha),
        )


def _entrenado_en(db, fecha: str) -> None:
    with db.connect() as c:
        c.execute("UPDATE model_versions SET trained_at = %s WHERE name = 'sap'", (fecha,))


def test_feedbacks_since_last_train(db):
    register_version(name="sap", path="p", sha256="s", activate=True)
    _feedback(db, "EXP-VIEJA", "2019-01-01T00:00:00")
    # Registrar fecha el entrenamiento: esa etiqueta ya la vio.
    assert feedbacks_since_last_train("sap") == 0

    _entrenado_en(db, "2020-01-01T00:00:00")
    _feedback(db, "EXP-001")
    _feedback(db, "EXP-002", relevante=0)

    assert feedbacks_since_last_train("sap") == 2


def test_feedbacks_desde_el_ultimo_registro_no_cuenta_lo_que_ya_vio_un_candidato(db):
    """Etiquetas viejas y un candidato posterior, inactivo: contando desde la versión
    activa (ninguna), el reentrenamiento se relanzaría cada semana con las mismas."""
    _feedback(db, "EXP-VIEJA", "2020-01-01T00:00:00")
    assert feedbacks_since_last_train("sap", desde_ultimo_registro=True) == 1

    register_version(name="sap", path="p", sha256="s")  # el gate lo rechazó
    _entrenado_en(db, "2021-01-01T00:00:00")
    assert feedbacks_since_last_train("sap") == 1
    assert feedbacks_since_last_train("sap", desde_ultimo_registro=True) == 0

    _feedback(db, "EXP-NUEVA", relevante=0)
    assert feedbacks_since_last_train("sap", desde_ultimo_registro=True) == 1
