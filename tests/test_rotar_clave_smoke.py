"""``SMOKE_API_KEY`` se rota sin manos y morir a mitad no deja el smoke sin clave.

La mitad de la API corre de verdad (el worker consume el job contra Postgres); solo
se sustituyen las dos salidas de la red: la prueba contra producción y ``gh``.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from db.repositories.api_keys import ApiKeyRepository
from scheduler.custodia import GRACIA_SMOKE_DIAS
from scheduler.jobs import rotar_clave_smoke as rotacion
from scheduler.jobs.rotar_clave_smoke import RotacionFallida, rotar
from services.auth import hash_api_key
from tests.claves import clave_de_prueba

_SCOPES = "analytics:read,licitaciones:read"
_PUBLICA = (
    rsa.generate_private_key(public_exponent=65537, key_size=2048)
    .public_key()
    .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    .decode()
)


def _entorno(clave: str, **otros: str) -> dict[str, str]:
    return {
        "SMOKE_API_KEY": clave,
        "SMOKE_BASE_URL": "https://api.example.test",
        "GITHUB_REPOSITORY": "ejemplo/repo",
        "ROTACION_GITHUB_TOKEN": "token-sintetico",
        **otros,
    }


def _id(clave: str) -> int | None:
    fila = ApiKeyRepository().get_by_hash(hash_api_key(clave))
    return int(fila["id"]) if fila else None


def _envejecer(dias: int) -> None:
    from db.database import connect

    with connect() as c:
        c.execute(
            "UPDATE api_keys SET created_at = %s",
            ((datetime.now(UTC) - timedelta(days=dias)).isoformat(),),
        )


@pytest.fixture()
def smoke(tmp_db: Any) -> Iterator[dict[str, Any]]:
    """La clave vieja, y el mundo de fuera: lo que ``gh`` guarda y la API del sondeo."""
    clave = clave_de_prueba("smoke", scopes=_SCOPES)
    _envejecer(70)
    mundo: dict[str, Any] = {"secret": clave, "orden": [], "gh_falla": False}

    def probar(_base: str, token: str) -> None:
        assert _id(token) is not None, "la clave nueva no abre la API"
        mundo["orden"].append("probar")

    def gh(_repo: str, token: str, _admin: str) -> None:
        mundo["orden"].append("escribir")
        if mundo["gh_falla"]:
            raise RotacionFallida("gh salió con 1")
        mundo["secret"] = token

    with (
        patch.object(rotacion, "_probar", side_effect=probar),
        patch.object(rotacion, "_escribir_secret", side_effect=gh),
        # Mientras el runner espera, la API consume la cola.
        patch.object(rotacion.time, "sleep", side_effect=lambda _s: _la_api_consume()),
    ):
        yield mundo


def _la_api_consume() -> None:
    from scheduler.worker import Worker

    Worker(worker_id="w").procesar_tanda()


def _auditados() -> list[dict[str, str]]:
    """Lo que la rotación dejó en ``audit_log``, en orden."""
    from db.database import connect

    with connect() as c:
        filas = c.execute(
            "SELECT action, detail FROM audit_log WHERE detail LIKE '%%auto:rotacion_smoke%%' "
            "ORDER BY id"
        ).fetchall()
    return [
        {
            "evento": str(f[0]),
            "detail": str(f[1]),
            "resource": str(f[1]).split("resource=")[1].split(" | ")[0],
        }
        for f in filas
    ]


def _caduca(clave_id: int) -> datetime:
    clave = ApiKeyRepository().get_rotatable(clave_id)
    assert clave is not None and clave["expires_at"]
    return datetime.fromisoformat(clave["expires_at"])


def test_rota_prueba_escribe_y_deja_dos_dias_a_la_vieja(
    smoke: dict[str, Any], capfd: pytest.CaptureFixture[str]
) -> None:
    from db.database import connect

    vieja = smoke["secret"]
    assert "Rotada" in rotar(_entorno(vieja))
    _la_api_consume()

    nueva = smoke["secret"]
    assert nueva != vieja
    assert smoke["orden"] == ["probar", "escribir"]
    id_vieja, id_nueva = _id(vieja), _id(nueva)
    assert id_vieja is not None and id_nueva is not None
    assert _caduca(id_vieja) < datetime.now(UTC) + timedelta(days=GRACIA_SMOKE_DIAS, minutes=1)
    assert [e["resource"] for e in _auditados()] == [f"api_key:{id_vieja}"] * 2
    assert _caduca(id_nueva) > datetime.now(UTC) + timedelta(days=80)
    anterior, sustituta = (ApiKeyRepository().get_rotatable(i) for i in (id_vieja, id_nueva))
    assert anterior is not None and sustituta is not None
    for campo in ("scopes", "user_id", "tier", "organization_id"):
        assert anterior[campo] == sustituta[campo]  # type: ignore[literal-required]  # claves del TypedDict

    # El token no queda en claro ni en la cola ni en la salida del proceso.
    with connect() as c:
        cola = str(c.execute("SELECT payload_json, resultado_json FROM jobs").fetchall())
    salida = "".join(capfd.readouterr())
    for valor in (vieja, nueva):
        assert valor not in cola and valor not in salida and valor[:8] not in salida


def test_si_muere_antes_de_escribir_la_vieja_sigue_y_la_huerfana_se_revoca(
    smoke: dict[str, Any],
) -> None:
    vieja = smoke["secret"]
    smoke["gh_falla"] = True
    with pytest.raises(RotacionFallida):
        rotar(_entorno(vieja))
    id_vieja = _id(vieja)
    assert id_vieja is not None
    assert _caduca(id_vieja) > datetime.now(UTC) + timedelta(days=80)
    huerfana = id_vieja + 1
    assert ApiKeyRepository().get_rotatable(huerfana) is not None

    smoke["gh_falla"] = False
    assert "Rotada" in rotar(_entorno(vieja))
    assert ApiKeyRepository().get_rotatable(huerfana) is None
    assert _id(smoke["secret"]) == huerfana + 1
    # Que se revocara sola consta, con la regla que lo hizo.
    (revocada,) = [e for e in _auditados() if e["evento"] == "api_key.revoked"]
    assert revocada["resource"] == f"api_key:{huerfana}"
    assert "auto:rotacion_smoke" in revocada["detail"]


def test_si_la_api_muere_tras_emitir_el_reintento_no_deja_otra_clave_viva(
    smoke: dict[str, Any],
) -> None:
    """La emitida antes de morir no llegó al resultado del job: hay que encontrarla igual."""
    from db.database import connect

    vieja = smoke["secret"]
    # Una clave ajena del mismo dueño, hecha a mano antes: no se toca.
    id_vieja = _id(vieja)
    assert id_vieja is not None
    fila = ApiKeyRepository().get_rotatable(id_vieja)
    assert fila is not None and fila["user_id"] is not None
    otra = clave_de_prueba("otra", scopes=_SCOPES, user_id=fila["user_id"])

    real = ApiKeyRepository.get_by_hash
    muertes = iter([RuntimeError("proceso muerto")])

    def muere_una_vez(self: ApiKeyRepository, key_hash: str) -> Any:
        if (muerte := next(muertes, None)) is not None:
            raise muerte
        return real(self, key_hash)

    def reintento(_s: float) -> None:
        _la_api_consume()
        with connect() as c:
            c.execute("UPDATE jobs SET run_after = NOW() WHERE estado = 'pending'")

    with (
        patch.object(ApiKeyRepository, "get_by_hash", muere_una_vez),
        patch.object(rotacion.time, "sleep", side_effect=reintento),
    ):
        assert "Rotada" in rotar(_entorno(vieja))
    with connect() as c:
        vivas = {
            int(f[0]) for f in c.execute("SELECT id FROM api_keys WHERE is_active = 1").fetchall()
        }
    assert vivas == {id_vieja, _id(otra), _id(smoke["secret"])}


def test_una_peticion_atrasada_no_revoca_la_clave_que_ya_se_guardo(smoke: dict[str, Any]) -> None:
    from services.jobs import TIPO_EMITIR_CLAVE_SMOKE, enqueue

    vieja = smoke["secret"]
    id_vieja = _id(vieja)
    atrasada = enqueue(
        TIPO_EMITIR_CLAVE_SMOKE,
        {"clave_id": id_vieja, "publica": _PUBLICA},
        run_after=datetime.now(UTC) + timedelta(hours=1),
    )
    assert "Rotada" in rotar(_entorno(vieja))

    from db.database import connect

    with connect() as c:
        c.execute("UPDATE jobs SET run_after = NOW() WHERE id = %s", (atrasada,))
    _la_api_consume()
    guardada = _id(smoke["secret"])
    assert guardada is not None and ApiKeyRepository().get_rotatable(guardada) is not None


def test_si_muere_despues_de_escribir_la_pasada_siguiente_acorta_la_vieja(
    smoke: dict[str, Any],
) -> None:
    vieja = smoke["secret"]
    id_vieja = _id(vieja)
    assert id_vieja is not None
    # El runner muere justo tras `gh`: no llega a pedir el cierre.
    encolar = rotacion.enqueue

    def muere_al_cerrar(tipo: str, payload: dict[str, Any]) -> int:
        if smoke["secret"] != vieja:
            raise RuntimeError("muerto")
        return encolar(tipo, payload)

    with patch.object(rotacion, "enqueue", side_effect=muere_al_cerrar):
        with pytest.raises(RuntimeError):
            rotar(_entorno(vieja))
    _la_api_consume()
    assert _caduca(id_vieja) > datetime.now(UTC) + timedelta(days=80)

    assert rotar(_entorno(smoke["secret"])) == "No toca todavía."
    _la_api_consume()
    acortada = _caduca(id_vieja)
    assert acortada < datetime.now(UTC) + timedelta(days=GRACIA_SMOKE_DIAS, minutes=1)
    # Repetir no alarga la gracia.
    rotar(_entorno(smoke["secret"]))
    _la_api_consume()
    assert _caduca(id_vieja) == acortada


def test_si_la_nueva_no_abre_la_api_no_se_guarda(smoke: dict[str, Any]) -> None:
    vieja = smoke["secret"]
    with patch.object(rotacion, "_probar", side_effect=RuntimeError("401")):
        with pytest.raises(RuntimeError):
            rotar(_entorno(vieja))
    assert smoke["secret"] == vieja
    assert smoke["orden"] == []


def test_no_rota_una_clave_reciente(smoke: dict[str, Any]) -> None:
    _envejecer(10)
    assert rotar(_entorno(smoke["secret"])) == "No toca todavía."
    assert smoke["orden"] == []


def test_una_clave_con_mas_permisos_se_rota_a_mano(smoke: dict[str, Any]) -> None:
    """Ni quien pueda escribir en la cola obtiene por aquí una clave de administración."""
    amplia = clave_de_prueba("smoke-amplia", scopes="*")
    _envejecer(70)
    with pytest.raises(RotacionFallida, match="más permisos"):
        rotar(_entorno(amplia))
    assert smoke["orden"] == []


def test_una_clave_que_no_esta_en_la_base_lo_dice(smoke: dict[str, Any]) -> None:
    with pytest.raises(RotacionFallida, match="no está viva"):
        rotar(_entorno("clave-que-no-existe"))


def test_sin_token_no_hace_nada_y_lo_dice(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ROTACION_GITHUB_TOKEN", raising=False)
    with patch.object(rotacion, "ApiKeyRepository") as repo:
        assert rotacion.main() == 0
    repo.assert_not_called()
    salida = "".join(capfd.readouterr())
    assert "::notice" in salida and "Apagada" in salida


def test_el_valor_va_a_gh_por_stdin_y_un_fallo_no_lo_repite() -> None:
    hecho = MagicMock(returncode=1, stderr="valor-nuevo rechazado")
    with patch.object(rotacion.subprocess, "run", return_value=hecho) as run:
        with pytest.raises(RotacionFallida) as fallo:
            rotacion._escribir_secret("ejemplo/repo", "valor-nuevo", "token-sintetico")
    argumentos = run.call_args.args[0]
    assert "valor-nuevo" not in argumentos and "token-sintetico" not in argumentos
    assert run.call_args.kwargs["input"] == "valor-nuevo"
    assert run.call_args.kwargs["env"]["GH_TOKEN"] == "token-sintetico"
    assert "valor-nuevo" not in str(fallo.value)
