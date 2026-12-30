"""Cuentas y etiquetas: lo que las rutas rechazan **antes** del servicio.

Hermano de ``test_cuentas_objetivo_etiquetas.py``, que prueba lo que pasa
cuando la petición llega a Postgres. **No abre base**: cada función de
``services.cuentas`` que importan las rutas se sustituye por una que lanza
``LlegoAlServicioError``. Si una validación o la autenticación desaparecieran,
el test fallaría con el nombre de la función en vez de llegar a la base.

Al final va lo que sí pasa por el servicio, con el servicio sustituido por uno
que responde lo justo: la traducción de sus errores y qué argumentos recibe.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from types import FunctionType
from typing import Any, NoReturn

import pytest
from fastapi.testclient import TestClient

import api.routes.cuentas as rutas
from api.app import app
from services.cuentas import CuentaNombreOcupadoError, OrganoEnOtraCuentaError, UltimoOrganoError
from services.organizations import OrganizationAccessError, OrganizationPermissionError
from tests.usuarios import autenticado_como, principal_de_sesion

_CUENTAS = "/api/v1/cuentas"
_ETIQUETAS = "/api/v1/etiquetas"
_CUENTA = f"{_CUENTAS}/7"
#: Lo cortan dos capas, `rechazar_nul_en_el_cuerpo` y `SafeStr`: sin ninguna, el
#: NUL llega a psycopg y sale como 500.
_NUL = "EXP" + chr(0) + "1"

# `Any`: el cuerpo de una petición es JSON arbitrario.
Cuerpo = dict[str, Any] | None


class LlegoAlServicioError(Exception):
    """Una petición que debía rechazarse antes llegó a ``services.cuentas``."""


def _lanza(error: Exception) -> Callable[..., NoReturn]:
    def _servicio(*_args: object, **_kwargs: object) -> NoReturn:
        raise error

    return _servicio


@pytest.fixture
def anonimo(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Cliente sin sesión ni API key, con el servicio entero vigilado.

    Las funciones se descubren por módulo de origen: una ruta nueva que importe
    otra del servicio queda vigilada sin tocar este fichero.
    """
    for nombre, valor in list(vars(rutas).items()):
        if isinstance(valor, FunctionType) and valor.__module__ == "services.cuentas":
            monkeypatch.setattr(rutas, nombre, _lanza(LlegoAlServicioError(nombre)))
    return TestClient(app, raise_server_exceptions=True)


@pytest.fixture
def autenticado(anonimo: TestClient) -> Iterator[TestClient]:
    with autenticado_como(principal_de_sesion(5)):
        yield anonimo


_FICHA = pytest.param("get", _CUENTA, None, "ficha_cuenta", id="GET-ficha")
_PATCH = pytest.param("patch", _CUENTA, {"nota": "Renueva"}, "editar_cuenta", id="PATCH-cuenta")
_CREAR_VARIOS = pytest.param(
    "post",
    _CUENTAS,
    {"nombre": "Ayuntamiento de Madrid", "organos": ["Área de Gobierno de Economía"]},
    "crear_cuenta",
    id="POST-cuenta-varios-organos",
)
_ANADIR = pytest.param(
    "post", f"{_CUENTA}/organos", {"organos": ["Pleno"]}, "anadir_organos", id="POST-organos"
)
_QUITAR = pytest.param("delete", f"{_CUENTA}/organos/3", None, "quitar_organo", id="DELETE-organo")
_POR_ORGANO = pytest.param(
    "delete",
    f"{_CUENTAS}/por-organo?organo=Pleno",
    None,
    "dejar_de_seguir_organo",
    id="DELETE-por-organo",
)
_OBJETO = {"etiqueta_id": 7, "objeto_tipo": "oportunidad", "objeto_id": "17"}

#: Una petición válida por ruta y la función del servicio que le toca.
_peticiones_validas = pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo", "servicio"),
    [
        pytest.param("get", _CUENTAS, None, "listar_cuentas", id="GET-cuentas"),
        pytest.param(
            "post", _CUENTAS, {"organo": "Ayuntamiento de Soria"}, "crear_cuenta", id="POST-cuentas"
        ),
        _CREAR_VARIOS,
        pytest.param("get", f"{_CUENTAS}/resumen", None, "resumen_cuentas", id="GET-resumen"),
        pytest.param(
            "get", f"{_CUENTAS}/buscar-organos?q=madrid", None, "buscar_organos", id="GET-buscar"
        ),
        _FICHA,
        _PATCH,
        _ANADIR,
        _QUITAR,
        _POR_ORGANO,
        pytest.param("delete", _CUENTA, None, "dejar_de_seguir", id="DELETE-cuenta"),
        pytest.param("get", _ETIQUETAS, None, "listar_etiquetas", id="GET-etiquetas"),
        pytest.param("post", _ETIQUETAS, {"nombre": "Q4"}, "crear_etiqueta", id="POST-etiquetas"),
        pytest.param("delete", f"{_ETIQUETAS}/7", None, "borrar_etiqueta", id="DELETE-etiqueta"),
        pytest.param(
            "post", f"{_ETIQUETAS}/aplicar", _OBJETO, "aplicar_etiqueta", id="POST-aplicar"
        ),
        pytest.param("post", f"{_ETIQUETAS}/quitar", _OBJETO, "quitar_etiqueta", id="POST-quitar"),
        pytest.param(
            "post",
            f"{_ETIQUETAS}/por-objeto",
            {"objeto_tipo": "oportunidad", "objeto_ids": ["17"]},
            "etiquetas_de",
            id="POST-por-objeto",
        ),
    ],
)


# `Any` en la respuesta: Starlette usa `httpx2` si está y `httpx` si no, y para
# mypy son dos tipos distintos.
def _pedir(http: TestClient, metodo: str, ruta: str, cuerpo: Cuerpo = None, org: int = 1) -> Any:
    """``organization_id`` va en la URL: ``params`` pisaría la query de ``ruta``."""
    union = "&" if "?" in ruta else "?"
    return http.request(metodo.upper(), f"{ruta}{union}organization_id={org}", json=cuerpo)


@_peticiones_validas
def test_una_peticion_valida_llega_a_su_servicio(
    autenticado: TestClient, metodo: str, ruta: str, cuerpo: Cuerpo, servicio: str
) -> None:
    """Control del guardia: sin él, los rechazos de abajo no probarían nada."""
    with pytest.raises(LlegoAlServicioError, match=f"^{servicio}$"):
        _pedir(autenticado, metodo, ruta, cuerpo)


@_peticiones_validas
def test_sin_autenticar_es_401_y_no_llega_al_servicio(
    anonimo: TestClient, metodo: str, ruta: str, cuerpo: Cuerpo, servicio: str
) -> None:
    assert _pedir(anonimo, metodo, ruta, cuerpo).status_code == 401


# ── 422: cuerpo, ruta y query ───────────────────────────────────────────────

_SORIA = {"organo": "Ayuntamiento de Soria"}
_PLENO = {"organos": ["Pleno del Ayuntamiento de Soria"]}

_CUERPOS_INVALIDOS: dict[tuple[str, str], dict[str, dict[str, Any]]] = {
    # Uno de los dos caminos (órgano o cliente con varios), nunca los dos ni ninguno.
    ("post", _CUENTAS): {
        "organo-vacio": {"organo": ""},
        # `str_strip_whitespace` va antes que `min_length`: sólo espacios es vacío.
        "solo-espacios": {"organo": "   "},
        "organo-largo": {"organo": "x" * 501},
        "nota-larga": {**_SORIA, "nota": "x" * 2001},
        "campo-extra": {**_SORIA, "organization_id": 1},
        "sin-organo": {},
        "organo-nul": {"organo": _NUL},
        "nota-nul": {**_SORIA, "nota": _NUL},
        "organo-y-organos": {**_SORIA, **_PLENO},
        "lista-vacia": {"organos": []},
        "organos-largo": {"organos": ["x" * 501]},
        "mas-de-50": {"organos": [f"Órgano {n}" for n in range(51)]},
        "organos-en-blanco": {"organos": ["   "]},
        "organos-nul": {"organos": ["Ayuntamiento de Soria", _NUL]},
        "nombre-en-blanco": {"nombre": "   ", **_PLENO},
        "nombre-nul": {"nombre": _NUL, **_PLENO},
        "nombre-sin-organos": {"nombre": "Cliente sin órganos"},
    },
    # Un PATCH sin nada que cambiar no es un éxito silencioso, y `nombre: null` no es «bórralo».
    ("patch", _CUENTA): {
        "vacio": {},
        "nombre-nulo": {"nombre": None},
        "nombre-en-blanco": {"nombre": "   "},
        "nombre-largo": {"nombre": "x" * 501},
        "nota-larga": {"nota": "x" * 2001},
        "nombre-nul": {"nombre": _NUL},
        "nota-nul": {"nota": _NUL},
        "campo-extra": {"nota": "Renueva", "organization_id": 1},
    },
    ("post", f"{_CUENTA}/organos"): {
        "vacio": {},
        "lista-vacia": {"organos": []},
        "organo-nul": {"organos": [_NUL]},
        "campo-extra": {"organos": ["Pleno"], "extra": 1},
    },
    ("post", _ETIQUETAS): {
        "vacio": {"nombre": ""},
        "solo-espacios": {"nombre": "   "},
        "nombre-largo": {"nombre": "x" * 41},
        "color-texto": {"nombre": "Q4", "color": "rojo"},
        "color-corto": {"nombre": "Q4", "color": "#abc"},
        "color-no-hex": {"nombre": "Q4", "color": "#gggggg"},
        "extra": {"nombre": "Q4", "organization_id": 1},
        "nombre-nul": {"nombre": _NUL},
    },
    **{
        ("post", f"{_ETIQUETAS}/{accion}"): {
            "etiqueta-cero": {**_OBJETO, "etiqueta_id": 0},
            "tipo-desconocido": {**_OBJETO, "objeto_tipo": "licitacion"},
            "objeto-vacio": {**_OBJETO, "objeto_id": ""},
            "objeto-largo": {**_OBJETO, "objeto_id": "x" * 121},
            "campo-extra": {**_OBJETO, "extra": 1},
            "objeto-nul": {**_OBJETO, "objeto_id": _NUL},
        }
        for accion in ("aplicar", "quitar")
    },
    ("post", f"{_ETIQUETAS}/por-objeto"): {
        "tipo-desconocido": {"objeto_tipo": "licitacion", "objeto_ids": ["1"]},
        "sin-tipo": {"objeto_ids": ["1"]},
        "mas-de-200-ids": {"objeto_tipo": "favorito", "objeto_ids": [str(i) for i in range(201)]},
        "byte-nul": {"objeto_tipo": "favorito", "objeto_ids": [_NUL]},
    },
}


@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo"),
    [
        pytest.param(metodo, ruta, cuerpo, id=f"{metodo}-{ruta.removeprefix('/api/v1/')}-{caso}")
        for (metodo, ruta), casos in _CUERPOS_INVALIDOS.items()
        for caso, cuerpo in casos.items()
    ],
)
def test_un_cuerpo_invalido_es_422(
    autenticado: TestClient, metodo: str, ruta: str, cuerpo: Cuerpo
) -> None:
    resp = _pedir(autenticado, metodo, ruta, cuerpo)

    assert resp.status_code == 422, resp.text


@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo", "org"),
    [
        ("get", _CUENTAS, None, 0),
        ("get", f"{_CUENTAS}?organo=", None, 1),
        ("get", f"{_CUENTAS}?organo={'x' * 501}", None, 1),
        ("post", _CUENTAS, _SORIA, -3),
        ("delete", f"{_CUENTAS}/no-es-un-id", None, 1),
        ("get", _ETIQUETAS, None, 0),
        ("delete", f"{_ETIQUETAS}/no-es-un-id", None, 1),
        ("get", f"{_CUENTAS}/buscar-organos", None, 1),
        ("get", f"{_CUENTAS}/buscar-organos?q={'x' * 201}", None, 1),
        ("get", f"{_CUENTAS}/no-es-un-id", None, 1),
        ("patch", f"{_CUENTAS}/no-es-un-id", {"nota": "Renueva"}, 1),
        ("delete", f"{_CUENTA}/organos/no-es-un-id", None, 1),
        ("get", f"{_CUENTAS}/resumen", None, 0),
        ("delete", f"{_CUENTAS}/por-organo", None, 1),
        ("delete", f"{_CUENTAS}/por-organo?organo={'x' * 501}", None, 1),
    ],
)
def test_parametros_de_ruta_o_query_invalidos_son_422(
    autenticado: TestClient, metodo: str, ruta: str, cuerpo: Cuerpo, org: int
) -> None:
    """El byte NUL en la *query* no está aquí: lo corta antes el middleware con un 400."""
    resp = _pedir(autenticado, metodo, ruta, cuerpo, org)

    assert resp.status_code == 422, resp.text


# ── La traducción de lo que el servicio responde ────────────────────────────


@pytest.mark.parametrize(
    "rechazo",
    [OrganizationAccessError, OrganizationPermissionError],
    ids=["sin-membresia", "viewer"],
)
@_peticiones_validas
def test_un_rechazo_de_la_organizacion_es_403_con_su_motivo(
    autenticado: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    metodo: str,
    ruta: str,
    cuerpo: Cuerpo,
    servicio: str,
    rechazo: type[PermissionError],
) -> None:
    """Los dos rechazos de ``resolve_organization`` son hermanos, no padre e hijo."""
    motivo = "El rol viewer es de solo lectura."
    monkeypatch.setattr(rutas, servicio, _lanza(rechazo(motivo)))

    resp = _pedir(autenticado, metodo, ruta, cuerpo)

    # El aviso del frontend enseña `detail`: tiene que decir por qué.
    assert (resp.status_code, resp.json()["detail"]) == (403, motivo)


@pytest.mark.parametrize(
    "conflicto", [OrganoEnOtraCuentaError, CuentaNombreOcupadoError, UltimoOrganoError]
)
@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo", "servicio"), [_CREAR_VARIOS, _PATCH, _ANADIR, _QUITAR]
)
def test_un_conflicto_con_la_cartera_es_409_con_su_motivo(
    autenticado: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    metodo: str,
    ruta: str,
    cuerpo: Cuerpo,
    servicio: str,
    conflicto: type[Exception],
) -> None:
    motivo = "«Pleno» ya está en la cuenta «Ayuntamiento de Madrid»."
    monkeypatch.setattr(rutas, servicio, _lanza(conflicto(motivo)))

    resp = _pedir(autenticado, metodo, ruta, cuerpo)

    assert (resp.status_code, resp.json()["detail"]) == (409, motivo)


@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo", "servicio"), [_FICHA, _PATCH, _ANADIR, _QUITAR, _POR_ORGANO]
)
def test_una_cuenta_que_no_es_de_la_organizacion_es_404(
    autenticado: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    metodo: str,
    ruta: str,
    cuerpo: Cuerpo,
    servicio: str,
) -> None:
    """``None`` del servicio es «no está en tu organización», no un 200 vacío."""
    monkeypatch.setattr(rutas, servicio, lambda *_a, **_k: None)

    assert _pedir(autenticado, metodo, ruta, cuerpo).status_code == 404


@pytest.mark.parametrize(
    ("query", "organo"),
    [("?organo=%20AYUNTAMIENTO%20DE%20SORIA", " AYUNTAMIENTO DE SORIA"), ("", None)],
    ids=["con-organo", "cartera-entera"],
)
def test_el_filtro_por_organo_llega_entero_al_servicio(
    autenticado: TestClient, monkeypatch: pytest.MonkeyPatch, query: str, organo: str | None
) -> None:
    """Sin plegar: el plegado es de ``db/`` (``clave_de_organo``) y lo fija
    ``test_cuentas_objetivo_etiquetas.py`` contra la base."""
    llamadas: list[Any] = []
    monkeypatch.setattr(rutas, "listar_cuentas", lambda *a, **k: llamadas.append((a, k)) or [])

    resp = _pedir(autenticado, "get", f"{_CUENTAS}{query}")

    assert (resp.status_code, resp.json()) == (200, [])
    assert llamadas == [((5,), {"organization_id": 1, "organo": organo})]


@pytest.mark.parametrize(
    ("cuerpo", "esperado"),
    [
        ({"nota": None}, {"nombre": None, "nota": None, "cambiar_nota": True}),
        ({"nota": "Renueva"}, {"nombre": None, "nota": "Renueva", "cambiar_nota": True}),
        ({"nombre": " Madrid "}, {"nombre": "Madrid", "nota": None, "cambiar_nota": False}),
    ],
    ids=["borra-la-nota", "cambia-la-nota", "solo-renombra"],
)
def test_editar_distingue_no_tocar_la_nota_de_borrarla(
    autenticado: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    cuerpo: Cuerpo,
    esperado: dict[str, Any],
) -> None:
    """Las dos llegan como ``nota=None``: renombrar sin mandar ``nota`` no puede borrarla."""
    llamadas: list[dict[str, Any]] = []
    monkeypatch.setattr(rutas, "editar_cuenta", lambda *_a, **k: llamadas.append(k))

    _pedir(autenticado, "patch", _CUENTA, cuerpo)

    assert [{k: ll[k] for k in esperado} for ll in llamadas] == [esperado]
