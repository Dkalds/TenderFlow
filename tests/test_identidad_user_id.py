"""La identidad de quien actúa es ``user_id``, nunca el correo (ADR-030), sin base de datos."""

from __future__ import annotations

from typing import Any

import pytest


def test_la_clave_legada_solo_la_ejecuta_el_rol_de_la_app() -> None:
    """La base de tests se copia sin permisos: con BD no se ve."""
    from db.alembic.versions.v181_user_id_watchlist_follows import _PERMISOS

    funcion = "ON FUNCTION public.clave_legada_de_usuario(integer)"
    for rol in ("PUBLIC", "anon", "authenticated"):
        assert f"REVOKE EXECUTE {funcion} FROM {rol};" in _PERMISOS
    assert f"GRANT EXECUTE {funcion} TO tenderflow_app;" in _PERMISOS
    assert _PERMISOS.count("GRANT EXECUTE") == 1


def test_insert_sin_identidad_es_un_error_del_llamante() -> None:
    from db.notifications import insert_user_notification

    with pytest.raises(ValueError, match="user_id o user_key"):
        insert_user_notification(
            type_="t", title="t", body=None, licitacion_id="X", organization_id=1
        )


@pytest.mark.parametrize(
    ("ctx", "esperado"),
    [
        ({"user_id": 42, "user_key": "clave", "key_hash": "kh", "email": "a@b.es"}, "42"),
        ({"user_id": 0, "key_hash": "kh"}, "0"),
        ({"key_hash": "kh", "email": "a@b.es"}, None),
        ({"email": "a@b.es"}, "session"),
        ({}, "session"),
    ],
)
def test_actor_del_principal_prefiere_el_id_y_nunca_copia_el_correo(
    ctx: dict[str, Any], esperado: str | None
) -> None:
    from shared.identity import actor_del_principal

    actor = actor_del_principal(ctx)
    if esperado is None:
        # API key sin dueño: prefijo estable del hash, no la credencial.
        assert len(actor) == 16 and actor == actor_del_principal(ctx)
        assert "@" not in actor
    else:
        assert actor == esperado
