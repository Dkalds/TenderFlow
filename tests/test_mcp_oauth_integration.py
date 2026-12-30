"""Persistencia OAuth del MCP interno (``db/mcp_oauth.py``), contra Postgres.

- Solo se guarda ``sha256(token)``: el secreto en claro no aparece en ninguna columna.
- Un código o un refresh se consume **una sola vez**, y el consumo es atómico en
  la base; reutilizarlo revoca la familia entera.
- Caducado o revocado equivale a inexistente para ``obtener_token``.
- Las dos tablas tienen RLS activa (sin FORCE).
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from types import ModuleType
from typing import Any

import psycopg.errors
import pytest

import db.mcp_oauth as modulo
from db.connection import connect, connect_read, now_utc
from db.mcp_oauth import (
    TipoToken,
    TokenNuevo,
    buscar_token,
    consumir_token,
    consumir_y_emitir,
    guardar_cliente,
    guardar_token,
    hash_token,
    obtener_cliente,
    obtener_token,
    purgar,
    revocar_de_usuario,
    revocar_familia,
    revocar_token,
)
from db.users import create_user

CLIENTE = "cliente-1"
_HORA = timedelta(hours=1)
Canje = tuple[dict[str, Any] | None, bool]


@pytest.fixture()
def cliente(db: ModuleType) -> str:
    guardar_cliente(
        CLIENTE, "Claude", ["https://claude.ai/api/mcp/auth_callback"], {"grant_types": ["x"]}
    )
    return CLIENTE


@pytest.fixture()
def usuario(db: ModuleType) -> int:
    return create_user(email="admin@example.com", password_hash="x")  # pragma: allowlist secret


@pytest.fixture()
def nuevo(cliente: str, usuario: int) -> Callable[..., None]:
    def _guardar(token: str, kind: str = "access", **extra: Any) -> None:
        params: dict[str, Any] = {
            "kind": kind,
            "client_id": cliente,
            "user_id": usuario,
            "family_id": None,
            "scopes": ["mcp:read"],
            "datos": None,
            "expires_at": now_utc() + _HORA,
        }
        guardar_token(token, **{**params, **extra})

    return _guardar


@pytest.fixture()
def canjear(cliente: str, usuario: int) -> Callable[..., Canje]:
    """Consume ``token`` y emite el par ``a-<sufijo>`` / ``r-<sufijo>``."""

    def _canjear(token: str, kind: TipoToken, sufijo: object, **extra: Any) -> Canje:
        futuro = now_utc() + _HORA
        par = [
            TokenNuevo(f"a-{sufijo}", "access", cliente, usuario, ["mcp:read"], futuro),
            TokenNuevo(f"r-{sufijo}", "refresh", cliente, usuario, ["mcp:read"], futuro),
        ]
        return consumir_y_emitir(token, kind, par, **extra)

    return _canjear


def _par(leer: Callable[[str, TipoToken], dict[str, Any] | None], sufijo: object) -> list[Any]:
    """Familias del par emitido con ``sufijo`` que ve ``leer`` (vacío si no ve ninguno)."""
    filas = (leer(f"a-{sufijo}", "access"), leer(f"r-{sufijo}", "refresh"))
    return [fila["family_id"] for fila in filas if fila is not None]


def _columna(consulta: str) -> set[str]:
    with connect_read() as c:
        return {str(f[0]) for f in c.execute(consulta).fetchall()}


def test_hash_token_es_sha256_hex() -> None:
    assert (
        hash_token("abc")
        == (
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"  # pragma: allowlist secret
        )
    )


def test_cliente_upsert_idempotente(db: ModuleType) -> None:
    guardar_cliente("c", "Uno", ["https://a.example/cb"], {"k": 1})
    guardar_cliente("c", "Dos", ["https://b.example/cb"], {"k": 2})
    fila = obtener_cliente("c")
    assert fila is not None
    assert fila["client_name"] == "Dos"
    assert fila["redirect_uris"] == ["https://b.example/cb"]
    assert fila["datos"] == {"k": 2}
    assert obtener_cliente("no-existe") is None


def test_token_se_guarda_hasheado_y_se_lee_por_su_tipo(nuevo: Callable[..., None]) -> None:
    nuevo("en-claro", family_id="fam", datos={"resource": "https://mcp.example/mcp"})
    with connect_read() as c:
        (cruda,) = c.execute("SELECT * FROM mcp_oauth_tokens").fetchall()
    assert "en-claro" not in json.dumps(tuple(cruda), default=str)
    fila = obtener_token("en-claro", "access")
    assert fila is not None
    assert fila["token_hash"] == hash_token("en-claro")
    assert fila["scopes"] == ["mcp:read"]
    assert fila["family_id"] == "fam"
    assert fila["datos"] == {"resource": "https://mcp.example/mcp"}
    assert obtener_token("en-claro", "refresh") is None
    assert obtener_token("otro", "access") is None


def test_pendiente_sin_usuario_se_consume_una_sola_vez(nuevo: Callable[..., None]) -> None:
    nuevo("p1", kind="pendiente", user_id=None)
    fila, reutilizado = consumir_token("p1", "pendiente")
    assert fila is not None and fila["user_id"] is None and not reutilizado
    assert consumir_token("p1", "pendiente") == (None, True)
    assert consumir_token("nada", "pendiente") == (None, False)
    nuevo("a1", kind="access")
    assert consumir_token("a1", "pendiente") == (None, False)  # otro tipo


@pytest.mark.parametrize(("kind", "familia"), [("code", None), ("refresh", "fam")])
def test_el_canje_emite_en_la_familia_y_la_reutilizacion_la_revoca(
    nuevo: Callable[..., None],
    canjear: Callable[..., Canje],
    kind: TipoToken,
    familia: str | None,
) -> None:
    nuevo("t0", kind=kind, family_id=familia)
    fila, reutilizado = canjear("t0", kind, 1)
    assert fila is not None and not reutilizado
    assert fila["revoked_at"] is not None
    # Un refresh conserva su familia; un código recuerda la de lo que emitió.
    emitida = fila["family_id"]
    assert emitida == familia if familia else emitida
    assert _par(obtener_token, 1) == [emitida, emitida]
    assert obtener_token("t0", kind) is None

    fila, reutilizado = canjear("t0", kind, 2)
    assert reutilizado and fila is not None
    assert (fila["kind"], fila["family_id"]) == (kind, emitida)
    assert _par(obtener_token, 1) == []
    assert _par(buscar_token, 2) == []  # el segundo intento no emitió nada


def test_family_id_explicito_solo_para_un_codigo(
    nuevo: Callable[..., None], canjear: Callable[..., Canje]
) -> None:
    """Un refresh nunca cambia de familia; un código sí puede recibirla."""
    nuevo("r0", kind="refresh", family_id="fam")
    with pytest.raises(ValueError, match="code"):
        canjear("r0", "refresh", 1, family_id="otra")
    assert obtener_token("r0", "refresh") is not None  # nada se consumió
    assert _par(buscar_token, 1) == []

    nuevo("c1", kind="code")
    fila, reutilizado = canjear("c1", "code", 2, family_id="elegida")
    assert fila is not None and not reutilizado and fila["family_id"] == "elegida"
    assert _par(obtener_token, 2) == ["elegida", "elegida"]


def _carrera(
    monkeypatch: pytest.MonkeyPatch, emitir: Callable[[], Any], rival: Callable[[], Any]
) -> tuple[Any, Any]:
    """``emitir`` gana un canje y se detiene entre consumir y emitir hasta que
    ``rival`` queda **bloqueado por él** (``pg_blocking_pids``, sin dormir).

    Es el hueco en el que una revocación que no toma el cerrojo de familia espera
    la fila del token consumido, la re-evalúa ya consumida y no ve los tokens que
    el ganador inserta a continuación.
    """
    consumido = threading.Event()

    def _pausa(c: Any) -> None:
        pid = c.execute("SELECT pg_backend_pid()").fetchone()[0]
        consumido.set()
        limite = time.monotonic() + 10
        while time.monotonic() < limite:
            with connect_read() as otra:
                bloqueados = otra.execute(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))",
                    (pid,),
                ).fetchone()[0]
            if bloqueados:
                return
            time.sleep(0.01)
        raise AssertionError("el rival nunca llegó a esperar al canje")

    monkeypatch.setattr(modulo, "_antes_de_emitir", _pausa)

    def _rival() -> Any:
        assert consumido.wait(timeout=10)
        return rival()

    with ThreadPoolExecutor(2) as ex:
        primero = ex.submit(emitir)
        segundo = ex.submit(_rival)
        return primero.result(timeout=30), segundo.result(timeout=30)


@pytest.mark.parametrize("rival", ["reutilizar", "revocar_familia", "revocar_de_usuario"])
def test_revocar_alcanza_lo_que_una_rotacion_emite_a_la_vez(
    usuario: int,
    nuevo: Callable[..., None],
    canjear: Callable[..., Canje],
    monkeypatch: pytest.MonkeyPatch,
    rival: str,
) -> None:
    """Sin el cerrojo de familia, el par nuevo quedaba vivo en una familia revocada."""
    nuevo("r0", kind="refresh", family_id="fam")
    canjear("r0", "refresh", 1)
    revocar_token("a-1")
    nuevo("otra", kind="refresh", family_id="fam-b")
    rivales: dict[str, Callable[[], Any]] = {
        "reutilizar": lambda: canjear("r0", "refresh", 3),
        "revocar_familia": lambda: revocar_familia("fam"),
        "revocar_de_usuario": lambda: revocar_de_usuario(usuario),
    }

    (fila, reutilizado), resultado = _carrera(
        monkeypatch, lambda: canjear("r-1", "refresh", 2), rivales[rival]
    )

    assert fila is not None and not reutilizado  # la rotación ganó y emitió su par…
    assert _par(buscar_token, 2) == ["fam", "fam"]
    assert _par(obtener_token, 2) == []  # …y la revocación lo alcanzó
    assert (obtener_token("otra", "refresh") is None) is (rival == "revocar_de_usuario")
    if rival == "reutilizar":
        assert resultado[0] is not None and resultado[1]
    else:  # r-2 y a-2, insertados mientras esperaba (y «otra», si es por usuario)
        assert resultado == (2 if rival == "revocar_familia" else 3)


def test_revocar_de_usuario_alcanza_lo_que_emite_un_codigo_a_la_vez(
    usuario: int,
    nuevo: Callable[..., None],
    canjear: Callable[..., Canje],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Un code no tiene familia hasta que se canjea: la revocación no podía cerrarla antes."""
    nuevo("c1", kind="code")
    (fila, _), _ = _carrera(
        monkeypatch, lambda: canjear("c1", "code", 2), lambda: revocar_de_usuario(usuario)
    )
    assert fila is not None
    assert len(_par(buscar_token, 2)) == 2
    assert _par(obtener_token, 2) == []


def test_desconocido_otro_tipo_o_caducado_no_cambian_nada(
    nuevo: Callable[..., None], canjear: Callable[..., Canje]
) -> None:
    nuevo("a0", kind="access", family_id="fam")
    nuevo("viejo", kind="code", expires_at=now_utc() - timedelta(seconds=1))
    for token, kind in (("nada", "refresh"), ("a0", "refresh"), ("a0", "code"), ("viejo", "code")):
        assert canjear(token, kind, 1) == (None, False), (token, kind)
    assert obtener_token("a0", "access") is not None  # ni consumido ni su familia revocada
    assert _par(buscar_token, 1) == []


def test_si_falla_la_emision_no_se_consume(
    cliente: str, usuario: int, nuevo: Callable[..., None]
) -> None:
    nuevo("r0", kind="refresh", family_id="fam")
    futuro = now_utc() + _HORA
    bueno = TokenNuevo("bueno", "access", cliente, usuario, [], futuro)
    malo = TokenNuevo("malo", "access", "cliente-que-no-existe", usuario, [], futuro)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        consumir_y_emitir("r0", "refresh", [bueno, malo])
    assert obtener_token("r0", "refresh") is not None
    assert buscar_token("bueno", "access") is None  # tampoco quedó el primero


def test_buscar_token_ve_los_revocados_y_caducados_que_obtener_token_no(
    nuevo: Callable[..., None],
) -> None:
    nuevo("vivo", kind="refresh")
    nuevo("rev", kind="refresh", family_id="f")
    nuevo("viejo", kind="refresh", expires_at=now_utc() - timedelta(minutes=1))
    revocar_token("rev")
    revocar_token("no-existe")  # no falla
    revocado = buscar_token("rev", "refresh")
    assert revocado is not None and revocado["revoked_at"] is not None
    assert revocado["family_id"] == "f"
    assert buscar_token("viejo", "refresh") is not None
    assert obtener_token("rev", "refresh") is None
    assert obtener_token("viejo", "refresh") is None
    assert buscar_token("vivo", "refresh") is not None
    assert buscar_token("desconocido", "refresh") is None
    assert buscar_token("vivo", "access") is None  # otro tipo


def test_consumo_concurrente_solo_gana_uno_y_la_familia_queda_revocada(
    nuevo: Callable[..., None], canjear: Callable[..., Canje]
) -> None:
    """El perdedor revoca la familia y alcanza los tokens del ganador."""
    nuevo("r1", kind="refresh", family_id="fam")
    salida = threading.Barrier(2)

    def _consumir(i: int) -> Canje:
        salida.wait(timeout=10)  # los dos hilos arrancan a la vez
        return canjear("r1", "refresh", i)

    with ThreadPoolExecutor(2) as ex:
        res = list(ex.map(_consumir, range(2)))
    assert all(fila is not None for fila, _ in res)
    assert sorted(reutilizado for _, reutilizado in res) == [False, True]
    ganador = next(i for i, (_, reutilizado) in enumerate(res) if not reutilizado)
    assert _par(buscar_token, ganador) == ["fam", "fam"]
    assert _par(buscar_token, 1 - ganador) == []
    assert _par(obtener_token, ganador) == []
    assert obtener_token("r1", "refresh") is None


def test_expires_at_ingenuo_se_rechaza(
    cliente: str, usuario: int, nuevo: Callable[..., None]
) -> None:
    ingenuo = datetime(2030, 1, 1)
    with pytest.raises(ValueError, match="zona horaria"):
        nuevo("x", expires_at=ingenuo)
    with pytest.raises(ValueError, match="zona horaria"):
        TokenNuevo("x", "access", cliente, usuario, [], ingenuo)
    assert buscar_token("x", "access") is None


def test_revocar_familia_y_usuario(usuario: int, nuevo: Callable[..., None]) -> None:
    otro = create_user(email="otro@example.com", password_hash="x")  # pragma: allowlist secret
    nuevo("a1", kind="access", family_id="f1")
    nuevo("r1", kind="refresh", family_id="f1")
    nuevo("r2", kind="refresh", family_id="f2")
    nuevo("o1", kind="refresh", family_id="f3", user_id=otro)

    assert revocar_familia("f1") == 2
    assert revocar_familia("f1") == 0  # ya revocadas: no se cuentan de nuevo
    assert obtener_token("a1", "access") is None
    assert obtener_token("r1", "refresh") is None
    assert obtener_token("r2", "refresh") is not None

    assert revocar_de_usuario(usuario) == 1
    assert obtener_token("r2", "refresh") is None
    assert obtener_token("o1", "refresh") is not None


def test_borrar_al_usuario_o_al_cliente_borra_sus_tokens(
    cliente: str, usuario: int, nuevo: Callable[..., None]
) -> None:
    nuevo("u1", kind="refresh")
    nuevo("p", kind="pendiente", user_id=None)
    hashes = "SELECT token_hash FROM mcp_oauth_tokens"
    with connect() as c:
        c.execute("DELETE FROM users WHERE id = %s", (usuario,))
    assert _columna(hashes) == {hash_token("p")}  # la pendiente no era de nadie
    with connect() as c:
        c.execute("DELETE FROM mcp_oauth_clients WHERE client_id = %s", (cliente,))
    assert _columna(hashes) == set()


@pytest.mark.parametrize(
    ("kind", "con_usuario"),
    [("otro", True), ("code", False), ("access", False), ("refresh", False)],
)
def test_la_base_rechaza_un_tipo_invalido_y_un_token_sin_usuario(
    cliente: str, usuario: int, kind: str, con_usuario: bool
) -> None:
    with pytest.raises(psycopg.errors.CheckViolation), connect() as c:
        c.execute(
            "INSERT INTO mcp_oauth_tokens (token_hash, kind, client_id, user_id, expires_at) "
            "VALUES ('h', %s, %s, %s, now())",
            (kind, cliente, usuario if con_usuario else None),
        )


def test_las_tablas_nacen_con_rls_sin_force(db: ModuleType) -> None:
    with connect_read() as c:
        filas = c.execute(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
            "FROM pg_class c WHERE c.relname IN ('mcp_oauth_clients', 'mcp_oauth_tokens') "
            "AND c.relnamespace = current_schema()::regnamespace ORDER BY 1"
        ).fetchall()
    assert [tuple(f) for f in filas] == [
        ("mcp_oauth_clients", True, False),
        ("mcp_oauth_tokens", True, False),
    ]


def test_purgar_borra_lo_caducado_y_lo_huerfano(nuevo: Callable[..., None], usuario: int) -> None:
    ahora = now_utc()
    dia, semana, mes = (timedelta(days=n, hours=1) for n in (1, 7, 30))
    vigente = -timedelta(days=20)
    # Token, tipo, cuánto hace que caducó, cuánto que se revocó.
    tokens: list[tuple[str, str, timedelta, timedelta | None]] = [
        # pendiente/code: caducados hace más de un día → fuera; hace menos → se quedan.
        ("pend-vieja", "pendiente", dia, None),
        ("code-viejo", "code", dia, dia),
        ("pend-reciente", "pendiente", _HORA, None),
        # access/refresh: revocados o caducados hace más de 30 días → fuera; hace
        # una semana se quedan (el refresh rotado sigue delatando su reutilización).
        ("access-caducado", "access", mes, None),
        ("refresh-revocado", "refresh", vigente, mes),
        ("access-caducado-hace-una-semana", "access", semana, None),
        ("refresh-revocado-hace-una-semana", "refresh", vigente, semana),
        ("access-vivo", "access", vigente, None),
    ]
    for token, kind, caduco_hace, revocado_hace in tokens:
        nuevo(token, kind, user_id=None if kind == "pendiente" else usuario)
        revocado = None if revocado_hace is None else ahora - revocado_hace
        with connect() as c:
            c.execute(
                "UPDATE mcp_oauth_tokens SET expires_at = %s, revoked_at = %s "
                "WHERE token_hash = %s",
                (ahora - caduco_hace, revocado, hash_token(token)),
            )
    # Clientes: viejo y sin tokens → fuera; viejo con tokens o reciente → se quedan.
    for client_id in ("huerfano-viejo", "huerfano-nuevo", "viejo-con-tokens"):
        guardar_cliente(client_id, None, ["http://localhost:1/cb"], {})
    nuevo("access-del-viejo", "access", client_id="viejo-con-tokens")
    with connect() as c:
        c.execute(
            "UPDATE mcp_oauth_clients SET created_at = now() - interval '31 days' "
            "WHERE client_id <> 'huerfano-nuevo'"
        )

    assert purgar() == {"peticiones_y_codigos": 2, "tokens": 2, "clientes": 1}

    assert _columna("SELECT token_hash FROM mcp_oauth_tokens") == {
        hash_token(t)
        for t in (
            "pend-reciente",
            "access-caducado-hace-una-semana",
            "refresh-revocado-hace-una-semana",
            "access-vivo",
            "access-del-viejo",
        )
    }
    assert _columna("SELECT client_id FROM mcp_oauth_clients") == {
        CLIENTE,
        "huerfano-nuevo",
        "viejo-con-tokens",
    }
    assert purgar() == {"peticiones_y_codigos": 0, "tokens": 0, "clientes": 0}


def test_recuperar_la_contrasena_revoca_los_tokens_mcp(
    usuario: int, nuevo: Callable[..., None]
) -> None:
    from db.password_reset import consume_reset_token, create_reset_token_for_email

    nuevo("mcp-reset", kind="refresh", family_id="f-reset")
    assert create_reset_token_for_email("admin@example.com", "digest-mcp", "2999-01-01T00:00:00Z")

    assert consume_reset_token("digest-mcp", "hash-nuevo") == usuario  # pragma: allowlist secret

    assert obtener_token("mcp-reset", "refresh") is None


def test_cambiar_la_contrasena_revoca_los_tokens_mcp(
    usuario: int, nuevo: Callable[..., None]
) -> None:
    from db.password_reset import change_password

    nuevo("mcp-cambio", kind="access", family_id="f-cambio")

    assert (
        change_password(usuario, "h-nuevo", sesion_actual="sin-sesion") == 0
    )  # pragma: allowlist secret

    assert obtener_token("mcp-cambio", "access") is None
