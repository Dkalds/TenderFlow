"""Tests para scheduler.healthcheck.run_check."""

from __future__ import annotations

from datetime import UTC

import pytest

# ---------------------------------------------------------------------------
# Conteo de licitaciones: estimación del planner en vez de seq scan
# ---------------------------------------------------------------------------


class _FakeCursor:
    def __init__(self, fila):
        self._fila = fila

    def fetchone(self):
        return self._fila


class _FakeConn:
    """Conexión de mentira que responde a las dos consultas de _contar_licitaciones."""

    def __init__(self, reltuples, total=7):
        self._reltuples = reltuples
        self._total = total
        self.sqls: list[str] = []

    def execute(self, sql, *args):
        self.sqls.append(sql)
        if "reltuples" in sql:
            return _FakeCursor(None if self._reltuples is None else (self._reltuples,))
        return _FakeCursor((self._total,))


def test_contar_licitaciones_usa_la_estimacion_y_evita_el_seq_scan():
    """Regresión (2026-08): el COUNT(*) exacto tardaba 19,5 s con 1,3 M filas y
    acabó cruzando el statement_timeout de 30 s. Como es la primera consulta
    del bloque, el QueryCanceled tumbaba el healthcheck entero — el post-run
    del scraper diario moría con traceback en vez de reportar estado."""
    from db.healthcheck import contar_licitaciones as _contar_licitaciones

    conn = _FakeConn(reltuples=1_377_522)

    assert _contar_licitaciones(conn) == (1_377_522, True)
    assert not any("COUNT(*)" in sql for sql in conn.sqls)


def test_contar_licitaciones_cae_a_conteo_exacto_sin_analyze():
    """``reltuples`` vale -1 mientras nadie haya analizado la tabla (PG>=14)."""
    from db.healthcheck import contar_licitaciones as _contar_licitaciones

    conn = _FakeConn(reltuples=-1, total=7)

    assert _contar_licitaciones(conn) == (7, False)
    assert any("COUNT(*)" in sql for sql in conn.sqls)


def test_contar_licitaciones_cae_a_conteo_exacto_si_no_hay_fila_en_pg_class():
    from db.healthcheck import contar_licitaciones as _contar_licitaciones

    conn = _FakeConn(reltuples=None, total=7)

    assert _contar_licitaciones(conn) == (7, False)
    assert any("COUNT(*)" in sql for sql in conn.sqls)


# Necesita `licitaciones` recién creada (reltuples = -1, conteo exacto): con
# `truncate` la tabla se reutiliza y conserva la estimación del último ANALYZE.
@pytest.mark.schema_propio
def test_healthcheck_reporta_total_de_licitaciones(tmp_db):
    from datetime import datetime

    from db.database import connect

    now = datetime.now(UTC).isoformat()
    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs "
            "(run_id, started_at, ended_at, status) VALUES ('r1', %s, %s, 'ok')",
            (now, now),
        )
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) "
            "VALUES ('LIC-001', 'Contrato de prueba', %s)",
            (now,),
        )

    from scheduler.healthcheck import run_check

    result = run_check()

    # Tabla recién creada: la estimación no sirve todavía y se cuenta exacto.
    assert result["info"]["licitaciones_total"] == 1
    assert isinstance(result["info"]["licitaciones_total_estimado"], bool)

    # El helper compartido devuelve lo mismo por el camino de estimación.
    from db.database import count_licitaciones

    assert count_licitaciones(estimado=True) == 1
    assert count_licitaciones() == 1


def test_healthcheck_degrada_si_no_puede_medir_la_cobertura_de_empresas(tmp_db, monkeypatch):
    """El bloque de empresas es el más caro del informe (dos recorridos de
    `adjudicaciones`). Si revienta, el healthcheck tiene que seguir y reportar,
    no morir: los checks posteriores (kpi_snapshots, job_locks, ops_events)
    corren sobre la MISMA conexión y sin el rollback del except quedarían en
    InFailedSqlTransaction."""
    from datetime import datetime

    from db.database import connect

    now = datetime.now(UTC).isoformat()
    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs "
            "(run_id, started_at, ended_at, status) VALUES ('r1', %s, %s, 'ok')",
            (now, now),
        )
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) "
            "VALUES ('LIC-001', 'Contrato de prueba', %s)",
            (now,),
        )
        # Sin empresa_id: fuerza el recorrido de identidades sin resolver, que
        # es donde se llama a normalize_company.
        c.execute(
            "INSERT INTO adjudicaciones "
            "(licitacion_id, nombre, fecha_extraccion) VALUES ('LIC-001', 'Empresa', %s)",
            (now,),
        )

    def _explota(*_args, **_kwargs):
        raise RuntimeError("boom midiendo empresas")

    monkeypatch.setattr("services.normalization.normalize_company", _explota)

    from scheduler.healthcheck import run_check

    result = run_check()

    assert "empresa_resolution_no_medida" in result["warnings"]
    assert "boom" in result["info"]["empresa_resolution_error"]
    # El informe sobrevive: los checks que van DESPUÉS del bloque siguen ahí.
    assert "active_plane" in result["info"]
    assert "last_pipeline_run" in result["info"]
    assert {c["name"] for c in result["checks"]} >= {"db_readable", "empresa_resolution_coverage"}


def test_healthcheck_critical_without_runs(tmp_db):
    from scheduler.healthcheck import run_check

    result = run_check()
    assert result["status"] == "critical"
    assert "sin_runs_registrados" in result["errors"]


def _con_fuentes_frescas() -> None:
    """Registra un run exitoso reciente por cada fuente del inventario (S2.3).

    Desde S2.3 «sano» ya no es «hubo una extracción global reciente»: el
    informe cruza ``scraper.connectors.REGISTERED_SOURCES`` con
    ``source_ingestion_health`` y una fuente obligatoria sin registro degrada.
    Un schema de test recién migrado no tiene ninguna fila, así que sembrar
    solo el ``extraction_run`` describe un sistema en el que seis de las siete
    fuentes no han corrido nunca — que es exactamente el estado que el check
    existe para delatar (seis conectores corren con ``continue-on-error: true``
    y el carril PLACSP mantiene fresco el run global por su cuenta).

    Por eso el test siembra la salud por fuente en vez de ablandar el umbral:
    en producción los siete conectores escriben aquí en cada pasada de 4 h
    (``run_connector`` → ``SourceHealthRepository.mark_completed``), así que
    exigirlo no es una condición artificial de test.
    """
    from datetime import datetime

    from db.repositories.source_health import SourceHealthRepository
    from scraper.connectors import REGISTERED_SOURCES

    repo = SourceHealthRepository()
    for fuente in REGISTERED_SOURCES:
        repo.mark_completed(
            source=fuente.source_id,
            status="success",
            fetched=1,
            parsed=1,
            discarded=0,
            errors=0,
            # Leer un aviso deja cursor; sin él la fuente «nunca produjo» y avisa.
            cursor_value=datetime.now(UTC).isoformat(),
        )


def test_healthcheck_healthy_after_successful_run(tmp_db):
    """Sano de verdad: extracción reciente Y todas las fuentes dentro de su SLA."""
    from services.extraction_runs import record_run

    with record_run("run-ok") as m:
        m.months_attempted = 1
        m.months_ok = 1
    _con_fuentes_frescas()

    from scheduler.healthcheck import run_check

    result = run_check()
    assert result["status"] == "healthy", result
    assert {"name": "fuentes_frescas", "ok": True} in result["checks"]
    assert result["info"]["fuentes_frescura"]["atrasadas"] == []
    assert result["info"]["fuentes_frescura"]["sin_registro"] == []


def _error_de_frontend(veces: int) -> None:
    from db.repositories.client_errors import registrar

    for _ in range(veces):
        registrar(
            mensaje="TypeError: Cannot read properties of undefined (reading 'map')",
            ruta="/radar",
            origen="onerror",
            build="abc1234",
        )


def test_un_error_de_frontend_que_se_repite_degrada_un_sistema_sano(tmp_db):
    """``client_errors`` se escribía y solo la leía la purga: ahora llega al informe."""
    from services.extraction_runs import record_run

    with record_run("run-ok") as m:
        m.months_attempted = 1
        m.months_ok = 1
    _con_fuentes_frescas()
    _error_de_frontend(veces=3)

    from scheduler.healthcheck import run_check

    result = run_check()

    assert result["status"] == "degraded", result
    assert result["warnings"] == ["client_errors_activos:1"]
    assert {"name": "client_errors_sin_actividad", "ok": False} in result["checks"]
    assert result["info"]["client_errors"]["top"][0]["ocurrencias"] == 3
    assert result["info"]["client_errors_top"].endswith("/radar · 3 veces")


def test_un_error_de_frontend_suelto_no_degrada(tmp_db):
    """Una sola ocurrencia —una extensión, un corte de red— no es una regresión."""
    from services.extraction_runs import record_run

    with record_run("run-ok") as m:
        m.months_attempted = 1
        m.months_ok = 1
    _con_fuentes_frescas()
    _error_de_frontend(veces=1)

    from scheduler.healthcheck import run_check

    result = run_check()

    assert result["status"] == "healthy", result
    assert {"name": "client_errors_sin_actividad", "ok": True} in result["checks"]


def test_un_error_de_frontend_que_dejo_de_ocurrir_no_degrada(tmp_db):
    """Activo es «sigue pasando»: lo de hace dos días ya no despierta a nadie."""
    from datetime import datetime, timedelta

    from db.database import connect
    from services.extraction_runs import record_run

    with record_run("run-ok") as m:
        m.months_attempted = 1
        m.months_ok = 1
    _con_fuentes_frescas()
    _error_de_frontend(veces=5)
    anteayer = (datetime.now(UTC) - timedelta(hours=49)).isoformat()
    with connect() as c:
        c.execute("UPDATE client_errors SET ultima_vez = %s", (anteayer,))

    from scheduler.healthcheck import run_check

    assert run_check()["status"] == "healthy"


def test_una_fuente_muerta_degrada_aunque_la_pasada_global_este_fresca(tmp_db):
    """El motivo entero de S2.3, extremo a extremo.

    PLACSP mantiene fresco el ``extraction_run`` global —es el carril de cada
    4 h— mientras cualquiera de las otras seis fuentes lleva semanas parada:
    sus steps corren con ``continue-on-error: true``, así que tampoco ponen el
    job en rojo. Antes de S2.3 ese estado salía ``healthy``.
    """
    from datetime import datetime, timedelta
    from unittest.mock import patch

    from db.database import connect
    from services.extraction_runs import record_run

    with record_run("run-ok-fuentes") as m:
        m.months_attempted = 1
        m.months_ok = 1
    _con_fuentes_frescas()

    # 10 días sin ingerir; el umbral de galicia_rss es 168 h (una semana).
    with connect() as c:
        c.execute(
            "UPDATE source_ingestion_health SET last_success_at = %s WHERE source = %s",
            ((datetime.now(UTC) - timedelta(days=10)).isoformat(), "galicia_rss"),
        )

    from scheduler.healthcheck import run_check

    # `notify` se parchea porque el check avisa por email al detectar el
    # problema; lo que se prueba aquí es el informe, no el transporte.
    with patch("scheduler.healthcheck.notify"):
        result = run_check()

    assert result["status"] == "degraded"
    assert "fuente_atrasada:galicia_rss" in result["warnings"]
    assert {"name": "fuentes_frescas", "ok": False} in result["checks"]
    # El check global sigue verde: es justo el punto ciego que S2.3 cierra.
    assert {"name": "last_run_fresh", "ok": True} in result["checks"]


def test_healthcheck_degraded_when_last_run_stale(tmp_db):
    from datetime import datetime, timedelta

    from db.database import connect

    old = (datetime.now(UTC) - timedelta(days=5)).isoformat()
    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs "
            "(run_id, started_at, ended_at, duration_ms, status, "
            " months_attempted, months_ok) "
            "VALUES ('r-old', %s, %s, 1000, 'ok', 1, 1)",
            (old, old),
        )

    from scheduler.healthcheck import run_check

    result = run_check(freshness_hours=36)
    assert result["status"] == "degraded"
    assert any(w.startswith("last_run_stale") for w in result["warnings"])


def test_healthcheck_critico_si_la_ultima_ingesta_fallo(tmp_db):
    """Reciente no basta: una ingesta que acabó en error es crítica."""
    from datetime import datetime

    from db.database import connect

    ahora = datetime.now(UTC).isoformat()
    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs "
            "(run_id, started_at, ended_at, duration_ms, status, "
            " months_attempted, months_ok) "
            "VALUES ('r-error', %s, %s, 1000, 'error', 1, 0)",
            (ahora, ahora),
        )

    from scheduler.healthcheck import run_check

    result = run_check(freshness_hours=36)
    assert result["status"] == "critical"
    assert "last_run_failed:r-error" in result["errors"]
    assert {"name": "last_run_fresh", "ok": False} in result["checks"]


def test_healthcheck_degraded_when_dlq_above_threshold(tmp_db):
    from datetime import datetime

    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs "
            "(run_id, started_at, ended_at, status) VALUES "
            "('r1', %s, %s, 'ok')",
            (datetime.now(UTC).isoformat(), datetime.now(UTC).isoformat()),
        )
        for i in range(6):
            c.execute(
                "INSERT INTO failed_extractions (fuente, created_at) VALUES (%s, %s)",
                (f"src-{i}", datetime.now(UTC).isoformat()),
            )

    from scheduler.healthcheck import run_check

    result = run_check(dlq_threshold=5)
    assert result["status"] == "degraded"
    assert any("dlq_above_threshold" in w for w in result["warnings"])


def test_las_entradas_agotadas_no_cuentan_para_el_umbral_de_la_dlq(tmp_db):
    """Ya avisaron al agotarse: en producción eran 58 de 59, y el aviso no se iba."""
    from datetime import datetime

    from db.database import connect

    ahora = datetime.now(UTC).isoformat()
    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs (run_id, started_at, ended_at, status) "
            "VALUES ('r1', %s, %s, 'ok')",
            (ahora, ahora),
        )
        for i in range(6):
            c.execute(
                "INSERT INTO failed_extractions (fuente, payload_ref, created_at, exhausted_at) "
                "VALUES ('ted', %s, %s, %s)",
                (f"p-{i}", ahora, ahora),
            )
        c.execute(
            "INSERT INTO failed_extractions (fuente, created_at) VALUES ('tacrc', %s)", (ahora,)
        )

    from scheduler.healthcheck import run_check

    result = run_check(dlq_threshold=5)

    assert not any(w.startswith("dlq_above_threshold") for w in result["warnings"])
    assert {"name": "dlq_below_threshold", "ok": True} in result["checks"]
    assert (result["info"]["dlq_abiertas"], result["info"]["dlq_agotadas"]) == (1, 6)
    assert result["info"]["dlq_unresolved"] == 7  # sigue siendo el total


def test_healthcheck_degraded_when_empresa_resolution_below_threshold(tmp_db):
    from datetime import datetime

    from db.database import connect

    now = datetime.now(UTC).isoformat()
    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs "
            "(run_id, started_at, ended_at, status) VALUES ('r1', %s, %s, 'ok')",
            (now, now),
        )
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) "
            "VALUES ('LIC-001', 'Contrato de prueba', %s)",
            (now,),
        )
        c.execute(
            "INSERT INTO adjudicaciones "
            "(licitacion_id, nombre, fecha_extraccion) VALUES ('LIC-001', 'Empresa', %s)",
            (now,),
        )

    from scheduler.healthcheck import run_check

    result = run_check()
    assert result["status"] == "degraded"
    assert result["info"]["empresa_resolution"]["pct_filas"] == 0.0
    assert any("empresa_resolution_below_threshold" in w for w in result["warnings"])


def test_healthcheck_counts_pending_review_as_covered(tmp_db):
    from datetime import datetime

    from db.database import connect

    now = datetime.now(UTC).isoformat()
    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs "
            "(run_id, started_at, ended_at, status) VALUES ('r1', %s, %s, 'ok')",
            (now, now),
        )
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) "
            "VALUES ('LIC-001', 'Contrato de prueba', %s)",
            (now,),
        )
        c.execute(
            "INSERT INTO adjudicaciones "
            "(licitacion_id, nombre, nif, fecha_extraccion) "
            "VALUES ('LIC-001', 'Empresa Candidata S.L.', 'B12345678', %s)",  # pragma: allowlist secret -- NIF sintético
            (now,),
        )
        c.execute(
            "INSERT INTO empresa_review_queue "
            "(nombre_original, alias_normalizado, nif, score, status, created_at) "
            "VALUES ('Empresa Candidata S.L.', 'EMPRESA CANDIDATA', "
            "'B12345678', 0.95, 'pending', %s)",  # pragma: allowlist secret -- NIF sintético
            (now,),
        )

    from scheduler.healthcheck import run_check

    result = run_check()
    resolution = result["info"]["empresa_resolution"]
    assert resolution == {
        "total": 1,
        "enlazadas": 0,
        "en_revision": 1,
        "pendientes": 0,
        "pct_filas": 100.0,
    }
    assert not any("empresa_resolution_below_threshold" in w for w in result["warnings"])


def test_healthcheck_normaliza_una_vez_por_identidad_y_no_por_fila(tmp_db, monkeypatch):
    """Las filas sin resolver se agrupan en SQL: el mismo licitador repetido en
    tres adjudicaciones se normaliza una vez, y las tres cuentan en revisión."""
    from datetime import datetime

    import services.normalization as normalization
    from db.database import connect

    now = datetime.now(UTC).isoformat()
    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs "
            "(run_id, started_at, ended_at, status) VALUES ('r1', %s, %s, 'ok')",
            (now, now),
        )
        for i in range(4):
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) "
                "VALUES (%s, 'Contrato de prueba', %s)",
                (f"LIC-{i}", now),
            )
        for i, nombre in enumerate(("Repetida S.L.",) * 3 + ("Otra S.A.",)):
            c.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, fecha_extraccion) "
                "VALUES (%s, %s, 'B12345678', %s)",  # pragma: allowlist secret -- NIF sintético
                (f"LIC-{i}", nombre, now),
            )
        c.execute(
            "INSERT INTO empresa_review_queue "
            "(nombre_original, alias_normalizado, nif, score, status, created_at) "
            "VALUES ('Repetida S.L.', 'REPETIDA', 'B12345678', 0.9, 'pending', %s)",  # pragma: allowlist secret -- NIF sintético
            (now,),
        )

    llamadas: list[str | None] = []
    real = normalization.normalize_company

    def _contando(nombre: str | None) -> str | None:
        llamadas.append(nombre)
        return real(nombre)

    monkeypatch.setattr(normalization, "normalize_company", _contando)

    from scheduler.healthcheck import run_check

    resolution = run_check()["info"]["empresa_resolution"]

    assert resolution["en_revision"] == 3
    assert resolution["pendientes"] == 1
    assert sorted(llamadas) == ["Otra S.A.", "Repetida S.L."]


def test_healthcheck_main_returns_0_for_healthy(tmp_db):
    from unittest.mock import patch

    from services.extraction_runs import record_run

    with record_run("run-main-ok") as m:
        m.months_attempted = 1
        m.months_ok = 1
    # Mismo motivo que en `test_healthcheck_healthy_after_successful_run`: sin
    # salud por fuente el informe sale `degraded` y `main` devolvería 1.
    _con_fuentes_frescas()

    from scheduler.healthcheck import main

    with patch("sys.argv", ["healthcheck"]):
        code = main()

    assert code == 0


def test_healthcheck_main_returns_1_for_degraded(tmp_db):
    from datetime import datetime, timedelta
    from unittest.mock import patch

    from db.database import connect

    old = (datetime.now(UTC) - timedelta(days=5)).isoformat()
    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs "
            "(run_id, started_at, ended_at, duration_ms, status, "
            " months_attempted, months_ok) "
            "VALUES ('r-deg', %s, %s, 1000, 'ok', 1, 1)",
            (old, old),
        )

    from scheduler.healthcheck import main

    with patch("sys.argv", ["healthcheck"]):
        code = main()

    assert code == 1


def test_healthcheck_main_alert_mode_critical_exits_nonzero(tmp_db):
    """Con --alert, un estado critical devuelve exit != 0 (el job de CI se pone rojo).

    Hasta 2026-08 ``--alert`` devolvía 0 incondicionalmente: el workflow
    healthcheck.yml era estructuralmente incapaz de fallar y un estado crítico
    solo se veía si alguien leía el email.
    """
    from unittest.mock import patch

    from scheduler.healthcheck import main

    # Sin runs → critical
    with patch("sys.argv", ["healthcheck", "--alert"]), patch("scheduler.healthcheck.notify"):
        code = main()

    assert code == 2


def test_healthcheck_main_alert_mode_degraded_returns_0(tmp_db):
    """Con --alert, degraded sigue devolviendo 0: el email avisa y CI queda verde."""
    from datetime import datetime, timedelta
    from unittest.mock import patch

    from db.database import connect

    old = (datetime.now(UTC) - timedelta(days=5)).isoformat()
    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs "
            "(run_id, started_at, ended_at, duration_ms, status, "
            " months_attempted, months_ok) "
            "VALUES ('r-deg-alert', %s, %s, 1000, 'ok', 1, 1)",
            (old, old),
        )

    from scheduler.healthcheck import main

    with patch("sys.argv", ["healthcheck", "--alert"]), patch("scheduler.healthcheck.notify"):
        code = main()

    assert code == 0


# ---------------------------------------------------------------------------
# Frescura de la vista pública (`licitaciones_canonicas`, v94)
#
# `last_pipeline_run` sale de `kpi_snapshots`, que escribe el paso ANTERIOR al
# refresco de la vista. Un `aggregates_precompute` que fallara dejaba la
# pipeline "fresca" y la superficie pública congelada: cifras coherentes entre
# sí, viejas, y sin nada que lo delatara. Estos tests fijan la señal que faltaba.
# ---------------------------------------------------------------------------


def _con_run_exitoso() -> None:
    """Siembra una extracción correcta.

    Sin ella `run_check` mete `sin_runs_registrados` en `errors` y el estado de
    una BD de test recién creada ya es `critical` (ver
    `test_healthcheck_critical_without_runs`). Afirmar `degraded` sin esto mide
    el estado de arranque, no el check que se quiere probar.
    """
    from services.extraction_runs import record_run

    with record_run("run-ok-canonicas") as m:
        m.months_attempted = 1
        m.months_ok = 1


def _registrar_refresco(c, *, hace_horas: float, filas: int) -> None:
    from datetime import datetime, timedelta

    from db.repositories.publico import EVENTO_REFRESCO_CANONICAS

    ts = (datetime.now(UTC) - timedelta(hours=hace_horas)).isoformat()
    c.execute(
        "INSERT INTO ops_events (ts, event_type, value) VALUES (%s, %s, %s)",
        (ts, EVENTO_REFRESCO_CANONICAS, float(filas)),
    )


def test_vista_sin_refrescos_y_sin_datos_no_ensucia_el_informe(tmp_db):
    """Una base sin corpus no tiene nada que decir sobre frescura.

    Es el caso de cualquier schema de test y de un entorno recién creado: si
    avisara aquí, el check sería ruido y acabaría desactivado.
    """
    from scheduler.healthcheck import run_check

    result = run_check()

    assert "canonicas_sin_registro_de_refresco" not in result["warnings"]
    assert {"name": "canonicas_frescas", "ok": True} in result["checks"]


def test_vista_fresca_no_avisa(tmp_db):
    from db.database import connect
    from scheduler.healthcheck import run_check

    with connect() as c:
        _registrar_refresco(c, hace_horas=1, filas=411_450)

    result = run_check()

    assert not any(w.startswith("canonicas_stale") for w in result["warnings"])
    assert {"name": "canonicas_frescas", "ok": True} in result["checks"]
    assert result["info"]["canonicas"]["filas"] == 411_450


def test_vista_vieja_degrada_el_estado(tmp_db):
    """Dos ciclos del carril de 4h sin refrescar ya es una anomalía."""
    from db.database import connect
    from scheduler.healthcheck import run_check

    _con_run_exitoso()
    with connect() as c:
        _registrar_refresco(c, hace_horas=30, filas=411_450)

    result = run_check(canonicas_stale_hours=9)

    assert result["status"] == "degraded"
    assert any(w.startswith("canonicas_stale") for w in result["warnings"])
    assert {"name": "canonicas_frescas", "ok": False} in result["checks"]


def test_vista_que_encoge_avisa(tmp_db):
    """Un refresco que deja la vista mucho más pequeña no lanza excepción.

    El corpus publicable solo crece salvo purga deliberada, así que una caída
    del 10% es un umbral de sustancia mal tocado o una fuente que dejó de
    ingerir — y ninguna de las dos cosas falla por su cuenta.
    """
    from db.database import connect
    from scheduler.healthcheck import run_check

    _con_run_exitoso()
    with connect() as c:
        _registrar_refresco(c, hace_horas=5, filas=411_000)
        _registrar_refresco(c, hace_horas=1, filas=12_000)

    result = run_check()

    assert result["status"] == "degraded"
    assert any(w.startswith("canonicas_encogieron") for w in result["warnings"])
    assert {"name": "canonicas_tamano", "ok": False} in result["checks"]


def test_vista_vacia_tras_refrescar_avisa(tmp_db):
    from db.database import connect
    from scheduler.healthcheck import run_check

    with connect() as c:
        _registrar_refresco(c, hace_horas=1, filas=0)

    result = run_check()

    assert "canonicas_vacias" in result["warnings"]
    assert {"name": "canonicas_tamano", "ok": False} in result["checks"]


# ---------------------------------------------------------------------------
# Schema desalineado (db.schema_revision)
# ---------------------------------------------------------------------------


def _sondeo(monkeypatch, estado: str, error: str | None = None) -> None:
    from db import schema_revision

    monkeypatch.setattr(
        schema_revision, "diagnosticar", lambda: schema_revision.Diagnostico(estado, error)
    )


def _incorporar() -> tuple[list[dict[str, object]], list[str], list[str], dict[str, object]]:
    from scheduler.healthcheck import _incorporar_schema

    checks: list[dict[str, object]] = []
    warnings: list[str] = []
    errors: list[str] = []
    info: dict[str, object] = {}
    _incorporar_schema(checks, warnings, errors, info)
    return checks, warnings, errors, info


def test_schema_por_detras_es_critico_y_dice_que_migrar(monkeypatch):
    """Del 2026-11-14 al 16 la ingesta paró por esto y ningún aviso nombraba la causa."""
    _sondeo(monkeypatch, "behind (v181 < v183)")

    checks, warnings, errors, info = _incorporar()

    assert errors == ["schema_behind"]
    assert warnings == []
    assert info["schema_revision"] == "behind (v181 < v183)"
    assert "migrate.yml" in str(info["schema_accion"])
    assert checks == [{"name": "schema_alineado", "ok": False}]


def test_schema_por_delante_es_critico_y_no_manda_migrar(monkeypatch):
    _sondeo(monkeypatch, "ahead (v186 > v185)")

    _checks, _warnings, errors, info = _incorporar()

    assert errors == ["schema_ahead"]
    assert "Migrar no lo arregla" in str(info["schema_accion"])


def test_schema_sin_verificar_solo_degrada(monkeypatch):
    _sondeo(monkeypatch, "unknown", error="OperationalError: timeout")

    checks, warnings, errors, info = _incorporar()

    assert errors == []
    assert warnings == ["schema_sin_verificar"]
    assert info["schema_error"] == "OperationalError: timeout"
    # Como los demás bloques: «no se pudo medir» no es «está mal».
    assert checks == [{"name": "schema_alineado", "ok": True}]


def test_schema_alineado_no_avisa(monkeypatch):
    _sondeo(monkeypatch, "ok (v186)")

    checks, warnings, errors, info = _incorporar()

    assert (warnings, errors) == ([], [])
    assert info == {"schema_revision": "ok (v186)"}
    assert checks == [{"name": "schema_alineado", "ok": True}]


def test_schema_sin_base_configurada_no_entra_en_el_informe(monkeypatch):
    _sondeo(monkeypatch, "unconfigured")

    assert _incorporar() == ([], [], [], {})


def test_healthcheck_critico_con_el_schema_por_detras(tmp_db, monkeypatch):
    """El estado sale crítico aunque la ingesta y las fuentes estén al día."""
    from services.extraction_runs import record_run

    with record_run("run-ok") as m:
        m.months_attempted = 1
        m.months_ok = 1
    _con_fuentes_frescas()
    _sondeo(monkeypatch, "behind (v181 < v183)")

    from scheduler.healthcheck import run_check

    result = run_check()

    assert result["status"] == "critical"
    assert "schema_behind" in result["errors"]


def _mediciones_que_revientan(monkeypatch) -> None:
    from scheduler import healthcheck

    def _revienta(_medir):
        raise RuntimeError('column "nueva" does not exist')

    monkeypatch.setattr(healthcheck.sql, "en_transaccion", _revienta)
    monkeypatch.setattr(healthcheck, "init_db", lambda: None)


def test_con_el_schema_por_detras_el_aviso_sale_aunque_las_mediciones_revienten(monkeypatch):
    """Una consulta a una columna que la migración pendiente aún no creó no se come la causa."""
    _sondeo(monkeypatch, "behind (v181 < v183)")
    _mediciones_que_revientan(monkeypatch)
    from scheduler.healthcheck import run_check

    result = run_check()

    assert result["status"] == "critical"
    assert result["errors"] == ["schema_behind"]
    assert "does not exist" in str(result["info"]["medicion_error"])


def test_con_el_schema_alineado_una_medicion_que_revienta_se_propaga(monkeypatch):
    _sondeo(monkeypatch, "ok (v186)")
    _mediciones_que_revientan(monkeypatch)
    from scheduler.healthcheck import run_check

    with pytest.raises(RuntimeError, match="does not exist"):
        run_check()
