"""El healthcheck avisa de las alertas que no se evalúan o no salen por correo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import patch


def _incorporar() -> tuple[list[dict[str, object]], list[str], dict[str, object]]:
    from scheduler.healthcheck import _incorporar_avisos_atrasados

    checks: list[dict[str, object]] = []
    warnings: list[str] = []
    info: dict[str, object] = {}
    _incorporar_avisos_atrasados(checks, warnings, info)
    return checks, warnings, info


def _hace(horas: int) -> str:
    return (datetime.now(UTC) - timedelta(hours=horas)).isoformat()


def test_cuenta_solo_lo_que_paso_el_plazo_de_su_frecuencia(tmp_db) -> None:
    from db.database import connect

    # (frecuencia, horas desde la última evaluación o desde que se encoló)
    casos = [("immediate", 30), ("daily", 41), ("weekly", 9 * 24)]
    a_tiempo = [("immediate", 10), ("daily", 39), ("weekly", 7 * 24)]
    with connect() as c:
        uid = c.execute(
            "INSERT INTO users (email, created_at) VALUES ('a@example.test', '2024-01-01') "
            "RETURNING id"
        ).fetchone()[0]

        def _regla(frecuencia: str, ultima: str | None, *, activa: int = 1, user: int | None = uid):
            c.execute(
                "INSERT INTO watchlist_rules (user_key, user_id, keyword, frequency, active, "
                "created_at, last_notified_at) VALUES ('uk', %s, 'sap', %s, %s, %s, %s)",
                (user, frecuencia, activa, _hace(1000), ultima),
            )

        for i, (frecuencia, horas) in enumerate(casos + a_tiempo):
            _regla(frecuencia, _hace(horas))
            c.execute(
                "INSERT INTO pending_digests (user_key, user_id, recipient_email, entry_id, "
                "licitacion_id, frequency, matched_at) "
                "VALUES ('uk', %s, 'a@example.test', 1, %s, %s, %s)",
                (uid, f"LIC-{i}", frecuencia, _hace(horas)),
            )
        # Nunca evaluada desde que se creó: cuenta.
        _regla("daily", None)
        # En pausa o sin dueño: el job no las evalúa, así que no cuentan.
        _regla("daily", _hace(1000), activa=0)
        _regla("daily", _hace(1000), user=None)
        # Ya enviado: no cuenta por viejo que sea.
        c.execute(
            "INSERT INTO pending_digests (user_key, user_id, recipient_email, entry_id, "
            "licitacion_id, frequency, matched_at, sent) "
            "VALUES ('uk', %s, 'a@example.test', 1, 'LIC-ENVIADA', 'daily', %s, 1)",
            (uid, _hace(1000)),
        )

    checks, warnings, _ = _incorporar()

    assert warnings == ["reglas_sin_evaluar:4", "resumenes_sin_enviar:3"]
    assert checks == [{"name": "avisos_entregados", "ok": False}]


def test_sin_nada_atrasado_no_avisa(tmp_db) -> None:
    checks, warnings, _ = _incorporar()

    assert warnings == []
    assert checks == [{"name": "avisos_entregados", "ok": True}]


def test_no_poder_medirlo_no_tumba_el_informe() -> None:
    with patch(
        "db.repositories.watchlist_rules.reglas_sin_evaluar", side_effect=RuntimeError("BD caída")
    ):
        _, warnings, info = _incorporar()

    assert warnings == ["avisos_atrasados_no_medido"]
    assert "BD caída" in str(info["avisos_atrasados_error"])
