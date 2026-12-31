"""La superficie pública publica lo que debe, y solo eso.

La proyección es una allowlist; el umbral de sustancia decide **igual** en ficha, listado,
hubs y sitemap —si discreparan, Search Console lo reporta como error de cobertura—; el slug
de comunidad que calcula Postgres es el que genera ``web/src/lib/slug.ts``; y la vista
materializada contiene lo que selecciona el anti-join que define «canónica».
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import get_args, get_type_hints

import pytest

from db.repositories.base import refrescar_vista
from db.repositories.publico import (
    _BASE_WHERE,
    _COLS_PUBLICAS,
    _WHERE_INDEXABLE,
    VISTA_CANONICAS,
    FilaLicitacionPublica,
    FilaLotePublico,
    PublicoRepository,
    refrescar_vista_canonicas,
)
from tests.escenarios import sembrar_licitacion
from tests.ml_comun import marcar_duplicado
from tests.recorridos import insertar

#: Claves de :class:`FilaLicitacionPublica` que no son columnas: el SELECT las calcula.
_DERIVADAS = ("organo_slug", "en_plazo")

_TITULO = "Servicio de mantenimiento de sistemas"
_DESCRIPCION_LARGA = "d" * 200
_MADRID, _CYL, _GALICIA = "Comunidad de Madrid", "Castilla y León", "Galicia"

#: (id, titulo, descripcion, importe, ccaa, cpv)
_FILAS = (
    ("P-01", _TITULO, None, 100000.0, _MADRID, "72000000"),
    # El mismo código en las tres grafías que publica la fuente: el hub las cuenta juntas.
    ("P-02", _TITULO, None, 200000.0, _MADRID, "72000000-5"),
    ("P-03", _TITULO, None, 300000.0, _MADRID, "72000000-5||48000000-8"),
    ("P-04", _TITULO, None, 400000.0, _CYL, "48000000"),
    ("P-05", _TITULO, _DESCRIPCION_LARGA, None, _CYL, "48000000"),
    # Título corto: no llega a ser una página.
    ("P-06", "Obras", None, 500000.0, _GALICIA, "45000000"),
    # Sin importe y con descripción por debajo del mínimo: nada que contar.
    ("P-07", _TITULO, "corta", None, _GALICIA, "45000000"),
    # Publicable en sí, pero marcado como duplicado confirmado más abajo.
    ("P-08", _TITULO, None, 600000.0, _GALICIA, "45000000"),
)
_PUBLICABLES = {"P-01", "P-02", "P-03", "P-04", "P-05"}


@pytest.fixture()
def corpus(db):
    for id_externo, titulo, descripcion, importe, ccaa, cpv in _FILAS:
        sembrar_licitacion(
            id_externo,
            titulo,
            descripcion=descripcion,
            importe=importe,
            ccaa=ccaa,
            cpv=cpv,
            url=f"https://contrataciondelestado.es/{id_externo}",
            organo_contratacion=None,
            fecha_limite=None,
            fecha_extraccion="2026-08-01T00:00:00+00:00",
        )
    with db.connect() as conn:
        marcar_duplicado(conn, "P-08", "P-01")
    refrescar_vista_canonicas()
    return db


@pytest.fixture()
def repo() -> PublicoRepository:
    return PublicoRepository()


def _ids(filas) -> list[str]:
    return [f["id_externo"] for f in filas]


def _desajustes(fila: Mapping[str, object], forma: type) -> dict[str, str]:
    """Columnas cuyo valor real no cabe en el tipo que declara ``forma``.

    Claves **y** tipos: una migración que pasara ``importe`` a ``NUMERIC`` devolvería
    ``Decimal`` con el ``TypedDict`` diciendo ``float``, y mypy no lo vería.
    """
    tipos = get_type_hints(forma)
    if list(fila) != list(tipos):
        return {"<claves>": f"{list(fila)} != {list(tipos)}"}
    return {
        clave: f"{type(fila[clave]).__name__} no cabe en {tipo}"
        for clave, tipo in tipos.items()
        if not isinstance(fila[clave], get_args(tipo) or tipo)
    }


def test_la_forma_tipada_es_la_misma_allowlist_y_en_el_mismo_orden():
    assert tuple(get_type_hints(FilaLicitacionPublica)) == (*_COLS_PUBLICAS, *_DERIVADAS)


# Las opcionales que P-02 deja a NULL: ni `importe`, que hace falta para tener ficha, ni
# `moneda`, que el esquema rellena. Un COALESCE en el SELECT cambiaría el conjunto.
_NULAS = {
    "descripcion",
    "organo_contratacion",
    "tipo_contrato",
    "procedimiento",
    "tramitacion",
    "fecha_limite",
    "fecha_inicio",
    "fecha_fin",
    "duracion_valor",
    "duracion_unidad",
    "provincia",
    "nuts_code",
    # Sin órgano no hay página a la que enlazar: NULL, no cadena vacía.
    "organo_slug",
}


@pytest.mark.parametrize(("id_externo", "nulas"), [("LLENA", set()), ("P-02", _NULAS)])
def test_las_filas_de_ficha_y_listado_traen_los_tipos_que_declara_su_forma(
    corpus, repo, id_externo, nulas
):
    sembrar_licitacion(
        "LLENA",
        _TITULO,
        descripcion=_DESCRIPCION_LARGA,
        moneda="EUR",
        tipo_contrato="2",
        procedimiento="1",
        tramitacion="1",
        fecha_inicio="2026-10-01",
        fecha_fin="2027-10-01",
        duracion_valor=12.0,
        duracion_unidad="MON",
        provincia="Madrid",
        ccaa=_MADRID,
        nuts_code="ES300",
        url="https://contrataciondelestado.es/LLENA",
    )
    refrescar_vista_canonicas()

    (del_listado,) = [f for f in repo.listar(limite=200) if f["id_externo"] == id_externo]
    for fila in (repo.ficha(id_externo), del_listado):
        assert fila is not None
        assert _desajustes(fila, FilaLicitacionPublica) == {}
        assert {clave for clave, valor in fila.items() if valor is None} == nulas


def test_los_lotes_salen_por_numero_y_con_los_tipos_que_declara_su_forma(corpus, repo):
    extraido = "2026-08-01T00:00:00+00:00"
    lleno = {
        "numero": "2",
        "titulo": "Lote 2",
        "cpv": "72000000",
        "importe": 1000.0,
        "fecha_limite": "2026-09-01T12:00:00+00:00",
    }
    insertar("lotes", licitacion_id="P-01", **lleno, fecha_extraccion=extraido)
    insertar("lotes", licitacion_id="P-01", numero="1", fecha_extraccion=extraido)

    lotes = repo.lotes_de("P-01")

    # El vacío, entero: un COALESCE publicaría `importe: 0.0` donde la fuente no trae nada.
    assert lotes == [{**dict.fromkeys(lleno), "numero": "1"}, lleno]
    assert [_desajustes(lote, FilaLotePublico) for lote in lotes] == [{}, {}]
    assert repo.lotes_de("P-02") == []


@pytest.mark.parametrize(
    ("forma", "tabla"),
    [(FilaLicitacionPublica, "licitaciones"), (FilaLotePublico, "lotes")],
)
def test_la_nulabilidad_de_cada_forma_es_la_de_su_columna(db, forma, tabla):
    """Lo que ninguna fila de ejemplo demuestra: un valor relleno cabe igual en ``str`` que
    en ``str | None``, y mypy da por buena la que declare la forma."""
    with db.connect() as conn:
        columnas = conn.execute(
            "SELECT column_name, is_nullable FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = %s",
            (tabla,),
        ).fetchall()
    nulable_en_esquema = {nombre: es_nulable == "YES" for nombre, es_nulable in columnas}
    tipos = {k: v for k, v in get_type_hints(forma).items() if k not in _DERIVADAS}

    assert {clave: type(None) in get_args(tipo) for clave, tipo in tipos.items()} == {
        clave: nulable_en_esquema.get(clave) for clave in tipos
    }


def test_ficha_listado_sitemap_y_total_ven_el_mismo_universo(corpus, repo):
    candidatos = [*(fila[0] for fila in _FILAS), "NO-EXISTE"]
    assert {i for i in candidatos if repo.ficha(i) is not None} == _PUBLICABLES
    assert set(_ids(repo.listar(limite=200))) == _PUBLICABLES
    assert set(_ids(repo.pagina_de_sitemap(desplazamiento=0, tamano=200))) == _PUBLICABLES
    assert repo.contar() == len(_PUBLICABLES)


@pytest.mark.parametrize(
    ("filtros", "esperados"),
    [
        ({"ccaa_slug": "comunidad-de-madrid"}, {"P-01", "P-02", "P-03"}),
        # Lleva tilde: el plegado de Postgres es el de `slugificar()` del frontend.
        ({"ccaa_slug": "castilla-y-leon"}, {"P-04", "P-05"}),
        ({"ccaa_slug": "narnia"}, set()),
        ({"cpv_prefijo": "72"}, {"P-01", "P-02", "P-03"}),
        ({"cpv_prefijo": "48"}, {"P-04", "P-05"}),
        # Solo lo tienen expedientes no publicables.
        ({"cpv_prefijo": "45"}, set()),
        ({"ccaa_slug": "comunidad-de-madrid", "cpv_prefijo": "48"}, set()),
        ({"ccaa_slug": "comunidad-de-madrid", "cpv_prefijo": "72"}, {"P-01", "P-02", "P-03"}),
    ],
)
def test_listar_y_contar_filtran_igual(corpus, repo, filtros, esperados):
    assert set(_ids(repo.listar(**filtros))) == esperados
    assert repo.contar(**filtros) == len(esperados)


def test_la_paginacion_no_repite_ni_se_deja_expedientes(corpus, repo):
    paginas = [repo.listar(limite=2, desplazamiento=d) for d in (0, 2, 4)]
    assert sorted(_ids([f for pagina in paginas for f in pagina])) == sorted(_PUBLICABLES)


def test_los_limites_se_acotan_en_vez_de_confiar_en_el_llamante(corpus, repo):
    """``limite=0`` pediría ``LIMIT 0`` y un hub saldría vacío sin decir por qué."""
    assert len(repo.listar(limite=0)) == 1
    assert len(repo.listar(limite=10_000)) == len(_PUBLICABLES)
    assert len(repo.listar(desplazamiento=-5)) == len(_PUBLICABLES)
    assert len(repo.pagina_de_sitemap(desplazamiento=0, tamano=0)) == 1
    assert len(repo.pagina_de_sitemap(desplazamiento=-1, tamano=100_000)) == len(_PUBLICABLES)


def test_el_sitemap_parte_por_id_y_trae_lo_justo(corpus, repo):
    """Republicar algo no debe moverlo de fichero."""
    tramo = repo.pagina_de_sitemap(desplazamiento=1, tamano=2)
    assert _ids(tramo) == ["P-02", "P-03"]
    assert set(tramo[0]) == {"id_externo", "ccaa", "titulo", "fecha_extraccion"}
    assert repo.pagina_de_sitemap(desplazamiento=999, tamano=10) == []


def test_la_ultima_incorporacion_es_la_del_ultimo_expediente_que_se_publica(corpus, repo):
    """P-06 no tiene página: su fecha señalaría algo que el visitante no puede abrir."""
    with corpus.connect() as conn:
        for id_externo, cuando in [
            ("P-06", "2027-01-01T00:00:00+00:00"),
            ("P-03", "2026-08-20T09:30:00+00:00"),
        ]:
            conn.execute(
                "UPDATE licitaciones SET fecha_extraccion = %s WHERE id_externo = %s",
                (cuando, id_externo),
            )
    refrescar_vista_canonicas()

    assert repo.ultima_incorporacion() == "2026-08-20T09:30:00+00:00"


def test_ultima_incorporacion_sin_corpus_es_none(db, repo):
    assert repo.ultima_incorporacion() is None


def test_los_hubs_por_debajo_del_umbral_no_tienen_pagina(corpus, repo):
    """Galicia solo tiene expedientes no publicables; Castilla y León, dos."""
    assert repo.hubs_ccaa() == [{"slug": "comunidad-de-madrid", "nombre": _MADRID, "total": 3}]
    assert repo.hubs_cpv() == [{"codigo": "72000000", "total": 3}]


def test_en_plazo_solo_cuenta_lo_publicable_que_aun_admite_ofertas(corpus, repo):
    """Abierto y con plazo vivo: ni lo vencido, ni lo cerrado, ni lo que no declara plazo."""
    futuro = "2099-01-01T14:00:00+01:00"
    filas = [
        ("PUB", futuro, _MADRID, "P-01"),
        ("PUB", "2020-01-01", _MADRID, "P-02"),
        ("ADJ", futuro, _MADRID, "P-03"),
        # Sin comunidad: cuenta, en la fila de slug vacío. P-05 no trae plazo.
        ("PUB", "2099-01-01", None, "P-04"),
        # Duplicado confirmado: no es publicable.
        ("PUB", futuro, _GALICIA, "P-08"),
    ]
    with corpus.connect() as conn:
        for fila in filas:
            conn.execute(
                "UPDATE licitaciones SET estado = %s, fecha_limite = %s, ccaa = %s "
                "WHERE id_externo = %s",
                fila,
            )
    refrescar_vista_canonicas()

    en_plazo = sorted((h["ccaa_slug"], h["cpv"]) for h in repo.en_plazo())

    assert en_plazo == [("", "48000000"), ("comunidad-de-madrid", "72000000")]
    # Cada anuncio lo dice de sí mismo con el mismo criterio que el recuento.
    assert {f["id_externo"] for f in repo.listar(limite=200) if f["en_plazo"]} == {"P-01", "P-04"}


def test_un_hub_lista_primero_lo_que_admite_ofertas(corpus, repo):
    """Entre páginas, y por fecha dentro de cada grupo. Sin filtro manda solo la fecha."""
    futuro = "2099-01-01T14:00:00+01:00"
    filas = [
        ("PUB", futuro, "2026-01-05", "P-01"),
        ("ADJ", futuro, "2026-03-05", "P-02"),
        ("PUB", futuro, "2026-02-05", "P-03"),
        ("PUB", "2020-01-01", "2026-04-05", "P-04"),
        ("PUB", None, "2026-05-05", "P-05"),
    ]
    with corpus.connect() as conn:
        for fila in filas:
            conn.execute(
                "UPDATE licitaciones SET estado = %s, fecha_limite = %s, fecha_publicacion = %s "
                "WHERE id_externo = %s",
                fila,
            )
    refrescar_vista_canonicas()

    madrid = {"ccaa_slug": "comunidad-de-madrid"}
    assert _ids(repo.listar(**madrid)) == ["P-03", "P-01", "P-02"]
    paginas = [_ids(repo.listar(**madrid, limite=1, desplazamiento=n)) for n in range(4)]
    assert paginas == [["P-03"], ["P-01"], ["P-02"], []]
    # Una página a caballo entre los dos grupos no repite ni se salta ninguno.
    assert _ids(repo.listar(**madrid, limite=2, desplazamiento=1)) == ["P-01", "P-02"]
    assert _ids(repo.listar(cpv_prefijo="48")) == ["P-05", "P-04"]
    assert _ids(repo.listar()) == ["P-05", "P-04", "P-02", "P-03", "P-01"]


# Con el órgano por defecto de `sembrar_licitacion` y el mismo mes, CPV y título, dos filas
# son el mismo contrato: publica la más antigua, que mantiene quieta la URL del sitemap.
@pytest.mark.parametrize(
    ("filas", "canonicas"),
    [
        pytest.param(
            {
                "A-1": {"fecha_publicacion": "2026-03-05"},
                "A-2": {"fecha_publicacion": "2026-03-10"},
                "A-3": {"fecha_publicacion": "2026-03-20"},
            },
            {"A-1"},
            id="reemisiones",
        ),
        # Sin órgano la clave es NULL: un DISTINCT ON ingenuo colapsaría las tres.
        pytest.param(
            {
                "S-1": {"organo_contratacion": None},
                "S-2": {"organo_contratacion": None},
                "S-3": {"organo_contratacion": ""},
            },
            {"S-1", "S-2", "S-3"},
            id="sin_organo_no_se_colapsa_nada",
        ),
        pytest.param(
            {
                "B-1": {"titulo": "Suministro de licencias y soporte SAP S/4HANA"},
                "B-2": {"titulo": "Suministro de licencias y soporte SAP S/4HANA"},
                "C-1": {},
                "D-1": {"organo_contratacion": None},
                "E-1": {"titulo": "Obras"},
            },
            {"B-1", "C-1", "D-1"},
            id="mezcla",
        ),
    ],
)
def test_la_vista_materializa_lo_que_el_anti_join_selecciona(db, repo, filas, canonicas):
    for id_externo, campos in filas.items():
        sembrar_licitacion(id_externo, **{"titulo": _TITULO, **campos})
    refrescar_vista_canonicas()

    with db.connect_read() as c:
        anti_join = c.execute(
            f"SELECT l.id_externo FROM licitaciones l WHERE {_WHERE_INDEXABLE}"  # noqa: S608
        ).fetchall()
        vista = c.execute(f"SELECT id_externo FROM {VISTA_CANONICAS}").fetchall()  # noqa: S608
    assert {r[0] for r in anti_join} == canonicas
    assert {r[0] for r in vista} == canonicas
    # Si no cuadraran, un hub paginaría hacia páginas vacías.
    assert set(_ids(repo.listar(limite=200))) == canonicas
    assert repo.contar() == len(canonicas)


def test_el_refresco_de_la_vista_poblada_es_concurrente(corpus):
    """Un ``REFRESH`` normal haría esperar a las lecturas los ~10 s que dura, cada 4 horas.

    Se ejecuta de verdad: ``CONCURRENTLY`` exige el índice único de la vista.
    """
    enviadas: list[str] = []

    class _Apuntando:
        def __init__(self, conn) -> None:
            self._conn = conn

        def execute(self, sql, *args):
            enviadas.append(sql)
            return self._conn.execute(sql, *args)

    with corpus.connect() as conn:
        filas = refrescar_vista(_Apuntando(conn), VISTA_CANONICAS)

    assert [s for s in enviadas if s.startswith("REFRESH")] == [
        "REFRESH MATERIALIZED VIEW CONCURRENTLY licitaciones_canonicas"
    ]
    assert filas == len(_PUBLICABLES)


def test_la_publicabilidad_es_la_misma_en_las_dos_formas():
    """Que el cuerpo de la vista lleve ``_BASE_WHERE`` lo fija ``test_mv_canonicas_definicion``."""
    assert _BASE_WHERE in _WHERE_INDEXABLE


def test_el_filtro_de_comunidad_se_aplica_despues_de_elegir_la_canonica(db, repo):
    """Filtrar antes haría que el hub de Madrid publicara la gemela de otra comunidad."""
    sembrar_licitacion("E-1", _TITULO, fecha_publicacion="2026-03-05", ccaa="Cataluña")
    sembrar_licitacion("E-2", _TITULO, fecha_publicacion="2026-03-15", ccaa="Madrid")
    refrescar_vista_canonicas()

    assert repo.contar(ccaa_slug="cataluna") == 1
    assert repo.contar(ccaa_slug="madrid") == 0
