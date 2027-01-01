"""El motor de texto del Investigador, ejecutado contra Postgres.

``tests/test_investigador_busqueda.py`` fija la orquestación con el repositorio
sustituido; aquí corre el SQL de ``db/repositories/investigador.py`` de verdad.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from db.repositories import investigador as repo
from db.upsert import Licitacion, upsert_licitaciones
from services.investigador.busqueda import (
    FUENTE_FILTROS,
    FUENTE_LITERAL,
    FUENTE_TEXTO,
    Resultado,
    buscar_por_texto,
    preparar,
)
from services.licitaciones import search_for_ask
from tests.dedupe_comun import marcar
from tests.recorridos import exigir, insertar, sembrar_documento


def _fila(id_externo: str, titulo: str, publicada: str, **campos: Any) -> Licitacion:
    return Licitacion(
        id_externo=id_externo,
        titulo=titulo,
        fecha_publicacion=publicada,
        **{"estado": "PUB", **campos},
    )


def _sembrar_pasajes(licitacion_id: str, *textos: str, **documento: Any) -> int:
    """Un pliego extraído con un fragmento por texto, desde la página 10."""
    documento_id = sembrar_documento(licitacion_id, status="extracted", texto="x", **documento)
    for i, texto in enumerate(textos):
        insertar(
            "documento_chunks",
            documento_id=documento_id,
            chunk_index=i,
            texto=texto,
            page_number=10 + i,
        )
    return documento_id


def _buscar(q: str, top_k: int = 10, **filtros: Any) -> Resultado:
    consulta, ambito = preparar(q, **filtros)
    return buscar_por_texto(consulta, ambito, top_k)


def _ids(resultado: Resultado) -> list[str]:
    return [str(h["id_externo"]) for h in resultado.hits]


def _resaltado(tramos: list[dict[str, Any]]) -> set[str]:
    return {t["texto"].lower() for t in tramos if t["resaltado"]}


@pytest.fixture()
def corpus(tmp_db):
    upsert_licitaciones(
        [
            _fila(
                "A-COMPLETO",
                "Mantenimiento de licencias SAP",
                "2026-03-10",
                descripcion="Renovación y mantenimiento de las licencias SAP del organismo.",
                ccaa="Andalucía",
                importe=800_000.0,
            ),
            _fila(
                "B-ASCENSORES",
                "Mantenimiento de ascensores",
                "2025-06-01",
                descripcion="Servicio de mantenimiento de los ascensores de la sede.",
                ccaa="Madrid",
                estado="ADJ",
                importe=40_000.0,
            ),
            _fila(
                "C-ORACLE",
                "Licencias de base de datos Oracle",
                "2026-05-20",
                descripcion="Suministro de licencias Oracle Database.",
                ccaa="Madrid",
                importe=300_000.0,
            ),
            # Sin comunidad informada: la nombra el texto.
            _fila(
                "D-XUNTA",
                "Soporte SAP para la Xunta de Galicia",
                "2026-01-15",
                descripcion="Soporte funcional SAP.",
            ),
            _fila(
                "E-LIMPIEZA",
                "Servicio de limpieza de edificios",
                "2026-06-01",
                descripcion="Limpieza de oficinas.",
                ccaa="Madrid",
            ),
        ]
    )


def test_el_que_casa_con_todos_va_primero_y_el_resto_dice_que_le_falta(corpus):
    resultado = _buscar("mantenimiento sap")

    assert resultado.fuente == FUENTE_TEXTO
    ids = _ids(resultado)
    assert ids[0] == "A-COMPLETO"
    assert {h["id_externo"]: (h["terminos_ausentes"], h["score"]) for h in resultado.hits} == {
        "A-COMPLETO": ([], 1.0),
        "B-ASCENSORES": (["sap"], 0.5),
        "D-XUNTA": (["mantenimiento"], 0.5),
    }
    assert _ids(_buscar("mantenimiento sap")) == ids  # el orden es estable
    assert _ids(_buscar("mantenimiento sap", top_k=2)) == ids[:2]


def test_dos_formas_de_la_misma_palabra_cuentan_como_una(corpus):
    hits = _buscar("licencia licencias").hits
    assert [(h["terminos_ausentes"], h["score"]) for h in hits] == [([], 1.0)] * 2


def test_el_titulo_y_el_extracto_marcan_lo_que_casa(corpus):
    hit = _buscar("licencias sap").hits[0]

    assert hit["id_externo"] == "A-COMPLETO"
    assert _resaltado(hit["titulo_tramos"]) == {"licencias", "sap"}
    assert "".join(t["texto"] for t in hit["titulo_tramos"]) == hit["titulo"]
    assert _resaltado(hit["extracto"])


@pytest.mark.parametrize(
    ("q", "filtros", "fuente", "ids"),
    [
        (
            "Puedes mirar licitaciones relacionadas con licencia",
            {},
            FUENTE_TEXTO,
            ["A-COMPLETO", "C-ORACLE"],
        ),
        ("mantenimiento", {}, FUENTE_TEXTO, ["A-COMPLETO", "B-ASCENSORES"]),
        ("mantenimiento", {"ccaa": ["Madrid"]}, FUENTE_TEXTO, ["B-ASCENSORES"]),
        ("mantenimiento SAP en Andalucía", {}, FUENTE_TEXTO, ["A-COMPLETO"]),
        # La comunidad de la frase no esconde la fila sin comunidad que la nombra…
        ("soporte SAP en Galicia", {}, FUENTE_TEXTO, ["D-XUNTA"]),
        ("soporte SAP en Galicia y Andalucía", {}, FUENTE_TEXTO, ["A-COMPLETO", "D-XUNTA"]),
        # …y la de la barra no hace excepciones.
        ("soporte SAP", {"ccaa": ["Galicia"]}, FUENTE_LITERAL, []),
        ("licencias de más de 500K", {}, FUENTE_TEXTO, ["A-COMPLETO"]),
        ("licencias de menos de 500.000 €", {}, FUENTE_TEXTO, ["C-ORACLE"]),
        ("mantenimiento sin adjudicar", {}, FUENTE_TEXTO, ["A-COMPLETO"]),
        ("licencias desde 2026 hasta 2026", {}, FUENTE_TEXTO, ["A-COMPLETO", "C-ORACLE"]),
        ("licencias hasta 2025", {}, FUENTE_LITERAL, []),
        ("mantenimiento en 2025", {}, FUENTE_TEXTO, ["B-ASCENSORES"]),
        # Sin interpretar, «Galicia» es un término más y casa con el título.
        ("Galicia", {"interpretar_filtros": False}, FUENTE_TEXTO, ["D-XUNTA"]),
        ('"licencias sap"', {}, FUENTE_TEXTO, ["A-COMPLETO"]),
        ('"sap licencias"', {}, FUENTE_TEXTO, []),
        ("licencias -oracle", {}, FUENTE_TEXTO, ["A-COMPLETO"]),
        # «ascensor» es un lexema de «ascensores»; «scensore» solo es subcadena.
        ("ascensor ofici", {}, FUENTE_TEXTO, ["B-ASCENSORES"]),
        ("scensore", {}, FUENTE_LITERAL, ["B-ASCENSORES"]),
        ("enovacio", {}, FUENTE_LITERAL, ["A-COMPLETO"]),
        ("de la", {}, FUENTE_TEXTO, []),
    ],
)
def test_que_devuelve_cada_frase(corpus, q, filtros, fuente, ids):
    resultado = _buscar(q, **filtros)
    assert (sorted(_ids(resultado)), resultado.fuente) == (ids, fuente)


def test_una_frase_que_son_solo_filtros_devuelve_lo_reciente_del_ambito(corpus):
    resultado = _buscar("licitaciones sin adjudicar en Madrid")

    assert resultado.fuente == FUENTE_FILTROS
    assert _ids(resultado) == ["E-LIMPIEZA", "C-ORACLE"]
    assert resultado.total == 2
    assert all(h["score"] == 0.0 and h["coincide_en"] == [] for h in resultado.hits)


@pytest.mark.parametrize(
    ("q", "fuente", "ids"),
    [
        (
            "¿Cuáles son las licitaciones más recientes?",
            FUENTE_FILTROS,
            ["E-LIMPIEZA", "C-ORACLE"],
        ),
        ("últimas licitaciones de licencias", FUENTE_TEXTO, ["C-ORACLE", "A-COMPLETO"]),
    ],
)
def test_lo_mas_reciente_ordena_por_fecha(corpus, q, fuente, ids):
    resultado = _buscar(q, top_k=2)
    assert (_ids(resultado), resultado.fuente) == (ids, fuente)


def test_un_pasaje_del_pliego_trae_el_expediente_aunque_el_anuncio_no_lo_diga(corpus):
    documento_id = _sembrar_pasajes(
        "E-LIMPIEZA",
        "Se considerará baja temeraria la oferta cuyo porcentaje de baja supere "
        "en 25 unidades la media de las ofertas presentadas.",
    )

    resultado = _buscar("bajada temeraria")

    assert resultado.fuente == FUENTE_TEXTO
    (hit,) = resultado.hits
    assert hit["id_externo"] == "E-LIMPIEZA"
    assert (hit["coincide_en"], hit["terminos_ausentes"], hit["score"]) == (["pliego"], [], 1.0)
    pasaje = hit["pasaje"]
    assert pasaje["documento_id"] == documento_id
    assert (pasaje["tipo"], pasaje["filename"], pasaje["page_number"]) == ("legal", "PCAP.pdf", 10)
    assert "temeraria" in _resaltado(pasaje["tramos"])
    # Lo que cita /ask: el fragmento entero, con su documento.
    assert hit["chunks"][0]["documento_id"] == documento_id
    assert "25 unidades" in hit["chunks"][0]["texto"]
    # El ámbito acota también los pliegos.
    assert _ids(_buscar("baja temeraria", ccaa=["Andalucía"])) == []
    assert _ids(_buscar("baja temeraria", ccaa=["Madrid"])) == ["E-LIMPIEZA"]


def test_el_anuncio_completo_va_antes_que_el_que_solo_casa_en_el_pliego(corpus):
    _sembrar_pasajes("E-LIMPIEZA", "Mantenimiento de las licencias SAP del adjudicatario.")
    assert _ids(_buscar("mantenimiento licencias sap"))[:2] == ["A-COMPLETO", "E-LIMPIEZA"]


def test_un_pasaje_que_solo_tiene_parte_no_cuenta(corpus):
    _sembrar_pasajes("E-LIMPIEZA", "Criterios de valoración y bajas desproporcionadas.")
    assert _ids(_buscar("baja temeraria")) == []


def test_en_que_paginas_del_pliego_aparece(corpus, client, auth):
    administrativo = _sembrar_pasajes(
        "E-LIMPIEZA",
        "Objeto del contrato.",
        "Se considerará baja temeraria la oferta inferior.",
        "La baja se calcula sobre el presupuesto.",
        "Firma.",
    )
    _sembrar_pasajes(
        "E-LIMPIEZA",
        "Prescripciones técnicas de limpieza.",
        tipo="technical",
        uri="https://example.com/ppt.pdf",
    )
    ruta = "/api/v1/search/semantic"
    datos = exigir(client.post(ruta, json={"q": "baja temeraria"}, headers=auth))
    assert datos["pliegos"] == [
        {
            "licitacion_id": "E-LIMPIEZA",
            "documento_id": administrativo,
            "tipo": "legal",
            "filename": "PCAP.pdf",
            "paginas": 13,
            "con_todo": [11],
            "con_parte": [11, 12],
        }
    ]
    exacta = exigir(client.post(ruta, json={"q": '"baja temeraria"'}, headers=auth))
    assert [p["con_todo"] for p in exacta["pliegos"]] == [[11]]
    sin_pliego = exigir(client.post(ruta, json={"q": "licencias oracle"}, headers=auth))
    assert sin_pliego["pliegos"] == []


def test_search_for_ask_usa_el_mismo_motor_y_trae_el_pasaje(corpus):
    _sembrar_pasajes("E-LIMPIEZA", "Se considerará baja temeraria la oferta inferior.")

    (doc,) = search_for_ask("¿Qué licitaciones hablan de baja temeraria?", 5)

    assert doc["id_externo"] == "E-LIMPIEZA"
    assert doc["chunks"][0]["texto"].startswith("Se considerará baja temeraria")
    # Los campos de presentación de la lista no viajan al modelo.
    assert not {"titulo_tramos", "score"} & set(doc)


def test_search_for_ask_acota_como_la_lista_y_lleva_el_fragmento_que_responde(corpus):
    """El fragmento va aunque no tenga **todos** los términos de la pregunta."""
    _sembrar_pasajes(
        "C-ORACLE",
        "Objeto del contrato: suministro.",
        "Las licencias Oracle incluyen soporte de 24 meses.",
    )

    docs = search_for_ask("mantenimiento SAP en Andalucía", 5)
    assert [d["id_externo"] for d in docs] == ["A-COMPLETO"]

    docs = search_for_ask("¿Cuánto soporte incluyen las licencias Oracle?", 5)
    (oracle,) = [d for d in docs if d["id_externo"] == "C-ORACLE"]
    assert [(ch["chunk_index"], ch["page_number"]) for ch in oracle["chunks"]] == [(1, 11)]


def test_sin_terminos_en_el_pliego_va_su_arranque_y_el_acta_no(corpus):
    _sembrar_pasajes(
        "C-ORACLE",
        "Acta de la mesa: licencias Oracle adjudicadas.",
        tipo="acta",
        uri="https://example.com/acta.pdf",
    )
    _sembrar_pasajes("C-ORACLE", "Objeto del contrato: suministro.")

    con_terminos = repo.pasajes_de_contexto(["C-ORACLE"], ["licencias"])["C-ORACLE"]
    assert con_terminos["texto"] == "Objeto del contrato: suministro."
    assert repo.pasajes_de_contexto(["C-ORACLE"], [])["C-ORACLE"]["tipo"] == "legal"
    assert repo.pasajes_de_contexto(["E-LIMPIEZA"], ["licencias"]) == {}


def test_la_ruta_declara_lo_entendido_y_donde_casa(corpus, client, auth):
    datos = exigir(
        client.post(
            "/api/v1/search/semantic", json={"q": "mantenimiento SAP en Andalucía"}, headers=auth
        )
    )

    assert datos["source"] == "fts"
    assert datos["interpretacion"]["ccaa"] == ["Andalucía"]
    assert datos["interpretacion"]["terminos"] == ["mantenimiento", "sap"]
    (hit,) = datos["hits"]
    assert hit["id_externo"] == "A-COMPLETO"
    assert (hit["coincide_en"], hit["estado"]) == (["anuncio"], "PUB")
    assert "chunks" not in hit


@pytest.mark.parametrize(
    ("q", "primero"),
    [
        ("videovigilancia", "Z-ABIERTA"),
        ("grabación cámaras", "Z-ABIERTA"),  # solo en el pliego
        ("las más recientes de videovigilancia", "G-ADJUDICADA"),
    ],
)
def test_a_igual_coincidencia_lo_abierto_va_delante(tmp_db, q, primero):
    upsert_licitaciones(
        [
            # Casa mejor por texto: sin el desempate por vigencia iría primero.
            _fila(
                "G-ADJUDICADA",
                "Videovigilancia: renovación de la videovigilancia",
                "2026-01-10",
                descripcion="Videovigilancia de la sede.",
                estado="ADJ",
            ),
            _fila(
                "Z-ABIERTA",
                "Servicio de seguridad",
                "2025-01-10",
                descripcion="Incluye videovigilancia del aparcamiento.",
            ),
        ]
    )
    for licitacion_id in ("G-ADJUDICADA", "Z-ABIERTA"):
        _sembrar_pasajes(licitacion_id, "Cámaras con grabación de 30 días.")

    ids = _ids(_buscar(q))
    assert (ids[0], sorted(ids)) == (primero, ["G-ADJUDICADA", "Z-ABIERTA"])


@pytest.mark.parametrize(
    ("q", "ids"),
    [
        # Cierra el último día de la ventana, con hora: tiene que entrar.
        ("soporte SAP que cierran esta semana", ["P-SEMANA"]),
        ("soporte SAP que cierran en noviembre", ["P-NOVIEMBRE"]),
        # Sin plazo publicado no pasa un filtro de plazo.
        ("soporte SAP con plazo hasta el 31 de diciembre", ["P-NOVIEMBRE", "P-SEMANA"]),
        ("soporte SAP", ["P-NOVIEMBRE", "P-SEMANA", "P-SIN-PLAZO"]),
        # «01» y «1» son el mismo procedimiento abierto.
        ("soporte SAP por procedimiento abierto", ["P-SEMANA"]),
        ("contratos menores de soporte SAP", ["P-NOVIEMBRE"]),
    ],
)
def test_plazo_y_procedimiento_de_la_frase(tmp_db, q, ids):
    upsert_licitaciones(
        [
            _fila(
                "P-SEMANA",
                "Soporte SAP del ministerio",
                "2026-09-01",
                fecha_limite="2026-10-11T14:00:00",
                procedimiento="01",
            ),
            _fila(
                "P-NOVIEMBRE",
                "Soporte SAP de la consejería",
                "2026-09-15",
                fecha_limite="2026-11-20T14:00:00",
                procedimiento="6",
            ),
            _fila("P-SIN-PLAZO", "Soporte SAP del ayuntamiento", "2026-09-20"),
        ]
    )
    assert sorted(_ids(_buscar(q, hoy=date(2026, 10, 9)))) == ids


def test_un_contrato_publicado_en_dos_fuentes_sale_una_vez(tmp_db):
    ids = ("PLACSP-1", "ted:1-2026", "ted:2-2026")
    upsert_licitaciones(
        [_fila(i, "Servicio de mantenimiento de ascensores", "2026-09-01") for i in ids]
    )
    for licitacion_id in ids[:2]:
        _sembrar_pasajes(licitacion_id, "El mantenimiento de ascensores incluye revisiones.")
    marcar("ted:1-2026", "PLACSP-1", "confirmed")
    marcar("ted:2-2026", "PLACSP-1", "pending")

    # Por términos, por expresión, por subcadena y solo con filtros.
    frases = (
        "mantenimiento de ascensores",
        '"mantenimiento de ascensores"',
        "ascens",
        "las más recientes",
    )
    assert {q: _ids(_buscar(q)) for q in frases} == {q: ["PLACSP-1"] for q in frases}
    consulta, ambito = preparar("revisiones")
    assert repo.licitaciones_con_pasaje(consulta.texto, ambito) == [("PLACSP-1", 1)]
    assert set(repo.anuncios_por_id(ids)) == {"PLACSP-1"}


def test_un_duplicado_rechazado_si_sale(tmp_db):
    """«No es duplicado» lo dijo una persona: la fila vuelve a contar."""
    ids = ["PLACSP-1", "ted:2-2026"]
    upsert_licitaciones([_fila(i, "Mantenimiento de ascensores", "2026-09-01") for i in ids])
    marcar("ted:2-2026", "PLACSP-1", "rejected")
    assert sorted(_ids(_buscar("mantenimiento de ascensores"))) == ids


@pytest.mark.parametrize(
    ("de_quien", "ids"),
    [
        # La clase de órgano casa en otra lengua, y las tildes no cuentan.
        ("del Ayuntamiento de Barcelona", ["O-BCN"]),
        ("del ayuntamiento de valencia", ["O-VLC"]),
        # El calificativo que no se escribe («Provincial») no hace falta.
        ("de la Diputación de Granada", ["O-GRANADA"]),
        ("de la Universidad de Granada", []),  # «Universitario» no es «Universidad»
        ("del Ayuntamiento de Barcelona y del Ayuntamiento de Valencia", ["O-BCN", "O-VLC"]),
    ],
)
def test_el_organo_de_la_frase_filtra_por_las_palabras_de_su_nombre(tmp_db, de_quien, ids):
    organos = {
        "O-BCN": "Ajuntament de Barcelona",
        "O-GRANADA": "Diputación Provincial de Granada",
        "O-VLC": "Junta de Gobierno Local del Ayuntamiento de València",
        "O-HOSPITAL": "Hospital Universitario de Granada",
    }
    upsert_licitaciones(
        [
            _fila(i, "Mantenimiento de alumbrado", "2026-09-01", organo_contratacion=organo)
            for i, organo in organos.items()
        ]
    )
    assert sorted(_ids(_buscar(f"alumbrado {de_quien}"))) == ids


@pytest.mark.parametrize(
    ("q", "id_externo"),
    [
        ("instalacion fotovoltaica", "T-INSTALACION"),
        ("instalación fotovoltaica", "T-INSTALACION"),
        ("energia", "T-ENERGIA"),
        ("depuracion de aguas", "T-PLIEGO"),
    ],
)
def test_sin_la_tilde_se_encuentra_lo_que_si_la_lleva(tmp_db, q, id_externo):
    upsert_licitaciones(
        [
            _fila("T-INSTALACION", "Instalación de placas fotovoltaicas", "2026-09-01"),
            _fila("T-ENERGIA", "Suministro de energía eléctrica", "2026-09-02"),
            _fila("T-PLIEGO", "Obras en el colegio", "2026-09-03"),
        ]
    )
    _sembrar_pasajes("T-PLIEGO", "Incluye la depuración de aguas residuales del centro.")
    assert _ids(_buscar(q)) == [id_externo]
