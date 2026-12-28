"""Cuentas objetivo (F1.5) y etiquetas de organización (F1.6), por HTTP y Postgres.

Lo que más importa es el **aislamiento**: cuentas y etiquetas son de la
organización, y el control vive en dos puertas que no se cubren entre sí:

- ``resolve_organization`` cierra el camino de **nombrar** la organización ajena
  en ``organization_id`` (403);
- el filtro por ``organization_id`` de ``db/repositories/cuentas.py`` cierra el
  de alcanzar, desde la **propia**, un recurso ajeno por su id o su nombre.

Los tests que intentan borrar o escribir sin permiso comprueban después, desde
el dueño, que nada cambió: un 404 que en realidad borró es el peor fallo posible.

Lo que se rechaza antes del servicio está en ``test_cuentas_objetivo_rechazos.py``
y las cuentas de varios órganos, en ``test_cuentas_organos.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient

import services.cuentas as svc
from db.repositories.cuentas import CuentasRepository, EtiquetasRepository
from db.repositories.organizations import OrganizationRepository
from db.sql_fragments import plegar_organo
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

_CUENTAS = "/api/v1/cuentas"
_ETIQUETAS = "/api/v1/etiquetas"


@dataclass(frozen=True)
class Persona:
    """Alguien con sesión; ``org`` en ``None`` omite ``organization_id``."""

    user_id: int
    http: TestClient

    # `Any`: la respuesta de Starlette es de `httpx` o `httpx2` según lo instalado.
    def pedir(
        self, metodo: str, ruta: str, org: int | None, cuerpo: Any = None, **query: str
    ) -> Any:
        params: dict[str, Any] = query if org is None else {"organization_id": org, **query}
        with autenticado_como(principal_de_sesion(self.user_id)):
            return self.http.request(metodo, ruta, params=params, json=cuerpo)

    def _exigir(self, codigo: int, *peticion: Any) -> Any:
        resp = self.pedir(*peticion)
        assert resp.status_code == codigo, resp.text
        return resp.json()

    def seguir(self, org: int | None, organo: str, **campos: str) -> dict[str, Any]:
        return dict(self._exigir(201, "POST", _CUENTAS, org, {"organo": organo, **campos}))

    def cuentas(self, org: int | None) -> list[dict[str, Any]]:
        return list(self._exigir(200, "GET", _CUENTAS, org))

    def etiqueta(self, org: int | None, nombre: str, color: str = "#336699") -> dict[str, Any]:
        cuerpo = {"nombre": nombre, "color": color}
        return dict(self._exigir(201, "POST", _ETIQUETAS, org, cuerpo))

    def etiquetas(self, org: int | None) -> list[dict[str, Any]]:
        return list(self._exigir(200, "GET", _ETIQUETAS, org))

    def aplicar(self, org: int | None, *objeto: Any) -> bool:
        ruta = f"{_ETIQUETAS}/aplicar"
        return bool(self._exigir(200, "POST", ruta, org, _aplicacion(*objeto))["cambiado"])

    def quitar(self, org: int | None, *objeto: Any) -> bool:
        ruta = f"{_ETIQUETAS}/quitar"
        return bool(self._exigir(200, "POST", ruta, org, _aplicacion(*objeto))["cambiado"])

    def por_objeto(
        self, org: int | None, *objeto_ids: str, tipo: str = "oportunidad"
    ) -> dict[str, Any]:
        cuerpo = {"objeto_tipo": tipo, "objeto_ids": list(objeto_ids)}
        ruta = f"{_ETIQUETAS}/por-objeto"
        return dict(self._exigir(200, "POST", ruta, org, cuerpo)["por_objeto"])


def _aplicacion(etiqueta_id: int, objeto_id: str, tipo: str = "oportunidad") -> dict[str, Any]:
    return {"etiqueta_id": etiqueta_id, "objeto_tipo": tipo, "objeto_id": objeto_id}


def _ids(filas: list[dict[str, Any]]) -> list[int]:
    return [int(f["id"]) for f in filas]


@dataclass(frozen=True)
class Equipos:
    """Dos organizaciones; ``owner_b`` es el de fuera, sin membresía en la A."""

    owner_a: Persona
    miembro_a: Persona
    viewer_a: Persona
    owner_b: Persona
    org_a: int
    org_b: int


@pytest.fixture
def e(client: TestClient) -> Equipos:
    owner_a, miembro_a, viewer_a, owner_b = (
        Persona(crear_usuario(f"{nombre}@example.test"), client)
        for nombre in ("owner-a", "miembro-a", "viewer-a", "owner-b")
    )
    organizations = OrganizationRepository()
    org_a = int(organizations.create_organization("Equipo A", owner_a.user_id)["id"])
    org_b = int(organizations.create_organization("Equipo B", owner_b.user_id)["id"])
    organizations.add_membership(org_a, miembro_a.user_id, "member")
    organizations.add_membership(org_a, viewer_a.user_id, "viewer")
    return Equipos(owner_a, miembro_a, viewer_a, owner_b, org_a, org_b)


# ── Cuentas objetivo ────────────────────────────────────────────────────────


def test_seguir_un_organo_lo_deja_en_la_cartera_del_equipo(e: Equipos) -> None:
    cuenta = e.owner_a.seguir(e.org_a, "  Ayuntamiento de Alcalá ", nota="Renueva en Q1")

    assert cuenta["organization_id"] == e.org_a
    assert cuenta["organo_nombre"] == "Ayuntamiento de Alcalá"
    # El plegado de los agregados de Mercado: si divergiera, el mismo órgano
    # seguido desde dos pantallas serían dos cuentas.
    assert cuenta["organo_norm"] == plegar_organo("Ayuntamiento de Alcalá")
    assert cuenta["created_by_user_id"] == e.owner_a.user_id
    assert cuenta["nota"] == "Renueva en Q1"
    assert cuenta["organo_id"] is None
    assert _ids(e.miembro_a.cuentas(e.org_a)) == [cuenta["id"]]


def test_seguir_dos_veces_el_mismo_organo_no_duplica_y_la_nota_se_edita(e: Equipos) -> None:
    """Volver a seguir **sin** nota no puede borrar la que había."""
    primera = e.owner_a.seguir(e.org_a, "Ayuntamiento de Alcalá", nota="Primera nota")
    segunda = e.owner_a.seguir(e.org_a, "AYUNTAMIENTO DE ALCALA", nota="Nota corregida")
    tercera = e.miembro_a.seguir(e.org_a, "ayuntamiento de alcalá")

    assert primera["id"] == segunda["id"] == tercera["id"]
    # El nombre visible es el de quien lo siguió primero, no el último escrito.
    assert tercera["organo_nombre"] == "Ayuntamiento de Alcalá"
    assert segunda["nota"] == tercera["nota"] == "Nota corregida"
    assert len(e.owner_a.cuentas(e.org_a)) == 1


def test_las_cuentas_se_listan_por_nombre(e: Equipos) -> None:
    for organo in ("Diputación de Zamora", "Ayuntamiento de Burgos", "Consejería de Hacienda"):
        e.owner_a.seguir(e.org_a, organo)

    assert [c["organo_nombre"] for c in e.owner_a.cuentas(e.org_a)] == [
        "Ayuntamiento de Burgos",
        "Consejería de Hacienda",
        "Diputación de Zamora",
    ]


def test_filtrar_por_organo_encuentra_la_cuenta_escrita_de_otra_forma(e: Equipos) -> None:
    """La pregunta del botón «Seguir» de Mercado, que también ve el viewer.

    Casa el nombre plegado, y solo en la organización pedida.
    """
    cuenta = e.owner_a.seguir(e.org_a, "Ayuntamiento de Alcalá")
    e.owner_a.seguir(e.org_a, "Ayuntamiento de Burgos")
    e.owner_b.seguir(e.org_b, "Ayuntamiento de Getafe")

    def _de_organo(organo: str) -> list[int]:
        resp = e.viewer_a.pedir("GET", _CUENTAS, e.org_a, organo=organo)
        assert resp.status_code == 200, resp.text
        return _ids(resp.json())

    assert _de_organo("  AYUNTAMIENTO DE ALCALA ") == [cuenta["id"]]
    assert _de_organo("Ayuntamiento de Getafe") == []
    assert _de_organo("Ayuntamiento de Soria") == []


def test_dejar_de_seguir_borra_la_cuenta_y_repetirlo_es_404(e: Equipos) -> None:
    """Un miembro puede con lo que siguió el owner: la cartera es del equipo."""
    cuenta = e.owner_a.seguir(e.org_a, "Ayuntamiento de Getafe")
    otra = e.owner_a.seguir(e.org_a, "Ayuntamiento de Leganés")
    ruta = f"{_CUENTAS}/{cuenta['id']}"

    assert e.miembro_a.pedir("DELETE", ruta, e.org_a).status_code == 204
    assert _ids(e.miembro_a.cuentas(e.org_a)) == [otra["id"]]
    assert e.miembro_a.pedir("DELETE", ruta, e.org_a).status_code == 404


def test_dejar_de_seguir_una_cuenta_se_lleva_sus_etiquetas_y_solo_esas(e: Equipos) -> None:
    """``objeto_id`` no tiene FK: ``CuentasRepository.unfollow`` limpia a mano.

    Un borrado que no filtre por ``objeto_tipo`` o por ``objeto_id`` se llevaría
    la etiqueta de la otra cuenta o la de la oportunidad con el mismo id.
    """
    borrada = str(e.owner_a.seguir(e.org_a, "Ayuntamiento de Getafe")["id"])
    otra = str(e.owner_a.seguir(e.org_a, "Ayuntamiento de Leganés")["id"])
    etiqueta = e.owner_a.etiqueta(e.org_a, "Q4")["id"]
    for objeto_id, tipo in ((borrada, "cuenta"), (otra, "cuenta"), (borrada, "oportunidad")):
        assert e.owner_a.aplicar(e.org_a, etiqueta, objeto_id, tipo)

    assert e.owner_a.pedir("DELETE", f"{_CUENTAS}/{borrada}", e.org_a).status_code == 204

    # Directo al repositorio: la ruta podría ocultar una fila huérfana.
    quedan = EtiquetasRepository().por_objeto
    assert set(quedan(e.org_a, "cuenta", [borrada, otra])) == {otra}
    assert set(quedan(e.org_a, "oportunidad", [borrada, otra])) == {borrada}


def test_sin_organization_id_la_cuenta_va_a_la_organizacion_personal(e: Equipos) -> None:
    """Omitir el parámetro no puede caer a «sin filtro»."""
    personal = OrganizationRepository().ensure_personal_organization(e.owner_a.user_id)["id"]

    cuenta = e.owner_a.seguir(None, "Ayuntamiento de Móstoles")

    assert cuenta["organization_id"] == personal
    assert _ids(e.owner_a.cuentas(None)) == [cuenta["id"]]
    assert e.owner_a.cuentas(e.org_a) == []


# ── Etiquetas ───────────────────────────────────────────────────────────────


def test_crear_etiqueta_limpia_el_nombre_normaliza_el_color_y_la_lista(e: Equipos) -> None:
    etiqueta = e.miembro_a.etiqueta(e.org_a, "  Prioridad Q4 ", "#AABBCC")

    assert etiqueta["organization_id"] == e.org_a
    assert etiqueta["nombre"] == "Prioridad Q4"
    assert etiqueta["nombre_norm"] == "prioridad q4"
    assert etiqueta["color"] == "#aabbcc"
    assert etiqueta["created_by_user_id"] == e.miembro_a.user_id
    assert _ids(e.owner_a.etiquetas(e.org_a)) == [etiqueta["id"]]

    sin_color = e.owner_a.pedir("POST", _ETIQUETAS, e.org_a, {"nombre": "Sin color"})
    assert sin_color.status_code == 201, sin_color.text
    assert sin_color.json()["color"] == "#64748b"


def test_crear_una_etiqueta_que_ya_existe_devuelve_la_misma_sin_repintarla(e: Equipos) -> None:
    """Dos personas pidiendo «Q4» quieren la misma etiqueta, no un 409."""
    primera = e.owner_a.etiqueta(e.org_a, "Q4", "#112233")

    assert e.miembro_a.etiqueta(e.org_a, "  q4 ", "#ffffff") == primera
    assert e.owner_a.etiquetas(e.org_a) == [primera]


@dataclass
class Carrera:
    """Lo que devolvió cada llamada al repositorio durante la carrera simulada."""

    busquedas: list[dict[str, Any] | None] = field(default_factory=list)
    altas: list[dict[str, Any] | None] = field(default_factory=list)


@pytest.fixture
def simular_carrera(monkeypatch: pytest.MonkeyPatch) -> Callable[[int], Carrera]:
    """Las ``ciegas`` primeras búsquedas por nombre no ven la etiqueta que ya está.

    Es lo que ve una petición cuya búsqueda corrió justo antes del ``INSERT`` de
    otra. El alta no se toca: su ``ON CONFLICT`` es el de Postgres.
    """

    def _simular(ciegas: int) -> Carrera:
        carrera = Carrera()

        class EnCarrera(EtiquetasRepository):
            def get_by_nombre(self, organization_id: int, nombre: str) -> dict[str, Any] | None:
                ciega = len(carrera.busquedas) < ciegas
                fila = None if ciega else super().get_by_nombre(organization_id, nombre)
                carrera.busquedas.append(fila)
                return fila

            def create(self, **campos: Any) -> dict[str, Any] | None:
                carrera.altas.append(super().create(**campos))
                return carrera.altas[-1]

        monkeypatch.setattr(svc, "_etiquetas", EnCarrera())
        return carrera

    return _simular


def test_perder_la_carrera_al_crear_una_etiqueta_devuelve_la_ganadora_sin_repintarla(
    e: Equipos, simular_carrera: Callable[[int], Carrera]
) -> None:
    """Aquí es el ``DO NOTHING`` del repositorio lo que protege el color."""
    ganadora = e.owner_a.etiqueta(e.org_a, "Q4", "#112233")
    carrera = simular_carrera(1)

    assert e.miembro_a.etiqueta(e.org_a, " q4 ", "#ffffff") == ganadora
    # Se recorrió la rama: búsqueda ciega, alta que chocó y segunda búsqueda.
    assert carrera.altas == [None]
    assert [b and b["id"] for b in carrera.busquedas] == [None, ganadora["id"]]
    assert e.owner_a.etiquetas(e.org_a) == [ganadora]


def test_si_tras_perder_la_carrera_la_etiqueta_no_aparece_es_409_sin_crear_nada(
    e: Equipos, simular_carrera: Callable[[int], Carrera]
) -> None:
    """En producción, otra persona la creó justo antes y la borró enseguida."""
    existente = e.owner_a.etiqueta(e.org_a, "Q4", "#112233")
    carrera = simular_carrera(2)

    resp = e.miembro_a.pedir("POST", _ETIQUETAS, e.org_a, {"nombre": "Q4", "color": "#ffffff"})

    assert resp.status_code == 409, resp.text
    # Entero: culpar al cupo, que tiene una sola etiqueta, sería falso.
    assert resp.json()["detail"] == "No se pudo crear ni recuperar la etiqueta."
    assert carrera.altas == [None]
    assert carrera.busquedas == [None, None]
    assert e.owner_a.etiquetas(e.org_a) == [existente]


def test_aplicar_y_quitar_son_idempotentes_y_por_objeto_lo_refleja(e: Equipos) -> None:
    """``cambiado`` distingue «lo hice» de «ya estaba así»."""
    etiqueta = e.owner_a.etiqueta(e.org_a, "Q4", "#112233")["id"]

    assert e.owner_a.aplicar(e.org_a, etiqueta, "17") is True
    assert e.miembro_a.aplicar(e.org_a, etiqueta, "17") is False
    assert e.owner_a.por_objeto(e.org_a, "17") == {
        "17": [{"id": etiqueta, "nombre": "Q4", "color": "#112233"}]
    }

    assert e.owner_a.quitar(e.org_a, etiqueta, "17") is True
    assert e.owner_a.quitar(e.org_a, etiqueta, "17") is False
    assert e.owner_a.aplicar(e.org_a, 999999, "17") is False  # no existe
    assert e.owner_a.por_objeto(e.org_a, "17") == {}


def test_por_objeto_solo_trae_objetos_con_etiquetas_del_tipo_pedido(e: Equipos) -> None:
    """Un favorito ``EXP-1`` y una cuenta ``EXP-1`` son objetos distintos."""
    alfa = e.owner_a.etiqueta(e.org_a, "Alfa", "#aa0000")["id"]
    beta = e.owner_a.etiqueta(e.org_a, "Beta", "#00bb00")["id"]
    assert e.owner_a.aplicar(e.org_a, beta, "EXP-1", "favorito")
    assert e.owner_a.aplicar(e.org_a, alfa, "EXP-1", "favorito")
    assert e.owner_a.aplicar(e.org_a, alfa, "EXP-1", "cuenta")

    chip_alfa = {"id": alfa, "nombre": "Alfa", "color": "#aa0000"}
    chip_beta = {"id": beta, "nombre": "Beta", "color": "#00bb00"}
    assert e.owner_a.por_objeto(e.org_a, "EXP-1", "EXP-2", tipo="favorito") == {
        "EXP-1": [chip_alfa, chip_beta]
    }
    assert e.owner_a.por_objeto(e.org_a, "EXP-1", tipo="cuenta") == {"EXP-1": [chip_alfa]}
    assert e.owner_a.por_objeto(e.org_a) == {}


def test_borrar_una_etiqueta_se_lleva_sus_aplicaciones(e: Equipos) -> None:
    etiqueta = e.owner_a.etiqueta(e.org_a, "Descartar")["id"]
    otra = e.owner_a.etiqueta(e.org_a, "Seguir")["id"]
    e.owner_a.aplicar(e.org_a, etiqueta, "42")
    e.owner_a.aplicar(e.org_a, otra, "42")
    ruta = f"{_ETIQUETAS}/{etiqueta}"

    assert e.miembro_a.pedir("DELETE", ruta, e.org_a).status_code == 204
    assert _ids(e.owner_a.etiquetas(e.org_a)) == [otra]
    assert e.owner_a.por_objeto(e.org_a, "42") == {
        "42": [{"id": otra, "nombre": "Seguir", "color": "#336699"}]
    }
    assert e.owner_a.pedir("DELETE", ruta, e.org_a).status_code == 404


_NUL = "EXP" + chr(0) + "1"


@pytest.mark.parametrize(
    ("ruta", "cuerpo"),
    [
        pytest.param(_CUENTAS, {"organo": _NUL}, id="organo"),
        pytest.param(_CUENTAS, {"organo": "Ayuntamiento de Soria", "nota": _NUL}, id="nota"),
        pytest.param(_CUENTAS, {"organos": ["Ayuntamiento de Soria", _NUL]}, id="organos"),
        pytest.param(_ETIQUETAS, {"nombre": _NUL}, id="nombre"),
        pytest.param(f"{_ETIQUETAS}/aplicar", _aplicacion(1, _NUL), id="aplicar"),
        pytest.param(f"{_ETIQUETAS}/quitar", _aplicacion(1, _NUL), id="quitar"),
    ],
)
def test_un_byte_nul_en_un_texto_del_cuerpo_es_422(
    e: Equipos, ruta: str, cuerpo: dict[str, Any]
) -> None:
    """Llegaba a psycopg y salía como 500 (``DataError``)."""
    if "etiqueta_id" in cuerpo:  # una que existe: el NUL es lo único anómalo
        cuerpo = {**cuerpo, "etiqueta_id": e.owner_a.etiqueta(e.org_a, "Q4")["id"]}

    assert e.owner_a.pedir("POST", ruta, e.org_a, cuerpo).status_code == 422


# ── Tope de etiquetas (D38) ─────────────────────────────────────────────────


def test_el_tope_es_de_treinta_etiquetas_por_organizacion(e: Equipos) -> None:
    """El número es la decisión D38, no un detalle: por eso se fija literal."""
    llenas = [e.owner_a.etiqueta(e.org_a, f"Etiqueta {n:02d}") for n in range(30)]

    resp = e.owner_a.pedir("POST", _ETIQUETAS, e.org_a, {"nombre": "La treinta y uno"})
    assert resp.status_code == 409, resp.text
    assert "30" in resp.json()["detail"]
    assert len(e.owner_a.etiquetas(e.org_a)) == 30

    # El tope gobierna altas, no búsquedas: pedir una que ya existe no es 409.
    assert e.owner_a.etiqueta(e.org_a, "ETIQUETA 07")["id"] == llenas[7]["id"]
    # Otra organización no hereda el cupo consumido de la A.
    e.owner_b.etiqueta(e.org_b, "Propia de B")

    borrada = e.owner_a.pedir("DELETE", f"{_ETIQUETAS}/{llenas[0]['id']}", e.org_a)
    assert borrada.status_code == 204
    e.owner_a.etiqueta(e.org_a, "Cabe otra vez")
    assert len(e.owner_a.etiquetas(e.org_a)) == 30


# ── Aislamiento entre organizaciones ────────────────────────────────────────


def test_otra_organizacion_no_ve_ni_borra_cuentas_ajenas(e: Equipos) -> None:
    ajena = e.owner_a.seguir(e.org_a, "Ayuntamiento de Toledo")
    propia = e.owner_b.seguir(e.org_b, "Diputación de Cuenca")
    ruta = f"{_CUENTAS}/{ajena['id']}"

    assert _ids(e.owner_b.cuentas(e.org_b)) == [propia["id"]]
    assert e.owner_b.cuentas(None) == []
    pedida = e.owner_b.pedir("GET", _CUENTAS, e.org_a)
    assert pedida.status_code == 403
    assert "Ayuntamiento de Toledo" not in pedida.text

    # Desde lo suyo la fila no existe; nombrando la ajena, ni llega al repositorio.
    assert e.owner_b.pedir("DELETE", ruta, e.org_b).status_code == 404
    assert e.owner_b.pedir("DELETE", ruta, None).status_code == 404
    assert e.owner_b.pedir("DELETE", ruta, e.org_a).status_code == 403

    assert _ids(e.owner_a.cuentas(e.org_a)) == [ajena["id"]]


def test_otra_organizacion_no_ve_ni_borra_etiquetas_ajenas(e: Equipos) -> None:
    ajena = e.owner_a.etiqueta(e.org_a, "Confidencial A")
    propia = e.owner_b.etiqueta(e.org_b, "Propia B")
    ruta = f"{_ETIQUETAS}/{ajena['id']}"

    assert _ids(e.owner_b.etiquetas(e.org_b)) == [propia["id"]]
    assert e.owner_b.etiquetas(None) == []
    assert e.owner_b.pedir("GET", _ETIQUETAS, e.org_a).status_code == 403

    assert e.owner_b.pedir("DELETE", ruta, e.org_b).status_code == 404
    assert e.owner_b.pedir("DELETE", ruta, None).status_code == 404
    assert e.owner_b.pedir("DELETE", ruta, e.org_a).status_code == 403

    assert _ids(e.owner_a.etiquetas(e.org_a)) == [ajena["id"]]


def test_el_mismo_organo_seguido_por_dos_organizaciones_son_dos_cuentas(e: Equipos) -> None:
    """Con una unicidad global, B recibiría la cuenta de A con su nota."""
    de_a = e.owner_a.seguir(e.org_a, "Ayuntamiento de Toledo", nota="Nota interna de A")
    de_b = e.owner_b.seguir(e.org_b, "Ayuntamiento de Toledo")

    assert de_b["id"] != de_a["id"]
    assert (de_b["organization_id"], de_b["nota"]) == (e.org_b, None)
    assert [c["nota"] for c in e.owner_a.cuentas(e.org_a)] == ["Nota interna de A"]


def test_el_mismo_nombre_de_etiqueta_en_dos_organizaciones_son_dos_etiquetas(e: Equipos) -> None:
    de_a = e.owner_a.etiqueta(e.org_a, "Q4", "#111111")
    de_b = e.owner_b.etiqueta(e.org_b, "q4", "#222222")

    assert de_b["id"] != de_a["id"]
    assert (de_b["organization_id"], de_b["color"]) == (e.org_b, "#222222")


def test_otra_organizacion_no_puede_aplicar_una_etiqueta_ajena(e: Equipos) -> None:
    """``cambiado: false`` no distingue «no es tuya» de «ya estaba», por diseño."""
    ajena = e.owner_a.etiqueta(e.org_a, "Confidencial A")["id"]

    assert e.owner_b.aplicar(e.org_b, ajena, "17") is False
    nombrandola = e.owner_b.pedir(
        "POST", f"{_ETIQUETAS}/aplicar", e.org_a, _aplicacion(ajena, "17")
    )
    assert nombrandola.status_code == 403

    assert e.owner_b.por_objeto(e.org_b, "17") == {}
    assert e.owner_a.por_objeto(e.org_a, "17") == {}


def test_otra_organizacion_no_puede_quitar_ni_leer_aplicaciones_ajenas(e: Equipos) -> None:
    ajena = e.owner_a.etiqueta(e.org_a, "Confidencial A")["id"]
    assert e.owner_a.aplicar(e.org_a, ajena, "17") is True

    assert e.owner_b.quitar(e.org_b, ajena, "17") is False
    assert e.owner_b.quitar(None, ajena, "17") is False
    assert e.owner_b.por_objeto(e.org_b, "17") == {}
    quitada = e.owner_b.pedir("POST", f"{_ETIQUETAS}/quitar", e.org_a, _aplicacion(ajena, "17"))
    assert quitada.status_code == 403
    pregunta = {"objeto_tipo": "oportunidad", "objeto_ids": ["17"]}
    leida = e.owner_b.pedir("POST", f"{_ETIQUETAS}/por-objeto", e.org_a, pregunta)
    assert leida.status_code == 403
    assert "Confidencial" not in leida.text

    assert e.owner_a.por_objeto(e.org_a, "17") == {
        "17": [{"id": ajena, "nombre": "Confidencial A", "color": "#336699"}]
    }


def test_por_objeto_no_mezcla_etiquetas_de_dos_organizaciones_sobre_el_mismo_objeto(
    e: Equipos,
) -> None:
    de_a = e.owner_a.etiqueta(e.org_a, "Etiqueta de A")["id"]
    de_b = e.owner_b.etiqueta(e.org_b, "Etiqueta de B")["id"]
    e.owner_a.aplicar(e.org_a, de_a, "EXP-9", "favorito")
    e.owner_b.aplicar(e.org_b, de_b, "EXP-9", "favorito")

    assert _ids(e.owner_a.por_objeto(e.org_a, "EXP-9", tipo="favorito")["EXP-9"]) == [de_a]
    assert _ids(e.owner_b.por_objeto(e.org_b, "EXP-9", tipo="favorito")["EXP-9"]) == [de_b]


def test_sin_membresia_no_se_escribe_en_la_organizacion_ajena(e: Equipos) -> None:
    for ruta, cuerpo in ((_CUENTAS, {"organo": "Colado"}), (_ETIQUETAS, {"nombre": "Colada"})):
        assert e.owner_b.pedir("POST", ruta, e.org_a, cuerpo).status_code == 403, ruta

    assert e.owner_a.cuentas(e.org_a) == []
    assert e.owner_a.etiquetas(e.org_a) == []


def test_quien_deja_el_equipo_pierde_el_acceso_a_su_cartera(e: Equipos) -> None:
    """La membresía se comprueba en cada petición, no al crear el recurso."""
    cuenta = e.miembro_a.seguir(e.org_a, "Ayuntamiento de Ávila")["id"]
    etiqueta = e.miembro_a.etiqueta(e.org_a, "Mía")["id"]
    OrganizationRepository().add_membership(
        e.org_a, e.miembro_a.user_id, "member", status="revoked"
    )

    for metodo, ruta in (
        ("GET", _CUENTAS),
        ("GET", _ETIQUETAS),
        ("DELETE", f"{_CUENTAS}/{cuenta}"),
        ("DELETE", f"{_ETIQUETAS}/{etiqueta}"),
    ):
        assert e.miembro_a.pedir(metodo, ruta, e.org_a).status_code == 403, (metodo, ruta)

    assert _ids(e.owner_a.cuentas(e.org_a)) == [cuenta]
    assert _ids(e.owner_a.etiquetas(e.org_a)) == [etiqueta]


# ── Roles ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo"),
    [
        ("POST", _CUENTAS, {"organo": "Ayuntamiento de Viewer"}),
        ("POST", _CUENTAS, {"nombre": "Cliente", "organos": ["Órgano del viewer"]}),
        ("PATCH", _CUENTAS + "/{cuenta}", {"nota": "Del viewer"}),
        ("POST", _CUENTAS + "/{cuenta}/organos", {"organos": ["Otro órgano"]}),
        ("DELETE", _CUENTAS + "/{cuenta}/organos/{organo}", None),
        ("DELETE", _CUENTAS + "/{cuenta}", None),
        ("POST", _ETIQUETAS, {"nombre": "Del viewer"}),
        ("DELETE", _ETIQUETAS + "/{etiqueta}", None),
        ("POST", _ETIQUETAS + "/aplicar", {"objeto_tipo": "oportunidad", "objeto_id": "99"}),
        ("POST", _ETIQUETAS + "/quitar", {"objeto_tipo": "oportunidad", "objeto_id": "17"}),
    ],
)
def test_un_viewer_lee_la_cartera_y_no_puede_escribir_nada_en_ella(
    e: Equipos, metodo: str, ruta: str, cuerpo: dict[str, Any] | None
) -> None:
    cuenta = e.owner_a.seguir(e.org_a, "Ayuntamiento de Segovia")["id"]
    etiqueta = e.owner_a.etiqueta(e.org_a, "Q4")["id"]
    assert e.owner_a.aplicar(e.org_a, etiqueta, "17")
    sembrada = CuentasRepository().get(e.org_a, cuenta)
    assert sembrada is not None
    organo = sembrada["organos"][0]["id"]
    if cuerpo and "objeto_id" in cuerpo:
        cuerpo = {**cuerpo, "etiqueta_id": etiqueta}

    def _cartera(persona: Persona) -> Any:
        return (
            persona.cuentas(e.org_a),
            persona.etiquetas(e.org_a),
            persona.por_objeto(e.org_a, "17", "99"),
        )

    antes = _cartera(e.owner_a)
    assert _ids(antes[0]) == [cuenta]
    assert _cartera(e.viewer_a) == antes

    destino = ruta.format(cuenta=cuenta, organo=organo, etiqueta=etiqueta)
    resp = e.viewer_a.pedir(metodo, destino, e.org_a, cuerpo)

    assert resp.status_code == 403, resp.text
    assert _cartera(e.owner_a) == antes
