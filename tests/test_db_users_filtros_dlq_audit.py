"""Tests de users, saved_filters y dlq en `db/` (antes vía wrappers de `services/`).

La escritura de ``log_action`` se prueba en ``tests/test_audit.py``.

Todos los tests usan ``tmp_db`` (BD real con migraciones), sin mocks.
"""

from __future__ import annotations

import json

# ---------------------------------------------------------------------------
# db/users.py + db/rate_limits.py
# ---------------------------------------------------------------------------


def test_usuarios_deactivate_reactivate(tmp_db):
    """deactivate → usuario no aparece en list_users; reactivate → reaparece."""
    from db.users import (
        deactivate_user,
        get_or_create_oauth_user,
        list_users,
        reactivate_user,
    )

    uid = get_or_create_oauth_user(
        email="dave@example.com",
        oauth_provider="google",
        oauth_sub="google-dave-7",
    )

    # Activo por defecto
    ids_activos = [u["id"] for u in list_users()]
    assert uid in ids_activos

    deactivate_user(uid)
    ids_tras_baja = [u["id"] for u in list_users()]
    assert uid not in ids_tras_baja

    reactivate_user(uid)
    ids_reactivados = [u["id"] for u in list_users()]
    assert uid in ids_reactivados


def test_usuarios_deactivate_idempotente(tmp_db):
    """La segunda baja no mueve la fecha de la primera."""
    from db.users import deactivate_user, get_or_create_oauth_user, get_user_by_id

    uid = get_or_create_oauth_user(
        email="eve@example.com",
        oauth_provider="microsoft",
        oauth_sub="ms-eve-2",
    )
    deactivate_user(uid)
    primera = get_user_by_id(uid, include_deactivated=True)["deactivated_at"]
    assert primera is not None

    deactivate_user(uid)
    assert get_user_by_id(uid, include_deactivated=True)["deactivated_at"] == primera


def test_usuarios_lockout_ciclo_completo(tmp_db):
    """record_failed_login ×5 → is_login_locked_out True → clear → desbloqueado."""
    from db.rate_limits import clear_login_attempts, is_login_locked_out, record_failed_login

    client = "test-client-lockout-001"

    # Antes de cualquier intento no hay bloqueo
    bloqueado, _ = is_login_locked_out(client, max_attempts=5)
    assert bloqueado is False

    # Registrar 5 intentos fallidos
    conteo = 0
    for _ in range(5):
        conteo = record_failed_login(client)
    assert conteo == 5

    # Ahora debe estar bloqueado
    bloqueado, segundos = is_login_locked_out(client, max_attempts=5)
    assert bloqueado is True
    assert segundos > 0.0

    # Limpiar intentos → desbloqueado
    clear_login_attempts(client)
    bloqueado_tras_clear, _ = is_login_locked_out(client, max_attempts=5)
    assert bloqueado_tras_clear is False


def test_usuarios_lockout_umbral_exacto(tmp_db):
    """Con 4 intentos (< 5) no hay bloqueo; al 5º sí."""
    from db.rate_limits import is_login_locked_out, record_failed_login

    client = "test-client-umbral-002"

    for _ in range(4):
        record_failed_login(client)

    bloqueado_4, _ = is_login_locked_out(client, max_attempts=5)
    assert bloqueado_4 is False

    record_failed_login(client)
    bloqueado_5, _ = is_login_locked_out(client, max_attempts=5)
    assert bloqueado_5 is True


# ---------------------------------------------------------------------------
# db/saved_filters.py
#
# La fachada dejó de aceptar ``organization_id`` opcional (S4.3, 2026-09): con
# default ``None`` el CRUD de abajo caía a una query sin filtro de
# organización, y una fachada que lo omitiera reintroduciría ese fail-open.
# Los tests pasan por tanto una organización real (la FK de v64 rechaza un id
# inventado) y el de aislamiento cubre las dos dimensiones que existen ahora:
# dos usuarios de la misma organización, y dos organizaciones distintas.
# ---------------------------------------------------------------------------


def _organizacion_de_pruebas(nombre: str) -> int:
    """Crea una organización real (con su owner) y devuelve su id.

    ``saved_filters.organization_id`` es FK contra ``organizations``, así que
    un id inventado revienta el INSERT con ``ForeignKeyViolation`` antes de
    llegar a comprobar nada de lo que estos tests miran.
    """
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    owner = create_user(
        email=f"{nombre}@example.test",
        password_hash="test-hash",  # pragma: allowlist secret -- literal de test
        display_name=nombre,
    )
    return int(OrganizationRepository().create_organization(nombre, owner)["id"])


def _usuario_de_pruebas(nombre: str) -> int:
    """Crea un usuario real: desde v181 ``db/saved_filters.py`` solo recibe ``user_id``."""
    from db.users import create_user

    return create_user(
        email=f"{nombre}@example.test",
        password_hash="test-hash",  # pragma: allowlist secret -- literal de test
        display_name=nombre,
    )


def test_filtros_save_list_roundtrip(tmp_db):
    """Guardar un filtro y listarlo devuelve la entrada esperada."""
    from db.saved_filters import list_saved_filters, save_filter

    organizacion = _organizacion_de_pruebas("filtros-roundtrip")
    user_id = _usuario_de_pruebas("user-filtros-001")
    payload = json.dumps({"q": "SAP", "estados": ["PUB"]})

    save_filter("Mi búsqueda SAP", payload, organizacion, user_id=user_id)

    filtros = list_saved_filters(organizacion, user_id=user_id)
    assert isinstance(filtros, list)
    assert len(filtros) == 1
    assert filtros[0]["name"] == "Mi búsqueda SAP"
    assert filtros[0]["filters_json"] == payload
    assert filtros[0]["organization_id"] == organizacion


def test_filtros_save_multiples(tmp_db):
    """Varios filtros del mismo usuario se listan todos."""
    from db.saved_filters import list_saved_filters, save_filter

    organizacion = _organizacion_de_pruebas("filtros-multiples")
    user_id = _usuario_de_pruebas("user-filtros-002")
    nombres = ["Filtro A", "Filtro B", "Filtro C"]
    for nombre in nombres:
        save_filter(nombre, json.dumps({"q": nombre}), organizacion, user_id=user_id)

    filtros = list_saved_filters(organizacion, user_id=user_id)
    assert len(filtros) == 3
    nombres_guardados = {f["name"] for f in filtros}
    assert nombres_guardados == set(nombres)


def test_filtros_save_upsert_sobreescribe(tmp_db):
    """Guardar con el mismo (user_id, name) sobreescribe el payload."""
    from db.saved_filters import list_saved_filters, save_filter

    organizacion = _organizacion_de_pruebas("filtros-upsert")
    user_id = _usuario_de_pruebas("user-filtros-003")
    save_filter("Búsqueda única", json.dumps({"q": "inicial"}), organizacion, user_id=user_id)
    save_filter("Búsqueda única", json.dumps({"q": "actualizado"}), organizacion, user_id=user_id)

    filtros = list_saved_filters(organizacion, user_id=user_id)
    assert len(filtros) == 1
    assert json.loads(filtros[0]["filters_json"])["q"] == "actualizado"


def test_filtros_delete_roundtrip(tmp_db):
    """Guardar y luego borrar → lista vacía."""
    from db.saved_filters import delete_saved_filter, list_saved_filters, save_filter

    organizacion = _organizacion_de_pruebas("filtros-delete")
    user_id = _usuario_de_pruebas("user-filtros-004")
    save_filter("Para borrar", json.dumps({"q": "x"}), organizacion, user_id=user_id)

    filtros = list_saved_filters(organizacion, user_id=user_id)
    assert len(filtros) == 1
    fid = filtros[0]["id"]

    delete_saved_filter(fid, organization_id=organizacion, user_id=user_id)

    filtros_tras_borrado = list_saved_filters(organizacion, user_id=user_id)
    assert filtros_tras_borrado == []


def test_filtros_aislamiento_por_usuario(tmp_db):
    """Aislamiento en sus dos dimensiones: entre usuarios y entre organizaciones.

    La primera mitad es el guardrail de siempre (dos usuarios no se ven los
    filtros). La segunda es la que aparece con la tenencia obligatoria: el
    MISMO ``user_key`` mirando desde dos organizaciones ve dos listas
    distintas, no la unión. Fusionarlas era exactamente el bug fail-open —
    omitir ``organization_id`` devolvía todo lo del ``user_key``, cruzando
    organizaciones.
    """
    from db.saved_filters import list_saved_filters, save_filter

    equipo = _organizacion_de_pruebas("filtros-equipo")
    otro_equipo = _organizacion_de_pruebas("filtros-otro-equipo")

    user_a = _usuario_de_pruebas("user-A")
    user_b = _usuario_de_pruebas("user-B")
    save_filter("Solo A", json.dumps({"q": "A"}), equipo, user_id=user_a)
    save_filter("Solo B", json.dumps({"q": "B"}), equipo, user_id=user_b)
    save_filter("A en el otro equipo", json.dumps({"q": "A2"}), otro_equipo, user_id=user_a)

    filtros_a = list_saved_filters(equipo, user_id=user_a)
    filtros_b = list_saved_filters(equipo, user_id=user_b)
    filtros_a_otro = list_saved_filters(otro_equipo, user_id=user_a)

    assert [f["name"] for f in filtros_a] == ["Solo A"]
    assert [f["name"] for f in filtros_b] == ["Solo B"]
    assert [f["name"] for f in filtros_a_otro] == ["A en el otro equipo"]


def test_filtros_usuario_sin_filtros_devuelve_lista_vacia(tmp_db):
    """Un usuario que nunca guardó filtros recibe lista vacía."""
    from db.saved_filters import list_saved_filters

    organizacion = _organizacion_de_pruebas("filtros-vacios")
    resultado = list_saved_filters(organizacion, user_id=_usuario_de_pruebas("sin-filtros-xyz"))
    assert resultado == []


# ---------------------------------------------------------------------------
# db/dlq.py
# ---------------------------------------------------------------------------


def test_dlq_mark_matching_resolved(tmp_db):
    """Sin scope solo se resuelven los fallos con scope NULL, no toda la fuente.

    El resto de casos de la cola está en ``tests/test_dlq.py``.
    """
    from db.dlq import list_unresolved, mark_matching_resolved, record_failure

    record_failure("run-003", "fuente_batch_null", Exception("err1"), payload_ref="a")
    record_failure("run-003", "fuente_batch_null", Exception("err2"), payload_ref="b")
    record_failure("run-003", "fuente_batch_null", Exception("err3"), scope="parse")

    assert mark_matching_resolved("fuente_batch_null", None) == 2

    assert [e["scope"] for e in list_unresolved()] == ["parse"]
