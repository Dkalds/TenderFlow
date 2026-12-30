"""Tests para GET /api/v1/licitaciones/{id}/prediccion-baja."""

from __future__ import annotations

import pytest

# ---------------------------------------------------------------------------
# Contrato de serialización (sin BD: solo el DTO)
#
# Los dos extremos se pisan entre sí y cada uno vive en un fichero distinto, así
# que se fijan juntos aquí. Al tipar la respuesta se emitían todos los campos
# con `null` y `"p50" not in data` dejó de cumplirse; al corregirlo con
# `exclude_none` se cayó `model_version` nulo y se rompió el subset que exige
# `test_ml_baja_model.py::test_api_prediccion_baja`. `exclude_unset` es el
# único que satisface ambos, y estos tests corren sin Postgres — el fallo se ve
# en el gate local, no diez minutos después en CI.
# ---------------------------------------------------------------------------


def _dump(data: dict) -> dict:
    """Serializa como lo hace la ruta (`response_model_exclude_unset=True`)."""
    from api.routes.predicciones import PrediccionBajaResult

    return PrediccionBajaResult(**data).model_dump(exclude_unset=True)


def test_serializacion_scoreada_expone_model_version_nulo():
    """`model_version` nulo = baseline histórico: significa algo, va en la respuesta."""
    out = _dump(
        {
            "licitacion_id": "ABIERTA",
            "p10": 0.1,
            "p50": 0.12,
            "p90": 0.2,
            "model_version": None,
            "computed_at": "2026-01-01",
            "serving": "baseline",
        }
    )
    assert {"p10", "p50", "p90", "model_version", "computed_at", "serving"} <= set(out)
    assert out["model_version"] is None


def test_serializacion_sin_estimacion_omite_el_bloque_de_prediccion():
    """Sin fila en predicciones_baja no hay p50 — ausente, no nulo."""
    out = _dump({"licitacion_id": "PRED004", "baja_real": 0.2, "importe_adjudicado": 40000})
    assert "p50" not in out
    assert "model_version" not in out
    assert out["baja_real"] == 0.2


def test_serializacion_scoreada_y_adjudicada_trae_los_dos_bloques():
    out = _dump(
        {
            "licitacion_id": "PRED003",
            "p10": 0.1,
            "p50": 0.12,
            "p90": 0.2,
            # Entero, como la columna: con "v3" este test fijaba un valor que la
            # BD no puede devolver y escondía que un int real daba 500. El
            # contrato lo publica como texto.
            "model_version": 3,
            "computed_at": "2026-01-01",
            "serving": "modelo",
            "baja_real": 0.12,
            "importe_adjudicado": 88000,
        }
    )
    assert out["p50"] == 0.12
    assert out["baja_real"] == 0.12
    assert out["model_version"] == "3"


def test_calibracion_comparte_cache_entre_usuarios(monkeypatch):
    """GET /predicciones/calibracion es global (user_scoped=False): dos usuarios comparten cálculo."""
    import asyncio

    import api.routes.predicciones as pred_mod
    from services.ml.calibration import CalibracionBajaDTO
    from shared.cache import reset_cache

    reset_cache("ml")
    llamadas = 0

    def _fake_calibracion(incluir_lote: bool = False) -> CalibracionBajaDTO:
        nonlocal llamadas
        llamadas += 1
        return CalibracionBajaDTO(
            estado="insuficiente",
            n_evaluadas=0,
            cobertura=None,
            cobertura_nominal=0.80,
            mae_p50=None,
            sesgo_p50=None,
            umbral_min_evaluadas=30,
        )

    monkeypatch.setattr(pred_mod, "calibracion_baja_dto", _fake_calibracion)

    async def _llamar():
        r1 = await pred_mod.get_calibracion_baja(
            incluir_lote=False, _ctx={"user_id": 1, "auth_method": "session"}
        )
        r2 = await pred_mod.get_calibracion_baja(
            incluir_lote=False, _ctx={"user_id": 2, "auth_method": "session"}
        )
        return r1, r2

    try:
        r1, r2 = asyncio.run(_llamar())
    finally:
        reset_cache("ml")

    assert llamadas == 1
    assert r1 is not None and r2 is not None


# ---------------------------------------------------------------------------
# Helpers de seed
# ---------------------------------------------------------------------------


def _seed_licitacion(id_externo: str, *, importe: float | None = None) -> None:
    import db.database as db_mod

    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, estado, importe, fecha_publicacion, fecha_extraccion) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (id_externo, "Test prediccion", "PUB", importe, "2026-01-01", "2026-01-01"),
        )


def _seed_adjudicacion(licitacion_id: str, importe_adjudicado: float) -> None:
    import db.database as db_mod

    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones "
            "(licitacion_id, nombre, importe_adjudicado, fecha_adjudicacion, fecha_extraccion) "
            "VALUES (%s, 'Empresa X', %s, '2026-02-01', '2026-02-01')",
            (licitacion_id, importe_adjudicado),
        )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_predicciones_no_existe(client, auth):
    """Licitacion inexistente → 404 (sin prediccion en batch)."""
    r = client.get("/api/v1/licitaciones/NO-EXISTE-999/prediccion-baja", headers=auth)
    assert r.status_code == 404
    assert "predicci" in r.json()["detail"].lower()


def test_predicciones_licitacion_existente_sin_batch(client, auth):
    """Licitacion creada pero batch aun no ha corrido → 404 (sin fila en predicciones_baja)."""
    _seed_licitacion("PRED001")
    r = client.get("/api/v1/licitaciones/PRED001/prediccion-baja", headers=auth)
    # La prediccion solo existe tras el batch nocturno; antes devuelve 404
    assert r.status_code == 404


def test_predicciones_sin_auth(client):
    """Sin cabecera de autenticacion → 401 o 403."""
    r = client.get("/api/v1/licitaciones/CUALQUIERA/prediccion-baja")
    assert r.status_code in (401, 403)


def test_predicciones_con_batch_seed(client, auth):
    """Si existe una fila en predicciones_baja → 200 con sus tres percentiles."""
    import db.database as db_mod

    _seed_licitacion("PRED002")

    # Insertar una prediccion manual simulando el batch
    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO predicciones_baja "
            "(licitacion_id, p10, p50, p90, computed_at) "
            "VALUES (%s,%s,%s,%s,%s)",
            ("PRED002", 0.05, 0.12, 0.20, "2026-01-01T00:00:00"),
        )

    r = client.get("/api/v1/licitaciones/PRED002/prediccion-baja", headers=auth)
    assert r.status_code == 200
    data = r.json()
    assert data["licitacion_id"] == "PRED002"
    assert (data["p10"], data["p50"], data["p90"]) == pytest.approx((0.05, 0.12, 0.20))


def test_predicciones_adjudicada_con_estimacion_previa(client, auth):
    """Adjudicada + fila previa en predicciones_baja → compara estimado vs real."""
    import db.database as db_mod

    _seed_licitacion("PRED003", importe=100_000)
    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO predicciones_baja "
            "(licitacion_id, p10, p50, p90, computed_at) "
            "VALUES (%s,%s,%s,%s,%s)",
            ("PRED003", 0.05, 0.12, 0.20, "2026-01-15T00:00:00"),
        )
    _seed_adjudicacion("PRED003", 88_000)  # baja real = 12%

    r = client.get("/api/v1/licitaciones/PRED003/prediccion-baja", headers=auth)
    assert r.status_code == 200
    data = r.json()
    assert data["p50"] == 0.12
    assert data["baja_real"] == pytest.approx(0.12)
    assert data["importe_adjudicado"] == 88_000


def test_predicciones_adjudicada_sin_estimacion_previa(client, auth):
    """Adjudicada sin fila en predicciones_baja (batch nunca corrió) → solo baja real."""
    _seed_licitacion("PRED004", importe=50_000)
    _seed_adjudicacion("PRED004", 40_000)  # baja real = 20%

    r = client.get("/api/v1/licitaciones/PRED004/prediccion-baja", headers=auth)
    assert r.status_code == 200
    data = r.json()
    assert "p50" not in data
    assert data["baja_real"] == pytest.approx(0.2)
    assert data["importe_adjudicado"] == 40_000


# ---------------------------------------------------------------------------
# GET /api/v1/predicciones/calibracion (plan Pliegos+RAG, F11)
# ---------------------------------------------------------------------------


def _sembrar_par_calibracion(lic_id, importe, baja_realizada, p10, p50, p90):
    import db.database as db_mod

    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, organo_contratacion, cpv, ccaa, "
            " importe, tipo_contrato, fuente, fecha_publicacion, fecha_extraccion) "
            "VALUES (%s, 'Lic', 'Organo A', '72000000', 'Madrid', %s, 'Servicios', "
            " 'placsp', '2026-01-01', CURRENT_TIMESTAMP)",
            (lic_id, importe),
        )
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
            " fecha_adjudicacion, n_ofertas_recibidas, fecha_extraccion) "
            "VALUES (%s, 'Empresa X', %s, '2026-03-01', 3, CURRENT_TIMESTAMP)",
            (lic_id, importe * (1 - baja_realizada)),
        )
        c.execute(
            "INSERT INTO predicciones_baja (licitacion_id, p10, p50, p90, model_version, "
            " computed_at) VALUES (%s, %s, %s, %s, 1, CURRENT_TIMESTAMP)",
            (lic_id, p10, p50, p90),
        )


@pytest.fixture(autouse=True)
def _reset_ml_cache():
    """@cache_response(namespace='ml') persiste entre tests (no depende de la
    BD que resetea tmp_db/api_db) -- sin esto, el segundo test vería el
    resultado cacheado del primero pese a haber sembrado datos distintos."""
    from shared.cache import reset_cache

    reset_cache("ml")
    yield
    reset_cache("ml")


def test_calibracion_sin_auth(client):
    r = client.get("/api/v1/predicciones/calibracion")
    assert r.status_code in (401, 403)


def test_calibracion_insuficiente_sin_datos(client, auth):
    r = client.get("/api/v1/predicciones/calibracion", headers=auth)
    assert r.status_code == 200
    data = r.json()
    assert data["estado"] == "insuficiente"
    assert data["n_evaluadas"] == 0
    assert data["cobertura"] is None


def test_calibracion_ok_con_datos_bien_calibrados(client, auth):
    for i in range(40):
        _sembrar_par_calibracion(f"CAL-OK-{i}", 100_000.0, 0.20, 0.10, 0.20, 0.30)

    r = client.get("/api/v1/predicciones/calibracion", headers=auth)
    assert r.status_code == 200
    data = r.json()
    assert data["estado"] == "ok"
    assert data["n_evaluadas"] == 40
    assert data["cobertura"] == pytest.approx(1.0)
    assert data["cobertura_nominal"] == pytest.approx(0.80)


def test_calibracion_degradado_con_intervalos_sobreconfiados(client, auth):
    for i in range(40):
        real = 0.05 if i % 2 == 0 else 0.40
        _sembrar_par_calibracion(f"CAL-DEG-{i}", 100_000.0, real, 0.19, 0.20, 0.21)

    r = client.get("/api/v1/predicciones/calibracion", headers=auth)
    assert r.status_code == 200
    assert r.json()["estado"] == "degradado"
