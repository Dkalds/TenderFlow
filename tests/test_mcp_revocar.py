"""Revocación manual de los tokens OAuth del MCP (``scripts/mcp_revocar.py``).

Es la palanca del operador cuando se pierde un portátil o se va alguien.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest
from pydantic import SecretStr

from config import settings
from db.connection import connect_read, now_utc
from db.mcp_oauth import guardar_cliente, guardar_token, obtener_token
from db.users import deactivate_user
from scripts.mcp_revocar import main
from tests.usuarios import crear_usuario

EMAIL = "admin@example.com"


def _conectar(user_id: int, nombre: str, *, client_name: str = "Claude") -> None:
    """Una familia de tokens viva: ``<nombre>-acc`` y ``<nombre>-ref``."""
    guardar_cliente(f"cli-{nombre}", client_name, ["https://claude.ai/api/mcp/auth_callback"], {})
    for token, kind in ((f"{nombre}-acc", "access"), (f"{nombre}-ref", "refresh")):
        guardar_token(
            token,
            kind=kind,
            client_id=f"cli-{nombre}",
            user_id=user_id,
            family_id=f"fam-{nombre}",
            scopes=["mcp:read"],
            datos=None,
            expires_at=now_utc() + timedelta(hours=1),
        )


def _vivo(token: str) -> bool:
    return obtener_token(token, "access") is not None


def _auditoria() -> list[tuple[Any, ...]]:
    with connect_read() as c:
        return [
            tuple(f)
            for f in c.execute(
                "SELECT user_id, detail FROM mcp_audit_log WHERE action = 'mcp.revocacion_manual'"
            ).fetchall()
        ]


@pytest.fixture()
def uid(tmp_db: object) -> int:
    user_id = crear_usuario(EMAIL)
    _conectar(user_id, "claude")
    return user_id


def test_revocar_usuario_inexistente_sale_con_1(
    tmp_db: object, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--email", "nadie@x.es"]) == 1
    assert "nadie@x.es" in capsys.readouterr().err
    assert _auditoria() == []


def test_revocar_cuenta_y_audita(uid: int, capsys: pytest.CaptureFixture[str]) -> None:
    assert _vivo("claude-acc")

    assert main(["--email", EMAIL]) == 0

    assert f"Revocados 2 tokens de {EMAIL}" in capsys.readouterr().out
    assert not _vivo("claude-acc")
    ((quien, detalle),) = _auditoria()
    assert quien == uid
    assert json.loads(detalle) == {"revocados": 2}  # ni el correo ni los tokens

    assert main(["--email", EMAIL]) == 0
    assert f"Revocados 0 tokens de {EMAIL}" in capsys.readouterr().out


def test_el_correo_se_compara_sin_distinguir_mayusculas_y_alcanza_cuentas_dadas_de_baja(
    tmp_db: object, capsys: pytest.CaptureFixture[str]
) -> None:
    """Como el login del MCP; y una cuenta desactivada puede conservar tokens."""
    mixta, baja = crear_usuario("Ana@Empresa.es"), crear_usuario("ANA@empresa.es")
    _conectar(mixta, "mixta")
    _conectar(baja, "baja")
    deactivate_user(baja)

    assert main(["--email", "ana@empresa.es"]) == 0

    salida = capsys.readouterr().out
    assert "Revocados 2 tokens de Ana@Empresa.es" in salida
    assert "Revocados 2 tokens de ANA@empresa.es" in salida
    assert not _vivo("mixta-acc") and not _vivo("baja-acc")
    assert sorted(f[0] for f in _auditoria()) == sorted([mixta, baja])


def test_en_prod_sin_clave_de_auditoria_no_revoca_y_sale_con_2(
    uid: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(settings, "AUDIT_HMAC_KEY", SecretStr(""))

    assert main(["--email", EMAIL]) == 2

    assert "AUDIT_HMAC_KEY" in capsys.readouterr().err
    assert _vivo("claude-acc")
    assert _auditoria() == []


def test_listar_y_revocar_una_sola_familia(uid: int, capsys: pytest.CaptureFixture[str]) -> None:
    _conectar(uid, "insp", client_name="Inspector")

    assert main(["--email", EMAIL, "--listar"]) == 0
    listado = capsys.readouterr().out
    assert "fam-claude" in listado and "Claude" in listado
    assert "fam-insp" in listado and "Inspector" in listado
    assert "claude-acc" not in listado and "insp-acc" not in listado
    assert _auditoria() == []

    assert main(["--email", EMAIL, "--familia", "fam-insp"]) == 0
    salida = capsys.readouterr().out
    assert "Revocados 2 tokens" in salida and "fam-insp" in salida
    assert not _vivo("insp-acc") and _vivo("claude-acc")
    ((_, detalle),) = _auditoria()
    assert json.loads(detalle) == {"revocados": 2, "family_id": "fam-insp"}
