"""Las agotadas de la DLQ se cierran o vuelven a la cola solas (scheduler/dlq_agotadas.py)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import SecretStr

from config import settings
from db import dlq
from db.database import connect
from scheduler import dlq_retry
from scheduler.dlq_agotadas import atender_agotadas
from scraper.resilience import PlazoAgotadoError

_AHORA = datetime.now(UTC)
_SIGUE_AGOTADA = (False, True, None)


def _hace(**kw: float) -> str:
    return (_AHORA - timedelta(**kw)).isoformat()


def _agotada(
    *,
    fuente: str = "pscp",
    scope: str = "fetch",
    error: str = "ValueError",
    ref: str | None = None,
    creada: str | None = None,
    agotada_en: str | None = None,
) -> int:
    creada = creada or _hace(days=3)
    with connect() as c:
        return c.execute(
            "INSERT INTO failed_extractions (fuente, scope, error_type, payload_ref, "
            "created_at, last_attempt_at, exhausted_at, retry_count) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, 5) RETURNING id",
            (fuente, scope, error, ref, creada, creada, agotada_en or _hace(days=2)),
        ).fetchone()[0]


def _estado(fid: int) -> tuple[bool, bool, str | None]:
    """(resuelta, agotada, actor de la última auditoría)."""
    with connect() as c:
        r, x = c.execute(
            "SELECT resolved_at, exhausted_at FROM failed_extractions WHERE id = %s", (fid,)
        ).fetchone()
        a = c.execute(
            "SELECT user_key FROM audit_log WHERE detail LIKE %s ORDER BY id DESC LIMIT 1",
            (f"%resource=failed_extraction:{fid} |%",),
        ).fetchone()
    return r is not None, x is not None, a[0] if a else None


def _exito(fuente: str, cuando: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO source_ingestion_health (source, status, last_success_at, updated_at) "
            "VALUES (%s, 'success', %s, %s)",
            (fuente, cuando, cuando),
        )


def _licitacion(id_externo: str, extraida: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, fecha_extraccion) "
            "VALUES (%s, 'Suministro', 'pscp', %s)",
            (id_externo, extraida),
        )


def test_una_pasada_posterior_de_la_misma_fuente_la_cierra(db) -> None:
    cubierta = _agotada(fuente="place_live_atom")
    antes = _agotada(fuente="ted")
    _exito("placsp", _hace(hours=1))
    _exito("ted", _hace(days=4))  # anterior al fallo: no lo cubre

    atender_agotadas()

    assert _estado(cubierta) == (True, True, "auto:pasada_posterior")
    assert _estado(antes) == _SIGUE_AGOTADA


def test_un_aviso_no_se_cierra_por_una_pasada_verde_sino_por_su_expediente(db) -> None:
    _exito("pscp", _hace(hours=1))
    _licitacion("pscp:A1", _hace(hours=1))
    _licitacion("pscp:A2", _hace(days=9))
    _licitacion("pscp:A3", _hace(hours=1))
    presentes = [
        _agotada(scope="parse", ref="A1"),
        _agotada(scope="licitacion", ref="pscp:A1"),
        _agotada(scope="adjudicacion", ref="pscp:A1:B00000000:100.0"),
    ]
    siguen = [
        _agotada(scope="parse", ref="A2"),  # el expediente es anterior al fallo
        _agotada(scope="parse", ref="A9"),  # no está
        _agotada(scope="adjudicacion", ref="pscp:A3:B00000000:100.0"),  # volvió a fallar
    ]
    _agotada(scope="adjudicacion", ref="pscp:A3:B00000000:100.0", creada=_hace(minutes=5))

    atender_agotadas()

    assert [_estado(f) for f in presentes] == [(True, True, "auto:expediente_presente")] * 3
    assert [_estado(f) for f in siguen] == [_SIGUE_AGOTADA] * 3


def test_un_aviso_de_placsp_se_reconoce_por_la_clave_de_su_expediente(db) -> None:
    clave = "placsp:10000000000001:EXP/1"
    _licitacion(clave, _hace(hours=1))
    con_clave = _agotada(fuente="placsp", scope="parse", ref=clave)
    del_zip = _agotada(fuente="bulk_202611", scope="parse", ref=clave)
    sin_clave = _agotada(fuente="placsp", scope="parse", ref="2026-12-20T10:00:00+01:00")

    atender_agotadas()

    assert _estado(con_clave) == (True, True, "auto:expediente_presente")
    assert _estado(del_zip) == (True, True, "auto:expediente_presente")
    assert _estado(sin_clave) == _SIGUE_AGOTADA


@pytest.mark.parametrize("parcial", ["ted", "cpv"])
def test_leer_una_parte_del_mes_no_cierra_el_fallo_del_mes_entero(db, parcial: str) -> None:
    from scraper.connectors.base import run_connector
    from scraper.connectors.placsp import PlacspBulkConnector
    from scraper.reproceso_ted import BulkEsperadasPorTed

    mes = _agotada(fuente="bulk_202611")
    conector = {
        "ted": lambda: BulkEsperadasPorTed(2026, 11, frozenset({"ABC=="})),
        "cpv": lambda: PlacspBulkConnector(2026, 11, solo_cpv=("32", "324")),
    }[parcial]()
    with patch("scraper.bulk_downloader.download_month", return_value=None):
        run_connector(conector)
        atender_agotadas()
        assert _estado(mes) == _SIGUE_AGOTADA

        run_connector(PlacspBulkConnector(2026, 11))
        atender_agotadas()
    assert _estado(mes) == (True, True, "auto:pasada_posterior")


def test_un_error_de_esquema_vuelve_a_la_cola_cuando_la_bd_ya_migro(db) -> None:
    fid = _agotada(error="UndefinedColumn")

    with patch("scheduler.dlq_agotadas.diagnosticar") as diagnosticar:
        diagnosticar.return_value.resultado = "behind"
        atender_agotadas()
        assert _estado(fid) == _SIGUE_AGOTADA

        diagnosticar.return_value.resultado = "ok"
        atender_agotadas()
    assert _estado(fid) == (False, False, "auto:esquema_al_dia")


@pytest.mark.parametrize("error", ["ConnectTimeout", PlazoAgotadoError.__name__])
def test_un_error_pasajero_espera_un_dia_antes_de_volver_a_la_cola(db, error: str) -> None:
    ayer = _agotada(error=error)
    recien = _agotada(error="ConnectTimeout", scope="otro", agotada_en=_hace(hours=2))
    tramo = _agotada(
        fuente="placsp_watched_company_awards_bulk_202612",
        scope="hueco:2026-12-01",
        error="RuntimeError",
    )
    de_codigo = _agotada(scope="parse", ref="Z")

    atender_agotadas()

    assert _estado(ayer) == (False, False, "auto:causa_pasajera")
    assert _estado(tramo) == (False, False, "auto:causa_pasajera")
    assert _estado(recien) == _SIGUE_AGOTADA
    assert _estado(de_codigo) == _SIGUE_AGOTADA


def test_un_tramo_saltado_no_lo_cubre_una_pasada_posterior(db) -> None:
    fuente = "placsp_watched_company_awards_bulk_202612"
    tramo = _agotada(fuente=fuente, scope="hueco:x", agotada_en=_hace(hours=1))
    _exito(fuente, _hace(minutes=5))

    atender_agotadas()

    assert _estado(tramo) == _SIGUE_AGOTADA


def test_si_ya_hay_otra_abierta_igual_se_cierra_la_agotada(db) -> None:
    vieja = _agotada(error="ConnectTimeout")
    dlq.record_failure(None, "pscp", RuntimeError("x"), scope="fetch")

    atender_agotadas()

    assert _estado(vieja) == (True, True, "auto:duplicada")
    assert len(dlq.list_unresolved()) == 1


def test_lo_irrecuperable_se_descarta_al_cumplir_el_plazo_con_un_solo_aviso(db) -> None:
    viejas = [_agotada(scope="parse", ref=ref, creada=_hace(days=31)) for ref in ("A", "B")]
    joven = _agotada(scope="parse", ref="C", creada=_hace(days=29))

    with patch("scheduler.dlq_agotadas.notify") as notify:
        atender_agotadas()
        assert atender_agotadas() == {"en_espera": 1}

    assert [_estado(f) for f in viejas] == [(True, True, "auto:irrecuperable")] * 2
    assert _estado(joven) == _SIGUE_AGOTADA
    notify.assert_called_once()


def test_con_el_plazo_a_cero_el_paso_no_corre(db, monkeypatch) -> None:
    from scheduler.pipeline_pasos_impl import _run_dlq_agotadas

    fid = _agotada(error="ConnectTimeout", creada=_hace(days=90))
    monkeypatch.setattr(settings, "DLQ_DESCARTE_DIAS", 0)

    assert _run_dlq_agotadas() == "skipped"
    assert _estado(fid) == _SIGUE_AGOTADA


@pytest.mark.parametrize(
    ("error", "plazo", "avisa"),
    [("ConnectTimeout", 30, False), ("ValueError", 30, True), ("ConnectTimeout", 0, True)],
)
def test_al_agotarse_solo_avisa_si_hace_falta_codigo(
    db, monkeypatch, error: str, plazo: int, avisa: bool
) -> None:
    monkeypatch.setattr(settings, "DLQ_DESCARTE_DIAS", plazo)
    with connect() as c:
        c.execute(
            "INSERT INTO failed_extractions (fuente, scope, error_type, created_at, retry_count) "
            "VALUES ('pscp', 'fetch', %s, %s, 5)",
            (error, _hace(days=1)),
        )

    with patch("scheduler.dlq_retry.notify") as notify:
        dlq_retry.retry_failed_extractions()

    assert notify.called is avisa


def test_de_noche_se_relee_un_solo_mes_y_el_intento_cuenta_antes_de_empezar(
    db, monkeypatch
) -> None:
    for fuente, horas in (("bulk_202605", 50), ("bulk_202606", 40), ("pscp", 60)):
        dlq.record_failure(None, fuente, RuntimeError("x"), scope="fetch")
        with connect() as c:
            c.execute(
                "UPDATE failed_extractions SET last_attempt_at = %s WHERE fuente = %s",
                (_hace(hours=horas), fuente),
            )
    vistos: list[Any] = []

    def _cortada(fuente: str, _scope: str) -> bool:
        vistos.append((fuente, {f["fuente"]: f["retry_count"] for f in dlq.list_unresolved()}))
        raise SystemExit  # el runner mata el proceso a mitad

    monkeypatch.setattr(dlq_retry, "dispatch_retry", _cortada)
    with pytest.raises(SystemExit):
        dlq_retry.retry_failed_extractions(un_solo_mes=True)

    assert vistos == [("bulk_202605", {"bulk_202605": 1, "bulk_202606": 0, "pscp": 0})]


def test_de_noche_una_descarga_lenta_se_corta_y_el_mes_sigue_pendiente(
    db, monkeypatch, tmp_path
) -> None:
    dlq.record_failure(None, "bulk_202605", RuntimeError("x"), scope="fetch")
    monkeypatch.setattr(dlq_retry, "_is_due", lambda _f: True)
    monkeypatch.setattr(dlq_retry, "_PLAZO_DESCARGA_S", 0.0)
    monkeypatch.setattr(settings, "DOWNLOADS_DIR", tmp_path)
    monkeypatch.setattr(settings, "REQUEST_DELAY_SECONDS", 0)
    respuesta = MagicMock(headers={})
    respuesta.__enter__.return_value = respuesta
    respuesta.iter_content.return_value = iter([b"x"])

    with patch("scraper.bulk_downloader.requests.get", return_value=respuesta) as pedir:
        assert dlq_retry.retry_failed_extractions(un_solo_mes=True) == 0

    pedir.assert_called_once()
    assert list(tmp_path.iterdir()) == []
    (pendiente,) = dlq.list_unresolved()
    assert (pendiente["fuente"], pendiente["error_type"]) == (
        "bulk_202605",
        PlazoAgotadoError.__name__,
    )


def test_en_actions_el_rastro_lo_firma_la_api(db, monkeypatch: pytest.MonkeyPatch) -> None:
    """El cierre corre sin ``AUDIT_HMAC_KEY``: la decisión viaja por la cola."""
    from services.jobs import TIPO_AUDITAR_AUTOMATICAS, procesar_uno

    fid = _agotada(creada=_hace(days=40))
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(settings, "AUDIT_HMAC_KEY", SecretStr(""))
    with patch("scheduler.dlq_agotadas.notify"):
        assert atender_agotadas() == {"irrecuperable": 1}
    assert _estado(fid) == (True, True, None)

    monkeypatch.setattr(settings, "AUDIT_HMAC_KEY", SecretStr("clave-de-prueba"))
    assert procesar_uno("api", tipos=(TIPO_AUDITAR_AUTOMATICAS,)) is not None
    assert _estado(fid) == (True, True, "auto:irrecuperable")


def test_la_cola_no_firma_eventos_de_otra_clase() -> None:
    from services import auditoria_automatica as mod

    with patch.object(mod, "log_event") as firma:
        escritos = mod.firmar(
            [{"event_type": "user.admin_changed", "regla": "x", "resource": "user:1", "detail": ""}]
        )
    assert escritos == 0
    firma.assert_not_called()
