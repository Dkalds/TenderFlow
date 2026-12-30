"""OAuth retira solo las concesiones de admin que hizo OAuth (``users.admin_granted_by``)."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from api.routes.auth.oauth import _sync_oauth_admin
from db.users import admin_granted_by, is_admin, set_admin
from tests.usuarios import crear_usuario

_LISTA = "jefa@example.test"


@pytest.mark.parametrize(
    ("email", "origen", "lista", "esperado"),
    [
        pytest.param(_LISTA, None, _LISTA, (True, "oauth"), id="promueve_a_quien_esta_en_la_lista"),
        pytest.param("ex@example.test", "oauth", _LISTA, (False, None), id="degrada_lo_suyo"),
        # Promoción desde el panel y login con Google: no se le puede retirar.
        pytest.param("ana@example.test", "panel", _LISTA, (True, "panel"), id="respeta_el_panel"),
        # Concesiones anteriores a v75: nadie puede afirmar quién las hizo.
        pytest.param(
            "legado@example.test", "desconocido", _LISTA, (True, None), id="respeta_las_antiguas"
        ),
        # Lista vacía es «OAuth no gobierna el flag», no «nadie es admin».
        pytest.param("ana@example.test", "panel", "", (True, "panel"), id="sin_lista_no_toca_nada"),
    ],
)
def test_el_login_con_oauth_sincroniza_el_flag(tmp_db, email, origen, lista, esperado):
    user_id = crear_usuario(email)
    if origen == "desconocido":
        set_admin(user_id, True)
    elif origen is not None:
        set_admin(user_id, True, granted_by=origen)

    with patch("api.routes.auth.oauth.settings.OAUTH_ADMIN_EMAILS", lista):
        _sync_oauth_admin(user_id, email)

    assert (is_admin(user_id), admin_granted_by(user_id)) == esperado


def test_degradar_limpia_la_procedencia(tmp_db):
    user_id = crear_usuario("degradada@example.test")
    set_admin(user_id, True, granted_by="panel")
    assert (is_admin(user_id), admin_granted_by(user_id)) == (True, "panel")

    set_admin(user_id, False)
    assert (is_admin(user_id), admin_granted_by(user_id)) == (False, None)
