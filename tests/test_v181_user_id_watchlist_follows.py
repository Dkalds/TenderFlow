"""v181 (ADR-030 fase 3, cuarta tanda): ``watchlist_*``, ``follows`` y
``pending_digests`` se identifican por ``user_id``.

* **Unit** (sin BD): quién puede ejecutar ``clave_legada_de_usuario``. La base
  de tests se copia sin permisos, así que con BD no se ve.
* **Postgres** (``tmp_db``): que ``clave_legada_de_usuario`` da exactamente la
  clave de ``shared.identity.user_key_from_email``, que es lo que permite a
  ``db/`` resolver la mitad legacy del predicado sin que nadie le pase la clave.
"""

from __future__ import annotations

import pytest

from db.alembic.versions.v181_user_id_watchlist_follows import _PERMISOS


def test_la_funcion_solo_la_ejecuta_el_rol_de_la_app() -> None:
    funcion = "ON FUNCTION public.clave_legada_de_usuario(integer)"
    for rol in ("PUBLIC", "anon", "authenticated"):
        assert f"REVOKE EXECUTE {funcion} FROM {rol};" in _PERMISOS
    # v59 quitó el EXECUTE por defecto a PUBLIC: el rol de la app lo necesita.
    assert f"GRANT EXECUTE {funcion} TO tenderflow_app;" in _PERMISOS
    assert _PERMISOS.count("GRANT EXECUTE") == 1


@pytest.mark.parametrize(
    "email",
    ["simple@example.com", "MixedCase@Example.COM", "  con.espacios@example.com  ", None],
)
def test_la_funcion_da_la_clave_de_python(tmp_db, email):
    from db.database import connect, now_utc_iso
    from shared.identity import user_key_from_email

    with connect() as c:
        user_id = int(
            c.execute(
                "INSERT INTO users (email, password_hash, created_at) "
                "VALUES (%s, %s, %s) RETURNING id",
                (email, "h", now_utc_iso()),
            ).fetchone()[0]
        )
        clave = c.execute("SELECT clave_legada_de_usuario(%s)", (user_id,)).fetchone()[0]
        sin_usuario = c.execute("SELECT clave_legada_de_usuario(%s)", (user_id + 1000,)).fetchone()
    assert clave == user_key_from_email(email, user_id)
    assert sin_usuario[0] is None
