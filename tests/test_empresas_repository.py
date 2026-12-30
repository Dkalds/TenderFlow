"""El listado del maestro (``GET /api/v1/empresas``) y la ficha de una empresa.

Por nombre o NIF, ``list_empresas`` corta la página antes de agregar; por importe
o contratos, la saca de la vista de v190. El resultado tiene que ser el de agrupar
el maestro entero y ordenar después.
"""

from __future__ import annotations

import itertools
import json
from typing import Any

import pytest

import db.repositories.empresas as modulo
from db.database import connect, connect_read
from db.empresas import add_alias, add_ute_member, create_empresa
from db.repositories.base import rows_to_dicts
from db.repositories.empresas import (
    _LISTA_WHERE_BUSQUEDA,
    EmpresasReadRepository,
    _parametros_busqueda,
    refrescar_agregados_empresas,
)

#: Agrupa todo y pagina al final, sin los duplicados confirmados: es la referencia de la
#: equivalencia. El filtro de búsqueda es el del repositorio; qué casa con ``q`` lo fija
#: otro test.
_REFERENCIA = (
    "SELECT e.empresa_id, e.nombre_canonico, e.nif_canonico, e.es_ute, e.es_pyme, "
    "       g.nombre AS grupo, "
    "       COUNT(a.id) AS n_adjudicaciones, "
    "       COALESCE(SUM(a.importe_adjudicado), 0) AS importe_total "
    "FROM empresas e "
    "LEFT JOIN grupos_empresariales g ON g.grupo_id = e.grupo_id "
    "LEFT JOIN adjudicaciones a ON a.empresa_id = e.empresa_id "
    "AND a.licitacion_id NOT IN "
    "(SELECT licitacion_id FROM licitaciones_duplicados WHERE status = 'confirmed') "
    "{where}"
    "GROUP BY e.empresa_id, e.nombre_canonico, e.nif_canonico, e.es_ute, e.es_pyme, g.nombre "
    "ORDER BY {expr} {dir} NULLS LAST, e.empresa_id ASC "
    "LIMIT %s OFFSET %s"
)
_EXPR = {
    "nombre": "LOWER(e.nombre_canonico)",
    "nif": "e.nif_canonico",
    "importe": "importe_total",
    "contratos": "n_adjudicaciones",
}


def _licitar(c: Any, id_externo: str) -> None:
    c.execute(
        "INSERT INTO licitaciones (id_externo, titulo, fecha_publicacion, fecha_extraccion) "
        "VALUES (%s, 'Prueba', '2026-01-15', CURRENT_TIMESTAMP)",
        (id_externo,),
    )


def _adjudicar(c: Any, empresa_id: int, importe: float | None, lic: str = "LIC-1") -> None:
    c.execute(
        "INSERT INTO adjudicaciones "
        "(licitacion_id, nombre, importe_adjudicado, empresa_id, fecha_extraccion) "
        "VALUES (%s, 'Adjudicataria', %s, %s, CURRENT_TIMESTAMP)",
        (lic, importe, empresa_id),
    )


@pytest.fixture()
def maestro(tmp_db: object) -> dict[str, int]:
    """Empates por nombre en minúsculas, NIF ausentes, empresas sin adjudicaciones,
    grupos y un alias que solo casa por la tabla de aliases."""
    empresas = [
        # (nombre, nif, grupo?, importes de sus adjudicaciones)
        ("ACME SISTEMAS", "B0000001", True, [100.0, 50.0]),
        ("acme sistemas", None, False, [10.0]),
        ("Acme Sistemas", "B0000003", False, []),
        ("Beta Redes", None, True, [None, 5.0]),
        ("CIRCULO DATOS", "B0000005", False, [7.5]),
        ("delta ute", "U0000006", False, []),
        ("Épsilon Software", None, False, [1.0, 2.0, 3.0]),
        ("ZETA CLOUD", "B0000008", True, [999.0]),
        ("eta", "B0000009", False, [0.0]),
        ("Theta Consultores", None, False, []),
    ]
    ids: dict[str, int] = {}
    with connect() as c:
        grupo = c.execute(
            "INSERT INTO grupos_empresariales (nombre) VALUES ('Grupo Uno') RETURNING grupo_id"
        ).fetchone()[0]
        _licitar(c, "LIC-1")
        for i, (nombre, nif, con_grupo, importes) in enumerate(empresas):
            ids[nombre] = c.execute(
                "INSERT INTO empresas (nombre_canonico, nif_canonico, grupo_id, es_ute, es_pyme) "
                "VALUES (%s, %s, %s, %s, %s) RETURNING empresa_id",
                (nombre, nif, grupo if con_grupo else None, int(i % 3 == 0), int(i % 2 == 0)),
            ).fetchone()[0]
            for importe in importes:
                _adjudicar(c, ids[nombre], importe)
        add_alias(c, ids["Theta Consultores"], "ACME ANTIGUA")
    # Recién refrescada, la vista de v190 da el mismo orden que agrupar todo.
    refrescar_agregados_empresas()
    return ids


def _referencia(q: str | None, sort: str, order: str, limit: int, offset: int) -> list[dict]:
    params: list[object] = _parametros_busqueda(q) if q else []
    sql = _REFERENCIA.format(
        where=_LISTA_WHERE_BUSQUEDA if q else "", expr=_EXPR[sort], dir=order.upper()
    )
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql, [*params, limit, offset]))


def test_misma_pagina_que_la_consulta_que_agrupaba_todo(maestro: object) -> None:
    """Las 120 combinaciones sobre una sola siembra: ``list_empresas`` solo lee."""
    for q, orden, sentido, pagina in itertools.product(
        [None, "acme", "s"],
        ["nombre", "nif", "importe", "contratos"],
        ["asc", "desc"],
        [(3, 0), (3, 3), (4, 7), (50, 0), (5, 40)],
    ):
        filas, _total = EmpresasReadRepository().list_empresas(q, *pagina, orden, sentido)

        caso = (q, orden, sentido, pagina)
        assert filas == _referencia(q, orden, sentido, *pagina), caso


@pytest.mark.parametrize("vista_poblada", [True, False])
def test_una_copia_confirmada_no_suma_y_una_en_duda_si(
    maestro: dict[str, int], vista_poblada: bool
) -> None:
    """ADR-026 §D23: las métricas solo quitan los duplicados ``confirmed``."""
    acme, delta = maestro["Acme Sistemas"], maestro["delta ute"]
    with connect() as c:
        for lic, status in (("LIC-COPIA", "confirmed"), ("LIC-DUDA", "pending")):
            _licitar(c, lic)
            c.execute(
                "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, status) "
                "VALUES (%s, 'LIC-1', %s)",
                (lic, status),
            )
        _adjudicar(c, acme, 5000.0, "LIC-COPIA")
        _adjudicar(c, acme, 20.0, "LIC-DUDA")
        _adjudicar(c, delta, 5000.0, "LIC-COPIA")
    if vista_poblada:
        refrescar_agregados_empresas()
    else:
        with connect() as c:
            c.execute("REFRESH MATERIALIZED VIEW empresas_agregados WITH NO DATA")

    for orden in ("nombre", "nif", "importe", "contratos"):
        filas, _total = EmpresasReadRepository().list_empresas(None, 50, 0, orden, "desc")

        cifras = {f["empresa_id"]: (f["n_adjudicaciones"], f["importe_total"]) for f in filas}
        assert cifras[acme] == (1, 20.0), orden
        assert cifras[delta] == (0, 0.0), orden
        # Con la copia contada en la vista, estas dos encabezarían el orden por importe.
        if orden == "importe":
            assert filas[0]["nombre_canonico"] == "ZETA CLOUD"


def test_por_nombre_no_agrupa_el_maestro_entero(
    maestro: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El plan agrega por empresa de la página, no con un ``GROUP BY`` de todas."""
    consultas: list[str] = []
    original = modulo.connect_read

    class _Espia:
        def __enter__(self) -> _Espia:
            self._cm = original()
            self._c = self._cm.__enter__()
            return self

        def __exit__(self, *exc: object) -> None:
            self._cm.__exit__(*exc)

        def execute(self, sql: str, params: Any = None) -> Any:
            consultas.append(sql)
            return self._c.execute(sql, params)

    monkeypatch.setattr(modulo, "connect_read", _Espia)
    EmpresasReadRepository().list_empresas(None, 3, 0, "nombre", "asc")

    with connect_read() as c:
        plan = c.execute("EXPLAIN (FORMAT JSON) " + consultas[0], [3, 0]).fetchone()[0]
    assert '"Group Key"' not in json.dumps(plan)


@pytest.mark.parametrize(
    ("q", "esperadas"),
    [
        # El nombre se compara plegado, como en la paleta: las tres grafías de
        # Acme casan, y la tercera rama trae a Theta por su alias «ACME ANTIGUA».
        ("acme", {"ACME SISTEMAS", "acme sistemas", "Acme Sistemas", "Theta Consultores"}),
        ("epsilon", {"Épsilon Software"}),
        ("ÉPSILON", {"Épsilon Software"}),
        ("b0000005", {"CIRCULO DATOS"}),
        # Un comodín escrito por el usuario es un literal, no «todo».
        ("%", set()),
    ],
)
def test_busca_por_nombre_sin_distinguir_mayusculas_ni_tildes(
    maestro: object, q: str, esperadas: set[str]
) -> None:
    filas, total = EmpresasReadRepository().list_empresas(q, 50, 0, "nombre", "asc")

    assert {f["nombre_canonico"] for f in filas} == esperadas
    assert total == len(esperadas)


# ``GET /empresas``: el orden y el recuento salen del servidor, no de la página.


def _nombres(payload: dict) -> list[str]:
    return [item["nombre_canonico"] for item in payload["items"]]


@pytest.mark.parametrize(
    ("query", "orden", "primeras"),
    [
        pytest.param(
            "",
            ("importe", "desc"),
            ["ZETA CLOUD", "ACME SISTEMAS", "acme sistemas"],
            id="por-defecto",
        ),
        ("sort=contratos&order=desc", None, ["Épsilon Software", "ACME SISTEMAS", "Beta Redes"]),
        ("sort=nombre&order=asc", None, ["ACME SISTEMAS", "acme sistemas", "Acme Sistemas"]),
        # Un NIF ausente no es «el menor»: va al final en los dos sentidos.
        ("sort=nif&order=asc", None, ["ACME SISTEMAS", "Acme Sistemas", "CIRCULO DATOS"]),
        ("sort=nif&order=desc", None, ["delta ute", "eta", "ZETA CLOUD"]),
    ],
)
def test_la_ruta_ordena_en_el_servidor_y_cuenta_el_filtro(
    client, auth, maestro, query, orden, primeras
):
    r = client.get(f"/api/v1/empresas?limit=3&{query}", headers=auth)
    assert r.status_code == 200
    data = r.json()
    assert _nombres(data) == primeras
    assert data["total"] == 10
    if orden:
        assert (data["sort"], data["order"]) == orden


def test_el_total_de_una_busqueda_es_el_del_filtro(client, auth, maestro):
    assert client.get("/api/v1/empresas?q=zeta", headers=auth).json()["total"] == 1


def test_paginacion_no_pierde_ni_repite_filas(client, auth, maestro):
    """Sin el desempate por `empresa_id`, dos importes iguales se cruzan entre páginas."""
    vistas = [
        nombre
        for offset in (0, 4, 8)
        for nombre in _nombres(
            client.get(f"/api/v1/empresas?limit=4&offset={offset}", headers=auth).json()
        )
    ]
    assert sorted(vistas) == sorted(maestro)


def test_sort_desconocido_es_422(client, auth):
    r = client.get("/api/v1/empresas?sort=importe_total%3B+DROP", headers=auth)
    assert r.status_code == 422


def test_el_orden_es_el_del_ultimo_refresco_y_las_cifras_las_de_ahora(client, auth, maestro):
    """Una adjudicación nueva cambia la cifra al momento y el orden al refrescar."""
    with connect() as c:
        _adjudicar(c, maestro["eta"], 5000.0)

    antes = client.get("/api/v1/empresas?sort=importe&order=desc", headers=auth).json()
    assert _nombres(antes)[0] == "ZETA CLOUD"
    [eta] = [i for i in antes["items"] if i["nombre_canonico"] == "eta"]
    assert eta["importe_total"] == 5000.0

    refrescar_agregados_empresas()
    despues = client.get("/api/v1/empresas?sort=importe&order=desc", headers=auth).json()
    assert _nombres(despues)[0] == "eta"


def test_la_ficha_trae_los_alias_y_las_dos_caras_de_una_ute(tmp_db):
    with connect() as c:
        alfa, beta = (create_empresa(c, nombre_canonico=n) for n in ("ALFA SL", "BETA SA"))
        ute = create_empresa(c, nombre_canonico="UTE ALFA BETA", es_ute=True)
        add_ute_member(c, ute, alfa)
        add_ute_member(c, ute, beta)
        add_alias(c, alfa, "alfa")

    miembro = EmpresasReadRepository().get_empresa(alfa)
    assert miembro is not None
    assert miembro["nombre_canonico"] == "ALFA SL"
    assert [a["alias_normalizado"] for a in miembro["aliases"]] == ["alfa"]
    assert miembro["ute_miembros"] == []
    assert miembro["participa_en_utes"] == [{"empresa_id": ute, "nombre_canonico": "UTE ALFA BETA"}]

    ficha_ute = EmpresasReadRepository().get_empresa(ute)
    assert ficha_ute is not None
    assert sorted(m["empresa_id"] for m in ficha_ute["ute_miembros"]) == [alfa, beta]
    assert ficha_ute["participa_en_utes"] == []

    assert EmpresasReadRepository().get_empresa(999) is None
