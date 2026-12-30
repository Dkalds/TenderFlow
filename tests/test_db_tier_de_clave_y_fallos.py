"""Contra el SQL real: tier de una clave, fallos por cuenta y enlace de reset vigente."""

from __future__ import annotations

from api.auth import create_api_key, hash_api_key
from api.routes.auth import login as auth_mod
from db.database import connect
from db.password_reset import (
    consume_reset_token,
    create_reset_token_for_email,
    reset_token_vigente,
)
from db.rate_limits import (
    clear_login_attempts,
    fallos_recientes,
    is_login_locked_out,
    record_failed_login,
)
from db.repositories.api_keys import ApiKeyRepository, tier_de_clave_por_hash
from db.users import create_user
from services.password_reset import token_hash
from shared.auth_core import hash_password
from tests.usuarios import crear_usuario


def test_el_tier_distingue_la_clave_viva_de_la_que_no_vale(tmp_db):
    """El middleware solo da cubo propio a una clave viva; ``enterprise``
    (``per_minute_limit = 0``) lo es, sin tope, y no «clave inexistente»."""
    uid = crear_usuario("tier@example.test")
    viva, enterprise, revocada, caducada = (
        hash_api_key(create_api_key("tier", user_id=uid)) for _ in range(4)
    )
    repo = ApiKeyRepository()
    repo.revoke_by_id(repo.get_by_hash(revocada)["id"])
    with connect() as c:
        c.execute("UPDATE api_keys SET tier = 'enterprise' WHERE key_hash = %s", (enterprise,))
        c.execute(
            "UPDATE api_keys SET expires_at = '2000-01-01T00:00:00+00:00' WHERE key_hash = %s",
            (caducada,),
        )

    assert tier_de_clave_por_hash(viva)[0] is True
    assert tier_de_clave_por_hash(enterprise) == (True, None)
    assert tier_de_clave_por_hash(revocada) == (False, None)
    assert tier_de_clave_por_hash(caducada) == (False, None)
    assert tier_de_clave_por_hash("0" * 64) == (False, None)


def test_fallos_recientes_cuenta_los_de_la_ventana_y_dice_cuanto_hace_del_ultimo(tmp_db):
    ventana = {"bucket": "login_fail_cuenta", "window_seconds": 3600}
    assert fallos_recientes("c1", **ventana) == (0, 3600)
    for cuenta in ("c1", "c1", "c1", "otra"):
        record_failed_login(cuenta, **ventana)

    fallos, hace = fallos_recientes("c1", **ventana)
    assert fallos == 3
    assert 0 <= hace < 5

    clear_login_attempts("c1", bucket="login_fail_cuenta")
    assert fallos_recientes("c1", **ventana)[0] == 0


def test_el_lockout_lee_por_el_pool_de_lectura_y_sigue_bloqueando_a_los_cinco(tmp_db):
    for _ in range(4):
        record_failed_login("ip-correo")
    assert is_login_locked_out("ip-correo")[0] is False
    record_failed_login("ip-correo")

    bloqueado, restante = is_login_locked_out("ip-correo")
    assert bloqueado is True
    assert 0 < restante <= 300
    # El tope tras apuntar (``max_attempts = 6``) deja pasar exactamente cinco.
    assert is_login_locked_out("ip-correo", max_attempts=6)[0] is False
    record_failed_login("ip-correo")
    assert is_login_locked_out("ip-correo", max_attempts=6)[0] is True

    clear_login_attempts("ip-correo")
    assert is_login_locked_out("ip-correo")[0] is False


def test_el_enlace_de_reset_vigente_se_distingue_de_los_que_no_valen(tmp_db):
    """``password-reset/confirm`` lo mira antes de calcular el argon2 de la nueva."""
    digests = {}
    for nombre, caduca in (("vigente", "2999"), ("caducado", "2000")):
        email = f"{nombre}@example.test"
        crear_usuario(email)
        digests[nombre] = token_hash(f"token-{nombre}-" + "x" * 32)
        assert create_reset_token_for_email(
            email, digests[nombre], f"{caduca}-01-01T00:00:00+00:00"
        )

    assert reset_token_vigente(digests["vigente"]) is True
    assert reset_token_vigente(digests["caducado"]) is False
    assert reset_token_vigente(token_hash("inventado-" + "y" * 32)) is False

    assert consume_reset_token(digests["vigente"], "hash-nuevo") is not None
    assert reset_token_vigente(digests["vigente"]) is False, "un enlace gastado ya no es vigente"


_LOGIN = "/api/v1/auth/login"
_CORREO = "lock@example.com"  # EmailStr rechaza los dominios reservados como .test
_BUENA = "CorrectaClave2026"  # pragma: allowlist secret # gitleaks:allow


def test_el_sexto_intento_seguido_responde_429_aunque_la_contrasena_sea_buena(client):
    create_user(email=_CORREO, password_hash=hash_password(_BUENA))
    for _ in range(5):
        mala = client.post(_LOGIN, json={"email": _CORREO, "password": "mala-clave-1234"})
        assert mala.status_code == 401, mala.text

    bloqueado = client.post(_LOGIN, json={"email": _CORREO, "password": _BUENA})
    assert bloqueado.status_code == 429, bloqueado.text
    assert int(bloqueado.headers["Retry-After"]) >= 1


def test_una_cuenta_con_veinte_fallos_en_la_hora_exige_pausa_entre_intentos(client):
    create_user(email=_CORREO, password_hash=hash_password(_BUENA))
    cuenta = auth_mod._login_account_key(_CORREO)
    for _ in range(auth_mod._LOGIN_CUENTA_UMBRAL):  # de "otras IP": ninguna es la de este cliente
        record_failed_login(
            cuenta,
            bucket=auth_mod._LOGIN_CUENTA_BUCKET,
            window_seconds=auth_mod._LOGIN_CUENTA_VENTANA_S,
        )

    pausado = client.post(_LOGIN, json={"email": _CORREO, "password": _BUENA})

    assert pausado.status_code == 429, pausado.text
    assert 1 <= int(pausado.headers["Retry-After"]) <= auth_mod._LOGIN_CUENTA_PAUSA_BASE_S
