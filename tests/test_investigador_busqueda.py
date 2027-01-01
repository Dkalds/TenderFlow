"""``services/investigador/busqueda.py`` y la forma de su SQL, sin BD.

- **La orquestación**: los tres escalones del orden (anuncio completo, pasaje de
  pliego, anuncio parcial), qué dice cada resultado de sí mismo, y que un fallo
  en los pliegos no tumba la búsqueda en los anuncios.
- **La forma de las consultas** de ``db/repositories/investigador.py`` que no se
  ve en el resultado: los marcadores, y lo que el planificador necesita.

Que ese SQL devuelva lo que debe lo prueba, contra Postgres,
``tests/test_investigador_busqueda_bd.py``.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date
from typing import Any
from unittest.mock import MagicMock, create_autospec

import pytest

import services.investigador.busqueda as busqueda
from db.repositories import investigador as repo
from db.repositories.investigador import MARCA_FIN, MARCA_INICIO, Ambito
from db.search_backend import hybrid_search_docs
from db.sql_fragments import fold_expr
from services.investigador.busqueda import (
    FUENTE_FILTROS,
    FUENTE_LITERAL,
    FUENTE_TEXTO,
    buscar_por_texto,
    documentos_de_contexto,
    filtros_de_fusion,
    preparar,
    tramos,
)

_HOY = date(2026, 10, 9)


def _m(texto: str) -> str:
    """``texto`` con ``[[x]]`` convertido en las marcas de ``ts_headline``."""
    return texto.replace("[[", MARCA_INICIO).replace("]]", MARCA_FIN)


def _tramos(*trozos: str) -> list[dict[str, Any]]:
    """Los tramos esperados; el que va entre asteriscos, resaltado."""
    return [{"texto": t.strip("*"), "resaltado": t.startswith("*")} for t in trozos]


def _anuncio(id_externo: str, *, cobertura: int = 2, n: int = 2, **extra: Any) -> dict[str, Any]:
    """Una fila de ``anuncios_por_terminos``."""
    return {
        "id_externo": id_externo,
        "titulo": f"Título {id_externo}",
        "descripcion": "Descripción",
        "rank": 0.5,
        "cobertura": cobertura,
        "n_terminos": n,
        "ausentes": [],
        "titulo_marcado": _m(f"Título [[{id_externo}]]"),
        "extracto": _m("una [[coincidencia]] en la descripción"),
        **extra,
    }


_CHUNK = {
    "documento_id": 7,
    "tipo": "legal",
    "filename": "PCAP.pdf",
    "chunk_index": 3,
    "page_number": 14,
    "texto": "texto entero del fragmento",
}


def _fragmento(licitacion_id: str, **campos: Any) -> dict[str, Any]:
    """Una fila de ``mejores_pasajes`` o de ``pasajes_de_contexto``."""
    extracto = _m("se considerará [[baja]] [[temeraria]]")
    return {**_CHUNK, "licitacion_id": licitacion_id, "extracto": extracto, **campos}


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El repositorio sustituido, sin nada que devolver."""
    doble: MagicMock = create_autospec(repo)
    for funcion in (
        doble.anuncios_por_terminos,
        doble.anuncios_por_expresion,
        doble.anuncios_literales,
        doble.anuncios_del_ambito,
        doble.licitaciones_con_pasaje,
    ):
        funcion.return_value = []
    for funcion in (doble.mejores_pasajes, doble.pasajes_de_contexto, doble.anuncios_por_id):
        funcion.return_value = {}
    doble.contar_del_ambito.return_value = 41
    monkeypatch.setattr(busqueda, "repo", doble)
    return doble


def _solo_en_el_pliego(fake: MagicMock) -> None:
    fake.licitaciones_con_pasaje.return_value = [("P", 1)]
    fake.anuncios_por_id.return_value = {"P": {"id_externo": "P", "titulo": "Limpieza"}}
    fake.mejores_pasajes.return_value = {"P": _fragmento("P")}


def _llamadas(fake: MagicMock) -> list[str]:
    return [nombre for nombre, *_ in fake.method_calls]


def _buscar(q: str, top_k: int = 10, **kw: Any) -> busqueda.Resultado:
    consulta, ambito = preparar(q, **kw)
    return buscar_por_texto(consulta, ambito, top_k)


def _ids(resultado: busqueda.Resultado) -> list[str]:
    return [h["id_externo"] for h in resultado.hits]


@pytest.mark.parametrize(
    ("marcado", "esperado"),
    [
        (_m("antes [[casa]] después"), _tramos("antes ", "*casa*", " después")),
        (_m("[[Mantenimiento]] de [[SAP]]"), _tramos("*Mantenimiento*", " de ", "*SAP*")),
        # Los saltos de línea de un PDF se colapsan.
        (_m("criterios \n  \nde [[baja]]\n"), _tramos("criterios de ", "*baja*")),
        ("texto llano", _tramos("texto llano")),
        # Una marca sin cerrar no revienta.
        (f"antes {MARCA_INICIO}resto", _tramos("antes ", "*resto*")),
        (None, []),
        ("", []),
        ("   ", []),
    ],
)
def test_tramos(marcado: str | None, esperado: list[dict[str, Any]]) -> None:
    assert tramos(marcado) == esperado


@pytest.mark.parametrize(
    ("q", "barra", "ambito", "consulta"),
    [
        pytest.param(
            "sap abiertas en Madrid de más de 500K desde 2025",
            {},
            Ambito(
                ccaa_del_texto=("Madrid",),
                fecha_desde="2025-01-01",
                importe_min=500_000.0,
                solo_abiertas=True,
                cierre_desde="2026-10-09",
            ),
            {"terminos": ("sap",)},
            id="la-frase-rellena-lo-que-la-barra-no-trae",
        ),
        pytest.param(
            "sap abiertas que vencen en 2027",
            {},
            Ambito(solo_abiertas=True, cierre_desde="2027-01-01", cierre_hasta="2027-12-31"),
            {},
            id="abiertas-no-adelanta-un-cierre-mas-lejano",
        ),
        pytest.param(
            "sap sin adjudicar",
            {},
            Ambito(solo_abiertas=True),
            {},
            id="sin-adjudicar-no-mira-el-plazo",
        ),
        pytest.param(
            "sap en Sevilla",
            {"ccaa": ["Andalucía"]},
            Ambito(ccaa=("Andalucía",), provincia_del_texto=("Sevilla",)),
            {"ignorado_por_ambito": ()},
            id="una-provincia-de-la-comunidad-marcada-la-acota",
        ),
        pytest.param(
            "sap en Sevilla o Madrid",
            {"ccaa": ["Andalucía", "Madrid"]},
            Ambito(
                ccaa=("Andalucía", "Madrid"),
                ccaa_del_texto=("Madrid",),
                provincia_del_texto=("Sevilla",),
            ),
            {"ignorado_por_ambito": ()},
            id="una-comunidad-de-la-barra-tambien-la-acota",
        ),
        pytest.param(
            "sap en Madrid",
            {"ccaa": ["Andalucía", "Madrid"]},
            Ambito(ccaa=("Andalucía", "Madrid"), ccaa_del_texto=("Madrid",)),
            {},
            id="de-las-dos-comunidades-de-la-barra-la-de-la-frase",
        ),
        # Escribir «en Sevilla» con Madrid marcado y no ver por qué no sale nada.
        pytest.param(
            "sap en Sevilla desde 2025",
            {"ccaa": ["Madrid"], "fecha_desde": "2026-01-01"},
            Ambito(ccaa=("Madrid",), fecha_desde="2026-01-01"),
            {"ignorado_por_ambito": ("lugar", "publicacion")},
            id="lo-que-pisa-la-barra-se-declara",
        ),
        pytest.param(
            "sap abiertas en Madrid",
            {"omitir": ["en_plazo"]},
            Ambito(ccaa_del_texto=("Madrid",)),
            {"en_plazo": False},
            id="un-filtro-quitado-no-acota",
        ),
        pytest.param(
            "sap en Andalucía",
            {"ccaa": ["Madrid", " "]},
            Ambito(ccaa=("Madrid",)),
            {"ccaa": ()},  # lo entendido no declara lo que no se aplicó
            id="la-comunidad-de-la-barra-manda",
        ),
        # Con un «desde» en la barra el «hasta» de la frase no se mezcla: el rango es uno.
        pytest.param(
            "sap hasta 2024",
            {"fecha_desde": "2026-01-01"},
            Ambito(fecha_desde="2026-01-01"),
            {"fecha_hasta": None},
            id="las-fechas-de-la-barra-mandan-enteras",
        ),
        pytest.param(
            "sap",
            {"tecnologia": ["SAP", ""]},
            Ambito(tecnologia=("SAP",)),
            {},
            id="la-tecnologia-solo-viene-de-la-barra",
        ),
        pytest.param(
            "sap en Madrid",
            {"interpretar_filtros": False},
            Ambito(),
            {"terminos": ("sap", "madrid")},
            id="sin-interpretar-no-hay-ambito-de-la-frase",
        ),
        pytest.param(
            "últimas de sap", {"orden": "importe"}, Ambito(), {"orden": "importe"}, id="orden-barra"
        ),
        pytest.param("últimas de sap", {}, Ambito(), {"orden": "recientes"}, id="orden-frase"),
    ],
)
def test_preparar(q: str, barra: dict[str, Any], ambito: Ambito, consulta: dict[str, Any]) -> None:
    entendida, obtenido = preparar(q, hoy=_HOY, **barra)
    assert obtenido == ambito
    assert {campo: getattr(entendida, campo) for campo in consulta} == consulta


_COMPLETO = Ambito(
    ccaa=("Madrid", "Galicia"),
    ccaa_del_texto=("Andalucía",),
    tecnologia=("SAP",),
    fecha_desde="2026-01-01",
    fecha_hasta="2026-12-31",
    importe_min=1000.0,
    importe_max=9000.0,
    solo_abiertas=True,
    cierre_desde="2026-02-01",
    cierre_hasta="2026-02-28",
    procedimiento=("1",),
    organo=("AEAT",),
)


@pytest.mark.parametrize(
    ("ambito", "esperado"),
    [
        (Ambito(), {}),
        (
            _COMPLETO,
            {
                "ccaa": ["Madrid", "Galicia"],
                "tecnologia": ["SAP"],
                "fecha_desde": "2026-01-01",
                "fecha_hasta": "2026-12-31",
                "importe_min": 1000.0,
                "importe_max": 9000.0,
                "solo_abiertas": True,
                "cierre_desde": "2026-02-01",
                "cierre_hasta": "2026-02-28",
                "procedimiento": ["1"],
                "organo": ["AEAT"],
            },
        ),
        (
            Ambito(ccaa=("Madrid",), ccaa_del_texto=("Galicia",), solo_abiertas=True),
            {"ccaa": ["Madrid"], "solo_abiertas": True},
        ),
        # De una provincia, la fusión recibe su comunidad.
        (
            Ambito(ccaa_del_texto=("Galicia",), provincia_del_texto=("Sevilla", "Málaga")),
            {"ccaa": ["Galicia", "Andalucía"]},
        ),
    ],
    ids=["solo-lo-que-acota", "completo", "la-barra-manda-sobre-la-frase", "provincia"],
)
def test_filtros_de_fusion(ambito: Ambito, esperado: dict[str, Any]) -> None:
    assert filtros_de_fusion(ambito) == esperado


def test_los_filtros_de_fusion_son_argumentos_de_hybrid_search_docs() -> None:
    assert set(filtros_de_fusion(_COMPLETO)) <= set(
        inspect.signature(hybrid_search_docs).parameters
    )


def test_completo_luego_pliego_luego_parcial(fake: MagicMock) -> None:
    _solo_en_el_pliego(fake)
    fake.anuncios_por_terminos.return_value = [
        _anuncio("COMPLETO"),
        _anuncio("PARCIAL", cobertura=1, ausentes=["temeraria"]),
    ]

    resultado = _buscar("baja temeraria")

    assert resultado.fuente == FUENTE_TEXTO
    assert [
        (h["id_externo"], h["coincide_en"], h["terminos_ausentes"], h["score"])
        for h in resultado.hits
    ] == [
        ("COMPLETO", ["anuncio"], [], 1.0),
        ("P", ["pliego"], [], 1.0),
        ("PARCIAL", ["anuncio"], ["temeraria"], 0.5),
    ]
    # `top_k` recorta después de ordenar.
    assert _ids(_buscar("baja temeraria", top_k=2)) == ["COMPLETO", "P"]


def test_el_parcial_con_pasaje_sube_y_ya_no_le_falta_nada(fake: MagicMock) -> None:
    """Lo que el anuncio no dice lo dice su pliego."""
    fake.anuncios_por_terminos.return_value = [
        _anuncio("A", cobertura=1, ausentes=["temeraria"]),
        _anuncio("B", cobertura=1, ausentes=["baja"]),
    ]
    fake.licitaciones_con_pasaje.return_value = [("B", 2)]
    fake.mejores_pasajes.return_value = {"B": _fragmento("B")}

    b, a = _buscar("baja temeraria").hits

    assert (b["id_externo"], a["id_externo"]) == ("B", "A")
    assert b["coincide_en"] == ["anuncio", "pliego"]
    assert (b["terminos_ausentes"], b["score"]) == ([], 1.0)
    # Ya tenía su fila de anuncio.
    fake.anuncios_por_id.assert_not_called()


def test_el_pasaje_viaja_troceado_y_el_fragmento_entero_aparte(fake: MagicMock) -> None:
    _solo_en_el_pliego(fake)

    (hit,) = _buscar("baja temeraria").hits

    assert hit["pasaje"] == {
        "documento_id": 7,
        "tipo": "legal",
        "filename": "PCAP.pdf",
        "page_number": 14,
        "tramos": _tramos("se considerará ", "*baja*", " ", "*temeraria*"),
    }
    assert hit["chunks"] == [_CHUNK]


def test_un_extracto_sin_coincidencia_no_se_ensena(fake: MagicMock) -> None:
    """``ts_headline`` devuelve el arranque del texto si nada casa."""
    fake.anuncios_por_terminos.return_value = [_anuncio("A", extracto="Id licitación: 5781")]

    (hit,) = _buscar("licencias sap").hits

    assert hit["extracto"] == []
    assert hit["titulo_tramos"] == _tramos("Título ", "*A*")


def test_un_expediente_del_indice_que_ya_no_existe_no_se_inventa(fake: MagicMock) -> None:
    fake.licitaciones_con_pasaje.return_value = [("FANTASMA", 1)]
    assert _buscar("baja temeraria").hits == []


def test_si_la_consulta_de_pasajes_falla_responden_los_anuncios(fake: MagicMock) -> None:
    fake.anuncios_por_terminos.return_value = [_anuncio("A")]
    fake.licitaciones_con_pasaje.side_effect = RuntimeError("documento_chunks no existe")

    resultado = _buscar("licencias sap")

    assert (resultado.fuente, _ids(resultado)) == (FUENTE_TEXTO, ["A"])


def test_si_falla_el_extracto_del_pasaje_el_resultado_sigue(fake: MagicMock) -> None:
    _solo_en_el_pliego(fake)
    fake.mejores_pasajes.side_effect = RuntimeError("timeout")

    (hit,) = _buscar("baja temeraria").hits

    assert (hit["coincide_en"], hit["pasaje"]) == (["pliego"], None)


def test_las_paginas_solo_de_los_primeros_y_su_fallo_no_tumba_la_lista(fake: MagicMock) -> None:
    hits: list[Any] = [{"id_externo": "A", "coincide_en": ["anuncio"]}]
    hits += [{"id_externo": f"P{n}", "coincide_en": ["pliego"]} for n in range(7)]
    consulta, _ = preparar("baja temeraria")
    busqueda.pliegos_por_paginas(hits, consulta)
    assert fake.paginas_de_pliegos.call_args.args[0] == ["P0", "P1", "P2", "P3", "P4"]
    fake.paginas_de_pliegos.side_effect = RuntimeError("timeout")
    assert busqueda.pliegos_por_paginas(hits, consulta) == []


def test_un_fallo_en_los_anuncios_si_se_propaga(fake: MagicMock) -> None:
    """La ruta lo convierte en 503: una búsqueda rota no es «sin resultados»."""
    fake.anuncios_por_terminos.side_effect = RuntimeError("bd caída")
    with pytest.raises(RuntimeError):
        _buscar("licencias sap")


def test_con_operadores_va_la_expresion_entera(fake: MagicMock) -> None:
    anuncio = _anuncio("A", rank=0.3)
    del anuncio["cobertura"], anuncio["n_terminos"]
    fake.anuncios_por_expresion.return_value = [anuncio]

    (hit,) = _buscar('"gestión documental" -obra').hits

    fake.anuncios_por_terminos.assert_not_called()
    assert fake.anuncios_por_expresion.call_args.args[0] == '"gestión documental" -obra'
    pasajes = fake.licitaciones_con_pasaje.call_args
    assert pasajes.args[0] == '"gestión documental" -obra'
    assert pasajes.kwargs["expresion"] is True
    assert (hit["coincide_en"], hit["score"]) == (["anuncio"], 1.0)


def test_una_expresion_sin_resultados_no_degrada_a_subcadena(fake: MagicMock) -> None:
    """Quien escribe comillas pide exactamente eso."""
    resultado = _buscar('"frase exacta"')

    assert (resultado.hits, resultado.fuente) == ([], FUENTE_TEXTO)
    fake.anuncios_literales.assert_not_called()


def test_sin_resultados_de_texto_cae_a_subcadena(fake: MagicMock) -> None:
    fake.anuncios_literales.return_value = [_anuncio("L", cobertura=1, ausentes=["ofici"])]

    resultado = _buscar("scensore ofici")

    assert resultado.fuente == FUENTE_LITERAL
    (hit,) = resultado.hits
    assert (hit["terminos_ausentes"], hit["score"], hit["titulo_tramos"]) == (["ofici"], 0.5, [])
    assert fake.anuncios_literales.call_args.args[0] == ("scensore", "ofici")


@pytest.mark.parametrize(
    ("q", "total"),
    [
        ("licitaciones abiertas en Madrid", 41),
        # Sin ámbito sería contar el corpus entero.
        ("las más recientes", None),
    ],
)
def test_solo_filtros_devuelve_lo_reciente_del_ambito(
    fake: MagicMock, q: str, total: int | None
) -> None:
    fake.anuncios_del_ambito.return_value = [_anuncio("R")]

    resultado = _buscar(q)

    assert (resultado.fuente, resultado.total) == (FUENTE_FILTROS, total)
    assert set(_llamadas(fake)) <= {"anuncios_del_ambito", "contar_del_ambito"}
    assert fake.anuncios_del_ambito.call_args.kwargs["orden"] == "recientes"
    (hit,) = resultado.hits
    assert (hit["score"], hit["coincide_en"]) == (0.0, [])


def test_sin_texto_ni_ambito_no_se_consulta_nada(fake: MagicMock) -> None:
    assert _buscar("de la").hits == []
    assert _llamadas(fake) == []


def test_recientes_llega_al_repositorio(fake: MagicMock) -> None:
    _buscar("últimas de oracle")

    llamada = fake.anuncios_por_terminos.call_args
    assert llamada.args == (("oracle",), Ambito())
    assert llamada.kwargs["orden"] == "recientes"


def test_el_total_es_el_de_los_que_lo_tienen_todo(fake: MagicMock) -> None:
    fake.anuncios_por_terminos.return_value = [
        _anuncio("A", total=522),
        _anuncio("P", cobertura=1, total=522),
    ]
    assert _buscar("mantenimiento sap").total == 522


@pytest.mark.parametrize(
    ("orden", "esperado"),
    [
        ("importe", ["P-CARO", "P-BARATO", "P-SIN"]),
        ("recientes", ["P-SIN", "P-BARATO", "P-CARO"]),
        # Lo vencido, detrás de lo que aún se puede presentar.
        ("plazo", ["P-BARATO", "P-CARO", "P-SIN"]),
    ],
)
def test_otro_orden_ordena_tambien_lo_que_llega_por_el_pliego(
    fake: MagicMock, orden: str, esperado: list[str]
) -> None:
    fake.anuncios_por_terminos.return_value = [_anuncio("A")]
    fake.licitaciones_con_pasaje.return_value = [("P-SIN", 9), ("P-BARATO", 5), ("P-CARO", 1)]
    filas = {
        "P-CARO": (900.0, "2024-01-01", "2098-01-01"),
        "P-BARATO": (100.0, "2025-01-01", "2097-01-01"),
        "P-SIN": (None, "2026-01-01", "2020-01-01"),
    }
    fake.anuncios_por_id.return_value = {
        i: {"id_externo": i, "importe": imp, "fecha_publicacion": pub, "fecha_limite": lim}
        for i, (imp, pub, lim) in filas.items()
    }

    assert _ids(_buscar("baja temeraria", orden=orden)) == ["A", *esperado]


def _contexto(q: str) -> list[dict[str, Any]]:
    return documentos_de_contexto(_buscar(q).hits, preparar(q)[0])


def test_al_modelo_solo_viaja_el_expediente_y_su_fragmento(fake: MagicMock) -> None:
    fake.anuncios_por_terminos.return_value = [_anuncio("A")]
    fake.licitaciones_con_pasaje.return_value = [("A", 1)]
    fake.mejores_pasajes.return_value = {"A": _fragmento("A")}

    (doc,) = _contexto("baja temeraria")

    assert doc["id_externo"] == "A"
    assert doc["chunks"][0]["texto"] == "texto entero del fragmento"
    assert not {"score", "coincide_en", "titulo_tramos", "extracto", "pasaje"} & set(doc)
    # Ya tenía su pasaje: no se pide otro.
    fake.pasajes_de_contexto.assert_not_called()


def test_lo_que_caso_por_el_anuncio_lleva_tambien_su_pliego(fake: MagicMock) -> None:
    fake.anuncios_por_terminos.return_value = [_anuncio("A")]
    fake.pasajes_de_contexto.return_value = {"A": _fragmento("A", extracto=None)}

    (doc,) = _contexto("licencias sap")

    assert doc["chunks"] == [_CHUNK]
    assert fake.pasajes_de_contexto.call_args.args[:2] == (["A"], ("licencias", "sap"))


@pytest.mark.parametrize("fallo", [None, RuntimeError("timeout")], ids=["sin-pliego", "falla"])
def test_sin_fragmentos_no_hay_clave_chunks(fake: MagicMock, fallo: Exception | None) -> None:
    """``_fuentes_documentos`` de ``/ask`` emite el evento si la clave tiene algo."""
    fake.anuncios_por_terminos.return_value = [_anuncio("A")]
    fake.pasajes_de_contexto.side_effect = fallo

    (doc,) = _contexto("licencias sap")

    assert doc["id_externo"] == "A"
    assert "chunks" not in doc


def test_el_pliego_entra_mientras_cabe_y_en_el_orden_de_la_lista(fake: MagicMock) -> None:
    """``build_context_block`` corta en el techo: un fragmento de más en el
    primero dejaba fuera del bloque al último."""
    libre = busqueda._presupuesto_de_pliego(3)
    largos = {"A": libre // 2 - busqueda._CABECERA_FRAGMENTO, "B": libre, "C": 10}
    fake.anuncios_por_terminos.return_value = [_anuncio(i) for i in largos]
    fake.pasajes_de_contexto.return_value = {
        i: _fragmento(i, texto="x" * largo) for i, largo in largos.items()
    }

    assert [d["id_externo"] for d in _contexto("licencias sap") if d.get("chunks")] == ["A", "C"]


@pytest.fixture
def conexion(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Una conexión sin filas; ``execute.call_args`` es lo que se le pidió."""
    conn = MagicMock()
    conn.execute.return_value.description = ()
    conn.execute.return_value.fetchall.return_value = []

    @contextmanager
    def _connect_read() -> Any:
        yield conn

    monkeypatch.setattr(repo, "connect_read", _connect_read)
    return conn


def _emitido(conexion: MagicMock) -> tuple[str, list[Any]]:
    """``(sql, parámetros)``, con un marcador por parámetro."""
    sql, params = conexion.execute.call_args.args
    assert sql.count("%s") == len(params), sql
    return sql, list(params)


@pytest.mark.parametrize(
    "consultar",
    [
        lambda: repo.anuncios_por_terminos(
            ["instalacion", "solar"], _COMPLETO, limit=7, acentuadas=["instalación"]
        ),
        lambda: repo.anuncios_por_expresion('"gestión documental"', _COMPLETO, limit=7),
        lambda: repo.licitaciones_con_pasaje("baja temeraria", _COMPLETO, limit=9),
        lambda: repo.licitaciones_con_pasaje(
            "instalacion", _COMPLETO, acentuado="instalación", limit=9
        ),
        lambda: repo.anuncios_literales(["Renovación", "50%", "ab"], _COMPLETO, limit=5),
        lambda: repo.anuncios_del_ambito(_COMPLETO, limit=5),
    ],
    ids=["terminos", "expresion", "pasaje", "pasaje-con-tilde", "literales", "ambito"],
)
def test_cada_consulta_lleva_el_ambito_y_un_parametro_por_marcador(
    conexion: MagicMock, consultar: Callable[[], Any]
) -> None:
    consultar()

    sql, _ = _emitido(conexion)
    clausulas, _ = _COMPLETO.sql("l")
    assert [c for c in clausulas if c not in sql] == []


def test_anuncios_por_terminos_materializa_y_acota_dentro(conexion: MagicMock) -> None:
    """Sin ``MATERIALIZED``, Postgres incrusta los pesos en una subconsulta por
    candidato: con 8.000, de 89 ms a caducar a los 30 s."""
    repo.anuncios_por_terminos(["instalacion", "solar"], _COMPLETO, limit=7, acentuadas=["ó"])

    sql, params = _emitido(conexion)
    sin_materializar = [
        cte
        for cte in ("terminos", "consulta", "cand", "frecuencia", "pesos")
        if f"{cte} AS MATERIALIZED (" not in sql
    ]
    assert sin_materializar == []
    assert sql.index("l.ccaa IN") < sql.index("LIMIT")
    assert 7 in params
    # La forma acentuada va alineada con su término; sin ella, ``""``.
    assert params[:2] == [["instalacion", "solar"], ["ó", ""]]


def test_por_recientes_lo_que_no_tiene_fecha_va_al_final(conexion: MagicMock) -> None:
    repo.anuncios_por_terminos(["oracle"], Ambito(), limit=5, orden="recientes")
    assert "clave DESC NULLS LAST" in _emitido(conexion)[0]


def test_los_pasajes_sin_ambito_no_unen_licitaciones_antes_de_agrupar(conexion: MagicMock) -> None:
    """El estado para desempatar se lee después, sobre los expedientes agrupados."""
    repo.licitaciones_con_pasaje("baja temeraria", Ambito(), expresion=True, limit=9)

    sql, params = _emitido(conexion)
    assert "JOIN licitaciones l " not in sql
    assert sql.index("GROUP BY") < sql.index("JOIN licitaciones v")
    assert "websearch_to_tsquery" in sql
    assert params[-2:] == [2000, 9]


def test_pasajes_de_contexto_pasa_las_dos_formas_de_cada_termino(conexion: MagicMock) -> None:
    repo.pasajes_de_contexto(["A", "B"], ["instalacion", "solar"], ["instalación", ""])
    assert _emitido(conexion)[1] == [["instalacion", "solar"], ["instalación", ""], ["A", "B"]]


def test_mejores_pasajes_extracta_una_vez_por_expediente(conexion: MagicMock) -> None:
    repo.mejores_pasajes(["A", "B"], "instalacion", acentuado="instalación")

    sql, params = _emitido(conexion)
    assert params[0] == ["A", "B"]
    assert params.count("instalación") == 3
    assert sql.index("DISTINCT ON") < sql.index("ts_headline")


def test_anuncios_literales_usa_el_indice_trigram(conexion: MagicMock) -> None:
    """Plegado, con los comodines escapados y sin el término de dos letras."""
    repo.anuncios_literales(["Renovación", "50%", "ab"], Ambito(), limit=5)

    sql, params = _emitido(conexion)
    assert "%renovacion%" in params
    assert "%50\\%%" in params
    assert "%ab%" not in params
    assert fold_expr("l.descripcion") in sql


def test_anuncios_del_ambito_ordena_como_recorre_el_indice(conexion: MagicMock) -> None:
    """``DESC NULLS LAST`` no lo sirve ``idx_fecha_pub``: ordenaba la tabla entera."""
    repo.anuncios_del_ambito(Ambito(), limit=5)

    sql, params = _emitido(conexion)
    assert "WHERE l.fecha_publicacion IS NOT NULL" in sql
    assert "ORDER BY l.fecha_publicacion DESC, l.id_externo" in sql
    assert "NULLS LAST" not in sql
    assert params == [5]


@pytest.mark.parametrize(
    ("consultar", "vacio"),
    [
        (lambda: repo.anuncios_por_terminos([], _COMPLETO, limit=5), []),
        (lambda: repo.anuncios_literales(["ab", "x"], Ambito(), limit=5), []),
        (lambda: repo.pasajes_de_contexto([], ["x"]), {}),
        (lambda: repo.mejores_pasajes([], "baja"), {}),
    ],
    ids=["terminos", "literales", "contexto", "mejores"],
)
def test_sin_nada_que_buscar_no_se_consulta(
    conexion: MagicMock, consultar: Callable[[], Any], vacio: Any
) -> None:
    assert consultar() == vacio
    conexion.execute.assert_not_called()
