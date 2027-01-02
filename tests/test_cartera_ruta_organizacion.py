"""Las tres rutas de cartera (lista, ``/resumen`` y ``/{id}/eventos``): qué devuelven y a quién.

La cartera es dato corporativo: la de otra organización no puede asomar en la
propia, y las tres rutas tienen que ver la **misma**. La aritmética pura está en
``tests/test_cartera.py`` y el escritor en ``tests/test_cartera_escritor*.py``;
aquí las filas se siembran con ``upsert``, porque lo que se fija es la lectura.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

from db.repositories.cartera import CarteraRepository
from db.repositories.organizations import OrganizationRepository
from shared.dto import PursuitCreate
from tests.escenarios import sembrar_licitacion
from tests.relicitacion_comun import tabla_de_ejemplo
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

_SIN_FECHA = "LIC-CART-SIN-FECHA"
_LEJANO = "LIC-CART-LEJANO"
_CERCANO = "LIC-CART-CERCANO"
_EMPATE = "LIC-CART-EMPATE"
_AJENO = "LIC-CART-AJENO"
_MITAD_DE_MES = "LIC-CART-MITAD-DE-MES"

#: Un día ya pasado a propósito: si el reloj congelado dejara de aplicarse, el
#: real no volvería a caer en este mes y ``meses_restantes`` fallaría siempre.
_HOY = date(2025, 3, 10)


@pytest.fixture()
def sesion(api_db: Path) -> Iterator[SimpleNamespace]:
    """Cada test decide quién pide cambiando ``sesion.user_id``."""
    quien = SimpleNamespace(user_id=None)
    with autenticado_como(lambda: principal_de_sesion(quien.user_id)):
        yield quien


def _primero_de_mes(desplazamiento: int) -> date:
    """El día 1 del mes a ``desplazamiento`` meses de ``_HOY``, para no topar con el
    recorte de fin de mes (31 → 28), que ya fija ``tests/test_cartera.py``."""
    ano, mes = divmod(_HOY.year * 12 + (_HOY.month - 1) + desplazamiento, 12)
    return date(ano, mes + 1, 1)


def _contrato(
    owner: int,
    organization_id: int,
    licitacion_id: str,
    *,
    fin: date | None,
    importe: float,
    origen: str | None = "publicada",
    prorrogas: int = 0,
    **licitacion: str | float,
) -> None:
    """Licitación, oportunidad real en la organización y su entrada de cartera."""
    from services.pursuits import create_pursuit

    sembrar_licitacion(licitacion_id, f"Contrato {licitacion_id}", **licitacion)
    creado, _ = create_pursuit(
        owner, PursuitCreate(licitacion_id=licitacion_id, organization_id=organization_id)
    )
    CarteraRepository().upsert(
        organization_id=organization_id,
        pursuit_id=int(creado.id),
        licitacion_id=licitacion_id,
        fecha_inicio="2024-01-15",
        fecha_fin_efectiva=None if fin is None else fin.isoformat(),
        fecha_fin_origen=origen,
        importe_adjudicado=importe,
        prorrogas_aplicadas=prorrogas,
    )


@dataclass(frozen=True)
class _Escenario:
    owner: int
    organizacion: int
    owner_ajeno: int
    organizacion_ajena: int


@pytest.fixture()
def escenario(sesion: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> _Escenario:
    """Dos organizaciones con cartera; pide el owner de la primera.

    El orden de inserción no es el esperado (el sin fecha, primero; el cercano,
    después del lejano), y el contrato ajeno vence antes que todos los propios:
    si el filtro de organización se perdiera, aparecería el primero.
    """
    monkeypatch.setattr("services.cartera.hoy_peninsular", lambda: _HOY)
    monkeypatch.setattr("services.cartera.tabla_vigente", tabla_de_ejemplo)
    owner = crear_usuario("owner-cartera@example.test")
    owner_ajeno = crear_usuario("owner-cartera-ajena@example.test")
    repo = OrganizationRepository()
    propia = int(repo.create_organization("Equipo cartera", owner)["id"])
    ajena = int(repo.create_organization("Competidor", owner_ajeno)["id"])

    _contrato(owner, propia, _SIN_FECHA, fin=None, origen=None, importe=90_000.0)
    _contrato(owner, propia, _LEJANO, fin=_primero_de_mes(12), importe=1.0e6)
    _contrato(
        owner,
        propia,
        _CERCANO,
        fin=_primero_de_mes(4),
        origen="duracion",
        importe=250_000.5,
        organo_contratacion="Xunta de Galicia",
        tecnologia="Oracle",
        cpv="72260000",
        duracion_valor=18,
        duracion_unidad="MON",
        importe_base_sin_iva=100_000.0,
        valor_estimado=200_000.0,
    )
    _contrato(
        owner,
        propia,
        _EMPATE,
        fin=_primero_de_mes(12),
        origen="prorroga",
        importe=40_000.0,
        prorrogas=1,
    )
    _contrato(owner_ajeno, ajena, _AJENO, fin=_primero_de_mes(1), importe=777_000.0)
    sesion.user_id = owner
    return _Escenario(owner, propia, owner_ajeno, ajena)


def _pedir(client: TestClient, organization_id: int | None, ruta: str = "") -> httpx.Response:
    params = {} if organization_id is None else {"organization_id": organization_id}
    return client.get(f"/api/v1/pursuits/cartera{ruta}", params=params)


def _leer(client: TestClient, organization_id: int | None, ruta: str = "") -> Any:
    respuesta = _pedir(client, organization_id, ruta)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


def _ids(cartera: list[dict[str, Any]]) -> list[str]:
    return [c["licitacion_id"] for c in cartera]


def _ruta_eventos(client: TestClient, organization_id: int, licitacion_id: str) -> str:
    cartera = _leer(client, organization_id)
    cartera_id = next(c["id"] for c in cartera if c["licitacion_id"] == licitacion_id)
    return f"/{cartera_id}/eventos"


def _rechazo_por_membresia(respuesta: httpx.Response) -> None:
    """403 con el problem+json de no pertenecer, no un 403 por un scope o un guard."""
    assert respuesta.status_code == 403, respuesta.text
    assert respuesta.headers["content-type"].startswith("application/problem+json")
    cuerpo = respuesta.json()
    assert (cuerpo["status"], cuerpo["detail"]) == (403, "No perteneces a esta organización.")


def test_la_lista_va_por_fecha_de_fin_con_su_licitacion_y_su_ventana(
    client: TestClient, escenario: _Escenario
) -> None:
    """El empate se resuelve por antigüedad de la fila; sin fecha, al final."""
    cartera = _leer(client, escenario.organizacion)

    assert _ids(cartera) == [_CERCANO, _LEJANO, _EMPATE, _SIN_FECHA]
    cercano, lejano, empate, sin_fecha = cartera
    assert (
        cercano.items()
        >= {
            "organization_id": escenario.organizacion,
            "titulo": f"Contrato {_CERCANO}",
            "organo_contratacion": "Xunta de Galicia",
            "tecnologia": "Oracle",
            "cpv": "72260000",
            "importe_adjudicado": 250_000.5,
            "fecha_fin_efectiva": _primero_de_mes(4).isoformat(),
            "fecha_fin_origen": "duracion",
            "meses_restantes": 4,
            # Le queda una prórroga: la relicitación se espera meses después del fin.
            "relicitacion_grupo": "una",
            "relicitacion_desde": "2025-11-30",
            "relicitacion_central": "2026-05-20",
            "relicitacion_hasta": "2026-09-03",
            "relicitacion_n": 91,
        }.items()
    )
    assert (empate["fecha_fin_origen"], empate["prorrogas_aplicadas"]) == ("prorroga", 1)
    assert lejano["meses_restantes"] == 12
    # Existe y se ejecuta, pero no se le inventa una ventana.
    assert sin_fecha["fecha_fin_efectiva"] is None
    assert sin_fecha["fecha_fin_origen"] is None
    assert sin_fecha["meses_restantes"] is None
    assert sin_fecha["relicitacion_desde"] is None
    assert sin_fecha["relicitacion_hasta"] is None


def test_meses_restantes_cuenta_meses_de_calendario_no_dias(
    client: TestClient, escenario: _Escenario
) -> None:
    """Un fin en día 28 separa las dos cuentas: 140 días son 5 meses de 30,44 y 4 de calendario."""
    fin = _primero_de_mes(4).replace(day=28)
    assert round((fin - _HOY).days / 30.44) == 5
    _contrato(escenario.owner, escenario.organizacion, _MITAD_DE_MES, fin=fin, importe=10_000.0)

    por_id = {c["licitacion_id"]: c for c in _leer(client, escenario.organizacion)}

    assert por_id[_MITAD_DE_MES]["meses_restantes"] == 4


def test_la_cartera_de_otra_organizacion_no_aparece(
    client: TestClient, sesion: SimpleNamespace, escenario: _Escenario
) -> None:
    """Quien pertenece a las dos es el caso que importa: ahí solo separa el filtro
    de la consulta, no el control de membresía."""
    propios = _ids(_leer(client, escenario.organizacion))
    assert _AJENO not in propios

    sesion.user_id = escenario.owner_ajeno
    assert _ids(_leer(client, escenario.organizacion_ajena)) == [_AJENO]
    resumen = _leer(client, escenario.organizacion_ajena, "/resumen")
    assert (resumen["contratos_vivos"], resumen["importe_en_ejecucion_eur"]) == (1, 777_000.0)

    OrganizationRepository().add_membership(escenario.organizacion_ajena, escenario.owner, "member")
    sesion.user_id = escenario.owner
    assert _ids(_leer(client, escenario.organizacion)) == propios
    assert _ids(_leer(client, escenario.organizacion_ajena)) == [_AJENO]


def test_sin_organization_id_se_lee_la_cartera_personal(
    client: TestClient, escenario: _Escenario
) -> None:
    """Omitir el parámetro no es «todas mis organizaciones»: es la personal."""
    assert _leer(client, None) == []
    assert _leer(client, None, "/resumen")["contratos_vivos"] == 0


@pytest.mark.parametrize("ruta", ["lista", "resumen", "eventos"])
def test_quien_no_es_miembro_recibe_403_por_membresia(
    client: TestClient, sesion: SimpleNamespace, escenario: _Escenario, ruta: str
) -> None:
    sesion.user_id = escenario.owner_ajeno
    sufijo = {
        "lista": "",
        "resumen": "/resumen",
        "eventos": _ruta_eventos(client, escenario.organizacion_ajena, _AJENO),
    }[ruta]

    _rechazo_por_membresia(_pedir(client, escenario.organizacion, sufijo))


@pytest.mark.parametrize("rol", ["admin", "member", "viewer"])
def test_cualquier_miembro_activo_lee_la_misma_cartera_que_el_owner(
    client: TestClient, sesion: SimpleNamespace, escenario: _Escenario, rol: str
) -> None:
    miembro = crear_usuario(f"{rol}-cartera@example.test")
    OrganizationRepository().add_membership(escenario.organizacion, miembro, rol)
    del_owner = _leer(client, escenario.organizacion)

    sesion.user_id = miembro

    assert _leer(client, escenario.organizacion) == del_owner


def test_una_membresia_revocada_pierde_la_cartera(
    client: TestClient, sesion: SimpleNamespace, escenario: _Escenario
) -> None:
    """La fila de membresía sigue existiendo; lo que cuenta es que esté activa."""
    sesion.user_id = crear_usuario("revocado-cartera@example.test")
    repo = OrganizationRepository()
    repo.add_membership(escenario.organizacion, sesion.user_id, "member")
    repo.add_membership(escenario.organizacion, sesion.user_id, "member", status="revoked")

    _rechazo_por_membresia(_pedir(client, escenario.organizacion))


def test_el_resumen_cuenta_la_misma_cartera_que_la_lista(
    client: TestClient, escenario: _Escenario
) -> None:
    """Los cuatro están vivos en ``_HOY`` y solo ``_CERCANO`` vence en seis meses."""
    resumen = _leer(client, escenario.organizacion, "/resumen")

    assert resumen["contratos_vivos"] == len(_leer(client, escenario.organizacion)) == 4
    assert (
        resumen.items()
        >= {
            "organization_id": escenario.organizacion,
            "importe_en_ejecucion_eur": 1_380_000.5,
            "vencen_6_meses": 1,
            "vencen_6_meses_importe_eur": 250_000.5,
            "sin_renovacion_preparada": 1,
        }.items()
    )


def _sembrar_eventos(licitacion_id: str) -> None:
    """Al revés del orden cronológico, que tiene que salir del ``ORDER BY``."""
    from db.database import connect

    with connect() as conn:
        conn.execute(
            "INSERT INTO contrato_eventos (licitacion_id, tipo, fecha, campo, valor_antes, "
            "valor_despues, importe_delta, detalle) VALUES "
            "(%(id)s, 'modificacion', '2024-09-30', 'importe', '100000', '125000', 25000, "
            "'Modificación al alza del 25%%'), "
            "(%(id)s, 'prorroga', '2024-02-01', 'fecha_fin', '2025-01-31', '2026-01-31', "
            "NULL, NULL)",
            {"id": licitacion_id},
        )


def test_los_eventos_salen_del_mas_antiguo_al_mas_nuevo_y_ninguno_mudo(
    client: TestClient, escenario: _Escenario
) -> None:
    """Las filas antiguas no traen ``detalle``: se describen con el cambio. El delta
    solo viene en las modificaciones de importe."""
    _sembrar_eventos(_CERCANO)
    ruta = _ruta_eventos(client, escenario.organizacion, _CERCANO)

    eventos = _leer(client, escenario.organizacion, ruta)

    assert [(e["fecha"], e["tipo"], e["importe_delta_eur"], e["descripcion"]) for e in eventos] == [
        ("2024-02-01", "prorroga", None, "prorroga · fecha_fin: 2025-01-31 → 2026-01-31"),
        ("2024-09-30", "modificacion", 25_000.0, "Modificación al alza del 25%"),
    ]


def test_un_contrato_sin_eventos_devuelve_una_lista_vacia(
    client: TestClient, escenario: _Escenario
) -> None:
    ruta = _ruta_eventos(client, escenario.organizacion, _LEJANO)

    assert _leer(client, escenario.organizacion, ruta) == []


def test_los_eventos_de_un_contrato_ajeno_son_404(
    client: TestClient, sesion: SimpleNamespace, escenario: _Escenario
) -> None:
    """Y no 403: su existencia no se confirma ni a quien pertenece a las dos."""
    sesion.user_id = escenario.owner_ajeno
    _sembrar_eventos(_AJENO)
    ruta = _ruta_eventos(client, escenario.organizacion_ajena, _AJENO)
    OrganizationRepository().add_membership(escenario.organizacion, escenario.owner_ajeno, "member")

    assert _pedir(client, escenario.organizacion, ruta).status_code == 404
