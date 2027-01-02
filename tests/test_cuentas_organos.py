"""Cuentas de varios órganos (v145), su ficha, su resumen y el buscador del alta.

``test_cuentas_objetivo_etiquetas.py`` fija el contrato de siempre: una cuenta
de un solo órgano es lo que era antes de v145. Lo que se rechaza antes de llegar
al servicio (401, 422) y la traducción a 409/404 están en
``test_cuentas_objetivo_rechazos.py``, sin base.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

import services.cuentas as svc
from db.database import connect
from db.repositories.organizations import OrganizationRepository
from services.analytics.organos import OrganosFilters
from services.analytics.organos_lista import listar_organos
from tests.escenarios import sembrar_licitacion
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

_MADRID = "Ayuntamiento de Madrid"
_ECONOMIA = "Área de Gobierno de Economía del Ayuntamiento de Madrid"
_INFORMATICA = "Organismo Autónomo Informática del Ayuntamiento de Madrid"
_MADRIDEJOS = "Alcaldía del Ayuntamiento de Madridejos"


@dataclass(frozen=True)
class Persona:
    """Alguien del equipo: llama a ``/cuentas`` con su sesión y su organización."""

    http: TestClient
    user_id: int
    org: int

    def pedir(
        self,
        metodo: str,
        ruta: str = "",
        *,
        espera: int = 200,
        params: dict[str, Any] | None = None,
        **cuerpo: Any,
    ) -> Any:
        with autenticado_como(principal_de_sesion(self.user_id)):
            resp = self.http.request(
                metodo,
                f"/api/v1/cuentas{ruta}",
                params={"organization_id": self.org, **(params or {})},
                json=cuerpo or None,
            )
        assert resp.status_code == espera, resp.text
        return resp.json() if resp.content else None

    def crear(self, *organos: str, **campos: str) -> dict[str, Any]:
        return self.pedir("POST", espera=201, organos=list(organos), **campos)

    def cartera(self) -> dict[int, list[str]]:
        """Los órganos de cada cuenta, por id."""
        return {c["id"]: _nombres(c) for c in self.pedir("GET")}


@dataclass(frozen=True)
class Equipo:
    owner: Persona
    viewer: Persona
    owner_b: Persona


@pytest.fixture
def e(client: TestClient) -> Equipo:
    organizaciones = OrganizationRepository()
    owner, viewer, owner_b = (
        crear_usuario(f"organos-{rol}@example.test") for rol in ("owner", "viewer", "owner-b")
    )
    org = int(organizaciones.create_organization("Equipo de cuentas", owner)["id"])
    org_b = int(organizaciones.create_organization("Otro equipo", owner_b)["id"])
    organizaciones.add_membership(org, viewer, "viewer")
    return Equipo(
        Persona(client, owner, org), Persona(client, viewer, org), Persona(client, owner_b, org_b)
    )


def _nombres(cuenta: dict[str, Any]) -> list[str]:
    return [o["organo_nombre"] for o in cuenta["organos"]]


def _hace(dias: int) -> str:
    return (datetime.now(UTC) - timedelta(days=dias)).isoformat()


def _dentro_de(dias: int) -> str:
    return (date.today() + timedelta(days=dias)).isoformat()


def _lic(id_externo: str, organo: str, **campos: Any) -> None:
    base = {"estado": "PUB", "fecha_limite": None, "primera_extraccion": _hace(1)}
    sembrar_licitacion(
        id_externo, f"Expediente {id_externo}", organo_contratacion=organo, **{**base, **campos}
    )


def _adjudicar(id_externo: str, empresa: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones "
            "(licitacion_id, nombre, importe_adjudicado, fecha_adjudicacion, fecha_extraccion) "
            "VALUES (%s, %s, 50000, '2025-01-01', '2026-09-01')",
            (id_externo, empresa),
        )


def _oportunidad(
    org: int,
    id_externo: str,
    status: str,
    responsable: int | None = None,
    proxima: str | None = None,
    vence: str | None = None,
) -> int:
    with connect() as c:
        fila = c.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, status, created_at, "
            " updated_at, responsible_user_id, next_action, next_action_due) "
            "VALUES (%s, %s, %s, '2026-09-01', '2026-09-01', %s, %s, %s) RETURNING id",
            (org, id_externo, status, responsable, proxima, vence),
        ).fetchone()
    return int(fila[0])


# ── Una cuenta, varios órganos ──────────────────────────────────────────────


def test_una_cuenta_agrupa_varios_organos_con_nombre_propio(e: Equipo) -> None:
    cuenta = e.owner.crear(_ECONOMIA, _INFORMATICA, nombre=_MADRID)

    assert cuenta["nombre"] == _MADRID
    assert _nombres(cuenta) == [_ECONOMIA, _INFORMATICA]
    # El contrato anterior a v145 dice el primer órgano.
    assert cuenta["organo_nombre"] == _ECONOMIA
    assert cuenta["organo_norm"] == cuenta["organos"][0]["organo_norm"]
    assert list(e.viewer.cartera()) == [cuenta["id"]]


def test_sin_nombre_toma_el_del_primer_organo_y_dos_grafias_son_un_organo(e: Equipo) -> None:
    """Dos grafías chocarían entre sí en la unicidad y parecería que otra cuenta lo tiene."""
    cuenta = e.owner.crear(_INFORMATICA, _ECONOMIA, _ECONOMIA.upper(), f"  {_ECONOMIA} ")

    assert cuenta["nombre"] == _INFORMATICA
    assert _nombres(cuenta) == [_INFORMATICA, _ECONOMIA]


def test_un_organo_solo_puede_estar_en_una_cuenta_y_el_alta_es_todo_o_nada(e: Equipo) -> None:
    """Si pudiera estar en dos, cada publicación suya avisaría dos veces."""
    madrid = e.owner.crear(_ECONOMIA, nombre=_MADRID)

    choque = e.owner.pedir(
        "POST", espera=409, nombre="Otra cuenta", organos=[_INFORMATICA, _ECONOMIA.upper()]
    )

    assert _MADRID in choque["detail"]
    assert list(e.owner.cartera()) == [madrid["id"]]
    # El órgano libre de la selección tampoco entró en ningún sitio.
    e.owner.crear(_INFORMATICA)
    # Órgano y nombre son únicos por organización: otra puede repetir los dos.
    ajena = e.owner_b.crear(_ECONOMIA, nombre=_MADRID)
    assert ajena["organization_id"] == e.owner_b.org


def test_el_nombre_de_una_cuenta_es_unico_en_la_organizacion(e: Equipo) -> None:
    """Plegado: «AYUNTAMIENTO DE MADRID» es el mismo nombre escrito otra vez."""
    e.owner.crear(_ECONOMIA, nombre=_MADRID)
    otra = e.owner.crear(_INFORMATICA, nombre="Informática municipal")

    e.owner.pedir("POST", espera=409, nombre="AYUNTAMIENTO  DE MADRID", organos=[_MADRIDEJOS])
    e.owner.pedir("PATCH", f"/{otra['id']}", espera=409, nombre="ayuntamiento de madrid")

    assert len(e.owner.cartera()) == 2


def test_seguir_un_organo_que_ya_es_de_una_cuenta_devuelve_esa_cuenta(e: Equipo) -> None:
    madrid = e.owner.crear(_ECONOMIA, _INFORMATICA, nombre=_MADRID)

    seguida = e.owner.pedir("POST", espera=201, organo=_INFORMATICA.upper())

    assert seguida["id"] == madrid["id"]
    assert len(e.owner.cartera()) == 1


def test_seguir_un_organo_que_se_llama_como_una_cuenta_lo_anade_a_ella(e: Equipo) -> None:
    """El órgano con el nombre exacto de la cuenta es de ella, no de una homónima."""
    alcaldia = "Alcaldía del Ayuntamiento de Getafe"
    getafe = e.owner.crear(alcaldia, nombre="Ayuntamiento de Getafe")

    seguida = e.owner.pedir("POST", espera=201, organo="Ayuntamiento de Getafe")

    assert seguida["id"] == getafe["id"]
    assert _nombres(seguida) == [alcaldia, "Ayuntamiento de Getafe"]


# ── Editar una cuenta ───────────────────────────────────────────────────────


def test_anadir_y_quitar_organos(e: Equipo) -> None:
    ruta = f"/{e.owner.crear(_ECONOMIA, nombre=_MADRID)['id']}/organos"

    # Idempotente con el que ya estaba; el nuevo entra.
    anadida = e.owner.pedir("POST", ruta, organos=[_ECONOMIA, _INFORMATICA])
    assert _nombres(anadida) == [_ECONOMIA, _INFORMATICA]

    economia, informatica = (o["id"] for o in anadida["organos"])
    assert _nombres(e.owner.pedir("DELETE", f"{ruta}/{economia}")) == [_INFORMATICA]

    # El último no se quita: una cuenta sin órganos no avisaría de nada.
    e.owner.pedir("DELETE", f"{ruta}/{informatica}", espera=409)
    e.owner.pedir("DELETE", f"{ruta}/{economia}", espera=404)


def test_un_organo_de_otra_cuenta_ni_se_anade_ni_se_quita_desde_esta(e: Equipo) -> None:
    madrid = e.owner.crear(_ECONOMIA, nombre=_MADRID)
    otra = e.owner.crear(_MADRIDEJOS, nombre="Madridejos")
    ruta = f"/{otra['id']}/organos"

    choque = e.owner.pedir("POST", ruta, espera=409, organos=[_INFORMATICA, _ECONOMIA])
    assert _MADRID in choque["detail"]
    assert e.owner.cartera() == {madrid["id"]: [_ECONOMIA], otra["id"]: [_MADRIDEJOS]}

    # Con dos órganos en la suya, el 404 no puede confundirse con el del último.
    e.owner.pedir("POST", f"/{madrid['id']}/organos", organos=[_INFORMATICA])
    e.owner.pedir("DELETE", f"{ruta}/{madrid['organos'][0]['id']}", espera=404)
    assert e.owner.cartera()[madrid["id"]] == [_ECONOMIA, _INFORMATICA]


@pytest.mark.parametrize("operacion", ["alta", "anadir"])
def test_si_otra_alta_se_lleva_el_organo_entre_la_comprobacion_y_la_escritura(
    e: Equipo, monkeypatch: pytest.MonkeyPatch, operacion: str
) -> None:
    """La comprobación previa no ve nada, como cuando la otra alta entra justo
    después: lo para la escritura, que deshace todo y nombra a la cuenta dueña."""
    madrid = e.owner.crear(_ECONOMIA, nombre=_MADRID)
    otra = e.owner.crear(_MADRIDEJOS, nombre="Madridejos")
    comprobar = svc._error_de_ocupados
    llamadas: list[int] = []

    def _ciega_la_primera_vez(*args: Any, **kwargs: Any) -> Any:
        llamadas.append(1)
        return None if len(llamadas) == 1 else comprobar(*args, **kwargs)

    monkeypatch.setattr(svc, "_error_de_ocupados", _ciega_la_primera_vez)
    ruta = "" if operacion == "alta" else f"/{otra['id']}/organos"

    choque = e.owner.pedir("POST", ruta, espera=409, organos=[_INFORMATICA, _ECONOMIA])

    assert _MADRID in choque["detail"]
    assert len(llamadas) == 2, "la primera comprobación tenía que haber pasado"
    assert e.owner.cartera() == {madrid["id"]: [_ECONOMIA], otra["id"]: [_MADRIDEJOS]}


def test_editar_renombra_y_cambia_o_borra_la_nota(e: Equipo) -> None:
    ruta = f"/{e.owner.crear(_ECONOMIA, nota='Renueva en Q1')['id']}"

    renombrada = e.owner.pedir("PATCH", ruta, nombre=_MADRID)
    assert renombrada["nombre"] == _MADRID
    # Renombrar no toca la nota ni los órganos.
    assert renombrada["nota"] == "Renueva en Q1"
    assert renombrada["organo_nombre"] == _ECONOMIA

    # Una nota en blanco es no tener nota.
    for nota, guardada in (("Q2", "Q2"), (None, None), ("Algo", "Algo"), ("   ", None)):
        assert e.owner.pedir("PATCH", ruta, nota=nota)["nota"] == guardada


def test_editar_una_cuenta_de_otra_organizacion_es_404(e: Equipo) -> None:
    ajena = e.owner_b.crear(_ECONOMIA)

    e.owner.pedir("PATCH", f"/{ajena['id']}", espera=404, nota="x")

    assert e.owner_b.pedir("GET")[0]["nota"] is None


def test_dejar_de_seguir_libera_sus_organos(e: Equipo) -> None:
    cuenta = e.owner.crear(_ECONOMIA, _INFORMATICA, nombre=_MADRID)

    e.owner.pedir("DELETE", f"/{cuenta['id']}", espera=204)

    otra = e.owner.crear(_INFORMATICA, nombre="Informática municipal")
    assert _nombres(otra) == [_INFORMATICA]


def test_quitar_la_estrella_de_un_organo_lo_saca_de_su_cuenta(e: Equipo) -> None:
    """La inversa del clic de Mercado: en una cuenta de varios órganos se va sólo
    ése; si era el único, la cuenta entera."""
    madrid = e.owner.crear(_ECONOMIA, _INFORMATICA, nombre=_MADRID)
    e.owner.crear(_MADRIDEJOS)

    for organo, espera in ((_INFORMATICA.upper(), 204), (_MADRIDEJOS, 204), (_MADRIDEJOS, 404)):
        e.owner.pedir("DELETE", "/por-organo", espera=espera, params={"organo": organo})
    e.viewer.pedir("DELETE", "/por-organo", espera=403, params={"organo": _ECONOMIA})

    assert e.owner.cartera() == {madrid["id"]: [_ECONOMIA]}


# ── Ficha y resumen ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Corpus:
    cuenta_id: int
    activa: int
    perdida: int


@pytest.fixture
def corpus(e: Equipo) -> Corpus:
    """Una cuenta de dos órganos con un expediente de cada caso que la ficha
    tiene que contar o dejar fuera."""
    cuenta = e.owner.crear(_ECONOMIA, _INFORMATICA, nombre=_MADRID)
    # Cuentan.
    _lic("MAD-ABIERTA", _ECONOMIA, fecha_limite=_dentro_de(10))
    _lic("MAD-CERRADA", _INFORMATICA.upper(), estado="ADJ", fecha_limite=_dentro_de(10))
    _lic("MAD-PLAZO-PASADO", _INFORMATICA, fecha_limite=_dentro_de(-3))
    _lic("MAD-VENCE", _ECONOMIA, fecha_fin=_dentro_de(90), primera_extraccion=_hace(400))
    _adjudicar("MAD-VENCE", "Incumbente SA")
    _adjudicar("MAD-VENCE", "Socia de la UTE SL")
    # No cuentan.
    _lic("MAD-VIEJA", _ECONOMIA, primera_extraccion=_hace(200), fecha_limite=_dentro_de(10))
    _lic("MAD-LEJOS", _INFORMATICA, fecha_fin=_dentro_de(900), primera_extraccion=_hace(400))
    _adjudicar("MAD-LEJOS", "Incumbente lejano SA")
    _lic("MAD-PSCP", _ECONOMIA, fecha_limite=_dentro_de(10), analysis_universe="pscp_observed")
    _lic("MADRIDEJOS-1", _MADRIDEJOS, fecha_limite=_dentro_de(10))
    org = e.owner.org
    accion = (e.owner.user_id, "Llamar al jefe de servicio", _dentro_de(2))
    activa = _oportunidad(org, "MAD-ABIERTA", "qualifying", *accion)
    perdida = _oportunidad(org, "MAD-CERRADA", "lost")
    # De otra organización: no es del equipo.
    _oportunidad(e.owner_b.org, "MAD-ABIERTA", "qualifying")
    return Corpus(int(cuenta["id"]), activa, perdida)


def test_la_ficha_cuenta_lo_de_sus_organos_en_su_universo_y_su_ventana(
    e: Equipo, corpus: Corpus
) -> None:
    ficha = e.viewer.pedir("GET", f"/{corpus.cuenta_id}")

    assert ficha["cuenta"]["nombre"] == _MADRID

    publicaciones = ficha["publicaciones"]
    # Las tres de los últimos 90 días de sus dos órganos; ni la vieja, ni la de
    # PSCP que no es tecnología, ni la de Madridejos.
    assert publicaciones["total"] == 3
    assert {p["id_externo"]: p["abierta"] for p in publicaciones["items"]} == {
        "MAD-ABIERTA": True,
        "MAD-CERRADA": False,
        "MAD-PLAZO-PASADO": False,
    }
    assert publicaciones["ambito"]["universo"]
    assert "90" in publicaciones["ambito"]["ventana"]
    # Abiertas, las mismas dos que la tarjeta: la vieja sigue en plazo aunque no
    # entre en la ventana del bloque.
    resumen = e.viewer.pedir("GET", "/resumen")
    assert publicaciones["abiertas"] == resumen["filas"][0]["abiertas"] == 2
    assert publicaciones["ambito_abiertas"] == resumen["ambito_abiertas"]

    vencimientos = ficha["vencimientos"]
    # Un contrato con dos adjudicatarios: un contrato, dos filas.
    assert vencimientos["total"] == 1
    assert {v["empresa"] for v in vencimientos["items"]} == {"Incumbente SA", "Socia de la UTE SL"}
    assert {(v["fecha_fin"], v["fecha_fin_origen"]) for v in vencimientos["items"]} == {
        (_dentro_de(90), "real")
    }

    oportunidades = ficha["oportunidades"]
    assert oportunidades["activas"] == 1
    # La activa primero; la de la otra organización no aparece.
    assert [o["id"] for o in oportunidades["items"]] == [corpus.activa, corpus.perdida]
    primera = oportunidades["items"][0]
    assert primera["next_action"] == "Llamar al jefe de servicio"
    assert primera["responsable"] == "organos-owner"
    assert primera["activa"] is True


def test_el_resumen_trae_una_fila_por_cuenta_tambien_a_cero(e: Equipo, corpus: Corpus) -> None:
    vacia = e.owner.crear("Diputación sin expedientes")

    resumen = e.viewer.pedir("GET", "/resumen")

    filas = {f["cuenta_id"]: f for f in resumen["filas"]}
    assert set(filas) == {corpus.cuenta_id, vacia["id"]}
    madrid = filas[corpus.cuenta_id]
    # Abiertas hoy, dos: la abierta y la vieja, porque «abierta» no tiene
    # ventana de publicación. Ni la adjudicada ni la de plazo pasado.
    assert madrid["abiertas"] == 2
    assert madrid["vencen"] == 1
    assert madrid["oportunidades_activas"] == 1
    assert madrid["ultima_publicacion"] is not None
    assert filas[vacia["id"]] == {
        "cuenta_id": vacia["id"],
        "abiertas": 0,
        "ultima_publicacion": None,
        "vencen": 0,
        "oportunidades_activas": 0,
        "plazos": [],
        "fechas_fin": [],
        "ultima": None,
    }
    for campo in ("ambito_abiertas", "ambito_vencen", "ambito_oportunidades"):
        assert resumen[campo]["universo"] and resumen[campo]["ventana"]


def test_el_resumen_trae_los_dias_del_ano_y_lo_ultimo_que_publico(e: Equipo) -> None:
    e.owner.crear(_ECONOMIA, _INFORMATICA)
    # Dos plazos del mismo día, uno por órgano: un día.
    _lic("P-1", _ECONOMIA, fecha_limite=f"{_dentro_de(10)}T12:00:00", fecha_publicacion=None)
    _lic("P-2", _INFORMATICA, fecha_limite=_dentro_de(10), fecha_publicacion="2026-08-01")
    _lic("P-3", _INFORMATICA, fecha_limite=_dentro_de(5), fecha_publicacion="2026-08-02")
    # Abierta, pero fuera de los doce meses que se dibujan.
    _lic("P-LEJOS", _ECONOMIA, fecha_limite=_dentro_de(500), fecha_publicacion="2026-08-03")
    # Lo último es lo que se publicó más tarde, no lo que entró más tarde en la base.
    _lic("P-ULTIMA", _ECONOMIA, primera_extraccion=_hace(90), fecha_publicacion="2026-09-15")
    for id_externo, dias in (("V-1", 200), ("V-2", 40), ("V-3", 40), ("V-LEJOS", 900)):
        _lic(id_externo, _ECONOMIA, fecha_fin=_dentro_de(dias), fecha_publicacion="2025-01-01")
        _adjudicar(id_externo, "Incumbente SA")

    [fila] = e.viewer.pedir("GET", "/resumen")["filas"]

    assert (fila["abiertas"], fila["plazos"]) == (4, [_dentro_de(5), _dentro_de(10)])
    assert (fila["vencen"], fila["fechas_fin"]) == (3, [_dentro_de(40), _dentro_de(200)])
    assert fila["ultima"] == {
        "id_externo": "P-ULTIMA",
        "titulo": "Expediente P-ULTIMA",
        "fecha": "2026-09-15",
    }


def test_la_ficha_y_el_resumen_cuentan_lo_que_ensena_el_producto(e: Equipo) -> None:
    """También lo de PSCP que es tecnología, pero no sus listas de contratos ya celebrados."""
    cuenta = e.owner.crear(_ECONOMIA)
    plazo = {"fecha_limite": _dentro_de(10)}
    pscp = {**plazo, "analysis_universe": "pscp_observed"}
    _lic("U-TECNOLOGIA", _ECONOMIA, **pscp, tecnologia="SAP")
    _lic("U-CPV", _ECONOMIA, **pscp, inclusion_reason="cpv_ti_universe")
    _lic("U-AGREGADA", _ECONOMIA, **{**pscp, "estado": "AGR"}, tecnologia="SAP")
    _lic("U-SEMBRADA", _ECONOMIA, **plazo, analysis_universe="sap_training_negatives")

    publicaciones = e.viewer.pedir("GET", f"/{cuenta['id']}")["publicaciones"]
    [fila] = e.viewer.pedir("GET", "/resumen")["filas"]

    assert {p["id_externo"] for p in publicaciones["items"]} == {"U-TECNOLOGIA", "U-CPV"}
    assert publicaciones["abiertas"] == fila["abiertas"] == 2


def test_un_organo_dice_lo_mismo_en_la_lista_de_todos_que_en_seguidos(
    e: Equipo, corpus: Corpus
) -> None:
    # Un sistema dinámico adjudicado que sigue vivo también está abierto.
    sda = {"estado": "ADJ", "sistema_contratacion": "sda", "fecha_fin": _dentro_de(900)}
    _lic("SDA-VIVO", _ECONOMIA, **sda)
    [fila] = e.viewer.pedir("GET", "/resumen")["filas"]
    assert fila["abiertas"] == 3
    todos = listar_organos(
        OrganosFilters(organo_q="ayuntamiento de madrid"),
        orden="nombre",
        desc=False,
        limit=50,
        offset=0,
    ).items

    assert {o.organo for o in todos} >= {_ECONOMIA, _INFORMATICA}
    suyos = [o for o in todos if o.organo in (_ECONOMIA, _INFORMATICA)]
    assert sum(o.abiertas for o in suyos) == fila["abiertas"]
    assert sum(o.vencen for o in suyos) == fila["vencen"] > 0


def test_la_ficha_de_una_cuenta_ajena(e: Equipo, corpus: Corpus) -> None:
    """Nombrando la organización ajena es 403; desde la propia, la cuenta no existe."""
    ruta = f"/{corpus.cuenta_id}"

    e.owner_b.pedir("GET", ruta, espera=403, params={"organization_id": e.owner.org})
    assert _MADRID not in str(e.owner_b.pedir("GET", ruta, espera=404))


# ── Buscador del alta ───────────────────────────────────────────────────────


def test_el_buscador_trae_organos_reales_y_dice_de_que_cuenta_son(e: Equipo) -> None:
    for n in range(3):
        _lic(f"ECO-{n}", _ECONOMIA)
    _lic("INF-0", _INFORMATICA)
    _lic("MJ-0", _MADRIDEJOS)
    madrid = e.owner.crear(_ECONOMIA, nombre=_MADRID)
    e.owner_b.crear(_INFORMATICA, nombre="De la B")

    candidatos = e.viewer.pedir("GET", "/buscar-organos", params={"q": "ayuntamiento de MADRID"})

    # Por subcadena, así que Madridejos también sale: por eso se elige de una
    # lista con nombres completos y no se casa por subcadena al avisar.
    assert {
        c["organo_nombre"]: (c["expedientes"], c["cuenta_id"], c["cuenta_nombre"])
        for c in candidatos
    } == {
        _ECONOMIA: (3, madrid["id"], _MADRID),
        # La cuenta de otra organización no se marca.
        _INFORMATICA: (1, None, None),
        _MADRIDEJOS: (1, None, None),
    }
    # El más usado primero: es el que el usuario buscaba casi siempre.
    assert candidatos[0]["organo_nombre"] == _ECONOMIA

    [sin_tilde] = e.viewer.pedir("GET", "/buscar-organos", params={"q": "economia"})
    assert sin_tilde["organo_nombre"] == _ECONOMIA
    assert e.viewer.pedir("GET", "/buscar-organos", params={"q": "ma"}) == []
