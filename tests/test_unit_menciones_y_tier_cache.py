"""`_resolver_menciones` y `_tier_de_clave`: dos piezas que capturan cualquier excepción.

Devuelven un valor neutro, así que si la rama buena se rompiera el sistema seguiría
respondiendo y nadie se enteraría.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

import api._middleware_ratelimit as rl
import api.middleware as mw
import db.repositories.api_keys as claves
import services.pursuit_comments as comentarios

_EQUIPO = [
    {"user_id": 1, "display_name": "Ana Ruiz", "status": "active"},
    {"user_id": 2, "display_name": "Marta Sanz", "status": "revoked"},
    {"user_id": 3, "display_name": "Ana Prieto", "status": "active"},
    {"user_id": 9, "display_name": "Sin Estado"},
    {"user_id": 10, "display_name": None, "email": "ana@ejemplo.es"},
]


def _mencionar(monkeypatch: pytest.MonkeyPatch, texto: str, miembros: Any) -> tuple[list[int], Any]:
    """Los ids resueltos y el doble que los guarda."""
    guardar = Mock()
    listar = Mock(side_effect=[miembros])
    monkeypatch.setattr(comentarios, "_organizations", SimpleNamespace(list_members=listar))
    monkeypatch.setattr(comentarios, "_repo", SimpleNamespace(guardar_menciones=guardar))
    return comentarios._resolver_menciones(7, 1, texto), guardar


@pytest.mark.parametrize(
    ("texto", "mencionado"),
    [
        pytest.param("@{Ana Ruiz} ¿lo miras?", 1, id="activo"),
        # `list_members` no siempre trae el estado.
        pytest.param("@{Sin Estado}", 9, id="sin_status_se_asume_activo"),
        pytest.param("@{ana@ejemplo.es}", 10, id="sin_nombre_se_cae_al_email"),
    ],
)
def test_a_quien_se_menciona_y_se_persiste(
    monkeypatch: pytest.MonkeyPatch, texto: str, mencionado: int
) -> None:
    ids, guardar = _mencionar(monkeypatch, texto, _EQUIPO)
    assert ids == [mencionado]
    guardar.assert_called_once_with(1, [mencionado])


def test_a_quien_ya_salio_del_equipo_no_se_le_menciona(monkeypatch: pytest.MonkeyPatch) -> None:
    """Notificaría a una cuenta que no debería recibirlo."""
    ids, guardar = _mencionar(monkeypatch, "aviso a @{Marta Sanz}", _EQUIPO)
    assert ids == []
    guardar.assert_not_called()


@pytest.mark.parametrize(
    ("texto", "miembros"),
    [
        # Elegir una de las dos «Ana» notificaría a la equivocada.
        pytest.param("@Ana ¿lo miras?", _EQUIPO, id="nombre_ambiguo"),
        # El comentario ya está escrito: no se pierde por no resolver una mención.
        pytest.param("@{Ana Ruiz}", RuntimeError("BD caída"), id="fallo_de_bd"),
    ],
)
def test_lo_que_no_se_resuelve_no_se_persiste(
    monkeypatch: pytest.MonkeyPatch, texto: str, miembros: Any
) -> None:
    ids, guardar = _mencionar(monkeypatch, texto, miembros)
    assert ids == []
    guardar.assert_not_called()


@pytest.fixture()
def consultar(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Mock]]:
    """Sustituye la lectura del tier en la base por un doble, con la caché vacía."""
    mw.reset_tier_cache()

    def _con(**respuesta: Any) -> Mock:
        doble = Mock(**respuesta)
        monkeypatch.setattr(claves, "tier_de_clave_por_hash", doble)
        return doble

    yield _con
    mw.reset_tier_cache()


@pytest.mark.parametrize(
    "tier",
    [
        pytest.param((True, 120), id="con_tope"),
        # `None` es una respuesta, no una ausencia.
        pytest.param((True, None), id="sin_tope_propio"),
        pytest.param((False, None), id="clave_inventada"),
    ],
)
def test_el_tier_se_consulta_una_vez_y_se_cachea(
    consultar: Callable[..., Mock], tier: tuple[bool, int | None]
) -> None:
    doble = consultar(return_value=tier)
    assert mw._tier_de_clave("h1") == tier
    assert mw._tier_de_clave("h1") == tier
    doble.assert_called_once_with("h1")


def test_un_fallo_de_bd_no_tumba_el_rate_limiter(
    consultar: Callable[..., Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """La clave sin comprobar cuenta por IP, y el fallo se recuerda solo unos segundos.

    Sin recordarlo, con la BD saturada cada petición esperaría su turno al pool.
    """
    ahora = 1_000.0
    monkeypatch.setattr(mw.time, "time", lambda: ahora)
    doble = consultar(side_effect=[RuntimeError("BD caída"), (True, 300)])

    assert mw._tier_de_clave("h3") == (False, None)
    assert mw._tier_de_clave("h3") == (False, None)
    doble.assert_called_once_with("h3")

    ahora += mw._TIER_FALLO_TTL_S + 0.1
    assert mw._tier_de_clave("h3") == (True, 300)


def test_un_fallo_de_bd_calla_la_consulta_de_todas_las_claves(
    consultar: Callable[..., Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lo que falla es la base, no la clave. El plazo cuenta desde el fallo, no desde que
    empezó la consulta.
    """
    ahora = 1_000.0
    monkeypatch.setattr(mw.time, "time", lambda: ahora)

    def tardar_y_fallar(_key_hash: str) -> tuple[bool, int | None]:
        nonlocal ahora
        ahora += 10
        raise RuntimeError("pool agotado")

    doble = consultar(side_effect=tardar_y_fallar)

    assert [mw._tier_de_clave(f"h{i}") for i in range(4)] == [(False, None)] * 4
    doble.assert_called_once_with("h0")


def test_las_claves_sin_comprobar_no_ocupan_todos_los_hilos_de_la_cuota(
    consultar: Callable[..., Mock],
) -> None:
    """Por esos hilos pasa cada petición de la API: siempre queda alguno libre."""
    suelta = threading.Event()

    def esperar(_key_hash: str) -> tuple[bool, int | None]:
        suelta.wait(timeout=5)
        return True, 300

    doble = consultar(side_effect=esperar)

    with ThreadPoolExecutor(max_workers=mw._HILOS_CUOTA) as hilos:
        pedidas = [hilos.submit(mw._tier_de_clave, f"h{i}") for i in range(mw._HILOS_CUOTA)]
        libres = wait(pedidas, timeout=1, return_when=FIRST_COMPLETED).done
        suelta.set()

    assert libres and {hilo.result() for hilo in libres} == {(False, None)}
    assert 0 < doble.call_count < mw._HILOS_CUOTA


def test_una_clave_ya_vista_viva_conserva_su_cubo_aunque_no_se_pueda_preguntar(
    consultar: Callable[..., Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cuenta en el suyo, no en el de la IP, hasta que se la pueda volver a comprobar."""
    ahora = 1_000.0
    monkeypatch.setattr(mw.time, "time", lambda: ahora)
    doble = consultar(return_value=(True, 300))
    assert mw._tier_de_clave("viva") == (True, 300)
    ahora += rl._TIER_CACHE_TTL_S + 1

    # Los dos turnos ocupados: ni pregunta ni espera.
    with rl._consultas_de_tier, rl._consultas_de_tier:
        assert mw._tier_de_clave("viva") == (True, 300)
    doble.assert_called_once_with("viva")

    doble.side_effect = RuntimeError("BD caída")
    assert mw._tier_de_clave("viva") == (True, 300)  # falla la suya
    assert mw._tier_de_clave("viva") == (True, 300)  # y mientras se recuerda el fallo
    assert mw._tier_de_clave("inventada") == (False, None)


def test_la_cache_tiene_tope_y_expulsa_la_mas_antigua(
    consultar: Callable[..., Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rotando claves, el diccionario crecería sin tope durante el TTL."""
    consultar(return_value=(False, None))
    monkeypatch.setattr(mw, "_TIER_CACHE_MAX", 3)
    for i in range(10):
        mw._tier_de_clave(f"k{i}")
    assert list(mw._tier_cache) == ["k7", "k8", "k9"]
