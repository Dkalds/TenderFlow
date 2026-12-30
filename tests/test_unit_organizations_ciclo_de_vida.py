"""Traspaso, salida y borrado de una organización: las reglas de decisión (ADR-030 §D).

Las carreras contra Postgres están en ``test_organizacion_carrera_propietario.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, call

import pytest

import services.organizations as mod
import services.pursuit_attachments as adjuntos

#: Lo que delata el voseo: estos textos llegan tal cual a la consola, que habla
#: de tú (`docs/UX_AUDIT.md`, regla 15).
_VOSEO = ("Sos ", "podés", "traspasá", "borrá", "querés", "Invitalo")

_NO_ES_TRANSICION = mod.OrganizationLifecycleError
_NO_AUTORIZADO = mod.OrganizationPermissionError
_NO_ENCONTRADO = mod.OrganizationMemberNotFoundError


@pytest.fixture()
def repo(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Una organización compartida en la que las escrituras salen bien.

    Las llamadas a la purga de adjuntos se registran en el mismo doble, para ver
    el orden.
    """
    doble = MagicMock()
    doble.es_personal.return_value = False
    doble.contar_dato_corporativo.return_value = {"pursuits": 14, "comentarios": 37}
    for escritura in (doble.traspasar_propiedad, doble.salir, doble.borrar):
        escritura.return_value = True
    doble.purgar.return_value = 3
    monkeypatch.setattr(mod, "_repo", doble)
    monkeypatch.setattr(adjuntos, "purgar_organizacion", doble.purgar)
    return doble


def _roles(repo: MagicMock, *roles: str | None) -> None:
    """El rol de quien llama, en cada lectura; el último se repite."""
    lecturas = [{"role": rol} if rol else None for rol in roles]
    repo.get_active_membership.side_effect = lambda *_: (
        lecturas.pop(0) if len(lecturas) > 1 else lecturas[0]
    )


def _traspasar(a: int = 9) -> None:
    mod.transferir_propiedad(organization_id=1, actor_user_id=5, nuevo_owner_user_id=a)


def _salir() -> None:
    mod.salir_de_organizacion(organization_id=1, user_id=5)


def _borrar(confirmacion: str = "BORRAR") -> dict[str, int]:
    return mod.borrar_organizacion(organization_id=1, actor_user_id=5, confirmacion=confirmacion)


@pytest.mark.parametrize(
    ("accion", "rol", "personal", "error", "mensaje"),
    [
        pytest.param(
            lambda: _traspasar(a=5),
            "owner",
            False,
            _NO_ES_TRANSICION,
            "a ti mismo",
            id="a-si-mismo",
        ),
        # Ni «el owner ya eres tú», que es falso para un admin.
        pytest.param(
            lambda: _traspasar(a=5),
            "admin",
            False,
            _NO_ES_TRANSICION,
            "^(?!.*owner).*a ti mismo",
            id="admin-a-si-mismo",
        ),
        pytest.param(_traspasar, "admin", False, _NO_AUTORIZADO, None, id="traspasa-un-admin"),
        pytest.param(_traspasar, None, False, _NO_AUTORIZADO, None, id="traspasa-un-extrano"),
        pytest.param(
            _traspasar, "owner", True, _NO_ES_TRANSICION, "personal", id="traspasa-la-personal"
        ),
        pytest.param(_salir, None, False, _NO_ENCONTRADO, None, id="sale-un-extrano"),
        # Quedaría sin nadie que pueda administrarla, y sin salida desde el producto.
        pytest.param(
            _salir, "owner", False, _NO_ES_TRANSICION, "propietario.*traspas", id="sale-el-owner"
        ),
        pytest.param(
            _salir, "member", True, _NO_ES_TRANSICION, "personal", id="sale-de-la-personal"
        ),
        pytest.param(
            lambda: _borrar("si"), "owner", False, _NO_ES_TRANSICION, "BORRAR", id="sin-la-palabra"
        ),
        pytest.param(_borrar, "admin", False, _NO_AUTORIZADO, None, id="borra-un-admin"),
        pytest.param(
            _borrar,
            "owner",
            True,
            _NO_ES_TRANSICION,
            "Ajustes, en Datos y cuenta",
            id="borra-la-personal",
        ),
    ],
)
def test_lo_que_no_se_puede_hacer_no_escribe_y_lo_dice(
    repo: MagicMock, accion: Any, rol: str | None, personal: bool, error: Any, mensaje: str | None
) -> None:
    _roles(repo, rol)
    repo.es_personal.return_value = personal
    with pytest.raises(error, match=mensaje) as exc:
        accion()
    for escritura in (repo.traspasar_propiedad, repo.salir, repo.borrar, repo.purgar):
        escritura.assert_not_called()
    assert not [marca for marca in _VOSEO if marca in str(exc.value)]


def test_el_owner_traspasa(repo: MagicMock) -> None:
    _roles(repo, "owner")
    _traspasar()
    repo.traspasar_propiedad.assert_called_once_with(1, de_user_id=5, a_user_id=9)


@pytest.mark.parametrize(
    ("despues", "error", "mensaje"),
    [
        # Invitar y traspasar no se juntan: un typo dejaría un owner que no existe.
        pytest.param("owner", _NO_ENCONTRADO, "Invítalo primero", id="destino-no-es-miembro"),
        # Otro traspaso simultáneo se adelantó: no falta el destinatario.
        pytest.param("admin", _NO_AUTORIZADO, "propietario", id="ya-no-es-owner"),
    ],
)
def test_si_la_base_no_traspasa_se_dice_por_que(
    repo: MagicMock, despues: str, error: Any, mensaje: str
) -> None:
    _roles(repo, "owner", despues)
    repo.traspasar_propiedad.return_value = False
    with pytest.raises(error, match=mensaje):
        _traspasar()


def test_un_miembro_raso_si_se_va(repo: MagicMock) -> None:
    _roles(repo, "member")
    _salir()
    repo.salir.assert_called_once_with(1, 5)


@pytest.mark.parametrize(
    ("despues", "error", "mensaje"),
    [
        pytest.param("owner", _NO_ES_TRANSICION, "traspas", id="recibio-la-propiedad"),
        pytest.param(None, _NO_ENCONTRADO, "No eres miembro", id="ya-habia-salido"),
    ],
)
def test_si_la_base_no_lo_saca_se_dice_por_que(
    repo: MagicMock, despues: str | None, error: Any, mensaje: str
) -> None:
    """Entre leer el rol y escribir pudo recibir la propiedad."""
    _roles(repo, "member", despues)
    repo.salir.return_value = False
    with pytest.raises(error, match=mensaje):
        _salir()


def test_solo_el_owner_ve_cuanto_se_va_a_perder(repo: MagicMock) -> None:
    _roles(repo, "owner")
    resumen = mod.resumen_de_borrado(organization_id=1, actor_user_id=5)
    assert resumen == {"pursuits": 14, "comentarios": 37}

    _roles(repo, "admin")
    with pytest.raises(_NO_AUTORIZADO):
        mod.resumen_de_borrado(organization_id=1, actor_user_id=5)


def test_los_binarios_se_purgan_antes_de_borrar_la_fila(repo: MagicMock) -> None:
    """El ``ON DELETE CASCADE`` se lleva las filas, y sin ellas no se sabría qué
    objetos quedaron huérfanos. La palabra admite espacios alrededor."""
    _roles(repo, "owner")
    assert _borrar("  BORRAR  ")["adjuntos_purgados"] == 3
    escrituras = [c for c in repo.mock_calls if c[0] in ("purgar", "borrar")]
    assert escrituras == [call.purgar(1), call.borrar(1)]


def test_un_fallo_del_bucket_no_bloquea_la_supresion(repo: MagicMock) -> None:
    """El derecho de supresión no depende de que S3 responda: lo que no se pudo
    purgar queda con -1 para repasarlo."""
    _roles(repo, "owner")
    repo.purgar.side_effect = RuntimeError("bucket no responde")
    assert _borrar()["adjuntos_purgados"] == -1
    repo.borrar.assert_called_once_with(1)


def test_una_organizacion_que_ya_no_esta_lo_dice(repo: MagicMock) -> None:
    _roles(repo, "owner")
    repo.borrar.return_value = False
    with pytest.raises(_NO_ENCONTRADO):
        _borrar()
