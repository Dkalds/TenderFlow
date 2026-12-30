"""Las agotadas de la DLQ se cierran o vuelven a la cola solas (scheduler/dlq_agotadas.py)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

_AHORA = datetime.now(UTC)


def _hace(**kw: float) -> str:
    return (_AHORA - timedelta(**kw)).isoformat()


@pytest.fixture
def dlq(tmp_db):
    db_mod, _ = tmp_db

    def agotada(
        *,
        fuente: str = "pscp",
        scope: str = "fetch",
        error: str = "ValueError",
        ref: str | None = None,
        creada: str | None = None,
        agotada_en: str | None = None,
    ) -> int:
        creada = creada or _hace(days=3)
        with db_mod.connect() as c:
            return c.execute(
                "INSERT INTO failed_extractions (fuente, scope, error_type, payload_ref, "
                "created_at, last_attempt_at, exhausted_at, retry_count) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, 5) RETURNING id",
                (fuente, scope, error, ref, creada, creada, agotada_en or _hace(days=2)),
            ).fetchone()[0]

    def estado(fid: int) -> tuple[bool, bool, str | None]:
        """(resuelta, agotada, actor de la última auditoría)."""
        with db_mod.connect() as c:
            r, x = c.execute(
                "SELECT resolved_at, exhausted_at FROM failed_extractions WHERE id = %s", (fid,)
            ).fetchone()
            a = c.execute(
                "SELECT user_key FROM audit_log WHERE detail LIKE %s ORDER BY id DESC LIMIT 1",
                (f"%resource=failed_extraction:{fid} |%",),
            ).fetchone()
        return r is not None, x is not None, a[0] if a else None

    def exito(fuente: str, cuando: str) -> None:
        with db_mod.connect() as c:
            c.execute(
                "INSERT INTO source_ingestion_health (source, status, last_success_at, updated_at) "
                "VALUES (%s, 'success', %s, %s)",
                (fuente, cuando, cuando),
            )

    def licitacion(id_externo: str, extraida: str) -> None:
        with db_mod.connect() as c:
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, fuente, fecha_extraccion) "
                "VALUES (%s, 'Suministro', 'pscp', %s)",
                (id_externo, extraida),
            )

    return type(
        "Dlq",
        (),
        {
            "agotada": staticmethod(agotada),
            "estado": staticmethod(estado),
            "exito": staticmethod(exito),
            "licitacion": staticmethod(licitacion),
        },
    )


def _atender() -> dict[str, int]:
    from scheduler.dlq_agotadas import atender_agotadas

    return atender_agotadas()


def test_una_pasada_posterior_de_la_misma_fuente_la_cierra(dlq) -> None:
    cubierta = dlq.agotada(fuente="place_live_atom")
    antes = dlq.agotada(fuente="ted")
    dlq.exito("placsp", _hace(hours=1))
    dlq.exito("ted", _hace(days=4))  # anterior al fallo: no lo cubre

    _atender()

    assert dlq.estado(cubierta) == (True, True, "auto:pasada_posterior")
    assert dlq.estado(antes) == (False, True, None)


def test_un_aviso_no_se_cierra_por_una_pasada_verde_sino_por_su_expediente(dlq) -> None:
    dlq.exito("pscp", _hace(hours=1))
    dlq.licitacion("pscp:A1", _hace(hours=1))
    dlq.licitacion("pscp:A2", _hace(days=9))
    dlq.licitacion("pscp:A3", _hace(hours=1))
    reescrito = dlq.agotada(scope="parse", ref="A1")
    viejo = dlq.agotada(scope="parse", ref="A2")
    ausente = dlq.agotada(scope="parse", ref="A9")
    adjudicacion = dlq.agotada(scope="adjudicacion", ref="pscp:A1:B00000000:100.0")
    repetida = dlq.agotada(scope="adjudicacion", ref="pscp:A3:B00000000:100.0")
    dlq.agotada(scope="adjudicacion", ref="pscp:A3:B00000000:100.0", creada=_hace(minutes=5))

    _atender()

    assert dlq.estado(reescrito) == (True, True, "auto:expediente_presente")
    assert dlq.estado(adjudicacion) == (True, True, "auto:expediente_presente")
    for fid in (viejo, ausente, repetida):
        assert dlq.estado(fid) == (False, True, None)


def test_un_aviso_de_placsp_se_reconoce_por_la_clave_de_su_expediente(dlq) -> None:
    dlq.licitacion("placsp:10000000000001:EXP/1", _hace(hours=1))
    con_clave = dlq.agotada(fuente="placsp", scope="parse", ref="placsp:10000000000001:EXP/1")
    del_zip = dlq.agotada(fuente="bulk_202611", scope="parse", ref="placsp:10000000000001:EXP/1")
    sin_clave = dlq.agotada(fuente="placsp", scope="parse", ref="2026-12-20T10:00:00+01:00")

    _atender()

    assert dlq.estado(con_clave) == (True, True, "auto:expediente_presente")
    assert dlq.estado(del_zip) == (True, True, "auto:expediente_presente")
    assert dlq.estado(sin_clave) == (False, True, None)


@pytest.mark.parametrize("parcial", ["ted", "cpv"])
def test_leer_una_parte_del_mes_no_cierra_el_fallo_del_mes_entero(dlq, parcial: str) -> None:
    from scraper.connectors.base import run_connector
    from scraper.connectors.placsp import PlacspBulkConnector
    from scraper.reproceso_ted import BulkEsperadasPorTed

    mes = dlq.agotada(fuente="bulk_202611")
    conector = {
        "ted": lambda: BulkEsperadasPorTed(2026, 11, frozenset({"ABC=="})),
        "cpv": lambda: PlacspBulkConnector(2026, 11, solo_cpv=("32", "324")),
    }[parcial]()
    with patch("scraper.bulk_downloader.download_month", return_value=None):
        run_connector(conector)
        _atender()
        assert dlq.estado(mes) == (False, True, None)

        run_connector(PlacspBulkConnector(2026, 11))
        _atender()
    assert dlq.estado(mes) == (True, True, "auto:pasada_posterior")


def test_un_error_de_esquema_vuelve_a_la_cola_cuando_la_bd_ya_migro(dlq) -> None:
    fid = dlq.agotada(error="UndefinedColumn")

    with patch("scheduler.dlq_agotadas.diagnosticar") as diagnosticar:
        diagnosticar.return_value.resultado = "behind"
        _atender()
        assert dlq.estado(fid) == (False, True, None)

        diagnosticar.return_value.resultado = "ok"
        _atender()
    assert dlq.estado(fid) == (False, False, "auto:esquema_al_dia")


def test_un_error_pasajero_espera_un_dia_antes_de_volver_a_la_cola(dlq) -> None:
    ayer = dlq.agotada(error="ConnectTimeout", scope="fetch")
    recien = dlq.agotada(error="ConnectTimeout", scope="otro", agotada_en=_hace(hours=2))
    tramo = dlq.agotada(
        fuente="placsp_watched_company_awards_bulk_202612",
        scope="hueco:2026-12-01",
        error="RuntimeError",
    )
    de_codigo = dlq.agotada(error="ValueError", scope="parse", ref="Z")

    _atender()

    assert dlq.estado(ayer) == (False, False, "auto:causa_pasajera")
    assert dlq.estado(tramo) == (False, False, "auto:causa_pasajera")
    assert dlq.estado(recien) == (False, True, None)
    assert dlq.estado(de_codigo) == (False, True, None)


def test_un_tramo_saltado_no_lo_cubre_una_pasada_posterior(dlq) -> None:
    fuente = "placsp_watched_company_awards_bulk_202612"
    tramo = dlq.agotada(fuente=fuente, scope="hueco:x", agotada_en=_hace(hours=1))
    dlq.exito(fuente, _hace(minutes=5))

    _atender()

    assert dlq.estado(tramo) == (False, True, None)


def test_si_ya_hay_otra_abierta_igual_se_cierra_la_agotada(dlq) -> None:
    from db.dlq import list_unresolved, record_failure

    vieja = dlq.agotada(error="ConnectTimeout")
    record_failure(None, "pscp", RuntimeError("x"), scope="fetch")

    _atender()

    assert dlq.estado(vieja) == (True, True, "auto:duplicada")
    assert len(list_unresolved()) == 1


def test_lo_irrecuperable_se_descarta_al_cumplir_el_plazo_con_un_solo_aviso(dlq) -> None:
    viejas = [dlq.agotada(scope="parse", ref=ref, creada=_hace(days=31)) for ref in ("A", "B")]
    joven = dlq.agotada(scope="parse", ref="C", creada=_hace(days=29))

    with patch("scheduler.dlq_agotadas.notify") as notify:
        _atender()
        assert _atender() == {"en_espera": 1}

    for fid in viejas:
        assert dlq.estado(fid) == (True, True, "auto:irrecuperable")
    assert dlq.estado(joven) == (False, True, None)
    notify.assert_called_once()


def test_con_el_plazo_a_cero_el_paso_no_corre(dlq, monkeypatch) -> None:
    from config import settings
    from scheduler.pipeline_pasos_impl import _run_dlq_agotadas

    fid = dlq.agotada(error="ConnectTimeout", creada=_hace(days=90))
    monkeypatch.setattr(settings, "DLQ_DESCARTE_DIAS", 0)

    assert _run_dlq_agotadas() == "skipped"
    assert dlq.estado(fid) == (False, True, None)


@pytest.mark.parametrize(
    ("error", "plazo", "avisa"),
    [
        ("ConnectTimeout", 30, False),
        ("PlazoAgotadoError", 30, False),
        ("ValueError", 30, True),
        ("ConnectTimeout", 0, True),
    ],
)
def test_al_agotarse_solo_avisa_si_hace_falta_codigo(
    tmp_db, monkeypatch, error: str, plazo: int, avisa: bool
) -> None:
    from config import settings
    from scheduler import dlq_retry

    monkeypatch.setattr(settings, "DLQ_DESCARTE_DIAS", plazo)
    db_mod, _ = tmp_db
    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO failed_extractions (fuente, scope, error_type, created_at, retry_count) "
            "VALUES ('pscp', 'fetch', %s, %s, 5)",
            (error, _hace(days=1)),
        )

    with patch("scheduler.dlq_retry.notify") as notify:
        dlq_retry.retry_failed_extractions()

    assert notify.called is avisa


def test_de_noche_se_relee_un_solo_mes_y_el_intento_cuenta_antes_de_empezar(
    tmp_db, monkeypatch
) -> None:
    from db import dlq as cola
    from scheduler import dlq_retry

    for fuente, horas in (("bulk_202605", 50), ("bulk_202606", 40), ("pscp", 60)):
        cola.record_failure(None, fuente, RuntimeError("x"), scope="fetch")
        db_mod, _ = tmp_db
        with db_mod.connect() as c:
            c.execute(
                "UPDATE failed_extractions SET last_attempt_at = %s WHERE fuente = %s",
                (_hace(hours=horas), fuente),
            )
    vistos: list[Any] = []

    def _cortada(fuente: str, _scope: str) -> bool:
        vistos.append((fuente, {f["fuente"]: f["retry_count"] for f in cola.list_unresolved()}))
        raise SystemExit  # el runner mata el proceso a mitad

    monkeypatch.setattr(dlq_retry, "dispatch_retry", _cortada)
    with pytest.raises(SystemExit):
        dlq_retry.retry_failed_extractions(un_solo_mes=True)

    assert [f for f, _ in vistos] == ["bulk_202605"]
    assert vistos[0][1] == {"bulk_202605": 1, "bulk_202606": 0, "pscp": 0}


@pytest.mark.parametrize(
    ("fuente", "de_noche", "queda"),
    [
        ("bulk_202605", True, [("PlazoAgotadoError", 2)]),
        ("ted_bulk_202605", True, [("RuntimeError", 1)]),
        ("bulk_202605", False, []),  # quien no es el paso nocturno no lleva tope
    ],
)
def test_de_noche_un_zip_que_gotea_se_corta_y_sigue_en_la_cola(
    tmp_db, tmp_path, fuente: str, de_noche: bool, queda: list[tuple[str, int]]
) -> None:
    from config import settings
    from db import dlq as cola
    from scheduler import dlq_retry

    db_mod, _ = tmp_db
    cola.record_failure(None, fuente, RuntimeError("x"), scope="fetch")
    with db_mod.connect() as c:
        c.execute("UPDATE failed_extractions SET last_attempt_at = %s", (_hace(hours=50),))
    goteo = MagicMock(headers={})
    goteo.__enter__.return_value = goteo
    goteo.iter_content.return_value = [b"x"] * 3
    with (
        patch.object(settings, "DOWNLOADS_DIR", tmp_path),
        patch.object(settings, "REQUEST_DELAY_SECONDS", 0),
        patch.object(dlq_retry, "PLAZO_ZIP_S", 0.0),
        patch("scraper.reproceso_ted.id_evls_esperados", return_value=frozenset({"x"})),
        patch("scraper.bulk_downloader.requests.get", return_value=goteo) as pedir,
    ):
        resueltas = dlq_retry.retry_failed_extractions(un_solo_mes=de_noche)

    assert resueltas == (0 if queda else 1)
    assert pedir.call_count == 1
    assert list(tmp_path.iterdir()) == []
    assert [(f["error_type"], f["retry_count"]) for f in cola.list_unresolved()] == queda


def test_en_actions_el_rastro_lo_firma_la_api(dlq, monkeypatch: pytest.MonkeyPatch) -> None:
    """El cierre corre sin ``AUDIT_HMAC_KEY``: la decisión viaja por la cola."""
    from pydantic import SecretStr

    from config import settings
    from scheduler.dlq_agotadas import atender_agotadas
    from services.jobs import TIPO_AUDITAR_AUTOMATICAS, procesar_uno

    fid = dlq.agotada(creada=_hace(days=40))
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(settings, "AUDIT_HMAC_KEY", SecretStr(""))
    with patch("scheduler.dlq_agotadas.notify"):
        assert atender_agotadas() == {"irrecuperable": 1}
    assert dlq.estado(fid) == (True, True, None)

    monkeypatch.setattr(settings, "AUDIT_HMAC_KEY", SecretStr("clave-de-prueba"))
    assert procesar_uno("api", tipos=(TIPO_AUDITAR_AUTOMATICAS,)) is not None
    assert dlq.estado(fid) == (True, True, "auto:irrecuperable")


def test_la_cola_no_firma_eventos_de_otra_clase() -> None:
    from services import auditoria_automatica as mod

    with patch.object(mod, "log_event") as firma:
        escritos = mod.firmar(
            [{"event_type": "user.admin_changed", "regla": "x", "resource": "user:1", "detail": ""}]
        )
    assert escritos == 0
    firma.assert_not_called()
