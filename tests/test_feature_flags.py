"""Feature flags: ``db/feature_flags.py`` y ``/api/v1/feature-flags``."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from api.routes.feature_flags import FlagIn, SetFlagsBody, set_feature_flags
from db.feature_flags import (
    FLAG_BUSQUEDA_SEMANTICA,
    FLAGS_DECLARADAS,
    is_enabled,
    list_flags,
    set_flag,
)
from tests.claves import clave_de_prueba


def _flag(name: str) -> dict[str, Any]:
    """Los campos editables del flag tal como lo lista Administración."""
    (fila,) = [f for f in list_flags() if f["name"] == name]
    return {k: fila[k] for k in ("enabled", "rollout_pct", "description", "user_emails")}


def _guardar(flag: str) -> None:
    """El PUT de la ruta con un admin simulado (evita el wiring de auth)."""
    set_feature_flags(
        SetFlagsBody(flags=[FlagIn(flag=flag, enabled=True, rollout_pct=100)]),
        admin={"user_id": 1, "is_admin": True},
    )


def _listar(client) -> dict[str, dict[str, Any]]:
    clave = clave_de_prueba("feature-flags-reader", scopes="feature_flags:read")
    res = client.get("/api/v1/feature-flags", headers={"X-API-Key": clave})
    assert res.status_code == 200
    return {f["flag"]: f for f in res.json()}


def test_set_flag_crea_y_actualiza(tmp_db):
    campos = {"description": "Mi descripción", "user_emails": "a@b.com,c@d.com"}

    set_flag("flag_a", enabled=True, rollout_pct=100, **campos)
    assert _flag("flag_a") == {"enabled": 1, "rollout_pct": 100, **campos}

    set_flag("flag_a", enabled=False, rollout_pct=0, **campos)
    assert _flag("flag_a") == {"enabled": 0, "rollout_pct": 0, **campos}


def test_list_flags_sorted_by_name(tmp_db):
    set_flag("zzz_flag")
    set_flag("aaa_flag")

    names = [f["name"] for f in list_flags()]
    assert names.index("aaa_flag") < names.index("zzz_flag")


@pytest.mark.parametrize(
    ("campos", "email", "esperado"),
    [
        (None, None, False),
        ({"enabled": False, "rollout_pct": 100}, None, False),
        ({"rollout_pct": 100}, None, True),
        ({"rollout_pct": 0}, None, False),
        ({"rollout_pct": 0, "user_emails": "User@Test.COM"}, "user@test.com", True),
        ({"rollout_pct": 0, "user_emails": "other@test.com"}, "notlisted@test.com", False),
        # Sin correo no hay con qué hacer el hash determinista.
        ({"rollout_pct": 50}, None, False),
    ],
    ids=[
        "inexistente",
        "apagada",
        "al-100",
        "al-0",
        "en-la-lista-sin-mirar-mayusculas",
        "fuera-de-la-lista",
        "parcial-sin-correo",
    ],
)
def test_is_enabled(tmp_db, campos, email, esperado):
    if campos is not None:
        set_flag("una_flag", **{"enabled": True, **campos})

    assert is_enabled("una_flag", user_email=email) is esperado


def test_is_enabled_partial_rollout_deterministic(tmp_db):
    """Cada correo cae siempre en el mismo cubo: subir el porcentaje añade, no quita."""
    # sha256("partial_flag:<correo>") % 100
    cubos = {"test@example.com": 42, "luis@example.com": 60, "ana@example.com": 71}
    # 42 y 60 son también los bordes: el cubo N entra a partir de N + 1 %.
    for pct in (42, 43, 60, 65):
        set_flag("partial_flag", enabled=True, rollout_pct=pct)
        activos = {correo for correo in cubos if is_enabled("partial_flag", user_email=correo)}
        assert activos == {correo for correo, cubo in cubos.items() if cubo < pct}, pct


def test_get_lista_las_del_backend_y_las_declaradas_sin_fila(client, api_db):
    """Una flag que el código consulta sale aunque no tenga fila, apagada, que es lo
    que ``is_enabled`` dice de ella."""
    set_flag("solo_backend", enabled=True, rollout_pct=50, description="solo backend")

    flags = _listar(client)

    guardada = flags["solo_backend"]
    assert guardada["enabled"] is True
    assert (guardada["rollout_pct"], guardada["description"]) == (50, "solo backend")
    declarada = flags[FLAG_BUSQUEDA_SEMANTICA]
    assert declarada["enabled"] is False
    assert (declarada["rollout_pct"], declarada["updated_at"]) == (0, None)
    assert declarada["description"] == FLAGS_DECLARADAS[FLAG_BUSQUEDA_SEMANTICA]


def test_el_toggle_preserva_descripcion_y_correos(tmp_db):
    campos = {"description": "desc original", "user_emails": "a@b.com"}
    set_flag("flag_x", enabled=False, rollout_pct=0, **campos)

    _guardar("flag_x")

    assert _flag("flag_x") == {"enabled": 1, "rollout_pct": 100, **campos}


@pytest.mark.parametrize("pct", [-1, 101, 2**31])
def test_un_porcentaje_imposible_se_rechaza_en_el_contrato(pct):
    """Uno que no cabe en ``integer`` llegaba a Postgres y era un 500."""
    with pytest.raises(ValidationError, match="rollout_pct"):
        FlagIn(flag="una_flag", enabled=True, rollout_pct=pct)


def test_encender_una_flag_declarada_guarda_su_descripcion(tmp_db):
    _guardar(FLAG_BUSQUEDA_SEMANTICA)

    descripcion = FLAGS_DECLARADAS[FLAG_BUSQUEDA_SEMANTICA]
    assert _flag(FLAG_BUSQUEDA_SEMANTICA)["description"] == descripcion
    assert is_enabled(FLAG_BUSQUEDA_SEMANTICA) is True
