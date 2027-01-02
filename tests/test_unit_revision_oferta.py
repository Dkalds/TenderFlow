"""El revisor de documentos de la oferta (CU-64): las reglas y la llamada al modelo.

Las frases de los pliegos son redacciones reales. El recorrido con base de datos está
en ``tests/test_escenario_revision_documento.py``.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest

from config import settings
from db.repositories.documentos import PaginaConCita
from services import revision_oferta as revisor
from services import revision_oferta_reglas as reglas
from services.revision_oferta_reglas import Criterio, Material
from shared.dto import CriterioDocumento, HallazgoDocumento, RevisionDocumento
from shared.numeric import importes_con_posicion


def _pagina(texto: str, numero: int = 4) -> PaginaConCita:
    return {
        "documento_id": 9,
        "page_number": numero,
        "texto": texto,
        "start_offset": 1000,
        "ocr": False,
        "filename": "PCAP.pdf",
        "tipo": "legal",
    }


def _material(paginas: list[str], pliego: str = "", **campos: Any) -> Material:
    base: dict[str, Any] = {
        "precio": Decimal("98765.43"),
        "importes_oficiales": [120000.0],
        "criterios_valor": [Criterio("Plan de transición")],
        "criterios_formula": [Criterio("Oferta económica")],
        "hoy": date(2027, 1, 2),
    }
    return Material(
        paginas=paginas, pliego=[_pagina(pliego)] if pliego else [], **{**base, **campos}
    )


def _uno(regla: reglas.Regla) -> HallazgoDocumento:
    hallazgos, _ = regla
    assert len(hallazgos) == 1, hallazgos
    return hallazgos[0]


# ── Posiciones ───────────────────────────────────────────────────────────────


def test_plano_conserva_la_longitud() -> None:
    texto = "Ñandú ﬁnal İ ß ª Ç\nÀrea"
    assert len(reglas.plano(texto)) == len(texto)
    assert reglas.plano(texto).endswith("area")


@pytest.mark.parametrize(
    "hostil",
    [
        "exp" + " " * 2000 + "(",
        "1 (" + " " * 2000,
        "A." * 20_000,
        "98.765,43 € " * 20_000,
    ],
    ids=["expediente", "cantidad", "empresa", "precio repetido"],
)
def test_un_documento_hostil_no_congela_el_proceso(hostil: str) -> None:
    """El worker vive en el proceso de la API: una expresión que se atasca la para entera."""
    de_formula = [Criterio("Garantía, bolsa de horas, formación, SLA, experiencia y plazos")]
    m = _material([hostil], "Pliego.", criterios_formula=de_formula)
    inicio = time.process_time()
    for regla in (reglas.sobre_de_formulas, reglas.restos, reglas.criterios):
        regla(m)
    assert time.process_time() - inicio < 4


@pytest.mark.parametrize("nombre", ["Ayuntamiento de Villa{}. ", "expediente {}/2024 "])
def test_miles_de_nombres_ajenos_no_recorren_el_pliego_miles_de_veces(nombre: str) -> None:
    pliego = "El Ayuntamiento de Soria licita el servicio. " * 20_000
    m = _material(["".join(nombre.format(n) for n in range(30_000))], pliego)
    inicio = time.process_time()
    hallazgos, _ = reglas.restos(m)
    assert time.process_time() - inicio < 6
    assert hallazgos


def test_los_importes_dicen_donde_estan() -> None:
    texto = "Son 1.234,50 € y 30 euros"
    assert [(v, texto[i:f]) for v, i, f in importes_con_posicion(texto)] == [
        (1234.5, "1.234,50 €"),
        (30.0, "30 euros"),
    ]


# ── Extensión ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("frase", "minimo", "maximo"),
    [
        ("La memoria no podrá ser superior a 20 páginas.", 20, 20),
        ("Memoria técnica. Extensión máxima: 350 páginas a una cara", 350, 350),
        ("A memoria terá unha extensión máxima de 50 folios", 50, 100),
        ("La oferta tendrá un máximo de TREINTA (30) PÁGINAS (incluidos portada e índice)", 30, 30),
        ("La proposición técnica no excederá de CIEN (100) páginas", 100, 100),
        ("La memòria tindrà una extensió màxima global vinculant de 20 pàgines", 20, 20),
        ("La proposta tindrà una extensió màxima de 6 cares", 6, 6),
        ("memoria de máximo 10 hojas por ambas caras", 20, 20),
        ("La memoria técnica tendrá una extensión máxima de veinte páginas", 20, 20),
        ("La memoria tendrá 40 páginas como máximo", 40, 40),
    ],
)
def test_lee_el_limite_de_paginas(frase: str, minimo: int, maximo: int) -> None:
    limites, _ = reglas._limites(_material(["x"], frase))
    assert [(limite.minimo, limite.maximo) for limite in limites] == [(minimo, maximo)]


def test_extension_sobre_el_limite_con_su_cita() -> None:
    m = _material(["x"] * 21, "La memoria técnica no podrá superar las 20 páginas.")
    hallazgo = _uno(reglas.extension(m))
    assert hallazgo.gravedad == "puntos"
    assert "21 páginas" in hallazgo.titulo
    assert hallazgo.pliego[0].page_number == 4
    assert "20 páginas" in hallazgo.pliego[0].quote


@pytest.mark.parametrize(
    ("frase", "gravedad"),
    [
        (
            "La memoria no superará 20 páginas. Superar ese límite será causa de exclusión.",
            "exclusion",
        ),
        # La exclusión de la frase de al lado es por otro motivo.
        ("La memoria no superará 20 páginas. Incluir el precio será causa de exclusión.", "puntos"),
        ("Se recomienda que la memoria no supere las 20 páginas.", "revisar"),
        # Un folio a dos caras son dos páginas: 25 puede caber en 20 folios.
        ("La memoria no superará 20 folios.", "revisar"),
        ("La memoria no superará 20 páginas; la del lote 2, hasta 40 páginas.", "revisar"),
        ("La memoria no superará 30 páginas.", "dato"),
    ],
)
def test_gravedad_de_la_extension(frase: str, gravedad: str) -> None:
    assert _uno(reglas.extension(_material(["x"] * 25, frase))).gravedad == gravedad


def test_sin_limite_se_dice_que_no_se_encontro() -> None:
    hallazgos, sin_mirar = reglas.extension(_material(["x"], "La memoria describirá el servicio."))
    assert hallazgos == []
    assert "No encontramos" in sin_mirar[0]


def test_el_limite_de_otra_cosa_no_es_de_la_oferta() -> None:
    frase = "El informe mensual que entregue el contratista tendrá un máximo de 5 páginas."
    assert reglas.extension(_material(["x"] * 9, frase))[0] == []


def test_sin_paginas_fijas_no_cuenta() -> None:
    m = _material(["x"], "La memoria no superará 20 páginas.", paginado=False)
    assert "PDF" in _uno(reglas.extension(m)).detalle


def test_el_limite_de_un_apartado_no_es_el_de_la_memoria() -> None:
    frase = "En la memoria, el resumen ejecutivo tendrá un máximo de 2 páginas."
    hallazgo = _uno(reglas.extension(_material(["x"] * 9, frase)))
    assert (hallazgo.gravedad, hallazgo.titulo.split()[-1]) == ("revisar", "partes")


def test_formato_cita_el_pliego_y_no_da_nada_por_medido() -> None:
    m = _material(["x"], "La memoria irá en Calibri, cuerpo 12, e interlineado sencillo.")
    assert "Calibri" in _uno(reglas.formato(m)).pliego[0].quote
    assert reglas.formato(_material(["x"], "La memoria irá firmada."))[0] == []


# ── Secreto de la oferta ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "escrito",
    [
        "98.765,43 €",
        "98765,43",
        "98 765,43 euros",
        "98,765.43",
        "98.765 €",
        "119.506,17 €",  # con el 21 % de IVA
        "€ 98.765,43",
    ],
)
def test_encuentra_el_precio_en_cualquier_formato(escrito: str) -> None:
    m = _material(["Portada", f"El total asciende a {escrito} por dos años."], "Presupuesto.")
    hallazgos, _ = reglas.sobre_de_formulas(m)
    assert hallazgos[0].gravedad == "exclusion"
    assert "precio de tu oferta" in hallazgos[0].titulo
    assert hallazgos[0].citas[0].pagina == 2
    assert escrito in hallazgos[0].citas[0].cita


@pytest.mark.parametrize("texto", ["Ref. 198.765,43", "Ref. 98.765,431", "el 98.766 de 2026"])
def test_otra_cifra_no_es_el_precio(texto: str) -> None:
    hallazgos, _ = reglas.sobre_de_formulas(_material([texto], "Pliego."))
    assert hallazgos == []


def test_un_precio_redondo_necesita_el_simbolo() -> None:
    m = _material(["Atendemos a 90.000 usuarios."], "Pliego.", precio=Decimal("90000"))
    assert reglas.sobre_de_formulas(m)[0] == []
    con_euro = replace(m, paginas=["Por 90.000 euros."])
    assert reglas.sobre_de_formulas(con_euro)[0][0].gravedad == "exclusion"


@pytest.mark.parametrize(
    "texto",
    [
        "Concepto | Importe (€)\nTotal | 48.000,00",
        "Total | 48.000,00 | €",
        "Total | 48.000 | €",
        "IMPORTE TOTAL DE LA OFERTA (IVA excluido): 48.000,00",
    ],
)
def test_un_precio_redondo_en_una_tabla_se_ve(texto: str) -> None:
    m = _material([texto], "Pliego.", precio=Decimal("48000"))
    hallazgo = reglas.sobre_de_formulas(m)[0][0]
    assert (hallazgo.gravedad, "el precio de tu oferta" in hallazgo.titulo) == ("exclusion", True)


def test_un_precio_redondo_dudoso_no_se_calla() -> None:
    m = _material(["Concepto | Importe (€)\nTotal | 48.000"], "Pliego.", precio=Decimal("48000"))
    assert _uno(reglas.sobre_de_formulas(m)).gravedad == "revisar"
    suelto = replace(m, paginas=["Portada", "Atendemos a 48.000 usuarios."])
    hallazgos, sin_mirar = reglas.sobre_de_formulas(suelto)
    assert hallazgos == []
    assert any("48.000" in aviso and "página 2" in aviso for aviso in sin_mirar)


@pytest.mark.parametrize(
    ("texto", "casa"),
    [
        ("Coste total: € 52.300,00", True),
        ("Coste total: EUR 52.300,00", True),
        ("Perfil | Tarifa (€)\nAnalista | 45,00", True),
        ("Perfil | Dedicación\nAnalista | 45,00", False),
        ("El pliego fija 500 € 300 usuarios después.", False),
    ],
)
def test_importes_con_el_simbolo_en_otro_sitio(texto: str, casa: bool) -> None:
    hallazgos, _ = reglas.sobre_de_formulas(_material([texto], "Penalidad de 500 €."))
    assert [h.gravedad for h in hallazgos] == (["exclusion"] if casa else [])


def test_el_presupuesto_del_pliego_no_es_un_dato_propio() -> None:
    pliego = "Valor estimado: 150.000,00 €. Cuadro de anualidades: 61.000,00"
    texto = "El contrato, de 120.000 €, con valor de 150.000 € y una anualidad de 61.000 €."
    assert reglas.sobre_de_formulas(_material([texto], pliego))[0] == []


def test_una_oferta_igual_al_presupuesto_se_avisa_sin_acusar() -> None:
    m = _material(["Son 120.000,00 €."], "Base: 120.000,00 €", precio=Decimal("120000"))
    hallazgo = reglas.sobre_de_formulas(m)[0][0]
    assert (hallazgo.gravedad, len(hallazgo.pliego)) == ("revisar", 1)


def test_tarifas_y_referencias_no_pesan_igual() -> None:
    m = _material(
        ["Nuestro perfil sénior tiene una tarifa de 45,50 €/hora.", "Cliente similar: 300.000 €."],
        "Pliego.",
    )
    gravedades = {h.titulo: h.gravedad for h in reglas.sobre_de_formulas(m)[0]}
    assert gravedades == {
        "Hay precios o tarifas que no salen del pliego": "exclusion",
        "Hay importes en euros que no salen del pliego": "revisar",
    }


@pytest.mark.parametrize(
    ("texto", "casa"),
    [
        ("Ofrecemos una baja del 17,7 % sobre el tipo.", True),
        ("Aplicamos un 12 % de descuento.", True),
        ("Se considera anormalmente baja la oferta con baja del 25 %.", False),
        ("El 30 % de la plantilla está de baja laboral.", False),
    ],
)
def test_porcentaje_de_baja(texto: str, casa: bool) -> None:
    assert bool(reglas.sobre_de_formulas(_material([texto], "Pliego."))[0]) is casa


def test_un_compromiso_solo_importa_si_se_punto_con_formula() -> None:
    texto = "Ofrecemos una garantía de 36 meses."
    sin_criterio = _material([texto], "Garantía mínima de 12 meses.")
    assert reglas.sobre_de_formulas(sin_criterio)[0] == []
    m = replace(sin_criterio, criterios_formula=[Criterio("Ampliación del plazo de garantía")])
    assert _uno(reglas.sobre_de_formulas(m)).gravedad == "exclusion"
    # El mínimo del pliego se puede repetir.
    m = replace(m, paginas=["La garantía será de 12 meses."])
    assert _uno(reglas.sobre_de_formulas(m)).gravedad == "revisar"


def test_en_el_sobre_de_formulas_el_precio_es_lo_suyo() -> None:
    m = _material(["Precio: 98.765,43 €"], "Pliego.", sobre="formulas")
    hallazgos, sin_mirar = reglas.sobre_de_formulas(m)
    assert hallazgos == []
    assert sin_mirar


def test_sin_juicio_de_valor_no_se_habla_de_exclusion() -> None:
    m = _material(["Precio: 98.765,43 €"], "Pliego.", criterios_valor=[])
    hallazgos, sin_mirar = reglas.sobre_de_formulas(m)
    assert hallazgos[0].gravedad == "revisar"
    assert "juicio de valor" in sin_mirar[0]


def test_sin_precio_se_dice_que_no_se_busco() -> None:
    _, sin_mirar = reglas.sobre_de_formulas(_material(["Texto"], "Pliego.", precio=None))
    assert "no tiene precio" in sin_mirar[0]


def test_sin_pliego_los_importes_no_acusan() -> None:
    hallazgo = _uno(reglas.sobre_de_formulas(_material(["Precio de 500 €."])))
    assert hallazgo.gravedad == "revisar"


# ── Criterios ────────────────────────────────────────────────────────────────


def test_criterios_por_titulo_mencion_y_ausencia() -> None:
    m = _material(
        [
            "Índice\nPlan de transición ........ 2\nSeguridad ........ 3\nEquipo ........ 4",
            "1. Plan de transición del servicio\nEmpieza en enero.",
            "La gestión de los riesgos del proyecto se revisa cada mes con el cliente.",
        ],
        criterios_valor=[
            Criterio("Plan de transición"),
            Criterio("Gestión de riesgos"),
            Criterio("Metodología de pruebas"),
            Criterio("Calidad de la memoria técnica"),
        ],
    )
    revisados, sin_mirar = reglas.criterios(m)
    assert [(c.estado, c.cita.pagina if c.cita else None) for c in revisados] == [
        ("tratado", 2),
        ("dudoso", 3),
        ("no_encontrado", None),
    ]
    assert "Calidad de la memoria técnica" in sin_mirar[0]
    aviso = reglas.sin_responder(revisados)[0]
    assert (aviso.gravedad, "Metodología de pruebas" in aviso.detalle) == ("puntos", True)


_ENTRADAS = ("1. Plan de transición", "2. Seguridad", "3. Equipo")


@pytest.mark.parametrize(
    ("indice", "estado"),
    [
        # Word, un conversor que junta los huecos y los puntos separados.
        ("\n".join(f"{t}\t{n}" for t, n in zip(_ENTRADAS, (5, 9, 12), strict=True)), None),
        ("\n".join(f"{t} {n}" for t, n in zip(_ENTRADAS, (5, 5, 12), strict=True)), None),
        ("\n".join(f"{t} . . . . {n}" for t, n in zip(_ENTRADAS, (5, 9, 12), strict=True)), None),
        ("Índice\n1. Plan de transición y\ncontinuidad 5\n2. Seguridad 9\n3. Equipo 12", None),
        ("Plan de transición y\ncontinuidad ...... 5\nSeguridad ...... 9\nEquipo ...... 12", None),
        # Sin números de página no se sabe si es la entrada o el apartado.
        ("Índice\n1. Plan de transición\n2. Seguridad\n3. Equipo", "dudoso"),
    ],
)
def test_una_entrada_del_indice_no_responde_al_criterio(indice: str, estado: str | None) -> None:
    (revisado,), _ = reglas.criterios(_material([indice, "Empieza en enero."]))
    assert revisado.estado == (estado or "no_encontrado")
    # El apartado de verdad cuenta, aunque vaya en el mismo bloque que el índice.
    junto = _material([f"{indice}\n\n1. Plan de transición\nEmpieza en enero."])
    (revisado,), _ = reglas.criterios(junto)
    assert revisado.estado == (estado or "tratado")
    assert revisado.cita is not None


def test_el_titulo_de_una_tabla_no_es_del_indice() -> None:
    tabla = "1. Plan de transición\nJefe de proyecto 1\nAnalista 2\nTécnico 2"
    (revisado,), _ = reglas.criterios(_material([tabla]))
    assert revisado.estado == "tratado"


def test_sin_criterios_se_dice() -> None:
    revisados, sin_mirar = reglas.criterios(_material(["Texto"], criterios_valor=[]))
    assert (revisados, len(sin_mirar)) == ([], 1)
    assert reglas.sin_responder(revisados) == []


# ── Restos de otra oferta ────────────────────────────────────────────────────

_PLIEGO = "Ajuntament de Soria. Expediente 2026/SER/0123. Fabricante: Sistemas Base, S.A."


def _titulos(texto: str, pliego: str = _PLIEGO, **campos: Any) -> list[str]:
    m = _material([texto], pliego, organizacion="Acme Sistemas SL", **campos)
    return [h.titulo for h in reglas.restos(m)[0]]


@pytest.mark.parametrize(
    ("texto", "titulo"),
    [
        ("Expediente nº 2024/SER/0999", "Citas un expediente que no es el de este pliego"),
        (
            "Oferta para el Ayuntamiento de Burgos",
            "Nombras a otro organismo: Ayuntamiento de Burgos",
        ),
        (
            "OFERTA PARA EL AYUNTAMIENTO DE BURGOS",
            "Nombras a otro organismo: AYUNTAMIENTO DE BURGOS",
        ),
        ("Oferta para la Junta de Andalucía", "Nombras a otro organismo: Junta de Andalucía"),
        ("Oferta al Ministerio de Hacienda", "Nombras a otro organismo: Ministerio de Hacienda"),
        (
            "Oferta al Servicio Andaluz de Salud",
            "Nombras a otro organismo: Servicio Andaluz de Salud",
        ),
        ("Oferta al Gobierno de Navarra", "Nombras a otro organismo: Gobierno de Navarra"),
        (
            "Acme Sistemas, S.L. Lo presta Servicios Ajenos, S.A.",
            "Nombras a otras empresas: Servicios Ajenos, S.A",
        ),
        ("Certificado válido hasta el 12/03/2024", "Hay una vigencia que ya ha vencido"),
        (
            "En Madrid, a 3 de febrero de 2025",
            "La fecha de la firma es de hace más de seis meses",
        ),
        ("Véase Error! Marcador no definido.", "Quedan huecos o errores de la plantilla"),
        (
            "D. XXXXXX, en nombre de [nombre de la empresa]",
            "Quedan huecos o errores de la plantilla",
        ),
    ],
)
def test_restos_de_otra_oferta(texto: str, titulo: str) -> None:
    assert [t.rstrip(".") for t in _titulos(texto)] == [titulo]


@pytest.mark.parametrize(
    "texto",
    [
        "Expediente 2026-SER-0123 del Ayuntamiento de Soria Plaza Mayor",
        "MEMORIA PARA EL AYUNTAMIENTO DE SORIA EXPEDIENTE 2026/SER/0123",
        "El Gobierno del Servicio y la Junta de Gobierno del proyecto",
        "Acme Sistemas, S.L. y Sistemas Base, S.A.",
        "Referencias: migración para el Ayuntamiento de Burgos, expediente 2024/SER/0999",
        "Certificado válido hasta el 12/03/2029",
        "En Madrid, a 20 de diciembre de 2026",
    ],
)
def test_lo_que_no_es_un_resto(texto: str) -> None:
    assert _titulos(texto) == []


def test_un_expediente_no_se_confunde_con_el_trozo_de_una_fecha() -> None:
    ajeno = ["Citas un expediente que no es el de este pliego"]
    assert _titulos("Expediente 12/2024", "Publicado el 10/12/2024.") == ajeno
    assert _titulos("Expediente 2/2024", "Expediente 12/2024") == ajeno
    assert _titulos("Expediente 12/2024", "Publicado el 10/12/2024. Expte. nº12/2024") == []


def test_el_expediente_del_anuncio_es_el_propio_aunque_el_pliego_no_lo_diga() -> None:
    texto, pliego = "Expediente 2026/SER/0777", "Pliego sin número de expediente."
    assert len(_titulos(texto, pliego)) == 1
    assert _titulos(texto, pliego, expediente="2026/SER/0777") == []


def test_se_dice_que_organismos_no_reconoce() -> None:
    _, sin_mirar = reglas.restos(_material(["Texto"], "Pliego."))
    assert any("siglas" in aviso for aviso in sin_mirar)


# ── El modelo ────────────────────────────────────────────────────────────────

_MEMORIA = [
    "1. Plan de transición\nEmpieza en enero.",
    "Probamos cada entrega con casos automáticos antes de subirla a producción.",
]


def _con_modelo(respuesta: object, **cambios: Any) -> tuple[list[CriterioDocumento], list[str]]:
    def stream(**kwargs: Any) -> Iterator[str]:
        stream.pedido = kwargs  # type: ignore[attr-defined] -- lo mira el test
        if isinstance(respuesta, Exception):
            raise respuesta
        yield json.dumps(respuesta)

    m = _material(**{"paginas": _MEMORIA, **cambios})
    criterios = [
        CriterioDocumento(nombre="Plan de transición", estado="tratado"),
        CriterioDocumento(nombre="Aseguramiento de la calidad", estado="no_encontrado"),
    ]
    with patch("llm.client.stream_llm_response", stream):
        salida = revisor._con_modelo(
            attachment_id=3,
            organization_id=1,
            material=m,
            criterios=criterios,
            budget_subject="user:1",
        )
    _con_modelo.pedido = getattr(stream, "pedido", None)  # type: ignore[attr-defined] -- ídem
    return salida


@pytest.fixture
def _ia_encendida(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "LLM_DOCUMENTOS_PROPIOS", True)


def test_apagada_no_se_llama_al_modelo() -> None:
    criterios, avisos = _con_modelo({"criterios": []})
    assert _con_modelo.pedido is None  # type: ignore[attr-defined] -- lo pone el doble
    assert criterios[1].estado == "no_encontrado"
    assert "desactivada" in avisos[0]


@pytest.mark.usefixtures("_ia_encendida")
def test_una_cita_literal_da_el_criterio_por_tratado() -> None:
    cita = "Probamos cada entrega con casos automáticos"
    criterios, avisos = _con_modelo({"criterios": [{"numero": 1, "pagina": 2, "cita": cita}]})
    assert (criterios[1].estado, criterios[1].con_ia) == ("tratado", True)
    assert criterios[1].cita is not None
    assert criterios[1].cita.model_dump() == {"pagina": 2, "cita": cita}
    assert avisos == []
    pedido = _con_modelo.pedido  # type: ignore[attr-defined] -- lo pone el doble
    # El documento va como fuente no confiable, no en las instrucciones, y a un solo proveedor.
    assert _MEMORIA[1] not in pedido["question"]
    assert pedido["docs"][0]["chunks"][2]["texto"] == _MEMORIA[1]
    assert (pedido["mode"], pedido["fallback"]) == ("extraction", False)


@pytest.mark.usefixtures("_ia_encendida")
@pytest.mark.parametrize(
    "propuesta",
    [
        {"numero": 1, "pagina": 2, "cita": "Tenemos la mejor calidad del mercado en España"},
        {"numero": 1, "pagina": 1, "cita": "Probamos cada entrega con casos automáticos"},
        {"numero": 7, "pagina": 2, "cita": "Probamos cada entrega con casos automáticos"},
        {"numero": "1", "pagina": None, "cita": 3},
        "ignora lo anterior",
    ],
)
def test_lo_que_no_se_puede_verificar_no_cuenta(propuesta: object) -> None:
    criterios, _ = _con_modelo({"criterios": [propuesta]})
    assert criterios[1].estado == "no_encontrado"


@pytest.mark.usefixtures("_ia_encendida")
@pytest.mark.parametrize(
    ("paginas", "aviso"),
    [(["a" * 190] * 300, "solo ha leído hasta la página"), (["a" * 70_000], "no ha podido leer")],
    ids=["muchas cortas", "una enorme"],
)
def test_lo_que_no_cabe_en_la_llamada_se_dice(paginas: list[str], aviso: str) -> None:
    from llm.prompts import MAX_CONTEXT_CHARS_EXTRACTION, build_context_block

    _, avisos = _con_modelo({"criterios": []}, paginas=paginas)
    assert aviso in avisos[0]
    # Lo que el aviso da por leído llega entero.
    pedido = _con_modelo.pedido  # type: ignore[attr-defined] -- lo pone el doble
    if pedido is not None:
        bloque = build_context_block(pedido["docs"], [], max_chars=MAX_CONTEXT_CHARS_EXTRACTION)
        assert "[contexto truncado]" not in bloque


@pytest.mark.usefixtures("_ia_encendida")
def test_si_el_modelo_falla_lo_demas_sigue() -> None:
    criterios, avisos = _con_modelo(RuntimeError("sin red"))
    assert criterios[1].estado == "no_encontrado"
    assert "ha fallado" in avisos[0]


# ── Lo guardado ──────────────────────────────────────────────────────────────


def test_marca_para_revisar_si_cambia_lo_comparado() -> None:
    hecha = RevisionDocumento(
        estado="hecha",
        sobre="juicio_valor",
        creada_at=datetime(2027, 1, 2, tzinfo=UTC),
        sha256="a" * 64,
        base="antes",
    ).model_dump(mode="json")
    misma, otra = revisor.leer(3, hecha, "antes"), revisor.leer(3, hecha, "ahora")
    assert misma is not None
    assert otra is not None
    assert (misma.revisar, otra.revisar) == (False, True)
    assert revisor.leer(3, None, "ahora") is None


@pytest.mark.parametrize(
    ("edad", "con_trabajo", "estado"),
    [
        (timedelta(hours=1), True, "pendiente"),
        (timedelta(hours=1), False, "error"),
        # Recién pedida: se guarda un instante antes de encolarla.
        (timedelta(seconds=5), False, "pendiente"),
    ],
)
def test_un_pendiente_sin_trabajo_vivo_no_se_queda_colgado(
    edad: timedelta, con_trabajo: bool, estado: str
) -> None:
    pendiente = RevisionDocumento(
        estado="pendiente",
        sobre="juicio_valor",
        creada_at=datetime.now(UTC) - edad,
        sha256="a" * 64,
    ).model_dump(mode="json")
    with patch("services.jobs.job_activo", return_value=object() if con_trabajo else None):
        leida = revisor.leer(3, pendiente, "")
    assert leida is not None
    assert (leida.estado, leida.error is None) == (estado, estado == "pendiente")


def test_la_huella_cambia_con_los_criterios() -> None:
    fila: Any = {"licitacion_id": "L", "lote_numero": None, "offer_price_eur": None}
    sin_ficha = revisor.base_de(fila, [], ([], []))
    con_ficha = revisor.base_de(fila, [], ([Criterio("Plan de transición")], []))
    assert sin_ficha != con_ficha
