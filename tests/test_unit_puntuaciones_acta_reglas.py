"""Reglas puras de las puntuaciones del acta (``services/puntuaciones_acta_reglas``)."""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.documentos import PaginaConCita
from db.repositories.puntuaciones_acta import PuntuacionNueva
from scraper.codice_parser import parse_document_references
from services.normalization import normalize_company
from services.puntuaciones_acta_reglas import (
    CriterioCalculo,
    FilaActa,
    FilaCalculo,
    LoteActa,
    RespuestaActa,
    diferencia,
    es_precio_de,
    fila_ganadora,
    fila_propia,
    filas_validadas,
    motivo_sugerido,
    normalizar_lote,
    prioridad_de_acta,
    seleccionar_paginas,
)
from tests.actas_comun import CITA_ASAP, adelante_y_asap, fila_del_modelo, paginas
from tests.codice_comun import entry_real


def _criterio(lote: str | None, descripcion: str, es_precio: bool) -> dict[str, object]:
    return {"lote_numero": lote, "descripcion": descripcion, "es_precio": es_precio}


#: Criterios del pliego del expediente de Astillero (la descripción es la del acta).
_PLIEGO = [
    *(_criterio(lote, "Oferta económica", True) for lote in ("1", "2")),
    *(_criterio(lote, "Informe técnico", False) for lote in ("1", "2")),
    *(_criterio(lote, "Tiempo de respuesta", False) for lote in ("1", "2")),
    _criterio("2", "Capacidad adicional", False),
]


@pytest.mark.parametrize(
    ("raw", "esperado"),
    [
        ("Lote 1", "1"),
        ("LOTE Nº 1", "1"),
        ("lote n.º 2", "2"),
        ("1", "1"),
        (None, None),
        ("", None),
        ("Único", None),
        # Una cifra con texto detrás podría ser otro lote: mejor sin lote que con el equivocado.
        ("Lote 1 y 2", None),
        # El descriptor que el acta pone tras el número no cambia de lote...
        ("LOTE 1: Servicio de limpieza", "1"),
        ("Lote 1 - Suministro", "1"),
        ("Lote 1\u2013Suministro", "1"),
        ("Lote 1 (Servicio)", "1"),
        ("Lote 1.", "1"),
        ("Lote nº 2: Correo electrónico", "2"),
        # ...y los ceros a la izquierda tampoco: el pliego guarda «1».
        ("Lote 01", "1"),
        ("01", "1"),
        # Lo que no es un solo número de lote sigue sin lote.
        ("Lote 1.5", None),
        ("Lotes 1-2", None),
        ("1-2", None),
        ("Lote A", None),
    ],
)
def test_normalizar_lote(raw: str | None, esperado: str | None) -> None:
    assert normalizar_lote(raw) == esperado


def test_la_respuesta_tolera_como_escribe_el_modelo() -> None:
    """Coma decimal, «n/d», lote numérico, campos de más y un null no invalidan la respuesta."""
    fila = {
        "licitador": "A",
        "criterios": [
            {"nombre": "Precio", "puntos": "18,50", "maximo": "65"},
            {"nombre": "Plazo", "puntos": 7, "maximo": None},
            {"nombre": "Memoria", "puntos": "12'5", "maximo": "20"},
        ],
        "total": "n/d",
        "excluida": None,
        "cita": "x",
        "pagina": 1,
        "documento_id": 1,
    }
    respuesta = RespuestaActa.model_validate(
        {"lotes": [{"lote": 2, "comentario": "x", "filas": [fila]}]}
    )
    (lote,) = respuesta.lotes
    (leida,) = lote.filas
    assert lote.lote == "2"
    leidos = [(c.puntos, c.maximo) for c in leida.criterios]
    assert leidos == [(18.5, 65.0), (7.0, None), (12.5, 20.0)]
    assert leida.total is None
    assert leida.excluida is False


_MEJORAS_POR_LOTE = [
    _criterio(None, "Mejoras", False),
    _criterio("1", "Mejoras", True),
    _criterio("2", "Plazo de entrega", True),
]


@pytest.mark.parametrize(
    ("nombre", "pliego", "lote", "esperado"),
    [
        # Casa sin tildes ni mayúsculas y manda el pliego, aunque el nombre huela a precio.
        ("OFERTA ECONOMICA (sobre 65 puntos)", _PLIEGO, "1", True),
        ("Informe técnico", _PLIEGO, "1", False),
        ("Baja de plazo", [_criterio(None, "Baja de plazo", False)], None, False),
        # El lote manda sobre el expediente, y los otros lotes no cuentan.
        ("Mejoras", _MEJORAS_POR_LOTE, "1", True),
        ("Mejoras", _MEJORAS_POR_LOTE, "3", False),
        ("Plazo de entrega", _MEJORAS_POR_LOTE, "1", None),
        # Dos letras están contenidas en casi todo y no identifican un criterio.
        ("Plazo de entrega", [_criterio(None, "de", False)], None, None),
        ("ec", _PLIEGO, "1", None),
        ("Mejoras técnicas", [_criterio(None, "Mejoras", False)], None, False),
        # Sin pliego decide el nombre, y si no lo delata no se inventa.
        ("Oferta económica (sobre 65 puntos)", [], "1", True),
        ("Precio", [], None, True),
        ("Baja sobre el tipo de licitación", [], None, True),
        ("Mejoras", [], "1", None),
        ("Informe técnico", [], "1", None),
        ("Mejoras", _PLIEGO, "1", None),
    ],
)
def test_es_precio_de(
    nombre: str, pliego: list[dict[str, object]], lote: str | None, esperado: bool | None
) -> None:
    assert es_precio_de(nombre, pliego, lote) is esperado


# Sin nombres basta la cabecera, aunque el PDF parta «(sobre 30 \npuntos)» en dos líneas.
@pytest.mark.parametrize("nombres", [["Oferta económica", "Informe técnico"], []], ids=len)
def test_seleccionar_paginas_del_acta_real(nombres: list[str]) -> None:
    elegidas = seleccionar_paginas(paginas(), nombres)
    assert [p["page_number"] for p in elegidas] == [2, 3]
    assert "44,54" in str(elegidas[0]["texto"])


def test_seleccionar_paginas_respeta_el_tope_y_el_orden() -> None:
    relleno = "Puntuación total, sobre 30 puntos. "
    muchas: list[Any] = [
        {"documento_id": 2, "page_number": n, "texto": relleno} for n in range(15, 0, -1)
    ]
    # La que más puntúa está al final y tiene que sobrevivir al recorte.
    muchas.append({"documento_id": 1, "page_number": 9, "texto": relleno + "Oferta económica"})
    elegidas = seleccionar_paginas(muchas, ["Oferta económica"])
    claves = [(p["documento_id"], p["page_number"]) for p in elegidas]
    assert claves == [(1, 9), *((2, n) for n in range(1, 12))]


@pytest.mark.parametrize(
    ("documento", "esperada"),
    [
        ({"filename": "Acta del órgano de asistencia"}, 0),
        ({"filename": "ACTA_MESA_2026.pdf"}, 0),
        ({"filename": "Actas de apertura.pdf"}, 0),
        ({"filename": "Informe de valoración"}, 0),
        ({"filename": "Informe de criterios AUTOMÁTICOS.pdf"}, 0),
        # Resoluciones: dicen a quién y no cuántos puntos sacó cada uno.
        ({"filename": "Adjudicación definitiva 0027"}, 1),
        ({"filename": "Adjudicación provisional 0027"}, 1),
        ({"filename": "Propuesta de adjudicación.pdf"}, 1),
        # «acta» pegada a una letra por delante no es la palabra.
        ({"filename": "Informe exactas.pdf"}, 1),
        ({"filename": ""}, 1),
        ({"filename": None}, 1),
        ({}, 1),
        (
            {
                "filename": "Acta de la mesa",
                "uri": "https://contrataciondelestado.es/wps/wcm/connect/PLACE_es/x/acta.pdf",
            },
            2,
        ),
    ],
)
def test_prioridad_de_acta_por_nombre_de_fichero(
    documento: dict[str, object], esperada: int
) -> None:
    assert prioridad_de_acta(documento) == esperada


def test_prioridad_de_acta_deja_fuera_las_resoluciones_del_expediente_real() -> None:
    """Con el tope de 3 descargas, de sus 6 documentos de acta no entra ninguna adjudicación."""
    referencias = parse_document_references(entry_real("13_criterios_sin_escala_deducible.xml"))
    documentos = [{"filename": ref.filename} for ref in referencias if ref.tipo == "acta"]
    assert len(documentos) == 6

    # Estable: dentro de cada prioridad manda el orden de la lista.
    assert [d["filename"] for d in sorted(documentos, key=prioridad_de_acta)[:3]] == [
        "Acta del órgano de asistencia",
        "Informe de valoración",
        "Acta del órgano de asistencia",
    ]


_LOTE_2 = {
    "Informe técnico": "10",
    "Tiempo de respuesta": "5",
    "Capacidad adicional": "5",
    "Oferta económica": "80",
}
#: Filas del lote 1 (4 por licitador y 1 por la excluida) y del 2 (5 por licitador).
_FILAS_1, _FILAS_2 = 4 * 3 + 1, 5 * 2


@pytest.fixture
def respuesta() -> RespuestaActa:
    """Lo que un modelo leería de las tablas de las páginas 2 y 3, escrito a mano."""
    lote1 = [
        *adelante_y_asap(),
        fila_del_modelo(
            "IT DIGITAL S.L.", "IT DIGITAL S.L. excluida   0", [], "0", maximos={}, excluida=True
        ),
        fila_del_modelo(
            "POLARIS INFORMÁTICA Y COMUNICACIONES S.A.",
            "POLARIS INFORMÁTICA Y \nCOMUNICACIONES S.A. 30 5 50,91 85,91",
            ["30", "5", "50,91"],
            "85,91",
        ),
    ]
    lote2 = [
        fila_del_modelo(
            "SOLUCIONES INFORMATICAS DIG SL",
            "SOLUCIONES \nINFORMATICAS DIG \nSL\n8 5 0 48,18 61,18",
            ["8", "5", "0", "48,18"],
            "61,18",
            maximos=_LOTE_2,
            pagina=3,
        ),
        fila_del_modelo(
            "TH WORK 3000 SL",
            "TH WORK 3000 SL 7 5 5 80 97",
            ["7", "5", "5", "80"],
            "97",
            maximos=_LOTE_2,
            pagina=3,
        ),
    ]
    return RespuestaActa.model_validate(
        {"lotes": [{"lote": "LOTE 1", "filas": lote1}, {"lote": "Lote 2", "filas": lote2}]}
    )


def _validar(respuesta: RespuestaActa) -> list[dict[str, Any]]:
    return [dict(f) for f in filas_validadas(respuesta, paginas(), _PLIEGO)]


def _de(filas: list[dict[str, Any]], licitador: str) -> dict[Any, dict[str, Any]]:
    """Las filas de un licitador por criterio (``None``, el total)."""
    return {f["criterio"]: f for f in filas if f["licitador_normalizado"] == licitador}


def test_filas_validadas_acta_real(respuesta: RespuestaActa) -> None:
    filas = _validar(respuesta)

    assert len(filas) == _FILAS_1 + _FILAS_2
    assert {(f["lote_numero"], f["licitador_normalizado"]) for f in filas} == {
        ("1", "ADELANTE SERVICIOS INFORMATICOS"),
        ("1", "ASAP GLOBAL SOLUTION"),
        ("1", "IT DIGITAL"),
        ("1", "POLARIS INFORMATICA Y COMUNICACIONES"),
        ("2", "SOLUCIONES INFORMATICAS DIG"),
        ("2", "TH WORK 3000"),
    }

    asap = _de(filas, "ASAP GLOBAL SOLUTION")
    assert {k: (v["puntos"], v["puntos_max"], v["es_precio"]) for k, v in asap.items()} == {
        "Informe técnico": (30.0, 30.0, False),
        "Tiempo de respuesta": (5.0, 5.0, False),
        "Oferta económica": (65.0, 65.0, True),
        None: (100.0, None, None),
    }
    assert asap[None]["licitador_nombre"] == "ASAP GLOBAL SOLUTION S.L."
    assert all(
        (v["documento_id"], v["pagina"], v["cita"], v["excluida"]) == (1, 2, CITA_ASAP, False)
        for v in asap.values()
    )

    adelante = _de(filas, "ADELANTE SERVICIOS INFORMATICOS")
    assert adelante[None]["licitador_nombre"] == "ADELANTE SERVICIOS INFORMÁTICOS S.L."
    assert adelante["Oferta económica"]["puntos"] == 44.54

    # La excluida no trae criterios: solo su total.
    it_digital = _de(filas, "IT DIGITAL")
    assert list(it_digital) == [None]
    assert (it_digital[None]["puntos"], it_digital[None]["excluida"]) == (0.0, True)

    th_work = _de(filas, "TH WORK 3000")
    assert {k: (v["puntos"], v["es_precio"]) for k, v in th_work.items()} == {
        "Informe técnico": (7.0, False),
        "Tiempo de respuesta": (5.0, False),
        "Capacidad adicional": (5.0, False),
        "Oferta económica": (80.0, True),
        None: (97.0, None),
    }
    assert {v["pagina"] for v in th_work.values()} == {3}


@pytest.mark.parametrize(
    "cambio",
    [
        {"cita": ""},
        {"licitador": "S.L."},  # no deja nombre al normalizar
        {"licitador": "EMPRESA QUE NO CONSTA S.L."},
        # Un nombre corto está dentro de otras palabras («SOLUTION»).
        {"licitador": "LUT S.L."},
    ],
    ids=["sin_cita", "sin_nombre", "no_consta", "corto"],
)
def test_filas_validadas_descarta_solo_al_licitador_que_no_se_sostiene(
    respuesta: RespuestaActa, cambio: dict[str, str]
) -> None:
    asap = respuesta.lotes[0].filas[1]
    respuesta.lotes[0].filas[1] = asap.model_copy(update=cambio)

    filas = _validar(respuesta)

    nombre = cambio.get("licitador", asap.licitador)
    assert nombre not in {f["licitador_nombre"] for f in filas}
    assert len(filas) == _FILAS_1 + _FILAS_2 - 4


@pytest.mark.parametrize(
    "cita",
    ["ASAP GLOBAL SOLUTION S.L. 30 5 70 105", "   ", "x" * 700],
    ids=["inventada", "blancos", "larguisima"],
)
def test_quien_consta_en_el_acta_se_queda_con_la_linea_que_lo_nombra(
    respuesta: RespuestaActa, cita: str
) -> None:
    """Una cita que no es literal no borra a quien se presentó: se cita su línea del acta."""
    respuesta.lotes[0].filas[1].cita = cita
    respuesta.lotes[0].filas[1].total = 105
    asap = _de(_validar(respuesta), "ASAP GLOBAL SOLUTION")
    assert asap[None]["cita"] == CITA_ASAP
    assert (asap[None]["puntos"], asap["Informe técnico"]["puntos"]) == (None, 30.0)


@pytest.mark.parametrize("total", [45, 565], ids=["otro", "dos_cifras_juntas"])
def test_un_total_que_la_cita_no_trae_queda_vacio(respuesta: RespuestaActa, total: float) -> None:
    """«5 65» de la fila no es un 565."""
    respuesta.lotes[0].filas[1].total = total
    assert _de(_validar(respuesta), "ASAP GLOBAL SOLUTION")[None]["puntos"] is None


def test_la_cita_de_otro_licitador_no_le_da_sus_puntos(respuesta: RespuestaActa) -> None:
    adelante = respuesta.lotes[0].filas[0]
    adelante.cita, adelante.total = CITA_ASAP, 100
    del respuesta.lotes[0].filas[1]
    fila = _de(_validar(respuesta), "ADELANTE SERVICIOS INFORMATICOS")[None]
    assert fila["puntos"] is None
    assert fila["cita"].startswith("ADELANTE SERVICIOS INFORMÁTICOS S.L.")


def _acta(texto: str, **fila: object) -> list[PuntuacionNueva]:
    """Las filas de un acta de una página con un solo licitador propuesto."""
    respuesta = {"lotes": [{"lote": None, "filas": [{"pagina": 1, "documento_id": 7, **fila}]}]}
    pagina: PaginaConCita = {"documento_id": 7, "page_number": 1, "texto": texto}
    return filas_validadas(RespuestaActa.model_validate(respuesta), [pagina], [])


@pytest.mark.parametrize(
    ("dice", "oferta", "esperada"),
    [
        ("33.743,34 €", "33743.34", 33743.34),
        ("33.743,34 €", "33.743,34 €", 33743.34),
        # En un importe, tres cifras tras el punto son miles.
        ("71.500 €", "71.500", 71500.0),
        ("71.500 €", 71.5, None),
        ("33.743,34 €", 40829.44, None),  # la ha calculado con IVA
        ("33.743,34 €", 0, None),
    ],
)
def test_la_oferta_solo_vale_si_esta_en_la_cita(
    dice: str, oferta: object, esperada: float | None
) -> None:
    texto = f"NORTE SISTEMAS, S.A. {dice} 82,20"
    filas = _acta(texto, licitador="Norte Sistemas SA", cita=texto, total=82.2, oferta=oferta)
    assert [(f["puntos"], f["oferta"]) for f in filas] == [(82.2, esperada)]


def test_una_cita_a_trozos_conserva_solo_los_que_estan_en_la_pagina() -> None:
    """El nombre partido en la celda y el total en otra fila, leídos en otro orden."""
    filas = _acta(
        "TOTAL PUNTUACIÓN 95,79 PUNTOS 99,74 PUNTOS\nAURORA VIDA SOCIEDAD\nDE SEGUROS",
        licitador="Aurora Vida Sociedad de Seguros",
        cita="AURORA VIDA SOCIEDAD ... DE SEGUROS ... TOTAL PUNTUACIÓN 95,79 PUNTOS 99,74 PUNTOS"
        " ... Precio ofertado 12.000,00 €",
        total=99.74,
        oferta=12000,
    )
    assert [(f["puntos"], f["oferta"]) for f in filas] == [(99.74, None)]
    assert "Precio ofertado" not in filas[0]["cita"]


def test_una_exclusion_escrita_en_otra_parte_del_acta_vale() -> None:
    texto = (
        "2. UTE NORTE/SUR 67,62 77,45\nSe acuerda excluir a la UTE NORTE/SUR por retirar su oferta"
    )
    filas = _acta(
        texto,
        licitador="UTE Norte/Sur",
        cita="2. UTE NORTE/SUR 67,62 77,45",
        total=77.45,
        excluida=True,
    )
    assert [(f["puntos"], f["excluida"]) for f in filas] == [(77.45, True)]


@pytest.mark.parametrize("dni", ["12345678Z", "12.345.678-Z", "X1234567L", "X-1.234.567-L"])
def test_no_se_guarda_el_dni_de_un_licitador(dni: str) -> None:
    """Ni en la cita ni en el nombre, aunque el modelo los devuelva con él."""
    texto = f"MARÍA EJEMPLO PÉREZ {dni} 70,00"
    (fila,) = _acta(texto, licitador=f"María Ejemplo Pérez {dni}", cita=texto, total=70)
    assert fila["cita"] == "MARÍA EJEMPLO PÉREZ *** 70,00"
    assert (fila["licitador_nombre"], fila["licitador_normalizado"]) == (
        "María Ejemplo Pérez",
        "MARIA EJEMPLO PEREZ",
    )


def test_unos_puntos_que_la_cita_no_trae_quedan_vacios(respuesta: RespuestaActa) -> None:
    respuesta.lotes[0].filas[1].criterios[2].puntos = 12.5
    asap = _de(_validar(respuesta), "ASAP GLOBAL SOLUTION")
    assert {k: v["puntos"] for k, v in asap.items()} == {
        "Informe técnico": 30.0,
        "Tiempo de respuesta": 5.0,
        "Oferta económica": None,
        None: 100.0,
    }


def test_una_exclusion_que_la_cita_no_dice_deja_la_fila_fuera(respuesta: RespuestaActa) -> None:
    """Ni consta excluido ni pasa por admitido, que con 100 puntos sería la ganadora."""
    respuesta.lotes[0].filas[1].excluida = True
    filas = _validar(respuesta)
    assert {f["licitador_normalizado"] for f in filas if f["excluida"]} == {"IT DIGITAL"}
    assert _de(filas, "ASAP GLOBAL SOLUTION") == {}
    assert len(filas) == _FILAS_1 + _FILAS_2 - 4


@pytest.mark.parametrize(
    ("licitador", "texto", "total", "excluida"),
    [
        ("Exclusivas Pérez S.L.", "EXCLUSIVAS PÉREZ, S.L.   10   20   30", "30", False),
        ("Dades Vallès S.L.", "DADES VALLÈS SL: exclosa per no arribar al mínim", None, True),
        ("Norte Sistemas SA", "NORTE SISTEMAS, S.A. No admitida. 0,00", "0", True),
        # El PDF parte el nombre por donde quiere y el total lleva sus decimales.
        ("Informática Levante SL", "INFOR-\nMÁTICA LEVANTE S.L. 40,00 1.050,50", "1050.5", False),
        # El decimal con apóstrofo.
        ("Norte Sistemas SA", "NORTE SISTEMAS, S.A. 12'50 30\u201900 42'50", "42.5", False),
        *(
            ("Norte Sistemas SA", f"NORTE SISTEMAS, S.A. 20,00 {dice}", "20", True)
            for dice in (
                "queda fuera por no alcanzar el umbral",
                "no continúa en el procedimiento",
                "oferta eliminada",
                "no ha superado la fase técnica",
                "no passa a la fase següent",
                "no arriba al llindar",
                "queda fora",
                "non admitida",
                "non supera o limiar",
                "rexeitada",
                "baztertua",
                "ez da onartu",
                "kanpoan geratu da",
                # Con uno o dos auxiliares.
                "no ha sido admitida",
                "no se ha admitido",
                "no resulta\nadmitida",
                "no admitida puntuación máxima 40",
                "no ha estat admesa",
                "no s'ha admès",
                "non foi admitida",
                "non resultou admitida",
                "quedó fuera de la licitación",
                "ha quedado fuera",
                "ha quedat fora",
                "quedou fóra",
                # El mínimo que no se cumple.
                "no cumple el mínimo",
                "no cumple con la puntuación mínima",
                "no cumple los requisitos mínimos",
                "no obtiene la puntuación técnica mínima",
                "no ha obtenido el mínimo exigido",
                "no ha alcanzado la puntuación mínima",
                "no compleix el mínim",
                "no obté la puntuació mínima",
                "non cumpre o mínimo",
                "non obtén a puntuación mínima",
                "ez du gutxieneko puntuazioa lortu",
                "gutxieneko puntuazioa ez du lortu",
                "no cumple los criterios mínimos",
                "no cumple las condiciones mínimas",
                "no reúne los requisitos mínimos",
                "no pasa a la siguiente fase",
                "no accede a la fase 2",
                "no ha pasado a la siguiente fase",
                "no superó el umbral mínimo",
                "no habiendo superado el umbral mínimo",
                "no pasa el umbral",
                "puntuación inferior al umbral mínimo",
                "exclusió",
                "inadmesa",
                "no s'admet",
                "kanporatua",
                "ez du lortu gutxieneko puntuazioa",
                "ez da iritsi gutxieneko puntuaziora",
                "descalificada",
                "no cumple el umbral de puntuación mínima",
                "no obtiene los 25 puntos mínimos",
                "non é admitida",
                "non cumpre cos requisitos mínimos",
                "ez du gutxieneko puntuazioa gainditu",
                # «Máxima» es aquí la cabecera o el tope de la columna de al lado.
                "no supera puntuación máxima 40",
                "no superado máximo 40",
                "no supera el umbral máximo 49",
            )
        ),
        # Nada de esto deja fuera a nadie.
        *(
            ("Norte Sistemas SA", f"NORTE SISTEMAS, S.A. 20,00 {dice}", "20", False)
            for dice in (
                "no quedó fuera de la licitación",
                "no ha quedado fuera",
                "no alcanza la puntuación máxima",
                "no obtiene la puntuación máxima",
                "no obtiene puntos en mejoras",
                "no cumple el plazo de entrega ofertado",
                "no supera el precio máximo",
                "no alcanza los máximos de cada criterio",
                "no accede a la bonificación",
                "no pasa de 20 puntos en precio",
                "no ha sido descalificada",
                "no excluida",
                "Excluida: no",
                "no ha sido rechazada",
                "no llega a la máxima puntuación",
                "non acada a máxima puntuación",
                "no supera el umbral de baja temeraria",
                "no supera el presupuesto de licitación",
                "non alcanza a puntuación máxima",
                "no obtiene puntos puntuación mínima 25",
                "no cumple el plazo mínimo de garantía ofertado",
                "obtiene la puntuación mínima",
                "no ha sido necesario requerirle",
                "gutxieneko puntuazioa lortu du",
            )
        ),
    ],
)
def test_la_cita_vale_como_la_escriba_el_acta(
    licitador: str, texto: str, total: str | None, excluida: bool
) -> None:
    pagina: Any = {"documento_id": 1, "page_number": 2, "texto": f"Puntuaciones\n{texto}\nFin"}

    def validadas(segun_el_modelo: bool) -> list[Any]:
        fila = fila_del_modelo(licitador, texto, [], "0", maximos={}, excluida=segun_el_modelo)
        lotes = [{"lote": None, "filas": [{**fila, "total": total}]}]
        return filas_validadas(RespuestaActa.model_validate({"lotes": lotes}), [pagina], [])

    (guardada,) = validadas(excluida)

    assert guardada["excluida"] is excluida
    assert guardada["puntos"] == (None if total is None else float(total))
    # «Exclusivas» es un nombre: no confirma que el acta la excluya.
    assert len(validadas(True)) == (1 if excluida else 0)


def test_filas_validadas_corrige_la_pagina_de_la_cita(respuesta: RespuestaActa) -> None:
    respuesta.lotes[1].filas[1].pagina = 2  # TH WORK 3000 está en la 3
    th_work = _de(_validar(respuesta), "TH WORK 3000")
    assert {f["pagina"] for f in th_work.values()} == {3}


def test_filas_validadas_deduplica(respuesta: RespuestaActa) -> None:
    """La BD tiene un índice único: una fila o un criterio repetidos desharían la escritura."""
    lote1 = respuesta.lotes[0].filas
    lote1.append(lote1[1].model_copy(deep=True))
    lote1[0].criterios.append(lote1[0].criterios[0].model_copy())
    filas = _validar(respuesta)
    claves = {(f["lote_numero"], f["licitador_normalizado"], f["criterio"]) for f in filas}
    assert len(claves) == len(filas) == _FILAS_1 + _FILAS_2


def test_filas_validadas_lotes_con_descriptor_no_se_funden(respuesta: RespuestaActa) -> None:
    """TH WORK 3000 concursó a los dos lotes, y el acta los titula «LOTE N: descripción»."""
    respuesta.lotes[0].lote = "LOTE 1: Servicio de desarrollo web"
    respuesta.lotes[1].lote = "LOTE 2: Gestión del correo electrónico"
    respuesta.lotes[0].filas.append(
        FilaActa.model_validate(
            fila_del_modelo(
                "TH WORK 3000 SL", "TH WORK 3000 SL 30 5 61,5 96,5", ["30", "5", "61,5"], "96,5"
            )
        )
    )

    filas = _validar(respuesta)

    assert len(filas) == _FILAS_1 + _FILAS_2 + 4
    assert {f["lote_numero"] for f in filas} == {"1", "2"}
    assert {
        (f["lote_numero"], f["criterio"]): f["puntos"]
        for f in filas
        if f["licitador_normalizado"] == "TH WORK 3000"
        and f["criterio"] in (None, "Oferta económica")
    } == {
        ("1", None): 96.5,
        ("2", None): 97.0,
        ("1", "Oferta económica"): 61.5,
        ("2", "Oferta económica"): 80.0,
    }


@pytest.mark.parametrize(
    ("etiquetas", "lotes", "total"),
    [
        (("Lote primero", "Lote 2"), {"2"}, _FILAS_2),
        ((None, "Lote 2"), {"2"}, _FILAS_2),
        ((None, ""), set(), 0),
        # Con un solo lote no hay otro con quien fundirse: se guarda sin lote.
        (("Único",), {None}, _FILAS_1),
        ((None,), {None}, _FILAS_1),
        (("",), {None}, _FILAS_1),
    ],
)
def test_filas_validadas_sin_numero_de_lote_solo_vale_si_es_el_unico(
    respuesta: RespuestaActa,
    etiquetas: tuple[str | None, ...],
    lotes: set[str | None],
    total: int,
) -> None:
    respuesta.lotes = [
        LoteActa(lote=etiqueta, filas=lote.filas)
        for etiqueta, lote in zip(etiquetas, respuesta.lotes, strict=False)
    ]
    filas = _validar(respuesta)
    assert {f["lote_numero"] for f in filas} == lotes
    assert len(filas) == total


_Criterio = tuple[str, float | None, float | None, bool | None]


def _fila(
    licitador: str, total: float | None, *criterios: _Criterio, excluida: bool = False
) -> FilaCalculo:
    return FilaCalculo(
        licitador=licitador,
        licitador_normalizado=normalize_company(licitador) or "",
        total=total,
        excluida=excluida,
        criterios=tuple(CriterioCalculo(*c, documento_id=1, pagina=2, cita="x") for c in criterios),
    )


_CON_EXCLUIDA = [
    _fila("EXCLUIDA S.L.", 100, excluida=True),
    _fila("UNA S.L.", 70),
    _fila("OTRA S.L.", 85),
]
_SIN_TOTALES = [_fila("ADJ S.L.", None), _fila("ADJ NORTE S.L.", None)]


@pytest.mark.parametrize(
    ("filas", "adjudicatarios", "esperado"),
    [
        (
            [_fila("MEJOR S.L.", 95), _fila("ADJUDICATARIA S.L.", 80), _fila("OTRA S.L.", 70)],
            {"ADJUDICATARIA"},
            (1, False),
        ),
        # Si casan varias (una UTE y sus socias) manda el mayor total; sin totales, la primera.
        (
            [
                _fila("ADJ S.L.", 50),
                _fila("OTRA S.L.", 90),
                _fila("ADJ NORTE S.L.", 80),
                _fila("ADJ SUR S.L.", None),
            ],
            {"ADJ", "ADJ NORTE", "ADJ SUR"},
            (2, False),
        ),
        ([_fila("ADJ S.L.", None), _fila("ADJ NORTE S.L.", 10)], {"ADJ", "ADJ NORTE"}, (1, False)),
        (_SIN_TOTALES, {"ADJ", "ADJ NORTE"}, (0, False)),
        # Ninguna casa: la de mayor total que no esté excluida, si hay totales.
        (_CON_EXCLUIDA, {"NADIE QUE CASE"}, (2, True)),
        (_CON_EXCLUIDA, set(), (2, True)),
        # Con una admitida sin total no se sabe cuál es la mayor.
        ([*_CON_EXCLUIDA, _fila("SIN TOTAL S.L.", None)], set(), (None, False)),
        ([], {"X"}, (None, False)),
        (_SIN_TOTALES, set(), (None, False)),
        ([_fila("UNA S.L.", 90, excluida=True)], set(), (None, False)),
    ],
)
def test_fila_ganadora(
    filas: list[FilaCalculo], adjudicatarios: set[str], esperado: tuple[int | None, bool]
) -> None:
    assert fila_ganadora(filas, adjudicatarios) == esperado


@pytest.mark.parametrize(
    ("licitadores", "nombres", "esperada"),
    [
        (["UNA S.L.", "MI EMPRESA S.L."], {"MI EMPRESA"}, 1),
        # Los dos nombres de la organización están en el lote: no se elige.
        (["MI EMPRESA S.L.", "MI EMPRESA NORTE S.L."], {"MI EMPRESA", "MI EMPRESA NORTE"}, None),
        (["UNA S.L."], {"MI EMPRESA"}, None),
        ([], {"MI EMPRESA"}, None),
        (["UNA S.L."], set(), None),
        (["UTE MI EMPRESA - OTRA"], {"MI EMPRESA"}, None),
    ],
)
def test_fila_propia(licitadores: list[str], nombres: set[str], esperada: int | None) -> None:
    assert fila_propia([_fila(nombre, 70) for nombre in licitadores], nombres) == esperada


_PROPIA = _fila("A", 68, ("Precio", 40, 65, True), ("Técnica", 28, 30, False))
_GANADORA = _fila("B", 88.5, ("Precio", 58.5, 65, True), ("Técnica", 30, 30, False))


@pytest.mark.parametrize(
    ("propia", "ganadora", "esperado"),
    [
        (
            _PROPIA,
            _GANADORA,
            [
                ("Precio", -18.5, 65, True),
                ("Técnica", -2, 30, False),
                (None, -20.5, None, None),
            ],
        ),
        # Sin ruido de coma flotante.
        (
            _fila("A", 78.13, ("Precio", 43.13, 65, True)),
            _fila("B", 85.91, ("Precio", 50.91, 65, True)),
            [("Precio", -7.78, 65, True), (None, -7.78, None, None)],
        ),
        # Solo lo que está en las dos: ni «Mejoras», ni «Plazo», ni el total que falta.
        (
            _fila("A", None, ("Precio", 40, 65, True), ("Mejoras", 3, 5, None)),
            _fila("B", 90, ("PRECIO", 58, 65, True), ("Plazo", 5, 5, None)),
            [("Precio", -18, 65, True)],
        ),
        (_fila("A", None), _fila("B", None), []),
    ],
)
def test_diferencia(
    propia: FilaCalculo, ganadora: FilaCalculo, esperado: list[tuple[object, ...]]
) -> None:
    assert [
        (d.criterio, d.diferencia, d.maximo, d.es_precio) for d in diferencia(propia, ganadora)
    ] == esperado


# (Precio, Técnica) de la propia y de la ganadora.
@pytest.mark.parametrize(
    ("propia", "ganadora", "esperado"),
    [
        pytest.param((40, 28), (58.5, 30), "precio", id="precio"),
        pytest.param((55, 20), (58, 30), "tecnica", id="tecnica"),
        pytest.param((55, 25), (60, 30), "tecnica", id="empate"),
        # Gana en todo y no es la adjudicataria: la causa no está en los puntos.
        pytest.param((65, 30), (60, 30), None, id="sin_perdidas"),
    ],
)
def test_motivo_sugerido(
    propia: tuple[float, float], ganadora: tuple[float, float], esperado: str | None
) -> None:
    a, b = (
        _fila("X", 0, ("Precio", precio, 65, True), ("Técnica", tecnica, 30, False))
        for precio, tecnica in (propia, ganadora)
    )
    assert motivo_sugerido(a, b, propia_es_ganadora=False) == esperado


@pytest.mark.parametrize(
    ("propia", "ganadora", "propia_es_ganadora"),
    [
        pytest.param(
            _fila("A", 0, ("Criterio 1", 10, 65, None), ("Criterio 2", 20, 30, None)),
            _fila("B", 0, ("Criterio 1", 60, 65, None), ("Criterio 2", 30, 30, None)),
            False,
            id="sin_saber_cual_es_precio",
        ),
        pytest.param(_PROPIA, _GANADORA, True, id="propia_ganadora"),
        pytest.param(
            _fila("A", 0, ("Precio", 40, 65, True), excluida=True),
            _GANADORA,
            False,
            id="propia_excluida",
        ),
    ],
)
def test_sin_motivo_sugerido(
    propia: FilaCalculo, ganadora: FilaCalculo, propia_es_ganadora: bool
) -> None:
    assert motivo_sugerido(propia, ganadora, propia_es_ganadora=propia_es_ganadora) is None
