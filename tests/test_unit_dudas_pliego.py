"""Contradicciones del pliego (CU-48): lo que se propone y, sobre todo, lo que se calla."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from db.repositories.documentos import PaginaDocumento, VersionPliego
from services import dudas_pliego
from services.dudas_pliego import (
    DudaPliego,
    MaterialDudas,
    PlazoPreguntas,
    detectar_dudas,
    plazo_para_preguntar,
)
from services.plazos_pliego import Anclas
from shared.dto import CondicionesAmbito, CondicionesOficiales, CriterioOficial
from shared.tender_facts import (
    DeadlineFact,
    EvidenceRef,
    LotFact,
    MonetaryFact,
    PriceFormulaFact,
    ServiceLevelFact,
    TenderFactSheet,
    WeightedCriterion,
)

PCAP, PPT = 1, 2


def _doc(doc_id: int, filename: str, tipo: str = "legal") -> VersionPliego:
    return VersionPliego(
        id=doc_id,
        tipo=tipo,
        origen="placsp",
        uri=f"https://ejemplo.test/{doc_id}",
        filename=filename,
        status="extracted",
        sha256=str(doc_id) * 8,
        created_at="2027-01-01T00:00:00+00:00",
        retirado_at=None,
    )


def _paginas(doc_id: int, *textos: str, ocr: bool = False) -> list[PaginaDocumento]:
    salida: list[PaginaDocumento] = []
    offset = 0
    for n, texto in enumerate(textos, start=1):
        salida.append(
            PaginaDocumento(
                documento_id=doc_id,
                page_number=n,
                texto=texto,
                start_offset=offset,
                end_offset=offset + len(texto),
                ocr=ocr,
            )
        )
        offset += len(texto) + 1
    return salida


def _material(
    pcap: tuple[str, ...] = ("Pliego de cláusulas.",),
    ppt: tuple[str, ...] = ("Prescripciones técnicas.",),
    ficha: TenderFactSheet | None = None,
    *,
    ocr: bool = False,
) -> MaterialDudas:
    return MaterialDudas(
        documentos=[_doc(PCAP, "PCAP.pdf"), _doc(PPT, "PPT.pdf", "technical")],
        paginas={PCAP: _paginas(PCAP, *pcap, ocr=ocr), PPT: _paginas(PPT, *ppt)},
        ficha=ficha or TenderFactSheet(),
    )


def _cita(quote: str, doc_id: int = PCAP, page: int = 1, *, ocr: bool = False) -> EvidenceRef:
    return EvidenceRef(
        documento_id=doc_id,
        page_number=page,
        quote=quote,
        start_offset=0,
        end_offset=len(quote),
        ocr=ocr,
    )


def _hito(name: str, quote: str, fecha: date | None, **campos: object) -> DeadlineFact:
    return DeadlineFact.model_validate(
        {
            "name": name,
            "description": quote,
            "confidence": 0.95,
            "date_value": fecha,
            "evidence": [_cita(quote)],
            **campos,
        }
    )


def _codigos(material: MaterialDudas) -> list[str]:
    return [d.codigo for d in detectar_dudas(material)]


def _una(material: MaterialDudas) -> DudaPliego:
    [duda] = detectar_dudas(material)
    return duda


# ── Fecha límite ────────────────────────────────────────────────────────────

FIN = _hito(
    "Presentación de ofertas",
    "Las ofertas se presentarán hasta el 20 de enero de 2027 a las 14:00 h.",
    date(2027, 1, 20),
)


def test_fecha_limite_distinta_cita_las_dos_partes() -> None:
    m = replace(
        _material(ficha=TenderFactSheet(critical_deadlines=[FIN])),
        fecha_limite="2027-01-25T13:00:00+00:00",
    )
    duda = _una(m)
    assert duda.codigo == "fecha_limite"
    assert "20/01/2027" in duda.texto and "25/01/2027" in duda.texto
    assert "PCAP.pdf, página 1" in duda.texto
    assert [c.fuente for c in duda.citas] == ["PCAP.pdf", "Anuncio"]
    assert duda.citas[0].evidencia is not None


@pytest.mark.parametrize(
    "cambios",
    [
        {"fecha_limite": "2027-01-20T13:00:00+00:00"},
        # Medianoche peninsular: las 24:00 del 20 y las 00:00 del 20.
        {"fecha_limite": "2027-01-20T23:00:00+00:00"},
        {"fecha_limite": "2027-01-21T00:00:00+01:00"},
        {"fecha_limite": "2027-01-19T23:00:00+00:00"},
        {"fecha_limite": None},
        # El anuncio tuvo esa fecha: es una ampliación, no una contradicción.
        {"fechas_anteriores": frozenset({date(2027, 1, 20)})},
        {"documentos": []},
        {"ficha": None},
    ],
)
def test_fecha_limite_explicada_no_se_propone(cambios: dict[str, object]) -> None:
    m = replace(
        _material(ficha=TenderFactSheet(critical_deadlines=[FIN])),
        fecha_limite="2027-01-25T13:00:00+00:00",
    )
    assert _codigos(replace(m, **cambios)) == []


@pytest.mark.parametrize(
    "hito",
    [
        # Calculada por el extractor: la fecha no está en la cita.
        _hito("Presentación de ofertas", "Quince días desde el anuncio.", date(2027, 1, 20)),
        _hito("Apertura de sobres", "Apertura el 20 de enero de 2027.", date(2027, 1, 20)),
        FIN.model_copy(update={"confidence": 0.4}),
        FIN.model_copy(update={"evidence": [_cita(FIN.description, ocr=True)]}),
    ],
)
def test_fecha_limite_dudosa_no_se_propone(hito: DeadlineFact) -> None:
    m = replace(
        _material(ficha=TenderFactSheet(critical_deadlines=[hito])), fecha_limite="2027-01-25"
    )
    assert _codigos(m) == []


# ── Presupuesto ─────────────────────────────────────────────────────────────

PBL = "2. Presupuesto base de licitación. Asciende a {} euros, IVA excluido."


def test_presupuesto_distinto_entre_documentos() -> None:
    m = _material((PBL.format("120.000,00"),), ("Portada", PBL.format("135.000,00")))
    duda = _una(replace(m, importe=120_000.0))
    assert duda.codigo == "presupuesto_documentos"
    assert "120.000\u00a0€" in duda.texto and "135.000\u00a0€" in duda.texto
    assert "PPT.pdf, página 2" in duda.texto
    evidencia = duda.citas[0].evidencia
    assert evidencia is not None and evidencia.quote.endswith("euros")


def test_presupuesto_distinto_del_anuncio() -> None:
    duda = _una(replace(_material((PBL.format("120.000,00"),)), importe=90_000.0))
    assert duda.codigo == "presupuesto_anuncio"
    assert duda.citas[1].texto == "Presupuesto: 90.000\u00a0€"


@pytest.mark.parametrize(
    ("pliego", "importe", "otros"),
    [
        ("120.000,00", 120_000.0, ()),
        ("120.000,00", 145_200.0, ()),  # con IVA
        ("145.200,00", 120_000.0, ()),
        ("120.000,00", 60_000.0, ()),  # una anualidad de dos
        ("120.000,00", 90_000.0, (120_000.0,)),  # el anuncio lo tuvo o lo da en otro campo
        ("120.000,00", None, ()),
        ("300,00", 90_000.0, ()),  # no es un presupuesto: es una cifra suelta
    ],
)
def test_presupuesto_que_cuadra_no_se_propone(
    pliego: str, importe: float | None, otros: tuple[float, ...]
) -> None:
    m = replace(_material((PBL.format(pliego),)), importe=importe, otros_importes=otros)
    assert _codigos(m) == []


@pytest.mark.parametrize(
    "texto",
    [
        "Presupuesto base de licitación del lote 1: 120.000,00 euros.",
        "Presupuesto base de licitación. Valor estimado del contrato: 120.000,00 euros.",
        # Dos cifras que no se explican en el mismo documento: no se sabe cuál es.
        PBL.format("120.000,00") + "\n" + PBL.format("77.000,00"),
    ],
)
def test_presupuesto_ambiguo_no_se_propone(texto: str) -> None:
    assert _codigos(replace(_material((texto,)), importe=90_000.0)) == []


def test_la_cuota_de_iva_no_es_otro_presupuesto() -> None:
    texto = (
        "Presupuesto base de licitación: 100.000,00 euros, más 21.000,00 euros de IVA, "
        "total 121.000,00 euros."
    )
    assert _codigos(replace(_material((texto,)), importe=100_000.0)) == []
    assert _codigos(replace(_material((texto,)), importe=64_000.0)) == ["presupuesto_anuncio"]


def test_presupuesto_con_lotes_o_escaneado_no_se_juzga() -> None:
    lotes = [LotFact(description=f"Lote {n}", confidence=0.9) for n in (1, 2)]
    m = _material((PBL.format("120.000,00"),), ficha=TenderFactSheet(lots=lotes))
    assert _codigos(replace(m, importe=90_000.0)) == []
    m = _material((PBL.format("120.000,00"),), ocr=True)
    assert _codigos(replace(m, importe=90_000.0)) == []


# ── Criterios ───────────────────────────────────────────────────────────────


def _condiciones(*pesos: float | None, lote: str | None = None) -> CondicionesOficiales:
    suman = abs(sum(p or 0 for p in pesos) - 100) <= 1
    return CondicionesOficiales(
        licitacion_id="EXP",
        ambitos=[
            CondicionesAmbito(
                lote_numero=lote,
                criterios=[
                    CriterioOficial(
                        orden=n,
                        descripcion=f"Criterio {n}",
                        peso=peso,
                        peso_pct=peso if suman else None,
                        es_precio=n == 1,
                    )
                    for n, peso in enumerate(pesos, start=1)
                ],
            )
        ],
    )


def test_pesos_que_no_suman_100() -> None:
    m = replace(_material(), condiciones=_condiciones(60, 30, lote="2"))
    duda = _una(m)
    assert duda.codigo == "pesos_no_suman_100"
    assert "del lote 2" in duda.texto and "suman 90 puntos" in duda.texto
    assert duda.citas[0].texto == "Criterio 1: 60; Criterio 2: 30"


@pytest.mark.parametrize("pesos", [(60, 40), (60, 39.5), (60, None), (90,), (30, 20), (100, 60)])
def test_pesos_que_no_permiten_afirmar_nada(pesos: tuple[float | None, ...]) -> None:
    assert _codigos(replace(_material(), condiciones=_condiciones(*pesos))) == []


PRECIO = WeightedCriterion(
    name="Oferta económica",
    description="Oferta económica: hasta 60 puntos.",
    confidence=0.95,
    weight_pct=60,
    criterion_type="price",
    evidence=[_cita("Oferta económica: hasta 60 puntos.")],
)
CON_FORMULA = ("La oferta económica se puntúa con la fórmula P = 60 x mínimo / oferta.",)


def test_el_precio_pesa_distinto_en_el_anuncio() -> None:
    m = _material(CON_FORMULA, ficha=TenderFactSheet(award_criteria=[PRECIO]))
    assert _codigos(replace(m, condiciones=_condiciones(60, 40))) == []
    duda = _una(replace(m, condiciones=_condiciones(55, 45)))
    assert duda.codigo == "peso_del_precio"
    assert "60 puntos" in duda.texto and "55" in duda.texto


def test_el_peso_tiene_que_estar_en_la_cita() -> None:
    sin_cifra = PRECIO.model_copy(update={"evidence": [_cita("Se valorará el precio (160).")]})
    m = _material(CON_FORMULA, ficha=TenderFactSheet(award_criteria=[sin_cifra]))
    assert _codigos(replace(m, condiciones=_condiciones(55, 45))) == []


def test_precio_sin_formula() -> None:
    ficha = TenderFactSheet(award_criteria=[PRECIO])
    duda = _una(_material(("Oferta económica: hasta 60 puntos.",), ficha=ficha))
    assert duda.codigo == "precio_sin_formula"
    assert "PCAP.pdf, PPT.pdf" in duda.citas[1].texto


def test_con_formula_o_sin_leerlo_todo_no_se_dice_que_falte() -> None:
    ficha = TenderFactSheet(award_criteria=[PRECIO])
    texto = ("Oferta económica: hasta 60 puntos.",)
    assert _codigos(_material(CON_FORMULA, ficha=ficha)) == []
    assert _codigos(_material(texto, ficha=ficha, ocr=True)) == []
    m = _material(texto, ficha=ficha)
    assert _codigos(replace(m, paginas={PCAP: m.paginas[PCAP]})) == []
    leida = PriceFormulaFact(description="Proporcional", confidence=0.9)
    extraida = ficha.model_copy(update={"price_formula": [leida]})
    assert _codigos(_material(texto, ficha=extraida)) == []


# ── Penalidades y anexos ────────────────────────────────────────────────────

INCUMPLIR = "El incumplimiento de los niveles de servicio dará lugar a penalidades."


def _con_ans(texto: str, **penalidad: object) -> MaterialDudas:
    ficha = TenderFactSheet(
        service_levels=[
            ServiceLevelFact(
                name="Tiempo de respuesta",
                description="Respuesta en 4 horas",
                confidence=0.9,
                evidence=[_cita("Tiempo de respuesta: 4 horas.", PPT)],
            )
        ],
        penalties=[
            MonetaryFact.model_validate(
                {
                    "description": INCUMPLIR,
                    "confidence": 0.9,
                    "evidence": [_cita(INCUMPLIR)],
                    **penalidad,
                }
            )
        ],
    )
    return _material((texto,), ficha=ficha)


def test_penalidad_del_ans_sin_cuantia() -> None:
    duda = _una(_con_ans(INCUMPLIR))
    assert duda.codigo == "penalidad_sin_cuantia"
    assert [c.fuente for c in duda.citas] == ["PPT.pdf", "PCAP.pdf"]


@pytest.mark.parametrize(
    "texto",
    [
        INCUMPLIR + " Se penalizará con 200 euros por hora.",
        INCUMPLIR + " Serán del 5 por ciento de la factura.",
        INCUMPLIR + " Se aplicará el artículo 193 de la LCSP.",
    ],
)
def test_penalidad_con_cuantia_o_remision_a_la_ley(texto: str) -> None:
    assert _codigos(_con_ans(texto)) == []


def test_penalidad_con_importe_en_la_ficha_o_de_otra_cosa() -> None:
    assert _codigos(_con_ans(INCUMPLIR, amount_eur=200)) == []
    otra = "La demora en la entrega dará lugar a penalidades."
    assert _codigos(_con_ans(otra, description=otra, evidence=[_cita(otra)])) == []


ANEXOS = (
    "La oferta se ajustará al modelo del anexo III. El equipo se detalla en el anexo I.",
    "ANEXO I\nEquipo mínimo.",
)


def test_anexo_citado_y_no_publicado() -> None:
    duda = _una(_material(ANEXOS))
    assert duda.codigo == "anexo_no_publicado"
    assert duda.titulo == "El pliego remite al anexo III y no está publicado"
    assert duda.citas[0].texto == "La oferta se ajustará al modelo del anexo III."
    assert duda.citas[-1].texto == "PCAP.pdf, PPT.pdf"


def test_varios_anexos_van_en_una_sola_pregunta() -> None:
    duda = _una(
        _material(
            (*ANEXOS, "La declaración responsable, según el modelo del anexo 5, irá firmada.")
        )
    )
    assert "a los anexos III y 5" in duda.texto and "publicarlos" in duda.texto


@pytest.mark.parametrize(
    "paginas",
    [
        (*ANEXOS, "Anexo 3. Modelo de oferta económica."),
        ("La oferta se ajustará al modelo del anexo III.",),  # aquí no se reconoce ninguno
        ("Conforme al anexo II del Real Decreto 311/2022.", "ANEXO I\nEquipo mínimo."),
        ("Quien no aporte el anexo III quedará excluido.", "ANEXO I\nEquipo mínimo."),
    ],
)
def test_anexos_que_no_se_echan_en_falta(paginas: tuple[str, ...]) -> None:
    assert _codigos(_material(paginas)) == []


def test_el_anexo_puede_ser_otro_fichero_o_estar_escaneado() -> None:
    m = _material(ANEXOS)
    suelto = _doc(3, "Anexo_III_oferta.docx", "additional")
    con_fichero = replace(
        m,
        documentos=[*m.documentos, suelto],
        paginas={**m.paginas, 3: _paginas(3, "Modelo de oferta")},
    )
    assert _codigos(con_fichero) == []
    assert _codigos(_material(ANEXOS, ocr=True)) == []


# ── Clave y plazo ───────────────────────────────────────────────────────────


def test_la_clave_cambia_con_la_contradiccion_y_no_con_el_orden() -> None:
    m = _material((PBL.format("120.000,00"),))
    primera = _una(replace(m, importe=90_000.0)).clave
    assert _una(replace(m, importe=90_000.0)).clave == primera
    assert _una(replace(m, importe=80_000.0)).clave != primera
    assert len(primera) <= 80


def _plazo(
    *hitos: DeadlineFact, anclas: Anclas | None = None, hoy: date = date(2027, 1, 4)
) -> PlazoPreguntas | None:
    m = _material(ficha=TenderFactSheet(critical_deadlines=list(hitos)))
    return plazo_para_preguntar(replace(m, anclas=anclas or Anclas()), hoy=hoy)


def test_plazo_para_preguntar() -> None:
    escrito = _hito(
        "Solicitud de información adicional",
        "Se podrán formular consultas hasta el 12/01/2027.",
        date(2027, 1, 12),
    )
    plazo = _plazo(FIN, escrito)
    assert plazo is not None
    assert plazo.fecha == date(2027, 1, 12)
    assert plazo.explicacion is None
    assert plazo.cita is not None and plazo.cita.documento_id == PCAP
    assert _plazo(FIN) is None
    assert plazo_para_preguntar(MaterialDudas()) is None


def test_plazo_relativo_se_calcula_solo_con_todas_sus_piezas() -> None:
    anclas = Anclas(presentacion=date(2027, 1, 20))
    sin_unidad = _hito(
        "Consultas", "Hasta seis días antes del fin del plazo de ofertas.", date(2027, 1, 14)
    )
    plazo = _plazo(sin_unidad, anclas=anclas)
    assert plazo is not None and plazo.fecha is None and plazo.explicacion is None
    assert plazo.texto.startswith("Hasta seis días")

    entero = _hito(
        "Consultas", "Hasta seis días naturales antes del fin del plazo de presentación.", None
    )
    calculado = _plazo(entero, anclas=anclas)
    assert calculado is not None and calculado.fecha == date(2027, 1, 14)
    assert calculado.explicacion is not None and "20/01/2027" in calculado.explicacion


def test_plazo_con_dos_fechas_da_la_primera_y_calla_el_documento_retirado() -> None:
    una = _hito("Consultas", "Consultas hasta el 12/01/2027.", date(2027, 1, 12))
    otra = _hito("Consultas", "Consultas hasta el 14/01/2027.", date(2027, 1, 14))
    primera = _plazo(otra, una)
    assert primera is not None and primera.fecha == date(2027, 1, 12)
    # Vencida la primera, la siguiente; vencidas las dos, la última.
    siguiente = _plazo(otra, una, hoy=date(2027, 1, 13))
    assert siguiente is not None and siguiente.fecha == date(2027, 1, 14)
    ultima = _plazo(otra, una, hoy=date(2027, 1, 20))
    assert ultima is not None and ultima.fecha == date(2027, 1, 14)

    retirado = una.model_copy(update={"evidence": [_cita("Consultas", 99)]})
    assert _plazo(retirado) is None


def test_historial_ilegible_no_rompe_la_lectura() -> None:
    fechas, importes = dudas_pliego._anteriores(
        ["{", "[]", '{"fecha_limite": "2027-01-20T13:00:00+00:00", "importe": 90000}']
    )
    assert fechas == {date(2027, 1, 20)}
    assert importes == (90_000.0,)
