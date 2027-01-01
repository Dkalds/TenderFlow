"""``scheduler.healthcheck``: el informe contra Postgres y el código de salida.

Qué hace el informe con lo que mide cada bloque, en ``test_unit_healthcheck_bloques.py``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db import healthcheck as sql
from db import schema_revision
from db.database import connect, count_licitaciones
from scheduler import healthcheck
from scheduler.healthcheck import main, run_check
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar, sembrar_adjudicacion

_NIF = "B12345678"  # pragma: allowlist secret -- NIF sintético


def _hace(**lapso: float) -> str:
    return (datetime.now(UTC) - timedelta(**lapso)).isoformat()


def _run_ok(**hace: float) -> None:
    """Una extracción correcta: sin ninguna, el estado ya es ``critical``."""
    ts = _hace(**hace)
    with connect() as c:
        c.execute(
            "INSERT INTO extraction_runs (run_id, started_at, ended_at, status) "
            "VALUES ('r1', %s, %s, 'ok')",
            (ts, ts),
        )


@pytest.fixture
def sano(tmp_db: object) -> None:
    """Una extracción reciente y todas las fuentes del inventario dentro de su SLA (S2.3)."""
    from db.repositories.source_health import SourceHealthRepository
    from scraper.connectors import REGISTERED_SOURCES

    _run_ok()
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
            cursor_value=_hace(),
        )


def _main(*argv: str) -> int:
    with (
        patch("sys.argv", ["healthcheck", *argv]),
        patch("scheduler.healthcheck.notify"),
    ):
        return main()


# ``reltuples`` vale -1 mientras nadie haya analizado la tabla (PG>=14).
@pytest.mark.parametrize(
    ("reltuples", "esperado"),
    [((1_377_522,), (1_377_522, True)), ((-1,), (7, False)), (None, (7, False))],
    ids=["estimacion", "sin-analyze", "sin-fila-en-pg_class"],
)
def test_contar_licitaciones_solo_recorre_la_tabla_si_no_hay_estimacion(
    reltuples: tuple[int] | None, esperado: tuple[int, bool]
) -> None:
    """El COUNT(*) exacto cruzó el statement_timeout y tumbó el informe entero."""
    sqls: list[str] = []

    def _execute(consulta: str, *_args: object) -> MagicMock:
        sqls.append(consulta)
        fila = reltuples if "reltuples" in consulta else (7,)
        return MagicMock(fetchone=MagicMock(return_value=fila))

    assert sql.contar_licitaciones(MagicMock(execute=_execute)) == esperado
    assert any("COUNT(*)" in s for s in sqls) is not esperado[1]


# Necesita `licitaciones` recién creada (reltuples = -1, conteo exacto): con
# `truncate` la tabla se reutiliza y conserva la estimación del último ANALYZE.
@pytest.mark.schema_propio
def test_healthcheck_reporta_total_de_licitaciones(tmp_db):
    _run_ok()
    sembrar_licitacion("LIC-001", "Contrato de prueba")

    info = run_check()["info"]

    assert info["licitaciones_total"] == 1
    assert isinstance(info["licitaciones_total_estimado"], bool)
    assert count_licitaciones(estimado=True) == 1
    assert count_licitaciones() == 1


def test_sin_runs_el_estado_es_critico_y_alert_pone_el_job_en_rojo(tmp_db):
    result = run_check()

    assert result["status"] == "critical"
    assert "sin_runs_registrados" in result["errors"]
    # Una base sin corpus no tiene nada que decir sobre la frescura de la vista.
    assert "canonicas_sin_registro_de_refresco" not in result["warnings"]
    assert {"name": "canonicas_frescas", "ok": True} in result["checks"]
    assert _main("--alert") == 2


def test_sano_con_la_extraccion_reciente_y_las_fuentes_al_dia(sano):
    result = run_check()

    assert result["status"] == "healthy", result
    assert {"name": "fuentes_frescas", "ok": True} in result["checks"]
    assert result["info"]["fuentes_frescura"]["atrasadas"] == []
    assert result["info"]["fuentes_frescura"]["sin_registro"] == []
    assert _main() == 0


def test_un_run_viejo_degrada_y_con_alert_no_pone_el_job_en_rojo(tmp_db):
    """Con ``--alert`` avisa el correo; sin él, el código de salida."""
    _run_ok(days=5)

    result = run_check(freshness_hours=36)

    assert result["status"] == "degraded"
    assert any(w.startswith("last_run_stale") for w in result["warnings"])
    assert _main() == 1
    assert _main("--alert") == 0


def test_critico_si_la_ultima_ingesta_fallo(tmp_db):
    """Reciente no basta: una ingesta que acabó en error es crítica."""
    _run_ok()
    with connect() as c:
        c.execute("UPDATE extraction_runs SET status = 'error'")

    result = run_check()

    assert result["status"] == "critical"
    assert "last_run_failed:r1" in result["errors"]
    assert {"name": "last_run_fresh", "ok": False} in result["checks"]


def _error_de_frontend(veces: int) -> None:
    from db.repositories.client_errors import registrar

    for _ in range(veces):
        registrar(
            mensaje="TypeError: Cannot read properties of undefined (reading 'map')",
            ruta="/radar",
            origen="onerror",
            build="abc1234",
        )


def test_un_error_de_frontend_que_se_repite_degrada_un_sistema_sano(sano):
    _error_de_frontend(veces=3)

    result = run_check()

    assert result["status"] == "degraded", result
    assert result["warnings"] == ["client_errors_activos:1"]
    assert {"name": "client_errors_sin_actividad", "ok": False} in result["checks"]
    assert result["info"]["client_errors"]["top"][0]["ocurrencias"] == 3
    assert result["info"]["client_errors_top"].endswith("/radar · 3 veces")


def test_de_un_error_del_navegador_solo_salen_la_pantalla_y_las_veces(sano):
    from db.repositories.client_errors import registrar

    for _ in range(2):
        registrar(
            mensaje="MARCA",
            ruta="/compartido/TOKEN",
            origen="onerror",
            build=None,
        )

    result = run_check()

    assert result["warnings"] == ["client_errors_activos:1"]
    assert result["info"]["client_errors_top"] == "/compartido/… · 2 veces"
    volcado = json.dumps(result, default=str)
    assert "MARCA" not in volcado
    assert "TOKEN" not in volcado


def test_un_error_de_la_api_que_se_repite_lleva_su_propio_aviso(sano):
    from db.repositories.client_errors import registrar

    for _ in range(2):
        registrar(mensaje="RuntimeError", ruta="GET /api/v1/x", origen="api", build="abc1234")

    result = run_check()

    assert result["status"] == "degraded", result
    assert result["warnings"] == ["errores_api_activos:1"]
    assert {"name": "errores_api_sin_actividad", "ok": False} in result["checks"]
    assert {"name": "client_errors_sin_actividad", "ok": True} in result["checks"]
    assert result["info"]["errores_api_top"] == "RuntimeError · GET /api/v1/x · 2 veces"


@pytest.mark.parametrize(("veces", "horas"), [(1, 0), (5, 49)], ids=["suelto", "de-anteayer"])
def test_un_error_de_frontend_suelto_o_que_dejo_de_ocurrir_no_degrada(sano, veces, horas):
    _error_de_frontend(veces)
    with connect() as c:
        c.execute("UPDATE client_errors SET ultima_vez = %s", (_hace(hours=horas),))

    result = run_check()

    assert result["status"] == "healthy", result
    assert {"name": "client_errors_sin_actividad", "ok": True} in result["checks"]


def test_una_fuente_muerta_degrada_aunque_la_pasada_global_este_fresca(sano):
    """PLACSP mantiene fresco el run global mientras otra fuente lleva semanas parada."""
    with connect() as c:  # el umbral de galicia_rss es de una semana
        c.execute(
            "UPDATE source_ingestion_health SET last_success_at = %s WHERE source = 'galicia_rss'",
            (_hace(days=10),),
        )

    with patch("scheduler.healthcheck.notify"):
        result = run_check()

    assert result["status"] == "degraded"
    assert "fuente_atrasada:galicia_rss" in result["warnings"]
    assert {"name": "fuentes_frescas", "ok": False} in result["checks"]
    assert {"name": "last_run_fresh", "ok": True} in result["checks"]


def test_healthcheck_degraded_when_dlq_above_threshold(tmp_db):
    _run_ok()
    for i in range(6):
        insertar("failed_extractions", fuente=f"src-{i}", created_at=_hace())

    result = run_check(dlq_threshold=5)

    assert result["status"] == "degraded"
    assert any("dlq_above_threshold" in w for w in result["warnings"])


def test_las_entradas_agotadas_no_cuentan_para_el_umbral_de_la_dlq(tmp_db):
    """Ya avisaron al agotarse: si contaran, el aviso no se iría nunca."""
    _run_ok()
    ahora = _hace()
    for i in range(6):
        insertar(
            "failed_extractions",
            fuente="ted",
            payload_ref=f"p-{i}",
            created_at=ahora,
            exhausted_at=ahora,
        )
    insertar("failed_extractions", fuente="pscp", created_at=ahora)

    result = run_check(dlq_threshold=5)

    assert not any(w.startswith("dlq_above_threshold") for w in result["warnings"])
    assert {"name": "dlq_below_threshold", "ok": True} in result["checks"]
    assert (result["info"]["dlq_abiertas"], result["info"]["dlq_agotadas"]) == (1, 6)
    assert result["info"]["dlq_unresolved"] == 7  # sigue siendo el total


def _adjudicada(n: int, nombre: str, **campos: Any) -> None:
    sembrar_licitacion(f"LIC-{n}", "Contrato de prueba")
    sembrar_adjudicacion(f"LIC-{n}", nombre, **campos)


def _en_revision(nombre: str, alias: str) -> None:
    insertar(
        "empresa_review_queue",
        nombre_original=nombre,
        alias_normalizado=alias,
        nif=_NIF,
        score=0.95,
        status="pending",
        created_at=_hace(),
    )


def test_healthcheck_degrada_si_no_puede_medir_la_cobertura_de_empresas(tmp_db, monkeypatch):
    """Los checks posteriores corren sobre la MISMA conexión: sin el rollback del
    except quedarían en InFailedSqlTransaction."""
    _run_ok()
    _adjudicada(1, "Empresa")
    monkeypatch.setattr(
        "services.normalization.normalize_company",
        MagicMock(side_effect=RuntimeError("boom midiendo empresas")),
    )

    result = run_check()

    assert "empresa_resolution_no_medida" in result["warnings"]
    assert "boom" in result["info"]["empresa_resolution_error"]
    # Los bloques que van DESPUÉS siguen ahí.
    assert "active_plane" in result["info"]
    assert "last_pipeline_run" in result["info"]
    assert {c["name"] for c in result["checks"]} >= {"db_readable", "empresa_resolution_coverage"}


def test_healthcheck_degraded_when_empresa_resolution_below_threshold(tmp_db):
    _run_ok()
    _adjudicada(1, "Empresa")

    result = run_check()

    assert result["status"] == "degraded"
    assert result["info"]["empresa_resolution"]["pct_filas"] == 0.0
    assert any("empresa_resolution_below_threshold" in w for w in result["warnings"])


def test_healthcheck_counts_pending_review_as_covered(tmp_db):
    _run_ok()
    _adjudicada(1, "Empresa Candidata S.L.", nif=_NIF)
    _en_revision("Empresa Candidata S.L.", "EMPRESA CANDIDATA")

    result = run_check()

    assert result["info"]["empresa_resolution"] == {
        "total": 1,
        "enlazadas": 0,
        "en_revision": 1,
        "pendientes": 0,
        "pct_filas": 100.0,
    }
    assert not any("empresa_resolution_below_threshold" in w for w in result["warnings"])


def test_healthcheck_normaliza_una_vez_por_identidad_y_no_por_fila(tmp_db, monkeypatch):
    """Tres adjudicaciones del mismo licitador se agrupan en SQL y cuentan las tres."""
    from services import normalization

    _run_ok()
    for i, nombre in enumerate(("Repetida S.L.",) * 3 + ("Otra S.A.",)):
        _adjudicada(i, nombre, nif=_NIF)
    _en_revision("Repetida S.L.", "REPETIDA")
    normalizar = MagicMock(side_effect=normalization.normalize_company)
    monkeypatch.setattr(normalization, "normalize_company", normalizar)

    resolution = run_check()["info"]["empresa_resolution"]

    assert (resolution["en_revision"], resolution["pendientes"]) == (3, 1)
    assert sorted(llamada.args[0] for llamada in normalizar.call_args_list) == [
        "Otra S.A.",
        "Repetida S.L.",
    ]


# `last_pipeline_run` lo escribe el paso ANTERIOR al refresco de la vista pública:
# sin estos avisos, un refresco que falla la deja congelada con la pipeline «fresca».
@pytest.mark.parametrize(
    ("refrescos", "aviso", "check"),
    [
        pytest.param([(1, 411_450)], None, "canonicas_frescas", id="fresca"),
        pytest.param([(30, 411_450)], "canonicas_stale", "canonicas_frescas", id="vieja"),
        pytest.param(
            [(5, 411_000), (1, 12_000)], "canonicas_encogieron", "canonicas_tamano", id="encoge"
        ),
        pytest.param([(1, 0)], "canonicas_vacias", "canonicas_tamano", id="vacia"),
    ],
)
def test_la_vista_publica_avisa_si_se_queda_vieja_encoge_o_se_vacia(sano, refrescos, aviso, check):
    from db.repositories.publico import EVENTO_REFRESCO_CANONICAS

    for horas, filas in refrescos:
        insertar(
            "ops_events",
            ts=_hace(hours=horas),
            event_type=EVENTO_REFRESCO_CANONICAS,
            value=float(filas),
        )

    result = run_check(canonicas_stale_hours=9)

    avisos = [w.split(":")[0] for w in result["warnings"]]
    assert avisos == ([aviso] if aviso else [])
    assert result["status"] == ("degraded" if aviso else "healthy")
    assert {"name": check, "ok": aviso is None} in result["checks"]
    assert result["info"]["canonicas"]["filas"] == refrescos[-1][1]


def test_la_consulta_de_la_sombra_cuenta_solo_las_recientes_sin_ella(tmp_db):
    """En ``licitaciones`` la sombra la escribe ``db/upsert.py``: una fila reciente
    sin ``fecha_extraccion_ts`` la escribió otro camino."""
    from db.upsert import Licitacion, upsert_licitaciones

    upsert_licitaciones(
        [Licitacion(id_externo=i, titulo="Contrato") for i in ("SF-UPSERT", "SF-MANO", "SF-VIEJA")]
    )
    with connect() as c:
        # El texto de Postgres, que no es el ISO que escribe el upsert.
        c.execute(
            "UPDATE licitaciones SET fecha_extraccion = now()::text, fecha_extraccion_ts = NULL "
            "WHERE id_externo = 'SF-MANO'"
        )
        c.execute(
            "UPDATE licitaciones SET fecha_extraccion = %s, fecha_extraccion_ts = NULL "
            "WHERE id_externo = 'SF-VIEJA'",
            (_hace(days=30),),
        )
    desde = (datetime.now(UTC) - timedelta(days=7)).date().isoformat()
    with connect() as c:
        assert sql.licitaciones_sin_sombra_fecha(c, desde) == (1, "SF-MANO")


def _sondeo(monkeypatch, estado: str, error: str | None = None) -> None:
    monkeypatch.setattr(
        schema_revision, "diagnosticar", lambda: schema_revision.Diagnostico(estado, error)
    )


def _incorporar_schema() -> tuple[list[Any], list[str], list[str], dict[str, object]]:
    informe: tuple[list[Any], list[str], list[str], dict[str, object]] = ([], [], [], {})
    healthcheck._incorporar_schema(*informe)
    return informe


@pytest.mark.parametrize(
    ("estado", "error", "accion"),
    [
        ("behind (v181 < v183)", "schema_behind", "migrate.yml"),
        ("ahead (v186 > v185)", "schema_ahead", "Migrar no lo arregla"),
    ],
)
def test_el_schema_desalineado_es_critico_y_dice_que_hacer(monkeypatch, estado, error, accion):
    _sondeo(monkeypatch, estado)

    checks, warnings, errors, info = _incorporar_schema()

    assert (errors, warnings) == ([error], [])
    assert info["schema_revision"] == estado
    assert accion in str(info["schema_accion"])
    assert checks == [{"name": "schema_alineado", "ok": False}]


_EN_VERDE = [{"name": "schema_alineado", "ok": True}]


@pytest.mark.parametrize(
    ("estado", "error", "informe"),
    [
        # Como los demás bloques: «no se pudo medir» no es «está mal».
        (
            "unknown",
            "OperationalError: timeout",
            (
                _EN_VERDE,
                ["schema_sin_verificar"],
                [],
                {"schema_revision": "unknown", "schema_error": "OperationalError: timeout"},
            ),
        ),
        ("ok (v186)", None, (_EN_VERDE, [], [], {"schema_revision": "ok (v186)"})),
        ("unconfigured", None, ([], [], [], {})),
    ],
)
def test_el_schema_que_no_esta_desalineado_no_es_critico(monkeypatch, estado, error, informe):
    _sondeo(monkeypatch, estado, error)
    assert _incorporar_schema() == informe


@pytest.fixture
def _mediciones_que_revientan(monkeypatch) -> None:
    falla = MagicMock(side_effect=RuntimeError('column "nueva" does not exist'))
    monkeypatch.setattr(healthcheck.sql, "en_transaccion", falla)
    monkeypatch.setattr(healthcheck, "init_db", lambda: None)


@pytest.mark.usefixtures("_mediciones_que_revientan")
def test_con_el_schema_por_detras_el_aviso_sale_aunque_las_mediciones_revienten(monkeypatch):
    """Una consulta a una columna que la migración pendiente aún no creó no se come la causa."""
    _sondeo(monkeypatch, "behind (v181 < v183)")

    result = run_check()

    assert result["status"] == "critical"
    assert result["errors"] == ["schema_behind"]
    assert "does not exist" in str(result["info"]["medicion_error"])


@pytest.mark.usefixtures("_mediciones_que_revientan")
def test_con_el_schema_alineado_una_medicion_que_revienta_se_propaga(monkeypatch):
    _sondeo(monkeypatch, "ok (v186)")
    with pytest.raises(RuntimeError, match="does not exist"):
        run_check()
