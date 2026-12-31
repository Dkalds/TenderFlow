"""Todos los órganos y su reparto: ``services.analytics.organos_lista`` y ``GET /organos``."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from db.database import connect
from db.kpi_precompute import compute_and_persist_snapshots
from services.analytics import organos_lista
from services.analytics.organos import OrganosFilters
from services.analytics.organos_lista import ORGANOS_LISTA, listar_organos, reparto_organos
from services.precalculo import Precalculo, filas_precalculadas
from tests.escenarios import sembrar_licitacion
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

_RENFE = "Renfe Viajeros"
_MURCIA = "Consejería de Economía de Murcia"
_GIJON = "Ayuntamiento de Gijón"


def _lic(id_externo: str, organo: str | None, **campos: Any) -> None:
    base: dict[str, Any] = {"estado": "ADJ", "fecha_limite": None, "importe": 1_000.0}
    sembrar_licitacion(
        id_externo, f"Contrato {id_externo}", organo_contratacion=organo, **{**base, **campos}
    )


def _vence(id_externo: str, organo: str, *, dias: int, **campos: Any) -> None:
    """Un contrato adjudicado a dos empresas que acaba dentro de ``dias``."""
    _lic(id_externo, organo, fecha_fin=(date.today() + timedelta(days=dias)).isoformat(), **campos)
    with connect() as c:
        for empresa in ("Alfa SA", "Beta SL"):
            c.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, fecha_extraccion) "
                "VALUES (%s, %s, '2026-09-01')",
                (id_externo, empresa),
            )


@pytest.fixture
def corpus(tmp_db: Any) -> None:
    """Tres órganos: Renfe publica más, Murcia mueve más dinero y Gijón vence más."""
    _lic("R1", _RENFE, fecha_publicacion="2026-03-01", ccaa="Madrid")
    _lic("R2", _RENFE, fecha_publicacion="2026-05-02", ccaa="Madrid", importe=None)
    _lic("R3", _RENFE.upper(), fecha_publicacion="2026-04-01", ccaa="Galicia")
    _lic(
        "M1",
        _MURCIA,
        importe=900_000.0,
        estado="PUB",
        fecha_limite=(date.today() + timedelta(days=9)).isoformat(),
        fecha_publicacion="2026-06-01",
        ccaa="Murcia",
    )
    _vence("G1", _GIJON, dias=30, importe=5_000.0, fecha_publicacion="2025-01-01", ccaa="Asturias")
    _vence("G2", _GIJON, dias=60, importe=5_000.0, fecha_publicacion="2025-02-01", ccaa="Madrid")


def _lista(orden: str = "licitaciones", *, desc: bool = True, **filtros: Any) -> list[str]:
    pagina = listar_organos(
        OrganosFilters(**filtros),
        orden=orden,  # type: ignore[arg-type]  # el literal lo valida la ruta
        desc=desc,
        limit=50,
        offset=0,
    )
    return [o.organo for o in pagina.items]


@pytest.mark.usefixtures("corpus")
def test_un_organo_es_una_fila_con_su_grafia_y_su_comunidad_mas_usadas() -> None:
    pagina = listar_organos(
        OrganosFilters(organo_q="renfe"), orden="licitaciones", desc=True, limit=50, offset=0
    )

    assert [o.model_dump() for o in pagina.items] == [
        {
            "organo": _RENFE,
            "organo_norm": "renfe viajeros",
            "ccaa": "Madrid",
            "licitaciones": 3,
            "importe": 2_000.0,
            "abiertas": 0,
            "vencen": 0,
            "ultima_publicacion": "2026-05-02",
        }
    ]


@pytest.mark.usefixtures("corpus")
@pytest.mark.parametrize(
    ("orden", "desc", "esperado"),
    [
        ("licitaciones", True, [_RENFE, _GIJON, _MURCIA]),
        ("licitaciones", False, [_MURCIA, _GIJON, _RENFE]),
        ("importe", True, [_MURCIA, _GIJON, _RENFE]),
        # Renfe y Gijón empatan a cero: a igualdad manda el nombre, en los dos sentidos.
        ("abiertas", True, [_MURCIA, _GIJON, _RENFE]),
        ("abiertas", False, [_GIJON, _RENFE, _MURCIA]),
        ("vencen", True, [_GIJON, _MURCIA, _RENFE]),
        ("publicacion", True, [_MURCIA, _RENFE, _GIJON]),
        ("nombre", False, [_GIJON, _MURCIA, _RENFE]),
        ("nombre", True, [_RENFE, _MURCIA, _GIJON]),
    ],
)
def test_se_ordena_por_cualquier_columna(orden: str, desc: bool, esperado: list[str]) -> None:
    assert _lista(orden, desc=desc) == esperado


@pytest.mark.usefixtures("corpus")
@pytest.mark.parametrize("desc", [True, False])
def test_un_organo_sin_importe_va_al_final_en_los_dos_sentidos(desc: bool) -> None:
    _lic("S1", "Sin importes", importe=None)

    assert _lista("importe", desc=desc)[-1] == "Sin importes"


@pytest.mark.usefixtures("corpus")
def test_vencen_cuenta_contratos_y_no_adjudicatarios() -> None:
    _vence("G3", _GIJON, dias=800)

    gijon = listar_organos(OrganosFilters(), orden="vencen", desc=True, limit=1, offset=0).items[0]

    assert (gijon.organo, gijon.vencen, gijon.licitaciones) == (_GIJON, 2, 3)


@pytest.mark.usefixtures("corpus")
def test_la_busqueda_ignora_tildes_y_no_cambia_el_reparto() -> None:
    filtros = OrganosFilters(organo_q=" GIJON ")

    pagina = listar_organos(filtros, orden="nombre", desc=False, limit=50, offset=0)

    assert [o.organo for o in pagina.items] == [_GIJON]
    assert pagina.total == 1
    assert reparto_organos(filtros) == reparto_organos(OrganosFilters())
    assert reparto_organos(filtros).organos == 3


@pytest.mark.usefixtures("corpus")
def test_la_pagina_dice_cuantos_hay_en_total() -> None:
    pagina = listar_organos(OrganosFilters(), orden="nombre", desc=False, limit=1, offset=1)

    assert ([o.organo for o in pagina.items], pagina.total) == ([_MURCIA], 3)
    assert (pagina.limit, pagina.offset) == (1, 1)


def test_el_reparto_mide_cada_cosa_con_sus_diez(tmp_db: Any) -> None:
    """Los diez con más importe no son los diez que más publican."""
    for i in range(10):
        _lic(f"A{i}-1", f"Órgano {i}", importe=10.0)
        _lic(f"A{i}-2", f"Órgano {i}", importe=10.0)
    _lic("RICO", "Órgano rico", importe=800.0)

    reparto = reparto_organos(OrganosFilters())

    assert (reparto.organos, reparto.licitaciones, reparto.importe) == (11, 21, 1_000.0)
    assert reparto.top10_licitaciones == 95.2  # 20 de 21
    assert reparto.top10_importe == 98.0  # 800 y nueve de 20, de 1.000


def test_sin_organos_el_reparto_no_divide_por_cero(tmp_db: Any) -> None:
    reparto = reparto_organos(OrganosFilters())

    assert (reparto.organos, reparto.top10_licitaciones, reparto.top10_importe) == (0, None, None)


@pytest.mark.usefixtures("corpus")
def test_no_cuentan_duplicados_ni_listas_agregadas_ni_filas_sin_organo() -> None:
    _lic("DUP", _RENFE)
    _lic("AGR", _RENFE, estado="AGR")
    _lic("FUERA", _RENFE, analysis_universe="pscp_observed")
    _lic("NADIE", None)
    _lic("BLANCO", "  ")
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, clave_match, status, detectado_en) "
            "VALUES ('DUP', 'R1', 'k', 'confirmed', '2026-01-01')"
        )

    reparto = reparto_organos(OrganosFilters())

    assert (reparto.organos, reparto.licitaciones) == (3, 6)


@pytest.mark.usefixtures("corpus")
def test_el_ambito_acota_todas_las_columnas() -> None:
    """Gijón vence dos contratos y solo uno es de Madrid."""
    pagina = listar_organos(
        OrganosFilters(ccaa="Madrid"), orden="nombre", desc=False, limit=50, offset=0
    )

    assert [(o.organo, o.licitaciones, o.vencen) for o in pagina.items] == [
        (_GIJON, 1, 1),
        (_RENFE, 2, 0),
    ]


@pytest.mark.usefixtures("corpus")
def test_sin_ambito_se_sirve_lo_que_dejo_la_ingesta(monkeypatch: pytest.MonkeyPatch) -> None:
    compute_and_persist_snapshots(filas_precalculadas((ORGANOS_LISTA,)))
    _lic("NUEVA", "Órgano nuevo", ccaa="Madrid")

    assert "Órgano nuevo" not in _lista()
    assert "Órgano nuevo" in _lista(ccaa="Madrid")
    # Abiertas y vencimientos cuentan desde hoy: lo de ayer no vale.
    ayer = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    leer = Precalculo.leer
    monkeypatch.setattr(
        Precalculo, "leer", lambda self: (ayer, v[1]) if (v := leer(self)) else None
    )
    assert "Órgano nuevo" in _lista()


@pytest.mark.usefixtures("corpus")
def test_la_busqueda_pliega_los_ordinales_como_el_nombre() -> None:
    _lic("O1", "Junta Local nº 3 de la 2ª Zona")

    assert _lista(organo_q=" Junta local Nº 3 de la 2ª ") == ["Junta Local nº 3 de la 2ª Zona"]


@pytest.mark.usefixtures("corpus")
def test_ordenar_y_buscar_no_vuelven_a_calcular_el_ambito(monkeypatch: pytest.MonkeyPatch) -> None:
    senal = {"ts": 1.0}
    monkeypatch.setattr(organos_lista, "get_signal_timestamp", lambda: senal["ts"])
    assert _lista(ccaa="Madrid") == [_RENFE, _GIJON]
    _lic("NUEVA", "Órgano nuevo", ccaa="Madrid")

    assert _lista("nombre", desc=False, ccaa="Madrid", organo_q="re") == [_RENFE]
    assert reparto_organos(OrganosFilters(ccaa="Madrid")).organos == 2
    assert _lista(ccaa="Murcia") == [_MURCIA]  # otro ámbito es otra lista
    senal["ts"] = 2.0  # han entrado datos
    assert "Órgano nuevo" in _lista(ccaa="Madrid")


def test_se_puede_buscar_por_el_nombre_mas_largo(client: Any, tmp_db: Any) -> None:
    # El más largo de producción tiene 270 letras (2026-12-31).
    largo = "Consejería de " + "Economía y Hacienda " * 15
    _lic("LARGO", largo.strip())
    with autenticado_como(principal_de_sesion(crear_usuario("largo@example.test"))):
        for ruta in ("/organos", "/exports/download"):
            resp = client.get(
                f"/api/v1{ruta}",
                params={"organo_q": largo, "recurso": "organos", "format": "csv"},
            )
            assert resp.status_code == 200, resp.text
            assert largo.strip() in resp.text


def test_la_ruta_pagina_ordena_y_resume(client: Any, corpus: None) -> None:
    usuario = crear_usuario("organos-lista@example.test")
    with autenticado_como(principal_de_sesion(usuario)):
        lista = client.get("/api/v1/organos", params={"orden": "importe", "limit": 1})
        reparto = client.get("/api/v1/organos/reparto", params={"ccaa": "Murcia"})
        orden_raro = client.get("/api/v1/organos", params={"orden": "color"})
    anonimo = client.get("/api/v1/organos")

    assert lista.json()["total"] == 3
    assert [o["organo"] for o in lista.json()["items"]] == [_MURCIA]
    assert reparto.json()["organos"] == 1
    assert orden_raro.status_code == 422
    assert anonimo.status_code == 401
