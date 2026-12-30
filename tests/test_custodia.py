"""La API verifica la cadena de auditoría a diario, la purga y deja el resultado a la vista."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from scheduler import custodia
from services.jobs import TIPO_CUSTODIA, enqueue

_JOB: Any = SimpleNamespace(payload={"ambito": "diario"})


@pytest.fixture()
def avisos() -> Iterator[MagicMock]:
    with patch.object(custodia, "notify") as aviso:
        yield aviso


def _sembrar(n: int, *, antiguas: int = 0) -> list[int]:
    """``n`` filas encadenadas de verdad; las primeras ``antiguas``, de hace un año."""
    from db import audit
    from db.database import connect

    real = audit.now_utc_iso
    hace_un_ano = (datetime.now(UTC) - timedelta(days=365)).isoformat()
    for i in range(n):
        with patch.object(
            audit, "now_utc_iso", lambda i=i: hace_un_ano if i < antiguas else real()
        ):
            audit.log_action("u", "s", f"accion-{i}", "detalle-reservado")
    with connect() as c:
        return [int(f[0]) for f in c.execute("SELECT id FROM audit_log ORDER BY id").fetchall()]


@pytest.mark.usefixtures("tmp_db")
def test_la_retencion_borra_por_delante_y_la_cadena_sigue_integra(avisos: MagicMock) -> None:
    """La primera pasada purga; la segunda verifica desde el ancla, sin falsa rotura."""
    _sembrar(6, antiguas=4)

    primera = custodia.verificar_auditoria()
    assert (primera["valid"], primera["checked"], primera["purgadas"]) == (True, 6, 4)
    segunda = custodia.verificar_auditoria()
    assert (segunda["valid"], segunda["checked"], segunda["purgadas"]) == (True, 2, 0)
    avisos.assert_not_called()


@pytest.mark.usefixtures("tmp_db")
def test_una_rotura_avisa_con_el_id_sin_contenido_y_no_purga(avisos: MagicMock) -> None:
    from db.database import connect
    from observability.alerts import AlertLevel

    ids = _sembrar(6, antiguas=4)
    with connect() as c:
        c.execute("UPDATE audit_log SET detail = 'cambiado-a-mano' WHERE id = %s", (ids[2],))

    resultado = custodia.verificar_auditoria()

    assert (resultado["valid"], resultado["first_tampered_id"]) == (False, ids[2])
    avisos.assert_called_once()
    assert avisos.call_args.args[0] is AlertLevel.CRITICAL
    texto = f"{avisos.call_args} {json.dumps(resultado)}"
    assert f"id={ids[2]}" in texto
    assert "cambiado-a-mano" not in texto and "detalle-reservado" not in texto
    with connect() as c:
        fila = c.execute("SELECT COUNT(*) FROM audit_log").fetchone()
    assert fila is not None and fila[0] == 6


# ── Una rotura avisa sin bucle y tiene salida ───────────────────────────────


def _alterar(fila: int) -> None:
    from db.database import connect

    with connect() as c:
        c.execute("UPDATE audit_log SET detail = 'cambiado-a-mano' WHERE id = %s", (fila,))


def _custodia_y_salud() -> dict[str, Any]:
    """Lo que hace un día: la custodia deja su resultado y el healthcheck avisa."""
    from scheduler.healthcheck import alertar

    _terminado(custodia.verificar_auditoria())
    warnings, errors, info, _ = _salud()
    resultado: dict[str, Any] = {
        "status": "critical" if errors else "healthy",
        "warnings": warnings,
        "errors": errors,
        "info": info,
    }
    for _ in range(10):  # tras cada pasada y cada seis horas
        alertar(resultado)
    return resultado


@pytest.mark.usefixtures("tmp_db")
def test_una_rotura_que_persiste_no_avisa_en_bucle() -> None:
    """Salían 11 correos CRITICAL al día, sin fin: diez del healthcheck y uno de la custodia."""
    from db.database import connect

    ids = _sembrar(5)
    _alterar(ids[2])
    with patch("observability.alerts._send_smtp", return_value=True) as correo:
        for _ in range(3):
            _custodia_y_salud()
        assert correo.call_count == 2
        # Al día siguiente, solo el recordatorio del healthcheck.
        with connect() as c:
            c.execute(
                "UPDATE job_locks SET expires_at = "
                "(expires_at::timestamptz - INTERVAL '1 day')::text "
                "WHERE name LIKE 'alert:%%'"
            )
        _custodia_y_salud()
        assert correo.call_count == 3
        # Otra rotura, antes que esa, es otra noticia.
        _alterar(ids[1])
        _custodia_y_salud()
        assert correo.call_count == 5


def test_un_critico_que_no_es_solo_la_cadena_no_se_calla() -> None:
    from scheduler.healthcheck import alertar

    for errores in (["schema_behind"], ["auditoria_rota:3", "schema_behind"], []):
        with patch("scheduler.healthcheck.notify") as aviso:
            alertar({"status": "critical", "warnings": [], "errors": errores, "info": {}})
        assert aviso.call_args.kwargs["dedup_key"] is None


@pytest.mark.usefixtures("tmp_db")
def test_reconocer_una_rotura_la_cierra_deja_rastro_y_reanuda_la_purga(
    avisos: MagicMock,
) -> None:
    from db.audit import reconocer_rotura, verify_hash_chain
    from db.database import connect

    ids = _sembrar(6, antiguas=4)
    _alterar(ids[1])
    assert _custodia_y_salud()["errors"] == [f"auditoria_rota:{ids[1]}"]

    assert reconocer_rotura(ids[1], "restauración de prueba")["valid"] is True

    despues = _custodia_y_salud()
    assert (despues["status"], despues["errors"]) == ("healthy", [])
    with connect() as c:
        vivas = [
            tuple(f)
            for f in c.execute("SELECT id, action, detail FROM audit_log ORDER BY id").fetchall()
        ]
    # La retención que estaba parada se llevó las cuatro antiguas.
    assert [f[0] for f in vivas[:2]] == ids[4:]
    assert vivas[-1][1] == "audit_chain.acknowledged"
    assert "restauración de prueba" in vivas[-1][2] and "cambiado-a-mano" not in vivas[-1][2]
    assert verify_hash_chain()["valid"] is True


@pytest.mark.usefixtures("tmp_db")
def test_tras_reconocer_una_rotura_posterior_vuelve_a_avisar() -> None:
    from db.audit import reconocer_rotura, verify_hash_chain

    ids = _sembrar(5)
    _alterar(ids[1])
    resultado = reconocer_rotura(ids[2], "motivo")
    assert (resultado["valid"], resultado["reconocida_hasta"]) == (True, ids[2])
    _alterar(ids[3])
    assert verify_hash_chain()["first_tampered_id"] == ids[3]


@pytest.mark.usefixtures("tmp_db")
@pytest.mark.parametrize("borrado", ["medio", "cola", "todo"])
def test_reconocer_cierra_tambien_un_borrado(borrado: str) -> None:
    """Una cola borrada además impide escribir: sin salida, tampoco se podría conceder acceso."""
    from db.audit import log_action, reconocer_rotura, verify_hash_chain
    from db.database import connect

    ids = _sembrar(5)
    victimas = {"medio": [ids[2]], "cola": [ids[4]], "todo": ids}[borrado]
    with connect() as c:
        c.execute("DELETE FROM audit_log WHERE id = ANY(%s)", (victimas,))
    assert verify_hash_chain()["valid"] is False

    hasta = {"medio": ids[3], "cola": ids[3], "todo": 0}[borrado]
    assert reconocer_rotura(hasta, "motivo")["valid"] is True
    log_action("u", "s", "despues")
    assert verify_hash_chain()["valid"] is True
    with connect() as c:
        fila = c.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'despues'").fetchone()
    assert fila is not None and fila[0] == 1


@pytest.mark.usefixtures("tmp_db")
def test_reconocer_cierra_un_cambio_de_clave_y_un_ancla_de_purga_falsa(
    monkeypatch: pytest.MonkeyPatch, avisos: MagicMock
) -> None:
    from pydantic import SecretStr

    from config.settings import settings
    from db.audit import reconocer_rotura, verify_hash_chain

    ids = _sembrar(6, antiguas=2)
    assert custodia.verificar_auditoria()["purgadas"] == 2
    monkeypatch.setattr(settings, "AUDIT_HMAC_KEY", SecretStr("otra-clave-sintetica"))
    assert "ancla de purga" in str(verify_hash_chain()["error"])
    assert reconocer_rotura(ids[-1], "clave perdida")["valid"] is True


@pytest.mark.usefixtures("tmp_db")
def test_no_se_reconoce_lo_que_no_esta_roto_ni_a_medias() -> None:
    from db.audit import reconocer_rotura, verify_hash_chain
    from db.database import connect

    ids = _sembrar(4)
    with pytest.raises(ValueError, match="no consta como rota"):
        reconocer_rotura(ids[0], "motivo")
    _alterar(ids[2])
    for hasta, motivo in (
        (ids[1], "motivo"),
        (ids[3] + 99, "motivo"),
        (0, "motivo"),
        (ids[2], " "),
    ):
        with pytest.raises(ValueError):
            reconocer_rotura(hasta, motivo)
    assert verify_hash_chain()["first_tampered_id"] == ids[2]

    # Desde la base, sin la clave, no se puede tapar una rotura.
    with connect() as c:
        c.execute(
            "INSERT INTO audit_chain_state (chain_name, head_hash, entry_count, state_hmac, "
            "updated_at) SELECT 'audit_log.reconocida', this_hash, id, 'falsa', created_at "
            "FROM audit_log WHERE id = %s",
            (ids[2],),
        )
    assert verify_hash_chain()["valid"] is False


@pytest.mark.usefixtures("tmp_db")
def test_el_comando_reconoce_y_pide_otra_verificacion(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from pydantic import SecretStr

    from config.settings import settings
    from db.repositories.jobs import JobsRepository
    from scripts.verify_audit_chain import reconocer

    monkeypatch.setattr(settings, "AUDIT_HMAC_KEY", SecretStr(""))
    ids = _sembrar(3)
    _alterar(ids[1])
    assert reconocer(ids[1], "motivo") == 2
    assert "AUDIT_HMAC_KEY" in capsys.readouterr().out

    monkeypatch.setattr(settings, "AUDIT_HMAC_KEY", SecretStr("development-only-audit-key"))
    assert reconocer(ids[1], "motivo") == 0
    assert "ÍNTEGRA" in capsys.readouterr().out
    assert [j["estado"] for j in JobsRepository().ultimos(TIPO_CUSTODIA)] == ["pending"]


def test_no_poder_leer_la_cadena_no_es_una_rotura(avisos: MagicMock) -> None:
    sin_leer = {"valid": None, "checked": 0, "first_tampered_id": None, "error": "BD caída"}
    with (
        patch("db.audit.verify_hash_chain", return_value=sin_leer),
        pytest.raises(RuntimeError, match="no verificable"),
    ):
        custodia.verificar_auditoria()
    avisos.assert_not_called()


def test_que_falle_la_edad_de_los_secretos_no_impide_verificar() -> None:
    with (
        patch("services.secretos_edad.medir", side_effect=RuntimeError("detalle interno")),
        patch.object(custodia, "verificar_auditoria", return_value={"valid": True}) as verificar,
    ):
        resultado = custodia.ejecutar_custodia(_JOB)
    assert verificar.call_count == 2
    assert resultado == {
        "secretos": {"error": "RuntimeError"},
        "auditoria": {"valid": True},
        "auditoria_mcp": {"valid": True},
    }


def test_los_dos_trabajos_se_apagan_por_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(custodia.settings, "SECRETOS_EDAD_ENABLED", False)
    monkeypatch.setattr(custodia.settings, "AUDITORIA_VERIFICACION_ENABLED", False)
    apagada = {"apagada": True}
    assert custodia.ejecutar_custodia(_JOB) == {
        "secretos": apagada,
        "auditoria": apagada,
        "auditoria_mcp": apagada,
    }


# ── La cadena del MCP es otra, y se custodia igual ──────────────────────────


def _sembrar_mcp(n: int) -> list[int]:
    from db.audit import registrar_mcp
    from db.database import connect

    for i in range(n):
        registrar_mcp("anon", "mcp.consultar_sql", f'{{"args": {i}}}', user_id=None)
    with connect() as c:
        return [int(f[0]) for f in c.execute("SELECT id FROM mcp_audit_log ORDER BY id").fetchall()]


@pytest.mark.usefixtures("tmp_db")
def test_una_rotura_en_la_cadena_del_mcp_no_toca_la_general(avisos: MagicMock) -> None:
    from db.audit import CADENA_MCP, log_action, reconocer_rotura, verify_hash_chain
    from db.database import connect

    _sembrar(2)
    ids = _sembrar_mcp(3)
    with connect() as c:
        c.execute("UPDATE mcp_audit_log SET detail = 'a mano' WHERE id = %s", (ids[1],))

    with patch("services.secretos_edad.medir", return_value={}):
        resultado: dict[str, Any] = custodia.ejecutar_custodia(_JOB)

    assert resultado["auditoria"]["valid"] is True
    assert resultado["auditoria_mcp"]["first_tampered_id"] == ids[1]
    avisos.assert_called_once()
    assert "mcp_audit_log" in avisos.call_args.args[1]

    # Se reconoce en la suya: el evento queda ahí y la general sigue sin enterarse.
    assert reconocer_rotura(ids[1], "motivo", CADENA_MCP)["valid"] is True
    log_action("u", "s", "otra", "d")
    assert verify_hash_chain()["checked"] == 3
    with connect() as c:
        ultima = c.execute("SELECT action FROM mcp_audit_log ORDER BY id DESC LIMIT 1").fetchone()
    assert ultima is not None and ultima[0] == "audit_chain.acknowledged"


@pytest.mark.usefixtures("tmp_db")
def test_una_cabecera_copiada_de_la_otra_cadena_no_vale() -> None:
    """Sin el nombre de la cadena en la firma, vaciar la del MCP y ponerle la fila de la
    general, con su ancla firmada, pasaría por íntegra."""
    from db.audit import CADENA_MCP, verify_hash_chain
    from db.database import connect

    _sembrar(2)
    _sembrar_mcp(2)
    with connect() as c:
        c.execute("DELETE FROM mcp_audit_log")
        c.execute(
            "INSERT INTO mcp_audit_log (user_key, session_hash, action, detail, created_at, "
            "prev_hash, this_hash, hash_version) SELECT user_key, session_hash, action, detail, "
            "created_at, prev_hash, this_hash, hash_version FROM audit_log ORDER BY id"
        )
        c.execute(
            "UPDATE audit_chain_state m SET head_hash = g.head_hash, "
            "entry_count = g.entry_count, state_hmac = g.state_hmac FROM audit_chain_state g "
            "WHERE m.chain_name = 'mcp_audit_log' AND g.chain_name = 'audit_log'"
        )
    assert verify_hash_chain(CADENA_MCP)["valid"] is False


@pytest.mark.usefixtures("tmp_db")
def test_escribir_en_la_cadena_del_mcp_no_espera_al_candado_de_la_general() -> None:
    from db import audit
    from db.database import connect

    with connect() as c:
        audit._serialize_audit_chain_write(c, audit.CADENA_GENERAL)
        assert len(_sembrar_mcp(1)) == 1


@pytest.mark.usefixtures("tmp_db")
def test_la_retencion_purga_la_cadena_del_mcp_y_sigue_integra() -> None:
    from db.audit import CADENA_MCP, purgar_extremo_antiguo, verify_hash_chain

    _sembrar_mcp(3)
    assert purgar_extremo_antiguo("9999", apply=True, cadena=CADENA_MCP) == 2
    assert verify_hash_chain(CADENA_MCP)["valid"] is True
    _sembrar_mcp(1)
    assert verify_hash_chain(CADENA_MCP)["checked"] == 2


# ── Actions no tiene la clave: ni verifica ni purga la cadena ────────────────


@pytest.mark.usefixtures("tmp_db")
def test_la_retencion_sin_clave_deja_la_cadena_a_la_api(monkeypatch: pytest.MonkeyPatch) -> None:
    """Antes el paso ``retention_cleanup`` (bloqueante) fallaría desde la primera fila vencida."""
    from pydantic import SecretStr

    from config.settings import settings
    from db.database import connect
    from scheduler.retention import exigir_completa, run_retention

    _sembrar(3, antiguas=2)
    monkeypatch.setattr(settings, "AUDIT_HMAC_KEY", SecretStr(""))
    monkeypatch.setattr(settings, "ENV", "prod")

    resultado = run_retention(apply=True)

    exigir_completa(resultado)
    assert resultado["audit_log"] == 0
    with connect() as c:
        fila = c.execute("SELECT COUNT(*) FROM audit_log").fetchone()
    assert fila is not None and fila[0] == 3


# ── El cierre pone el reloj y la cola lo ejecuta ─────────────────────────────


@pytest.mark.usefixtures("tmp_db")
def test_el_cierre_lo_encola_una_vez_al_dia_y_el_worker_deja_el_resultado() -> None:
    from db.repositories.jobs import JobsRepository
    from scheduler.pipeline_pasos_impl import _run_custodia
    from scheduler.worker import Worker

    _run_custodia()
    _run_custodia()
    (job,) = JobsRepository().ultimos(TIPO_CUSTODIA)
    assert job["estado"] == "pending"

    with patch("services.secretos_edad.medir", return_value={"comprobados": 0}):
        assert Worker(worker_id="w").procesar_tanda() == 1

    (job,) = JobsRepository().ultimos(TIPO_CUSTODIA)
    assert job["estado"] == "done"
    assert json.loads(job["resultado_json"] or "")["auditoria"]["valid"] is True


# ── Lo que enseña el healthcheck ─────────────────────────────────────────────


def _salud() -> tuple[list[str], list[str], dict[str, object], list[dict[str, object]]]:
    from scheduler.healthcheck import _incorporar_auditoria

    checks: list[dict[str, object]] = []
    warnings: list[str] = []
    errors: list[str] = []
    info: dict[str, object] = {}
    _incorporar_auditoria(checks, warnings, errors, info)
    return warnings, errors, info, checks


def _terminado(auditoria: dict[str, object], *, hace_dias: int = 0) -> None:
    from db.database import connect

    job_id = enqueue(TIPO_CUSTODIA, {"ambito": "diario"}, deduplicar=False)
    with connect() as c:
        c.execute(
            "UPDATE jobs SET estado = 'done', resultado_json = %s, "
            "updated_at = NOW() - make_interval(days => %s) WHERE id = %s",
            (json.dumps({"secretos": {}, "auditoria": auditoria}), hace_dias, job_id),
        )


@pytest.mark.usefixtures("tmp_db")
def test_el_healthcheck_no_dice_nada_antes_del_primer_cierre() -> None:
    warnings, errors, info, _ = _salud()
    assert (warnings, errors) == ([], [])
    assert info["auditoria"] == "sin verificar todavía"


@pytest.mark.usefixtures("tmp_db")
def test_el_healthcheck_enseña_la_ultima_verificacion() -> None:
    _terminado({"valid": False, "first_tampered_id": 3, "checked": 2})
    _terminado({"valid": True, "first_tampered_id": None, "checked": 9})
    warnings, errors, info, checks = _salud()
    assert (warnings, errors) == ([], [])
    assert str(info["auditoria"]).startswith("íntegra, 9 filas")
    assert checks == [{"name": "auditoria_integra", "ok": True}]


@pytest.mark.usefixtures("tmp_db")
@pytest.mark.parametrize(("fila", "codigo"), [(41, "41"), (None, "cabecera")])
def test_rota_es_critico_y_dice_donde(fila: int | None, codigo: str) -> None:
    from scheduler.healthcheck import _titulo_critico

    _terminado({"valid": False, "first_tampered_id": fila, "checked": 40})
    _, errors, _, checks = _salud()
    assert errors == [f"auditoria_rota:{codigo}"]
    assert checks == [{"name": "auditoria_integra", "ok": False}]
    assert "cadena de auditoría rota" in _titulo_critico(errors)


@pytest.mark.usefixtures("tmp_db")
def test_el_healthcheck_distingue_la_cadena_del_mcp() -> None:
    from db.database import connect
    from scheduler.healthcheck import _titulo_critico

    _terminado({"valid": True, "first_tampered_id": None, "checked": 9})
    with connect() as c:
        c.execute(
            "UPDATE jobs SET resultado_json = %s",
            (
                json.dumps(
                    {
                        "auditoria": {"valid": True, "checked": 9},
                        "auditoria_mcp": {"valid": False, "first_tampered_id": 4, "checked": 3},
                    }
                ),
            ),
        )
    _, errors, info, checks = _salud()
    assert errors == ["auditoria_mcp_rota:4"]
    assert str(info["auditoria"]).startswith("íntegra")
    assert str(info["auditoria_mcp"]).startswith("ROTA")
    assert checks == [{"name": "auditoria_integra", "ok": False}]
    assert "del MCP" in _titulo_critico(errors)


@pytest.mark.usefixtures("tmp_db")
def test_avisa_si_lleva_dias_sin_verificar_o_no_pudo_purgar() -> None:
    _terminado({"valid": True, "checked": 9, "purga_error": "x"}, hace_dias=4)
    warnings, errors, _, _ = _salud()
    assert errors == []
    assert warnings == ["auditoria_purga_fallida", "auditoria_sin_verificar"]


@pytest.mark.usefixtures("tmp_db")
def test_avisa_si_se_encola_y_nadie_la_termina() -> None:
    from db.database import connect

    enqueue(TIPO_CUSTODIA, {"ambito": "diario"})
    assert _salud()[0] == []
    with connect() as c:
        c.execute("UPDATE jobs SET created_at = NOW() - INTERVAL '4 days'")
    assert _salud()[0] == ["auditoria_sin_verificar"]


@pytest.mark.parametrize(("dias", "avisa"), [(1, False), (4, True)])
def test_avisa_si_actions_deja_de_medir_sus_secretos(dias: int, avisa: bool) -> None:
    from db.repositories.secretos_huellas import EdadSecreto
    from scheduler import healthcheck

    hace = datetime.now(UTC) - timedelta(days=dias)
    actions = EdadSecreto(
        plano="actions",
        nombre="DATABASE_URL",
        vista_desde=hace,
        estrenada=False,
        comprobada_en=hace,
    )
    api = EdadSecreto(**{**actions, "plano": "api", "comprobada_en": datetime.now(UTC)})
    avisos: list[str] = []
    with patch("db.repositories.secretos_huellas.edades", return_value=[api, actions]):
        healthcheck._incorporar_secretos_de_actions(avisos, {})
    assert avisos == (["secretos_edad_actions_sin_medir"] if avisa else [])
